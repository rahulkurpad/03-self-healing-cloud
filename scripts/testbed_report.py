#!/usr/bin/env python3
"""Testbed summaries, LaTeX tables, number macros and the trace figure from results/testbed/ (skips if not run)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from shctestbed import analysis as A  # noqa: E402

TB, PAPER = ROOT / "results" / "testbed", ROOT / "paper"
COMPARE = len(sys.argv) > 2 and sys.argv[1] == "--compare"
src = Path(sys.argv[2] if COMPARE else sys.argv[1]) if len(sys.argv) > 1 else TB


def compare(rerun: Path) -> None:
    """Released versus rerun cells on the rerun's seeds: recovered and clean counts side by side (wall-clock runs
    reproduce decisions in distribution, not to the millisecond)."""
    new = A.load(rerun / "runs.csv")
    seeds = {int(r["seed"]) for r in new}
    old = [r for r in A.load(TB / "runs.csv") if int(r["seed"]) in seeds]
    so, sn = A.summarise(old), A.summarise(new)
    lines, same = ["scenario,controller,n,released_recovered,rerun_recovered,released_clean,rerun_clean"], 0
    for cell, d in sn.items():
        o = so[cell]
        same += o["recovered"][0] == d["recovered"][0] and o["clean"][0] == d["clean"][0]
        lines.append(f"{cell[0]},{cell[1]},{d['recovered'][1]},{o['recovered'][0]},{d['recovered'][0]},"
                     f"{o['clean'][0]},{d['clean'][0]}")
    (rerun / "comparison.csv").write_text("\n".join(lines) + "\n")
    print(f"testbed rerun: {len(new)} episodes on seeds {sorted(seeds)}; {same} of {len(sn)} cells have the same "
          "recovered and clean counts as the released runs")


if __name__ == "__main__":
    if COMPARE:
        if not (src / "runs.csv").exists():
            print("testbed compare: no rerun; skipped")
            sys.exit(0)
        compare(src)
        sys.exit(0)
    if not (src / "runs.csv").exists():
        print("testbed report: no runs.csv; skipped")
        sys.exit(0)
    rows = A.load(src / "runs.csv")
    summ, pr = A.summarise(rows), A.paired(rows)
    A.write_summary_csv(summ, pr, src / "summary.csv")
    if src != TB:  # development grid: print only, never write paper files
        for (sc, ct), d in summ.items():
            print(sc, ct, "rec", d["recovered"][:2], "clean", d["clean"][:2], "ttr", [round(x, 1) for x in d["ttr"]],
                  "fr", round(d["false_restarts"][0], 2), "esc", round(d["escalations"][0], 1))
        sys.exit(0)
    env = json.loads((TB / "environment.json").read_text())
    fz = json.loads((TB / "freeze.json").read_text())
    (PAPER / "tables").mkdir(parents=True, exist_ok=True)
    (PAPER / "generated").mkdir(parents=True, exist_ok=True)
    A.table_main(summ, PAPER / "tables" / "testbed_main.tex")
    A.table_paired(pr, PAPER / "tables" / "testbed_paired.tex")
    A.write_macros(rows, summ, pr, env, fz, PAPER / "generated" / "testbed_numbers.tex")
    A.fig_traces(TB / "traces", fz["held_out_seeds"][0], PAPER / "figures" / "testbed_traces.pdf")
    print("testbed report built:", len(rows), "runs")
