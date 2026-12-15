#!/usr/bin/env python3
"""run_daily.py — daily paper-trading ledger for the frozen XAU/USD treasure-map rule.

One run per closed trading session:
  1. resolve the session date (default: yesterday UTC) and guards,
  2. fetch/load the day's Dukascopy 1m bid/ask quotes,
  3. load the day's map zones (cached CSV, saved Telegram posts/HTML, or the
     public Telegram page https://t.me/s/sabtenam_trade),
  4. validate the frozen spec (arm dicts + engine sha256; refuse on drift unless
     --force-spec),
  5. run the frozen engine (`engine.py`, byte-identical port of r6_engine.py)
     for exactly three arms: LEADER, INCUMBENT, TIME_EXCLUDE_0004,
  6. append JSONL rows to the append-only ledger (candidates / summary / status).

Boundaries: NO account, NO broker, NO credentials, NO orders, NO money movement.
Read-only public data (Dukascopy candles, public Telegram web page). NO strategy
changes, NO tuning, NO new variants. NO profitability claims. Everything UTC.
This is a measurement instrument for the prospective evidence gate
(>=100 prospective trades across >=20 sessions), NOT a live trading system.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import json
import os
import sys
import time
import traceback
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

import engine as E  # noqa: E402  (frozen engine, copied byte-identical from r6_engine.py)
import fetch_quotes as FQ  # noqa: E402
import parse_map as PM  # noqa: E402

SCHEMA = "xau_paper_ledger/v1"
PROSPECTIVE_START = "2026-12-15"   # first genuinely unseen session (map 6773)
GATE_MIN_TRADES = 100
GATE_MIN_SESSIONS = 20
ARMS = ["LEADER", "INCUMBENT", "TIME_EXCLUDE_0004"]
FROZEN_ARM_NAMES = {"LEADER": "TIME_EXCLUDE_0004_ATR2.0", "INCUMBENT": "INCUMBENT",
                    "TIME_EXCLUDE_0004": "TIME_EXCLUDE_0004"}
REQUIRED_ARM_KEYS = sorted(E.INCUMBENT.keys())
MIN_SESSION_MINUTES = 300   # fewer minutes than this on a closed day = missing_quotes
SHORT_SESSION_MINUTES = 1000
EARLY_CLOSE_MIN_END = datetime.strptime("19:00", "%H:%M").time()
SEED_FILES = ("candidates.jsonl", "summary.jsonl", "status.jsonl")


# --------------------------------------------------------------------------- #
# small utilities
# --------------------------------------------------------------------------- #
def utcnow():
    return datetime.now(timezone.utc)


def run_utc_str():
    return utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def canonical_json(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def code_version():
    try:
        import subprocess
        out = subprocess.run(["git", "-C", str(BASE), "describe", "--always", "--dirty"],
                             capture_output=True, text=True, timeout=10)
        if out.returncode == 0 and out.stdout.strip():
            return "git:" + out.stdout.strip()
    except Exception:
        pass
    return "unversioned"


def parse_ts(s):
    return datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(timezone.utc)


# --------------------------------------------------------------------------- #
# frozen spec validation
# --------------------------------------------------------------------------- #
def spec_payload(spec):
    """The hash-pinned part of frozen_spec.json."""
    return {
        "schema": spec.get("schema"),
        "arms": spec.get("arms"),
        "costs": spec.get("costs"),
        "engine_sha256": (spec.get("engine") or {}).get("sha256"),
        "protocol_refs": spec.get("protocol_refs"),
    }


def expected_spec_sha(spec):
    return sha256_bytes(canonical_json(spec_payload(spec)).encode("utf-8"))


def load_and_validate_spec(spec_path, engine_path):
    """Returns (spec, problems) where problems is a list of strings (empty = ok)."""
    problems = []
    try:
        spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return None, [f"cannot read frozen spec {spec_path}: {exc!r}"]
    pinned = spec.get("spec_sha256")
    actual = expected_spec_sha(spec)
    if pinned != actual:
        problems.append(f"frozen spec hash mismatch: file pins {pinned} but canonical content hashes to {actual}")
    engine_path = Path(engine_path)
    if not engine_path.exists():
        problems.append(f"engine file missing: {engine_path}")
    else:
        engine_sha = sha256_file(engine_path)
        want = (spec.get("engine") or {}).get("sha256")
        if engine_sha != want:
            problems.append(f"engine.py sha256 mismatch: file is {engine_sha} but spec pins {want}")
    arms = spec.get("arms") or {}
    if list(arms.keys()) != ARMS:
        problems.append(f"spec arms must be exactly {ARMS}, found {list(arms.keys())}")
    if spec.get("arm_order") not in (None, ARMS):
        problems.append(f"spec arm_order {spec.get('arm_order')} != {ARMS}")
    for arm in ARMS:
        p = arms.get(arm) or {}
        missing = [k for k in REQUIRED_ARM_KEYS if k not in p]
        if missing:
            problems.append(f"arm {arm} missing parameter keys: {missing}")
        if p.get("strength") != "max":
            problems.append(f"arm {arm} strength must be 'max'")
    costs = spec.get("costs") or {}
    if costs.get("slip") != 0.20 or costs.get("fee") != 0.10:
        problems.append(f"spec costs must be base costs slip=0.20 fee=0.10, found {costs}")
    return spec, problems


# --------------------------------------------------------------------------- #
# append-only ledger helpers (never rewrite, never edit)
# --------------------------------------------------------------------------- #
def append_jsonl(path, rows):
    """Append rows to a JSONL file.  Opens in 'a' mode only — never rewrites."""
    if not rows:
        return 0
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())
    return len(rows)


def read_jsonl(path):
    path = Path(path)
    if not path.exists():
        return []
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


@contextlib.contextmanager
def ledger_lock(ledger_dir, stale_seconds=1800):
    """Exclusive lockfile around ledger writes (concurrency guard)."""
    ledger_dir = Path(ledger_dir)
    ledger_dir.mkdir(parents=True, exist_ok=True)
    lock = ledger_dir / ".lock"
    acquired = False
    if lock.exists():
        try:
            age = time.time() - lock.stat().st_mtime
        except OSError:
            age = 0
        if age > stale_seconds:
            with contextlib.suppress(OSError):
                lock.unlink()
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        os.write(fd, f"{os.getpid()} {utcnow().isoformat()}\n".encode())
        os.close(fd)
        acquired = True
    except FileExistsError:
        raise RuntimeError(f"ledger lock present: {lock} (another run in progress)")
    try:
        yield
    finally:
        if acquired:
            with contextlib.suppress(OSError):
                lock.unlink()


def effective_summaries(summary_rows):
    """Latest version per (trade_date, arm) — append-only 'last line wins'."""
    eff = {}
    for r in summary_rows:
        eff[(r.get("trade_date"), r.get("arm"))] = r
    return eff


# --------------------------------------------------------------------------- #
# quotes
# --------------------------------------------------------------------------- #
def load_day_sequence(price_dir, trade_date):
    """Build the engine sequence for one date via engine.load_days (frozen loader)."""
    old = E.PRICE
    E.PRICE = Path(price_dir)
    try:
        seqs = E.load_days([trade_date])
    finally:
        E.PRICE = old
    return seqs.get(trade_date, [])


# --------------------------------------------------------------------------- #
# maps
# --------------------------------------------------------------------------- #
def resolve_day_maps(args, trade_date, maps_dir):
    """Resolve the day's map zones.  Returns (result, sources, origin).

    origin describes where the maps came from (for the ledger).
    """
    maps_dir = Path(maps_dir)
    # 1) explicit zones CSV
    if args.zones_csv:
        res, src = PM.zones_csv_day_maps(args.zones_csv, trade_date)
        return res, src, f"zones_csv:{Path(args.zones_csv).name}"
    # 2) canonical day cache written by earlier runs
    day_cache = maps_dir / f"map_zones_day_{trade_date}.csv"
    if day_cache.exists():
        res, src = PM.zones_csv_day_maps(day_cache, trade_date)
        return res, src, f"cache_day:{day_cache.name}"
    # 3) explicit posts JSON snapshot
    if args.posts_json:
        try:
            posts = PM.load_posts_json(args.posts_json)
        except Exception as exc:  # noqa: BLE001
            return {"status": "map_parse_failed", "selected": [], "candidates": [],
                    "notes": [f"cannot read posts json: {exc!r}"],
                    "bad": [{"map_id": None, "problem": "unreadable_posts_json", "snippet": str(exc)[:500]}]}, \
                   [{"path": str(args.posts_json), "sha256": None}], f"posts_json:{Path(args.posts_json).name}"
        res = PM.build_day_maps(posts, trade_date)
        src = [{"path": str(args.posts_json), "sha256": sha256_file(args.posts_json)}]
        return res, src, f"posts_json:{Path(args.posts_json).name}"
    # 4) saved posts snapshot for this date
    snap = maps_dir / f"posts_{trade_date}.json"
    if snap.exists():
        try:
            posts = PM.load_posts_json(snap)
            res = PM.build_day_maps(posts, trade_date)
            return res, [{"path": snap.name, "sha256": sha256_file(snap)}], f"posts_snapshot:{snap.name}"
        except Exception as exc:  # noqa: BLE001
            res = {"status": "map_parse_failed", "selected": [], "candidates": [],
                   "notes": [f"cannot read posts snapshot: {exc!r}"],
                   "bad": [{"map_id": None, "problem": "unreadable_posts_snapshot", "snippet": str(exc)[:500]}]}
            return res, [{"path": snap.name, "sha256": None}], f"posts_snapshot:{snap.name}"
    # 5) cached zone CSVs in maps_dir (research-style CSVs or per-map CSVs)
    res, src = PM.cached_day_maps(maps_dir, trade_date)
    if res["status"] == "ok":
        return res, src, "cache_csv"
    # 6) saved HTML pages in maps_dir/html
    html_dir = maps_dir / "html"
    if html_dir.is_dir():
        posts = []
        for f in sorted(html_dir.glob("*.html")):
            try:
                posts.extend(PM.parse_posts_html(f.read_text(encoding="utf-8", errors="replace")))
            except Exception:  # noqa: BLE001
                continue
        if posts:
            seen = {}
            for p in posts:
                seen.setdefault(p["id"], p)
            posts = sorted(seen.values(), key=lambda p: p["id"])
            res2 = PM.build_day_maps(posts, trade_date)
            if res2["status"] != "missing_map":
                n = len(list(html_dir.glob("*.html")))
                return res2, [{"path": f"html/*.html ({n} files)", "sha256": None}], "html_cache"
    # 7) live public Telegram page (read-only), unless --no-fetch
    if args.no_fetch:
        res.setdefault("notes", []).append("--no-fetch: no live Telegram fetch attempted")
        return res, src, "no_fetch"
    try:
        posts, pages = PM.fetch_telegram_posts(url=args.telegram_url, target_date=trade_date,
                                               max_pages=args.telegram_pages,
                                               save_dir=maps_dir / "html")
    except Exception as exc:  # noqa: BLE001
        return {"status": "map_parse_failed", "selected": [], "candidates": [],
                "notes": [f"telegram fetch failed: {exc!r}"],
                "bad": [{"map_id": None, "problem": "telegram_fetch_failed", "snippet": str(exc)[:500]}]}, \
               [], "telegram_fetch_failed"
    # save the raw post snapshot (evidence only)
    try:
        maps_dir.mkdir(parents=True, exist_ok=True)
        (maps_dir / f"posts_{trade_date}.json").write_text(
            json.dumps({"retrieved_utc": run_utc_str(), "source": args.telegram_url,
                        "count": len(posts), "pages": pages, "posts": posts},
                       ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    res2 = PM.build_day_maps(posts, trade_date)
    src = [{"path": p["url"], "sha256": p["sha256"]} for p in pages]
    return res2, src, "telegram_live"


def persist_day_maps(maps_dir, trade_date, selected):
    """Write per-map zone CSVs and the canonical selected-day CSV to the cache."""
    maps_dir = Path(maps_dir)
    maps_dir.mkdir(parents=True, exist_ok=True)
    for m in selected:
        PM.write_map_csv(PM.map_record_to_zone_rows(m), maps_dir / f"map_zones_{m['map_id']}_{trade_date}.csv")
    rows = PM.selected_zone_rows(selected)
    PM.write_map_csv(rows, maps_dir / f"map_zones_day_{trade_date}.csv")


def zones_for_engine(selected):
    """Engine zone dicts (lo, hi, pub, strength, map_id, zone_index) for the day."""
    out = []
    for m in selected:
        for z in m["zones"]:
            out.append({
                "map_id": str(z["map_id"]), "map_url": z.get("map_url", ""),
                "map_post_time_utc": z["map_post_time_utc"], "trading_date_utc": z["trading_date_utc"],
                "zone_index": int(z["zone_index"]), "zone_low": z["zone_low"], "zone_high": z["zone_high"],
                "color": z.get("color", "none"), "strength": z["strength"],
                "lo": float(z["zone_low"]), "hi": float(z["zone_high"]),
                "pub": parse_ts(z["map_post_time_utc"]),
            })
    return out


# --------------------------------------------------------------------------- #
# arm evaluation
# --------------------------------------------------------------------------- #
def evaluate_arm(arm, p, trade_date, seq, day_zones, slip, fee):
    """Run the frozen engine for one arm on one day.

    Returns (rows, trades, stats, funnel) where rows are ledger candidate rows
    (without the run-level fields, which the caller adds).
    """
    canddata, funnel = E.candidates({trade_date: seq}, {trade_date: day_zones}, p)
    trades, sups = E.simulate(canddata, p, slip, fee, "fixed", 0)
    st = E.stats(trades)

    seq_len = len(seq)
    tfbars = E.bars_for(seq, p["tf"])
    atr = E.atr14_series(seq)
    day_cands = {}
    for c in canddata.get(trade_date, (seq, []))[1]:
        day_cands[(str(c["map"]), int(c["zone"]))] = c
    sup_by = {(str(s["map"]), int(s["zone"])): s["reason"] for s in sups}
    trade_by = {(str(t["map"]), int(t["zone"])): t for t in trades}
    zone_by = {(str(z["map_id"]), int(z["zone_index"])): z for z in day_zones}

    rows = []
    for f in funnel:
        if f["day"] != trade_date:
            continue
        key = (str(f["map"]), int(f["zone"]))
        z = zone_by.get(key)
        stage = f["stage"]
        trade = trade_by.get(key)
        sup_reason = sup_by.get(key)
        if trade is not None:
            stage = "signal"
        elif sup_reason is not None:
            stage = sup_reason

        # context: the frozen trigger called directly (same function/args as candidates())
        ctx = None
        if z is not None:
            sig, _ = E.trigger(seq, tfbars, z, p)
            ctx = sig
        row = {
            "map_id": key[0],
            "map_post_time_utc": z["map_post_time_utc"] if z else None,
            "zone_index": key[1],
            "zone_low": float(z["zone_low"]) if z else None,
            "zone_high": float(z["zone_high"]) if z else None,
            "strength": f.get("strength"),
            "side": (trade or ctx or {}).get("side"),
            "stage": stage,
            "reason_detail": reason_detail(stage, p, seq, ctx, z),
        }
        if ctx is not None:
            fire = ctx["fire"]
            row["touch_utc"] = seq[ctx["touch"]]["t"].isoformat() if ctx.get("touch") is not None and ctx["touch"] < seq_len else None
            row["break_utc"] = ctx["break_time"].isoformat() if ctx.get("break_time") is not None else None
            row["fire_utc"] = seq[fire]["t"].isoformat()
            if fire < seq_len and atr[fire] is not None:
                row["atr14_signal"] = round(atr[fire], 4)
            if fire + 1 < seq_len:
                q = seq[fire + 1]["q"]
                row["spread_entry"] = round(q["ask"]["open"] - q["bid"]["open"], 4)
        if trade is not None:
            row.update({
                "entry_utc": trade["entry_time"],
                "exit_utc": trade["exit_time"],
                "entry": trade["entry"], "exit": trade["exit"],
                "stop": trade["stop"], "target": trade["target"],
                "stop_dist": trade["stop_dist"], "tp_dist": trade["tp_dist"],
                "spread_entry": trade["spread"],
                "entry_delay_min": trade["entry_delay"],
                "R": trade["R"],
                "usd_per_oz": round(trade["R"] * trade["stop_dist"], 4),
                "exit_reason": trade["exit_reason"],
                "entry_hour": trade["entry_hour"],
            })
        rows.append(row)

    return rows, trades, st, funnel


def reason_detail(stage, p, seq, ctx, z):
    if stage == "filtered_time":
        hour = seq[ctx["fire"]]["t"].hour if ctx is not None else None
        return f"signal fire bar hour={hour:02d} UTC excluded by entry_hour_exclude={p.get('entry_hour_exclude')}"
    if stage == "overlap_suppressed":
        return "signal at/before the previous trade's exit bar (one position at a time)"
    if stage == "no_next_minute":
        return "fire bar is the last minute of the session; no next-minute entry exists"
    if stage == "no_touch":
        return "price never touched the zone after map_post_time_utc"
    if stage == "touch_no_break":
        return "zone touched, no close beyond the zone edge"
    if stage == "break_no_retest":
        return "zone broken, no retest within wait_min minutes"
    if stage == "retest_no_confirm":
        return "retest happened, confirmation closes not reached within wait_min"
    if stage == "invalidated_deep":
        return "retest went deeper than pen beyond the zone edge"
    if stage == "filtered_spread":
        return "entry-bar spread exceeded spread_max"
    if stage == "filtered_no_atr":
        return "ATR14 undefined at the signal bar"
    if stage == "filtered_drift":
        return "signal direction misaligned with 4h drift"
    if stage == "filtered_drift_zero":
        return "4h drift was zero"
    if stage == "filtered_drift_undefined":
        return "4h drift undefined (fewer than two complete 4h blocks)"
    if stage == "filtered_open":
        return "signal inside the skipped minutes after session open"
    if stage == "signal":
        return None
    return None


# --------------------------------------------------------------------------- #
# main run
# --------------------------------------------------------------------------- #
def build_parser():
    ap = argparse.ArgumentParser(
        description="Daily paper-trading ledger for the frozen XAU/USD treasure-map rule "
                    "(3 arms: LEADER, INCUMBENT, TIME_EXCLUDE_0004). Paper evidence only.")
    ap.add_argument("--date", help="trading session date YYYY-MM-DD (UTC calendar date of the quotes); "
                                   "default: yesterday UTC")
    ap.add_argument("--no-fetch", action="store_true", help="use local files only (no Dukascopy / Telegram network)")
    ap.add_argument("--dry-run", action="store_true", help="compute and print, write nothing to the ledger")
    ap.add_argument("--force-spec", action="store_true", help="continue even if the frozen spec hash differs (logged)")
    ap.add_argument("--partial", action="store_true", help="score a session that is not closed yet (is_partial:true)")
    ap.add_argument("--recompute", action="store_true", help="append a new version for an already-scored date")
    ap.add_argument("--backfill", action="store_true", help="tag rows backfill:true (NEVER counted in the gate)")
    ap.add_argument("--price-dir", default=os.environ.get("PRICE_DIR", str(BASE / "data" / "price")))
    ap.add_argument("--maps-dir", default=os.environ.get("MAPS_DIR", str(BASE / "data" / "maps")))
    ap.add_argument("--zones-csv", default=None, help="explicit zone CSV for the date (bundle schema)")
    ap.add_argument("--posts-json", default=None, help="explicit Telegram posts snapshot JSON")
    ap.add_argument("--ledger-dir", default=os.environ.get("LEDGER_DIR", str(BASE / "ledger")))
    ap.add_argument("--state", default=os.environ.get("STATE_PATH", str(BASE / "state.json")))
    ap.add_argument("--spec", default=str(BASE / "frozen_spec.json"))
    ap.add_argument("--telegram-url", default=PM.DEFAULT_TELEGRAM_URL)
    ap.add_argument("--telegram-pages", type=int, default=3)
    ap.add_argument("--log-json", action="store_true",
                    help="also print the ledger summary rows as JSON lines to stdout (scheduler log backup)")
    return ap


def print_arm_line(trade_date, arm, st):
    print(f"{trade_date} {arm} n={st['n']} total_R={st['total_R']:.2f} "
          f"mean_R={st['mean_R']:.2f} win={st['win_pct']:.1f}% maxDD={st['maxDD']:.2f}")


def main(argv=None):
    args = build_parser().parse_args(argv)
    run_utc = run_utc_str()
    today_utc = utcnow().date()
    trade_date = args.date or (today_utc - timedelta(days=1)).isoformat()
    try:
        date.fromisoformat(trade_date)
    except ValueError:
        print(f"error: --date must be YYYY-MM-DD, got {trade_date!r}", file=sys.stderr)
        return 1
    ledger_dir = Path(args.ledger_dir)
    price_dir = Path(args.price_dir)
    maps_dir = Path(args.maps_dir)
    status_path = ledger_dir / "status.jsonl"
    engine_path = BASE / "engine.py"
    run_base = {"schema": SCHEMA, "run_utc": run_utc, "trade_date": trade_date}
    tried = {"price_dir": str(price_dir), "maps_dir": str(maps_dir), "ledger_dir": str(ledger_dir),
             "zones_csv": args.zones_csv, "posts_json": args.posts_json}
    spec_override = False
    try:
        # ------------------------------------------------------------------ spec
        spec, problems = load_and_validate_spec(args.spec, engine_path)
        if problems:
            if not args.force_spec:
                msg = "; ".join(problems)
                print(f"ABORT spec check: {msg}", file=sys.stderr)
                if not args.dry_run:
                    append_jsonl(status_path, [{**run_base, "status": "spec_mismatch", "message": msg,
                                                "input_paths": tried, "engine_sha256": sha256_file(engine_path),
                                                "spec_path": str(args.spec), "code_version": code_version()}])
                return 2
            spec_override = True
            print("WARNING --force-spec: frozen spec check failed and was overridden: " + "; ".join(problems),
                  file=sys.stderr)
        spec_sha = expected_spec_sha(spec)
        engine_sha = sha256_file(engine_path)
        arms = spec["arms"]
        costs = {"slip": float(spec["costs"]["slip"]), "fee": float(spec["costs"]["fee"])}
        protocol_ref = spec.get("protocol_refs", {}).get("protocol", "protocol_round6.json")
        cv = code_version()

        with ledger_lock(ledger_dir) if not args.dry_run else contextlib.nullcontext():
            # ------------------------------------------------------------ quotes
            qres = FQ.ensure_day_quotes(trade_date, price_dir, fetch=not args.no_fetch, overwrite=False)
            if qres["status"] != "ok":
                msg = f"no usable quotes for {trade_date}: {'; '.join(qres['errors']) or 'bid/ask file missing'}"
                print(f"{trade_date} status=missing_quotes ({msg})")
                if not args.dry_run:
                    append_jsonl(status_path, [{**run_base, "status": "missing_quotes", "message": msg,
                                                "input_paths": tried, "quotes": {k: qres[k] for k in ("fetched", "errors")},
                                                "engine_sha256": engine_sha, "spec_sha256": spec_sha,
                                                "code_version": cv}])
                return 0
            bid, ask = qres["bid"], qres["ask"]
            seq = load_day_sequence(price_dir, trade_date)
            if not seq:
                msg = f"quotes exist but no usable minutes for {trade_date} (bid/ask join empty)"
                print(f"{trade_date} status=missing_quotes ({msg})")
                if not args.dry_run:
                    append_jsonl(status_path, [{**run_base, "status": "missing_quotes", "message": msg,
                                                "input_paths": tried, "bid": bid, "ask": ask,
                                                "engine_sha256": engine_sha, "spec_sha256": spec_sha,
                                                "code_version": cv}])
                return 0
            first_utc, last_utc = seq[0]["t"], seq[-1]["t"]
            bar_count = len(seq)
            last_dt = parse_ts(ask["last_utc"])
            last_day = last_dt.date().isoformat()
            last_time = last_dt.time()
            # Closed-session guard (spec section 6.7): a session counts as closed when
            # the quote file runs to the end of its UTC day (>= 23:55Z), or (for a past
            # UTC day) the file ends after the earliest natural early close seen in the
            # research data (19:44Z on 2026-11-27; Fridays end 21:59Z).  A file that stops
            # earlier than that (e.g. the 2026-12-15 07:38Z partial) is a partial
            # snapshot and needs --partial.
            is_partial = bool(args.partial)
            # too few usable minutes for a closed day: treat as missing quotes (spec 6.1)
            if bar_count < MIN_SESSION_MINUTES and not is_partial:
                msg = (f"quotes for {trade_date} have only {bar_count} minutes of bid/ask overlap "
                       f"(first {first_utc.isoformat()}, last {last_utc.isoformat()}); treating as missing. "
                       f"Use --partial to score a partial session explicitly.")
                print(f"{trade_date} status=missing_quotes ({msg})")
                if not args.dry_run:
                    append_jsonl(status_path, [{**run_base, "status": "missing_quotes", "message": msg,
                                                "input_paths": tried, "bar_count": bar_count,
                                                "first_utc": first_utc.isoformat(), "last_utc": last_utc.isoformat(),
                                                "bid": bid, "ask": ask,
                                                "engine_sha256": engine_sha, "spec_sha256": spec_sha,
                                                "code_version": cv}])
                return 0
            last_ok = (last_day > trade_date) or (last_day == trade_date and last_time >= EARLY_CLOSE_MIN_END)
            closed = last_ok
            if not closed and not is_partial:
                msg = (f"session {trade_date} is not closed yet: last quote {ask['last_utc']} "
                       f"(need the day to run to >= 19:00Z or 23:55Z). Re-run after close or pass --partial.")
                print(f"{trade_date} status=partial_only ({msg})")
                if not args.dry_run:
                    append_jsonl(status_path, [{**run_base, "status": "partial_only", "message": msg,
                                                "input_paths": tried, "bar_count": bar_count,
                                                "first_utc": first_utc.isoformat(), "last_utc": last_utc.isoformat(),
                                                "bid": bid, "ask": ask,
                                                "engine_sha256": engine_sha, "spec_sha256": spec_sha,
                                                "code_version": cv}])
                return 0
            short_session = (not is_partial) and bar_count < SHORT_SESSION_MINUTES

            # -------------------------------------------------------------- maps
            mres, map_sources, map_origin = resolve_day_maps(args, trade_date, maps_dir)
            if mres["status"] != "ok":
                st_name = mres["status"]
                detail = "; ".join(mres.get("notes", []) or [])
                bad = mres.get("bad") or []
                if bad:
                    detail = (detail + " | " if detail else "") + "; ".join(
                        f"{b.get('map_id')}:{b.get('problem')}" for b in bad)
                msg = f"{st_name} for {trade_date}: {detail or 'no map zones resolved'}"
                print(f"{trade_date} status={st_name} ({msg})")
                if not args.dry_run:
                    row = {**run_base, "status": st_name, "message": msg, "input_paths": tried,
                           "map_origin": map_origin, "map_sources": map_sources,
                           "candidate_maps": [
                               {"map_id": str(c["map_id"]), "map_post_time_utc": c["map_post_time_utc"],
                                "zone_count": len(c["zones"])}
                               for c in (mres.get("candidates") or [])],
                           "engine_sha256": engine_sha, "spec_sha256": spec_sha, "code_version": cv}
                    if bad:
                        row["raw_text_snippet"] = bad[0].get("snippet", "")[:1500]
                    append_jsonl(status_path, [row])
                return 0

            selected = mres["selected"]
            map_ids = [str(m["map_id"]) for m in selected]
            zone_rows = PM.selected_zone_rows(selected)
            zones_bytes = PM.canonical_zones_bytes(zone_rows)
            zones_sha = sha256_bytes(zones_bytes)
            zones_rows_n = len(zone_rows)
            max_zone_rows = [z for z in zone_rows if z["strength"] == "max"]
            map_post_times = [m["map_post_time_utc"] for m in selected]
            session_start = datetime.fromisoformat(trade_date).replace(tzinfo=timezone.utc)
            posted_after_start = any(parse_ts(t) >= session_start for t in map_post_times)

            # ------------------------------------------------------------ inputs
            inputs = {
                "bid_sha256": bid["sha256"], "ask_sha256": ask["sha256"],
                "bid_rows": bid["rows"], "ask_rows": ask["rows"],
                "first_utc": min(first_utc, seq[0]["t"]).isoformat(), "last_utc": last_utc.isoformat(),
                "zones_sha256": zones_sha, "zones_rows": zones_rows_n,
                "max_zones": len(max_zone_rows), "map_ids": map_ids,
                "bid_file": Path(bid["path"]).name, "ask_file": Path(ask["path"]).name,
                "map_origin": map_origin,
            }
            inputs_hash = sha256_bytes(canonical_json({
                "bid_sha256": bid["sha256"], "ask_sha256": ask["sha256"], "zones_sha256": zones_sha,
                "spec_sha256": spec_sha, "engine_sha256": engine_sha, "is_partial": is_partial,
            }).encode("utf-8"))

            # ---------------------------------------------- idempotency / versions
            if not args.dry_run:
                ledger_dir.mkdir(parents=True, exist_ok=True)
            existing = read_jsonl(ledger_dir / "summary.jsonl")
            eff = effective_summaries(existing)
            prior_versions = [r for r in existing if r.get("trade_date") == trade_date]
            # crash-safe: a run that died after appending candidates but before summary
            # still bumps the version, so a retry never writes duplicate version numbers.
            if (ledger_dir / "candidates.jsonl").exists():
                cand_versions = [{"trade_date": r.get("trade_date"), "version": r.get("version", 1),
                                  "run_id": r.get("run_id"), "is_partial": r.get("is_partial"),
                                  "backfill": r.get("backfill"), "inputs_hash": r.get("inputs_hash")}
                                 for r in read_jsonl(ledger_dir / "candidates.jsonl")
                                 if r.get("trade_date") == trade_date]
                prior_versions = prior_versions + cand_versions
            prior_version = max([int(r.get("version", 1)) for r in prior_versions], default=0)
            prior_latest = (sorted(prior_versions, key=lambda r: int(r.get("version", 1)))[-1]
                            if prior_versions else None)
            if prior_latest is not None:
                prior_partial = bool(prior_latest.get("is_partial"))
                same_key = (prior_latest.get("inputs_hash") == inputs_hash
                            and prior_partial == is_partial
                            and bool(prior_latest.get("backfill")) == bool(args.backfill))
                if same_key and not args.recompute:
                    print(f"{trade_date} already scored (run_id={prior_latest.get('run_id')}); nothing to do")
                    return 0
                # Automatic append is allowed ONLY for the partial -> final transition
                # (a finalized full-day re-score supersedes the earlier partial run).
                if prior_partial and not is_partial:
                    pass
                elif not args.recompute:
                    reason = ("already scored as a final session" if not prior_partial
                              else "already has a partial version with different inputs")
                    print(f"{trade_date} {reason} (run_id={prior_latest.get('run_id')}); "
                          f"nothing to do (use --recompute to append a new version)")
                    return 0
            version = prior_version + 1 if prior_latest is not None else 1
            run_id = f"{trade_date}-v{version}"
            supersedes = prior_latest.get("run_id") if prior_latest is not None else None

            # ------------------------------------------------------------ arms
            day_zones = zones_for_engine(selected)
            all_rows, arm_summaries, arm_stats, arm_trades = [], [], {}, {}
            for arm in ARMS:
                p = arms[arm]
                rows, trades, st, funnel = evaluate_arm(arm, p, trade_date, seq, day_zones,
                                                        costs["slip"], costs["fee"])
                arm_stats[arm] = st
                arm_trades[arm] = trades
                for row in rows:
                    row["map_posted_after_session_start"] = (
                        parse_ts(row["map_post_time_utc"]) >= session_start if row["map_post_time_utc"] else None)
                for row in rows:
                    full = {
                        "schema": SCHEMA, "run_utc": run_utc, "run_id": run_id, "version": version,
                        "trade_date": trade_date, "arm": arm, "backfill": bool(args.backfill),
                        "is_partial": is_partial,
                        "expected_finalization": "pending" if is_partial else None,
                        "supersedes": supersedes,
                        "map_id": row["map_id"], "map_post_time_utc": row["map_post_time_utc"],
                        "zone_index": row["zone_index"], "zone_low": row["zone_low"],
                        "zone_high": row["zone_high"], "strength": row["strength"], "side": row["side"],
                        "stage": row["stage"], "reason_detail": row["reason_detail"],
                        "touch_utc": row.get("touch_utc"), "break_utc": row.get("break_utc"),
                        "fire_utc": row.get("fire_utc"), "entry_utc": row.get("entry_utc"),
                        "exit_utc": row.get("exit_utc"),
                        "entry": row.get("entry"), "exit": row.get("exit"),
                        "stop": row.get("stop"), "target": row.get("target"),
                        "stop_dist": row.get("stop_dist"), "tp_dist": row.get("tp_dist"),
                        "atr14_signal": row.get("atr14_signal"), "spread_entry": row.get("spread_entry"),
                        "entry_delay_min": row.get("entry_delay_min", 0),
                        "R": row.get("R"), "usd_per_oz": row.get("usd_per_oz"),
                        "exit_reason": row.get("exit_reason"),
                        "map_posted_after_session_start": row["map_posted_after_session_start"],
                        "inputs": inputs, "inputs_hash": inputs_hash,
                        "engine_sha256": engine_sha, "spec_sha256": spec_sha,
                        "spec_override": bool(spec_override),
                        "protocol_ref": protocol_ref, "code_version": cv,
                    }
                    all_rows.append(full)

                # per-arm day stats
                tot_usd = round(float(sum(t["R"] * t["stop_dist"] for t in trades)), 4)
                sess_pos = 1 if (trades and st["total_R"] > 0) else 0
                arm_summaries.append({
                    "schema": SCHEMA, "run_utc": run_utc, "run_id": run_id, "version": version,
                    "trade_date": trade_date, "arm": arm, "backfill": bool(args.backfill),
                    "is_partial": is_partial,
                    "expected_finalization": "pending" if is_partial else None,
                    "supersedes": supersedes,
                    "n": st["n"], "total_R": st["total_R"], "mean_R": st["mean_R"],
                    "median_R": st.get("median_R", 0.0), "win_pct": st["win_pct"],
                    "maxDD_R": st["maxDD"], "total_usd_per_oz": tot_usd,
                    "pos_sessions": sess_pos, "sessions": 1 if trades else 0,
                    "bar_count": bar_count, "first_utc": first_utc.isoformat(), "last_utc": last_utc.isoformat(),
                    "short_session": bool(short_session),
                    "maps": [{"map_id": str(m["map_id"]), "map_post_time_utc": m["map_post_time_utc"],
                              "zones": len(m["zones"]),
                              "max_zones": sum(1 for z in m["zones"] if z["strength"] == "max")}
                             for m in selected],
                    "map_posted_after_session_start": bool(posted_after_start),
                    "inputs_hash": inputs_hash, "engine_sha256": engine_sha, "spec_sha256": spec_sha,
                    "spec_override": bool(spec_override), "protocol_ref": protocol_ref, "code_version": cv,
                })

            # ------------------------------------------------ cumulative / gate
            eff_new = dict(eff)
            for srow in arm_summaries:
                eff_new[(srow["trade_date"], srow["arm"])] = srow
            # provisional (non-backfill partial) totals from the new run
            prospective_sessions = sorted({
                d for (d, a), r in eff_new.items()
                if a == ARMS[0] and not r.get("backfill") and not r.get("is_partial") and d >= PROSPECTIVE_START
            })
            partial_sessions = sorted({
                d for (d, a), r in eff_new.items()
                if a == ARMS[0] and not r.get("backfill") and r.get("is_partial") and d >= PROSPECTIVE_START
            })
            gate_progress = {
                "prospective_sessions_since_2026_12_15": len(prospective_sessions),
                "prospective_trades_since_2026_12_15": None,  # per arm below
                "gate_sessions_required": GATE_MIN_SESSIONS,
                "gate_trades_required": GATE_MIN_TRADES,
                "partial_provisional_sessions": len(partial_sessions),
            }
            for srow in arm_summaries:
                arm = srow["arm"]
                rows_for_arm = [(d, r) for (d, a), r in eff_new.items()
                                if a == arm and not r.get("backfill") and not r.get("is_partial")
                                and d >= PROSPECTIVE_START]
                cum_sessions = len(rows_for_arm)
                cum_n = sum(int(r.get("n", 0)) for _, r in rows_for_arm)
                cum_total_R = round(float(sum(float(r.get("total_R", 0.0)) for _, r in rows_for_arm)), 4)
                prov = [(d, r) for (d, a), r in eff_new.items()
                        if a == arm and not r.get("backfill") and r.get("is_partial") and d >= PROSPECTIVE_START]
                srow["cum_n"] = cum_n
                srow["cum_total_R"] = cum_total_R
                srow["cum_sessions"] = cum_sessions
                srow["provisional_partial_n"] = sum(int(r.get("n", 0)) for _, r in prov)
                srow["provisional_partial_sessions"] = len(prov)
                srow["gate_progress"] = {
                    **gate_progress,
                    "prospective_trades_since_2026_12_15": cum_n,
                    "gate_counts_met": bool(cum_n >= GATE_MIN_TRADES and cum_sessions >= GATE_MIN_SESSIONS),
                }

            # ------------------------------------------------------------ output
            if args.dry_run:
                print(f"DRY RUN {trade_date} run_id={run_id} version={version} maps={map_ids} "
                      f"bars={bar_count} rows={len(all_rows)}")
                for arm in ARMS:
                    print_arm_line(trade_date, arm, arm_stats[arm])
                print(json.dumps({r["arm"]: r for r in arm_summaries}, ensure_ascii=False, indent=1))
                return 0

            append_jsonl(ledger_dir / "candidates.jsonl", all_rows)
            append_jsonl(ledger_dir / "summary.jsonl", arm_summaries)
            ok_row = {
                **run_base, "status": "ok", "run_id": run_id, "version": version,
                "message": f"scored {trade_date}: maps={map_ids} bars={bar_count} "
                           f"candidates={len(all_rows)} partial={is_partial} backfill={bool(args.backfill)}",
                "is_partial": is_partial, "backfill": bool(args.backfill), "supersedes": supersedes,
                "inputs_hash": inputs_hash, "inputs": inputs, "input_paths": tried,
                "map_origin": map_origin, "map_sources": map_sources,
                "bar_count": bar_count, "first_utc": first_utc.isoformat(), "last_utc": last_utc.isoformat(),
                "short_session": bool(short_session),
                "spec_sha256": spec_sha, "engine_sha256": engine_sha,
                "spec_override": bool(spec_override), "protocol_ref": protocol_ref, "code_version": cv,
                "arm_summary": {r["arm"]: {"n": r["n"], "total_R": r["total_R"],
                                           "total_usd_per_oz": r["total_usd_per_oz"]} for r in arm_summaries},
            }
            append_jsonl(status_path, [ok_row])

            # snapshots (input hashes only) + day map cache + state
            snap_dir = ledger_dir / "snapshots"
            snap_dir.mkdir(parents=True, exist_ok=True)
            snap = {
                "schema": SCHEMA, "run_utc": run_utc, "run_id": run_id, "trade_date": trade_date,
                "inputs": inputs, "inputs_hash": inputs_hash,
                "map_selection": {
                    "selected": map_ids, "origin": map_origin, "sources": map_sources,
                    "dropped_duplicates": mres.get("dropped_duplicates", []),
                    "replaced_by_full_revision": mres.get("replaced_by_full_revision", []),
                    "dropped_no_max": mres.get("dropped_no_max", []),
                },
            }
            with open(snap_dir / f"{trade_date}_v{version}.json", "w", encoding="utf-8") as f:
                json.dump(snap, f, ensure_ascii=False, indent=1)
            try:
                persist_day_maps(maps_dir, trade_date, selected)
            except Exception:  # noqa: BLE001
                pass
            state = {"schema": SCHEMA, "last_run_utc": run_utc, "last_trade_date": trade_date,
                     "last_run_id": run_id, "dates": {}}
            try:
                if Path(args.state).exists():
                    old_state = json.loads(Path(args.state).read_text(encoding="utf-8"))
                    state["dates"] = old_state.get("dates", {})
            except Exception:  # noqa: BLE001
                pass
            state["dates"][trade_date] = {
                "latest_run_id": run_id, "version": version, "is_partial": is_partial,
                "backfill": bool(args.backfill), "inputs_hash": inputs_hash,
                "bars": bar_count, "maps": map_ids, "run_utc": run_utc,
            }
            Path(args.state).parent.mkdir(parents=True, exist_ok=True)
            Path(args.state).write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")

            for arm in ARMS:
                print_arm_line(trade_date, arm, arm_stats[arm])
            print(f"{trade_date} run_id={run_id} version={version} maps={map_ids} bars={bar_count} "
                  f"rows={len(all_rows)} partial={is_partial} backfill={bool(args.backfill)} -> ledger appended")
            if args.log_json:
                for srow in arm_summaries:
                    print("LEDGER_JSON " + json.dumps(srow, ensure_ascii=False, separators=(",", ":")))
            return 0
    except Exception as exc:  # noqa: BLE001 — never crash silently: record an error row
        tb = traceback.format_exc()
        print(f"ERROR run_daily {trade_date}: {exc!r}\n{tb}", file=sys.stderr)
        if not args.dry_run:
            with contextlib.suppress(Exception):
                append_jsonl(Path(args.ledger_dir) / "status.jsonl",
                             [{**run_base, "status": "error", "message": f"{exc!r}",
                               "traceback": tb[-4000:], "input_paths": tried, "code_version": code_version()}])
        return 1


if __name__ == "__main__":
    sys.exit(main())
