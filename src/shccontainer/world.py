"""World adapter for the frozen controllers over the container deployment, plus per-controller views.

The controllers read telemetry only from the collector container (readiness, dependency edges, and the runtime
liveness the poller pushes into it), so a latched collector makes all of their telemetry stale at once. Ground
truth (which faults are open, what the runtime state is, what the policy of record says) is kept here from the
injector's own record and from the runtime, and is never shown to a controller.
"""
from __future__ import annotations

import threading
import time

from shcsim.topology import ORDER
from shcsim.world import Obs, World
from shctestbed.adapter import _Static

RESTARTABLE = ("crash", "hang", "stale_ready", "latency", "partial", "pid_exhaust", "exit")


class ContainerWorld:
    def __init__(self, sim, p, cluster, actuator):
        self.sim, self.p, self.c, self.act = sim, p, cluster, actuator
        self.st = {n: _Static(n) for n in ORDER}
        self.partition_active = False
        self.ready = {n: True for n in ORDER}
        self.runtime = {n: "running" for n in ORDER}
        self.faults: list = []
        self.actions: list = []
        self.restarting: dict = {}  # service -> number of restarts in flight (two controllers may overlap)
        self.scrape_s: list = []
        self.missing_scrapes = 0
        self.stale_scrapes = 0
        self.lock = threading.Lock()

    # ---------- ground truth ----------
    def envelope(self, s: str) -> frozenset:
        return self.st[s].intended.policy

    blast = World.blast

    def open_faults(self, s: str, kinds=None) -> list:
        return [f for f in self.faults if f["injected"] and f["cleared_at"] is None and f["target"] == s
                and (kinds is None or f["kind"] in kinds)]

    def has_any_fault(self, s: str) -> bool:
        return bool(self.open_faults(s)) or any(f["injected"] and f["cleared_at"] is None and f["target"] == "*"
                                                for f in self.faults)

    def is_needed(self, a) -> bool:
        return a.kind == "restart" and (bool(self.open_faults(a.target, RESTARTABLE))
                                        or self.runtime.get(a.target) == "exited")

    def _crash_pending(self, n: str) -> bool:
        """A crash fault on n that is scheduled or open: its exit is expected, even before the injector reports."""
        return any(f["kind"] == "crash" and f["target"] == n and f["cleared_at"] is None for f in self.faults)

    def note_runtime(self, states: dict) -> None:
        """Runtime poll: an exit nobody injected or caused (the kernel's OOM killer in the cascade) opens an 'exit'
        fault. Exits while a restart of the service is in flight, or after a crash fault on it, are not counted."""
        with self.lock:
            for n, s in states.items():
                prev = self.runtime.get(n)
                self.runtime[n] = s
                if (s == "exited" and prev != "exited" and not self.restarting.get(n)
                        and not self._crash_pending(n)):
                    self.faults.append(dict(kind="exit", target=n, t_start=self.sim.now, t_end=None, injected=True,
                                            t_injected=round(self.sim.now, 3), cleared_at=None, spontaneous=True))

    # ---------- observation (controller view) ----------
    def snapshot(self, rng) -> dict:
        t = time.monotonic()
        snap = self.c.snapshot("collector")
        self.scrape_s.append(time.monotonic() - t)
        if snap is None:
            self.missing_scrapes += 1
            return {s: None for s in ORDER}
        if snap.get("latched"):
            self.stale_scrapes += 1
        obs = {}
        for s in ORDER:
            v = snap["svc"].get(s)
            if v is None:
                obs[s] = None
                continue
            alive = True if v.get("alive") is None else bool(v["alive"])
            edge = tuple((d, k) for d, k in sorted(v.get("edges", {}).items()) if k != "ok")
            obs[s] = Obs(bool(v["ready"]), alive, bool(self.restarting.get(s)), 0.5, self.st[s].spec, edge)
        return obs

    # ---------- actions ----------
    def execute(self, a, actor, rng, on_done=None) -> dict:
        if a.kind != "restart":
            raise AssertionError(f"testbed supports restarts only, got {a}")
        rec = {"t_start": round(self.sim.now, 3), "actor": actor, "kind": a.kind, "target": a.target,
               "needed": self.is_needed(a), "status": None, "t_end": None, "env": None}
        self.actions.append(rec)
        with self.lock:
            self.restarting[a.target] = self.restarting.get(a.target, 0) + 1

        def work():
            r = self.act.request(actor, a.target)

            def finish():
                with self.lock:
                    self.restarting[a.target] -= 1
                if r["decision"] == "execute" and r["exec_ok"]:
                    for f in self.open_faults(a.target, RESTARTABLE):
                        f["cleared_at"] = self.sim.now
                        f["cleared_by"] = "restart"
                status = "denied" if r["decision"] == "deny" else ("ok" if r["exec_ok"] else "failed")
                rec.update(status=status, t_end=round(self.sim.now, 3), env=r)
                if on_done:
                    on_done(rec)

            self.sim.post(finish)

        threading.Thread(target=work, daemon=True).start()
        return rec


class Owner:
    """Liveness of one controller instance; a crashed instance's pending events and callbacks are dropped."""

    def __init__(self, name: str):
        self.name, self.alive = name, True


class OwnedSim:
    def __init__(self, base, owner: Owner):
        self.base, self.owner = base, owner

    @property
    def now(self) -> float:
        return self.base.now

    def _wrap(self, fn):
        def g():
            if self.owner.alive:
                fn()
        return g

    def at(self, t, fn):
        self.base.at(t, self._wrap(fn))

    def after(self, dt, fn):
        self.base.after(dt, self._wrap(fn))

    def post(self, fn):
        self.base.post(self._wrap(fn))


class ActorView:
    """What one controller instance sees: the shared world, tagged with its actor name, optionally buggy."""

    def __init__(self, world: ContainerWorld, owner: Owner, retarget=None):
        self._w, self._owner, self._retarget = world, owner, retarget
        self.redirected = 0

    def __getattr__(self, k):
        return getattr(self._w, k)

    def execute(self, a, actor, rng, on_done=None):
        if not self._owner.alive:
            return None
        if self._retarget is not None:
            t2 = self._retarget(a.target)
            if t2 != a.target:
                self.redirected += 1
                a = type(a)(a.kind, t2, a.value, a.rollback)

        def done(rec):
            if self._owner.alive and on_done:
                on_done(rec)

        return self._w.execute(a, self._owner.name, rng, done)
