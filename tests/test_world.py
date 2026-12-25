import numpy as np

from shcsim.config import Params
from shcsim.experiment import run_one
from shcsim.scenarios import SCENARIOS, build
from shcsim.sim import Sim
from shcsim.topology import DEPENDENTS, DEPS, ORDER, transitive_dependents
from shcsim.world import Action, Fault, World


def mk(p=None):
    sim = Sim()
    return sim, World(sim, p or Params())


def test_topology_is_acyclic_and_consistent():
    seen = set()
    for n in ORDER:
        assert all(d in seen for d in DEPS[n])
        seen.add(n)
    for n in ORDER:
        for m in DEPENDENTS[n]:
            assert n in DEPS[m]
    assert "web" in transitive_dependents("db-a")


def test_crash_cascades_and_restart_recovers():
    sim, w = mk()
    w.add_fault(Fault("crash", "db-a", 10.0))
    sim.run(11.0)
    assert not w.ready["db-a"]
    assert not w.ready["web"] and w.ready["db-b"]
    rng = np.random.default_rng(0)
    w.p = w.p.with_(p_action_fail=0.0)
    w.execute(Action("restart", "db-a"), "auto", rng)
    sim.run(40.0)
    assert all(w.ready.values())
    w.finalize(100.0)
    assert 0 < w.induced_s < w.down_s or w.induced_s == 0


def test_restart_of_healthy_service_is_induced_collateral():
    sim, w = mk(Params(p_action_fail=0.0))
    rng = np.random.default_rng(0)
    w.execute(Action("restart", "db-b"), "auto", rng)
    sim.run(60.0)
    w.finalize(60.0)
    assert w.collateral_restarts == 1
    assert w.induced_s > 0 and w.induced_entries > 0


def test_partition_hides_remote_zone_and_blocks_actions():
    sim, w = mk(Params())
    w.add_fault(Fault("partition", None, 5.0, 100.0))
    sim.run(6.0)
    obs = w.snapshot(np.random.default_rng(1))
    assert obs["db-b"] is None and obs["db-a"] is not None
    rec = w.execute(Action("restart", "db-b"), "auto", np.random.default_rng(1))
    sim.run(30.0)
    assert rec["status"] == "unreachable"
    sim.run(101.0)
    assert all(w.ready.values())


def test_scale_clears_saturation():
    sim, w = mk(Params(p_action_fail=0.0))
    f = Fault("exhaust", "orders", 5.0, 2000.0, {"factor": 3.0})
    w.add_fault(f)
    sim.run(6.0)
    assert not w.ready["orders"]
    w.execute(Action("scale", "orders", 6), "auto", np.random.default_rng(0))
    sim.run(50.0)
    assert w.ready["orders"] and f.cleared_at is not None


def test_same_seed_same_result_and_shared_fault_schedule():
    p = Params()
    for sc in SCENARIOS:
        a = run_one(sc, "declarative", 7, p)
        b = run_one(sc, "declarative", 7, p)
        assert a == b or all((x == y) or (x != x and y != y) for x, y in zip(a.values(), b.values()))
        r1 = np.random.default_rng(np.random.SeedSequence([7, SCENARIOS.index(sc)]))
        r2 = np.random.default_rng(np.random.SeedSequence([7, SCENARIOS.index(sc)]))
        f1 = [(f.kind, f.service, f.t_start) for f in build(sc, r1, p)]
        f2 = [(f.kind, f.service, f.t_start) for f in build(sc, r2, p)]
        assert f1 == f2


def test_metric_invariants():
    p = Params()
    for sc in SCENARIOS:
        for c in ("manual", "rules", "declarative"):
            r = run_one(sc, c, 3, p)
            assert r["induced_svc_s"] <= r["down_svc_s"] + 1e-9
            if r["recovered"]:
                assert r["residual_faults"] == 0
            assert r["n_actions"] == r["needed_actions"] + r["false_actions"]
            assert r["rb_success"] <= r["rb_attempts"]
