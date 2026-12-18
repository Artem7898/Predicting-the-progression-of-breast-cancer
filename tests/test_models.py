"""Numerical behavior and interchangeability of survival estimators."""

import json

import numpy as np
import pandas as pd
import pytest
from lifelines import CoxPHFitter, WeibullAFTFitter
from numpy.testing import assert_allclose

from bcp.analysis import analyze, standardize
from bcp.models import CoxModel, Ensemble, WeibullModel, registry


def cohort() -> pd.DataFrame:
    """Generate unequal risks and independent administrative censoring."""
    rng = np.random.default_rng(5318)
    n = 160
    x = rng.normal(size=n)
    t = 300 * np.exp(-0.5 * x) * rng.weibull(1.5, size=n)
    observed = rng.uniform(180, 600, size=n)
    return pd.DataFrame(
        {
            "AGE": x,
            "PROGRESSDAY": np.minimum(t, observed),
            "PROGRESS": (t <= observed).astype(int),
            "STUDYTYPE": np.arange(n) % 2 + 1,
        }
    )


@pytest.mark.parametrize("name", list(registry()))
def test_contract(name: str) -> None:
    df = cohort()
    x = df[["AGE"]].to_numpy()
    model = registry()[name]()
    with pytest.raises(ValueError):
        model.predict_risk(x)
    model.fit(x, df.PROGRESSDAY.to_numpy(), df.PROGRESS.to_numpy())
    patient = np.array([[-1.0], [0.0], [1.0]])
    risk = model.predict_risk(patient)
    assert np.isfinite(risk).all()
    assert risk[0] < risk[1] < risk[2]
    assert_allclose(risk, model.effects(patient).sum(axis=1))
    early = model.survival(patient, np.full(3, 150.0))
    late = model.survival(patient, np.full(3, 450.0))
    assert np.all((0 <= late) & (late <= early) & (early <= 1))
    assert early[0] > early[1] > early[2]


@pytest.mark.parametrize("model", [CoxModel(0), WeibullModel(0)])
def test_unpenalized_survival_matches_reference(model: CoxModel | WeibullModel) -> None:
    # No ties here, since lifelines fits Cox coefficients with Efron's correction.
    frame = cohort().drop(columns="STUDYTYPE")
    x = frame[["AGE"]].to_numpy()
    model.fit(x, frame.PROGRESSDAY.to_numpy(), frame.PROGRESS.to_numpy())
    ref = CoxPHFitter() if isinstance(model, CoxModel) else WeibullAFTFitter()
    ref.fit(frame, duration_col="PROGRESSDAY", event_col="PROGRESS")
    day = frame.PROGRESSDAY.iloc[7]
    expected = ref.predict_survival_function(frame, times=[day]).iloc[0]
    assert_allclose(model.survival(x, np.full(len(x), day)), expected, atol=1e-4)


def test_cox_breslow_tied_events() -> None:
    model = CoxModel()
    x = np.zeros((5, 1))
    model.fit(x, np.array([1, 1, 1, 2, 3]), np.array([1, 0, 1, 1, 0]))
    expected = np.exp(-np.array([0, 2 / 5, 2 / 5 + 1 / 2, 0.9, 0.9]))
    assert_allclose(model.survival(x, np.arange(5)), expected)


def test_held_out_values_do_not_affect_imputation() -> None:
    train = np.array([[0, 1, np.nan], [np.nan, 1, np.nan], [2, 1, np.nan]])
    held = np.array([[np.nan, 8, 2], [3, 1, 0]])
    x, y = standardize(train, held)
    assert_allclose(x[:, 0], np.array([-1, 0, 1]) / np.sqrt(2 / 3))
    assert_allclose(y[:, 0], np.array([0, 2]) / np.sqrt(2 / 3))
    assert_allclose(y[:, 1:], 0)


def test_analysis_with_missing_values() -> None:
    train = cohort()
    train.loc[:50, "AGE"] = np.nan
    train["ECOG"] = 2.0
    test = pd.DataFrame({"AGE": [-1.0, np.nan, 2.0], "ECOG": 2.0})
    result = analyze(train, test, ["AGE", "ECOG"])
    assert result == analyze(train, test, ["AGE", "ECOG"])
    assert result["importance"] == {"AGE": 1.0, "ECOG": 0.0}
    assert [v["model"] for v in result["scores"]] == list(registry())
    assert all(0.5 < v["score"] <= 1 for v in result["scores"])
    assert "USUBJID" not in json.dumps(result, allow_nan=False)
    low, _, high = result["patients"]
    assert 0 <= low["prob"] < high["prob"] <= 1
    assert high["day"] < 365
    assert high["risk"] == pytest.approx(sum(high["effects"].values()))


def test_insufficient_followup() -> None:
    train = pd.DataFrame(
        {
            "STUDYTYPE": [1, 1, 1, 2, 2, 2],
            "AGE": 0,
            "PROGRESSDAY": [1, 2, 3, 1, 2, 3],
            "PROGRESS": [1, 0, 0, 1, 0, 0],
        }
    )
    results = analyze(train, train[["AGE"]].iloc[:1], ["AGE"], "cox")
    assert results["patients"][0]["day"] is None
    assert results["scores"][0]["score"] == 0.5


def test_rejections() -> None:
    train = cohort()
    with pytest.raises(ValueError, match="Analysis failed"):
        analyze(train, train, ["PROGRESSDAY"])
    with pytest.raises(ValueError):
        analyze(train.iloc[:5], train, ["AGE"])
    with pytest.raises(ValueError):
        analyze(train.assign(PROGRESSDAY=-1), train, ["AGE"])
    with pytest.raises(ValueError):
        analyze(train.assign(PROGRESS=0), train, ["AGE"])
    with pytest.raises(ValueError):
        WeibullModel().fit(np.zeros((3, 1)), np.ones(3), np.zeros(3))
    with pytest.raises(ValueError):
        Ensemble([])
