#!/usr/bin/env python3
"""Audit published Gold-map posts from an exported channel_posts.jsonl file.

This is a reproducible read-only research utility. It keeps source post IDs,
reports parser failures and the existing same-date selection outcomes, and does
not write to the frozen ledger or modify the export.
"""
from __future__ import annotations

import argparse
import collections
import json
import statistics
from pathlib import Path
from typing import Any
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import admin_map


def summarize(posts_path: Path, html_dir: Path | None = None) -> dict[str, Any]:
    posts = [json.loads(line) for line in posts_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    html_restored = 0
    if html_dir:
        posts = admin_map.restore_posts_from_html(posts, html_dir)
        html_restored = sum(1 for post in posts if post.get("html_sha256"))
    records, diagnostics = admin_map.build_admin_map_records(posts)
    html_ids = {str(post.get("id")) for post in posts if post.get("html_sha256")}
    html_restored_map_posts = sum(1 for record in records if str(record.get("map_id")) in html_ids)
    days = []
    for day in sorted({r["trading_date_utc"] for r in records}):
        selected = admin_map.frozen_map.select_maps_for_date(records, day)
        zones = [z for record in selected.get("selected", []) for z in record.get("zones", [])]
        centers = sorted((float(z["zone_low"]) + float(z["zone_high"])) / 2 for z in zones)
        gaps = [b - a for a, b in zip(centers, centers[1:]) if b > a]
        widths = [float(z["zone_high"]) - float(z["zone_low"]) for z in zones]
        days.append({
            "trading_date_utc": day,
            "candidate_post_ids": [str(r["map_id"]) for r in selected.get("candidates", [])],
            "selected_post_ids": [str(r["map_id"]) for r in selected.get("selected", [])],
            "selected_zone_count": len(zones),
            "strength_counts": dict(collections.Counter(z["strength"] for z in zones)),
            "median_zone_width": round(statistics.median(widths), 4) if widths else None,
            "median_center_gap": round(statistics.median(gaps), 4) if gaps else None,
            "duplicate_post_count": len(selected.get("dropped_duplicates", [])),
            "replaced_post_count": len(selected.get("replaced_by_full_revision", [])),
            "dropped_without_max_count": len(selected.get("dropped_no_max", [])),
            "selection_status": selected.get("status"),
        })
    return {
        "schema": "admin_grid_archive_audit/v1",
        "source_file": posts_path.name,
        "channel_posts": len(posts),
        "html_restored_posts": html_restored,
        "html_restored_map_posts": html_restored_map_posts,
        "parsed_map_posts": len(records),
        "unique_map_dates": len(days),
        "first_map_date": min((r["trading_date_utc"] for r in records), default=None),
        "last_map_date": max((r["trading_date_utc"] for r in records), default=None),
        "diagnostics": diagnostics,
        "by_date": days,
        "boundary": "post parsing and geometry inventory only; not a trading-performance test",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("posts_jsonl", type=Path, help="channel_posts.jsonl exported from the monitor")
    parser.add_argument("--html-dir", type=Path, help="optional cached Telegram HTML directory; restores actual message bodies instead of reply previews")
    parser.add_argument("--output", type=Path, help="optional JSON output path; default prints to stdout")
    args = parser.parse_args()
    result = summarize(args.posts_jsonl, args.html_dir)
    text = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
