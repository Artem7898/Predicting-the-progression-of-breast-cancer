"""Real model runs, deterministic queue barriers and private history regressions."""

import json
import secrets
import time
from base64 import b64encode
from pathlib import Path
from threading import Event
from typing import Any

import pytest

from bcp import benchmark
from bcp.auth import Access, AccountError
from bcp.cli import main
from bcp.data import InputError
from bcp.demo import demo_data
from bcp.jobs import Choice, RunQueue
from bcp.runs import Run, history
from bcp.storage import write_local
from bcp.submission import validate_submission


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BCP_ARTIFACT_KEY", raising=False)
    monkeypatch.delenv("BCP_SESSION_TOKEN", raising=False)


def small() -> tuple[bytes, bytes]:
    train, test = demo_data()
    return b"\n".join(train.splitlines()[:161]), b"\n".join(test.splitlines()[:12])


def finished(key: str) -> Run:
    limit = time.monotonic() + 30
    while time.monotonic() < limit:
        run = Run.load(key)
        if run.status not in ("queued", "running"):
            return run
        time.sleep(0.02)
    pytest.fail("Job did not finish")


def test_encrypted_restart_and_deletion(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reopening the queue must never mix real runs, guest runs or recreated accounts."""
    monkeypatch.setenv("BCP_ARTIFACT_KEY", b64encode(secrets.token_bytes(32)).decode())
    queue = RunQueue()
    access = Access(on_delete=queue.forget)
    identity = json.dumps({"username": "lab", "password": secrets.token_urlsafe()}).encode()
    _, cookie = access.handle("register", "", identity)
    assert cookie
    owner = str(access.handle("authorize", cookie)[0]["owner"])
    assert "owner" not in access.handle("session", cookie)[0]
    train, test = small()
    try:
        key = queue.submit(owner, train, test, '{"model":"xgb","folds":2,"masked":false}')
        run = finished(key)
        assert run.status == "completed" and run.done == 2
        assert queue.listing("guest")["runs"] == []
        assert queue.listing(owner)["encrypted"]
        assert not list(Path("artifacts").rglob("*.csv"))
        assert not list(Path("artifacts/runs").rglob("*.json"))
        with pytest.raises(AccountError, match="run_missing"):
            queue.download("guest", Choice(id=key, kind="csv"))
        full, _, _ = queue.download(owner, Choice(id=key, kind="csv"))
        masked, _, _ = queue.download(owner, Choice(id=key, kind="masked"))
        assert full != masked and b"row-00001" in masked
        assert b"OncoLens" in queue.download(owner, Choice(id=key, kind="html"))[0]
        assert "xgb" in json.loads(queue.download(owner, Choice(id=key, kind="json"))[0])["models"]
    finally:
        queue.close()
    reopened = RunQueue()
    try:
        assert reopened.listing(owner)["runs"][0]["id"] == key
        access.handle("clear", cookie)
        assert reopened.listing(owner)["runs"]
        monkeypatch.delenv("BCP_ARTIFACT_KEY")
        assert not reopened.listing(owner)["runs"]
        access.handle("delete", cookie, identity)
        assert not Path(run.path("status.json.enc")).parent.exists()
        _, fresh = access.handle("register", "", identity)
        assert fresh and access.handle("authorize", fresh)[0]["owner"] != owner
    finally:
        reopened.close()


def test_cancel_queued_and_running(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stop just after a completed fold without timing assumptions."""
    first_done, release = Event(), Event()
    original = benchmark.validate

    def gated(*args: Any) -> Any:
        folds = original(*args)
        yield next(folds)
        first_done.set()
        if not release.wait(15):
            raise TimeoutError()
        yield from folds

    monkeypatch.setattr(benchmark, "validate", gated)
    queue = RunQueue()
    opts = '{"model":"elastic","folds":3}'
    try:
        first = queue.submit("owner", *small(), opts)
        assert first_done.wait(15)
        partial = Choice(id=first, kind="json")
        body, _, name = queue.download("owner", partial)
        assert name == "checkpoint.json" and len(json.loads(body)["completed_folds"]) == 1
        with pytest.raises(AccountError, match="run_unavailable"):
            queue.download("owner", Choice(id=first, kind="html"))
        others = [queue.submit("other", *small(), opts) for _ in range(3)]
        with pytest.raises(AccountError, match="queue_full"):
            queue.submit("owner", *small(), opts)
        with pytest.raises(AccountError, match="run_missing"):
            queue.cancel("other", first)
        queue.cancel("other", others[0])
        assert Run.load(others[0]).status == "cancelled"
        queue.forget("other")
        assert not queue.listing("other")["runs"]
        queue.cancel("owner", first)
        release.set()
        assert finished(first).status == "cancelled"
        assert json.loads(queue.download("owner", partial)[0])["partial"]
    finally:
        release.set()
        queue.close()


def test_error_isolation_and_masked_only(monkeypatch: pytest.MonkeyPatch) -> None:
    queue = RunQueue()
    try:
        train, test = small()
        with pytest.raises(InputError, match="features"):
            queue.submit("owner", train, test.replace(b"AGE", b"BMI"), "{}")
        key = queue.submit("owner", train, test, '{"model":"rsf","folds":2}')
        assert finished(key).status == "completed"
        assert b"row-00001" in queue.download("owner", Choice(id=key, kind="masked"))[0]
        with pytest.raises(AccountError, match="run_unavailable"):
            queue.download("owner", Choice(id=key, kind="csv"))
        run = Run.load(key)
        Path(run.path("benchmark.csv")).write_bytes(b"tampered")
        with pytest.raises(ValueError, match="mismatch"):
            queue.download("owner", Choice(id=key, kind="masked"))
        with pytest.raises(ValueError, match="Modified"):
            queue.forget("owner")
        with pytest.raises(AccountError, match="run_missing"):
            queue.download("owner", Choice(id=key[:-8] + "deadc0de", kind="json"))

        def fail(*args: Any) -> Any:
            raise ValueError("private model exception")

        monkeypatch.setattr(benchmark, "validate", fail)
        failed = queue.submit("owner", train, test, "{}")
        assert finished(failed).status == "failed"
        assert "private model exception" not in str(queue.listing("owner"))
        orphan = Run.load(failed)
        orphan.status = "running"
        orphan.save()
        assert queue.listing("owner")["runs"][0]["status"] == "cancelled"
    finally:
        queue.close()


def test_versioned_cli_and_explicit_clean_up(capsys: pytest.CaptureFixture[str]) -> None:
    train, test = small()
    Path("train.csv").write_bytes(train)
    Path("test.csv").write_bytes(test)
    Path("run.yaml").write_text("train: train.csv\ntest: test.csv\n")
    assert main(["train", "--config", "run.yaml"]) == 0
    first = next(history())
    assert b"OncoLens" in first.read("report.html")
    assert main(["train", "--config", "run.yaml"]) == 0
    second = next(history())
    assert first.id != second.id and first.read("report.json") == second.read("report.json")
    assert main(["compare", first.id, second.id]) == 0
    assert main(["compare", "../", second.id]) == 1
    assert main(["sanity", "--demo"]) == 0
    output = capsys.readouterr().out
    assert "Score=0.506756" in output and "Removed features" in output
    assert main(["predict"]) == 0
    validate_submission(
        Path("submission.csv").read_bytes(),
        [row.split(",")[0] for row in test.decode().splitlines()[1:]],
    )
    assert main(["wipe"]) == 0 and Path("submission.csv").exists()
    assert main(["wipe", "--confirm"]) == 0
    assert not list(history()) and not Path("submission.csv").exists()
    assert Path("test.csv").read_bytes() == test


def test_decrypt_command(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BCP_ARTIFACT_KEY", b64encode(secrets.token_bytes(32)).decode())
    write_local("outputs/result.csv", ".csv", b"private")
    args = ["decrypt", "outputs/result.csv.enc", "--out", "new.csv"]
    assert main(args) == 0 and Path("new.csv").read_bytes() == b"private"
    assert main(args) == 1
