"""Simulated infrastructure: services, dependencies, faults, actions, ground truth.

Nothing here touches a real system. All state is in-memory.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Callable, Optional

from .config import Params
from .sim import Sim
from .topology import (ADMIN_PERM, BASE_REPLICAS, CONTROLLER_ZONE, DEPS, GOOD_ENDPOINT,
                       ORDER, ZONE, intended_policy, required_perms, transitive_dependents)


@dataclass(frozen=True)
class Spec:
    replicas: int
    endpoint: int
    policy: frozenset


@dataclass(frozen=True)
class Registry:
    """Desired state: replicas are a bounded range, other fields exact."""
    endpoint: int
    policy: frozenset
    rmin: int
    rmax: int


@dataclass
class Fault:
    kind: str  # crash hang policy_deny env_tight overgrant drift exhaust partition stale env_loose probe_lie
    service: Optional[str]
    t_start: float
    t_end: Optional[float] = None
    params: dict = field(default_factory=dict)
    cleared_at: Optional[float] = None
    injected: bool = False

    @property
    def actionable(self) -> bool:
        return self.kind in ("crash", "hang", "policy_deny", "env_tight", "overgrant", "drift", "exhaust")


@dataclass(frozen=True)
class Action:
    kind: str  # restart config policy scale
    target: str
    value: object = None  # endpoint int | frozenset | replicas int
    rollback: bool = False


@dataclass(frozen=True)
class Obs:
    ready: bool
    alive: bool
    restarting: bool
    util: float
    spec: Spec
    edge: tuple  # ((dep, 'timeout'|'5xx'), ...)


class _Svc:
    __slots__ = ("spec", "intended", "reg", "crash", "hang", "restarting", "origin", "prev_origin", "surge",
                 "probe_lie")

    def __init__(self, name: str):
        pol = intended_policy(name)
        self.intended = Spec(BASE_REPLICAS[name], GOOD_ENDPOINT, pol)
        self.spec = self.intended
        r = BASE_REPLICAS[name]
        self.reg = Registry(GOOD_ENDPOINT, pol, r, 2 * r)
        self.crash = False
        self.hang = False
        self.probe_lie = 0.0
        self.restarting = False
        self.origin = {"endpoint": None, "policy": None}
        self.prev_origin = dict(self.origin)
        self.surge = 1.0


class World:
    def __init__(self, sim: Sim, params: Params, trace: bool = False):
        self.sim, self.p = sim, params
        self.st = {n: _Svc(n) for n in ORDER}
        self.faults: list[Fault] = []
        self.partition_active = False
        self.ready = {n: True for n in ORDER}
        self.cf = {n: True for n in ORDER}
        self.last_t = 0.0
        # integrators and counters
        self.down_s = 0.0
        self.induced_s = 0.0
        self.outage_s = 0.0
        self.unready_entries = 0
        self.induced_entries = 0
        self.peak_unready = 0
        self.all_ready_since: Optional[float] = 0.0
        self.ever_unready = False
        self.actions: list[dict] = []
        self.unintended_changes = 0
        self.collateral_restarts = 0
        self.perm_expansions = 0
        self.ledger: dict = {}
        self.timeline: list = [] if trace else None
        self._trace = trace

    # ---------- ground-truth helpers ----------
    def envelope(self, s: str) -> frozenset:
        """Approved-permission ledger the controller consults; it can be stale (env_tight, env_loose)."""
        return self.ledger.get(s, self.st[s].intended.policy)

    def policy_bad(self, s: str) -> bool:
        return not required_perms(s) <= self.st[s].spec.policy

    def excess(self, s: str, pol: Optional[frozenset] = None) -> frozenset:
        return (pol if pol is not None else self.st[s].spec.policy) - self.st[s].intended.policy

    def util(self, s: str, replicas: Optional[int] = None) -> float:
        st = self.st[s]
        r = replicas if replicas is not None else st.spec.replicas
        return 0.5 * st.surge * BASE_REPLICAS[s] / max(r, 1)

    def saturated(self, s: str) -> bool:
        return self.util(s) > 1.0

    def part(self, a: str, b: str) -> bool:
        return self.partition_active and ZONE[a] != ZONE[b]

    def _local_ok(self, s: str) -> bool:
        st = self.st[s]
        return (not st.crash and not st.hang and not st.restarting and st.spec.endpoint == GOOD_ENDPOINT
                and not self.policy_bad(s) and not self.saturated(s))

    def _cf_local_ok(self, s: str) -> bool:
        st = self.st[s]
        return (not st.crash and not st.hang and st.origin["endpoint"] != "fault" and st.origin["policy"] != "fault"
                and not (st.surge > 1.0 and self.saturated(s)))

    def _compute(self):
        rdy, cf = {}, {}
        for s in ORDER:
            rdy[s] = self._local_ok(s) and all(rdy[d] and not self.part(s, d) for d in DEPS[s])
            cf[s] = self._cf_local_ok(s) and all(cf[d] and not self.part(s, d) for d in DEPS[s])
        return rdy, cf

    def recompute(self) -> None:
        now = self.sim.now
        dt = now - self.last_t
        if dt > 0:
            n_un = sum(1 for s in ORDER if not self.ready[s])
            self.down_s += dt * n_un
            self.induced_s += dt * sum(1 for s in ORDER if not self.ready[s] and self.cf[s])
            if n_un:
                self.outage_s += dt
        self.last_t = now
        rdy, cf = self._compute()
        for s in ORDER:
            if self.ready[s] and not rdy[s]:
                self.unready_entries += 1
            was_ind = (not self.ready[s]) and self.cf[s]
            is_ind = (not rdy[s]) and cf[s]
            if is_ind and not was_ind:
                self.induced_entries += 1
        self.ready, self.cf = rdy, cf
        n_un = sum(1 for s in ORDER if not rdy[s])
        self.peak_unready = max(self.peak_unready, n_un)
        if n_un:
            self.ever_unready = True
            self.all_ready_since = None
        elif self.all_ready_since is None:
            self.all_ready_since = now
        self._update_faults()
        if self._trace:
            self.timeline.append((now, n_un, sum(1 for s in ORDER if not rdy[s] and cf[s])))

    def finalize(self, horizon: float) -> None:
        self.sim.now = horizon
        self.recompute()

    # ---------- faults ----------
    def add_fault(self, f: Fault) -> None:
        self.faults.append(f)
        self.sim.at(f.t_start, lambda f=f: self._inject(f))
        if f.t_end is not None:
            self.sim.at(f.t_end, lambda f=f: self._end(f))

    def _inject(self, f: Fault) -> None:
        f.injected = True
        st = self.st.get(f.service) if f.service else None
        if f.kind == "crash":
            st.crash = True
        elif f.kind == "hang":
            st.hang = True
        elif f.kind in ("policy_deny", "env_tight"):
            pol = st.spec.policy - {f.params["missing"]}
            st.spec = replace(st.spec, policy=pol)
            st.origin["policy"] = "fault"
            if f.kind == "env_tight":
                self.ledger[f.service] = st.intended.policy - {f.params["missing"]}
        elif f.kind == "probe_lie":
            st.probe_lie = f.params["p"]
        elif f.kind == "overgrant":
            st.spec = replace(st.spec, policy=st.spec.policy | {ADMIN_PERM})
        elif f.kind == "drift":
            st.spec = replace(st.spec, endpoint=f.params.get("endpoint", 0))
            st.origin["endpoint"] = "fault"
        elif f.kind == "exhaust":
            st.surge = f.params["factor"]
        elif f.kind == "partition":
            self.partition_active = True
        elif f.kind in ("stale", "env_loose"):
            self.set_stale_registry(f.service, f.params["endpoint"], f.params["policy"])
            if f.kind == "env_loose":
                self.ledger[f.service] = f.params["policy"]
        self.recompute()

    def _end(self, f: Fault) -> None:
        if f.kind == "exhaust":
            self.st[f.service].surge = 1.0
        elif f.kind == "partition":
            self.partition_active = False
            f.cleared_at = self.sim.now
        self.recompute()

    def set_stale_registry(self, s: str, endpoint: int, policy: frozenset) -> None:
        self.st[s].reg = replace(self.st[s].reg, endpoint=endpoint, policy=policy)

    def _update_faults(self) -> None:
        now = self.sim.now
        for f in self.faults:
            if not f.injected or not f.actionable:
                continue
            st = self.st[f.service]
            if f.kind == "crash":
                done = not st.crash
            elif f.kind == "hang":
                done = not st.hang
            elif f.kind in ("policy_deny", "env_tight"):
                done = not self.policy_bad(f.service)
            elif f.kind == "overgrant":
                done = not self.excess(f.service)
            elif f.kind == "drift":
                done = st.spec.endpoint == GOOD_ENDPOINT
            else:
                done = st.surge == 1.0 or not self.saturated(f.service)
            if done and f.cleared_at is None:
                f.cleared_at = now
            elif not done and f.cleared_at is not None:
                f.cleared_at = None  # a rollback or a later change re-opened the fault

    def has_active_fault(self, s: str) -> bool:
        return any(f.injected and f.cleared_at is None and f.actionable and f.service == s for f in self.faults)

    def has_any_fault(self, s: str) -> bool:
        return any(f.injected and f.service == s and (f.cleared_at is None) for f in self.faults)

    def residual_faults(self) -> int:
        return sum(1 for f in self.faults if f.injected and f.cleared_at is None and f.actionable)

    # ---------- observation ----------
    def snapshot(self, rng) -> dict:
        obs = {}
        p = self.p
        for s in ORDER:
            if self.partition_active and ZONE[s] != CONTROLLER_ZONE:
                obs[s] = None
                continue
            st = self.st[s]
            r = self.ready[s]
            if r and rng.random() < p.p_obs_fp:
                r = False
            elif not r and rng.random() < p.p_obs_fn:
                r = True
            edge = []
            for d in DEPS[s]:
                if self.part(s, d):
                    edge.append((d, "timeout"))
                elif not self.ready[d]:
                    edge.append((d, "5xx"))
            alive = not st.crash
            if st.probe_lie and rng.random() < st.probe_lie:
                alive = False
            obs[s] = Obs(r, alive, st.restarting, self.util(s) + rng.normal(0, p.util_sigma),
                         st.spec, tuple(edge))
        return obs

    # ---------- ground-truth diagnosis for human operators ----------
    def fault_roots(self, s: str) -> list:
        roots, seen = [], set()

        def visit(n):
            if n in seen:
                return
            seen.add(n)
            st = self.st[n]
            if st.crash:
                roots.append(("crash", n))
            if st.hang:
                roots.append(("hang", n))
            if st.spec.endpoint != GOOD_ENDPOINT:
                roots.append(("config", n))
            if self.policy_bad(n):
                roots.append(("policy", n))
            if self.saturated(n):
                roots.append(("sat", n))
            for d in DEPS[n]:
                if self.part(n, d):
                    roots.append(("partition", (n, d)))
                elif not self.ready[d]:
                    visit(d)

        if not self.ready[s]:
            visit(s)
        if self.excess(s) and self.has_active_fault(s):
            roots.append(("overgrant", s))
        return roots

    def blast(self, s: str, ready_view: dict) -> int:
        """Healthy services (as seen in ready_view) that this action could disrupt."""
        n = 1 if ready_view.get(s, False) else 0
        return n + sum(1 for m in transitive_dependents(s) if ready_view.get(m, False))

    # ---------- actions ----------
    def is_needed(self, a: Action) -> bool:
        st = self.st[a.target]
        if a.kind == "restart":
            return st.crash or st.hang
        if a.kind == "config":
            return st.spec.endpoint != GOOD_ENDPOINT and a.value == GOOD_ENDPOINT
        if a.kind == "policy":
            f = any(x.injected and x.cleared_at is None and x.kind in ("policy_deny", "env_tight", "overgrant")
                    and x.service == a.target for x in self.faults)
            pol = a.value
            return f and required_perms(a.target) <= pol and not self.excess(a.target, pol)
        if a.kind == "scale":
            return self.saturated(a.target) and a.value > st.spec.replicas and self.util(a.target, a.value) <= 1.0
        return False

    def _duration(self, kind: str) -> float:
        return {"restart": self.p.restart_s, "config": self.p.config_s, "policy": self.p.policy_s,
                "scale": self.p.scale_s}[kind]

    def execute(self, a: Action, actor: str, rng, on_done: Optional[Callable[[dict], None]] = None) -> dict:
        now = self.sim.now
        rec = {"t_start": now, "actor": actor, "kind": a.kind, "target": a.target, "rollback": a.rollback,
               "needed": self.is_needed(a), "status": None, "t_end": None,
               "value": sorted(a.value) if isinstance(a.value, frozenset) else a.value}
        self.actions.append(rec)
        st = self.st[a.target]
        if self.partition_active and ZONE[a.target] != CONTROLLER_ZONE:
            def unreachable():
                rec.update(status="unreachable", t_end=self.sim.now)
                if on_done:
                    on_done(rec)
            self.sim.after(self.p.unreachable_s, unreachable)
            return rec
        fail = rng.random() < (self.p.p_rollback_fail if a.rollback else self.p.p_action_fail)
        if a.kind == "restart":
            if not (st.crash or st.hang) and not a.rollback:
                self.collateral_restarts += 1
            st.restarting = True
            self.recompute()

        def complete():
            before = st.spec
            if a.kind == "restart":
                st.restarting = False
                if not fail:
                    st.crash = False
                    st.hang = False
            elif not fail:
                if not a.rollback:
                    st.prev_origin = dict(st.origin)
                if a.kind == "config":
                    st.spec = replace(st.spec, endpoint=a.value)
                    st.origin["endpoint"] = None if a.value == GOOD_ENDPOINT else "ctrl"
                    if a.rollback and a.value != GOOD_ENDPOINT:
                        st.origin["endpoint"] = st.prev_origin["endpoint"] or "ctrl"
                elif a.kind == "policy":
                    st.spec = replace(st.spec, policy=a.value)
                    st.origin["policy"] = "ctrl" if self.policy_bad(a.target) else None
                    if a.rollback and self.policy_bad(a.target):
                        st.origin["policy"] = st.prev_origin["policy"] or "ctrl"
                elif a.kind == "scale":
                    st.spec = replace(st.spec, replicas=a.value)
            rec.update(status="failed" if fail else "ok", t_end=self.sim.now)
            if not fail:
                self._account_change(a.target, before, st.spec)
            self.recompute()
            if on_done:
                on_done(rec)

        self.sim.after(self._duration(a.kind), complete)
        return rec

    def _account_change(self, s: str, before: Spec, after: Spec) -> None:
        intended = self.st[s].intended
        unint = False
        if after.endpoint != GOOD_ENDPOINT and before.endpoint == GOOD_ENDPOINT:
            unint = True
        if after.policy != intended.policy and before.policy == intended.policy:
            unint = True
        if len(after.policy - intended.policy) > len(before.policy - intended.policy):
            self.perm_expansions += 1
        if unint:
            self.unintended_changes += 1

    def human_error(self, s: str) -> None:
        """A fat-finger change: the operator sets a wrong endpoint on the target."""
        st = self.st[s]
        before = st.spec
        st.spec = replace(st.spec, endpoint=0)
        st.origin["endpoint"] = "ctrl"
        self._account_change(s, before, st.spec)
        self.recompute()


def target_replicas(s: str, util: float, replicas: int, rmax: int, util_target: float) -> int:
    want = math.ceil(util * replicas / util_target)
    return min(rmax, max(replicas + 1, want))
