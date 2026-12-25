# Pre-submission checklist

Status as prepared. **HUMAN** marks a step only the author can do or decide.

## Manuscript

- [x] IEEEtran journal format, 14 pages main paper, 5-page supplement.
- [x] Title and abstract state that the main evidence is a simulation; claims are limited to the model and, for
      the testbed, to one host.
- [x] Abstract leads with the negative results.
- [x] Per-scenario results with Wilson and paired-bootstrap intervals; pooled means marked descriptive.
- [x] Cells that follow from construction are marked in Tables III-V and Fig. 2.
- [x] Every post-hoc change and held-out rerun is recorded (Section IX, `results/dev_log.md` and
      `results/testbed/dev_log.md`).
- [x] Local process testbed (Section VII) reported separately from the simulation; loopback-only binds checked by
      tests and by `lsof` on the live run.
- [x] Single voice (first person singular), no revision-history wording, draft text guarded by `\submissiontrue`.
- [x] AI use disclosed in the Acknowledgment, as IEEE requires.
- [x] Anonymous copy has no name, contact, ORCID or repository link.
- [x] References with identifiers checked against Crossref; web references fetched (`docs/`).
- [ ] **HUMAN** Read both PDFs end to end and confirm every statement, especially the Acknowledgment's
      account of who did what.
- [ ] **HUMAN** Decide on length: accept the TNSM charge of US$220 for each page beyond 10 (US$880 at 14 pages),
      or ask for a cut to 10 pages by moving more material to the supplement.

## Declarations

- [ ] **HUMAN** Confirm the affiliation line ("independent researcher") and that the competing-interest and
      funding statements in `declarations.md` and the cover letter are complete and accurate.
- [ ] **HUMAN** Confirm there is no related prior publication or concurrent submission (the cover letter says
      there is none).
- [ ] **HUMAN** Confirm the CC BY 4.0 grant on the repository copy of the text is acceptable to you alongside
      IEEE's copyright transfer or open-access licence choice at acceptance.

## Artifact

- [x] Tests pass, exposure scan is clean, PDFs rebuilt with tectonic 0.17.0 and hashed.
- [ ] **HUMAN** Push the study to the public repository (the public copy holds only the initial commit) and add
      the IEEE "submitted to the IEEE" notice to the posted draft.
- [ ] **HUMAN** Archive the pushed release with a persistent identifier (for example Zenodo) and add the DOI to
      Section IX and `data_code_availability.md`.
- [ ] **HUMAN** If the review is double-anonymous, create an anonymised mirror of the study for the editor.

## Portal

- [ ] **HUMAN** Create or sign in to the TNSM author portal account, check its current template, review model
      and file requirements, and upload the manuscript matching the review model, the supplement and the cover
      letter.
- [ ] **HUMAN** Suggest or exclude reviewers if the portal asks.
