FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_ROOT=/data

WORKDIR /app
COPY bot.py /app/bot.py
CMD ["python", "/app/bot.py"]
