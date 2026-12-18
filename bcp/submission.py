"""Generate and verify competition submissions in memory."""

import csv
import io
import math
import re
from numbers import Real

from bcp.data import InputError, check_ids, read_table

_COLUMNS = ("USUBJID", "prediction")
_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def validate_submission(content: bytes, expected_ids: list[str]) -> None:
    """Check exact column names, reference ID set and finite decimal risk scores."""
    header, rows = read_table(content)
    if tuple(header) != _COLUMNS:
        raise InputError("submission_schema")
    check_ids(expected_ids)
    ids = [row[0] for row in rows]
    check_ids(ids)
    if set(ids) != set(expected_ids):
        raise InputError("id_mismatch")
    for _, value in rows:
        if not _DECIMAL.fullmatch(value) or not math.isfinite(float(value)):
            raise InputError("prediction")


def make_submission(ids: list[str], predictions: list[float]) -> bytes:
    """Write round-trippable finite risks for safe, unique patient identifiers."""
    check_ids(ids)
    if len(predictions) != len(ids):
        raise InputError("id_mismatch")
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(_COLUMNS)
    for identifier, risk in zip(ids, predictions, strict=True):
        if isinstance(risk, bool) or not isinstance(risk, Real):
            raise InputError("prediction")
        try:
            number = float(risk)
        except OverflowError:
            raise InputError("prediction") from None
        if not math.isfinite(number):
            raise InputError("prediction")
        writer.writerow([identifier, number])
    return buffer.getvalue().encode("utf-8")


def aliases(ids: list[str]) -> list[str]:
    """Return unique row aliases disjoint from all original identifiers."""
    used = {identifier.rpartition("-")[0] for identifier in ids}
    prefix = "row"
    for counter in range(len(used) + 1):
        if prefix not in used:
            break
        prefix = f"row{counter}"
    return [f"{prefix}-{i:05d}" for i in range(1, len(ids) + 1)]


def masked_submission(raw: bytes) -> bytes:
    """Replace IDs in a validated submission without changing the score order."""
    _, rows = read_table(raw)
    ids = [row[0] for row in rows]
    validate_submission(raw, ids)
    return make_submission(aliases(ids), [float(row[1]) for row in rows])
