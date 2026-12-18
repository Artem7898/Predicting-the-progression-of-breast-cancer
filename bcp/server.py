"""Loopback HTTP interface. No uploads or predictions are written to disk."""

import hashlib
import json
import os
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from bcp.auth import SESSION_SECONDS, Access, AccountError
from bcp.data import MAX_BYTES, InputError, test_ids
from bcp.demo import demo_data
from bcp.pipeline import Pipeline
from bcp.submission import make_submission, validate_submission

_ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/account.js": ("account.js", "text/javascript"),
    "/locale.js": ("locale.js", "text/javascript"),
    "/graphics.js": ("graphics.js", "text/javascript"),
    "/cells.webp": ("cells.webp", "image/webp"),
    "/logo.svg": ("logo.svg", "image/svg+xml"),
}
_ACTIONS = frozenset({"login", "register", "logout", "clear", "delete"})


def _aliases(ids: list[str]) -> list[str]:
    # A source dataset may already use row-00001-style identifiers. Choose a
    # disjoint prefix even then, preserving row order without a persisted map.
    used = {identifier.rpartition("-")[0] for identifier in ids}
    prefix = "row"
    for counter in range(len(used) + 1):
        if prefix not in used:
            break
        prefix = f"row{counter}"
    return [f"{prefix}-{i:05d}" for i in range(1, len(ids) + 1)]


class LocalServer(ThreadingHTTPServer):
    """Restrict access to the loopback interface and suppress tracebacks."""

    def __init__(self, port: int) -> None:
        self.access = Access()
        super().__init__(("127.0.0.1", port), Handler)

    def handle_error(self, request: Any, client_address: Any) -> None:
        """Do not print requests or errors containing private inputs."""


class Handler(BaseHTTPRequestHandler):
    """Serve fixed resources, local account operations and bounded CSV requests."""

    server: LocalServer
    timeout = 30
    _replacement: str | None = None

    def log_message(self, format: str, *args: Any) -> None:
        """Avoid logging paths, headers or request data."""

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        """Keep invalid request lines out of error pages."""
        self._json({"error": "request"}, code)

    @property
    def _cookie_name(self) -> str:
        return f"oncolens_{self.server.server_port}"

    def _cookie(self) -> str:
        try:
            cookies = SimpleCookie(self.headers.get("Cookie", ""))
            morsel = cookies.get(self._cookie_name)
            return morsel.value if morsel else ""
        except CookieError:
            return ""

    def _send(self, status: int, body: bytes, mime: str, filename: str | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; "
            "img-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
            "object-src 'none'; form-action 'none'",
        )
        if self._replacement is not None:
            age = SESSION_SECONDS if self._replacement else 0
            self.send_header(
                "Set-Cookie",
                f"{self._cookie_name}={self._replacement}; Path=/api; Max-Age={age}; HttpOnly; SameSite=Strict",
            )
        if filename is not None:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.send_header("X-Content-SHA256", hashlib.sha256(body).hexdigest())
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data: dict[str, object], status: int = 200) -> None:
        self._send(status, json.dumps(data, allow_nan=False).encode(), "application/json")

    def _local(self) -> bool:
        port = self.server.server_port
        host = self.headers.get("Host", "")
        # Do not trust forwarded host headers. Browser DNS resolution is insufficient.
        return (
            host in {f"127.0.0.1:{port}", f"localhost:{port}"}
            and len(self.headers.get_all("Host", [])) == 1
            and self.headers.get_all("Origin", []) in ([], [f"http://{host}"])
            and self.headers.get("Sec-Fetch-Site", "none") in {"same-origin", "none"}
        )

    def do_GET(self) -> None:
        """Expose only packaged assets, synthetic samples and safe session metadata."""
        if not self._local():
            self._json({"error": "forbidden"}, 403)
        elif self.path in _ASSETS:
            name, mime = _ASSETS[self.path]
            self._send(200, (Path(__file__).parent / "web" / name).read_bytes(), mime)
        elif self.path in ("/train.csv", "/test.csv"):
            self._send(200, demo_data()[int(self.path == "/test.csv")], "text/csv")
        elif self.path == "/api/session":
            try:
                self._json(self.server.access.handle("session", self._cookie())[0])
            except AccountError as exc:
                self._json({"error": exc.code}, exc.status)
        else:
            self._json({"error": "missing"}, 404)

    def _inputs(self, size: int) -> tuple[bytes, bytes]:
        split = int(self.headers.get("X-First-Bytes", "-1"))
        if not (0 < split <= MAX_BYTES and 0 < size - split <= MAX_BYTES):
            raise InputError("file_size")
        body = self.rfile.read(size)
        if len(body) != size:
            raise InputError("csv")
        return body[:split], body[split:]

    def _study(self, action: str, cookie: str, size: int) -> None:
        if action not in ("analyze", "validate", "export"):
            self._json({"error": "missing"}, 404)
            return
        state, _ = self.server.access.handle("authorize", cookie)
        first, second = self._inputs(size)
        if action == "validate":
            ids = test_ids(first)
            validate_submission(second, ids)
            self._json({"count": len(ids)})
            return
        # Legacy API clients may omit the header. New browser requests opt into
        # masking, obtaining a full submission only at explicit download time.
        modes = self.headers.get_all("X-Export-Mode", ["full"])
        if modes not in (["full"], ["masked"]):
            raise InputError("export_mode")
        masked = modes == ["masked"]
        report, submission = Pipeline().run(first, second, self.headers.get("X-Model", "ensemble"))
        if masked:
            patients = report["patients"]
            submission = make_submission(
                _aliases(test_ids(second)),
                [p["risk"] for p in patients],
            )
            report["manifest"]["masked"] = hashlib.sha256(submission).hexdigest()
        # Logout or credential changes during analysis invalidate this response.
        current, _ = self.server.access.handle("authorize", cookie)
        if state["account"] != current["account"]:
            raise AccountError("unauthorized", 401)
        if action == "export":
            name = "masked.csv" if masked else "submission.csv"
            self._send(200, submission, "text/csv; charset=utf-8", name)
        else:
            self._json({"report": report, "csv": submission.decode("utf-8")})

    def do_POST(self) -> None:
        """Require same-origin callers for local user management and analysis."""
        if (
            not self._local()
            or self.headers.get_all("X-OncoLens", []) != ["1"]
            or "Transfer-Encoding" in self.headers
            or len(self.headers.get_all("Content-Length", [])) != 1
        ):
            self._json({"error": "forbidden"}, 403)
            return
        action = self.path.removeprefix("/api/") if self.path.startswith("/api/") else ""
        try:
            cookie = self._cookie()
            size = int(self.headers["Content-Length"])
            if action in _ACTIONS:
                if not 0 < size <= 8192 or self.headers.get_content_type() != "application/json":
                    raise AccountError("credentials_format", 422)
                state, self._replacement = self.server.access.handle(
                    action, cookie, self.rfile.read(size)
                )
                self._json(state)
            else:
                self._study(action, cookie, size)
        except AccountError as exc:
            self._json({"error": exc.code}, exc.status)
        except InputError as exc:
            self._json({"error": str(exc)}, 422)
        except (ValueError, ArithmeticError, RuntimeError):
            self._json({"error": "model"}, 422)


def serve(port: int = 3000) -> None:
    """Run the non-root, local research application until interrupted."""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        raise PermissionError("Non-root execution required")
    with LocalServer(port) as server:
        print(f"OncoLens · http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return
