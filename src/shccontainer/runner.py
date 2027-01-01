"""Run container-testbed grids: one worker process per slot, each owning one deployment, and the freeze record."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import platform
import sys
import time
import traceback
import uuid
from datetime import datetime, timezone
from multiprocessing import get_context
from pathlib import Path

from shcsim.runner import code_sha256 as sim_code_sha256
from shctestbed.runner import code_sha256 as tb_code_sha256

from . import episode as E

PKG = Path(__file__).resolve().parent
ROOT = PKG.parents[1]
FROZEN = ["__init__.py", "agent.py", "cluster.py", "envelope.py", "episode.py", "runner.py", "vm.py", "world.py",
          "stats.py", "contrasts.py"]
FROZEN_DEPLOY = ["Containerfile", "faults/_lib.sh", "faults/clean.sh", "faults/linkcut.sh", "faults/netem.sh",
                 "faults/partition.sh", "faults/pids_hog.sh"]
DEPLOY = ROOT / "deploy" / "container"

# Disjoint seed splits. Development: debugging the harness. Tuning: the only runs used to choose any parameter
# (fault magnitudes, authority budgets, timeouts). Final: fresh seeds, run once after the freeze.
SPLITS = dict(dev=list(range(0, 3)), tuning=list(range(1000, 1003)), final=list(range(70000, 70010)))


def code_sha256() -> str:
    h = hashlib.sha256()
    for name in FROZEN:
        h.update(name.encode())
        h.update((PKG / name).read_bytes())
    for name in FROZEN_DEPLOY:
        h.update(name.encode())
        h.update((DEPLOY / name).read_bytes())
    return h.hexdigest()


def constants() -> dict:
    """The testbed's fixed magnitudes and budgets, for reading; they are covered by the code hash."""
    from . import cluster as C
    from .envelope import PERMIT_TIMEOUT
    return dict(horizon_s=E.HORIZON, t_fault_s=E.T_FAULT, fault_window_s=E.FAULT_S, stable_s=E.STABLE_S,
                latency_ms=E.LATENCY_MS, loss_pct=E.LOSS_PCT, oracle_period_s=E.ORACLE_PERIOD,
                poll_period_s=E.POLL_PERIOD, backlog_mib=C.BACKLOG_MIB, service_limits=C.LIMITS,
                management_limits=C.MGMT_LIMITS, authority=C.AUTH, policy_period_s=C.POLICY_PERIOD,
                http_timeout_s=C.HTTP_TIMEOUT, permit_timeout_s=PERMIT_TIMEOUT)


def write_freeze(out: Path, note: str) -> dict:
    from .contrasts import PRIMARY
    prereg = out / "PREREGISTRATION.md"
    fz = dict(frozen_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
              container_code_sha256=code_sha256(), process_testbed_code_sha256=tb_code_sha256(),
              simulator_code_sha256=sim_code_sha256(), frozen_files=FROZEN, frozen_deploy=FROZEN_DEPLOY,
              splits=SPLITS, scenarios=E.SCENARIOS, controllers=E.CONTROLLERS, cells=[list(c) for c in E.grid_cells()],
              params=E.params().to_dict(), constants=constants(), primary_contrasts=PRIMARY, alpha=0.05,
              correction="holm", preregistration_sha256=hashlib.sha256(prereg.read_bytes()).hexdigest(),
              test="two-sided paired sign-flip permutation test on per-pair differences (exact or 100000 draws)",
              note=note)
    out.mkdir(parents=True, exist_ok=True)
    (out / "freeze.json").write_text(json.dumps(fz, indent=1) + "\n")
    return fz


def check_freeze(out: Path) -> dict:
    fz = json.loads((out / "freeze.json").read_text())
    if (fz["container_code_sha256"] != code_sha256() or fz["simulator_code_sha256"] != sim_code_sha256()
            or fz["process_testbed_code_sha256"] != tb_code_sha256()):
        raise SystemExit("container, process-testbed or simulator code differs from results/container/freeze.json; "
                         "refusing to run")
    prereg = out / "PREREGISTRATION.md"
    if fz.get("preregistration_sha256") != hashlib.sha256(prereg.read_bytes()).hexdigest():
        raise SystemExit("results/container/PREREGISTRATION.md differs from the freeze; refusing to run")
    return fz


def _clean(x):
    if isinstance(x, float):
        return None if math.isnan(x) else round(x, 3)
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    return x


def _worker(slot, run_id, tools, jobs, results):
    from .cluster import Cluster, host_listeners
    sys.path.insert(0, str(ROOT / "src"))
    c = None
    try:
        c = Cluster(slot, run_id, f"{run_id}w{slot}", tools=tools)
        c.start()
        ports = sorted(c.ports.values())
        socks = [x for x in host_listeners() if int(x.rsplit(":", 1)[1]) in ports]
        results.put((dict(slot=slot, ports=ports, sockets=socks,
                          addresses=sorted({x.rsplit(":", 1)[0] for x in socks})), "LISTEN"))
        while True:
            job = jobs.get()
            if job is None:
                break
            sc, ct, m, seed = job
            try:
                row, trace = E.run_episode(c, sc, ct, m, seed)
                results.put((row, _clean(trace)))
            except Exception as e:
                results.put((dict(scenario=sc, controller=ct, mode=m, seed=seed, error=repr(e)[:300],
                                  tb=traceback.format_exc()[-800:]), None))
    except Exception as e:
        results.put((dict(scenario="?", controller="?", mode="?", seed=-1, error="worker: " + repr(e)[:300]), None))
    finally:
        if c is not None:
            c.stop()
        results.put(("DONE", slot))


