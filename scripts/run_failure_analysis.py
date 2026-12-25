#!/usr/bin/env python3
"""Trace the full declarative controller on seeds 0..N-1 and tabulate failure modes from the audit trace."""
import csv
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from shcsim.config import Params  # noqa: E402
from shcsim.experiment import run_one  # noqa: E402
from shcsim.runner import MAIN_BASE  # noqa: E402
from shcsim.scenarios import SCENARIOS  # noqa: E402


def one(args):
    sc, seed = args
    row, tr = run_one(sc, "declarative", MAIN_BASE + seed, Params(), trace=True)
    c = Counter()
    acts = sorted((a for a in tr["actions"] if a["actor"] == "auto" and not a["rollback"]), key=lambda a: a["t_start"])
    for e in tr["audit"]:
        c[f"ev:{e['ev']}"] += 1
        if e["ev"] == "escalate":
            c[f"escalate:{e['reason']}"] += 1
        if e["ev"] in ("verification_failed", "verification_inconclusive"):
            prior = [a for a in acts if a["target"] == e["service"] and a["t_start"] <= e["t"]]
            if prior:
                kind = "good_action_flagged" if prior[-1]["needed"] else "harmful_action_caught"
                c[f"{e['ev']}:{kind}"] += 1
    c["runs"] += 1
    c["runs_not_recovered"] += 1 - int(row["recovered"])
    return sc, c


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 500
    jobs = [(sc, s) for sc in SCENARIOS for s in range(n)]
    with Pool() as pool:
        res = pool.map(one, jobs, chunksize=32)
    tot = {sc: Counter() for sc in SCENARIOS}
    for sc, c in res:
        tot[sc].update(c)
    keys = sorted({k for c in tot.values() for k in c})
    with open(ROOT / "results" / "failure_modes.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["scenario"] + keys)
        for sc in SCENARIOS:
            w.writerow([sc] + [tot[sc].get(k, 0) for k in keys])
    print("wrote failure_modes.csv")
