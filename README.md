# xau_paper_ledger

**A daily paper-trading ledger for the frozen XAU/USD "treasure-map" breakout/retest rule.**
This is a **measurement instrument**, NOT a live trading system and NOT a profitability claim.

Once per closed UTC session the bot:

1. fetches the session's Dukascopy public 1-minute **XAU/USD bid/ask** quotes (no key, no account),
2. loads the session's **map zones** from the public Telegram page `https://t.me/s/sabtenam_trade`
   (parser ported from the research bundle, validated against all 24 published maps),
3. runs the **frozen engine** (`engine.py` — byte-identical copy of the Round-6 research engine
   `r6_engine.py`, sha256 `7a0e096d…`) for **exactly three frozen arms**:
   - `LEADER` = `TIME_EXCLUDE_0004_ATR2.0` (the leading candidate)
   - `INCUMBENT` = fixed $5 stop / $10 target, no filters (historical control)
   - `TIME_EXCLUDE_0004` = hour filter only (lower-DOF alternative)
4. appends rows to an **append-only JSONL ledger** (`ledger/candidates.jsonl`, `ledger/summary.jsonl`,
   `ledger/status.jsonl`).

The evidence gate (**≥100 prospective trades across ≥20 sessions**) is **NOT met**; the ledger is how
it is measured. Nothing here connects to a broker, holds credentials, places orders or moves money.

---

## Hard boundaries (never violated by this code)

- **NO account, NO broker, NO credentials, NO orders, NO money movement.** Public read-only data only
  (Dukascopy candles; public Telegram web page). The code never asks for or stores keys/passwords.
- **NO strategy changes, NO tuning, NO new variants.** The three arm dicts are frozen copies from
  `frozen_tracking_set_round6.json` (§`frozen_spec.json`) and the spec hash is verified on every run —
  a mismatch aborts (`exit 2`, `status:"spec_mismatch"`) unless `--force-spec` is passed (logged,
  `spec_override:true` on every row of that run).
- **NO profitability claims.** Train/validation/explore history is small-sample and mixed
  (leader validation −1.30R/4). Research is closed (Round 6: no promotion).
- **Never invent zones.** An unparseable or missing map is recorded as `map_parse_failed` /
  `missing_map` in `status.jsonl` and the day stops — never a guessed zone, never a silent skip.
- **Everything UTC.** The "session date" is the UTC calendar date of the quotes.
- **Both `R` and `usd_per_oz`** are recorded per trade (the ATR sizing convention is still an open
  question for the user: ATR stop averages 5.60 USD/oz vs fixed 5.00).

---

## Quick start

```bash
pip install -r requirements.txt

# Score yesterday's closed session (fetches quotes + Telegram map live), append to ledger/:
python3 -I run_daily.py

# Score a specific date from the local cache only (no network):
python3 -I run_daily.py --date 2026-12-15 --no-fetch --partial --backfill \
    --price-dir tests/fixtures/price \
    --zones-csv tests/fixtures/maps/map_zones_6773_2026-12-15.csv

# Dry run: compute + print, write nothing:
python3 -I run_daily.py --date 2026-12-10 --no-fetch --dry-run \
    --price-dir tests/fixtures/price \
    --zones-csv tests/fixtures/maps/map_zone_strength_2026-12-15.csv

# Acceptance tests T1–T6 + manifest check:
sh tools/run_acceptance.sh
```

### CLI flags (`run_daily.py`)

