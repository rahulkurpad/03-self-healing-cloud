"""Run the testbed grid in parallel worker processes and write rows, traces, environment and freeze records."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import platform
import sys
from datetime import datetime, timezone
from multiprocessing import get_context
from pathlib import Path

from shcsim.runner import code_sha256 as sim_code_sha256

from .episode import CONTROLLERS, DEV_SEEDS, HELD_OUT_REPS, HELD_OUT_SEED_BASE, SCENARIOS, run_episode, testbed_params

FROZEN = ["__init__.py", "adapter.py", "cluster.py", "episode.py", "rtsim.py", "runner.py", "service.py"]
PKG = Path(__file__).resolve().parent


def code_sha256() -> str:
    h = hashlib.sha256()
    for name in FROZEN:
        h.update(name.encode())
        h.update((PKG / name).read_bytes())
    return h.hexdigest()


def write_freeze(out: Path, note: str) -> dict:
    fz = dict(testbed_code_sha256=code_sha256(), simulator_code_sha256=sim_code_sha256(), frozen_files=FROZEN,
              dev_seeds=list(range(*DEV_SEEDS)), held_out_seeds=[HELD_OUT_SEED_BASE, HELD_OUT_SEED_BASE + HELD_OUT_REPS - 1],
              scenarios=SCENARIOS, controllers=CONTROLLERS, note=note)
    out.mkdir(parents=True, exist_ok=True)
    (out / "freeze.json").write_text(json.dumps(fz, indent=1) + "\n")
    return fz


def check_freeze(out: Path) -> dict:
    fz = json.loads((out / "freeze.json").read_text())
    if fz["testbed_code_sha256"] != code_sha256() or fz["simulator_code_sha256"] != sim_code_sha256():
        raise SystemExit("testbed or simulator code differs from results/testbed/freeze.json; refusing to run")
    return fz


def _job(args):
    sc, ct, seed = args
    try:
        return run_episode(sc, ct, seed)
    except Exception as e:  # a failed episode is recorded, never dropped silently
        return dict(scenario=sc, controller=ct, seed=seed, error=repr(e)), None


def _clean(x):
    if isinstance(x, float):
        return None if math.isnan(x) else round(x, 3)
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    return x


def run_grid(out: Path, seeds, workers: int) -> list:
    jobs = [(sc, ct, s) for s in seeds for sc in SCENARIOS for ct in CONTROLLERS]
    tdir = out / "traces"
    tdir.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    rows, errors = [], []
    with get_context("spawn").Pool(workers, maxtasksperchild=1) as pool:
        for i, (row, trace) in enumerate(pool.imap(_job, jobs), 1):
            if "error" in row:
                errors.append(row)
            else:
                rows.append(row)
                name = f"{row['scenario']}__{row['controller']}__{row['seed']}.json"
                (tdir / name).write_text(json.dumps(_clean(trace), separators=(",", ":")) + "\n")
            print(f"[{i}/{len(jobs)}] {row['scenario']} {row['controller']} {row['seed']} "
                  f"{'ERROR ' + row['error'] if 'error' in row else 'ttr=%s clean=%s' % (row['ttr'], row['clean'])}",
                  flush=True)
    order = {(sc, ct): i for i, (sc, ct) in enumerate((a, b) for a in SCENARIOS for b in CONTROLLERS)}
    rows.sort(key=lambda r: (order[(r["scenario"], r["controller"])], r["seed"]))
    keys = list(rows[0].keys())
    with open(out / "runs.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=keys, lineterminator="\n")
        wr.writeheader()
        for r in rows:
            wr.writerow({k: ("" if isinstance(v, float) and math.isnan(v) else v) for k, v in r.items()})
    env = dict(python=platform.python_version(), implementation=platform.python_implementation(),
               system=platform.system(), machine=platform.machine(), cpu_count=os.cpu_count(), workers=workers,
               started_utc=started, finished_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
               episodes=len(jobs), errors=errors, seeds=[min(seeds), max(seeds)],
               testbed_code_sha256=code_sha256(), simulator_code_sha256=sim_code_sha256(),
               params=testbed_params().to_dict(),
               runs_csv_sha256=hashlib.sha256((out / "runs.csv").read_bytes()).hexdigest(), argv=sys.argv[1:])
    (out / "environment.json").write_text(json.dumps(env, indent=1) + "\n")
    return rows
