"""Testbed statistics, tables, macros and the trace figure. Kept apart from the simulator's analysis."""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import numpy as np

from shcsim.stats import boot_ci, boot_idx, paired_ci, wilson

from .episode import CONTROLLERS, SCENARIOS

SC_SHORT = dict(crash="Crash", hang="Hang", slow_dep="Slow", stale_ready="Stale")
SC_LABEL = dict(crash="Crash (SIGKILL)", hang="Hang (SIGSTOP)", slow_dep="Slow dependency (1 s, 20 s)",
                stale_ready="Stale readiness (latched)")
CT_SHORT = dict(none="None", rules="Rules", rg_full_r4s="RgRdyS", declarative="Decl", decl_isolated="DeclIso")
CT_LABEL = dict(none="No controller", rules="Rules (R4)", rg_full_r4s="Rules+Gov+R4s", declarative="Loop",
                decl_isolated="Loop+Iso")
PAIRS = [("rg_full_r4s", "declarative"), ("decl_isolated", "rg_full_r4s"), ("rules", "rg_full_r4s")]
NUM = ["ttr", "unready_svc_s", "prefault_blips", "post_recovery_blips",
       "false_restarts", "n_restarts", "escalations", "approvals_requested", "ttd",
       "scrape_ms_med", "scrape_ms_max", "sched_lag_ms_max", "restart_ms_med", "fault_cleared", "peak_unready"]


def load(path: Path) -> list:
    rows = list(csv.DictReader(open(path)))
    for r in rows:
        for k in NUM + ["recovered", "clean", "seed", "residual_fault"]:
            r[k] = float(r[k]) if r[k] != "" else math.nan
    return rows


def cell(rows, sc, ct, key) -> np.ndarray:
    sel = sorted((r for r in rows if r["scenario"] == sc and r["controller"] == ct), key=lambda r: r["seed"])
    return np.array([r[key] for r in sel], dtype=float)


def summarise(rows) -> dict:
    n = len(cell(rows, SCENARIOS[0], CONTROLLERS[0], "ttr"))
    idx = boot_idx(n)
    out = {}
    for sc in SCENARIOS:
        for ct in CONTROLLERS:
            d = {}
            for m in ("recovered", "clean"):
                x = cell(rows, sc, ct, m)
                d[m] = (int(x.sum()), len(x)) + wilson(x.sum(), len(x))[1:]
            for m, fn in (("ttr", np.median), ("unready_svc_s", np.median), ("false_restarts", np.mean),
                          ("escalations", np.mean), ("approvals_requested", np.mean), ("ttd", np.median)):
                d[m] = boot_ci(cell(rows, sc, ct, m), fn, idx)
            d["censored"] = int((cell(rows, sc, ct, "recovered") == 0).sum())
            out[(sc, ct)] = d
    return out


def paired(rows) -> dict:
    n = len(cell(rows, SCENARIOS[0], CONTROLLERS[0], "ttr"))
    idx = boot_idx(n, seed=54321)
    out = {}
    for sc in SCENARIOS:
        for a, b in PAIRS + [(c, "none") for c in CONTROLLERS if c != "none"]:
            d = {}
            for m, fn in (("ttr", np.median), ("unready_svc_s", np.mean), ("false_restarts", np.mean)):
                d[m] = paired_ci(cell(rows, sc, a, m), cell(rows, sc, b, m), fn, idx)
            ta, tb = cell(rows, sc, a, "ttr"), cell(rows, sc, b, "ttr")
            d["faster"], d["slower"] = int((ta < tb - 0.5).sum()), int((ta > tb + 0.5).sum())
            out[(sc, a, b)] = d
    return out


def _f(x, nd=1):
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.{nd}f}"


def _ci(t, nd=1):
    e, lo, hi = t
    return f"{_f(e, nd)} [{_f(lo, nd)}, {_f(hi, nd)}]"


