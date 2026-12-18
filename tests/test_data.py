"""CSV schema, patient isolation and day 99 boundary checks."""

import numpy as np
import pandas as pd
import pytest

from bcp.data import MAX_BYTES, MAX_PATIENTS, InputError, load_data
from bcp.data import test_ids as reference_ids

TRAIN = b"USUBJID,STUDYTYPE,PROGRESSDAY,PROGRESS,AGE\n001,1,120.5,0,33\n"
TEST = b"USUBJID,STUDYTYPE,AGE\n002,2,48\n"


def test_cutoff_and_feature_order() -> None:
    train = (
        b"USUBJID,STUDYTYPE,PROGRESSDAY,PROGRESS,AGE,LDH_D00,ALT_D99,ALT_D100\n"
        b"01,1,125,1,51,10,99,999\n"
        b"02,2,160,0,,15,11,not_a_number\n"
    )
    sample = b"USUBJID,STUDYTYPE,ALT_D99,LDH_D00,AGE,X_D101\n003,2,11,,49,888\n"
    observed, unseen, features = load_data(train, sample)
    assert features == ["AGE", "LDH_D00", "ALT_D99"]
    assert list(unseen.columns) == ["USUBJID", "STUDYTYPE", *features]
    assert list(observed.columns) == ["USUBJID", "STUDYTYPE", "PROGRESS", "PROGRESSDAY", *features]
    assert observed.USUBJID.tolist() == ["01", "02"]
    assert observed.ALT_D99.tolist() == [99, 11]
    assert np.isnan(observed.AGE.iloc[1]) and np.isnan(unseen.LDH_D00.iloc[0])
    # Even changing all observations outside the window has no effect.
    changed_train, changed_test, changed_features = load_data(
        train.replace(b"999", b"0").replace(b"not_a_number", b"99"),
        sample.replace(b"888", b"0"),
    )
    pd.testing.assert_frame_equal(observed, changed_train)
    pd.testing.assert_frame_equal(unseen, changed_test)
    assert features == changed_features


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (b"\xff", "csv"),
        (b"", "schema"),
        (b"ID\n001", "schema"),
        (b"USUBJID\n", "csv"),
        (b"USUBJID,USUBJID\n001,002", "schema"),
        (b"USUBJID,\n001,002", "schema"),
        (b"USUBJID\n001,002", "csv"),
        (b'USUBJID\n"open', "csv"),
        (b"USUBJID\n001\n001", "duplicate"),
        (b"USUBJID\n=hidden", "id"),
        (b"z" * (MAX_BYTES + 1), "file_size"),
        (b"USUBJID\n" + b"x\n" * (MAX_PATIENTS + 1), "file_size"),
        (b"x," * 69, "file_size"),
    ],
)
def test_invalid_csv(content: bytes, code: str) -> None:
    with pytest.raises(InputError, match=f"^{code}$"):
        reference_ids(content)


def test_reference_csv_preserves_zeros_and_ignores_non_id_fields() -> None:
    assert reference_ids(b'\xef\xbb\xbfVALUE,USUBJID\r\n"x,y",001\r\n,00001') == ["001", "00001"]


@pytest.mark.parametrize(
    ("train", "sample", "code"),
    [
        (TRAIN, TEST.replace(b"002", b"001"), "overlap"),
        (TRAIN, TEST.replace(b"AGE", b"LDH"), "features"),
        (TRAIN, TEST.replace(b"AGE", b"LDH_D100"), "features"),
        (TRAIN.replace(b"33", b""), TEST, "features"),
        (TRAIN, TEST.replace(b"AGE", b"OUTCOME"), "schema"),
        (TRAIN, TEST.replace(b"AGE", b"PROGRESS"), "schema"),
        (TRAIN, TEST.replace(b"AGE", b"PROGRESSDAY_D20"), "schema"),
        (TRAIN, TEST.replace(b"AGE", b"LDH_D101_D0"), "schema"),
        (TRAIN, TEST.replace(b"AGE", b"USUBJID_D5"), "schema"),
        (TRAIN.replace(b"PROGRESSDAY", b"BAD"), TEST, "schema"),
        (TRAIN.replace(b"120.5", b"-1"), TEST, "values"),
        (TRAIN.replace(b"120.5", b"Inf"), TEST, "values"),
        (TRAIN.replace(b",0,", b",2,"), TEST, "values"),
        (TRAIN.replace(b",1,", b",3,"), TEST, "values"),
        (TRAIN, TEST.replace(b"48", b"NaN"), "values"),
        (TRAIN, TEST.replace(b"48", b"True"), "values"),
    ],
)
def test_schema_failures(train: bytes, sample: bytes, code: str) -> None:
    with pytest.raises(InputError, match=f"^{code}$"):
        load_data(train, sample)


def test_feature_limit() -> None:
    fields = "".join(f",VALUE{i}_D1" for i in range(65))
    oversized = f"USUBJID,STUDYTYPE{fields}\n002,1{',0' * 65}"
    with pytest.raises(InputError, match="^file_size$"):
        load_data(TRAIN, oversized.encode())


@pytest.mark.parametrize("event", [0, 1])
@pytest.mark.parametrize("day", [38, 99])
def test_post_outcome_measurement(event: int, day: int) -> None:
    """Reject same-day and post-outcome measurements even inside the 99-day limit."""
    train = f"USUBJID,STUDYTYPE,PROGRESSDAY,PROGRESS,LDH_D{day}\n01,1,38,{event},220"
    test = f"USUBJID,STUDYTYPE,LDH_D{day}\n02,2,260"
    with pytest.raises(InputError, match="^post_outcome$"):
        load_data(train.encode(), test.encode())
