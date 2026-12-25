"""One testbed episode: start 14 real processes, inject one real fault, run one frozen controller, measure."""
from __future__ import annotations

import math
import shutil
import statistics
import tempfile
import threading
from pathlib import Path

import numpy as np

from shcsim.config import Params
from shcsim.controllers import Recorder, make_controller
from shcsim.topology import ORDER, TIER, transitive_dependents

from .adapter import NoAction, RealWorld, StubOnCall
from .cluster import Cluster
from .rtsim import RealTimeSim

SCENARIOS = ["crash", "hang", "slow_dep", "stale_ready"]
CONTROLLERS = ["none", "rules", "rg_full_r4s", "declarative", "decl_isolated"]
DEV_SEEDS = (0, 3)  # seeds 0, 1, 2
HELD_OUT_SEED_BASE, HELD_OUT_REPS = 30000, 10
TIME_SCALE = 0.1
SLOW_DELAY_S = 1.0  # added to every /ready answer of the slow dependency (dependents time out at 0.3 s)
SLOW_DURATION_S = 20.0
ORACLE_PERIOD = 0.25
STABLE_S = 10.0  # recovered = all 14 ready for 10 s without a blip, after the fault has cleared
_SCALED = ["tick", "obs_delay", "restart_s", "config_s", "policy_s", "scale_s", "unreachable_s", "verify_window",
           "backoff_base", "breaker_reset", "global_breaker_window", "rate_window", "partition_hold",
           "rule_cooldown", "page_delay", "ack_median", "diag_median", "fix_median", "audit_period",
           "approval_median"]


def testbed_params() -> Params:
    """The simulator's parameters with every time constant multiplied by TIME_SCALE; counts are unchanged."""
    base = Params()
    kw = {f: getattr(base, f) * TIME_SCALE for f in _SCALED}
    kw.update(horizon=90.0, t_fault=10.0, p_obs_fp=0.0, p_obs_fn=0.0, util_sigma=0.0, p_action_fail=0.0,
              p_rollback_fail=0.0)
    return base.with_(**kw)


BIG = [s for s in ORDER if len(transitive_dependents(s)) >= 3]
POOLS = {"crash": BIG, "hang": BIG, "stale_ready": BIG, "slow_dep": [s for s in BIG if TIER[s] == 0]}


def fault_for(scenario: str, seed: int, p: Params) -> dict:
    """Same seed and scenario give the same target for every controller."""
    rng = np.random.default_rng(np.random.SeedSequence([seed, SCENARIOS.index(scenario), 3]))
    pool = POOLS[scenario]
    target = pool[int(rng.integers(len(pool)))]
    t_end = p.t_fault + SLOW_DURATION_S if scenario == "slow_dep" else None
    return dict(kind=scenario, target=target, t_start=p.t_fault, t_end=t_end, injected=False, cleared_at=None)


class Oracle(threading.Thread):
    """Independent prober: records every change in the set of services whose /ready is not 200."""

    def __init__(self, sim, cluster, world):
        super().__init__(daemon=True)
        self.sim, self.c, self.w = sim, cluster, world
        self.trace: list = []
        self.stop_ev = threading.Event()

    def run(self):
        last = None
        while not self.stop_ev.is_set():
            t = self.sim.now
            res = self.c.probe_all(oracle=True)
            self.w.ready = {n: r for n, (r, _) in res.items()}
            un = sorted(n for n, (r, _) in res.items() if not r)
            if un != last:
                self.trace.append((round(t, 3), un))
                last = un
            self.stop_ev.wait(max(0.0, ORACLE_PERIOD - (self.sim.now - t)))


def _measure(trace, t0, horizon, t_clear):
    """Unready service-seconds and peak after t0; recovery = first all-ready interval of STABLE_S after t_clear.

    Blips are entries into a not-all-ready state; those before the fault and after recovery are testbed noise.
    """
    unready_s, peak, segs = 0.0, 0, []
    for i, (t, un) in enumerate(trace):
        t_next = trace[i + 1][0] if i + 1 < len(trace) else horizon
        a, b = max(t, t0), min(t_next, horizon)
        if b > a:
            unready_s += (b - a) * len(un)
        if t_next > t0:
            peak = max(peak, len(un))
        if not un:
            segs.append((t, t_next))
    rec_t = None
    if t_clear is not None:
        for a, b in segs:
            start = max(a, t_clear)
            if b - start >= STABLE_S:
                rec_t = start
                break
    entries = [t for i, (t, un) in enumerate(trace) if un and i > 0 and not trace[i - 1][1]]
    pre = sum(1 for t in entries if t < t0)
    post = sum(1 for t in entries if rec_t is not None and t > rec_t)
    return unready_s, peak, rec_t, pre, post


