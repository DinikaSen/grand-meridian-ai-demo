#!/usr/bin/env bash
# Runs ON THE VM. Builds and starts the three sample apps.
# Driven by scripts/deploy-apps.sh — do not run this by hand.
#
# Expects the staged files in /opt/wso2/_stage-apps and HOST_GW, HOST_IDP and
# DEMO in the environment.
set -euo pipefail
: "${HOST_GW:?}" "${HOST_IDP:?}" "${DEMO:?}"

STAGE=/opt/wso2/_stage-apps
APPS=/opt/wso2/meridian-apps

mkdir -p "$APPS/certs"
rm -rf "$APPS/chat-agent" "$APPS/my-meridian" "$APPS/agents-chat"
cp -r "$STAGE/chat-agent" "$STAGE/my-meridian" "$STAGE/agents-chat" "$APPS/"
install -m 644 "$STAGE/docker-compose.yaml" "$APPS/docker-compose.yaml"
( umask 077
  install -m 600 "$STAGE/chat-agent.env"  "$APPS/chat-agent.env"
  install -m 600 "$STAGE/my-meridian.env" "$APPS/my-meridian.env"
  install -m 600 "$STAGE/agents-chat.env" "$APPS/agents-chat.env"
  { echo "COMPOSE_PROJECT_NAME=${DEMO}-apps"; echo "HOST_GW=$HOST_GW"; echo "HOST_IDP=$HOST_IDP"; } > "$APPS/.env" )

echo "== certificate"
# The updated hook also places the certificate for the apps, so a renewal
# reaches them too. --no-recreate: only place files here; compose starts them.
sudo install -m 755 -o root -g root "$STAGE/deploy-certs.sh" /etc/letsencrypt/renewal-hooks/deploy/deploy-certs.sh
sudo /etc/letsencrypt/renewal-hooks/deploy/deploy-certs.sh --no-recreate | grep -E "meridian-apps|notAfter" || true
[[ -r "$APPS/certs/cert.pem" ]] || { echo "certificate was not placed in $APPS/certs" >&2; exit 1; }

echo "== build and start"
cd "$APPS"
docker compose build -q
docker compose up -d --force-recreate
sleep 6
docker compose ps --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}'

echo "== health"
failed=0
for spec in "hotel-site:8445" "my-meridian:8446" "agents-chat:8447"; do
  name=${spec%%:*}; port=${spec##*:}
  body=""
  for _ in $(seq 1 15); do
    body=$(curl -s --max-time 8 --resolve "$HOST_GW:$port:127.0.0.1" "https://$HOST_GW:$port/health" || true)
    [[ "$body" == *'"ok":true'* ]] && break
    sleep 2
  done
  if [[ "$body" == *'"ok":true'* ]]; then
    echo "   ok    $name  https://$HOST_GW:$port"
  else
    echo "   FAIL  $name  https://$HOST_GW:$port  ${body:0:200}"
    failed=1
  fi
done
if (( failed )); then
  docker compose logs --tail 30
  exit 1
fi