def run_grid(out: Path, seeds, workers: int, cells=None) -> list:
    from .cluster import cleanup_all, host_listeners, start_tools
    cells = cells or E.grid_cells()
    jobs_l = [(sc, ct, m, s) for s in seeds for (sc, ct, m) in cells]
    tdir = out / "traces"
    tdir.mkdir(parents=True, exist_ok=True)
    run_id = uuid.uuid4().hex[:6]
    started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    pre = cleanup_all()
    tools = start_tools(run_id)
    ctx = get_context("spawn")
    jobs, results = ctx.Queue(), ctx.Queue()
    for j in jobs_l:
        jobs.put(j)
    for _ in range(workers):
        jobs.put(None)
    procs = [ctx.Process(target=_worker, args=(k, run_id, tools, jobs, results)) for k in range(workers)]
    for pr in procs:
        pr.start()
    rows, errors, audit, done, i = [], [], [], 0, 0
    try:
        while done < workers:
            row, trace = results.get()
            if row == "DONE":
                done += 1
                continue
            if trace == "LISTEN":
                audit.append(row)
                continue
            i += 1
            if "error" in row:
                errors.append(row)
                print(f"[{i}/{len(jobs_l)}] ERROR {row}", flush=True)
                continue
            rows.append(row)
            name = f"{row['scenario']}__{row['controller']}__{row['mode']}__{row['seed']}.json"
            (tdir / name).write_text(json.dumps(trace, separators=(",", ":")) + "\n")
            print(f"[{i}/{len(jobs_l)}] {row['scenario']} {row['controller']} {row['mode']} {row['seed']} "
                  f"rec={row['recovered']} ttr={row['ttr']} unsafe={row['unsafe_exec']} den={row['n_denied']} "
                  f"reset={row['reset_s']}", flush=True)
    finally:
        for pr in procs:
            pr.join(timeout=60)
            if pr.is_alive():
                pr.kill()
        post = cleanup_all()
        after = host_listeners()
        for _ in range(20):  # the VM's port forwarder drops a listener shortly after its container is removed
            if not after:
                break
            time.sleep(1.0)
            after = host_listeners()
    order = {c: k for k, c in enumerate(cells)}
    rows.sort(key=lambda r: (order[(r["scenario"], r["controller"], r["mode"])], r["seed"]))
    keys = list(rows[0].keys()) if rows else []
    with open(out / "runs.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=keys, lineterminator="\n")
        wr.writeheader()
        for r in rows:
            wr.writerow({k: ("" if isinstance(v, float) and math.isnan(v) else v) for k, v in r.items()})
    env = dict(python=platform.python_version(), system=platform.system(), machine=platform.machine(),
               host_cpus=os.cpu_count(), workers=workers, started_utc=started,
               finished_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               episodes=len(jobs_l), completed=len(rows), errors=errors, seeds=[min(seeds), max(seeds)],
               container_code_sha256=code_sha256(), process_testbed_code_sha256=tb_code_sha256(),
               simulator_code_sha256=sim_code_sha256(), params=E.params().to_dict(), runtime=runtime_info(),
               cleanup_before=pre, cleanup_after=post, listener_audit=audit, host_listeners_after=after,
               runs_csv_sha256=hashlib.sha256((out / "runs.csv").read_bytes()).hexdigest(), argv=sys.argv[1:])
    (out / "environment.json").write_text(json.dumps(env, indent=1) + "\n")
    return rows


def runtime_info() -> dict:
    from .cluster import IMAGE
    from .vm import NERDCTL, VMShell
    sh = VMShell()
    try:
        info = {}
        for k, cmd in (("kernel", "uname -r"), ("vm_cpus", "nproc"),
                       ("vm_mem_kib", "awk '/MemTotal/{print $2}' /proc/meminfo"),
                       ("nerdctl", f"{NERDCTL} version --format '{{{{.Client.Version}}}}'"),
                       ("containerd", "containerd --version | awk '{print $3}'"),
                       ("runc", "runc --version | head -1 | awk '{print $3}'"),
                       ("image_id", f"{NERDCTL} image inspect -f '{{{{.Id}}}}' {IMAGE}"),
                       ("image_packages", f"{NERDCTL} run --rm --network none {IMAGE} dpkg-query -W iproute2 iptables "
                                          "| tr '\\t\\n' '= '"),
                       ("cgroup", "stat -fc %T /sys/fs/cgroup")):
            rc, o = sh.run(cmd, check=False)
            info[k] = o.strip() if rc == 0 else None
        return info
    finally:
        sh.close()
