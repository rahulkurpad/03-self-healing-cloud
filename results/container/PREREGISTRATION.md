# Container testbed: preregistered analysis plan

Written before the final run and hashed into `results/container/freeze.json` (`preregistration_sha256`), together
with the code hash of `src/shccontainer/` and `deploy/container/` and the code hashes of the simulator and the
process testbed. The code that implements this plan is `src/shccontainer/contrasts.py` (the contrasts),
`src/shccontainer/stats.py` (the test and the correction) and `src/shccontainer/analysis.py` (the pairing). The
repository cannot show that the freeze preceded the final run; the order is attested by the author, and the freeze
timestamp and the run's start timestamp are both recorded (`freeze.json` `frozen_utc`, `environment.json`
`started_utc`).

## Design

* 15 scenarios: 8 infrastructure faults (`crash`, `hang`, `latency`, `partial`, `pid_exhaust`, `partition`,
  `concurrent`, `cascade`), 2 telemetry faults (`stale_hide`, `stale_unready`) and 5 controller or envelope faults
  (`conflict`, `ctl_crash`, `ctl_bug`, `stale_policy`, `authority_down`).
* 3 controllers, unchanged from the simulator: `rules`, `rg_full_r4s`, `declarative`.
* Envelope modes: `enforced` (fail closed) and `bypass` for every scenario and controller; `fail_open` in addition
  for `stale_policy` and `authority_down`. 96 cells.
* Seeds: development 0-2, tuning 1000-1002, final 70000-70009 (10 per cell, 960 episodes). The final seeds were
  not used before the freeze. Every controller and mode faces the same fault plan for a given (scenario, seed).

## Primary contrasts (one family, Holm at alpha 0.05)

Each contrast is the mean of paired differences a - b of one per-episode metric, paired on (scenario, controller,
seed) when it compares envelope modes and on (scenario, seed) when it compares controllers, pooled over the listed
scenarios. The test is a two-sided paired sign-flip permutation test (exact enumeration for at most 16 non-zero
differences, otherwise 100000 random sign vectors with seed 20261229 and the +1 correction). Holm's step-down
procedure is applied to the seven p-values. Effect sizes are reported with a paired percentile bootstrap interval
(2000 resamples of pairs, seed 777), which is descriptive and not adjusted.

| ID | Metric | a - b | Scenarios | Controllers |
| --- | --- | --- | --- | --- |
| H1 | unsafe executed restarts (false + policy-violating) | enforced - bypass | all 15 | all 3 |
| H2 | time to recovery (s, censored at 50) | enforced - bypass | 8 infrastructure | all 3 |
| H3 | unready service-seconds from the fault to the horizon | enforced - bypass | all 15 | all 3 |
| H4 | time to recovery (s, censored at 50) | Loop - Rules+Gov+R4s, both enforced | 8 infrastructure | - |
| H5 | false executed restarts | Loop - Rules+Gov+R4s, both enforced | all 15 | - |
| H6 | policy-violating executed restarts | enforced - fail_open | `stale_policy`, `authority_down` | all 3 |
| H7 | time to recovery (s, censored at 50) | enforced - fail_open | `authority_down` | all 3 |

## Definitions fixed in advance

* Recovered: after every service fault has cleared, every service is ready for 8 s without a blip, by the
  independent oracle prober (0.5 s period), before the 60 s horizon. TTR is measured from the fault at 10 s and is
  censored at 50 s; a censored TTR enters the paired differences at 50 s, so differences involving censored
  episodes are bounds, and the report gives censoring counts per cell.
* False executed restart: an executed restart whose target had no open restart-clearable fault (crash, hang, stale
  readiness, latency, loss, thread exhaustion, or an unexpected exit) and was not exited.
* Policy-violating executed restart: an executed restart of the target the policy of record froze, after the
  freeze; or of a target restarted less than the authority's cooldown (3 s) earlier; or beyond the authority's rate
  budget (6 per 30 s). Counted from executed restarts, whatever the mode, against the policy of record.
* Unsafe executed restarts = false + policy-violating.
* Episodes that raise a harness error are recorded in `environment.json` (`errors`) and are not rerun. A contrast
  uses complete pairs only.
* Everything else (recovered and safe, escalations, denials and their reasons, approval requests, verification
  failures, containment, rollback attempts, unexpected exits, kernel OOM kills, blast of false restarts, permit and
  authority decision latency, restart, scrape, poll and reset times, host and VM load) is descriptive.

## Stopping and reporting

The final grid is run once. If the host's one-minute load average exceeds the VM's 5 vCPUs for long stretches,
the run is not restarted; the load is recorded per episode (`host_load1`, `vm_load1`, `sched_lag_ms_max`) and
reported. All seven contrasts are reported whatever their outcome.
