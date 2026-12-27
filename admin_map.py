"""Map parsing/timeline helpers for the separate admin-grid research arm.

This module deliberately wraps the frozen ``parse_map`` implementation rather
than changing it. It adapts the channel's older comma-separated bands, packed
reposts, and reversed endpoints while retaining original post/line lineage; it
also carries a map forward until a later-dated map is published. The frozen
daily ledger keeps its original exact-date parser and selection rules.
"""
from __future__ import annotations

import bisect
import hashlib
import re
from datetime import date
from pathlib import Path
from typing import Any

import parse_map as frozen_map

_RANGE_RE = re.compile(r"(?<![\d.])(\d{3,5})(\s*[-–—,،]\s*)(\d{3,5})(?![\d.])")


def _valid_pair(first: str, second: str) -> bool:
    a, b = int(first), int(second)
    lo, hi = sorted((a, b))
    return 1000 <= lo <= 10000 and 0 < hi - lo <= 10


def normalize_range_order(text: str) -> str:
    """Normalize the channel's dash/comma bands, sorting reversed endpoints.

    Historical Telegram maps used ``4021،4022`` while later posts use dashes;
    reposts may also pack several bands onto one physical line. Split each
    recognized gold band onto its own parser line without changing marker order.
    """
    normalized = frozen_map.norm_digits(text or "")
    gold, sep, rest = normalized.partition("یورو")
    output = []
    for line in gold.splitlines():
        matches = [m for m in _RANGE_RE.finditer(line) if _valid_pair(m.group(1), m.group(3))]
        if not matches:
            output.append(line)
            continue
        cursor = 0
        for match in matches:
            prefix = line[cursor:match.start()].strip()
            if prefix:
                output.append(prefix)
            a, b = sorted((int(match.group(1)), int(match.group(3))))
            output.append(f"{a} - {b}")
            cursor = match.end()
        suffix = line[cursor:].strip()
        if suffix:
            output.append(suffix)
    normalized = "\n".join(output) + (sep + rest if sep else "")
    # Some older Gold map headers omit the word "گنج". Restrict this rescue
    # to an explicit map heading with multiple plausible Gold bands, so ordinary
    # channel commentary cannot become a map record.
    lines = [line for line in normalized.splitlines() if line.strip()]
    band_count = sum(1 for line in lines if _RANGE_RE.search(line))
    header_index = next((i for i, line in enumerate(lines[:2]) if line.lstrip("🗺️ ").startswith("نقشه")), None)
    if header_index is not None and band_count >= 3 and "یورو" not in lines[header_index] and "نقشه گنج" not in lines[header_index]:
        lines[header_index] = lines[header_index].replace("نقشه", "نقشه گنج", 1)
        normalized = "\n".join(lines)
    return normalized


def _source_zone_lines(text: str) -> list[str]:
    """Original source lines, repeated once per plausible Gold band."""
    gold = (text or "").split("یورو")[0]
    result = []
    for line in gold.splitlines():
        matches = [m for m in _RANGE_RE.finditer(frozen_map.norm_digits(line))
                   if _valid_pair(m.group(1), m.group(3))]
        result.extend([line.strip()] * len(matches))
    return result


def _extract_actual_message_posts(html_text: str) -> list[dict[str, Any]]:
    """Read Telegram's actual post body, skipping quoted ``js-message_reply_text``.

    The frozen parser's broad message-text selector can pick the quoted reply
    snippet before the author's own body. That snippet is often truncated and
    must not be mistaken for a new complete grid.
    """
    post_mark = re.compile(r'data-post="sabtenam_trade/(\d+)"')
    marks, seen = [], set()
    for match in post_mark.finditer(html_text):
        post_id = int(match.group(1))
        if post_id not in seen:
            seen.add(post_id)
            marks.append((post_id, match.start()))
    actual_open = re.compile(
        r'<div class="tgme_widget_message_text(?=[^"]*\bjs-message_text\b)(?![^"]*\bjs-message_reply_text\b)[^"]*"[^>]*>',
        re.I,
    )
    time_re = re.compile(r'<time[^>]*datetime="([^"]+)"', re.I)
    posts = []
    tag_re = re.compile(r"</?div\b", re.I)
    for i, (post_id, start) in enumerate(marks):
        seg = html_text[start:marks[i + 1][1] if i + 1 < len(marks) else len(html_text)]
        time_match = time_re.search(seg)
        text_match = actual_open.search(seg)
        body_text = ""
        if text_match:
            depth, pos, end = 1, text_match.end(), None
            while True:
                tag = tag_re.search(seg, pos)
                if not tag:
                    break
                if tag.group(0).startswith("</"):
                    depth -= 1
                    if depth == 0:
                        end = tag.start()
                        break
                else:
                    depth += 1
                pos = tag.end()
            body = seg[text_match.end():end if end is not None else len(seg)]
            body_text = frozen_map.html_to_text(body)
        posts.append({
            "id": post_id,
            "url": f"https://t.me/sabtenam_trade/{post_id}",
            "timestamp_utc": time_match.group(1) if time_match else None,
            "text": body_text,
        })
    return posts


