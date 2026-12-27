#!/usr/bin/env python3
"""Keep the read-only Telegram interface online and run the frozen ledger daily.

Railway uses one always-on service and one /data volume. Ledger scoring remains
in scheduler/entrypoint.sh and run_daily.py; this supervisor only schedules that
existing command at startup (idempotent catch-up) and daily at 00:30 UTC.
"""
from __future__ import annotations

import datetime as dt
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent
UTC = dt.timezone.utc


def next_daily_run(now: dt.datetime) -> dt.datetime:
    """Return the next 00:30 UTC boundary strictly after now."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(UTC)
    candidate = now.replace(hour=0, minute=30, second=0, microsecond=0)
    if candidate <= now:
        candidate += dt.timedelta(days=1)
    return candidate


def seed_volume() -> None:
    subprocess.run(["sh", "scheduler/seed_volume.sh"], cwd=ROOT, check=True)


def run_daily() -> int:
    print(f"[worker] starting daily ledger run at {dt.datetime.now(UTC).isoformat()}", flush=True)
    result = subprocess.run(["sh", "scheduler/entrypoint.sh"], cwd=ROOT, check=False)
    print(f"[worker] daily ledger process exited with status {result.returncode}", flush=True)
    return result.returncode


def start_telegram() -> tuple[threading.Thread, list[BaseException]]:
    # Import after cwd is established so this also runs directly from the repo.
    from telegram_reader_bot.bot import run as run_telegram_bot

    failures: list[BaseException] = []

    def target() -> None:
        try:
            run_telegram_bot()
        except BaseException as exc:  # SystemExit is used for closed-by-default config errors.
            failures.append(exc)
            print(f"[worker] Telegram reader stopped ({type(exc).__name__}); restarting service is required", file=sys.stderr, flush=True)

    thread = threading.Thread(target=target, name="telegram-reader", daemon=True)
    thread.start()
    # Let configuration validation / initial Telegram API setup fail before the
    # potentially longer startup ledger run begins.
    time.sleep(0.2)
    if not thread.is_alive():
        details = str(failures[0]) if failures else "Telegram polling thread exited during startup"
        raise RuntimeError(details)
    return thread, failures


def start_admin_grid_monitor() -> threading.Thread:
    """Launch the independent intraday map/price research paths."""
    from admin_grid_research import monitor_loop

    thread = threading.Thread(target=monitor_loop, name="admin-grid-research", daemon=True)
    thread.start()
    return thread


def supervise(sleep: Callable[[float], None] = time.sleep) -> None:
    os.chdir(ROOT)
    seed_volume()
    telegram_thread, failures = start_telegram()
    admin_grid_thread = start_admin_grid_monitor()

    # Catch up the latest closed UTC session on startup. Ledger idempotency makes
    # this safe after deploys/restarts and avoids losing a run while the worker
    # was unavailable.
    run_daily()
    next_run = next_daily_run(dt.datetime.now(UTC))
    print(f"[worker] next scheduled ledger run: {next_run.isoformat()}", flush=True)

    while True:
        if not telegram_thread.is_alive():
            reason = str(failures[0]) if failures else "Telegram polling thread exited"
            raise RuntimeError(reason)
        if not admin_grid_thread.is_alive():
            raise RuntimeError("admin-grid research monitor exited")
        remaining = (next_run - dt.datetime.now(UTC)).total_seconds()
        if remaining <= 0:
            run_daily()
            next_run = next_daily_run(dt.datetime.now(UTC))
            print(f"[worker] next scheduled ledger run: {next_run.isoformat()}", flush=True)
        else:
            sleep(min(20.0, remaining))


if __name__ == "__main__":
    try:
        supervise()
    except KeyboardInterrupt:
        print("[worker] stopping on interrupt", flush=True)
    except Exception as exc:
        # Keep logs useful without dumping environment variables or secrets.
        print(f"[worker] fatal: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        raise
