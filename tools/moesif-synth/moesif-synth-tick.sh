#!/bin/bash
# Tops Moesif up with synthetic Meridian demo traffic for the last hour.
# About 100 events a day: Moesif counts every event against the plan, and the
# dashboards open on the last 7 days, where an hourly top-up looks the same.
# Installed as a root cron job; see /etc/cron.d/moesif-synth.
#
# Reads the collector application ID from the gateway's own env file, so the
# credential is never copied into a crontab line or a second file, and the
# synthetic events always land in the same Moesif app as the real ones.
#
# To stop: sudo rm /etc/cron.d/moesif-synth
set -euo pipefail

GW_ENV=${GW_ENV:-/opt/wso2/wso2apip-ai-gateway-stsrelease-2026.10.0/api-platform.env}
HOME_DIR=/opt/wso2/moesif-synth

# tr strips only CR/LF. Do NOT use a character class here: it silently eats
# characters out of the value and the collector answers 401.
MOESIF_APPLICATION_ID=$(sed -nE 's/^APIP_GW_ANALYTICS_PUBLISHERS_MOESIF_APPLICATION_ID=//p' "$GW_ENV" | tr -d '\r\n')
export MOESIF_APPLICATION_ID

if [ -z "$MOESIF_APPLICATION_ID" ]; then
  echo "$(date -u +%FT%TZ) no application id in $GW_ENV" >&2
  exit 1
fi

exec /usr/bin/python3 "$HOME_DIR/generate.py" --mode live --minutes 60 --per-day 100
