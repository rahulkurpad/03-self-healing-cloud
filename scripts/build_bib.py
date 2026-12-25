#!/usr/bin/env python3
"""Fetch bibliographic metadata for DOI-bearing references from Crossref and write a verification log.

The authoritative references.bib is committed; this script documents how DOI entries were verified.
Requires network access and is not part of the offline reproduction path.
"""
import json
import sys
import urllib.request
from pathlib import Path

DOIS = {
    "kephart2003": "10.1109/MC.2003.1160055", "burns2016": "10.1145/2890784",
    "verma2015": "10.1145/2741948.2741964", "arcaini2015": "10.1109/SEAMS.2015.10",
    "basiri2016": "10.1109/MS.2016.60", "gunawi2016": "10.1145/2987550.2987583",
    "notaro2021": "10.1145/3483424", "avizienis2004": "10.1109/TDSC.2004.2",
    "huebscher2008": "10.1145/1380584.1380585", "ghosh2007": "10.1016/j.dss.2006.06.011",
    "rahman2019": "10.1016/j.infsof.2018.12.004", "wilson1927": "10.1080/01621459.1927.10502953",
    "shambaugh2016": "10.1145/2980983.2908083", "chen2024": "10.1145/3627703.3629553",
    "soldani2022": "10.1145/3501297", "candea2004": "10.1109/MC.2004.219",
    "ahmed2023": "10.1109/ICSE48619.2023.00149", "jiang2020": "10.1145/3368089.3417054",
    "metcalfe1976": "10.1145/360248.360253", "efron1979": "10.1214/aos/1176344552",
    "sargent2013": "10.1057/jos.2012.20", "saltzer1975": "10.1109/PROC.1975.9939",
    "hellerstein2004": "10.1002/047166880X", "weyns2023": "10.1145/3589227",
    "weyns2021": "10.1109/SEAMS51251.2021.00036", "ghosh2022": "10.1145/3542929.3563482",
    "liu2019": "10.1145/3317550.3321438", "gu2023": "10.1145/3600006.3613161",
    "huang2017": "10.1145/3102980.3103005", "bronson2021": "10.1145/3458336.3465286",
    "alshiekh2018": "10.1609/aaai.v32i1.11797",
}

out = {}
for key, doi in DOIS.items():
    req = urllib.request.Request(f"https://api.crossref.org/works/{doi}", headers={"User-Agent": "research-artifacts"})
    m = json.load(urllib.request.urlopen(req, timeout=30))["message"]
    out[key] = dict(doi=doi, title=m["title"][0], container=(m.get("container-title") or [""])[0],
                    authors=[f"{a.get('family', '')}, {a.get('given', '')}"
                             for a in (m.get("author") or m.get("editor") or [])],
                    volume=m.get("volume"), issue=m.get("issue"), page=m.get("page"), year=m["issued"]["date-parts"][0][0])
dest = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("docs/crossref_verification.json")
dest.write_text(json.dumps(out, indent=1, ensure_ascii=False))
print("wrote", dest)
