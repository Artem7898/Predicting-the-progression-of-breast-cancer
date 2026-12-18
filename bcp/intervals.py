"""Patient-level bootstrap intervals conditional on fixed out-of-fold risks."""

import numpy as np
from numpy.typing import ArrayLike, NDArray

_Vector = NDArray[np.float64]


def _bootstrap(
    time: _Vector, event: _Vector, risks: _Vector, samples: int, rng: np.random.Generator
) -> _Vector:
    # A patient's bootstrap multiplicity multiplies every pair including them.
    # The denominator is identical for every repeat, so credit can be summed
    # across repeats before applying the resampling weights.
    n = len(time)
    weights = np.empty((samples, n), dtype=np.float32)
    for row in weights:
        row[:] = np.bincount(rng.integers(n, size=n), minlength=n)
    pairs = np.zeros(samples)
    twice_credit = np.zeros(samples)
    cases = np.flatnonzero(event)
    for start in range(0, len(cases), 512):
        idx = cases[start : start + 512]
        t = time[idx, None]
        eligible = (t < time) | ((t == time) & (event == 0))
        # Count wins twice, ties once. Keep integer counts until the final ratio.
        credit = np.zeros(eligible.shape, dtype=np.float32)
        for risk in risks:
            credit += risk[idx, None] > risk
            credit += risk[idx, None] >= risk
        credit[~eligible] = 0
        case_counts = weights[:, idx]
        pairs += np.sum((weights @ eligible.T) * case_counts, axis=1, dtype=np.float64)
        twice_credit += np.sum((weights @ credit.T) * case_counts, axis=1, dtype=np.float64)
    scores = np.full(samples, np.nan)
    np.divide(twice_credit, 2 * len(risks) * pairs, out=scores, where=pairs > 0)
    return scores


def intervals(
    time: ArrayLike,
    event: ArrayLike,
    study: ArrayLike,
    risks: ArrayLike,
    samples: int,
    seed: int,
) -> dict[str, list[float]]:
    """Compute 95% percentile intervals for the mean of repeated C-indices.

    Resample subjects within each study type, using the same indices across
    repeats. A sample with no comparable pair in either stratum is discarded
    for all three statistics. These intervals exclude model refitting variance.
    """
    t, e, s, r = (np.asarray(v, dtype=float) for v in (time, event, study, risks))
    if (
        not isinstance(samples, int)
        or samples <= 0
        or t.ndim != 1
        or t.shape != e.shape
        or t.shape != s.shape
        or r.ndim != 2
        or not len(r)
        or r.shape[1] != len(t)
        or not np.isfinite(t).all()
        or not np.isfinite(r).all()
        or not np.isin(e, [0, 1]).all()
        or set(s) != {1, 2}
    ):
        raise ValueError("Invalid bootstrap inputs")
    rng = np.random.default_rng(seed)
    scores = np.empty((2, samples))
    for row, group in zip(scores, (1, 2), strict=True):
        mask = s == group
        for start in range(0, samples, 512):
            size = min(512, samples - start)
            row[start : start + size] = _bootstrap(t[mask], e[mask], r[:, mask], size, rng)
    valid = np.isfinite(scores).all(axis=0)
    if not valid.any():
        raise ValueError("No comparable bootstrap samples")
    c1, c2 = scores[:, valid]
    return {
        key: np.percentile(values, [2.5, 97.5]).tolist()
        for key, values in {"c1": c1, "c2": c2, "score": (c1 + c2) / 2}.items()
    }


def single_interval(
    time: _Vector, event: _Vector, risk: _Vector, *, samples: int, seed: int
) -> tuple[float, float]:
    """Return a conditional 95% interval for one already scored study cohort."""
    scores = _bootstrap(time, event, risk[None, :], samples, np.random.default_rng(seed))
    valid = scores[np.isfinite(scores)]
    if not valid.size:
        raise ValueError("No comparable bootstrap samples")
    low, high = np.percentile(valid, [2.5, 97.5])
    return float(low), float(high)
