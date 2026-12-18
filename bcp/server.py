"""Loopback-only, stateless HTTP interface. No uploads are written to disk."""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from bcp.data import MAX_BYTES, InputError, test_ids
from bcp.demo import demo_data
from bcp.pipeline import Pipeline
from bcp.submission import validate_submission

_ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/locale.js": ("locale.js", "text/javascript"),
    "/graphics.js": ("graphics.js", "text/javascript"),
    "/cells.webp": ("cells.webp", "image/webp"),
    "/logo.svg": ("logo.svg", "image/svg+xml"),
}


class LocalServer(ThreadingHTTPServer):
    """Restrict access to the loopback interface and suppress tracebacks."""

    def __init__(self, port: int) -> None:
        super().__init__(("127.0.0.1", port), Handler)

    def handle_error(self, request: Any, client_address: Any) -> None:
        """Do not print requests or errors containing private inputs."""


class Handler(BaseHTTPRequestHandler):
    """Serve a fixed list of resources and bounded CSV operations."""

    timeout = 30

    def log_message(self, format: str, *args: Any) -> None:
        """Avoid logging paths, headers or request data."""

    def _send(self, status: int, body: bytes, mime: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
            "form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data: dict[str, Any], status: int = 200) -> None:
        self._send(status, json.dumps(data, allow_nan=False).encode(), "application/json")

    def _local(self) -> bool:
        port = self.connection.getsockname()[1]
        host = self.headers.get("Host", "")
        return (
            host in {f"127.0.0.1:{port}", f"localhost:{port}"}
            and self.headers.get("Origin", f"http://{host}") == f"http://{host}"
        )

    def do_GET(self) -> None:
        """Return only packaged static files or reproducible synthetic samples."""
        if not self._local():
            self._json({"error": "forbidden"}, 403)
        elif self.path in _ASSETS:
            name, mime = _ASSETS[self.path]
            self._send(200, (Path(__file__).parent / "web" / name).read_bytes(), mime)
        elif self.path in ("/train.csv", "/test.csv"):
            self._send(200, demo_data()[int(self.path == "/test.csv")], "text/csv")
        else:
            self._json({"error": "missing"}, 404)

    def do_POST(self) -> None:
        """Receive two concatenated byte streams with an explicit split point."""
        if not self._local() or self.headers.get("X-OncoLens") != "1":
            self._json({"error": "forbidden"}, 403)
            return
        if self.path not in ("/api/analyze", "/api/validate"):
            self._json({"error": "missing"}, 404)
            return
        try:
            size = int(self.headers.get("Content-Length", "-1"))
            split = int(self.headers.get("X-First-Bytes", "-1"))
            if not (0 < split <= MAX_BYTES and 0 < size - split <= MAX_BYTES):
                raise InputError("file_size")
            body = self.rfile.read(size)
            if len(body) != size:
                raise InputError("csv")
            first, second = body[:split], body[split:]
            if self.path == "/api/validate":
                ids = test_ids(first)
                validate_submission(second, ids)
                self._json({"count": len(ids)})
            else:
                report, submission = Pipeline().run(
                    first, second, self.headers.get("X-Model", "ensemble")
                )
                self._json({"report": report, "csv": submission.decode("utf-8")})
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
