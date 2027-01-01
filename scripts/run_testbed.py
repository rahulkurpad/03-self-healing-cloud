#!/usr/bin/env python3
"""Run the local multi-process testbed (real processes, real faults, loopback only).

  run_testbed.py --dev [--workers N]       development seeds 0-2 into results/testbed/dev/ (not shipped)
  run_testbed.py --freeze "note"           record the testbed and simulator code hashes before the held-out run
  run_testbed.py [--workers N]             held-out seeds 30000-30009; refuses to run if the code differs from the freeze
  run_testbed.py --rerun DIR [--seeds N]   rerun the frozen held-out grid (first N seeds) into DIR for reproduction;
                                           never touches the released results/testbed/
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
    ap.add_argument("--rerun")
    ap.add_argument("--seeds", type=int)
    a = ap.parse_args()
    t = time.time()
    if a.freeze:
        print("froze", write_freeze(OUT, a.freeze)["testbed_code_sha256"])
        sys.exit(0)
    seeds = list(range(HELD_OUT_SEED_BASE, HELD_OUT_SEED_BASE + HELD_OUT_REPS))
    if a.rerun:
        check_freeze(OUT)
        out = Path(a.rerun).resolve()
        if out == OUT.resolve():
            raise SystemExit("a rerun must not write into results/testbed/")
        run_grid(out, seeds[: a.seeds] if a.seeds else seeds, a.workers)
    elif a.dev:
        run_grid(OUT / "dev", list(range(*DEV_SEEDS)), a.workers)
    else:
        check_freeze(OUT)
        run_grid(OUT, seeds, a.workers)
    print(f"done in {time.time() - t:.0f}s")
