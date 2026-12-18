"""Protect longitudinal windows, fold separation and model input invariants."""

import numpy as np
import pandas as pd
import pytest
from numpy.typing import NDArray

from bcp.features import prepare


def _z(values: list[float]) -> NDArray[np.float64]:
    x = np.asarray(values, dtype=np.float64)
    return (x - x.mean()) / x.std()


def test_temporal_changes_and_missing_visits() -> None:
    """Check changes against the first and previous windows in chronological order."""
    frame = pd.DataFrame(
        {
            "TUMOR_SIZE_D90": [20, 10, 3, 10],
            "TUMOR_SIZE_D30": [10, 40, 0, 20],
            "TUMOR_SIZE_D60": [12, 30, 4, np.nan],
        }
    )
    x, _, names = prepare(frame, frame, frame.columns.tolist())
    columns = dict(zip(names, x.T, strict=True))
    np.testing.assert_allclose(columns["TUMOR_SIZE_DELTA_D30_D90"], _z([10, -30, 3, -10]))
    np.testing.assert_allclose(
        columns["TUMOR_SIZE_REL_D30_D60"], _z([0.2, -0.25, -0.025, -0.025]), atol=1e-14
    )
    np.testing.assert_allclose(columns["TUMOR_SIZE_REL_D30_D60_MISSING"], _z([0, 0, 1, 1]))
    np.testing.assert_allclose(columns["TUMOR_SIZE_DELTA_D60_D90"], _z([8, -20, -1, -1]))
    np.testing.assert_allclose(columns["TUMOR_SIZE_SLOPE"], _z([10, -30, 3, -10]))
    assert len(set(names)) == len(names) == x.shape[1]


def test_irregular_schedule_uses_all_observed_visits_for_ols() -> None:
    frame = pd.DataFrame(
        {"LDH": [10, 2, 0, 1], "LDH_D19": [9, 4, 0, np.nan], "LDH_D99": [3, 3, 1, np.nan]}
    )
    x, _, names = prepare(frame, frame, frame.columns.tolist())
    slopes = [np.polyfit([0, 19, 99], row, 1)[0] for row in frame.to_numpy()[:3]]
    np.testing.assert_allclose(x[:, names.index("LDH_SLOPE")], _z([*slopes, np.median(slopes)]))
    np.testing.assert_allclose(x[:, names.index("LDH_SLOPE_MISSING")], _z([0, 0, 0, 1]))


@pytest.mark.parametrize("method", ["median", "knn"])
def test_independent_of_holdout_and_late_data(method: str) -> None:
    """Changing held-out values must not alter fitted matrices or other predictions."""
    train = pd.DataFrame(
        {
            "AGE": [45, 30, np.nan, 70, 55, 40, 80],
            "MARKER_D0": [0, 1, 2, 3, 4, 5, 6],
            "MARKER_D99": [1, 3, 7, np.nan, 10, 0, 4],
            "MARKER_D100": np.arange(7),
            "PROGRESSDAY": 120,
            "PROGRESS": 0,
            "STUDYTYPE": 1,
            "USUBJID": "masked",
        }
    )
    prior = train.copy(deep=True)
    test = pd.DataFrame({"AGE": [np.nan], "MARKER_D0": [2], "MARKER_D99": [np.nan]})
    names = ["MARKER_D0", "MARKER_D99", "AGE"]
    x, y, base = prepare(train, test, names, method)
    extra = pd.concat([test, test.fillna(-1000)], ignore_index=True)
    modified = train.assign(PROGRESS=1, PROGRESSDAY=2, STUDYTYPE=2, MARKER_D100=999)
    x2, y2, after = prepare(modified, extra, [*names, "MARKER_D100"], method)
    assert base == after and all("D100" not in name for name in after)
    assert x.shape == (len(train), len(base)) and y.shape == (len(test), len(base))
    np.testing.assert_array_equal(x, x2)
    np.testing.assert_allclose(y, y2[:1])
    np.testing.assert_allclose(x.mean(axis=0), 0, atol=1e-12)
    assert np.isfinite(x).all() and np.isfinite(y).all()
    pd.testing.assert_frame_equal(train, prior)


def test_knn_uses_only_nearest_training_patients() -> None:
    train = pd.DataFrame({"AGE": [20, 24, 27, 31, 33, 70], "LDH": [1, 3, 4, 5, 6, 90]})
    test = pd.DataFrame({"AGE": [22, 22], "LDH": [np.nan, 900]})
    scores = []
    for method in ("median", "knn"):
        _, y, columns = prepare(train, test, ["AGE", "LDH"], method)
        scores.append(y[0, columns.index("LDH")] * train.LDH.std(ddof=0) + train.LDH.mean())
        assert "LDH_MISSING" not in columns
    assert scores == pytest.approx([4.5, 3.8])


@pytest.mark.parametrize("method", ["median", "knn"])
def test_constant_columns_kept_without_unseen_signals(method: str) -> None:
    train = pd.DataFrame({"AGE": [50, 50], "LDH": [np.nan, np.nan]})
    test = pd.DataFrame({"AGE": [75], "LDH": [900]})
    x, y, names = prepare(train, test, ["AGE", "LDH"], method)
    assert names == ["AGE", "LDH"]
    assert not x.any() and not y.any()


@pytest.mark.parametrize(
    "name", ["PROGRESSDAY", "PROGRESS", "STUDYTYPE", "USUBJID", "PROGRESS_D0", "X_D101_D1"]
)
def test_do_not_accept_metadata_as_predictors(name: str) -> None:
    frame = pd.DataFrame({"AGE": [55], name: [1]})
    with pytest.raises(ValueError):
        prepare(frame, frame, ["AGE", name])


def test_reject_invalid_data_without_exposing_values() -> None:
    frame = pd.DataFrame({"AGE": [50], "AGE_D0": [55], "ALT_D0": [np.inf]})
    for names in ([], ["BMI"], ["AGE", "AGE"], ["AGE", "AGE_D0"], ["ALT_D0"]):
        with pytest.raises(ValueError):
            prepare(frame, frame, names)
    with pytest.raises(ValueError, match="^Invalid measurement data$"):
        prepare(frame.assign(AGE="hidden"), frame, ["AGE"])
    with pytest.raises(ValueError, match="^Invalid preprocessing inputs$"):
        prepare(frame, frame, ["AGE"], "unknown")
