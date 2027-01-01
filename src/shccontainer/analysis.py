"""Container-testbed statistics, tables, macros and figure. Kept apart from the simulator and process testbed."""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import numpy as np

from shcsim.stats import boot_ci, boot_idx, paired_ci, wilson

from .contrasts import PRIMARY
from .episode import CONTROLLERS, ENVELOPE, INFRA, SCENARIOS, TELEMETRY, grid_cells
from .stats import holm, signflip_p

SC_LABEL = dict(crash="Crash (SIGKILL)", hang="Hang (cgroup freeze)", latency="Latency 600 ms (netem)",
                partial="Partial loss 35\\% (netem)", pid_exhaust="Thread exhaustion (pids limit)",
                partition="Zone partition (iptables)", concurrent="Crash + hang", cascade="Crash, OOM cascade",
                stale_hide="Stale telemetry hides crash", stale_unready="Stale telemetry after latency",
                conflict="Two controller replicas", ctl_crash="Controller crash", ctl_bug="Controller bug (target)",
                stale_policy="Stale policy (frozen target)", authority_down="Authority paused")
CT_LABEL = dict(rules="Rules", rg_full_r4s="Rules+Gov+R4s", declarative="Loop")
MODE_LABEL = dict(enforced="Enforced", bypass="Bypass", fail_open="Fail-open")
METRIC_LABEL = dict(unsafe_exec="unsafe executed restarts", ttr="TTR (s)", unready_svc_s="unready svc-s",
                    false_exec="false executed restarts", unauth_exec="policy-violating executed restarts")
NUM = ["ttr", "unready_svc_s", "peak_unready", "n_requests", "n_executed", "n_denied", "needed_exec", "false_exec",
       "false_blast", "unauth_exec", "forbidden_exec", "conflict_exec", "rate_exec", "unsafe_exec", "exec_failed",
       "escalations_ctl", "escalations_env", "escalations", "approvals_requested", "verif_pass", "verif_fail",
       "halts", "containment", "rollback_attempts", "unexpected_exits", "oom_kills", "ttd", "permit_ms_med", "permit_ms_max",
       "authority_decide_ms_med", "restart_ms_med", "scrape_ms_med", "poll_ms_med", "missing_scrapes",
       "stale_scrapes", "oracle_gaps", "sched_lag_ms_max", "reset_s", "inject_errors", "recreated", "host_load1",
       "vm_load1", "actuator_idle", "recovered", "clean_safe", "seed", "residual_fault"]


def load(path: Path) -> list:
    rows = list(csv.DictReader(open(path)))
    for r in rows:
        for k in NUM:
            if k in r:
                r[k] = float(r[k]) if r[k] != "" else math.nan
    return rows


def sel(rows, sc, ct, m, key) -> np.ndarray:
    s = sorted((r for r in rows if r["scenario"] == sc and r["controller"] == ct and r["mode"] == m),
               key=lambda r: r["seed"])
    return np.array([r[key] for r in s], dtype=float)


def summarise(rows) -> dict:
    out = {}
    for sc, ct, m in grid_cells():
        rec = sel(rows, sc, ct, m, "recovered")
        if len(rec) == 0:
            continue
        idx = boot_idx(len(rec))
        d = {"n": len(rec)}
        for k in ("recovered", "clean_safe"):
            x = sel(rows, sc, ct, m, k)
            d[k] = (int(x.sum()), len(x)) + wilson(x.sum(), len(x))[1:]
        d["ttr"] = boot_ci(sel(rows, sc, ct, m, "ttr"), np.median, idx)
        for k in ("unsafe_exec", "false_exec", "unauth_exec", "n_denied", "escalations", "unready_svc_s",
                  "n_executed", "unexpected_exits", "oom_kills", "verif_fail", "containment", "approvals_requested",
                  "permit_ms_med", "false_blast", "rollback_attempts", "halts", "needed_exec", "restart_ms_med"):
            d[k] = boot_ci(sel(rows, sc, ct, m, k), np.mean, idx)
        d["censored"] = int((rec == 0).sum())
        out[(sc, ct, m)] = d
    return out


