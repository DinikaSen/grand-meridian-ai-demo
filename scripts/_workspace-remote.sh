#!/usr/bin/env bash
# VM half of deploy-workspace.sh.
# stdin: line 1 admin password, line 2 registry username, line 3 registry password.
# Expects HOST_WS, HOST_PORTAL, WS_PACK, WS_DIR, DEMO and /opt/wso2/_stage-ws.
set -euo pipefail
IFS= read -r ADMIN_PASSWORD
IFS= read -r REG_USER
IFS= read -r REG_PASS
[[ -n "$ADMIN_PASSWORD" && -n "$REG_USER" && -n "$REG_PASS" ]] \
  || { echo "a credential arrived empty on stdin" >&2; exit 1; }

STAGE=/opt/wso2/_stage-ws
PROFILES=platform-api,ai-workspace,api-portal

echo "== registry login"
printf '%s' "$REG_PASS" | docker login registry.wso2.com -u "$REG_USER" --password-stdin
unset REG_PASS

if [[ ! -d "$WS_DIR" ]]; then
  echo "== unzipping pack"
  unzip -q "$STAGE/${WS_PACK}.zip" -d /opt/wso2
fi
[[ -d "$WS_DIR" ]] || { echo "pack did not unzip to $WS_DIR" >&2; ls /opt/wso2 >&2; exit 1; }

install -m 644 "$STAGE/config.toml" "$WS_DIR/configs/config.toml"
install -m 644 "$STAGE/docker-compose.override.yaml" "$WS_DIR/docker-compose.override.yaml"

cd "$WS_DIR"
# Project name is pinned on the FIRST run only; setup.sh keeps an existing one.
# Never change it afterwards — the named volumes hang off it, so a new project
# name silently starts the stack with empty storage.
grep -q '^COMPOSE_PROJECT_NAME=' .env 2>/dev/null || export COMPOSE_PROJECT_NAME="${DEMO}-workspace"

# setup.sh prints the admin password on its last line; drop it, since the
# password is in Secrets Manager and this output is logged.
set +o pipefail
ADMIN_USERNAME=admin ADMIN_PASSWORD="$ADMIN_PASSWORD" \
  ./scripts/setup.sh --profiles=$PROFILES </dev/null 2>&1 | grep -v -i 'password:'
rc=${PIPESTATUS[0]}
set -o pipefail
unset ADMIN_PASSWORD
[[ $rc -eq 0 ]] || { echo "setup.sh failed (exit $rc)" >&2; exit 1; }

set_env(){
  local f=$1 k=$2 v=$3
  grep -q "^$k=" "$f" && sed -i "s|^$k=.*|$k=$v|" "$f" || printf '%s=%s\n' "$k" "$v" >> "$f"
}

# Hostnames into api-platform.env.
for kv in \
  "APIP_AIW_DOMAIN=$HOST_WS:9643" \
  "APIP_AIW_CONTROL_PLANE_URL=https://$HOST_WS:9243" \
  "APIP_AIW_GATEWAY_CONTROLPLANE_HOST=$HOST_WS:9243" \
  "APIP_AP_SERVER_BASE_URL=https://$HOST_PORTAL:9543" \
  "APIP_AP_AUTH_LOCAL_PLATFORM_API_URL=https://$HOST_WS:9243" \
  "APIP_AP_AUTH_LOCAL_TLS_SKIP_VERIFY=false" ; do
  set_env api-platform.env "${kv%%=*}" "${kv#*=}"
done
chmod 600 api-platform.env

# Image digests and HOST_WS into the pack's .env, where compose substitutes
# them into docker-compose.override.yaml. versions.env stays the only place a
# digest is written by hand.
# shellcheck disable=SC1091
source "$STAGE/versions.env"
for k in IMG_PLATFORM_API IMG_AI_WORKSPACE IMG_API_PORTAL; do
  set_env .env "$k" "${!k}"
done
set_env .env HOST_WS "$HOST_WS"
set_env .env HOST_PORTAL "$HOST_PORTAL"

grep -E '^COMPOSE_|^IMG_|^HOST_' .env

sudo /etc/letsencrypt/renewal-hooks/deploy/deploy-certs.sh --no-recreate
docker compose up -d --force-recreate --wait --wait-timeout 180 || true
docker compose ps --format 'table {{.Service}}\t{{.Status}}'
