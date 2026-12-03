#!/usr/bin/env bash
# Applies the demo's gateway artifacts from demo/artifacts/.
# Run from your machine:  make artifacts
#
# The Platform API listens on 9243 and the security group does not open that
# port. This opens an SSH tunnel, reads the admin credentials out of Secrets
# Manager, applies every definition and closes the tunnel again.
#
# Rerunnable. Existing artifacts are updated in place so their IDs stay
# stable — Moesif's drill-through and any bookmarked Portal URLs depend on
# that, so never "fix" a bad artifact by deleting and recreating it.
#
#   scripts/apply-artifacts.sh             apply and deploy
#   scripts/apply-artifacts.sh --dry-run   show what would change
set -euo pipefail
cd "$(dirname "$0")/.." && source ./env.sh && source ./scripts/secret.sh

PORT=9243

echo "== credentials"
secret_has workspace-admin-password \
  || { echo "no ${SECRET_PREFIX}/workspace-admin-password in Secrets Manager" >&2; exit 1; }
ADMIN_USERNAME=$(secret_get workspace-admin-username 2>/dev/null || echo admin)
ADMIN_PASSWORD=$(secret_get workspace-admin-password)
export ADMIN_USERNAME ADMIN_PASSWORD

echo "== gateway"
GATEWAY_ID="${GATEWAY_ID:-$DEMO-gateway}"
echo "   $GATEWAY_ID"

echo "== tunnel to the Platform API"
scripts/ssh.sh open
VM_IP=$(aws ec2 describe-instances --filters "Name=tag:Name,Values=$DEMO-vm" \
  "Name=instance-state-name,Values=running" \
  --query 'Reservations[0].Instances[0].PublicIpAddress' --output text </dev/null)
PRIVATE_IP=$(ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -i "$SSH_KEY" \
  "$ADMIN@$VM_IP" 'hostname -I | awk "{print \$1}"' | tr -d '\r\n ')
[[ "$PRIVATE_IP" =~ ^10\.[0-9.]+$ ]] || { echo "unexpected private IP '$PRIVATE_IP'" >&2; exit 1; }

ssh -N -f -L "$PORT:localhost:$PORT" -o ExitOnForwardFailure=yes \
  -o BatchMode=yes -o StrictHostKeyChecking=accept-new \
  -i "$SSH_KEY" "$ADMIN@$VM_IP"
TUNNEL_PID=$(pgrep -f "$PORT:localhost:$PORT" | head -1)
# Close the tunnel however this exits. A tunnel left open is a quiet hole
# through the security group that nobody notices until it matters.
trap '[[ -n "${TUNNEL_PID:-}" ]] && kill "$TUNNEL_PID" 2>/dev/null || true' EXIT
echo "   open on localhost:$PORT (pid $TUNNEL_PID)"

echo "== apply"
python3 demo/artifacts/apply.py \
  --base "https://localhost:$PORT" \
  --private-ip "$PRIVATE_IP" \
  --gateway "$GATEWAY_ID" \
  "$@"
