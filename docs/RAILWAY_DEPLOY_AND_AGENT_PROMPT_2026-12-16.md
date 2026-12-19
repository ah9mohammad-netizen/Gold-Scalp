# Railway deployment, performance data, next-agent prompt, and the road to live trading

Date: 2026-12-16 (UTC). Paper ledger v1 (repo `ah9mohammad-netizen/Gold-Scalp`, branch
`arena/bff49c21-gold-scalp`). This is **paper evidence only** — no account, no broker, no
credentials, no orders. The evidence gate is **not met** and no profitability is claimed.

> **Current deployment notice:** The cron-only Railway steps below are historical. The current
> integrated deployment uses the same Railway service for Telegram polling and daily scoring:
> root `railway.json` starts `python /app/railway_worker.py`, there is no Railway Cron Schedule,
> and the worker runs the unchanged `scheduler/entrypoint.sh` at startup and at 00:30 UTC daily.
> Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_ALLOWED_USER_IDS` in Railway Variables. See the current
> deployment section in the root `README.md` and `scheduler/README.md`. Do not follow the older
> instructions below to restore a cron-only Start Command.

---

## Part A — Get the ledger bot running on Railway (step by step)

### A.0 What you need

- The Railway account you already created, logged in with **GitHub** (the repo is public:
  `ah9mohammad-netizen/Gold-Scalp`).
- Nothing else. No API keys, no variables, no secrets: the bot fetches only public data
  (Dukascopy candles + the public Telegram page `t.me/s/sabtenam_trade`).

Three facts to remember before you start:

1. **Use branch `arena/bff49c21-gold-scalp`** — it has `Dockerfile`, `run_daily.py`, `scheduler/`
   and the frozen spec. `main` contains only old CSV data files and **no code**. If Railway
   defaults to `main`, change the branch.
2. **The Dockerfile is auto-detected** (Railway always builds with a Dockerfile if one is in the
   repo), and its `CMD` is already `sh scheduler/entrypoint.sh`, so the build works even if the
   `railway.json` file is ignored.
3. **`railway.json` (Config-as-Code) is deprecated for new services** and may not be applied.
   Set the identical values in the dashboard (Steps A.4) — that is the authoritative place.

### A.1 Create the project from the repo

1. Open <https://railway.com> → **New Project** → **Deploy from GitHub repo**.
2. Pick `ah9mohammad-netizen/Gold-Scalp` (authorise the Railway GitHub app if prompted).
3. Let the service be created (it gets a name like `Gold-Scalp`). If the creation flow asked
   for a branch and you picked `main`, the first build will fail or be useless — `main` has no
   code — just switch the branch now and redeploy. Open the service → **Settings → Source**
   (the connected-repo section):
   - **Deploy trigger branch** = `arena/bff49c21-gold-scalp` (not `main`).
   - Leave **autodeploy** on (every push to that branch redeploys; redeploys never touch the
     volume and cannot corrupt the ledger — rows are append-only and same-input re-runs are no-ops).

### A.2 Build settings (usually automatic — check)

Service → **Settings → Build**:

- **Builder**: `Dockerfile`
- **Dockerfile path**: `Dockerfile`

(Railway detects the `Dockerfile` at the repo root, so this is normally pre-filled. The image is
`python:3.11-slim` + `dukascopy-python==7.0.0`; the first build takes a couple of minutes.)

### A.3 Attach the volume (required — this is the ledger's only durable store)

The volume is what makes the append-only ledger, the price cache and the map cache survive between
runs. Without it, the ledger resets on every deploy/run.

- Command palette (`⌘K` / `Ctrl+K`) → **Volume**, or right-click the canvas → **Volume**,
  connect it to the service, and set the **mount path** to exactly:

  ```
  /data
  ```

- CLI equivalent (optional): `railway volume add --mount-path /data` from a linked project.

The Dockerfile already sets the env vars that point at this mount, so **no variables need to be
added**:

| Variable | Value (baked into the image) | Where it lands on the volume |
|---|---|---|
| `PRICE_DIR` | `/data/price` | `xauusd_1m_{bid,ask}_<date>.csv` + metadata |
| `MAPS_DIR` | `/data/maps` | `posts_<date>.json`, `map_zones_*.csv`, `html/` pages |
| `LEDGER_DIR` | `/data/ledger` | `candidates.jsonl`, `summary.jsonl`, `status.jsonl`, `snapshots/` |
| `STATE_PATH` | `/data/state.json` | last-run state |
| `LEDGER_SEED_DIR` | `/app/ledger` | read-only seed (the committed backfill ledger) |

On the very first run the entrypoint copies `candidates/summary/status.jsonl` from `/app/ledger`
(the committed 11-session backfill) into the empty `/data/ledger` **once**; after that the volume is
the source of truth.

### A.4 Deploy settings — set these in the dashboard

Service → **Settings → Deploy**:

| Setting | Value |
|---|---|
| **Custom Start Command** | `sh scheduler/entrypoint.sh` |
| **Cron Schedule** | `30 0 * * *`  (UTC, daily 00:30 — scores the session that closed yesterday UTC) |
| **Restart Policy** | `Never` |
| Healthcheck | none |
| Serverless | off (irrelevant for a cron service) |

Railway **stages** changes made in the dashboard: press **Deploy** on the banner to apply them.
(If `Never` is not offered on your plan, leave the default `On Failure` — clean runs exit 0 and are
marked Completed either way; check that an error does not restart in a loop.)

> Why these values: Railway cron runs the start command on the schedule and expects the process to
> exit; a run takes seconds. Cron is UTC, minimum 5-minute spacing, fire times can drift by a few
> minutes. If a previous run were still running when the next is due, Railway skips the new one; a
> crashed process would be restarted up to 10 times under `On Failure` — that is why `Never` is
> recommended.

### A.5 Deploy, then do the first (prospective) run

1. **Deploy** the service (Settings changes → Deploy, or **Deployments → Deploy Latest Commit**).
2. Open **Deployments → latest → Logs** and look for a run.
   - Some Railway cron deployments do not run the start command at deploy time; others do once.
     Either way: if you see the arm lines below, the first run already happened. If not, trigger
     one explicitly:
3. **Trigger a run now** (this is the closed 2026-12-15 re-score — the pending finalization):

   ```bash
   railway login
   railway link            # pick the project / environment / service
   railway cron run --service <service-name> --yes
   ```

   (The service's **Cron Runs** tab in the dashboard shows the same runs that
   `railway cron list` shows; `railway cron run` is the reliable way to trigger one.)

   What it does today (run on 2026-12-16, default date = yesterday UTC = **2026-12-15**): fetches
   the full closed 2026-12-15 Dukascopy day and the map (6773, posted 2026-12-14T23:16:18Z), scores
   the 3 frozen arms and appends **version 2** for 2026-12-15 with
   `supersedes: "2026-12-15-v1"` and `is_partial:false, backfill:false` — **the first prospective
   ledger row**. (The earlier partial v1 stays in history and is excluded from the gate.)

   > **If you deploy after 2026-12-16**, the default date is "yesterday", so this first trigger
   > scores the run day's yesterday instead of 2026-12-15. In that case re-score in chronological
   > order, one temporary Start Command run per date (A.8): first `--date 2026-12-15` (supersedes the
   > partial v1), then every day since that you want scored, up to yesterday. The daily cron does
   > **not** back-fill missed days; a missed day shows up as a gap in `summary.jsonl`/`status.jsonl`.

   Expected log lines:

   ```
   seeded /data/ledger/candidates.jsonl from /app/ledger/candidates.jsonl      (first run only, ×3 files)
   2026-12-15 LEADER n=... total_R=... mean_R=... win=...% maxDD=...
   2026-12-15 INCUMBENT n=... total_R=... mean_R=... win=...% maxDD=...
   2026-12-15 TIME_EXCLUDE_0004 n=... total_R=... mean_R=... win=...% maxDD=...
   2026-12-15 run_id=2026-12-15-v2 version=2 maps=['6773'] bars=1380 rows=... partial=False backfill=False -> ledger appended
   LEDGER_JSON {...one summary row per arm...}          (×3)
   ```

   `bars=1380` is a normal full session. A date already scored with identical inputs prints
   `already scored (run_id=...); nothing to do` and writes nothing — that is the idempotency guard,
   not an error.

4. **Verify the volume** (see Part B for all retrieval options):

   ```bash
   railway volume files list /                      # expect: ledger  maps  price  state.json
   railway volume files list /ledger                # expect: candidates.jsonl summary.jsonl status.jsonl snapshots
   ```

   (Paths in `railway volume files` are relative to the volume root = your `/data` mount. If
   `/ledger` returns not-found, run `railway volume browse /` and look at the tree.)

### A.6 What happens every day afterwards

- **00:30 UTC daily** the service runs once and exits. Default date = yesterday UTC.
- On a **Monday–Friday session day**: quotes are fetched (Dukascopy finalises the closed UTC day
  shortly after 00:00Z), the evening-before map is parsed from the public Telegram page (last 3
  pages, saved as `posts_<date>.json` + zone CSVs), the 3 arms are scored, and one row per arm is
  appended to `summary.jsonl`, candidate rows to `candidates.jsonl`, one `ok` row to `status.jsonl`.
- **Weekend runs** (Sat 00:30 = Friday session → normal; Sun 00:30 = Saturday, Mon 00:30 = Sunday):
  no session data → a `missing_quotes` and/or `missing_map` row in `status.jsonl`, exit 0. That is
  the designed "never silently skip" behaviour, not a failure.
- Any missed day, short day or parse failure leaves a `status.jsonl` row (`missing_quotes`,
  `missing_map`, `map_parse_failed`, `partial_only`, `spec_mismatch`, `error`) — see the runbook in
  A.8.
- The gate counters in every new `summary.jsonl` row (`cum_n`, `cum_sessions`, `gate_progress`)
  count only **prospective** rows: `backfill:false AND is_partial:false AND trade_date >= 2026-12-15`.

### A.7 Optional: check from the CLI

```bash
railway logs --service <svc> --latest --lines 400     # latest deployment logs (arm lines + LEDGER_JSON)
railway cron list --service <svc>                     # recent runs, status, duration; prints a ready logs command
railway cron list --service <svc> --json --limit 1    # machine-readable
railway status                                        # linked project/service
```

### A.8 Runbook — fixing a day without waiting for the schedule

The normal start command is `sh scheduler/entrypoint.sh` (no arguments → yesterday UTC). To run a
specific date, temporarily override the **Custom Start Command**, press **Deploy**, trigger a run
(`railway cron run --service <svc> --yes`), confirm in the logs, then set the Start Command back to
`sh scheduler/entrypoint.sh` and Deploy again.

| Situation (status row) | What to do |
|---|---|
| Pending 2026-12-15 finalization, or any **missed day** | Start Command `sh scheduler/entrypoint.sh --date 2026-12-15` → Deploy → trigger run. Full day, **no** `--backfill`, **no** `--partial`. Idempotent if already done. |
| `partial_only` (the cached quote file for that date stops before 19:00Z) | A cached partial file is never overwritten automatically, so refresh it first: set Start Command to `python3 -I /app/fetch_quotes.py --date <DATE> --price-dir /data/price --overwrite` → Deploy → trigger run (prints the row counts/last UTC); then set Start Command to `sh scheduler/entrypoint.sh --date <DATE>` → Deploy → trigger run; then restore `sh scheduler/entrypoint.sh` → Deploy. |
| `missing_map` (map post not found on the fetched Telegram pages) | Re-run with more pages: `sh scheduler/entrypoint.sh --date <DATE> --telegram-pages 8`. If the channel really published no map for that date, the row stays `missing_map` — do **not** invent zones. |
| `missing_quotes` (Dukascopy fetch failed) | Re-run the date (quotes are re-fetched automatically when the file is absent). |
| `map_parse_failed` | Read the `message`/snippet in the `status.jsonl` row; the Telegram page format may have changed — do not patch the parser to force a trade. |
| `spec_mismatch` (exit 2) | The frozen spec/engine hash drifted. **Do not** add `--force-spec`. Check which file changed (the row records the hashes); the repo must stay at engine `7a0e096d…` / spec `b66e29de…`. |
| Run stuck "Active" | A run takes seconds; if a deployment hangs, redeploy it. A new scheduled run is skipped while the previous one is Active. |
| `error` | The traceback is in the status row; report it rather than editing the ledger. |

Never pass `--backfill` for a prospective session (it excludes the row from the gate), and never
pass `--partial` for a closed day.

> Note on CLI paths: `railway run` runs locally, not in the container, so it cannot see `/data`.
> Use the volume tools (Part B) to read/download, and the temporary Start Command above to run.

---

## Part B — How to get the performance data

The ledger lives on the volume at **`/data/ledger`** (the volume is the durable source of truth;
Railway logs may be rotated/expired):

| File | One line per | What it answers |
|---|---|---|
| `summary.jsonl` | (trade_date, arm, version) | day totals `n, total_R, mean_R, median_R, win_pct, maxDD_R, total_usd_per_oz, pos_sessions, sessions` + `cum_n, cum_total_R, cum_sessions` + `gate_progress` |
| `candidates.jsonl` | (trade_date, arm, zone candidate) | every touched zone: `stage` (`signal` = filled, otherwise suppression reason), entry/exit/stop/target, `stop_dist`, `tp_dist`, `atr14_signal`, `spread_entry`, `R`, `usd_per_oz`, `exit_reason`, inputs hashes |
| `status.jsonl` | (run) | `ok` or a visible failure (`missing_quotes, missing_map, map_parse_failed, spec_mismatch, partial_only, error`), message, inputs |
| `snapshots/<date>_v<k>.json` | (run) | input hashes + map-selection provenance |
| `/data/price/`, `/data/maps/` | per day | raw bid/ask CSVs and the day's map posts/zone CSVs (everything needed to re-check a number) |

Rules for reading it: everything is **append-only** — the effective state is the **last line per
(trade_date, arm)**; a re-score is a new `version` with `supersedes: <previous run_id>`; a partial→final
re-score supersedes automatically. **Prospective evidence = `backfill:false AND is_partial:false AND
trade_date >= 2026-12-15`** — nothing else counts toward the gate. `R` uses base costs (slip $0.20,
fee $0.10/oz): `R = ((exit − entry) × direction − fee) / stop_dist`, `usd_per_oz = R × stop_dist`.

### B.1 Quick daily look (logs)

- Dashboard: service → **Deployments** → the run → **Logs**. Each run prints 3 arm lines, one
  `run_id=…` line, and (because the entrypoint passes `--log-json`) one `LEDGER_JSON {…}` line per
  arm — the complete summary row for the day, including `cum_*` and `gate_progress`.
  Daily cron runs appear under the service's **Cron Runs** tab.
- CLI: `railway logs --service <svc> --latest --lines 400` or
  `railway cron list --service <svc>` (prints the exact `railway logs --since … --until …` command
  for a given run).

### B.2 Download the ledger (for record-keeping or to hand to an agent)

```bash
railway login
railway link                                # select project / environment / service
railway volume files list /                 # ledger  maps  price  state.json
railway volume files download /ledger ./ledger_download        # whole ledger directory
# or individually:
railway volume files download /ledger/summary.jsonl ./summary.jsonl
railway volume files download /ledger/status.jsonl ./status.jsonl
railway volume files download /ledger/candidates.jsonl ./candidates.jsonl
```

Interactive alternative: `railway volume browse /` (TUI: browse, download, upload). Dashboard
alternative: open the volume and use its file browser / console to download.

If you also want the raw inputs (so a report can be re-verified end-to-end), download `/price` and
`/maps` too (they grow ~0.2–1 MB per day; the free 0.5 GB volume covers years of ledger rows).

### B.3 Turn the files into the gate-progress numbers

Save as `report.py` next to the downloaded `ledger/` directory and run `python3 report.py ledger`
(standard library only, read-only):

```python
import json, sys
L = sys.argv[1] if len(sys.argv) > 1 else "ledger"
def rows(name):
    try: return [json.loads(l) for l in open(f"{L}/{name}", encoding="utf-8") if l.strip()]
    except FileNotFoundError: return []
