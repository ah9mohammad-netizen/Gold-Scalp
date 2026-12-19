#!/usr/bin/env python3
"""Read-only Telegram interface for the paper ledger and cached market data.

No trading, broker connection, ledger writes, or arbitrary filesystem access.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

API_BASE = "https://api.telegram.org/bot{}"
ARMS = ("LEADER", "INCUMBENT", "TIME_EXCLUDE_0004")
DISCLAIMER = "PAPER MODEL / REPLAY DATA — not admin-confirmed executions, broker trades, or live orders."
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def jsonl_rows(path: Path) -> Iterable[dict[str, Any]]:
    if not path.is_file():
        return
    with path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            try:
                item = json.loads(line)
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            if isinstance(item, dict):
                yield item


def _valid_date(value: str) -> bool:
    if not DATE_RE.fullmatch(value):
        return False
    try:
        dt.date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _f(value: Any, digits: int = 2) -> str:
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "—"


def _latest_by(rows: Iterable[dict[str, Any]], key_fn) -> dict[Any, dict[str, Any]]:
    result: dict[Any, dict[str, Any]] = {}
    for row in rows:
        key = key_fn(row)
        if key is not None:
            result[key] = row  # append-only files: the last line is authoritative
    return result


class LedgerReader:
    def __init__(self, data_root: Path = Path("/data")):
        self.root = data_root.resolve()
        self.ledger = self.root / "ledger"
        self.maps = self.root / "maps"
        self.prices = self.root / "price"

    def _summaries(self) -> dict[tuple[str, str], dict[str, Any]]:
        rows = jsonl_rows(self.ledger / "summary.jsonl")
        return _latest_by(rows, lambda r: (str(r.get("trade_date", "")), str(r.get("arm", "")))
                          if r.get("trade_date") and r.get("arm") else None)

    def _candidates(self) -> list[dict[str, Any]]:
        summaries = self._summaries()
        rows = list(jsonl_rows(self.ledger / "candidates.jsonl"))
        # A re-score appends a new version. Prefer the run_id in the effective
        # summary row; if a ledger copy has no summaries, keep the last row per zone.
        if summaries:
            effective = {(date, arm): row.get("run_id") for (date, arm), row in summaries.items()}
            return [r for r in rows if (str(r.get("trade_date", "")), str(r.get("arm", ""))) in effective
                    and (not effective[(str(r.get("trade_date", "")), str(r.get("arm", "")))]
                         or r.get("run_id") == effective[(str(r.get("trade_date", "")), str(r.get("arm", "")))])]
        latest = _latest_by(rows, lambda r: (r.get("trade_date"), r.get("arm"), r.get("zone_index"))
                            if r.get("trade_date") is not None else None)
        return list(latest.values())

    def status_text(self) -> str:
        rows = list(jsonl_rows(self.ledger / "status.jsonl"))
        if not rows:
            return "No run-status rows found in /data/ledger/status.jsonl."
        row = rows[-1]
        status = row.get("status", "unknown")
        return (f"Latest recorded run: {row.get('trade_date', 'date unknown')} — {status}\n"
                f"{row.get('message', 'No status message recorded.')}")

    def summary_text(self, arm: str | None = None) -> str:
        candidates = self._candidates()
        groups: dict[tuple[str, str, bool], list[dict[str, Any]]] = defaultdict(list)
        for row in candidates:
            if row.get("stage") != "signal" or row.get("R") is None:
                continue
            if arm and row.get("arm") != arm:
                continue
            backfill = row.get("backfill")
            evidence = "BACKFILL" if backfill is True else ("PROSPECTIVE" if backfill is False else "PROVENANCE UNKNOWN")
            groups[(str(row.get("arm", "?")), evidence, row.get("is_partial") is True)].append(row)
        if not groups:
            return "No filled model candidates found for that selection.\n" + DISCLAIMER
        lines = ["Effective ledger trades by arm and evidence class:"]
        for (name, bucket, partial), rows in sorted(groups.items()):
            total_r = sum(float(r.get("R") or 0) for r in rows)
            total_usd = sum(float(r.get("usd_per_oz") or 0) for r in rows)
            if partial:
                bucket += " / PARTIAL"
            lines.append(f"{name} | {bucket}: {len(rows)} trades, {total_r:+.2f}R, {total_usd:+.2f} USD/oz")
        lines.extend(["R and USD/oz are ledger metrics, not account P&L.", DISCLAIMER])
        return "\n".join(lines)

    def history_text(self, arm: str = "LEADER", count: int = 5) -> str:
        rows = [r for r in self._candidates() if r.get("stage") == "signal" and r.get("R") is not None
                and r.get("arm") == arm]
        rows.sort(key=lambda r: (str(r.get("trade_date", "")), str(r.get("entry_utc", ""))), reverse=True)
        if not rows:
            return f"No filled ledger candidates found for {arm}.\n{DISCLAIMER}"
        lines = [f"Latest {min(count, len(rows))} filled model candidates — {arm}:"]
        for row in rows[:count]:
            backfill = row.get("backfill")
            kind = "BACKFILL" if backfill is True else ("PROSPECTIVE" if backfill is False else "PROVENANCE UNKNOWN")
            if row.get("is_partial") is True:
                kind += " / PARTIAL"
            lines.append(
                f"{row.get('trade_date','?')} {kind} | {row.get('side') or '?'} | "
                f"entry {_f(row.get('entry'), 3)} → exit {_f(row.get('exit'), 3)} | "
                f"{_f(row.get('R'))}R ({_f(row.get('usd_per_oz'))} USD/oz) | "
                f"{row.get('exit_reason') or row.get('stage', '?')}"
            )
        lines.append(DISCLAIMER)
        return "\n".join(lines)

    def day_text(self, date: str, arm: str | None = None) -> str:
        rows = [r for r in self._candidates() if r.get("trade_date") == date and (arm is None or r.get("arm") == arm)]
        if not rows:
            return f"No candidate rows found for {date}" + (f" / {arm}." if arm else ".")
        rows.sort(key=lambda r: (str(r.get("arm", "")), int(r.get("zone_index") or 0)))
        lines = [f"Ledger candidates for {date}" + (f" / {arm}" if arm else "") + ":"]
        for r in rows[:22]:
            outcome = f"{_f(r.get('R'))}R" if r.get("R") is not None else (r.get("reason_detail") or r.get("stage", "?"))
            lines.append(f"{r.get('arm','?')} zone {r.get('zone_index','?')} {r.get('side') or '—'}: {r.get('stage','?')} | {outcome}")
        if len(rows) > 22:
            lines.append(f"Showing 22 of {len(rows)} rows.")
        lines.append(DISCLAIMER)
        return "\n".join(lines)

    def data_text(self) -> str:
        lines = ["Read-only data inventory under /data:"]
        for label, folder in (("ledger", self.ledger), ("maps", self.maps), ("price", self.prices)):
            if not folder.is_dir():
                lines.append(f"{label}/: not found")
                continue
            files = [p for p in folder.rglob("*") if p.is_file()]
            total = sum(p.stat().st_size for p in files)
            lines.append(f"{label}/: {len(files)} files, {total / 1024:.1f} KiB")
            for p in sorted(files, key=lambda x: x.stat().st_mtime, reverse=True)[:4]:
                lines.append(f"  {p.relative_to(self.root)} ({p.stat().st_size} bytes)")
        lines += ["Use /bars YYYY-MM-DD [bid|ask] [1-8] and /zones YYYY-MM-DD to query cached inputs.", DISCLAIMER]
        return "\n".join(lines)

    def bars_text(self, date: str, side: str = "bid", count: int = 5) -> str:
        file = self.prices / f"xauusd_1m_{side}_{date}.csv"
        if not file.is_file():
            return f"Cached {side} quote file not found for {date}: {file.name}"
        with file.open("r", newline="", encoding="utf-8") as stream:
            reader = csv.DictReader(stream)
            tail: list[dict[str, str]] = []
            for row in reader:
                tail.append(row)
                if len(tail) > count:
                    tail.pop(0)
            fields = reader.fieldnames or []
        if not tail:
            return f"The cached file {file.name} has no data rows."
        time_field = "timestamp_utc" if "timestamp_utc" in fields else (fields[0] if fields else "timestamp")
        lines = [f"Cached {side} one-minute OHLC rows for {date} (last {len(tail)}):"]
        for row in tail:
            lines.append(f"{row.get(time_field,'?')} O {_f(row.get('open'),3)} H {_f(row.get('high'),3)} L {_f(row.get('low'),3)} C {_f(row.get('close'),3)}")
        lines.append("Historical cached quote data; not a real-time price feed.")
        return "\n".join(lines)

    def zones_text(self, date: str) -> str:
        options = [self.maps / f"map_zones_day_{date}.csv"]
        options.extend(sorted(self.maps.glob(f"map_zones_*_{date}.csv")))
        options.extend(sorted(self.maps.glob(f"map_zone_strength_{date}.csv")))
        file = next((p for p in options if p.is_file()), None)
        if file is None:
            return f"No cached map-zone CSV found for {date} under /data/maps."
        with file.open("r", newline="", encoding="utf-8-sig") as stream:
            rows = list(csv.DictReader(stream))
        if not rows:
            return f"No zone rows in {file.name}."
        lines = [f"Cached map zones for {date} ({file.name}; {len(rows)} rows):"]
        for row in rows[:24]:
            lines.append(f"#{row.get('zone_index','?')} {row.get('zone_low','?')}–{row.get('zone_high','?')} | {row.get('strength', row.get('color','?'))}")
        if len(rows) > 24:
            lines.append(f"Showing 24 of {len(rows)} zones.")
        return "\n".join(lines)


class TelegramAPI:
    def __init__(self, token: str):
        self.base = API_BASE.format(token)

    def call(self, method: str, payload: dict[str, Any], timeout: int = 45) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(self.base + "/" + method, data=body,
                                         headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            # Do not log the exception: urllib errors can include the tokenized API URL.
            raise RuntimeError("Telegram API request failed") from None
        if not result.get("ok"):
            raise RuntimeError("Telegram API returned an error")
        return result


def _parse_command(text: str) -> tuple[str, list[str]] | None:
    text = text.strip()
    if not text.startswith("/"):
        return None
    parts = text.split()
    command = parts[0][1:].split("@", 1)[0].lower()
    return command, parts[1:]


def _help() -> str:
    return (
        "Paper ledger reader — read-only commands\n"
        "/status — latest recorded run status\n"
        "/summary [LEADER|INCUMBENT|TIME_EXCLUDE_0004] — ledger totals by backfill/prospective\n"
        "/history [ARM] [1-15] — recent filled model candidates (default LEADER, 5)\n"
        "/day YYYY-MM-DD [ARM] — all candidate/suppression rows for one date\n"
        "/data — inventory of cached ledger, maps, and quote files\n"
        "/bars YYYY-MM-DD [bid|ask] [1-8] — trailing cached one-minute OHLC rows\n"
        "/zones YYYY-MM-DD — cached map zones\n\n" + DISCLAIMER + "\nNo live execution or admin-execution data is implied."
    )


def run() -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    allowed_raw = os.environ.get("TELEGRAM_ALLOWED_USER_IDS", "")
    allowed = {piece.strip() for piece in allowed_raw.split(",") if piece.strip().isdigit()}
    if not token:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN in the service's secret environment variables.")
    if not allowed:
        raise SystemExit("Set TELEGRAM_ALLOWED_USER_IDS to one or more numeric Telegram user IDs; access is closed by default.")
    root = Path(os.environ.get("DATA_ROOT", "/data"))
    reader = LedgerReader(root)
    api = TelegramAPI(token)
    try:
        api.call("deleteWebhook", {"drop_pending_updates": False})
        api.call("setMyCommands", {"commands": [
            {"command": "status", "description": "Latest ledger run status"},
            {"command": "summary", "description": "Paper ledger totals"},
            {"command": "history", "description": "Recent paper-model candidates"},
            {"command": "day", "description": "Candidates for a date"},
            {"command": "data", "description": "Cached data inventory"},
            {"command": "bars", "description": "Cached OHLC bars"},
            {"command": "zones", "description": "Cached map zones"},
            {"command": "help", "description": "Show commands"},
        ]})
    except RuntimeError:
        raise SystemExit("Could not initialize Telegram polling. Verify the bot token and Telegram API access.")

    offset = 0
    print("Read-only Telegram ledger bot started; volume access is read-only.", flush=True)
    while True:
        try:
            updates = api.call("getUpdates", {"offset": offset, "timeout": 30, "allowed_updates": ["message"]}, timeout=40).get("result", [])
            for update in updates:
                offset = max(offset, int(update.get("update_id", 0)) + 1)
                message = update.get("message") or {}
                chat = message.get("chat") or {}
                user = message.get("from") or {}
                if chat.get("type") != "private" or str(user.get("id", "")) not in allowed:
                    continue
                parsed = _parse_command(message.get("text", ""))
                if not parsed:
                    continue
                command, args = parsed
                try:
                    reply = dispatch(reader, command, args)
                except (ValueError, OSError, csv.Error):
                    reply = "Could not read that request. Check the command arguments and cached data files."
                for chunk in _chunks(reply):
                    api.call("sendMessage", {"chat_id": chat["id"], "text": chunk}, timeout=20)
        except RuntimeError:
            print("Telegram request failed; retrying shortly (details suppressed).", file=sys.stderr, flush=True)
            time.sleep(3)


def dispatch(reader: LedgerReader, command: str, args: list[str]) -> str:
    if command in ("start", "help"):
        return _help()
    if command == "status":
        return reader.status_text() + "\n" + DISCLAIMER
    if command == "summary":
        if len(args) > 1:
            return "Usage: /summary [ARM]\n" + _help()
        arm = args[0].upper() if args else None
        if arm and arm not in ARMS:
            return "Unknown arm. Choose LEADER, INCUMBENT, or TIME_EXCLUDE_0004."
        return reader.summary_text(arm)
    if command == "history":
        if len(args) > 2:
            return "Usage: /history [ARM] [1-15]"
        arm, count = "LEADER", 5
        if args:
            if args[0].upper() in ARMS:
                arm = args[0].upper()
                if len(args) > 1:
                    count = int(args[1])
            else:
                count = int(args[0])
        if not 1 <= count <= 15:
            return "History count must be between 1 and 15."
        return reader.history_text(arm, count)
    if command == "day":
        if not 1 <= len(args) <= 2 or not _valid_date(args[0]):
            return "Usage: /day YYYY-MM-DD [ARM]"
        arm = args[1].upper() if len(args) == 2 else None
        if arm and arm not in ARMS:
            return "Unknown arm. Choose LEADER, INCUMBENT, or TIME_EXCLUDE_0004."
        return reader.day_text(args[0], arm)
    if command == "data":
        if args:
            return "Usage: /data"
        return reader.data_text()
    if command == "bars":
        if not 1 <= len(args) <= 3 or not _valid_date(args[0]):
            return "Usage: /bars YYYY-MM-DD [bid|ask] [1-8]"
        side, count = "bid", 5
        if len(args) >= 2:
            if args[1].lower() in ("bid", "ask"):
                side = args[1].lower()
                if len(args) == 3:
                    count = int(args[2])
            else:
                count = int(args[1])
        if not 1 <= count <= 8:
            return "Bar count must be between 1 and 8."
        return reader.bars_text(args[0], side, count)
    if command == "zones":
        if len(args) != 1 or not _valid_date(args[0]):
            return "Usage: /zones YYYY-MM-DD"
        return reader.zones_text(args[0])
    return "Unknown command. Use /help."


def _chunks(text: str, limit: int = 3800) -> list[str]:
    chunks: list[str] = []
    current = ""
    for line in text.splitlines() or [text]:
        if len(line) > limit:
            line = line[:limit - 1] + "…"
        if current and len(current) + len(line) + 1 > limit:
            chunks.append(current)
            current = ""
        current = (current + "\n" + line).strip()
    if current:
        chunks.append(current)
    return chunks


if __name__ == "__main__":
    run()
