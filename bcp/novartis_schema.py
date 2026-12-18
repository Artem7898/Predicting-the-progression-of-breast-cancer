"""Bounded, in-memory parsing for the Novartis competition layout only."""

import csv
import io
import math
import re
from array import array
from collections.abc import Mapping
from typing import Annotated, Any

import pandas as pd
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    TypeAdapter,
    ValidationError,
    create_model,
)

from .data import CUTOFF_DAY, MAX_BYTES, MAX_PATIENTS, InputError

MAX_TOTAL_BYTES = 32 * 1024 * 1024
MAX_AUX_ROWS = 100_000
_ID = re.compile(r"[0-9a-f]{16}")
_DAY = TypeAdapter(FiniteFloat | None)
_COUNT = Annotated[int, Field(ge=0)]
_BINARY = Annotated[int, Field(ge=0, le=1)]
_SCORE = Annotated[float, Field(ge=0, le=100)]


def _codes(*allowed: int) -> Any:
    """Validate integer-valued category codes, including decimal CSV forms like 1.0."""

    def check(value: int) -> int:
        if value not in allowed:
            raise ValueError("Unknown category")
        return value

    return Annotated[int, AfterValidator(check)]


def _baseline() -> dict[str, Any]:
    fields: dict[str, Any] = {
        "ETHNIC": _codes(1, 2, 3, 97, 98),
        "MENOSTAT": _codes(1, 2),
        "AGEGROUP": _codes(1, 2, 3, 4, 5),
        "STAGEINIT": _codes(*range(9)),
        "STAGEBSL": _codes(*range(9)),
        "STAGEINITDAY": float,
        "META": _BINARY,
        "LOC": _BINARY,
        "HISTGRAD": _codes(1, 2, 3, 4, 99),
        "AEACNRIB": _codes(1, 2),
    }
    for prefix, count in (("METALOC", 6), ("RECSTATUS", 3), ("THERAPY", 5)):
        fields.update({f"{prefix}{i}": _BINARY for i in range(1, count + 1)})
    for prefix in ("SAE", "CTC", "MH", "CM"):
        fields[prefix + "COUNT"] = _COUNT
    for prefix, count, omitted in (
        ("SAESOC", 17, ()),
        ("SAEHLG", 41, (13, 22)),
        ("CTCSOC", 17, ()),
        ("CTCHLG", 25, ()),
        ("MHSOC", 24, ()),
        ("MHHLG", 72, ()),
        ("CMATC", 70, (65,)),
    ):
        fields.update({f"{prefix}_{i}": _COUNT for i in range(1, count + 1) if i not in omitted})
    return fields


# Auxiliary table name, observation/start day, other numeric columns.
_AUX: dict[str, tuple[str, dict[str, Any]]] = {
    "VS": ("VSTESTDAY", dict.fromkeys(("HRTRATE", "DIABP", "SYSBP", "WEIGHT", "HEIGHT"), float)),
    "ECOG": ("ECOGDAY", {"ECOG": _codes(0, 1, 2, 3, 4)}),
    "ECG": (
        "ECGDAY",
        {
            "QTCFTIME": float,
            "QTINTERV": float,
            "QTINTERCAT": _codes(1, 2, 3),
            "QRSINTERV": float,
            "PRINTERV": float,
            "RRINTERV": float,
            "EGHEARTRAT": float,
        },
    ),
    "QS1": ("QSDAY", {"SCORE1": _SCORE, "SCORE2": _SCORE, "SCORE3": _SCORE}),
    "QS2": ("QSDAY", {"SCORE4": _SCORE, "SCORE5": _SCORE}),
    "PriorMED": (
        "PTMEDSTARTDAY",
        {
            "PTMEDNAM": _codes(1, 2, 3, 4, 5, 6),
            "PTMEDENDDAY": float,
            "PTMEDSET": _codes(1, 2, 3),
            "PTMEDBRESP": _codes(1, 2, 3, 4),
            "PTMEDREAS": _codes(1, 2),
        },
    ),
    "PriorRAD": (
        "RADIOSTARTDAY",
        {
            "RADIOENDDAY": float,
            "RADIOSET": _codes(1, 2, 3),
            "RADIOLOC": _codes(1, 2, 3, 4, 5, 6),
        },
    ),
    "PriorSUR": ("SURGERYDAY", {"SURGERYRESIDIS": _codes(0, 1, 98, 99)}),
}
FILES: tuple[str, ...] = (
    "train.csv",
    "test.csv",
    "sample_submission.csv",
    *(f"{split}/{name}.csv" for split in ("train", "test") for name in _AUX),
)