| Flag | Default | Meaning |
|---|---|---|
| `--date YYYY-MM-DD` | yesterday UTC | trading session date (UTC calendar date of the quotes) |
| `--no-fetch` | off | use local files only (no Dukascopy / Telegram network) |
| `--dry-run` | off | compute and print, write nothing to the ledger |
| `--force-spec` | off | continue even if the frozen spec/engine hash differs (logged on every row) |
| `--partial` | off | score a session that is not closed yet (`is_partial:true`, `expected_finalization:"pending"`) |
| `--recompute` | off | append a new version for an already-scored date (`supersedes` the previous run) |
| `--backfill` | off | tag rows `backfill:true` — **never counted in the gate counter** |
| `--price-dir` | `data/price` (env `PRICE_DIR`) | per-day quote CSVs `xauusd_1m_{bid,ask}_YYYY-MM-DD.csv` |
| `--maps-dir` | `data/maps` (env `MAPS_DIR`) | parsed-map cache (`map_zones_*.csv`, `posts_*.json`, `html/`) |
| `--zones-csv` | — | explicit zone CSV in the research bundle schema (takes priority) |
| `--posts-json` | — | explicit Telegram posts snapshot JSON (parsed with `parse_map.py`) |
| `--ledger-dir` | `ledger/` (env `LEDGER_DIR`) | append-only output directory |
| `--state` | `state.json` (env `STATE_PATH`) | small run bookkeeping file |
| `--spec` | `frozen_spec.json` | frozen spec file (hash-pinned) |
| `--log-json` | off | also print `LEDGER_JSON {...}` summary lines (scheduler log backup) |

Exit codes: `0` success **or** a recorded data miss (`missing_quotes / missing_map / map_parse_failed /
partial_only` are ledger rows, not crashes); `2` spec mismatch; `1` unexpected error (also recorded as an
`error` status row when possible).

### Pipeline & guards (`run_daily.py`)

1. **Resolve the session date & guards.** Quotes missing → `status:"missing_quotes"`, exit 0. Fewer than
   300 usable minutes on a non-partial run → `missing_quotes`. A session whose quote file ends before
   19:00Z (the earliest natural early close in the research data is 19:44Z) is **not closed** →
   `status:"partial_only"` unless `--partial` is given. Short days (1,000–1,319 bars) are scored normally
   and flagged `short_session:true`.
2. **Load quotes** via `fetch_quotes.py` (Dukascopy via `dukascopy-python==7.0.0`, cached per day, atomic
   write, SHA-256 + rows + first/last UTC recorded in the ledger).
3. **Load the day's map zones** in this priority order: `--zones-csv` → canonical day cache
   `map_zones_day_<date>.csv` → `--posts-json` → `posts_<date>.json` snapshot → cached zone CSVs in
   `--maps-dir` → saved HTML in `<maps-dir>/html/` → live public Telegram page (`?before=` pagination,
   saved as evidence). The parser applies the validated day→map selection rule (see below).
4. **Validate the frozen spec** (`frozen_spec.json`): arm dicts, costs, engine sha256, spec sha256.
5. **Run the 3 arms** with the frozen engine for that single date:
   `candidates()` + `simulate(..., slip=0.20, fee=0.10, gap_mode="fixed", entry_delay=0)`.
6. **Append to the ledger** — see schema below; idempotent; append-only; lockfile guard.
7. Print one line per arm:
   `2026-12-15 LEADER n=0 total_R=0.00 | INCUMBENT n=1 total_R=-1.06 | TIME_EXCLUDE_0004 n=0 total_R=0.00`.

### Idempotency

Key = `(trade_date)`. Re-running a date with identical inputs writes **zero** rows and prints
`already scored`. A partial run is automatically superseded by the final full-day run (`version` +1,
`supersedes:<run_id>`); any other re-score needs `--recompute` (still append-only: a new version row,
history untouched). A crash after appending `candidates.jsonl` still bumps the version on retry.

---

## Ledger schema (`xau_paper_ledger/v1`)

`ledger/candidates.jsonl` — one row per (trade_date, arm, max-strength zone candidate):

