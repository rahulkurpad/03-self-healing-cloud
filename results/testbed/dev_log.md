# Testbed development log

The local testbed (`src/shctestbed/`) runs the simulator's frozen controller code (`src/shcsim/`, hash
`18f1d9caef7f...`, unchanged) against 14 real processes. This log records what was built and changed before the
held-out testbed run. Development seeds are 0, 1 and 2; held-out seeds are 30000-30009.

## Design decisions made before any episode ran

* Scenarios: crash (SIGKILL), hang (SIGSTOP), slow dependency (a tier-0 service answers every `/ready` 1.0 s late
  for 20 s, through a delay file in the episode's private directory; dependents time out at 0.3 s), stale readiness
  (SIGUSR1 latches the target's readiness cache at "not ready"; only a restart clears it). Targets are drawn from
  services with at least three transitive dependents (slow dependency: tier-0 ones only), seeded by seed and
  scenario, so every controller faces the same target.
* Controllers: no controller (reference), Rules (R4), Rules+Gov+R4s, Loop, Loop+Iso, unchanged from the simulator.
* Time constants of the simulator's parameters multiplied by 0.1; counts unchanged; telemetry noise, action
  failure and rollback failure probabilities set to 0 because the testbed has real ones. Horizon 90 s, fault at
  10 s.
* No human. Escalations are recorded and never acted on. Every approval is granted after 18 s (0.1 x the
  simulator's median approval latency).
* Liveness is process state as a supervisor sees it (running, including stopped, versus exited); readiness is an
  HTTP `/ready` answer of 200 within 0.3 s.

## Development runs and changes

1. First full development grid (3 seeds x 4 scenarios x 5 controllers, 60 episodes, 5 workers, 0 errors).
   Recovery was defined as "all services ready at the horizon, from the last change on". In seed 2 of the slow
   dependency scenario every controller, including no controller, then showed a recovery time of 58-70 s: the
   independent prober saw a 0.4 s readiness blip on several services at about 68 s with no fault and no action,
   and a similar blip before the fault. The blips coincide across the five controllers' episodes, which ran in
   parallel, so they are probe timeouts under host load (most likely a neighbouring episode starting its 14
   processes), not a property of any controller.
   **Change:** recovery is now the first time after the fault has cleared at which all 14 services stay ready for
   10 s; blips before the fault and after recovery are counted (`prefault_blips`, `post_recovery_blips`) and
   reported as a measure of testbed noise. Recomputed on the stored development traces this moved those episodes
   to 20.7-23.7 s and changed no other episode by more than 0.3 s. No controller, scenario, timeout or parameter
   was changed.

## Observations on the development seeds (not results)

* Crash: every controller restarted only the crashed service; recovery about 2 s.
* Hang: the Loop never acts (it escalates an "unexplained" service, and the dependents' probe timeouts open its
  partition hypothesis); Rules+Gov+R4s restarts the hung service after six scrapes; Loop+Iso waits for the 18 s
  approval; Rules (R4) also restarts dependents.
* Slow dependency: Rules (R4) restarts the slow service and its dependents repeatedly; Rules+Gov+R4s restarts the
  slow service once, fails verification and escalates; the Loop holds; Loop+Iso's approved restart runs after the
  delay has already ended.
* Stale readiness: as hang, without the partition hypothesis.
