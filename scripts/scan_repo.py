#!/usr/bin/env python3
"""Final exposure/secret/scope scan over this study's files (exit 1 on any hit).

Scope terms are assembled from fragments so this file does not contain them verbatim.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".venv", "__pycache__", ".pytest_cache", ".ruff_cache", "shcsim.egg-info"}
SKIP_PATHS = (ROOT / "results" / "testbed" / "rerun", ROOT / "results" / "container" / "rerun")
TEXT_EXT = {".py", ".md", ".tex", ".bib", ".txt", ".toml", ".lock", ".csv", ".json", ".sh", ".cfg", ".yml", ".yaml",
            "", ".gitignore"}

SCOPE = [r"\b" + "ama" + "zon", r"\b" + "a" + "ws" + r"\b", "berry" + "essa", r"\b" + "sd" + "ma" + r"\b",
         "employ" + "er", "eb-?1" + "a", "us" + "cis", "immigra", r"\bpetition", "evidence-?build", r"\bmid" + r"way\b",
         r"\bbra" + r"zil\b", "cust" + "omer", "corp" + r"\.", "intern" + "al-", "nebu" + "la"]
SECRETS = [r"AKIA[0-9A-Z]{16}", r"ASIA[0-9A-Z]{16}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"ghp_[A-Za-z0-9]{30,}",
           r"xox[baprs]-[A-Za-z0-9-]{10,}",
           r"(?i)(secret|passwd|password|api[_-]?key|token)\s*[:=]\s*['\"][^'\"\s]{8,}",
           r"eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}\."]
EXPOSURE = [r"\.bind\(", r"\.listen\(", r"0\.0\.0\.0", r"http\.server", r"socketserver", r"uvicorn", r"flask",
            r"fastapi", r"/Users/", r"/home/[a-z]"]
# The local testbed starts one HTTP server per service. It is allowed only in this file and only while the file binds
# to the loopback constant; anything else in the study that matches an exposure pattern is still a hit.
TESTBED_SERVER = "src/shctestbed/service.py"
LOOPBACK_BIND = (r'^HOST = "127\.0\.0\.1"', r"HTTPServer\(\(HOST,")
# The container testbed's in-container server is allowed only in this file and only while every server it builds
# binds an address that has passed the private-address check (which refuses loopback, wildcard and public addresses).
CONTAINER_SERVER = "src/shccontainer/agent.py"
PRIVATE_BIND = (r"^def private_addr\(", r"HTTPServer\(\(private_addr\(bind\),")
EMAIL = r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
AUTHOR_CONTACT = {"rahul.kurpad@gmail.com"}  # the author's own contact address, published on purpose


def main() -> int:
    hits = []
    for f in sorted(ROOT.rglob("*")):
        if (not f.is_file() or any(p in SKIP_DIRS for p in f.parts)
                or any(f.is_relative_to(p) for p in SKIP_PATHS) or f.name == "scan_repo.py"):
            continue
        if f.suffix not in TEXT_EXT:
            continue
        try:
            text = f.read_text()
        except UnicodeDecodeError:
            continue
        if f.name == "requirements.lock":
            text = "\n".join("" if "--hash=" in ln else ln for ln in text.splitlines())
        rel = f.relative_to(ROOT)
        allow = set()
        if str(rel) == TESTBED_SERVER:
            if all(re.search(p, text, flags=re.M) for p in LOOPBACK_BIND):
                allow = {r"http\.server"}
            else:
                hits.append(f"exposure: {rel}: testbed server is not bound to the loopback constant")
        if str(rel) == CONTAINER_SERVER:
            if (all(re.search(p, text, flags=re.M) for p in PRIVATE_BIND)
                    and len(re.findall(r"HTTPServer\(", text)) == len(re.findall(r"HTTPServer\(\(private_addr\(", text))):
                allow = {r"http\.server"}
            else:
                hits.append(f"exposure: {rel}: container server does not bind through private_addr")
        for label, pats in (("scope", SCOPE), ("secret", SECRETS), ("exposure", EXPOSURE), ("email", [EMAIL])):
            for pat in pats:
                if label == "exposure" and pat in allow:
                    continue
                for m in re.finditer(pat, text, flags=re.I if label == "scope" else 0):
                    if label == "email" and m.group(0) in AUTHOR_CONTACT:
                        continue
                    line = text.count("\n", 0, m.start()) + 1
                    hits.append(f"{label}: {rel}:{line}: {m.group(0)[:60]}")
    for h in hits[:200]:
        print(h)
    print(f"scan: {len(hits)} hit(s)")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
