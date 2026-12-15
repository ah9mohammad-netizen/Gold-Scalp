#!/usr/bin/env python3
"""Round-5 engine: breakout/retest research on Dukascopy 1m XAU/USD OTC proxy.

Ported semantics (verified against published Round-4 outputs before use):
  - trigger: exact port of round-3/round-4 trigger (max/red zones, 1m midpoint break,
    retest within `pen` $ within `wait_min` minutes of break, `confirm` closes `cb` beyond).
  - time filter: entry_hour_exclude applied to the signal bar's UTC hour (identical to round-4).
  - spread filter: applied at the entry bar (identical to round-4).
  - execution: entry next-minute market +/- adverse slip; stop/target from slipped entry;
    gap modes: fixed / gap_open / bar_extreme; stop-first ambiguity; session-end close;
    one position at a time (overlap suppressed); costs base (0.20/0.10) or doubled (0.40/0.20).

New predeclared variants (round-5):
  ATR_STOP_1.5, ATR_STOP_2.0 : stop = k*ATR14(signal bar); target = tp_mult*stop; R normalised by stop.
  DIR_4H_DRIFT               : take only signals aligned with 4h close-to-close drift
                               (close of last completed 4h UTC boundary bar minus close 4h earlier),
                               evaluated on the last completed 4h bar at the signal time.
  (if aligned drift == 0 -> skip as no_drift)
"""
import csv, json, statistics, hashlib, random, math
from pathlib import Path
from datetime import datetime, timezone
from collections import defaultdict, Counter

ROOT = Path("/home/user")
BUNDLE = ROOT / "downloads" / "v2_bundle"
PRICE = BUNDLE / "input" / "price"
ZONES_CSV = BUNDLE / "output" / "map_zone_strength_2026-12-15.csv"
OUT = ROOT / "work" / "r6" / "results"
OUT.mkdir(parents=True, exist_ok=True)

EXT_TRAIN = ["2026-11-11", "2026-11-17", "2026-11-19", "2026-11-20", "2026-11-23",
             "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27", "2026-11-30"]
VAL = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]
EXPLORE = ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-14"]
TRAIN7 = ["2026-11-11", "2026-11-19", "2026-11-20", "2026-11-25", "2026-11-26", "2026-11-27", "2026-11-30"]

MAPS_TRAIN = {
    "2026-11-11": ["5280"], "2026-11-17": ["5368"], "2026-11-19": ["5447"], "2026-11-20": ["5480"],
    "2026-11-23": ["5506"], "2026-11-24": ["5631"], "2026-11-25": ["5680"], "2026-11-26": ["5686"],
    "2026-11-27": ["5727"], "2026-11-30": ["5749"],
}
MAPS_VAL = {"2026-12-01": ["5823"], "2026-12-02": ["5880"], "2026-12-03": ["5906"], "2026-12-04": ["5986", "6020"]}
MAPS_EXPLORE = {"2026-12-07": ["6128"], "2026-12-08": ["6211"], "2026-12-09": ["6247"], "2026-12-10": ["6487"],
                "2026-12-11": ["6599"], "2026-12-14": ["6675"]}
MAPS_PROSP = {"2026-12-15": ["6773"]}

INCUMBENT = {"tf": 1, "break_buf": 0.0, "pen": 1.0, "cb": 0.5, "confirm": 2, "wait_min": 180,
             "strength": "max", "require_retest": True, "invalidate_deep": False,
             "sl": 5.0, "tp": 10.0, "exit_mode": "fixed", "trail_dist": None,
             "spread_max": None, "vol_atr_p90": False,
             "entry_hour_exclude": None,      # round-4
             "sl_mode": "fixed", "atr_k": None, "tp_mult": None,   # round-5 ATR family
             "require_4h_drift_align": False,                       # round-5 DIR_4H_DRIFT
             "skip_first_minutes_after_open": None,                # round-4 WEEKOPEN_30
             "breakeven_at_R": None}                                 # round-6 BREAKEVEN_1R

