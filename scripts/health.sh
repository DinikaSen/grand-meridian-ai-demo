#!/usr/bin/env bash
# Is the demo working RIGHT NOW? Run this before you walk into a meeting.
#   make health
#
# Read-only: it changes nothing and is safe to run at any time. Every check
# prints OK or FAIL with the reason, and the script exits non-zero if any
# check failed, so it also works as a cron canary.
set -uo pipefail
cd "$(dirname "$0")/.." && source ./env.sh && source ./versions.env

fails=0
ok(){   printf '  \033[32mOK\033[0m   %s\n' "$1"; }
fail(){ printf '  \033[31mFAIL\033[0m %s\n' "$1"; fails=$((fails+1)); }

echo "AWS"
IP=$(aws ec2 describe-instances --filters "Name=tag:Name,Values=$DEMO-vm" \
      "Name=instance-state-name,Values=running" \
      --query 'Reservations[0].Instances[0].PublicIpAddress' --output text 2>/dev/null </dev/null)
if [[ -n "$IP" && "$IP" != "None" ]]; then ok "instance running at $IP"
else fail "no running instance tagged $DEMO-vm"; IP=""; fi

echo "DNS"
for h in "$HOST_PORTAL" "$HOST_WS" "$HOST_GW" "$HOST_IDP"; do
  got=$(dig +short "$h" | tail -1)
  if [[ -n "$IP" && "$got" == "$IP" ]]; then ok "$h -> $got"
  else fail "$h resolves to '${got:-nothing}', expected '${IP:-?}'"; fi
done

echo "TLS and endpoints"
check_url(){ # url, label, expected-codes-regex
  local code
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 "$1" 2>/dev/null)
  if [[ "$code" =~ $3 ]]; then ok "$2 ($code)"; else fail "$2 returned '${code:-no response}'"; fi
}
# Certificate verification is deliberately ON: an expired or mismatched
# certificate is the single most common reason this demo breaks, and -k would
# hide exactly that.
check_url "https://$HOST_WS:9643/"                     "AI Workspace"  '^(200|302|401)$'
check_url "https://$HOST_PORTAL:9543/health"           "API Portal"    '^200$'
check_url "https://$HOST_GW:8443/_gateway-health/ready" "Gateway ready" '^200$'
check_url "https://$HOST_IDP:8090/.well-known/openid-configuration" "ThunderID discovery" '^200$'

echo "Identity"
# The gateway rejects every token if its configured issuer does not match the
# one ThunderID actually puts in the iss claim, and the only symptom is a 401.
# Comparing the two here turns that into a named failure.
disc=$(curl -s --max-time 15 "https://$HOST_IDP:8090/.well-known/openid-configuration" 2>/dev/null)
iss=$(echo "$disc" | python3 -c 'import sys,json;print(json.load(sys.stdin)["issuer"])' 2>/dev/null)
if [[ -n "$iss" ]]; then
  ok "ThunderID issuer $iss"
  cfg=$(scripts/ssh.sh "grep -h '^APIP_GW_IDP_ISSUER=' $GW_DIR/api-platform.env 2>/dev/null | cut -d= -f2-" 2>/dev/null </dev/null | tr -d '\r')
  if [[ -z "$cfg" ]]; then fail "gateway has no APIP_GW_IDP_ISSUER set"
  elif [[ "$cfg" == "$iss" ]]; then ok "gateway issuer matches"
  else fail "gateway issuer is '$cfg' but ThunderID issues '$iss' — every token will 401"; fi
else
  fail "could not read ThunderID's discovery document"
fi

echo "Certificate expiry"
days=$(echo | openssl s_client -servername "$HOST_GW" -connect "$HOST_GW:8443" 2>/dev/null \
  | openssl x509 -noout -enddate 2>/dev/null | cut -d= -f2)
if [[ -n "$days" ]]; then
  left=$(( ( $(date -j -f "%b %e %T %Y %Z" "$days" +%s 2>/dev/null || date -d "$days" +%s) - $(date +%s) ) / 86400 ))
  if   [[ $left -lt 0  ]]; then fail "certificate EXPIRED $((-left)) days ago"
  elif [[ $left -lt 14 ]]; then fail "certificate expires in $left days — renew before demoing"
  else ok "certificate valid for $left more days"; fi
else fail "could not read the certificate"; fi

echo "Gateway registration"
if [[ -n "$IP" ]]; then
  # Take the LAST state transition and read its target. Matching only on the
  # message text reports "unclear" for a perfectly connected gateway, because
  # the state itself lives in the to= field, not the message.
  state=$(scripts/ssh.sh "cd $GW_DIR && docker compose logs gateway-controller 2>&1 \
    | grep 'Connection state changed' | tail -1 | grep -oE 'to=[a-z]+' | cut -d= -f2" 2>/dev/null </dev/null | tr -d '\r')
  case "$state" in
    connected)    ok   "control plane connected" ;;
    "")           fail "no connection-state line in the log — gateway may never have registered" ;;
    *)            fail "control plane is '$state', not connected — run: make logs" ;;
  esac

  # API-key sync runs once at controller startup and walks every artifact kind.
  # A kind failing is only interesting if it is a kind this demo uses: the STS
  # gateway asks the older control plane for kinds it does not serve (Agent,
  # GraphQLApi), and the control plane answers 401 rather than 404, which looks
  # far more alarming than it is. Credentials are demonstrably fine, since the
  # same call succeeds for every other kind.
  USED_KINDS="RestApi LlmProxy LlmProvider Mcp"
  failed=$(scripts/ssh.sh "cd $GW_DIR && docker compose logs --tail 400 gateway-controller 2>&1 \
    | grep 'Failed to bulk-sync API keys' | grep -oE 'kind=[A-Za-z]+' | sort -u | cut -d= -f2 | tr '\n' ' '" 2>/dev/null </dev/null | tr -d '\r')
  if [[ -z "$failed" ]]; then
    ok "API key sync clean"
  else
    hit=""
    for k in $failed; do case " $USED_KINDS " in *" $k "*) hit="$hit $k";; esac; done
    if [[ -n "$hit" ]]; then
      fail "API key sync failing for kinds this demo uses:$hit — api-key-auth will reject valid keys"
    else
      ok "API key sync clean for every kind in use (not served by this control plane: ${failed% })"
    fi
  fi
fi

echo
if [[ $fails -eq 0 ]]; then echo "All checks passed."; else echo "$fails check(s) failed."; fi
exit $(( fails > 0 ))
