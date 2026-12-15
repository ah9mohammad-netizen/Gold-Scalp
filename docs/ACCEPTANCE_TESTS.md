# Acceptance tests T1–T6 — run log (2026-12-15, UTC)

Command: `sh tools/run_acceptance.sh` (stdlib `unittest`, no third-party packages; Python 3.11.2).

```
Ran 42 tests in ~7 s

OK
SHA256SUMS OK (126 files)
```

Fixture data: `tests/fixtures/price/` — 21 UTC days of 1-minute bid/ask XAU/USD candles (the 10
extended-train days, the 4 validation days, the 6 explore days, the 2026-12-15 partial 00:00–07:38Z),
copied from the research bundle (`v2_bundle/input/price`, Round-5 `price_new/`, and the round-3 style
split of the combined Dec 5–14 file). `tests/fixtures/maps/` — the research zone tables
(`map_zone_strength_2026-12-15.csv`, `map_zones_6773_2026-12-15.csv`). `tests/fixtures/published/` —
the published Round-6 `trades_*`, `funnel_*`, `variants_*` and `prospective_dec15_partial_round6.json`.

## T1 — Engine reproduction (hard gate): PASS

`tests/test_t1_engine_reproduction.py` (6 tests). The frozen engine (`engine.py`, sha256
`7a0e096d2228fdd77937b3bbd8ad631bad3f913385a8d370cd20dab6b5a78dea`, 447 lines, byte-identical copy of
the Round-6 `r6_engine.py`) + the 3 arm dicts from `frozen_spec.json` reproduce the published
extended-train trades **trade-for-trade** — compared on
`(day, map, zone, side, entry_time, exit_time, R, entry, exit, stop, target, stop_dist, tp_dist,
exit_reason, spread, entry_hour, entry_delay)`:

| Arm | Frozen variant | n | total_R | mean_R |
|---|---|---:|---:|---:|
| LEADER | TIME_EXCLUDE_0004_ATR2.0 | 10 | +13.3348 | +1.3335 |
| INCUMBENT | INCUMBENT | 13 | +4.2200 | +0.3246 |
| TIME_EXCLUDE_0004 | TIME_EXCLUDE_0004 | 10 | +7.4000 | +0.7400 |

Also verified trade-for-trade: validation (LEADER 4 / −1.297, INCUMBENT 6 / +5.64, T0004 4 / +4.76)
and explore (LEADER 3 / +0.5263, INCUMBENT 10 / −4.6, T0004 3 / +2.82), plus the partition totals in
`variants_validation_r6.csv` / `variants_explore_dec07_14_r6.csv`.

## T2 — Single-day reproduction, 2026-12-15 partial: PASS

`tests/test_t2_dec15_partial.py` (8 tests). Real CLI run:

```
$ python3 -I run_daily.py --date 2026-12-15 --no-fetch --partial --backfill \
    --price-dir tests/fixtures/price \
    --zones-csv tests/fixtures/maps/map_zones_6773_2026-12-15.csv
2026-12-15 LEADER n=0 total_R=0.00 mean_R=0.00 win=0.0% maxDD=0.00
2026-12-15 INCUMBENT n=1 total_R=-1.06 mean_R=-1.06 win=0.0% maxDD=-1.06
2026-12-15 TIME_EXCLUDE_0004 n=0 total_R=0.00 mean_R=0.00 win=0.0% maxDD=0.00
2026-12-15 run_id=2026-12-15-v1 version=1 maps=['6773'] bars=459 rows=18 partial=True backfill=True -> ledger appended
```

The INCUMBENT ledger row (quoted, trimmed to the trade fields):

```json
{"run_id":"2026-12-15-v1","trade_date":"2026-12-15","arm":"INCUMBENT","backfill":true,"is_partial":true,
 "map_id":"6773","zone_index":18,"zone_low":3693.0,"zone_high":3694.0,"strength":"max","side":"buy",
 "stage":"signal","touch_utc":"2026-12-15T02:34:00+00:00","break_utc":"2026-12-15T03:10:00+00:00",
 "fire_utc":"2026-12-15T03:13:00+00:00","entry_utc":"2026-12-15T03:14:00+00:00","exit_utc":"2026-12-15T03:54:00+00:00",
 "entry":3696.515,"exit":3691.315,"stop":3691.515,"target":3706.515,"stop_dist":5.0,"tp_dist":10.0,
 "atr14_signal":2.249,"spread_entry":0.405,"R":-1.06,"usd_per_oz":-5.3,"exit_reason":"stop"}
```

