# Data card: simulated self-healing experiments

## Summary

Synthetic output of an in-process discrete-event simulator. Each row is one simulated episode of 3600 s
in which a fixed 14-service, two-zone application receives one of eleven fault scenarios and is handled by
one of twenty-four controllers. No real system, user, or personal data are involved.

License: CC BY 4.0 (`LICENSE-DATA`). Source code is Apache-2.0 and manuscript text CC BY 4.0, separately.

## Files

| File | Rows | Description |
| --- | --- | --- |
| `results/raw_runs.csv` | 11 scenarios x 24 controllers x 500 seeds | Per-run metrics (main grid, held-out seeds 10000-10499) |
| `results/sweeps_raw.csv` | 17 one-factor sweeps, 200 seeds from 20000 | Same columns plus `sweep`, `value` |
| `results/summary.csv` | long format | Per scenario: `estimate` with `ci_lo`, `ci_hi` (Wilson for proportions, bootstrap for means and medians). Scopes `All`, `Core`, `Loo`: `estimate` is a descriptive pooled mean and `range_lo`, `range_hi` give the minimum and maximum over scenarios (`ci_lo`, `ci_hi` are empty). Undefined values, such as TTR where no actionable fault exists, are empty |
| `results/paired_vs_declarative.csv` | long format | Paired-bootstrap differences against the declarative loop |
| `results/sweeps_summary.csv` | one row per sweep cell | Summaries of the sweeps; `ttr_*` is empty in scenarios without an actionable fault |
| `results/failure_modes.csv` | one row per scenario | Event counts from the declarative loop's audit traces |
| `results/audit_samples/*.json` | 4 runs | Full audit trace, action log and fault schedule of sample runs |
| `results/freeze.json` | - | SHA-256 of the frozen simulator code, development and held-out seed ranges |
| `results/dev_log.md` | - | Changes made on development seeds 0-99. The development grid itself (`results/dev/dev_runs.csv`) is not shipped; `make dev` regenerates it |
| `results/config.json`, `results/environment.json` | - | Parameters; software versions, SHA-256 of frozen code, lock file and raw CSVs. Host details (platform, CPU count) are in `results/host_info.json`, which is not committed |

## Generation process

`scripts/run_experiments.py` runs `shcsim.experiment.run_one` for every (scenario, controller, seed). The
fault schedule is drawn from a stream seeded by `(seed, scenario)` so all controllers see the same faults;
controller and telemetry randomness uses a separate stream seeded by `(seed, scenario, controller)`.
Output order is deterministic; reruns with the same code and Python/NumPy versions reproduce the CSVs.
The main grid and sweeps were run on held-out seeds after the code was frozen (`results/freeze.json`). The
repository cannot show that the freeze preceded the run; the order is attested by the author. The held-out seeds
were run three times: before `rg_full_r4` was added, before `rg_full_r4s`, `rg_full_r4_fb` and `decl_fb` were
added, and after. The shipped results are from the third run; earlier controllers' rows are byte-identical to the
earlier runs (`results/first_run.json`, `results/second_run.json`).

## Columns of `raw_runs.csv`

| Column | Meaning |
| --- | --- |
| `scenario`, `controller`, `seed` | Cell identifiers |
| `ttd` | Seconds from first fault to first incident on a faulted or unready service (NaN if none) |
| `ttr` | Seconds from first fault until all services are ready to the horizon and no actionable fault remains; censored at 3480 when `recovered` = 0 |
| `recovered` | 1 if not censored |
| `residual_faults` | Actionable faults still active at the horizon |
| `had_outage` | 1 if any service was ever unready |
| `outage_s`, `down_svc_s` | Seconds with at least one unready service; unready service-seconds |
| `induced_svc_s`, `induced_entries` | Service-seconds (and entries) unready now but ready in the fault-only counterfactual |
| `peak_unready` | Maximum number of simultaneously unready services |
| `n_actions`, `n_auto`, `n_human` | Executed (ok or failed, excluding rollbacks) actions, by actor |
| `needed_actions`, `false_actions` | Executed actions labelled needed / not needed by simulator ground truth |
| `unreachable_attempts` | Actions that could not reach a partitioned target |
| `unintended_changes`, `collateral_restarts` | Actions or human errors that moved a field away from its intended value; restarts of services without a crash |
| `perm_expansions`, `excess_perms_end` | Actions increasing permissions beyond the approved envelope; excess permissions at the end |
| `approvals_requested`, `approvals_granted`, `approval_wait_s` | Approver interactions |
| `tickets` | Human on-call tickets |
| `repeat_actions`, `oscillating` | Repeated (target, kind) actions; 1 if any triple |
| `false_incidents`, `incidents` | Diagnostic only; `false_incidents` includes incidents raised on telemetry that lags a completed fix and is **not analysed** in the paper |
| `escalations`, `halts`, `gate_denials`, `envelope_denials`, `approval_denials` | Declarative-controller guard events |
| `verif_pass`, `verif_fail`, `verif_inconclusive` | Verification outcomes |
| `rb_attempts`, `rb_success`, `rb_blocked` | Rollback sequences started / restoring the pre-action value / refused because the pre-action value exceeds the ledger |
| `global_breaker_opens` | Times the global breaker opened |

