"""Exercise the offline app through real loopback requests and synthetic CSVs."""

import json
import secrets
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
def port(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[int]:
    """Use a fresh OS-assigned port, with deterministic cleanup after each test."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BCP_SESSION_TOKEN", raising=False)
    with LocalServer(0) as server:
        worker = Thread(target=server.serve_forever, args=(0.01,))
        worker.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            worker.join()


@pytest.fixture
def signed_in(port: int) -> dict[str, str]:
    """Authenticate uploads of any non-bundled files through the actual HTTP route."""
    connection = HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        connection.request(
            "POST",
            "/api/register",
            json.dumps({"username": "local", "password": secrets.token_urlsafe()}),
            {"X-OncoLens": "1", "Content-Type": "application/json"},
        )
        with connection.getresponse() as result:
            assert result.status == 200 and json.loads(result.read())["canImport"]
            return {"Cookie": result.headers["Set-Cookie"].split(";")[0]}
    finally:
        connection.close()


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
            policy = response.headers["Content-Security-Policy"]
            assert "connect-src 'self'" in policy
            assert "script-src 'self'" in policy and "style-src 'self'" in policy
            assert "frame-ancestors 'none'" in policy and "unsafe-inline" not in policy
            assert response.headers["X-Frame-Options"] == "DENY"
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
    port: int, capsys: pytest.CaptureFixture[str], tmp_path: Path, signed_in: dict[str, str]
) -> None:
    """Verify masks, both survival curves, hashes and CSV revalidation without disk I/O."""
    before = set(tmp_path.rglob("*"))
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
        **signed_in,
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
    verified = _request(port, "/api/validate", files=(test, submission), **signed_in)
    assert json.loads(verified) == {"count": 2}
    captured = capsys.readouterr()
    for uid in ("TESTDEMO1234", "TRAINDEMO1", "ZZ"):
        assert uid not in json.dumps(report) + captured.err + captured.out
    assert set(tmp_path.rglob("*")) == before


def test_safe_errors(
    port: int, signed_in: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    """Return bounded error codes without echoing fields or logging the request."""
    first = b"USUBJID\nPRIVATE0000\n"
    second = b"USUBJID,prediction\nPRIVATE0000,private_value\n"
    response = _request(port, "/api/validate", 422, (first, second), **signed_in)
    assert json.loads(response) == {"error": "prediction"}
    response = _request(port, "/api/analyze", 422, demo_data(), **signed_in, **{"X-Model": "bad"})
    assert json.loads(response) == {"error": "model"}
    for split in (0, MAX_BYTES + 1, len(first + second)):
        response = _request(
            port, "/api/analyze", 422, (first, second), **signed_in, **{"X-First-Bytes": str(split)}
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


def test_rebinding_protection(port: int) -> None:
    """Loopback sockets must still require the exact host, port and browser origin."""
    for host in (
        "localhost",
        f"unrelated.example:{port}",
        f"localhost.example:{port}",
        f"127.0.0.1:{port + 1}",
    ):
        _request(port, "/api/session", 403, Host=host)
        _request(
            port,
            "/api/analyze",
            403,
            demo_data(),
            Host=host,
            Origin=f"http://{host}",
            **{"X-Forwarded-Host": f"localhost:{port}"},
        )
    for origin in ("null", f"http://localhost:{port}", f"https://127.0.0.1:{port}"):
        _request(port, "/api/analyze", 403, demo_data(), Origin=origin)
    _request(port, "/api/session", 403, None, **{"Sec-Fetch-Site": "cross-site"})
    connection = HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.putrequest("GET", "/")
        connection.putheader("Host", f"localhost:{port}")
        connection.endheaders()
        with connection.getresponse() as response:
            assert response.status == 403
    finally:
        connection.close()


def test_masked_export_is_opt_in_and_private(port: int, signed_in: dict[str, str]) -> None:
    """Mask by unique row number. Compare predictions to the unchanged full export."""
    train, test = demo_data()
    files = train, test
    masked = {"X-Export-Mode": "masked"}
    response = _request(port, "/api/analyze", 200, files, **signed_in, **masked)
    report = json.loads(response)
    exported = _request(port, "/api/export", 200, files, **signed_in, **masked)
    assert report["csv"].encode() == exported
    full = _request(port, "/api/export", 200, files, **signed_in, **{"X-Export-Mode": "full"})
    assert report["report"]["manifest"]["submission"] == sha256(full).hexdigest()
    assert report["report"]["manifest"]["masked"] == sha256(exported).hexdigest()
    assert exported.splitlines()[0] == b"USUBJID,prediction"
    for number, (original, protected) in enumerate(
        zip(full.splitlines()[1:], exported.splitlines()[1:], strict=True), start=1
    ):
        identifier, risk = original.split(b",")
        assert identifier not in response
        assert protected == f"row-{number:05d},".encode() + risk
    collision = b"USUBJID,STUDYTYPE,AGE,ECOG,LESIONS,LDH_D30,ALBUMIN_D60,TUMOR_SIZE_D90\nrow-00001,1,50,0,2,11,3,5"
    other = _request(port, "/api/export", 200, (train, collision), **signed_in, **masked)
    assert b"row-00001" not in other
    _request(port, "/api/export", 422, files, **signed_in, **{"X-Export-Mode": "unknown"})
    _request(port, "/api/validate", 422, (test, exported), **signed_in)


def test_guest_only_bundled_data(port: int) -> None:
    """A session token alone and caller-supplied demo labels never grant import access."""
    train, test = demo_data()
    assert not json.loads(_request(port, "/api/session"))["canImport"]
    for route in ("analyze", "export", "benchmark", "report", "validate"):
        response = _request(port, "/api/" + route, 403, (train + b"\n", test), **{"X-Demo": "true"})
        assert json.loads(response) == {"error": "account_required"}
    assert b"<!doctype html>" in _request(port, "/api/report", files=(train, test))
    assert _request(port, "/benchmark.js")
    assert _request(port, "/benchmark.css")
    assert json.loads(_request(port, "/api/runs")) == {"runs": [], "encrypted": False}


def test_launch_config_validation(port: int) -> None:
    for malformed in ("[]", '{"model":"invalid"}', '{"folds":true}', '{"output":"external"}'):
        result = _request(port, "/api/benchmark", 422, demo_data(), **{"X-Benchmark": malformed})
        assert json.loads(result)["error"] == "benchmark_config"


def test_container_binding_is_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BCP_CONTAINER_NETWORK", "1")
    from http.server import ThreadingHTTPServer

    hosts = []

    def capture_binding(
        self: ThreadingHTTPServer, address: tuple[str, int], handler: object
    ) -> None:
        hosts.append(address[0])

    monkeypatch.setattr(ThreadingHTTPServer, "__init__", capture_binding)
    monkeypatch.setattr(Path, "is_file", lambda self: False)
    with pytest.raises(ValueError, match="requires Docker"):
        LocalServer(3000)
    monkeypatch.setattr(Path, "is_file", lambda self: True)
    LocalServer(3000)
    assert hosts == ["0.0.0.0"]  # noqa: S104 - verify explicit container mode


def test_novartis_requires_account(port: int) -> None:
    """Guests cannot send a custom dataset to any multi-table route."""
    for action in ("analyze", "report", "export"):
        raw = _request(port, "/api/novartis-" + action, 403, (b"x", b"y"))
        assert json.loads(raw)["error"] == "account_required"


def test_novartis_browser_api(port: int, signed_in: dict[str, str], tmp_path: Path) -> None:
    """The file manifest is strictly bounded and analysis returns no original IDs."""
    from test_novartis import sample_files

    inputs = sample_files(n_test=9)
    body = b"".join(inputs.values())
    files = (body[:1], body[1:])
    before = set(tmp_path.rglob("*"))
    sizes = {key: len(blob) for key, blob in inputs.items()}
    mapping = json.dumps(sizes)
    headers = {**signed_in, "X-File-Sizes": mapping}
    data = _request(port, "/api/novartis-analyze", 200, files, **headers)
    parsed = json.loads(data)
    assert set(parsed) == {"report"}
    report = parsed["report"]
    assert report["novartis"]["study1"] == 5
    assert report["scores"][0]["score"] is None
    html = _request(port, "/api/novartis-report", 200, files, **headers)
    assert b"Novartis" in html
    for mode, key in (("full", "submission"), ("masked", "masked")):
        export = _request(
            port, "/api/novartis-export", 200, files, **headers, **{"X-Export-Mode": mode}
        )
        assert sha256(export).hexdigest() == report["manifest"][key]
        if mode == "full":
            result = _request(port, "/api/validate", 200, (inputs["test.csv"], export), **signed_in)
            assert json.loads(result)["count"] == 9
            assert all(line.split(b",")[0] not in data + html for line in export.splitlines()[1:])
        else:
            assert b"row-00001" in export
    assert before == set(tmp_path.rglob("*"))
    malformed = [
        "null",
        "not JSON",
        "x" * 2049,
        "{}",
        mapping.replace("test.csv", "other.csv"),
        mapping[:-1] + ', "train.csv": 1}',
        *(json.dumps({**sizes, "train.csv": x}) for x in (True, 0, MAX_BYTES + 1, 1)),
    ]
    for header in malformed:
        _request(port, "/api/novartis-analyze", 422, files, **signed_in, **{"X-File-Sizes": header})
