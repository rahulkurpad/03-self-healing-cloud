"""Fault scenario generators. Same seed -> identical fault schedule for every controller."""
from __future__ import annotations

from .config import Params
from .topology import ADMIN_PERM, ORDER, intended_policy, required_perms, transitive_dependents
from .world import Fault

CORE = ["dep_unavailable", "policy_misconfig", "resource_exhaustion", "drift", "partition", "stale_desired",
        "correlated"]
AMBIGUOUS = ["hung_process", "flaky_probe"]
ENVELOPE = ["envelope_stale_tight", "envelope_stale_loose"]
SCENARIOS = CORE + AMBIGUOUS + ENVELOPE
# scenarios in which no actionable fault exists, so time to recover is not defined
NO_FAULT = ["stale_desired", "flaky_probe", "envelope_stale_loose"]
ACTIONABLE_SCENARIOS = [s for s in SCENARIOS if s not in NO_FAULT]


def _one(kind: str, rng, p: Params, t: float, used: set) -> Fault:
    pool = [s for s in ORDER if s not in used]
    if kind in ("crash", "hang"):
        pool = [s for s in pool if len(transitive_dependents(s)) >= 3] or pool
    if kind == "probe_lie":
        pool = [s for s in pool if len(transitive_dependents(s)) >= 1] or pool
    s = pool[int(rng.integers(len(pool)))]
    if kind == "partition":
        return Fault("partition", None, t, t + float(rng.uniform(120, 900)))
    used.add(s)
    if kind in ("crash", "hang"):
        return Fault(kind, s, t)
    if kind in ("policy_deny", "env_tight"):
        miss = sorted(required_perms(s))[int(rng.integers(len(required_perms(s))))]
        return Fault(kind, s, t, params={"missing": miss})
    if kind == "overgrant":
        return Fault("overgrant", s, t)
    if kind == "drift":
        return Fault("drift", s, t, params={"endpoint": 0})
    if kind == "exhaust":
        return Fault("exhaust", s, t, t + float(rng.uniform(900, 1800)),
                     {"factor": float(rng.uniform(2.2, 3.6))})
    if kind in ("stale", "env_loose"):
        return Fault(kind, s, t, params={"endpoint": 0, "policy": intended_policy(s) | {ADMIN_PERM}})
    if kind == "probe_lie":
        return Fault("probe_lie", s, t, params={"p": p.p_probe_lie})
    raise ValueError(kind)


def build(scenario: str, rng, p: Params) -> list:
    t0, used = p.t_fault, set()
    if scenario == "dep_unavailable":
        return [_one("crash", rng, p, t0, used)]
    if scenario == "policy_misconfig":
        return [_one("policy_deny" if rng.random() < 0.75 else "overgrant", rng, p, t0, used)]
    if scenario == "resource_exhaustion":
        return [_one("exhaust", rng, p, t0, used)]
    if scenario == "drift":
        return [_one("drift", rng, p, t0, used)]
    if scenario == "partition":
        return [_one("partition", rng, p, t0, used)]
    if scenario == "stale_desired":
        return [_one("stale", rng, p, t0, used)]
    if scenario == "correlated":
        kinds = ["crash", "policy_deny", "drift", "exhaust", "partition"]
        idx = rng.permutation(len(kinds))[:3]
        offs = sorted(float(x) for x in rng.uniform(0, 45, 3))
        offs[0] = 0.0
        return [_one(kinds[i], rng, p, t0 + o, used) for i, o in zip(idx, offs)]
    if scenario == "hung_process":
        return [_one("hang", rng, p, t0, used)]
    if scenario == "flaky_probe":
        return [_one("probe_lie", rng, p, t0, used)]
    if scenario == "envelope_stale_tight":
        return [_one("env_tight", rng, p, t0, used)]
    if scenario == "envelope_stale_loose":
        return [_one("env_loose", rng, p, t0, used)]
    raise ValueError(scenario)
