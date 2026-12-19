# Read-only Telegram ledger interface

A small long-running Telegram polling interface that answers commands from the paper ledger and cached inputs on the mounted Railway volume. The Telegram command handlers are read-only: **no broker integration, trading commands, order placement, or ledger writes**. The daily scheduler remains the only component that appends the frozen paper ledger. Replies are explicitly identified as model/replay data, not admin-confirmed executions or live trades.

## Commands

- `/status` — latest run-status record
- `/summary [LEADER|INCUMBENT|TIME_EXCLUDE_0004]` — filled model-candidate totals, split by backfill/prospective and partial status
- `/history [ARM] [1-15]` — latest filled candidates (default: LEADER, five)
- `/day YYYY-MM-DD [ARM]` — candidate and suppression rows for a date
- `/data` — send ZIP archive(s) containing all files under `ledger`, `maps`, `price`, and `state.json`
- `/data ledger` or `/data maps` — export only that folder; large exports are split into ordered ZIP parts
- `/data list [scope] [page]` — paginated inventory when you want filenames before downloading

`/data` sends the actual files as ZIP document attachments, not just a list of names. Large exports are split into numbered parts under Telegram's upload limit; request `/data ledger` or `/data maps` separately if you prefer smaller transfers. A file larger than one archive part is stored as ordered `.part-N-of-N` byte segments inside the ZIP. ZIPs are created in temporary container storage, so the persistent volume remains read-only.
- `/bars YYYY-MM-DD [bid|ask] [1-8]` — trailing cached one-minute OHLC rows (not live prices)
- `/zones YYYY-MM-DD` — cached map zones
- `/help`

The ledger is read from `/data/ledger`; maps and cached quote files are read from `/data/maps` and `/data/price` respectively. The volume is only opened for reads.

## Deploying on Railway

The Telegram interface and paper ledger are deployed together by `railway_worker.py` in the existing Railway service. There is no second service, no second volume, and no separate bot Dockerfile. The root `Dockerfile` copies the entire repository, including this module; root `railway.json` starts the combined worker.

In the existing service:

1. Use repository root and the current branch `arena/bff49c21-gold-scalp`.
2. Keep the existing `/data` volume attached. The combined worker reads ledger/map/price data and invokes the original scheduler in the same container.
3. Set `TELEGRAM_BOT_TOKEN` (secret) and `TELEGRAM_ALLOWED_USER_IDS` (comma-separated numeric Telegram user IDs) in Railway Variables.
4. Set Start Command to `python /app/railway_worker.py`, clear the Railway Cron Schedule, and configure an always-on restart policy. Do not use `sh scheduler/entrypoint.sh` as the service start command; that is the one-shot scoring command.
5. Deploy. Logs should show `Read-only Telegram ledger bot started`, a startup ledger run, and the next 00:30 UTC run time. Message `/start` privately, then try `/status` and `/history`.

The combined worker starts the Telegram poller and performs an idempotent startup catch-up through the existing scheduler, then triggers that same scheduler daily at 00:30 UTC. It does not modify the engine, frozen arms, or ledger schema. Keep `scheduler/entrypoint.sh` for manual one-shot scoring.

The `TELEGRAM_ALLOWED_USER_IDS` allowlist is mandatory; the bot exits closed if it is missing. It ignores non-private chats and all users not on the allowlist. `/data` exports only the fixed ledger/maps/price/state paths; no command accepts an arbitrary filesystem path. ZIPs are built in temporary container storage and the mounted volume is never modified.

## Run locally

```bash
export TELEGRAM_BOT_TOKEN='(set privately in your shell)'
export TELEGRAM_ALLOWED_USER_IDS='123456789'
export DATA_ROOT=/path/to/read-only-volume-copy
python bot.py
```

No Python package dependencies are needed. For a local check without Telegram credentials, run:

```bash
python -m unittest discover -s tests -v
```
