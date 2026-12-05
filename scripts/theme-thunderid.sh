#!/usr/bin/env bash
# Gives ThunderID's sign-in page the Meridian Hotels look. Run from your machine:
#   make theme-identity
#
# Rerunnable, and seed-thunderid.sh runs it at its end, because re-importing an
# application clears its theme. Uses the same admin client as that script.
set -euo pipefail
cd "$(dirname "$0")/.." && source ./env.sh && source ./scripts/secret.sh

for s in thunderid-m2m-client-id thunderid-m2m-client-secret; do
  secret_has "$s" || { echo "no ${SECRET_PREFIX}/$s in Secrets Manager — see scripts/seed-thunderid.sh" >&2; exit 1; }
done

THUNDERID_URL="https://$HOST_IDP:8090" \
THUNDERID_CLIENT_ID="$(secret_get thunderid-m2m-client-id)" \
THUNDERID_CLIENT_SECRET="$(secret_get thunderid-m2m-client-secret)" \
  python3 scripts/theme-thunderid.py
