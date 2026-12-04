#!/usr/bin/env bash
# SSH to the demo VM. Port 22 is closed in the security group by default; this
# opens it for your current public IP only.
#
#   scripts/ssh.sh                open 22 for your IP and log in
#   scripts/ssh.sh <command>      open 22 for your IP and run one command
#   scripts/ssh.sh open | close   only change the rule (close when you finish)
#
# Your IP changes when you change network, so just run it again — the rule is
# rewritten each time.
#
# SSH_TARGET picks the VM: unset is the main demo VM ($DEMO-vm behind $DEMO-sg),
# SSH_TARGET=amp is the Agent Manager VM ($DEMO-amp-vm behind $DEMO-amp-sg).
set -euo pipefail
cd "$(dirname "$0")/.." && source ./env.sh
T="$DEMO${SSH_TARGET:+-$SSH_TARGET}"

# The AWS CLI reads stdin when it is not a terminal, which would swallow
# anything piped into this script for the remote command. Every aws call below
# therefore reads from /dev/null.
sg_id(){
  aws ec2 describe-security-groups --filters "Name=tag:Name,Values=$T-sg" \
    --query 'SecurityGroups[0].GroupId' --output text </dev/null
}
vm_ip(){
  aws ec2 describe-instances --filters "Name=tag:Name,Values=$T-vm" \
    "Name=instance-state-name,Values=running" \
    --query 'Reservations[0].Instances[0].PublicIpAddress' --output text </dev/null
}

open_rule(){
  local myip sg
  myip=$(curl -s https://api.ipify.org </dev/null)
  [[ "$myip" =~ ^[0-9.]+$ ]] || { echo "could not determine your public IP" >&2; exit 1; }
  sg=$(sg_id)
  # Revoke any previous admin rule first: the old one is for an address you may
  # no longer hold, and leaving them to accumulate is how a demo box ends up
  # reachable from a coffee shop you visited in March.
  for cidr in $(aws ec2 describe-security-groups --group-ids "$sg" \
        --query "SecurityGroups[0].IpPermissions[?FromPort==\`22\`].IpRanges[].CidrIp" \
        --output text </dev/null); do
    [[ "$cidr" == "$myip/32" ]] && continue
    aws ec2 revoke-security-group-ingress --group-id "$sg" --protocol tcp --port 22 \
      --cidr "$cidr" >/dev/null 2>&1 </dev/null || true
  done
  aws ec2 authorize-security-group-ingress --group-id "$sg" --protocol tcp --port 22 \
    --cidr "$myip/32" >/dev/null 2>&1 </dev/null || true
  echo "SSH open for $myip" >&2
}

close_rule(){
  local sg; sg=$(sg_id)
  for cidr in $(aws ec2 describe-security-groups --group-ids "$sg" \
        --query "SecurityGroups[0].IpPermissions[?FromPort==\`22\`].IpRanges[].CidrIp" \
        --output text </dev/null); do
    aws ec2 revoke-security-group-ingress --group-id "$sg" --protocol tcp --port 22 \
      --cidr "$cidr" >/dev/null 2>&1 </dev/null || true
  done
  echo "SSH closed" >&2
}

fetch_key(){
  [[ -f "$SSH_KEY" ]] && return
  source ./scripts/secret.sh
  ( umask 077; secret_get vm-ssh-private-key > "$SSH_KEY" )
}

case "${1:-}" in
  close) close_rule ;;
  open)  open_rule ;;
  *)     fetch_key; open_rule
         exec ssh -i "$SSH_KEY" -o StrictHostKeyChecking=accept-new \
              -o ConnectTimeout=20 "$ADMIN@$(vm_ip)" "$@" ;;
esac
