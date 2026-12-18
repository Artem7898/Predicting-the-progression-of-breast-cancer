"""Verify that optional test outcomes cannot affect any forecast."""

import pytest

from bcp.data import InputError, _cohort, load_data
from bcp.data import test_eligibility as eligibility
from bcp.demo import demo_data
from bcp.pipeline import Pipeline


def test_day_99_boundary_and_missing_followup() -> None:
    raw = (
        b"USUBJID,PROGRESSDAY,PROGRESS\nT01,98.9,1\nT02,91,0\nT03,8,\nT04,99,1\nT05,121,0\nT06,,\n"
    )
    assert eligibility(raw) == {"early": 3, "events": 1, "censored": 1, "unknown": 1, "missing": 1}
    assert eligibility(b"USUBJID,PROGRESSDAY\nT1,85\nT2,99\nT3,\n") == {
        "early": 1,
        "events": 0,
        "censored": 0,
        "unknown": 1,
        "missing": 1,
    }
    assert eligibility(b"USUBJID,AGE\nT1,55") is None


def test_optional_outcomes_are_warning_only() -> None:
    train, test = demo_data()
    header, *rows = test.splitlines()
    sample = b"\n".join([header, *rows[:3]])
    observed = b"\n".join(
        [
            header + b",PROGRESS,PROGRESSDAY",
            rows[0] + b",1,25",
            rows[1] + b",0,45",
            rows[2] + b",,",
        ]
    )
    frame, names = _cohort(observed, training=False)
    assert not {"PROGRESS", "PROGRESSDAY"}.intersection(frame.columns)
    assert list(frame.columns) == ["USUBJID", "STUDYTYPE", *names]
    report, submission = Pipeline().run(train, observed)
    base, plain = Pipeline().run(train, sample)
    assert report["eligibility"] == {
        "early": 2,
        "events": 1,
        "censored": 1,
        "unknown": 0,
        "missing": 1,
    }
    assert base["eligibility"] is None
    assert report["patients"] == base["patients"]
    assert len(report["patients"]) == 3
    assert report["scores"] == base["scores"]
    assert plain == submission


@pytest.mark.parametrize("tail", [b"True,55", b"2,65", b"1,-5", b",NaN", b"1,Inf"])
def test_reject_bad_followup(tail: bytes) -> None:
    raw = b"USUBJID,STUDYTYPE,AGE,PROGRESS,PROGRESSDAY\nT1,1,41," + tail
    with pytest.raises(InputError, match="^values$"):
        eligibility(raw)
    with pytest.raises(InputError, match="^values$"):
        _cohort(raw, training=False)


def test_status_requires_followup_column() -> None:
    raw = b"USUBJID,STUDYTYPE,AGE,PROGRESS\nT1,1,41,0"
    with pytest.raises(InputError, match="^schema$"):
        eligibility(raw)
    with pytest.raises(InputError, match="^schema$"):
        load_data(demo_data()[0], raw)
