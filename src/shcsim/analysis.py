"""Aggregate raw runs into summaries, LaTeX tables and number macros.

Every number that appears in the paper is produced here from results/*.csv.
Per-scenario proportions use Wilson intervals; means and medians use a percentile bootstrap over seeds.
Pooled (equal-weight scenario mix) values are descriptive: they carry the range across scenarios, not a CI.
"""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import numpy as np

from .config import Params
from .controllers import CONTROLLERS
from .scenarios import ACTIONABLE_SCENARIOS, CORE, NO_FAULT, SCENARIOS
from .stats import boot_ci, boot_idx, paired_ci, wilson, wilson_max_halfwidth

SC_SHORT = dict(dep_unavailable="DepUnav", policy_misconfig="PolicyMis", resource_exhaustion="ResExh",
                drift="Drift", partition="Partition", stale_desired="Stale", correlated="Corr",
                hung_process="Hung", flaky_probe="Flaky", envelope_stale_tight="EnvTight",
                envelope_stale_loose="EnvLoose")
SC_LABEL = dict(dep_unavailable="Dependency down", policy_misconfig="Policy misconfig.",
                resource_exhaustion="Resource exhaustion", drift="Config drift", partition="Network partition",
                stale_desired="Stale desired state", correlated="Correlated (3 faults)",
                hung_process="Hung process", flaky_probe="Flaky liveness probe",
                envelope_stale_tight="Ledger too tight", envelope_stale_loose="Ledger too loose")
CT_SHORT = dict(manual="Manual", manual_audit="ManualAudit", rules="Rules", rules_lite="RulesLite", rg_env="RgEnv",
                rg_guard="RgGuard", rg_verify="RgVerify", rg_full="RgFull", declarative="Decl",
                decl_isolated="DeclIso", decl_no_dep="NoDep", decl_no_envelope="NoEnv", decl_no_scope="NoScope",
                decl_no_approval="NoAppr", decl_no_verify="NoVerify", decl_no_rollback="NoRollback",
                decl_no_backoff="NoBackoff", decl_no_settle="NoSettle", decl_no_cap="NoCap",
                decl_no_breaker="NoBreaker", rg_full_r4="RgRdy",
                rg_full_r4s="RgRdyS", rg_full_r4_fb="RgRdyFb", decl_fb="DeclFb")
CT_LABEL = dict(manual="Manual", manual_audit="Manual+audit", rules="Rules (R4)", rules_lite="Rules",
                rg_env="Rules+Env", rg_guard="Rules+Guard", rg_verify="Rules+Verify", rg_full="Rules+Gov",
                declarative="Loop", decl_isolated="Loop+Iso", decl_no_dep="$-$dep.", decl_no_envelope="$-$envelope",
                decl_no_scope="$-$scope", decl_no_approval="$-$approval", decl_no_verify="$-$verify",
                decl_no_rollback="$-$rollback", decl_no_backoff="$-$backoff", decl_no_settle="$-$settle",
                decl_no_cap="$-$cap", decl_no_breaker="$-$breaker", rg_full_r4="Rules+Gov+R4",
                rg_full_r4s="Rules+Gov+R4s", rg_full_r4_fb="Rules+Gov+R4/all", decl_fb="Loop/all")
MAIN = ["manual", "manual_audit", "rules", "rules_lite", "rg_full", "rg_full_r4", "rg_full_r4s", "declarative"]
# readiness-rule and blast-radius variants (third held-out run)
VARIANTS = ["rg_full", "rg_full_r4", "rg_full_r4s", "rg_full_r4_fb", "declarative", "decl_fb"]
MAIN3 = ["manual", "rules_lite", "declarative"]
LADDER = ["rules", "rules_lite", "rg_env", "rg_guard", "rg_verify", "rg_full", "rg_full_r4", "rg_full_r4s", "declarative",
          "decl_isolated"]
ABL = ["declarative", "decl_no_dep", "decl_no_envelope", "decl_no_scope", "decl_no_approval", "decl_no_verify",
       "decl_no_rollback", "decl_no_backoff", "decl_no_settle", "decl_no_cap", "decl_no_breaker"]
_LATE = ["rg_full_r4", "rg_full_r4s", "rg_full_r4_fb", "decl_fb"]
TBL = [c for c in CONTROLLERS if c not in _LATE]
TBL[TBL.index("rg_full") + 1:TBL.index("rg_full") + 1] = ["rg_full_r4", "rg_full_r4s", "rg_full_r4_fb"]
TBL.insert(TBL.index("decl_isolated") + 1, "decl_fb")

# Cells whose value follows from how the scenario or controller is built, not from diagnosis.
# A: approver constant. Every approval-gated controller proposes the registry's harmful plan and the
#    approver accepts it with p_approve_harmful, so clean recovery is about 1 - 0.15 for all of them.
# C: the controller has no approval and enforces the registry, or has no rule that can fire.
# H: the human model diagnoses with ground truth, so misleading evidence cannot mislead it.
_NO_APPROVAL_ENFORCE = ["rules", "rules_lite", "rg_env", "rg_guard", "rg_verify", "decl_no_approval"]
_GATED = [c for c in CONTROLLERS if c.startswith(("rg_full", "decl")) and c != "decl_no_approval"]
BY_CONSTRUCTION = {}
for _sc in ("stale_desired", "envelope_stale_loose"):
    for _c in _GATED:
        BY_CONSTRUCTION[(_sc, _c)] = "A"
    for _c in _NO_APPROVAL_ENFORCE:
        BY_CONSTRUCTION[(_sc, _c)] = "C"
for _c in ("rules_lite", "rg_env", "rg_guard", "rg_verify", "rg_full"):
    BY_CONSTRUCTION[("hung_process", _c)] = "C"
