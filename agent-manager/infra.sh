#!/usr/bin/env bash
# Builds the AWS side of the Agent Manager deployment, next to the demo VM:
# a security group, one EC2 instance, an Elastic IP, the DNS records and the
# IAM user cert-manager uses to answer Let's Encrypt's DNS-01 challenge.
# Run from your machine:  make amp-infra
#
# Rerunnable — every step skips what already exists. Reuses the demo's VPC,
# subnet and SSH key pair, so run the main infra.sh first.
#
# Everything is named ${DEMO}-amp-* and tagged project=${DEMO},
# component=agent-manager.
#
# Port 22 is NOT opened here. `SSH_TARGET=amp scripts/ssh.sh` opens it for
# your current public IP only. The one public port is 443.
set -euo pipefail
cd "$(dirname "$0")/.." && source ./env.sh

N="$DEMO-amp"
TAGS="{Key=project,Value=$DEMO},{Key=component,Value=agent-manager},{Key=owner,Value=$TAG_OWNER},{Key=expiry,Value=$TAG_EXPIRY}"
q(){ local out; out=$(aws ec2 "$@" --output text 2>/dev/null || true); [[ "$out" == "None" ]] && out=""; echo "$out"; }
tagspec(){ echo "ResourceType=$1,Tags=[{Key=Name,Value=$2},$TAGS]"; }

echo "== network (reused from the demo VM)"
VPC=$(q describe-vpcs --filters "Name=tag:Name,Values=$DEMO-vpc" --query 'Vpcs[0].VpcId')
SUBNET=$(q describe-subnets --filters "Name=tag:Name,Values=$DEMO-subnet" --query 'Subnets[0].SubnetId')
[[ -n "$VPC" && -n "$SUBNET" ]] || { echo "no $DEMO-vpc / $DEMO-subnet — run infra.sh first" >&2; exit 1; }
echo "   $VPC $SUBNET"

echo "== security group"
SG=$(q describe-security-groups --filters "Name=tag:Name,Values=$N-sg" --query 'SecurityGroups[0].GroupId')
if [[ -z "$SG" ]]; then
  SG=$(aws ec2 create-security-group --group-name "$N-sg" --vpc-id "$VPC" \
       --description "$DEMO Agent Manager: HTTPS only" \
       --tag-specifications "$(tagspec security-group "$N-sg")" \
       --query 'GroupId' --output text)
fi
# 443 is everything: console, API, identity, traces, the gateway and deployed
# agents are all hostnames on the one listener. Certificates are issued over
# DNS-01, so port 80 is never needed.
aws ec2 authorize-security-group-ingress --group-id "$SG" --protocol tcp --port 443 \
  --cidr 0.0.0.0/0 >/dev/null 2>&1 || true
echo "   $SG"

echo "== instance"
VM=$(q describe-instances \
      --filters "Name=tag:Name,Values=$N-vm" "Name=instance-state-name,Values=pending,running,stopping,stopped" \
      --query 'Reservations[0].Instances[0].InstanceId')
if [[ -z "$VM" ]]; then
  AMI=$(aws ssm get-parameter \
        --name /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id \
        --query Parameter.Value --output text)
  echo "   ami $AMI"
  VM=$(aws ec2 run-instances --image-id "$AMI" --instance-type "$AMP_VM_TYPE" \
        --key-name "$DEMO-key" --subnet-id "$SUBNET" --security-group-ids "$SG" \
        --block-device-mappings "DeviceName=/dev/sda1,Ebs={VolumeSize=$AMP_VM_DISK_GB,VolumeType=gp3,DeleteOnTermination=true}" \
        --metadata-options "HttpTokens=required,HttpEndpoint=enabled" \
        --tag-specifications "$(tagspec instance "$N-vm")" "$(tagspec volume "$N-vm-root")" \
        --query 'Instances[0].InstanceId' --output text)
  echo "   waiting for $VM to run"
  aws ec2 wait instance-running --instance-ids "$VM"
