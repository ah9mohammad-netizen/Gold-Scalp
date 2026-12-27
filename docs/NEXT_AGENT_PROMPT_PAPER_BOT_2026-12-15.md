# NEXT-AGENT PROMPT — build the 24/7 paper-trading bot + evidence ledger (XAU/USD treasure-map program)

**Hand this prompt to the next agent together with the XAU/USD research record. Your job is to write the code for the 24/7 paper bot and its evidence logging. This is a measurement instrument, NOT a live trading system.**

---

## 0. Who you are and what you must deliver

You are the next agent on a multi-round research program (XAU/USD "treasure map" breakout/retest strategy, Dukascopy 1m proxy data). Rounds 3–6 are complete; Round 6 closed research: no further variants should be searched on the training data. What is missing is **prospective evidence**, which only a paper-trading ledger can produce.

**Deliverable:** a small, self-contained Python package (suggested repo name `xau_paper_ledger`) that runs **once per day per trading session**, scores the frozen strategy on the session that just closed, and **appends structured rows to an append-only ledger**. It must:

1. Fetch/assemble the day's inputs: the day's **map zones** (public Telegram map post) and the day's **1-minute XAU/USD bid/ask quotes** (Dukascopy public data).
2. Run the **frozen engine** (exact semantics from `r6_engine.py`, see §3) for **exactly three ledger arms** (§4):
   - `LEADER` = `TIME_EXCLUDE_0004_ATR2.0` (the leading candidate),
   - `INCUMBENT` (historical control),
   - `TIME_EXCLUDE_0004` (lower-DOF alternative).
3. Write an **append-only JSONL ledger** with one row per candidate signal *and* per suppressed candidate (with the reason), plus a one-line daily summary per arm.
4. Be idempotent, failure-safe, and auditable (§6–§8).
5. Run unattended 24/7 at ~$0: recommended a **daily scheduled run** (cron / GitHub Actions / any scheduler), see §9.

**Hard boundaries (never violate):**
- **NO account, NO broker connection, NO credentials, NO orders, NO money movement.** Read-only public data only (Dukascopy candles; public Telegram web page). Never ask for or store passwords/keys.
- **NO strategy changes / tuning / new variants.** The three arm parameter dicts are frozen (§4). Your code must reproduce the published numbers exactly (§5 acceptance test) and must refuse to run if the frozen spec hash differs from the expected value unless `--force-spec` is passed (log it).
- **NO claims of profitability.** The evidence gate is NOT met (§2). You are building the instrument that measures it.
- Preserve the existing research bundle unchanged; put your new code in its own folder/repo and upload deliverables to a new Drive folder.

---

## 1. Where everything lives (authoritative inputs)

