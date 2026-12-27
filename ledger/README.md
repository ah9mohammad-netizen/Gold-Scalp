# ledger/ — the append-only paper-trading evidence ledger

Schema: `xau_paper_ledger/v1`. Everything is UTC. This is **paper evidence only**:
no account, no broker, no orders. Three frozen arms are scored every session:
`LEADER` (= `TIME_EXCLUDE_0004_ATR2.0`), `INCUMBENT`, `TIME_EXCLUDE_0004`.

## Files

| File | One line per | What it answers |
|---|---|---|
| `candidates.jsonl` | (trade_date, arm, map max-zone candidate) | every touched zone: stage / suppression reason + the full trade record (entry, exit, stop, target, ATR, spread, **R** and **usd_per_oz**, exit_reason) + input hashes |
| `summary.jsonl` | (trade_date, arm) | day totals `n, total_R, mean_R, win_pct, maxDD_R, total_usd_per_oz` + cumulative prospective totals + `gate_progress` |
| `status.jsonl` | (run) | `ok` or a failure visible forever: `missing_quotes, missing_map, map_parse_failed, spec_mismatch, partial_only, error` |
| `snapshots/<date>_v<k>.json` | (run) | the input hashes + map-selection provenance for that run |

Append-only: files are only ever opened in append mode; a re-score appends a new `version` row with
`supersedes: <previous run_id>` and never edits history. Effective state = last line per (trade_date, arm).
Re-running a date with identical inputs writes nothing ("already scored").

## Reading the numbers

- `R` = ((exit − entry) × direction − fee) / stop_distance with base costs slip $0.20, fee $0.10/oz, fixed fills.
- `usd_per_oz` = R × stop_dist (both kept side by side: the ATR sizing convention is still open).
- `stage` is the frozen engine's label: `signal` (filled) or a suppression reason copied from the engine
  (`no_touch, touch_no_break, break_no_retest, retest_no_confirm, filtered_time, filtered_spread,
  filtered_drift*, filtered_no_atr, overlap_suppressed, no_next_minute`). One position at a time.
- `is_partial: true` = a session that was not closed at scoring time (e.g. 2026-12-15 00:00–07:38Z);
  the final full-day run supersedes it. `expected_finalization` stays `pending` until then.
- **`backfill: true` is NOT prospective evidence.** It is excluded from `cum_*` and from
  `gate_progress` (prospective = `backfill:false`, `is_partial:false`, trade_date ≥ 2026-12-15).
- `gate_progress.prospective_trades_since_2026_12_15` / `..._sessions_since_2026_12_15` track the
  evidence gate (≥100 trades, ≥20 sessions). `gate_counts_met` is false until both are reached.
- `inputs` (bid/ask sha256 + rows + first/last UTC, zones sha256 + rows, map ids) makes every row
  reproducible from raw data months later; `engine_sha256` / `spec_sha256` pin the frozen rule.

## Current state (2026-12-15)

Backfill of 2026-12-01..04, 12-07..11, 12-14 and the 12-15 partial (all `backfill:true`) reproduces the
published Round-6 numbers exactly. Prospective evidence has **not** started accumulating in this file:
the next closed session scored by the scheduled run is the first prospective row.
The evidence gate is **not met** and no profitability claim is made.