summ, stat = rows("summary.jsonl"), rows("status.jsonl")
eff = {}
for r in summ: eff[(r["trade_date"], r["arm"])] = r          # append-only: last line wins
gate = lambda r: not r.get("backfill") and not r.get("is_partial") and r["trade_date"] >= "2026-12-15"
for arm in ("LEADER", "INCUMBENT", "TIME_EXCLUDE_0004"):
    rs = sorted((r for (d, a), r in eff.items() if a == arm and gate(r)), key=lambda r: r["trade_date"])
    n = sum(r["n"] for r in rs); tot = round(sum(r["total_R"] for r in rs), 4)
    print(f"{arm:17s} sessions={len(rs):3d} trades={n:4d} total_R={tot:+.4f} "
          f"pos_days={sum(1 for r in rs if r['total_R'] > 0)}")
print("pending partial:", sorted({d for (d, a), r in eff.items()
                                   if a == "LEADER" and r.get("is_partial") and not r.get("backfill")}))
st = {}
for s in stat:
    if s.get("trade_date", "") >= "2026-12-15": st.setdefault(s["trade_date"], []).append(s["status"])
print("status since 2026-12-15:", {d: v[-1] for d, v in sorted(st.items())})
```

Against the committed (all-backfill) ledger it prints zeros — the expected state today:

```
LEADER            sessions=  0 trades=   0 total_R=+0.0000 pos_days=0
INCUMBENT         sessions=  0 trades=   0 total_R=+0.0000 pos_days=0
TIME_EXCLUDE_0004 sessions=  0 trades=   0 total_R=+0.0000 pos_days=0
pending partial: []
status since 2026-12-15: {'2026-12-15': 'ok'}
```

After the first prospective run you will see the session count rise; the gate counters are met at
**≥100 prospective trades and ≥20 prospective sessions** (the full gate additionally requires
positive expectancy after doubled costs and worst fills, a majority of sessions positive, and a
session-clustered 95% CI excluding zero — those are evaluated in periodic reports, not by the
daily row alone).

Quick `jq` peeks (if you have `jq`):

```bash
tail -n 3 summary.jsonl | jq -c '{trade_date, arm, n, total_R, cum_n, cum_sessions, gate_progress}'
tail -n 5 status.jsonl  | jq -c '{run_utc, trade_date, status, message}'
grep -c '"stage":"signal"' candidates.jsonl     # filled-trade rows across all versions
```

**Bottom line for data:** logs for the daily glance (`LEDGER_JSON`), `railway volume files download
/ledger` for the durable files, `report.py` (or `jq`) for gate progress.

---

## Part C — Paste-ready prompt for the next agent (checking / optimizing)

Hand this to a fresh agent together with the downloaded `ledger/` directory (and, if you have them,
`/data/price` and `/data/maps`). It is deliberately read-only: the strategy is frozen, so
"optimizing" here means checking, diagnosing and proposing *pre-declared* research for a future
protocol — never tuning on the accumulated evidence.

```text
You are the next agent on a frozen XAU/USD "treasure-map" research program. Your job is to CHECK
the prospective paper-trading ledger and report evidence-gate progress. You do NOT change the
strategy.

