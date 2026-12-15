# xau_paper_ledger — daily paper-trading ledger (Railway cron service)
# One run per closed UTC session, then exit (Railway cron expects the process to exit).
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Runtime paths. On Railway attach a Volume at /data and set:
#   PRICE_DIR=/data/price  MAPS_DIR=/data/maps  LEDGER_DIR=/data/ledger  STATE_PATH=/data/state.json
# Without a volume the defaults below (inside the container) still work, but
# ledger rows only survive as long as the container (Railway logs keep stdout).
ENV PRICE_DIR=/data/price \
    MAPS_DIR=/data/maps \
    LEDGER_DIR=/data/ledger \
    STATE_PATH=/data/state.json \
    LEDGER_SEED_DIR=/app/ledger

# entrypoint seeds an empty ledger volume from the committed backfill ledger once,
# then runs the day's scoring (default date = yesterday UTC).
CMD ["sh", "scheduler/entrypoint.sh"]
