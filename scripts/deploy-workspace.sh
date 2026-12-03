#!/usr/bin/env bash
# Deploys the AI Workspace stack (Platform API, AI Workspace, API Portal).
# Run from your machine:  make workspace
#
# Rerunnable. Never runs the pack's setup.sh --force and never changes
# COMPOSE_PROJECT_NAME — both of those lose data irrecoverably.
#
#   1. admin password: read from Secrets Manager, or generated and stored there
#   2. uploads the pack zip and this directory's ai-workspace/ files
#   3. on the VM: unzip once, setup.sh (keys + admin hash), hostname env lines,
#      place the certificate, up -d
#   4. backs up the generated keys to Secrets Manager (first run only — they
#      never change afterwards, and without them a rebuilt VM cannot read its
#      own data)
set -euo pipefail
cd "$(dirname "$0")/.." && source ./env.sh && source ./versions.env && source ./scripts/secret.sh

PACK_ZIP="${PACK_ZIP:-packs/${WS_PACK}.zip}"
[[ -f "$PACK_ZIP" ]] || { echo "pack not found: $PACK_ZIP (see README, 'Distribution packs')" >&2; exit 1; }

echo "== admin password (Secrets Manager ${SECRET_PREFIX}/workspace-admin-password)"
if secret_has workspace-admin-password; then
  echo "   already stored"
else
  secret_ensure_password workspace-admin-password
  printf 'admin' | secret_put workspace-admin-username
  echo "   generated and stored"
fi

echo "== upload"
scripts/ssh.sh open
STAGE=$(mktemp -d); trap 'rm -rf "$STAGE"' EXIT
cp "$PACK_ZIP" ai-workspace/config.toml ai-workspace/docker-compose.override.yaml \
   versions.env scripts/_workspace-remote.sh "$STAGE/"
tar czf - -C "$STAGE" . | scripts/ssh.sh \
  'rm -rf /opt/wso2/_stage-ws && mkdir -p /opt/wso2/_stage-ws && tar xzf - -C /opt/wso2/_stage-ws' 2>/dev/null

echo "== deploy on the VM"
# Secrets travel on stdin, one per line, so they never appear in a command line
# or in the remote shell's history.
{ secret_get workspace-admin-password
  secret_get registry-username
  secret_get registry-password; } \
  | scripts/ssh.sh "HOST_WS=$HOST_WS HOST_PORTAL=$HOST_PORTAL WS_PACK=$WS_PACK WS_DIR=$WS_DIR DEMO=$DEMO \
      bash /opt/wso2/_stage-ws/_workspace-remote.sh" 2>&1 | grep -v '^SSH open'

echo "== key backup to Secrets Manager"
for k in encryption.key api-portal-encryption.key api-portal-session-secret jwt_private.pem jwt_public.pem; do
  n="workspace-key-${k//[._]/-}"
  # Always write, never skip: if the key material were ever regenerated, a
  # skip would leave a stale backup that silently fails to decrypt anything.
  scripts/ssh.sh "cat $WS_DIR/resources/keys/$k" 2>/dev/null | secret_put "$n" \
    && echo "   $n stored"
done

echo
echo "AI Workspace  https://$HOST_WS:9643"
ORG=$(sed -n '/^\[api_portal.organization\]/,/^\[/p' ai-workspace/config.toml \
      | sed -nE 's/^handle[[:space:]]*=[[:space:]]*"(.*)"/\1/p')
echo "API Portal    https://$HOST_PORTAL:9543/api-portal/${ORG:-default}/views/default"
echo "Login         admin / (scripts/secret.sh get workspace-admin-password)"
