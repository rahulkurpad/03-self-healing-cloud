"""Tests for the governed rule baselines, imperfect-envelope scenarios, ambiguous evidence and provenance."""
import json
from pathlib import Path

import numpy as np
import pytest

from shcsim.config import Params
from shcsim.controllers import CONTROLLERS, DECL_VARIANTS, Declarative, DFlags, Recorder
from shcsim.experiment import run_one
from shcsim.runner import FROZEN_FILES, code_sha256
from shcsim.scenarios import ACTIONABLE_SCENARIOS, NO_FAULT, SCENARIOS
from shcsim.sim import Sim
from shcsim.topology import ADMIN_PERM, intended_policy
from shcsim.world import Action, Fault, World, target_replicas

P = Params()
ROOT = Path(__file__).resolve().parents[1]


def test_scenario_sets_are_consistent():
    assert len(SCENARIOS) == len(set(SCENARIOS)) == 11
    assert set(NO_FAULT) <= set(SCENARIOS) and set(ACTIONABLE_SCENARIOS).isdisjoint(NO_FAULT)
    assert len(CONTROLLERS) == len(set(CONTROLLERS))
    for c in CONTROLLERS:
        assert c in DECL_VARIANTS or c in ("manual", "manual_audit", "rules", "rules_lite")


def test_each_ablation_changes_exactly_one_switch():
    base = DFlags()
    for name in ("decl_no_envelope", "decl_no_scope", "decl_no_approval", "decl_no_backoff", "decl_no_settle",
                 "decl_no_cap", "decl_no_breaker", "decl_no_rollback", "decl_no_dep"):
        f = DFlags(**DECL_VARIANTS[name])
        diff = [k for k in base.__dataclass_fields__ if getattr(f, k) != getattr(base, k)]
        assert len(diff) == 1, (name, diff)


def test_rule_baselines_form_a_ladder_of_governance():
    ladder = ["rg_env", "rg_guard", "rg_verify", "rg_full"]
    keys = ("envelope", "scope", "approval", "backoff", "cap", "breaker", "verify", "rollback")
    counts = [sum(getattr(DFlags(**DECL_VARIANTS[n]), k) for k in keys) for n in ladder]
    assert counts == sorted(counts) and counts[0] < counts[-1]
    for n in ladder:
        assert DFlags(**DECL_VARIANTS[n]).diag == "local"


def test_governed_readiness_rung_differs_from_governed_rules_only_in_diagnosis():
    full, r4 = DFlags(**DECL_VARIANTS["rg_full"]), DFlags(**DECL_VARIANTS["rg_full_r4"])
    diff = [k for k in full.__dataclass_fields__ if getattr(full, k) != getattr(r4, k)]
    assert diff == ["diag"] and r4.diag == "local_r4"
    assert CONTROLLERS[20] == "rg_full_r4"  # appended after the first run, so earlier streams are unchanged
    assert CONTROLLERS[21:] == ["rg_full_r4s", "rg_full_r4_fb", "decl_fb"]  # appended after the second run


def test_third_run_variants_differ_from_their_parent_in_one_switch():
    for name, parent, key in (("rg_full_r4s", "rg_full_r4", "diag"), ("rg_full_r4_fb", "rg_full_r4", "blast_full"),
                              ("decl_fb", "declarative", "blast_full")):
        a, b = DFlags(**DECL_VARIANTS[name]), DFlags(**DECL_VARIANTS[parent])
        assert [k for k in a.__dataclass_fields__ if getattr(a, k) != getattr(b, k)] == [key]


def test_symptom_excluding_rule_skips_a_service_whose_dependency_is_unready():
    # dependency down: the crashed root's dependents are unready, and the excluding rule must not restart them
    for s in range(5):
        tr = run_one("dep_unavailable", "rg_full_r4s", s, P, trace=True)[1]
        root = tr["faults"][0][1]
        generic = [e for e in tr["audit"] if e["ev"] == "execute" and e.get("cause") == "generic"]
        assert all(e["service"] == root for e in generic)


