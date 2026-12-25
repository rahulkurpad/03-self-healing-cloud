#!/usr/bin/env python3
"""Testbed summaries, LaTeX tables, number macros and the trace figure from results/testbed/ (skips if not run)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from shctestbed import analysis as A  # noqa: E402

TB, PAPER = ROOT / "results" / "testbed", ROOT / "paper"
src = Path(sys.argv[1]) if len(sys.argv) > 1 else TB

if __name__ == "__main__":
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
