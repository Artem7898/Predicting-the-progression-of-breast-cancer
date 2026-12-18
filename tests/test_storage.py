"""Check private exports on disposable files using disposable keys."""

import os
import stat
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from secrets import token_bytes

import pytest

from bcp.storage import (
    directory,
    encryption_enabled,
    exists_local,
    export_plaintext,
    read_local,
    write_local,
)
from bcp.wipe import wipe, wipe_run

_KEY = "BCP_ARTIFACT_KEY"
_RUN = "20261218T154630123456Z-abcdef12"


@pytest.fixture(autouse=True)
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests independent of previously configured keys and app outputs."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(_KEY, raising=False)


def _key() -> str:
    return b64encode(token_bytes(32)).decode("ascii")


@pytest.mark.parametrize("extension", [".json", ".csv", ".html", ".svg"])
def test_authenticated_outputs(extension: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A new nonce protects each write and authentication binds path and bytes."""
    monkeypatch.setenv(_KEY, _key())
    assert encryption_enabled()
    name = f"artifacts/runs/{_RUN}/report" + extension
    path = Path(name + ".enc")
    payload = b"synthetic output"
    assert not exists_local(name, extension)
    write_local(name, extension, payload)
    first = path.read_bytes()
    assert payload not in first and not Path(name).exists()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert exists_local(name, extension)
    write_local(name, extension, payload)
    assert path.read_bytes() != first
    assert read_local(name, extension, len(payload)) == payload
    with pytest.raises(ValueError):
        read_local(name, extension, len(payload) - 1)
    second = "outputs/moved" + extension
    write_local(second, extension, b"other")
    Path(second + ".enc").write_bytes(first)
    with pytest.raises(ValueError):
        read_local(second, extension, 32)
    path.write_bytes(first[:-1] + bytes([first[-1] ^ 1]))
    with pytest.raises(ValueError):
        read_local(name, extension, 32)
    path.write_bytes(b"incomplete")
    with pytest.raises(ValueError):
        read_local(name, extension, 32)


@pytest.mark.parametrize("bad", ["", "?", "AA=="])
def test_invalid_key_fails_closed(bad: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Never silently output plaintext on a key configuration error."""
    monkeypatch.setenv(_KEY, bad)
    with pytest.raises(ValueError, match="Invalid artifact key"):
        write_local("submission.csv", ".csv", b"data")
    assert not list(Path().iterdir())


def test_lost_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Do not leak plaintext or accidentally downgrade encrypted output."""
    name = "submission.csv"
    monkeypatch.setenv(_KEY, _key())
    write_local(name, ".csv", b"data")
    monkeypatch.setenv(_KEY, _key())
    with pytest.raises(ValueError):
        read_local(name, ".csv", 32)
    original = Path(name + ".enc").read_bytes()
    with pytest.raises(ValueError, match="authentication"):
        write_local(name, ".csv", b"replacement")
    assert Path(name + ".enc").read_bytes() == original
    monkeypatch.delenv(_KEY)
    assert not encryption_enabled()
    with pytest.raises(ValueError):
        read_local(name, ".csv", 32)
    with pytest.raises(ValueError):
        export_plaintext(name, "new.csv")
    with pytest.raises(ValueError):
        write_local(name, ".csv", b"oops")
    assert not Path(name).exists() and not Path("new.csv").exists()
    assert wipe(confirm=True) == ["submission.csv.enc"]


def test_explicit_export(monkeypatch: pytest.MonkeyPatch) -> None:
    """Leave the encrypted source intact and only publish a new, private copy."""
    source = "artifacts/benchmark.csv"
    destination = Path("outputs/copy.csv")
    monkeypatch.setenv(_KEY, _key())
    write_local(source, ".csv", b"results")
    export_plaintext(source + ".enc", str(destination))
    assert destination.read_bytes() == b"results"
    assert stat.S_IMODE(destination.stat().st_mode) == 0o600
    assert read_local(source, ".csv", 32) == b"results"
    destination.write_bytes(b"changed")
    with pytest.raises(FileExistsError):
        export_plaintext(source, str(destination))
    assert destination.read_bytes() == b"changed"
    for invalid in ("../escape.csv", "data/train.csv", "copy.py", ".git/file.csv"):
        with pytest.raises(ValueError):
            export_plaintext(source, invalid)
    with pytest.raises(ValueError):
        export_plaintext("source.py", "copy.py")


def test_wipe_scope() -> None:
    """Keep unregistered files and skip edited, relinked or untracked outputs."""
    Path("artifacts").mkdir()
    account = Path("artifacts/web-account.json")
    account.write_bytes(b"protected")
    foreign = Path("artifacts/personal.json")
    foreign.write_bytes(b"foreign")
    with pytest.raises(FileExistsError):
        write_local(str(foreign), ".json", b"oops")
    with pytest.raises(ValueError):
        write_local(str(account), ".json", b"oops")
    write_local("submission.csv", ".csv", b"output")
    write_local("other.csv", ".csv", b"custom")
    write_local("outputs/report.html", ".html", b"generated")
    write_local("artifacts/report.json", ".json", b"original")
    modified = Path("artifacts/report.json")
    modified.write_bytes(b"modified")
    with pytest.raises(FileExistsError):
        write_local(str(modified), ".json", b"replacement")
    expected = ["outputs/report.html", "submission.csv"]
    assert wipe() == expected
    assert all(Path(path).is_file() for path in expected)
    assert wipe(confirm=True) == expected
    assert not Path("outputs").exists() and not Path("submission.csv").exists()
    assert wipe() == []
    assert modified.read_bytes() == b"modified"
    assert Path("other.csv").read_bytes() == b"custom"
    assert foreign.read_bytes() == b"foreign" and account.read_bytes() == b"protected"


def test_wipe_run() -> None:
    """Clean up only the requested run and skip arbitrary path syntax."""
    run = Path("artifacts/runs") / _RUN
    second = run.with_name(_RUN[:-1] + "3")
    for folder in (run, second):
        write_local(str(folder / "checkpoint.json"), ".json", b"{}")
    with pytest.raises(ValueError):
        wipe_run("../other")
    wipe_run(_RUN)
    assert not run.exists() and (second / "checkpoint.json").exists()
    assert wipe(confirm=True) == [str(second / "checkpoint.json")]
    assert not Path("artifacts").exists()
    wipe_run(_RUN)


def test_links_and_missing_output() -> None:
    """A substituted link or directory must not redirect an operation."""
    victim = Path("data")
    victim.mkdir()
    reference = victim / "example.csv"
    reference.write_bytes(b"private")
    Path("outputs").symlink_to(victim, target_is_directory=True)
    with pytest.raises(ValueError):
        write_local("outputs/example.csv", ".csv", b"new")
    with pytest.raises(ValueError):
        with directory(Path("..")):
            pytest.fail("Unexpected directory")
    with pytest.raises(ValueError):
        read_local("unknown.csv", ".csv", 16)
    path = Path("artifacts/example.csv")
    write_local(str(path), ".csv", b"original")
    os.link(path, Path("extra.csv"))
    with pytest.raises(ValueError):
        write_local(str(path), ".csv", b"modified")
    assert wipe(confirm=True) == []
    path.unlink()
    write_local(str(path), ".csv", b"new")
    assert read_local(str(path), ".csv", 16) == b"new"
    path.unlink()
    path.symlink_to(reference.resolve())
    assert wipe(confirm=True) == []
    assert reference.read_bytes() == b"private" and path.is_symlink()


def test_concurrent_publish() -> None:
    """The final payload and its ownership record must describe the same writer."""
    name = "artifacts/report.json"
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda i: write_local(name, ".json", str(i).encode()), range(12)))
    assert int(read_local(name, ".json", 16)) in range(12)
    assert wipe(confirm=True) == [name]


@pytest.mark.parametrize(
    "name",
    [
        "artifacts/public.html",
        "artifacts/benchmark-manifest.json",
        "artifacts/OncoLens-demo.html",
        "artifacts/report.json",
        "outputs/result.csv",
        "submission.csv",
    ],
)
def test_legacy_replacement(name: str) -> None:
    """A legacy file is ineligible for deletion until explicitly regenerated."""
    path = Path(name)
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b"legacy")
    assert wipe(confirm=True) == []
    write_local(name, path.suffix, b"updated")
    assert path.read_bytes() == b"updated"
    assert wipe(confirm=True) == [name]
