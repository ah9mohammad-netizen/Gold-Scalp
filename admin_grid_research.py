#!/usr/bin/env python3
"""Continuous, separate research monitor for admin-map/grid hypotheses.

This is an exploratory paper-only path. It never writes to the frozen v1
ledger and never places broker/live orders. Each arm combines one map-grade
interpretation with one of the three frozen trade-rule parameter sets. The
monitor polls public Telegram and Dukascopy 1m bid/ask data throughout the day,
using only bars and map posts available at the poll timestamp.
"""
from __future__ import annotations

import copy
import csv
import datetime as dt
import hashlib
import json
import os
import statistics
import time
from pathlib import Path
from typing import Any

import admin_map
import engine as E
import grid_research as GR
import parse_map as PM
from fetch_quotes import CSV_FIELDS, parse_ts as quote_parse_ts, ts_display

UTC = dt.timezone.utc
MAP_PATHS = {
    "RED_ONLY": {"max"},
    "BLUE_ONLY": {"normal"},
    "MIXED_MARKS": {"mixed_normal_max"},
    "MARKED_GRID": {"max", "normal", "mixed_normal_max"},
    "FULL_GRID": None,
}
STRATEGY_NAMES = ("LEADER", "INCUMBENT", "TIME_EXCLUDE_0004")
POLL_SECONDS = max(30, int(os.environ.get("ADMIN_GRID_POLL_SECONDS", "60")))
MIN_ELIGIBLE_BARS = 30
MAX_QUOTE_AGE_SECONDS = 180


def _jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows = []
    with path.open("r", encoding="utf-8") as stream:
        for line in stream:
            try:
                obj = json.loads(line)
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            if isinstance(obj, dict):
                rows.append(obj)
    return rows


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def _atomic_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows), encoding="utf-8")
    tmp.replace(path)


