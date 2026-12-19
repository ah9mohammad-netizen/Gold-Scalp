# XAU paper ledger + read-only Telegram interface (single always-on Railway service).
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

# One worker serves Telegram commands continuously and runs the same frozen daily
# scoring entrypoint at startup (idempotent catch-up) and then at 00:30 UTC daily.
CMD ["python", "/app/railway_worker.py"]