fi
echo "   $VM"

echo "== elastic ip"
EIP=$(q describe-addresses --filters "Name=tag:Name,Values=$N-eip" --query 'Addresses[0].AllocationId')
if [[ -z "$EIP" ]]; then
  EIP=$(aws ec2 allocate-address --domain vpc \
        --tag-specifications "$(tagspec elastic-ip "$N-eip")" \
        --query 'AllocationId' --output text)
fi
aws ec2 associate-address --instance-id "$VM" --allocation-id "$EIP" >/dev/null
IP=$(aws ec2 describe-addresses --allocation-ids "$EIP" --query 'Addresses[0].PublicIp' --output text)
echo "   $IP"

echo "== dns"
# Three wildcards, because a wildcard covers one label only: per-environment
# identity providers sit directly under the base, deployed agents under
# agents., and per-environment gateways under gateway.
NAMES=("$AMP_DOMAIN" "*.$AMP_DOMAIN" "*.agents.$AMP_DOMAIN" "*.gateway.$AMP_DOMAIN")
CHANGES=""
for h in "${NAMES[@]}"; do
  CHANGES="$CHANGES{\"Action\":\"UPSERT\",\"ResourceRecordSet\":{\"Name\":\"$h\",\"Type\":\"A\",\"TTL\":60,\"ResourceRecords\":[{\"Value\":\"$IP\"}]}},"
done
aws route53 change-resource-record-sets --hosted-zone-id "$ROUTE53_ZONE_ID" \
  --change-batch "{\"Comment\":\"$N\",\"Changes\":[${CHANGES%,}]}" \
  --query 'ChangeInfo.Status' --output text
for h in "${NAMES[@]}"; do echo "   $h -> $IP"; done

echo "== iam user for cert-manager dns-01"
# cert-manager runs inside the cluster and the installer hands it an access
# key, so this is a user rather than the instance role the demo VM's certbot
# uses. The policy allows one thing: _acme-challenge TXT records under
# $AMP_DOMAIN in this one zone. The access key itself is created by
# agent-manager/deploy.sh and written only to the VM.
USER_NAME="$N-certmanager"
aws iam get-user --user-name "$USER_NAME" >/dev/null 2>&1 || \
  aws iam create-user --user-name "$USER_NAME" \
    --tags "Key=project,Value=$DEMO" "Key=component,Value=agent-manager" "Key=owner,Value=$TAG_OWNER" >/dev/null
aws iam put-user-policy --user-name "$USER_NAME" --policy-name "$N-dns01" \
  --policy-document "{
    \"Version\":\"2012-10-17\",
    \"Statement\":[
      {\"Effect\":\"Allow\",\"Action\":\"route53:GetChange\",\"Resource\":\"arn:aws:route53:::change/*\"},
      {\"Effect\":\"Allow\",\"Action\":\"route53:ListResourceRecordSets\",\"Resource\":\"arn:aws:route53:::hostedzone/${ROUTE53_ZONE_ID}\"},
      {\"Effect\":\"Allow\",
       \"Action\":\"route53:ChangeResourceRecordSets\",
       \"Resource\":\"arn:aws:route53:::hostedzone/${ROUTE53_ZONE_ID}\",
       \"Condition\":{
         \"ForAllValues:StringEquals\":{\"route53:ChangeResourceRecordSetsRecordTypes\":[\"TXT\"]},
         \"ForAllValues:StringLike\":{\"route53:ChangeResourceRecordSetsNormalizedRecordNames\":[\"_acme-challenge.$AMP_DOMAIN\",\"_acme-challenge.*.$AMP_DOMAIN\"]}}}
    ]}" >/dev/null
echo "   $USER_NAME"

cat <<SUMMARY

Agent Manager infrastructure ready.

  instance   $VM  ($AMP_VM_TYPE, ${AMP_VM_DISK_GB} GB)
  public IP  $IP
  domain     $AMP_DOMAIN

Next:  make amp-bootstrap && make amp
SUMMARY