```json
{"schema":"xau_paper_ledger/v1","run_utc":"2026-12-15T13:52:42Z","run_id":"2026-12-15-v1","version":1,
 "trade_date":"2026-12-15","arm":"INCUMBENT","backfill":true,"is_partial":true,
 "expected_finalization":"pending","supersedes":null,
 "map_id":"6773","map_post_time_utc":"2026-12-14T23:16:18+00:00",
 "zone_index":18,"zone_low":3693.0,"zone_high":3694.0,"strength":"max","side":"buy",
 "stage":"signal","reason_detail":null,
 "touch_utc":"2026-12-15T02:34:00+00:00","break_utc":"2026-12-15T03:10:00+00:00",
 "fire_utc":"2026-12-15T03:13:00+00:00","entry_utc":"2026-12-15T03:14:00+00:00",
 "exit_utc":"2026-12-15T03:54:00+00:00",
 "entry":3696.515,"exit":3691.315,"stop":3691.515,"target":3706.515,
 "stop_dist":5.0,"tp_dist":10.0,"atr14_signal":2.249,"spread_entry":0.405,"entry_delay_min":0,
 "R":-1.06,"usd_per_oz":-5.3,"exit_reason":"stop","map_posted_after_session_start":false,
 "inputs":{"bid_sha256":"…","ask_sha256":"…","bid_rows":459,"ask_rows":459,
           "first_utc":"2026-12-15T00:00:00+00:00","last_utc":"2026-12-15T07:38:00+00:00",
           "zones_sha256":"…","zones_rows":45,"max_zones":6,"map_ids":["6773"],"…":"…"},
 "inputs_hash":"…","engine_sha256":"7a0e096d…","spec_sha256":"…","spec_override":false,
 "protocol_ref":"protocol_round6.json","code_version":"git:…"}
```

- `stage` = `signal` for a filled candidate, otherwise the frozen engine's own reason label
  (`no_touch, touch_no_break, break_no_retest, retest_no_confirm, invalidated_deep, filtered_time,
  filtered_spread, filtered_drift, filtered_drift_zero, filtered_drift_undefined, filtered_no_atr,
  filtered_open, overlap_suppressed, no_next_minute`) — copied from the engine, never invented.
- Candidate rows are the **max-strength** (`strength == "max"`) zones the frozen rule trades.
- Extra context for later paper-only research: `touch_utc`, `break_utc`, `fire_utc`, `atr14_signal`,
  `spread_entry`, `map_posted_after_session_start`.

`ledger/summary.jsonl` — one row per (trade_date, arm): `n, total_R, mean_R, median_R, win_pct,
maxDD_R, total_usd_per_oz, cum_n, cum_total_R, cum_sessions, gate_progress{…}` plus run metadata.

`ledger/status.jsonl` — one row per run / incident: `status ∈ {ok, missing_quotes, missing_map,
map_parse_failed, spec_mismatch, partial_only, error}`, `message`, `input_paths`, and (for map
failures) `raw_text_snippet` — a missed day stays visible forever.

`ledger/snapshots/<date>_v<k>.json` — input hashes + map-selection provenance for the run.
`ledger/README.md` — 20-line reading guide. The **evidence gate** counter lives in `summary.jsonl`:
`gate_progress.prospective_trades_since_2026_12_15` / `..._sessions_since_2026_12_15` count only rows
with `backfill:false` (and final, not partial) for `trade_date >= 2026-12-15`.

---

## Map parsing and the day→map selection rule (`parse_map.py`)

Ported from the research bundle's `v2_bundle/code/build_map_zones.py` (Persian-digit normalisation,
gold section only — the EUR/USD section after «یورو» is never parsed, zone-range regex
`(\d{3,5})\s*[-–—]\s*(\d{3,5})`, trailing 🔵/🔴 markers → `strength`, CSV columns identical to the
bundle). It reproduces **all 24 published maps (936 zones) field-for-field**.

A day can have several map posts (reposts, full revisions, lower-range continuation posts). The rule
below was validated against **all 20 published day→map assignments** in the Round-6 engine:

1. Candidate posts = gold map posts whose header date («مورخ … (دوشنبه ۱۴ دسامبر)» or a Jalali date)
   resolves to that trading date; a continuation post without a date inherits the latest map date.
   Dated formal headers that parse to zero zones are kept as map posts so they surface as
   `map_parse_failed`, never as a silent `missing_map`.
2. Exact content duplicates (hash of sorted `(zone_index, low, high, strength)`) are dropped, keeping
   the earliest post (5992≡5986, 6570≡6487).
3. If the latest remaining post is a full/complete revision («تمام» / «کامل» / «همه‌ی خطوط») it replaces
   earlier posts (2026-11-11 → `[5280]`).
