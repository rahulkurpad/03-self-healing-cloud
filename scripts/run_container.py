#!/usr/bin/env python3
"""Run the container testbed (14 service containers per deployment, real faults, independent envelope).

  run_container.py --split dev|tuning [--workers N] [--scenarios a,b] [--controllers a,b]
                                              development or tuning seeds into results/container/<split>/
  run_container.py --freeze "note"            record code hashes, splits, parameters and primary contrasts
  run_container.py [--workers N]              final seeds; refuses to run if the code differs from the freeze
                                              or if results/container/runs.csv already exists (run once)
  run_container.py --rerun DIR [--seeds N]    rerun the frozen final grid (or its first N final seeds) into DIR,
                                              for reproduction; never touches the released results
  run_container.py --cleanup                  remove every container and network the testbed created
  run_container.py --deployment               write deploy/container/deployment.json
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from shccontainer import episode as E  # noqa: E402
from shccontainer.runner import SPLITS, check_freeze, run_grid, write_freeze  # noqa: E402

OUT = ROOT / "results" / "container"

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "tuning"])
    ap.add_argument("--freeze")
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--scenarios")
    ap.add_argument("--controllers")
    ap.add_argument("--modes")
    ap.add_argument("--seeds", type=int, help="use only the first N seeds of the split")
    ap.add_argument("--rerun")
    ap.add_argument("--cleanup", action="store_true")
    ap.add_argument("--deployment", action="store_true")
    a = ap.parse_args()
    t = time.time()
    if a.cleanup:
        from shccontainer.cluster import cleanup_all
        print(cleanup_all())
        sys.exit(0)
    if a.deployment:
        from shccontainer.cluster import deployment_description
        p = ROOT / "deploy" / "container" / "deployment.json"
        p.write_text(json.dumps(deployment_description(), indent=1) + "\n")
        print("wrote", p.relative_to(ROOT))
        sys.exit(0)
    if a.freeze:
        print("froze", write_freeze(OUT, a.freeze)["container_code_sha256"])
        sys.exit(0)
    cells = E.grid_cells()
    if a.scenarios:
        cells = [c for c in cells if c[0] in a.scenarios.split(",")]
    if a.controllers:
        cells = [c for c in cells if c[1] in a.controllers.split(",")]
    if a.modes:
        cells = [c for c in cells if c[2] in a.modes.split(",")]
    if a.rerun:
        if a.scenarios or a.controllers or a.modes:
            raise SystemExit("a rerun uses the full frozen grid")
        check_freeze(OUT)
        out = Path(a.rerun).resolve()
        if out == OUT.resolve():
            raise SystemExit("a rerun must not write into results/container/")
        run_grid(out, SPLITS["final"][: a.seeds] if a.seeds else SPLITS["final"], a.workers)
    elif a.split:
        seeds = SPLITS[a.split][: a.seeds] if a.seeds else SPLITS[a.split]
        run_grid(OUT / a.split, seeds, a.workers, cells)
    else:
        if a.scenarios or a.controllers or a.modes or a.seeds:
            raise SystemExit("the final run uses the full frozen grid")
        check_freeze(OUT)
        if (OUT / "runs.csv").exists():
            raise SystemExit("results/container/runs.csv exists: the final seeds are run once")
        run_grid(OUT, SPLITS["final"], a.workers)
    print(f"done in {time.time() - t:.0f}s")
