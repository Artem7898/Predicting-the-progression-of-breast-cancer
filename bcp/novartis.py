"""Single-registry validation and submission for the Novartis code competition."""

from collections.abc import Mapping
from typing import Any

import numpy as np
from numpy.typing import NDArray
from sklearn.model_selection import StratifiedKFold  # type: ignore[import-untyped]

from .analysis import Analysis, importance, standardize
from .data import CUTOFF_DAY, InputError
from .intervals import single_interval
from .metrics import concordance
from .models import Matrix, registry
from .novartis_features import build_cohorts, trial_only_codes
from .novartis_schema import parse_files
from .pipeline import Pipeline
from .submission import validate_submission

FOLDS = 5
SEED = 99
BOOTSTRAP = 300


def _folds(study: Matrix, event: Matrix) -> NDArray[np.int64]:
    if not (study == 2).all() or event.sum() < FOLDS:
        raise InputError("novartis_cv")
    if 0 < (event == 0).sum() < FOLDS:
        raise InputError("novartis_cv")
    splitter = StratifiedKFold(n_splits=FOLDS, shuffle=True, random_state=SEED)
    assignment = np.empty(len(event), dtype=np.int64)
    for number, (_, held) in enumerate(splitter.split(study, event)):
        assignment[held] = number
    return assignment


def _score(time: Matrix, event: Matrix, risk: Matrix, study: Matrix) -> dict[str, float]:
    # No labelled trial patients. Never estimate C1 from registry outcomes.
    if not (study == 2).all():
        raise InputError("novartis_schema")
    c2 = concordance(time, event, risk)
    low, high = single_interval(time, event, risk, samples=BOOTSTRAP, seed=SEED)
    return {"c2": c2, "c2_low": low, "c2_high": high}


def _scale(train: Matrix, test: Matrix) -> tuple[Matrix, Matrix]:
    # Fold-constant features (including all-missing columns) map to zero in both sets.
    first, second = standardize(train, test)
    return np.clip(first, -8, 8), np.clip(second, -8, 8)


def run_novartis(
    files: Mapping[str, bytes], model: str = "ensemble"
) -> tuple[dict[str, Any], bytes]:
    """Fit five folds and refit on the registry, preserving the current template order."""
    analysis = Analysis(registry(), _scale, _score, importance, _folds, CUTOFF_DAY)
    tables = parse_files(files)
    inputs = {key.removesuffix(".csv"): value for key, value in files.items()}
    with np.errstate(over="raise", invalid="raise", divide="raise"):
        train, test, features = build_cohorts(tables)
        inactive = int((train[features].nunique() <= 1).sum())
        if inactive == len(features):
            raise InputError("features")
        report, submission = Pipeline(evaluate=analysis.run).run_frames(
            train, test, features, model, inputs=inputs, eligibility=None
        )
    validate_submission(submission, test["USUBJID"].tolist())
    for row in report["scores"]:
        row.update(c1=None, score=None)
    report["novartis"] = {
        "folds": FOLDS,
        "features": len(features),
        "files": len(files),
        "study1": int((test["STUDYTYPE"] == 1).sum()),
        "study2": int((test["STUDYTYPE"] == 2).sum()),
        "inactive": inactive,
        "trial_codes": trial_only_codes(tables),
    }
    return report, submission
