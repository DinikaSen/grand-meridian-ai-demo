#!/usr/bin/env bash
# Places the Let's Encrypt pair into the AI Workspace and AI Gateway stacks and
# recreates their containers.
#
# Runs ON the VM as root, both directly and as the certbot deploy hook at
# /etc/letsencrypt/renewal-hooks/deploy/deploy-certs.sh, so that renewals
# actually reach the containers — neither stack reloads certificates while
# running, which is why this ends in --force-recreate and never `restart`.
#
# Its settings come from /opt/wso2/demo.env, written by scripts/issue-certs.sh.
set -euo pipefail
# shellcheck disable=SC1091
source /opt/wso2/demo.env

LIVE=/etc/letsencrypt/live/$CERT_NAME
CONTAINER_UID=10001   # both packs run as this UID, which has no host account

[[ -r "$LIVE/fullchain.pem" ]] || { echo "no certificate at $LIVE; run certbot first" >&2; exit 1; }

place_cert(){ install -m 644 -o "$OWNER" -g "$OWNER" "$LIVE/fullchain.pem" "$1"; echo "  cert -> $1"; }
place_key(){
  install -m 600 -o "$OWNER" -g "$OWNER" "$LIVE/privkey.pem" "$1"
  # The container user is not in the host passwd file, so an ACL is the only
  # way to grant it read access without making the private key world-readable.
  setfacl -m "u:${CONTAINER_UID}:r" "$1" \
    || { echo "  setfacl failed; falling back to world-readable $1" >&2; chmod 644 "$1"; }
  echo "  key  -> $1"
}

echo "Placing certificates:"
if [[ -d "$WS_DIR/resources/certificates" ]]; then
  place_cert "$WS_DIR/resources/certificates/cert.pem"
  place_key  "$WS_DIR/resources/certificates/key.pem"
fi
# Gateway LISTENER only. Do not touch $GW_DIR/resources/certificates — that is
# the trust store for upstream connections, and overwriting it with our own
# leaf certificate breaks outbound TLS to every backend.
if [[ -d "$GW_DIR/resources/listener-certs" ]]; then
  place_cert "$GW_DIR/resources/listener-certs/default-listener.crt"
  place_key  "$GW_DIR/resources/listener-certs/default-listener.key"
fi

# ---------------------------------------------------------------------------
# ThunderID.
#
# Its certificate lives in a Docker named volume, not on the host filesystem,
# so it is placed with a one-off container rather than `install`.
#
# This is the step the previous deployment did NOT have. Without it a renewal
# leaves ThunderID serving the old certificate, the gateway's JWKS fetch starts
# failing verification, and the symptom is 401 on every request with nothing
# anywhere naming TLS as the cause.
#
# Replace EXACTLY these two files. The same volume holds crypto.key,
# signing.cert and signing.key, generated once by setup.sh — overwriting any of
# those invalidates every token ThunderID has issued and makes everything it
# encrypted at rest unreadable.
if [[ -n "${IDP_PROJECT:-}" ]] && docker volume inspect "${IDP_PROJECT}_thunderid-certs" >/dev/null 2>&1; then
  # /etc/letsencrypt is mounted whole because live/ holds symlinks into archive/.
  # 644 on the key is safe here: the volume lives under /var/lib/docker/volumes,
  # which is root-only on the host, and the container user is not known to us.
  docker run --rm \
    -v "${IDP_PROJECT}_thunderid-certs":/certs \
    -v /etc/letsencrypt:/le:ro \
    alpine:3.21 sh -c "
      cp /le/live/$CERT_NAME/fullchain.pem /certs/server.cert &&
      cp /le/live/$CERT_NAME/privkey.pem   /certs/server.key  &&
      chmod 644 /certs/server.cert /certs/server.key" \
    && echo "  cert -> ${IDP_PROJECT}_thunderid-certs:/server.cert" \
    && echo "  key  -> ${IDP_PROJECT}_thunderid-certs:/server.key"
else
  echo "  skipping ThunderID (certs volume does not exist yet)"
fi

# ---------------------------------------------------------------------------
# The two sample apps serve HTTPS themselves with this same certificate.
# Their containers run as `nobody` (uid 65534), hence the ACL on the key.
APPS_DIR="${APPS_DIR:-/opt/wso2/meridian-apps}"
if [[ -d "$APPS_DIR/certs" ]]; then
  place_cert "$APPS_DIR/certs/cert.pem"
  install -m 600 -o "$OWNER" -g "$OWNER" "$LIVE/privkey.pem" "$APPS_DIR/certs/key.pem"
  setfacl -m "u:65534:r" "$APPS_DIR/certs/key.pem" \
    || { echo "  setfacl failed; falling back to world-readable key" >&2; chmod 644 "$APPS_DIR/certs/key.pem"; }
  echo "  key  -> $APPS_DIR/certs/key.pem"
fi

[[ "${1:-}" == "--no-recreate" ]] && exit 0

echo "Recreating containers:"
for d in "$WS_DIR" "$GW_DIR"; do
  [[ -f "$d/api-platform.env" ]] || { echo "  skipping $d (not set up yet)"; continue; }
  echo "  $d"
  ( cd "$d" && sudo -u "$OWNER" docker compose up -d --force-recreate )
done
# ThunderID: recreate ONLY the server, hence --no-deps. Without it compose
# also starts the two one-shot services the server depends on, and
# thunderid-db-init copies the image's empty database over the live one: every
# user, role and application gone on a certificate renewal. That happened once.
if [[ -n "${IDP_DIR:-}" && -f "$IDP_DIR/docker-compose.yaml" ]]; then
  echo "  $IDP_DIR (server only)"
  ( cd "$IDP_DIR" && sudo -u "$OWNER" docker compose up -d --no-deps --force-recreate thunderid )
fi
# uvicorn reads its certificate once at start, so the apps need recreating too.
if [[ -f "$APPS_DIR/docker-compose.yaml" ]]; then
  echo "  $APPS_DIR"
  ( cd "$APPS_DIR" && sudo -u "$OWNER" docker compose up -d --force-recreate )
fi
openssl x509 -enddate -noout -in "$LIVE/fullchain.pem"
