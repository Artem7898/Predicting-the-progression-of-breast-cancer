"""Offline CLI tests with disposable inputs and output directories."""

import json
import stat
from hashlib import sha256
from pathlib import Path

import pytest

from bcp.cli import main
from bcp.demo import demo_data
from bcp.storage import local_path, read_local
from bcp.submission import validate_submission

_REPORT = Path("artifacts/report.json")


@pytest.fixture(autouse=True)
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Confine every CLI request and file to the test's working directory."""
    monkeypatch.chdir(tmp_path)


def test_demo(capsys: pytest.CaptureFixture[str]) -> None:
    """Exercise the published four commands and check integrity and permissions."""
    Path("config.yaml").write_text("demo: true\nmodel: ensemble\n")
    assert main(["train", "--config", "config.yaml"]) == 0
    assert main(["evaluate"]) == 0
    assert main(["predict", "--out", "submission.csv"]) == 0
    assert main(["validate", "submission.csv"]) == 0
    output = Path("submission.csv")
    report = json.loads(_REPORT.read_text())
    train, test = demo_data()
    assert report["manifest"] == {
        "train": sha256(train).hexdigest(),
        "test": sha256(test).hexdigest(),
        "submission": sha256(output.read_bytes()).hexdigest(),
    }
    assert {row["model"] for row in report["scores"]} == {"cox", "aft", "ensemble"}
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    assert stat.S_IMODE(_REPORT.stat().st_mode) == 0o600
    assert stat.S_IMODE(_REPORT.parent.stat().st_mode) == 0o700
    assert not Path("data").exists()
    first_id = output.read_text().splitlines()[1].split(",")[0]
    captured = capsys.readouterr()
    assert "STUDYTYPE=1" in captured.out and "STUDYTYPE=2" in captured.out
    assert first_id not in captured.out + captured.err + _REPORT.read_text()


def test_csv_replay() -> None:
    """Changed inputs or mismatched predictions must never produce a new CSV."""
    train, test = demo_data()
    Path("train.csv").write_bytes(train)
    Path("test.csv").write_bytes(test)
    Path("local.yaml").write_text("train: train.csv\ntest: test.csv\nmodel: cox\n")
    assert main(["train", "--config", "local.yaml"]) == 0
    assert main(["predict", "--out", "train.csv"]) == 1
    assert main(["predict", "--out", "test.csv"]) == 1
    assert main(["predict", "--out", "../outside.csv"]) == 1
    assert main(["predict", "--out", "private/run/result.csv"]) == 0
    output = Path("private/run/result.csv")
    assert stat.S_IMODE(output.parent.stat().st_mode) == 0o700
    assert main(["validate", str(output), "--test", "test.csv"]) == 0
    Path("test.csv").write_bytes(test + b"\n")
    assert main(["predict"]) == 1
    Path("test.csv").write_bytes(test)
    report = json.loads(_REPORT.read_text())
    report["risks"][0] += 1.0
    _REPORT.write_text(json.dumps(report))
    assert main(["predict"]) == 1
    assert not Path("submission.csv").exists()


def test_independent_validate(capsys: pytest.CaptureFixture[str]) -> None:
    """Accept a custom reference before training and redact any malformed inputs."""
    Path("test.csv").write_text("USUBJID\n00123\n")
    submission = Path("upload.csv")
    submission.write_text("USUBJID,prediction\n00123,0.1\n")
    validate_submission(submission.read_bytes(), ["00123"])
    validate = ["validate", str(submission), "--test", "test.csv"]
    assert main(validate) == 0
    submission.write_text("USUBJID,prediction\n00123,secret_value\n")
    assert main(validate) == 1
    captured = capsys.readouterr()
    assert "00123" not in captured.out + captured.err
    assert "secret_value" not in captured.out + captured.err


@pytest.mark.parametrize("name", ["../other.csv", "/some.csv", "a/../b.csv", "file.py"])
def test_invalid_path(name: str) -> None:
    """Reject paths outside the workspace and non-CSV formats."""
    with pytest.raises(ValueError):
        local_path(name, ".csv")


def test_links_and_size(tmp_path: Path) -> None:
    """Refuse symlink escapes, oversized files, non-files and missing files."""
    Path("alias").symlink_to(tmp_path.parent, target_is_directory=True)
    with pytest.raises(ValueError):
        local_path("alias/file.csv", ".csv")
    Path("in.csv").write_bytes(b"abcd")
    with pytest.raises(ValueError):
        read_local("in.csv", ".csv", 3)
    assert main(["evaluate"]) == 1
    assert main(["train"]) == 1


@pytest.mark.parametrize(
    "config",
    ["demo: true\nunknown: 2", "demo: true\nmodel: [", "!!python/name:os.remove", "demo: 'true'"],
)
def test_bad_config(config: str) -> None:
    """Fail closed on unknown keys, unsafe YAML tags and invalid field types."""
    Path("config.yaml").write_text(config)
    assert main(["train"]) == 1
    assert not _REPORT.exists()


def test_serve(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only start the app when a valid port was supplied."""
    calls: list[int] = []
    monkeypatch.setattr("bcp.server.serve", calls.append)
    assert main(["serve"]) == 0
    assert main(["serve", "--port", "3001"]) == 0
    assert main(["serve", "--port", "80000"]) == 1
    assert calls == [3000, 3001]
