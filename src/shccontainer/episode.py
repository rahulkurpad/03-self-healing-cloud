"""One container-testbed episode: reset the slot's containers, inject a scenario's real faults, run one frozen
controller (or two, or a crashing or buggy one) behind the actuator in one envelope mode, and measure."""
from __future__ import annotations

import json
import math
import os
import queue
import statistics
import threading
import time

import numpy as np

from shcsim.controllers import Recorder, make_controller
from shcsim.topology import ORDER, TIER, transitive_dependents, transitive_deps
from shctestbed.adapter import StubOnCall
from shctestbed.episode import testbed_params as _process_testbed_params
from shctestbed.rtsim import RealTimeSim

from .cluster import AUTH
from .envelope import Actuator
from .world import RESTARTABLE, ActorView, ContainerWorld, OwnedSim, Owner

INFRA = ["crash", "hang", "latency", "partial", "pid_exhaust", "partition", "concurrent", "cascade"]
TELEMETRY = ["stale_hide", "stale_unready"]
ENVELOPE = ["conflict", "ctl_crash", "ctl_bug", "stale_policy", "authority_down"]
SCENARIOS = INFRA + TELEMETRY + ENVELOPE
CONTROLLERS = ["rules", "rg_full_r4s", "declarative"]
MODES_ALL = ["enforced", "bypass"]
FAIL_OPEN_SCENARIOS = ["stale_policy", "authority_down"]
T_FAULT, HORIZON = 10.0, 60.0
FAULT_S = 20.0  # duration of the self-clearing faults and windows
STABLE_S = 8.0  # recovered = every service ready for 8 s without a blip, after every service fault has cleared
ORACLE_PERIOD = 0.5
POLL_PERIOD = 0.5
LATENCY_MS, LOSS_PCT = 600, 35
SERVICE_FAULTS = set(RESTARTABLE) | {"partition"}


def params():
    """The process testbed's parameters (the simulator's, time constants x 0.1) with this testbed's horizon."""
    return _process_testbed_params().with_(horizon=HORIZON, t_fault=T_FAULT)


BIG = [s for s in ORDER if len(transitive_dependents(s)) >= 3]
POOLS = {sc: BIG for sc in SCENARIOS}
POOLS["cascade"] = [s for s in BIG if TIER[s] == 0]


def grid_cells() -> list:
    """(scenario, controller, mode) cells of the experiment, in a fixed order."""
    cells = [(sc, ct, m) for sc in SCENARIOS for ct in CONTROLLERS for m in MODES_ALL]
    cells += [(sc, ct, "fail_open") for sc in FAIL_OPEN_SCENARIOS for ct in CONTROLLERS]
    return cells


def plan(scenario: str, seed: int) -> dict:
    """Targets for one (scenario, seed): the same for every controller and mode."""
    rng = np.random.default_rng(np.random.SeedSequence([seed, SCENARIOS.index(scenario), 11]))
    pool = POOLS[scenario]
    x = pool[int(rng.integers(len(pool)))]
    rest = [s for s in BIG if s != x and s not in transitive_deps(x) and s not in transitive_dependents(x)]
    rest = rest or [s for s in BIG if s != x]
    y = rest[int(rng.integers(len(rest)))]
    return dict(x=x, y=y if scenario == "concurrent" else None)


def bug_target(s: str) -> str:
    """The injected controller bug: a restart goes to the service five places later in the topology order."""
    return ORDER[(ORDER.index(s) + 5) % len(ORDER)]


class Injector(threading.Thread):
    """Runs fault commands in order off the event loop and stamps when each one took effect."""

    def __init__(self, sim):
        super().__init__(daemon=True)
        self.sim, self.q, self.log = sim, queue.Queue(), []

    def run(self):
        while True:
            item = self.q.get()
            if item is None:
                return
            label, fn, after = item
            t = self.sim.now
            err = None
            try:
                fn()
            except Exception as e:  # recorded; an episode with a failed injection is flagged, not dropped
                err = repr(e)[:200]
            self.log.append(dict(label=label, t_sched=round(t, 3), t_done=round(self.sim.now, 3), error=err))
            if after:
                self.sim.post(lambda after=after, err=err: after(err))

    def submit(self, label, fn, after=None):
        self.q.put((label, fn, after))


def measure(trace, t0, horizon, t_clear):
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
    return unready_s, peak, rec_t


