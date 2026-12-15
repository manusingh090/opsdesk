#!/usr/bin/env sh
# Reset the OpsDesk demo and check it is ready: reseed with history, wait for the
# background jobs, then confirm every moment the demo script relies on.
# Usage (from anywhere):  ./scripts/demo-reset.sh
set -e
cd "$(dirname "$0")/.."
exec docker compose exec -T api python -m app.demo reset
