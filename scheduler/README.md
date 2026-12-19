# Scheduling and Telegram polling

## Current Railway deployment: one combined always-on service

The Telegram interface and daily ledger run in the **same app, Railway service, project, container, and `/data` volume**. The service stays alive for Telegram long polling; a small supervisor runs the unchanged daily ledger entrypoint at startup (idempotent catch-up) and every day at 00:30 UTC.

- Railway build: root `Dockerfile` (Python 3.11, installs `requirements.txt`, copies the full repo).
- Railway config: root `railway.json` → `python /app/railway_worker.py`; **no Railway Cron Schedule**; restart on failure.
- Worker: `railway_worker.py` starts `telegram_reader_bot.bot.run()` in a background thread and runs `sh scheduler/entrypoint.sh` at startup and at 00:30 UTC daily.
- Volume: mount the existing Railway volume at `/data`; the established paths remain `PRICE_DIR=/data/price`, `MAPS_DIR=/data/maps`, `LEDGER_DIR=/data/ledger`, and `STATE_PATH=/data/state.json`.
- Required Telegram variables: `TELEGRAM_BOT_TOKEN` and `TELEGRAM_ALLOWED_USER_IDS`. Set the token only in Railway's private Variables panel. The allowlist contains numeric Telegram user IDs.
- Dashboard overrides matter: set Start Command to `python /app/railway_worker.py`, clear Cron Schedule, and use an always-on/On Failure restart policy. Do not set the long-running service command to `sh scheduler/entrypoint.sh`; that command scores once and exits.

The worker invokes the same entrypoint used previously, which seeds only an empty volume and then runs `python -I /app/run_daily.py --log-json`. It does not change the frozen engine or arms. On each container start it runs the default previous-UTC-day score once; the ledger's idempotency guard makes same-input restarts no-ops. It then schedules the next run strictly after 00:30 UTC.

### Logs / quick check

Look for:

```text
Read-only Telegram ledger bot started; volume access is read-only.
[worker] starting daily ledger run ...
[worker] next scheduled ledger run: ...T00:30:00+00:00
```

If the Telegram token or allowlist is missing, the worker exits nonzero so Railway can restart it; the bot does not accept unauthenticated chats. `/start` tests the Telegram connection, `/status` checks ledger run records, and `/history` reads model candidates from `/data/ledger`.

## One-shot/manual ledger run

`sh scheduler/entrypoint.sh [run_daily.py arguments]` remains available for local or explicitly requested one-shot scoring. It seeds the volume once and exits after scoring. Do not configure it as the Railway service start command while the Telegram poller is needed.

## Alternative schedulers (not active in the combined Railway deployment)

`scheduler/cron.example` and `scheduler/github-actions.example.yml` are examples for a ledger-only deployment. Do not enable them while `railway_worker.py` is scheduling the same daily job; duplicate schedulers are unnecessary and can confuse run monitoring.

## Timing

- 00:30 UTC scores the previous UTC session after Dukascopy has time to finalize its public quote data.
- Startup catch-up is idempotent: if the same date and inputs are already represented, `run_daily.py` appends no duplicate ledger rows.
- Missing quotes/maps remain visible as status rows under the existing ledger behavior; no map zones are invented.
