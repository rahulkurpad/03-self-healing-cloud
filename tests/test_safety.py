"""Safety properties of the declarative controller (and non-vacuity checks on baselines)."""
import numpy as np
import pytest

from shcsim.config import Params
from shcsim.controllers import Declarative, Recorder
from shcsim.experiment import run_one
from shcsim.scenarios import SCENARIOS
from shcsim.sim import Sim
from shcsim.topology import ADMIN_PERM, ORDER, intended_policy
from shcsim.world import Action, World, Obs

P = Params()
SEEDS = range(120)


def trace(sc, ctl, seed, p=P):
    return run_one(sc, ctl, seed, p, trace=True)


def make_ctl(p=P, **kw):
    sim = Sim()
    w = World(sim, p)
    rec = Recorder(w, 0.0)
    rng = np.random.default_rng(0)
    return sim, w, Declarative(sim, w, p, rng, rec, **kw)


def ready_view(w):
    return {s: True for s in ORDER}


def some_obs(w, s):
    st = w.st[s]
    return Obs(True, True, False, 0.5, st.spec, ())


# ---- no permission expansion ----
def test_gate_denies_permission_expansion_unit():
    sim, w, c = make_ctl()
    bad = intended_policy("auth") | {ADMIN_PERM}
    ok = c._consider("auth", "policy", Action("policy", "auth", bad), some_obs(w, "auth"), False, ready_view(w))
    assert ok is False
    assert any(e["ev"] == "denied_envelope" for e in c.audit)
    assert not w.actions and c.oncall.approvals_requested == 0  # not even approvable


@pytest.mark.parametrize("sc", ["stale_desired", "policy_misconfig", "correlated", "envelope_stale_tight"])
def test_no_permission_expansion_declarative(sc):
    for s in SEEDS:
        row, tr = trace(sc, "declarative", s)
        assert row["perm_expansions"] == 0
        for a in tr["actions"]:
            if a["kind"] == "policy" and a["actor"] == "auto" and not a["rollback"]:
                assert ADMIN_PERM not in a["value"]


def test_baselines_do_expand_permissions_so_test_is_not_vacuous():
    exp_rules = sum(run_one("stale_desired", "rules", s, P)["perm_expansions"] for s in range(20))
    exp_nogate = sum(run_one("stale_desired", "decl_no_envelope", s, P)["perm_expansions"] for s in range(200))
    assert exp_rules > 0 and exp_nogate > 0


# ---- bounded scope ----
def test_every_action_has_single_target_and_unattended_blast_is_bounded():
    for sc in SCENARIOS:
        for s in range(40):
            _, tr = trace(sc, "declarative", s)
            for a in tr["actions"]:
                assert isinstance(a["target"], str) and a["target"] in ORDER
            for e in tr["audit"]:
                if e["ev"] == "execute" and not e["high_impact"]:
                    assert e["blast"] <= P.blast_auto_max


def test_blast_hard_limit_denies_and_high_blast_needs_approval():
    p = P.with_(blast_hard_max=3)
    sim, w, c = make_ctl(p)
    rv = ready_view(w)
    assert c._consider("db-a", "generic", Action("restart", "db-a"), some_obs(w, "db-a"), False, rv) is False
    assert any(e["ev"] == "denied_scope" for e in c.audit) and not w.actions
    sim, w, c = make_ctl(P)  # blast of healthy db-a is 10 > auto_max -> approval path, not direct execute
    assert c._consider("db-a", "generic", Action("restart", "db-a"), some_obs(w, "db-a"), False, ready_view(w))
    assert c.oncall.approvals_requested == 1 and not w.actions


def test_rate_limit_unit():
    sim, w, c = make_ctl(P.with_(rate_max_actions=1))
    leaf = ["web", "search"]
    rv = {s: False for s in ORDER}  # already-down view: low blast
    a = c._consider(leaf[0], "crash", Action("restart", leaf[0]), some_obs(w, leaf[0]), True, rv)
    b = c._consider(leaf[1], "crash", Action("restart", leaf[1]), some_obs(w, leaf[1]), True, rv)
    assert a is True and b is False


