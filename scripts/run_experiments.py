#!/usr/bin/env python3
"""Run the seeded experiment grid.

  run_experiments.py --dev [N]     development grid on seeds 0..N-1 into results/dev/ (no freeze needed)
  run_experiments.py [N] [M]       held-out grid (N main seeds, M sweep seeds); requires results/freeze.json
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from shcsim.runner import DEV_SEEDS, MAIN_SEEDS, SWEEP_SEEDS, run_all, run_dev  # noqa: E402

if __name__ == "__main__":
    args = sys.argv[1:]
    t = time.time()
    if args and args[0] == "--dev":
        run_dev(ROOT / "results" / "dev", int(args[1]) if len(args) > 1 else DEV_SEEDS)
    else:
        n = int(args[0]) if args else MAIN_SEEDS
        m = int(args[1]) if len(args) > 1 else SWEEP_SEEDS
        run_all(ROOT / "results", n, m)
    print(f"done in {time.time() - t:.0f}s")
