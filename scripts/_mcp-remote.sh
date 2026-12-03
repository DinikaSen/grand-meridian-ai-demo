#!/usr/bin/env bash
# Runs ON THE VM. Builds and starts the four Meridian MCP servers.
# Driven by scripts/deploy-mcp.sh — do not run this by hand.
#
# Expects the source staged in /opt/wso2/_stage-mcp and PRIVATE_IP in the
# environment.
set -euo pipefail

STAGE=/opt/wso2/_stage-mcp
IMAGE=meridian-mcp:latest
NAME=meridian-mcp
: "${PRIVATE_IP:?PRIVATE_IP must be set}"

PORTS=(8101 8102 8103 8104)
NAMES=(concierge reservations stay events)

cd "$STAGE"

# The MCP SDK's DNS-rebinding protection rejects any request whose Host header
# it was not told to expect, and the gateway and a local probe do not agree on
# what to send: one uses host:port, the other the bare host. List every form.
HOSTS="localhost,127.0.0.1,$PRIVATE_IP"
for p in "${PORTS[@]}"; do
  HOSTS="$HOSTS,$PRIVATE_IP:$p,localhost:$p,127.0.0.1:$p"
done

echo "== build $IMAGE"
sudo docker build -q -t "$IMAGE" . >/dev/null
echo "   built"

echo "== (re)start $NAME"
sudo docker rm -f "$NAME" >/dev/null 2>&1 || true

# Published on the private interface only. The security group does not open
# these ports, but binding to the private IP rather than 0.0.0.0 means a future
# change to the security group cannot accidentally expose them.
PUBLISH=()
for p in "${PORTS[@]}"; do PUBLISH+=(-p "$PRIVATE_IP:$p:$p"); done

sudo docker run -d --name "$NAME" --restart unless-stopped \
  "${PUBLISH[@]}" \
  -e "PUBLIC_HOST=$HOSTS" \
  -e PUBLIC_SCHEME=http \
  "$IMAGE" >/dev/null
echo "   started"

echo "== probe"
# A real MCP initialize, not a TCP check: a listening socket proves only that
# uvicorn bound the port, not that the server behind it answers.
probe(){
  curl -s -o /dev/null -w '%{http_code}' --max-time 8 \
    -X POST "http://$PRIVATE_IP:$1/mcp" \
    -H 'Content-Type: application/json' \
    -H 'Accept: application/json, text/event-stream' \
    -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"deploy-probe","version":"1"}}}'
}

failed=0
for i in "${!PORTS[@]}"; do
  port="${PORTS[$i]}"; name="${NAMES[$i]}"
  code=""
  for _ in $(seq 1 20); do
    code=$(probe "$port" || true)
    [[ "$code" == "200" ]] && break
    sleep 1
  done
  if [[ "$code" == "200" ]]; then
    printf '   ok    %-13s http://%s:%s/mcp\n' "$name" "$PRIVATE_IP" "$port"
  else
    printf '   FAIL  %-13s http://%s:%s/mcp (http %s)\n' "$name" "$PRIVATE_IP" "$port" "${code:-no response}"
    failed=1
  fi
done

if (( failed )); then
  echo
  echo "== container log"
  sudo docker logs --tail 40 "$NAME" 2>&1 || true
  exit 1
fi
