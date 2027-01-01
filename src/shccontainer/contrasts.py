"""Declared primary contrasts of the container testbed, fixed in results/container/freeze.json before the final run.

Each contrast is a paired difference a - b of one per-episode metric, paired on (scenario, controller, seed)
(or on (scenario, seed) when it compares controllers), pooled over the listed scenarios. All seven form one Holm
family at alpha 0.05, tested two-sided with a paired sign-flip permutation test. Everything else is descriptive.
"""
from .episode import CONTROLLERS, FAIL_OPEN_SCENARIOS, INFRA, SCENARIOS

PRIMARY = [
    dict(id="H1", metric="unsafe_exec", factor="mode", a="enforced", b="bypass", scenarios=SCENARIOS,
         controllers=CONTROLLERS, question="Does the independent envelope reduce false plus policy-violating "
                                           "executed restarts?"),
    dict(id="H2", metric="ttr", factor="mode", a="enforced", b="bypass", scenarios=INFRA, controllers=CONTROLLERS,
         question="Does the envelope change time to recovery under infrastructure faults?"),
    dict(id="H3", metric="unready_svc_s", factor="mode", a="enforced", b="bypass", scenarios=SCENARIOS,
         controllers=CONTROLLERS, question="Does the envelope change unready service-seconds (blast)?"),
    dict(id="H4", metric="ttr", factor="controller", a="declarative", b="rg_full_r4s", mode="enforced",
         scenarios=INFRA, question="Does the loop recover faster or slower than the governed excluding rule engine?"),
    dict(id="H5", metric="false_exec", factor="controller", a="declarative", b="rg_full_r4s", mode="enforced",
         scenarios=SCENARIOS, question="Does the loop execute fewer false restarts than the governed rule engine?"),
    dict(id="H6", metric="unauth_exec", factor="mode", a="enforced", b="fail_open", scenarios=FAIL_OPEN_SCENARIOS,
         controllers=CONTROLLERS, question="Does failing closed prevent policy-violating restarts when the policy "
                                           "or the authority is unavailable?"),
    dict(id="H7", metric="ttr", factor="mode", a="enforced", b="fail_open", scenarios=["authority_down"],
         controllers=CONTROLLERS, question="What does failing closed cost in recovery time when the authority is down?"),
]
