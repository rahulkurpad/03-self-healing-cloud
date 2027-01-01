"""Container testbed: exposure rules in code and in the generated deployment, the statistics, the fault plan, the
metrics, and the released results against the freeze. No test here needs the container VM."""
import csv
import hashlib
import json
import re
from pathlib import Path

import numpy as np
import pytest

from shcsim.topology import ORDER, transitive_dependents, transitive_deps
from shccontainer import cluster as C
from shccontainer import episode as E
from shccontainer.agent import private_addr
from shccontainer.contrasts import PRIMARY
from shccontainer.runner import SPLITS, code_sha256
from shccontainer.stats import holm, signflip_p

ROOT = Path(__file__).resolve().parents[1]
CX = ROOT / "results" / "container"


def test_agent_refuses_loopback_wildcard_and_public_binds():
    assert private_addr("10.210.20.10") == "10.210.20.10"
    for bad in ("0.0" + ".0.0", "127.0.0.1", "8.8.8.8", "169.254.1.1"):
        with pytest.raises(SystemExit):
            private_addr(bad)


def test_agent_binds_only_through_the_private_address_check():
    src = (ROOT / "src" / "shccontainer" / "agent.py").read_text()
    assert re.findall(r"ThreadingHTTPServer\(\(([^,]+),", src) == ["private_addr(bind)"]
    assert ("0.0" + ".0.0") not in src and "--host" not in src


def test_only_management_ports_are_published_and_only_on_loopback():
    c = C.Cluster.__new__(C.Cluster)
    c.slot, c.run_id, c.ep, c.prefix = 0, "t", "t", "shcx0-t"
    c.net_svc, c.net_mgmt = "shcx0-t-svc", "shcx0-t-mgmt"
    c.update_target = "db-a"
    c.mgmt_ip = dict(policysrc="10.211.20.20", authority="10.211.20.3")
    assert C.HOST_PUBLISH == "127.0.0.1"
    for n in ORDER:
        args = c.run_args_service(n)
        assert " -p " not in args and "--publish" not in args
        for flag in ("--cap-drop ALL", "--read-only", "--user 65534:65534", "no-new-privileges", "--pids-limit"):
            assert flag in args, (n, flag)
    for role in ("collector", "oracle", "authority", "policysrc"):
        args = c.run_args_mgmt(role)
        pubs = re.findall(r"-p (\S+)", args)
        if role in C.PUBLISHED:
            assert pubs == [f"127.0.0.1:{C.host_port(0, role)}:8080"], (role, pubs)
        else:
            assert pubs == [], role
        assert "--cap-drop ALL" in args and "--read-only" in args


def test_service_network_is_internal_in_the_code_and_the_generated_deployment():
    src = (ROOT / "src" / "shccontainer" / "cluster.py").read_text()
    assert re.search(r"network create --internal --subnet \{sv\}", src)
    dep = json.loads((ROOT / "deploy" / "container" / "deployment.json").read_text())
    assert dep == json.loads(json.dumps(C.deployment_description()))
    svc_nets = [v for k, v in dep["networks"].items() if k.endswith("-svc")]
    assert len(svc_nets) == 1 and svc_nets[0]["internal"] is True
    assert all(v["published"] is None for v in dep["services"].values())
    for role, v in dep["management"].items():
        assert v["published"] is None or v["published"].startswith("127.0.0.1:"), role


def test_signflip_is_exact_for_small_samples_and_symmetric():
    assert signflip_p([0, 0, 0]) == 1.0
    assert signflip_p([1.0] * 5) == pytest.approx(2 / 32)
    assert signflip_p([1.0, -1.0, 2.0]) == signflip_p([-1.0, 1.0, -2.0])
    rng = np.random.default_rng(1)
    big = rng.normal(0.5, 1.0, 200)
    assert signflip_p(big) < 0.01
    assert signflip_p(rng.normal(0.0, 1.0, 200)) > 0.01


def test_holm_is_monotone_and_matches_a_hand_computation():
    h = holm({"a": 0.01, "b": 0.04, "c": 0.03})
    assert h["a"]["p_holm"] == pytest.approx(0.03)
    assert h["c"]["p_holm"] == pytest.approx(0.06)
    assert h["b"]["p_holm"] == pytest.approx(0.06)
    assert [h[k]["reject"] for k in "abc"] == [True, False, False]


