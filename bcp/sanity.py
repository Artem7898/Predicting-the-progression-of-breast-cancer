"""A quick negative control using stratified paired outcome permutations."""

from typing import Any

import numpy as np
import pandas as pd
from numpy.typing import NDArray
from threadpoolctl import threadpool_limits  # type: ignore[import-untyped]

from .analysis import _folds
from .cohorts import training_cohort
from .features import prepare
from .metrics import stratified_score
from .models import CoxModel, Matrix


def _permutation(study: Matrix, rng: np.random.Generator) -> NDArray[np.int64]:
    """Use one index for time and status so censoring stays paired with time."""
    index = np.arange(len(study))
    for group in (1, 2):
        rows = np.flatnonzero(study == group)
        index[rows] = rng.permutation(rows)
    return index


def _score(
    frame: pd.DataFrame, names: list[str], time: Matrix, event: Matrix, study: Matrix
) -> dict[str, float]:
    # Rebuild stratified splits from the labels being assessed. Every subject
    # receives one prediction made without their own row or outcome.
    fold = _folds(study, event)
    risk = np.empty(len(study))
    for k in range(3):
        held = fold == k
        train, test, _ = prepare(frame.iloc[~held], frame.iloc[held], names)
        model = CoxModel()
        model.fit(train, time[~held], event[~held])
        risk[held] = model.predict_risk(test)
    return stratified_score(time, event, risk, study)


def sanity(raw: bytes, permutations: int = 10, seed: int = 99) -> dict[str, Any]:
    """Compare a fixed ridge Cox fit with within-study label permutations.

    A deviation over 0.05 in any mean C flags a run for review. Small studies can trigger it by chance. A value near 0.5 cannot
    exclude predictors derived from the original, unshuffled outcomes.
    """
    if type(permutations) is not int or not 1 <= permutations <= 100:
        raise ValueError("Expected 1 to 100 permutations")
    data = training_cohort(raw)
    X = data.frame[data.features]
    time, event, study = (
        data.frame[key].to_numpy(dtype=float) for key in ("PROGRESSDAY", "PROGRESS", "STUDYTYPE")
    )
    rng = np.random.default_rng(seed)
    scores = []
    with threadpool_limits(limits=1):
        observed = _score(X, data.features, time, event, study)
        for _ in range(permutations):
            order = _permutation(study, rng)
            scores.append(_score(X, data.features, time[order], event[order], study))
    means = {key: float(np.mean([row[key] for row in scores])) for key in observed}
    threshold = 0.05
    return {
        "seed": seed,
        "model": "cox",
        "folds": 3,
        "input_sha256": data.hashes["train"],
        "permutations": permutations,
        "threshold": threshold,
        "observed": observed,
        "scores": scores,
        **means,
        "warning": any(not 0.5 - threshold <= value <= 0.5 + threshold for value in means.values()),
    }
