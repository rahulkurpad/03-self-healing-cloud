#!/usr/bin/env python3
"""Build summaries, LaTeX tables, number macros and figures from results/*.csv."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import numpy as np  # noqa: E402

from shcsim import analysis as A  # noqa: E402
from shcsim import figures as F  # noqa: E402
from shcsim.config import Params  # noqa: E402

R, PAPER = ROOT / "results", ROOT / "paper"
(PAPER / "figures").mkdir(parents=True, exist_ok=True)
(PAPER / "tables").mkdir(parents=True, exist_ok=True)
(PAPER / "generated").mkdir(parents=True, exist_ok=True)

rows = A.load_rows(R / "raw_runs.csv")
cube = A.Cube(rows)
summ = A.build_summary(cube)
paired = A.build_paired(cube)
gaps = A.build_gaps(cube)
A.write_summary_csv(summ, paired, R / "summary.csv", R / "paired_vs_declarative.csv")
srows = A.sweep_summary(A.load_rows(R / "sweeps_raw.csv"))
A.write_sweep_csv(srows, R / "sweeps_summary.csv")

T = PAPER / "tables"
A.table_clean_main(summ, T / "clean_main.tex")
A.table_ttr_main(summ, T / "ttr_main.tex")
A.table_ladder(summ, T / "ladder.tex")
A.table_ablation(summ, T / "ablation.tex")
A.table_pooled(summ, T / "pooled.tex")
A.table_paired(paired, T / "paired.tex")
A.table_paired_clean(paired, T / "paired_clean.tex")
A.table_variants(summ, T / "variants.tex")
A.table_rules_lite(summ, T / "rules_lite.tex")
A.table_sweep_ranges(srows, T / "sweep_ranges.tex")
A.table_params(Params(), T / "params.tex")

Fg = PAPER / "figures"
F.fig_architecture(Fg / "architecture.pdf")
F.fig_ecdf(cube, Fg / "ecdf_ttr.pdf")
F.fig_false_actions(cube, summ, Fg / "false_actions.pdf")
F.fig_heatmap(summ, Fg / "heatmap_clean.pdf")
F.fig_ablation(summ, Fg / "ablation.pdf")
F.fig_variants(summ, Fg / "variants.pdf")
F.fig_sweeps(srows, Fg / "sweeps.pdf")
_x = cube.v("ttr", "correlated", "declarative")
tl_seed = int(cube.seeds[int(np.argmin(np.abs(_x - np.median(_x))))])
tl = F.fig_timeline(Fg / "timeline.pdf", seed=tl_seed)

env = json.loads((R / "environment.json").read_text())
fz = json.loads((R / "freeze.json").read_text())
extra = A.extra_macros(cube, env, fz)
extra["tlSeed"] = tl_seed
for ct, d in tl.items():
    extra[f"tl{A.CT_SHORT[ct]}Ttr"] = f"{d['ttr']:.0f}"
    extra[f"tl{A.CT_SHORT[ct]}Peak"] = f"{d['peak']:.0f}"
A.write_macros(summ, paired, gaps, extra, PAPER / "generated" / "numbers.tex")
A.write_sweep_macros(srows, R / "failure_modes.csv", PAPER / "generated" / "numbers.tex")
if (R / "failure_modes.csv").exists():
    A.table_failure(R / "failure_modes.csv", T / "failure.tex")
A.headline_md(summ, gaps, R / "headline.md")
print("report built:", len(summ), "summary cells")