def test_full_blast_radius_does_not_depend_on_readiness():
    from shcsim.topology import transitive_dependents
    tr = run_one("dep_unavailable", "decl_fb", 0, P, trace=True)[1]
    ex = [e for e in tr["audit"] if e["ev"] == "execute"]
    assert ex and all(e["blast"] == 1 + len(transitive_dependents(e["service"])) for e in ex)


def test_governed_readiness_rung_restarts_a_hung_service_that_governed_rules_ignore():
    hung = [run_one("hung_process", c, s, P)["recovered"] for c in ("rg_full", "rg_full_r4") for s in range(10)]
    assert sum(hung[:10]) == 0 and sum(hung[10:]) >= 8


def test_rules_use_same_scale_target_as_loop():
    r = run_one("resource_exhaustion", "rules_lite", 5, P, trace=True)[1]
    scales = [a for a in r["actions"] if a["kind"] == "scale"]
    assert scales and len(scales) <= 2
    assert target_replicas("orders", 1.8, 3, 6, 0.6) == 6


def test_stale_ledger_envelope_tight_blocks_fix_and_escalates():
    row, tr = run_one("envelope_stale_tight", "declarative", 2, P, trace=True)
    evs = [e["ev"] for e in tr["audit"]]
    assert "denied_envelope" in evs
    assert any(e["ev"] == "escalate" and e["reason"] == "envelope_denied" for e in tr["audit"])
    assert row["recovered"] == 1 and row["n_human"] >= 1


def test_envelope_loose_is_not_protected_by_envelope():
    exp = sum(run_one("envelope_stale_loose", "declarative", s, P)["perm_expansions"] for s in range(200))
    assert exp > 0  # when the ledger itself is wrong, only the approver stands between the registry and an over-grant


def test_policy_actions_never_exceed_ledger_including_rollbacks():
    for ctl in ("declarative", "rg_full", "rg_guard"):
        for sc in ("stale_desired", "correlated", "policy_misconfig", "envelope_stale_tight"):
            for s in range(30):
                _, tr = run_one(sc, ctl, s, P, trace=True)
                for a in tr["actions"]:
                    if a["actor"] == "auto" and a["kind"] == "policy":
                        assert ADMIN_PERM not in a["value"]


def test_rollback_is_blocked_when_pre_state_exceeds_ledger():
    sim = Sim()
    w = World(sim, P.with_(p_rollback_fail=0.0, p_action_fail=0.0))
    c = Declarative(sim, w, w.p, np.random.default_rng(0), Recorder(w, 0.0))
    over = intended_policy("auth") | {ADMIN_PERM}
    w.st["auth"].spec = w.st["auth"].spec.__class__(w.st["auth"].spec.replicas, w.st["auth"].spec.endpoint, over)
    ctx = dict(pre=w.st["auth"].spec, t_c=0.0)
    c._rollback("auth", Action("policy", "auth", intended_policy("auth")), ctx, tries=0)
    sim.run(100.0)
    assert c.m["rb_blocked"] == 1 and not w.actions
    assert any(e["ev"] == "rollback_blocked_envelope" for e in c.audit)


def test_hung_process_has_no_local_evidence_and_restart_fixes_it():
    sim = Sim()
    w = World(sim, P.with_(p_action_fail=0.0))
    w.add_fault(Fault("hang", "db-a", 10.0))
    sim.run(11.0)
    obs = w.snapshot(np.random.default_rng(0))
    assert obs["db-a"].alive and not obs["db-a"].ready and obs["db-a"].spec == w.st["db-a"].spec
    a = Action("restart", "db-a")
    assert w.is_needed(a)
    w.execute(a, "auto", np.random.default_rng(0))
    sim.run(60.0)
    assert all(w.ready.values())


def test_probe_lie_corrupts_liveness_only():
    sim = Sim()
    w = World(sim, P)
    w.add_fault(Fault("probe_lie", "db-a", 1.0, params={"p": 1.0}))
    sim.run(2.0)
    o = w.snapshot(np.random.default_rng(0))["db-a"]
    assert o.ready and not o.alive and all(w.ready.values())


