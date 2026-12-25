"""Stochastic human operator and approver models (assumption-driven, see README)."""
from __future__ import annotations

import math
from collections import deque

from .config import Params
from .sim import Sim
from .topology import BASE_REPLICAS, GOOD_ENDPOINT, intended_policy
from .world import Action, World


class OnCall:
    """One serial responder. Tickets come from alerts (manual) or escalations (declarative)."""

    def __init__(self, sim: Sim, world: World, p: Params, rng):
        self.sim, self.w, self.p, self.rng = sim, world, p, rng
        self.q: deque = deque()
        self.busy = False
        self.tickets = 0
        self.approvals_requested = 0
        self.approvals_granted = 0
        self.approval_wait = 0.0
        self.suppressed_partition = set()

    def ln(self, median: float, sigma: float) -> float:
        return median * self.p.human_scale * math.exp(sigma * self.p.sigma_scale * self.rng.normal())

    # ---- approvals (parallel approver, not queued behind the on-call) ----
    def request_approval(self, correct: bool, cb) -> None:
        self.approvals_requested += 1
        z = self.p.approval_sigma * self.p.sigma_scale * self.rng.normal()
        lat = self.p.approval_median * self.p.approval_scale * math.exp(z)
        pa = self.p.p_approve_correct if correct else self.p.p_approve_harmful
        ok = self.rng.random() < pa
        self.approval_wait += lat

        def decide():
            nonlocal ok
            if ok:
                self.approvals_granted += 1
            cb(ok)

        self.sim.after(lat, decide)

    # ---- tickets ----
    def submit(self, service: str, source: str, deep: bool = False) -> None:
        if any(t["service"] == service for t in self.q):
            return
        self.q.append({"service": service, "source": source, "deep": deep})
        self.tickets += 1
        self._kick()

    def _valid(self, tk) -> bool:
        s = tk["service"]
        if tk["source"] == "escalation":
            return True  # a paged escalation is always examined; the decision step finds no work if none remains
        if tk["source"] == "audit":
            return self.w.has_active_fault(s)
        return (not self.w.ready[s]) or self.w.has_active_fault(s)

    def _kick(self) -> None:
        if self.busy:
            return
        while self.q:
            tk = self.q.popleft()
            if self._valid(tk):
                self.busy = True
                self.sim.after(self.ln(self.p.ack_median, self.p.ack_sigma), lambda tk=tk: self._diagnose(tk))
                return

    def _finish(self) -> None:
        self.busy = False
        self._kick()

    def _diagnose(self, tk) -> None:
        self.sim.after(self.ln(self.p.diag_median, self.p.diag_sigma), lambda: self._decide(tk))

    def _decide(self, tk) -> None:
        s = tk["service"]
        roots = self.w.fault_roots(s)
        if not roots:
            return self._finish()
        kinds = {r[0] for r in roots}
        if kinds == {"partition"}:
            if self.rng.random() < self.p.p_recognize_partition:
                return self._finish()
            return self._run([Action("restart", s)], tk, wrong=True)
        nodes = {r[1] for r in roots if r[0] != "partition"}
        if s not in nodes and not tk["deep"] and self.rng.random() > self.p.p_root_first:
            tk["deep"] = True
            if self.rng.random() < self.p.p_wrong_action:
                return self._run([Action("restart", s)], tk, wrong=True, then_diagnose=True)
            return self._diagnose(tk)
        acts = []
        for kind, n in [r for r in roots if r[0] != "partition"]:
            if kind in ("crash", "hang"):
                acts.append(Action("restart", n))
            elif kind == "config":
                acts.append(Action("config", n, GOOD_ENDPOINT))
            elif kind in ("policy", "overgrant"):
                acts.append(Action("policy", n, intended_policy(n)))
            elif kind == "sat":
                st = self.w.st[n]
                need = math.ceil(0.5 * st.surge * BASE_REPLICAS[n] / self.p.util_target)
                acts.append(Action("scale", n, min(st.reg.rmax, max(st.spec.replicas + 1, need))))
        self._run(acts, tk)

    def _run(self, acts, tk, wrong: bool = False, then_diagnose: bool = False, retries: int = 0) -> None:
        if not acts:
            return self._finish()
        a = acts[0]

        def go():
            if not wrong and not self.w.is_needed(a):
                return self._run(acts[1:], tk)

            def done(rec):
                if rec["status"] != "ok" and not wrong and retries < 3:
                    return self._run(acts, tk, retries=retries + 1)
                if self.rng.random() < self.p.p_human_error and rec["status"] == "ok":
                    self.w.human_error(a.target)
                if then_diagnose:
                    return self._diagnose(tk)
                self._run(acts[1:], tk)

            self.w.execute(a, "human", self.rng, done)

        self.sim.after(self.ln(self.p.fix_median, self.p.fix_sigma), go)
