"""Repeated nested survival validation. Every transformation is fitted inside its split."""

from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from numpy.typing import NDArray
from sklearn.model_selection import StratifiedKFold  # type: ignore[import-untyped]
from threadpoolctl import threadpool_limits  # type: ignore[import-untyped]

from .cohorts import Cohort
from .competitors import Params, grids, make_model
from .features import prepare
from .metrics import stratified_score
from .models import Matrix
from .time_metrics import evaluate_time

ALTERNATIVES = ("cox_adjusted", "cox_separate", "cox_ranked")
Index = NDArray[np.int64]


@dataclass(frozen=True)
class Design:
    """Prespecify the grid and outer, inner and bootstrap sample sizes."""

    folds: int = 5
    repeats: int = 5
    inner: int = 2
    horizon: float = 365
    bootstrap: int = 1000
    seed: int = 99
    imputation: str = "median"
    models: tuple[str, ...] = (*grids(), *ALTERNATIVES)

    def __post_init__(self) -> None:
        if not (
            2 <= self.folds <= 10
            and 1 <= self.repeats <= 20
            and 2 <= self.inner <= 5
            and np.isfinite(self.horizon)
            and self.horizon > 0
            and 1 <= self.bootstrap <= 10000
            and self.imputation in {"median", "knn"}
            and self.models
            and len(set(self.models)) == len(self.models)
            and set(self.models) <= set((*grids(), *ALTERNATIVES))
        ):
            raise ValueError("Invalid benchmark design")


@dataclass
class Split:
    """Aligned outcomes, strata and fold-local design matrices."""

    X: Matrix
    Y: Matrix
    time: Matrix
    event: Matrix
    study: Matrix
    groups: Matrix


@dataclass
class Forecast:
    """Held-out predictions in original row order."""

    risk: Matrix
    prob: Matrix


@dataclass
class Fold:
    """One outer fold's predictions and audit trail. Never serialized to the report."""

    repeat: int
    index: Index
    predictions: dict[str, Forecast]
    tuning: dict[str, Any]
    metrics: dict[str, dict[str, dict[str, float | None]]]


def _values(frame: pd.DataFrame, key: str) -> Matrix:
    return frame[key].to_numpy(dtype=float)


def _splits(frame: pd.DataFrame, k: int, seed: int) -> Iterator[tuple[Index, Index]]:
    labels = _values(frame, "STUDYTYPE") * 2 + _values(frame, "PROGRESS")
    if len(np.unique(labels)) < 2 or np.unique(labels, return_counts=True)[1].min() < k:
        raise ValueError("Insufficient study/event counts for stratification")
    yield from StratifiedKFold(k, shuffle=True, random_state=seed).split(labels, labels)


def _design(train: pd.DataFrame, test: pd.DataFrame, features: list[str], method: str) -> Split:
    X, Y, _ = prepare(train, test, features, method)
    return Split(
        X,
        Y,
        _values(train, "PROGRESSDAY"),
        _values(train, "PROGRESS"),
        _values(train, "STUDYTYPE"),
        _values(test, "STUDYTYPE"),
    )


def _partitions(
    train: pd.DataFrame, test: pd.DataFrame, names: list[str], method: str, separate: bool
) -> list[tuple[Index, Split]]:
    if not separate:
        return [(np.arange(len(test)), _design(train, test, names, method))]
    parts = []
    for group in (1, 2):
        idx = np.flatnonzero(_values(test, "STUDYTYPE") == group)
        if idx.size:
            parts.append(
                (idx, _design(train[train.STUDYTYPE == group], test.iloc[idx], names, method))
            )
    return parts


