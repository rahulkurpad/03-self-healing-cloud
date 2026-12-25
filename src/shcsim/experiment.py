"""Run one simulated episode and extract metrics."""
from __future__ import annotations

import math
from collections import Counter

import numpy as np

from .config import Params
from .controllers import CONTROLLERS, Recorder, make_controller
from .scenarios import SCENARIOS, build
from .sim import Sim
from .topology import ORDER
from .world import World


def run_one(scenario: str, controller: str, seed: int, p: Params, trace: bool = False) -> dict:
    si, ci = SCENARIOS.index(scenario), CONTROLLERS.index(controller)
    rng_s = np.random.default_rng(np.random.SeedSequence([seed, si]))
    rng_c = np.random.default_rng(np.random.SeedSequence([seed, si, ci, 7]))
    sim = Sim()
    w = World(sim, p, trace=trace)
    faults = build(scenario, rng_s, p)
    for f in faults:
        w.add_fault(f)
    t0 = min(f.t_start for f in faults)
    rec = Recorder(w, t0)
    ctl = make_controller(controller, sim, w, p, rng_c, rec)
    ctl.start()
    sim.run(p.horizon)
    w.finalize(p.horizon)

    acts = [a for a in w.actions if not a["rollback"] and a["status"] in ("ok", "failed")]
    n_unreach = sum(1 for a in w.actions if a["status"] == "unreachable")
    groups = Counter((a["target"], a["kind"]) for a in acts)
    repeat = sum(max(0, c - 1) for c in groups.values())
    clears = [f.cleared_at for f in w.faults if f.actionable and f.cleared_at is not None]
    resid = w.residual_faults()
    final_ready = w.all_ready_since is not None
    recovered = final_ready and resid == 0
    if recovered:
        ttr = max(w.all_ready_since, max(clears, default=0.0)) - t0
        ttr = max(ttr, 0.0)
    else:
        ttr = p.horizon - t0
    excess_end = sum(len(w.excess(s)) for s in ORDER)
    em = ctl.extra_metrics()
    oc = ctl.oncall
    row = dict(
        scenario=scenario, controller=controller, seed=seed,
        ttd=(rec.detect_t - t0) if rec.detect_t is not None else math.nan,
        ttr=ttr, recovered=int(recovered), residual_faults=resid, had_outage=int(w.ever_unready),
        outage_s=w.outage_s, down_svc_s=w.down_s, induced_svc_s=w.induced_s,
        induced_entries=w.induced_entries, peak_unready=w.peak_unready,
        n_actions=len(acts), n_auto=sum(a["actor"] == "auto" for a in acts),
        n_human=sum(a["actor"] == "human" for a in acts),
        needed_actions=sum(a["needed"] for a in acts),
        false_actions=sum((not a["needed"]) for a in acts), unreachable_attempts=n_unreach,
        unintended_changes=w.unintended_changes, collateral_restarts=w.collateral_restarts,
        perm_expansions=w.perm_expansions, excess_perms_end=excess_end,
        approvals_requested=oc.approvals_requested, approvals_granted=oc.approvals_granted,
        approval_wait_s=oc.approval_wait, tickets=oc.tickets,
        repeat_actions=repeat, oscillating=int(any(c >= 3 for c in groups.values())),
        false_incidents=rec.false_incidents, incidents=rec.incidents,
        escalations=em.get("escalations", 0), halts=em.get("halts", 0),
        gate_denials=em.get("gate_denials", 0), envelope_denials=em.get("envelope_denials", 0),
        approval_denials=em.get("approval_denials", 0),
        verif_pass=em.get("verif_pass", 0), verif_fail=em.get("verif_fail", 0),
        verif_inconclusive=em.get("verif_inconclusive", 0),
        rb_attempts=em.get("rb_attempts", 0), rb_success=em.get("rb_success", 0),
        rb_blocked=em.get("rb_blocked", 0),
        global_breaker_opens=em.get("global_breaker_opens", 0),
    )
    if trace:
        return row, {"audit": ctl.audit, "actions": w.actions, "timeline": w.timeline,
                     "faults": [(f.kind, f.service, f.t_start, f.t_end, f.cleared_at) for f in w.faults]}
    return row