def run_episode(scenario: str, controller: str, seed: int, p: Params = None, workroot: str = None) -> tuple:
    p = p or testbed_params()
    work = Path(tempfile.mkdtemp(prefix="shctb-", dir=workroot))
    cl = Cluster(work)
    try:
        cl.start()
        if not cl.wait_ready():
            raise RuntimeError("cluster did not become ready")
        sim = RealTimeSim()
        w = RealWorld(sim, p, cl)
        f = fault_for(scenario, seed, p)
        w.faults.append(f)
        t0 = f["t_start"]

        def inject():
            f["injected"] = True
            f["t_injected"] = sim.now
            {"crash": cl.crash, "hang": cl.hang, "stale_ready": cl.stale,
             "slow_dep": lambda n: cl.set_delay(n, SLOW_DELAY_S)}[scenario](f["target"])

        def end_slow():
            cl.clear_delay(f["target"])
            f["cleared_at"] = sim.now

        sim.at(t0, inject)
        if f["t_end"] is not None:
            sim.at(f["t_end"], end_slow)
        rec = Recorder(w, t0)
        ci = CONTROLLERS.index(controller)
        rng = np.random.default_rng(np.random.SeedSequence([seed, SCENARIOS.index(scenario), ci, 7]))
        if controller == "none":
            ctl = NoAction(sim, w, p, rng, rec)
        else:
            ctl = make_controller(controller, sim, w, p, rng, rec)
        oc = StubOnCall(sim, p.approval_median)
        ctl.oncall = oc
        oracle = Oracle(sim, cl, w)
        oracle.start()
        ctl.start()
        sim.run(p.horizon)
        oracle.stop_ev.set()
        oracle.join()
    finally:
        cl.stop()
        shutil.rmtree(work, ignore_errors=True)

    unready_s, peak, rec_t, pre_blips, post_blips = _measure(oracle.trace, t0, p.horizon, f["cleared_at"])
    resid = int(f["cleared_at"] is None)
    recovered = rec_t is not None and not resid
    if recovered:
        ttr = max(0.0, rec_t - t0)
    else:
        ttr = p.horizon - t0
    acts = w.actions
    em = ctl.extra_metrics()
    walls = [a["wall_s"] for a in acts if a["wall_s"] is not None]
    row = dict(
        scenario=scenario, controller=controller, seed=seed, target=f["target"],
        recovered=int(recovered), ttr=round(ttr, 3), residual_fault=resid,
        fault_cleared=round(f["cleared_at"] - t0, 3) if f["cleared_at"] is not None else math.nan,
        unready_svc_s=round(unready_s, 3), peak_unready=peak, prefault_blips=pre_blips, post_recovery_blips=post_blips,
        n_restarts=len(acts), needed_restarts=sum(a["needed"] for a in acts),
        false_restarts=sum(not a["needed"] for a in acts),
        failed_restarts=sum(a["status"] == "failed" for a in acts),
        clean=int(recovered and not any(not a["needed"] for a in acts)),
        escalations=em.get("escalations", 0), halts=em.get("halts", 0),
        approvals_requested=oc.approvals_requested, verif_pass=em.get("verif_pass", 0),
        verif_fail=em.get("verif_fail", 0), partition_holds=em.get("partition_holds", 0),
        incidents=rec.incidents, false_incidents=rec.false_incidents,
        ttd=round(rec.detect_t - t0, 3) if rec.detect_t is not None else math.nan,
        n_scrapes=len(w.scrape_s), scrape_ms_med=round(1000 * statistics.median(w.scrape_s), 1),
        scrape_ms_max=round(1000 * max(w.scrape_s), 1), sched_lag_ms_max=round(1000 * sim.max_lag, 1),
        restart_ms_med=round(1000 * statistics.median(walls), 1) if walls else math.nan,
    )
    trace = dict(scenario=scenario, controller=controller, seed=seed,
                 fault={k: (round(v, 3) if isinstance(v, float) else v) for k, v in f.items()},
                 oracle=oracle.trace, actions=acts, audit=ctl.audit, escalations=oc.escalated)
    return row, trace
