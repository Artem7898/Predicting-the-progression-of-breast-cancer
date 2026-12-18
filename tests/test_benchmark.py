"""Offline regression tests for nested validation, leakage and aggregate reports."""

import json
from hashlib import sha256
from pathlib import Path

import numpy as np
import pytest

from bcp.benchmark import holdouts, summarize
from bcp.cli import main
from bcp.cohorts import PUBLIC_SHA, public_cohorts, training_cohort
from bcp.data import test_ids as ids
from bcp.demo import demo_data
from bcp.submission import validate_submission
from bcp.validation import Design, validate


def test_permuted_outcomes_are_uninformative() -> None:
    """Preserve censoring and strata while destroying the features' association."""
    data = training_cohort(demo_data()[0])
    design = Design(3, 2, models=("cox",), bootstrap=60)
    rng = np.random.default_rng(15781)
    frame = data.frame
    outcomes = ["PROGRESSDAY", "PROGRESS"]
    real = summarize(data, design, list(validate(data, design)))
    assert real["models"]["cox"]["means"]["score"] > 0.68
    scores = []
    for _ in range(4):
        for group in (1, 2):
            idx = frame.index[frame.STUDYTYPE == group]
            frame.loc[idx, outcomes] = frame.loc[rng.permutation(idx), outcomes].to_numpy()
        folds = list(validate(data, design))
        result = summarize(data, design, folds)
        scores.append(list(result["models"]["cox"]["means"].values()))
    assert np.all(np.abs(np.mean(scores, axis=0) - 0.5) < 0.035)
    with pytest.raises(ValueError, match="overlapping"):
        summarize(data, design, folds[1:] + [folds[1]])


def test_calendar_and_study_holdouts() -> None:
    """Calendar validation cannot see outcomes after the training cutoff."""
    rows = b"USUBJID,STUDYTYPE,PROGRESSDAY,PROGRESS,ENTRY_YEAR,AGE\n"
    rows += b"p1,1,1000,1,2018,40\np2,2,365,1,2019,41\np3,1,150,0,2020,44"
    data = training_cohort(rows)
    assert data.features == ["AGE"]
    assert "USUBJID" not in data.frame
    forward, backward, calendar = list(holdouts(data.frame, 2020))
    for _, train, held in (forward, backward):
        assert set(train.STUDYTYPE).isdisjoint(held.STUDYTYPE)
        assert set(train.index).isdisjoint(held.index)
    _, training, test = calendar
    assert training.PROGRESSDAY.tolist() == [365]
    assert training.PROGRESS.tolist() == [0]
    assert test.ENTRY_YEAR.tolist() == [2020]
    assert data.frame.PROGRESS.tolist() == [1, 1, 0]
    with pytest.raises(ValueError):
        list(holdouts(data.frame, 2000))
    with pytest.raises(ValueError):
        training_cohort(rows.replace(b"2018", b"1e10"))


