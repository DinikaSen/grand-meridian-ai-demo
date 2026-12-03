#!/usr/bin/env bash
# AWS Secrets Manager helpers. Sourced by the deploy scripts; also usable directly:
#   scripts/secret.sh get  moesif-application-id
#   scripts/secret.sh put  moesif-application-id  <value-on-stdin>
#   scripts/secret.sh has  moesif-application-id
#   scripts/secret.sh list
#
# Values are read on stdin rather than passed as arguments so they never appear
# in the process table or your shell history.
set -euo pipefail

# Set up our own environment only when run directly. When this file is sourced
# — by another script, or from an interactive shell — the caller has already
# sourced env.sh, and a cd here would move it out of the repository.
#
# The test deliberately avoids BASH_SOURCE: this file is sourced from zsh too
# (the default shell on macOS), where that array does not exist and `set -u`
# turns referencing it into a fatal error.
case "$(basename -- "${0:-}")" in
  secret.sh) cd "$(dirname -- "$0")/.." && . ./env.sh ;;
esac

_id(){ echo "${SECRET_PREFIX}/$1"; }

# Every function here calls the AWS CLI. Without credentials each one fails
# with a bare "NoCredentials", which reads like a bug in these scripts rather
# than a missing login. Say so once, clearly, instead.
_require_aws(){
  aws sts get-caller-identity >/dev/null 2>&1 && return 0
  cat >&2 <<'MSG'
No AWS credentials in this shell.

These scripts read secrets from AWS Secrets Manager, so they need credentials
in the environment. Authenticate however you normally do, for example:

  aws sso login --profile <your-profile>
  export AWS_PROFILE=<your-profile>

or export AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY / AWS_SESSION_TOKEN.
MSG
  return 1
}

secret_has(){ _require_aws || return 1; aws secretsmanager describe-secret --secret-id "$(_id "$1")" >/dev/null 2>&1; }

secret_get(){
  _require_aws || return 1
  aws secretsmanager get-secret-value --secret-id "$(_id "$1")" \
    --query SecretString --output text
}

# Reads the value from stdin. Creates or updates.
secret_put(){
  local name id v
  name=$1; id=$(_id "$name"); v=$(cat)
  [[ -n "$v" ]] || { echo "refusing to store an empty value for $name" >&2; return 1; }
  if secret_has "$name"; then
    aws secretsmanager put-secret-value --secret-id "$id" --secret-string "$v" >/dev/null
  else
    aws secretsmanager create-secret --name "$id" --secret-string "$v" \
      --tags "Key=project,Value=$DEMO" "Key=component,Value=ai-demo" >/dev/null
  fi
}

# Stores a generated password if the secret does not exist yet. Prints nothing.
secret_ensure_password(){
  local name=$1
  secret_has "$name" && return 0
  openssl rand -base64 30 | tr -dc 'A-Za-z0-9' | cut -c1-24 | tr -d '\n' | secret_put "$name"
}

case "$(basename -- "${0:-}")" in
  secret.sh)
  case "${1:-}" in
    get) secret_get "$2" ;;
    put) secret_put "$2" ;;
    has) secret_has "$2" && echo yes || { echo no; exit 1; } ;;
    list) aws secretsmanager list-secrets \
            --filters "Key=name,Values=${SECRET_PREFIX}/" \
            --query 'SecretList[].Name' --output table ;;
    *) sed -n '2,10p' "$0"; exit 1 ;;
  esac
  ;;
esac
