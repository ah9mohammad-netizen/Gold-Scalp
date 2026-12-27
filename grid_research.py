"""Paper-only geometry baseline from the published admin grid.

REGULARIZED_ADMIN is deliberately an admin-anchored post-publication control:
it keeps the admin zones' outer center range and median width, then equalizes
center spacing. It is not an independent grid predictor and cannot by itself
answer how to generate a grid without seeing the admin's current map. The
frozen engine and frozen ledger are not altered.
"""
from __future__ import annotations

import hashlib
import statistics
from typing import Any

METHODS = ("ADMIN_REFERENCE", "REGULARIZED_ADMIN")


def _clean(zones: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned = []
    for z in zones:
        lo, hi = float(z.get("lo", z.get("zone_low"))), float(z.get("hi", z.get("zone_high")))
        if hi <= lo:
            continue
        cleaned.append({**z, "lo": lo, "hi": hi, "pub": z["pub"]})
    return sorted(cleaned, key=lambda z: ((z["lo"] + z["hi"]) / 2, str(z.get("map_id", "")), int(z.get("zone_index", 0))))


def _grid_id(method: str, date: str, zones: list[dict[str, Any]]) -> str:
    lineage = ",".join(sorted({str(z.get("map_id", "")) for z in zones}))
    digest = hashlib.sha256(lineage.encode()).hexdigest()[:10]
    return f"SYNTH-{method}-{date}-{digest}"


def build_grids(admin_zones: list[dict[str, Any]], trade_date: str) -> dict[str, list[dict[str, Any]]]:
    """Return reference and regularized zones using only the published map geometry."""
    reference = _clean(admin_zones)
    result = {"ADMIN_REFERENCE": reference, "REGULARIZED_ADMIN": []}
    if len(reference) < 2:
        return result
    centers = [(z["lo"] + z["hi"]) / 2 for z in reference]
    gaps = [b - a for a, b in zip(centers, centers[1:]) if b > a]
    if not gaps:
        return result
    width = statistics.median(z["hi"] - z["lo"] for z in reference)
    span = centers[-1] - centers[0]
    intervals = max(1, round(span / statistics.median(gaps)))
    step = span / intervals
    pub = max(z["pub"] for z in reference)
    map_id = _grid_id("REGULARIZED_ADMIN", trade_date, reference)
    result["REGULARIZED_ADMIN"] = [
        {"map_id": map_id, "zone_index": i + 1, "lo": round(c - width / 2, 6),
         "hi": round(c + width / 2, 6), "pub": pub, "strength": "all",
         "synthetic": True, "grid_method": "REGULARIZED_ADMIN"}
        for i, c in enumerate(centers[0] + j * step for j in range(intervals + 1))
    ]
    return result


def benchmark_grids(grids: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Describe synthetic geometry relative to admin reference, not trading P&L."""
    ref = _clean(grids.get("ADMIN_REFERENCE", []))
    ref_centers = [(z["lo"] + z["hi"]) / 2 for z in ref]
    ref_gaps = [b - a for a, b in zip(ref_centers, ref_centers[1:]) if b > a]
    ref_median_gap = statistics.median(ref_gaps) if ref_gaps else None
    rows = []
    for method in METHODS:
        zones = _clean(grids.get(method, []))
        centers = [(z["lo"] + z["hi"]) / 2 for z in zones]
        widths = [z["hi"] - z["lo"] for z in zones]
        gaps = [b - a for a, b in zip(centers, centers[1:]) if b > 0]
        nearest = [min(abs(c - r) for r in ref_centers) for c in centers] if ref_centers else []
        overlaps = [any(z["lo"] <= r["hi"] and z["hi"] >= r["lo"] for r in ref) for z in zones]
        rows.append({
            "grid_method": method,
            "zone_count": len(zones),
            "center_min": min(centers) if centers else None,
            "center_max": max(centers) if centers else None,
            "median_zone_width": round(statistics.median(widths), 6) if widths else None,
            "median_center_gap": round(statistics.median(gaps), 6) if gaps else None,
            "reference_median_center_gap": round(ref_median_gap, 6) if ref_median_gap is not None else None,
            "mean_nearest_admin_center_distance": round(statistics.mean(nearest), 6) if nearest else None,
            "zone_overlap_fraction": round(sum(overlaps) / len(overlaps), 4) if overlaps else None,
            "geometry_only": True,
            "construction": ("published admin zones, unchanged" if method == "ADMIN_REFERENCE" else
                             "admin min/max centers + admin median width + equal center spacing near admin median gap"),
        })
    return rows
