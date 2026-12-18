"""Regularized survival estimators for preprocessed numeric features."""

from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from typing import Protocol

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import minimize  # type: ignore[import-untyped]

Matrix = NDArray[np.float64]


class SurvivalModel(Protocol):
    """The common API accepts standardized rows and right-censored targets."""

    def fit(self, X: Matrix, time: Matrix, event: Matrix) -> None:
        """Learn from positive times and event indicators."""
        ...

    def predict_risk(self, X: Matrix) -> Matrix:
        """Return scores in increasing order of progression risk."""
        ...

    def survival(self, X: Matrix, days: Matrix) -> Matrix:
        """Estimate survival at one time per input row."""
        ...

    def effects(self, X: Matrix) -> Matrix:
        """Return signed feature contributions that sum to the score."""
        ...


class LinearRisk(ABC):
    """Shared additive predictor for log relative hazard."""

    def __init__(self, penalty: float = 0.05) -> None:
        self.penalty = penalty
        self._coef: Matrix | None = None

    @abstractmethod
    def fit(self, X: Matrix, time: Matrix, event: Matrix) -> None:
        """Fit coefficients and baseline hazard."""

    def effects(self, X: Matrix) -> Matrix:
        """Decompose the linear predictor around the training mean."""
        if self._coef is None:
            raise ValueError("Model has not been fitted")
        return X * self._coef

    def predict_risk(self, X: Matrix) -> Matrix:
        """Compute the log relative hazard."""
        return np.sum(self.effects(X), axis=1, dtype=np.float64)

    @abstractmethod
    def _hazard(self, days: Matrix) -> Matrix:
        """Compute the cumulative baseline hazard."""

    def survival(self, X: Matrix, days: Matrix) -> Matrix:
        """Estimate probability of no progression through each given day."""
        risk = self.predict_risk(X)
        return np.exp(-self._hazard(days) * np.exp(np.clip(risk, -80, 80)))


def _optimize(
    loss: Callable[[Matrix], tuple[float, Matrix]],
    initial: Matrix,
    bounds: list[tuple[float, float]] | None = None,
) -> Matrix:
    result = minimize(loss, initial, method="L-BFGS-B", jac=True, bounds=bounds)
    if not result.success or not np.isfinite(result.x).all():
        raise ValueError("Model did not converge")
    return np.asarray(result.x, dtype=np.float64)


class CoxModel(LinearRisk):
    """Cox proportional hazards with ridge penalty and Breslow ties."""

    def fit(self, X: Matrix, time: Matrix, event: Matrix) -> None:
        """Optimize the partial likelihood and learn a step baseline."""
        order = time.argsort(kind="stable")
        x, e = X[order], event[order]
        days, start, groups = np.unique(time[order], return_index=True, return_inverse=True)
        counts = np.add.reduceat(e, start)
        n_events = float(e.sum())
        if not n_events:
            raise ValueError("No observed events")

        def baseline(eta: Matrix) -> tuple[Matrix, Matrix]:
            # Log-sum-exp avoids overflow in each time-specific risk set.
            denom = np.logaddexp.accumulate(eta[::-1])[::-1][start]
            increments = np.full_like(counts, -np.inf, dtype=np.float64)
            np.log(counts, where=counts > 0, out=increments)
            return denom, np.logaddexp.accumulate(increments - denom)

        def loss(coef: Matrix) -> tuple[float, Matrix]:
            eta = x @ coef
            denom, log_h = baseline(eta)
            nll = (counts @ denom - e @ eta) / n_events
            grad = x.T @ (np.exp(eta + log_h[groups]) - e) / n_events
            return (
                float(nll + 0.5 * self.penalty * (coef @ coef)),
                grad + self.penalty * coef,
            )

        self._coef = _optimize(loss, np.zeros(x.shape[1]))
        _, log_h = baseline(x @ self._coef)
        self._days = days
        self._cum = np.concatenate(([0.0], np.exp(log_h)))

    def _hazard(self, days: Matrix) -> Matrix:
        return self._cum[np.searchsorted(self._days, days, side="right")]


class WeibullModel(LinearRisk):
    """Weibull AFT in the equivalent proportional hazards parameterization."""

    def fit(self, X: Matrix, time: Matrix, event: Matrix) -> None:
        """Fit a penalized censored likelihood, including the shape."""
        n_events = float(event.sum())
        if not n_events or (time <= 0).any():
            raise ValueError("Invalid survival outcomes")
        self._center = float(np.mean(np.log(time)))
        log_time = np.log(time) - self._center

        def loss(params: Matrix) -> tuple[float, Matrix]:
            coef, intercept, shape = params[:-2], params[-2], params[-1]
            log_h = X @ coef + intercept + shape * log_time
            # Linear continuation at extreme trial steps keeps gradients finite.
            hazard = np.exp(np.minimum(log_h, 40))
            nll = (
                hazard @ (1 + np.maximum(log_h - 40, 0)) - event @ (log_h + np.log(shape))
            ) / n_events
            delta = (hazard - event) / n_events
            grad = np.append(
                X.T @ delta + self.penalty * coef,
                [delta.sum(), delta @ log_time - 1 / shape],
            )
            return float(nll + 0.5 * self.penalty * (coef @ coef)), grad

        initial = np.append(np.zeros(X.shape[1] + 1), 1.0)
        params = _optimize(loss, initial, [(-np.inf, np.inf)] * (len(initial) - 1) + [(0.1, 10.0)])
        self._coef, self._intercept, self._shape = params[:-2], params[-2], params[-1]

    def _hazard(self, days: Matrix) -> Matrix:
        log_time = np.log(np.maximum(days, 1e-100)) - self._center
        return np.where(
            days > 0, np.exp(np.clip(self._intercept + self._shape * log_time, -80, 80)), 0.0
        )


class Ensemble:
    """Average individual models' log risks and progression-free curves."""

    def __init__(self, members: Sequence[SurvivalModel]) -> None:
        if not members:
            raise ValueError("No models")
        self.members = members

    def fit(self, X: Matrix, time: Matrix, event: Matrix) -> None:
        """Fit each member on the same training fold."""
        for member in self.members:
            member.fit(X, time, event)

    def effects(self, X: Matrix) -> Matrix:
        """Average the additive risk contributions across models."""
        return np.mean([member.effects(X) for member in self.members], axis=0)

    def predict_risk(self, X: Matrix) -> Matrix:
        """Return the mean log-risk score."""
        return np.mean([member.predict_risk(X) for member in self.members], axis=0)

    def survival(self, X: Matrix, days: Matrix) -> Matrix:
        """Return a mixture of progression-free survival curves."""
        return np.mean([member.survival(X, days) for member in self.members], axis=0)


def registry() -> dict[str, Callable[[], SurvivalModel]]:
    """Create independent factories for the standard comparison."""
    return {
        "cox": CoxModel,
        "aft": WeibullModel,
        "ensemble": lambda: Ensemble((CoxModel(), WeibullModel())),
    }
