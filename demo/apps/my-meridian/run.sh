#!/usr/bin/env bash
# Run My Meridian locally.   ./run.sh   ->  http://localhost:8081
set -euo pipefail
cd "$(dirname "$0")"
[[ -f .env || -f .env.local ]] || { echo "copy .env.example to .env first" >&2; exit 1; }
exec uvicorn app.main:app --host 127.0.0.1 --port "${PORT:-8081}" --reload