def restore_posts_from_html(posts: list[dict[str, Any]], html_dir: Path) -> list[dict[str, Any]]:
    """Replace reply-preview text with the actual post body from cached HTML.

    For each post, use the nearest Telegram ``before_<id>`` page containing it;
    among duplicate snapshots for that cursor, prefer the longest actual body.
    Original JSONL inputs are not modified. Posts without a cached HTML match
    are returned unchanged.
    """
    cursor_files: dict[int, list[Path]] = {}
    if not html_dir.is_dir():
        return posts
    for path in html_dir.glob("telegram_before_*.html"):
        match = re.match(r"telegram_before_(\d+)_", path.name)
        if match:
            cursor_files.setdefault(int(match.group(1)), []).append(path)
    latest_files = sorted(html_dir.glob("telegram_latest_*.html"))
    cursors = sorted(cursor_files)
    parsed_pages: dict[Path, dict[int, dict[str, Any]]] = {}
    page_hashes: dict[Path, str] = {}

    def page_posts(path: Path) -> dict[int, dict[str, Any]]:
        if path not in parsed_pages:
            raw_bytes = path.read_bytes()
            raw_html = raw_bytes.decode("utf-8", errors="replace")
            parsed_pages[path] = {int(p["id"]): p for p in _extract_actual_message_posts(raw_html)}
            page_hashes[path] = hashlib.sha256(raw_bytes).hexdigest()
        return parsed_pages[path]

    restored = []
    for post in posts:
        post_id = int(post.get("id", -1))
        index = bisect.bisect_right(cursors, post_id)
        found = None
        # The closest page cursor normally contains 20 posts; try the next few
        # if a deleted post or a sparse page means this post is absent there.
        for cursor in cursors[index:index + 8]:
            for path in cursor_files[cursor]:
                candidate = page_posts(path).get(post_id)
                if candidate and candidate.get("text") and (found is None or len(candidate["text"]) > len(found["text"])):
                    found = {**candidate, "_html_source": path.name,
                             "_html_sha256": page_hashes[path]}
            if found:
                break
        if not found:
            for path in latest_files:
                candidate = page_posts(path).get(post_id)
                if candidate and candidate.get("text"):
                    found = {**candidate, "_html_source": path.name,
                             "_html_sha256": page_hashes[path]}
                    break
        if found:
            restored.append({**post, "text": found["text"],
                             "html_source": found["_html_source"],
                             "html_sha256": found["_html_sha256"]})
        else:
            restored.append(post)
    return restored


def build_admin_map_records(posts: list[dict[str, Any]]):
    """Parse posts with reversed ranges while retaining original text lineage."""
    normalized_posts = []
    original_by_id: dict[str, str] = {}
    for post in posts:
        copied = dict(post)
        raw_text = str(post.get("text") or "")
        original_by_id[str(post.get("id"))] = raw_text
        copied["text"] = normalize_range_order(raw_text)
        normalized_posts.append(copied)

    records, diagnostics = frozen_map.build_map_records(normalized_posts)
    for record in records:
        raw = original_by_id.get(str(record.get("map_id")), record.get("source_text", ""))
        record["source_text"] = raw
        original_lines = _source_zone_lines(raw)
        for zone in record.get("zones", []):
            zone["source_text"] = raw
            index = int(zone.get("zone_index", 0)) - 1
            if 0 <= index < len(original_lines):
                zone["zone_source_line"] = original_lines[index]
    return records, diagnostics


def select_active_maps_for_date(records: list[dict[str, Any]], target_date: str,
                                as_of_utc: str | None = None) -> dict[str, Any]:
    """Resolve the latest map set active for a date/time, without look-ahead.

    A map remains active on subsequent sessions until an admin publishes a map
    for a later trading date. Same-date repost/continuation/revision selection
    uses the frozen parser's validated rules. ``as_of_utc`` limits the input to
    posts already published by that time.
    """
    target = date.fromisoformat(str(target_date))
    cutoff = frozen_map.parse_ts(as_of_utc) if as_of_utc else None
    eligible = []
    for record in records:
        try:
            map_date = date.fromisoformat(str(record.get("trading_date_utc", "")))
            published = frozen_map.parse_ts(record["map_post_time_utc"])
        except (ValueError, KeyError, TypeError):
            continue
        if map_date <= target and (cutoff is None or published <= cutoff):
            eligible.append(record)

    if not eligible:
        return {
            "status": "missing_map", "selected": [], "candidates": [],
            "active_map_date": None, "active_for_date": target.isoformat(),
            "carried_forward": False,
            "notes": [f"no map published for or before {target_date} as of {as_of_utc or 'now'}"],
        }

    active_date = max(date.fromisoformat(r["trading_date_utc"]) for r in eligible).isoformat()
    result = frozen_map.select_maps_for_date(eligible, active_date)
    carried = active_date != target.isoformat()
    result.update({
        "active_map_date": active_date,
        "active_for_date": target.isoformat(),
        "carried_forward": carried,
    })
    if carried:
        result.setdefault("notes", []).append(
            f"using map dated {active_date}; it remains active until a later map is published"
        )
    return result