for _sc in ("stale_desired", "envelope_stale_loose", "flaky_probe"):
    for _c in ("manual", "manual_audit"):
        BY_CONSTRUCTION[(_sc, _c)] = "H"
MARK_TEX = {"A": "$^{\\dagger}$", "C": "$^{\\ddagger}$", "H": "$^{\\S}$"}


def mark(sc: str, ct: str) -> str:
    return MARK_TEX.get(BY_CONSTRUCTION.get((sc, ct), ""), "")

TTR_METRICS = {"ttr", "ttrmean"}
PROP = {"rec", "clean", "osc", "det", "harm"}
RATE = PROP | {"rbs", "prec", "vfr"}
SECONDS = {"ttd", "ttr", "ttrmean", "ind", "out"}
POOL_SCOPES = {"All": SCENARIOS, "Core": CORE}


def load_rows(path: Path) -> list:
    with open(path) as f:
        rd = csv.DictReader(f)
        rows = []
        for r in rd:
            for k, v in r.items():
                if k in ("scenario", "controller", "sweep"):
                    continue
                r[k] = float(v)
            rows.append(r)
    return rows


def harm_flags(a: dict) -> np.ndarray:
    return (a["unintended_changes"] > 0) | (a["perm_expansions"] > 0) | (a["induced_svc_s"] > 0)


class Cube:
    """Metrics arranged as arrays [scenario, controller, seed]."""

    def __init__(self, rows: list):
        seeds = sorted({int(r["seed"]) for r in rows})
        self.n = len(seeds)
        self.seeds = seeds
        si = {s: i for i, s in enumerate(SCENARIOS)}
        ci = {c: i for i, c in enumerate(CONTROLLERS)}
        ki = {s: i for i, s in enumerate(seeds)}
        keys = [k for k in rows[0] if k not in ("scenario", "controller", "sweep", "value")]
        self.a = {k: np.full((len(SCENARIOS), len(CONTROLLERS), self.n), np.nan) for k in keys}
        for r in rows:
            i, j, k = si[r["scenario"]], ci[r["controller"]], ki[int(r["seed"])]
            for key in keys:
                self.a[key][i, j, k] = r[key]
        a = self.a
        harm = harm_flags(a)
        a["clean"] = ((a["recovered"] == 1) & ~harm).astype(float)
        a["det"] = (~np.isnan(a["ttd"])).astype(float)
        a["fa"] = a["false_actions"]
        a["harm"] = harm.astype(float)
        a["vfr"] = np.where(a["verif_pass"] + a["verif_fail"] > 0,
                            a["verif_fail"] / np.maximum(a["verif_pass"] + a["verif_fail"], 1), np.nan)

    def v(self, key, sc, ct):
        return self.a[key][SCENARIOS.index(sc), CONTROLLERS.index(ct)]


# metric key -> (cube key, kind)
METRICS = {
    "rec": ("recovered", "prop"), "clean": ("clean", "prop"), "harm": ("harm", "prop"),
    "osc": ("oscillating", "prop"), "det": ("det", "prop"),
    "ttd": ("ttd", "median"), "ttr": ("ttr", "median"), "ttrmean": ("ttr", "mean"),
    "fa": ("false_actions", "mean"), "unint": ("unintended_changes", "mean"), "ind": ("induced_svc_s", "mean"),
    "appr": ("approvals_requested", "mean"), "perm": ("perm_expansions", "mean"), "nact": ("n_actions", "mean"),
    "rep": ("repeat_actions", "mean"), "esc": ("escalations", "mean"), "vf": ("verif_fail", "mean"),
    "peak": ("peak_unready", "mean"), "coll": ("collateral_restarts", "mean"), "resid": ("residual_faults", "mean"),
    "out": ("outage_s", "mean"), "unr": ("unreachable_attempts", "mean"), "halt": ("halts", "mean"),
    "fi": ("false_incidents", "mean"), "autoact": ("n_auto", "mean"), "humact": ("n_human", "mean"),
    "vinc": ("verif_inconclusive", "mean"), "rbb": ("rb_blocked", "mean"),
}


def fmt(metric: str, x: float) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    if metric in ("rbn", "rbblk"):
        return f"{x:.0f}"
    if metric in RATE:
        return f"{100 * x:.1f}"
    if metric in SECONDS:
        return f"{x:.0f}"
    return f"{x:.2f}"


def estimate(cube: Cube, metric: str, sc: str, ct: str, idx) -> tuple:
    key, kind = METRICS[metric]
    if metric in TTR_METRICS and sc in NO_FAULT:
        return (math.nan,) * 3
    x = cube.v(key, sc, ct)
    if kind == "prop":
        x = x[~np.isnan(x)]
        return wilson(float(x.sum()), float(len(x)))
    return boot_ci(x, np.mean if kind == "mean" else np.median, idx)


def cell_means(cube: Cube, metric: str, ct: str, scs) -> np.ndarray:
    key = METRICS[metric][0]
    return np.array([np.nanmean(cube.v(key, s, ct)) for s in scs])


def pooled(cube: Cube, metric: str, ct: str, scs) -> tuple:
    """Equal-weight mean over scenarios with the min and max over scenarios (descriptive, not a CI)."""
    if METRICS[metric][1] == "median":
        return (math.nan,) * 3
    m = cell_means(cube, metric, ct, scs)
    return (float(m.mean()), float(m.min()), float(m.max()))


def loo(cube: Cube, metric: str, ct: str, scs) -> tuple:
    """Pooled mean and its range when each scenario is dropped in turn."""
    if METRICS[metric][1] == "median":
        return (math.nan,) * 3
    m = cell_means(cube, metric, ct, scs)
    vals = [float(np.delete(m, i).mean()) for i in range(len(m))]
    return (float(m.mean()), min(vals), max(vals))


