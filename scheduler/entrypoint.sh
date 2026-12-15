#!/bin/sh
# Container entrypoint for the Railway cron service (and the Docker image).
#   1. seed an empty ledger directory from the committed backfill ledger (once)
#   2. run the day's scoring: default date = yesterday UTC; exits 0 on success
# Railway cron services must exit after the run; exit code 0 = success
# (missing data is recorded as a status row, not a crash).
set -eu

LEDGER_DIR="${LEDGER_DIR:-/app/ledger}"
LEDGER_SEED_DIR="${LEDGER_SEED_DIR:-/app/ledger}"
mkdir -p "$LEDGER_DIR/snapshots"

if [ "$LEDGER_DIR" != "$LEDGER_SEED_DIR" ] && [ -d "$LEDGER_SEED_DIR" ]; then
  for f in candidates.jsonl summary.jsonl status.jsonl; do
    if [ ! -s "$LEDGER_DIR/$f" ] && [ -s "$LEDGER_SEED_DIR/$f" ]; then
      cp "$LEDGER_SEED_DIR/$f" "$LEDGER_DIR/$f"
      echo "seeded $LEDGER_DIR/$f from $LEDGER_SEED_DIR/$f"
    fi
  done
fi

export LEDGER_DIR
exec python -I /app/run_daily.py --log-json "$@"
