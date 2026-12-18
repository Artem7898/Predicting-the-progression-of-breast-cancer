"""Private HTTP interface. Only explicit benchmark jobs persist research results."""

import hashlib
import json
import os
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from typing import Any

from pydantic import ValidationError

from bcp.auth import SESSION_SECONDS, Access, AccountError
from bcp.clinical_report import clinical_html
from bcp.data import MAX_BYTES, InputError
from bcp.demo import demo_data
from bcp.jobs import Choice, RunQueue
from bcp.pipeline import Pipeline
from bcp.submission import masked_submission, reference_ids, validate_submission

_ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/benchmark.js": ("benchmark.js", "text/javascript"),
    "/benchmark.css": ("benchmark.css", "text/css"),
    "/account.js": ("account.js", "text/javascript"),
    "/locale.js": ("locale.js", "text/javascript"),
    "/graphics.js": ("graphics.js", "text/javascript"),
    "/cells.webp": ("cells.webp", "image/webp"),
    "/logo.svg": ("logo.svg", "image/svg+xml"),
}
_ACTIONS = frozenset({"login", "register", "logout", "clear", "delete"})
_NOVARTIS = frozenset({"novartis-analyze", "novartis-export", "novartis-report"})


def _file_sizes(pairs: list[tuple[str, Any]]) -> dict[str, int]:
    # The compact JSON object describes the exact order and lengths of the
    # concatenated CSV files. None of the keys ever become filesystem paths.
    from .novartis_schema import FILES

    sizes = dict(pairs)
    if len(pairs) != len(FILES) or set(sizes) != set(FILES):
        raise InputError("novartis_schema")
    if any(type(n) is not int or not 0 < n <= MAX_BYTES for n in sizes.values()):
        raise InputError("file_size")
    return sizes


