"""Reference comparisons for study-stratified Harrell concordance."""

import numpy as np
import pytest
from lifelines.utils import concordance_index

from bcp.metrics import concordance, stratified_score


def test_reference() -> None:
    """Exercise repeated times, censoring and tied predictions."""
    rng = np.random.default_rng(4723)
    for n in (35, 59, 200, 1200):
        t, e, r = (rng.integers(upper, size=n) for upper in (10, 2, 5))
        assert concordance(t, e, r) == concordance_index(t, -r, e)


def test_ties() -> None:
    assert concordance([1, 1, 1], [1, 1, 0], [3, 2, 2]) == 0.75
    assert concordance([1, 2], [1, 1], [0, 1]) == 0
    assert concordance([1, 2], [1, 0], [1, 1]) == 0.5
    with pytest.raises(ValueError, match="comparable"):
        concordance([1, 1, 2], [0, 0, 1], [1, 1, 1])


def test_groups_have_equal_weight() -> None:
    result = stratified_score([1, 2, 1, 2, 3], [1] * 5, [4, 2, 21, 22, 23], [1, 1, 2, 2, 2])
    assert result == {"c1": 1.0, "c2": 0.0, "score": 0.5}


def test_invalid() -> None:
    with pytest.raises(ValueError):
        stratified_score([1, 2], [1, 0], [0, 1], [1, 3])
    with pytest.raises(ValueError):
        stratified_score([1, 2], [1, 0], [0, 1], [1, 1])
    with pytest.raises(ValueError):
        concordance([1, 2], [1, 0], [0, np.nan])
    with pytest.raises(ValueError):
        concordance([1, 2], [2, 0], [0, 1])