def _atomic_json(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def _read_cached_posts(path: Path) -> dict[str, dict[str, Any]]:
    return {str(r.get("id")): r for r in _jsonl(path) if r.get("id") is not None}


def _fetch_posts(posts_path: Path, html_dir: Path, trade_date: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Bootstrap a broad channel history once, then refresh latest pages each poll."""
    cached = _read_cached_posts(posts_path)
    bootstrap = not cached
    posts, pages = PM.fetch_telegram_posts(
        target_date=trade_date,
        max_pages=120 if bootstrap else 2,
        lookback_days=3650,
        save_dir=html_dir,
    )
    for post in posts:
        pid = post.get("id")
        if pid is not None and str(pid) not in cached:
            cached[str(pid)] = post
            _append_jsonl(posts_path, post)

    # Keep the append-only parser output as raw evidence, but run map selection
    # from a resolved copy built from each Telegram post's actual body. Telegram
    # puts quoted reply previews in a class that the frozen parser can mistake
    # for the post body; those previews can be truncated map fragments.
    actual_path = posts_path.with_name("channel_posts_actual.jsonl")
    if actual_path.is_file():
        actual_cache = _read_cached_posts(actual_path)
    else:
        actual_cache = {str(p["id"]): p for p in admin_map.restore_posts_from_html(
            list(cached.values()), html_dir) if p.get("id") is not None}
    restored_fetched = admin_map.restore_posts_from_html(posts, html_dir)
    changed = False
    for post in restored_fetched:
        pid = post.get("id")
        if pid is None:
            continue
        key = str(pid)
        old = actual_cache.get(key)
        if old is None or (post.get("html_sha256") and old.get("text") != post.get("text")):
            actual_cache[key] = post
            changed = True
    if changed or not actual_path.is_file():
        resolved = sorted(actual_cache.values(), key=lambda p: (p.get("timestamp_utc") or "", int(p.get("id") or 0)))
        _atomic_jsonl(actual_path, resolved)
    return sorted(actual_cache.values(), key=lambda p: (p.get("timestamp_utc") or "", int(p.get("id") or 0))), pages


def _refresh_quotes(trade_date: str, price_dir: Path, now: dt.datetime, minutes: int = 15) -> dict[str, Any]:
    """Refresh only the newest completed minutes, merging into this arm's cache."""
    from dukascopy_python import OfferSide, TimeUnit, fetch_candles

    day_start = dt.datetime.fromisoformat(trade_date).replace(tzinfo=UTC)
    end = now.astimezone(UTC).replace(second=0, microsecond=0)
    start = max(day_start, end - dt.timedelta(minutes=minutes))
    if end <= start:
        return {"status": "not_started", "rows": 0, "last_utc": None}

    price_dir.mkdir(parents=True, exist_ok=True)
    merged: dict[str, dict[str, dict[str, Any]]] = {"bid": {}, "ask": {}}
    fetched = []
    for side, enum in (("bid", OfferSide.BID), ("ask", OfferSide.ASK)):
        path = price_dir / f"xauusd_1m_{side}_{trade_date}.csv"
        if path.is_file():
            with path.open("r", encoding="utf-8-sig", newline="") as stream:
                for row in csv.DictReader(stream):
                    if row.get("timestamp_utc"):
                        merged[side][row["timestamp_utc"]] = {k: row.get(k, "") for k in CSV_FIELDS[1:]}
        candles = list(fetch_candles("XAU-USD", 1, TimeUnit.MINUTE, enum, start, end))
        for c in candles:
            stamp = c.timestamp.replace(tzinfo=c.timestamp.tzinfo or UTC).astimezone(UTC)
            if stamp.date().isoformat() != trade_date:
                continue
            key = ts_display(stamp)
            merged[side][key] = {
                "open": c.open, "high": c.high, "low": c.low, "close": c.close,
                "volume": c.volume,
            }
            fetched.append(key)
        tmp = path.with_suffix(path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS, lineterminator="\n")
            writer.writeheader()
            for stamp in sorted(merged[side]):
                writer.writerow({"timestamp_utc": stamp, **merged[side][stamp]})
        tmp.replace(path)

    common = sorted(set(merged["bid"]) & set(merged["ask"]))
    metadata = {
        "instrument": "XAU-USD", "source": "Dukascopy public feed via dukascopy-python",
        "interval": "1m", "date_utc": trade_date, "retrieved_utc": now.isoformat(),
        "volume_metric": "Dukascopy candle volume (tick-volume proxy; not centralized traded volume)",
        "bid_rows": len(merged["bid"]), "ask_rows": len(merged["ask"]),
        "first_utc": common[0] if common else None, "last_utc": common[-1] if common else None,
        "new_rows": len(set(fetched)),
    }
    age_seconds = None
    if common:
        age_seconds = max(0.0, (end - quote_parse_ts(common[-1])).total_seconds())
    metadata["latest_bar_age_seconds"] = age_seconds
    _atomic_json(price_dir / f"xauusd_1m_{trade_date}_metadata.json", metadata)
    status = "empty" if not common else ("stale" if age_seconds is not None and age_seconds > MAX_QUOTE_AGE_SECONDS else "ok")
    return {"status": status, "rows": len(common), "last_utc": common[-1] if common else None,
            "latest_bar_age_seconds": age_seconds, "metadata": metadata}


def _load_sequence(trade_date: str, price_dir: Path):
    previous = E.PRICE
    try:
        E.PRICE = price_dir
        return E.load_days([trade_date]).get(trade_date, [])
    finally:
        E.PRICE = previous


def _volume_features(trade_date: str, price_dir: Path, signal_time: str) -> dict[str, Any]:
    stamp = quote_parse_ts(signal_time)
    volumes: dict[str, list[tuple[dt.datetime, float]]] = {"bid": [], "ask": []}
    for side in volumes:
        path = price_dir / f"xauusd_1m_{side}_{trade_date}.csv"
        if not path.is_file():
            continue
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                try:
                    volumes[side].append((quote_parse_ts(row["timestamp_utc"]), float(row.get("volume") or 0)))
                except (ValueError, KeyError):
                    continue
    by_time = {t: (dict(volumes["bid"])[t] + dict(volumes["ask"])[t]) / 2
               for t in set(dict(volumes["bid"])) & set(dict(volumes["ask"]))}
    prior = [v for t, v in sorted(by_time.items()) if t < stamp]
    signal_volume = by_time.get(stamp)
    baseline = statistics.median(prior[-20:]) if len(prior) >= 20 else None
    return {
        "signal_tick_volume": round(signal_volume, 6) if signal_volume is not None else None,
        "prior_20_median_tick_volume": round(baseline, 6) if baseline is not None else None,
        "tick_volume_ratio": round(signal_volume / baseline, 4) if signal_volume is not None and baseline else None,
        "volume_source_note": "Dukascopy tick-volume proxy, not centralized XAU/USD traded volume",
    }


def _engine_zones(selected: list[dict[str, Any]]) -> list[dict[str, Any]]:
    zones = []
    for m in selected:
        for z in m["zones"]:
            zones.append({
                **z, "map_id": str(z["map_id"]), "zone_index": int(z["zone_index"]),
                "lo": float(z["zone_low"]), "hi": float(z["zone_high"]),
                "pub": PM.parse_ts(z["map_post_time_utc"]),
            })
    return zones


def _arm_rows(trade_date: str, seq: list[dict[str, Any]], zones: list[dict[str, Any]], price_dir: Path,
              spec: dict[str, Any], poll_time: str, final_session: bool = False) -> list[dict[str, Any]]:
    rows = []
    for map_path, allowed_strengths in MAP_PATHS.items():
        path_zones = [z for z in zones if allowed_strengths is None or z.get("strength") in allowed_strengths]
        for strategy in STRATEGY_NAMES:
            params = copy.deepcopy(spec["arms"][strategy])
            params["strength"] = "all"  # the path-specific grade selection is applied above
            arms_name = f"{map_path}__{strategy}"
            canddata, funnel = E.candidates({trade_date: seq}, {trade_date: path_zones}, params)
            trades, suppressed = E.simulate(canddata, params, spec["costs"]["slip"], spec["costs"]["fee"], "fixed", 0)
            fires = {(str(c["map"]), int(c["zone"])): c["fire"]
                     for c in canddata.get(trade_date, (seq, []))[1]}
            for trade in trades:
                fire_index = fires.get((str(trade["map"]), int(trade["zone"])))
                fire_time = seq[fire_index]["t"].isoformat() if fire_index is not None else None
                status = "closed" if final_session or trade["exit_reason"] != "session_end" else "open"
                row = {
                    "trade_date": trade_date, "arm": arms_name, "strategy": strategy,
                    "map_path": map_path, "map_id": str(trade["map"]), "zone_index": int(trade["zone"]),
                    "fire_utc": fire_time, "side": trade["side"],
                    "entry_utc": trade["entry_time"], "exit_utc": trade["exit_time"],
                    "entry": trade["entry"], "exit_or_mark": trade["exit"],
                    "stop": trade["stop"], "target": trade["target"], "stop_dist": trade["stop_dist"],
                    "R_or_mark_R": trade["R"], "exit_reason": trade["exit_reason"],
                    "position_status": status, "poll_utc": poll_time,
                    **(_volume_features(trade_date, price_dir, fire_time) if fire_time else {}),
                }
                rows.append(row)
    return rows


def _persist_closed(rows: list[dict[str, Any]], out_dir: Path, filename: str = "trades.jsonl",
                    schema: str = "admin_grid_paper/v1") -> None:
    path = out_dir / filename
    known = set()
    for row in _jsonl(path):
        key = (row.get("trade_date"), row.get("arm"), row.get("map_id"), row.get("zone_index"), row.get("fire_utc"))
        known.add(key)
    for row in rows:
        if row["position_status"] != "closed":
            continue
        key = (row["trade_date"], row["arm"], row["map_id"], row["zone_index"], row["fire_utc"])
        if key not in known:
            _append_jsonl(path, {**row, "schema": schema})
            known.add(key)


def _grid_arm_rows(trade_date: str, seq: list[dict[str, Any]], grids: dict[str, list[dict[str, Any]]],
                   price_dir: Path, spec: dict[str, Any], poll_time: str,
                   final_session: bool = False) -> list[dict[str, Any]]:
    """Replay each frozen strategy on admin-reference and generated grids separately."""
    rows = []
    for method, method_zones in grids.items():
        for strategy in STRATEGY_NAMES:
            params = copy.deepcopy(spec["arms"][strategy])
            params["strength"] = "all"
            canddata, _ = E.candidates({trade_date: seq}, {trade_date: method_zones}, params)
            trades, _ = E.simulate(canddata, params, spec["costs"]["slip"], spec["costs"]["fee"], "fixed", 0)
            fires = {(str(c["map"]), int(c["zone"])): c["fire"]
                     for c in canddata.get(trade_date, (seq, []))[1]}
            for trade in trades:
                fire_index = fires.get((str(trade["map"]), int(trade["zone"])))
                fire_time = seq[fire_index]["t"].isoformat() if fire_index is not None else None
                status = "closed" if final_session or trade["exit_reason"] != "session_end" else "open"
                rows.append({
                    "trade_date": trade_date, "arm": f"{method}__{strategy}", "strategy": strategy,
                    "grid_method": method, "map_id": str(trade["map"]), "zone_index": int(trade["zone"]),
                    "source_admin_map_ids": sorted({str(z.get("map_id")) for z in method_zones}),
                    "fire_utc": fire_time, "side": trade["side"],
                    "entry_utc": trade["entry_time"], "exit_utc": trade["exit_time"],
                    "entry": trade["entry"], "exit_or_mark": trade["exit"],
                    "stop": trade["stop"], "target": trade["target"], "stop_dist": trade["stop_dist"],
                    "R_or_mark_R": trade["R"], "exit_reason": trade["exit_reason"],
                    "position_status": status, "poll_utc": poll_time,
                    **(_volume_features(trade_date, price_dir, fire_time) if fire_time else {}),
                })
    return rows


def _persist_grid_benchmarks(rows: list[dict[str, Any]], out_dir: Path) -> None:
    path = out_dir / "grid_benchmarks.jsonl"
    known = {(r.get("trade_date"), r.get("active_map_date"), tuple(r.get("map_ids", [])), r.get("grid_method"))
             for r in _jsonl(path)}
    for row in rows:
        key = (row.get("trade_date"), row.get("active_map_date"), tuple(row.get("map_ids", [])), row.get("grid_method"))
        if key not in known:
            _append_jsonl(path, {**row, "schema": "admin_grid_geometry/v1"})
            known.add(key)


def _review_progress(out_dir: Path, eligible_arms: list[str], trade_date: str) -> dict[str, Any]:
    """Per-arm review counters; zero-trade but valid observed sessions count."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in _jsonl(out_dir / "trades.jsonl"):
        grouped.setdefault(str(row.get("arm", "?")), []).append(row)
    observed: dict[str, set[str]] = {f"{mp}__{strategy}": set() for mp in MAP_PATHS for strategy in STRATEGY_NAMES}
    for row in _jsonl(out_dir / "status.jsonl"):
        day = str(row.get("trade_date", ""))
        for arm in row.get("eligible_arms", []):
            if arm in observed and day:
                observed[arm].add(day)
    for arm in eligible_arms:
        if arm in observed:
            observed[arm].add(trade_date)
    result = {}
    for arm in (f"{mp}__{strategy}" for mp in MAP_PATHS for strategy in STRATEGY_NAMES):
        rows = grouped.get(arm, [])
        count = len(rows)
        sessions = len(observed[arm])
        values = [float(r.get("R_or_mark_R") or 0) for r in rows]
        result[arm] = {
            "closed_trades": count,
            "eligible_sessions": sessions,
            "total_R": round(sum(values), 4),
            "mean_R": round(sum(values) / count, 4) if count else None,
            "win_pct": round(100 * sum(v > 0 for v in values) / count, 2) if count else None,
            "review_threshold_met": count >= 100 or sessions >= 20,
            "threshold_rule": "review reminder at 100 closed model trades OR 20 observed dates with at least 30 common bars and a parsed active map; zero-trade dates count",
        }
    return result


def run_cycle(data_root: Path = Path("/data"), now: dt.datetime | None = None,
              *, fetch_posts: bool = True, fetch_prices: bool = True) -> dict[str, Any]:
    """Run one live monitoring cycle; injectable flags make it offline-testable."""
    now = (now or dt.datetime.now(UTC)).astimezone(UTC)
    trade_date = now.date().isoformat()
    out_dir = data_root / "admin_grid"
    maps_dir = out_dir / "maps"
    price_dir = out_dir / "price"
    posts_path = maps_dir / "channel_posts.jsonl"
    maps_dir.mkdir(parents=True, exist_ok=True)
    price_dir.mkdir(parents=True, exist_ok=True)

    pages: list[dict[str, Any]] = []
    actual_posts_path = maps_dir / "channel_posts_actual.jsonl"
    posts = _read_cached_posts(actual_posts_path if actual_posts_path.is_file() else posts_path)
    if fetch_posts:
        fetched, pages = _fetch_posts(posts_path, maps_dir / "html", trade_date)
        posts = {str(p["id"]): p for p in fetched if p.get("id") is not None}
    all_posts = sorted(posts.values(), key=lambda p: (p.get("timestamp_utc") or "", int(p.get("id") or 0)))
    map_records, diagnostics = admin_map.build_admin_map_records(all_posts)
    active = admin_map.select_active_maps_for_date(map_records, trade_date, now.isoformat())

    spec = json.loads((Path(__file__).resolve().parent / "frozen_spec.json").read_text(encoding="utf-8"))

    # Finalize yesterday's research rows from its retained intraday cache. This
    # remains wholly separate from the frozen v1 ledger and is idempotent.
    previous_date = (now.date() - dt.timedelta(days=1)).isoformat()
    previous_bid = price_dir / f"xauusd_1m_bid_{previous_date}.csv"
    previous_ask = price_dir / f"xauusd_1m_ask_{previous_date}.csv"
    if previous_bid.is_file() and previous_ask.is_file():
        previous_active = admin_map.select_active_maps_for_date(
            map_records, previous_date, f"{previous_date}T23:59:59+00:00"
        )
        previous_seq = _load_sequence(previous_date, price_dir)
        previous_zones = _engine_zones(previous_active.get("selected", []))
        if len(previous_seq) >= 300 and previous_zones:
            previous_rows = _arm_rows(previous_date, previous_seq, previous_zones, price_dir,
                                     spec, now.isoformat(), final_session=True)
            _persist_closed(previous_rows, out_dir)
            previous_grids = GR.build_grids(previous_zones, previous_date)
            previous_grid_rows = _grid_arm_rows(previous_date, previous_seq, previous_grids, price_dir,
                                                spec, now.isoformat(), final_session=True)
            _persist_closed(previous_grid_rows, out_dir, "grid_trades.jsonl", "admin_grid_strategy_paper/v1")
            previous_benchmarks = [
                {"trade_date": previous_date, "active_map_date": previous_active.get("active_map_date"),
                 "map_ids": previous_active.get("map_ids", [r.get("map_id") for r in previous_active.get("selected", [])]),
                 **benchmark}
                for benchmark in GR.benchmark_grids(previous_grids)
            ]
            _persist_grid_benchmarks(previous_benchmarks, out_dir)

    quote_status = {"status": "not_requested", "rows": 0, "last_utc": None}
    if fetch_prices:
        quote_status = _refresh_quotes(trade_date, price_dir, now)
    seq = _load_sequence(trade_date, price_dir) if quote_status.get("status") in ("ok", "not_requested") else []

    selected = active.get("selected", []) if active.get("status") == "ok" else []
    zones = _engine_zones(selected)
    eligible_arms = []
    if len(seq) >= MIN_ELIGIBLE_BARS and zones:
        # A session counts even when a path has no qualifying-grade zone; that
        # is meaningful no-signal coverage rather than missing data.
        eligible_arms = [f"{map_path}__{strategy}" for map_path in MAP_PATHS for strategy in STRATEGY_NAMES]
    arm_rows = _arm_rows(trade_date, seq, zones, price_dir, spec, now.isoformat()) if len(seq) >= MIN_ELIGIBLE_BARS and zones else []
    _persist_closed(arm_rows, out_dir)

    grids = GR.build_grids(zones, trade_date) if zones else {m: [] for m in GR.METHODS}
    grid_benchmarks = [
        {"trade_date": trade_date, "active_map_date": active.get("active_map_date"),
         "map_ids": [str(r.get("map_id")) for r in selected], **benchmark}
        for benchmark in GR.benchmark_grids(grids)
    ]
    _persist_grid_benchmarks(grid_benchmarks, out_dir)
    grid_arm_rows = (_grid_arm_rows(trade_date, seq, grids, price_dir, spec, now.isoformat())
                     if len(seq) >= MIN_ELIGIBLE_BARS and zones else [])
    _persist_closed(grid_arm_rows, out_dir, "grid_trades.jsonl", "admin_grid_strategy_paper/v1")

    result = {
        "schema": "admin_grid_monitor/v1", "poll_utc": now.isoformat(),
        "trade_date": trade_date, "map_status": active.get("status"),
        "active_map_date": active.get("active_map_date"), "carried_forward": active.get("carried_forward"),
        "map_ids": [r["map_id"] for r in selected], "map_notes": active.get("notes", []),
        "map_diagnostics": diagnostics[:20], "fetched_pages": pages,
        "quotes": quote_status, "bars": len(seq),
        "strategies": list(STRATEGY_NAMES), "map_paths": list(MAP_PATHS),
        "eligible_arms": eligible_arms,
        "arm_rows": arm_rows,
        "grid_research": {
            "methods": list(GR.METHODS),
            "benchmark_rows": grid_benchmarks,
            "strategy_arm_rows": grid_arm_rows,
            "grid_trade_count": len(_jsonl(out_dir / "grid_trades.jsonl")),
            "trade_output": "grid_trades.jsonl (separate from admin-grade-path trades and frozen ledger)",
            "construction_note": "REGULARIZED_ADMIN is an admin-anchored post-publication geometry control, not an independent grid predictor; it uses the published zones and equalizes spacing",
        },
        "closed_trade_count": len(_jsonl(out_dir / "trades.jsonl")),

        "data_boundary": "paper research only; no orders; outcomes are model simulations",
    }
    _append_jsonl(out_dir / "status.jsonl", {k: v for k, v in result.items() if k not in ("arm_rows", "grid_research", "review_progress_by_arm")})
    result["review_progress_by_arm"] = _review_progress(out_dir, eligible_arms, trade_date)
    _atomic_json(out_dir / "current.json", result)
    return result


def monitor_loop(data_root: Path = Path("/data"), sleep=time.sleep) -> None:
    print(f"[admin-grid] continuous monitor started; interval={POLL_SECONDS}s; separate /data/admin_grid ledger", flush=True)
    while True:
        try:
            result = run_cycle(data_root)
            print(f"[admin-grid] {result['trade_date']} maps={result['map_ids']} bars={result['bars']} closed={result['closed_trade_count']}", flush=True)
        except Exception as exc:  # a transient public feed error must not stop Telegram or frozen ledger
            print(f"[admin-grid] cycle error: {type(exc).__name__}: {exc}", flush=True)
        sleep(POLL_SECONDS)