VARIANTS = {
    # controls / carried
    "INCUMBENT": {},
    "TIME_EXCLUDE_0004": {"entry_hour_exclude": [0, 1, 2, 3]},
    "FILTER_SPREAD_0.60": {"spread_max": 0.60},
    "TIME_EXCLUDE_0004_SPREAD": {"entry_hour_exclude": [0, 1, 2, 3], "spread_max": 0.60},
    # round-4 predeclared, implemented this round
    "ATR_STOP_2.0": {"sl_mode": "atr", "atr_k": 2.0, "tp_mult": 2.0},
    "ATR_STOP_1.5": {"sl_mode": "atr", "atr_k": 1.5, "tp_mult": 2.0},
    "DIR_4H_DRIFT": {"require_4h_drift_align": True},
    "TIME_EXCLUDE_WEEKOPEN_30": {"skip_first_minutes_after_open": 30},
    "TIME_EXCLUDE_0004_ATR2.0": {"entry_hour_exclude": [0, 1, 2, 3], "sl_mode": "atr", "atr_k": 2.0, "tp_mult": 2.0},
    "TIME_EXCLUDE_0004_DRIFT": {"entry_hour_exclude": [0, 1, 2, 3], "require_4h_drift_align": True},
    # round-6 predeclared
    "STRUCT_STOP_2.0": {"sl_mode": "struct", "tp_mult": 2.0},
    "SPREAD_EXCLUDE_0.60": {"spread_max": 0.6},
    "TIME_EXCLUDE_0004_ATR2.0_DRIFT": {"entry_hour_exclude": [0, 1, 2, 3], "sl_mode": "atr", "atr_k": 2.0, "tp_mult": 2.0, "require_4h_drift_align": True},
    "TIME_EXCLUDE_0004_ATR2.0_BREAKEVEN_1R": {"entry_hour_exclude": [0, 1, 2, 3], "sl_mode": "atr", "atr_k": 2.0, "tp_mult": 2.0, "breakeven_at_R": 1.0},
}

COSTS = {"base": {"slip": 0.20, "fee": 0.10}, "doubled": {"slip": 0.40, "fee": 0.20}}
STRENGTH_SETS = {"max": {"max"}, "max_mixed": {"max", "mixed_normal_max"}, "all": None}


