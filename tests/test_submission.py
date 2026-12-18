"""Check exact competition submission vocabulary and spreadsheet safety."""

import numpy as np
import pytest

from bcp.data import MAX_PATIENTS, InputError
from bcp.submission import make_submission, validate_submission

HEADER = b"USUBJID,prediction\n"


def test_round_trip_ignores_order_and_preserves_identifier() -> None:
    result = make_submission(["00abc", "001"], [-2.5, 1.25])
    assert result == HEADER + b"00abc,-2.5\n001,1.25\n"
    validate_submission(result, ["001", "00abc"])
    validate_submission(HEADER + b"001,+.6e-02\n00abc,0", ["001", "00abc"])


@pytest.mark.parametrize(
    "risk",
    [b"True", b"false", b"", b"NaN", b"Inf", b"-inf", b"1e999", b"=1", b"1_000", b"1+2", b"0xFF"],
)
def test_reject_invalid_prediction(risk: bytes) -> None:
    with pytest.raises(InputError, match="^prediction$"):
        validate_submission(HEADER + b"001," + risk, ["001"])


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (b"prediction,USUBJID\n2,001", "submission_schema"),
        (b"USUBJID,prediction,Z\n001,1,x", "submission_schema"),
        (HEADER + b"001,1\n001,2", "duplicate"),
        (HEADER + b"001,1", "id_mismatch"),
        (HEADER + b"001,1\n002,1\n003,1", "id_mismatch"),
        (HEADER + b"001,1\n003,1", "id_mismatch"),
        (HEADER + b",1\n002,1", "id"),
    ],
)
def test_exact_keys_and_header(content: bytes, code: str) -> None:
    with pytest.raises(InputError, match=f"^{code}$"):
        validate_submission(content, ["001", "002"])


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@", " =", "\t", "\n", "\r", "'"])
def test_block_csv_injection(prefix: str) -> None:
    identifier = prefix + "private"
    with pytest.raises(InputError, match="^id$"):
        make_submission([identifier], [1.0])
    with pytest.raises(InputError, match="^id$"):
        validate_submission(HEADER + f'"{identifier}",1'.encode(), ["001"])


@pytest.mark.parametrize("risk", [True, False, np.bool_(True), np.nan, np.inf, -np.inf, 10**500])
def test_writer_validates_before_coercion(risk: float) -> None:
    with pytest.raises(InputError, match="^prediction$"):
        make_submission(["001"], [risk])


def test_writer_identifiers_and_lengths() -> None:
    with pytest.raises(InputError, match="^id$"):
        make_submission([], [])
    with pytest.raises(InputError, match="^duplicate$"):
        make_submission(["001", "001"], [0.0, 1.0])
    with pytest.raises(InputError, match="^id_mismatch$"):
        make_submission(["001"], [])
    with pytest.raises(InputError, match="^file_size$"):
        make_submission(["001"] * (MAX_PATIENTS + 1), [])
