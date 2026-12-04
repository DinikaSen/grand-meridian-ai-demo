#!/usr/bin/env bash
# Issues one Let's Encrypt certificate covering all five demo hostnames, and
# installs the deploy hook so renewals reach the containers.
#
#   make certs
#
# DNS-01 over Route 53, answered by certbot on the instance using the instance
# role infra.sh created. That role can write _acme-challenge TXT records in one
# zone and nothing else, so no AWS credentials exist on the box.
#
# DNS-01 means the names do not have to resolve before issuance — unlike
# HTTP-01 — so a missing A record here is a warning, not a failure. The demo
# still needs them to be reachable.
set -euo pipefail
cd "$(dirname "$0")/.." && source ./env.sh && source ./versions.env

CERT_NAME="$DEMO"
HOSTS=("$HOST_PORTAL" "$HOST_WS" "$HOST_GW" "$HOST_IDP" "$HOST_AGENTS_CHAT")

echo "== dns (informational: DNS-01 does not require these)"
IP=$(aws ec2 describe-instances --filters "Name=tag:Name,Values=$DEMO-vm" \
      "Name=instance-state-name,Values=running" \
      --query 'Reservations[0].Instances[0].PublicIpAddress' --output text </dev/null)
for h in "${HOSTS[@]}"; do
  got=$(dig +short "$h" | tail -1)
  if [[ "$got" == "$IP" ]]; then echo "   $h -> $IP"
  else echo "   WARNING: $h resolves to '${got:-nothing}', expected $IP"; fi
done

echo "== writing /opt/wso2/demo.env on the VM"
# deploy-certs.sh runs as a certbot hook, as root, with no access to this
# repository — so the values it needs are written beside it on the VM.
scripts/ssh.sh "sudo tee /opt/wso2/demo.env >/dev/null <<EOT
CERT_NAME=$CERT_NAME
WS_DIR=$WS_DIR
GW_DIR=$GW_DIR
IDP_DIR=/opt/wso2/thunderid
IDP_PROJECT=${DEMO}-thunderid
OWNER=$ADMIN
EOT
sudo chmod 644 /opt/wso2/demo.env"

echo "== installing the renewal deploy hook"
scripts/ssh.sh "sudo tee /etc/letsencrypt/renewal-hooks/deploy/deploy-certs.sh >/dev/null" \
  < scripts/deploy-certs.sh
scripts/ssh.sh "sudo chmod 755 /etc/letsencrypt/renewal-hooks/deploy/deploy-certs.sh"

echo "== certbot (dns-01 via route53)"
DOMAIN_ARGS=""
for h in "${HOSTS[@]}"; do DOMAIN_ARGS="$DOMAIN_ARGS -d $h"; done
# Route 53 propagation is handled by the plugin; the old tuning flag is deprecated.

scripts/ssh.sh "sudo certbot certonly --dns-route53 \
  --non-interactive --agree-tos --cert-name $CERT_NAME -m $ACME_EMAIL \
  $DOMAIN_ARGS --keep-until-expiring --expand"

scripts/ssh.sh "sudo openssl x509 -noout -subject -ext subjectAltName -enddate \
  -in /etc/letsencrypt/live/$CERT_NAME/fullchain.pem"

echo
echo "Certificates ready. certbot.timer renews them, and the deploy hook places"
echo "the renewed pair into every stack automatically."