def test_competition_export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A CLI study with a real model fit on a small synthetic dataset."""
    monkeypatch.chdir(tmp_path)
    train, test = demo_data()
    train = b"\n".join(train.splitlines()[:161])
    Path("train.csv").write_bytes(train)
    Path("test.csv").write_bytes(test)
    args = [
        "benchmark",
        "--train",
        "train.csv",
        "--test",
        "test.csv",
        "--export-model",
        "xgb",
        "--folds",
        "2",
        "--repeats",
        "1",
        "--bootstrap",
        "50",
        "--imputation",
        "knn",
    ]
    assert main(args) == 0
    result = json.loads(Path("artifacts/benchmark.json").read_text())
    assert len(result["models"]) == 10
    for model, entry in result["models"].items():
        for metric in ("c1", "c2", "score"):
            assert 0 <= entry["within_fold_means"][metric] <= 1
            lower, upper = entry["ci95"][metric]
            assert 0 <= lower <= upper <= 1
        assert len(result["folds"][0]["tuning"][model]["inner_scores"]) == 2
        assert "selected" in result["folds"][1]["tuning"][model]
    assert set(result["holdouts"]) == {"1_to_2", "2_to_1"}
    assert ids(test)[0] not in json.dumps(result)
    manifest = json.loads(Path("artifacts/benchmark-manifest.json").read_text())
    for ext in ("svg", "json", "html"):
        assert manifest[ext] == sha256(Path("artifacts/benchmark." + ext).read_bytes()).hexdigest()
    csv = Path("artifacts/benchmark.csv").read_bytes()
    assert result["export"]["submission_sha256"] == sha256(csv).hexdigest()
    validate_submission(csv, ids(test))
    Path("test.csv").write_bytes(test.replace(ids(test)[0].encode(), ids(train)[0].encode()))
    assert main(args) == 1
    assert main(args[:5]) == 1
    assert main(args + ["--cutoff-year", "2000"]) == 1


def test_pinned_public_sources(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify the conservative rule using fixtures, with no real records in tests."""
    monkeypatch.chdir(tmp_path)
    prefix = "pid,age,meno,size,grade,nodes,pgr,er,"
    trial = prefix + "rfstime,status\n1,54,1,22,2,1,2,1,100,1"
    registry = prefix + "year,rtime,recur,dtime,death\n1,64,1,20-50,2,1,2,1,1988,200,0,300,1"
    for name, blob in (("gbsg", trial), ("rotterdam", registry)):
        Path(name + ".csv").write_text(blob)
        monkeypatch.setitem(PUBLIC_SHA, name, sha256(blob.encode()).hexdigest())
    frame = public_cohorts(".").frame
    assert frame.PROGRESSDAY.tolist() == [100, 200]
    assert frame.PROGRESS.tolist() == [1, 0]
    assert frame.SIZECLASS_D0.tolist() == [1, 1]
    Path("gbsg.csv").write_text("edited")
    with pytest.raises(ValueError, match="checksum"):
        public_cohorts(".")


def test_validation_guards() -> None:
    """Reject invalid fold counts, study partitions and worker counts."""
    with pytest.raises(ValueError):
        Design(folds=1)
    tiny = training_cohort(b"\n".join(demo_data()[0].splitlines()[:5]))
    with pytest.raises(ValueError):
        list(validate(tiny, Design()))
    with pytest.raises(ValueError):
        list(validate(tiny, Design(), 0))


def test_follow_up_cannot_determine_visit_availability() -> None:
    """A blank cell after progression or censoring can leak the target."""
    header = b"USUBJID,STUDYTYPE,PROGRESSDAY,PROGRESS,AGE,SIZE_D90,LDH_D100\n"
    rows = b"p1,1,200,1,54,7,\np2,2,90,0,40,,\n"
    with pytest.raises(ValueError, match="last predictor day"):
        training_cohort(header + rows)
    with pytest.raises(ValueError, match="last predictor day"):
        training_cohort(header + rows.replace(b",90,0", b",40,1"))
    valid = rows.replace(b",90,0", b",91,0")
    assert training_cohort(header + valid).features == ["AGE", "SIZE_D90"]
    with pytest.raises(ValueError, match="Empty predictor"):
        training_cohort(header + valid.replace(b",7,", b",,"))


def test_year_is_not_counted_as_a_predictor() -> None:
    """The optional split column leaves room for 64 predictors."""
    names = ",".join(f"MARKER{i}_D0" for i in range(64))
    header = f"USUBJID,STUDYTYPE,PROGRESSDAY,PROGRESS,ENTRY_YEAR,{names}\n"
    data = (header + "p1,1,100,1,1982" + ",2" * 64).encode()
    assert len(training_cohort(data).features) == 64
    assert len(ids(data)) == 1


def test_calendar_weights_destination_strata_equally() -> None:
    """Cross-study pairs must not change a two-stratum calendar score."""
    from bcp.benchmark import transfer

    cohort = training_cohort(demo_data()[0])
    cohort.frame["ENTRY_YEAR"] = np.where(cohort.frame.index < 800, 1980, 1990)
    result = transfer(cohort, Design(models=("cox",)), 1990)
    assert set(result["1_to_2"]["models"]["cox"]["c_by_study"]) == {"2"}
    calendar = result["calendar"]["models"]["cox"]
    groups = calendar["c_by_study"]
    assert set(groups) == {"1", "2"}
    assert calendar["c"] == pytest.approx((groups["1"] + groups["2"]) / 2)
