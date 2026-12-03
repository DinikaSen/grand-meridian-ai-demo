#!/usr/bin/env bash
# Start or stop the demo VM. A stopped instance costs nothing but its disk and
# its Elastic IP, which is the difference between a demo box you keep and one
# someone deletes when the bill arrives.
#
#   make stop          stop the instance
#   make start         start it again and wait for the services
#   scripts/power.sh status
#
# The Elastic IP stays associated across a stop/start, so DNS keeps working and
# certificates do not need reissuing. The containers come back by themselves
# because every service sets restart: unless-stopped.
set -euo pipefail
cd "$(dirname "$0")/.." && source ./env.sh

vm(){ aws ec2 describe-instances --filters "Name=tag:Name,Values=$DEMO-vm" \
        "Name=instance-state-name,Values=pending,running,stopping,stopped" \
        --query 'Reservations[0].Instances[0].InstanceId' --output text </dev/null; }

ID=$(vm)
[[ -n "$ID" && "$ID" != "None" ]] || { echo "no instance tagged $DEMO-vm" >&2; exit 1; }

case "${1:-status}" in
  stop)
    aws ec2 stop-instances --instance-ids "$ID" --query 'StoppingInstances[0].CurrentState.Name' --output text
    aws ec2 wait instance-stopped --instance-ids "$ID" && echo "stopped"
    ;;
  start)
    aws ec2 start-instances --instance-ids "$ID" --query 'StartingInstances[0].CurrentState.Name' --output text
    aws ec2 wait instance-running --instance-ids "$ID"
    echo "instance running; containers take about a minute to be ready"
    ;;
  status)
    aws ec2 describe-instances --instance-ids "$ID" \
      --query 'Reservations[0].Instances[0].{id:InstanceId,state:State.Name,type:InstanceType,ip:PublicIpAddress}' \
      --output table </dev/null
    ;;
  *) echo "usage: power.sh start|stop|status" >&2; exit 1 ;;
esac