def table_main(summ, path: Path) -> None:
    L = ["\\begin{tabular}{@{}llccccccc@{}}", "\\toprule",
         "Fault & Controller & Rec. & Clean (Wilson \\%) & TTR med. [CI] (s) & False restarts [CI] & "
         "Unready svc-s med. & Escal. & Appr. \\\\", "\\midrule"]
    for i, sc in enumerate(SCENARIOS):
        if i:
            L.append("\\midrule")
        for j, ct in enumerate(CONTROLLERS):
            d = summ[(sc, ct)]
            k, n, lo, hi = d["clean"]
            rk, rn = d["recovered"][:2]
            ttr = _ci(d["ttr"]) + ("$^{c}$" if d["censored"] * 2 > rn else "")
            first = f"\\multirow{{{len(CONTROLLERS)}}}{{*}}{{{SC_LABEL[sc]}}}" if j == 0 else ""
            L.append(f"{first} & {CT_LABEL[ct]} & {rk}/{rn} & {k}/{n} ({100 * lo:.0f}--{100 * hi:.0f}) & {ttr} & "
                     f"{_ci(d['false_restarts'], 2)} & {_f(d['unready_svc_s'][0])} & {_f(d['escalations'][0])} & "
                     f"{_f(d['approvals_requested'][0])} \\\\")
    L += ["\\bottomrule", "\\end{tabular}"]
    path.write_text("\n".join(L) + "\n")


def table_paired(pr, path: Path) -> None:
    L = ["\\begin{tabular}{@{}llcccc@{}}", "\\toprule",
         "Fault & Comparison & $\\Delta$TTR med. [CI] (s) & $\\Delta$false restarts [CI] & "
         "$\\Delta$unready svc-s [CI] & faster/slower \\\\", "\\midrule"]
    for i, sc in enumerate(SCENARIOS):
        if i:
            L.append("\\midrule")
        for j, (a, b) in enumerate(PAIRS):
            d = pr[(sc, a, b)]
            first = f"\\multirow{{{len(PAIRS)}}}{{*}}{{{SC_LABEL[sc]}}}" if j == 0 else ""
            L.append(f"{first} & {CT_LABEL[a]} $-$ {CT_LABEL[b]} & {_ci(d['ttr'])} & {_ci(d['false_restarts'], 2)} & "
                     f"{_ci(d['unready_svc_s'])} & {d['faster']}/{d['slower']} \\\\")
    L += ["\\bottomrule", "\\end{tabular}"]
    path.write_text("\n".join(L) + "\n")


def write_macros(rows, summ, pr, env, fz, path: Path) -> None:
    m = {}
    for (sc, ct), d in summ.items():
        s = SC_SHORT[sc] + CT_SHORT[ct]
        m[f"tbRecEst{s}"] = str(d["recovered"][0])
        m[f"tbCleanEst{s}"] = str(d["clean"][0])
        m[f"tbCleanLo{s}"] = f"{100 * d['clean'][2]:.0f}"
        m[f"tbCleanHi{s}"] = f"{100 * d['clean'][3]:.0f}"
        for key, tag, nd in (("ttr", "Ttr", 1), ("false_restarts", "Fr", 1), ("unready_svc_s", "Un", 0),
                             ("escalations", "Esc", 1), ("ttd", "Ttd", 1)):
            e, lo, hi = d[key]
            m[f"tb{tag}Est{s}"], m[f"tb{tag}Lo{s}"], m[f"tb{tag}Hi{s}"] = _f(e, nd), _f(lo, nd), _f(hi, nd)
    for (sc, a, b), d in pr.items():
        s = SC_SHORT[sc] + CT_SHORT[a] + CT_SHORT[b]
        for key, tag, nd in (("ttr", "Ttr", 1), ("unready_svc_s", "Un", 0), ("false_restarts", "Fr", 1)):
            e, lo, hi = d[key]
            m[f"tbpd{tag}Est{s}"], m[f"tbpd{tag}Lo{s}"], m[f"tbpd{tag}Hi{s}"] = _f(e, nd), _f(lo, nd), _f(hi, nd)
    allv = lambda k: np.array([r[k] for r in rows], dtype=float)  # noqa: E731
    rs = allv("restart_ms_med")
    m.update(nTbReps=str(len(cell(rows, SCENARIOS[0], CONTROLLERS[0], "ttr"))), nTbRuns=str(len(rows)),
             nTbScen=str(len(SCENARIOS)), nTbCtl=str(len(CONTROLLERS)),
             tbSeedLo=str(fz["held_out_seeds"][0]), tbSeedHi=str(fz["held_out_seeds"][1]),
             tbWorkers=str(env["workers"]), tbCpus=str(env["cpu_count"]),
             tbLagMaxMs=f"{np.nanmax(allv('sched_lag_ms_max')):.0f}",
             tbScrapeMedMs=f"{np.nanmedian(allv('scrape_ms_med')):.0f}",
             tbScrapeMaxMs=f"{np.nanmax(allv('scrape_ms_max')):.0f}",
             tbRestartMedMs=f"{np.nanmedian(rs):.0f}", tbRestartMaxMs=f"{np.nanmax(rs):.0f}",
             tbHashShort=fz["testbed_code_sha256"][:12], tbStarted=env["started_utc"][:10])
    path.write_text("% generated by shctestbed.analysis; do not edit\n" +
                    "\n".join(f"\\newcommand{{\\{k}}}{{{v}}}" for k, v in sorted(m.items())) + "\n")


