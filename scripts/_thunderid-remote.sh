#!/usr/bin/env bash
# VM half of deploy-thunderid.sh. stdin: the admin password.
# Expects HOST_IDP, DEMO and /opt/wso2/_stage-idp.
set -euo pipefail
IFS= read -r ADMIN_PASSWORD
[[ -n "$ADMIN_PASSWORD" ]] || { echo "admin password arrived empty on stdin" >&2; exit 1; }

STAGE=/opt/wso2/_stage-idp
IDP=/opt/wso2/thunderid
mkdir -p "$IDP"

# Substitute the hostname into the three configuration files. These are what
# turn a localhost quick-start into something serving a real name: the backend
# public_url becomes the issuer, and the two frontend configs tell the console
# and the login app where the server is.
for f in deployment.yaml console-config.js gate-config.js; do
  sed "s|__HOST_IDP__|$HOST_IDP|g" "$STAGE/${f}.template" > "$IDP/$f"
done
install -m 644 "$STAGE/docker-compose.yaml" "$IDP/docker-compose.yaml"
install -m 644 "$STAGE/defaultResourceServer.yaml" "$IDP/defaultResourceServer.yaml"

cd "$IDP"
# shellcheck disable=SC1091
source "$STAGE/versions.env"
umask 077
{ echo "COMPOSE_PROJECT_NAME=${DEMO}-thunderid"
  echo "IMG_THUNDERID=$IMG_THUNDERID"
  echo "THUNDERID_ADMIN_PASSWORD=$ADMIN_PASSWORD"; } > .env
chmod 600 .env
unset ADMIN_PASSWORD

# Place the certificate BEFORE first start. ThunderID's setup generates a
# self-signed pair into the certs volume; starting the server once with that
# and replacing it afterwards works, but leaves a window where the gateway's
# JWKS fetch fails certificate verification.
sudo /etc/letsencrypt/renewal-hooks/deploy/deploy-certs.sh --no-recreate || \
  echo "note: certificate not placed yet (expected on the very first run, before setup has created the volume)"

docker compose up -d
echo "-- waiting for the server"
for i in $(seq 1 30); do
  curl -sk --max-time 5 "https://localhost:8090/.well-known/openid-configuration" >/dev/null 2>&1 && break
  sleep 3
done

# The certs volume only exists once setup has run, so on a first deployment the
# placement above was a no-op. Do it now and recreate just the server.
# --no-deps: without it compose re-runs the one-shot init services as well.
sudo /etc/letsencrypt/renewal-hooks/deploy/deploy-certs.sh --no-recreate
docker compose up -d --no-deps --force-recreate thunderid

docker compose ps --format 'table {{.Service}}\t{{.Status}}'