def forecast(
    parts: list[tuple[Index, Split]], name: str, params: Params, seed: int, horizon: float | None
) -> Forecast:
    """Train a candidate and score held-out rows without using test outcomes."""
    n = sum(len(i) for i, _ in parts)
    risk, prob = np.zeros(n), np.zeros(n)
    for idx, part in parts:
        X, Y = part.X, part.Y
        if name == "cox_adjusted":
            X, Y = np.column_stack((X, part.study - 1.5)), np.column_stack((Y, part.groups - 1.5))
        estimator = make_model(name.split("_")[0], params, seed)
        estimator.fit(X, part.time, part.event)
        risk[idx] = estimator.predict_risk(Y)
        if name == "cox_ranked":
            baseline = estimator.predict_risk(X)
            for group in (1, 2):
                ordered = np.sort(baseline[part.study == group])
                mask = idx[part.groups == group]
                low = np.searchsorted(ordered, risk[mask])
                high = np.searchsorted(ordered, risk[mask], side="right")
                risk[mask] = (low + high) / (2 * len(ordered))
        if horizon is not None:
            prob[idx] = 1 - estimator.survival(Y, np.full(len(idx), horizon, dtype=float))
    if not np.isfinite(risk).all() or not np.isfinite(prob).all():
        raise ValueError("Invalid model output")
    return Forecast(risk, prob)


def _score(frame: pd.DataFrame, risk: Matrix) -> dict[str, float]:
    return stratified_score(
        _values(frame, "PROGRESSDAY"), _values(frame, "PROGRESS"), risk, _values(frame, "STUDYTYPE")
    )


def _tune(train: pd.DataFrame, names: list[str], spec: Design, seed: int) -> dict[str, Any]:
    """Select by mean within-fold stratified Harrell score on inner validation rows."""
    grid = grids()
    options = {name: grid[name.split("_")[0]] for name in spec.models}
    scores = {name: np.zeros(len(params)) for name, params in options.items()}
    for step, (i, j) in enumerate(_splits(train, spec.inner, seed)):
        holdout = train.iloc[j]
        for separate in (False, True):
            candidates = [m for m in spec.models if (m == "cox_separate") == separate]
            if not candidates:
                continue
            parts = _partitions(train.iloc[i], holdout, names, spec.imputation, separate)
            for name in candidates:
                for pos, params in enumerate(options[name]):
                    pred = forecast(parts, name, params, seed + step, None)
                    scores[name][pos] += _score(holdout, pred.risk)["score"] / spec.inner
    return {
        m: {"selected": options[m][int(np.argmax(v))], "inner_scores": v.tolist()}
        for m, v in scores.items()
    }


def _run_fold(args: tuple[Cohort, Design, int, int, Index, Index]) -> Fold:
    cohort, spec, repeat, step, i, j = args
    seed = spec.seed + 1000 * (repeat + 1) + step * 10
    train, held = cohort.frame.iloc[i], cohort.frame.iloc[j]
    with threadpool_limits(limits=1):
        tuning = _tune(train, cohort.features, spec, seed)
        predictions = {}
        metrics: dict[str, dict[str, dict[str, float | None]]] = {}
        for separate in (False, True):
            candidates = [m for m in spec.models if (m == "cox_separate") == separate]
            if not candidates:
                continue
            parts = _partitions(train, held, cohort.features, spec.imputation, separate)
            for name in candidates:
                pred = forecast(parts, name, tuning[name]["selected"], seed + 7, spec.horizon)
                predictions[name] = pred
                metrics[name] = {}
                for group in (1, 2):
                    mask = _values(held, "STUDYTYPE") == group
                    ref = train[train.STUDYTYPE == group]
                    metrics[name][str(group)] = evaluate_time(
                        ref.PROGRESSDAY,
                        ref.PROGRESS,
                        held.PROGRESSDAY[mask],
                        held.PROGRESS[mask],
                        pred.risk[mask],
                        pred.prob[mask],
                        spec.horizon,
                    )
    return Fold(repeat, j, predictions, tuning, metrics)


def validate(cohort: Cohort, spec: Design, jobs: int = 1) -> Iterator[Fold]:
    """Run all candidates on identical folds, keeping each patient together."""
    if not 1 <= jobs <= 4 or set(cohort.frame.STUDYTYPE) != {1, 2}:
        raise ValueError("Invalid worker count or missing stratum")
    tasks = (
        (cohort, spec, r, k, i, j)
        for r in range(spec.repeats)
        for k, (i, j) in enumerate(_splits(cohort.frame, spec.folds, spec.seed + r))
    )
    if jobs == 1:
        yield from map(_run_fold, tasks)
    else:
        with ProcessPoolExecutor(max_workers=jobs) as pool:
            yield from pool.map(_run_fold, tasks)
