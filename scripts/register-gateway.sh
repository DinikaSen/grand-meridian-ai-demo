#!/usr/bin/env bash
# Registers the AI Gateway with the AI Workspace control plane.
#
# BEFORE running this:
#   1. In the AI Workspace, create a gateway named ${DEMO}-gateway with URL
#      https://$HOST_GW:8443 and version 2026.10 (STS).
#   2. Store the token it shows you — it is displayed once:
#        read -rs T && printf '%s' "$T" | scripts/secret.sh put gateway-registration-token; unset T
#
# The token is SINGLE USE and is consumed by a failed attempt as well as a
# successful one, so the network path to the control plane is pre-flighted
# first. If the pre-flight fails the token is left untouched.
set -euo pipefail
cd "$(dirname "$0")/.." && source ./env.sh && source ./versions.env && source ./scripts/secret.sh

secret_has gateway-registration-token \
  || { echo "no ${SECRET_PREFIX}/gateway-registration-token — see the header of this script" >&2; exit 1; }

scripts/ssh.sh open

echo "== pre-flight: can the controller reach https://$HOST_WS:9243/health with a verified certificate?"
scripts/ssh.sh "docker run --rm --network ${DEMO}-gateway_gateway-network \
  --add-host $HOST_WS:host-gateway curlimages/curl:8.11.1 \
  -fsS -o /dev/null -w '%{http_code}\n' --max-time 10 https://$HOST_WS:9243/health" 2>/dev/null \
  || { echo "pre-flight failed — token NOT used" >&2; exit 1; }

echo "== writing the token and recreating the controller"
# The trailing newline matters: the remote `read` returns non-zero on input
# that does not end in one, and the token would be silently dropped.
secret_get gateway-registration-token | head -1 | tr -d '\r' \
  | scripts/ssh.sh "cd $GW_DIR && IFS= read -r T && [ -n \"\$T\" ] && umask 077 && \
      { sed -i '/^APIP_GW_CONTROLLER_CONTROLPLANE_TOKEN=/d' api-platform.env; \
        printf 'APIP_GW_CONTROLLER_CONTROLPLANE_TOKEN=%s\n' \"\$T\" >> api-platform.env; \
        unset T; chmod 600 api-platform.env; } && \
      docker compose up -d --force-recreate gateway-controller gateway-runtime" 2>&1 \
  | grep -v '^SSH open'

echo "== connection state (waiting 20s)"
sleep 20
scripts/ssh.sh "cd $GW_DIR && docker compose logs gateway-controller 2>&1 \
  | grep -iE 'connection state|established|regist|401|403|unauthor' | cut -c1-200 | tail -8" 2>/dev/null
