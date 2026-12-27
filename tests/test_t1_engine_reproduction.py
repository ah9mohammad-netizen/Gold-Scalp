"""T1 — Engine reproduction (hard gate).

With the frozen engine (engine.py, byte-identical copy of r6_engine.py) and the 3
frozen arm dicts from frozen_spec.json, reproduce the published Round-6
extended-train numbers TRADE-FOR-TRADE:

    LEADER (TIME_EXCLUDE_0004_ATR2.0)  n=10  total +13.3348R  mean +1.3335
    INCUMBENT                          n=13  total  +4.2200R
    TIME_EXCLUDE_0004                  n=10  total  +7.4000R

Comparison tuples: (day, map, zone, side, entry_time, exit_time, R) plus the
remaining published trade fields (entry, exit, stop, target, stop_dist, tp_dist,
exit_reason, spread, entry_hour, entry_delay).

This test also proves that the frozen engine + frozen spec reproduce the
published VALIDATION and EXPLORE partitions (needed by T3).
"""
from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path

from tests._util import (ARM_TO_VARIANT, BACKFILL_DAYS, EXPLORE_DAYS, FIX_MAPS, FIX_PRICE,
                         FIX_PUB, REPO, TRAIN_DAYS, VAL_DAYS, published_trades, read_csv,
                         trade_tuple)

import engine as E


def load_spec():
    return json.loads((REPO / "frozen_spec.json").read_text(encoding="utf-8"))


def day_maps_from_fixture(price_dir):
    """Published day->map assignment derived from the research zone table (fixtures)."""
    rows = read_csv(FIX_MAPS / "map_zone_strength_2026-12-15.csv")
    maps_train = {d: [] for d in TRAIN_DAYS}
    maps_val = {d: [] for d in VAL_DAYS}
    maps_exp = {d: [] for d in EXPLORE_DAYS}
    by_day = {}
    for r in rows:
        by_day.setdefault(r["trading_date_utc"], set()).add(r["map_id"])
    # Published MAPS in r6_engine (validated map-selection rule reproduces these)
    published = {
        "2026-11-11": ["5280"], "2026-11-17": ["5368"], "2026-11-19": ["5447"], "2026-11-20": ["5480"],
        "2026-11-23": ["5506"], "2026-11-24": ["5631"], "2026-11-25": ["5680"], "2026-11-26": ["5686"],
        "2026-11-27": ["5727"], "2026-11-30": ["5749"],
        "2026-12-01": ["5823"], "2026-12-02": ["5880"], "2026-12-03": ["5906"], "2026-12-04": ["5986", "6020"],
        "2026-12-07": ["6128"], "2026-12-08": ["6211"], "2026-12-09": ["6247"], "2026-12-10": ["6487"],
        "2026-12-11": ["6599"], "2026-12-14": ["6675"],
    }
    wanted = {m for ms in published.values() for m in ms}
    byday = {}
    for r in rows:
        if r["map_id"] in wanted:
            z = {**r, "lo": float(r["zone_low"]), "hi": float(r["zone_high"]),
                 "pub": E.dt(r["map_post_time_utc"])}
            byday.setdefault(r["trading_date_utc"], []).append(z)
    return byday, published


class T1EngineReproduction(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.spec = load_spec()
        cls.old_price = E.PRICE
        E.PRICE = Path(FIX_PRICE)

    @classmethod
    def tearDownClass(cls):
        E.PRICE = cls.old_price

    def _run(self, arm_key, days, byday, maps):
        p = self.spec["arms"][arm_key]
        seqs = E.load_days(days)
        canddata, funnel = E.candidates(seqs, byday, p)
        trades, sups = E.simulate(canddata, p, self.spec["costs"]["slip"], self.spec["costs"]["fee"],
                                  "fixed", 0)
        return trades, sups, funnel

    def test_engine_file_sha_pinned(self):
        sha = hashlib.sha256((REPO / "engine.py").read_bytes()).hexdigest()
        self.assertEqual(sha, self.spec["engine"]["sha256"],
                         "engine.py must stay byte-identical to the pinned research file")
        self.assertEqual(sha[:8], "7a0e096d")

    def test_arm_dicts_are_frozen_verbatim(self):
        for arm, variant in ARM_TO_VARIANT.items():
            self.assertEqual(self.spec["arms"][arm], {**E.INCUMBENT, **E.VARIANTS[variant]})

    def test_exttrain_trade_for_trade(self):
        byday, published = day_maps_from_fixture(FIX_PRICE)
        for arm in ("LEADER", "INCUMBENT", "TIME_EXCLUDE_0004"):
            with self.subTest(arm=arm):
                trades, sups, funnel = self._run(arm, TRAIN_DAYS, byday, published)
                got = [trade_tuple(t) for t in trades]
                pub = [trade_tuple(r) for r in published_trades(arm, "exttrain")]
                self.assertEqual(len(got), len(pub), f"{arm}: trade count {len(got)} != published {len(pub)}")
                self.assertEqual(got, pub, f"{arm}: trades differ from published Round-6 ext-train")
                total_R = round(sum(t["R"] for t in trades), 4)
                self.assertAlmostEqual(total_R, round(sum(float(r["R"]) for r in published_trades(arm, "exttrain")), 4), places=4)

    def test_integration_numbers(self):
        """Published aggregates (the T1 headline numbers)."""
        byday, published = day_maps_from_fixture(FIX_PRICE)
        expected = {"LEADER": (10, 13.3348, 1.3335), "INCUMBENT": (13, 4.22, None),
                    "TIME_EXCLUDE_0004": (10, 7.4, None)}
        for arm, (n, total, mean) in expected.items():
            trades, _, _ = self._run(arm, TRAIN_DAYS, byday, published)
            st = E.stats(trades)
            self.assertEqual(st["n"], n, arm)
            self.assertAlmostEqual(st["total_R"], total, places=4, msg=arm)
            if mean is not None:
                self.assertAlmostEqual(st["mean_R"], mean, places=4, msg=arm)
                self.assertAlmostEqual(st["win_pct"], 80.0, places=1, msg=arm)

    def test_validation_and_explore_trade_for_trade(self):
        byday, published = day_maps_from_fixture(FIX_PRICE)
        for part, days in (("validation", VAL_DAYS), ("explore_dec07_14", EXPLORE_DAYS)):
            for arm in ("LEADER", "INCUMBENT", "TIME_EXCLUDE_0004"):
                with self.subTest(partition=part, arm=arm):
                    trades, _, _ = self._run(arm, days, byday, published)
                    got = [trade_tuple(t) for t in trades]
                    pub = [trade_tuple(r) for r in published_trades(arm, part)]
                    self.assertEqual(got, pub, f"{part}/{arm}: trades differ from published")

    def test_partition_totals_match_published_variants_csv(self):
        byday, published = day_maps_from_fixture(FIX_PRICE)
        for part_file, days in (("variants_validation_r6.csv", VAL_DAYS),
                                ("variants_explore_dec07_14_r6.csv", EXPLORE_DAYS)):
            rows = {r["variant"]: r for r in read_csv(FIX_PUB / part_file)}
            for arm, variant in ARM_TO_VARIANT.items():
                trades, _, _ = self._run(arm, days, byday, published)
                st = E.stats(trades)
                pub = rows[variant]
                with self.subTest(file=part_file, arm=arm):
                    self.assertEqual(st["n"], int(pub["n"]))
                    self.assertAlmostEqual(st["total_R"], float(pub["total_R"]), places=4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
