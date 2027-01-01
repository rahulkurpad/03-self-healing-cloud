# Safety layers for automated cloud remediation

A seeded fault-injection study of a reconciliation loop with an independent permission envelope, verified
actions and rollback, compared with manual response (with and without a periodic audit), rule engines, rule
engines that receive the loop's layers one at a time (with and without a readiness-restart rule), and
readiness-rule and blast-radius variants, and single-factor ablations, over 11 scenarios and 24 controllers.
Main finding: a governed rule engine whose readiness rule skips services with an unready dependency matches the
loop's clean recovery in every scenario, so the loop's dependency-aware diagnosis adds nothing measurable here.

* Manuscript: `paper/paper.tex` (IEEEtran journal), supplement `paper/supplement.tex`; built PDFs
  `paper/paper.pdf`, `paper/supplement.pdf` with hashes in `paper/paper.pdf.sha256`.
* The main study runs in an isolated in-process simulator. A separate local testbed (`src/shctestbed/`,
  `results/testbed/`) runs five of the controllers, with the simulator's code unchanged, against 14 real processes
  on this host under four real faults (crash, hang, slow dependency, stale readiness). Its listeners bind to
  127.0.0.1 only and serve no data; faults are OS signals and a file in a private temporary directory. Neither part
  uses a cloud service, cloud SDK, credential or real infrastructure. Simulator and testbed results are reported
  separately and never pooled.
* A third part, the container testbed (`src/shccontainer/`, `deploy/container/`, `results/container/`), runs three
  of the controllers, unchanged, against 14 service containers per deployment in the local Finch virtual machine,
  with an independent permission authority and real network, resource, telemetry, controller and envelope faults
  (15 scenarios, 3 envelope modes, fresh final seeds 70000-70009, 960 episodes, seven preregistered primary
  contrasts with Holm correction in `results/container/PREREGISTRATION.md`). Services sit on an internal container
  network and publish nothing; only the collector, oracle and authority publish a port, on the host's 127.0.0.1.
  Its results are reported apart from the simulator and the process testbed.
* The manuscript is an unreviewed draft. It has not been submitted anywhere. `submission/` holds the prepared
  submission package (target venue, manuscripts, cover letter, declarations, checklist).
* Author and contact: Rahul Kurpad, rahul.kurpad@gmail.com.

## One-command reproduction

```
make reproduce
```

Steps, in this order: `venv` (from the hash-locked `requirements.lock`, `pip --require-hashes`; the package is
imported from `src/` through `PYTHONPATH`, so no build tool is installed or needed), `test`,
`experiments` (held-out seeds; refuses to run if the frozen code differs from `results/freeze.json`),
`testbed-rerun` (the local process testbed on held-out seeds 30000-30009, written to `results/testbed/rerun/` and
compared with the released runs, which are not touched; refuses to run if the code differs from
`results/testbed/freeze.json`; about 65 minutes with `TB_WORKERS=5`, the setting used), `container-rerun` (the
container testbed's first final seed, 96 episodes, about 30 minutes, written to `results/container/rerun/` and
compared with the released runs; needs Finch, otherwise skipped with a notice; `make container-rerun-full` reruns
all ten seeds, about five hours), `report`,
`scan` (exposure/secret/scope scan), then `paper`. The experiments take about 15 to 45 minutes depending on core
count and host load. The PDF step is optional: it runs only if tectonic 0.17.0 is installed (the engine and its
default bundle are what produced the committed PDFs), builds with `SOURCE_DATE_EPOCH` fixed, and records the PDF
hashes; otherwise it prints a notice and the run still succeeds (`REQUIRE_PDF=1` makes it an error).
`make verify-pdf` checks the committed PDF hashes. Individual steps: `make test`, `make experiments`,
`make report`, `make scan`, `make paper`, `make dev` (development seeds 0-99 into `results/dev/`; the development
grid is not shipped, only `results/dev_log.md`), `make testbed`, `make testbed-dev` (testbed development seeds 0-2
into `results/testbed/dev/`, not shipped; `results/testbed/dev_log.md` records them), `make container-dev`,
`make container-tuning`, `make container` (the final container grid, run once; refuses to run if
`results/container/runs.csv` exists or the code or preregistration differs from `results/container/freeze.json`).

The container testbed needs macOS with Finch (it drives containerd through `nerdctl` in Finch's lima virtual
machine, configured here with 5 vCPUs and 16 GiB). `scripts/container_step.sh` starts the VM only if it is
stopped and stops it again afterwards, builds the image `shcx-base:1` from `deploy/container/Containerfile` (base
image pinned by digest) if it is missing, and removes every container and network the testbed created.

