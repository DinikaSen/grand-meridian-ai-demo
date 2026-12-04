#!/usr/bin/env bash
# Runs ON THE AGENT MANAGER VM, as root. Driven by agent-manager/deploy.sh —
# do not run this by hand.
#
#   _remote-install.sh dry-run   resolve the version, write the config, render only
#   _remote-install.sh install   the same, then install (15 to 20 minutes)
#
# Expects in /opt/amp:
#   bundle/          the unpacked release bundle
#   registry.env     AMP_REGISTRY_USERNAME / AMP_REGISTRY_PASSWORD   (mode 600)
#   route53.env      AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY       (mode 600)
# and in the environment: AMP_PROJECT AMP_RELEASE AMP_DOMAIN ACME_EMAIL
# AWS_REGION ROUTE53_ZONE_ID, optionally AMP_VERSION to pin an update.
set -euo pipefail
MODE="${1:?dry-run or install}"
: "${AMP_PROJECT:?}" "${AMP_RELEASE:?}" "${AMP_DOMAIN:?}" "${ACME_EMAIL:?}" "${AWS_REGION:?}" "${ROUTE53_ZONE_ID:?}"
cd /opt/amp
REG="registry.wso2.com/$AMP_PROJECT/sts"

set -a; source ./registry.env; set +a
export HELM_REGISTRY_CONFIG=/opt/amp/helm-registry.json
printf '%s' "$AMP_REGISTRY_PASSWORD" | helm registry login registry.wso2.com \
  --username "$AMP_REGISTRY_USERNAME" --password-stdin >/dev/null 2>/opt/amp/helm-login.err \
  || { echo "registry.wso2.com rejected the registry credentials: $(tail -1 /opt/amp/helm-login.err)" >&2; exit 1; }

# The release is chart version <release>; update N is <release>-uN, which helm
# treats as a pre-release. Count up from u1 until one is missing — updates are
# never skipped — and take the last that exists.
CHART="oci://$REG/helm-charts/wso2-agent-manager"
has(){ helm show chart "$CHART" --version "$1" >/dev/null 2>/opt/amp/helm-show.err; }
if [[ -n "${AMP_VERSION:-}" ]]; then
  has "$AMP_VERSION" || { echo "$AMP_VERSION is not published to $AMP_PROJECT: $(tail -1 /opt/amp/helm-show.err)" >&2; exit 1; }
else
  has "$AMP_RELEASE" || { echo "cannot read $CHART $AMP_RELEASE: $(tail -1 /opt/amp/helm-show.err)" >&2; exit 1; }
  AMP_VERSION="$AMP_RELEASE"; n=1
  while has "$AMP_RELEASE-u$n"; do AMP_VERSION="$AMP_RELEASE-u$n"; n=$((n+1)); done
fi
echo "== version $AMP_VERSION from $REG"

# The installer's config. It holds the registry token and the Route 53 key, so
# it is root-only and never leaves this VM.
umask 077
{
  echo "AMP_VERSION=$AMP_VERSION"
  echo "DOMAIN_BASE=$AMP_DOMAIN"
  echo "AMP_IMAGE_REGISTRY=$REG"
  echo "GATEWAY_REGISTRY=$REG"
  echo "HELM_CHART_REGISTRY=$REG/helm-charts"
  cat ./registry.env
  echo "TLS_MODE=dns01"
  echo "ACME_EMAIL=$ACME_EMAIL"
  echo "DNS_PROVIDER=route53"
  echo "AWS_REGION=$AWS_REGION"
  echo "AWS_HOSTED_ZONE_ID=$ROUTE53_ZONE_ID"
  cat ./route53.env
  echo "EXTERNAL_GATEWAYS=true"
} > /opt/amp/amp-config.env

INSTALLER=/opt/amp/bundle/deployments/vm/install-advanced.sh
if [[ "$MODE" == "dry-run" ]]; then
  bash "$INSTALLER" --config /opt/amp/amp-config.env --dry-run
else
  bash "$INSTALLER" --config /opt/amp/amp-config.env
  echo "$AMP_VERSION" > /opt/amp/INSTALLED_VERSION

  # The installer's :443 listener forwards to each plane's own gateway through
  # routes that set no timeout, so the gateway's default of 15 seconds applies
  # to every deployed agent whatever the agent's own timeout says. An agent
  # that calls tools and another agent in one turn takes longer than that.
  kubectl patch httproute amp-frontproxy-dataplane -n openchoreo-control-plane --type=json \
    -p '[{"op":"add","path":"/spec/rules/0/timeouts","value":{"request":"120s"}}]'
  # The console shows an organisation by its display name, and the installer
  # leaves the default organisation without one. An organisation is a
  # namespace; its display name is this annotation. The name itself stays
  # "default", so no URL or API path changes.
  kubectl annotate ns default "openchoreo.dev/display-name=${AMP_ORG_DISPLAY_NAME:-Meridian}" --overwrite
fi
