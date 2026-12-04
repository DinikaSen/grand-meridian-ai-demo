#!/usr/bin/env bash
# Creates the demo's users and roles in ThunderID. Run from your machine:
#   make seed-identity
#
# Rerunnable: anything that already exists is left alone.
#
# Needs three secrets in Secrets Manager:
#   thunderid-m2m-client-id / thunderid-m2m-client-secret
#       a ThunderID application with the client_credentials grant that has
#       been given the Administrator role (so it holds the `system` permission)
#   demo-user-password
#       the one password all three demo users share
#
# Store each with:  printf '%s' '<value>' | scripts/secret.sh put <name>
set -euo pipefail
cd "$(dirname "$0")/.." && source ./env.sh && source ./scripts/secret.sh

for s in thunderid-m2m-client-id thunderid-m2m-client-secret demo-user-password; do
  secret_has "$s" || { echo "no ${SECRET_PREFIX}/$s in Secrets Manager — see the header of this script" >&2; exit 1; }
done

THUNDERID_URL="https://$HOST_IDP:8090" \
THUNDERID_CLIENT_ID="$(secret_get thunderid-m2m-client-id)" \
THUNDERID_CLIENT_SECRET="$(secret_get thunderid-m2m-client-secret)" \
DEMO_USER_PASSWORD="$(secret_get demo-user-password)" \
  python3 scripts/seed-thunderid.py

echo
echo "Demo users sign in with:  scripts/secret.sh get demo-user-password"