def _schemas() -> dict[str, type[BaseModel]]:
    # All headers are required. Blanks are valid only for the nullable measurements.
    columns: dict[str, dict[str, Any]] = {
        table: {day: float, **{key: kind | None for key, kind in values.items()}}
        for table, (day, values) in _AUX.items()
    }
    common = {key: kind | None for key, kind in _baseline().items()}
    columns["train"] = {
        **common,
        "STUDYTYPE": _codes(2),
        "PROGRESS": _BINARY,
        "PROGRESSDAY": Annotated[float, Field(gt=CUTOFF_DAY)],
    }
    columns["test"] = {**common, "STUDYTYPE": _codes(1, 2)}
    columns["sample_submission"] = {"prediction": float}
    config = ConfigDict(extra="forbid", allow_inf_nan=False, hide_input_in_errors=True)
    return {
        name: create_model(name, __config__=config, **fields) for name, fields in columns.items()
    }


_SCHEMAS = _schemas()


def _in_window(table: str, fields: dict[str, str | None]) -> bool:
    """Discard late measurements before deriving any values or missingness indicators."""
    if table in ("train", "test"):
        staging = _DAY.validate_python(fields["STAGEINITDAY"])
        if staging is not None and staging > CUTOFF_DAY:
            fields["STAGEINITDAY"] = fields["STAGEINIT"] = None
    elif table in _AUX:
        day = _DAY.validate_python(fields[_AUX[table][0]])
        if day is None or day > CUTOFF_DAY or (day < 0 and not table.startswith("Prior")):
            return False
        if table == "PriorMED":
            end = _DAY.validate_python(fields["PTMEDENDDAY"])
            if end is None or not day <= end <= CUTOFF_DAY:
                fields["PTMEDENDDAY"] = fields["PTMEDBRESP"] = fields["PTMEDREAS"] = None
        elif table == "PriorRAD":
            end = _DAY.validate_python(fields["RADIOENDDAY"])
            if end is not None and not day <= end <= CUTOFF_DAY:
                fields["RADIOENDDAY"] = None
    return True


def _parse(name: str, content: bytes, cohort: set[str] | None = None) -> pd.DataFrame:
    if len(content) > MAX_BYTES:
        raise InputError("file_size")
    table = name.rsplit("/", 1)[-1].removesuffix(".csv")
    model = _SCHEMAS[table]
    limit = MAX_AUX_ROWS if table in _AUX else MAX_PATIENTS
    ids: list[str] = []
    # Append into dense columns to bound the memory cost of sparse wide tables.
    columns = {key: array("d") for key in model.model_fields}
    try:
        reader = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
        header = next(reader, [])
        if len(header) != len(columns) + 1 or set(header) != {"USUBJID", *columns}:
            raise InputError("novartis_schema")
        if table == "sample_submission" and header != ["USUBJID", "prediction"]:
            raise InputError("submission_schema")
        uid_index = header.index("USUBJID")
        header.pop(uid_index)
        for index, row in enumerate(reader):
            if index >= limit:
                raise InputError("file_size")
            if len(row) != len(header) + 1:
                raise InputError("csv")
            uid = row.pop(uid_index)
            if not _ID.fullmatch(uid):
                raise InputError("id")
            if cohort is not None and uid not in cohort:
                raise InputError("id_mismatch")
            fields = {key: value.strip() or None for key, value in zip(header, row, strict=True)}
            if not _in_window(table, fields):
                continue
            validated = model.model_validate(fields)
            ids.append(uid)
            for key, number in validated:
                columns[key].append(number if number is not None else math.nan)
    except (csv.Error, UnicodeDecodeError):
        raise InputError("csv") from None
    except (ValidationError, OverflowError):
        raise InputError("values") from None
    if table not in _AUX:
        if not ids:
            raise InputError("csv")
        if len(set(ids)) != len(ids):
            raise InputError("duplicate")
    frame = pd.DataFrame(columns)
    frame.insert(0, "USUBJID", pd.Series(ids, dtype=object))
    return frame


def test_ids(content: bytes) -> list[str]:
    """Read the exact hexadecimal ID strings from a validated 293-column test CSV."""
    return list(_parse("test.csv", content)["USUBJID"])


def parse_files(files: Mapping[str, bytes]) -> dict[str, pd.DataFrame]:
    """Validate a complete in-memory Novartis bundle and enforce split-specific joins."""
    if set(files) != set(FILES):
        raise InputError("novartis_schema")
    if sum(map(len, files.values())) > MAX_TOTAL_BYTES:
        raise InputError("file_size")
    frames = {name: _parse(name, files[name]) for name in FILES[:3]}
    train_ids = set(frames["train.csv"]["USUBJID"])
    test = set(frames["test.csv"]["USUBJID"])
    if train_ids & test:
        raise InputError("overlap")
    if set(frames["sample_submission.csv"]["USUBJID"]) != test:
        raise InputError("id_mismatch")
    for name in FILES[3:]:
        cohort = train_ids if name.startswith("train/") else test
        frames[name] = _parse(name, files[name], cohort)
    return frames
