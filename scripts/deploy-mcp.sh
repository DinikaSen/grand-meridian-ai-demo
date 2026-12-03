#!/usr/bin/env bash
# Deploys the four Meridian MCP servers onto the demo VM.
# Run from your machine:  make mcp
#
# They are the back ends the gateway's MCP proxies point at, so this runs
# before the proxies are created. Rerunnable: it rebuilds the image and
# replaces the container, which also throws away any demo state left in
# memory from the last run.
#
# The servers are published on the VM's private interface only. Nothing
# outside the VM can reach them; the gateway is the only route in, which is
# what lets the Stay server trust the identity it is handed.
set -euo pipefail
cd "$(dirname "$0")/.." && source ./env.sh

echo "== upload"
scripts/ssh.sh open
STAGE=$(mktemp -d); trap 'rm -rf "$STAGE"' EXIT
cp demo/mcp/*.py demo/mcp/Dockerfile demo/mcp/requirements.txt demo/mcp/.dockerignore \
   scripts/_mcp-remote.sh "$STAGE/"
# --no-same-owner because tar otherwise carries your local uid and mode across,
# leaving the staging directory unreadable to the account that builds the image.
tar czf - -C "$STAGE" . | scripts/ssh.sh \
  'rm -rf /opt/wso2/_stage-mcp && mkdir -p /opt/wso2/_stage-mcp && tar xzf - --no-same-owner --no-same-permissions -C /opt/wso2/_stage-mcp' 2>/dev/null

echo "== build and start on the VM"
# The private IP is read off the VM rather than assumed: it is baked into the
# container's allowed Host list and into the upstream URLs the MCP proxies
# will use, so a wrong value fails later and further away.
PRIVATE_IP=$(scripts/ssh.sh 'hostname -I | awk "{print \$1}"' 2>/dev/null | tr -d '\r\n ')
[[ "$PRIVATE_IP" =~ ^10\.[0-9.]+$ ]] || { echo "unexpected private IP '$PRIVATE_IP'" >&2; exit 1; }
echo "   private IP $PRIVATE_IP"

scripts/ssh.sh "PRIVATE_IP=$PRIVATE_IP bash /opt/wso2/_stage-mcp/_mcp-remote.sh" 2>&1 \
  | grep -v '^SSH open'

cat <<EOF

== upstream URLs for the MCP proxies

   Concierge      http://$PRIVATE_IP:8101/mcp
   Reservations   http://$PRIVATE_IP:8102/mcp
   Stay           http://$PRIVATE_IP:8103/mcp
   Events         http://$PRIVATE_IP:8104/mcp

EOF
