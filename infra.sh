#!/usr/bin/env bash
# Builds the AWS side of the demo: VPC, subnet, internet gateway, route table,
# security group, key pair, Elastic IP and one EC2 instance.
#
# Rerunnable — every step skips what already exists, so running it twice is
# safe and running it after a partial failure continues where it stopped.
#
# Port 22 is NOT opened here. scripts/ssh.sh opens it for your current public
# IP only, for as long as you are connected.
#
# Everything is named ${DEMO}-* and tagged project=${DEMO}, so `make destroy`
# can find all of it and nothing else.
set -euo pipefail
cd "$(dirname "$0")" && source ./env.sh && source ./scripts/secret.sh

VPC_CIDR=10.40.0.0/16
SUBNET_CIDR=10.40.1.0/24
TAGS="{Key=project,Value=$DEMO},{Key=component,Value=ai-demo},{Key=owner,Value=$TAG_OWNER},{Key=expiry,Value=$TAG_EXPIRY}"

# Returns the id, or empty string when nothing matches. AWS prints the string
# "None" for an empty query result, which is not falsy in bash — normalise it.
q(){ local out; out=$(aws ec2 "$@" --output text 2>/dev/null || true); [[ "$out" == "None" ]] && out=""; echo "$out"; }
tagspec(){ echo "ResourceType=$1,Tags=[{Key=Name,Value=$2},$TAGS]"; }

echo "== vpc"
VPC=$(q describe-vpcs --filters "Name=tag:Name,Values=$DEMO-vpc" --query 'Vpcs[0].VpcId')
if [[ -z "$VPC" ]]; then
  VPC=$(aws ec2 create-vpc --cidr-block $VPC_CIDR \
        --tag-specifications "$(tagspec vpc "$DEMO-vpc")" \
        --query 'Vpc.VpcId' --output text)
  # Needed for the instance to get a public DNS name; off by default on a new VPC.
  aws ec2 modify-vpc-attribute --vpc-id "$VPC" --enable-dns-hostnames
fi
echo "   $VPC"

echo "== subnet"
SUBNET=$(q describe-subnets --filters "Name=tag:Name,Values=$DEMO-subnet" --query 'Subnets[0].SubnetId')
if [[ -z "$SUBNET" ]]; then
  SUBNET=$(aws ec2 create-subnet --vpc-id "$VPC" --cidr-block $SUBNET_CIDR \
           --tag-specifications "$(tagspec subnet "$DEMO-subnet")" \
           --query 'Subnet.SubnetId' --output text)
fi
echo "   $SUBNET"

echo "== internet gateway"
IGW=$(q describe-internet-gateways --filters "Name=tag:Name,Values=$DEMO-igw" --query 'InternetGateways[0].InternetGatewayId')
if [[ -z "$IGW" ]]; then
  IGW=$(aws ec2 create-internet-gateway \
        --tag-specifications "$(tagspec internet-gateway "$DEMO-igw")" \
        --query 'InternetGateway.InternetGatewayId' --output text)
fi
# Attaching an already-attached gateway is an error, not a no-op.
aws ec2 attach-internet-gateway --internet-gateway-id "$IGW" --vpc-id "$VPC" 2>/dev/null || true
echo "   $IGW"

echo "== route table"
RTB=$(q describe-route-tables --filters "Name=tag:Name,Values=$DEMO-rtb" --query 'RouteTables[0].RouteTableId')
if [[ -z "$RTB" ]]; then
  RTB=$(aws ec2 create-route-table --vpc-id "$VPC" \
        --tag-specifications "$(tagspec route-table "$DEMO-rtb")" \
        --query 'RouteTable.RouteTableId' --output text)
fi
aws ec2 create-route --route-table-id "$RTB" --destination-cidr-block 0.0.0.0/0 \
  --gateway-id "$IGW" >/dev/null 2>&1 || true
aws ec2 associate-route-table --route-table-id "$RTB" --subnet-id "$SUBNET" >/dev/null 2>&1 || true
echo "   $RTB"

