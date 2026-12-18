"""Contract and censoring checks for all benchmark candidates."""

import numpy as np
import pytest
from numpy.testing import assert_allclose

from bcp.competitors import Params, grids, make_model
from bcp.metrics import concordance
from bcp.models import Matrix


def _sample() -> tuple[Matrix, Matrix, Matrix]:
    rng = np.random.default_rng(314)
    X = rng.normal(size=(255, 4))
    progression = 300 * np.exp(-X[:, 0] + rng.normal(0, 0.4, len(X)))
    censor = rng.uniform(175, 850, len(X))
    return X, np.ceil(np.minimum(progression, censor)), (progression <= censor).astype(float)


@pytest.mark.parametrize(
    "name,params", [(name, params) for name, choices in grids().items() for params in choices]
)
def test_validation_api(name: str, params: Params) -> None:
    """Fit on mixed censoring and check ranking and survival on held-out rows."""
    X, time, event = _sample()
    model = make_model(name, params, seed=102)
    model.fit(X[:180], time[:180], event[:180])
    test = X[180:]
    risk = model.predict_risk(test)
    assert risk.shape == (75,)
    assert np.isfinite(risk).all() and np.ptp(risk) > 0
    assert concordance(time[180:], event[180:], risk) > 0.7
    early = model.survival(test, np.full(len(test), 150.0))
    late = model.survival(test, np.full(len(test), 350.0))
    assert early.shape == late.shape == risk.shape
    assert np.all((late >= 0) & (late <= early) & (early <= 1))
    assert np.ptp(early) > 0 and np.any(late < early)
    assert_allclose(model.survival(test, np.zeros(len(test))), 1.0)
    # One subject-specific time per row, in arbitrary order.
    day = np.where(np.arange(len(test)) % 2, 150.0, 350.0)
    assert_allclose(model.survival(test, day), np.where(day == 150, early, late))


@pytest.mark.parametrize("name", ["elastic", "gbsa", "rsf", "xgb"])
def test_censoring_and_reproducibility(name: str) -> None:
    X, time, event = _sample()
    model = make_model(name, grids()[name][0], 19)
    model.fit(X, time, event)
    risk = model.predict_risk(X)
    days = np.full(len(X), 600.0)
    mixed = model.survival(X, days)
    model.fit(X, time, event)
    assert_allclose(risk, model.predict_risk(X))
    model.fit(X, time, np.ones_like(event))
    # Ignoring censoring would give exactly the same predictions in both fits.
    assert not np.allclose(risk, model.predict_risk(X))
    assert model.survival(X, days).mean() < mixed.mean()
    with pytest.raises(ValueError):
        model.fit(X, time, np.zeros_like(event))


def test_xgb_breslow_baseline_with_ties() -> None:
    model = make_model("xgb", grids()["xgb"][1], 7)
    X = np.ones((6, 1))
    model.fit(X, np.array([2, 2, 1, 1, 1, 3]), np.array([1, 0, 1, 1, 0, 0]))
    days = np.array([0, 1, 2, 3, 4, 5])
    expected = np.exp(-np.array([0, 2 / 6, 2 / 6 + 1 / 3, 2 / 3, 2 / 3, 2 / 3]))
    assert_allclose(model.survival(X, days), expected)


def test_registry() -> None:
    assert set(grids()) == {"cox", "aft", "ensemble", "elastic", "gbsa", "rsf", "xgb"}
    assert all(len(choices) == 2 and choices[0] != choices[1] for choices in grids().values())
    with pytest.raises(ValueError):
        make_model("unknown", {}, 19)
