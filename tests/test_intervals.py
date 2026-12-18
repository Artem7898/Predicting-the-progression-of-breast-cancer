"""Compare the weighted bootstrap against direct patient resampling."""

import numpy as np
import pytest
from numpy.testing import assert_allclose

from bcp.intervals import intervals
from bcp.metrics import concordance


def test_matches_direct_resampling() -> None:
    """Match ties, right censoring, repeated rankings and paired study draws."""
    t = np.array([1, 1, 2, 3, 4, 2, 3, 3, 4, 5, 6, 7])
    e = np.array([1, 0, 0, 1, 1, 1, 1, 0, 0, 1, 1, 0])
    s = np.repeat([1, 2], [5, 7])
    r = np.random.default_rng(100).integers(-2, 5, size=(3, len(t)))
    result = intervals(t, e, s, r, samples=513, seed=7)
    rng = np.random.default_rng(7)
    scores = np.full((2, 513), np.nan)
    for group in (1, 2):
        subjects = np.flatnonzero(s == group)
        for b in range(513):
            ix = rng.choice(subjects, size=len(subjects), replace=True)
            try:
                scores[group - 1, b] = np.mean([concordance(t[ix], e[ix], v[ix]) for v in r])
            except ValueError:
                # A sample with no comparable pair must be excluded.
                continue
    valid = np.isfinite(scores).all(axis=0)
    assert 0 < valid.sum() < 513
    a, b_values = scores[:, valid]
    for key, values in [("c1", a), ("c2", b_values), ("score", (a + b_values) / 2)]:
        assert_allclose(result[key], np.percentile(values, [2.5, 97.5]))


def test_chunks_and_paired_predictions() -> None:
    # Opposite rankings within each paired sample have mean C exactly 0.5.
    time = np.arange(1, 1101)
    study = np.repeat([1, 2], 550)
    result = intervals(time, np.ones(1100), study, [time, -time], 25, 39)
    assert result == {"c1": [0.5, 0.5], "c2": [0.5, 0.5], "score": [0.5, 0.5]}


def test_rejects_undefined_intervals() -> None:
    with pytest.raises(ValueError, match="No comparable"):
        intervals([1, 2, 1, 2], [0, 0, 1, 1], [1, 1, 2, 2], [[1, 2, 3, 4]], 64, 98)
    with pytest.raises(ValueError, match="Invalid bootstrap"):
        intervals([1, 2], [1, 1], [1, 2], [[np.nan, 1]], 3, 98)
    with pytest.raises(ValueError, match="Invalid bootstrap"):
        intervals([1, 2], [1, 1], [1, 2], [1, 2], 3, 98)
