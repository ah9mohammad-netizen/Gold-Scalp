import csv
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from admin_grid_research import MAP_PATHS, STRATEGY_NAMES, run_cycle


class AdminGridResearchTests(unittest.TestCase):
    def test_arm_matrix_is_separate_and_covers_map_grade_hypotheses(self):
        self.assertEqual(set(MAP_PATHS), {"RED_ONLY", "BLUE_ONLY", "MIXED_MARKS", "MARKED_GRID", "FULL_GRID"})
        self.assertEqual(len(MAP_PATHS) * len(STRATEGY_NAMES), 15)

    def test_monitor_cycle_uses_active_map_and_writes_only_separate_research_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "admin_grid"
            maps = out / "maps"
            prices = out / "price"
            maps.mkdir(parents=True)
            prices.mkdir(parents=True)
            post = {
                "id": 8001,
                "timestamp_utc": "2026-12-18T00:10:00+00:00",
                "url": "https://t.me/sabtenam_trade/8001",
                "text": "نقشه گنج مورخ ۲۷ آذر ۱۴۰۵ (۱۸ دسامبر)\n3700 - 3701 🔴\n3710 - 3711 🔵\n3720 - 3721 🔵 🔴",
            }
            (maps / "channel_posts.jsonl").write_text(json.dumps(post, ensure_ascii=False) + "\n", encoding="utf-8")

            for side in ("bid", "ask"):
                path = prices / f"xauusd_1m_{side}_2026-12-18.csv"
                with path.open("w", newline="", encoding="utf-8") as stream:
                    writer = csv.DictWriter(stream, fieldnames=["timestamp_utc", "open", "high", "low", "close", "volume"])
                    writer.writeheader()
                    for minute in range(320):
                        stamp = dt.datetime(2026, 12, 18, 0, 0, tzinfo=dt.timezone.utc) + dt.timedelta(minutes=minute)
                        base = 3600.0 + minute * 0.01 + (0.05 if side == "ask" else 0.0)
                        writer.writerow({"timestamp_utc": stamp.isoformat(), "open": base, "high": base + .1,
                                         "low": base - .1, "close": base + .02, "volume": .03})

            result = run_cycle(root, dt.datetime(2026, 12, 18, 3, 0, tzinfo=dt.timezone.utc),
                               fetch_posts=False, fetch_prices=False)
            self.assertEqual(result["map_status"], "ok")
            self.assertEqual(result["map_ids"], ["8001"])
            self.assertEqual(len(result["review_progress_by_arm"]), 15)
            self.assertEqual(result["review_progress_by_arm"]["FULL_GRID__LEADER"]["eligible_sessions"], 1)
            self.assertTrue((out / "current.json").is_file())
            self.assertTrue((out / "status.jsonl").is_file())
            self.assertEqual(result["grid_research"]["methods"], ["ADMIN_REFERENCE", "REGULARIZED_ADMIN"])
            self.assertEqual(len(result["grid_research"]["benchmark_rows"]), 2)
            self.assertTrue((out / "grid_benchmarks.jsonl").is_file())
            self.assertEqual(result["grid_research"]["grid_trade_count"], 0)
            self.assertFalse((root / "ledger").exists(), "research runner must not touch frozen ledger")


if __name__ == "__main__":
    unittest.main()
