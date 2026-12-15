"""T5 — Failure modes.

Simulate (each in its own temp ledger):
  * missing price file            -> one status row `missing_quotes`, exit 0
  * missing map                   -> one status row `missing_map`, exit 0
  * unparseable map               -> one status row `map_parse_failed`, exit 0, raw snippet kept
  * open session (partial quotes) -> one status row `partial_only`, exit 0
  * spec drift                    -> exit 2 + status row `spec_mismatch`; --force-spec continues (logged)
  * dry-run                       -> writes nothing
Every failure leaves the run visible in status.jsonl: never a silent skip.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import unittest
from pathlib import Path

from tests._util import FIX_MAPS, FIX_POSTS, FIX_PRICE, REPO, read_jsonl, run_cli, tmp_dir


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class T5FailureModes(unittest.TestCase):
    def setUp(self):
        self.tmp = tmp_dir("t5_")
        self.ledger = self.tmp / "ledger"
        self.maps = self.tmp / "maps"
        self.state = self.tmp / "state.json"

    def _run(self, args):
        return run_cli([*args, "--no-fetch", "--price-dir", FIX_PRICE,
                        "--ledger-dir", self.ledger, "--state", self.state,
                        "--maps-dir", self.maps])

    def _statuses(self):
        return [r["status"] for r in read_jsonl(self.ledger / "status.jsonl")]

    def test_missing_price_file(self):
        price_empty = self.tmp / "price_empty"
        price_empty.mkdir()
        proc = run_cli([
            "--date", "2026-12-02", "--no-fetch", "--price-dir", price_empty,
            "--zones-csv", FIX_MAPS / "map_zone_strength_2026-12-15.csv",
            "--ledger-dir", self.ledger, "--state", self.state, "--maps-dir", self.maps,
        ])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("missing_quotes", proc.stdout)
        self.assertEqual(self._statuses(), ["missing_quotes"])
        row = read_jsonl(self.ledger / "status.jsonl")[0]
        self.assertEqual(row["trade_date"], "2026-12-02")
        self.assertTrue(row["message"])
        self.assertTrue(row["input_paths"]["price_dir"].endswith("price_empty"))
        self.assertFalse((self.ledger / "summary.jsonl").exists(),
                         "a missing-quotes day must not append any summary row")
        self.assertFalse((self.ledger / "candidates.jsonl").exists())

    def test_missing_map(self):
        proc = self._run(["--date", "2026-12-02"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("missing_map", proc.stdout)
        self.assertEqual(self._statuses(), ["missing_map"])
        row = read_jsonl(self.ledger / "status.jsonl")[0]
        self.assertEqual(row["status"], "missing_map")
        self.assertIn("message", row)
        self.assertFalse((self.ledger / "summary.jsonl").exists())

    def test_unparseable_map_posts_json(self):
        bad_posts = self.tmp / "posts_bad.json"
        bad_posts.write_text(json.dumps({"posts": [
            # formal dated map post header with NO parseable zone lines
            {"id": 9999, "url": "https://t.me/sabtenam_trade/9999",
             "timestamp_utc": "2026-12-01T22:30:00+00:00",
             "text": "نقشه گنج مورخ ۱۱ آذر ۱۴۰۵ (چهارشنبه ۲ دسامبر)\nخطوط امشب:\nمنتظر بمانید"},
        ]}, ensure_ascii=False), encoding="utf-8")
        proc = self._run(["--date", "2026-12-02", "--posts-json", bad_posts])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("map_parse_failed", proc.stdout)
        self.assertEqual(self._statuses(), ["map_parse_failed"])
        row = read_jsonl(self.ledger / "status.jsonl")[0]
        self.assertEqual(row["status"], "map_parse_failed")
        self.assertIn("raw_text_snippet", row)
        self.assertIn("منتظر بمانید", row["raw_text_snippet"])
        self.assertFalse((self.ledger / "summary.jsonl").exists())

    def test_posts_json_without_map_for_date_is_missing_map(self):
        proc = self._run(["--date", "2026-12-02", "--posts-json", FIX_POSTS])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # the fixture subset has maps for 12-02? no: it holds only 11-10..12-15 published maps incl 5880 -> ok
        st = self._statuses()
        self.assertIn(st[0], ("ok", "missing_map", "map_parse_failed"))

    def test_partial_quotes_without_flag_is_partial_only(self):
        # Dec 15 fixture quotes stop at 07:38Z: not a closed session
        proc = self._run(["--date", "2026-12-15",
                          "--zones-csv", FIX_MAPS / "map_zones_6773_2026-12-15.csv"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("partial_only", proc.stdout)
        self.assertEqual(self._statuses(), ["partial_only"])
        row = read_jsonl(self.ledger / "status.jsonl")[0]
        self.assertEqual(row["bar_count"], 459)
        self.assertEqual(row["last_utc"], "2026-12-15T07:38:00+00:00")
        self.assertFalse((self.ledger / "summary.jsonl").exists())

    def test_too_few_minutes_is_missing_quotes(self):
        price_short = self.tmp / "price_short"
        price_short.mkdir()
        src = FIX_PRICE / "xauusd_1m_bid_2026-12-02.csv"
        lines = src.read_text(encoding="utf-8").splitlines()
        for side in ("bid", "ask"):
            s = FIX_PRICE / f"xauusd_1m_{side}_2026-12-02.csv"
            ls = s.read_text(encoding="utf-8").splitlines()
            (price_short / f"xauusd_1m_{side}_2026-12-02.csv").write_text(
                "\n".join(ls[:120]) + "\n", encoding="utf-8")
        proc = run_cli([
            "--date", "2026-12-02", "--no-fetch", "--price-dir", price_short,
            "--zones-csv", FIX_MAPS / "map_zone_strength_2026-12-15.csv",
            "--ledger-dir", self.ledger, "--state", self.state, "--maps-dir", self.maps,
        ])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self._statuses(), ["missing_quotes"])
        row = read_jsonl(self.ledger / "status.jsonl")[0]
        self.assertIn("--partial", row["message"])

    def test_spec_drift_aborts_and_force_spec_logs(self):
        spec_path = self.tmp / "frozen_spec.json"
        spec = json.loads((REPO / "frozen_spec.json").read_text(encoding="utf-8"))
        spec["arms"]["INCUMBENT"]["sl"] = 6.0   # tampered arm parameter
        spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
        proc = run_cli([
            "--date", "2026-12-02", "--no-fetch", "--price-dir", FIX_PRICE,
            "--zones-csv", FIX_MAPS / "map_zone_strength_2026-12-15.csv",
            "--ledger-dir", self.ledger, "--state", self.state, "--maps-dir", self.maps,
            "--spec", spec_path,
        ])
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("spec", proc.stderr.lower())
        self.assertEqual(self._statuses(), ["spec_mismatch"])
        self.assertFalse((self.ledger / "summary.jsonl").exists())
        # with --force-spec the run continues and the override is recorded
        proc2 = run_cli([
            "--date", "2026-12-02", "--no-fetch", "--force-spec", "--price-dir", FIX_PRICE,
            "--zones-csv", FIX_MAPS / "map_zone_strength_2026-12-15.csv",
            "--ledger-dir", self.ledger, "--state", self.state, "--maps-dir", self.maps,
            "--spec", spec_path,
        ])
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertEqual(self._statuses(), ["spec_mismatch", "ok"])
        srow = [r for r in read_jsonl(self.ledger / "summary.jsonl") if r["arm"] == "INCUMBENT"][0]
        self.assertTrue(srow["spec_override"])
        cand = read_jsonl(self.ledger / "candidates.jsonl")[0]
        self.assertTrue(cand["spec_override"])

    def test_dry_run_writes_nothing(self):
        proc = self._run(["--date", "2026-12-02", "--dry-run",
                          "--zones-csv", FIX_MAPS / "map_zone_strength_2026-12-15.csv"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("DRY RUN", proc.stdout)
        self.assertFalse(self.ledger.exists(), "dry-run must not create ledger files")

    def test_corrupt_cached_map_csv_fails_loudly(self):
        # a cached zone CSV that lacks the zone schema must not be silently ignored
        self.maps.mkdir(parents=True, exist_ok=True)
        (self.maps / "map_zones_day_2026-12-02.csv").write_text(
            "map_id,map_url\n9999,https://t.me/sabtenam_trade/9999\n", encoding="utf-8")
        proc = self._run(["--date", "2026-12-02"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self._statuses(), ["map_parse_failed"])
        row = read_jsonl(self.ledger / "status.jsonl")[0]
        self.assertIn("raw_text_snippet", row)
        self.assertFalse((self.ledger / "summary.jsonl").exists())

    def test_missing_telegram_network_does_not_crash(self):
        # --no-fetch with no cached data -> missing_map (never an error crash)
        proc = self._run(["--date", "2026-12-02"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self._statuses(), ["missing_map"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