class LocalServer(ThreadingHTTPServer):
    """Restrict access to the loopback interface and suppress tracebacks."""

    def __init__(self, port: int) -> None:
        self.runs = RunQueue()
        self.access = Access(on_delete=self.runs.forget)
        self.lifecycle = Lock()
        # Docker bridge mode is explicitly enabled only in the Compose service.
        # The host side publishes 127.0.0.1, never an unrestricted host port.
        host = "127.0.0.1"
        if os.getenv("BCP_CONTAINER_NETWORK") == "1":
            if not Path("/.dockerenv").is_file():
                raise ValueError("Bridge mode requires Docker")
            host = "0.0.0.0"  # noqa: S104  # nosec B104
        super().__init__((host, port), Handler)

    def server_close(self) -> None:
        """Cancel work and release in-memory uploads on shutdown."""
        self.runs.close()
        super().server_close()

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
        elif self.path in ("/api/session", "/api/runs"):
            try:
                cookie = self._cookie()
                if self.path == "/api/session":
                    self._json(self.server.access.handle("session", cookie)[0])
                else:
                    owner = self._owner(cookie)
                    result = self.server.runs.listing(owner)
                    self._verify(cookie, owner)
                    self._json(result)
            except (ValueError, OSError):
                self._json({"error": "storage"}, 503)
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

    def _owner(self, cookie: str) -> str:
        return str(self.server.access.handle("authorize", cookie)[0]["owner"])

    def _novartis_inputs(self, size: int) -> dict[str, bytes]:
        from .novartis_schema import MAX_TOTAL_BYTES

        headers = self.headers.get_all("X-File-Sizes", [])
        if not 0 < size <= MAX_TOTAL_BYTES:
            raise InputError("file_size")
        if len(headers) != 1 or len(headers[0]) > 2048:
            raise InputError("novartis_schema")
        try:
            sizes = json.loads(headers[0], object_pairs_hook=_file_sizes)
        except (json.JSONDecodeError, RecursionError):
            raise InputError("novartis_schema") from None
        if not isinstance(sizes, dict) or sum(sizes.values()) != size:
            raise InputError("file_size")
        files = {}
        for name, length in sizes.items():
            files[name] = self.rfile.read(length)
            if len(files[name]) != length:
                raise InputError("csv")
        return files

    def _verify(self, cookie: str, owner: str) -> None:
        if self._owner(cookie) != owner:
            raise AccountError("unauthorized", 401)

    def _job_action(self, action: str, cookie: str, payload: bytes) -> None:
        owner = self._owner(cookie)
        try:
            choice = Choice.model_validate_json(payload)
        except ValidationError:
            raise InputError("benchmark_config") from None
        if action == "cancel":
            self.server.runs.cancel(owner, choice.id)
            self._json({"ok": True})
        else:
            body, mime, filename = self.server.runs.download(owner, choice)
            self._verify(cookie, owner)
            self._send(200, body, mime + "; charset=utf-8", filename)

    def _study(self, action: str, cookie: str, size: int) -> None:
        if action in _NOVARTIS:
            owner = self._owner(cookie)
            if owner == "guest":
                raise AccountError("account_required", 403)
            files = self._novartis_inputs(size)
            self._result(action.removeprefix("novartis-"), cookie, owner, files)
            return
        if action not in ("analyze", "validate", "export", "benchmark", "report"):
            self._json({"error": "missing"}, 404)
            return
        owner = self._owner(cookie)
        first, second = self._inputs(size)
        if owner == "guest":
            # Never trust a caller-provided demo flag. A standalone validation
            # can compare only to the bundled synthetic reference.
            allowed = (
                first == demo_data()[1] if action == "validate" else (first, second) == demo_data()
            )
            if not allowed:
                raise AccountError("account_required", 403)
        if action == "validate":
            ids = reference_ids(first)
            validate_submission(second, ids)
            self._verify(cookie, owner)
            self._json({"count": len(ids)})
            return
        if action == "benchmark":
            options = self.headers.get_all("X-Benchmark", ["{}"])
            if len(options) != 1 or len(options[0]) > 2048:
                raise InputError("benchmark_config")
            with self.server.lifecycle:
                self._verify(cookie, owner)
                key = self.server.runs.submit(owner, first, second, options[0])
            self._json({"id": key})
            return
        self._result(action, cookie, owner, {"train.csv": first, "test.csv": second})

    def _result(self, action: str, cookie: str, owner: str, files: dict[str, bytes]) -> None:
        modes = self.headers.get_all("X-Export-Mode", ["full"])
        if modes not in (["full"], ["masked"]):
            raise InputError("export_mode")
        model = self.headers.get("X-Model", "ensemble")
        novartis = "sample_submission.csv" in files
        if novartis:
            from .novartis import run_novartis

            report, submission = run_novartis(files, model)
        else:
            report, submission = Pipeline().run(files["train.csv"], files["test.csv"], model)
        if action == "report":
            html = clinical_html(report, files["train.csv"])
            self._verify(cookie, owner)
            self._send(200, html, "text/html; charset=utf-8", "report.html")
            return
        masked = modes == ["masked"]
        if masked or (novartis and action == "analyze"):
            submission = masked_submission(submission)
            report["manifest"]["masked"] = hashlib.sha256(submission).hexdigest()
        self._verify(cookie, owner)
        if action == "export":
            name = "masked.csv" if masked else "submission.csv"
            self._send(200, submission, "text/csv; charset=utf-8", name)
        elif novartis:
            self._json({"report": report})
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
            if action in _ACTIONS or action in ("cancel", "run-file"):
                if not 0 < size <= 8192 or self.headers.get_content_type() != "application/json":
                    raise AccountError("credentials_format", 422)
                payload = self.rfile.read(size)
                if action not in _ACTIONS:
                    self._job_action(action, cookie, payload)
                    return
                with self.server.lifecycle:
                    state, self._replacement = self.server.access.handle(action, cookie, payload)
                self._json(state)
            else:
                self._study(action, cookie, size)
        except AccountError as exc:
            self._json({"error": exc.code}, exc.status)
        except InputError as exc:
            self._json({"error": str(exc)}, 422)
        except OSError:
            self._json({"error": "storage"}, 503)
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