4. Otherwise the remaining posts are unioned (2026-12-04 → `[5986, 6020]`).
5. A selected map contributing zero `max` zones cannot change the frozen strategy and is dropped when
   another selected map has `max` zones (2026-12-10 → `[6487]`; the 6563 continuation has no max
   zones — including it would have produced a phantom trade), and *is* dropped by (5).

`strength == "max"` comes from the 🔴 marker; the frozen rule only trades red/max zones
(`strength: "max"` in the arm dicts).

---

## Railway: integrated Telegram reader + daily paper ledger

The current Railway deployment is **one always-on service in one Railway project**, using the same `/data` volume for both features:

- `telegram_reader_bot/bot.py` long-polls Telegram and serves read-only `/status`, `/summary`, `/research`, `/history`, `/day`, `/data`, `/bars`, and `/zones` commands. `/data` sends ZIP attachments of the actual volume files (all by default; filter with `/data ledger`, `/data maps`, or `/data research`).
- `railway_worker.py` supervises the Telegram poller, runs the existing `scheduler/entrypoint.sh` once at startup (idempotent catch-up), then daily at **00:30 UTC**, and starts the separate all-day admin-grid research monitor. The frozen engine, arms, and ledger-writing implementation are unchanged.
- `admin_grid_research.py` polls public Telegram posts and fresh 1-minute Dukascopy bid/ask candles throughout the day. It keeps the original 15 admin-map grade-path hypotheses (`RED_ONLY`, `BLUE_ONLY`, `MIXED_MARKS`, `MARKED_GRID`, `FULL_GRID`) separate. Its `REGULARIZED_ADMIN` comparison is only an admin-anchored post-publication geometry control—not an independent system for predicting the admin's grid. It replays the three frozen strategy sets as exploratory paper simulations; results go only to `/data/admin_grid/`, never the frozen `/data/ledger/`.
- `admin_map.py` is the research-only parser/timeline: it accepts the channel's old comma-separated bands, reversed endpoints, and packed repost lines; it retains source post IDs/lines, carries the latest map forward until a later map is published, and uses publication timestamps to avoid look-ahead. `tools/audit_admin_grid_posts.py` inventories the archived channel map posts by date. The daily ledger parser's default behavior remains unchanged.

`Dockerfile` builds the complete app. `railway.json` now starts `python /app/railway_worker.py`; it intentionally has **no Railway Cron Schedule** because the worker stays alive. The supervisor owns the daily timing instead.

### Railway settings

Use the existing Railway project/service and this repository branch (`arena/bff49c21-gold-scalp`):

1. Keep the repository root as the service root and use the root `Dockerfile` / `railway.json`.
2. Attach the existing persistent volume at `/data`; keep `PRICE_DIR=/data/price`, `MAPS_DIR=/data/maps`, `LEDGER_DIR=/data/ledger`, and `STATE_PATH=/data/state.json`.
3. Set the existing Telegram bot's `TELEGRAM_BOT_TOKEN` and `TELEGRAM_ALLOWED_USER_IDS` in Railway Variables. Keep the token secret; the allowlist is numeric Telegram user IDs.
4. In the service Deploy settings, set Start Command to `python /app/railway_worker.py`, clear the Cron Schedule, and use an always-on/On Failure restart policy. If dashboard overrides are present, apply these settings there; the root `railway.json` is the source configuration.
5. Deploy and check logs for `Read-only Telegram ledger bot started` and `[worker] next scheduled ledger run`. Send `/start`, then `/status` and `/history` in the bot's private chat.

**Do not create a second reader service or attach a second volume.** The combined worker reads and writes the same mounted volume in the existing service. `/start` works independently of ledger contents; history commands need the volume. The daily startup catch-up is idempotent and does not alter the frozen strategy.

For debugging: the one-shot frozen-ledger command remains `sh scheduler/entrypoint.sh`; the always-on Railway command is `python /app/railway_worker.py`. The old cron-only deployment walkthrough in `docs/RAILWAY_DEPLOY_AND_AGENT_PROMPT_2026-12-16.md` is historical; follow this section for the integrated deployment.

