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
* The manuscript is an unreviewed draft. It has not been submitted anywhere. `submission/` holds the prepared
  submission package (target venue, manuscripts, cover letter, declarations, checklist).
* Author and contact: Rahul Kurpad, rahul.kurpad@gmail.com.

## One-command reproduction

```
make reproduce
```

Steps, in this order: `venv` (from the hash-locked `requirements.lock`, `pip --require-hashes`; the package is
imported from `src/` through `PYTHONPATH`, so no build tool is installed or needed), `test`,
`experiments` (held-out seeds; refuses to run if the frozen code differs from `results/freeze.json`), `testbed`
(the local process testbed on held-out seeds 30000-30009; refuses to run if the code differs from
`results/testbed/freeze.json`; about 65 minutes with `TB_WORKERS=5`, the setting used), `report`,
`scan` (exposure/secret/scope scan), then `paper`. The experiments take about 15 to 45 minutes depending on core
count and host load. The PDF step is optional: it runs only if tectonic 0.17.0 is installed (the engine and its
default bundle are what produced the committed PDFs), builds with `SOURCE_DATE_EPOCH` fixed, and records the PDF
hashes; otherwise it prints a notice and the run still succeeds (`REQUIRE_PDF=1` makes it an error).
`make verify-pdf` checks the committed PDF hashes. Individual steps: `make test`, `make experiments`,
`make report`, `make scan`, `make paper`, `make dev` (development seeds 0-99 into `results/dev/`; the development
grid is not shipped, only `results/dev_log.md`), `make testbed`, `make testbed-dev` (testbed development seeds 0-2
into `results/testbed/dev/`, not shipped; `results/testbed/dev_log.md` records them).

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
| `src/shcsim/` | Simulator: `world.py` (ground truth, faults, actions, ledger), `controllers.py`, `humans.py`, `scenarios.py`, `experiment.py`, `runner.py`, `analysis.py`, `figures.py`, `stats.py` |
| `tests/` | Safety invariants, world mechanics, extensions, statistics, paper macros, repository hygiene |
| `scripts/` | `run_testbed.py`, `testbed_report.py`, `run_experiments.py`, `freeze.py`, `run_failure_analysis.py`, `make_report.py`, `scan_repo.py`, `build_paper.sh`, `build_bib.py` and `verify_web_refs.py` (need network, not part of reproduction) |
| `results/` | Raw runs, sweeps, summaries, `freeze.json`, `environment.json`, `dev_log.md`, `audit_samples/` (no development grid); `testbed/` holds the testbed's runs, traces, summary, freeze, environment and development log |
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
* An AI coding assistant (Kiro) wrote code, tests, analysis and manuscript text under the author's direction; see
  the manuscript's Acknowledgment. No human peer review has taken place.
