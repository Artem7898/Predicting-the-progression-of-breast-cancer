"""Cross-validated comparison, fitted predictions and descriptive attribution."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from .metrics import stratified_score
from .models import Matrix, SurvivalModel, registry
from .time_metrics import calibration

HORIZON_DAYS = 365.0
MIN_BIN_SIZE = 5


class FeatureBuilder(Protocol):
    """Fit preprocessing on a training partition and apply to another."""

    def __call__(self, train: Matrix, test: Matrix) -> tuple[Matrix, Matrix]: ...


class Evaluator(Protocol):
    """Measure ranking performance within each study type."""

    def __call__(
        self, time: Matrix, event: Matrix, risk: Matrix, study: Matrix
    ) -> dict[str, float]: ...


class Explainer(Protocol):
    """Summarize feature importance on the training cohort."""

    def __call__(self, fitted: SurvivalModel, X: Matrix, names: list[str]) -> dict[str, float]: ...


def standardize(train: Matrix, test: Matrix) -> tuple[Matrix, Matrix]:
    """Fit medians and scaling on train alone. Ignore fold-constant columns."""
    usable = np.isfinite(train).any(axis=0)
    medians = np.zeros(train.shape[1])
    medians[usable] = np.nanmedian(train[:, usable], axis=0)
    filled = np.where(np.isnan(train), medians, train)
    center, scale = filled.mean(axis=0), filled.std(axis=0)
    valid = usable & (scale > 1e-12)
    divisor = np.where(valid, scale, 1)
    other = np.where(np.isnan(test), medians, test)
    return (
        np.where(valid, (filled - center) / divisor, 0.0),
        np.where(valid, (other - center) / divisor, 0.0),
    )


def importance(fitted: SurvivalModel, X: Matrix, names: list[str]) -> dict[str, float]:
    """Return normalized mean absolute log-risk contributions."""
    amounts = np.abs(fitted.effects(X)).mean(axis=0)
    total = float(amounts.sum()) or 1.0
    return dict(zip(names, (amounts / total).tolist(), strict=True))


def _folds(study: Matrix, event: Matrix) -> NDArray[np.int64]:
    # Spread observed events over folds first, even if one type has just one.
    rng = np.random.default_rng(99)
    fold = np.empty(len(event), dtype=np.int64)
    offset = 0
    for group in (1, 2):
        if np.count_nonzero(study == group) < 3:
            raise ValueError("Need three observations per study type")
        for status in (1, 0):
            rows = np.flatnonzero((study == group) & (event == status))
            rng.shuffle(rows)
            fold[rows] = (np.arange(len(rows)) + offset) % 3
            if status:
                offset += len(rows)
    return fold


def _predictions(
    fitted: SurvivalModel, X: Matrix, names: list[str], last_day: float, landmark: float
) -> list[dict[str, Any]]:
    prob = 1 - fitted.survival(X, np.full(len(X), HORIZON_DAYS - landmark))
    # Invert the fitted survival curve only over the observed follow-up.
    lo, hi = np.zeros(len(X)), np.full(len(X), last_day)
    reached = fitted.survival(X, hi) <= 0.5
    for _ in range(32):
        mid = lo + (hi - lo) / 2
        below = fitted.survival(X, mid) <= 0.5
        lo, hi = np.where(below, lo, mid), np.where(below, mid, hi)
    effects, risk = fitted.effects(X), fitted.predict_risk(X)
    if not all(np.isfinite(v).all() for v in (effects, risk, prob)):
        raise ValueError("Invalid predictions")
    return [
        {
            "risk": float(risk[i]),
            "day": round(float(hi[i]) + landmark, 3) if reached[i] else None,
            "prob": float(prob[i]),
            "effects": dict(zip(names, values, strict=True)),
        }
        for i, values in enumerate(effects.tolist())
    ]


@dataclass(frozen=True)
class Analysis:
    """One independent analysis with injectable model and evaluation choices."""

    factories: Mapping[str, Callable[[], SurvivalModel]]
    preprocess: FeatureBuilder
    evaluate: Evaluator
    explain: Explainer
    assign_folds: Callable[[Matrix, Matrix], NDArray[np.int64]] = _folds
    landmark: float = 0.0

    def run(
        self, train: pd.DataFrame, test: pd.DataFrame, features: list[str], model: str
    ) -> dict[str, Any]:
        """Compare pooled out-of-fold scores and refit the requested estimator."""
        if (
            not 0 <= self.landmark < HORIZON_DAYS
            or model not in self.factories
            or not features
            or len(features) != len(set(features))
            or {"USUBJID", "PROGRESS", "PROGRESSDAY", "STUDYTYPE"}.intersection(features)
            or test.empty
        ):
            raise ValueError("Invalid analysis settings")
        X, other = (frame[features].to_numpy(dtype=float) for frame in (train, test))
        time, event, study = (
            train[key].to_numpy(dtype=float) for key in ("PROGRESSDAY", "PROGRESS", "STUDYTYPE")
        )
        # Fit residual survival from the landmark. Displayed days stay baseline-relative.
        time = time - self.landmark
        horizon = HORIZON_DAYS - self.landmark
        if (
            not np.isin(study, (1, 2)).all()
            or not np.isin(event, (0, 1)).all()
            or not np.isfinite(time).all()
            or (time <= 0).any()
            or np.isinf(X).any()
            or np.isinf(other).any()
        ):
            raise ValueError("Invalid analysis data")
        folds = self.assign_folds(study, event)
        out = {name: np.empty(len(X)) for name in self.factories}
        # Retain only pooled, out-of-fold calibration groups. All training folds
        # must support the requested horizon, including the Cox baseline.
        held_prob = np.full(len(X), np.nan)
        for fold in np.unique(folds):
            held = folds == fold
            x_fit, x_hold = self.preprocess(X[~held], X[held])
            for name, factory in self.factories.items():
                estimator = factory()
                estimator.fit(x_fit, time[~held], event[~held])
                out[name][held] = estimator.predict_risk(x_hold)
                if name == model and time[~held].max() >= horizon:
                    held_prob[held] = 1 - estimator.survival(x_hold, np.full(len(x_hold), horizon))
        groups: dict[str, list[dict[str, float]]] = {"1": [], "2": []}
        if np.isfinite(held_prob).all():
            for stratum in (1, 2):
                mask = study == stratum
                if not mask.any():
                    continue
                points = calibration(time[mask], event[mask], held_prob[mask], horizon)
                groups[str(stratum)] = [p for p in points if p["n"] >= MIN_BIN_SIZE]
        scores = [
            {"model": name, **self.evaluate(time, event, risk, study)} for name, risk in out.items()
        ]
        train_X, test_X = self.preprocess(X, other)
        fitted = self.factories[model]()
        fitted.fit(train_X, time, event)
        return {
            "scores": scores,
            "calibration": groups,
            "model": model,
            "importance": self.explain(fitted, train_X, features),
            "patients": _predictions(fitted, test_X, features, float(time.max()), self.landmark),
        }


def analyze(
    train: pd.DataFrame, test: pd.DataFrame, features: list[str], model: str = "ensemble"
) -> dict[str, Any]:
    """Analyze validated frames without including identifiers in the results."""
    pipeline = Analysis(registry(), standardize, stratified_score, importance)
    try:
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            return pipeline.run(train, test, features, model)
    except (ArithmeticError, KeyError, TypeError, ValueError):
        raise ValueError("Analysis failed") from None