### Separate admin-grid research paths

The always-on monitor stores raw and HTML-resolved channel posts, its own rolling quote cache, live status, geometry benchmarks, and model trades in `/data/admin_grid/` (`maps/channel_posts.jsonl`, `maps/channel_posts_actual.jsonl`, `maps/html/`, `price/`, `status.jsonl`, `current.json`, `trades.jsonl`, `grid_benchmarks.jsonl`, `grid_trades.jsonl`). `grid_benchmarks.jsonl` reports grid shape only (zone count/width/spacing, distance to admin centers, and overlap); it does not score strategy performance. `grid_trades.jsonl` contains paper simulations for the published admin reference and an admin-anchored regularization control, crossed with the three frozen strategies; it is separate from admin grade-path simulations and `/data/ledger/`. Important: because `REGULARIZED_ADMIN` starts from the already-published map, this is not an independent grid-generation system and cannot establish how to recreate the admin's grid from market data. It is only a geometry/control comparison. The 15 admin grade paths remain correlated alternatives on shared market data; these six rows per date are another overlapping research family. Never pool these rows as independent trades or describe model outcomes as executions.

The existing admin-path progress counters use the monitor's current minimum-bar/session definition and are review reminders only; they do not establish a complete-session evidence gate. Before a conclusion, apply a consistent full-session coverage and missing-data rule, audit map revisions/supersession and quote gaps, and compare arm results on shared signal identities. Geometry similarity and short-sample P&L are not proof that a generated grid or trading strategy is better. No live orders are supported.

Signal rows also include the feed's volume measure and its trailing-20 median ratio when available. This is Dukascopy candle tick-volume, **not centralized XAU/USD traded volume**. Live research cycles require at least 30 bid/ask bars and reject a feed whose newest common bar is over three minutes old; stale-feed intervals do not count toward session coverage. The initial research paths use the frozen rule parameters and vary map-grade inclusion; they do not yet claim to have reverse-engineered the admin's manual map-construction process. No live orders are sent.

---

## Acceptance tests (T1–T8) — results 2026-12-19

`sh tools/run_acceptance.sh` (stdlib `unittest`, 47 tests, ~7 s), plus `PYTHONPATH=telegram_reader_bot python -m unittest discover -s telegram_reader_bot/tests -v` (11 Telegram-reader tests). Both passed on 2026-12-19. `docs/ACCEPTANCE_TESTS.md` contains the T1–T6 protocol; this repo adds T7–T8 below.

| Test | What it proves | Result |
|---|---|---|
| **T1** engine reproduction | frozen engine + frozen arm dicts reproduce the published Round-6 extended-train trades **trade-for-trade** | **PASS** — LEADER n=10 +13.3348R; INCUMBENT n=13 +4.2200R; TIME_EXCLUDE_0004 n=10 +7.4000R (also validation & explore) |
| **T2** single-day reproduction | 2026-12-15 partial (00:00–07:38Z, map 6773) through the real CLI | **PASS** — LEADER n=0; INCUMBENT n=1 −1.06R (buy z18, entry 03:14Z, stop 03:54Z); TIME_EXCLUDE_0004 n=0 |
| **T3** backfill (12 sessions) | 2026-12-01..04, 12-07..11, 12-14 + 12-15 partial through the CLI | **PASS** — day totals equal `variants_validation_r6.csv`, `variants_explore_dec07_14_r6.csv`, `prospective_dec15_partial_round6.json`; all rows `backfill:true`, gate counter stays 0 |
| **T4** idempotency | double run → 0 new rows, exit 0 | **PASS** (+ recompute appends `supersedes`, partial→final supersedes, lockfile guard) |
| **T5** failure modes | missing price, missing map, unparseable map, non-closed session, spec drift, dry-run | **PASS** — exactly one `status.jsonl` row each, exit 0 (`spec_mismatch` exit 2), no crash |
| **T6** manifest & append-only | `SHA256SUMS` over the repo; ledger append-only | **PASS** — manifest check OK; re-runs append bytes, never rewrite |
| **T7** map timeline | reversed range normalization, carry-forward, publication cutoff | **PASS** — 3 focused tests |
| **T8** parallel grid research | 15-path matrix, isolated storage, active map selection, per-arm session progress | **PASS** — 2 focused tests |

