#!/usr/bin/env python3
"""fetch_quotes.py — Dukascopy public 1-minute XAU/USD bid/ask quotes.

Same source and pattern as the research (`dukascopy-python==7.0.0`,
`fetch_candles("XAU-USD", 1, TimeUnit.MINUTE, OfferSide.BID|ASK, start, end)`),
written as per-day CSV files:

    <price_dir>/xauusd_1m_bid_YYYY-MM-DD.csv
    <price_dir>/xauusd_1m_ask_YYYY-MM-DD.csv
    <price_dir>/xauusd_1m_YYYY-MM-DD_metadata.json

CSV columns: timestamp_utc,open,high,low,close,volume  (one row per minute).

Public data only: no key, no account, no orders.  Dukascopy XAU-USD is an OTC
spot proxy, not Eplanet/MT5 and not futures.
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

CSV_FIELDS = ["timestamp_utc", "open", "high", "low", "close", "volume"]
SIDES = ("bid", "ask")


class QuoteError(RuntimeError):
    """Raised when quotes cannot be fetched or are unusable."""


def parse_ts(ts):
    return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone(timezone.utc)


def iso_utc(dt_obj):
    return dt_obj.astimezone(timezone.utc).isoformat()


def ts_display(dt_obj):
    """Pandas-compatible timestamp text used in the research CSV files."""
    return dt_obj.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S+00:00")


def price_paths(price_dir, date_str):
    d = Path(price_dir)
    return {
        "bid": d / f"xauusd_1m_bid_{date_str}.csv",
        "ask": d / f"xauusd_1m_ask_{date_str}.csv",
        "meta": d / f"xauusd_1m_{date_str}_metadata.json",
    }


def read_price_rows(path):
    """Read a per-day side CSV; returns list of (ts_str, o, h, l, c, v)."""
    rows = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            ts = r.get("timestamp_utc")
            if not ts:
                continue
            try:
                rows.append((
                    ts,
                    float(r["open"]), float(r["high"]), float(r["low"]),
                    float(r["close"]), (float(r["volume"]) if r.get("volume") not in (None, "") else 0.0),
                ))
            except (KeyError, TypeError, ValueError):
                continue
    return rows


def file_info(path):
    """SHA-256 + row stats of a side CSV (or None if missing/empty)."""
    p = Path(path)
    if not p.exists() or p.stat().st_size == 0:
        return None
    raw = p.read_bytes()
    rows = read_price_rows(p)
    if not rows:
        return None
    return {
        "path": str(p),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "rows": len(rows),
        "first_utc": rows[0][0],
        "last_utc": rows[-1][0],
    }


def _fetch_side(date_str, side, out_path, start=None, end=None):
    """Fetch one side of one day from Dukascopy and write the CSV atomically."""
    from dukascopy_python import OfferSide, TimeUnit, fetch_candles  # lazy import

    y, m, d = (int(x) for x in date_str.split("-"))
    day_start = datetime(y, m, d, 0, 0, tzinfo=timezone.utc)
    day_end = day_start + timedelta(days=1)
    start = start or day_start
    end = end or day_end
    if end <= start:
        raise QuoteError(f"empty interval for {date_str}: {start} >= {end}")
    side_enum = OfferSide.BID if side == "bid" else OfferSide.ASK
    candles = list(fetch_candles("XAU-USD", 1, TimeUnit.MINUTE, side_enum, start, end))
    rows = []
    for c in candles:
        ts = c.timestamp
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        rows.append({
            "timestamp_utc": ts_display(ts),
            "open": c.open, "high": c.high, "low": c.low, "close": c.close, "volume": c.volume,
        })
    # keep only minutes inside the requested UTC day
    rows = [r for r in rows if r["timestamp_utc"][:10] == date_str]
    rows.sort(key=lambda r: r["timestamp_utc"])
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(out_path.suffix + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    tmp.replace(out_path)
    return rows


def ensure_day_quotes(date_str, price_dir, fetch=True, overwrite=False, timeout_note=None):
    """Make sure per-day bid+ask CSV files exist locally.

    Returns a dict:
      {status: "ok"|"missing"|"fetch_failed", fetched: [sides], errors: [...],
       bid: info|None, ask: info|None, meta_path: str}
    Never raises for missing data; raises only on programming errors.
    """
    paths = price_paths(price_dir, date_str)
    fetched, errors = [], []
    for side in SIDES:
        p = paths[side]
        info = file_info(p)
        if info is not None and not overwrite:
            continue
        if not fetch:
            errors.append(f"{side} file missing: {p}")
            continue
        try:
            _fetch_side(date_str, side, p)
            fetched.append(side)
        except Exception as exc:  # noqa: BLE001 - report, never crash the day
            errors.append(f"{side} fetch failed: {exc!r}")
    bid, ask = file_info(paths["bid"]), file_info(paths["ask"])
    if fetched:
        meta = {
            "instrument": "XAU-USD",
            "source": "Dukascopy public feed via dukascopy-python",
            "interval": "1m",
            "date_utc": date_str,
            "retrieved_utc": iso_utc(datetime.now(timezone.utc)),
            "spot_not_futures": True,
            "eplanet_verified": False,
            "bid_rows": bid["rows"] if bid else 0,
            "bid_first_utc": bid["first_utc"] if bid else None,
            "bid_last_utc": bid["last_utc"] if bid else None,
            "ask_rows": ask["rows"] if ask else 0,
            "ask_first_utc": ask["first_utc"] if ask else None,
            "ask_last_utc": ask["last_utc"] if ask else None,
        }
        paths["meta"].parent.mkdir(parents=True, exist_ok=True)
        paths["meta"].write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    status = "ok" if (bid and ask) else "missing"
    return {"status": status, "fetched": fetched, "errors": errors, "bid": bid, "ask": ask,
            "meta_path": str(paths["meta"]) if paths["meta"].exists() else None}


def main(argv=None):
    import argparse

    ap = argparse.ArgumentParser(description="Fetch Dukascopy 1m XAU/USD bid/ask quotes for a UTC date")
    ap.add_argument("--date", required=True, help="UTC session date YYYY-MM-DD")
    ap.add_argument("--price-dir", default="data/price")
    ap.add_argument("--no-fetch", action="store_true", help="only report cache status, do not fetch")
    ap.add_argument("--overwrite", action="store_true", help="re-fetch even if a cached file exists")
    args = ap.parse_args(argv)
    res = ensure_day_quotes(args.date, args.price_dir, fetch=not args.no_fetch, overwrite=args.overwrite)
    print(json.dumps({k: v for k, v in res.items() if k not in ("meta_path",)}, indent=1, default=str))
    return 0 if res["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
