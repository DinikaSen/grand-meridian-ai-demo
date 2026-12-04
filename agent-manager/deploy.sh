#!/usr/bin/env bash
# Installs WSO2 Agent Manager on its VM. Run from your machine:
#   make amp-dry     resolve the version and render what would be installed
#   make amp         install (15 to 20 minutes; the log is /opt/amp/install.log)
#
# Uses the release's own custom-domain VM installer (deployments/vm/
# install-advanced.sh in the bundle): a k3d cluster on the VM, one HTTPS
# listener on 443, and a Let's Encrypt wildcard certificate that cert-manager
# issues and renews over DNS-01.
#
# Secrets:
#   registry-username / registry-password   read from Secrets Manager, written
#       to /opt/amp/registry.env on the VM
#   the Route 53 access key for $DEMO-amp-certmanager   created here the first
#       time and written straight to /opt/amp/route53.env on the VM; it is
#       never stored anywhere else
set -euo pipefail
cd "$(dirname "$0")/.." && source ./env.sh && source ./versions.env && source ./scripts/secret.sh
MODE="${1:-install}"
export SSH_TARGET=amp
vm(){ scripts/ssh.sh "$@" 2> >(grep -v '^SSH open' >&2); }

for s in registry-username registry-password; do
  secret_has "$s" || { echo "no ${SECRET_PREFIX}/$s in Secrets Manager" >&2; exit 1; }
done

echo "== release bundle $AMP_RELEASE"
STAGE=$(mktemp -d); trap 'rm -rf "$STAGE"' EXIT
curl -fsSL -o "$STAGE/bundle.tar.gz" \
  "https://github.com/wso2/agent-manager/releases/download/amp/v$AMP_RELEASE/wso2-agent-manager-$AMP_RELEASE.tar.gz"
echo "$AMP_BUNDLE_SHA256  $STAGE/bundle.tar.gz" | shasum -a 256 -c - >/dev/null \
  || { echo "bundle checksum does not match versions.env" >&2; exit 1; }
scripts/ssh.sh open
vm 'sudo rm -rf /opt/amp/bundle && sudo mkdir -p /opt/amp/bundle && sudo tar xzf - --no-same-owner --warning=no-unknown-keyword -C /opt/amp/bundle' < "$STAGE/bundle.tar.gz"
vm 'sudo tee /opt/amp/_remote-install.sh >/dev/null' < agent-manager/_remote-install.sh

echo "== registry credentials"
# Single quotes around the username: registry robot accounts contain a '$'.
{ printf "AMP_REGISTRY_USERNAME='%s'\n" "$(secret_get registry-username)"
  printf "AMP_REGISTRY_PASSWORD='%s'\n" "$(secret_get registry-password)"
} | vm 'sudo sh -c "umask 077; cat > /opt/amp/registry.env"'

echo "== route 53 key"
if vm 'sudo test -s /opt/amp/route53.env'; then
  echo "   already on the VM"
else
  aws iam create-access-key --user-name "$DEMO-amp-certmanager" \
      --query 'AccessKey.[AccessKeyId,SecretAccessKey]' --output text </dev/null \
    | awk '{printf "AWS_ACCESS_KEY_ID=%s\nAWS_SECRET_ACCESS_KEY=%s\n",$1,$2}' \
    | vm 'sudo sh -c "umask 077; cat > /opt/amp/route53.env"'
  echo "   created and written to the VM"
fi

ENVS="AMP_PROJECT=$AMP_PROJECT AMP_RELEASE=$AMP_RELEASE AMP_DOMAIN=$AMP_DOMAIN ACME_EMAIL=$ACME_EMAIL AWS_REGION=$AWS_REGION ROUTE53_ZONE_ID=$ROUTE53_ZONE_ID AMP_VERSION=${AMP_VERSION:-}"
case "$MODE" in
  dry-run)
    vm "sudo env $ENVS bash /opt/amp/_remote-install.sh dry-run" ;;
  install)
    # Detached, so a dropped SSH connection does not kill a 20-minute install.
    vm "sudo sh -c 'nohup env $ENVS bash /opt/amp/_remote-install.sh install > /opt/amp/install.log 2>&1 &'"
    echo "== install started; follow it with:"
    echo "   SSH_TARGET=amp scripts/ssh.sh 'sudo tail -f /opt/amp/install.log'" ;;
  *) echo "usage: $0 [dry-run|install]" >&2; exit 1 ;;
esac
