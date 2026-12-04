#!/usr/bin/env bash
# Deploys ThunderID, the identity provider whose tokens the gateway accepts.
# Run from your machine:  make thunderid
#
# Deploy this BEFORE the gateway: the gateway's key-manager configuration needs
# ThunderID's issuer and JWKS URI, and this script reads them out of the live
# discovery document rather than assuming them.
set -euo pipefail
cd "$(dirname "$0")/.." && source ./env.sh && source ./versions.env && source ./scripts/secret.sh

echo "== admin password (Secrets Manager ${SECRET_PREFIX}/thunderid-admin-password)"
# ThunderID's setup.sh generates a password and prints it exactly once, storing
# it nowhere. --admin-password makes it ours instead, so it is recoverable.
if secret_has thunderid-admin-password; then
  echo "   already stored"
else
  secret_ensure_password thunderid-admin-password
  echo "   generated and stored"
fi

echo "== upload"
scripts/ssh.sh open
STAGE=$(mktemp -d); trap 'rm -rf "$STAGE"' EXIT
cp thunderid/docker-compose.yaml thunderid/defaultResourceServer.yaml thunderid/*.template versions.env \
   scripts/_thunderid-remote.sh "$STAGE/"
tar czf - -C "$STAGE" . | scripts/ssh.sh \
  'rm -rf /opt/wso2/_stage-idp && mkdir -p /opt/wso2/_stage-idp && tar xzf - -C /opt/wso2/_stage-idp' 2>/dev/null

echo "== deploy on the VM"
secret_get thunderid-admin-password \
  | scripts/ssh.sh "HOST_IDP=$HOST_IDP DEMO=$DEMO bash /opt/wso2/_stage-idp/_thunderid-remote.sh" 2>&1 \
  | grep -v '^SSH open'

echo
echo "== discovery document"
# Read the issuer rather than inferring it. ThunderID's issuer is the bare base
# URL, NOT its token endpoint — identity providers differ on this, and jwt-auth
# compares the token's iss claim against the configured value, so guessing
# wrong produces 401s on every request with nothing explaining why.
DISC=$(curl -s --max-time 15 "https://$HOST_IDP:8090/.well-known/openid-configuration")
ISSUER=$(echo "$DISC" | python3 -c 'import sys,json;print(json.load(sys.stdin)["issuer"])')
JWKS=$(echo   "$DISC" | python3 -c 'import sys,json;print(json.load(sys.stdin)["jwks_uri"])')
echo "   issuer    $ISSUER"
echo "   jwks_uri  $JWKS"

cat <<SUMMARY

ThunderID   https://$HOST_IDP:8090
Console     https://$HOST_IDP:8090/console
Login       admin / (scripts/secret.sh get thunderid-admin-password)

The gateway deployment reads these same two values from the discovery
document, so there is nothing to copy by hand.
SUMMARY
