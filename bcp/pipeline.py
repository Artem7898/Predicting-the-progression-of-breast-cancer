"""Assemble deterministic study reports without exposing raw features or IDs."""

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import pandas as pd

from bcp.analysis import analyze
from bcp.data import load_data, test_eligibility
from bcp.submission import make_submission

DataLoader = Callable[[bytes, bytes], tuple[pd.DataFrame, pd.DataFrame, list[str]]]
Evaluator = Callable[[pd.DataFrame, pd.DataFrame, list[str], str], dict[str, Any]]
SubmissionWriter = Callable[[list[str], list[float]], bytes]


def _mask(uid: str) -> str:
    return "••••" + (uid[-4:] if len(uid) >= 8 else "")


def _curve(frame: pd.DataFrame) -> list[list[float]]:
    """Kaplan–Meier estimate at each observation time, including censoring."""
    at_risk = len(frame)
    remaining = 1.0
    points = [[0.0, remaining]]
    for day, observed, count in (
        frame.groupby("PROGRESSDAY")["PROGRESS"].agg(["sum", "size"]).itertuples(name=None)
    ):
        remaining *= 1 - observed / at_risk
        at_risk -= count
        points.append([float(day), remaining])
    return points


@dataclass(frozen=True)
class Pipeline:
    """Inject input handling, model evaluation and submission serialization."""

    load: DataLoader = load_data
    evaluate: Evaluator = analyze
    write: SubmissionWriter = make_submission
    check_eligibility: Callable[[bytes], dict[str, int] | None] = test_eligibility

    def run(
        self, train: bytes, test: bytes, model: str = "ensemble"
    ) -> tuple[dict[str, Any], bytes]:
        """Build a cross-validated report and a complete submission in test order."""
        training, testing, features = self.load(train, test)
        return self.run_frames(
            training,
            testing,
            features,
            model,
            inputs={"train": train, "test": test},
            eligibility=self.check_eligibility(test),
        )

    def run_frames(
        self,
        training: pd.DataFrame,
        testing: pd.DataFrame,
        features: list[str],
        model: str,
        *,
        inputs: Mapping[str, bytes],
        eligibility: dict[str, int] | None,
    ) -> tuple[dict[str, Any], bytes]:
        """Share reporting and export across already validated cohort formats."""
        report = self.evaluate(training, testing, features, model)
        ids = testing["USUBJID"].tolist()
        patients = report["patients"]
        for patient, uid, study in zip(patients, ids, testing["STUDYTYPE"], strict=True):
            patient.update({"id": _mask(uid), "study": int(study)})
        submission = self.write(ids, [patient["risk"] for patient in patients])
        report.update(
            {
                "count": len(training),
                "eligibility": eligibility,
                "events": int(training["PROGRESS"].sum()),
                "median": next((d for d, s in _curve(training) if s <= 0.5), None),
                "curves": [_curve(training[training["STUDYTYPE"] == group]) for group in (1, 2)],
                "manifest": {
                    name: hashlib.sha256(blob).hexdigest()
                    for name, blob in {**inputs, "submission": submission}.items()
                },
            }
        )
        return report, submission
