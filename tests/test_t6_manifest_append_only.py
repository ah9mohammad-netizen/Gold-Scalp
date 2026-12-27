"""T6 — Manifest + append-only ledger.

* `SHA256SUMS` lists every tracked file of the repo (source, spec, docs, fixtures,
  ledger) with a matching sha256 — verify with `sha256sum -c`.
* The ledger files are append-only: a re-run appends bytes and never rewrites
  earlier lines; any legacy snapshots are preserved.
"""
from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path

from tests._util import FIX_MAPS, FIX_PRICE, REPO, read_jsonl, run_cli, tmp_dir


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class T6ManifestAndAppendOnly(unittest.TestCase):
    def test_sha256sums_manifest_complete_and_valid(self):
        sums = REPO / "SHA256SUMS"
        self.assertTrue(sums.exists(), "SHA256SUMS must exist at the repo root")
        entries = {}
        for line in sums.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            digest, rel = line.split(None, 1)
            rel = rel.strip().lstrip("*")
            entries[rel] = digest
        self.assertGreater(len(entries), 20)
        for rel in ("engine.py", "run_daily.py", "fetch_quotes.py", "parse_map.py",
                    "frozen_spec.json", "README.md", "Dockerfile", "railway.json"):
            self.assertIn(rel, entries, f"{rel} missing from SHA256SUMS")
        mismatches = []
        for rel, digest in entries.items():
            p = REPO / rel
            if not p.exists():
                mismatches.append(f"{rel}: listed but missing")
                continue
            if sha(p) != digest:
                mismatches.append(f"{rel}: sha mismatch")
        self.assertFalse(mismatches, "\n".join(mismatches))
        # every source file must be listed (SHA256SUMS cannot contain its own hash)
        listed = set(entries)
        for p in REPO.glob("*.py"):
            self.assertIn(p.name, listed, f"{p.name} not in SHA256SUMS")
        self.assertIn("tests/test_t1_engine_reproduction.py", listed)
        self.assertNotIn("SHA256SUMS", listed, "SHA256SUMS cannot list its own hash")
        # the manifest tool re-check must pass
        import subprocess
        import sys
        chk = subprocess.run([sys.executable, str(REPO / "tools" / "make_manifest.py"), "--check"],
                             capture_output=True, text=True)
        self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)

    def test_ledger_files_are_append_only(self):
        tmp = tmp_dir("t6_")
        ledger = tmp / "ledger"
        args = ["--no-fetch", "--price-dir", FIX_PRICE,
                "--zones-csv", FIX_MAPS / "map_zone_strength_2026-12-15.csv",
                "--ledger-dir", ledger, "--state", tmp / "state.json", "--maps-dir", tmp / "maps",
                "--backfill"]
        p1 = run_cli(["--date", "2026-12-02", *args])
        self.assertEqual(p1.returncode, 0, p1.stderr)
        snap = {f: (ledger / f).read_bytes() for f in ("candidates.jsonl", "summary.jsonl", "status.jsonl")}
        # simulate a second, different version of the same day (--recompute)
        p2 = run_cli(["--date", "2026-12-02", "--recompute", *args])
        self.assertEqual(p2.returncode, 0, p2.stderr)
        for f, before in snap.items():
            after = (ledger / f).read_bytes()
            self.assertTrue(after.startswith(before), f"{f} was rewritten, not appended")
            self.assertGreater(len(after), len(before), f"{f} did not grow on --recompute")

    def test_committed_ledger_files_are_valid_jsonl(self):
        ledger = REPO / "ledger"
        for f in ("candidates.jsonl", "summary.jsonl", "status.jsonl"):
            p = ledger / f
            self.assertTrue(p.exists(), f"{f} must exist (may be empty)")
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if not line.strip():
                    continue
                obj = json.loads(line)
                self.assertEqual(obj.get("schema"), "xau_paper_ledger/v1", f"{f}:{i}")
        rows = read_jsonl(ledger / "candidates.jsonl")
        for r in rows:
            self.assertEqual(r["schema"], "xau_paper_ledger/v1")
            self.assertIn(r["arm"], ("LEADER", "INCUMBENT", "TIME_EXCLUDE_0004"))
            for k in ("trade_date", "stage", "inputs", "engine_sha256", "spec_sha256",
                      "protocol_ref", "code_version", "backfill", "is_partial"):
                self.assertIn(k, r)

    def test_snapshots_and_state_present(self):
        self.assertTrue((REPO / "ledger" / "README.md").exists())
        self.assertTrue(any((REPO / "ledger" / "snapshots").glob("*.json")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