Google Drive (all under the user's Drive; use the google_drive connector to download by ID, or ask the user for copies):

| Item | Drive file/folder ID | What it is |
|---|---|---|
| **START HERE (read this first)** `XAU_AGENT_START_HERE_LATEST_STATUS` | `15JIsSWUWQFVhp73u-YpUkSY3yeAegoWkEI-7o7jHFl4` | canonical status index, round 6 update (08:21Z 2026-12-15) |
| Round-6 folder (most recent) | `1MFWUGNbjUaPlaKD6xHZC3r6J22mSRo8t` | report, protocol, frozen tracking set, design note, handoff, 170-file zip |
| **Paper-ledger design note** | `1LHMcodj1NSJuscdFjQsJk72STUWuR_ri` | the design this prompt implements — read it |
| Round-6 report | `1D0MK0YghPyzSFUzNkg01IkoHIu566Mm6` | what was tested, what failed, caveats |
| `frozen_tracking_set_round6.json` | `1Wy2RTt6bmtPOtli9JqeJ5OHiHsMIoVg5` | **the frozen arm parameter dicts** (source of truth) |
| Round-6 zip | `1qSoGdB3m7eX4YNgUA3SKm-1GkxzB8ZjL` | code `r6_engine.py`, results, figures (same content as workspace `work/r6/`) |
| Round-5 folder | `18V3Qt444dhw0Te7RE-3tcl9GgiWrUEAg` | stress-grid ranking + MC (the leader's provenance) |
| **v2 authoritative bundle (input data + map parser code + zone CSV format)** | zip `1Tg55Y0U-QgoPQuQVqW9MzKL_Mh6AhFjB` | `input/price/xauusd_1m_{bid,ask}_{date}.csv`, `output/map_zone_strength_2026-12-15.csv`, `code/build_map_zones.py`, `RUNBOOK` |
| Existing 12-15 map zones CSV (example of the parser output) | `1PwgWSsDKmas-uRPqd9Cwae5n-XZkWaJe` | zones for map 6773 (`map_zones_6773_2026-12-15.csv`) |
| Round-3 folder (controls, old) | `1g__cVwqGk6RdH_97hZmmCo3-Mc1pi7R-` | round-3 report + protocol (do not re-use parameters not in the frozen set) |

Workspace copies if you run in the same sandbox: `/home/user/work/r6/` (engine + protocol + results), `/home/user/downloads/v2_bundle/` (data + parsers), `/home/user/google_drive/` (downloaded docs; note the connector writes downloads there).

**Data facts you can rely on** (confirmed in rounds 4–6):
- Price files: `input/price/xauusd_1m_bid_{YYYY-MM-DD}.csv` and `..._ask_{YYYY-MM-DD}.csv` with columns `timestamp_utc,open,high,low,close,volume`; one row per minute (1380 rows for a normal day: 23h, there is no 1h break; some days are shorter — 1320/1230/1185 rows were observed).
- Dec 5–14 days are only inside the combined `input/xauusd_1m_{side}_2026-12-05_2026-12-14.csv`; split by date if you need them for backfill (round-3 convention; round-5/6 `score_round*.py` show the exact split code).
- Nov 17/23/24 full days and Dec 15 partial (00:00–07:38Z, 459 rows) were fetched 2026-12-15 via `dukascopy_python.fetch_candles` — see `/home/user/work/fetch_missing_days.py` (pattern: instrument `XAU-USD`, interval 1, `TimeUnit.MINUTE`, offer_side BID/ASK, start/end UTC; ~1 s per hour of data; package NOT persisted in site-packages — `pip install dukascopy-python` at start).
- Zones: the parsed map format (`map_zone_strength_*.csv` columns: `map_id,map_url,map_post_time_utc,trading_date_utc,zone_index,zone_low,zone_high,color,strength,marker_sequence,marker_source_lines,zone_source_line,source_text,parse_confidence`). Only `strength == "max"` zones are used by the frozen strategy (see engine). Map posting time is the previous evening UTC; a zone cannot be traded before `map_post_time_utc`.
- New maps: the public Telegram channel page `https://t.me/s/sabtenam_trade` (map posts are images + text containing zone ranges like `3814 - 3815` with trailing 🔵/🔴 markers; parser logic is in `v2_bundle/code/build_map_zones.py` — reuse/extend it, do not re-invent the format). The admin "trading date" is inside the Persian header text, not the UTC post time.

---

## 2. Read these before coding (context, caveats, the gate)

1. `START_HERE_LATEST_STATUS` (canonical index) — the single source of truth for state.
2. `PAPER_LEDGER_DESIGN_NOTE_2026-12-15.md` — the design you are implementing (daily retrospective run, JSONL ledger, $0).
3. `ROUND6_REPORT_2026-12-15.md` + `HANDOFF_NEXT_AGENT.md` — what the leader is and what the caveats are.
4. `frozen_tracking_set_round6.json` — arm definitions (use these dicts verbatim).
5. `protocol_round6.json` — the protocol conventions (definitions of filters/stops, stress grid, promotion rule).

**The leading candidate (unchanged since Round 5): `TIME_EXCLUDE_0004_ATR2.0`**
- Trigger: the incumbent breakout-retest rule (1-minute max/red zones; $0.00 break buffer; retest = price comes back within `pen`=$1.00 of the broken zone edge within `wait_min`=180 minutes of the break; confirmation = 2 closes beyond `cb`=$0.50 past the zone edge; entry = **next-minute market fill** after the confirmation bar (the "fire bar"), `skip 0` minutes).
- **Time filter:** skip any signal whose **signal (fire) bar's UTC hour is 00, 01, 02 or 03**.
- **Stop/target:** stop distance = **2.0 × ATR14** computed on 1-minute **midpoints** at the signal (fire) bar (14-bar simple average of true range including gaps from the previous close); **target = 2.0 × stop distance**; R denominator = the stop distance.
- Execution model (same for all arms) — exact engine semantics, do not paraphrase when coding: **entry fill** at the next-minute **ask open** for buys / **bid open** for sells, plus **adverse slippage $0.20** (`entry = (ask.open if buy else bid.open) + slip*direction`, direction=+1 buy, −1 sell); **exit monitoring** uses `_side_ohlc(q, side)` = **bid OHLC for a buy** and **ask OHLC for a sell** (a long is closed at the bid, a short at the ask); exit **fill** = stop price or target price minus $0.20 slippage (`xp = fill − slip*direction`); **round-trip fee $0.10/oz**; **stop-first** if a bar touches both stop and target (`stop_ambiguous_stop_first`); one position at a time (a signal at/before the previous exit bar is `overlap_suppressed`); unresolved → exit at **session close** (last bar's side-specific close − slip). R = ((exit − entry) × direction − fee) / stop_distance. "base" costs = slip 0.20, fee 0.10; "doubled" stress = 0.40/0.20 (ledger records base; stress cells are only for periodic reports).
- ATR undefined at signal → suppressed `filtered_no_atr` (should not happen on real sessions).
- **The 3 arms to score every day (exactly these, from `frozen_tracking_set_round6.json["tracking_set"]`):**
  - `LEADER` = `TIME_EXCLUDE_0004_ATR2.0`
  - `INCUMBENT` (no filters, fixed $5 stop / $10 target)
  - `TIME_EXCLUDE_0004` (hour filter only, fixed $5/$10)
  Use the exact parameter dicts from the file. Do NOT add other variants (round 6 scored STRUCT_STOP_2.0 / SPREAD_EXCLUDE_0.60 / combo / breakeven — all rejected).

**Evidence gate (NOT met; your ledger measures progress toward it):** ≥100 prospective trades across ≥20 sessions, positive net expectancy after doubled costs and worst-case fills, positive on a majority of sessions, session-clustered 95% CI excluding zero. Prospective = a session that was genuinely unseen when scored (map 6773 / 2026-12-15 was the first; everything before Dec 15 is not prospective). **No paper bot → real orders until the gate is met AND the user reviews execution explicitly.** Do not promise returns.

**Known caveats to keep visible in logs/README (do not hide):** the leader's train margin is 2 trade flips (Nov 17/Nov 24); validation −1.30R/4; explore +0.53R/3 but −6.63 USD/oz; ATR stop avg 5.60 USD/oz vs fixed 5.00 → **settle sizing convention** (fixed USD risk vs fixed fractional) — log both R and USD/oz per trade so either can be reconstructed.

---

## 3. The frozen engine you must reuse (not rewrite semantics)

The verified engine is `r6_engine.py` (446 lines; workspace `/home/user/work/r6/r6_engine.py`, in the Round-6 zip under `code/`; file sha256 `7a0e096d…` at time of writing — record the sha in your repo and warn if changed). It is a port of rounds 3–5 and re-verified trade-for-trade against all 10 carried variants (`work/r6/results/round6_port_verification.json`). Key API (read the source; do not guess):

```
load_days(days) -> {date: seq}          # seq = list of per-minute dicts {t, q:{bid:{o,h,l,c},ask:{...}}, m:{...}} from bid+ask CSVs
load_zones(maps) -> {date: [zone,...]}  # zone dicts with lo, hi, pub (post time), strength, map_id, zone_index
candidates(seqs, byday, p) -> (canddata, funnel)   # trigger + filters; funnel per zone: stage in {no_touch, touch_no_break, break_no_retest, retest_no_confirm, signal, filtered_time, filtered_drift, filtered_drift_zero, filtered_drift_undefined, filtered_no_atr, filtered_open}
simulate(canddata, p, slip, fee, gap_mode="fixed", entry_delay=0) -> (trades, suppressions)
stats(trades) / cluster_ci(trades)
```

Behavioral conventions you MUST preserve (they are the "frozen semantics"):
- `bars_for(seq, tf=1)` — 1-minute bars built from midpoints (bid+ask)/2; a bar is valid only when its minute is complete (all minutes present); `trigger()` iterates bars after the touch bar.
- `find_touch`: first minute after `pub` where the bar's low ≤ zone_hi and high ≥ zone_lo; approach side from the previously seen close (down if prev close > hi; up if prev close < lo; else by which half of the range the close is in). `side` = buy if approach up else sell.
- Break: close beyond zone edge by `break_buf`; retest within `wait_min` at `pen` penetration; confirmation `confirm` closes beyond `cb`; fire bar index = bar's `last` minute index; entry minute = fire + 1 + entry_delay.
- `atr14_series(seq)`: TR on midpoints, 14-bar simple mean, defined from index 13 onward; `sl = atr_k*atr`; `tp = tp_mult*sl`.
- `simulate`: entry fill uses **ask open** (buy) / **bid open** (sell) plus `slip*direction` (direction=+1 buy, −1 sell); exit checks use `_side_ohlc` (**bid** for buy, **ask** for sell — verify in source!); gap modes: fixed (fill at stop/target), gap_open, bar_extreme (fill at bar low/high for stops — stress only); stop-first ambiguity sets exit_reason `stop_ambiguous_stop_first`; unresolved → `session_end` at last bar close − slip.
- `entry_hour_exclude` is evaluated on the **fire bar's UTC hour** (not the entry minute's hour — they can differ at an hour boundary; copy the engine).
- Round-6 additions (not used by the 3 ledger arms): `sl_mode="struct"`, `breakeven_at_R`, `atr_cap`, `time_stop_minutes` — harmless to keep in the code, do not enable for ledger arms.

**Recommended implementation strategy:** copy `r6_engine.py` into your repo as `engine.py` (keep the file byte-identical if possible, or record a diff), import it, and only write the *daily orchestration, ledger, fetch/parse, validation* around it. Do NOT reimplement the trigger from prose — the risk of silent divergence is the main failure mode of this project.

---

## 4. What the daily run must do (spec)

**Name:** `run_daily.py` (CLI). One run per closed trading session.

**Inputs:**
- `--date YYYY-MM-DD` (the trading session date; default: the most recent UTC day that has a complete Dukascopy file, or yesterday UTC).
- `--no-fetch` (use local files only), `--dry-run`, `--force-spec`.
- paths: `--price-dir`, `--maps-dir` (or a zone CSV), `--ledger-dir` (default `ledger/`), `--state` (default `state.json`).

**Pipeline:**
1. **Resolve the session date & guards.** If the date's price file is missing or the day is incomplete (fewer than, say, 1000 minutes and it is not today's partial), write a `status:"missing_quotes"` row and stop gracefully (see §6). If the map for that date is missing → `status:"missing_map"`. Never silently skip. Record UTC run time.
2. **Load price data** for the date (Dukascopy 1m bid+ask via `dukascopy_python` if `--fetch`/default and network is allowed; cache to `--price-dir`; record SHA-256 of both files + row counts + first/last timestamp in the ledger).
3. **Load the day's map zones.** Preferred: a zones CSV for that date (`map_zones_{mapid}_{date}.csv` — same schema as the bundle `map_zone_strength_*.csv`). If not present: parse the public Telegram map post for that date with a parser adapted from `v2_bundle/code/build_map_zones.py` (Persian-digit normalization, gold section only, zone range regex `(\d{3,5})\s*[-–—]\s*(\d{3,5})`, `strength` from trailing 🔵/🔴 markers, map post time from the message timestamp). **Never invent zones**; if the parse is uncertain (no map / ambiguous), write `status:"map_parse_failed"` with the raw text snippet and stop that day. Record `map_id`, `map_url`, `map_post_time_utc`, zone count.
4. **Validate the frozen spec** (`frozen_spec.json` in your repo: the 3 arm dicts + engine file sha + protocol ids). If the saved spec hash ≠ the expected one and `--force-spec` is absent → abort with a clear error.
5. **Run the 3 arms** for that single date with the frozen engine (`candidates()` + `simulate(..., slip=0.20, fee=0.10, gap_mode="fixed", entry_delay=0)`), then compute per-arm per-day stats: `n, total_R, mean_R, median, win_pct, maxDD (within-day), total_USD_per_oz (Σ R×stop_dist), per-trade rows`.
6. **Write the ledger** (§5) — **append-only**; if the date is already in the ledger, do nothing unless `--recompute` (which appends a *new version* row referencing the previous, never edits).
7. **Write/append the daily summary JSON** (`ledger/summary.jsonl`): one line per arm per day + running totals per arm since the first prospective date; and a **prospective counter**: how many prospective sessions/trades since 2026-12-15 (the gate needs ≥100 / ≥20).
8. **Print a short human line per arm** to stdout (for the scheduler log): e.g. `2026-12-15 LEADER n=0 total_R=0.00 | INCUMBENT n=1 total_R=-1.06 | ...`
9. Exit 0 on success; nonzero only on a code error (missing data is recorded as a ledger row, not a crash).

**Idempotency:** key = `(trade_date)` per arm; re-running the same date with same inputs produces zero new rows and prints "already scored". Partial-day runs are allowed (`--partial` flag; must mark `is_partial:true` and `expected_finalization:"pending"`; the final full-day run appends a `supersedes` row) — the Dec 15 pre-close partial (00:00–07:38Z) is the precedent.

---

## 5. The ledger schema (this is the "good logging data for later improvements" — get this right)

**`ledger/candidates.jsonl`** — one JSON object per line per (date, arm, zone candidate) — **every touched zone**, with stage/reason and (if a trade) the full trade record. Required fields:

```json
{
  "schema": "xau_paper_ledger/v1",
  "run_utc": "2026-12-16T00:30:05Z",
  "trade_date": "2026-12-15",
  "arm": "LEADER",
  "map_id": "6773",
  "map_post_time_utc": "2026-12-14T23:16:18+00:00",
  "zone_index": 12, "zone_low": 3814.0, "zone_high": 3815.0, "strength": "max", "side": "buy",
  "stage": "signal|no_touch|touch_no_break|break_no_retest|retest_no_confirm|filtered_time|filtered_spread|filtered_drift|filtered_drift_undefined|filtered_drift_zero|filtered_no_atr|overlap_suppressed|no_next_minute",
  "reason_detail": "optional free text (e.g. 'fire bar hour=00 UTC excluded')",
  "fire_utc": "2026-12-15T03:14:00+00:00", "entry_utc": "...", "exit_utc": "...",
  "entry": 0.0, "exit": 0.0, "stop": 0.0, "target": 0.0, "stop_dist": 0.0, "tp_dist": 0.0,
  "atr14_signal": 0.0, "spread_entry": 0.0, "entry_delay_min": 0,
  "R": 0.0, "usd_per_oz": 0.0, "exit_reason": "target|stop|stop_ambiguous_stop_first|session_end|stop_be|time_stop",
  "is_partial": false, "supersedes": null,
  "inputs": {"bid_sha256": "…", "ask_sha256": "…", "bid_rows": 1380, "ask_rows": 1380, "first_utc": "...", "last_utc": "...", "zones_sha256": "…"},
  "engine_sha256": "…", "spec_sha256": "…", "protocol_ref": "protocol_round6.json",
  "code_version": "git:<commit or 'unversioned'>"
}
```

Notes:
- `stage` for a *filled* candidate = `signal`; suppressed candidates carry their filter/skip reason (enumerate exactly the engine's reasons: `filtered_time`, `filtered_spread`, `overlap_suppressed`, `no_next_minute`, `filtered_no_atr`, etc. — copy from the engine, do not invent new labels).
- Every trade must include **both `R` and `usd_per_oz`** (= R × stop_dist) — the sizing-convention question is still open; do not collapse to one.
- `inputs` hashes make the row reproducible from raw data months later (hash both bid and ask files + the zones CSV, record rows + first/last UTC).
- Store the **touch/context** too if cheap (e.g. `touch_utc`, `break_utc`) so later improvement ideas can be evaluated on paper-only features without re-parsing ancient Telegram.

**`ledger/summary.jsonl`** — one line per (trade_date, arm):

```json
{"schema":"xau_paper_ledger/v1","run_utc":"...","trade_date":"2026-12-15","arm":"LEADER",
 "n":0,"total_R":0.0,"mean_R":0.0,"win_pct":0.0,"maxDD_R":0.0,"total_usd_per_oz":0.0,
 "cum_n":0,"cum_total_R":0.0,"cum_sessions":1,"is_partial":true,
 "gate_progress":{"prospective_sessions_since_2026_12_15":1,"prospective_trades_since_2026_12_15":0}}
```

**`ledger/status.jsonl`** — one line per run for incidents: `status` in {`ok`, `missing_quotes`, `missing_map`, `map_parse_failed`, `spec_mismatch`, `partial_only`, `error`} with a message; plus a `run_utc`, `trade_date`, and the input paths tried. This is how a missed day stays visible (never silent).

**`ledger/README.md`** in the repo: a 20-line explanation of the schema + how to read `total_R` / `usd_per_oz` + that this is paper evidence only.

Also: **`ledger/snapshots/`** — optional daily copy of the 3 CSV inputs' hashes (not the whole files; the files are large).

---

## 6. Failure handling / edge cases (must be coded, must be tested)

1. **Dukascopy fetch fails or is partial** (e.g. today not yet closed, or missing minutes): record `status:"missing_quotes"` or run `--partial` with explicit `is_partial:true`; never infer missing bars; the engine's `bars_for` already drops incomplete minutes — record `bar_count` and `first/last`.
2. **No map for the date** (weekend/holiday, delayed post, removed post): `status:"missing_map"`; a map published *after* the day's trading window starts must still be honored — zones can only be touched after `map_post_time_utc` (the engine already does `x["t"] < z["pub"]` skip), but the ledger should note `map_posted_after_session_start: true` if relevant.
3. **Telegram page changes / parse ambiguity / non-gold sections / Persian digits**: fail loudly (`map_parse_failed`) with the raw text stored in `status.jsonl`; never guess a zone.
4. **Double run for the same date**: idempotent no-op (see §4.6); concurrency: use a lockfile.
5. **Timezone**: everything UTC; the "session date" = the UTC calendar date of the quotes; do not use local time.
6. **Holidays / short days** (some days have 1185–1320 bars): the engine's `session_end` exit handles it; record bar counts.
7. **Clock**: `run_utc` from the machine clock; if the scheduler runs just after midnight UTC it may catch yesterday's incomplete copy — guard: only treat a date as closed if the last quote is ≥ 23:55 UTC of that date OR explicitly `--partial`.
8. **Spec drift**: if the spec/engine hash changes, abort (see §4.4) — prevents silent strategy creep.
9. **No network**: `--no-fetch` mode must work from a local price/map cache; document the cache layout.

---

## 7. Acceptance tests (the next agent must run these and paste results into the repo README/handoff)

**T1 — Engine reproduction (hard gate).** With the frozen engine and the 3 arm dicts, reproduce the published Round-6 extended-train numbers **trade-for-trade**: LEADER n=10, total +13.3348R, mean +1.3335; INCUMBENT n=13, +4.2200R; TIME_EXCLUDE_0004 n=10, +7.4000R (round-6 `results/trades_*_exttrain.csv` in the zip; compare tuples (day, map, zone, side, entry_time, exit_time, R)). If your harness doesn't match byte-for-byte, your orchestration is wrong — fix before proceeding.
**T2 — Single-day reproduction.** Run your `run_daily.py` logic on 2026-12-15 partial (quotes 00:00–07:38Z, map 6773, from the round-6 `prospective_dec15_partial` results): expect LEADER n=0; INCUMBENT n=1 (−1.06R, 03:14Z entry, stop); TIME_EXCLUDE_0004 n=0. Quote the ledger row.
**T3 — Backfill reproduction (12 sessions).** Backfill 2026-12-01..04 (validation), 2026-12-07..11,14 (explore), 2026-12-15 partial; each ledger arm's totals must equal round-6 `variants_validation_r6.csv` / `variants_explore_dec07_14_r6.csv` / `prospective_dec15_partial_round6.json` for the 3 arms. Tag all rows `backfill:true` — **backfill is NOT prospective evidence** and must never be counted in the gate counter.
**T4 — Idempotency:** run twice on the same date → 0 new rows, exit 0.
**T5 — Failure modes:** simulate missing price file, missing map, unparseable map → exactly one `status.jsonl` row each, nonzero-free exit (0) with clear message.
**T6 — Manifest:** `SHA256SUMS` for your repo; ledger files immutable append-only (verify no rewrites).

---

## 8. Repo layout (suggested)

```
xau_paper_ledger/
  README.md                     # what it is, boundaries, how to run, schema summary, acceptance results
  frozen_spec.json              # 3 arm dicts + engine sha + protocol refs (hash-pinned)
  engine.py                     # copy of r6_engine.py (byte-identical if possible; sha recorded)
  run_daily.py                  # CLI orchestrator (§4)
  fetch_quotes.py               # Dukascopy fetch (pattern from work/fetch_missing_days.py)
  parse_map.py                  # Telegram map parse (adapted from v2_bundle/code/build_map_zones.py)
  ledger/                       # append-only outputs (git-committed): candidates.jsonl, summary.jsonl, status.jsonl, README.md
  tests/                        # T1–T6 as pytest or plain scripts
  scheduler/                    # cron example + GitHub Actions workflow yml
  docs/                         # copy of design note + round-6 report (read-only reference)
```

Scheduler: a `cron` line like `35 0 * * *  cd /path && python -I run_daily.py --date $(date -u -d yesterday +\%F) >> logs/run.log 2>&1` — **or** a GitHub Actions workflow `on: schedule: - cron: '35 0 * * *'` that runs the same command and commits `ledger/`. Pick one, document it; the run is ~2 s/day.

---

## 9. Where to put the results / how to report back to the user

1. Push the repo (or zip it) and upload to a new Google Drive folder **`XAU_paper_ledger_<date>`** nested under the Round-6 folder `1MFWUGNbjUaPlaKD6xHZC3r6J22mSRo8t` (or as the user directs): repo zip, `README.md`, `frozen_spec.json`, the ledger files from the backfill, `SHA256SUMS`.
2. Append a dated entry to the canonical **START HERE** doc (`15JIsSWUWQFVhp73u-YpUkSY3yeAegoWkEI-7o7jHFl4`) — keep all prior text, replace the header "Last updated" line + the "Current state" block, prepend a new "Latest dated update" entry (mirror the style of rounds 5–6; the round-6 START HERE text is in the zip as `START_HERE_UPDATED_2026-12-15_round6.txt`). List the new folder/report/zip links.
3. Write `PAPER_BOT_BUILD_REPORT_<date>.md` + `HANDOFF_NEXT_AGENT.md` in the new folder: what was built, acceptance-test outputs, how to schedule it, what the first ledger rows say, gate progress, known limitations.
4. **Do not** claim any positive expectancy; **do not** start paper orders; **do not** change the strategy. The bot logs; the evidence accumulates via the daily rows; the gate counter lives in `summary.jsonl`.

---

## 10. Things that will go wrong if you're not careful (learned the hard way in rounds 3–6)

- **Do not re-derive the trigger from prose.** Port from `r6_engine.py` and prove it with T1. Past rounds spent significant time on byte-exact reproduction; the published trades (zip `results/trades_*.csv`) are the oracle.
- **The hour filter is on the fire bar's UTC hour**, not the entry minute — a difference matters at :59/:00 boundaries.
- **ATR is on midpoints**, 14-bar simple mean of TR incl. gaps; it exists only from index 13 of the day.
- **Spread filter / drift filter are not used by the 3 arms** (leader only has the hour filter + ATR stop) — do not add them.
- **Partial-day trap:** the Dec 15 scoring at 07:38Z is NOT the closed day; a full-day re-score is still owed (the round-6 handoff says so). If the bot is built before that, run the closed Dec 15 first.
- Numbers in the ledger are *not* an expectation: the train/validation/explore history is small-sample and mixed (leader validation −1.30R/4). The whole point of the ledger is to gather the missing ≥100 prospective trades / ≥20 sessions without tuning.
- Don't put credentials anywhere; the public Telegram page and Dukascopy need none.
- Keep `R` and `usd_per_oz` side by side; do not silently normalise size (the ATR sizing convention is an open question for the user).

---

## 11. One-paragraph summary for pasting into a new chat

> You are continuing a multi-round XAU/USD "treasure map" research program. Rounds 3–6 are done; the leading candidate is frozen: `TIME_EXCLUDE_0004_ATR2.0` (skip entry hours 00–03 UTC; stop = 2.0×ATR14 at the signal bar; target = 2×stop; next-minute market entry, $0.20 slippage + $0.10/oz fee; stop-first; one position). Research is closed (round 6: no promotion). Your job: write the **daily paper-trading ledger bot** — a small Python package that, once per closed session, fetches the day's Dukascopy 1m bid/ask and the day's map zones (public Telegram page), runs the frozen engine (`r6_engine.py`, must reproduce the published trades trade-for-trade) for exactly three arms — LEADER, INCUMBENT, TIME_EXCLUDE_0004 — and appends append-only JSONL ledger rows (every candidate stage/reason + full trade + input hashes) plus daily summaries and a gate counter. No accounts, no credentials, no orders, no strategy changes, no tuning; the evidence gate (≥100 prospective trades / ≥20 sessions) is NOT met and the ledger is how we measure it. Read `START_HERE` doc id `15JIsSWUWQFVhp73u-YpUkSY3yeAegoWkEI-7o7jHFl4`, the round-6 folder `1MFWUGNbjUaPlaKD6xHZC3r6J22mSRo8t` (report, `frozen_tracking_set_round6.json`, `PAPER_LEDGER_DESIGN_NOTE_2026-12-15.md`, the zip with `r6_engine.py` and results), and follow this prompt's schema (§5), tests (§7) and boundaries (§0).
