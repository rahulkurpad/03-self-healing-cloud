"""Matplotlib figures (Agg backend); all data come from results/ or fresh traced runs."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

from .analysis import ABL, BY_CONSTRUCTION, MAIN3, SC_LABEL, TBL, VARIANTS, Cube  # noqa: E402
from .config import Params  # noqa: E402
from .controllers import CONTROLLERS  # noqa: E402
from .experiment import run_one  # noqa: E402
from .scenarios import ACTIONABLE_SCENARIOS, SCENARIOS  # noqa: E402

plt.rcParams.update({"font.size": 7, "axes.labelsize": 7, "legend.fontsize": 6.2, "xtick.labelsize": 6.3,
                     "ytick.labelsize": 6.3, "font.family": "serif", "pdf.fonttype": 42, "axes.linewidth": 0.6,
                     "lines.linewidth": 1.0, "axes.titlesize": 7})
_PALETTE = ["#7f7f7f", "#4d4d4d", "#d95f02", "#f4a259", "#c9a227", "#8c6d1f", "#5e8c31", "#2e7d32", "#1b4f9c",
            "#6a9bd8", "#66a61e", "#a6761d", "#e7298a", "#7570b3", "#b8650b", "#17becf", "#bcbd22", "#8c564b",
            "#9467bd", "#e377c2", "#3b8686", "#c2185b", "#6d4c41", "#00838f"]
COL = dict(zip(CONTROLLERS, _PALETTE))
NAME = {"manual": "Manual", "manual_audit": "Manual+audit", "rules": "Rules (R4)", "rules_lite": "Rules",
        "rg_env": "Rules+Env", "rg_guard": "Rules+Guard", "rg_verify": "Rules+Verify", "rg_full": "Rules+Gov",
        "declarative": "Loop", "decl_isolated": "Loop+Iso", "decl_no_dep": "-dep.", "decl_no_envelope": "-envelope",
        "decl_no_scope": "-scope", "decl_no_approval": "-approval", "decl_no_verify": "-verify",
        "decl_no_rollback": "-rollback", "decl_no_backoff": "-backoff", "decl_no_settle": "-settle",
        "decl_no_cap": "-cap", "decl_no_breaker": "-breaker", "rg_full_r4": "Rules+Gov+R4",
        "rg_full_r4s": "Rules+Gov+R4s", "rg_full_r4_fb": "Rules+Gov+R4/all", "decl_fb": "Loop/all"}


def _save(fig, path: Path) -> None:
    fig.savefig(path, bbox_inches="tight", metadata={"CreationDate": None, "Creator": "matplotlib", "Producer": "matplotlib"})  # noqa: E501


SHORT_SC = {s: SC_LABEL[s].replace(" (3 faults)", "") for s in SCENARIOS}


def fig_architecture(path: Path) -> None:
    fig, ax = plt.subplots(figsize=(7.1, 2.45))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 40)
    ax.axis("off")

    def box(x, y, w, h, t, fc="#e8eef8", ec="#1b4f9c", fs=6.0):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.2,rounding_size=0.8", fc=fc, ec=ec, lw=0.8))
        ax.text(x + w / 2, y + h / 2, t, ha="center", va="center", fontsize=fs, linespacing=1.15)

    def arrow(x1, y1, x2, y2, c="#222", ls="-", st="-|>"):
        ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle=st, mutation_scale=7, lw=0.8, color=c, ls=ls))

    w, y, h = 14.5, 22, 14
    xs = [0.5, 17.4, 34.3, 51.2, 68.1, 85.0]
    box(xs[0], y, w, h, "Desired-state\nregistry\n(versioned spec,\nreplica range)")
    box(xs[1], y, w, h, "Observe\n(debounced\nreadiness, spec,\nutilisation,\nprobes)")
    box(xs[2], y, w, h, "Diagnose\n(dependency-\naware root vs.\nsymptom;\npartition)")
    box(xs[3], y, w, h, "Plan\n(one action\nper target,\nrollback value)")
    box(xs[4], y, w, h, "Policy gate\n(envelope ledger,\nblast radius, rate,\nbackoff, approval)", fc="#fdf0dc",
        ec="#b8650b")
    box(xs[5], y, w, h, "Execute\n(bounded,\none target,\ntimeout)")
    for k in range(5):
        arrow(xs[k] + w + 0.2, y + h / 2, xs[k + 1] - 0.2, y + h / 2)
    box(0.5, 4, 27, 11, "Simulated environment\n14 services, dependency DAG,\n2 zones, fault injector\n(no real resources)",
        fc="#f2f2f2", ec="#555")
    box(31, 4, 31, 11, "Audit trace\nobservation, diagnosis, plan,\ngate decision, execution,\nverification evidence",
        fc="#eaf5e6", ec="#2e7d32")
    box(68.1, 4, w, 11, "Rollback\n(within ledger),\nhalt target,\nescalate", fc="#fbe3e3", ec="#a11")
    box(85.0, 4, w, 11, "Verify\n(target and\ndependents;\nattribution)")
    arrow(92.2, y - 0.2, 92.2, 15.4)
    arrow(84.8, 9.5, 82.8, 9.5, c="#a11")
    ax.text(83.8, 16.2, "fail", fontsize=5.8, color="#a11", ha="center")
    arrow(75.3, y - 0.2, 75.3, 15.4, c="#b8650b", ls="--")
    ax.text(76.0, 18.6, "high impact:\nhuman approval", fontsize=5.6, color="#b8650b", ha="left")
    arrow(14, 15.4, 24, y - 0.2, c="#555")
    ax.text(17.5, 19.3, "telemetry", fontsize=5.6, color="#555", ha="left")
    arrow(7.7, y - 0.2, 7.7, 15.4, c="#555", st="<|-")
    ax.text(0.8, 18.4, "state", fontsize=5.6, color="#555", ha="left")
    arrow(67.9, 9.5, 62.2, 9.5, c="#2e7d32", ls="--")
    ax.text(50, 0.8, "Pass: record 'verified'.  Fail or inconclusive: halt target, restore the pre-action value "
                     "if it is within the ledger, escalate to a human.", ha="center", fontsize=5.8)
    _save(fig, path)
    plt.close(fig)


def fig_ecdf(cube: Cube, path: Path) -> None:
    fig, axs = plt.subplots(2, 5, figsize=(7.1, 3.1), sharey=True)
    scs = ACTIONABLE_SCENARIOS
    for k, sc in enumerate(scs):
        ax = axs.flat[k]
        for ct in MAIN3:
            x = np.sort(cube.v("ttr", sc, ct))
            y = np.arange(1, len(x) + 1) / len(x)
            ax.step(np.maximum(x, 1.0), y, where="post", color=COL[ct], label=NAME[ct])
        ax.set_xscale("log")
        ax.set_title(SHORT_SC[sc], fontsize=6.2)
        ax.set_xlim(5, 3600)
        ax.grid(alpha=0.25, lw=0.4)
        if k % 5 == 0:
            ax.set_ylabel("ECDF of TTR")
        if k >= 5:
            ax.set_xlabel("time to recover (s)")
    for ax in list(axs.flat)[len(scs):]:
        ax.axis("off")
    hh, ll = axs.flat[0].get_legend_handles_labels()
    axs.flat[len(scs)].legend(hh, ll, loc="center", frameon=False)
    fig.tight_layout(pad=0.4)
    _save(fig, path)
    plt.close(fig)


def fig_false_actions(cube: Cube, summ: dict, path: Path) -> None:
    cts = ["rules", "rules_lite", "rg_full", "declarative"]
    fig, axs = plt.subplots(1, 2, figsize=(7.1, 2.4))
    w = 0.2
    for ax, (m, ttl) in zip(axs, [("fa", "False actions per run"), ("ind", "Controller-induced downtime (service-s)")]):
        for i, ct in enumerate(cts):
            est = np.array([summ[(m, sc, ct)][0] for sc in SCENARIOS])
            lo = np.array([summ[(m, sc, ct)][1] for sc in SCENARIOS])
            hi = np.array([summ[(m, sc, ct)][2] for sc in SCENARIOS])
            xs = np.arange(len(SCENARIOS)) + (i - 1.5) * w
            ax.bar(xs, np.maximum(est, 1e-3), w, color=COL[ct], label=NAME[ct])
            ax.errorbar(xs, np.maximum(est, 1e-3), yerr=[np.maximum(est - lo, 0), np.maximum(hi - est, 0)], fmt="none",
                        ecolor="k", lw=0.5, capsize=1)
        ax.set_yscale("symlog", linthresh=0.1 if m == "fa" else 10)
        ax.set_xticks(range(len(SCENARIOS)))
        ax.set_xticklabels([SHORT_SC[s] for s in SCENARIOS], fontsize=5.2, rotation=35, ha="right")
        ax.set_title(ttl)
        ax.grid(axis="y", alpha=0.25, lw=0.4)
    axs[0].legend(loc="upper left", frameon=False, ncol=2)
    fig.tight_layout(pad=0.4)
    _save(fig, path)
    plt.close(fig)


def fig_heatmap(summ: dict, path: Path) -> None:
    fig, ax = plt.subplots(figsize=(7.1, 3.0))
    M = np.array([[summ[("clean", sc, ct)][0] * 100 for ct in TBL] for sc in SCENARIOS])
    im = ax.imshow(M, vmin=0, vmax=100, cmap="Blues", aspect="auto")
    ax.set_xticks(range(len(TBL)))
    ax.set_xticklabels([NAME[c] for c in TBL], rotation=40, ha="right", fontsize=5.8)
    ax.set_yticks(range(len(SCENARIOS)))
    ax.set_yticklabels([SHORT_SC[s] for s in SCENARIOS], fontsize=5.8)
    sym = {"A": "\u2020", "C": "\u2021", "H": "\u00a7"}
    for i, sc in enumerate(SCENARIOS):
        for j, ct in enumerate(TBL):
            mk = sym.get(BY_CONSTRUCTION.get((sc, ct), ""), "")
            ax.text(j, i, f"{M[i, j]:.0f}{mk}", ha="center", va="center", fontsize=5.0,
                    color="white" if M[i, j] > 60 else "black")
    for j in (TBL.index(c) for c in ("rules", "rg_env", "declarative", "decl_no_dep")):
        ax.axvline(j - 0.5, color="k", lw=0.6)
    for i in (7, 9):
        ax.axhline(i - 0.5, color="k", lw=0.6)
    ax.set_xlabel("\u2020 set by the approver constant;  \u2021 fixed by the controller's rules;  "
                  "\u00a7 human model uses ground truth", fontsize=5.6)
    cb = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.01)
    cb.ax.tick_params(labelsize=5.5)
    cb.set_label("clean recovery (%)", fontsize=6)
    fig.tight_layout(pad=0.3)
    _save(fig, path)
    plt.close(fig)


def fig_variants(summ: dict, path: Path) -> None:
    """Clean recovery per scenario with Wilson intervals for the readiness-rule and blast-radius variants."""
    fig, ax = plt.subplots(figsize=(7.1, 2.3))
    n = len(VARIANTS)
    w = 0.8 / n
    mk = ["o", "s", "D", "v", "^", "P"]
    for i, ct in enumerate(VARIANTS):
        est = np.array([summ[("clean", sc, ct)][0] for sc in SCENARIOS]) * 100
        lo = np.array([summ[("clean", sc, ct)][1] for sc in SCENARIOS]) * 100
        hi = np.array([summ[("clean", sc, ct)][2] for sc in SCENARIOS]) * 100
        xs = np.arange(len(SCENARIOS)) + (i - (n - 1) / 2) * w
        ax.errorbar(xs, est, yerr=[np.maximum(est - lo, 0), np.maximum(hi - est, 0)], fmt=mk[i], ms=2.6, lw=0.6,
                    capsize=0, color=COL[ct],
                    label=NAME[ct])
    ax.set_xticks(range(len(SCENARIOS)))
    ax.set_xticklabels([SHORT_SC[s] for s in SCENARIOS], fontsize=5.8, rotation=25, ha="right")
    ax.set_ylabel("clean recovery (%)")
    ax.set_ylim(-3, 103)
    for x in np.arange(len(SCENARIOS) - 1) + 0.5:
        ax.axvline(x, color="#ddd", lw=0.4)
    ax.legend(frameon=False, ncol=n, loc="lower center", bbox_to_anchor=(0.5, 1.0))
    fig.tight_layout(pad=0.3)
    _save(fig, path)
    plt.close(fig)


def fig_ablation(summ: dict, path: Path) -> None:
    panels = [("clean", "Clean recovery (%), stale desired state", "stale_desired", 100),
              ("clean", "Clean recovery (%), flaky liveness probe", "flaky_probe", 100),
              ("fa", "False actions/run, correlated", "correlated", 1)]
    fig, axs = plt.subplots(1, 3, figsize=(7.1, 2.2))
    for ax, (m, ttl, sc, k) in zip(axs, panels):
        est = np.array([summ[(m, sc, c)][0] * k for c in ABL])
        lo = np.array([summ[(m, sc, c)][1] * k for c in ABL])
        hi = np.array([summ[(m, sc, c)][2] * k for c in ABL])
        xs = np.arange(len(ABL))
        ax.bar(xs, est, color=[COL[c] for c in ABL])
        ax.errorbar(xs, est, yerr=[np.maximum(est - lo, 0), np.maximum(hi - est, 0)], fmt="none", ecolor="k", lw=0.5,
                    capsize=1)
        ax.set_xticks(xs)
        ax.set_xticklabels([NAME[c] for c in ABL], rotation=45, ha="right", fontsize=5.4)
        ax.set_title(ttl, fontsize=6.2)
        ax.grid(axis="y", alpha=0.25, lw=0.4)
    fig.tight_layout(pad=0.4)
    _save(fig, path)
    plt.close(fig)


def _series(srows, sweep, scenario, ct, key):
    rs = sorted([r for r in srows if r["sweep"] == sweep and r["scenario"] == scenario and r["controller"] == ct],
                key=lambda r: r["value"])
    return [r["value"] for r in rs], rs


def _line(ax, srows, sweep, scenario, ct, key, lo=None, hi=None, scale=1.0):
    xs, rs = _series(srows, sweep, scenario, ct, key)
    if not rs:
        return
    ys = np.array([r[key] for r in rs]) * scale
    ax.plot(xs, ys, color=COL[ct], marker="o", ms=2.3, label=NAME[ct])
    if lo:
        ax.fill_between(xs, [r[lo] * scale for r in rs], [r[hi] * scale for r in rs], color=COL[ct], alpha=0.15, lw=0)


def fig_sweeps(srows: list, path: Path) -> None:
    fig, axs = plt.subplots(2, 3, figsize=(7.1, 4.2))
    ax = axs[0, 0]
    for ct in ["manual", "manual_audit", "rules_lite", "declarative"]:
        _line(ax, srows, "human_scale", "correlated", ct, "ttr_med", "ttr_lo", "ttr_hi")
    ax.set_xscale("log", base=2)
    ax.set_yscale("log")
    ax.set_xlabel("operator time scale")
    ax.set_ylabel("median TTR (s), correlated")
    ax.legend(frameon=False)
    ax = axs[0, 1]
    for ct in ["declarative", "rg_full", "decl_no_verify", "decl_no_envelope"]:
        _line(ax, srows, "p_approve_harmful", "stale_desired", ct, "clean", "clean_lo", "clean_hi", 100)
    ax.set_xlabel("P(approver accepts harmful plan)")
    ax.set_ylabel("clean recovery (%), stale desired")
    ax.legend(frameon=False)
    ax = axs[0, 2]
    for ct in ["rules", "rules_lite", "declarative", "decl_no_dep"]:
        _line(ax, srows, "obs_noise", "dep_unavailable", ct, "clean", "clean_lo", "clean_hi", 100)
    ax.set_xlabel("false-not-ready probability")
    ax.set_ylabel("clean recovery (%), dependency down")
    ax.legend(frameon=False)
    ax = axs[1, 0]
    for ct in ["rules_lite", "rg_guard", "declarative", "decl_no_backoff", "decl_no_settle", "decl_no_cap"]:
        _line(ax, srows, "restart_s", "dep_unavailable", ct, "clean", "clean_lo", "clean_hi", 100)
    ax.set_xscale("log", base=2)
    ax.set_xlabel("restart duration (s)")
    ax.set_ylabel("clean recovery (%), dependency down")
    ax.legend(frameon=False, ncol=2)
    ax = axs[1, 1]
    for ct in ["rules_lite", "rg_env", "rg_guard", "declarative", "decl_no_cap", "decl_no_breaker"]:
        _line(ax, srows, "p_action_fail", "correlated", ct, "fa", "fa_lo", "fa_hi")
    ax.set_xlabel("action failure probability")
    ax.set_ylabel("false actions/run, correlated")
    ax.legend(frameon=False, ncol=2)
    ax = axs[1, 2]
    for ct in ["rules_lite", "declarative", "decl_no_dep"]:
        _line(ax, srows, "debounce", "flaky_probe", ct, "clean", "clean_lo", "clean_hi", 100)
    ax.set_xlabel("debounce (consecutive observations)")
    ax.set_ylabel("clean recovery (%), flaky probe")
    ax.legend(frameon=False)
    for ax in axs.flat:
        ax.grid(alpha=0.25, lw=0.4)
    fig.tight_layout(pad=0.4)
    _save(fig, path)
    plt.close(fig)


def fig_timeline(path: Path, scenario="correlated", seed=4) -> dict:
    p = Params()
    fig, ax = plt.subplots(figsize=(3.5, 2.0))
    info = {}
    for ct in MAIN3:
        row, tr = run_one(scenario, ct, seed, p, trace=True)
        t = [x[0] for x in tr["timeline"]] + [p.horizon]
        y = [x[1] for x in tr["timeline"]]
        y = y + [y[-1]]
        ax.step(t, y, where="post", color=COL[ct], label=NAME[ct])
        info[ct] = dict(ttr=row["ttr"], peak=row["peak_unready"])
    ax.set_xlim(0, 2400)
    ax.set_xlabel("simulated time (s)")
    ax.set_ylabel("services not ready")
    ax.legend(frameon=False)
    ax.grid(alpha=0.25, lw=0.4)
    fig.tight_layout(pad=0.3)
    _save(fig, path)
    plt.close(fig)
    return info
