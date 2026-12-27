# HANDOFF — after the paper-ledger build (2026-12-15 ~14:10Z)

## State

- **Paper ledger v1 is built, backfilled and tested**: repo `ah9mohammad-netizen/Gold-Scalp`, branch
  `arena/bff49c21-gold-scalp` (do not adopt the unrelated `arena/019facbf-gold-scalp` bot branch).
  42/42 acceptance tests pass (T1–T6); `SHA256SUMS` valid; ledger committed (234 candidate rows,
  33 summary rows, 11 status rows; 12-01..04, 12-07..11, 12-14, 12-15 partial; all `backfill:true`).
- **Leading candidate unchanged: TIME_EXCLUDE_0004_ATR2.0** (skip entry hours 00–03 UTC; stop = 2.0 ×
  ATR14 on 1m mids at the fire bar; target = 2 × stop; R = net USD/oz ÷ stop distance). Arms in the
  ledger: LEADER = that candidate, INCUMBENT (fixed $5/$10), TIME_EXCLUDE_0004 (hour filter only).
  Added no variants, no tuning. Research on the train partition stays closed.
- **Evidence gate NOT met**: 0 prospective trades / 0 prospective sessions (gate ≥100 trades / ≥20
  sessions; counts only `backfill:false`, non-partial, date ≥ 2026-12-15). Backfill totals (NOT
  evidence): LEADER 7 trades −0.7707R (−18.8781 USD/oz); INCUMBENT 17 −0.02R; TE 7 +7.58R.
- **Dec-15 partial is pending finalization** (`is_partial:true`, `expected_finalization:"pending"`).
  The full-day re-score is owed and will be the first prospective row.

## Next agent — do this next

1. **Closed 2026-12-15 re-score**: run `python3 -I run_daily.py --date 2026-12-15` (live fetch,
   NO `--backfill`) after the session closes; it scores the full day and auto-appends `version:2`
   `supersedes:2026-12-15-v1` (the partial row stays in history). Same for each new map (6774+): one
   pass, no tuning. On Railway this is the scheduled `30 0 * * *` UTC run — verify its first run and
   check `ledger/summary.jsonl` / `status.jsonl` on the volume.
2. **Keep the ledger append-only**: never edit past lines; re-scores use `--recompute` (appends a new
   version with `supersedes`). Never pass `--backfill` for prospective sessions (it excludes them from
   the gate counter); never pass `--partial` for a closed day.
3. **Do not tune** on validation/explore/2026-12-07..14. Do not add arms. The spec hash check aborts on
   any drift (`spec_mismatch`, exit 2) — do not "fix" it with `--force-spec` unless the user directs it.
4. **Settle the ATR risk-sizing convention** (fixed USD risk vs fixed fractional) with the user before
   any execution review; both `R` and `usd_per_oz` are in every ledger row. Obtain Eplanet/MT5 demo
   specs before any execution discussion.
5. Report progress from `summary.jsonl`: `gate_progress.prospective_trades_since_2026_12_15`,
   `..._sessions_since_2026_12_15`, `gate_counts_met`. Read `ledger/status.jsonl` for any missed day
   (`missing_map` on weekends is expected; `missing_quotes`/`map_parse_failed` needs a look).

## Standing boundaries (never violate)

No account, no broker, no credentials, no orders, no money movement. Public read-only data only
(Dukascopy candles; public Telegram web page). No strategy changes or new variants; the 3 arm dicts
are frozen copies from `frozen_tracking_set_round6.json`. Never invent zones. Never claim
profitability; the gate is not met. Preserve all prior research files and the research bundle unchanged.
Dukascopy 1m OTC spot proxy only — not Eplanet/MT5, not futures.
