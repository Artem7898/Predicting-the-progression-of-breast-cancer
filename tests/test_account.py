"""Account life cycle tests in an isolated working directory."""

import json
import secrets
import stat
from collections.abc import Iterator
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

import pytest

from bcp.auth import SESSION_SECONDS, Access, AccountError
from bcp.server import LocalServer


@pytest.fixture(autouse=True)
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Never access credentials or reports belonging to the user."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BCP_SESSION_TOKEN", raising=False)


@pytest.fixture
def server() -> Iterator[LocalServer]:
    """Run the HTTP interface on an ephemeral local port."""
    with LocalServer(0) as app:
        worker = Thread(target=app.serve_forever, args=(0.01,))
        worker.start()
        try:
            yield app
        finally:
            app.shutdown()
            worker.join()


def _request(
    server: LocalServer,
    route: str,
    fields: dict[str, str] | None = None,
    cookie: str = "",
    expected: int = 200,
) -> tuple[dict[str, object], str]:
    conn = HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    try:
        headers = {"X-OncoLens": "1", "Cookie": cookie, "Content-Type": "application/json"}
        if route == "session":
            conn.request("GET", "/api/session", headers=headers)
        else:
            conn.request("POST", f"/api/{route}", json.dumps(fields or {}), headers)
        with conn.getresponse() as result:
            assert result.status == expected
            session = result.headers.get("Set-Cookie", "")
            if session:
                assert "HttpOnly" in session and "SameSite=Strict" in session
                assert "Path=/api" in session
                age = 0 if route in {"logout", "delete"} else SESSION_SECONDS
                assert f"Max-Age={age}" in session
            return json.loads(result.read()), session.split(";")[0]
    finally:
        conn.close()


def test_account_lifecycle(server: LocalServer, capsys: pytest.CaptureFixture[str]) -> None:
    """Persist only the verifier, expire old sessions, and delete only web data."""
    account = Path("artifacts/web-account.json")
    identity = {"username": "Анна-1", "password": secrets.token_urlsafe(24)}
    status, _ = _request(server, "session")
    assert status["authenticated"] and not status["account"]
    signed, first = _request(server, "register", identity)
    assert signed["authenticated"] and signed["username"] == identity["username"]
    assert signed["expiresIn"] == SESSION_SECONDS
    assert stat.S_IMODE(account.stat().st_mode) == 0o600
    assert stat.S_IMODE(account.parent.stat().st_mode) == 0o700
    assert identity["password"] not in account.read_text()
    assert first and first not in account.read_text()
    assert set(json.loads(account.read_text())) == {"username", "salt", "digest"}
    _request(server, "register", identity, expected=409)
    assert not Access().handle("session", "")[0]["authenticated"]
    state, _ = _request(server, "session")
    assert not state["authenticated"] and state["username"] is None
    for route in ("analyze", "export", "validate", "clear", "delete"):
        _request(server, route, expected=401)
    cleared, _ = _request(server, "clear", cookie=first)
    assert cleared["authenticated"] and account.exists()
    logged_out, _ = _request(server, "logout", cookie=first)
    assert not logged_out["authenticated"]
    _request(server, "clear", cookie=first, expected=401)
    _request(server, "login", {**identity, "username": "other"}, expected=401)
    _, second = _request(server, "login", identity)
    _, active = _request(server, "login", identity)
    assert active != second != first
    _request(server, "clear", cookie=second, expected=401)
    _request(server, "delete", cookie=active, expected=401)
    assert account.exists()
    independent = account.parent / "report.json"
    independent.write_text("{}")
    deleted, _ = _request(server, "delete", {"password": identity["password"]}, active)
    assert not deleted["account"] and deleted["username"] is None
    assert not account.exists() and independent.read_text() == "{}"
    captured = capsys.readouterr()
    assert all(x not in captured.out + captured.err for x in (*identity.values(), active))


def test_optional_token_and_expiry(monkeypatch: pytest.MonkeyPatch) -> None:
    """An environment token protects pre-registration access and later logins."""
    secret = secrets.token_urlsafe()
    monkeypatch.setenv("BCP_SESSION_TOKEN", secret)
    auth = Access()
    now = 42.0
    monkeypatch.setattr("bcp.auth.time.monotonic", lambda: now)
    status, _ = auth.handle("session", "")
    assert status["tokenRequired"] and not status["authenticated"]
    assert secret not in json.dumps(status)
    identity = {"username": "local", "password": secrets.token_urlsafe()}
    body = json.dumps(identity).encode()
    with pytest.raises(AccountError, match="invalid_credentials"):
        auth.handle("register", "", body)
    login = json.dumps({"token": secret}).encode()
    _, active = auth.handle("login", "", login)
    assert active and auth.handle("authorize", active)[0]["authenticated"]
    now += SESSION_SECONDS
    with pytest.raises(AccountError, match="unauthorized"):
        auth.handle("authorize", active)
    _, fresh = auth.handle("login", "", login)
    assert fresh
    _, registered = auth.handle("register", fresh, body)
    assert registered
    auth.handle("logout", registered)
    for incomplete in (login, body):
        with pytest.raises(AccountError, match="invalid_credentials"):
            auth.handle("login", "", incomplete)
    authenticated = json.dumps({**identity, "token": secret}).encode()
    _, valid = auth.handle("login", "", authenticated)
    assert valid
    deleted, _ = auth.handle("delete", valid, body)
    assert not deleted["account"] and not deleted["authenticated"]


def test_login_throttling(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BCP_SESSION_TOKEN", secrets.token_urlsafe())
    auth = Access()
    for _ in range(5):
        with pytest.raises(AccountError, match="invalid_credentials"):
            auth.handle("login", "")
    with pytest.raises(AccountError, match="retry_later") as denied:
        auth.handle("login", "")
    assert denied.value.status == 429


def test_invalid_registration(server: LocalServer) -> None:
    _request(server, "register", expected=422)
    _request(
        server,
        "register",
        {"username": "invalid name", "password": secrets.token_urlsafe()},
        expected=422,
    )
    _request(server, "register", {"extra": "key"}, expected=422)
    _request(server, "register", {"token": "x" * 8192}, expected=422)
    _request(server, "delete", expected=401)
    assert not Path("artifacts").exists()


def test_malformed_local_account_fails_closed(server: LocalServer) -> None:
    path = Path("artifacts/web-account.json")
    path.parent.mkdir()
    for corrupted in ("{}", "x" * 4097):
        path.write_text(corrupted)
        _request(server, "session", expected=503)
        _request(server, "analyze", expected=503)
        assert path.read_text() == corrupted