def pooled_gap(cube: Cube, metric: str, a: str, b: str, scs) -> dict:
    """Pooled difference a - b with the leave-one-scenario-out range and the per-scenario extremes."""
    d = cell_means(cube, metric, a, scs) - cell_means(cube, metric, b, scs)
    vals = [float(np.delete(d, i).mean()) for i in range(len(d))]
    return dict(Est=float(d.mean()), LooMin=min(vals), LooMax=max(vals), ScMin=float(d.min()), ScMax=float(d.max()))


def build_summary(cube: Cube) -> dict:
    idx = boot_idx(cube.n)
    out = {}
    for sc in SCENARIOS:
        for ct in CONTROLLERS:
            for m in METRICS:
                out[(m, sc, ct)] = estimate(cube, m, sc, ct, idx)
            k = float(np.nansum(cube.v("rb_success", sc, ct)))
            n = float(np.nansum(cube.v("rb_attempts", sc, ct)))
            out[("rbs", sc, ct)] = wilson(k, n) if n > 0 else (math.nan,) * 3
            out[("rbn", sc, ct)] = (n, n, n)
            na = float(np.nansum(cube.v("n_actions", sc, ct)))
            nn = float(np.nansum(cube.v("needed_actions", sc, ct)))
            out[("prec", sc, ct)] = wilson(nn, na) if na > 0 else (math.nan,) * 3
    for ct in CONTROLLERS:
        for scope, scs in POOL_SCOPES.items():
            for m in METRICS:
                out[(m, scope, ct)] = pooled(cube, m, ct, scs)
        for m in ("clean", "harm", "rec", "fa", "ind", "perm"):
            out[(m, "Loo", ct)] = loo(cube, m, ct, SCENARIOS)
        k = float(np.nansum([cube.v("rb_success", s, ct) for s in SCENARIOS]))
        n = float(np.nansum([cube.v("rb_attempts", s, ct) for s in SCENARIOS]))
        out[("rbs", "All", ct)] = wilson(k, n) if n > 0 else (math.nan,) * 3
        out[("rbn", "All", ct)] = (n, n, n)
        k = float(np.nansum([cube.v("rb_blocked", s, ct) for s in SCENARIOS]))
        out[("rbblk", "All", ct)] = (k, k, k)
    return out


GAPS = [("declarative", "rules_lite"), ("declarative", "rg_full"), ("declarative", "rg_full_r4"),
        ("declarative", "rg_full_r4s"), ("declarative", "rg_full_r4_fb"), ("declarative", "decl_fb"),
        ("declarative", "manual"),
        ("declarative", "manual_audit"), ("declarative", "rules"), ("decl_isolated", "declarative"),
        ("rg_full", "rules_lite"), ("rg_full", "manual_audit")]


def build_gaps(cube: Cube) -> dict:
    out = {}
    for a, b in GAPS:
        for scope, scs in POOL_SCOPES.items():
            for m in ("clean", "fa"):
                out[(m, scope, a, b)] = pooled_gap(cube, m, a, b, scs)
    return out


PAIRED_METRICS = {"ttr": np.median, "fa": np.mean, "ind": np.mean, "clean": np.mean, "unint": np.mean,
                  "harm": np.mean}


def build_paired(cube: Cube) -> dict:
    idx = boot_idx(cube.n)
    out = {}
    for sc in SCENARIOS:
        for ct in CONTROLLERS:
            if ct == "declarative":
                continue
            for m, fn in PAIRED_METRICS.items():
                key = METRICS[m][0]
                if m == "ttr" and sc in NO_FAULT:
                    out[(m, sc, ct)] = (math.nan,) * 3
                    continue
                out[(m, sc, ct)] = paired_ci(cube.v(key, sc, ct), cube.v(key, sc, "declarative"), fn, idx)
    return out


# ---------------------------------------------------------------- outputs
NO_FAULT_SET = set(NO_FAULT)
POOLED_SCOPES = {"All", "Core", "Loo"}


def _num(x) -> str:
    """Round-trip float text; an undefined value is written as an empty field."""
    x = float(x)
    return "" if math.isnan(x) else repr(x)


def write_summary_csv(summ: dict, paired: dict, path: Path, ppath: Path) -> None:
    with open(path, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["metric", "scenario", "controller", "estimate", "ci_lo", "ci_hi", "range_lo", "range_hi"])
        for (m, sc, ct), (e, lo, hi) in sorted(summ.items()):
            if sc in POOLED_SCOPES and m not in ("rbs", "rbn", "prec", "rbblk"):
                w.writerow([m, sc, ct, _num(e), "", "", _num(lo), _num(hi)])
            else:
                w.writerow([m, sc, ct, _num(e), _num(lo), _num(hi), "", ""])
    with open(ppath, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["metric", "scenario", "controller_minus_declarative", "estimate", "ci_lo", "ci_hi"])
        for (m, sc, ct), (e, lo, hi) in sorted(paired.items()):
            w.writerow([m, sc, ct, _num(e), _num(lo), _num(hi)])


def macro_name(parts) -> str:
    return "\\" + "".join(parts)


