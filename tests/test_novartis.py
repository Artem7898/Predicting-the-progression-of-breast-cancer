"""Synthetic coverage of the Novartis folder contract and single-study analysis."""

import csv
import io
import json
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from secrets import token_bytes

import numpy as np
import pandas as pd
import pytest
from lifelines.utils import concordance_index  # type: ignore[import-untyped]
from sklearn.model_selection import StratifiedKFold  # type: ignore[import-untyped]

from bcp.analysis import standardize
from bcp.cli import main
from bcp.data import MAX_BYTES, InputError, load_data
from bcp.models import WeibullModel
from bcp.novartis import run_novartis
from bcp.novartis_features import build_cohorts
from bcp.novartis_schema import parse_files
from bcp.novartis_schema import test_ids as reference_ids
from bcp.runs import Run
from bcp.storage import read_local
from bcp.submission import validate_submission

# Derive test headers from the competition dictionary independently of the reader.
_AUX = {
    "VS": "VSTESTDAY,HRTRATE,DIABP,SYSBP,WEIGHT,HEIGHT",
    "ECOG": "ECOGDAY,ECOG",
    "ECG": "ECGDAY,QTCFTIME,QTINTERV,QTINTERCAT,QRSINTERV,PRINTERV,RRINTERV,EGHEARTRAT",
    "QS1": "QSDAY,SCORE1,SCORE2,SCORE3",
    "QS2": "QSDAY,SCORE4,SCORE5",
    "PriorMED": "PTMEDNAM,PTMEDSTARTDAY,PTMEDENDDAY,PTMEDSET,PTMEDBRESP,PTMEDREAS",
    "PriorRAD": "RADIOSTARTDAY,RADIOENDDAY,RADIOSET,RADIOLOC",
    "PriorSUR": "SURGERYDAY,SURGERYRESIDIS",
}


def _patient(uid: str, i: int, trial: bool) -> dict[str, str | int]:
    row: dict[str, str | int] = {
        "USUBJID": uid,
        "STUDYTYPE": 1 if trial else 2,
        "ETHNIC": 97,
        "MENOSTAT": 1 + i % 2,
        "AGEGROUP": 1 + i % 5,
        "STAGEINIT": i % 9,
        "STAGEBSL": 8,
        "STAGEINITDAY": -20 - i,
        "META": 1,
        "LOC": 0,
        "HISTGRAD": 99 if i % 7 == 0 else 1 + i % 4,
        "AEACNRIB": "" if i % 3 == 0 else 1,
        "SAECOUNT": i % 3,
        "CTCCOUNT": 0,
        "MHCOUNT": 0,
        "CMCOUNT": 0,
    }
    for name, maximum in (("METALOC", 6), ("RECSTATUS", 3), ("THERAPY", 4)):
        for number in range(1, maximum + 1):
            row[f"{name}{number}"] = int(number == 1 + i % maximum)
    row["THERAPY5"] = int(trial)
    for name, maximum in (
        ("SAESOC", 17),
        ("SAEHLG", 41),
        ("CTCSOC", 17),
        ("CTCHLG", 25),
        ("MHSOC", 24),
        ("MHHLG", 72),
        ("CMATC", 70),
    ):
        for number in range(1, maximum + 1):
            key = f"{name}_{number}"
            if key not in {"SAEHLG_13", "SAEHLG_22", "CMATC_65"}:
                row[key] = ""
    return row


