import math

import numpy as np

from shcsim.stats import boot_ci, boot_idx, paired_ci, wilson


def test_wilson_known_value():
    p, lo, hi = wilson(50, 100)
    assert p == 0.5 and abs(lo - 0.4038) < 1e-3 and abs(hi - 0.5962) < 1e-3
    assert math.isnan(wilson(0, 0)[0])


def test_bootstrap_ci_brackets_estimate_and_is_reproducible():
    x = np.random.default_rng(0).normal(10, 2, 400)
    idx = boot_idx(400, 500)
    e, lo, hi = boot_ci(x, np.mean, idx)
    assert lo < e < hi and abs(e - 10) < 0.5
    assert boot_ci(x, np.mean, idx) == (e, lo, hi)


def test_paired_ci_detects_shift():
    rng = np.random.default_rng(1)
    base = rng.normal(0, 1, 300)
    e, lo, hi = paired_ci(base + 1.0, base, np.mean, boot_idx(300, 500))
    assert abs(e - 1.0) < 1e-9 and lo > 0.9 and hi < 1.1
