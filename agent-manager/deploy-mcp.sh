#!/usr/bin/env bash
# Runs the Meridian Concierge and Reservations MCP servers on the Agent Manager
# VM, as the upstreams of its two MCP proxies. Run from your machine:
#   make amp-mcp
#
# Same image as the demo VM (demo/mcp), a second copy. Agent Manager refuses a
# proxy upstream that resolves to a private address, so the upstream is this
# VM's own Elastic IP, and the security group admits ports 8101-8102 from that
# one address only: traffic from the cluster to the VM's Elastic IP leaves and
# re-enters through the internet gateway, so it arrives with the Elastic IP as
# its source. Nothing else on the internet can reach the servers.
#
#   http://<elastic-ip>:8101/mcp   meridian-concierge
#   http://<elastic-ip>:8102/mcp   meridian-reservations
set -euo pipefail
cd "$(dirname "$0")/.." && source ./env.sh
export SSH_TARGET=amp
N="$DEMO-amp"

SG=$(aws ec2 describe-security-groups --filters "Name=tag:Name,Values=$N-sg" --query 'SecurityGroups[0].GroupId' --output text </dev/null)
read -r EIP PRIV < <(aws ec2 describe-instances --filters "Name=tag:Name,Values=$N-vm" "Name=instance-state-name,Values=running" \
  --query 'Reservations[0].Instances[0].[PublicIpAddress,PrivateIpAddress]' --output text </dev/null)
[[ "$EIP" =~ ^[0-9.]+$ ]] || { echo "no running $N-vm" >&2; exit 1; }

echo "== security group: 8101-8102 from $EIP only"
aws ec2 authorize-security-group-ingress --group-id "$SG" --protocol tcp --port 8101-8102 \
  --cidr "$EIP/32" >/dev/null 2>&1 </dev/null || true

echo "== upload and start"
tar czf - -C demo/mcp --exclude __pycache__ --exclude README.md . \
  | scripts/ssh.sh 'rm -rf ~/meridian-mcp && mkdir -p ~/meridian-mcp && tar xzf - --no-same-owner -C ~/meridian-mcp' 2>/dev/null
# The MCP SDK rejects a Host header it was not told to expect. The proxy sends
# the Elastic IP, with or without the port; a local probe sends the private one.
HOSTS="localhost,127.0.0.1,$EIP,$PRIV"
for p in 8101 8102; do HOSTS="$HOSTS,$EIP:$p,$PRIV:$p,localhost:$p"; done
scripts/ssh.sh "set -e; cd ~/meridian-mcp
  sudo docker build -q -t meridian-mcp:latest . >/dev/null
  sudo docker rm -f meridian-mcp >/dev/null 2>&1 || true
  sudo docker run -d --name meridian-mcp --restart unless-stopped \
    -p $PRIV:8101:8101 -p $PRIV:8102:8102 \
    -e 'PUBLIC_HOST=$HOSTS' -e PUBLIC_SCHEME=http meridian-mcp:latest >/dev/null
  sleep 4
  for p in 8101 8102; do
    printf '   %s via elastic ip: ' \$p
    curl -s -o /dev/null -w '%{http_code}\n' --max-time 10 -X POST http://$EIP:\$p/mcp \
      -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
      -d '{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"initialize\",\"params\":{\"protocolVersion\":\"2025-06-18\",\"capabilities\":{},\"clientInfo\":{\"name\":\"deploy-probe\",\"version\":\"1\"}}}'
  done" 2>&1 | grep -v '^SSH open'

echo "== from outside (must not connect)"
for p in 8101 8102; do printf '   %s: ' $p; curl -s -o /dev/null -w '%{http_code}\n' --max-time 6 "http://$EIP:$p/mcp" || true; done
cat <<DONE

Upstreams for the two MCP proxies in the Agent Manager console:
   Meridian Concierge      http://$EIP:8101/mcp
   Meridian Reservations   http://$EIP:8102/mcp
DONE
