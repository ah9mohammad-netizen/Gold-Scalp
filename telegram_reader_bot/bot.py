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
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

API_BASE = "https://api.telegram.org/bot{}"
ARMS = ("LEADER", "INCUMBENT", "TIME_EXCLUDE_0004")
DISCLAIMER = "PAPER MODEL / REPLAY DATA — not admin-confirmed executions, broker trades, or live orders."
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
EXPORT_SCOPES = ("all", "ledger", "maps", "price", "state", "research")
ARCHIVE_RAW_LIMIT = 32 * 1024 * 1024  # keep Telegram document uploads comfortably below 50 MiB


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
        self.admin_grid = self.root / "admin_grid"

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

    def research_text(self, arm: str | None = None) -> str:
        """Summary of the separate, continuously monitored admin-grid experiment."""
        current_path = self.admin_grid / "current.json"
        if not current_path.is_file():
            return ("Admin-grid research monitor has not written its first snapshot yet. "
                    "This is separate from the frozen three-arm ledger.")
        try:
            current = json.loads(current_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return "Could not read the latest admin-grid research snapshot."
        progress = current.get("review_progress_by_arm", {})
        if arm and arm not in progress:
            return "Unknown research arm. Use /research or provide an exact arm name from the 15 paths."
        chosen = {arm: progress[arm]} if arm else progress
        lines = [
            "ADMIN-GRID EXPLORATORY PAPER RESEARCH — separate from frozen ledger",
            f"Latest poll: {current.get('poll_utc', '?')} | session {current.get('trade_date', '?')} | bars {current.get('bars', 0)}",
            f"Active map(s): {', '.join(current.get('map_ids') or []) or 'none parsed'} "
            f"(map date {current.get('active_map_date') or 'unknown'}; carried={current.get('carried_forward')})",
            "Arms: map-grade path × frozen rule variant; no live orders.",
        ]
        for name, row in sorted(chosen.items()):
            ready = "REVIEW THRESHOLD MET" if row.get("review_threshold_met") else "collecting"
            lines.append(
                f"{name}: {row.get('closed_trades', 0)} closed trades / "
                f"{row.get('eligible_sessions', 0)} eligible sessions | "
                f"total { _f(row.get('total_R')) }R | mean { _f(row.get('mean_R')) }R | "
                f"win { _f(row.get('win_pct')) }% | {ready}"
            )
        lines += [
            "Review threshold is per arm: 100 closed trades OR 20 eligible trading sessions with usable bars and an applicable map.",
            "Arms overlap; do not pool their counts or treat them as independent observations.",
            "Volume is a Dukascopy tick-volume proxy, not centralized gold traded volume.",
            "Paper simulations only; not admin-confirmed fills, broker trades, or live orders.",
        ]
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

    def data_text(self, scope: str = "all", page: int = 1, page_size: int = 25) -> str:
        folders = {
            "ledger": self.ledger,
            "maps": self.maps,
            "price": self.prices,
            "research": self.admin_grid,
        }
        if scope not in ("all", *folders.keys(), "state"):
            return "Usage: /data [all|ledger|maps|price|state|research] [page]"

        files_by_group: dict[str, list[Path]] = {}
        for label, folder in folders.items():
            files_by_group[label] = sorted(
                (p for p in folder.rglob("*") if p.is_file()),
                key=lambda p: p.relative_to(self.root).as_posix(),
            ) if folder.is_dir() else []
        state_file = self.root / "state.json"
        files_by_group["state"] = [state_file] if state_file.is_file() else []

        scopes = list(folders) + ["state"] if scope == "all" else [scope]
        records: list[tuple[str, Path]] = []
        lines = [f"Read-only /data inventory — {scope}, page {page}:"]
        for label in scopes:
            group_files = files_by_group[label]
            total_bytes = sum(p.stat().st_size for p in group_files)
            lines.append(f"{label}/: {len(group_files)} files, {total_bytes / 1024:.1f} KiB")
            records.extend((label, p) for p in group_files)

        page_count = max(1, (len(records) + page_size - 1) // page_size)
        if page > page_count:
            return f"Page {page} is out of range; {scope} has {page_count} page(s). Use /data list {scope} {page_count}."
        start = (page - 1) * page_size
        selected = records[start:start + page_size]
        if selected:
            lines.append("Files (relative to /data):")
            for _, path in selected:
                lines.append(f"{path.relative_to(self.root)} — {path.stat().st_size} bytes")
        else:
            lines.append("No files found in this selection.")
        if page_count > 1:
            lines.append(f"Showing {len(selected)} of {len(records)} files; {page_count} pages total.")
            lines.append(f"Next: /data list {scope} {page + 1}" if page < page_count else f"Previous: /data list {scope} {page - 1}")
            lines.append("Use /data ledger, /data maps, /data price, /data state, or /data research to filter by folder.")
        lines.extend(["Use /bars YYYY-MM-DD [bid|ask] [1-8] and /zones YYYY-MM-DD to query cached inputs.", DISCLAIMER])
        return "\n".join(lines)

    def build_data_archives(self, scope: str, destination: Path) -> tuple[list[Path], int, int]:
        """Build ordered ZIP parts of the requested mounted-volume data, read-only.

        The archive source size is capped per part so each Telegram upload stays
        below the Bot API document-size ceiling. Oversized individual files are
        split into numbered raw byte parts inside the ZIP.
        """
        roots = {
            "ledger": self.ledger,
            "maps": self.maps,
            "price": self.prices,
            "state": self.root / "state.json",
            "research": self.admin_grid,
        }
        if scope not in EXPORT_SCOPES:
            raise ValueError("Unsupported export scope")
        selected_scopes = ("ledger", "maps", "price", "state", "research") if scope == "all" else (scope,)
        entries: list[tuple[Path, str, int]] = []
        source_bytes = 0
        for label in selected_scopes:
            root = roots[label]
            if root.is_file():
                candidates = [root]
            elif root.is_dir():
                candidates = sorted(root.rglob("*"), key=lambda p: p.as_posix())
            else:
                candidates = []
            for path in candidates:
                if not path.is_file() or path.is_symlink():
                    continue
                resolved = path.resolve()
                if resolved != self.root and self.root not in resolved.parents:
                    continue
                rel = path.relative_to(self.root).as_posix()
                size = path.stat().st_size
                source_bytes += size
                entries.append((path, rel, size))

        if not entries:
            return [], 0, 0

        destination.mkdir(parents=True, exist_ok=True)
        units: list[tuple[Path, str, int]] = []
        for source, rel, size in entries:
            if size <= ARCHIVE_RAW_LIMIT:
                units.append((source, rel, size))
                continue
            part_total = (size + ARCHIVE_RAW_LIMIT - 1) // ARCHIVE_RAW_LIMIT
            with source.open("rb") as src:
                for part_index in range(1, part_total + 1):
                    part_path = destination / f"split-{len(units):06d}-{part_index:04d}.bin"
                    remaining = ARCHIVE_RAW_LIMIT
                    with part_path.open("wb") as out:
                        while remaining:
                            block = src.read(min(1024 * 1024, remaining))
                            if not block:
                                break
                            out.write(block)
                            remaining -= len(block)
                    part_size = part_path.stat().st_size
                    units.append((part_path, f"{rel}.part-{part_index:04d}-of-{part_total:04d}", part_size))

        batches: list[list[tuple[Path, str, int]]] = []
        batch: list[tuple[Path, str, int]] = []
        batch_bytes = 0
        for unit in units:
            if batch and batch_bytes + unit[2] > ARCHIVE_RAW_LIMIT:
                batches.append(batch)
                batch, batch_bytes = [], 0
            batch.append(unit)
            batch_bytes += unit[2]
        if batch:
            batches.append(batch)

        archives: list[Path] = []
        for index, batch in enumerate(batches, 1):
            archive = destination / f"gold-scalp-data-{scope}-{index:03d}-of-{len(batches):03d}.zip"
            with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as zf:
                notes = [
                    f"Gold-Scalp volume export: scope={scope}",
                    f"Archive part {index} of {len(batches)}",
                    "Paths are relative to /data.",
                    "If a file path ends in .part-NNNN-of-NNNN, concatenate its numbered parts in order to reconstruct the original bytes.",
                    "This is stored paper/model data; it does not represent admin-confirmed executions or broker trades.",
                    "Included files:",
                ]
                notes.extend(f"{rel} ({size} bytes)" for _, rel, size in batch)
                zf.writestr("EXPORT_README.txt", "\n".join(notes) + "\n")
                for path, rel, _ in batch:
                    zf.write(path, arcname=rel)
            archives.append(archive)
        return archives, len(entries), source_bytes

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

    def send_document(self, chat_id: int, path: Path, caption: str) -> None:
        boundary = "----GoldScalpTelegram" + uuid.uuid4().hex
        payload = bytearray()
        for name, value in (("chat_id", str(chat_id)), ("caption", caption[:900])):
            payload.extend(f"--{boundary}\r\n".encode())
            payload.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
            payload.extend(value.encode("utf-8"))
            payload.extend(b"\r\n")
        payload.extend(f"--{boundary}\r\n".encode())
        payload.extend(f'Content-Disposition: form-data; name="document"; filename="{path.name}"\r\n'.encode())
        payload.extend(b"Content-Type: application/zip\r\n\r\n")
        with path.open("rb") as stream:
            payload.extend(stream.read())  # archive parts are capped at 32 MiB raw
        payload.extend(f"\r\n--{boundary}--\r\n".encode())
        request = urllib.request.Request(
            self.base + "/sendDocument",
            data=bytes(payload),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                result = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            raise RuntimeError("Telegram document upload failed") from None
        if not result.get("ok"):
            raise RuntimeError("Telegram rejected the document upload")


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
        "/summary [LEADER|INCUMBENT|TIME_EXCLUDE_0004] — frozen ledger totals\n"
        "/research [ARM] — separate admin-grid research progress and per-arm results\n"
        "/history [ARM] [1-15] — recent frozen-ledger candidates (default LEADER, 5)\n"
        "/day YYYY-MM-DD [ARM] — all candidate/suppression rows for one date\n"
        "/data [all|ledger|maps|price|state|research] — download ZIP export(s), default all\n"
        "/data list [scope] [page] — paginated file inventory (scope defaults to all)\n"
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
            {"command": "summary", "description": "Frozen ledger totals"},
            {"command": "research", "description": "Admin-grid parallel research status"},
            {"command": "history", "description": "Recent frozen-ledger candidates"},
            {"command": "day", "description": "Candidates for a date"},
            {"command": "data", "description": "Download ledger, maps, and cached data"},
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
                    if command == "data":
                        reply = handle_data_command(reader, api, int(chat["id"]), args)
                    else:
                        reply = dispatch(reader, command, args)
                except (ValueError, OSError, csv.Error):
                    reply = "Could not read that request. Check the command arguments and cached data files."
                if reply:
                    for chunk in _chunks(reply):
                        api.call("sendMessage", {"chat_id": chat["id"], "text": chunk}, timeout=20)
        except RuntimeError:
            print("Telegram request failed; retrying shortly (details suppressed).", file=sys.stderr, flush=True)
            time.sleep(3)


def parse_data_request(args: list[str]) -> tuple[str, str, int]:
    """Return (mode, scope, page); bare /data exports all persistent data."""
    if not args:
        return "export", "all", 1
    if args[0].lower() == "list":
        if len(args) > 3:
            raise ValueError("Usage: /data list [all|ledger|maps|price|state|research] [page]")
        scope = args[1].lower() if len(args) >= 2 else "all"
        page = int(args[2]) if len(args) == 3 else 1
        if scope not in EXPORT_SCOPES or page < 1:
            raise ValueError("Usage: /data list [all|ledger|maps|price|state|research] [page]")
        return "list", scope, page
    if len(args) != 1 or args[0].lower() not in EXPORT_SCOPES:
        raise ValueError("Usage: /data [all|ledger|maps|price|state|research] or /data list [scope] [page]")
    return "export", args[0].lower(), 1


def handle_data_command(reader: LedgerReader, api: TelegramAPI, chat_id: int, args: list[str]) -> str:
    mode, scope, page = parse_data_request(args)
    if mode == "list":
        return reader.data_text(scope, page)

    with tempfile.TemporaryDirectory(prefix="gold-scalp-export-") as temp:
        archives, file_count, total_bytes = reader.build_data_archives(scope, Path(temp))
        if not archives:
            return f"No files found for /data {scope}."
        header = (f"Preparing {scope} export: {file_count} source files, "
                  f"{total_bytes / (1024 * 1024):.1f} MiB, {len(archives)} ZIP part(s).")
        api.call("sendMessage", {"chat_id": chat_id, "text": header}, timeout=20)
        try:
            time.sleep(1.1)  # space the progress message from the first document
            for index, archive in enumerate(archives, 1):
                api.send_document(chat_id, archive, f"Gold-Scalp {scope} data · part {index}/{len(archives)}")
                time.sleep(1.1)  # stay under Telegram's per-chat message rate limit
        except RuntimeError:
            return "The data upload was interrupted. Some ZIP parts may already be in this chat; retry with /data ledger or /data maps."
    return f"Data export complete: {file_count} source files sent in {len(archives)} ZIP part(s)."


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
    if command == "research":
        if len(args) > 1:
            return "Usage: /research [ARM]\n" + _help()
        return reader.research_text(args[0].upper() if args else None)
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
        try:
            mode, scope, page = parse_data_request(args)
        except ValueError as exc:
            return str(exc)
        if mode == "export":
            return "Use the Telegram data-export handler for /data downloads."
        return reader.data_text(scope, page)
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