def readcsv(p):
    with open(p, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def dt(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


def build_seq(rows_by_ts):
    seq = []
    for t, q in sorted(rows_by_ts.items()):
        if "bid" in q and "ask" in q:
            m = {k: (q["bid"][k] + q["ask"][k]) / 2 for k in ("open", "high", "low", "close")}
            seq.append({"t": t, "q": q, "m": m})
    return seq


def load_days(days):
    data = {}
    for d in days:
        bid_p = PRICE / f"xauusd_1m_bid_{d}.csv"
        ask_p = PRICE / f"xauusd_1m_ask_{d}.csv"
        raw = defaultdict(dict)
        for side, path in (("bid", bid_p), ("ask", ask_p)):
            if not path.exists():
                print("MISSING", path); continue
            for r in readcsv(path):
                raw[dt(r["timestamp_utc"])][side] = {k: float(r[k]) for k in ("open", "high", "low", "close")}
        data[d] = build_seq(raw)
    return data


def load_zones(maps):
    wanted = {m for ms in maps.values() for m in ms}
    zones = []
    for z in readcsv(ZONES_CSV):
        if z["map_id"] in wanted:
            zones.append({**z, "lo": float(z["zone_low"]), "hi": float(z["zone_high"]),
                          "pub": dt(z["map_post_time_utc"])})
    byday = defaultdict(list)
    for z in zones:
        byday[z["trading_date_utc"]].append(z)
    return byday


def bars_for(seq, tf):
    groups = defaultdict(list)
    for i, x in enumerate(seq):
        groups[int(x["t"].timestamp()) // (tf * 60)].append((i, x))
    out = []
    for items in groups.values():
        items.sort()
        if len(items) != tf or any(items[j + 1][0] != items[j][0] + 1 for j in range(tf - 1)):
            continue
        vs = [x["m"] for _, x in items]
        out.append({"first": items[0][0], "last": items[-1][0], "t": items[-1][1]["t"],
                    "o": vs[0]["open"], "h": max(v["high"] for v in vs), "l": min(v["low"] for v in vs),
                    "c": vs[-1]["close"]})
    return sorted(out, key=lambda b: b["last"])


def atr14_series(seq):
    out = [None] * len(seq)
    trs = []
    for i, x in enumerate(seq):
        m = x["m"]
        tr = m["high"] - m["low"]
        if i > 0:
            pc = seq[i - 1]["m"]["close"]
            tr = max(tr, abs(m["high"] - pc), abs(m["low"] - pc))
        trs.append(tr)
        if i >= 13:
            out[i] = sum(trs[i - 13:i + 1]) / 14
    return out


def four_hour_drift(seq):
    """For each index i, drift sign of the last COMPLETED aligned 4h UTC block.
    4h boundaries at 00,04,08,12,16,20 UTC. A block is complete at the last minute whose
    timestamp ends that block (e.g. 03:59). Drift = close(block) - close(block 4h earlier).
    Returns list aligned with seq: +1/-1/0 (None before first full pair)."""
    # build 4h blocks from complete 240-minute union windows aligned to UTC boundary
    groups = defaultdict(list)
    for i, x in enumerate(seq):
        key = int(x["t"].timestamp()) // (4 * 3600)
        groups[key].append((i, x))
    closes = {}
    for key, items in sorted(groups.items()):
        items.sort()
        if len(items) == 240 and (items[-1][0] - items[0][0] == 239):
            closes[key] = items[-1][1]["m"]["close"]
    out = [None] * len(seq)
    for i, x in enumerate(seq):
        key = int(x["t"].timestamp()) // (4 * 3600)
        prev = closes.get(key - 1)
        prev2 = closes.get(key - 2)
        # Protocol: fewer than two complete blocks before the signal -> undefined (None).
        if prev is None or prev2 is None:
            continue
        out[i] = 1 if prev > prev2 else (-1 if prev < prev2 else 0)
    return out


def find_touch(seq, z):
    prev = None
    for i, x in enumerate(seq):
        if x["t"] < z["pub"]:
            prev = x["m"]["close"]; continue
        if x["m"]["low"] <= z["hi"] and x["m"]["high"] >= z["lo"]:
            if prev is not None and prev > z["hi"]: return i, "down"
            if prev is not None and prev < z["lo"]: return i, "up"
            return i, ("down" if x["m"]["close"] <= (z["lo"] + z["hi"]) / 2 else "up")
        prev = x["m"]["close"]
    return None


def trigger(seq, tfbars, z, p):
    """Exact port of round-3/round-4 trigger."""
    touch = find_touch(seq, z)
    if not touch:
        return None, "no_touch"
    ti, approach = touch
    lo, hi = z["lo"], z["hi"]
    broken = False; retouched = False; count = 0
    break_time = None; side = "sell" if approach == "down" else "buy"
    for b in tfbars:
        if b["last"] <= ti:
            continue
        if not broken:
            if approach == "down" and b["c"] < lo - p["break_buf"]:
                broken = True; break_time = b["t"]
            elif approach == "up" and b["c"] > hi + p["break_buf"]:
                broken = True; break_time = b["t"]
            if broken and not p["require_retest"]:
                return {"fire": b["last"], "side": side, "touch": ti, "break_time": break_time}, "signal"
            continue
        if (b["t"] - break_time).total_seconds() > p["wait_min"] * 60:
            break
        if not retouched:
            if approach == "down":
                if p["invalidate_deep"] and b["h"] > lo + p["pen"]:
                    return None, "invalidated_deep"
                retouched = (b["h"] >= lo and b["h"] <= lo + p["pen"])
            else:
                if p["invalidate_deep"] and b["l"] < hi - p["pen"]:
                    return None, "invalidated_deep"
                retouched = (b["l"] <= hi and b["l"] >= hi - p["pen"])
            if not retouched:
                continue
        ok = (b["c"] < lo - p["cb"]) if approach == "down" else (b["c"] > hi + p["cb"])
        count = count + 1 if ok else 0
        if count >= p["confirm"]:
            return {"fire": b["last"], "side": side, "touch": ti, "break_time": break_time}, "signal"
    if not broken:
        return None, "touch_no_break"
    if not retouched:
        return None, "break_no_retest"
    return None, "retest_no_confirm"


def candidates(seqs, byday, p):
    out = {}
    funnel = []
    allowed = STRENGTH_SETS[p["strength"]]
    for day, seq in seqs.items():
        if not seq:
            out[day] = (seq, []); continue
        tb = bars_for(seq, p["tf"])
        c = []
        drift = four_hour_drift(seq) if p.get("require_4h_drift_align") else None
        for z in byday.get(day, []):
            if allowed is not None and z["strength"] not in allowed:
                continue
            sig, stage = trigger(seq, tb, z, p)
            if sig:
                entry_hour = seq[sig["fire"]]["t"].hour
                if p.get("entry_hour_exclude") and entry_hour in p["entry_hour_exclude"]:
                    stage = "filtered_time"; sig = None
                elif p.get("require_4h_drift_align"):
                    d = drift[sig["fire"]]
                    want = 1 if sig["side"] == "buy" else -1
                    if d is None:
                        stage = "filtered_drift_undefined"; sig = None
                    elif d == 0:
                        stage = "filtered_drift_zero"; sig = None
                    elif d != want:
                        stage = "filtered_drift"; sig = None
                if sig is not None and p.get("skip_first_minutes_after_open") is not None:
                    ei_nom = sig["fire"] + 1
                    if ei_nom >= len(seq):
                        stage = "filtered_open"; sig = None
                    else:
                        mins = (seq[ei_nom]["t"] - seq[0]["t"]).total_seconds() / 60.0
                        if mins < p["skip_first_minutes_after_open"]:
                            stage = "filtered_open"; sig = None
            funnel.append({"day": day, "map": z["map_id"], "zone": z["zone_index"], "strength": z["strength"], "stage": stage})
            if sig:
                c.append({**sig, "day": day, "map": z["map_id"], "zone": z["zone_index"],
                          "lo": z["lo"], "hi": z["hi"], "strength": z["strength"]})
        out[day] = (seq, sorted(c, key=lambda x: (x["fire"], x["map"], int(x["zone"]))))
    return out, funnel


def _side_ohlc(q, side):
    return q["bid"] if side == "buy" else q["ask"]


def simulate(canddata, p, slip, fee, gap_mode="fixed", entry_delay=0):
    """Same simulation as round-4, with round-5 ATR stop support.
    ATR stop: stop_dist = atr_k * ATR14 at signal bar; tp_dist = tp_mult * stop_dist."""
    trades, sups = [], []
    for day, (seq, cands) in canddata.items():
        if not seq:
            continue
        atr = atr14_series(seq) if p.get("sl_mode") == "atr" else None
        t_index = {x["t"]: i for i, x in enumerate(seq)}
        exit_i = -1
        for c in cands:
            if c["fire"] <= exit_i:
                sups.append({"day": day, "map": c["map"], "zone": c["zone"], "reason": "overlap_suppressed"}); continue
            ei = c["fire"] + 1 + entry_delay
            if ei >= len(seq):
                sups.append({"day": day, "map": c["map"], "zone": c["zone"], "reason": "no_next_minute"}); continue
            side = c["side"]; q = seq[ei]["q"]; direction = 1 if side == "buy" else -1
            spread = q["ask"]["open"] - q["bid"]["open"]
            if p.get("spread_max") is not None and spread > p["spread_max"]:
                sups.append({"day": day, "map": c["map"], "zone": c["zone"], "reason": "filtered_spread"}); continue
            entry = (q["ask"]["open"] if side == "buy" else q["bid"]["open"]) + slip * direction
            if p.get("sl_mode") == "atr":
                a_sig = atr[c["fire"]]
                if a_sig is None:
                    sups.append({"day": day, "map": c["map"], "zone": c["zone"], "reason": "filtered_no_atr"}); continue
                sl = p["atr_k"] * a_sig
                if p.get("atr_cap") is not None and sl > p["atr_cap"]:
                    sl = p["atr_cap"]
                tp = p["tp_mult"] * sl
            elif p.get("sl_mode") == "struct":
                # round-6 predeclared STRUCT_STOP: stop level = retest-phase extreme on 1m midpoints,
                # from the break bar (inclusive) through the fire bar (inclusive).
                bb = t_index.get(c["break_time"])
                if bb is None:
                    sups.append({"day": day, "map": c["map"], "zone": c["zone"], "reason": "filtered_no_struct"}); continue
                seg = seq[bb:c["fire"] + 1]
                if side == "buy":
                    stop_px = min(x["m"]["low"] for x in seg)
                    sl = entry - stop_px
                else:
                    stop_px = max(x["m"]["high"] for x in seg)
                    sl = stop_px - entry
                if sl <= 0:
                    sups.append({"day": day, "map": c["map"], "zone": c["zone"], "reason": "filtered_no_struct"}); continue
                tp = p["tp_mult"] * sl
                a_sig = None
            else:
                sl, tp = p["sl"], p["tp"]
                a_sig = atr[c["fire"]] if atr is not None else None
            stop = entry - sl * direction
            target = entry + tp * direction
            xp = None; xi = len(seq) - 1; reason = "session_end"; amb = False
            stop_level = stop
            be_done = False
            for j in range(ei, len(seq)):
                oq = _side_ohlc(seq[j]["q"], side)
                o, h, l = oq["open"], oq["high"], oq["low"]
                hit_stop = (l <= stop_level) if side == "buy" else (h >= stop_level)
                hit_target = (h >= target) if side == "buy" else (l <= target)
                if hit_stop:
                    amb = hit_target
                    if gap_mode == "fixed":
                        fill = stop_level
                    elif gap_mode == "gap_open":
                        fill = min(stop_level, o) if side == "buy" else max(stop_level, o)
                    else:  # bar_extreme
                        fill = l if side == "buy" else h
                    xp = fill - slip * direction; xi = j
                    reason = "stop_ambiguous_stop_first" if amb else ("stop_be" if be_done else "stop")
                    break
                if hit_target:
                    xp = target - slip * direction; xi = j; reason = "target"
                    break
                # round-6 BREAKEVEN_1R: once favourable excursion >= 1.0 x stop distance, stop moves to entry
                # (checked after the stop-first check on the same bar; applies from this bar onward)
                if p.get("breakeven_at_R") and not be_done:
                    fav = (h >= entry + p["breakeven_at_R"] * sl) if side == "buy" else (l <= entry - p["breakeven_at_R"] * sl)
                    if fav:
                        stop_level = entry
                        be_done = True
                if p.get("time_stop_minutes") is not None and j >= ei + p["time_stop_minutes"]:
                    xp = oq["close"] - slip * direction; xi = j; reason = "time_stop"
                    break
            if xp is None:
                oq = _side_ohlc(seq[-1]["q"], side)
                xp = oq["close"] - slip * direction
            R = ((xp - entry) * direction - fee) / sl
            trades.append({
                "day": day, "map": c["map"], "zone": c["zone"], "side": side,
                "entry_time": seq[ei]["t"].isoformat(), "exit_time": seq[xi]["t"].isoformat(),
                "entry": round(entry, 3), "exit": round(xp, 3), "stop": round(stop, 3), "target": round(target, 3),
                "stop_dist": round(sl, 3), "tp_dist": round(tp, 3),
                "R": round(R, 4), "exit_reason": reason, "spread": round(spread, 4),
                "entry_hour": seq[ei]["t"].hour, "entry_delay": entry_delay,
            })
            exit_i = xi
    return trades, sups


def stats(trades):
    if not trades:
        return {"n": 0, "total_R": 0.0, "mean_R": 0.0, "median_R": 0.0, "win_pct": 0.0, "maxDD": 0.0,
                "sessions": 0, "pos_sessions": 0, "excl_best": 0.0, "per_session": {}}
    Rs = [t["R"] for t in trades]
    by = defaultdict(list)
    for t in trades:
        by[t["day"]].append(t["R"])
    total = sum(Rs)
    eq = 0; peak = 0; maxdd = 0
    for r in Rs:
        eq += r; peak = max(peak, eq); maxdd = min(maxdd, eq - peak)
    wins = sum(1 for r in Rs if r > 0)
    sess_tot = {d: sum(v) for d, v in sorted(by.items())}
    return {
        "n": len(Rs), "total_R": round(total, 4), "mean_R": round(total / len(Rs), 4),
        "median_R": round(statistics.median(Rs), 4), "win_pct": round(100 * wins / len(Rs), 1),
        "maxDD": round(maxdd, 4), "sessions": len(by),
        "pos_sessions": sum(1 for v in by.values() if sum(v) > 0),
        "per_session": {d: round(v, 4) for d, v in sess_tot.items()},
        "excl_best": round(total - max(sess_tot.values()), 4),
    }


def cluster_ci(trades, B=2000, seed=42):
    if not trades:
        return {"lo": 0.0, "hi": 0.0, "sessions": 0}
    by_day = defaultdict(list)
    for t in trades:
        by_day[t["day"]].append(t["R"])
    days = sorted(by_day)
    rng = random.Random(seed)
    means = []
    for _ in range(B):
        sample = [rng.choice(days) for _ in days]
        rs = [r for d in sample for r in by_day[d]]
        if rs:
            means.append(sum(rs) / len(rs))
    means.sort()
    return {"lo": round(means[int(0.025 * len(means))], 4), "hi": round(means[int(0.975 * len(means)) - 1], 4), "sessions": len(days)}


if __name__ == "__main__":
    # quick self-check
    seqs = load_days(EXT_TRAIN)
    byday = load_zones(MAPS_TRAIN)
    for vname in ("INCUMBENT", "TIME_EXCLUDE_0004", "FILTER_SPREAD_0.60", "TIME_EXCLUDE_0004_SPREAD"):
        p = {**INCUMBENT, **VARIANTS[vname]}
        cand, funnel = candidates(seqs, byday, p)
        tr, su = simulate(cand, p, COSTS["base"]["slip"], COSTS["base"]["fee"], "fixed", 0)
        st = stats(tr)
        print(f"{vname:28s} n={st['n']:2d} total={st['total_R']:8.3f} mean={st['mean_R']:7.3f} med={st['median_R']:7.3f} win={st['win_pct']:5.1f}% dd={st['maxDD']:7.3f} excl_best={st['excl_best']:7.3f}")
    for name in ("ATR_STOP_2.0", "ATR_STOP_1.5", "DIR_4H_DRIFT"):
        p = {**INCUMBENT, **VARIANTS[name]}
        cand, funnel = candidates(seqs, byday, p)
        tr, su = simulate(cand, p, COSTS["base"]["slip"], COSTS["base"]["fee"], "fixed", 0)
        st = stats(tr)
        print(f"{name:28s} n={st['n']:2d} total={st['total_R']:8.3f} mean={st['mean_R']:7.3f} med={st['median_R']:7.3f} win={st['win_pct']:5.1f}% dd={st['maxDD']:7.3f} excl_best={st['excl_best']:7.3f}")