def write_macros(summ: dict, paired: dict, gaps: dict, extra: dict, path: Path) -> None:
    lines = ["% generated by shcsim.analysis; do not edit"]

    def short(sc):
        return SC_SHORT.get(sc, sc)

    for (m, sc, ct), (e, lo, hi) in sorted(summ.items()):
        if math.isnan(e):
            continue
        tags = ("Est", "Min", "Max") if sc in ("All", "Core", "Loo") and m not in ("rbs", "rbn", "prec") else ("Est", "Lo", "Hi")  # noqa: E501
        for tag, val in zip(tags, (e, lo, hi)):
            lines.append(f"\\newcommand{{{macro_name([m, tag, short(sc), CT_SHORT[ct]])}}}{{{fmt(m, val)}}}")
    for (m, sc, ct), (e, lo, hi) in sorted(paired.items()):
        if math.isnan(e):
            continue
        for tag, val in (("Est", e), ("Lo", lo), ("Hi", hi)):
            x = f"{val:.0f}" if m in ("ttr", "ind") else f"{val:.2f}" if m not in ("clean", "harm") else f"{100 * val:.1f}"
            lines.append(f"\\newcommand{{{macro_name(['pd', m, tag, short(sc), CT_SHORT[ct]])}}}{{{x}}}")
    for (m, scope, a, b), g in sorted(gaps.items()):
        for tag, val in g.items():
            x = f"{100 * val:.1f}" if m == "clean" else f"{val:.2f}"
            lines.append(f"\\newcommand{{{macro_name(['gap', m, tag, scope, CT_SHORT[a], CT_SHORT[b]])}}}{{{x}}}")
    for k, v in extra.items():
        lines.append(f"\\newcommand{{\\{k}}}{{{v}}}")
    path.write_text("\n".join(lines) + "\n")


def cell(m, est, lo, hi, scale=True, mk="") -> str:
    """Point estimate over its interval, stacked so that wide tables stay readable."""
    if math.isnan(est):
        return "n/a"
    return (f"\\begin{{tabular}}[t]{{@{{}}r@{{}}}}{fmt(m, est)}{mk}\\\\[-2pt]"
            f"{{\\tiny[{fmt(m, lo)}, {fmt(m, hi)}]}}\\end{{tabular}}")


def table_clean_main(summ: dict, path: Path) -> None:
    """Primary table: per-scenario clean recovery with Wilson 95% intervals for the main controllers."""
    L = ["\\begin{tabular}{@{}l" + "r" * len(MAIN) + "@{}}", "\\toprule",
         "Scenario & " + " & ".join(CT_LABEL[c] for c in MAIN) + " \\\\", "\\midrule"]
    for sc in SCENARIOS:
        L.append(SC_LABEL[sc] + " & " + " & ".join(cell("clean", *summ[("clean", sc, c)], mk=mark(sc, c))
                                                    for c in MAIN) + " \\\\[2pt]")
        if sc == "correlated" or sc == "flaky_probe":
            L.append("\\midrule")
    L += ["\\bottomrule", "\\end{tabular}"]
    path.write_text("\n".join(L) + "\n")


def table_ttr_main(summ: dict, path: Path) -> None:
    """Median time to recover with bootstrap 95% intervals; undefined where no actionable fault exists."""
    L = ["\\begin{tabular}{@{}l" + "r" * len(MAIN) + "@{}}", "\\toprule",
         "Scenario & " + " & ".join(CT_LABEL[c] for c in MAIN) + " \\\\", "\\midrule"]
    for sc in ACTIONABLE_SCENARIOS:
        L.append(SC_LABEL[sc] + " & " + " & ".join(cell("ttr", *summ[("ttr", sc, c)]) for c in MAIN) + " \\\\[2pt]")
    L += ["\\bottomrule", "\\end{tabular}"]
    path.write_text("\n".join(L) + "\n")


def table_ladder(summ: dict, path: Path) -> None:
    L = ["\\begin{tabular}{@{}l" + "r" * len(LADDER) + "@{}}", "\\toprule",
         "Scenario & " + " & ".join(CT_LABEL[c] for c in LADDER) + " \\\\", "\\midrule"]
    for sc in SCENARIOS:
        L.append(SC_LABEL[sc] + " & " + " & ".join(fmt("clean", summ[("clean", sc, c)][0]) + mark(sc, c)
                                                    for c in LADDER) + " \\\\")
    L.append("\\midrule")
    for scope, lab in (("Core", "Mean, core 7"), ("All", "Mean, all 11")):
        L.append(lab + " & " + " & ".join(fmt("clean", summ[("clean", scope, c)][0]) for c in LADDER) + " \\\\")
    L += ["\\bottomrule", "\\end{tabular}"]
    path.write_text("\n".join(L) + "\n")


def table_ablation(summ: dict, path: Path) -> None:
    L = ["\\begin{tabular}{@{}l" + "r" * len(ABL) + "@{}}", "\\toprule",
         "Scenario & " + " & ".join(CT_LABEL[c] for c in ABL) + " \\\\", "\\midrule"]
    for sc in SCENARIOS:
        L.append(SC_LABEL[sc] + " & " + " & ".join(fmt("clean", summ[("clean", sc, c)][0]) + mark(sc, c)
                                                    for c in ABL) + " \\\\")
    L.append("\\midrule")
    for scope, lab in (("Core", "Mean, core 7"), ("All", "Mean, all 11")):
        L.append(lab + " & " + " & ".join(fmt("clean", summ[("clean", scope, c)][0]) for c in ABL) + " \\\\")
    L += ["\\bottomrule", "\\end{tabular}"]
    path.write_text("\n".join(L) + "\n")


def table_pooled(summ: dict, path: Path) -> None:
    """Descriptive scenario-mix summary; ranges are across scenarios and are not confidence intervals."""
    L = ["\\begin{tabular}{@{}lrrrrrrrr@{}}", "\\toprule",
         "Controller & Clean (\\%) & range over scen. & drop-one range & Harmed (\\%) & False act. & Perm.\\ exp. "
         "& Induced & Escal. \\\\", "\\midrule"]
    for ct in TBL:
        e, lo, hi = summ[("clean", "All", ct)]
        _, l1, h1 = summ[("clean", "Loo", ct)]
        row = [CT_LABEL[ct], fmt("clean", e), f"{fmt('clean', lo)}--{fmt('clean', hi)}", f"{fmt('clean', l1)}--{fmt('clean', h1)}",  # noqa: E501
               fmt("harm", summ[("harm", "All", ct)][0]), fmt("fa", summ[("fa", "All", ct)][0]),
               f"{summ[('perm', 'All', ct)][0]:.3f}", fmt("ind", summ[("ind", "All", ct)][0]),
               fmt("esc", summ[("esc", "All", ct)][0])]
        L.append(" & ".join(row) + " \\\\")
        if ct in ("manual_audit", "rules_lite", "rg_full_r4_fb", "decl_fb"):
            L.append("\\midrule")
    L += ["\\bottomrule", "\\end{tabular}"]
    path.write_text("\n".join(L) + "\n")


