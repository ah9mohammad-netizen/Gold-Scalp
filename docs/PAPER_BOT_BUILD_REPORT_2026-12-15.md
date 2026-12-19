# PAPER BOT BUILD REPORT — 2026-12-15 (UTC)

**Build:** daily paper-trading ledger `xau_paper_ledger/v1` (measurement instrument only).
**Repo:** `https://github.com/ah9mohammad-netizen/Gold-Scalp`, branch `arena/bff49c21-gold-scalp`.
**Status:** built, backfilled, tested (42/42 acceptance tests pass), pushed. **No account, no broker, no
credentials, no orders, no tuning, no new variants.** Evidence gate **NOT met** (0 prospective trades).

> This is the original 2026-12-15 build report. Current Railway operations are integrated with the
> Telegram reader in one always-on service; root `railway.json` and README describe the current
> `railway_worker.py` process and internal 00:30 UTC scheduler. The frozen strategy and ledger engine
> are unchanged.

---

## 1. What was built

| File | What it is |
|---|---|
| `engine.py` | byte-identical copy of the Round-6 research engine `r6_engine.py` (sha256 `7a0e096d2228fdd77937b3bbd8ad631bad3f913385a8d370cd20dab6b5a78dea`, 447 lines) |
| `frozen_spec.json` | the 3 frozen arm dicts verbatim from `frozen_tracking_set_round6.json` (`LEADER` = TIME_EXCLUDE_0004_ATR2.0, `INCUMBENT`, `TIME_EXCLUDE_0004`) + costs + engine sha + protocol refs; `spec_sha256` = `b66e29de…`; any drift aborts (exit 2) unless `--force-spec` |
| `run_daily.py` | CLI orchestrator: guards → quotes → maps → spec check → 3 arms → append-only JSONL ledger. Idempotent per `(trade_date)`; `--recompute` appends a new version with `supersedes`; partial→final auto-supersedes; lockfile concurrency guard; `--dry-run`; `--backfill`; `--partial`; `--log-json` |
| `fetch_quotes.py` | Dukascopy 1-minute XAU/USD bid/ask fetch (`dukascopy-python==7.0.0`, public, no key), per-day cache, atomic write, SHA-256 + rows + first/last UTC recorded |
| `parse_map.py` | Telegram map parser ported from `v2_bundle/code/build_map_zones.py` (Persian digits, gold section only, 🔵/🔴 strength, same CSV schema) + the validated day→map selection rule (validated on all 20 published day→map assignments; reproduces the 24 published maps / 936 zones field-for-field) |
| `ledger/` | `candidates.jsonl` (234 rows), `summary.jsonl` (33 rows), `status.jsonl` (11 rows), `snapshots/` (11 files), `README.md` — all committed, append-only |
| `tests/` | T1–T6 acceptance suite (`unittest`, stdlib only) + fixtures (42 price CSVs, 2 map CSVs, 30 published files, 1 posts snapshot) |
| `Dockerfile`, `railway.json`, `scheduler/` | Railway cron service (00:30 UTC daily), entrypoint, plus cron / GitHub Actions alternatives |
| `tools/` | `make_manifest.py` (SHA256SUMS), `run_acceptance.sh` |
| `SHA256SUMS` | manifest of every tracked file (127 files) |
| `docs/` | design note, Round-6 report, handoff, frozen tracking set, protocol, prompt + `ACCEPTANCE_TESTS.md` (this build's test log) |
| `README.md` | boundaries, CLI, ledger schema, map rule, scheduling, acceptance results |

Pipeline per closed UTC session: resolve date & guards → load Dukascopy 1m bid/ask → load that day's
max/red map zones → validate the frozen spec hash → run `candidates()` + `simulate(slip=0.20,
fee=0.10, gap_mode="fixed", entry_delay=0)` for the 3 arms → append ledger rows → print one line per arm.
`ledger/status.jsonl` gets a row on every run; a missed day (`missing_quotes`, `missing_map`,
`map_parse_failed`, `partial_only`, `spec_mismatch`, `error`) is always visible, never a silent skip.

## 2. Acceptance tests T1–T6 — all PASS

`sh tools/run_acceptance.sh` → `Ran 42 tests in ~7 s — OK` + `SHA256SUMS OK (127 files)`.
Full captured outputs: `docs/ACCEPTANCE_TESTS.md`.

| Test | What it proves | Result |
|---|---|---|
| **T1** engine reproduction (hard gate) | frozen engine + frozen arm dicts reproduce the published Round-6 extended-train trades **trade-for-trade** on (day, map, zone, side, entry_time, exit_time, R, entry, exit, stop, target, stop_dist, tp_dist, exit_reason, spread, entry_hour, entry_delay) | **PASS** — LEADER n=10 +13.3348R (mean +1.3335) · INCUMBENT n=13 +4.2200R · TIME_EXCLUDE_0004 n=10 +7.4000R; validation and explore also trade-for-trade |
| **T2** single-day reproduction | 2026-12-15 partial (00:00–07:38Z, 459 bars, map 6773) through the real CLI | **PASS** — LEADER n=0 · INCUMBENT n=1 −1.06R (−5.30 USD/oz; buy z18, touch 02:34Z, break 03:10Z, fire 03:13Z, entry 03:14Z 3696.515, stop 03:54Z 3691.315, stop_dist 5.0, atr14 2.249, exit_reason stop) · TIME_EXCLUDE_0004 n=0 (zone 18 suppressed `filtered_time`, fire-bar hour 03) |
| **T3** backfill reproduction (12 sessions) | 2026-12-01..04 (validation), 12-07..11 + 12-14 (explore), 12-15 partial through the CLI | **PASS** — day totals equal `variants_validation_r6.csv`, `variants_explore_dec07_14_r6.csv`, `prospective_dec15_partial_round6.json`; all 22 published trades appear as `signal` rows, no extra signals; all rows `backfill:true`; gate counter stays 0 |
| **T4** idempotency | double run → 0 new rows, exit 0; recompute appends `supersedes`; partial→final supersedes; lockfile guard | **PASS** |
| **T5** failure modes | missing price, missing map, unparseable map (posts + corrupt cached CSV), quotations ending 07:38Z without `--partial`, 119-minute day, tampered `frozen_spec.json`, `--dry-run` | **PASS** — exactly one `status.jsonl` row each, exit 0 (`spec_mismatch` exit 2), no crash, no silent skip |
| **T6** manifest + append-only | `SHA256SUMS` over the repo; ledger append-only | **PASS** — `python3 tools/make_manifest.py --check` OK; `sha256sum -c SHA256SUMS` OK; re-runs append bytes, never rewrite |

## 3. What the first (backfill) ledger rows say — NOT prospective evidence

Backfill of the 11 published sessions (12-01..04, 12-07..11, 12-14, 12-15 partial), all rows
`backfill:true` (excluded from the gate counter):

| Arm | trades | sessions | total R | total USD/oz |
|---|---:|---:|---:|---:|
| LEADER (TIME_EXCLUDE_0004_ATR2.0) | 7 | 11 | **−0.7707** | −18.8781 |
| INCUMBENT | 17 | 11 | −0.0200 | −0.1000 |
| TIME_EXCLUDE_0004 | 7 | 11 | +7.5800 | +37.9000 |

Per-day LEADER: 12-02 +0.7797 · 12-03 −2.0767 · 12-09 +1.5570 · 12-10 −1.0307 · zero on the other 7 days.
Partition subtotals (match the published Round-6 numbers exactly): validation LEADER 4 / −1.2970,
INCUMBENT 6 / +5.64, TE 4 / +4.76; explore LEADER 3 / +0.5263, INCUMBENT 10 / −4.60, TE 3 / +2.82;
12-15 partial INCUMBENT 1 / −1.06.

`candidates.jsonl` stage mix (234 rows): `no_touch` 147, `signal` 31, `filtered_time` 22,
`break_no_retest` 15, `touch_no_break` 12, `retest_no_confirm` 6, `overlap_suppressed` 1.

This is the same small, mixed off-train history as before (leader validation −1.30R/4; explore
+0.53R/3 but −6.63 USD/oz). **It is not an expectation and nothing here is a profitability claim.**

## 4. Evidence gate progress — NOT met

`gate_progress` in `ledger/summary.jsonl` (counts only `backfill:false`, non-partial, date ≥ 2026-12-15):

- prospective trades since 2026-12-15: **0** per arm (gate: ≥100)
- prospective sessions since 2026-12-15: **0** (gate: ≥20)
- `gate_counts_met: false`

The first prospective row will be the **closed 2026-12-15 re-score**: the 12-15 ledger row is partial
(`is_partial:true`, `expected_finalization:"pending"`); the scheduled run after the session closes
(2026-12-16 00:30 UTC, default date = yesterday UTC, no `--backfill`) scores the full day and
automatically appends `version:2` with `supersedes:2026-12-15-v1`. Backfill never counts.

## 5. How to schedule it

**Railway cron service (implemented):** `Dockerfile` (python:3.11-slim + `dukascopy-python==7.0.0`),
`railway.json` (`cronSchedule "30 0 * * *"` UTC, `restartPolicyType NEVER`, builder `DOCKERFILE`),
`scheduler/entrypoint.sh` (seeds an empty ledger volume from the committed backfill ledger once, then
`exec python -I /app/run_daily.py --log-json`). Deploy from the GitHub repo, attach a **Volume** at
`/data` (env `PRICE_DIR=/data/price MAPS_DIR=/data/maps LEDGER_DIR=/data/ledger
STATE_PATH=/data/state.json`), no secrets. The run takes a few seconds and exits 0.
Note: Railway's config-as-code is deprecated for new services (hard cutoff 2027-01-01); the cron
schedule and start command can always be set in the service settings dashboard instead.
Alternatives: `scheduler/cron.example` (plain cron `30 0 * * *`), `scheduler/github-actions.example.yml`.

## 6. Known limitations / caveats (kept visible)

- **Dukascopy 1m XAU/USD is an OTC spot proxy**, not Eplanet/MT5 and not futures. No tick data.
- Execution model fixed by the frozen engine: $0.20 adverse slippage each side, $0.10/oz round-trip fee,
  next-minute market fill, stop-first on ambiguous bars, one exposure at a time, session-close exit.
- **ATR sizing convention is still open** (ATR stop avg 5.60 USD/oz vs fixed 5.00): both `R` and
  `usd_per_oz` are recorded on every trade.
- The leader's train margin over TIME_EXCLUDE_0004 is **two trade flips** (Nov 17 / Nov 24).
- 2026-12-07..14 is inspected, not pristine; never tune on it. Research on the train partition is closed.
- Map parsing depends on the public Telegram web preview; if the channel format changes the run records
  `map_parse_failed` (raw snippet kept) and stops — never a guessed zone. Weekend/holiday runs record
  `missing_map` rows (expected, harmless, visible).
- Day→map selection rule validated on the 20 published day→map assignments; new post patterns may need
  a look (they surface as `map_parse_failed` / `missing_map`).
- Ledger durability requires the Railway volume; without it the entrypoint re-seeds the committed
  backfill ledger on each run (logs still keep the output).
- **No paper bot → real orders until the gate is met AND the user explicitly reviews execution.**
  Open item for the user: settle the ATR risk-sizing convention; obtain Eplanet/MT5 demo specs.

## 7. Artifacts in this Drive folder

`XAU_paper_ledger_2026-12-15.zip` (full repo, excludes `.git`, `data/`, `state.json`),
`README.md`, `frozen_spec.json`, `SHA256SUMS`, `PAPER_BOT_BUILD_REPORT_2026-12-15.md`,
`HANDOFF_NEXT_AGENT.md`, `ACCEPTANCE_TESTS.md`, `START_HERE_UPDATED_2026-12-15_paper_ledger.txt`,
and the ledger files (`candidates.jsonl`, `summary.jsonl`, `status.jsonl`, `ledger_README.md`).
The canonical START HERE doc (`XAU_AGENT_START_HERE_LATEST_STATUS`) was updated in place: header
line + "Current state" block replaced, new dated entry prepended, all prior entries preserved.
Repo: https://github.com/ah9mohammad-netizen/Gold-Scalp (branch `arena/bff49c21-gold-scalp`;
build v1 = `9f5f170`, docs/manifest commits follow; `SHA256SUMS` inside the zip matches the zip's
own contents).
