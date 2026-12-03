#!/usr/bin/env bash
# Run the chat agent locally against the deployed gateway.
#   ./run.sh          http://localhost:8080
set -euo pipefail
cd "$(dirname "$0")"
[[ -f .env || -f .env.local ]] || { echo "copy .env.example to .env first" >&2; exit 1; }
PORT="${PORT:-8080}"
exec uvicorn app.main:app --host 127.0.0.1 --port "$PORT" --reload
