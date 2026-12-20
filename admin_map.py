"""Map parsing/timeline helpers for the separate admin-grid research arm.

This module deliberately wraps the frozen ``parse_map`` implementation rather
than changing it. It handles the channel's reversed band notation and carries
an existing map forward until a later-dated map is published. The frozen daily
ledger continues using its original exact-date parser and selection rules.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

import parse_map as frozen_map

_RANGE_RE = re.compile(r"(?<![\d.])(\d{3,5})(\s*[-–—]\s*)(\d{3,5})(?![\d.])")


def normalize_range_order(text: str) -> str:
    """Return parser-friendly text, sorting descending price ranges ascending."""
    def fix(match: re.Match[str]) -> str:
        first, separator, second = match.groups()
        a, b = int(first), int(second)
        return f"{first}{separator}{second}" if a <= b else f"{second}{separator}{first}"
    return _RANGE_RE.sub(fix, text or "")


def _source_zone_lines(text: str) -> list[str]:
    """Original source lines that contain plausible gold price bands."""
    gold = (text or "").split("یورو")[0]
    result = []
    for line in gold.splitlines():
        match = _RANGE_RE.search(frozen_map.norm_digits(line))
        if not match:
            continue
        a, b = int(match.group(1)), int(match.group(3))
        lo, hi = sorted((a, b))
        if 1000 <= lo <= 10000 and 0 < hi - lo <= 10:
            result.append(line.strip())
    return result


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
