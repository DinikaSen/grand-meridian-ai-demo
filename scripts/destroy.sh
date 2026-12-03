#!/usr/bin/env bash
# Tears down everything infra.sh created, in dependency order.
#
# THIS IS IRREVERSIBLE. It terminates the instance and deletes its root volume,
# so every gateway artifact, API definition, subscription and analytics key on
# that box is gone. The Secrets Manager entries are deliberately NOT deleted —
# they hold the key backups that make a rebuild possible, and they cost
# nothing. Remove them by hand if you really mean to.
#
# You must type the deployment name to confirm. There is no --force flag, on
# purpose.
set -euo pipefail
cd "$(dirname "$0")/.." && source ./env.sh

cat <<WARNING

About to permanently delete, in region $AWS_REGION:

  EC2 instance   $DEMO-vm          (and its root volume)
  Elastic IP     $DEMO-eip
  Security group $DEMO-sg
  Subnet         $DEMO-subnet
  Route table    $DEMO-rtb
  Gateway        $DEMO-igw
  VPC            $DEMO-vpc
  Key pair       $DEMO-key
  IAM role       $DEMO-instance-role (+ instance profile and inline policy)
  DNS A records  $HOST_PORTAL, $HOST_WS, $HOST_GW, $HOST_IDP

Secrets under $SECRET_PREFIX/ are KEPT (they include the key backups).

WARNING
read -rp "Type the deployment name ($DEMO) to confirm: " confirm
[[ "$confirm" == "$DEMO" ]] || { echo "not confirmed; nothing deleted"; exit 1; }

q(){ local o; o=$(aws ec2 "$@" --output text 2>/dev/null || true); [[ "$o" == "None" ]] && o=""; echo "$o"; }

VM=$(q describe-instances --filters "Name=tag:Name,Values=$DEMO-vm" \
      "Name=instance-state-name,Values=pending,running,stopping,stopped" \
      --query 'Reservations[0].Instances[0].InstanceId')
if [[ -n "$VM" ]]; then
  echo "terminating $VM"
  aws ec2 terminate-instances --instance-ids "$VM" >/dev/null
  aws ec2 wait instance-terminated --instance-ids "$VM"
fi

EIP=$(q describe-addresses --filters "Name=tag:Name,Values=$DEMO-eip" --query 'Addresses[0].AllocationId')
[[ -n "$EIP" ]] && { echo "releasing elastic ip"; aws ec2 release-address --allocation-id "$EIP" || true; }

aws ec2 delete-key-pair --key-name "$DEMO-key" >/dev/null 2>&1 || true

if [[ -n "${ROUTE53_ZONE_ID:-}" ]]; then
  echo "deleting dns records"
  for h in "$HOST_PORTAL" "$HOST_WS" "$HOST_GW" "$HOST_IDP"; do
    # DELETE needs the record's exact current value, so read it back first.
    v=$(aws route53 list-resource-record-sets --hosted-zone-id "$ROUTE53_ZONE_ID" \
          --query "ResourceRecordSets[?Name=='$h.'&&Type=='A'].ResourceRecords[0].Value" \
          --output text 2>/dev/null | head -1)
    [[ -z "$v" || "$v" == "None" ]] && continue
    aws route53 change-resource-record-sets --hosted-zone-id "$ROUTE53_ZONE_ID" \
      --change-batch "{\"Changes\":[{\"Action\":\"DELETE\",\"ResourceRecordSet\":{\"Name\":\"$h\",\"Type\":\"A\",\"TTL\":60,\"ResourceRecords\":[{\"Value\":\"$v\"}]}}]}" \
      >/dev/null 2>&1 && echo "  $h"
  done
fi

echo "deleting iam role"
ROLE="$DEMO-instance-role"
aws iam remove-role-from-instance-profile --instance-profile-name "$ROLE" --role-name "$ROLE" 2>/dev/null || true
aws iam delete-instance-profile --instance-profile-name "$ROLE" 2>/dev/null || true
aws iam delete-role-policy --role-name "$ROLE" --policy-name "$DEMO-certbot-route53" 2>/dev/null || true
aws iam delete-role --role-name "$ROLE" 2>/dev/null || true

SG=$(q describe-security-groups --filters "Name=tag:Name,Values=$DEMO-sg" --query 'SecurityGroups[0].GroupId')
[[ -n "$SG" ]] && { echo "deleting security group"; aws ec2 delete-security-group --group-id "$SG" || true; }

SUBNET=$(q describe-subnets --filters "Name=tag:Name,Values=$DEMO-subnet" --query 'Subnets[0].SubnetId')
[[ -n "$SUBNET" ]] && { echo "deleting subnet"; aws ec2 delete-subnet --subnet-id "$SUBNET" || true; }

VPC=$(q describe-vpcs --filters "Name=tag:Name,Values=$DEMO-vpc" --query 'Vpcs[0].VpcId')
IGW=$(q describe-internet-gateways --filters "Name=tag:Name,Values=$DEMO-igw" --query 'InternetGateways[0].InternetGatewayId')
if [[ -n "$IGW" ]]; then
  echo "detaching and deleting internet gateway"
  [[ -n "$VPC" ]] && aws ec2 detach-internet-gateway --internet-gateway-id "$IGW" --vpc-id "$VPC" 2>/dev/null || true
  aws ec2 delete-internet-gateway --internet-gateway-id "$IGW" || true
fi

RTB=$(q describe-route-tables --filters "Name=tag:Name,Values=$DEMO-rtb" --query 'RouteTables[0].RouteTableId')
[[ -n "$RTB" ]] && { echo "deleting route table"; aws ec2 delete-route-table --route-table-id "$RTB" || true; }

[[ -n "$VPC" ]] && { echo "deleting vpc"; aws ec2 delete-vpc --vpc-id "$VPC" || true; }

echo "done. Secrets under $SECRET_PREFIX/ were left in place."
