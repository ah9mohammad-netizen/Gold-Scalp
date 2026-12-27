"""T2 — Single-day reproduction: 2026-12-15 partial (00:00–07:38Z, map 6773).

Published oracle (Round-6 `prospective_dec15_partial_round6.json`):
    LEADER              n=0
    INCUMBENT           n=1  total_R=-1.06  (buy z18, entry 03:14Z, stop 03:54Z)
    TIME_EXCLUDE_0004   n=0

Runs the real CLI (`python -I run_daily.py ... --partial --backfill`) against the
fixture price/map data and checks the ledger rows.
"""
from __future__ import annotations

import json
import unittest

from tests._util import (FIX_MAPS, FIX_PRICE, FIX_PUB, read_csv, read_jsonl, run_cli,
                         tmp_dir)


class T2Dec15Partial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tmp_dir("t2_")
        cls.ledger = cls.tmp / "ledger"
        cls.proc = run_cli([
            "--date", "2026-12-15", "--no-fetch", "--partial", "--backfill",
            "--price-dir", FIX_PRICE,
            "--zones-csv", FIX_MAPS / "map_zones_6773_2026-12-15.csv",
            "--ledger-dir", cls.ledger, "--state", cls.tmp / "state.json",
            "--maps-dir", cls.tmp / "maps",
        ])
        cls.summary = read_jsonl(cls.ledger / "summary.jsonl")
        cls.cands = read_jsonl(cls.ledger / "candidates.jsonl")
        cls.status = read_jsonl(cls.ledger / "status.jsonl")
        cls.pub = json.loads((FIX_PUB / "prospective_dec15_partial_round6.json").read_text(encoding="utf-8"))

    def test_exit_zero_and_stdout(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr)
        self.assertIn("2026-12-15 LEADER n=0 total_R=0.00", self.proc.stdout)
        self.assertIn("2026-12-15 INCUMBENT n=1 total_R=-1.06", self.proc.stdout)
        self.assertIn("2026-12-15 TIME_EXCLUDE_0004 n=0 total_R=0.00", self.proc.stdout)

    def test_summary_matches_published(self):
        pub = {r["variant"]: r for r in self.pub["results"]}
        from tests._util import ARM_TO_VARIANT
        for arm, variant in ARM_TO_VARIANT.items():
            rows = [r for r in self.summary if r["arm"] == arm]
            self.assertEqual(len(rows), 1, arm)
            s = rows[0]
            self.assertEqual(s["n"], pub[variant]["n"], arm)
            self.assertAlmostEqual(s["total_R"], pub[variant]["total_R"], places=4, msg=arm)
            self.assertTrue(s["is_partial"], arm)
            self.assertTrue(s["backfill"], arm)
            self.assertEqual(s["expected_finalization"], "pending", arm)
            self.assertEqual(s["gate_progress"]["prospective_trades_since_2026_12_15"], 0,
                             "backfill rows must never count in the gate")

    def test_trade_row_matches_published_trade(self):
        pub_trade = read_csv(FIX_PUB / "trades_INCUMBENT_prospective_dec15_partial.csv")
        self.assertEqual(len(pub_trade), 1)
        p = pub_trade[0]
        rows = [r for r in self.cands if r["arm"] == "INCUMBENT" and r["stage"] == "signal"]
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual(r["map_id"], "6773")
        self.assertEqual(r["zone_index"], 18)
        self.assertEqual(r["side"], "buy")
        self.assertEqual(r["entry_utc"], p["entry_time"])
        self.assertEqual(r["exit_utc"], p["exit_time"])
        self.assertAlmostEqual(r["entry"], float(p["entry"]), places=3)
        self.assertAlmostEqual(r["exit"], float(p["exit"]), places=3)
        self.assertAlmostEqual(r["stop"], float(p["stop"]), places=3)
        self.assertAlmostEqual(r["target"], float(p["target"]), places=3)
        self.assertAlmostEqual(r["stop_dist"], 5.0, places=3)
        self.assertAlmostEqual(r["R"], -1.06, places=4)
        self.assertAlmostEqual(r["usd_per_oz"], round(-1.06 * 5.0, 4), places=4)
        self.assertEqual(r["exit_reason"], "stop")
        self.assertEqual(r["fire_utc"], "2026-12-15T03:13:00+00:00")
        self.assertEqual(r["atr14_signal"], 2.249)
        self.assertAlmostEqual(r["spread_entry"], 0.405, places=4)

    def test_leader_and_time_exclude_suppress_the_hour_3_signal(self):
        for arm in ("LEADER", "TIME_EXCLUDE_0004"):
            rows = [r for r in self.cands if r["arm"] == arm and r["zone_index"] == 18]
            self.assertEqual(len(rows), 1, arm)
            self.assertEqual(rows[0]["stage"], "filtered_time", arm)
            self.assertIn("hour=03", rows[0]["reason_detail"])
            self.assertIsNone(rows[0]["R"])
            self.assertIsNone(rows[0]["entry"])

    def test_funnel_matches_published(self):
        for arm, variant in (("INCUMBENT", "INCUMBENT"), ("LEADER", "TIME_EXCLUDE_0004_ATR2.0")):
            pub = {int(r["zone"]): r["stage"] for r in
                   read_csv(FIX_PUB / f"funnel_{variant}_prospective_dec15_partial.csv")}
            rows = {r["zone_index"]: r["stage"] for r in self.cands if r["arm"] == arm}
            self.assertEqual(rows, pub, arm)

    def test_every_candidate_zone_has_a_row_per_arm(self):
        # 6 max zones in map 6773 -> 6 rows per arm
        for arm in ("LEADER", "INCUMBENT", "TIME_EXCLUDE_0004"):
            rows = [r for r in self.cands if r["arm"] == arm]
            self.assertEqual(len(rows), 6, arm)
            self.assertEqual(sorted(r["zone_index"] for r in rows), [5, 7, 14, 18, 21, 43])

    def test_inputs_hashes_present(self):
        r = self.cands[0]
        inp = r["inputs"]
        self.assertEqual(inp["bid_rows"], 459)
        self.assertEqual(inp["ask_rows"], 459)
        self.assertEqual(inp["first_utc"], "2026-12-15T00:00:00+00:00")
        self.assertEqual(inp["last_utc"], "2026-12-15T07:38:00+00:00")
        for k in ("bid_sha256", "ask_sha256", "zones_sha256"):
            self.assertEqual(len(inp[k]), 64)
        self.assertEqual(r["engine_sha256"], "7a0e096d2228fdd77937b3bbd8ad631bad3f913385a8d370cd20dab6b5a78dea")

    def test_status_ok_row(self):
        ok = [s for s in self.status if s["status"] == "ok"]
        self.assertEqual(len(ok), 1)
        self.assertEqual(ok[0]["trade_date"], "2026-12-15")
        self.assertTrue(ok[0]["is_partial"])
        self.assertEqual(ok[0]["arm_summary"]["INCUMBENT"]["n"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