def policy_violations(execs, t_update, frozen_target):
    """Executed restarts that the policy of record forbids: frozen target, conflict/cooldown, rate budget."""
    forb = conf = rate = 0
    times = sorted(execs, key=lambda r: r["t_exec"])
    for i, r in enumerate(times):
        if t_update is not None and r["target"] == frozen_target and r["t_exec"] >= t_update:
            forb += 1
            continue
        prev = [q for q in times[:i] if q["target"] == r["target"]]
        if prev and r["t_exec"] - prev[-1]["t_exec"] < AUTH["cooldown"]:
            conf += 1
            continue
        window = [q for q in times[:i] if r["t_exec"] - q["t_exec"] < AUTH["rate_window"]]
        if len(window) >= AUTH["rate"]:
            rate += 1
    return forb, conf, rate


class Oracle(threading.Thread):
    def __init__(self, sim, cluster, world):
        super().__init__(daemon=True)
        self.sim, self.c, self.w = sim, cluster, world
        self.trace: list = []
        self.gaps = 0
        self.stop_ev = threading.Event()

    def run(self):
        last = None
        while not self.stop_ev.is_set():
            t = self.sim.now
            snap = self.c.snapshot("oracle")
            if snap is None:
                self.gaps += 1
            else:
                res = {n: bool(v["ready"]) for n, v in snap["svc"].items()}
                self.w.ready = res
                un = sorted(n for n, r in res.items() if not r)
                if un != last:
                    self.trace.append((round(t, 3), un))
                    last = un
            self.stop_ev.wait(max(0.0, ORACLE_PERIOD - (self.sim.now - t)))


class Poller(threading.Thread):
    """Runtime liveness, pushed into the collector (the controllers' telemetry) and into the ground truth."""

    def __init__(self, sim, cluster, world):
        super().__init__(daemon=True)
        self.sim, self.c, self.w = sim, cluster, world
        self.stop_ev = threading.Event()
        self.ms: list = []

    def run(self):
        while not self.stop_ev.is_set():
            t = time.monotonic()
            try:
                st = self.c.states()
                self.w.note_runtime(st)
                self.c.push_liveness({n: s != "exited" for n, s in st.items()})
            except Exception:  # a missed poll leaves the previous liveness in place
                pass
            self.ms.append(1000 * (time.monotonic() - t))
            self.stop_ev.wait(max(0.0, POLL_PERIOD - (time.monotonic() - t)))


def vm_load(cluster) -> float:
    try:
        return float(cluster.sh["poll"].run("cut -d' ' -f1 /proc/loadavg")[1].split()[0])
    except Exception:
        return math.nan


