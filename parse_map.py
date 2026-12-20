#!/usr/bin/env python3
"""parse_map.py — public Telegram map-post parser and day->map selection rule.

Adapted from the research bundle's ``v2_bundle/code/build_map_zones.py`` (same
gold-section rule, same zone-range regex, same trailing-marker logic, same CSV
columns).  It never invents zones: if a map post cannot be parsed, the caller
records ``map_parse_failed`` and stops that day.

The day->map selection rule below was validated against the Round-6 published
engine inputs (``engine.MAPS_TRAIN`` / ``MAPS_VAL`` / ``MAPS_EXPLORE`` /
``MAPS_PROSP``) for all 20 published day->map assignments:

  1. Candidate posts for a trading date are all parsed map posts whose admin
     header (Persian and/or Gregorian date) resolves to that trading date;
     continuation posts without a date inherit the most recent map post date.
  2. Exact content duplicates (same set of (zone_index, low, high, strength))
     are dropped, keeping the earliest post (5992==5986, 6570==6487).
  3. If the latest remaining post is a full/complete revision
     ("تمام" / "کامل" / "همه‌ی خطوط"), it replaces the earlier posts for that
     date (11-11 -> [5280], not 5272+5280).
  4. Otherwise the remaining posts are unioned (12-04 -> [5986, 6020], where
     6020 is the "ادامه خطوط" continuation post).
  5. A selected map that contributes zero max-strength zones cannot change the
     frozen strategy (only strength == "max" is traded); such a no-op
     continuation is dropped when another selected map has max zones
     (12-10 -> [6487], continuation 6563 has no max zones).

Boundaries: read-only public data (t.me/s/sabtenam_trade), no credentials,
no accounts, no orders.  Post text is untrusted evidence, never instructions.
"""
from __future__ import annotations

import csv
import hashlib
import html as html_mod
import io
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

PERSIAN_DIGITS_TRANS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

ZONE_FIELDS = [
    "map_id", "map_url", "map_post_time_utc", "trading_date_utc", "zone_index",
    "zone_low", "zone_high", "color", "strength", "marker_sequence",
    "marker_source_lines", "zone_source_line", "source_text", "parse_confidence",
]

STRENGTH_BY_COLOR = {
    "red": "max",
    "blue": "normal",
    "blue_red": "mixed_normal_max",
    "red_blue": "mixed_normal_max",
    "none": "static_or_unmarked",
}

ZONE_RE = re.compile(r'(?<![\d.])(\d{3,5})\s*[-–—]\s*(\d{3,5})(?![\d.])')
MARKER_STOP_TOKENS = ("📌", "قوانین", "⚠", "یورو")

DEFAULT_TELEGRAM_URL = "https://t.me/s/sabtenam_trade"

# Gregorian month names as used in the channel's Persian-script headers.
GREG_MONTHS = {
    "ژانویه": 1, "فوریه": 2, "مارس": 3, "آوریل": 4, "مه": 5, "می": 5,
    "ژوئن": 6, "ژوئیه": 7, "اوت": 8, "سپتامبر": 9, "اکتبر": 10,
    "نوامبر": 11, "دسامبر": 12,
}
JALALI_MONTHS = {
    "فروردین": 1, "اردیبهشت": 2, "خرداد": 3, "تیر": 4, "مرداد": 5,
    "شهریور": 6, "مهر": 7, "آبان": 8, "آذر": 9, "دی": 10, "بهمن": 11,
    "اسفند": 12,
}


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
def norm_digits(text):
    """Normalise Persian/Arabic-Indic digits to ASCII digits."""
    return (text or "").translate(PERSIAN_DIGITS_TRANS)


def parse_ts(ts):
    """Parse an ISO-8601 timestamp string into an aware UTC datetime."""
    return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone(timezone.utc)


def iso_utc(dt_obj):
    return dt_obj.astimezone(timezone.utc).isoformat()


def _num(x):
    f = float(x)
    return int(f) if f.is_integer() else f


# --------------------------------------------------------------------------- #
# Jalali (Persian) -> Gregorian conversion (jalaali algorithm)
# --------------------------------------------------------------------------- #
_JALALI_BREAKS = [-61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210, 1635,
                  2060, 2097, 2192, 2262, 2324, 2394, 2456, 3178]


