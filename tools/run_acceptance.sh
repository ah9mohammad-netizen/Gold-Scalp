#!/bin/sh
# Run the full acceptance suite T1-T6 exactly as recorded in docs/ACCEPTANCE_TESTS.md.
# Usage: sh tools/run_acceptance.sh   (from the repo root, Python 3.10+ stdlib only)
set -eu
cd "$(dirname "$0")/.."
echo "== T1-T6: acceptance tests =="
python3 -W ignore -m unittest discover -s tests -p 'test_t*.py' -v
echo
echo "== T6: manifest check =="
python3 tools/make_manifest.py --check
