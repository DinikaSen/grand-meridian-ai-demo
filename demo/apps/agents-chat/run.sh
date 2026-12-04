#!/usr/bin/env bash
# Run the agents chat locally:  ./run.sh   (reads .env)
set -euo pipefail
cd "$(dirname "$0")"
set -a; [[ -f .env ]] && source .env; set +a
exec uvicorn app.main:app --host 127.0.0.1 --port "${PORT:-8082}"
