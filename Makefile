# One-command reproduction: `make reproduce`
# Order: environment, tests, held-out experiments (needs results/freeze.json), the local testbed (needs
# results/testbed/freeze.json), report, scan, then the optional PDF.
PY ?= python3
VENV ?= .venv
BIN := $(VENV)/bin
# The package is imported from src/ directly; nothing is installed into the environment except the locked wheels.
export PYTHONPATH := $(CURDIR)/src

.PHONY: reproduce venv test experiments dev testbed testbed-dev report paper submission scan verify-pdf clean

reproduce: venv test experiments testbed report scan paper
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

testbed-dev:
	$(BIN)/python scripts/run_testbed.py --dev --workers $(TB_WORKERS)
	$(BIN)/python scripts/testbed_report.py results/testbed/dev

report:
	$(BIN)/python scripts/make_report.py
	$(BIN)/python scripts/testbed_report.py

scan:
	$(BIN)/python scripts/scan_repo.py

# Optional: skipped with a notice unless tectonic 0.17.0 is installed; set REQUIRE_PDF=1 to make it an error.
paper:
	sh scripts/build_paper.sh

# Anonymous and named submission PDFs and the cover letter (needs tectonic 0.17.0).
submission:
	sh submission/build_submission.sh

verify-pdf:
	cd paper && shasum -a 256 -c paper.pdf.sha256

clean:
	rm -rf results/*.csv results/environment.json results/config.json results/headline.md results/audit_samples paper/generated paper/tables paper/figures paper/paper.pdf
