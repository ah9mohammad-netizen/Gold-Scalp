"""T3 — Backfill reproduction (12 sessions).

Backfill 2026-12-01..04 (validation), 2026-12-07..11,14 (explore) and the
2026-12-15 partial through the real CLI (`--no-fetch --backfill`, plus
`--partial` for Dec 15).  Each ledger arm's day totals must equal the published
Round-6 outputs:

  * validation  -> `variants_validation_r6.csv`
  * explore     -> `variants_explore_dec07_14_r6.csv`
  * Dec 15      -> `prospective_dec15_partial_round6.json`

Every row must be tagged `backfill:true`, and the gate counter
(`prospective_*_since_2026_12_15`) must stay 0 because backfill is NOT
prospective evidence.
"""
from __future__ import annotations

import json
import unittest
from collections import defaultdict

from tests._util import (ARM_TO_VARIANT, BACKFILL_DAYS, EXPLORE_DAYS, FIX_MAPS, FIX_PRICE,
                         FIX_PUB, VAL_DAYS, read_csv, read_jsonl, run_cli, tmp_dir)


class T3Backfill(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tmp_dir("t3_")
        cls.ledger = cls.tmp / "ledger"
        cls.procs = {}
        for d in BACKFILL_DAYS:
            args = [
                "--date", d, "--no-fetch", "--backfill",
                "--price-dir", FIX_PRICE,
                "--ledger-dir", cls.ledger, "--state", cls.tmp / "state.json",
                "--maps-dir", cls.tmp / "maps",
            ]
            if d == "2026-12-15":
                args += ["--partial", "--zones-csv", FIX_MAPS / "map_zones_6773_2026-12-15.csv"]
            else:
                args += ["--zones-csv", FIX_MAPS / "map_zone_strength_2026-12-15.csv"]
            cls.procs[d] = run_cli(args)
        cls.summary = read_jsonl(cls.ledger / "summary.jsonl")
        cls.cands = read_jsonl(cls.ledger / "candidates.jsonl")
        cls.status = read_jsonl(cls.ledger / "status.jsonl")

    def test_all_runs_exit_zero(self):
        for d, p in self.procs.items():
            self.assertEqual(p.returncode, 0, f"{d}: {p.stderr[-2000:]}")
            self.assertIn(f"{d} INCUMBENT", p.stdout, d)

    def test_all_rows_tagged_backfill(self):
        self.assertTrue(self.summary)
        self.assertTrue(all(r["backfill"] is True for r in self.summary),
                        "every backfill summary row must carry backfill:true")
        self.assertTrue(all(r["backfill"] is True for r in self.cands),
                        "every backfill candidate row must carry backfill:true")

    def test_gate_counter_ignores_backfill(self):
        for r in self.summary:
            gp = r["gate_progress"]
            self.assertEqual(gp["prospective_trades_since_2026_12_15"], 0, r["arm"])
            self.assertEqual(gp["prospective_sessions_since_2026_12_15"], 0, r["arm"])
            self.assertEqual(r["cum_n"], 0, r["arm"])
            self.assertEqual(r["cum_sessions"], 0, r["arm"])
            self.assertFalse(gp["gate_counts_met"], r["arm"])

    def _partition_totals(self, days):
        tot = defaultdict(lambda: {"n": 0, "total_R": 0.0})
        for r in self.summary:
            if r["trade_date"] in days:
                tot[r["arm"]]["n"] += r["n"]
                tot[r["arm"]]["total_R"] = round(tot[r["arm"]]["total_R"] + r["total_R"], 4)
        return tot

    def test_validation_matches_published(self):
        pub = {r["variant"]: r for r in read_csv(FIX_PUB / "variants_validation_r6.csv")}
        tot = self._partition_totals(VAL_DAYS)
        for arm, variant in ARM_TO_VARIANT.items():
            with self.subTest(arm=arm):
                self.assertEqual(tot[arm]["n"], int(pub[variant]["n"]), arm)
                self.assertAlmostEqual(tot[arm]["total_R"], float(pub[variant]["total_R"]), places=4, msg=arm)

    def test_explore_matches_published(self):
        pub = {r["variant"]: r for r in read_csv(FIX_PUB / "variants_explore_dec07_14_r6.csv")}
        tot = self._partition_totals(EXPLORE_DAYS)
        for arm, variant in ARM_TO_VARIANT.items():
            with self.subTest(arm=arm):
                self.assertEqual(tot[arm]["n"], int(pub[variant]["n"]), arm)
                self.assertAlmostEqual(tot[arm]["total_R"], float(pub[variant]["total_R"]), places=4, msg=arm)

    def test_dec15_partial_matches_published(self):
        pub = {r["variant"]: r for r in
               json.loads((FIX_PUB / "prospective_dec15_partial_round6.json").read_text(encoding="utf-8"))["results"]}
        tot = self._partition_totals(["2026-12-15"])
        for arm, variant in ARM_TO_VARIANT.items():
            with self.subTest(arm=arm):
                self.assertEqual(tot[arm]["n"], pub[variant]["n"], arm)
                self.assertAlmostEqual(tot[arm]["total_R"], pub[variant]["total_R"], places=4, msg=arm)

    def test_per_day_matches_published_per_session(self):
        for part_file, days in (("variants_validation_r6.csv", VAL_DAYS),
                                ("variants_explore_dec07_14_r6.csv", EXPLORE_DAYS)):
            rows = {r["variant"]: r for r in read_csv(FIX_PUB / part_file)}
            for arm, variant in ARM_TO_VARIANT.items():
                pub_ps = json.loads(rows[variant]["per_session"])
                got = {r["trade_date"]: r["total_R"] for r in self.summary if r["arm"] == arm}
                for d in days:
                    exp = float(pub_ps.get(d, 0.0))
                    self.assertAlmostEqual(got.get(d, 0.0), exp, places=4,
                                           msg=f"{part_file} {arm} {d}")

    def test_dec15_partial_supersedes_semantics(self):
        rows = [r for r in self.summary if r["trade_date"] == "2026-12-15"]
        self.assertEqual(len(rows), 3)
        for r in rows:
            self.assertTrue(r["is_partial"])
            self.assertEqual(r["expected_finalization"], "pending")
            self.assertIsNone(r["supersedes"])
            self.assertEqual(r["version"], 1)

    def test_published_trades_appear_as_signal_rows(self):
        # every published trade in the published 3 arms across validation+explore+dec15 partial
        # must appear in candidates.jsonl as stage=signal with the same (day, map, zone, R)
        expected = set()
        for part in ("validation", "explore_dec07_14", "prospective_dec15_partial"):
            for arm, variant in ARM_TO_VARIANT.items():
                for t in read_csv(FIX_PUB / f"trades_{variant}_{part}.csv"):
                    expected.add((t["day"], t["map"], int(t["zone"]), t["side"], round(float(t["R"]), 4), arm))
        got = set()
        for r in self.cands:
            if r["stage"] == "signal":
                got.add((r["trade_date"], str(r["map_id"]), int(r["zone_index"]), r["side"],
                         round(float(r["R"]), 4), r["arm"]))
        missing = expected - got
        extra = got - expected
        self.assertFalse(missing, f"published trades missing from ledger: {sorted(missing)}")
        self.assertFalse(extra, f"ledger has trades not in published results: {sorted(extra)}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
