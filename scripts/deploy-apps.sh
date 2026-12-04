#!/usr/bin/env bash
# Deploys the three sample apps onto the demo VM.
# Run from your machine:  make apps
#
#   https://$HOST_GW:8445   the Meridian Hotels site with the concierge
#   https://$HOST_GW:8446   My Meridian, the same site after signing in
#   https://$HOST_AGENTS_CHAT:8447   the hotel page that talks to the Agent Manager agents
#
# Rerunnable: it rebuilds the images and recreates the containers, which
# also clears their in-memory conversations and sessions.
#
# The apps' settings come from the .env files you already use to run them
# locally (demo/apps/<app>/.env), with the handful of values that differ on
# the VM rewritten here. Those files hold the proxy keys and client secrets,
# so they are copied to the VM and never committed.
#
# One thing this does NOT do: tell ThunderID about the deployed sign-in
# address. Run `make seed-identity` afterwards (or first) with
#   MY_MERIDIAN_REDIRECT_URIS=http://localhost:8081/callback,https://$HOST_GW:8446/callback
# so the My Meridian sign-in application accepts both.
set -euo pipefail
cd "$(dirname "$0")/.." && source ./env.sh

SITE_URL="https://$HOST_GW:8445"
ACCOUNT_URL="https://$HOST_GW:8446"
AGENTS_CHAT_URL="https://$HOST_AGENTS_CHAT:8447"

for app in chat-agent my-meridian agents-chat; do
  [[ -f "demo/apps/$app/.env" ]] || { echo "demo/apps/$app/.env is missing; copy .env.example and fill it in" >&2; exit 1; }
done

# set_kv FILE KEY VALUE — replace the line for KEY, or add it.
set_kv(){
  python3 - "$1" "$2" "$3" <<'PY'
import re, sys
path, key, value = sys.argv[1:4]
text = open(path).read()
line = f"{key}={value}"
if re.search(rf"^{re.escape(key)}=.*$", text, flags=re.M):
    text = re.sub(rf"^{re.escape(key)}=.*$", lambda m: line, text, flags=re.M)
else:
    text = text.rstrip("\n") + "\n" + line + "\n"
open(path, "w").write(text)
PY
}

echo "== stage"
STAGE=$(mktemp -d); trap 'rm -rf "$STAGE"' EXIT
for app in chat-agent my-meridian agents-chat; do
  mkdir -p "$STAGE/$app"
  cp -r "demo/apps/$app/app" "demo/apps/$app/web" \
        "demo/apps/$app/requirements.txt" "demo/apps/$app/Dockerfile" "demo/apps/$app/.dockerignore" "$STAGE/$app/"
  # The data files each app reads at run time: prompts, and for the agents
  # chat its setup description and hotel list.
  for f in prompts.json setup.json properties.json; do
    [[ -f "demo/apps/$app/$f" ]] && cp "demo/apps/$app/$f" "$STAGE/$app/"
  done
  find "$STAGE/$app" -name __pycache__ -type d -prune -exec rm -r {} +
done
cp demo/apps/docker-compose.yaml scripts/_apps-remote.sh scripts/deploy-certs.sh "$STAGE/"

( umask 077
  cp demo/apps/chat-agent/.env "$STAGE/chat-agent.env"
  cp demo/apps/my-meridian/.env "$STAGE/my-meridian.env"
  cp demo/apps/agents-chat/.env "$STAGE/agents-chat.env" )

# What differs on the VM.
#   - the gateway controller is on the same host, so no SSH tunnel
#   - the two apps link to each other by their deployed addresses
#   - My Meridian is served over HTTPS, so its session cookie can be Secure
set_kv "$STAGE/chat-agent.env"  PORT 8080
set_kv "$STAGE/chat-agent.env"  MY_MERIDIAN_URL "$ACCOUNT_URL"
set_kv "$STAGE/chat-agent.env"  GATEWAY_CONTROLLER_URL "http://host.docker.internal:9090"
set_kv "$STAGE/my-meridian.env" PORT 8081
set_kv "$STAGE/my-meridian.env" OIDC_REDIRECT_URI "$ACCOUNT_URL/callback"
set_kv "$STAGE/my-meridian.env" COOKIE_SECURE true
set_kv "$STAGE/my-meridian.env" HOTEL_SITE_URL "$SITE_URL"
set_kv "$STAGE/my-meridian.env" GATEWAY_CONTROLLER_URL "http://host.docker.internal:9090"
set_kv "$STAGE/agents-chat.env" PORT 8082

echo "== upload"
scripts/ssh.sh open
# --no-same-owner because tar otherwise carries your local uid and mode across.
tar czf - -C "$STAGE" . | scripts/ssh.sh \
  'rm -rf /opt/wso2/_stage-apps && mkdir -p /opt/wso2/_stage-apps && tar xzf - --no-same-owner -C /opt/wso2/_stage-apps && chmod 600 /opt/wso2/_stage-apps/*.env' 2>/dev/null

echo "== build and start on the VM"
scripts/ssh.sh "HOST_GW=$HOST_GW HOST_IDP=$HOST_IDP DEMO=$DEMO bash /opt/wso2/_stage-apps/_apps-remote.sh" 2>&1 \
  | grep -v '^SSH open'
# The staged copies hold secrets; the live copies under /opt/wso2/meridian-apps are enough.
scripts/ssh.sh 'rm -rf /opt/wso2/_stage-apps' 2>/dev/null || true

cat <<EOF

== deployed

   Hotel site    $SITE_URL
   My Meridian   $ACCOUNT_URL
   Agents chat   $AGENTS_CHAT_URL
   Inspectors    $SITE_URL/demo   $ACCOUNT_URL/demo

EOF
