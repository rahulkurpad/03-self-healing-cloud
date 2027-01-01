#!/usr/bin/env python3
"""Check submission/READINESS_CHECKLIST.md: 20 numbered rows, allowed statuses, evidence on every row.

Exit 0 only if the paper is submission-ready (every row PASS or NOT-APPLICABLE); exit 1 lists what blocks it;
exit 2 if the file is malformed. `--structure` checks the format only (used by the tests).
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATUSES = {"PASS", "FAIL", "BLOCKED-HUMAN", "BLOCKED-EXTERNAL", "NOT-APPLICABLE"}
READY = {"PASS", "NOT-APPLICABLE"}
# Rows that can never pass without live evidence: the release, venue compliance and the human review.
NEEDS_LIVE = {17: "GitHub release", 19: "target venue", 20: "human author review"}


def parse(path: Path) -> list:
    rows = []
    for ln in path.read_text().splitlines():
        m = re.match(r"^\|\s*(\d+)\s*\|([^|]*)\|\s*\*?\*?([A-Z-]+)\*?\*?\s*\|(.*)\|\s*$", ln)
        if m:
            rows.append((int(m.group(1)), m.group(2).strip(), m.group(3).strip(), m.group(4).strip()))
    return rows


def main(argv) -> int:
    path = ROOT / "submission" / "READINESS_CHECKLIST.md"
    rows = parse(path)
    errs = []
    if [r[0] for r in rows] != list(range(1, 21)):
        errs.append(f"expected rows 1-20 in order, found {[r[0] for r in rows]}")
    for n, item, st, ev in rows:
        if st not in STATUSES:
            errs.append(f"row {n}: status {st!r} not allowed")
        if len(ev) < 40:
            errs.append(f"row {n}: evidence too short")
        if n in NEEDS_LIVE and st == "PASS" and not re.search(r"live|https?://", ev, flags=re.I):
            errs.append(f"row {n}: {NEEDS_LIVE[n]} marked PASS without live evidence")
    if errs:
        print("\n".join(errs))
        return 2
    if "--structure" in argv:
        print("readiness checklist: well formed")
        return 0
    open_rows = [(n, item, st) for n, item, st, _ in rows if st not in READY]
    for n, item, st in open_rows:
        print(f"{st:17s} {n:2d}. {item}")
    print("verdict:", "SUBMISSION-READY" if not open_rows else f"NOT READY ({len(open_rows)} open rows)")
    return 0 if not open_rows else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
