"""Synthetic regression checks for the label-permutation control."""

import json
from hashlib import sha256

import numpy as np
import pytest

from bcp.demo import demo_data
from bcp.sanity import _permutation, sanity


def test_control_preserves_groups() -> None:
    groups = np.repeat([1.0, 2.0], [11, 50])
    ix = _permutation(groups, np.random.default_rng(123))
    assert np.array_equal(groups[ix], groups)
    assert sorted(ix) == list(range(len(groups)))
    assert not np.array_equal(ix, np.arange(len(groups)))


def test_out_of_fold_ranking_drops_to_chance() -> None:
    data, _ = demo_data()
    result = sanity(data)
    assert result == sanity(data)
    assert result["observed"]["score"] > 0.7
    assert result["permutations"] == len(result["scores"]) == 10
    for key in ("score", "c1", "c2"):
        assert result[key] == pytest.approx(np.mean([r[key] for r in result["scores"]]))
        assert 0.47 <= result[key] <= 0.53
    assert result["input_sha256"] == sha256(data).hexdigest()
    assert result["warning"] is False
    assert b"TR00000001" not in json.dumps(result, allow_nan=False).encode()


def test_reproducible_review_flag_for_noisy_small_sample() -> None:
    sample = b"\n".join(demo_data()[0].splitlines()[:25])
    result = sanity(sample, permutations=1, seed=7)
    assert result["warning"] is True
    assert any(abs(result[key] - 0.5) > result["threshold"] for key in ("score", "c1", "c2"))
    assert result["scores"] != sanity(sample, permutations=1, seed=15)["scores"]


@pytest.mark.parametrize("count", [0, 101, True])
def test_invalid_count(count: int) -> None:
    with pytest.raises(ValueError, match="permutations"):
        sanity(demo_data()[0], permutations=count)
