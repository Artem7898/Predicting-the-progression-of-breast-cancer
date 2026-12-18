"""Leakage-resistant longitudinal predictors fitted within each training partition."""

import numpy as np
import pandas as pd
from numpy.typing import NDArray
from sklearn import config_context  # type: ignore[import-untyped]
from sklearn.impute import KNNImputer  # type: ignore[import-untyped]

from .data import _DATED, _include

Matrix = NDArray[np.float64]


def _slope(values: Matrix, days: Matrix) -> Matrix:
    """Compute the per-day least-squares slope from actual observations only."""
    seen = ~np.isnan(values)
    counts = seen.sum(axis=1)
    y = np.where(seen, values, 0.0)
    sum_t = seen @ days
    denominator = counts * (seen @ np.square(days)) - sum_t**2
    numerator = counts * (y @ days) - sum_t * y.sum(axis=1)
    result = np.full(len(values), np.nan, dtype=np.float64)
    np.divide(numerator, denominator, where=denominator > 0, out=result)
    return result


def _expand(frame: pd.DataFrame, names: list[str]) -> tuple[Matrix, list[str]]:
    """Add changes since baseline and previous visit without filling missing visits."""
    data = frame[names].to_numpy(dtype=np.float64, na_value=np.nan)
    series: dict[str, dict[int, int]] = {}
    for index, name in enumerate(names):
        match = _DATED.fullmatch(name)
        marker, day = (match[1], int(match[2])) if match else (name, 0)
        visits = series.setdefault(marker, {})
        if day in visits:
            raise ValueError("Ambiguous measurement day")
        visits[day] = index

    columns = list(data.T)
    labels = names.copy()
    for marker, visits in series.items():
        if len(visits) < 2:
            continue
        days = sorted(visits)
        for i, end in enumerate(days[1:]):
            references = [days[0], days[i]] if i else [days[0]]
            for start in references:
                base = data[:, visits[start]]
                delta = data[:, visits[end]] - base
                relative = np.divide(delta, base, where=base != 0, out=np.full_like(base, np.nan))
                columns.extend([delta, relative])
                labels.extend([f"{marker}_DELTA_D{start}_D{end}", f"{marker}_REL_D{start}_D{end}"])
        values = data[:, [visits[day] for day in days]]
        columns.append(_slope(values, np.asarray(days, dtype=np.float64)))
        labels.append(f"{marker}_SLOPE")
    return np.column_stack(columns), labels


def _impute(train: Matrix, test: Matrix, method: str) -> None:
    """Fill newly allocated matrices in place using training donors only."""
    # Zero out columns with no training data to avoid carrying holdout-only signals.
    empty = np.isnan(train).all(axis=0)
    train[:, empty] = test[:, empty] = 0
    if method == "median":
        medians = np.nanmedian(train, axis=0)
        for part in (train, test):
            np.copyto(part, medians, where=np.isnan(part))
        return

    # Normalize distances so units of measurement do not determine donors.
    center, scale = np.nanmean(train, axis=0), np.nanstd(train, axis=0)
    varying = scale > 1e-12
    if not varying.any():
        train.fill(0)
        test.fill(0)
        return
    for part in (train, test):
        part[:, ~varying] = 0
        part[:, varying] = (part[:, varying] - center[varying]) / scale[varying]
    if np.isnan(train).any() or np.isnan(test).any():
        with config_context(working_memory=32):
            imputer = KNNImputer(n_neighbors=5).fit(train[:, varying])
            for part in (train, test):
                if np.isnan(part).any():
                    part[:, varying] = imputer.transform(part[:, varying])


def prepare(
    train: pd.DataFrame,
    test: pd.DataFrame,
    features: list[str],
    imputation: str = "median",
) -> tuple[Matrix, Matrix, list[str]]:
    """Return finite standardized matrices and aligned labels for one fold.

    Only baseline and dated predictors through day 99 are eligible. Missingness
    indicators, donors, centers and scales are learned from the training rows.
    """
    names = [name for name in features if _include(name)]
    if (
        not names
        or len(set(names)) != len(names)
        or imputation not in {"median", "knn"}
        or any(
            part.empty or not part.columns.is_unique or not set(names).issubset(part.columns)
            for part in (train, test)
        )
    ):
        raise ValueError("Invalid preprocessing inputs")
    try:
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            x, labels = _expand(train, names)
            y, _ = _expand(test, names)
            if np.isinf(x).any() or np.isinf(y).any():
                raise ValueError("Infinite feature")
            missing = np.isnan(x)
            varied = missing.any(axis=0) & ~missing.all(axis=0)
            flags = missing[:, varied], np.isnan(y[:, varied])
            labels.extend(f"{labels[j]}_MISSING" for j in np.flatnonzero(varied))
            _impute(x, y, imputation)
            x, y = np.column_stack((x, flags[0])), np.column_stack((y, flags[1]))
            center, scale = x.mean(axis=0), x.std(axis=0)
            constant = scale <= 1e-12
            scale[constant] = 1
            for part in (x, y):
                part[:, constant] = center[constant]
                part -= center
                part /= scale
                if not np.isfinite(part).all():
                    raise ValueError("Non-finite matrix")
            return x, y, labels
    except (ArithmeticError, ValueError, TypeError):
        raise ValueError("Invalid measurement data") from None