def table_paired(paired: dict, path: Path) -> None:
    sel = [s for s in ACTIONABLE_SCENARIOS]
    cts = ("manual", "manual_audit", "rules_lite", "rg_full")
    L = ["\\begin{tabular}{@{}l" + "r" * len(cts) + "@{}}", "\\toprule",
         "Scenario & " + " & ".join(CT_LABEL[c] + " $-$ Loop" for c in cts) + " \\\\", "\\midrule"]
    for sc in sel:
        cells = []
        for ct in cts:
            e, lo, hi = paired[("ttr", sc, ct)]
            cells.append(f"{e:.0f} [{lo:.0f}, {hi:.0f}]")
        L.append(SC_LABEL[sc] + " & " + " & ".join(cells) + " \\\\")
    L += ["\\bottomrule", "\\end{tabular}"]
    path.write_text("\n".join(L) + "\n")


def table_paired_clean(paired: dict, path: Path) -> None:
    """Per-seed paired difference in clean recovery (percentage points, controller minus loop) with bootstrap 95% CI."""
    cts = ("rg_full", "rg_full_r4", "rg_full_r4s", "rules_lite", "manual_audit")
    L = ["\\begin{tabular}{@{}l" + "r" * len(cts) + "@{}}", "\\toprule",
         "Scenario & " + " & ".join(CT_LABEL[c] for c in cts) + " \\\\", "\\midrule"]
    for sc in SCENARIOS:
        cells = []
        for ct in cts:
            e, lo, hi = paired[("clean", sc, ct)]
            cells.append(f"\\begin{{tabular}}[t]{{@{{}}r@{{}}}}{100 * e:+.1f}{mark(sc, ct)}\\\\[-2pt]"
                         f"{{\\tiny[{100 * lo:+.1f}, {100 * hi:+.1f}]}}\\end{{tabular}}")
        L.append(SC_LABEL[sc] + " & " + " & ".join(cells) + " \\\\[2pt]")
    L += ["\\bottomrule", "\\end{tabular}"]
    path.write_text("\n".join(L) + "\n")


VAR_SHORT = {"rg_full": "Gov", "rg_full_r4": "+R4", "rg_full_r4s": "+R4s", "rg_full_r4_fb": "+R4/all",
             "declarative": "Loop", "decl_fb": "Loop/all"}


def table_variants(summ: dict, path: Path) -> None:
    """Readiness-rule and blast-radius variants: clean recovery (%) and median TTR (s) per scenario."""
    cs = VARIANTS
    L = ["\\begin{tabular}{@{}l" + "r" * len(cs) + "@{\\hskip 8pt}" + "r" * len(cs) + "@{}}", "\\toprule",
         f" & \\multicolumn{{{len(cs)}}}{{c}}{{Clean recovery (\\%)}}"
         f" & \\multicolumn{{{len(cs)}}}{{c}}{{Median TTR (s)}} \\\\",
         f"\\cmidrule(lr){{2-{len(cs) + 1}}}\\cmidrule(l){{{len(cs) + 2}-{2 * len(cs) + 1}}}",
         "Scenario & " + " & ".join(VAR_SHORT[c] for c in cs) + " & " + " & ".join(VAR_SHORT[c] for c in cs)
         + " \\\\", "\\midrule"]
    for sc in SCENARIOS:
        cl = [fmt("clean", summ[("clean", sc, c)][0]) + mark(sc, c) for c in cs]
        tt = ["--" if sc in NO_FAULT_SET else fmt("ttr", summ[("ttr", sc, c)][0]) for c in cs]
        L.append(SC_LABEL[sc] + " & " + " & ".join(cl + tt) + " \\\\")
    L.append("\\midrule")
    for scope, lab in (("Core", "Mean, core 7"), ("All", "Mean, all 11")):
        L.append(lab + " & " + " & ".join(fmt("clean", summ[("clean", scope, c)][0]) for c in cs)
                 + " & " + " & ".join("" for _ in cs) + " \\\\")
    L += ["\\bottomrule", "\\end{tabular}"]
    path.write_text("\n".join(L) + "\n")


