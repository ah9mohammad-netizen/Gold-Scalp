#!/bin/sh
# One-shot entrypoint for local/manual runs and the combined Railway worker.
# Seeds an empty persistent ledger volume once, then scores the requested day
# (default: yesterday UTC) and exits.
set -eu

sh scheduler/seed_volume.sh
LEDGER_DIR="${LEDGER_DIR:-/app/ledger}"
export LEDGER_DIR
exec python -I /app/run_daily.py --log-json "$@"
