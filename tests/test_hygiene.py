"""The study must stay free of out-of-scope references, secrets and network exposure."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_repo_scan_is_clean():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "scan_repo.py")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout


def test_readiness_checklist_is_well_formed():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_readiness.py"), "--structure"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
