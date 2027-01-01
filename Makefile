# One-command reproduction: `make reproduce`
# Order: environment, tests, held-out experiments (needs results/freeze.json), a rerun of the local process testbed
# into results/testbed/rerun/ (needs results/testbed/freeze.json), a rerun of the container testbed's first final seed (needs results/container/
# freeze.json and Finch; skipped with a notice without Finch), report, scan, then the optional PDF.
PY ?= python3
VENV ?= .venv
BIN := $(VENV)/bin
# The package is imported from src/ directly; nothing is installed into the environment except the locked wheels.
export PYTHONPATH := $(CURDIR)/src

.PHONY: reproduce venv test experiments dev testbed testbed-rerun testbed-dev container container-dev container-tuning \
	container-rerun container-rerun-full report paper submission scan verify-pdf readiness clean

reproduce: venv test experiments testbed-rerun container-rerun report scan paper
	@echo "Reproduction complete: results/ and paper/ tables, figures and numbers. PDF: see the paper step above."

venv:
	$(PY) -m venv $(VENV)
	$(BIN)/pip install --quiet --require-hashes -r requirements.lock

test:
	$(BIN)/python -m pytest

experiments:
	$(BIN)/python scripts/run_experiments.py
	$(BIN)/python scripts/run_failure_analysis.py 500

dev:
	$(BIN)/python scripts/run_experiments.py --dev 100

# Local multi-process testbed: 14 real processes on 127.0.0.1, real faults, about 65 minutes with 5 workers.
TB_WORKERS ?= 5
testbed:
	$(BIN)/python scripts/run_testbed.py --workers $(TB_WORKERS)

# Reproduction: rerun the frozen testbed grid into results/testbed/rerun/ (not shipped) and compare it with the
# released runs, which are left untouched. TB_RERUN_SEEDS limits the seeds (empty: all ten, about 65 minutes).
TB_RERUN_SEEDS ?=
testbed-rerun:
	rm -rf results/testbed/rerun
	$(BIN)/python scripts/run_testbed.py --rerun results/testbed/rerun $(if $(TB_RERUN_SEEDS),--seeds $(TB_RERUN_SEEDS)) \
		--workers $(TB_WORKERS)
	$(BIN)/python scripts/testbed_report.py --compare results/testbed/rerun

testbed-dev:
	$(BIN)/python scripts/run_testbed.py --dev --workers $(TB_WORKERS)
	$(BIN)/python scripts/testbed_report.py results/testbed/dev

# Container testbed: 14 service containers per deployment in the local Finch VM, real faults, an independent
# permission authority. scripts/container_step.sh starts the VM only if it is stopped (and then stops it again),
# builds the image if it is missing, and removes every testbed container and network on exit.
CX_WORKERS ?= 4
CX_RERUN_SEEDS ?= 1
container-dev:
	sh scripts/container_step.sh $(BIN)/python scripts/run_container.py --split dev --workers $(CX_WORKERS)
	$(BIN)/python scripts/container_report.py results/container/dev

container-tuning:
	sh scripts/container_step.sh $(BIN)/python scripts/run_container.py --split tuning --workers $(CX_WORKERS)
	$(BIN)/python scripts/container_report.py results/container/tuning

# The final grid on fresh seeds; refuses to run if the code differs from the freeze or if it has already run.
container:
	sh scripts/container_step.sh $(BIN)/python scripts/run_container.py --workers $(CX_WORKERS)

# Reproduction: rerun the frozen final grid on its first CX_RERUN_SEEDS seeds into results/container/rerun/
# (not shipped) and compare it with the released runs; container-rerun-full reruns all final seeds (hours).
container-rerun:
	rm -rf results/container/rerun
	sh scripts/container_step.sh $(BIN)/python scripts/run_container.py --rerun results/container/rerun \
		$(if $(CX_RERUN_SEEDS),--seeds $(CX_RERUN_SEEDS)) --workers $(CX_WORKERS)
	$(BIN)/python scripts/container_report.py --compare results/container/rerun

container-rerun-full:
	$(MAKE) container-rerun CX_RERUN_SEEDS=

report:
	$(BIN)/python scripts/make_report.py
	$(BIN)/python scripts/testbed_report.py
	$(BIN)/python scripts/container_report.py

scan:
	$(BIN)/python scripts/scan_repo.py

# Optional: skipped with a notice unless tectonic 0.17.0 is installed; set REQUIRE_PDF=1 to make it an error.
paper:
	sh scripts/build_paper.sh

# Anonymous and named submission PDFs and the cover letter (needs tectonic 0.17.0).
submission:
	sh submission/build_submission.sh

# Exit 0 only if every row of submission/READINESS_CHECKLIST.md is PASS or NOT-APPLICABLE.
readiness:
	$(BIN)/python scripts/check_readiness.py

verify-pdf:
	cd paper && shasum -a 256 -c paper.pdf.sha256

clean:
	rm -rf results/*.csv results/environment.json results/config.json results/headline.md results/audit_samples paper/generated paper/tables paper/figures paper/paper.pdf