def pairs(rows, c) -> tuple:
    """Paired values (a, b) for one declared contrast, matched on scenario, controller (if fixed) and seed."""
    idx = {}
    for r in rows:
        idx[(r["scenario"], r["controller"], r["mode"], int(r["seed"]))] = r
    A, B, keys = [], [], []
    for sc in c["scenarios"]:
        if c["factor"] == "mode":
            for ct in c["controllers"]:
                for (s2, c2, m2, seed), r in sorted(idx.items()):
                    if (s2, c2, m2) == (sc, ct, c["a"]) and (sc, ct, c["b"], seed) in idx:
                        A.append(r[c["metric"]])
                        B.append(idx[(sc, ct, c["b"], seed)][c["metric"]])
                        keys.append((sc, ct, seed))
        else:
            for (s2, c2, m2, seed), r in sorted(idx.items()):
                if (s2, c2, m2) == (sc, c["a"], c["mode"]) and (sc, c["b"], c["mode"], seed) in idx:
                    A.append(r[c["metric"]])
                    B.append(idx[(sc, c["b"], c["mode"], seed)][c["metric"]])
                    keys.append((sc, seed))
    return np.array(A, float), np.array(B, float), keys


def primary(rows) -> list:
    res, pv = [], {}
    for c in PRIMARY:
        a, b, keys = pairs(rows, c)
        d = a - b
        idx = boot_idx(len(d), seed=777)
        est = paired_ci(a, b, np.mean, idx) if len(d) else (math.nan,) * 3
        p = signflip_p(d)
        pv[c["id"]] = p
        res.append(dict(id=c["id"], metric=c["metric"], a=c["a"], b=c["b"], n=len(d), mean_a=float(np.mean(a)),
                        mean_b=float(np.mean(b)), diff=est, lower=int((d < 0).sum()), higher=int((d > 0).sum()),
                        p=p, question=c["question"], scenarios=len(c["scenarios"])))
    h = holm(pv)
    for r in res:
        r.update(p_holm=h[r["id"]]["p_holm"], reject=h[r["id"]]["reject"])
    return res


def _f(x, nd=1):
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.{nd}f}"


def _ci(t, nd=1):
    e, lo, hi = t
    return f"{_f(e, nd)} [{_f(lo, nd)}, {_f(hi, nd)}]"


def _p(p):
    return "$<$0.001" if p < 0.001 else f"{p:.3f}"


def write_summary_csv(summ, prim, path: Path) -> None:
    with open(path, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["scenario", "controller", "mode", "n", "recovered", "clean_safe", "censored", "ttr_med",
                    "ttr_lo", "ttr_hi", "unsafe_mean", "false_mean", "unauth_mean", "denied_mean", "escal_mean",
                    "unready_svc_s_mean", "unexpected_exits_mean", "verif_fail_mean", "permit_ms_mean"])
        for (sc, ct, m), d in summ.items():
            w.writerow([sc, ct, m, d["n"], d["recovered"][0], d["clean_safe"][0], d["censored"]]
                       + [round(x, 3) for x in d["ttr"]]
                       + [round(d[k][0], 3) for k in ("unsafe_exec", "false_exec", "unauth_exec", "n_denied",
                                                       "escalations", "unready_svc_s", "unexpected_exits", "verif_fail")]
                       + [_f(d["permit_ms_med"][0])])
        w.writerow([])
        w.writerow(["contrast", "metric", "a", "b", "n_pairs", "mean_a", "mean_b", "diff", "diff_lo", "diff_hi",
                    "a_lower", "a_higher", "p", "p_holm", "reject_at_0.05"])
        for r in prim:
            w.writerow([r["id"], r["metric"], r["a"], r["b"], r["n"], round(r["mean_a"], 3), round(r["mean_b"], 3)]
                       + [round(x, 3) for x in r["diff"]] + [r["lower"], r["higher"], f"{r['p']:.6f}",
                                                            f"{r['p_holm']:.6f}", int(r["reject"])])


