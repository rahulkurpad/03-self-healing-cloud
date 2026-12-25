#!/usr/bin/env python3
"""Run the local multi-process testbed (real processes, real faults, loopback only).

  run_testbed.py --dev [--workers N]       development seeds 0-2 into results/testbed/dev/ (not shipped)
  run_testbed.py --freeze "note"           record the testbed and simulator code hashes before the held-out run
  run_testbed.py [--workers N]             held-out seeds 30000-30009; refuses to run if the code differs from the freeze
"""
import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from shctestbed.episode import DEV_SEEDS, HELD_OUT_REPS, HELD_OUT_SEED_BASE  # noqa: E402
from shctestbed.runner import check_freeze, run_grid, write_freeze  # noqa: E402

OUT = ROOT / "results" / "testbed"

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev", action="store_true")
    ap.add_argument("--freeze")
    ap.add_argument("--workers", type=int, default=5)
    a = ap.parse_args()
    t = time.time()
    if a.freeze:
        print("froze", write_freeze(OUT, a.freeze)["testbed_code_sha256"])
        sys.exit(0)
    if a.dev:
        run_grid(OUT / "dev", list(range(*DEV_SEEDS)), a.workers)
    else:
        check_freeze(OUT)
        run_grid(OUT, list(range(HELD_OUT_SEED_BASE, HELD_OUT_SEED_BASE + HELD_OUT_REPS)), a.workers)
    print(f"done in {time.time() - t:.0f}s")
