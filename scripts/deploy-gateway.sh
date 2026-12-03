#!/usr/bin/env bash
# Deploys the AI Gateway (STS). Run from your machine:  make gateway
#
# Rerunnable. Never runs setup.sh --force and never changes COMPOSE_PROJECT_NAME.
# Registering with the AI Workspace is a SEPARATE step — scripts/register-gateway.sh —
# because it consumes a single-use token and should not be re-run casually.
set -euo pipefail
cd "$(dirname "$0")/.." && source ./env.sh && source ./versions.env && source ./scripts/secret.sh

PACK_ZIP="${PACK_ZIP:-packs/${GW_PACK}.zip}"
[[ -f "$PACK_ZIP" ]] || { echo "pack not found: $PACK_ZIP (see README, 'Distribution packs')" >&2; exit 1; }

echo "== controller admin password (Secrets Manager ${SECRET_PREFIX}/gateway-admin-password)"
if secret_has gateway-admin-password; then
  echo "   already stored"
else
  secret_ensure_password gateway-admin-password
  printf 'admin' | secret_put gateway-admin-username
  echo "   generated and stored"
fi

# Registry credentials are mandatory: without them the images cannot be pulled.
for s in registry-username registry-password; do
  secret_has "$s" || { echo "missing secret ${SECRET_PREFIX}/$s — see README, 'Secrets'" >&2; exit 1; }
done
# These two are optional at deploy time. The gateway starts and serves traffic
# without them; what stops working is narrow and worth stating plainly, because
# the failure is silent in both cases.
#   moesif-application-id — no analytics are published at all
#   openai-api-key        — ONLY needed for semantic-cache / semantic-prompt-guard,
#                           which are not used in this demo. Not the provider
#                           credential; that lives in AI Workspace.
for s in moesif-application-id openai-api-key; do
  secret_has "$s" || echo "   note: ${SECRET_PREFIX}/$s not set — continuing without it"
done
get_or_empty(){ secret_has "$1" && secret_get "$1" || echo ""; }

# ---------------------------------------------------------------------------
# Key manager: read the issuer and JWKS URI out of ThunderID's live discovery
# document instead of constructing them.
#
# ThunderID's issuer is the BARE BASE URL (https://host:8090), not its token
# endpoint. Other providers — Asgardeo among them — use the token endpoint as
# the issuer, so the pattern does not transfer. jwt-auth has validateIssuer on
# by default and compares the token's iss claim against this value, so getting
# it wrong rejects every token with a 401 and no explanation.
# ---------------------------------------------------------------------------
echo "== key manager (ThunderID discovery)"
DISC=$(curl -s --max-time 15 "https://$HOST_IDP:8090/.well-known/openid-configuration") \
  || { echo "could not reach ThunderID at https://$HOST_IDP:8090 — deploy it first (make thunderid)" >&2; exit 1; }
IDP_ISSUER=$(echo "$DISC" | python3 -c 'import sys,json;print(json.load(sys.stdin)["issuer"])' 2>/dev/null) \
  || { echo "ThunderID discovery document had no issuer; is it fully started?" >&2; exit 1; }
IDP_JWKS_URI=$(echo "$DISC" | python3 -c 'import sys,json;print(json.load(sys.stdin)["jwks_uri"])')
echo "   issuer   $IDP_ISSUER"
echo "   jwks_uri $IDP_JWKS_URI"

echo "== upload"
scripts/ssh.sh open
STAGE=$(mktemp -d); trap 'rm -rf "$STAGE"' EXIT
cp "$PACK_ZIP" gateway/config.toml gateway/docker-compose.override.yaml \
   versions.env scripts/_gateway-remote.sh "$STAGE/"
tar czf - -C "$STAGE" . | scripts/ssh.sh \
  'rm -rf /opt/wso2/_stage-gw && mkdir -p /opt/wso2/_stage-gw && tar xzf - -C /opt/wso2/_stage-gw' 2>/dev/null

echo "== deploy on the VM"
{ secret_get gateway-admin-password
  get_or_empty moesif-application-id
  get_or_empty openai-api-key
  secret_get registry-username
  secret_get registry-password; } \
  | scripts/ssh.sh "HOST_WS=$HOST_WS HOST_GW=$HOST_GW GW_PACK=$GW_PACK GW_DIR=$GW_DIR DEMO=$DEMO \
      IDP_ISSUER='$IDP_ISSUER' IDP_JWKS_URI='$IDP_JWKS_URI' \
      bash /opt/wso2/_stage-gw/_gateway-remote.sh" 2>&1 | grep -v '^SSH open'

echo "== AES key backup to Secrets Manager"
if secret_has gateway-key-aesgcm256-v1; then
  echo "   already backed up"
else
  # Base64 because the key is binary and Secrets Manager stores a string here.
  # Without this backup a rebuilt VM cannot decrypt anything the old one wrote.
  scripts/ssh.sh "base64 -w0 $GW_DIR/resources/aesgcm-keys/default-aesgcm256-v1.bin" 2>/dev/null \
    | secret_put gateway-key-aesgcm256-v1 && echo "   stored (base64)"
fi

echo
echo "Gateway listening on https://$HOST_GW:8443"
echo "Not registered with the control plane yet:  make register"