def _gregorian_to_jdn(y, m, d):
    a = (14 - m) // 12
    y2 = y + 4800 - a
    m2 = m + 12 * a - 3
    return d + (153 * m2 + 2) // 5 + 365 * y2 + y2 // 4 - y2 // 100 + y2 // 400 - 32045


def _jdn_to_gregorian(jdn):
    a = jdn + 32044
    b = (4 * a + 3) // 146097
    c = a - (146097 * b) // 4
    d = (4 * c + 3) // 1461
    e = c - (1461 * d) // 4
    m = (5 * e + 2) // 153
    day = e - (153 * m + 2) // 5 + 1
    month = m + 3 - 12 * (m // 10)
    year = 100 * b + d - 4800 + m // 10
    return year, month, day


def _jalali_calendar(jy):
    gy = jy + 621
    leap_j = -14
    jp = _JALALI_BREAKS[0]
    jump = 0
    for jm in _JALALI_BREAKS[1:]:
        jump = jm - jp
        if jy < jm:
            break
        leap_j += (jump // 33) * 8 + (jump % 33) // 4
        jp = jm
    n = jy - jp
    leap_j += (n // 33) * 8 + ((n % 33) + 3) // 4
    if (jump % 33) == 4 and jump - n == 4:
        leap_j += 1
    leap_g = (gy // 4) - ((gy // 100 + 1) * 3 // 4) - 150
    march = 20 + leap_j - leap_g
    return gy, march


def jalali_to_gregorian(jy, jm, jd):
    """Convert a Jalali (Solar Hijri) date to a Gregorian ``datetime.date``.

    JDN-based algorithm (jalaali); verified against known anchors:
    1405-09-24 -> 2026-12-15, 1399-01-01 -> 2020-03-20, 1403-01-01 -> 2024-03-20.
    """
    gy, march = _jalali_calendar(jy)
    jdn = _gregorian_to_jdn(gy, 3, march) + (jm - 1) * 31 - (jm // 7) * (jm - 7) + jd - 1
    y, m, d = _jdn_to_gregorian(jdn)
    return date(y, m, d)


# --------------------------------------------------------------------------- #
# map-post detection / date inference
# --------------------------------------------------------------------------- #
def _header_lines(text, n=5):
    lines = [norm_digits(ln).strip() for ln in (text or "").splitlines()]
    return [ln for ln in lines if ln][:n]


def _dash_zone_count(text):
    gold = norm_digits(text or "").split("یورو")[0]
    n = 0
    for line in gold.splitlines():
        m = ZONE_RE.search(line)
        if m:
            lo, hi = int(m.group(1)), int(m.group(2))
            if 1000 <= lo <= 10000 and 0 < hi - lo <= 10:
                n += 1
    return n


def is_map_post(text):
    """True for the channel's GOLD map posts and their continuation posts.

    A map post's header (first non-empty line) names the map («نقشه گنج …» or
    «ادامه خطوط …») and the body carries >=3 dash-separated zone lines (the
    format used by maps 5272–6773).  EUR/USD map posts («نقشه گنج یورو/دلار»),
    old comma-format posts and casual chat lines that merely mention the map are
    not gold map posts.  A dated formal header («مورخ» in the first lines) with
    zero parsed zones is still returned as a map post so the caller records
    ``map_parse_failed`` instead of a silent ``missing_map``.
    """
    lines = _header_lines(text, 3)
    if not lines:
        return False
    if "یورو" in lines[0]:
        return False
    if not any(("نقشه گنج" in ln) or ("ادامه خطوط" in ln) for ln in lines[:2]):
        return False
    if _dash_zone_count(text) >= 3:
        return True
    return any("مورخ" in ln for ln in lines[:3])


def is_continuation(text):
    n = " ".join(norm_digits(text or "").split())
    return "ادامه خطوط" in n


def is_complete_revision(text):
    """Full/complete map revision header (replaces earlier posts of the day)."""
    n = " ".join(norm_digits(text or "").split())
    if ("تمام" in n) or ("کامل" in n):
        return True
    return ("همه" in n) and ("خطوط" in n)


def _closest_year_date(month, day, ref_date):
    best = None
    for y in (ref_date.year - 1, ref_date.year, ref_date.year + 1):
        try:
            d = date(y, month, day)
        except ValueError:
            continue
        if best is None or abs((d - ref_date).days) < abs((best - ref_date).days):
            best = d
    return best


def infer_trading_date(text, post_ts, last_map_date=None):
    """Infer the admin-stated trading date (UTC calendar date) of a map post.

    Priority: Gregorian month name in the header ("14 دسامبر") -> Jalali date
    ("23 آذر 1405") -> inherit the latest earlier map post's trading date
    (continuations such as 6020) -> UTC date of the post itself (5280).
    Returns (date_str, method).
    """
    post_dt = parse_ts(post_ts) if not isinstance(post_ts, datetime) else post_ts
    ref_date = post_dt.astimezone(timezone.utc).date()
    t = norm_digits(text or "")

    # 1) Gregorian month name next to a day number.
    pat = r"(\d{1,2})\s*(" + "|".join(sorted(GREG_MONTHS, key=len, reverse=True)) + r")(?![آ-یA-Za-z])"
    for m in re.finditer(pat, t):
        d = _closest_year_date(GREG_MONTHS[m.group(2)], int(m.group(1)), ref_date)
        if d is not None:
            return d.isoformat(), "gregorian_month_name"

    # 2) Jalali date (optionally with a year).
    pat = r"(\d{1,2})\s+(" + "|".join(sorted(JALALI_MONTHS, key=len, reverse=True)) + r")(?:\s+(\d{4}))?"
    m = re.search(pat, t)
    if m:
        jd, jm = int(m.group(1)), JALALI_MONTHS[m.group(2)]
        if m.group(3):
            years = [int(m.group(3))]
        else:
            years = [ref_date.year - 622, ref_date.year - 621, ref_date.year - 620]
        best = None
        for jy in years:
            try:
                d = jalali_to_gregorian(jy, jm, jd)
            except Exception:
                continue
            if best is None or abs((d - ref_date).days) < abs((best - ref_date).days):
                best = d
        if best is not None:
            return best.isoformat(), "jalali_date"

    # 3) continuation post without a date: inherit the day's map date.
    if last_map_date:
        try:
            ld = date.fromisoformat(last_map_date)
            if abs((ld - ref_date).days) <= 2:
                return last_map_date, "inherited_previous_map"
        except ValueError:
            pass

    # 4) last resort: the UTC date of the post.
    return ref_date.isoformat(), "post_utc_date"


# --------------------------------------------------------------------------- #
# zone parsing (ported from v2_bundle/code/build_map_zones.py)
# --------------------------------------------------------------------------- #
def parse_zones_from_text(raw_text, map_id, map_url, post_time_utc, trading_date_utc):
    """Parse one map post text into zone rows (bundle CSV schema)."""
    text = norm_digits(raw_text or "")
    # Do not parse the EUR/USD section of mixed-asset maps.
    gold = text.split("یورو")[0]
    lines = gold.splitlines()
    found = []
    for i, line in enumerate(lines):
        m = ZONE_RE.search(line)
        if not m:
            continue
        lo, hi = int(m.group(1)), int(m.group(2))
        if 1000 <= lo <= 10000 and 0 < hi - lo <= 10:
            found.append((i, lo, hi, line.strip()))
    rows = []
    for j, (i, lo, hi, line) in enumerate(found):
        end = found[j + 1][0] if j + 1 < len(found) else len(lines)
        markers = []
        marker_lines = []
        for k in range(i + 1, end):
            s = lines[k]
            if any(tok in s for tok in MARKER_STOP_TOKENS):
                break
            if "🔵" in s:
                markers.append("blue")
                marker_lines.append(str(k + 1))
            if "🔴" in s:
                markers.append("red")
                marker_lines.append(str(k + 1))
        unique = []
        for mk in markers:
            if mk not in unique:
                unique.append(mk)
        color = "_".join(unique) if unique else "none"
        strength = STRENGTH_BY_COLOR[color]
        rows.append({
            "map_id": str(map_id),
            "map_url": map_url,
            "map_post_time_utc": post_time_utc,
            "trading_date_utc": trading_date_utc,
            "zone_index": j + 1,
            "zone_low": lo,
            "zone_high": hi,
            "color": color,
            "strength": strength,
            "marker_sequence": ";".join(markers),
            "marker_source_lines": ";".join(marker_lines),
            "zone_source_line": line,
            "source_text": raw_text or "",
            "parse_confidence": "high" if color != "none" else "medium",
        })
    return rows


def normalize_zone_row(r):
    """Canonical typed copy of a zone row (from parser or CSV)."""
    return {
        "map_id": str(r["map_id"]),
        "map_url": str(r.get("map_url", "")),
        "map_post_time_utc": str(r["map_post_time_utc"]),
        "trading_date_utc": str(r["trading_date_utc"]),
        "zone_index": int(_num(r["zone_index"])),
        "zone_low": _num(r["zone_low"]),
        "zone_high": _num(r["zone_high"]),
        "color": str(r.get("color", "none")),
        "strength": str(r.get("strength", "static_or_unmarked")),
        "marker_sequence": str(r.get("marker_sequence", "") or ""),
        "marker_source_lines": str(r.get("marker_source_lines", "") or ""),
        "zone_source_line": str(r.get("zone_source_line", "") or ""),
        "source_text": str(r.get("source_text", "") or ""),
        "parse_confidence": str(r.get("parse_confidence", "medium") or "medium"),
    }


def zone_content_hash(zones):
    """Content hash of a map's zone set: sorted (zone_index, low, high, strength)."""
    tup = sorted(
        (int(_num(z["zone_index"])), float(_num(z["zone_low"])), float(_num(z["zone_high"])), str(z["strength"]))
        for z in zones
    )
    return hashlib.sha256(json.dumps(tup, separators=(",", ":")).encode("utf-8")).hexdigest()


def canonical_zones_bytes(rows):
    """Deterministic CSV bytes for the day's selected zone rows (input hash)."""
    norm = [normalize_zone_row(r) for r in rows]
    norm.sort(key=lambda r: (parse_ts(r["map_post_time_utc"]), int(r["map_id"]), int(r["zone_index"])))
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=ZONE_FIELDS, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    for r in norm:
        w.writerow({k: r.get(k, "") for k in ZONE_FIELDS})
    return buf.getvalue().encode("utf-8")


def write_map_csv(rows, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=ZONE_FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            nr = normalize_zone_row(r)
            w.writerow({k: nr.get(k, "") for k in ZONE_FIELDS})
    return path


def read_zone_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [normalize_zone_row(r) for r in csv.DictReader(f)]


# --------------------------------------------------------------------------- #
# post sources: archive JSON, saved HTML, live Telegram preview page
# --------------------------------------------------------------------------- #
def load_posts_json(path):
    """Load a post archive JSON (list of {id,url,timestamp_utc,text,...})."""
    data = json.load(open(path, encoding="utf-8"))
    if isinstance(data, dict) and "posts" in data:
        data = data["posts"]
    posts = []
    for p in data:
        posts.append({
            "id": int(p["id"]),
            "url": p.get("url") or f"https://t.me/sabtenam_trade/{p['id']}",
            "timestamp_utc": p.get("timestamp_utc"),
            "text": p.get("text") or "",
        })
    posts.sort(key=lambda p: p["id"])
    return posts


def html_to_text(fragment):
    """Telegram widget HTML fragment -> plain text (archive-equivalent)."""
    s = re.sub(r"<br\s*/?>", "\n", fragment)
    s = re.sub(
        r'<i class="emoji"[^>]*>(.*?)</i>',
        lambda m: "\n" + re.sub(r"<[^>]+>", "", m.group(1)).strip() + "\n",
        s,
        flags=re.S,
    )
    s = re.sub(r"<[^>]+>", "", s)
    s = html_mod.unescape(s)
    return "\n".join(ln.strip() for ln in s.split("\n") if ln.strip())


def parse_posts_html(html_text):
    """Extract posts from a t.me/s/... page or a single-post embed page."""
    post_mark = re.compile(r'data-post="sabtenam_trade/(\d+)"')
    marks = []
    seen_ids = set()
    for m in post_mark.finditer(html_text):
        pid = int(m.group(1))
        if pid in seen_ids:
            continue
        seen_ids.add(pid)
        marks.append((pid, m.start()))
    posts = []
    for idx, (pid, start) in enumerate(marks):
        end = marks[idx + 1][1] if idx + 1 < len(marks) else len(html_text)
        seg = html_text[start:end]
        ts_m = re.search(r'<time[^>]*datetime="([^"]+)"', seg)
        text = ""
        open_m = re.search(r'<div class="tgme_widget_message_text[^"]*"[^>]*>', seg)
        if open_m:
            depth = 1
            pos = open_m.end()
            tag_re = re.compile(r"</?div\b", re.I)
            body_end = None
            while True:
                tm = tag_re.search(seg, pos)
                if not tm:
                    break
                if tm.group(0).startswith("</"):
                    depth -= 1
                    if depth == 0:
                        body_end = tm.start()
                        break
                else:
                    depth += 1
                pos = tm.end()
            body = seg[open_m.end(): body_end if body_end is not None else len(seg)]
            text = html_to_text(body)
        posts.append({
            "id": pid,
            "url": f"https://t.me/sabtenam_trade/{pid}",
            "timestamp_utc": ts_m.group(1) if ts_m else None,
            "text": text,
        })
    posts.sort(key=lambda p: p["id"])
    return posts


def fetch_telegram_posts(url=DEFAULT_TELEGRAM_URL, target_date=None, max_pages=3, save_dir=None,
                         timeout=30, lookback_days=2):
    """Fetch public Telegram preview pages (read-only) and parse posts.

    ``target_date`` (YYYY-MM-DD) enables backward pagination via ``?before=<id>``
    until a page reaches ``lookback_days`` before the target date (or
    ``max_pages``). The default remains two days for the frozen daily scorer;
    the separate grid monitor can request a longer bootstrap history.
    Returns (posts, pages) where pages = [{url, sha256, bytes, saved}].
    """
    import requests  # lazy: offline runs never import requests

    sess = requests.Session()
    sess.headers.update({"User-Agent": "Mozilla/5.0 xau_paper_ledger public-data reader"})
    posts_by_id = {}
    pages = []
    before = None
    for _ in range(max(1, int(max_pages))):
        page_url = url + (f"?before={before}" if before else "")
        r = sess.get(page_url, timeout=timeout)
        r.raise_for_status()
        raw = r.content
        page_sha = hashlib.sha256(raw).hexdigest()
        saved = None
        if save_dir is not None:
            tag = f"before_{before}" if before else "latest"
            out = Path(save_dir) / f"telegram_{tag}_{page_sha[:12]}.html"
            out.parent.mkdir(parents=True, exist_ok=True)
            if not out.exists():
                out.write_bytes(raw)
            saved = out.name
        pages.append({"url": page_url, "sha256": page_sha, "bytes": len(raw), "saved": saved})
        page_posts = parse_posts_html(raw.decode("utf-8", "replace"))
        for p in page_posts:
            posts_by_id.setdefault(p["id"], p)
        if not page_posts:
            break
        oldest_id = min(p["id"] for p in page_posts)
        if target_date is None:
            break
        target = date.fromisoformat(target_date)
        ts_list = [parse_ts(p["timestamp_utc"]).date() for p in page_posts if p.get("timestamp_utc")]
        lookback = max(0, int(lookback_days))
        if ts_list and min(ts_list) <= target.fromordinal(target.toordinal() - lookback):
            break
        if before is not None and oldest_id >= before:
            break
        before = oldest_id
    posts = sorted(posts_by_id.values(), key=lambda p: p["id"])
    return posts, pages


# --------------------------------------------------------------------------- #
# map records + day selection rule
# --------------------------------------------------------------------------- #
def build_map_records(posts):
    """Parse every map post into a map record with resolved trading date.

    Returns (records, diagnostics).  A record has:
      map_id, map_url, map_post_time_utc, trading_date_utc, zones,
      source_text, date_method, error (None | str)
    """
    records = []
    diagnostics = []
    last_map_date = None
    with_ts = []
    for p in posts:
        if not p.get("timestamp_utc"):
            if is_map_post(p.get("text") or ""):
                diagnostics.append({"post_id": p.get("id"), "problem": "map_post_without_timestamp",
                                    "snippet": (p.get("text") or "")[:300]})
            continue
        with_ts.append(p)
    with_ts.sort(key=lambda p: (parse_ts(p["timestamp_utc"]), int(p["id"])))
    for p in with_ts:
        text = p.get("text") or ""
        if not is_map_post(text):
            continue
        post_ts = iso_utc(parse_ts(p["timestamp_utc"]))
        trading_date, method = infer_trading_date(text, post_ts, last_map_date)
        zones = parse_zones_from_text(text, p["id"], p.get("url") or f"https://t.me/sabtenam_trade/{p['id']}",
                                      post_ts, trading_date)
        rec = {
            "map_id": str(p["id"]),
            "map_url": p.get("url") or f"https://t.me/sabtenam_trade/{p['id']}",
            "map_post_time_utc": post_ts,
            "trading_date_utc": trading_date,
            "zones": zones,
            "source_text": text,
            "date_method": method,
            "error": None if zones else "zero_zones_parsed",
        }
        if not zones:
            diagnostics.append({"post_id": p["id"], "problem": "map_post_unparseable_zero_zones",
                                "trading_date_utc": trading_date, "snippet": text[:300]})
        else:
            last_map_date = trading_date
        records.append(rec)
    return records, diagnostics


def select_maps_for_date(records, target_date):
    """Apply the validated day->map selection rule to already-dated records.

    Returns a result dict with status in {ok, missing_map, map_parse_failed}.
    """
    candidates = [r for r in records if r.get("trading_date_utc") == target_date]
    if not candidates:
        return {"status": "missing_map", "selected": [], "candidates": [],
                "notes": [f"no map post found for trading date {target_date}"]}
    bad = [r for r in candidates if r.get("error") or not r.get("zones")]
    if bad:
        return {"status": "map_parse_failed", "selected": [], "candidates": candidates,
                "bad": [{"map_id": r["map_id"], "problem": r.get("error") or "no_zones",
                         "snippet": (r.get("source_text") or "")[:1000]} for r in bad],
                "notes": [f"{len(bad)} map post(s) for {target_date} could not be parsed"]}
    ordered = sorted(candidates, key=lambda r: (parse_ts(r["map_post_time_utc"]), int(r["map_id"])))
    seen = {}
    uniq = []
    dropped_dups = []
    for r in ordered:
        h = zone_content_hash(r["zones"])
        if h in seen:
            dropped_dups.append({"map_id": r["map_id"], "duplicate_of": seen[h], "content_hash": h})
            continue
        seen[h] = r["map_id"]
        uniq.append({**r, "content_hash": h})
    replaced = []
    if len(uniq) > 1 and is_complete_revision(uniq[-1].get("source_text") or ""):
        replaced = [{"map_id": u["map_id"], "replaced_by": uniq[-1]["map_id"]} for u in uniq[:-1]]
        selected = [uniq[-1]]
    else:
        selected = list(uniq)
    dropped_no_max = []
    if len(selected) > 1 and any(any(z["strength"] == "max" for z in r["zones"]) for r in selected):
        keep = []
        for r in selected:
            if any(z["strength"] == "max" for z in r["zones"]):
                keep.append(r)
            else:
                dropped_no_max.append(r["map_id"])
        selected = keep
    return {
        "status": "ok",
        "selected": selected,
        "candidates": ordered,
        "dropped_duplicates": dropped_dups,
        "replaced_by_full_revision": replaced,
        "dropped_no_max": dropped_no_max,
        "notes": [],
    }


def build_day_maps(posts, target_date):
    """Build + select the day's maps directly from a post list."""
    records, diagnostics = build_map_records(posts)
    result = select_maps_for_date(records, target_date)
    result["diagnostics"] = diagnostics
    result["all_map_records"] = [
        {"map_id": r["map_id"], "trading_date_utc": r["trading_date_utc"],
         "map_post_time_utc": r["map_post_time_utc"], "zone_count": len(r["zones"]),
         "date_method": r["date_method"], "error": r["error"]}
        for r in records
    ]
    return result


def map_record_to_zone_rows(record):
    return [normalize_zone_row(z) for z in record["zones"]]


def cached_day_maps(maps_dir, target_date):
    """Load already-parsed zone CSVs for a date from a maps cache directory.

    Files matching ``map_zones_day_*.csv`` are derived canonical copies and are
    skipped; every other ``*.csv`` with the zone schema is read.  Rows are
    grouped by map_id and the same validated selection rule is applied.
    Returns (result_dict, sources) where sources = [{path, sha256}].
    """
    maps_dir = Path(maps_dir)
    if not maps_dir.is_dir():
        return {"status": "missing_map", "selected": [], "candidates": [], "notes": [f"maps dir not found: {maps_dir}"]}, []
    groups = {}
    sources = []
    for f in sorted(maps_dir.glob("*.csv")):
        if f.name.startswith("map_zones_day_"):
            continue
        try:
            rows = read_zone_csv(f)
        except Exception:
            continue
        if not rows or "map_id" not in rows[0]:
            continue
        used = False
        for r in rows:
            if r["trading_date_utc"] != target_date:
                continue
            used = True
            mid = r["map_id"]
            g = groups.setdefault(mid, {"map_id": mid, "map_url": r["map_url"],
                                        "map_post_time_utc": r["map_post_time_utc"],
                                        "trading_date_utc": r["trading_date_utc"],
                                        "zones": [], "source_text": r["source_text"],
                                        "date_method": "cached_csv", "error": None,
                                        "_seen": set()})
            # the same map can be present in more than one cached file:
            # keep the first row per zone_index (identical data, never double count)
            if r["zone_index"] in g["_seen"]:
                continue
            g["_seen"].add(r["zone_index"])
            g["zones"].append(r)
        if used:
            sources.append({"path": f.name, "sha256": hashlib.sha256(f.read_bytes()).hexdigest()})
    for g in groups.values():
        g.pop("_seen", None)
    records = []
    for g in groups.values():
        g["zones"].sort(key=lambda z: int(z["zone_index"]))
        g["error"] = None if g["zones"] else "zero_zones_parsed"
        records.append(g)
    if not records:
        return {"status": "missing_map", "selected": [], "candidates": [],
                "notes": [f"no cached map zones for {target_date} in {maps_dir}"]}, sources
    result = select_maps_for_date(records, target_date)
    return result, sources


def zones_csv_day_maps(csv_path, target_date):
    """Load a user-supplied zone CSV (bundle schema), filtered by trading date."""
    try:
        rows = read_zone_csv(csv_path)
    except Exception as exc:  # noqa: BLE001 - unreadable CSV fails loudly, never silently
        src = [{"path": str(csv_path), "sha256": None}]
        try:
            src = [{"path": str(csv_path), "sha256": hashlib.sha256(Path(csv_path).read_bytes()).hexdigest()}]
        except OSError:
            pass
        return {"status": "map_parse_failed", "selected": [], "candidates": [], "source": src,
                "notes": [f"unreadable zone CSV {csv_path}: {exc!r}"],
                "bad": [{"map_id": None, "problem": "unreadable_zones_csv",
                         "snippet": Path(csv_path).read_text(encoding="utf-8", errors="replace")[:800]
                         if Path(csv_path).exists() else str(exc)}]}, src
    groups = {}
    for r in rows:
        if r["trading_date_utc"] != target_date:
            continue
        mid = r["map_id"]
        g = groups.setdefault(mid, {"map_id": mid, "map_url": r["map_url"],
                                    "map_post_time_utc": r["map_post_time_utc"],
                                    "trading_date_utc": r["trading_date_utc"],
                                    "zones": [], "source_text": r["source_text"],
                                    "date_method": "zones_csv", "error": None})
        g["zones"].append(r)
    records = []
    for g in groups.values():
        g["zones"].sort(key=lambda z: int(z["zone_index"]))
        records.append(g)
    src = [{"path": str(csv_path), "sha256": hashlib.sha256(Path(csv_path).read_bytes()).hexdigest()}]
    if not records:
        return {"status": "missing_map", "selected": [], "candidates": [],
                "notes": [f"no rows for {target_date} in {csv_path}"]}, src
    result = select_maps_for_date(records, target_date)
    return result, src


def selected_zone_rows(selected_maps):
    rows = []
    for m in selected_maps:
        rows.extend(map_record_to_zone_rows(m))
    rows.sort(key=lambda r: (parse_ts(r["map_post_time_utc"]), int(r["map_id"]), int(r["zone_index"])))
    return rows
