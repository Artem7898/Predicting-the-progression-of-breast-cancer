"""Out-of-fold survival diagnostics at a fixed follow-up horizon."""

import numpy as np
from numpy.typing import ArrayLike, NDArray

_Vector = NDArray[np.float64]
_TOL = 1e-8


def _vector(data: ArrayLike) -> _Vector:
    try:
        values = np.asarray(data, dtype=np.float64)
    except (ValueError, TypeError, OverflowError):
        raise ValueError("Invalid vector") from None
    if values.ndim != 1 or not np.isfinite(values).all():
        raise ValueError("Expected a finite vector")
    return values


def _outcomes(time: ArrayLike, event: ArrayLike) -> tuple[_Vector, _Vector]:
    t, e = _vector(time), _vector(event)
    if t.shape != e.shape or (t <= 0).any() or not np.isin(e, (0, 1)).all():
        raise ValueError("Invalid follow-up")
    return t, e


def _probabilities(prob: ArrayLike, horizon: float, n: int) -> _Vector:
    p = _vector(prob)
    if not np.isfinite(horizon) or horizon <= 0 or len(p) != n or ((p < 0) | (p > 1)).any():
        raise ValueError("Invalid horizon or probabilities")
    return p


def _km(time: _Vector, event: _Vector, *, reverse: bool = False) -> tuple[_Vector, _Vector]:
    """Right-continuous KM with an initial 1 before the first observation."""
    days, groups, counts = np.unique(time, return_inverse=True, return_counts=True)
    events = np.bincount(groups, weights=event)
    at_risk = len(time) - counts.cumsum() + counts
    if reverse:
        # When an event and censoring coincide, remove events first.
        at_risk, events = at_risk - events, counts - events
    hazard = np.divide(events, at_risk, out=np.zeros_like(events), where=at_risk > 0)
    return days, np.r_[1.0, np.cumprod(1.0 - hazard)]


def _uno(
    time: _Vector, event: _Vector, risk: _Vector, weight: _Vector, horizon: float
) -> float | None:
    """Weight comparable pairs by G(T_case)^-2, retaining later controls."""
    numerator = denominator = 0.0
    for i in np.flatnonzero((time < horizon) & (event == 1)):
        peers = risk[(time > time[i]) | ((time == time[i]) & (event == 0))]
        tied = np.abs(peers - risk[i]) <= _TOL
        credit = np.count_nonzero((peers < risk[i]) & ~tied) + 0.5 * np.count_nonzero(tied)
        numerator += weight[i] ** 2 * credit
        denominator += weight[i] ** 2 * len(peers)
    return float(numerator / denominator) if denominator else None


def evaluate_time(
    train_time: ArrayLike,
    train_event: ArrayLike,
    time: ArrayLike,
    event: ArrayLike,
    risk: ArrayLike,
    prob: ArrayLike,
    horizon: float,
) -> dict[str, float | None]:
    """Score held-out predictions using only the training censoring distribution.

    Higher risk predicts earlier progression. Probabilities denote progression
    by the horizon. Undefined or unsupported metrics are returned as None.
    """
    tt, te = _outcomes(train_time, train_event)
    t, e = _outcomes(time, event)
    p, r = _probabilities(prob, horizon, len(t)), _vector(risk)
    if len(r) != len(t):
        raise ValueError("Mismatched risk vector")
    result: dict[str, float | None] = {"brier": None, "auc": None, "uno": None}
    if not te.any() or not e.any() or horizon > tt.max() or horizon >= t.max():
        return result

    days, g = _km(tt, te, reverse=True)
    g_horizon = g[np.searchsorted(days, horizon, side="right")]
    if g_horizon <= 0:
        return result
    cases = (t <= horizon) & (e == 1)
    controls = t > horizon
    # Only cases need G(T). Later outcomes can exceed the training follow-up.
    weight = np.zeros_like(t)
    weight[cases] = 1.0 / g[np.searchsorted(days, t[cases], side="right")]
    result["brier"] = float(
        (weight @ ((1 - p) ** 2) + np.sum(p[controls] ** 2) / g_horizon) / len(t)
    )
    if cases.any():
        # Cumulative/dynamic ROC. Count a tied block as one threshold.
        order = np.argsort(-r)
        ends = np.r_[np.abs(np.diff(r[order])) > _TOL, True]
        tpr = np.r_[0.0, weight[order].cumsum()[ends]]
        fpr = np.r_[0.0, controls[order].cumsum()[ends]]
        result["auc"] = float(np.trapezoid(tpr / tpr[-1], fpr / fpr[-1]))
        result["uno"] = _uno(t, e, r, weight, horizon)
    return result


def calibration(
    time: ArrayLike, event: ArrayLike, prob: ArrayLike, horizon: float
) -> list[dict[str, float]]:
    """Compare pooled predictions with 1 − KM in up to five risk quantiles.

    Keep ties together. A bin ending before the horizon with nonzero residual
    survival has no support for an estimate and is omitted.
    """
    t, e = _outcomes(time, event)
    p = _probabilities(prob, horizon, len(t))
    if not len(t):
        return []
    cuts = np.quantile(p, [0.2, 0.4, 0.6, 0.8], method="inverted_cdf")
    labels = np.searchsorted(cuts, p)
    points = []
    for label in np.unique(labels):
        selected = labels == label
        days, km = _km(t[selected], e[selected])
        survival = km[np.searchsorted(days, horizon, side="right")]
        if days[-1] < horizon and survival > 0:
            continue
        points.append(
            {
                "predicted": float(p[selected].mean()),
                "observed": float(1 - survival),
                "n": int(selected.sum()),
            }
        )
    return points
