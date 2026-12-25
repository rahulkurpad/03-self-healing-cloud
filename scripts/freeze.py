#!/usr/bin/env python3
"""Record the hash of the frozen simulator code before the held-out seeds are run."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from shcsim.runner import write_freeze  # noqa: E402

NOTE = ("Code hash recorded by the author before the held-out run. The repository cannot show that the hash was "
        "written before the results; that order is attested by the author. The first freeze (hash 07563e803885...) "
        "preceded one held-out run. After that run I added the controller rg_full_r4 (Rules+Gov+R4), appended last so "
        "no existing controller's random stream changed, froze again, and reran everything. Only the new "
        "controller's cells are new; the others reproduce the first run row for row. The second freeze (hash "
        "f3f021fba573...) preceded the second held-out run. After it I added rg_full_r4s (symptom-excluding readiness "
        "rule), rg_full_r4_fb and decl_fb (blast radius counted over all dependents), appended last, checked them on "
        "the development seeds only, froze a third time and reran everything; the 21 earlier controllers reproduce "
        "the second run row for row. "
        "run_experiments.py refuses to run if the frozen files differ from this hash.")


if __name__ == "__main__":
    fz = write_freeze(ROOT / "results", NOTE)
    print("froze", fz["code_sha256"])
