"""Exercise the offline app through real loopback requests and synthetic CSVs."""

import json
from collections.abc import Iterator
from hashlib import sha256
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

import pytest

from bcp.data import MAX_BYTES
from bcp.demo import demo_data
from bcp.server import LocalServer, serve
from bcp.submission import validate_submission


@pytest.fixture
def port() -> Iterator[int]:
    """Use a fresh OS-assigned port, with deterministic cleanup after each test."""
    with LocalServer(0) as server:
        worker = Thread(target=server.serve_forever, args=(0.01,))
        worker.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            worker.join()


def _request(
    port: int,
    path: str,
    expected: int = 200,
    files: tuple[bytes, bytes] | None = None,
    **headers: str,
) -> bytes:
    connection = HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        if files is None:
            connection.request("GET", path, headers=headers)
        else:
            headers.setdefault("X-OncoLens", "1")
            headers.setdefault("X-First-Bytes", str(len(files[0])))
            connection.request("POST", path, b"".join(files), headers)
        with connection.getresponse() as response:
            assert response.status == expected
            assert response.headers["Cache-Control"] == "no-store"
            assert response.headers["Referrer-Policy"] == "no-referrer"
            assert response.headers["Cross-Origin-Resource-Policy"] == "same-origin"
            assert "connect-src 'self'" in response.headers["Content-Security-Policy"]
            content = response.read()
            assert int(response.headers["Content-Length"]) == len(content)
            return content
    finally:
        connection.close()


def test_assets_and_origin(port: int) -> None:
    """Only the local app can request known resources and run operations."""
    assert b"<html" in _request(port, "/", Host=f"localhost:{port}").lower()
    assert _request(port, "/train.csv") == demo_data()[0]
    assert _request(port, "/test.csv") == demo_data()[1]
    assert json.loads(_request(port, "/config.yaml", 404)) == {"error": "missing"}
    assert json.loads(_request(port, "/", 403, Host="other.invalid")) == {"error": "forbidden"}
    _request(port, "/api/analyze", 403, demo_data(), Origin="http://other.invalid")
    _request(port, "/api/analyze", 403, demo_data(), **{"X-OncoLens": ""})
    _request(port, "/api/unavailable", 404, demo_data())


def test_analysis_and_validation(
    port: int, capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify masks, both survival curves, hashes and CSV revalidation without disk I/O."""
    monkeypatch.chdir(tmp_path)
    train = (
        b"USUBJID,STUDYTYPE,AGE,PROGRESSDAY,PROGRESS\n"
        b"TRAINDEMO1,1,52,110,1\nTRAINDEMO2,1,58,110,0\n"
        b"TRAINDEMO3,1,49,140,1\nTRAINDEMO4,1,61,200,0\n"
        b"TRAINDEMO5,2,38,125,0\nTRAINDEMO6,2,51,190,1\n"
        b"TRAINDEMO7,2,62,190,1\nTRAINDEMO8,2,68,250,1\n"
    )
    test = b"USUBJID,STUDYTYPE,AGE\nTESTDEMO1234,1,55\nZZ,2,46\n"
    body = _request(
        port,
        "/api/analyze",
        200,
        (train, test),
        Origin=f"http://127.0.0.1:{port}",
        **{"X-Model": "cox"},
    )
    result = json.loads(body)
    submission = result["csv"].encode()
    report = result["report"]
    assert report["model"] == "cox"
    assert report["count"] == 8 and report["events"] == 5
    assert [p["id"] for p in report["patients"]] == ["••••1234", "••••"]
    assert report["curves"][0] == [[0, 1], [110, 0.75], [140, 0.375], [200, 0.375]]
    assert report["curves"][1] == [[0, 1], [125, 1], [190, pytest.approx(1 / 3)], [250, 0]]
    assert report["manifest"] == {
        "train": sha256(train).hexdigest(),
        "test": sha256(test).hexdigest(),
        "submission": sha256(submission).hexdigest(),
    }
    validate_submission(submission, ["TESTDEMO1234", "ZZ"])
    verified = _request(port, "/api/validate", files=(test, submission))
    assert json.loads(verified) == {"count": 2}
    captured = capsys.readouterr()
    for uid in ("TESTDEMO1234", "TRAINDEMO1", "ZZ"):
        assert uid not in json.dumps(report) + captured.err + captured.out
    assert not list(tmp_path.iterdir())


def test_safe_errors(port: int, capsys: pytest.CaptureFixture[str]) -> None:
    """Return bounded error codes without echoing fields or logging the request."""
    first = b"USUBJID\nPRIVATE0000\n"
    second = b"USUBJID,prediction\nPRIVATE0000,private_value\n"
    response = _request(port, "/api/validate", 422, (first, second))
    assert json.loads(response) == {"error": "prediction"}
    response = _request(port, "/api/analyze", 422, demo_data(), **{"X-Model": "bad"})
    assert json.loads(response) == {"error": "model"}
    for split in (0, MAX_BYTES + 1, len(first + second)):
        response = _request(
            port, "/api/analyze", 422, (first, second), **{"X-First-Bytes": str(split)}
        )
        assert json.loads(response) == {"error": "file_size"}
    _request(port, "/PRIVATE0000", 404)
    captured = capsys.readouterr()
    assert "PRIVATE0000" not in captured.err + captured.out
    assert "private_value" not in captured.err + captured.out


def test_serve_interrupt(monkeypatch: pytest.MonkeyPatch) -> None:
    """An interrupted local app should close its bound socket."""

    def interrupt(server: LocalServer) -> None:
        assert server.server_address[0] == "127.0.0.1"
        raise KeyboardInterrupt

    monkeypatch.setattr(LocalServer, "serve_forever", interrupt)
    serve(0)