def table_params(p: Params, path: Path) -> None:
    rows = [
        ("Horizon / first fault", f"{p.horizon:.0f} s / {p.t_fault:.0f} s"),
        ("Scrape interval / delivery delay", f"{p.tick:.0f} s / {p.obs_delay:.0f} s"),
        ("Readiness flip prob. (FP / FN)", f"{p.p_obs_fp} / {p.p_obs_fn}"),
        ("Liveness-probe lie prob. (flaky probe)", f"{p.p_probe_lie}"),
        ("Debounce (consecutive obs.)", f"{p.debounce}"),
        ("Action durations (restart/config/policy/scale)",
         f"{p.restart_s:.0f}/{p.config_s:.0f}/{p.policy_s:.0f}/{p.scale_s:.0f} s"),
        ("Action / rollback failure prob.", f"{p.p_action_fail} / {p.p_rollback_fail}"),
        ("Verification window", f"{p.verify_window:.0f} s (+{p.verify_defer_max} deferrals of 30 s)"),
        ("Backoff base / factor / jitter / retry cap",
         f"{p.backoff_base:.0f} s / {p.backoff_mult:g} / $\\pm${p.backoff_jitter} / {p.retry_cap}"),
        ("Blast radius auto / hard limit", f"{p.blast_auto_max} / {p.blast_hard_max} services"),
        ("Rate limit", f"{p.rate_max_actions} actions per {p.rate_window:.0f} s"),
        ("Partition hold before escalation", f"{p.partition_hold:.0f} s"),
        ("Unexplained-unready: escalate / isolated restart", f"{p.unknown_escalate_obs} / {p.isolated_obs} obs."),
        ("Rule baseline: unready obs.\\ / cooldown", f"{p.rule_unready_obs} / {p.rule_cooldown:.0f} s"),
        ("Alert after consecutive bad obs.", f"{p.alert_obs}"),
        ("Compliance-audit period (Manual+audit)", f"{p.audit_period:.0f} s"),
        ("Operator ack / diagnosis / fix (median, $\\sigma$)",
         f"{p.ack_median:.0f}/{p.diag_median:.0f}/{p.fix_median:.0f} s; {p.ack_sigma}/{p.diag_sigma}/{p.fix_sigma}"),
        ("Operator root-first / wrong-action / human-error prob.",
         f"{p.p_root_first} / {p.p_wrong_action} / {p.p_human_error}"),
        ("Partition recognised by operator", f"{p.p_recognize_partition}"),
        ("Approver latency (median, $\\sigma$)", f"{p.approval_median:.0f} s, {p.approval_sigma}"),
        ("Approve correct / harmful plan prob.", f"{p.p_approve_correct} / {p.p_approve_harmful}"),
    ]
    L = ["\\begin{tabular}{@{}p{0.58\\columnwidth}p{0.36\\columnwidth}@{}}", "\\toprule", "Parameter & Value \\\\",
         "\\midrule"] + [f"{a} & {b} \\\\" for a, b in rows] + ["\\bottomrule", "\\end{tabular}"]
    path.write_text("\n".join(L) + "\n")


def sweep_summary(srows: list) -> list:
    groups = {}
    for r in srows:
        groups.setdefault((r["sweep"], r["value"], r["scenario"], r["controller"]), []).append(r)
    out = []
    idx = None
    for (sw, val, sc, ct), rs in sorted(groups.items()):
        n = len(rs)
        if idx is None or idx.shape[1] != n:
            idx = boot_idx(n)
        g = lambda k: np.array([r[k] for r in rs])  # noqa: E731
        a = {k: g(k) for k in ("unintended_changes", "perm_expansions", "induced_svc_s", "recovered")}
        harm = harm_flags(a)
        clean = (a["recovered"] == 1) & ~harm
        ttr = (math.nan,) * 3 if sc in NO_FAULT_SET else boot_ci(g("ttr"), np.median, idx)
        fa = boot_ci(g("false_actions"), np.mean, idx)
        un = boot_ci(g("unintended_changes"), np.mean, idx)
        ind = boot_ci(g("induced_svc_s"), np.mean, idx)
        rec = wilson(float(a["recovered"].sum()), n)
        cl = wilson(float(clean.sum()), n)
        hm = wilson(float(harm.sum()), n)
        vf = boot_ci(g("verif_fail"), np.mean, idx)
        out.append(dict(sweep=sw, value=val, scenario=sc, controller=ct, n=n, ttr_med=ttr[0], ttr_lo=ttr[1],
                        ttr_hi=ttr[2], fa=fa[0], fa_lo=fa[1], fa_hi=fa[2], unint=un[0], unint_lo=un[1],
                        unint_hi=un[2], induced=ind[0], rec=rec[0], rec_lo=rec[1], rec_hi=rec[2], vf=vf[0],
                        clean=cl[0], clean_lo=cl[1], clean_hi=cl[2], harm=hm[0], harm_lo=hm[1], harm_hi=hm[2]))
    return out


def write_sweep_csv(rows: list, path: Path) -> None:
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: (_num(v) if isinstance(v, float) else v) for k, v in r.items()})


def table_rules_lite(summ: dict, path: Path) -> None:
    L = ["\\begin{tabular}{@{}lrrrr@{}}", "\\toprule",
         "Scenario & Rec.\\ (\\%) R4 / no R4 & Clean (\\%) R4 / no R4 & False act. R4 / no R4 & TTR (s) R4 / no R4 \\\\",
         "\\midrule"]
    for sc in SCENARIOS:
        a, b = "rules", "rules_lite"
        c = [fmt("rec", summ[("rec", sc, a)][0]) + " / " + fmt("rec", summ[("rec", sc, b)][0]),
             fmt("clean", summ[("clean", sc, a)][0]) + " / " + fmt("clean", summ[("clean", sc, b)][0]),
             fmt("fa", summ[("fa", sc, a)][0]) + " / " + fmt("fa", summ[("fa", sc, b)][0]),
             fmt("ttr", summ[("ttr", sc, a)][0]) + " / " + fmt("ttr", summ[("ttr", sc, b)][0])]
        L.append(SC_LABEL[sc] + " & " + " & ".join(c) + " \\\\")
    L += ["\\bottomrule", "\\end{tabular}"]
    path.write_text("\n".join(L) + "\n")


SW_NAME = {"human_scale": "hs", "approval_scale": "as", "p_approve_harmful": "pah", "obs_noise": "noise",
           "restart_s": "rs", "scale_s": "ss", "p_action_fail": "paf", "debounce": "deb", "obs_delay": "od",
           "p_human_error": "phe", "p_root_first": "prf", "p_wrong_action": "pwa", "p_recognize_partition": "prp",
           "sigma_scale": "sig", "audit_period": "ap", "verify_window": "vw", "p_probe_lie": "ppl"}