echo "== security group"
SG=$(q describe-security-groups --filters "Name=tag:Name,Values=$DEMO-sg" --query 'SecurityGroups[0].GroupId')
if [[ -z "$SG" ]]; then
  SG=$(aws ec2 create-security-group --group-name "$DEMO-sg" --vpc-id "$VPC" \
       --description "$DEMO AI demo: ACME, gateway, workspace, portal, identity" \
       --tag-specifications "$(tagspec security-group "$DEMO-sg")" \
       --query 'GroupId' --output text)
fi
# 80 is Let's Encrypt HTTP-01 only; nothing else listens on it.
# No port 80: certificates are issued over DNS-01, so nothing ever listens there.
# 8090 is ThunderID: the console is browsed directly, and MCP clients fetch its
# discovery document, so it has to be reachable from outside.
# 9243 (Platform API) stays CLOSED: every caller reaches it over the Docker
# bridge via extra_hosts, so it never needs to be exposed.
# 8445, 8446 and 8447 are the sample apps (the hotel site, My Meridian and the
# page that talks to the Agent Manager agents).
for p in 8443 9643 9543 8090 8445 8446 8447; do
  aws ec2 authorize-security-group-ingress --group-id "$SG" --protocol tcp --port $p \
    --cidr 0.0.0.0/0 >/dev/null 2>&1 || true
done
echo "   $SG"

echo "== ssh key"
if [[ ! -f "$SSH_KEY" ]]; then
  if secret_has vm-ssh-private-key; then
    ( umask 077; secret_get vm-ssh-private-key > "$SSH_KEY" )
  else
    ssh-keygen -t ed25519 -N "" -C "$DEMO-vm" -f "$SSH_KEY" -q
    secret_put vm-ssh-private-key < "$SSH_KEY"
  fi
fi
[[ -f "$SSH_KEY.pub" ]] || ssh-keygen -y -f "$SSH_KEY" > "$SSH_KEY.pub"
aws ec2 import-key-pair --key-name "$DEMO-key" \
  --public-key-material "fileb://$SSH_KEY.pub" >/dev/null 2>&1 || true
echo "   $DEMO-key"

echo "== iam role for certbot dns-01"
# Certbot runs on the instance and proves domain control by writing a TXT
# record. An instance role means no AWS credentials are ever written to disk.
#
# The policy grants exactly one thing: writing _acme-challenge TXT records in
# this one zone. It cannot touch the A records it sits beside, any other record
# type, or any other zone.
ROLE="$DEMO-instance-role"
if ! aws iam get-role --role-name "$ROLE" >/dev/null 2>&1; then
  aws iam create-role --role-name "$ROLE" --description "certbot dns-01 for $DEMO" \
    --assume-role-policy-document '{
      "Version":"2012-10-17",
      "Statement":[{"Effect":"Allow","Principal":{"Service":"ec2.amazonaws.com"},"Action":"sts:AssumeRole"}]}' \
    --tags "Key=project,Value=$DEMO" >/dev/null
