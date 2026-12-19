# Read-only Telegram ledger interface

A small long-running Telegram polling bot that answers commands from the paper ledger and cached inputs on a mounted Railway volume. It has **no broker integration, trading commands, order placement, or write access to `/data`**. Its responses are explicitly identified as model/replay data; they are not admin-confirmed executions or live trades.

## Commands

- `/status` — latest run-status record
- `/summary [LEADER|INCUMBENT|TIME_EXCLUDE_0004]` — filled model-candidate totals, split by backfill/prospective and partial status
- `/history [ARM] [1-15]` — latest filled candidates (default: LEADER, five)
- `/day YYYY-MM-DD [ARM]` — candidate and suppression rows for a date
- `/data` — inventory of ledger, cached map, and quote files
- `/bars YYYY-MM-DD [bid|ask] [1-8]` — trailing cached one-minute OHLC rows (not live prices)
- `/zones YYYY-MM-DD` — cached map zones
- `/help`

The ledger is read from `/data/ledger`; maps and cached quote files are read from `/data/maps` and `/data/price` respectively. The volume is only opened for reads.

## Deploying on Railway

1. Create a **separate Telegram bot** with Telegram's BotFather. Keep its token private; do not put it in Git, Colab output, or chat. This interface uses long polling, so use a dedicated token rather than sharing a token with another webhook/polling integration.
2. Add a **separate Railway service** from the current repository/branch. Leave Root Directory at its default repository root. Do not deploy this as the daily ledger service.
3. For this reader service set Build → Builder = Dockerfile and Dockerfile Path = `Dockerfile.telegram-reader`. Set Deploy → Custom Start Command = `python /app/bot.py`, clear Cron Schedule, and choose an always-on restart policy such as On Failure. The optional Config-as-Code file is `railway.telegram-reader.json`; do not select the existing `railway.json`, which belongs to the daily ledger service and has its own cron configuration.
4. Attach the existing paper-ledger volume at mount path `/data`, if Railway allows that volume to be mounted by this service. Do not detach, recreate, or change the existing ledger volume.
5. Set these service variables in Railway's private Variables panel:
   - `TELEGRAM_BOT_TOKEN` — the new bot's token (secret)
   - `TELEGRAM_ALLOWED_USER_IDS` — comma-separated numeric Telegram user IDs allowed to use it, e.g. `123456789` (not a username)
6. Start the Telegram bot, open its private chat, and send `/start`; verify `/status`, `/data`, then `/history`. `/start` should answer even before the volume is attached; the volume is needed only for ledger and cached-input commands.

Leave the daily paper-ledger service untouched: it keeps its own root `Dockerfile`, `railway.json`, `sh scheduler/entrypoint.sh`, and `30 0 * * *` schedule.

### Important Railway volume constraint

The reader needs to see the *same* `/data` contents as the ledger service. If Railway does not allow the existing volume to be attached to this second service, **do not replace the scheduled ledger service's command with a sleeping/Telegram process**: that would stop its daily scoring. In that case the app needs a combined long-running worker that runs the daily scheduler and Telegram polling in the same service, or a deliberate volume/data-sharing design. This repository does not change Railway settings or the original frozen strategy.

The `TELEGRAM_ALLOWED_USER_IDS` allowlist is mandatory; the bot exits closed if it is missing. It ignores non-private chats and all users not on the allowlist. The `/data` inventory only lists expected data folders; commands never accept a filesystem path.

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