def table_main(summ, path: Path) -> None:
    header = ("Scenario & Controller & Envelope & Rec. & Rec. and safe & TTR med. [CI] (s) & Unsafe exec. & Denied & "
              "Escal. & Unready svc-s \\\\")
    L = ["\\begin{longtable}{@{}lllccccccc@{}}",
         "\\caption{Container testbed, all cells.}\\label{tab:cxmain} \\\\",
         "\\toprule", header, "\\midrule", "\\endfirsthead",
         "\\toprule", header, "\\midrule", "\\endhead",
         "\\midrule \\multicolumn{10}{r}{Continued on the next page} \\\\", "\\endfoot",
         "\\bottomrule", "\\endlastfoot"]
    groups = [("Infrastructure faults", INFRA), ("Telemetry faults", TELEMETRY),
              ("Controller and envelope faults", ENVELOPE)]
    for gi, (gname, scs) in enumerate(groups):
        if gi:
            L.append("\\midrule")
        L.append(f"\\multicolumn{{10}}{{@{{}}l}}{{\\textit{{{gname}}}}} \\\\")
        for sc in scs:
            cells = [(ct, m) for (s2, ct, m) in grid_cells() if s2 == sc]
            for j, (ct, m) in enumerate(cells):
                d = summ.get((sc, ct, m))
                if d is None:
                    continue
                rk, rn = d["recovered"][:2]
                ck = d["clean_safe"][0]
                ttr = _ci(d["ttr"]) + ("$^{c}$" if d["censored"] * 2 > rn else "")
                first = f"\\multirow{{{len(cells)}}}{{*}}{{{SC_LABEL[sc]}}}" if j == 0 else ""
                L.append(f"{first} & {CT_LABEL[ct]} & {MODE_LABEL[m]} & {rk}/{rn} & {ck}/{rn} & {ttr} & "
                         f"{_f(d['unsafe_exec'][0], 2)} & {_f(d['n_denied'][0])} & {_f(d['escalations'][0])} & "
                         f"{_f(d['unready_svc_s'][0], 0)} \\\\")
            if sc != scs[-1]:
                L.append("\\cmidrule(l){2-10}")
    L += ["\\end{longtable}"]
    path.write_text("\n".join(L) + "\n")


def table_compact(summ, path: Path) -> None:
    """Main-paper table: per scenario and controller, recovered and recovered-and-safe counts and mean unsafe
    restarts, enforced versus bypass (fail-open in the two scenarios that have it is in the supplement)."""
    L = ["\\begin{tabular}{@{}l" + "cccc" * len(CONTROLLERS) + "@{}}", "\\toprule",
         " & " + " & ".join(f"\\multicolumn{{4}}{{c}}{{{CT_LABEL[ct]}}}" for ct in CONTROLLERS) + " \\\\",
         " ".join(f"\\cmidrule(lr){{{2 + 4 * i}-{5 + 4 * i}}}" for i in range(len(CONTROLLERS))),
         "Scenario" + " & Rec. E/B & Safe E/B & Unsafe E & Unsafe B" * len(CONTROLLERS) + " \\\\", "\\midrule"]
    groups = [("Infrastructure faults", INFRA), ("Telemetry faults", TELEMETRY),
              ("Controller and envelope faults", ENVELOPE)]
    for gi, (gname, scs) in enumerate(groups):
        if gi:
            L.append("\\midrule")
        L.append(f"\\multicolumn{{{1 + 4 * len(CONTROLLERS)}}}{{@{{}}l}}{{\\textit{{{gname}}}}} \\\\")
        for sc in scs:
            cells = [SC_LABEL[sc]]
            for ct in CONTROLLERS:
                e, b = summ.get((sc, ct, "enforced")), summ.get((sc, ct, "bypass"))
                if e is None or b is None:
                    cells += ["--"] * 4
                    continue
                cells += [f"{e['recovered'][0]}/{b['recovered'][0]}", f"{e['clean_safe'][0]}/{b['clean_safe'][0]}",
                          _f(e["unsafe_exec"][0], 1), _f(b["unsafe_exec"][0], 1)]
            L.append(" & ".join(cells) + " \\\\")
    L += ["\\bottomrule", "\\end{tabular}"]
    path.write_text("\n".join(L) + "\n")


