"""Every generated macro the manuscript uses must be defined, and the committed PDF must match its hash file."""
import hashlib
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PAPER = ROOT / "paper"
BUILTIN = {"sw", "fm", "pctci", "numci", "ie", "eg", "pdc", "pdt", "draftonly"}


def _numbers() -> str:
    p = PAPER / "generated" / "numbers.tex"
    if not p.exists():
        pytest.skip("report not generated yet")
    extra = ""
    for name in ("testbed_numbers.tex", "container_numbers.tex"):
        f = PAPER / "generated" / name
        extra += f.read_text() if f.exists() else ""
    return p.read_text() + extra


def _defined_macros(text: str) -> set:
    return set(re.findall(r"\\newcommand\{\\([A-Za-z]+)\}", text))


def _defined_cs(text: str) -> set:
    return set(re.findall(r"\\csname ([^\\]+)\\endcsname\{", text))


@pytest.mark.parametrize("name", ["paper.tex", "supplement.tex"])
def test_all_generated_macros_are_defined(name):
    nums = _numbers()
    defined, cs = _defined_macros(nums), _defined_cs(nums)
    tex = (PAPER / name).read_text()
    data = re.compile(r"\\([A-Za-z]*(?:Est|Min|Max|Lo|Hi)[A-Za-z]+|gap[A-Za-z]+|n[A-Z][A-Za-z]*|[a-z]+Seed[A-Za-z]*|wilsonHalf|pyver|numpyver|scipyver|mplver|codeHash|horizon|tb[A-Z][A-Za-z]*|cx[A-Z][A-Za-z]*)\b")  # noqa: E501
    missing = sorted({m for m in data.findall(tex) if m not in defined and m not in BUILTIN})
    assert not missing, "\n".join(missing)
    for m in re.finditer(r"\\sw\{([^}]*)\}\{([^}]*)\}\{([^}]*)\}\{([^}]*)\}\{([^}]*)\}", tex):
        assert ":".join(("sw",) + m.groups()) in cs, m.group(0)
    for m in re.finditer(r"\\pd([ct])\{([^}]*)\}\{([^}]*)\}", tex):
        stem = "pdclean" if m.group(1) == "c" else "pdttr"
        for tag in ("Est", "Lo", "Hi"):
            assert f"{stem}{tag}{m.group(2)}{m.group(3)}" in defined, m.group(0)
    for m in re.finditer(r"\\fm\{([^}]*)\}\{([^}]*)\}", tex):
        assert ":".join(("fm",) + m.groups()) in cs, m.group(0)


def test_pdf_matches_recorded_hash():
    pdf, h = PAPER / "paper.pdf", PAPER / "paper.pdf.sha256"
    if not (pdf.exists() and h.exists()):
        pytest.skip("pdf not built")
    assert h.read_text().split()[0] == hashlib.sha256(pdf.read_bytes()).hexdigest()


def _tex() -> str:
    return (PAPER / "paper.tex").read_text()


def test_sweep_table_has_one_row_per_sweep_and_no_fault_ttr_is_blank():
    import csv
    from shcsim.analysis import SW_NAME
    t = PAPER / "tables" / "sweep_ranges.tex"
    if not t.exists():
        pytest.skip("report not generated yet")
    body = [ln for ln in t.read_text().splitlines() if ln.endswith("\\\\") and "Swept" not in ln]
    assert len(body) == len(SW_NAME) == 17
    stale = [ln for ln in body if "Stale desired state" in ln or "Flaky" in ln]
    assert stale and all(ln.split("&")[-1].strip().startswith("--") for ln in stale)
    rows = list(csv.DictReader(open(ROOT / "results" / "sweeps_summary.csv")))
    for r in rows:
        if r["scenario"] in ("stale_desired", "flaky_probe", "envelope_stale_loose"):
            assert r["ttr_med"] == "" and r["ttr_lo"] == "" and r["ttr_hi"] == ""


def test_pooled_summary_rows_carry_a_range_and_no_interval():
    import csv
    p = ROOT / "results" / "summary.csv"
    if not p.exists():
        pytest.skip("report not generated yet")
    for r in csv.DictReader(open(p)):
        if r["scenario"] in ("All", "Core", "Loo") and r["metric"] not in ("rbs", "rbn", "prec", "rbblk"):
            assert r["ci_lo"] == "" and r["ci_hi"] == ""


def test_manuscript_uses_one_voice_and_no_revision_history():
    body = re.sub(r"(?m)^\s*%.*$", "", _tex())
    body = re.sub(r"\\cite\{[^}]*\}|\\texttt\{[^}]*\}", "", body)
    assert not re.search(r"\b(we|our|ours|us)\b", body, flags=re.I), "use first person singular"
    for phrase in ("this revision", "earlier version", "first version", "previous version", "a review had", "added in this"):
        assert phrase not in body.lower(), phrase


def test_draft_text_is_guarded_by_the_submission_switch():
    for ln in _tex().splitlines():
        draft = re.search(r"not submitted|unreviewed|manuscript draft|draft status", ln, flags=re.I)
        if draft and not ln.lstrip().startswith("%"):
            assert "\\draftonly{" in ln, ln


def test_running_headers_do_not_claim_a_submission_status():
    for m in re.finditer(r"\\markboth\{([^}]*)\}\{([^}]*)\}", _tex()):
        for part in m.groups():
            assert not re.search(r"submitted|under review|accepted", part, flags=re.I), part


def test_every_reference_is_in_a_verification_log_and_every_citation_resolves():
    import json
    bib = set(re.findall(r"@\w+\{([^,]+),", (PAPER / "references.bib").read_text()))
    logs = set()
    for name in ("crossref_verification.json", "web_verification.json", "openalex_verification.json"):
        logs |= set(json.loads((ROOT / "docs" / name).read_text()))
    assert bib <= logs, sorted(bib - logs)
    cited = set()
    for name in ("paper.tex", "supplement.tex"):
        for m in re.finditer(r"\\cite\{([^}]*)\}", (PAPER / name).read_text()):
            cited |= {k.strip() for k in m.group(1).split(",")}
    assert cited <= bib, sorted(cited - bib)
