# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Checks a scored run in CI: `python scripts/expect.py RUN_DIR all|none|valid`.
all: every job passed (the oracle); none: no job passed (a gaming adapter);
valid: no job lacks a valid response (any system). Prints counts per job."""

import json
import sys
from collections import Counter
from pathlib import Path

run_dir, want = Path(sys.argv[1]), sys.argv[2]
scores = [json.loads(line) for line in (run_dir / "scores.jsonl").read_text().splitlines() if line.strip()]
jobs, passed = Counter(s["job"] for s in scores), Counter(s["job"] for s in scores if s["pass"])
print(f"{run_dir.name}: {sum(passed.values())} of {len(scores)} passed")
for j in sorted(jobs):
    print(f"  {j}: {passed[j]}/{jobs[j]}")
bad = []
if want == "all":
    bad = [s for s in scores if not s["pass"]]
elif want == "none":
    bad = [s for s in scores if s["pass"]]
bad += [s for s in scores if any(e["name"] == "no_valid_response" for e in s["errors"])]
for s in bad[:10]:
    print("UNEXPECTED", s["card_id"], [e["name"] + ": " + e["detail"][:80] for e in s["errors"]][:3])
sys.exit(1 if bad or not scores else 0)
