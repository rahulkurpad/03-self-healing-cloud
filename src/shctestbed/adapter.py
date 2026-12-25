"""Adapter that gives the frozen shcsim controllers a World backed by real processes.

Only the attributes the selected controllers and the Recorder read are provided. Specifications never change in
the testbed (no config, policy or scale faults), so the only action a controller can choose is a restart.
"""
from __future__ import annotations

import threading
import time

from shcsim.controllers import Base
from shcsim.topology import BASE_REPLICAS, GOOD_ENDPOINT, ORDER, intended_policy
from shcsim.world import Obs, Registry, Spec, World

RESTARTABLE = ("crash", "hang", "stale_ready")


class _Static:
    def __init__(self, name: str):
        pol = intended_policy(name)
        r = BASE_REPLICAS[name]
        self.spec = Spec(r, GOOD_ENDPOINT, pol)
        self.intended = self.spec
        self.reg = Registry(GOOD_ENDPOINT, pol, r, 2 * r)


class RealWorld:
    def __init__(self, sim, p, cluster):
        self.sim, self.p, self.c = sim, p, cluster
        self.st = {n: _Static(n) for n in ORDER}
        self.partition_active = False
        self.ready = {n: True for n in ORDER}
        self.faults: list = []
        self.actions: list = []
        self.restarting: set = set()
        self.false_restarts = 0
        self.scrape_s: list = []

    # ---------- ground truth (from the injector's own record) ----------
    def envelope(self, s: str) -> frozenset:
        return self.st[s].intended.policy

    blast = World.blast

    def _active(self, s: str, kinds=None) -> bool:
        return any(f["injected"] and f["cleared_at"] is None and f["target"] == s and (kinds is None or f["kind"] in kinds)
                   for f in self.faults)

    def has_any_fault(self, s: str) -> bool:
        return self._active(s)

    def is_needed(self, a) -> bool:
        return a.kind == "restart" and self._active(a.target, RESTARTABLE)

    # ---------- observation ----------
    def snapshot(self, rng) -> dict:
        t = time.monotonic()
        res = self.c.probe_all()
        self.scrape_s.append(time.monotonic() - t)
        obs = {}
        for s in ORDER:
            ready, edges = res[s]
            edge = tuple((d, k) for d, k in sorted(edges.items()) if k != "ok")
            obs[s] = Obs(ready, self.c.alive(s), s in self.restarting, 0.5, self.st[s].spec, edge)
        return obs

    # ---------- actions ----------
    def execute(self, a, actor, rng, on_done=None) -> dict:
        if a.kind != "restart":
            raise AssertionError(f"testbed supports restarts only, got {a}")
        needed = self.is_needed(a)
        rec = {"t_start": self.sim.now, "actor": actor, "kind": a.kind, "target": a.target, "rollback": a.rollback,
               "needed": needed, "status": None, "t_end": None, "value": None, "wall_s": None}
        self.actions.append(rec)
        if not needed:
            self.false_restarts += 1
        self.restarting.add(a.target)

        def work():
            t = time.monotonic()
            ok = self.c.restart(a.target)
            dur = time.monotonic() - t

            def finish():
                self.restarting.discard(a.target)
                if ok:
                    for f in self.faults:
                        open_fault = f["injected"] and f["cleared_at"] is None
                        if f["target"] == a.target and f["kind"] in RESTARTABLE and open_fault:
                            f["cleared_at"] = self.sim.now
                rec.update(status="ok" if ok else "failed", t_end=self.sim.now, wall_s=dur)
                if on_done:
                    on_done(rec)

            self.sim.post(finish)

        threading.Thread(target=work, daemon=True).start()
        return rec


class StubOnCall:
    """No human in the testbed. Escalations are recorded only; every approval is granted after a fixed delay."""

    def __init__(self, sim, latency: float):
        self.sim, self.latency = sim, latency
        self.tickets = 0
        self.escalated: list = []
        self.approvals_requested = 0
        self.approvals_granted = 0
        self.approval_wait = 0.0

    def request_approval(self, correct: bool, cb) -> None:
        self.approvals_requested += 1
        self.approval_wait += self.latency

        def decide():
            self.approvals_granted += 1
            cb(True)

        self.sim.after(self.latency, decide)

    def submit(self, service: str, source: str, deep: bool = False) -> None:
        self.tickets += 1
        self.escalated.append((round(self.sim.now, 3), service, source))


class NoAction(Base):
    """Reference: observes and never acts, so each fault's own course is measured on the same processes."""
    name = "none"

    def on_obs(self, t, snap):
        pass
