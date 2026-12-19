import csv
import json
import tempfile
import unittest
from pathlib import Path

from bot import LedgerReader, dispatch


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "ledger").mkdir()
        (self.root / "maps").mkdir()
        (self.root / "price").mkdir()
        self.reader = LedgerReader(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def write_jsonl(self, name, rows):
        with (self.root / "ledger" / name).open("w", encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row) + "\n")

    def test_history_only_returns_effective_run_and_marks_provenance(self):
        self.write_jsonl("summary.jsonl", [
            {"trade_date": "2026-12-15", "arm": "LEADER", "run_id": "v1"},
            {"trade_date": "2026-12-15", "arm": "LEADER", "run_id": "v2"},
        ])
        self.write_jsonl("candidates.jsonl", [
            {"trade_date": "2026-12-15", "arm": "LEADER", "run_id": "v1", "stage": "signal", "R": 9},
            {"trade_date": "2026-12-15", "arm": "LEADER", "run_id": "v2", "stage": "signal", "R": -1.25,
             "usd_per_oz": -6.2, "entry": 3696.123, "exit": 3690.123, "side": "buy", "backfill": False},
        ])
        result = self.reader.history_text()
        self.assertIn("PROSPECTIVE", result)
        self.assertIn("-1.25R", result)
        self.assertNotIn("9.00R", result)
        self.assertIn("not admin-confirmed", result)

    def test_dispatch_validates_commands_and_reads_bars(self):
        path = self.root / "price" / "xauusd_1m_bid_2026-12-14.csv"
        with path.open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["timestamp_utc", "open", "high", "low", "close", "volume"])
            writer.writerow(["2026-12-14T00:00:00Z", 100, 102, 99, 101, .1])
        text = dispatch(self.reader, "bars", ["2026-12-14", "bid", "1"])
        self.assertIn("Cached bid", text)
        self.assertIn("Historical cached quote data", text)
        self.assertIn("Usage", dispatch(self.reader, "zones", ["../../secret"]))

    def test_zones_reads_known_date_file_only(self):
        p = self.root / "maps" / "map_zones_day_2026-12-15.csv"
        with p.open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=["zone_index", "zone_low", "zone_high", "strength"])
            writer.writeheader()
            writer.writerow({"zone_index": 1, "zone_low": 3800, "zone_high": 3801, "strength": "max"})
        self.assertIn("3800–3801", self.reader.zones_text("2026-12-15"))

    def test_summary_splits_backfill_from_prospective(self):
        self.write_jsonl("candidates.jsonl", [
            {"trade_date": "2026-12-10", "arm": "LEADER", "stage": "signal", "R": 1.5,
             "usd_per_oz": 3, "backfill": True},
            {"trade_date": "2026-12-16", "arm": "LEADER", "stage": "signal", "R": -0.5,
             "usd_per_oz": -1, "backfill": False},
        ])
        result = self.reader.summary_text("LEADER")
        self.assertIn("BACKFILL: 1 trades", result)
        self.assertIn("PROSPECTIVE: 1 trades", result)


if __name__ == "__main__":
    unittest.main()