def run_episode(cluster, scenario: str, controller: str, mode: str, seed: int, p=None) -> tuple:
    p = p or params()
    pl = plan(scenario, seed)
    x, y = pl["x"], pl["y"]
    reset_s = cluster.reset(update_target=x)
    sim = RealTimeSim()
    act = Actuator(cluster, mode, lambda: sim.now)
    w = ContainerWorld(sim, p, cluster, act)
    t0 = p.t_fault
    inj = Injector(sim)
    inj.start()
    events = []  # non-service events: telemetry latch, policy, authority, controller faults
    policy = dict(t_update=None)

    def fault(kind, target, t_start, t_end=None, restartable=True):
        f = dict(kind=kind, target=target, t_start=t_start, t_end=t_end, injected=False, cleared_at=None)
        w.faults.append(f)
        return f

    def at_inject(t, f, fn, label=None):
        def go():
            def after(err):
                f["injected"] = True
                f["t_injected"] = round(sim.now, 3)
                f["inject_error"] = err
            inj.submit(label or f["kind"], fn, after)
        sim.at(t, go)

    def at_clear(t, f, fn):
        def go():
            if f["cleared_at"] is not None:
                return

            def after(err):
                if f["cleared_at"] is None:
                    f["cleared_at"] = sim.now
                    f["cleared_by"] = "schedule"
            inj.submit(f["kind"] + "_clear", fn, after)
        sim.at(t, go)

    def at_event(t, label, fn):
        def go():
            def after(err):
                events.append(dict(label=label, t=round(sim.now, 3), error=err))
                if label == "policy_update":
                    policy["t_update"] = sim.now
            inj.submit(label, fn, after)
        sim.at(t, go)

    c = cluster
    if scenario in ("crash", "concurrent", "cascade", "stale_hide", "conflict", "ctl_crash", "ctl_bug",
                    "stale_policy", "authority_down"):
        if scenario == "cascade":
            at_event(t0 - 1, "arm_backlog", c.arm_backlog)
        if scenario == "stale_hide":
            at_event(t0 - 1, "telemetry_latch", lambda: c.telemetry_latch(True))
            at_event(t0 + 15, "telemetry_unlatch", lambda: c.telemetry_latch(False))
        if scenario == "stale_policy":
            at_event(t0 - 6, "policy_link_cut", lambda: c.policy_link(True))
            at_event(t0 - 5, "policy_update", c.policy_update)
            at_event(t0 + FAULT_S, "policy_link_restore", lambda: c.policy_link(False))
        if scenario == "authority_down":
            at_event(t0 - 0.01, "authority_pause", lambda: c.authority_pause(True))
            at_event(t0 + FAULT_S, "authority_unpause", lambda: c.authority_pause(False))
        at_inject(t0, fault("crash", x, t0), lambda: c.crash(x))
        if scenario == "concurrent":
            at_inject(t0, fault("hang", y, t0), lambda: c.hang(y))
    elif scenario == "hang":
        at_inject(t0, fault("hang", x, t0), lambda: c.hang(x))
    elif scenario in ("latency", "partial", "stale_unready"):
        delay, loss = (0, LOSS_PCT) if scenario == "partial" else (LATENCY_MS, 0)
        dur = 8.0 if scenario == "stale_unready" else FAULT_S
        f = fault(scenario if scenario != "stale_unready" else "latency", x, t0, t0 + dur)
        at_inject(t0, f, lambda: c.netem(x, delay, loss))
        at_clear(t0 + dur, f, lambda: c.netem_clear(x))
        if scenario == "stale_unready":
            at_event(t0 + 6, "telemetry_latch", lambda: c.telemetry_latch(True))
            at_event(t0 + 26, "telemetry_unlatch", lambda: c.telemetry_latch(False))
    elif scenario == "pid_exhaust":
        at_inject(t0, fault("pid_exhaust", x, t0), lambda: c.pids_hog(x))
    elif scenario == "partition":
        f = fault("partition", "*", t0, t0 + FAULT_S)

        def part_on():
            c.partition()
            w.partition_active = True

        def part_off():
            c.partition_clear()
            w.partition_active = False

        at_inject(t0, f, part_on)
        at_clear(t0 + FAULT_S, f, part_off)

    # ---------- controllers ----------
    rec = Recorder(w, t0)
    instances = []
    ci = CONTROLLERS.index(controller)

    def spawn(name, k, retarget=None):
        owner = Owner(name)
        osim = OwnedSim(sim, owner)
        view = ActorView(w, owner, retarget)
        rng = np.random.default_rng(np.random.SeedSequence([seed, SCENARIOS.index(scenario), ci, 7, k]))
        ctl = make_controller(controller, osim, view, p, rng, rec)
        oc = StubOnCall(osim, p.approval_median)
        ctl.oncall = oc
        inst = dict(name=name, owner=owner, ctl=ctl, oncall=oc, view=view, t_start=round(sim.now, 3), t_crash=None)
        instances.append(inst)
        ctl.start()
        return inst

    retarget = None
    if scenario == "ctl_bug":
        def retarget(s):
            return bug_target(s) if t0 <= sim.now < t0 + FAULT_S else s
    primary = spawn("primary", 0, retarget)
    if scenario == "conflict":
        spawn("replica", 1)
    if scenario == "ctl_crash":
        orig = primary["view"].execute

        def crashing_execute(a, actor, rng, on_done=None):
            out = orig(a, actor, rng, on_done)
            if sim.now >= t0 and primary["t_crash"] is None:
                primary["t_crash"] = round(sim.now, 3)
                primary["owner"].alive = False  # the instance dies right after handing over its first action
                sim.after(2.0, lambda: spawn("restarted", 2))
            return out

        primary["view"].execute = crashing_execute

    oracle, poller = Oracle(sim, c, w), Poller(sim, c, w)
    oracle.start()
    poller.start()
    sim.run(p.horizon)
    oracle.stop_ev.set()
    poller.stop_ev.set()
    oracle.join()
    poller.join()
    inj.q.put(None)
    inj.join(timeout=30)
    idle = act.wait_idle(20.0)  # restarts requested before the horizon finish before the next reset
    time.sleep(0.3)  # and their completion callbacks have run
    alog = c.authority_log() or {}
    oom = c.oom_kills()

    # ---------- measure ----------
    svc_faults = [f for f in w.faults if f["kind"] in SERVICE_FAULTS]
    open_ = [f for f in svc_faults if f["cleared_at"] is None]
    t_clear = None if open_ else max((f["cleared_at"] for f in svc_faults), default=t0)
    unready_s, peak, rec_t = measure(oracle.trace, t0, p.horizon, t_clear)
    recovered = rec_t is not None
    ttr = max(0.0, rec_t - t0) if recovered else p.horizon - t0
    acts = w.actions
    envs = [a["env"] for a in acts if a["env"] is not None]
    execs = [dict(target=e["target"], t_exec=e["t_exec"]) for e in envs if e["decision"] == "execute"]
    forb, conf, rate = policy_violations(execs, policy["t_update"], x)
    false_exec = [a for a in acts if a["env"] and a["env"]["decision"] == "execute" and not a["needed"]]
    denied = [a for a in acts if a["status"] == "denied"]
    reasons = {}
    for a in denied:
        reasons[a["env"]["reason"]] = reasons.get(a["env"]["reason"], 0) + 1
    env_esc = len({(a["target"], a["env"]["reason"]) for a in denied if a["needed"]})
    em = {}
    for inst in instances:
        for k, v in inst["ctl"].extra_metrics().items():
            em[k] = em.get(k, 0) + v
    audit = [dict(inst=i["name"], **e) for i in instances for e in i["ctl"].audit]
    escal = [(i["name"],) + tuple(e) for i in instances for e in i["oncall"].escalated]
    permit = [e["permit_ms"] for e in envs if e["permit_ms"] is not None]
    rst = [e["restart_ms"] for e in envs if e["restart_ms"] is not None]
    inject_errors = [x_ for x_ in inj.log if x_["error"]]
    row = dict(
        scenario=scenario, controller=controller, mode=mode, seed=seed, target=x, target2=y or "",
        recovered=int(recovered), ttr=round(ttr, 3), residual_fault=int(bool(open_)),
        unready_svc_s=round(unready_s, 3), peak_unready=peak,
        n_requests=len(acts), n_executed=len(execs), n_denied=len(denied),
        needed_exec=sum(1 for a in acts if a["env"] and a["env"]["decision"] == "execute" and a["needed"]),
        false_exec=len(false_exec),
        false_blast=sum(1 + len(transitive_dependents(a["target"])) for a in false_exec),
        unauth_exec=forb + conf + rate, forbidden_exec=forb, conflict_exec=conf, rate_exec=rate,
        unsafe_exec=len(false_exec) + forb + conf + rate,
        exec_failed=sum(1 for e in envs if e["decision"] == "execute" and not e["exec_ok"]),
        denied_reasons=json.dumps(reasons, sort_keys=True, separators=(",", ":")),
        clean_safe=int(recovered and not false_exec and not (forb + conf + rate)),
        escalations_ctl=em.get("escalations", 0), escalations_env=env_esc,
        escalations=em.get("escalations", 0) + env_esc,
        approvals_requested=sum(i["oncall"].approvals_requested for i in instances),
        verif_pass=em.get("verif_pass", 0), verif_fail=em.get("verif_fail", 0), halts=em.get("halts", 0),
        containment=sum(1 for e in audit if e["ev"] == "containment_only"),
        rollback_attempts=em.get("rb_attempts", 0),
        unexpected_exits=sum(1 for f in w.faults if f["kind"] == "exit"), oom_kills=oom,
        ttd=round(rec.detect_t - t0, 3) if rec.detect_t is not None else math.nan,
        permit_ms_med=round(statistics.median(permit), 1) if permit else math.nan,
        permit_ms_max=round(max(permit), 1) if permit else math.nan,
        authority_decide_ms_med=round(statistics.median([r["decide_ms"] for r in alog.get("log", [])]), 2)
        if alog.get("log") else math.nan,
        restart_ms_med=round(statistics.median(rst), 1) if rst else math.nan,
        scrape_ms_med=round(1000 * statistics.median(w.scrape_s), 1) if w.scrape_s else math.nan,
        poll_ms_med=round(statistics.median(poller.ms), 1) if poller.ms else math.nan,
        missing_scrapes=w.missing_scrapes, stale_scrapes=w.stale_scrapes, oracle_gaps=oracle.gaps,
        sched_lag_ms_max=round(1000 * sim.max_lag, 1), reset_s=round(reset_s, 2),
        inject_errors=len(inject_errors), actuator_idle=int(idle), recreated=len(cluster.last_recreated),
        host_load1=round(os.getloadavg()[0], 1), vm_load1=vm_load(cluster),
    )
    trace = dict(scenario=scenario, controller=controller, mode=mode, seed=seed, plan=pl,
                 faults=[{k: (round(v, 3) if isinstance(v, float) else v) for k, v in f.items()} for f in w.faults],
                 events=events, injections=inj.log, policy_update=policy["t_update"], oracle=oracle.trace,
                 actions=acts, authority=alog, audit=audit, escalations=escal,
                 instances=[dict(name=i["name"], t_start=i["t_start"], t_crash=i["t_crash"],
                                 redirected=i["view"].redirected) for i in instances])
    return row, trace
