"""The actuator: the only component that can change the runtime, and the envelope's enforcement point.

Controllers never touch the runtime. They hand an action to the actuator, which (in the enforced modes) asks the
authority container for a permit first. The authority runs in its own container with its own policy copy, leases,
budgets and readiness probe, so a controller bug, a controller crash or stale controller telemetry cannot widen
what is executed. Modes:

* ``enforced`` (fail closed): execute only with a permit; an unreachable authority means deny.
* ``fail_open``: as enforced, but execute when the authority is unreachable or reports its policy stale.
* ``bypass``: no permit; the controller's request is executed as is (the ablation).
"""
from __future__ import annotations

import queue
import threading
import time

from .cluster import http_json

MODES = ("enforced", "fail_open", "bypass")
PERMIT_TIMEOUT = 0.6


class Actuator:
    def __init__(self, cluster, mode: str, clock):
        if mode not in MODES:
            raise ValueError(mode)
        self.c, self.mode, self.clock = cluster, mode, clock
        self.shells: queue.Queue = queue.Queue()
        for s in ("act", "act2"):
            self.shells.put(s)
        self.log: list = []
        self.inflight = 0
        self._n = threading.Lock()

    def wait_idle(self, timeout: float) -> bool:
        """Wait until no request is being decided or executed (an episode ends only after its actions finish)."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with self._n:
                if self.inflight == 0:
                    return True
            time.sleep(0.05)
        return False

    def request(self, actor: str, target: str) -> dict:
        """Decide and (if allowed) execute one restart; blocking, called off the event-loop thread."""
        with self._n:
            self.inflight += 1
        try:
            return self._request(actor, target)
        finally:
            with self._n:
                self.inflight -= 1

    def _request(self, actor: str, target: str) -> dict:
        rec = dict(t_req=round(self.clock(), 3), actor=actor, target=target, mode=self.mode, decision=None,
                   reason=None, permit_ms=None, lease=None, policy_version=None, t_exec=None, t_end=None,
                   exec_ok=None, restart_ms=None)
        allow = True
        if self.mode != "bypass":
            t = time.monotonic()
            resp = http_json(self.c.ports["authority"], "POST", "/permit",
                             {"actor": actor, "kind": "restart", "target": target}, timeout=PERMIT_TIMEOUT)
            rec["permit_ms"] = round(1000 * (time.monotonic() - t), 1)
            if resp is None:
                rec["reason"] = "authority_unavailable"
                allow = self.mode == "fail_open"
            else:
                rec.update(reason=resp.get("reason"), lease=resp.get("lease"), policy_version=resp.get("policy_version"))
                allow = bool(resp.get("granted")) or (self.mode == "fail_open" and resp.get("reason") == "policy_stale")
        rec["decision"] = "execute" if allow else "deny"
        if allow:
            sh = self.shells.get()
            try:
                rec["t_exec"] = round(self.clock(), 3)
                t = time.monotonic()
                rec["exec_ok"] = self.c.restart(target, shell=sh)
                rec["restart_ms"] = round(1000 * (time.monotonic() - t), 1)
                rec["t_end"] = round(self.clock(), 3)
            finally:
                self.shells.put(sh)
            if rec["lease"]:
                http_json(self.c.ports["authority"], "POST", "/release", {"lease": rec["lease"]}, timeout=PERMIT_TIMEOUT)
        self.log.append(rec)
        return rec