def test_human_can_repair_an_endpoint_error_made_by_an_earlier_action():
    sim = Sim()
    w = World(sim, P)
    w.human_error("auth")
    assert w.is_needed(Action("config", "auth", 1))
    assert not w.is_needed(Action("config", "auth", 0))


def test_periodic_audit_finds_silent_over_grant_that_alerts_miss():
    base = sum(run_one("policy_misconfig", "manual", s, P)["recovered"] for s in range(60))
    aud = sum(run_one("policy_misconfig", "manual_audit", s, P)["recovered"] for s in range(60))
    assert aud > base


def test_held_out_seeds_do_not_overlap_development_or_sweep_seeds():
    from shcsim.runner import DEV_BASE, DEV_SEEDS, MAIN_BASE, MAIN_SEEDS, SWEEP_BASE, SWEEP_SEEDS
    dev = set(range(DEV_BASE, DEV_BASE + DEV_SEEDS))
    main = set(range(MAIN_BASE, MAIN_BASE + MAIN_SEEDS))
    sweep = set(range(SWEEP_BASE, SWEEP_BASE + SWEEP_SEEDS))
    assert not (dev & main) and not (dev & sweep) and not (main & sweep)


def test_released_results_match_frozen_code_and_have_no_volatile_fields():
    env_p, fz_p = ROOT / "results" / "environment.json", ROOT / "results" / "freeze.json"
    if not env_p.exists():
        pytest.skip("results not generated yet")
    env, fz = json.loads(env_p.read_text()), json.loads(fz_p.read_text())
    assert env["code_sha256"] == fz["code_sha256"] == code_sha256()
    assert fz["frozen_files"] == FROZEN_FILES
    for k in ("parent_commit", "platform", "cpu_count", "machine"):
        assert k not in env
    assert env["main_seed_base"] >= 10000


def test_licenses_are_declared_separately():
    for name in ("LICENSE", "LICENSE-DATA", "LICENSE-TEXT"):
        assert (ROOT / name).stat().st_size > 500
    assert "Apache-2.0" in (ROOT / "pyproject.toml").read_text()


def test_first_held_out_run_is_reproduced_row_for_row_by_the_twenty_earlier_controllers():
    import hashlib
    rec_p = ROOT / "results" / "first_run.json"
    raw_p, sw_p = ROOT / "results" / "raw_runs.csv", ROOT / "results" / "sweeps_raw.csv"
    if not (rec_p.exists() and raw_p.exists()):
        pytest.skip("results not generated yet")
    rec = json.loads(rec_p.read_text())
    lines = raw_p.read_bytes().split(b"\n")
    later = (b",rg_full_r4,", b",rg_full_r4s,", b",rg_full_r4_fb,", b",decl_fb,")
    kept = b"\n".join(ln for ln in lines if not any(k in ln for k in later))
    assert hashlib.sha256(kept).hexdigest() == rec["raw_runs_sha256"]
    assert hashlib.sha256(sw_p.read_bytes()).hexdigest() == rec["sweeps_raw_sha256"]


def test_second_held_out_run_is_reproduced_row_for_row_by_the_twenty_one_earlier_controllers():
    import hashlib
    rec_p = ROOT / "results" / "second_run.json"
    raw_p, sw_p = ROOT / "results" / "raw_runs.csv", ROOT / "results" / "sweeps_raw.csv"
    if not (rec_p.exists() and raw_p.exists()):
        pytest.skip("results not generated yet")
    rec = json.loads(rec_p.read_text())
    lines = raw_p.read_bytes().split(b"\n")
    later = (b",rg_full_r4s,", b",rg_full_r4_fb,", b",decl_fb,")
    kept = b"\n".join(ln for ln in lines if not any(k in ln for k in later))
    assert hashlib.sha256(kept).hexdigest() == rec["raw_runs_sha256"]
    assert hashlib.sha256(sw_p.read_bytes()).hexdigest() == rec["sweeps_raw_sha256"]
