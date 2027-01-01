#!/usr/bin/env python3
"""Fetch metadata from OpenAlex for references that have no DOI and write a verification log.

Needs network access and is not part of the offline reproduction path. Output: docs/openalex_verification.json.
"""
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

WORKS = {"holm1979": "W2121044470"}

out = {}
for key, wid in WORKS.items():
    req = urllib.request.Request(f"https://api.openalex.org/works/{wid}", headers={"User-Agent": "research-artifacts"})
    m = json.load(urllib.request.urlopen(req, timeout=30))
    src = (m.get("primary_location") or {}).get("source") or {}
    out[key] = dict(openalex=m["id"], title=m["title"], year=m["publication_year"], venue=src.get("display_name"),
                    authors=[a["author"]["display_name"] for a in m.get("authorships", [])],
                    volume=m["biblio"].get("volume"), first_page=m["biblio"].get("first_page"),
                    last_page=m["biblio"].get("last_page"),
                    retrieved=datetime.now(timezone.utc).strftime("%Y-%m-%d"))
dest = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("docs/openalex_verification.json")
dest.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
for k, v in out.items():
    print(k, v["year"], v["venue"], v["title"], v["authors"])