## Local process testbed (`results/testbed/`)

Measured, not simulated: each row is one 90 s episode in which 14 real operating-system processes on this host
(one per service of the same topology, HTTP `/ready` on 127.0.0.1 only) receive one real fault at 10 s and are
handled by one of five controllers whose code is the simulator's, unchanged. Faults: SIGKILL (crash), SIGSTOP
(hang), a 1.0 s answer delay for 20 s on a tier-0 service (slow dependency), and SIGUSR1, which latches the
target's readiness cache at "not ready" (stale readiness). Held-out seeds 30000-30009 (10 per cell, 200
episodes); development seeds 0-2 are not shipped (`make testbed-dev`). The data are as synthetic as the
simulator's in content: no user, credential or infrastructure data, and nothing leaves the loopback interface.
Wall-clock timings depend on the host and its load, so a rerun reproduces fault schedules and controller code
paths, not times to the millisecond.

| File | Description |
| --- | --- |
| `results/testbed/runs.csv` | One row per episode (4 scenarios x 5 controllers x 10 seeds) |
| `results/testbed/traces/*.json` | Per episode: fault record, every readiness change seen by the independent prober, every action with wall-clock duration, the controller's audit log, escalations |
| `results/testbed/summary.csv` | Per cell: Wilson intervals for recovered and clean, bootstrap intervals for medians and means; paired differences |
| `results/testbed/freeze.json` | SHA-256 of the testbed code and of the frozen simulator code; seed ranges |
| `results/testbed/environment.json` | Python version, OS, CPU count, worker count, run dates (UTC, minute), parameters, SHA-256 of `runs.csv`, failed episodes (none) |
| `results/testbed/dev_log.md` | Design decisions and the one change made on the development seeds |

Columns of `runs.csv` that differ from `raw_runs.csv`: `target` (faulted service); `ttr` (seconds from the
fault until, after the fault has cleared, all 14 services stay ready for 10 s; censored at 80); `residual_fault`;
`fault_cleared` (seconds from fault to its clearing: restart completed, or delay ended); `unready_svc_s`
(unready service-seconds from the fault to the horizon, from the independent prober every 0.25 s);
`n_restarts`, `needed_restarts`, `false_restarts` (a restart is needed only if the target has an open crash, hang
or stale-readiness fault); `failed_restarts`; `clean` (recovered and no false restart); `prefault_blips`,
`post_recovery_blips` (readiness drops with no fault or after recovery: testbed noise); `partition_holds`;
`n_scrapes`, `scrape_ms_med`, `scrape_ms_max` (controller observation latency); `sched_lag_ms_max` (largest delay
of a controller event behind its due time); `restart_ms_med` (wall-clock kill-and-respawn time).

## Intended use

Studying behaviour of remediation controllers under explicit assumptions; reproducing the paper's
tables; extending the simulator. Not intended for predicting production recovery times, for estimating
real operator performance, or for validating any production system.

## Known quirks

* TTR is censored at the horizon, so medians of cells with many unrecovered episodes are lower bounds.
* Operator and approver behaviour is a parametric model, not fitted to data.
* Scenarios without an actionable fault (stale registry, flaky probe, ledger too loose) have no defined
  time to recover. `ttr` in `raw_runs.csv` there is only the time until all services are ready and is not a recovery time; it is not analysed, and the summaries leave it empty. `ttd` is NaN for controllers that never raise an incident.
* `permission expansion` is measured against the intended permission set, not against the controller's ledger.
* `false_incidents` is a diagnostic with a known lag artefact (see above).

## Sensitive content

None. No credentials, personal data, or real infrastructure identifiers. Service and permission names
are fictional.

## Container testbed (`results/container/`)

Measured, not simulated. Each row of `runs.csv` is one 60 s episode in which 14 service containers in the local
Finch virtual machine receive one of 15 real fault scenarios and one of three unchanged controllers acts through an
actuator in one of three envelope modes (enforced, bypass, fail-open). Final seeds 70000-70009, 96 cells, run
once after the freeze. No real system, user or personal data are involved.

| File | Description |
| --- | --- |
| `PREREGISTRATION.md` | Design, the seven primary contrasts, test, correction and definitions, hashed into the freeze |
| `freeze.json` | Code hashes (container, process testbed, simulator), splits, cells, constants, contrasts, preregistration hash |
| `runs.csv` | Per-episode metrics: recovery, TTR (censored at 50 s), unready service-seconds, executed, denied, false, policy-violating and unsafe restarts, escalations, verification failures, unexpected exits and kernel OOM kills, permit, restart, scrape, poll and reset times, host and VM load |
| `traces/*.json` | Per episode: fault plan, injections with timestamps, oracle trace, every action with its envelope decision, the authority's log, controller audit logs and escalations |
| `summary.csv`, `primary_contrasts.json` | Per-cell summaries with intervals; the seven contrasts with p-values and Holm-adjusted p-values |
| `environment.json` | Software and runtime versions, image id and package versions, workers, timestamps, errors, the listener audit (host sockets of the published ports) and the cleanup record |
| `dev_log.md`, `tuning/` | Development and tuning history; the tuning split's runs (288 episodes, seeds 1000-1002), whose traces are not shipped |
