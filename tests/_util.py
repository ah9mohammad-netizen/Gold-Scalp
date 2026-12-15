"""Shared helpers for the acceptance tests (stdlib only)."""
from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
REPO = TESTS_DIR.parent
FIX = TESTS_DIR / "fixtures"
FIX_PRICE = FIX / "price"
FIX_MAPS = FIX / "maps"
FIX_PUB = FIX / "published"
FIX_POSTS = FIX / "posts" / "posts_subset_min.json"
RUN_DAILY = REPO / "run_daily.py"

if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

ARM_TO_VARIANT = {
    "LEADER": "TIME_EXCLUDE_0004_ATR2.0",
    "INCUMBENT": "INCUMBENT",
    "TIME_EXCLUDE_0004": "TIME_EXCLUDE_0004",
}
VARIANT_TO_ARM = {v: k for k, v in ARM_TO_VARIANT.items()}

TRAIN_DAYS = ["2026-11-11", "2026-11-17", "2026-11-19", "2026-11-20", "2026-11-23",
              "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27", "2026-11-30"]
VAL_DAYS = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]
EXPLORE_DAYS = ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-14"]
BACKFILL_DAYS = VAL_DAYS + EXPLORE_DAYS + ["2026-12-15"]


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def read_jsonl(path):
    path = Path(path)
    if not path.exists():
        return []
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def run_cli(args, cwd=None, timeout=300, env_extra=None):
    """Run run_daily.py in isolated mode (-I) exactly like the Railway/cron command."""
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    if env_extra:
        env.update(env_extra)
    cmd = [sys.executable, "-I", str(RUN_DAILY)] + [str(a) for a in args]
    proc = subprocess.run(cmd, cwd=str(cwd or REPO), capture_output=True, text=True,
                          timeout=timeout, env=env)
    return proc


def tmp_dir(prefix="xau_test_"):
    return Path(tempfile.mkdtemp(prefix=prefix))


def zone_rows_from_csv():
    rows = read_csv(FIX_MAPS / "map_zone_strength_2026-12-15.csv")
    for r in rows:
        r["lo"] = float(r["zone_low"])
        r["hi"] = float(r["zone_high"])
        r["pub"] = None
    return rows


def published_trades(arm, partition):
    path = FIX_PUB / f"trades_{ARM_TO_VARIANT[arm]}_{partition}.csv"
    return read_csv(path)


def trade_tuple(t, day_key="day"):
    return (
        t.get(day_key), str(t.get("map")), int(t.get("zone")), t.get("side"),
        t.get("entry_time"), t.get("exit_time"),
        float(t.get("R")), float(t.get("entry")), float(t.get("exit")),
        float(t.get("stop")), float(t.get("target")), float(t.get("stop_dist")),
        float(t.get("tp_dist")), t.get("exit_reason"), float(t.get("spread")),
        int(t.get("entry_hour")), int(t.get("entry_delay")),
    )