def sample_files(n_train: int = 30, n_test: int = 6) -> dict[str, bytes]:
    """Build a synthetic 19-file input with leading zeros and reversed template order."""
    files = {}
    for split, n in (("train", n_train), ("test", n_test)):
        aux = {name: [f"USUBJID,{header}"] for name, header in _AUX.items()}
        patients = []
        for i in range(n):
            uid = f"{1 + i + (n_train if split == 'test' else 0):016x}"
            trial = split == "test" and i % 2 == 0
            row = _patient(uid, i, trial)
            if split == "train":
                row.update(PROGRESS=int((11 * i) % 17 > 4), PROGRESSDAY=105 + (i * 71) % 569)
            patients.append(row)
            if i % 5 == 4:  # No longitudinal or prior history for this patient.
                continue
            for day in (99, 0):  # Deliberately reverse chronological order.
                weight = 65 + i % 9 - (day // 99) * (i % 3)
                aux["VS"].append(f"{uid},{day},{70 + i % 8},72,125,{weight},165")
                aux["ECOG"].append(f"{uid},{day},{(i + day) % 4}")
                intervals = "," if trial else "85,154"
                aux["ECG"].append(f"{uid},{day},{398 + i % 17},398,1,{intervals},850,72")
                aux["QS1"].append(f"{uid},{day},80,60,{i % 50}")
                aux["QS2"].append(f"{uid},{day},20,{i % 75}")
            aux["PriorMED"].append(f"{uid},2,-200,-130,1,{i % 4 + 1},2")
            aux["PriorRAD"].append(f"{uid},-64,-24,1,4")
            aux["PriorSUR"].append(f"{uid},-80,{(0, 1, 98, 99)[i % 4]}")
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=list(patients[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(patients)
        files[f"{split}.csv"] = buf.getvalue().encode()
        for name, lines in aux.items():
            files[f"{split}/{name}.csv"] = ("\n".join(lines) + "\n").encode()
        if split == "test":
            template = "".join(f"{p['USUBJID']},0.0\n" for p in reversed(patients))
            files["sample_submission.csv"] = ("USUBJID,prediction\n" + template).encode()
    return files


def _change(raw: bytes, column: str, value: str) -> bytes:
    rows = list(csv.reader(io.StringIO(raw.decode())))
    rows[1][rows[0].index(column)] = value
    return "".join(",".join(row) + "\n" for row in rows).encode()


def test_full_schema_preserves_ids_and_standard_limits() -> None:
    files = sample_files()
    files["test.csv"] = b"\xef\xbb\xbf" + files["test.csv"].replace(b"\n", b"\r\n")
    tables = parse_files(files)
    assert set(tables) == set(files) and len(files) == 19
    assert tables["train.csv"].shape == (30, 295)
    assert tables["test.csv"].shape == (6, 293)
    ids = reference_ids(files["test.csv"])
    assert ids == tables["test.csv"].USUBJID.tolist()
    assert ids == tables["sample_submission.csv"].USUBJID.tolist()[::-1]
    assert all(uid.startswith("00") and len(uid) == 16 for uid in ids)
    assert tables["train.csv"].THERAPY5.sum() == 0
    assert tables["test.csv"].THERAPY5.sum() == 3
    ecg = tables["test/ECG.csv"].set_index("USUBJID")
    assert ecg.loc[[ids[0]], ["QRSINTERV", "PRINTERV"]].isna().all().all()
    with pytest.raises(InputError, match="file_size"):
        load_data(files["train.csv"], files["test.csv"])


@pytest.mark.parametrize(
    ("name", "column", "value"),
    [
        ("train.csv", "STUDYTYPE", "1"),
        ("train.csv", "PROGRESSDAY", "99"),
        ("train.csv", "PROGRESS", "2"),
        ("train.csv", "PROGRESS", ""),
        ("train.csv", "AGEGROUP", "6"),
        ("train.csv", "STAGEBSL", "9"),
        ("train.csv", "RECSTATUS1", "2"),
        ("train.csv", "MHCOUNT", "-1"),
        ("test.csv", "USUBJID", "=1+1"),
        ("test.csv", "USUBJID", "A" * 16),
        ("test.csv", "USUBJID", "a" * 15),
        ("test.csv", "STUDYTYPE", "3"),
        ("train/ECOG.csv", "ECOG", "5"),
        ("test/QS1.csv", "SCORE1", "100.1"),
        ("test/VS.csv", "WEIGHT", "Inf"),
        ("test/PriorSUR.csv", "SURGERYRESIDIS", "2"),
        ("test/PriorRAD.csv", "RADIOLOC", "7"),
        ("test/PriorMED.csv", "PTMEDNAM", "0"),
        ("test/ECG.csv", "QTINTERCAT", "4"),
        ("sample_submission.csv", "prediction", "True"),
        ("sample_submission.csv", "prediction", "NaN"),
    ],
)
def test_invalid_value(name: str, column: str, value: str) -> None:
    files = sample_files()
    files[name] = _change(files[name], column, value)
    with pytest.raises(InputError):
        parse_files(files)


@pytest.mark.parametrize("name", ["train.csv", "test.csv", "sample_submission.csv"])
def test_duplicate_subject(name: str) -> None:
    files = sample_files()
    files[name] += files[name].splitlines()[1] + b"\n"
    with pytest.raises(InputError):
        parse_files(files)


def test_foreign_keys_and_split_isolation() -> None:
    files = sample_files()
    train_id = files["train.csv"].splitlines()[1].split(b",")[0].decode()
    test_id = files["test.csv"].splitlines()[1].split(b",")[0]
    with pytest.raises(InputError, match="^overlap$"):
        parse_files({key: data.replace(test_id, train_id.encode()) for key, data in files.items()})
    for name in ("test/VS.csv", "sample_submission.csv"):
        amended = _change(files[name], "USUBJID", train_id)
        with pytest.raises(InputError) as error:
            parse_files({**files, name: amended})
        assert train_id not in str(error.value)


def test_malformed_folder_and_csv() -> None:
    files = sample_files()
    broken = [
        {"../train.csv": files["train.csv"]},
        {"test.csv": files["test.csv"].replace(b"AGEGROUP", b"PROGRESS")},
        {"test.csv": files["test.csv"].replace(b"AGEGROUP", b"STUDYTYPE")},
        {"train.csv": files["train.csv"].replace(b"SAEHLG_14", b"SAEHLG_13")},
        {"train/ECOG.csv": b"USUBJID,ECOGDAY\n"},
        {"train/ECOG.csv": b"USUBJID,ECOGDAY,ECOG\nmissing,field\n"},
        {"test/QS2.csv": b"\xff"},
        {"test/QS1.csv": b"q" * (MAX_BYTES + 1)},
        {"sample_submission.csv": b"USUBJID,prediction\n"},
    ]
    for change in broken:
        with pytest.raises(InputError):
            parse_files({**files, **change})
    del files["test/ECG.csv"]
    with pytest.raises(InputError):
        parse_files(files)


@pytest.mark.parametrize("end", ["", "100"])
def test_unobserved_prior_outcome_masked(end: str) -> None:
    files = sample_files()
    key = "train/PriorMED.csv"
    files[key] = _change(files[key], "PTMEDENDDAY", end)
    files["train.csv"] = _change(files["train.csv"], "STAGEINITDAY", "100")
    files["train/PriorRAD.csv"] = _change(files["train/PriorRAD.csv"], "RADIOENDDAY", "100")
    tables = parse_files(files)
    assert pd.isna(tables["train/PriorRAD.csv"].iloc[0].RADIOENDDAY)
    first = tables[key].iloc[0]
    assert first.PTMEDSTARTDAY == -200
    assert first[["PTMEDENDDAY", "PTMEDBRESP", "PTMEDREAS"]].isna().all()
    assert tables["train.csv"].iloc[0][["STAGEINITDAY", "STAGEINIT"]].isna().all()


def test_patient_alignment_and_visit_aggregation() -> None:
    files = sample_files()
    # A second, same-day weight is combined before computing changes.
    row = _change(files["train/VS.csv"], "WEIGHT", "67").splitlines()[1]
    files["train/VS.csv"] += row + b"\n"
    tables = parse_files(files)
    train, test, names = build_cohorts(tables)
    assert len(names) == 57 and len(set(names)) == 57
    assert not {
        "USUBJID",
        "STUDYTYPE",
        "PROGRESS",
        "PROGRESSDAY",
        "THERAPY5",
        "QRSINTERV",
        "PRINTERV",
        "ETHNIC",
    }.intersection(names)
    assert test.USUBJID.tolist() == tables["sample_submission.csv"].USUBJID.tolist()
    assert test.iloc[-1].ecog_last == 3 and test.iloc[-1].ecog_delta == 3
    assert train.iloc[0].vs_days == 2
    assert train.iloc[0].weight_relative_change == pytest.approx(1 / 65)
    assert pd.isna(train.iloc[0].HISTGRAD)
    assert pd.isna(train.iloc[2].residual_disease)
    assert train.iloc[3].prior_documented_pd == 1
    assert train.iloc[4].med_courses == 0 and pd.isna(train.iloc[4].bmi)


def test_day99_is_inclusive_and_late_rows_never_change_features() -> None:
    files = sample_files()
    expected = parse_files(files)
    assert set(expected["test/VS.csv"].VSTESTDAY) == {0, 99}
    assert expected["test/PriorSUR.csv"].SURGERYDAY.max() < 0
    amended = files.copy()
    for name, columns in _AUX.items():
        day = next(field for field in columns.split(",") if field.endswith("DAY"))
        for split in ("train", "test"):
            path = f"{split}/{name}.csv"
            row = _change(files[path], day, "100").splitlines()[1]
            amended[path] += row + b"\n"
    for day in ("-1", ""):
        key = "train/VS.csv"
        amended[key] += _change(files[key], "VSTESTDAY", day).splitlines()[1] + b"\n"
    filtered = parse_files(amended)
    for path, frame in expected.items():
        pd.testing.assert_frame_equal(frame, filtered[path])
    assert run_novartis(files)[1] == run_novartis(amended)[1]


def test_sparse_inputs_and_replaced_test_set() -> None:
    small = sample_files()
    larger = sample_files(n_test=17)
    # Even when all auxiliary tables are header-only, retain every patient.
    for files in (small, larger):
        for key in files:
            if "/" in key:
                files[key] = files[key].splitlines()[0] + b"\n"
    report, csv_small = run_novartis(small)
    rerun, csv_large = run_novartis(larger)
    assert report["scores"] == rerun["scores"]
    assert len(csv_large.splitlines()) == 18
    assert csv_large.splitlines()[-6:] == csv_small.splitlines()[1:]


def test_cv_and_export_only_report_the_available_stratum() -> None:
    files = sample_files()
    report, submission = run_novartis(files)
    ids = [line.split(",")[0] for line in files["sample_submission.csv"].decode().splitlines()[1:]]
    validate_submission(submission, ids)
    assert [line.split(",")[0] for line in submission.decode().splitlines()[1:]] == ids
    safe = json.dumps(report, allow_nan=False)
    assert all(uid not in safe for uid in ids)
    info = report["novartis"]
    assert (info["features"], info["folds"], info["files"]) == (57, 5, 19)
    assert (info["study1"], info["study2"]) == (3, 3)
    assert 0 < info["inactive"] < 57
    assert len(report["importance"]) == 57
    assert report["count"] == 30 and len(report["patients"]) == len(ids)
    assert {row["model"] for row in report["scores"]} == {"cox", "aft", "ensemble"}
    for row in report["scores"]:
        assert row["score"] is None and row["c1"] is None and 0 <= row["c2"] <= 1
        assert 0 <= row["c2_low"] <= row["c2_high"] <= 1
    hashes = {name.removesuffix(".csv"): sha256(data).hexdigest() for name, data in files.items()}
    assert report["manifest"] == {**hashes, "submission": sha256(submission).hexdigest()}
    assert report["calibration"]["1"] == []


@pytest.mark.parametrize("n_train", [6, 12])
def test_insufficient_events_or_censoring(n_train: int) -> None:
    with pytest.raises(InputError, match="^novartis_cv$"):
        run_novartis(sample_files(n_train=n_train))


def test_aft_fits_residual_time_and_evaluates_held_out_patients() -> None:
    """Reconstruct five-fold concordance and baseline-relative day 365 predictions."""
    files = sample_files()
    report, _ = run_novartis(files, "aft")
    train, test, names = build_cohorts(parse_files(files))
    x = train[names].to_numpy(float)
    times = train.PROGRESSDAY.to_numpy(float) - 99
    events = train.PROGRESS.to_numpy(float)
    held_out = np.full(len(train), np.nan)
    folds = StratifiedKFold(n_splits=5, shuffle=True, random_state=99)
    for fit, held in folds.split(x, events):
        a, b = standardize(x[fit], x[held])
        estimator = WeibullModel()
        estimator.fit(a.clip(-8, 8), times[fit], events[fit])
        held_out[held] = estimator.predict_risk(b.clip(-8, 8))
    row = next(item for item in report["scores"] if item["model"] == "aft")
    assert row["c2"] == pytest.approx(concordance_index(times, -held_out, events))
    a, b = standardize(x, test[names].to_numpy(float))
    fitted = WeibullModel()
    fitted.fit(a.clip(-8, 8), times, events)
    probs = 1 - fitted.survival(b.clip(-8, 8), np.full(len(test), 365.0 - 99))
    np.testing.assert_allclose(probs, [p["prob"] for p in report["patients"]])
    assert all(p["day"] is None or p["day"] >= 99 for p in report["patients"])


@pytest.mark.parametrize("encrypt", [False, True])
def test_novartis_cli_isolated_from_ordinary_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    encrypt: bool,
) -> None:
    """A versioned competition run must leave the ordinary demo replay intact."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BCP_ARTIFACT_KEY", raising=False)
    if encrypt:
        monkeypatch.setenv("BCP_ARTIFACT_KEY", b64encode(token_bytes(32)).decode())
    Path("config.yaml").write_text("demo: true\n")
    assert main(["train"]) == 0
    assert main(["predict"]) == 0
    original = read_local("submission.csv", ".csv", MAX_BYTES)
    capsys.readouterr()
    folder = Path("data/novartis")
    files = sample_files()
    for name, body in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    command = ["novartis", "--data", str(folder), "--model", "aft"]
    assert main(command) == 0
    result = capsys.readouterr().out
    run = Run.load(Path(result.splitlines()[0]).name)
    assert "C1=n/a" in result and "Score=n/a" in result and "C2=" in result
    assert run.export_model == "aft" and len(run.hashes) == 20
    assert run.config["folds"] == 5
    report = json.loads(run.read("report.json"))
    assert "patients" not in report and "curves" not in report
    html = run.read("report.html").decode()
    assert "Novartis" in html and "95% CI" in html and "C₁ и общий Score недоступны" in html
    assert "of three folds" not in html and "after day 99" in html and "ecog_delta" in html
    export = run.path("submission.csv")
    assert main(["validate", export, "--test", str(folder / "test.csv")]) == 0
    assert Path(export).exists() != encrypt
    assert Path(export + ".enc").exists() == encrypt
    ids = reference_ids(files["test.csv"])
    validate_submission(run.read("submission.csv"), ids)
    assert all(uid not in result + html + str(report) for uid in ids)
    assert main(["predict"]) == 0
    assert read_local("submission.csv", ".csv", MAX_BYTES) == original
    assert main(["novartis", "--data", "../private"]) == 1
    assert main(["novartis", "--data", "missing"]) == 1


def test_standard_validation_retains_its_size_errors() -> None:
    """The wide test format must never relax limits for a noncompetition input."""
    from bcp.submission import reference_ids as reference

    for contents in (b"USUBJID\n" + b"x\n" * 10001, b"x," * 69, b"z" * (MAX_BYTES + 1)):
        with pytest.raises(InputError, match="^file_size$"):
            reference(contents)


def test_trial_codes_are_diagnostic_only() -> None:
    """Test-only aliases and trial-specific missingness cannot enter the risk model."""
    files = sample_files()
    before, predictions = run_novartis(files)
    assert before["novartis"]["trial_codes"] == 1
    files["test.csv"] = _change(files["test.csv"], "SAEHLG_1", "1")
    files["test/ECG.csv"] = _change(files["test/ECG.csv"], "PRINTERV", "200")
    after, second = run_novartis(files)
    assert after["novartis"]["trial_codes"] == 2
    assert before["scores"] == after["scores"]
    assert predictions == second
