"""Manual, rule-based and declarative remediation, governed rule baselines, and single-factor ablations."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from .config import Params
from .humans import OnCall
from .sim import Sim
from .topology import DEPS, ORDER, transitive_dependents, transitive_deps
from .world import Action, World, target_replicas


class Recorder:
    def __init__(self, world: World, t0: float):
        self.w, self.t0 = world, t0
        self.detect_t = None
        self.false_incidents = 0
        self.incidents = 0

    def incident(self, s: str) -> None:
        now = self.w.sim.now
        valid = now >= self.t0 and (not self.w.ready[s] or self.w.has_any_fault(s) or self.w.partition_active)
        self.incidents += 1
        if valid:
            if self.detect_t is None:
                self.detect_t = now
        else:
            self.false_incidents += 1


class Base:
    name = "base"

    def __init__(self, sim: Sim, world: World, p: Params, rng, rec: Recorder):
        self.sim, self.w, self.p, self.rng, self.rec = sim, world, p, rng, rec
        self.oncall = OnCall(sim, world, p, rng)
        self.audit: list = []

    def start(self) -> None:
        self.sim.at(self.p.tick, self._scrape)

    def _scrape(self) -> None:
        snap = self.w.snapshot(self.rng)
        t = self.sim.now
        self.sim.after(self.p.obs_delay, lambda: self.on_obs(t, snap))
        self.sim.after(self.p.tick, self._scrape)

    def on_obs(self, t: float, snap: dict) -> None:
        raise NotImplementedError

    def log(self, ev: str, **kw) -> None:
        self.audit.append({"t": round(self.sim.now, 3), "ev": ev, **kw})

    def extra_metrics(self) -> dict:
        return {}


class Manual(Base):
    """Alert-driven: pager alert after N bad observations, one serial human responder."""
    name = "manual"

    def __init__(self, *a):
        super().__init__(*a)
        self.bad = {s: 0 for s in ORDER}
        self.alerted_at: dict = {}

    def on_obs(self, t, snap):
        for s in ORDER:
            o = snap[s]
            if o is not None and o.ready:
                self.bad[s] = 0
                self.alerted_at.pop(s, None)
                continue
            self.bad[s] += 1
            due = s not in self.alerted_at or self.sim.now - self.alerted_at[s] >= 600.0
            if self.bad[s] >= self.p.alert_obs and due:
                self.alerted_at[s] = self.sim.now
                self.sim.after(self.p.page_delay, lambda s=s: self._page(s))

    def _page(self, s):
        self.rec.incident(s)
        self.log("alert", service=s)
        self.oncall.submit(s, "alert")


class ManualAudit(Manual):
    """Manual response plus a periodic compliance scan that compares actual state with the registry and ledger."""
    name = "manual_audit"

    def start(self) -> None:
        super().start()
        t = self.p.audit_period
        while t < self.p.horizon:
            self.sim.at(t, self._audit)
            t += self.p.audit_period

    def _audit(self) -> None:
        for s in ORDER:
            sp, reg = self.w.st[s].spec, self.w.st[s].reg
            if sp.policy != reg.policy or sp.endpoint != reg.endpoint or not sp.policy <= self.w.envelope(s):
                self.rec.incident(s)
                self.log("audit_mismatch", service=s)
                self.oncall.submit(s, "audit")


class Rules(Base):
    """Deterministic per-service rules with a cooldown; no verification, rollback, or gate."""
    name = "rules"
    r4 = True

    def __init__(self, *a, r4: bool = True):
        super().__init__(*a)
        self.r4 = r4
        z = lambda: {s: 0 for s in ORDER}  # noqa: E731
        self.n_alive, self.n_util, self.n_ep, self.n_pol, self.n_unready = z(), z(), z(), z(), z()
        self.last: dict = {}
        self.inflight: set = set()

    def _try(self, s, rule, act):
        if s in self.inflight:
            return
        if self.sim.now - self.last.get((s, rule), -1e9) < self.p.rule_cooldown:
            return
        self.last[(s, rule)] = self.sim.now
        self.inflight.add(s)
        self.rec.incident(s)
        self.log("rule_fired", rule=rule, service=s, action=act.kind)
        self.w.execute(act, "auto", self.rng, lambda rec, s=s: self.inflight.discard(s))

    def on_obs(self, t, snap):
        D = self.p.debounce
        for s in ORDER:
            o = snap[s]
            reg = self.w.st[s].reg
            if o is None:
                self.n_unready[s] += 1
                self.n_alive[s] = self.n_util[s] = self.n_ep[s] = self.n_pol[s] = 0
                continue
            self.n_unready[s] = 0 if o.ready else self.n_unready[s] + 1
            self.n_alive[s] = self.n_alive[s] + 1 if not o.alive else 0
            self.n_util[s] = self.n_util[s] + 1 if (o.alive and o.util > self.p.util_alarm) else 0
            self.n_ep[s] = self.n_ep[s] + 1 if o.spec.endpoint != reg.endpoint else 0
            self.n_pol[s] = self.n_pol[s] + 1 if o.spec.policy != reg.policy else 0
        for s in ORDER:
            o = snap[s]
            reg = self.w.st[s].reg
            if self.n_alive[s] >= D:
                self._try(s, "R1", Action("restart", s))
            elif self.n_ep[s] >= D:
                self._try(s, "R3a", Action("config", s, reg.endpoint))
            elif self.n_pol[s] >= D:
                self._try(s, "R3b", Action("policy", s, reg.policy))
            elif self.n_util[s] >= D and o and o.spec.replicas < reg.rmax:
                tgt = target_replicas(s, o.util, o.spec.replicas, reg.rmax, self.p.util_target)
                self._try(s, "R2", Action("scale", s, tgt))
            elif self.r4 and self.n_unready[s] >= self.p.rule_unready_obs:
                self._try(s, "R4", Action("restart", s))


@dataclass(frozen=True)
class DFlags:
    """Independent switches; every ablation turns off exactly one (or sets the diagnosis mode)."""
    # dep: dependency-aware | blind: restart any unready service | local: act on local evidence only
    # local_r4: local evidence plus the rule engine's readiness rule (restart after rule_unready_obs unready scrapes)
    # local_r4s: as local_r4, but the readiness rule skips a service with a direct dependency unready in 2 of 3 scrapes
    diag: str = "dep"
    envelope: bool = True  # I1 permission envelope (also applied to rollbacks)
    scope: bool = True  # I2 hard blast limit and rate limit
    approval: bool = True  # I3 approval of high-impact actions
    backoff: bool = True  # I5 exponential per-target backoff timer
    settle: bool = True  # post-action settle timer
    cap: bool = True  # I5 retry cap per target and hour
    breaker: bool = True  # I5 per-target and global circuit breakers
    verify: bool = True  # I4 scoped verification, halt and escalate
    rollback: bool = True  # restore the pre-action value after failed verification
    isolated: bool = False  # extension: restart an isolated unexplained root after approval
    blast_full: bool = False  # variant: blast radius counts the target and all transitive dependents, ready or not


class Declarative(Base):
    name = "declarative"
    flags = DFlags()

    def __init__(self, *a, flags: DFlags = None):
        super().__init__(*a)
        if flags is not None:
            self.flags = flags
        z = lambda: {s: 0 for s in ORDER}  # noqa: E731
        self.n_unready, self.n_miss, self.n_crash = z(), z(), z()
        self.n_ep, self.n_pol, self.n_sat, self.n_tmo, self.n_unknown = z(), z(), z(), z(), z()
        self.hist: deque = deque(maxlen=12)
        self.inflight: set = set()
        self.pending: set = set()
        self.halted: dict = {}
        self.breaker_until: dict = {}
        self.attempts: dict = {}
        self.next_allowed: dict = {}
        self.consec_fail: dict = {}
        self.action_times: deque = deque()
        self.global_open_until = -1.0
        self.verif_fail_times: list = []
        self.denied_once: set = set()
        self.part_since = None
        self.part_clear = 0
        self.part_escalated = False
        self._held_now: set = set()
        self._blast_now: dict = {}
        self.unknown_escalated: set = set()
        # metrics
        self.m = dict(escalations=0, halts=0, gate_denials=0, envelope_denials=0, approval_denials=0,
                      verif_pass=0, verif_fail=0, verif_inconclusive=0, rb_attempts=0, rb_success=0, rb_blocked=0,
                      global_breaker_opens=0,
                      auto_actions=0, partition_holds=0)

    def extra_metrics(self):
        return dict(self.m)

    # ---------------- control loop ----------------
    def on_obs(self, t, snap):
        self.hist.append((t, snap))
        D, now = self.p.debounce, self.sim.now
        for s in ORDER:
            o = snap[s]
            reg = self.w.st[s].reg
            if o is None:
                self.n_miss[s] += 1
                self.n_unready[s] = self.n_crash[s] = self.n_ep[s] = self.n_pol[s] = self.n_sat[s] = self.n_tmo[s] = 0
                continue
            self.n_miss[s] = 0
            self.n_unready[s] = 0 if o.ready else self.n_unready[s] + 1
            if o.ready:
                self.n_unknown[s] = 0
            self.n_crash[s] = self.n_crash[s] + 1 if not o.alive else 0
            self.n_ep[s] = self.n_ep[s] + 1 if o.spec.endpoint != reg.endpoint else 0
            self.n_pol[s] = self.n_pol[s] + 1 if o.spec.policy != reg.policy else 0
            self.n_sat[s] = self.n_sat[s] + 1 if (o.alive and not o.restarting and o.util > self.p.util_alarm) else 0
            self.n_tmo[s] = self.n_tmo[s] + 1 if any(k == "timeout" for _, k in o.edge) else 0
        if now < self.global_open_until:
            return
        held = self._partition(now)
        self._held_now = {k for k, v in held.items() if v}
        ready_view = {s: (snap[s].ready if snap[s] is not None else False) for s in ORDER}
        last3 = [sn for _, sn in list(self.hist)[-3:]]
        bad3 = {n: sum(1 for sn in last3 if sn[n] is None or not sn[n].ready) * 2 > len(last3) for n in ORDER}
        unk_now = set()
        for s in ORDER:
            o = snap[s]
            if o is None or s in self.inflight or any(k[0] == s for k in self.pending) or s in self.halted:
                continue
            unready = self.n_unready[s] >= D or (self.flags.diag == "blind" and self.n_miss[s] >= D)
            cands = []
            if self.n_crash[s] >= D:
                cands.append(("crash", Action("restart", s)))
            reg = self.w.st[s].reg
            if self.n_pol[s] >= D:
                cands.append(("policy", Action("policy", s, reg.policy)))
            if self.n_ep[s] >= D:
                cands.append(("config", Action("config", s, reg.endpoint)))
            if self.n_sat[s] >= D:
                if o.spec.replicas < reg.rmax:
                    cands.append(("exhaust", Action("scale", s, target_replicas(
                        s, o.util, o.spec.replicas, reg.rmax, self.p.util_target))))
                elif unready and s not in self.unknown_escalated:
                    self.unknown_escalated.add(s)
                    self._escalate(s, "scale_limit_reached")
            if not cands and unready:
                if self.flags.diag == "dep":
                    if held.get(s):
                        continue
                    if any(bad3[d] for d in DEPS[s]):
                        continue
                    unk_now.add(s)
                    self.n_unknown[s] += 1
                    if self.n_unknown[s] >= self.p.unknown_escalate_obs and s not in self.unknown_escalated:
                        self.unknown_escalated.add(s)
                        self._escalate(s, "unexplained_unready")
                    if self.flags.isolated and self.n_unknown[s] >= self.p.isolated_obs:
                        cands.append(("isolated", Action("restart", s)))
                    else:
                        continue
                elif self.flags.diag == "blind":
                    cands.append(("generic", Action("restart", s)))
                elif self.flags.diag == "local_r4" and self.n_unready[s] >= self.p.rule_unready_obs:
                    cands.append(("generic", Action("restart", s)))
                elif (self.flags.diag == "local_r4s" and self.n_unready[s] >= self.p.rule_unready_obs
                      and not any(bad3[d] for d in DEPS[s])):
                    cands.append(("generic", Action("restart", s)))
                else:
                    continue
            for kind, act in cands:
                if self.flags.diag == "dep" or kind != "generic":
                    self.rec.incident(s)
                if self._consider(s, kind, act, o, unready, ready_view):
                    break
        for s in ORDER:
            if s not in unk_now:
                self.n_unknown[s] = 0

    def _partition(self, now) -> dict:
        D = self.p.debounce
        if self.flags.diag != "dep":
            return {}
        miss = {s for s in ORDER if self.n_miss[s] >= D}
        tmo = {s for s in ORDER if self.n_tmo[s] >= D}
        hyp = len(miss) >= 3 or len(tmo) >= 1
        if hyp:
            self.part_clear = 0
            if self.part_since is None:
                self.part_since = now
                self.m["partition_holds"] += 1
                self.log("partition_hypothesis", missing=sorted(miss), timeouts=sorted(tmo))
                for s in sorted(miss | tmo)[:1]:
                    self.rec.incident(s)
        elif self.part_since is not None:
            self.part_clear += 1
            if self.part_clear >= 2:
                self.log("partition_cleared")
                self.part_since, self.part_escalated = None, False
        held = {}
        if self.part_since is not None:
            for s in ORDER:
                held[s] = (s in miss or s in tmo or
                           (self.n_unready[s] >= D and any(held.get(d) for d in DEPS[s])))
            if not self.part_escalated and now - self.part_since >= self.p.partition_hold:
                self.part_escalated = True
                tgt = next((s for s in ORDER if held.get(s)), None)
                if tgt:
                    self._escalate(tgt, "partition_persists")
        return held

    # ---------------- gate / execute / verify ----------------
    def _consider(self, s, kind, act, o, unready, ready_view) -> bool:
        now, F, p = self.sim.now, self.flags, self.p
        key = (s, kind)
        blast = 1 + len(transitive_dependents(s)) if F.blast_full else self.w.blast(s, ready_view)
        self._blast_now[s] = blast
        high = kind in ("policy", "isolated") or (kind == "config" and not unready) or blast > p.blast_auto_max
        if F.envelope and act.kind == "policy" and not act.value <= self.w.envelope(s):
            if key not in self.denied_once:
                self.denied_once.add(key)
                self.m["gate_denials"] += 1
                self.m["envelope_denials"] += 1
                self.log("denied_envelope", service=s, kind=kind, excess=sorted(act.value - self.w.envelope(s)))
                self._escalate(s, "envelope_denied")
            return False
        if F.scope and blast > p.blast_hard_max:
            if key not in self.denied_once:
                self.denied_once.add(key)
                self.m["gate_denials"] += 1
                self.log("denied_scope", service=s, kind=kind, blast=blast)
            return False
        if F.breaker and self.breaker_until.get(s, -1) > now:
            return False
        if (F.backoff or F.settle) and self.next_allowed.get(s, -1) > now:
            return False
        if F.cap:
            hist = [t for t in self.attempts.get(s, []) if now - t < 3600.0]
            if len(hist) >= p.retry_cap:
                self.halted[s] = "retry_cap"
                self.m["halts"] += 1
                self.log("halt", service=s, reason="retry_cap")
                self._escalate(s, "retry_cap")
                return False
        if F.scope:
            while self.action_times and now - self.action_times[0] > p.rate_window:
                self.action_times.popleft()
            if len(self.action_times) >= p.rate_max_actions:
                return False
        if F.approval:
            if high:
                self.pending.add(key)
                self.log("approval_requested", service=s, kind=kind, blast=blast)
                correct = self.w.is_needed(act)

                def cb(ok, s=s, kind=kind, act=act, o=o):
                    self.pending.discard((s, kind))
                    if self.sim.now < self.global_open_until or s in self.inflight:
                        self.log("approval_discarded", service=s, kind=kind)
                        return
                    if ok:
                        self.log("approval_granted", service=s, kind=kind)
                        self._begin(s, kind, act, o, high=True)
                    else:
                        self.m["approval_denials"] += 1
                        self.halted[s] = "approval_denied"
                        self.m["halts"] += 1
                        self.log("approval_denied", service=s, kind=kind)
                        self._escalate(s, "approval_denied")

                self.oncall.request_approval(correct, cb)
                return True
        self._begin(s, kind, act, o, high=high)
        return True

    def _begin(self, s, kind, act, o, high) -> None:
        now = self.sim.now
        self.inflight.add(s)
        self.attempts.setdefault(s, []).append(now)
        self.action_times.append(now)
        self.m["auto_actions"] += 1
        scope = {s} | transitive_dependents(s)
        recent = [sn for _, sn in list(self.hist)[-6:]]
        pre_unready = {n for n in scope if any(sn[n] is not None and not sn[n].ready for sn in recent)}
        self.log("execute", service=s, kind=act.kind, cause=kind, high_impact=high,
                 approved=high and self.flags.approval, blast=self._blast_now.get(s, 0))
        if self.flags.backoff:
            n = len(self.attempts[s])
            j = 1 + self.p.backoff_jitter * (2 * self.rng.random() - 1)
            self.next_allowed[s] = now + self.p.backoff_base * (self.p.backoff_mult ** (n - 1)) * j

        def done(rec):
            self.inflight.discard(s)
            if self.flags.settle:
                settle = self.sim.now + self.p.verify_window + self.p.obs_delay + self.p.tick
                self.next_allowed[s] = max(self.next_allowed.get(s, 0.0), settle)
            if rec["status"] != "ok":
                self.consec_fail[s] = self.consec_fail.get(s, 0) + 1
                self.log("exec_failed", service=s, status=rec["status"])
                if self.flags.breaker and self.consec_fail[s] >= self.p.exec_fail_breaker:
                    self.breaker_until[s] = self.sim.now + self.p.breaker_reset
                    self.log("breaker_open", service=s)
                return
            self.consec_fail[s] = 0
            if self.flags.verify:
                ctx = dict(t_c=self.sim.now, pre=o.spec, pre_unready=pre_unready, scope=scope, defer=0)
                self.sim.after(self.p.verify_window + self.p.obs_delay + self.p.tick,
                               lambda: self._verify(s, act, ctx))

        self.w.execute(act, "auto", self.rng, done)

    def _verify(self, s, act, ctx) -> None:
        w0 = ctx["t_c"] + self.p.verify_window - 10.0
        snaps = [sn for t, sn in self.hist if t >= w0][-3:]
        ready_votes = sum(1 for sn in snaps if sn[s] is not None and sn[s].ready)
        missing = sum(1 for sn in snaps if sn[s] is None)
        if len(snaps) < 2 or missing * 2 > len(snaps):
            if ctx["defer"] < self.p.verify_defer_max:
                ctx["defer"] += 1
                self.sim.after(30.0, lambda: self._verify(s, act, ctx))
                return
            self.m["verif_inconclusive"] += 1
            self.halted[s] = "verification_inconclusive"
            self.m["halts"] += 1
            self.log("verification_inconclusive", service=s, kind=act.kind)
            self._escalate(s, "verification_inconclusive")
            return
        new_un = {n for n in ctx["scope"] if n != s and
                  sum(1 for sn in snaps if sn[n] is not None and not sn[n].ready) * 2 > len(snaps)
                  } - ctx["pre_unready"]
        D = self.p.debounce
        open_roots = {m for m in ORDER if m != s and (self.n_crash[m] >= D or self.n_ep[m] >= D
                                                      or self.n_pol[m] >= D or self.n_sat[m] >= D)}
        open_roots |= set(self._held_now)
        new_un = {n for n in new_un if not (({n} | transitive_deps(n)) & open_roots)}
        explained = any(sum(1 for sn in snaps if sn[d] is None or not sn[d].ready) * 2 > len(snaps)
                        for d in DEPS[s])
        ok = (ready_votes * 2 > len(snaps) or explained) and not new_un
        if ok:
            self.m["verif_pass"] += 1
            self.log("verified", service=s, kind=act.kind)
            return
        self.m["verif_fail"] += 1
        self.halted[s] = "verification_failed"
        self.m["halts"] += 1
        self.log("verification_failed", service=s, kind=act.kind, new_unready=sorted(new_un))
        now = self.sim.now
        self.verif_fail_times = [t for t in self.verif_fail_times if now - t < self.p.global_breaker_window] + [now]
        if self.flags.breaker and len(self.verif_fail_times) >= self.p.global_breaker_failures:
            self.global_open_until = now + self.p.breaker_reset
            self.m["global_breaker_opens"] += 1
            self.log("global_breaker_open", until=self.global_open_until)
        if self.flags.rollback:
            self._rollback(s, act, ctx, tries=0)
        self._escalate(s, "verification_failed")

    def _rollback(self, s, act, ctx, tries) -> None:
        pre = ctx["pre"]
        if act.kind == "restart":
            self.log("containment_only", service=s)
            return
        val = {"config": pre.endpoint, "policy": pre.policy, "scale": pre.replicas}[act.kind]
        field = {"config": "endpoint", "policy": "policy", "scale": "replicas"}[act.kind]
        if tries == 0:
            self.m["rb_attempts"] += 1
        if act.kind == "policy" and self.flags.envelope and not val <= self.w.envelope(s):
            self.m["rb_blocked"] += 1
            self.log("rollback_blocked_envelope", service=s, excess=sorted(val - self.w.envelope(s)))
            return
        self.log("rollback", service=s, kind=act.kind, attempt=tries + 1)

        def done(rec):
            if getattr(self.w.st[s].spec, field) == val:
                self.m["rb_success"] += 1
                self.log("rollback_ok", service=s)
            elif tries < 1:
                self._rollback(s, act, ctx, tries + 1)
            else:
                self.log("rollback_failed", service=s)

        self.w.execute(Action(act.kind, s, val, rollback=True), "auto", self.rng, done)

    def _escalate(self, s, reason) -> None:
        self.m["escalations"] += 1
        self.log("escalate", service=s, reason=reason)
        self.oncall.submit(s, "escalation", deep=True)


def _decl(**kw):
    return dict(flags=DFlags(**kw))


DECL_VARIANTS = {
    "declarative": {},
    "decl_isolated": dict(isolated=True),
    "decl_no_dep": dict(diag="blind"),
    "decl_no_envelope": dict(envelope=False),
    "decl_no_scope": dict(scope=False),
    "decl_no_approval": dict(approval=False),
    "decl_no_verify": dict(verify=False, rollback=False),
    "decl_no_rollback": dict(rollback=False),
    "decl_no_backoff": dict(backoff=False),
    "decl_no_settle": dict(settle=False),
    "decl_no_cap": dict(cap=False),
    "decl_no_breaker": dict(breaker=False),
    # rule engines (local evidence only, no readiness-restart) with progressively more of the loop's governance
    "rg_env": dict(diag="local", scope=False, approval=False, backoff=False, settle=False, cap=False,
                   breaker=False, verify=False, rollback=False),
    "rg_guard": dict(diag="local", approval=False, verify=False, rollback=False),
    "rg_verify": dict(diag="local", approval=False),
    "rg_full": dict(diag="local"),
    # the same governed engine with the readiness rule R4, so a rule engine can also act on an unexplained unready service
    "rg_full_r4": dict(diag="local_r4"),
    # added after the second held-out run: a symptom-excluding readiness rule, and readiness-independent blast radius
    "rg_full_r4s": dict(diag="local_r4s"),
    "rg_full_r4_fb": dict(diag="local_r4", blast_full=True),
    "decl_fb": dict(blast_full=True),
}


def make_controller(name: str, sim, world, p, rng, rec):
    if name in DECL_VARIANTS:
        return Declarative(sim, world, p, rng, rec, **_decl(**DECL_VARIANTS[name]))
    table = {
        "manual": lambda: Manual(sim, world, p, rng, rec),
        "manual_audit": lambda: ManualAudit(sim, world, p, rng, rec),
        "rules": lambda: Rules(sim, world, p, rng, rec),
        "rules_lite": lambda: Rules(sim, world, p, rng, rec, r4=False),
    }
    return table[name]()


CONTROLLERS = ["manual", "manual_audit", "rules", "rules_lite", "rg_env", "rg_guard", "rg_verify", "rg_full",
               "declarative", "decl_isolated", "decl_no_dep", "decl_no_envelope", "decl_no_scope",
               "decl_no_approval", "decl_no_verify", "decl_no_rollback", "decl_no_backoff", "decl_no_settle",
               "decl_no_cap", "decl_no_breaker", "rg_full_r4", "rg_full_r4s", "rg_full_r4_fb", "decl_fb"]