def fig_traces(tdir: Path, seed: int, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 7, "font.family": "serif", "pdf.fonttype": 42, "axes.linewidth": 0.6,
                         "legend.fontsize": 6.2})
    col = dict(none="#7f7f7f", rules="#d95f02", rg_full_r4s="#3b8686", declarative="#1b4f9c", decl_isolated="#6a9bd8")
    sty = dict(none=":", rules="-", rg_full_r4s="-", declarative="--", decl_isolated="-.")
    fig, axs = plt.subplots(1, len(SCENARIOS), figsize=(7.16, 1.9), sharey=True)
    for ax, sc in zip(axs, SCENARIOS):
        for k, ct in enumerate(CONTROLLERS):
            tr = json.loads((tdir / f"{sc}__{ct}__{seed}.json").read_text())
            xs, ys = [], []
            for t, un in tr["oracle"]:
                xs.append(t - tr["fault"]["t_start"])
                ys.append(len(un))
            xs.append(80.0)
            ys.append(ys[-1])
            off = 0.06 * (k - 2)
            ax.step(xs, np.array(ys) + off, where="post", color=col[ct], ls=sty[ct], lw=0.9, label=CT_LABEL[ct])
            for a in tr["actions"]:
                ax.plot(a["t_start"] - tr["fault"]["t_start"], -0.6 + 0.25 * k, marker="|", ms=4, color=col[ct],
                        mew=0.8 if a["needed"] else 0.5)
        ax.set_xlim(-2, 60)
        ax.set_ylim(-0.9, 14.5)
        ax.set_title(f"{SC_LABEL[sc]}, target {tr['fault']['target']}")
        ax.set_xlabel("time since fault (s)")
    axs[0].set_ylabel("services not ready")
    axs[-1].legend(loc="upper right", frameon=False)
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight", metadata={"CreationDate": None, "Creator": "matplotlib",
                                                     "Producer": "matplotlib"})
    plt.close(fig)


def write_summary_csv(summ, pr, path: Path) -> None:
    with open(path, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["scenario", "controller", "metric", "estimate", "ci_lo", "ci_hi", "k", "n"])
        for (sc, ct), d in summ.items():
            for mm in ("recovered", "clean"):
                k, n, lo, hi = d[mm]
                w.writerow([sc, ct, mm, round(k / n, 4), round(lo, 4), round(hi, 4), k, n])
            for mm in ("ttr", "unready_svc_s", "false_restarts", "escalations", "approvals_requested", "ttd"):
                e, lo, hi = d[mm]
                w.writerow([sc, ct, mm] + [("" if math.isnan(v) else round(v, 3)) for v in (e, lo, hi)] + ["", ""])
        for (sc, a, b), d in pr.items():
            for mm in ("ttr", "unready_svc_s", "false_restarts"):
                e, lo, hi = d[mm]
                w.writerow([sc, f"{a}-{b}", f"paired_{mm}"] + [round(v, 3) for v in (e, lo, hi)] +
                           [d["faster"], d["slower"]])