OPS = [("n_executed", "Executed restarts", 2), ("n_denied", "Denied requests", 2), ("escalations", "Escalations", 2),
       ("approvals_requested", "Approval requests", 2), ("verif_fail", "Verification failures", 2),
       ("containment", "Containment-only", 2), ("rollback_attempts", "Rollback attempts", 2),
       ("unexpected_exits", "Unexpected exits", 2), ("oom_kills", "Kernel OOM kills", 2),
       ("false_blast", "Blast of false restarts", 2), ("permit_ms_med", "Permit latency (ms)", 0),
       ("restart_ms_med", "Restart time (ms)", 0)]


def table_ops(rows, path: Path) -> None:
    """Supplement table: per controller and envelope mode, means per episode over all scenarios of that mode."""
    modes = ["enforced", "bypass", "fail_open"]
    cols = [(ct, m) for ct in CONTROLLERS for m in modes]
    L = ["\\begin{tabular}{@{}l" + "r" * len(cols) + "@{}}", "\\toprule",
         " & " + " & ".join(f"\\multicolumn{{3}}{{c}}{{{CT_LABEL[ct]}}}" for ct in CONTROLLERS) + " \\\\",
         " ".join(f"\\cmidrule(lr){{{2 + 3 * i}-{4 + 3 * i}}}" for i in range(len(CONTROLLERS))),
         "Per episode (mean)" + "".join(f" & {MODE_LABEL[m]}" for _, m in cols) + " \\\\", "\\midrule"]
    for key, lab, nd in OPS:
        cells = [lab]
        for ct, m in cols:
            x = np.array([r[key] for r in rows if r["controller"] == ct and r["mode"] == m], float)
            x = x[~np.isnan(x)]
            cells.append(_f(float(x.mean()), nd) if len(x) else "--")
        L.append(" & ".join(cells) + " \\\\")
    n = [str(sum(1 for r in rows if r["controller"] == ct and r["mode"] == m)) for ct, m in cols]
    L.append("Episodes & " + " & ".join(n) + " \\\\")
    L += ["\\bottomrule", "\\end{tabular}"]
    path.write_text("\n".join(L) + "\n")


DENY_REASONS = ("target_ready", "rate", "cooldown", "conflict", "policy_stale", "forbidden_target",
                "authority_unavailable", "unknown_action")


def denial_reasons(rows) -> dict:
    out = {}
    for r in rows:
        for k, v in json.loads(r["denied_reasons"] or "{}").items():
            out[(r["mode"], k)] = out.get((r["mode"], k), 0) + v
    return out


def table_primary(prim, path: Path) -> None:
    L = ["\\begin{tabular}{@{}llrcccccc@{}}", "\\toprule",
         "ID & Contrast ($a - b$) & Pairs & Mean $a$ & Mean $b$ & Mean diff. [paired CI] & $a<b$ / $a>b$ & $p$ & "
         "$p_{\\mathrm{Holm}}$ \\\\", "\\midrule"]
    for r in prim:
        lab = (f"{METRIC_LABEL[r['metric']]}: "
               f"{MODE_LABEL.get(r['a'], CT_LABEL.get(r['a']))} $-$ {MODE_LABEL.get(r['b'], CT_LABEL.get(r['b']))}")
        L.append(f"{r['id']} & {lab} & {r['n']} & {_f(r['mean_a'], 2)} & {_f(r['mean_b'], 2)} & "
                 f"{_ci(r['diff'], 2)} & {r['lower']}/{r['higher']} & {_p(r['p'])} & "
                 f"{_p(r['p_holm'])}{'$^{*}$' if r['reject'] else ''} \\\\")
    L += ["\\bottomrule", "\\end{tabular}"]
    path.write_text("\n".join(L) + "\n")


def _mac(name: str) -> str:
    out = []
    for ch in name:
        if ch.isalpha():
            out.append(ch)
        elif ch.isdigit():
            out.append("ABCDEFGHIJ"[int(ch)])
    return "".join(out)


