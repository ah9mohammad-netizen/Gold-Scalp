# scheduler/ — how the daily run is scheduled

The bot is a **daily retrospective run**: one run per closed UTC session, then exit. The signal is a
daily artifact (one map post per day, zones fixed for the day, deterministic 1-minute replay), so a
single scheduled run after the session closes produces exactly the same trades as a live loop — at $0
and with no second engine that could diverge.

## Default: Railway (requested platform)

Railway builds `../Dockerfile` and reads `../railway.json`:

```json
{"build":{"builder":"DOCKERFILE","dockerfilePath":"Dockerfile"},
 "deploy":{"startCommand":"sh scheduler/entrypoint.sh","cronSchedule":"30 0 * * *",
           "restartPolicyType":"NEVER","restartPolicyMaxRetries":0}}
```

- **Schedule**: `30 0 * * *` = 00:30 UTC daily → scores the session that closed yesterday UTC.
  Railway cron runs the service's start command on the schedule and expects the process to exit.
  Railway skips a run if the previous one is still running (a run takes ~5 s + fetch time).
- **Start command**: `sh scheduler/entrypoint.sh`. It seeds an empty ledger directory from the
  committed backfill ledger **once** (`LEDGER_SEED_DIR=/app/ledger` → `LEDGER_DIR`), then runs
  `python -I /app/run_daily.py --log-json` (default date = yesterday UTC).
- **State**: attach a **Volume** at `/data` and set `PRICE_DIR=/data/price`, `MAPS_DIR=/data/maps`,
  `LEDGER_DIR=/data/ledger`, `STATE_PATH=/data/state.json`. The volume is what makes the append-only
  ledger durable across runs; without it the ledger resets on each deploy/run (stdout logs still hold
  the day's `LEDGER_JSON` summary lines).
- **No secrets, no variables required** beyond the optional volume paths. Public data only.
- **Config-as-code note**: Railway is deprecating `railway.json` / `railway.toml` for new services
  (existing services keep working until 2027-01-01). If the file is not applied, set the same values in
  the dashboard: Service → Settings → **Cron Schedule** `30 0 * * *` (UTC) and **Start Command**
  `sh scheduler/entrypoint.sh`; Deploy → **Restart Policy** `Never`.

Checklist after the first deploy:

1. Deploy logs show `pip install -r requirements.txt` (includes `dukascopy-python==7.0.0`) and the
   service builds from the Dockerfile.
2. Trigger one run manually (Railway → Deploy → Redeploy, or `railway run python -I run_daily.py
   --date 2026-12-15 --no-fetch --partial --backfill` locally against the volume) and confirm three
   arm lines + `run_id=…` in the logs.
3. Confirm `LEDGER_DIR/summary.jsonl` exists on the volume with the new run appended.
4. The next 00:30Z run scores the previous UTC day; a missing map or missing quotes is a `status.jsonl`
   row (exit 0), never a silent skip.

## Alternatives

| Option | When | File |
|---|---|---|
| Plain cron on a small VM | you already have a box | `cron.example` |
| GitHub Actions (free tier) | no server at all; commits `ledger/` back | `github-actions.example.yml` |
| Railway (default) | the requested platform | `../railway.json`, `../Dockerfile`, `entrypoint.sh` |

Use exactly one scheduler. Two schedulers scoring the same date is harmless (the second run is an
idempotent no-op) but confusing.

## Timing facts

- The channel publishes the gold map the previous evening UTC (21:40–23:45Z).
- Dukascopy finalises the closed UTC day shortly after 00:00Z; 00:30Z gives it margin.
- Early-close days: Friday ends ~21:59Z, and 2026-11-27 ended 19:44Z. A session is accepted as closed
  when the quote file reaches ≥19:00Z of that UTC day (or a later UTC day); a file shorter than that
  needs `--partial` (e.g. 2026-12-15 stops at 07:38Z).
- The engine's hour filter removes fire-bar hours 00–03 UTC for LEADER and TIME_EXCLUDE_0004, so the
  first hours of the day still matter for INCUMBENT.