fi
aws iam put-role-policy --role-name "$ROLE" --policy-name "$DEMO-certbot-route53" \
  --policy-document "{
    \"Version\":\"2012-10-17\",
    \"Statement\":[
      {\"Effect\":\"Allow\",\"Action\":\"route53:GetChange\",\"Resource\":\"arn:aws:route53:::change/*\"},
      {\"Effect\":\"Allow\",\"Action\":\"route53:ListHostedZones\",\"Resource\":\"*\"},
      {\"Effect\":\"Allow\",
       \"Action\":\"route53:ChangeResourceRecordSets\",
       \"Resource\":\"arn:aws:route53:::hostedzone/${ROUTE53_ZONE_ID}\",
       \"Condition\":{
         \"ForAllValues:StringEquals\":{\"route53:ChangeResourceRecordSetsRecordTypes\":[\"TXT\"]},
         \"ForAllValues:StringLike\":{\"route53:ChangeResourceRecordSetsNormalizedRecordNames\":[\"_acme-challenge.*\"]}}}
    ]}" >/dev/null
aws iam create-instance-profile --instance-profile-name "$ROLE" >/dev/null 2>&1 || true
aws iam add-role-to-instance-profile --instance-profile-name "$ROLE" --role-name "$ROLE" >/dev/null 2>&1 || true
echo "   $ROLE"

echo "== instance"
VM=$(q describe-instances \
      --filters "Name=tag:Name,Values=$DEMO-vm" "Name=instance-state-name,Values=pending,running,stopping,stopped" \
      --query 'Reservations[0].Instances[0].InstanceId')
if [[ -z "$VM" ]]; then
  # Canonical publishes the current Ubuntu 24.04 AMI per region in SSM, so the
  # id is never hardcoded and never goes stale.
  AMI=$(aws ssm get-parameter \
        --name /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id \
        --query Parameter.Value --output text)
  echo "   ami $AMI"
  # IAM is eventually consistent: an instance profile created moments ago is
  # often not yet visible to RunInstances, which rejects it as "invalid" rather
  # than "not found". Retry rather than fail — it usually clears in seconds.
  VM=""
  for attempt in $(seq 1 10); do
    VM=$(aws ec2 run-instances --image-id "$AMI" --instance-type "$VM_TYPE" \
          --key-name "$DEMO-key" --subnet-id "$SUBNET" --security-group-ids "$SG" \
          --iam-instance-profile "Name=$ROLE" \
          --block-device-mappings "DeviceName=/dev/sda1,Ebs={VolumeSize=$VM_DISK_GB,VolumeType=gp3,DeleteOnTermination=true}" \
          --tag-specifications "$(tagspec instance "$DEMO-vm")" "$(tagspec volume "$DEMO-vm-root")" \
          --query 'Instances[0].InstanceId' --output text 2>/dev/null) && [[ -n "$VM" ]] && break
    echo "   instance profile not visible to EC2 yet (attempt $attempt); waiting"
    sleep 10
  done
  [[ -n "$VM" ]] || { echo "run-instances failed after 10 attempts" >&2; exit 1; }
  echo "   waiting for $VM to run"
  aws ec2 wait instance-running --instance-ids "$VM"
fi
echo "   $VM"

echo "== elastic ip"
EIP=$(q describe-addresses --filters "Name=tag:Name,Values=$DEMO-eip" --query 'Addresses[0].AllocationId')
if [[ -z "$EIP" ]]; then
  EIP=$(aws ec2 allocate-address --domain vpc \
        --tag-specifications "$(tagspec elastic-ip "$DEMO-eip")" \
        --query 'AllocationId' --output text)
fi
aws ec2 associate-address --instance-id "$VM" --allocation-id "$EIP" >/dev/null
IP=$(aws ec2 describe-addresses --allocation-ids "$EIP" --query 'Addresses[0].PublicIp' --output text)

echo "== dns"
if [[ -n "${ROUTE53_ZONE_ID:-}" ]]; then
  # UPSERT, so re-running after the IP changes just corrects the records.
  CHANGES=""
  for h in "$HOST_PORTAL" "$HOST_WS" "$HOST_GW" "$HOST_IDP" "$HOST_AGENTS_CHAT"; do
    CHANGES="$CHANGES{\"Action\":\"UPSERT\",\"ResourceRecordSet\":{\"Name\":\"$h\",\"Type\":\"A\",\"TTL\":60,\"ResourceRecords\":[{\"Value\":\"$IP\"}]}},"
  done
  aws route53 change-resource-record-sets --hosted-zone-id "$ROUTE53_ZONE_ID" \
    --change-batch "{\"Comment\":\"$DEMO\",\"Changes\":[${CHANGES%,}]}" \
    --query 'ChangeInfo.Status' --output text
  for h in "$HOST_PORTAL" "$HOST_WS" "$HOST_GW" "$HOST_IDP" "$HOST_AGENTS_CHAT"; do echo "   $h -> $IP"; done
else
  echo "   ROUTE53_ZONE_ID not set in env.sh — create these A records yourself:"
  for h in "$HOST_PORTAL" "$HOST_WS" "$HOST_GW" "$HOST_IDP" "$HOST_AGENTS_CHAT"; do echo "     $h -> $IP"; done
fi

cat <<SUMMARY

Infrastructure ready.

  instance   $VM  ($VM_TYPE)
  public IP  $IP

Next:  make bootstrap
SUMMARY
