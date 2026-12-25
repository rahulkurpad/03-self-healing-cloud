#!/usr/bin/env python3
"""Fetch each web reference, record title, HTTP status and a SHA-256 of the response body.

Needs network access and is not part of the offline reproduction path. Output: docs/web_verification.json.
"""
import hashlib
import json
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

URLS = {
    "k8scontrollers": "https://kubernetes.io/docs/concepts/architecture/controller/",
    "opadocs": "https://www.openpolicyagent.org/docs/latest/policy-language/",
    "fowlercb": "https://martinfowler.com/bliki/CircuitBreaker.html",
    "sredoc": "https://sre.google/sre-book/introduction/",
    "cloudflare2019": "https://blog.cloudflare.com/details-of-the-cloudflare-outage-on-july-2-2019/",
    "sun2022": "https://www.usenix.org/conference/osdi22/presentation/sun",
    "sun2024": "https://www.usenix.org/conference/osdi24/presentation/sun-xudong",
    "li2020": "https://www.usenix.org/conference/nsdi20/presentation/li",
    "huang2022": "https://www.usenix.org/conference/osdi22/presentation/huang-lexiang",
    "sreautomation": "https://sre.google/sre-book/automation-at-google/",
}

out = {}
for key, url in URLS.items():
    req = urllib.request.Request(url, headers={"User-Agent": "research-artifacts-verification"})
    try:
        r = urllib.request.urlopen(req, timeout=40)
        body = r.read()
        m = re.search(rb"<title[^>]*>(.*?)</title>", body, re.S | re.I)
        out[key] = dict(url=url, status=r.status, title=(m.group(1).decode("utf-8", "replace").strip() if m else ""),
                        sha256=hashlib.sha256(body).hexdigest(), bytes=len(body),
                        retrieved=datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    except Exception as e:  # record the failure instead of hiding it
        out[key] = dict(url=url, error=repr(e))
dest = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("docs/web_verification.json")
dest.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
for k, v in out.items():
    print(k, v.get("status"), v.get("title", v.get("error", ""))[:90])
