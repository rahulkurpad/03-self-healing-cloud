# Container testbed: development and tuning log

Seed splits: development 0-2, tuning 1000-1002, final 70000-70009 (`src/shccontainer/runner.py` `SPLITS`). The
development and tuning grids are not shipped (`results/container/dev/` and the tuning traces are ignored); the
tuning `runs.csv`, `summary.csv` and `environment.json` are shipped in `results/container/tuning/` so that the one
tuned constant can be checked. `make container-dev` and `make container-tuning` regenerate them.

## Parked work (2026-12-29), not used

Six development episodes on seed 0 were run while the host's one-minute load average was 300-400 from other
work. No controller recovered in the 50 s window, and resets took up to 111 s. Those episodes are discarded. A
post-mortem on the same code (2026-12-30) found that two harness defects, not load alone, explain most of it:

1. `Cluster._load_ids` parsed `nerdctl inspect` output that, on this nerdctl version (2.2.2), repeats the name
   before the id. The id map came back empty, so the runtime poller reported no service state and every
   controller saw every service as alive. A crashed service therefore never looked crashed. Fixed by reading the
   id of each container separately and refusing to continue unless all 14 are found.
2. The poller tested `[ -s cgroup.procs ]`. cgroup files report size 0 even when they list processes, so every
   live container read as exited. Fixed by reading the first line of the file.

## Development pass 1 (2026-12-30 12:43-13:20, seed 0, 96 episodes, host load 5-21)

Harness changes made during or after this pass:

3. Parallel creation of 14 services occasionally left one or two containers in `Created` (a CNI start race).
   Creation now runs in batches of five and retries a start up to four times.
4. The shell protocol read the completion marker only at the start of a line, so a command whose output did not
   end in a newline (`runtime_info`'s package list) hung the run's final bookkeeping. The marker is now written on
   its own line.
5. Two controller replicas restarting the same service at the same moment: the second restart's kill was seen by
   the poller as an exit nobody caused and opened a spurious `exit` fault, which inflated the "needed" restart
   count in the conflict scenario. In-flight restarts are now counted per service, and an exit is attributed to a
   pending crash fault before the injector has stamped it.
6. The cascade's memory backlog of 1 MiB per failed check never reached the 64 MiB limit in 50 s, so no service
   was killed by the kernel and the scenario was a plain crash. The "OOM exits" column was in fact counting the
   unattributed exits of item 5. Renamed to `unexpected_exits`, and a separate `oom_kills` column now counts kernel
   OOM kills of the slot's containers from the VM's kernel log.
7. An episode ended while restarts were still in flight, so the next reset could race them. The actuator now
   counts in-flight requests and the episode waits for them (up to 20 s, recorded as `actuator_idle`).
8. A reset of the cascade scenario could leave the backlog armed in kept containers while touched ones were
   re-created, so a kept service filled its memory and was killed during the reset ("services did not become
   ready"). Kept services are now disarmed (SIGHUP) before anything is removed.

A second development pass on seed 0 for `conflict` and `cascade` (12 episodes) confirmed items 5 and 6.

## Tuning (2026-12-30, seeds 1000-1002)

Only one constant was chosen on the tuning split: the cascade backlog per failed dependency check
(`cluster.BACKLOG_MIB`).

| Backlog per check | Episodes | Episodes with a kernel OOM kill | Harness errors |
| --- | --- | --- | --- |
| 4 MiB | 18 | 3 | 0 |
| 8 MiB | 17 | 17 | 1 (reset before item 8 was fixed) |

8 MiB was kept, because the scenario is meant to be a cascade of memory exhaustion, and at 4 MiB it mostly was
not. Then the full tuning grid (288 episodes, 4 workers) was run with every other constant as first written; its
results are in `results/container/tuning/`. No constant was changed after it. All other magnitudes (latency
600 ms, loss 35%, pids limit 48, 20 s fault windows, authority budgets, 8 s stability window, 60 s horizon) were
set before any episode ran and were not tuned.
