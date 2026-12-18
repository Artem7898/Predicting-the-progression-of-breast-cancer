"""Single-user local authentication. Only the salted account verifier persists."""

import hashlib
import math
import os
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from bcp.storage import local_path

SESSION_SECONDS = 30 * 60


class AccountError(Exception):
    """Expose only a fixed error code and HTTP status to the request handler."""

    def __init__(self, code: str, status: int) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


class _Request(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)
    username: str = Field(default="", max_length=64)
    password: SecretStr = Field(default=SecretStr(""), max_length=256)
    token: SecretStr = Field(default=SecretStr(""), max_length=1024)


class _Account(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)
    username: str = Field(pattern=r"^[\p{L}\p{N}_.-]{1,64}$")
    salt: str = Field(pattern=r"^[0-9a-f]{32}$")
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")


def _verifier(password: SecretStr, salt: str) -> str:
    return hashlib.scrypt(
        password.get_secret_value().encode(),
        salt=bytes.fromhex(salt),
        n=2**15,
        r=8,
        p=3,
        dklen=32,
        maxmem=64 * 1024 * 1024,
    ).hex()


def _load(path: Path) -> _Account | None:
    # Fail closed on malformed, unreadable, oversized or substituted credentials.
    try:
        with path.open("rb") as stream:
            record = stream.read(4097)
    except FileNotFoundError:
        return None
    if len(record) > 4096:
        raise AccountError("storage", 503)
    return _Account.model_validate_json(record)


def _register(path: Path, request: _Request) -> _Account:
    if len(request.password.get_secret_value()) < 12:
        raise AccountError("credentials_format", 422)
    salt = secrets.token_hex(16)
    try:
        account = _Account(
            username=request.username, salt=salt, digest=_verifier(request.password, salt)
        )
    except ValidationError:
        raise AccountError("credentials_format", 422) from None
    path.parent.mkdir(mode=0o700, exist_ok=True)
    # Exclusive creation prevents another server process from replacing the account.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(account.model_dump_json().encode())
    return account


def _owner(account: _Account | None) -> str:
    # The private namespace changes even for a recreated account with the same name.
    return hashlib.sha256(("runs/" + account.salt).encode()).hexdigest() if account else "guest"


class Access:
    """Serialize account changes, throttle failures, and keep one expiring session."""

    def __init__(self, on_delete: Callable[[str], None] | None = None) -> None:
        self._on_delete = on_delete
        self._token = os.environ.get("BCP_SESSION_TOKEN", "").encode()
        self._lock = threading.Lock()
        self._session: bytes | None = None
        self._until = 0.0
        self._failures: deque[float] = deque(maxlen=5)

    @staticmethod
    def _fingerprint(cookie: str, account: _Account | None) -> bytes:
        # A recreated account invalidates sessions even on other server instances.
        return hashlib.sha256((cookie + (account.digest if account else "")).encode()).digest()

    def _fail(self) -> None:
        self._failures.append(time.monotonic())
        raise AccountError("invalid_credentials", 401)

    def _credentials(
        self, action: str, request: _Request, account: _Account | None, logged_in: bool
    ) -> None:
        if len(self._failures) == 5 and time.monotonic() - self._failures[0] < 60:
            raise AccountError("retry_later", 429)
        if self._token and action != "delete" and not (action == "register" and logged_in):
            if not secrets.compare_digest(request.token.get_secret_value().encode(), self._token):
                self._fail()
        if account is not None:
            if action == "register":
                raise AccountError("account_exists", 409)
            matches = secrets.compare_digest(
                _verifier(request.password, account.salt), account.digest
            )
            if not matches or (action == "login" and request.username != account.username):
                self._fail()
        self._failures.clear()

    def handle(
        self, action: str, cookie: str, body: bytes = b"{}"
    ) -> tuple[dict[str, object], str | None]:
        """Return safe account state and an optional replacement session cookie."""
        try:
            request = _Request.model_validate_json(body)
        except ValidationError:
            raise AccountError("credentials_format", 422) from None
        try:
            with self._lock:
                return self._handle(action, cookie, request)
        except (OSError, ValueError, RuntimeError):
            raise AccountError("storage", 503) from None

    def _handle(
        self, action: str, cookie: str, request: _Request
    ) -> tuple[dict[str, object], str | None]:
        path = local_path("artifacts/web-account.json", ".json")
        account = _load(path)
        logged_in = (
            self._session is not None
            and time.monotonic() < self._until
            and secrets.compare_digest(self._session, self._fingerprint(cookie, account))
        )
        if (
            action not in ("session", "register", "login")
            and not logged_in
            and (account or self._token)
        ):
            raise AccountError("unauthorized", 401)
        replacement = None
        if action in ("register", "login", "delete"):
            self._credentials(action, request, account, logged_in)
        if action == "register":
            account = _register(path, request)
        if action == "delete":
            if account is None:
                raise AccountError("unauthorized", 401)
            if self._on_delete:
                self._on_delete(_owner(account))
            path.unlink()
            account = None
        if action in ("logout", "delete"):
            self._session = None
            logged_in = False
            replacement = ""
        elif action in ("register", "login") and (account or self._token):
            replacement = secrets.token_urlsafe(32)
            self._session = self._fingerprint(replacement, account)
            self._until = time.monotonic() + SESSION_SECONDS
            logged_in = True
        return {
            **({"owner": _owner(account)} if action == "authorize" else {}),
            "canImport": account is not None and logged_in,
            "account": account is not None,
            "tokenRequired": bool(self._token),
            "authenticated": logged_in or not (account or self._token),
            "username": account.username if logged_in and account else None,
            "expiresIn": max(0, math.ceil(self._until - time.monotonic())) if logged_in else None,
        }, replacement
