"""Read study CSVs without inferring identifiers or admitting future features."""

import csv
import io
import re
from typing import Annotated

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, ValidationError

MAX_BYTES = 5 * 1024 * 1024
MAX_PATIENTS = 10_000
MAX_FEATURES = 64
CUTOFF_DAY = 99
BASELINE = frozenset(
    {
        "AGE",
        "ECOG",
        "LESIONS",
        "LDH",
        "ALBUMIN",
        "TUMOR_SIZE",
        "CA153",
        "BMI",
        "ER",
        "PR",
        "HER2",
    }
)
_RESERVED = frozenset(
    {
        "USUBJID",
        "STUDYTYPE",
        "PROGRESS",
        "PROGRESSDAY",
        "PREDICTION",
        "EVENT",
        "TARGET",
    }
)
_DATED = re.compile(r"([A-Z][A-Z0-9_]{0,47})_D([0-9]{1,6})")
_Identifier = Annotated[
    str, StringConstraints(strict=True, pattern=r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$")
]


class InputError(ValueError):
    """Public error code that contains no identifiers or patient values."""


class _Subject(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    STUDYTYPE: int = Field(ge=1, le=2)
    measurements: list[float | None]


class _Outcome(_Subject):
    PROGRESS: int = Field(ge=0, le=1)
    PROGRESSDAY: float = Field(gt=0)


def read_table(content: bytes) -> tuple[list[str], list[list[str]]]:
    """Read a bounded rectangular UTF-8 file, optionally with a byte order mark."""
    if len(content) > MAX_BYTES:
        raise InputError("file_size")
    try:
        reader = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
        header = next(reader, [])
        if len(header) > MAX_FEATURES + 4 + int("ENTRY_YEAR" in header):
            raise InputError("file_size")
        if not header or "" in header or len(header) != len(set(header)):
            raise InputError("schema")
        rows: list[list[str]] = []
        for row in reader:
            if len(rows) >= MAX_PATIENTS:
                raise InputError("file_size")
            if len(row) != len(header):
                raise InputError("csv")
            rows.append(row)
    except (UnicodeDecodeError, csv.Error):
        raise InputError("csv") from None
    if not rows:
        raise InputError("csv")
    return header, rows


def check_ids(ids: list[str]) -> None:
    """Check ID uniqueness and block spreadsheet formulas, controls and delimiters."""
    if not ids:
        raise InputError("id")
    if len(ids) > MAX_PATIENTS:
        raise InputError("file_size")
    try:
        TypeAdapter(list[_Identifier]).validate_python(ids)
    except ValidationError:
        raise InputError("id") from None
    if len(set(ids)) != len(ids):
        raise InputError("duplicate")


def _identifiers(header: list[str], rows: list[list[str]]) -> list[str]:
    if "USUBJID" not in header:
        raise InputError("schema")
    index = header.index("USUBJID")
    ids = [row[index] for row in rows]
    check_ids(ids)
    return ids


def test_ids(content: bytes) -> list[str]:
    """Read only the reference ID column for standalone submission validation."""
    return _identifiers(*read_table(content))


def _include(name: str) -> bool:
    if name in BASELINE:
        return True
    match = _DATED.fullmatch(name)
    if not match:
        raise InputError("schema")
    base, day = match.groups()
    # Do not allow a second date suffix to relabel late observations.
    if _RESERVED.intersection(base.split("_")) or re.search(r"_D[0-9]+(?:_|$)", base):
        raise InputError("schema")
    return int(day) <= CUTOFF_DAY


def _cohort(content: bytes, *, training: bool) -> tuple[pd.DataFrame, list[str]]:
    return parse_cohort(*read_table(content), training=training)


def parse_cohort(
    header: list[str], rows: list[list[str]], *, training: bool
) -> tuple[pd.DataFrame, list[str]]:
    """Validate one rectangular table after removing any split-only metadata."""
    ids = _identifiers(header, rows)
    fields = ["STUDYTYPE", "PROGRESS", "PROGRESSDAY"] if training else ["STUDYTYPE"]
    indexes = {name: i for i, name in enumerate(header)}
    if not set(fields).issubset(indexes):
        raise InputError("schema")
    candidates = [name for name in header if name not in fields and name != "USUBJID"]
    if len(candidates) > MAX_FEATURES:
        raise InputError("file_size")
    # Filter names before reading any measurement, including for imputation.
    features = [name for name in candidates if _include(name)]
    if not features:
        raise InputError("features")
    schema = _Outcome if training else _Subject
    records = []
    try:
        for row in rows:
            subject = schema.model_validate(
                {
                    **{key: row[indexes[key]] for key in fields},
                    "measurements": [row[indexes[key]] or None for key in features],
                }
            )
            records.append(
                {
                    **subject.model_dump(exclude={"measurements"}),
                    **dict(zip(features, subject.measurements, strict=True)),
                }
            )
    except ValidationError:
        raise InputError("values") from None
    frame = pd.DataFrame(records).astype({name: "float64" for name in features})
    if training:
        # Measurements on or after the last observed day have ambiguous ordering.
        # Reject rather than imputing according to the outcome.
        for name in features:
            match = _DATED.fullmatch(name)
            if match and (frame[name].notna() & (frame["PROGRESSDAY"] <= int(match[2]))).any():
                raise InputError("post_outcome")
    frame.insert(0, "USUBJID", ids)
    return frame, features


def load_data(train: bytes, test: bytes) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """Validate disjoint cohorts, returning only baseline and day 0–99 predictors."""
    observed, features = _cohort(train, training=True)
    unseen, test_features = _cohort(test, training=False)
    if set(features) != set(test_features) or observed[features].isna().all().any():
        raise InputError("features")
    if set(observed["USUBJID"]).intersection(unseen["USUBJID"]):
        raise InputError("overlap")
    return observed, unseen[["USUBJID", "STUDYTYPE", *features]], features
