"""Censoring-aware candidate models for offline, nested validation.

Every candidate consumes the same fold-standardized matrix. Scores increase
with risk, but their units differ and should not be averaged across models.
"""

from typing import Any, Protocol

import numpy as np
import xgboost as xgb
from sksurv.ensemble import GradientBoostingSurvivalAnalysis, RandomSurvivalForest  # type: ignore[import-untyped]
from sksurv.linear_model import CoxnetSurvivalAnalysis  # type: ignore[import-untyped]
from sksurv.util import Surv  # type: ignore[import-untyped]

from .models import CoxModel, Ensemble, Matrix, WeibullModel

Params = dict[str, float | int]


class Competitor(Protocol):
    """Minimum interface for a model in the survival benchmark."""

    def fit(self, X: Matrix, time: Matrix, event: Matrix) -> None:
        """Fit on positive observed durations and binary progression labels."""
        ...

    def predict_risk(self, X: Matrix) -> Matrix:
        """Rank subjects by increasing progression risk."""
        ...

    def survival(self, X: Matrix, days: Matrix) -> Matrix:
        """Return progression-free probabilities at one horizon per subject."""
        ...


def grids() -> dict[str, list[Params]]:
    """Return fresh, prespecified candidate settings for the inner folds."""
    return {
        **{name: [{"penalty": 0.05}, {"penalty": 0.2}] for name in ("cox", "aft", "ensemble")},
        "elastic": [
            {"alpha": 0.01, "l1_ratio": 0.2},
            {"alpha": 0.05, "l1_ratio": 0.7},
        ],
        "gbsa": [
            {"n_estimators": 40, "learning_rate": 0.08, "max_depth": 1},
            {"n_estimators": 40, "learning_rate": 0.08, "max_depth": 2},
        ],
        "rsf": [
            {"n_estimators": 40, "max_depth": 4, "min_samples_leaf": 10},
            {"n_estimators": 40, "max_depth": 6, "min_samples_leaf": 5},
        ],
        "xgb": [
            {"n_estimators": 48, "learning_rate": 0.06, "max_depth": 2},
            {"n_estimators": 48, "learning_rate": 0.06, "max_depth": 3},
        ],
    }


def _check_targets(time: Matrix, event: Matrix) -> None:
    if (
        time.ndim != 1
        or event.shape != time.shape
        or not np.isfinite(time).all()
        or (time <= 0).any()
        or not np.isin(event, [0, 1]).all()
        or not event.any()
    ):
        raise ValueError("Invalid survival outcomes")


class _ScikitSurvival:
    """Use native Cox, boosting and forest survival estimates."""

    def __init__(self, estimator: Any) -> None:
        self._model = estimator

    def fit(self, X: Matrix, time: Matrix, event: Matrix) -> None:
        """Preserve the observed/censored indicator in a structured target."""
        _check_targets(time, event)
        # Numeric Surv inputs require both classes, bool also permits all observed.
        self._model.fit(X, Surv.from_arrays(event.astype(bool), time))

    def predict_risk(self, X: Matrix) -> Matrix:
        """Predict log hazard ratios or the forest mortality score."""
        return np.asarray(self._model.predict(X), dtype=np.float64)

    def survival(self, X: Matrix, days: Matrix) -> Matrix:
        """Index native step curves, including days before the first event."""
        t = self._model.unique_times_
        result = np.ones(len(X))
        # Bound temporary memory when prediction and training cohorts are large.
        for start in range(0, len(X), 256):
            part = slice(start, start + 256)
            curves = self._model.predict_survival_function(X[part], return_array=True)
            idx = np.searchsorted(t, days[part], side="right") - 1
            result[part] = np.where(idx < 0, 1, curves[np.arange(len(idx)), idx])
        return result


class _BoostedCox:
    """XGBoost with right-censored Cox loss and train-only Breslow baseline."""

    def __init__(self, params: Params, seed: int) -> None:
        self._model = xgb.XGBRegressor(
            objective="survival:cox",
            tree_method="hist",
            n_jobs=1,
            random_state=seed,
            min_child_weight=5,
            n_estimators=int(params["n_estimators"]),
            learning_rate=params["learning_rate"],
            max_depth=int(params["max_depth"]),
        )

    def fit(self, X: Matrix, time: Matrix, event: Matrix) -> None:
        """Use the signed duration encoding required by survival:cox."""
        _check_targets(time, event)
        self._model.fit(X, np.where(event, time, -time))
        order = np.argsort(time, kind="stable")
        self._days, start = np.unique(time[order], return_index=True)
        counts = np.add.reduceat(event[order], start)
        eta = self.predict_risk(X)[order]
        log_denominator = np.logaddexp.accumulate(eta[::-1])[::-1][start]
        increments = counts * np.exp(-log_denominator)
        self._cumulative = np.concatenate(([0.0], np.cumsum(increments)))

    def predict_risk(self, X: Matrix) -> Matrix:
        """Return raw margins on the log-hazard scale."""
        return np.asarray(self._model.predict(X, output_margin=True), dtype=np.float64)

    def survival(self, X: Matrix, days: Matrix) -> Matrix:
        """Combine baseline cumulative hazards with predicted hazard ratios."""
        index = np.searchsorted(self._days, days, side="right")
        return np.exp(-self._cumulative[index] * np.exp(self.predict_risk(X)))


def make_model(name: str, params: Params, seed: int) -> Competitor:
    """Create a fresh estimator for one validation split, without shared state."""
    if name == "cox":
        return CoxModel(params["penalty"])
    if name == "aft":
        return WeibullModel(params["penalty"])
    if name == "ensemble":
        return Ensemble((CoxModel(params["penalty"]), WeibullModel(params["penalty"])))
    if name == "elastic":
        return _ScikitSurvival(
            CoxnetSurvivalAnalysis(
                alphas=[params["alpha"]], l1_ratio=params["l1_ratio"], fit_baseline_model=True
            )
        )
    if name == "gbsa":
        return _ScikitSurvival(
            GradientBoostingSurvivalAnalysis(
                loss="coxph", min_samples_leaf=5, random_state=seed, **params
            )
        )
    if name == "rsf":
        return _ScikitSurvival(RandomSurvivalForest(n_jobs=1, random_state=seed, **params))
    if name == "xgb":
        return _BoostedCox(params, seed)
    raise ValueError("Unknown competitor")
