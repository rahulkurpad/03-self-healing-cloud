"""All tunable parameters. Every value is an explicit modelling assumption."""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace


@dataclass(frozen=True)
class Params:
    # horizon and fault timing (seconds of simulated time)
    horizon: float = 3600.0
    t_fault: float = 120.0
    # telemetry
    tick: float = 5.0
    obs_delay: float = 5.0
    p_obs_fp: float = 0.01  # reports a ready service as not ready
    p_obs_fn: float = 0.02  # reports a not-ready service as ready
    util_sigma: float = 0.05
    debounce: int = 2
    # action durations
    restart_s: float = 20.0
    config_s: float = 10.0
    policy_s: float = 15.0
    scale_s: float = 30.0
    unreachable_s: float = 10.0
    p_action_fail: float = 0.05
    p_rollback_fail: float = 0.05
    # declarative safeguards
    verify_window: float = 30.0
    verify_defer_max: int = 20
    backoff_base: float = 30.0
    backoff_mult: float = 2.0
    backoff_jitter: float = 0.2
    retry_cap: int = 3
    exec_fail_breaker: int = 2
    breaker_reset: float = 900.0
    global_breaker_failures: int = 2
    global_breaker_window: float = 900.0
    blast_auto_max: int = 4
    blast_hard_max: int = 10
    rate_window: float = 300.0
    rate_max_actions: int = 6
    partition_hold: float = 300.0
    unknown_escalate_obs: int = 6
    isolated_obs: int = 4
    util_target: float = 0.6
    util_alarm: float = 0.9
    # deterministic rule baseline
    rule_unready_obs: int = 6
    rule_cooldown: float = 60.0
    # human operator model (lognormal medians, seconds)
    human_scale: float = 1.0
    page_delay: float = 20.0
    alert_obs: int = 3
    ack_median: float = 120.0
    ack_sigma: float = 0.6
    diag_median: float = 300.0
    diag_sigma: float = 0.6
    fix_median: float = 180.0
    fix_sigma: float = 0.5
    p_root_first: float = 0.7
    p_wrong_action: float = 0.3
    p_recognize_partition: float = 0.8
    p_human_error: float = 0.03
    sigma_scale: float = 1.0
    audit_period: float = 900.0
    p_probe_lie: float = 0.5
    # approvers
    approval_scale: float = 1.0
    approval_median: float = 180.0
    approval_sigma: float = 0.5
    p_approve_correct: float = 0.95
    p_approve_harmful: float = 0.15

    def to_dict(self) -> dict:
        return asdict(self)

    def with_(self, **kw) -> "Params":
        return replace(self, **kw)
