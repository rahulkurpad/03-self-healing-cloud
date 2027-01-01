# Submission package

Prepared, not submitted. Nothing in this directory has been sent to a journal.

## Target venue

**Primary: IEEE Transactions on Network and Service Management (TNSM), regular paper.**
TNSM covers the management of networks, systems and services, including fault and automated service
management, and its stated contribution types include performance evaluations
([journal page](https://www.comsoc.org/publications/journals/ieee-transactions-network-and-service-management)).
A controlled simulation study of remediation safety with negative results fits that scope better than
IEEE Transactions on Cloud Computing, whose papers usually evaluate systems on real or emulated cloud
infrastructure. The evidence here is a simulation plus a one-host process testbed, so TCC is not the first choice. TNSM accepts regular
papers at any time through its author portal. Ten pages are free, and each page beyond ten costs US$220
([policies](https://www.comsoc.org/publications/journals/ieee-tnsm/policies-guidelines)). The main paper is
14 pages, so the charge would be US$880 unless it is cut to 10.

**Fallback: IEEE Access.** It is broad in scope, accepts sound simulation studies and negative results, uses
single-anonymous review, and has no page limit. It is fully open access with an article processing charge of
US$2,160 for 2026 ([APC](https://ieeeaccess.ieee.org/about/article-processing-charges/)). Use it if TNSM rejects
the paper or if a fast decision matters more than venue fit.

## Contents

| File | Purpose |
| --- | --- |
| `manuscript_anonymous.pdf` | Main paper without author name, contact or repository link (for double-anonymous review) |
| `manuscript_named.pdf` | Main paper with author block (for single-anonymous review, the IEEE default) |
| `supplement_anonymous.pdf`, `supplement_named.pdf` | Supplementary material, matching versions |
| `cover_letter.tex`, `cover_letter.pdf` | Cover letter to the TNSM editor |
| `declarations.md` | Funding, competing interests, ethics, prior posting, author contribution |
| `data_code_availability.md` | Data and code availability statement |
| `ai_disclosure.md` | AI-use disclosure as placed in the Acknowledgment, with the IEEE policy it follows |
| `checklist.md` | Pre-submission checklist; items marked **HUMAN** need the author |
| `READINESS_CHECKLIST.md` | Final 20-item readiness checklist with evidence per row; `make readiness` checks it |
| `build_submission.sh` | Rebuilds every PDF here from `paper/` with tectonic 0.17.0 |
| `SHA256SUMS` | Hashes of the built PDFs |

Rebuild with `sh submission/build_submission.sh` from the study root (needs tectonic 0.17.0 and the generated
tables from `make report`). The script compiles scratch copies of `paper/` with a `switches.tex` that sets
`\submissiontrue` and, for the anonymous copy, `\anonymoustrue`; `paper/` itself keeps the public draft
settings.