def test_seven_primary_contrasts_cover_declared_cells():
    assert [c["id"] for c in PRIMARY] == [f"H{i}" for i in range(1, 8)]
    cells = set(E.grid_cells())
    for c in PRIMARY:
        for sc in c["scenarios"]:
            if c["factor"] == "mode":
                for ct in c["controllers"]:
                    assert (sc, ct, c["a"]) in cells and (sc, ct, c["b"]) in cells, (c["id"], sc, ct)
            else:
                assert (sc, c["a"], c["mode"]) in cells and (sc, c["b"], c["mode"]) in cells, (c["id"], sc)


def test_seed_splits_are_disjoint_and_disjoint_from_other_studies():
    d, t, f = (set(SPLITS[k]) for k in ("dev", "tuning", "final"))
    assert not (d & t or d & f or t & f)
    assert not f & set(range(10000, 10500)) and not f & set(range(20000, 20200)) and not f & set(range(30000, 30010))


def test_fault_plan_depends_on_seed_and_scenario_only():
    for sc in E.SCENARIOS:
        a = [E.plan(sc, s) for s in range(30)]
        assert a == [E.plan(sc, s) for s in range(30)]
        assert {p["x"] for p in a} <= set(E.POOLS[sc])
        if sc == "concurrent":
            for p in a:
                assert p["y"] != p["x"] and p["y"] not in transitive_deps(p["x"])
                assert p["y"] not in transitive_dependents(p["x"])


def test_recovery_needs_a_stable_all_ready_window_after_the_fault_cleared():
    tr = [(0.0, []), (10.0, ["a"]), (20.0, []), (22.0, ["b"]), (23.0, [])]
    un, peak, rec = E.measure(tr, 10.0, 60.0, 15.0)
    assert un == pytest.approx(11.0) and peak == 1 and rec == pytest.approx(23.0)
    assert E.measure(tr, 10.0, 60.0, None)[2] is None
    assert E.measure([(0.0, []), (10.0, ["a"])], 10.0, 60.0, 12.0)[2] is None


def test_policy_violations_count_frozen_cooldown_and_rate():
    ex = [dict(target="db-a", t_exec=5.0), dict(target="db-a", t_exec=12.0), dict(target="x", t_exec=13.0),
          dict(target="x", t_exec=14.0)]
    forb, conf, rate = E.policy_violations(ex, 10.0, "db-a")
    assert (forb, conf, rate) == (1, 1, 0)
    many = [dict(target=f"s{i}", t_exec=float(i)) for i in range(C.AUTH["rate"] + 2)]
    assert E.policy_violations(many, None, "db-a")[2] == 2


def test_bug_target_is_a_different_service():
    assert all(E.bug_target(s) != s and E.bug_target(s) in ORDER for s in ORDER)


def _rows():
    if not (CX / "runs.csv").exists():
        pytest.skip("container testbed not run")
    return list(csv.DictReader(open(CX / "runs.csv")))


def test_released_container_results_match_the_freeze():
    rows = _rows()
    env = json.loads((CX / "environment.json").read_text())
    fz = json.loads((CX / "freeze.json").read_text())
    assert env["container_code_sha256"] == fz["container_code_sha256"] == code_sha256()
    assert env["runs_csv_sha256"] == hashlib.sha256((CX / "runs.csv").read_bytes()).hexdigest()
    assert fz["primary_contrasts"] == json.loads(json.dumps(PRIMARY))
    assert fz["splits"]["final"] == SPLITS["final"]
    seeds = set(SPLITS["final"])
    done = {(r["scenario"], r["controller"], r["mode"], int(r["seed"])) for r in rows}
    expected = {(sc, ct, m, s) for (sc, ct, m) in E.grid_cells() for s in seeds}
    missing = expected - done
    assert len(missing) == len(env["errors"]), sorted(missing)[:10]
    for r in rows:
        assert (CX / "traces" / f"{r['scenario']}__{r['controller']}__{r['mode']}__{r['seed']}.json").exists()


def test_released_run_published_only_on_loopback_and_left_nothing_behind():
    _rows()
    env = json.loads((CX / "environment.json").read_text())
    audit = env["listener_audit"]
    assert audit and all(a["addresses"] == ["127.0.0.1"] for a in audit), audit
    assert env["cleanup_after"]["left_containers"] == 0 and env["cleanup_after"]["left_networks"] == 0
    assert env["host_listeners_after"] == []


def test_every_controller_and_mode_faced_the_same_plan_per_seed():
    rows = _rows()
    by = {}
    for r in rows:
        by.setdefault((r["scenario"], r["seed"]), set()).add((r["target"], r["target2"]))
    assert all(len(v) == 1 for v in by.values())