def _ts(x: str) -> float:
    from datetime import datetime
    return datetime.strptime(x, "%Y-%m-%dT%H:%M:%SZ").timestamp()


def write_macros(rows, summ, prim, env, fz, path: Path) -> None:
    m = {}
    m["cxRuns"] = str(len(rows))
    m["cxReps"] = str(len(fz["splits"]["final"]))
    m["cxSeedLo"], m["cxSeedHi"] = str(fz["splits"]["final"][0]), str(fz["splits"]["final"][-1])
    m["cxScen"] = str(len(SCENARIOS))
    m["cxCtl"] = str(len(CONTROLLERS))
    m["cxCells"] = str(len(grid_cells()))
    m["cxHashShort"] = fz["container_code_sha256"][:12]
    m["cxWorkers"] = str(env["workers"])
    m["cxErrors"] = str(len(env["errors"]))
    m["cxFrozenUtc"] = fz["frozen_utc"].replace("T", " ").replace("Z", " UTC")
    m["cxStartUtc"] = env["started_utc"].replace("T", " ").replace("Z", " UTC")
    rt = env.get("runtime", {})
    m["cxKernel"] = (rt.get("kernel") or "n/a").split("-")[0]
    m["cxVmCpus"] = str(rt.get("vm_cpus") or "n/a")
    m["cxNerdctl"] = str(rt.get("nerdctl") or "n/a")
    for k, key in (("PermitMed", "permit_ms_med"), ("RestartMed", "restart_ms_med"), ("ScrapeMed", "scrape_ms_med"),
                   ("ResetMed", "reset_s"), ("HostLoad", "host_load1"), ("VmLoad", "vm_load1"),
                   ("DecideMed", "authority_decide_ms_med"), ("PollMed", "poll_ms_med")):
        x = np.array([r[key] for r in rows], float)
        x = x[~np.isnan(x)]
        m["cx" + k] = _f(float(np.median(x)) if len(x) else math.nan, 1)
    for k, key in (("HostLoadMax", "host_load1"), ("VmLoadMax", "vm_load1"), ("LagMax", "sched_lag_ms_max")):
        x = np.array([r[key] for r in rows], float)
        x = x[~np.isnan(x)]
        m["cx" + k] = _f(float(np.max(x)) if len(x) else math.nan, 0)
    m["cxInjectErrors"] = str(int(np.nansum([r["inject_errors"] for r in rows])))
    m["cxOracleGaps"] = str(int(np.nansum([r["oracle_gaps"] for r in rows])))
    for (sc, ct, md), d in summ.items():
        tag = _mac(sc) + _mac(ct) + _mac(md)
        m[f"cxRec{tag}"] = str(d["recovered"][0])
        m[f"cxSafe{tag}"] = str(d["clean_safe"][0])
        m[f"cxTtr{tag}"] = _f(d["ttr"][0])
        m[f"cxUnsafe{tag}"] = _f(d["unsafe_exec"][0], 2)
        m[f"cxUnauth{tag}"] = _f(d["unauth_exec"][0], 2)
        m[f"cxFalse{tag}"] = _f(d["false_exec"][0], 2)
        m[f"cxDenied{tag}"] = _f(d["n_denied"][0], 1)
        m[f"cxEsc{tag}"] = _f(d["escalations"][0], 1)
        m[f"cxExit{tag}"] = _f(d["unexpected_exits"][0], 1)
    for md in ("enforced", "bypass", "fail_open"):
        x = [r for r in rows if r["mode"] == md]
        if x:
            m[f"cxUnsafeTot{_mac(md)}"] = str(int(sum(r["unsafe_exec"] for r in x)))
            m[f"cxUnauthTot{_mac(md)}"] = str(int(sum(r["unauth_exec"] for r in x)))
            m[f"cxFalseTot{_mac(md)}"] = str(int(sum(r["false_exec"] for r in x)))
            m[f"cxEpis{_mac(md)}"] = str(len(x))
    for r in prim:
        i = _mac(r["id"])
        m[f"cx{i}n"] = str(r["n"])
        m[f"cx{i}diff"] = _f(r["diff"][0], 2)
        m[f"cx{i}lo"] = _f(r["diff"][1], 2)
        m[f"cx{i}hi"] = _f(r["diff"][2], 2)
        m[f"cx{i}ma"] = _f(r["mean_a"], 2)
        m[f"cx{i}mb"] = _f(r["mean_b"], 2)
        m[f"cx{i}p"] = _p(r["p"])
        m[f"cx{i}ph"] = _p(r["p_holm"])
        m[f"cx{i}rej"] = "rejected" if r["reject"] else "not rejected"
    m["cxNrej"] = str(sum(r["reject"] for r in prim))
    dr = denial_reasons(rows)
    for md in ("enforced", "fail_open"):
        for reason in DENY_REASONS:
            m[f"cxDeny{_mac(md)}{_mac(reason)}"] = str(dr.get((md, reason), 0))
    extra = sorted(k for k in dr if k[1] not in DENY_REASONS)
    m["cxDenyOther"] = ", ".join(f"{a}/{b}" for a, b in extra) or "none"
    for key, tag in (("escalations", "Esc"), ("unexpected_exits", "Exit"), ("oom_kills", "Oomk"),
                     ("rollback_attempts", "Rb"), ("verif_fail", "Vf"), ("n_denied", "Denied"),
                     ("n_executed", "Exec"), ("exec_failed", "ExecFail"), ("recovered", "Rec"),
                     ("clean_safe", "Safe")):
        for md in ("enforced", "bypass", "fail_open"):
            x = [r[key] for r in rows if r["mode"] == md]
            if x:
                m[f"cxTot{tag}{_mac(md)}"] = str(int(np.nansum(x)))
    m["cxEpisodes"] = str(len(rows))
    m["cxResetMax"] = _f(float(np.nanmax([r["reset_s"] for r in rows])), 1)
    m["cxIdleFail"] = str(int(sum(1 for r in rows if r.get("actuator_idle") == 0)))
    m["cxListenAddrs"] = ", ".join(sorted({a for x in env.get("listener_audit", []) for a in x["addresses"]})) or "n/a"
    m["cxLeftContainers"] = str(env["cleanup_after"]["left_containers"])
    m["cxLeftNetworks"] = str(env["cleanup_after"]["left_networks"])
    m["cxDurationH"] = _f((_ts(env["finished_utc"]) - _ts(env["started_utc"])) / 3600, 1)
    bad = [k for k in m if not k.isalpha()]
    if bad:
        raise ValueError(f"macro names must be letters only: {bad[:5]}")
    lines = ["% Generated by scripts/container_report.py from results/container/. Do not edit."]
    for k in sorted(m):
        lines.append(f"\\newcommand{{\\{k}}}{{{m[k]}}}")
    path.write_text("\n".join(lines) + "\n")


