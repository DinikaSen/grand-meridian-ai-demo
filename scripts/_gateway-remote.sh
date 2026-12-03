#!/usr/bin/env bash
# VM half of deploy-gateway.sh.
# stdin, one per line: controller admin password, Moesif application id,
# OpenAI key (embeddings), registry username, registry password.
# Expects HOST_WS, HOST_GW, GW_PACK, GW_DIR, DEMO and /opt/wso2/_stage-gw.
set -euo pipefail
IFS= read -r ADMIN_PASSWORD
IFS= read -r MOESIF_ID
IFS= read -r EMBEDDING_KEY
IFS= read -r REG_USER
IFS= read -r REG_PASS
# MOESIF_ID and EMBEDDING_KEY may legitimately be empty — see deploy-gateway.sh.
[[ -n "$ADMIN_PASSWORD" && -n "$REG_USER" && -n "$REG_PASS" ]] \
  || { echo "admin password or registry credential arrived empty on stdin" >&2; exit 1; }

STAGE=/opt/wso2/_stage-gw

echo "== registry login"
printf '%s' "$REG_PASS" | docker login registry.wso2.com -u "$REG_USER" --password-stdin
unset REG_PASS

if [[ ! -d "$GW_DIR" ]]; then
  echo "== unzipping pack"
  unzip -q "$STAGE/${GW_PACK}.zip" -d /opt/wso2
fi
[[ -d "$GW_DIR" ]] || { echo "pack did not unzip to $GW_DIR" >&2; ls /opt/wso2 >&2; exit 1; }

install -m 644 "$STAGE/config.toml" "$GW_DIR/configs/config.toml"
install -m 644 "$STAGE/docker-compose.override.yaml" "$GW_DIR/docker-compose.override.yaml"

cd "$GW_DIR"
grep -q '^COMPOSE_PROJECT_NAME=' .env 2>/dev/null || export COMPOSE_PROJECT_NAME="${DEMO}-gateway"

set +o pipefail
ADMIN_USERNAME=admin ADMIN_PASSWORD="$ADMIN_PASSWORD" \
  ./scripts/setup.sh </dev/null 2>&1 | grep -v -i 'password:'
rc=${PIPESTATUS[0]}
set -o pipefail
unset ADMIN_PASSWORD
[[ $rc -eq 0 ]] || { echo "setup.sh failed (exit $rc)" >&2; exit 1; }

umask 077
set_env(){
  local f=$1 k=$2 v=$3
  grep -q "^$k=" "$f" && sed -i "s|^$k=.*|$k=$v|" "$f" || printf '%s=%s\n' "$k" "$v" >> "$f"
}

# Analytics and its collector id travel together: enabling the publisher
# without the id stops the gateway from starting at all.
if [[ -n "$MOESIF_ID" ]]; then
  set_env api-platform.env APIP_GW_ANALYTICS_PUBLISHERS_MOESIF_APPLICATION_ID "$MOESIF_ID"
  set_env api-platform.env APIP_GW_ANALYTICS_ENABLED true
else
  set_env api-platform.env APIP_GW_ANALYTICS_ENABLED false
  echo "note: analytics DISABLED (no Moesif application id). Set the secret and redeploy to enable."
fi
set_env api-platform.env APIP_GW_CONTROLLER_CONTROLPLANE_HOST "$HOST_WS:9243"
set_env api-platform.env APIP_GW_CONTROLLER_SERVER_GATEWAY_ID "${DEMO}-gateway"
set_env api-platform.env APIP_GW_CONTROLLER_CONTROLPLANE_GATEWAY_NAME "${DEMO}-gateway"
[[ -n "$EMBEDDING_KEY" ]] && set_env api-platform.env APIP_GW_EMBEDDING_PROVIDER_API_KEY "$EMBEDDING_KEY"
# Full URL including the port: mcp-auth v1.5.0 takes gatewayurl, not gatewayhost.
set_env api-platform.env APIP_GW_MCP_GATEWAY_URL "https://$HOST_GW:8443"
[[ -n "${IDP_ISSUER:-}"    ]] && set_env api-platform.env APIP_GW_IDP_ISSUER    "$IDP_ISSUER"
[[ -n "${IDP_JWKS_URI:-}"  ]] && set_env api-platform.env APIP_GW_IDP_JWKS_URI  "$IDP_JWKS_URI"
unset MOESIF_ID EMBEDDING_KEY
chmod 600 api-platform.env

# shellcheck disable=SC1091
source "$STAGE/versions.env"
for k in IMG_GW_CONTROLLER IMG_GW_RUNTIME; do set_env .env "$k" "${!k}"; done
set_env .env HOST_WS "$HOST_WS"
grep -E '^COMPOSE_|^IMG_|^HOST_' .env

sudo /etc/letsencrypt/renewal-hooks/deploy/deploy-certs.sh --no-recreate
docker compose up -d --force-recreate
sleep 15
docker compose ps --format 'table {{.Service}}\t{{.Status}}'
echo "-- ready probe"
curl -sk --max-time 10 https://localhost:8443/_gateway-health/ready || true
echo
