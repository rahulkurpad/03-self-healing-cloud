"""Paired sign-flip permutation test and Holm's step-down correction for the declared primary contrasts."""
from __future__ import annotations

import itertools

import numpy as np

EXACT_MAX = 16
DRAWS = 100_000


def signflip_p(d, seed: int = 20261229) -> float:
    """Two-sided p-value for H0: paired differences are symmetric about 0 (|mean| as the statistic).

    Zero differences carry no sign information and are kept (they add nothing to either tail). Exact enumeration
    for up to 16 non-zero pairs; otherwise 100000 random sign vectors with the +1 correction.
    """
    d = np.asarray(d, dtype=float)
    d = d[~np.isnan(d)]
    nz = d[d != 0]
    if len(nz) == 0:
        return 1.0
    obs = abs(d.sum())
    if len(nz) <= EXACT_MAX:
        cnt = tot = 0
        for signs in itertools.product((1.0, -1.0), repeat=len(nz)):
            tot += 1
            cnt += abs((nz * np.array(signs)).sum()) >= obs - 1e-12
        return cnt / tot
    rng = np.random.default_rng(seed)
    s = rng.choice((-1.0, 1.0), size=(DRAWS, len(nz)))
    stat = np.abs(s @ nz)
    return float((1 + (stat >= obs - 1e-12).sum()) / (DRAWS + 1))


def holm(pvals: dict, alpha: float = 0.05) -> dict:
    """Holm step-down: adjusted p-values (monotone, capped at 1) and reject flags, keyed as the input."""
    keys = sorted(pvals, key=lambda k: pvals[k])
    m = len(keys)
    out, running = {}, 0.0
    for i, k in enumerate(keys):
        adj = min(1.0, (m - i) * pvals[k])
        running = max(running, adj)
        out[k] = dict(p=pvals[k], p_holm=running, reject=running <= alpha)
    return out
