# Development log (seeds 0-99; not results)

These seeds were used to build and debug the simulator and controllers. The raw development grid
(`results/dev/dev_runs.csv`, about 8 MB) is not shipped; `make dev` regenerates it. Because it is not shipped,
the "before" numbers below cannot be reproduced: the code before change 5 was not kept. Held-out seeds
(10000-10499 main, 20000-20199 sweeps) were run after `results/freeze.json` was written. The repository cannot
show that order, because the freeze file and the results were committed together; it is attested by the author.

## Changes made on development seeds, in order

1. Rule engines use the loop's scale-out target (`target_replicas`) instead of one replica per step.
2. The bundled gate and backoff mechanisms were split into independent switches
   (envelope, scope, approval, backoff, settle, cap, breaker, verify, rollback); governed rule baselines were added.
3. An envelope denial escalates once to a human (needed so that the ledger-too-tight scenario can recover).
4. Rollbacks of policy actions must stay inside the ledger (`rollback_blocked_envelope`). Motivation: one
   permission expansion by a rollback in the blind-restart ablation of the earlier version.
5. Repairing any wrong endpoint with the intended endpoint is labelled needed. Before this, a human who made an
   endpoint error could not repair it, which left episodes unrecovered.
6. Isolated-restart extension (`decl_isolated`) added after the hung-process scenario showed escalation to be slow.

## Change made after the first held-out run

7. The controller `rg_full_r4` (Rules+Gov+R4: the governed rule engine plus the rule engine's readiness rule R4,
   restart after six unready scrapes) was added after the first held-out run, because Rules+Gov had no way to act
   on the hung process and the comparison with the loop was therefore not fair. It uses the existing R4 constant
   (`rule_unready_obs` = 6) and no other value was tried. It was appended last in the controller list, so the random
   streams of the other 20 controllers did not change. I froze the code again (the first freeze hash was
   `07563e803885...`), checked the new rung on development seeds 0-99 only, then reran the held-out grid and sweeps.
   The 20 earlier controllers' rows were compared with the first run and are byte-identical (`results/first_run.json`
   holds the first run's hashes and `tests/test_extensions.py` checks them).
      Held-out seeds had been seen before this controller existed.

## Changes made after the second held-out run

8. Three controllers were added after the second held-out run, because that run left open whether a
   symptom-aware readiness rule or a blast radius that does not depend on readiness would close the gap between
   the governed rule engine and the loop:
   * `rg_full_r4s` (Rules+Gov+R4s): R4 skips a service with a direct dependency unready in two of the last three
     observations, the loop's own symptom test. No partition inference, no escalation.
   * `rg_full_r4_fb` (Rules+Gov+R4/all): R4 as is, with a blast radius that counts the target and all transitive
     dependents, ready or not (new switch `blast_full`).
   * `decl_fb` (Loop/all): the loop with the same blast radius.
   No constant was added or tuned; R4 keeps `rule_unready_obs` = 6 and the blast thresholds stay at 4 and 10. They
   were appended last, checked on development seeds 0-99 only (dev result: R4s matched the loop within about
   four points per scenario and recovered the hung process), then the code was frozen a third time (the second
   freeze hash was `f3f021fba573...`) and the held-out grid and sweeps were rerun. The 21 earlier controllers'
   rows and all sweep rows are byte-identical to the second run (`results/second_run.json`, checked by
   `tests/test_extensions.py`). The new controllers are not in the sweeps.

## Effect of change 5 on 100 development seeds (recovered, %)

| Scenario | Controller | Before | After |
| --- | --- | --- | --- |
| Config drift | Manual+audit | 93 | 100 |
| Dependency down | Manual+audit | 98 | 100 |
| Correlated | Manual | 91 | 98 |
| Correlated | Manual+audit | 89 | 99 |

No existing numeric constant in `config.py` was changed; parameters were only added.
Before changes 1-6, an earlier pass over seeds 0-499 fixed two defects after inspecting failures
(unbounded unexplained-evidence counters; an over-strict verification predicate). Its pre-fix numbers were not retained.