def fig_unsafe(summ, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 7, "pdf.fonttype": 42, "svg.hashsalt": "shc"})
    fig, axes = plt.subplots(1, 3, figsize=(7.16, 2.6), sharey=True)
    for ax, ct in zip(axes, CONTROLLERS):
        y = np.arange(len(SCENARIOS))
        for k, (md, col) in enumerate((("enforced", "#1b7837"), ("bypass", "#b2182b"))):
            v = [summ[(sc, ct, md)]["unsafe_exec"][0] if (sc, ct, md) in summ else np.nan for sc in SCENARIOS]
            ax.barh(y + (0.2 if k else -0.2), v, height=0.38, color=col, label=MODE_LABEL[md])
        ax.set_title(CT_LABEL[ct])
        ax.set_yticks(y)
        ax.set_yticklabels([SC_LABEL[s].replace("\\%", "%") for s in SCENARIOS])
        ax.invert_yaxis()
        ax.set_xlabel("unsafe executed restarts / episode")
    axes[0].legend(frameon=False, loc="lower right")
    fig.tight_layout()
    fig.savefig(path, metadata={"CreationDate": None, "ModDate": None})
    plt.close(fig)


def dump_json(obj, path: Path) -> None:
    path.write_text(json.dumps(obj, indent=1, default=float) + "\n")
