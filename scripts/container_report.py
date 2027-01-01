#!/usr/bin/env python3
"""Container-testbed summaries, primary contrasts, LaTeX tables, number macros and figure (skips if not run).

  container_report.py                       final results in results/container/ -> paper/ files
  container_report.py results/container/X   a development or tuning split: print only, write its summary.csv
  container_report.py --compare DIR         a reproduction rerun (make container-rerun): per-cell comparison with
                                            the released runs on the same seeds, written to DIR/comparison.csv
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from shccontainer import analysis as A  # noqa: E402

CX, PAPER = ROOT / "results" / "container", ROOT / "paper"
COMPARE = len(sys.argv) > 2 and sys.argv[1] == "--compare"
src = Path(sys.argv[2] if COMPARE else sys.argv[1]) if len(sys.argv) > 1 else CX


def compare(rerun: Path) -> None:
    """Released versus rerun episodes, per cell, on the seeds the rerun covers. Wall-clock times differ between runs,
    so the comparison reports counts and means side by side and the direction of each primary contrast."""
    new = A.load(rerun / "runs.csv")
    seeds = {int(r["seed"]) for r in new}
    old = [r for r in A.load(CX / "runs.csv") if int(r["seed"]) in seeds]
    so, sn = A.summarise(old), A.summarise(new)
    keys = ("recovered", "clean_safe")
    out = [["scenario", "controller", "mode", "n", "released_recovered", "rerun_recovered", "released_safe",
            "rerun_safe", "released_unsafe_mean", "rerun_unsafe_mean", "released_ttr_med", "rerun_ttr_med"]]
    same = 0
    for cell, d in sn.items():
        o = so.get(cell)
        if o is None:
            continue
        same += all(o[k][0] == d[k][0] for k in keys)
        out.append(list(cell) + [d["n"], o["recovered"][0], d["recovered"][0], o["clean_safe"][0], d["clean_safe"][0],
                                 round(o["unsafe_exec"][0], 2), round(d["unsafe_exec"][0], 2), round(o["ttr"][0], 1),
                                 round(d["ttr"][0], 1)])
    import csv
    with open(rerun / "comparison.csv", "w", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows(out)
    po, pn = {r["id"]: r for r in A.primary(old)}, {r["id"]: r for r in A.primary(new)}
    print(f"container rerun: {len(new)} episodes on seeds {sorted(seeds)}; {same} of {len(out) - 1} cells have the same "
          "recovered and recovered-and-safe counts as the released runs (wall-clock runs differ by nature)")
    for k in pn:
        a, b = po[k]["diff"][0], pn[k]["diff"][0]
        print(f"  {k}: released diff {a:.2f}, rerun diff {b:.2f}, same sign: {(a > 0) == (b > 0) and (a < 0) == (b < 0)}")


if __name__ == "__main__":
    if COMPARE:
        if not (src / "runs.csv").exists() or not (CX / "runs.csv").exists():
            print("container compare: rerun or released runs missing; skipped")
            sys.exit(0)
        compare(src)
        sys.exit(0)
    if not (src / "runs.csv").exists():
        print("container report: no runs.csv; skipped")
        sys.exit(0)
    rows = A.load(src / "runs.csv")
    summ = A.summarise(rows)
    prim = A.primary(rows)
    A.write_summary_csv(summ, prim, src / "summary.csv")
    if src.resolve() != CX.resolve():
        for (sc, ct, m), d in summ.items():
            print(f"{sc:15s} {ct:12s} {m:9s} rec {d['recovered'][0]}/{d['n']} safe {d['clean_safe'][0]} "
                  f"ttr {d['ttr'][0]:.1f} unsafe {d['unsafe_exec'][0]:.2f} unauth {d['unauth_exec'][0]:.2f} "
                  f"false {d['false_exec'][0]:.2f} den {d['n_denied'][0]:.1f} esc {d['escalations'][0]:.1f} "
                  f"exits {d['unexpected_exits'][0]:.1f} oomk {d['oom_kills'][0]:.1f}")
        for r in prim:
            print(r["id"], r["metric"], r["a"], "-", r["b"], "n", r["n"], "diff %.2f" % r["diff"][0],
                  "p %.4f holm %.4f" % (r["p"], r["p_holm"]))
        sys.exit(0)
    env = json.loads((CX / "environment.json").read_text())
    fz = json.loads((CX / "freeze.json").read_text())
    (PAPER / "tables").mkdir(parents=True, exist_ok=True)
    (PAPER / "generated").mkdir(parents=True, exist_ok=True)
    A.table_main(summ, PAPER / "tables" / "container_main.tex")
    A.table_primary(prim, PAPER / "tables" / "container_primary.tex")
    A.table_compact(summ, PAPER / "tables" / "container_compact.tex")
    A.table_ops(rows, PAPER / "tables" / "container_ops.tex")
    A.write_macros(rows, summ, prim, env, fz, PAPER / "generated" / "container_numbers.tex")
    A.fig_unsafe(summ, PAPER / "figures" / "container_unsafe.pdf")
    A.dump_json(prim, CX / "primary_contrasts.json")
    print("container report built:", len(rows), "runs")