def write_sweep_macros(srows: list, fm_path: Path, path: Path) -> None:
    lines = []
    for r in srows:
        v = f"{float(r['value']):g}"
        base = f"sw:{SW_NAME[r['sweep']]}:{v}:{SC_SHORT[r['scenario']]}:{CT_SHORT[r['controller']]}"
        vals = dict(fa=f"{r['fa']:.2f}", unint=f"{r['unint']:.3f}", ind=f"{r['induced']:.0f}",
                    rec=f"{100 * r['rec']:.1f}", vf=f"{r['vf']:.3f}",
                    clean=f"{100 * r['clean']:.1f}", cleanlo=f"{100 * r['clean_lo']:.1f}",
                    cleanhi=f"{100 * r['clean_hi']:.1f}", harm=f"{100 * r['harm']:.1f}")
        if not math.isnan(r["ttr_med"]):
            vals.update(ttr=f"{r['ttr_med']:.0f}", ttrlo=f"{r['ttr_lo']:.0f}", ttrhi=f"{r['ttr_hi']:.0f}")
        for k, x in vals.items():
            lines.append(f"\\expandafter\\gdef\\csname {base}:{k}\\endcsname{{{x}}}")
    if fm_path.exists():
        with open(fm_path) as f:
            for r in csv.DictReader(f):
                sc = SC_SHORT[r["scenario"]]
                for k, v in r.items():
                    if k != "scenario":
                        lines.append(f"\\expandafter\\gdef\\csname fm:{sc}:{k}\\endcsname{{{int(v)}}}")
    with open(path, "a") as f:
        f.write("\n".join(lines) + "\n")


# sweep -> (scenario shown, comparator controller)
SWEEP_VIEW = {
    "human_scale": ("correlated", "manual"), "approval_scale": ("policy_misconfig", "rg_full"),
    "p_approve_harmful": ("stale_desired", "rg_full"), "obs_noise": ("dep_unavailable", "rules_lite"),
    "restart_s": ("dep_unavailable", "rules_lite"), "scale_s": ("resource_exhaustion", "rules_lite"),
    "p_action_fail": ("correlated", "rules_lite"), "debounce": ("correlated", "rules_lite"),
    "obs_delay": ("correlated", "rules_lite"), "p_human_error": ("correlated", "manual"),
    "p_root_first": ("correlated", "manual"), "p_wrong_action": ("correlated", "manual"),
    "p_recognize_partition": ("partition", "manual"), "sigma_scale": ("correlated", "manual"),
    "audit_period": ("policy_misconfig", "manual_audit"), "verify_window": ("stale_desired", "rg_full"),
    "p_probe_lie": ("flaky_probe", "rules_lite"),
}
SWEEP_LABEL = {"human_scale": "Operator time scale", "approval_scale": "Approval latency scale",
               "p_approve_harmful": "P(approve harmful plan)",
               "obs_noise": "False-not-ready prob.\\ (false-ready $=2\\times$, cap 0.2)",
               "restart_s": "Restart duration (s)", "scale_s": "Scale-out duration (s)",
               "p_action_fail": "Action failure prob.", "debounce": "Debounce (obs.)", "obs_delay": "Telemetry delay (s)",
               "p_human_error": "Human error prob.", "p_root_first": "P(operator starts at root)",
               "p_wrong_action": "P(wrong first action)", "p_recognize_partition": "P(recognise partition)",
               "sigma_scale": "Log-normal sigma scale", "audit_period": "Audit period (s)",
               "verify_window": "Verification window (s)", "p_probe_lie": "Liveness-probe lie prob."}


def _rng(vals, f):
    lo, hi = f(min(vals)), f(max(vals))
    return lo if lo == hi else f"{lo}--{hi}"


def table_sweep_ranges(srows: list, path: Path) -> None:
    """One row per sweep: range over the tested values of clean recovery and median TTR for the loop and a comparator.

    A controller that is not part of a sweep, and a TTR in a scenario without an actionable fault, show as --.
    """
    L = ["\\begin{tabular}{@{}p{0.17\\textwidth}lp{0.11\\textwidth}llllll@{}}", "\\toprule",
         "Swept parameter & Values & Scenario & Comparator & Loop clean (\\%) & Comp.\\ clean (\\%) "
         "& Loop TTR (s) & Comp.\\ TTR (s) \\\\", "\\midrule"]
    ft = lambda x: f"{x:.0f}"  # noqa: E731
    fc = lambda x: f"{100 * x:.0f}"  # noqa: E731
    for sw, (sc, cmp_) in SWEEP_VIEW.items():
        rs = [r for r in srows if r["sweep"] == sw and r["scenario"] == sc]
        vals = sorted({r["value"] for r in rs})
        d = [r for r in rs if r["controller"] == "declarative"]
        c = [r for r in rs if r["controller"] == cmp_]
        if not rs or not (d or c):
            raise ValueError(f"sweep {sw} has no rows for {sc}")
        undefined = sc in NO_FAULT_SET

        def col(rows, key, f, skip=False):
            return "--" if (not rows or skip) else _rng([r[key] for r in rows], f)

        L.append(" & ".join([SWEEP_LABEL[sw], f"{vals[0]:g}--{vals[-1]:g}", SC_LABEL[sc],
                             CT_LABEL[cmp_] if c else "--",
                             col(d, "clean", fc), col(c, "clean", fc),
                             col(d, "ttr_med", ft, undefined), col(c, "ttr_med", ft, undefined)]) + " \\\\")
    L += ["\\bottomrule", "\\end{tabular}"]
    path.write_text("\n".join(L) + "\n")


