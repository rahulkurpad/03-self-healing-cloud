"""Local testbed: loopback-only binds, real fault mechanics, cleanup, one short episode, and the released results."""
import csv
import hashlib
import json
import os
import re
import time
from pathlib import Path

import pytest

from shcsim.config import Params
from shcsim.topology import DEPENDENTS, DEPS
from shctestbed import episode as E
from shctestbed.cluster import Cluster, listening_hosts
from shctestbed.runner import code_sha256

ROOT = Path(__file__).resolve().parents[1]
TB = ROOT / "results" / "testbed"


@pytest.fixture
def cluster(tmp_path):
    c = Cluster(tmp_path / "work")
    c.start()
    assert c.wait_ready()
    yield c
    c.stop()


def _wait(fn, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(0.1)
    return False


def test_every_service_listens_on_loopback_only(cluster):
    for name, pid in cluster.pids().items():
        hosts = listening_hosts(pid)
        assert hosts == ["127.0.0.1"], (name, hosts)


def test_bind_host_is_a_loopback_constant_in_the_source():
    src = (ROOT / "src" / "shctestbed" / "service.py").read_text()
    assert re.search(r'^HOST = "127\.0\.0\.1"', src, flags=re.M)
    assert re.findall(r"HTTPServer\(\((\w+),", src) == ["HOST"]
    assert "--host" not in src and ("0.0" + ".0.0") not in src


def test_crash_is_a_dead_process_and_restart_recovers(cluster):
    cluster.crash("auth")
    assert not cluster.alive("auth")
    assert _wait(lambda: not cluster.probe_all()["api-gw"][0])
    assert cluster.restart("auth")
    assert _wait(lambda: all(r for r, _ in cluster.probe_all().values()))


def test_hang_is_alive_but_unready_and_dependents_time_out(cluster):
    cluster.hang("auth")
    assert cluster.alive("auth")
    assert _wait(lambda: cluster.probe_all()["orders"][1].get("auth") == "timeout")
    res = cluster.probe_all()
    assert res["auth"] == (False, {})
    assert cluster.restart("auth")
    assert _wait(lambda: all(r for r, _ in cluster.probe_all().values()))


def test_stale_readiness_latches_until_restart(cluster):
    cluster.stale("db-a")
    assert cluster.alive("db-a")
    assert _wait(lambda: not cluster.probe_all()["db-a"][0])
    time.sleep(1.0)
    assert not cluster.probe_all()["db-a"][0]  # still latched with no fault left in its dependencies
    res = cluster.probe_all()
    assert all(res[d][1].get("db-a") == "5xx" for d in DEPENDENTS["db-a"])
    assert cluster.restart("db-a")
    assert _wait(lambda: all(r for r, _ in cluster.probe_all().values()))


def test_slow_dependency_times_out_dependents_and_clears_by_itself(cluster):
    cluster.set_delay("db-a", E.SLOW_DELAY_S)
    assert cluster.alive("db-a")
    assert _wait(lambda: cluster.probe_all()["auth"][1].get("db-a") == "timeout")
    cluster.clear_delay("db-a")
    assert _wait(lambda: all(r for r, _ in cluster.probe_all().values()))


def test_stop_leaves_no_process(tmp_path):
    c = Cluster(tmp_path / "w")
    c.start()
    pids = c.pids().values()
    c.hang("db-a")
    c.stop()
    for pid in pids:
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)


def test_params_scale_every_time_constant_and_keep_counts():
    p, b = E.testbed_params(), Params()
    for f in E._SCALED:
        assert getattr(p, f) == pytest.approx(getattr(b, f) * E.TIME_SCALE), f
    for f in ("debounce", "rule_unready_obs", "unknown_escalate_obs", "isolated_obs", "retry_cap", "blast_auto_max",
              "blast_hard_max", "rate_max_actions"):
        assert getattr(p, f) == getattr(b, f), f
    assert p.p_obs_fp == p.p_obs_fn == p.p_action_fail == 0.0


def test_fault_target_depends_on_seed_and_scenario_only():
    p = E.testbed_params()
    for sc in E.SCENARIOS:
        a = [E.fault_for(sc, s, p)["target"] for s in range(20)]
        assert a == [E.fault_for(sc, s, p)["target"] for s in range(20)]
        assert set(a) <= set(E.POOLS[sc])
    assert all(not DEPS[s] for s in E.POOLS["slow_dep"])


def test_short_episodes_with_the_governed_rule_engine_and_no_controller():
    p = E.testbed_params().with_(horizon=25.0)
    row, tr = E.run_episode("crash", "rg_full_r4s", 0, p)
    assert row["recovered"] == 1 and row["false_restarts"] == 0 and row["needed_restarts"] >= 1
    assert tr["actions"][0]["target"] == row["target"]
    row, _ = E.run_episode("crash", "none", 0, p)
    assert row["recovered"] == 0 and row["n_restarts"] == 0 and row["residual_fault"] == 1


def _rows():
    if not (TB / "runs.csv").exists():
        pytest.skip("testbed not run")
    return list(csv.DictReader(open(TB / "runs.csv")))


def test_released_results_match_the_testbed_freeze():
    rows = _rows()
    env = json.loads((TB / "environment.json").read_text())
    fz = json.loads((TB / "freeze.json").read_text())
    assert env["testbed_code_sha256"] == fz["testbed_code_sha256"] == code_sha256()
    assert env["runs_csv_sha256"] == hashlib.sha256((TB / "runs.csv").read_bytes()).hexdigest()
    assert not env["errors"]
    seeds = set(range(fz["held_out_seeds"][0], fz["held_out_seeds"][1] + 1))
    assert not seeds & set(fz["dev_seeds"])
    for sc in E.SCENARIOS:
        for ct in E.CONTROLLERS:
            cell = [r for r in rows if r["scenario"] == sc and r["controller"] == ct]
            assert {int(r["seed"]) for r in cell} == seeds, (sc, ct)
    for r in rows:
        assert (TB / "traces" / f"{r['scenario']}__{r['controller']}__{r['seed']}.json").exists()


def test_every_controller_faced_the_same_fault_per_seed():
    rows = _rows()
    by = {}
    for r in rows:
        by.setdefault((r["scenario"], r["seed"]), set()).add(r["target"])
    assert all(len(v) == 1 for v in by.values())