Telegram reader tests: **PASS — 11 tests**, including `/research` status and `/data research` export. These validate the interface offline; no Railway deploy or live-feed cycle was performed in this workspace.
### What the backfill ledger says (NOT prospective evidence)

Backfill of the 11 published sessions (all rows `backfill:true`, excluded from the gate counter):
LEADER 7 trades / 11 sessions, total −0.7707R (−18.88 USD/oz); INCUMBENT 17 trades, −0.02R;
TIME_EXCLUDE_0004 7 trades, +7.58R. Per-day LEADER: 12-02 +0.7797, 12-03 −2.0767, 12-09 +1.5570,
12-10 −1.0307, all other days 0 (incl. the 12-15 partial). These reproduce the published
validation/explore numbers exactly (`variants_validation_r6.csv`, `variants_explore_dec07_14_r6.csv`).
**The gate is not met and no profitability is claimed.**

---

## Repo layout

```
xau_paper_ledger/ (this repo root)
  README.md                  this file
  frozen_spec.json           3 frozen arm dicts + engine sha + protocol refs (hash-pinned)
  engine.py                  byte-identical copy of r6_engine.py (sha256 7a0e096d…)
  run_daily.py               CLI orchestrator
  fetch_quotes.py            Dukascopy 1m XAU/USD bid/ask fetch + day cache
  parse_map.py               Telegram map parser + validated day→map selection rule
  ledger/                    append-only outputs (committed): candidates.jsonl, summary.jsonl,
                             status.jsonl, README.md, snapshots/
  tests/                     T1–T8 acceptance tests (stdlib unittest) + fixtures
  scheduler/                 entrypoint.sh (Railway), cron.example, railway.toml.example,
                             github-actions.example.yml, README.md
  docs/                      design note, Round-6 report, handoff, frozen tracking set, protocol,
                             NEXT_AGENT_PROMPT, ACCEPTANCE_TESTS.md
  tools/                     make_manifest.py (SHA256SUMS), run_acceptance.sh
  Dockerfile, railway.json, railway_worker.py   combined always-on Railway deployment
  admin_map.py, grid_research.py, admin_grid_research.py  map adapter, geometry control and paper monitor
  tools/audit_admin_grid_posts.py, docs/ADMIN_GRID_ARCHIVE_REVIEW.md  channel map audit and findings
  telegram_reader_bot/        read-only Telegram user interface (no broker/trading commands)
  requirements.txt           dukascopy-python==7.0.0
  SHA256SUMS                 manifest of every tracked file
```

## Data facts relied on

- Price files: `xauusd_1m_{bid,ask}_{YYYY-MM-DD}.csv`, columns `timestamp_utc,open,high,low,close,volume`,
  one row per minute (1,380 rows for a normal day; 1,180–1,320 on early-close days).
- Dukascopy XAU-USD is an **OTC spot proxy**, not Eplanet/MT5 and not futures; candles are public and
  need no credentials.
- Maps may be published daily or less often and may remain active until replaced. A zone cannot be
  used before its `map_post_time_utc`; the research timeline carries maps forward without applying
  future map updates to earlier bars.
- The research bundle (`_reference/` in the workspace archive) is preserved unchanged outside this repo.

## Who this is for / what happens next

- The ledger accumulates prospective rows; the gate counter in `summary.jsonl` tracks
  ≥100 prospective trades / ≥20 prospective sessions. **No paper bot → real orders until the gate is met
  AND the user reviews execution explicitly.**
- Open question for the user: settle the ATR sizing convention (both `R` and `usd_per_oz` are logged).
- Known caveats kept visible: the leader's train margin is 2 trade flips (Nov 17 / Nov 24); validation
  −1.30R/4; explore +0.53R/3 but −6.63 USD/oz; ATR stop avg 5.60 USD/oz vs fixed 5.00.
