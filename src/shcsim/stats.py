"""Small, dependency-light statistics: Wilson intervals, percentile bootstrap, paired bootstrap."""
from __future__ import annotations

import math

import numpy as np

B_DEFAULT = 2000
Z95 = 1.959963984540054


def wilson(k: float, n: float, z: float = Z95) -> tuple:
    """Wilson score interval for a binomial proportion; returns (estimate, lo, hi)."""
    if n <= 0:
        return (math.nan, math.nan, math.nan)
    ph = k / n
    den = 1 + z * z / n
    c = (ph + z * z / (2 * n)) / den
    h = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / den
    return (ph, max(0.0, c - h), min(1.0, c + h))


def wilson_max_halfwidth(n: int) -> float:
    """Largest half-width of the Wilson interval for n trials (attained at p = 0.5)."""
    _, lo, hi = wilson(n / 2, n)
    return (hi - lo) / 2


def boot_idx(n: int, B: int = B_DEFAULT, seed: int = 12345) -> np.ndarray:
    return np.random.default_rng(seed).integers(0, n, size=(B, n))


def boot_ci(x: np.ndarray, fn, idx: np.ndarray, alpha: float = 0.05) -> tuple:
    """Estimate fn(x) with a percentile bootstrap CI; NaNs are dropped before resampling."""
    x = np.asarray(x, dtype=float)
    x = x[~np.isnan(x)]
    if len(x) == 0:
        return (math.nan, math.nan, math.nan)
    est = float(fn(x))
    n = len(x)
    ii = idx if idx.shape[1] == n else boot_idx(n, idx.shape[0])
    vals = fn_axis(fn, x[ii])
    lo, hi = np.quantile(vals, [alpha / 2, 1 - alpha / 2])
    return (est, float(lo), float(hi))


def fn_axis(fn, mat: np.ndarray) -> np.ndarray:
    if fn is np.mean:
        return mat.mean(axis=1)
    if fn is np.median:
        return np.median(mat, axis=1)
    return np.array([fn(r) for r in mat])


def paired_ci(x: np.ndarray, y: np.ndarray, fn, idx: np.ndarray, alpha: float = 0.05) -> tuple:
    """CI for fn over per-seed differences x - y (median or mean of paired differences), resampling seeds."""
    d = np.asarray(x, float) - np.asarray(y, float)
    est = float(fn(d))
    vals = fn_axis(fn, d[idx])
    lo, hi = np.quantile(vals, [alpha / 2, 1 - alpha / 2])
    return (est, float(lo), float(hi))
