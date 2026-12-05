#!/usr/bin/env bash
# Applies thunderid/demo-resources.yaml (users, roles, applications) to
# ThunderID. Run from your machine:
#   make seed-identity
#
# Rerunnable, and it is how the identity data is put back after a rebuild.
#
# Needs three secrets in Secrets Manager:
#   thunderid-m2m-client-id / thunderid-m2m-client-secret
#       the "Meridian Demo Admin" client. Pick any id and a long random secret:
#       the import creates the client with them. On a fresh ThunderID the
#       client does not exist yet, so run the first time with an
#       administrator's access token:  THUNDERID_TOKEN=<token> make seed-identity
#   demo-user-password-format
#       each demo user's password as a format, e.g. '{Name}@...'; {Name} is the
#       part of the address before the @, capitalised
#
# Store each with:  printf '%s' '<value>' | scripts/secret.sh put <name>
set -euo pipefail
cd "$(dirname "$0")/.." && source ./env.sh && source ./scripts/secret.sh

for s in thunderid-m2m-client-id thunderid-m2m-client-secret demo-user-password-format; do
  secret_has "$s" || { echo "no ${SECRET_PREFIX}/$s in Secrets Manager — see the header of this script" >&2; exit 1; }
done

# The import replaces each application whole, so the sign-in addresses must be
# complete every time: the local one and the deployed one.
export MY_MERIDIAN_REDIRECT_URIS="${MY_MERIDIAN_REDIRECT_URIS:-http://localhost:8081/callback,https://$HOST_GW:8446/callback}"

THUNDERID_URL="https://$HOST_IDP:8090" \
GATEWAY_MCP_URL="https://$HOST_GW:8443" \
THUNDERID_CLIENT_ID="$(secret_get thunderid-m2m-client-id)" \
THUNDERID_CLIENT_SECRET="$(secret_get thunderid-m2m-client-secret)" \
DEMO_USER_PASSWORD_FORMAT="$(secret_get demo-user-password-format)" \
  python3 scripts/seed-thunderid.py

# Replacing an application also clears its theme, so put the Meridian look back.
bash scripts/theme-thunderid.sh

echo
echo "Demo user passwords follow:  scripts/secret.sh get demo-user-password-format"