The testbed needs macOS or Linux (it uses POSIX signals, `select` on pipes, and `lsof` in one test) and about 75
short-lived Python processes at a time with five workers. Its times are wall-clock times on the host that ran it,
so a rerun reproduces fault schedules and controller decisions in distribution, not to the millisecond.

Requirements: Python 3.12 or newer (Python 3.11 cannot install the lock; results were produced with the version in
`results/environment.json`). Figure PDFs contain no creation date.

## Seeds and the freeze

Development seeds 0-99 were used to build the code (`results/dev_log.md`). The development grid itself is not
shipped; `make dev` regenerates it. `scripts/freeze.py` records a SHA-256 of the simulator, controllers,
scenarios and experiment definition in `results/freeze.json` before the held-out main grid (seeds 10000-10499)
and sweeps (seeds 20000-20199) are run. `tests/test_extensions.py` checks that the released results match the
frozen hash. The repository cannot show that the freeze came before the run, because both were committed
together; that order is attested by the author. The study was frozen three times (see `results/freeze.json` and
`results/dev_log.md`).

## Layout

| Path | Content |
| --- | --- |
| `src/shctestbed/` | Local process testbed: `service.py` (one loopback-only service process), `cluster.py` (spawn, probe, restart, faults), `rtsim.py` (wall-clock event loop with the simulator's interface), `adapter.py` (World adapter for the frozen controllers), `episode.py`, `runner.py`, `analysis.py` |
| `src/shccontainer/` | Container testbed: `agent.py` (service, collector/oracle, authority and policy-source programs run inside the containers), `cluster.py` (deployment, reset, faults), `envelope.py` (actuator and envelope modes), `world.py` (World adapter), `episode.py` (scenarios, metrics), `runner.py` (workers, freeze), `contrasts.py` (the seven primary contrasts), `stats.py` (sign-flip test, Holm), `analysis.py`, `vm.py` |
| `deploy/container/` | `Containerfile`, fault scripts run inside the VM (`faults/*.sh`), `deployment.json` generated from the code (`scripts/run_container.py --deployment`) |
| `src/shcsim/` | Simulator: `world.py` (ground truth, faults, actions, ledger), `controllers.py`, `humans.py`, `scenarios.py`, `experiment.py`, `runner.py`, `analysis.py`, `figures.py`, `stats.py` |
| `tests/` | Safety invariants, world mechanics, extensions, statistics, paper macros, repository hygiene |
| `scripts/` | `run_testbed.py`, `testbed_report.py`, `run_container.py`, `container_report.py`, `container_step.sh`, `run_experiments.py`, `freeze.py`, `run_failure_analysis.py`, `make_report.py`, `scan_repo.py`, `check_readiness.py` (submission-readiness gate, `make readiness`), `build_paper.sh`, `build_bib.py`, `verify_web_refs.py` and `verify_openalex_refs.py` (need network, not part of reproduction) |
| `results/` | Raw runs, sweeps, summaries, `freeze.json`, `environment.json`, `dev_log.md`, `audit_samples/` (no development grid); `testbed/` holds the testbed's runs, traces, summary, freeze, environment and development log; `container/` holds the container testbed's preregistration, freeze, final runs, traces, primary contrasts, summary, environment, development log and the tuning split's runs |
| `paper/` | Manuscript, supplement, generated tables, figures, number macros, PDFs |
| `submission/` | Submission package: anonymous and named manuscripts, supplement, cover letter, declarations, checklist |
| `docs/` | Reference verification logs (`crossref_verification.json`, `web_verification.json`) |

## Licenses

| What | License | File |
| --- | --- | --- |
| Source code (`src/`, `scripts/`, `tests/`, `Makefile`) | Apache-2.0 | `LICENSE` |
| Data (`results/`, `DATA_CARD.md`) | CC BY 4.0 | `LICENSE-DATA` |
| Manuscript text and figures (`paper/`, documentation) | CC BY 4.0 | `LICENSE-TEXT` |

The licenses apply to the files in this repository. If a journal publishes the manuscript, its copyright terms
apply to the published version only, and the CC BY 4.0 grant for these files stays in place.

## Scope and integrity notes

* Human timings, error rates and telemetry noise are assumptions listed in `paper/tables/params.tex` and
  `results/config.json`; sensitivity sweeps are in `results/sweeps_summary.csv`.
* References with identifiers were checked against Crossref (`docs/crossref_verification.json`); web and USENIX
  pages were fetched and logged with title, status and a SHA-256 of the response (`docs/web_verification.json`).
  The one reference without a DOI (Holm 1979) was checked against OpenAlex (`docs/openalex_verification.json`).
* An AI coding assistant (Kiro) wrote code, tests, analysis and manuscript text under the author's direction; see
  the manuscript's Acknowledgment. No human peer review has taken place.