def table_failure(fm_path: Path, path: Path) -> None:
    rows = {r["scenario"]: r for r in csv.DictReader(open(fm_path))}
    cols = [("ev:approval_denied", "Appr.\\ denied"), ("escalate:partition_persists", "Partition esc."),
            ("escalate:envelope_denied", "Envelope esc."), ("ev:denied_envelope", "Envelope denial"),
            ("verification_failed:harmful_action_caught", "Harmful caught"),
            ("verification_failed:good_action_flagged", "Good flagged"),
            ("verification_inconclusive:good_action_flagged", "Inconclusive"), ("ev:exec_failed", "Exec.\\ failed"),
            ("ev:breaker_open", "Breaker open"), ("escalate:retry_cap", "Retry cap"),
            ("escalate:unexplained_unready", "Unexplained esc.")]
    L = ["\\begin{tabular}{@{}l" + "r" * len(cols) + "@{}}", "\\toprule",
         "Scenario & " + " & ".join(c[1] for c in cols) + " \\\\", "\\midrule"]
    for sc in SCENARIOS:
        L.append(SC_LABEL[sc] + " & " + " & ".join(str(int(rows[sc].get(k, 0))) for k, _ in cols) + " \\\\")
    L += ["\\bottomrule", "\\end{tabular}"]
    path.write_text("\n".join(L) + "\n")


def headline_md(summ: dict, gaps: dict, path: Path) -> None:
    lines = ["# Headline results (generated)", "",
             "Per-scenario results are primary (see summary.csv, Wilson 95% intervals). The pooled columns are an",
             "equal-weight scenario mix over 11 scenarios and are descriptive; ranges are across scenarios, not CIs.", "",
             "| Controller | Clean, mean over scenarios (%) | Range over scenarios (%) | Drop-one-scenario range (%) | "
             "Harmed (%) | False actions/run | Induced svc-s/run |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for ct in TBL:
        e, lo, hi = summ[("clean", "All", ct)]
        _, l1, h1 = summ[("clean", "Loo", ct)]
        lines.append(f"| {ct} | {fmt('clean', e)} | {fmt('clean', lo)}--{fmt('clean', hi)} | {fmt('clean', l1)}--"
                     f"{fmt('clean', h1)} | {fmt('harm', summ[('harm', 'All', ct)][0])} | "
                     f"{fmt('fa', summ[('fa', 'All', ct)][0])} | {fmt('ind', summ[('ind', 'All', ct)][0])} |")
    lines += ["", "## Pooled clean-recovery gaps (percentage points, mean over scenarios)", "",
              "| a - b | scope | gap | drop-one range | per-scenario min | per-scenario max |", "| --- | --- | --- | --- | --- | --- |"]  # noqa: E501
    for (m, scope, a, b), g in sorted(gaps.items()):
        if m != "clean":
            continue
        lines.append(f"| {a} - {b} | {scope} | {100 * g['Est']:.1f} | {100 * g['LooMin']:.1f} to {100 * g['LooMax']:.1f} | "
                     f"{100 * g['ScMin']:.1f} | {100 * g['ScMax']:.1f} |")
    path.write_text("\n".join(lines) + "\n")


def span_macros(cube: Cube) -> dict:
    """Range of paired clean-recovery differences (controller minus loop, points) over scenarios with local evidence."""
    paired = build_paired(cube)
    out = {}
    for ct, tag in (("rg_full", "RgFull"), ("rg_full_r4", "RgRdy"), ("rg_full_r4s", "RgRdyS"),
                    ("decl_fb", "DeclFb")):
        for scope, scs in (("", [sc for sc in SCENARIOS if sc != "hung_process"]), ("All", SCENARIOS)):
            rows = [paired[("clean", sc, ct)] for sc in scs]
            out[f"span{scope}{tag}EstLo"] = f"{100 * min(r[0] for r in rows):.1f}"
            out[f"span{scope}{tag}EstHi"] = f"{100 * max(r[0] for r in rows):.1f}"
            out[f"span{scope}{tag}CiLo"] = f"{100 * min(r[1] for r in rows):.1f}"
            out[f"span{scope}{tag}CiHi"] = f"{100 * max(r[2] for r in rows):.1f}"
    return out


def extra_macros(cube: Cube, env: dict, freeze: dict) -> dict:
    return dict(
        **span_macros(cube), nOldRows=len(SCENARIOS) * (len(CONTROLLERS) - 4) * int(cube.n),
        nPrevRows=len(SCENARIOS) * (len(CONTROLLERS) - 3) * int(cube.n), nOldCtl=len(CONTROLLERS) - 4,
        nPrevCtl=len(CONTROLLERS) - 3,
        nMain=int(cube.n), nRuns=int(env["n_main_runs"]), nSweepRuns=int(env["n_sweep_runs"]),
        nSweepSeeds=int(env["sweep_seeds"]), horizon=int(Params().horizon),
        nScen=len(SCENARIOS), nCtl=len(CONTROLLERS), nSweeps=len(SW_NAME),
        mainSeedLo=freeze["main_seeds"][0], mainSeedHi=freeze["main_seeds"][1],
        sweepSeedLo=freeze["sweep_seeds"][0], sweepSeedHi=freeze["sweep_seeds"][1],
        devSeedLast=freeze["dev_seeds"][1], nDevSeeds=freeze["dev_seeds"][1] - freeze["dev_seeds"][0] + 1,
        wilsonHalf=f"{100 * wilson_max_halfwidth(cube.n):.1f}",
        pyver=env["python"], numpyver=env["numpy"], scipyver=env["scipy"], mplver=env["matplotlib"],
        codeHash=env["code_sha256"][:12],
        rbBlockedTotal=int(np.nansum(cube.a["rb_blocked"])),
    )


def load_json(p: Path):
    return json.loads(p.read_text())