Matches `trades_INCUMBENT_prospective_dec15_partial.csv` and `prospective_dec15_partial_round6.json`
exactly. LEADER and TIME_EXCLUDE_0004 suppress zone 18 as `filtered_time`
("signal fire bar hour=03 UTC excluded by entry_hour_exclude=[0, 1, 2, 3]") — the hour filter is
evaluated on the **fire bar's** UTC hour (03:13Z), not the entry minute. Funnel stages for the other
max zones (5, 7, 14, 43 `no_touch`; 21 `break_no_retest`) match the published funnel CSVs.

## T3 — Backfill reproduction, 12 sessions: PASS

`tests/test_t3_backfill.py` (9 tests). 2026-12-01..04 (validation), 12-07..11 + 12-14 (explore) and the
12-15 partial run through the CLI with `--backfill` (and `--partial` for 12-15):

| Partition | Days | LEADER | INCUMBENT | TIME_EXCLUDE_0004 |
|---|---|---:|---:|---:|
| validation | 12-01..04 | 4 / −1.2970 | 6 / +5.64 | 4 / +4.76 |
| explore | 12-07..11,14 | 3 / +0.5263 | 10 / −4.60 | 3 / +2.82 |
| 12-15 partial | 1 | 0 / 0 | 1 / −1.06 | 0 / 0 |

Every row carries `backfill:true`; `cum_*` and `gate_progress` stay 0 (backfill is NOT prospective
evidence). All 22 published trades (3 arms × validation + explore + dec15 partial) appear as
`stage:"signal"` rows with the same `(day, map, zone, side, R)`, and no extra signal rows exist.

## T4 — Idempotency: PASS

`tests/test_t4_idempotency.py` (5 tests). Second run on the same date → 0 new bytes in all three files,
exit 0, stdout "already scored". Re-running a final session without `--recompute` → "nothing to do".
`--recompute` appends `version:2` rows with `supersedes:"<date>-v1"` (previous bytes untouched). A
partial run followed by a full-day run appends `version:2` with `supersedes` automatically. A present
`.lock` file fails the run (concurrency guard, exit 1, message logged).

## T5 — Failure modes: PASS

`tests/test_t5_failure_modes.py` (10 tests). Each scenario leaves exactly one `status.jsonl` row and
exits 0 (no crash, no silent skip) — except `spec_mismatch`, which exits 2:

| Test | Scenario | `status` | Notes |
|---|---|---|---|
| `test_missing_price_file` | empty price dir | `missing_quotes` | `input_paths.price_dir` recorded; no summary/candidate rows |
| `test_missing_map` | no cache, no posts, `--no-fetch` | `missing_map` | message + paths; no summary rows |
| `test_missing_telegram_network_does_not_crash` | `--no-fetch` and no data (offline) | `missing_map` | never an `error` crash |
| `test_posts_json_without_map_for_date_is_missing_map` | `--posts-json` fixture subset | `ok` / `missing_map` / `map_parse_failed` | whichever the subset yields; must be a logged status |
| `test_unparseable_map_posts_json` | post with no parseable zones | `map_parse_failed` | `raw_text_snippet` kept |
| `test_corrupt_cached_map_csv_fails_loudly` | cached CSV without the zone schema | `map_parse_failed` | loud failure, never silently ignored; no summary rows |
| `test_partial_quotes_without_flag_is_partial_only` | Dec-15 quotes stop 07:38Z, no `--partial` | `partial_only` | `bar_count:459`, `last_utc:2026-12-15T07:38:00+00:00` |
| `test_too_few_minutes_is_missing_quotes` | 119-minute file on a closed day | `missing_quotes` | message mentions `--partial` |
| `test_spec_drift_aborts_and_force_spec_logs` | tampered `frozen_spec.json` | `spec_mismatch` then `ok` | exit **2**; `--force-spec` continues and logs `spec_override:true` on summary + candidates |
| `test_dry_run_writes_nothing` | `--dry-run` | — | prints the plan, ledger dir not even created |

## T6 — Manifest + append-only ledger: PASS

`tests/test_t6_manifest_append_only.py` (4 tests). `SHA256SUMS` lists all 126 tracked files (source,
spec, docs, scheduler, tests incl. fixtures, committed ledger + snapshots, tools); every hash matches;
`python3 tools/make_manifest.py --check` → `SHA256SUMS OK (126 files)`; `sha256sum -c SHA256SUMS` works
from the repo root. The committed ledger files are valid JSONL with `schema: xau_paper_ledger/v1` and
the full provenance fields; a `--recompute` run appends bytes and never rewrites earlier lines.
