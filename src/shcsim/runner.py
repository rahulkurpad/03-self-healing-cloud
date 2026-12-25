"""Seeded experiment grid with multiprocessing; deterministic output ordering and a code freeze."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import platform
import sys
from multiprocessing import Pool
from pathlib import Path

from . import __version__
from .config import Params
from .controllers import CONTROLLERS
from .experiment import run_one
from .scenarios import SCENARIOS

DEV_BASE, DEV_SEEDS = 0, 100  # development seeds: used while building and debugging, never reported as results
MAIN_BASE, MAIN_SEEDS = 10000, 500  # held-out seeds: first run only after the code freeze
SWEEP_BASE, SWEEP_SEEDS = 20000, 200

# the freeze covers the simulator, controllers, scenarios and the experiment definition; analysis code is excluded
FROZEN_FILES = ["config.py", "controllers.py", "experiment.py", "humans.py", "runner.py", "scenarios.py", "sim.py",
                "topology.py", "world.py"]

CORE_FAULTY = ["dep_unavailable", "correlated"]
SWEEPS = {
    "human_scale": dict(param="human_scale", values=[0.25, 0.5, 1.0, 2.0, 4.0],
                        scenarios=["dep_unavailable", "policy_misconfig", "correlated", "hung_process"],
                        controllers=["manual", "manual_audit", "rules_lite", "declarative", "rg_full"]),
    "approval_scale": dict(param="approval_scale", values=[0.25, 1.0, 4.0],
                           scenarios=["policy_misconfig", "correlated", "envelope_stale_tight"],
                           controllers=["declarative", "rg_full", "decl_isolated"]),
    "p_approve_harmful": dict(param="p_approve_harmful", values=[0.0, 0.05, 0.15, 0.30, 0.50, 1.0],
                              scenarios=["stale_desired", "envelope_stale_loose"],
                              controllers=["declarative", "rg_full", "decl_no_verify", "decl_no_envelope",
                                           "decl_no_rollback"]),
    "obs_noise": dict(param="p_obs_fp", values=[0.0, 0.01, 0.03, 0.06, 0.10, 0.15], scenarios=CORE_FAULTY,
                      controllers=["rules", "rules_lite", "rg_full", "declarative", "decl_no_dep"]),
    "restart_s": dict(param="restart_s", values=[5.0, 10.0, 20.0, 40.0, 80.0], scenarios=CORE_FAULTY,
                      controllers=["rules_lite", "rg_guard", "declarative", "decl_no_backoff", "decl_no_settle",
                                   "decl_no_cap"]),
    "scale_s": dict(param="scale_s", values=[10.0, 30.0, 90.0, 180.0], scenarios=["resource_exhaustion"],
                    controllers=["rules_lite", "declarative", "decl_no_settle", "decl_no_backoff"]),
    "p_action_fail": dict(param="p_action_fail", values=[0.0, 0.05, 0.2, 0.4, 0.6], scenarios=CORE_FAULTY,
                          controllers=["rules_lite", "rg_env", "rg_guard", "declarative", "decl_no_cap",
                                       "decl_no_breaker", "decl_no_backoff"]),
    "debounce": dict(param="debounce", values=[1, 2, 3, 4], scenarios=["dep_unavailable", "correlated", "flaky_probe"],
                     controllers=["rules_lite", "declarative", "decl_no_dep"]),
    "obs_delay": dict(param="obs_delay", values=[0.0, 5.0, 15.0, 30.0], scenarios=CORE_FAULTY,
                      controllers=["rules_lite", "declarative", "decl_no_settle"]),
    "p_human_error": dict(param="p_human_error", values=[0.0, 0.03, 0.10, 0.20],
                          scenarios=["dep_unavailable", "drift", "correlated"], controllers=["manual", "declarative"]),
    "p_root_first": dict(param="p_root_first", values=[0.3, 0.5, 0.7, 0.9, 1.0], scenarios=CORE_FAULTY,
                         controllers=["manual"]),
    "p_wrong_action": dict(param="p_wrong_action", values=[0.0, 0.15, 0.3, 0.6], scenarios=CORE_FAULTY,
                           controllers=["manual"]),
    "p_recognize_partition": dict(param="p_recognize_partition", values=[0.4, 0.6, 0.8, 1.0],
                                  scenarios=["partition"], controllers=["manual"]),
    "sigma_scale": dict(param="sigma_scale", values=[0.5, 1.0, 2.0], scenarios=CORE_FAULTY,
                        controllers=["manual", "declarative"]),
    "audit_period": dict(param="audit_period", values=[300.0, 900.0, 1800.0, 3600.0], scenarios=["policy_misconfig"],
                         controllers=["manual_audit"]),
    "verify_window": dict(param="verify_window", values=[15.0, 30.0, 60.0, 120.0],
                          scenarios=["stale_desired", "correlated", "drift"], controllers=["declarative"]),
    "p_probe_lie": dict(param="p_probe_lie", values=[0.1, 0.3, 0.5, 0.8], scenarios=["flaky_probe"],
                        controllers=["rules_lite", "rg_guard", "declarative"]),
}


def _job(args):
    scenario, controller, seed, pdict, tag = args
    row = run_one(scenario, controller, seed, Params(**pdict))
    row.update(tag)
    return row


def run_jobs(jobs, procs=None):
    procs = procs or max(1, (os.cpu_count() or 2) - 1)
    with Pool(procs) as pool:
        return pool.map(_job, jobs, chunksize=64)


def write_csv(rows, path: Path) -> None:
    keys = list(rows[0].keys())
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: (repr(v) if isinstance(v, float) else v) for k, v in r.items()})


def main_jobs(seeds=MAIN_SEEDS, base=MAIN_BASE, p=None):
    p = (p or Params()).to_dict()
    return [(sc, c, base + s, p, {}) for sc in SCENARIOS for c in CONTROLLERS for s in range(seeds)]


def sweep_jobs(seeds=SWEEP_SEEDS, base=SWEEP_BASE):
    jobs = []
    for name, sw in SWEEPS.items():
        for v in sw["values"]:
            p = Params().with_(**{sw["param"]: v})
            if name == "obs_noise":
                p = p.with_(p_obs_fn=min(0.2, 2 * v))
            for sc in sw["scenarios"]:
                for c in sw["controllers"]:
                    for s in range(seeds):
                        jobs.append((sc, c, base + s, p.to_dict(), {"sweep": name, "value": v}))
    return jobs


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def code_sha256() -> str:
    """Hash of the frozen simulator and experiment-definition files (names and contents)."""
    src = Path(__file__).resolve().parent
    h = hashlib.sha256()
    for name in FROZEN_FILES:
        h.update(name.encode())
        h.update(b"\0")
        h.update((src / name).read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def check_freeze(root: Path) -> dict:
    fz = json.loads((root / "freeze.json").read_text())
    if fz["code_sha256"] != code_sha256():
        raise SystemExit("frozen code changed since results/freeze.json was written; refusing a held-out run "
                         "(run scripts/freeze.py again only if you accept that the held-out seeds are then spent)")
    return fz


def write_freeze(root: Path, note: str) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    fz = dict(code_sha256=code_sha256(), frozen_files=FROZEN_FILES, dev_seeds=[DEV_BASE, DEV_BASE + DEV_SEEDS - 1],
              main_seeds=[MAIN_BASE, MAIN_BASE + MAIN_SEEDS - 1], sweep_seeds=[SWEEP_BASE, SWEEP_BASE + SWEEP_SEEDS - 1],
              note=note)
    (root / "freeze.json").write_text(json.dumps(fz, indent=1) + "\n")
    return fz


def env_metadata(root: Path, extra: dict) -> dict:
    import matplotlib
    import numpy
    import scipy
    lock = root.parent / "requirements.lock"
    return dict(
        shcsim_version=__version__, python=platform.python_version(), python_implementation=platform.python_implementation(),
        numpy=numpy.__version__, scipy=scipy.__version__, matplotlib=matplotlib.__version__,
        code_sha256=code_sha256(), requirements_lock_sha256=sha256(lock) if lock.exists() else "",
        params=Params().to_dict(), main_seeds=MAIN_SEEDS, main_seed_base=MAIN_BASE, sweep_seeds=SWEEP_SEEDS,
        sweep_seed_base=SWEEP_BASE, scenarios=SCENARIOS, controllers=CONTROLLERS, **extra,
    )


def write_host_info(root: Path) -> None:
    info = dict(platform=platform.platform(), machine=platform.machine(), cpu_count=os.cpu_count(),
                python_build=sys.version)
    (root / "host_info.json").write_text(json.dumps(info, indent=1) + "\n")


def run_dev(out: Path, seeds=DEV_SEEDS) -> None:
    out.mkdir(parents=True, exist_ok=True)
    write_csv(run_jobs(main_jobs(seeds, DEV_BASE)), out / "dev_runs.csv")


def run_all(out: Path, seeds=MAIN_SEEDS, sweep_seeds=SWEEP_SEEDS) -> None:
    out.mkdir(parents=True, exist_ok=True)
    check_freeze(out)
    rows = run_jobs(main_jobs(seeds))
    write_csv(rows, out / "raw_runs.csv")
    srows = run_jobs(sweep_jobs(sweep_seeds))
    write_csv(srows, out / "sweeps_raw.csv")
    ad = out / "audit_samples"
    ad.mkdir(exist_ok=True)
    for sc, seed in [("correlated", MAIN_BASE + 4), ("stale_desired", MAIN_BASE + 3), ("dep_unavailable", MAIN_BASE),
                     ("envelope_stale_loose", MAIN_BASE + 1)]:
        row, tr = run_one(sc, "declarative", seed, Params(), trace=True)
        (ad / f"{sc}_seed{seed}_declarative.json").write_text(
            json.dumps({"row": row, "audit": tr["audit"], "actions": tr["actions"], "faults": tr["faults"]},
                       indent=1, default=str))
    (out / "config.json").write_text(json.dumps(Params().to_dict(), indent=1))
    meta = env_metadata(out, {"n_main_runs": len(rows), "n_sweep_runs": len(srows)})
    meta["sha256"] = {n: sha256(out / n) for n in ("raw_runs.csv", "sweeps_raw.csv")}
    (out / "environment.json").write_text(json.dumps(meta, indent=1) + "\n")
    write_host_info(out)
