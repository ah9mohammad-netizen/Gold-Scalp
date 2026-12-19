#!/bin/sh
# Seed the persistent ledger volume from the committed backfill once, without
# overwriting any existing volume files. Shared by the one-shot entrypoint and
# the combined always-on Railway worker.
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