# ---- approvals for high-impact actions ----
@pytest.mark.parametrize("sc", SCENARIOS)
def test_high_impact_actions_have_prior_approval(sc):
    for s in range(60):
        _, tr = trace(sc, "declarative", s)
        grants = {}
        for e in tr["audit"]:
            if e["ev"] == "approval_granted":
                grants.setdefault((e["service"], e["kind"]), []).append(e["t"])
            if e["ev"] == "execute" and e["high_impact"]:
                assert e["approved"]
                same_t = [t for t in grants.get((e["service"], e["cause"]), []) if t <= e["t"] + 1e-9]
                assert same_t, f"high-impact execute without approval: {e}"


def test_policy_changes_always_high_impact():
    for s in range(60):
        _, tr = trace("policy_misconfig", "declarative", s)
        for e in tr["audit"]:
            if e["ev"] == "execute" and e["kind"] == "policy":
                assert e["high_impact"]


# ---- halt after failed verification ----
def test_halt_after_failed_verification():
    p = P.with_(p_approve_harmful=1.0)  # approver always lets the harmful stale-spec change through
    fails = 0
    for s in range(80):
        row, tr = trace("stale_desired", "declarative", s, p)
        t_fail = {}
        for e in tr["audit"]:
            if e["ev"] == "verification_failed":
                t_fail.setdefault(e["service"], e["t"])
        fails += len(t_fail)
        for e in tr["audit"]:
            if e["ev"] == "execute" and e["service"] in t_fail:
                assert e["t"] <= t_fail[e["service"]], "automated action after failed verification"
        for a in tr["actions"]:
            if a["actor"] == "auto" and not a["rollback"] and a["target"] in t_fail:
                assert a["t_start"] <= t_fail[a["target"]]
        assert row["rb_success"] == row["rb_attempts"] or row["rb_attempts"] >= 1
    assert fails > 0


def test_failed_verification_triggers_rollback_and_escalation():
    p = P.with_(p_approve_harmful=1.0, p_rollback_fail=0.0, p_action_fail=0.0)
    row, tr = trace("stale_desired", "declarative", 1, p)
    evs = [e["ev"] for e in tr["audit"]]
    assert "verification_failed" in evs and "rollback_ok" in evs and "escalate" in evs
    assert row["rb_success"] == row["rb_attempts"] == 1
    assert row["recovered"] == 1


def test_retry_cap_and_backoff_bound_repeated_attempts():
    p = P.with_(p_action_fail=0.9)
    seen_multi = False
    for s in range(40):
        row, tr = trace("dep_unavailable", "declarative", s, p)
        starts = sorted(a["t_start"] for a in tr["actions"] if a["actor"] == "auto" and not a["rollback"])
        assert len(starts) <= p.retry_cap
        for i in range(1, len(starts)):
            assert starts[i] - starts[i - 1] >= p.backoff_base * (1 - p.backoff_jitter) - 1e-6
        seen_multi |= len(starts) >= 2
    assert seen_multi


def test_no_cap_ablation_repeats_more_than_full():
    p = P.with_(p_action_fail=0.9)
    full = sum(run_one("dep_unavailable", "declarative", s, p)["n_auto"] for s in range(30))
    nc = sum(run_one("dep_unavailable", "decl_no_cap", s, p)["n_auto"] for s in range(30))
    assert nc > full


# ---- isolation ----
def test_no_network_or_cloud_imports():
    import re
    from pathlib import Path
    src = Path(__file__).resolve().parents[1] / "src" / "shcsim"
    banned = re.compile(r"^\s*(import|from)\s+(socket|requests|urllib|http|boto3|botocore|ssl|ftplib|smtplib|asyncio)\b",
                        re.M)
    for f in src.glob("*.py"):
        assert not banned.search(f.read_text()), f"{f.name} imports a network/cloud module"


def test_escalation_after_false_rollback_still_reaches_a_human():
    # noisy telemetry can fail a correct fix; the rollback then re-breaks the service and a human must repair it
    p = P.with_(p_obs_fp=0.06, p_obs_fn=0.12)
    found = 0
    for s in range(300):
        row, tr = trace("drift", "declarative", s, p)
        evs = [e["ev"] for e in tr["audit"]]
        if "verification_failed" in evs and "rollback_ok" in evs:
            found += 1
            assert row["n_human"] >= 1
    assert found > 0
