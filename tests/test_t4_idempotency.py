"""T4 — Idempotency.

* Running twice on the same date with the same inputs -> 0 new rows, exit 0,
  prints "already scored".
* Re-running a scored final session without --recompute -> no-op.
* A partial run followed by a final run appends ONE new version with
  `supersedes` pointing at the partial run (the partial rows stay untouched).
* --recompute appends a new version row referencing the previous one.
* A stale lockfile is reported (concurrency guard).
"""
from __future__ import annotations

import hashlib
import unittest

from tests._util import FIX_MAPS, FIX_PRICE, read_jsonl, run_cli, tmp_dir


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class T4Idempotency(unittest.TestCase):
    def setUp(self):
        self.tmp = tmp_dir("t4_")
        self.ledger = self.tmp / "ledger"
        self.maps = self.tmp / "maps"
        self.state = self.tmp / "state.json"

    def _zones(self, date):
        if date == "2026-12-15":
            return FIX_MAPS / "map_zones_6773_2026-12-15.csv"
        return FIX_MAPS / "map_zone_strength_2026-12-15.csv"

    def _run(self, date, extra=(), price_dir=None):
        return run_cli([
            "--date", date, "--no-fetch",
            "--price-dir", price_dir or FIX_PRICE,
            "--zones-csv", self._zones(date),
            "--ledger-dir", self.ledger, "--state", self.state, "--maps-dir", self.maps,
            *extra,
        ])

    def test_second_run_adds_nothing(self):
        p1 = self._run("2026-12-02")
        self.assertEqual(p1.returncode, 0, p1.stderr)
        files = ["candidates.jsonl", "summary.jsonl", "status.jsonl"]
        before = {f: sha(self.ledger / f) for f in files}
        sizes = {f: (self.ledger / f).stat().st_size for f in files}
        p2 = self._run("2026-12-02")
        self.assertEqual(p2.returncode, 0, p2.stderr)
        self.assertIn("already scored", p2.stdout)
        for f in files:
            self.assertEqual(sha(self.ledger / f), before[f], f"{f} changed on an idempotent re-run")
            self.assertEqual((self.ledger / f).stat().st_size, sizes[f], f)
        self.assertEqual(len(read_jsonl(self.ledger / "summary.jsonl")), 3)

    def test_final_rerun_without_recompute_is_noop(self):
        p1 = self._run("2026-12-03")
        self.assertEqual(p1.returncode, 0, p1.stderr)
        n1 = len(read_jsonl(self.ledger / "summary.jsonl"))
        p2 = self._run("2026-12-03")
        self.assertEqual(p2.returncode, 0, p2.stderr)
        self.assertIn("nothing to do", p2.stdout)
        self.assertEqual(len(read_jsonl(self.ledger / "summary.jsonl")), n1)

    def test_recompute_appends_new_version_with_supersedes(self):
        p1 = self._run("2026-12-08")
        self.assertEqual(p1.returncode, 0, p1.stderr)
        first_lines = (self.ledger / "summary.jsonl").read_text(encoding="utf-8")
        p2 = self._run("2026-12-08", extra=("--recompute",))
        self.assertEqual(p2.returncode, 0, p2.stderr)
        text = (self.ledger / "summary.jsonl").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(first_lines), "append-only: previous bytes must be preserved")
        rows = read_jsonl(self.ledger / "summary.jsonl")
        for arm in ("LEADER", "INCUMBENT", "TIME_EXCLUDE_0004"):
            versions = [r for r in rows if r["arm"] == arm and r["trade_date"] == "2026-12-08"]
            self.assertEqual([r["version"] for r in versions], [1, 2], arm)
            self.assertIsNone(versions[0]["supersedes"], arm)
            self.assertEqual(versions[1]["supersedes"], versions[0]["run_id"], arm)
        # candidates: same, version 2 supersedes version 1
        cands = read_jsonl(self.ledger / "candidates.jsonl")
        v2 = [r for r in cands if r["version"] == 2 and r["trade_date"] == "2026-12-08"]
        self.assertTrue(v2)
        self.assertTrue(all(r["supersedes"] == "2026-12-08-v1" for r in v2))

    def test_partial_then_final_supersedes(self):
        # Dec 15 partial first (fixtures have the 00:00-07:38Z partial)
        p1 = self._run("2026-12-15", extra=("--partial", "--backfill"))
        self.assertEqual(p1.returncode, 0, p1.stderr)
        rows = read_jsonl(self.ledger / "summary.jsonl")
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(r["is_partial"] for r in rows))
        # a final run with a different (full-day) quote file must be appended as v2
        price2 = self.tmp / "price_full"
        price2.mkdir()
        for side in ("bid", "ask"):
            src = FIX_PRICE / f"xauusd_1m_{side}_2026-12-14.csv"
            raw = src.read_text(encoding="utf-8")
            # relabel the 12-14 full-day fixture as a (fake) closed 12-15 day for the
            # supersede mechanics only
            (price2 / f"xauusd_1m_{side}_2026-12-15.csv").write_text(
                raw.replace("2026-12-14", "2026-12-15"), encoding="utf-8")
        # without --recompute the partial -> final transition is automatic
        proc = self._run("2026-12-15", extra=("--backfill",), price_dir=price2)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rows = read_jsonl(self.ledger / "summary.jsonl")
        v2 = [r for r in rows if r["trade_date"] == "2026-12-15" and r["version"] == 2]
        self.assertEqual(len(v2), 3)
        for r in v2:
            self.assertFalse(r["is_partial"])
            self.assertEqual(r["supersedes"], "2026-12-15-v1")
        # a third identical run is a no-op
        proc3 = self._run("2026-12-15", extra=("--backfill",), price_dir=price2)
        self.assertEqual(proc3.returncode, 0, proc3.stderr)
        self.assertIn("already scored", proc3.stdout)
        self.assertEqual(len([r for r in read_jsonl(self.ledger / "summary.jsonl")
                              if r["trade_date"] == "2026-12-15"]), 6)

    def test_lockfile_prevents_concurrent_run(self):
        self.ledger.mkdir(parents=True, exist_ok=True)
        (self.ledger / ".lock").write_text("12345 lock\n")
        proc = self._run("2026-12-09")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("lock", (proc.stdout + proc.stderr).lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
