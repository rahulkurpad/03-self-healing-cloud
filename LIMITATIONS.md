# Limitations

1. **Synthetic world.** One fixed 14-service topology, two zones, one controller location, independent
   fault injections with simple effects. Gray failure is represented only by the hung-process and lying-probe
   scenarios. There is no load feedback, so metastable failures (retry storms, queue build-up) cannot occur, and
   there is no slow degradation, noisy neighbours, rollout dynamics, or multi-region effects.
2. **Assumed humans and approver.** On-call, approver and error behaviour are log-normal and Bernoulli models
   with unfitted constants. The approver and the human diagnoser use simulator ground truth. Timing is compared
   with one public incident (operator time scale 2, chosen after the comparison) and swept 0.25-4; other human parameters are swept one at a
   time, not jointly. The loop's stale-registry clean recovery is a function of the approver constant, and every
   approval-gated controller that proposes the same plan faces the same acceptance probability, so agreement among
   them in the stale-registry and loose-ledger scenarios is mechanical and says nothing about diagnosis.
3. **Results that hold by construction.** Unguarded rules fail the stale-registry scenario because they enforce
   the registry. Zero permission expansion holds only while the ledger is correct (see the ledger-too-loose
   scenario).
4. **Hand-designed baselines.** Rule engines and the governed rule ladder are built from the loop's code with
   local-evidence diagnosis; other rule engines are possible. Scenarios 8-11, the isolated-restart extension and
   the readiness-rule and blast-radius variants (Rules+Gov+R4, R4s, R4/all, Loop/all) were designed after seeing
   results for the loop or for earlier controllers. The variants are not in the sensitivity sweeps.
5. **Ground truth is a simulator construct.** "Needed", "harmed" (one induced second) and counterfactual
   readiness have no direct production equivalent.
6. **Harm metric.** A restart of a service that is already counterfactually unready induces no downtime, so
   restarting symptoms while the root is still down counts as no harm. This flatters Rules+Gov+R4/all.
7. **Verification trade-offs.** Attribution-aware verification cannot detect a harmful action on a service whose
   upstream is already down, and it is inconclusive during a partition.
8. **No operational validation.** Checked by tests and review of audit traces, not against production data or
   recorded incident traces. The local testbed (item 14) runs the controller code against real processes, but on
   one host and loopback only.
9. **Statistics.** Intervals reflect seed variation only. No multiplicity adjustment across 11 scenarios,
   24 controllers and 17 sweeps in the simulation or across the process testbed's cells; only the container
   testbed (item 15) has preregistered primary contrasts with a Holm correction. Pooled scenario means are descriptive. Rare events (rollbacks blocked by the
   envelope, retry caps, global breaker) have few observations. Paired comparisons do not share noise streams.
10. **Development history.** See `results/dev_log.md` and the manuscript. Hypotheses were not pre-registered. The
   code was frozen by hash before each held-out run, but the repository cannot show the order; it is attested by
   the author. The held-out seeds were run three times: before Rules+Gov+R4 was added, before the three
   variants of change 8 were added, and after. They were seen before those controllers existed. The development grid is not shipped.
11. **Not swept.** Rollback failure probability, blast-radius thresholds, topology, and fault-rate structure.
12. **Literature scope.** Targeted, not a systematic review; learned diagnosers and vendor systems are not evaluated.
13. **Noise sweep.** The telemetry-noise sweep moves the false-not-ready probability and, with it, the false-ready
    probability (twice the value, capped at 0.2). The two effects cannot be separated from that sweep.
14. **Local testbed.** Fourteen Python processes on one host, HTTP over the loopback interface, one fault per
    episode, four fault types (crash, hang, slow dependency, latched stale readiness), five controllers, 10 seeds
    per cell. No network between hosts, no partition, no load, no configuration, policy or scale faults, so only
    restarts can be chosen and the safety layers that guard other actions are not exercised. No human: escalations
    are recorded and never acted on, and every approval is granted after a fixed 18 s, so the Loop's recovery in
    the testbed is its automated phase only. Liveness is process state as a supervisor sees it; a TCP or HTTP
    liveness probe would classify a hang differently. Time constants are the simulator's divided by ten, but three
    constants are literals in the frozen controller code (a 10 s verification offset, a 30 s deferral and a
    3600 s retry-cap window) and were not scaled. Restarts take a fraction of a second, far shorter than the
    simulator's assumed 20 s (2 s after scaling). Episodes ran five at a time on one machine, so host load adds
    probe-timeout noise, counted as blips. Ten seeds per cell give wide intervals (0 of 10 is 0-28%, Wilson);
    the testbed shows mechanisms and their direction, not rates to report as estimates.
15. **Container testbed.** One host: 14 service containers per deployment, up to four deployments at a time, in one
    Linux virtual machine (5 vCPUs) on the same machine as the process testbed, so "network" faults act on a
    virtual bridge inside one kernel, not between hosts. Three controllers (Rules, Rules+Gov+R4s, Loop), restarts
    only, so rollback, approval and the layers that guard configuration, policy and scale actions are not
    exercised (rollback attempts are zero by construction). No human; escalations are recorded and never acted on.
    Episodes last 60 s, so recovery after a 20 s fault window has little room, and a controller that escalates once
    and waits is scored as not recovered. Recovery and ground truth come from the testbed's own oracle and fault
    record. The stale-policy cell under the enforced envelope cannot recover by construction (the policy of record
    forbids the needed restart). Fault magnitudes (600 ms latency, 35% loss, pids limit 48, 8 MiB backlog per
    failed check) and the authority's budgets are single values, not swept. Ten final seeds per cell; the seven
    primary contrasts pool cells, so they say whether an effect exists in this testbed, not how large it would be
    elsewhere. Wall-clock measurements depend on host load, which was recorded per episode (other work ran on the
    machine during the run). The freeze precedes the final run only by the author's attestation and the recorded
    timestamps. Development found eight harness defects (`results/container/dev_log.md`), including two that had
    made the parked December 29 episodes meaningless.