CONTEXT
- Repo: https://github.com/ah9mohammad-netizen/Gold-Scalp, branch arena/bff49c21-gold-scalp.
  Frozen engine: engine.py sha256 7a0e096d2228fdd77937b3bbd8ad631bad3f913385a8d370cd20dab6b5a78dea.
  Frozen spec: frozen_spec.json (spec_sha256 b66e29de8b2398a93185f99e3b19fc8b96b019fe9d0552e3661bd284b83e0c61).
  Before analyzing, read README.md, ledger/README.md, docs/PAPER_LEDGER_DESIGN_NOTE_2026-12-15.md and
  docs/HANDOFF_NEXT_AGENT_PAPER_LEDGER_2026-12-15.md (if you have the repo checkout).
- Ledger schema xau_paper_ledger/v1, append-only JSONL, everything UTC:
  * summary.jsonl — one row per (trade_date, arm, version). Effective row = LAST line per
    (trade_date, arm). Fields: n, total_R, mean_R, median_R, win_pct, maxDD_R, total_usd_per_oz,
    pos_sessions, sessions, cum_n, cum_total_R, cum_sessions, provisional_partial_*, gate_progress
    {prospective_trades_since_2026_12_15, prospective_sessions_since_2026_12_15,
     gate_sessions_required=20, gate_trades_required=100, gate_counts_met}.
  * candidates.jsonl — one row per (trade_date, arm, zone candidate): stage ("signal" = filled
    trade; anything else = the frozen engine's suppression reason), entry/exit/stop/target,
    stop_dist, tp_dist, atr14_signal, spread_entry, R, usd_per_oz, exit_reason, is_partial,
    backfill, version, run_id, inputs{bid/ask/zones sha256, map_ids, ...}.
  * status.jsonl — one row per run: status ok | missing_quotes | missing_map | map_parse_failed |
    spec_mismatch | partial_only | error, with message and inputs.
  * snapshots/<date>_v<k>.json — input hashes + map-selection provenance.
- Exactly three frozen arms: LEADER (= TIME_EXCLUDE_0004_ATR2.0: skip fire hours 00–03 UTC;
  stop = 2.0 x ATR14 on 1m mids at the fire bar; target = 2 x stop; R = net USD/oz / stop distance),
  INCUMBENT (fixed $5 stop / $10 target, no filters), TIME_EXCLUDE_0004 (hour filter only).
  Costs in the ledger: slip $0.20, fee $0.10/oz. R = ((exit - entry) x direction - fee) / stop_dist;
  usd_per_oz = R x stop_dist. Both are logged because the risk-sizing convention (fixed USD risk vs
  fixed fractional) is still open for the user.
- GATE RULES (frozen_spec.json): prospective = backfill:false AND is_partial:false AND
  trade_date >= 2026-12-15. Backfill rows, partial rows and superseded versions NEVER count;
  everything before 2026-12-15 is backfill (not evidence). The evidence gate = >=100 prospective
  trades across >=20 prospective sessions, positive net expectancy after doubled costs (slip $0.40,
  fee $0.20) and worst fills, positive on a majority of sessions, session-clustered 95% CI
  excluding zero. At freeze the gate was NOT met. The 2026-12-15 partial row (is_partial:true,
  backfill:true) is pending finalization; a full-day re-score supersedes it (version 2).
- Known backfill baseline (backfill:true — NOT evidence): LEADER 7 trades -0.7707R (-18.8781 USD/oz),
  INCUMBENT 17 trades -0.0200R, TIME_EXCLUDE_0004 7 trades +7.5800R over 11 sessions. Leader caveats
  to keep visible: its extended-train margin is two trade flips (Nov 17 / Nov 24); validation
  -1.30R/4 sessions; explore +0.53R/3 (-6.63 USD/oz); ATR stop averages ~5.60 USD/oz vs fixed $5.00.

DATA YOU HAVE
- summary.jsonl, status.jsonl, candidates.jsonl, snapshots/ (attached / in the workspace folder).
- Optional if provided: repo checkout; raw /data/price CSVs and /data/maps day-map CSVs.

BOUNDARIES — NEVER VIOLATE
- No account, no broker, no credentials, no orders, no money movement. Never ask for secrets.
- The strategy is FROZEN: do not change, tune, re-parameterise, add or drop arms or variants, and
  do not re-select on any data — especially the prospective sample and the already-inspected
  2026-12-07..14 block. No tuning.
- Read-only: do not edit or rewrite ledger rows.
- No profitability claims. The gate is not met until all criteria are met; state uncertainty.
- Everything UTC. Keep R and usd_per_oz separate.

WHAT TO DO AND REPORT
1. Integrity: schema/fields; effective-row logic (last line per trade_date,arm); version/supersedes
   chains (12-15 partial v1 -> final v2 expected); duplicates; date gaps; status rows since
   2026-12-15 and what each non-ok one means (weekend missing_map/missing_quotes is expected;
   anything else needs a look); confirm engine_sha256 / spec_sha256 in the rows match the frozen
   values above; confirm no prospective row has backfill:true or is_partial:true.
2. Per-arm performance — prospective only, and the backfill baseline separately (clearly labelled
   NOT evidence):
   - per arm: sessions, trades, total_R, mean_R, median_R, win_pct, maxDD_R, total_usd_per_oz,
     pos_sessions/sessions.
   - per-session table for the prospective period: date, arm, n, total_R, usd_per_oz.
   - trade list for the prospective period: date, arm, map, zone, side, entry_utc, exit_utc, entry,
     exit, stop, target, stop_dist, R, usd_per_oz, exit_reason, spread_entry, atr14_signal.
   - distribution notes: best/worst trade, total excluding the best trade, losing/winning streaks.
3. Gate progress: prospective trades vs 100, prospective sessions vs 20, whether counts are met,
   and an explicit YES/NO on the gate. Stress cells (doubled costs, worst fills) and the clustered
   CI are periodic-report items computed with the frozen engine on the raw price files — report
   only, never used to select or change anything.
4. Diagnostics from candidates.jsonl: funnel by stage (signal vs each suppression reason) per arm;
   filtered_time counts; entries by UTC hour; spread and ATR distributions; data-quality anomalies
   (map posted after session start, short_session, partial day still pending, missing minutes).
5. Next steps: operational fixes only (pending partials, missing map/quotes, status issues); then,
   if you propose anything strategic, label it "pre-declared candidate hypothesis for a FUTURE
   protocol — not tested, not to be applied to this ledger", and state that a new pre-declared
   protocol plus the user's approval is required first. Remind that the real-trading phase starts
   only after the gate is met AND the user explicitly reviews execution; do not design orders,
   broker connections or credentials.

OUTPUT FORMAT
Markdown report: (0) one-paragraph status + gate YES/NO; (1) integrity findings; (2) tables;
(3) gate progress; (4) diagnostics; (5) ops/next steps; (6) boundary statement (no orders, no
tuning, no profitability claim). State the date range and the file/rows behind every number and
flag anything you could not verify from the data you were given.
```

---

## Part D — After the paper phase: the real trading bot (later, not now)

The user has said the real trading bot comes **after** the paper phase. Nothing about live trading
is being built now, and nothing live happens until:

1. **The evidence gate is met** — ≥100 prospective trades across ≥20 sessions, positive net
   expectancy after doubled costs and worst fills, a majority of sessions positive, session-clustered
   95% CI excluding zero — and
2. **The user explicitly reviews the execution plan.**

When that time comes, the work is a separate phase with its own plan and its own prompt (not
written yet, on purpose — it should be written with the venue facts in hand). Things it will need:

- **Venue facts** — ask the user for Eplanet/MT5 demo specs before anything else: XAUUSD contract
  size, min lot / lot step, tick size, spread & commission, swap, margin, stop level, trading hours
  vs UTC, server time zone. The ledger is built on Dukascopy 1-minute OTC spot — a proxy, not the
  broker's prices; the gap has to be measured on the demo.
- **Execution model parity** — the paper rule is: confirm on 1-minute closes, market entry next
  minute, stop/target on minute bars with stop-first ambiguity, one position at a time. The live
  bot must reproduce this with real-time data, pending stop/target orders or equivalent monitoring,
  reconnect/partial-bar handling, and slippage journaling.
- **Sizing decision** (still open for the user): fixed USD risk per trade vs fixed fractional;
  position size = risk ÷ (stop distance × contract value). Both `R` and `usd_per_oz` are already
  logged so either convention can be applied later.
- **Risk controls** — per-trade risk cap, daily loss limit, max consecutive losses, one-position
  rule, manual kill switch, trading calendar / holidays.
- **Safety path** — keep the paper ledger running as the control; then a forward demo run; reconcile
  every live fill against the ledger's expected trade; only then discuss small live size.
- **Secrets & hosting** — broker credentials are entered by the user directly in the hosting
  environment (never in chat, never in the repo); low-latency hosting near the broker; alerting on
  missed runs; the daily ledger scheduler stays as the measurement instrument.
- **Risk note** — trading leveraged gold involves substantial risk of loss; nothing here is
  financial advice, and the gate is not met today.

---

## Quick reference

| Item | Value |
|---|---|
| Repo / branch | `ah9mohammad-netizen/Gold-Scalp` · `arena/bff49c21-gold-scalp` |
| Build | `Dockerfile` (python:3.11-slim + `dukascopy-python==7.0.0`), auto-detected |
| Start command | `sh scheduler/entrypoint.sh` (also the Dockerfile `CMD`) |
| Cron schedule | `30 0 * * *` (UTC) |
| Restart policy | `Never` |
| Volume | mount `/data` (holds `ledger/`, `price/`, `maps/`, `state.json`) |
| Env vars | none to add — baked in: `PRICE_DIR=/data/price`, `MAPS_DIR=/data/maps`, `LEDGER_DIR=/data/ledger`, `STATE_PATH=/data/state.json`, `LEDGER_SEED_DIR=/app/ledger` |
| First run (closed Dec-15) | `railway cron run --service <svc> --yes`, or temp Start Command `sh scheduler/entrypoint.sh --date 2026-12-15` |
| Logs | `railway logs --service <svc> --latest --lines 400` · `railway cron list --service <svc>` |
| Ledger download | `railway volume files download /ledger ./ledger_download` · `railway volume browse /` |
| Gate counters | `summary.jsonl` → `cum_n`, `cum_sessions`, `gate_progress` (prospective only) |
| Gate | ≥100 prospective trades / ≥20 prospective sessions (+ stress, majority-positive sessions, clustered CI excluding zero) — **NOT met today** |
| Frozen hashes | engine `7a0e096d…`, spec `b66e29de…` |
