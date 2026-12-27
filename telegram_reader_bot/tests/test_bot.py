import csv
import io
import json
import tempfile
import unittest
import zipfile
from unittest.mock import patch

import bot as bot_module
from pathlib import Path

from bot import LedgerReader, dispatch, parse_data_request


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

    def test_data_export_archives_every_file_under_ledger_and_maps(self):
        for rel, content in (
            ("ledger/candidates.jsonl", b'{"stage":"signal"}\n'),
            ("ledger/snapshots/day.json", b'{"day":"test"}'),
            ("maps/map_a.csv", b"zone_index,zone_low\n1,100"),
            ("maps/html/post.html", b"<p>map</p>"),
            ("price/xauusd_1m_bid_2026-12-15.csv", b"timestamp_utc,open\n"),
            ("state.json", b'{"last_run":"today"}'),
        ):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        archives, file_count, total_bytes = self.reader.build_data_archives("all", self.root / "exports")
        self.assertEqual(file_count, 6)
        self.assertGreater(total_bytes, 0)
        self.assertEqual(len(archives), 1)
        with zipfile.ZipFile(archives[0]) as archive:
            names = set(archive.namelist())
        self.assertEqual(names, {
            "EXPORT_README.txt", "ledger/candidates.jsonl", "ledger/snapshots/day.json",
            "maps/map_a.csv", "maps/html/post.html", "price/xauusd_1m_bid_2026-12-15.csv", "state.json",
        })

    def test_research_data_is_exported_as_its_own_scope(self):
        path = self.root / "admin_grid" / "trades.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"arm":"FULL_GRID__LEADER"}\\n', encoding="utf-8")
        self.assertEqual(parse_data_request(["research"]), ("export", "research", 1))
        (self.root / "admin_grid" / "current.json").write_text(json.dumps({
            "poll_utc": "2026-12-19T00:00:00+00:00", "trade_date": "2026-12-19", "bars": 320,
            "map_ids": ["8001"], "active_map_date": "2026-12-18", "carried_forward": True,
            "review_progress_by_arm": {"FULL_GRID__LEADER": {
                "closed_trades": 0, "eligible_sessions": 1, "total_R": 0, "mean_R": None,
                "win_pct": None, "review_threshold_met": False,
            }},
        }), encoding="utf-8")
        archives, count, _ = self.reader.build_data_archives("research", self.root / "research-export")
        self.assertEqual(count, 2)
        with zipfile.ZipFile(archives[0]) as archive:
            self.assertIn("admin_grid/trades.jsonl", archive.namelist())
            self.assertIn("admin_grid/current.json", archive.namelist())
        self.assertIn("FULL_GRID__LEADER", dispatch(self.reader, "research", []))

    def test_oversized_files_are_split_across_ordered_archive_parts(self):
        source = self.root / "maps" / "large.bin"
        original = bytes(range(256))
        source.write_bytes(original)
        saved_limit = bot_module.ARCHIVE_RAW_LIMIT
        bot_module.ARCHIVE_RAW_LIMIT = 64
        try:
            archives, file_count, total_bytes = self.reader.build_data_archives("maps", self.root / "exports")
        finally:
            bot_module.ARCHIVE_RAW_LIMIT = saved_limit
        self.assertEqual((file_count, total_bytes), (1, len(original)))
        pieces = []
        for archive_path in archives:
            with zipfile.ZipFile(archive_path) as archive:
                data_name = next(name for name in archive.namelist() if name.startswith("maps/large.bin.part-"))
                pieces.append((data_name, archive.read(data_name)))
        pieces.sort(key=lambda item: item[0])
        self.assertEqual(b"".join(data for _, data in pieces), original)

    def test_send_document_uses_multipart_upload(self):
        document = self.root / "sample.zip"
        document.write_bytes(b"PK\x03\x04demo")
        api = bot_module.TelegramAPI("not-a-real-token")
        response = io.BytesIO(b'{"ok":true}')
        with patch("bot.urllib.request.urlopen", return_value=response) as urlopen:
            api.send_document(1234, document, "test archive")
        request = urlopen.call_args.args[0]
        self.assertIn(b'name="chat_id"\r\n\r\n1234', request.data)
        self.assertIn(b'name="document"; filename="sample.zip"', request.data)
        self.assertIn(b"PK\x03\x04demo", request.data)

    def test_data_request_defaults_to_full_export_and_lists_by_page(self):
        self.assertEqual(parse_data_request([]), ("export", "all", 1))
        self.assertEqual(parse_data_request(["maps"]), ("export", "maps", 1))
        self.assertEqual(parse_data_request(["list", "ledger", "2"]), ("list", "ledger", 2))
        with self.assertRaises(ValueError):
            parse_data_request(["../secret"])

    def test_data_inventory_paginates_all_filenames(self):
        for index in range(30):
            (self.root / "maps" / f"map_{index:02d}.csv").write_text("zone\\n")
        page1 = self.reader.data_text("maps", 1)
        page2 = self.reader.data_text("maps", 2)
        self.assertIn("30 files", page1)
        self.assertIn("map_00.csv", page1)
        self.assertIn("map_24.csv", page1)
        self.assertNotIn("map_25.csv", page1)
        self.assertIn("map_25.csv", page2)
        self.assertIn("map_29.csv", page2)

    def test_data_handler_sends_archive_documents(self):
        from bot import handle_data_command

        (self.root / "ledger" / "summary.jsonl").write_text("{}\\n")

        class FakeAPI:
            def __init__(self):
                self.messages = []
                self.documents = []

            def call(self, method, payload, timeout=45):
                self.messages.append((method, payload))
                return {"ok": True}

            def send_document(self, chat_id, path, caption):
                with zipfile.ZipFile(path) as archive:
                    self.documents.append((chat_id, caption, archive.namelist()))

        api = FakeAPI()
        with patch("bot.time.sleep"):
            result = handle_data_command(self.reader, api, 123, ["ledger"])
        self.assertIn("1 ZIP part", result)
        self.assertEqual(len(api.documents), 1)
        self.assertIn("ledger/summary.jsonl", api.documents[0][2])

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
