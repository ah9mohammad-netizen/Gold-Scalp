# Paper-ledger design note — cheapest, best-evidence 24/7 operation (2026-12-15)

This note is a **proposal**, written after Round 6 closed research (no promotion). It does not start anything; it answers the question "what is the cheapest and best idea for a 24/7 run and good logging data for future improvements?"

## The constraint that drives the design

The signal is a **daily artifact**: one map per day (published late the previous evening UTC), zones fixed for the day, one signal per zone at most, entries filtered by hour (00–03 UTC banned) and optionally by 4h-drift (needs ≥2 completed 4h blocks → nothing before 08:00Z). The whole trading day fits in one Dukascopy file per side per day.

**Consequence: we do NOT need a live 24/7 process.** A scheduled **daily retrospective run** (once per day, after the session closes) produces exactly the same trades as a real-time loop would, because decisions are deterministic functions of completed 1-minute bars. This is the cheapest design that loses nothing in evidence quality — and it reuses the verified engine (`r6_engine.py`) instead of a second implementation that could diverge.

## Recommended: "one daily run, anywhere, git-committed ledger"

| Piece | Choice | Why |
|---|---|---|
| Scheduling | **One run/day at ~00:30 UTC** (or 08:00 UTC) via OS scheduler / cron / GitHub Actions / a plain `python run_daily.py` you trigger | One map/day means one run/day; nothing to poll |
| Quotes | **Dukascopy public 1m bid/ask for the closed day** (`dukascopy-python`, ~1 s/hour, no key) | Same data source as all research; no broker feed needed |
| Map | Public Telegram page scrape of the day's map post (`t.me/s/sabtenam_trade`) → zone parser from v2 bundle (`code/build_map_zones.py`) | Same pipeline used for maps 5280–6773 |
| Engine | The frozen `r6_engine.py` rule (leader: hour ban + ATR2.0 stop) + the two comparison arms (INCUMBENT, TIME_EXCLUDE_0004) | Port is verified trade-for-trade against all published rounds |
| Ledger | **Append-only CSV/JSONL committed to a repo (git) or uploaded to Drive**: one row per signal AND one row per suppressed candidate (reason), with run metadata | "Good logging data" = every signal, filter reason, entry/exit bar, R, USD/oz, ATR, spread, quote file hash |
| Failure handling | `--dry-run` mode that writes a "no map / missing quotes" row; the ledger records the miss rather than silently skipping | Missing days must be visible, not invisible |
| Cost | **$0**: no server, no account, runs in ~2 s/day | |

### Why this is better than a VPS bot

1. **Same trades, simpler plumbing.** Real-time only adds a second engine that can silently diverge. The research engine already replays the whole day deterministically.
2. **No credentials, no broker, no orders** — consistent with the standing boundary; the evidence gate is still far away (need ≥100 prospective trades / ≥20 sessions).
3. **The ledger IS the evidence gate.** The gate counts *prospective* trades. A daily append-only ledger is the only thing that produces them; whether it runs on a VPS, a laptop cron job, or a GitHub Action, the output is identical.
4. **If we later need intrabar realism** (e.g. to know what a real trigger would have done at signal time), the same script can be re-run *intraday* on the day's partial file and then re-finalised at close; that is a replay variant of the same code, not a new system.

### What a run writes (ledger schema, one JSON line per candidate)

```
{"run_utc":"2026-12-16T00:30:12Z","trade_date":"2026-12-15","map_id":"6773","zone":12,
 "side":"buy","stage":"signal|suppressed","reason":"filtered_time|filtered_spread|overlap_suppressed|no_touch|...",
 "fire_utc":"...","entry_utc":"...","exit_utc":"...","entry":...,"exit":...,"stop":...,"target":...,
 "stop_dist":...,"atr14_signal":...,"spread_entry":...,"R":...,"exit_reason":"target|stop|session_end",
 "quotes_sha256":"...","engine_sha256":"...","protocol":"round6"}
```

Plus a per-day summary line per ledger arm: `n, total_R, total_USD_per_oz, win_pct, maxDD, cumulative` for **leader / INCUMBENT / TIME_EXCLUDE_0004** (the three arms the user chose).

## Where it could run (cheapest → most robust)

1. **GitHub Actions cron, free tier** (public or private repo): strongest "24/7" for $0 — runs in the cloud, no machine needed, results committed as artifacts/commits. Good logs survive by default.
2. **Your own machine + cron/Task Scheduler**: one-liner, no cloud.
3. **This workspace, per session**: I run it when you ask; fine for the first few sessions, but not unattended.

My recommendation: (1) — a tiny repo with `run_daily.py` + the frozen engine + a `ledger/` directory; the daily job pulls the day's map + quotes, appends JSONL, commits. You review one short summary line per day.

## What this design does NOT do

- It does not connect to Eplanet/MT5, place orders, or touch real money.
- It does not pretend to be a live bot: it is an evidence recorder that scores the frozen rule daily.
- It does not add new variants: three arms only (leader, INCUMBENT, TIME_EXCLUDE_0004) — the questions asked of the ledger are already frozen.

## Suggested build order (when you say go)

1. `run_daily.py` skeleton: fetch yesterday's quotes → load map → run the three arms → append ledger + summary; ~1–2 s, no network beyond Dukascopy + the public Telegram page.
2. Backfill the **already-frozen past sessions** (Dec 7–15) as a *ledger dry run* using the same code path (clearly tagged `backfill=true`, not counted as prospective evidence).
3. Wire to a scheduler of your choice; ledger uploaded to Drive daily or weekly.

No action taken on this note; waiting for your go-ahead.
