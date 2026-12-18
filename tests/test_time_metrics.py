"""Independent reference comparisons for cross-validated survival diagnostics."""

import numpy as np
import pytest
from sksurv.metrics import (  # type: ignore[import-untyped]
    brier_score,
    concordance_index_ipcw,
    cumulative_dynamic_auc,
)
from sksurv.util import Surv  # type: ignore[import-untyped]

from bcp.time_metrics import calibration, evaluate_time


@pytest.mark.parametrize("horizon", [4.0, 6.0, 8.0])
@pytest.mark.parametrize("censored", [True, False])
def test_ipcw_against_sksurv(horizon: float, censored: bool) -> None:
    """Use tied event/censoring times, tied risks and varying IPCW across cases."""
    tt = np.array([1, 2, 3, 3, 4, 5, 6, 7, 7, 9, 11])
    te = np.array([1, 0, 1, 0, 1, 1, 0, 0, 1, 1, 0]) if censored else np.ones(len(tt))
    t = np.array([2, 3, 3, 3, 4, 5, 6, 7, 8, 10])
    e = np.array([1, 0, 1, 1, 1, 0, 0, 1, 1, 0])
    risk = np.array([0.3, 0.52, 0.7, 0.52, 0.52, 0.8, 0.1, 0.1, 0.2, 0.4])
    prob = np.linspace(0.15, 0.95, len(e))
    result = evaluate_time(tt, te, t, e, risk, prob, horizon)
    train, test = Surv.from_arrays(te == 1, tt), Surv.from_arrays(e == 1, t)
    _, brier = brier_score(train, test, 1 - prob, [horizon])
    auc, _ = cumulative_dynamic_auc(train, test, risk, [horizon])
    uno = concordance_index_ipcw(train, test, risk, tau=horizon)[0]
    assert result == pytest.approx({"brier": brier[0], "auc": auc[0], "uno": uno}, abs=1e-12)


def test_horizon_boundary_and_control_extrapolation() -> None:
    """An event at the horizon counts for AUC and Brier but not truncated Uno C."""
    result = evaluate_time([1, 5], [1, 1], [3, 9], [1, 1], [1, 1], [1, 0], 3)
    assert result == {"brier": 0, "auc": 0.5, "uno": None}
    result = evaluate_time([1, 5], [1, 1], [3, 9], [1, 1], [1, 1], [0, 1], 4)
    assert result == {"brier": 1, "auc": 0.5, "uno": 0.5}


def test_unsupported_fold() -> None:
    """Lack of support or comparison pairs must not create artificial zeros."""
    unavailable = {"brier": None, "auc": None, "uno": None}
    assert evaluate_time([], [], [], [], [], [], 2) == unavailable
    assert evaluate_time([1, 2], [1, 0], [1, 3], [1, 0], [2, 1], [1, 0], 2) == unavailable
    assert evaluate_time([1, 4], [1, 0], [1, 3], [1, 0], [2, 1], [1, 0], 3) == unavailable
    assert evaluate_time([1, 2], [0, 0], [1, 3], [1, 1], [2, 1], [1, 0], 1) == unavailable
    assert evaluate_time([1, 2], [1, 1], [1, 3], [0, 0], [2, 1], [1, 0], 1) == unavailable
    # At day 2 only the second subject is known to be event-free.
    result = evaluate_time([1, 4], [1, 1], [1, 3], [0, 1], [2, 1], [1, 0.5], 2)
    assert result == {"brier": 0.125, "auc": None, "uno": None}


def test_km_calibration() -> None:
    """Keep tied probabilities together and account for early censoring in KM."""
    t = [1, 2, 3, 4, 1, 2, 3, 4, 1, 2]
    e = [1, 0, 1, 1, 0, 0, 0, 1, 0, 0]
    prob = [0.2] * 4 + [0.7] * 4 + [0.9] * 2
    points = calibration(t, e, prob, 3)
    assert len(points) == 2
    assert points[0] == pytest.approx({"predicted": 0.2, "observed": 1 - 0.75 * 0.5, "n": 4})
    assert points[1] == pytest.approx({"predicted": 0.7, "observed": 0.0, "n": 4})
    assert calibration([1, 2], [1, 1], [0.6, 0.6], 4) == [
        {"predicted": 0.6, "observed": 1.0, "n": 2}
    ]
    assert calibration([], [], [], 3) == []


def test_invalid_inputs() -> None:
    """Reject misaligned inputs and invalid times, outcomes and probabilities."""
    with pytest.raises(ValueError):
        evaluate_time([1], [1], [1], [1], [], [0], 1)
    for bad in ([np.nan], [[1]], ["redacted"]):
        with pytest.raises(ValueError):
            calibration(bad, [1], [0], 1)
    with pytest.raises(ValueError):
        calibration([0], [2], [0], 1)
    with pytest.raises(ValueError):
        calibration([1], [1], [1.1], 1)
    with pytest.raises(ValueError):
        calibration([1], [1], [0], 0)
