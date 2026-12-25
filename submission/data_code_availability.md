# Data and code availability

All code and data behind the paper are in the directory `studies/03-self-healing-cloud` of
https://github.com/rahulkurpad/research-artifacts. The directory holds the simulator (`src/shcsim/`), tests,
experiment and analysis scripts, the raw per-run outputs of the held-out main grid (11 scenarios, 24
controllers, 500 seeds) and of 17 sensitivity sweeps, the local process testbed (`src/shctestbed/`) with its
per-episode runs and traces (`results/testbed/`: 4 faults, 5 controllers, 10 held-out seeds, loopback only), summaries with intervals, sample audit traces, the code
freeze records, and the manuscript sources. `make reproduce` rebuilds the environment from a hash-locked
requirements file, runs the tests, reruns every experiment and the testbed, and regenerates every number, table and figure.
The development grid (seeds 0-99) is not shipped; `make dev` regenerates it.

Code is released under Apache-2.0 and data under CC BY 4.0. All data are synthetic; there are no restrictions
on access.

For double-anonymous review, the repository link is withheld from `manuscript_anonymous.pdf` and must be given
to the editor through an anonymised mirror.

Before submission, the study directory must be pushed to the public repository and archived with a persistent
identifier (for example a Zenodo DOI), and that identifier added to the paper and this statement. As of this
package the public repository does not yet contain the study.
