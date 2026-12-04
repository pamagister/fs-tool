"""Local web server for fs-tool.

Built on :class:`http.server.ThreadingHTTPServer` and bound to the loopback
interface by default. It serves the static single-page app under
``web/assets`` and a small JSON API. Commands are executed through the real
CLI code path (see :mod:`fs_tool.web.runner`), so the safety model is never
bypassed.
"""

from __future__ import annotations

import json
import mimetypes
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, urlparse

from fs_tool.core.errors import FsToolError
from fs_tool.safety.validation import validate_path
from fs_tool.web.config_io import config_payload, read_config, update_config
from fs_tool.web.introspect import build_schema
from fs_tool.web.runner import run_command

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765

# Map fs-tool process exit codes to valid HTTP statuses for API errors.
_EXIT_HTTP_STATUS = {1: 500, 2: 400, 3: 403, 4: 409, 5: 500}


def _http_status(error: FsToolError) -> int:
    """Return a valid HTTP status for a CLI error's exit code."""
    return _EXIT_HTTP_STATUS.get(error.exit_code, 500)


class WebApp:
    """Shared state for the web UI request handlers."""

    def __init__(self, config_path: str | None = None) -> None:
        self.config_path = config_path
        self._lock = threading.Lock()

    def config(self) -> dict[str, Any]:
        """Return the resolved configuration as a JSON payload."""
        return config_payload(read_config(self.config_path))

    def update_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Apply and persist a configuration update."""
        allowed = payload.get("allowed_roots")
        write = payload.get("write_roots")
        originals = payload.get("allow_manipulate_originals")
        with self._lock:
            config = update_config(
                self.config_path,
                allowed_roots=allowed,
                write_roots=write,
                allow_manipulate_originals=originals,
            )
        return config_payload(config)


class RequestHandler(BaseHTTPRequestHandler):
    """Serve the static app and the JSON API."""

    server_version = "fs-tool"

    @property
    def app(self) -> WebApp:
        """Return the shared application state."""
        return cast(WebApp, self.server.app)  # type: ignore[attr-defined]

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        """Silence default stderr access logging."""
        return

    def _send_json(self, payload: object, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, content_type: str | None = None) -> None:
        if not path.is_file():
            self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            return
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header(
            "Content-Type",
            content_type or mimetypes.guess_type(path.name)[0] or "application/octet-stream",
        )
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _query(self) -> dict[str, str]:
        return {key: values[0] for key, values in parse_qs(urlparse(self.path).query).items()}

    def do_GET(self) -> None:  # noqa: N802
        """Handle static asset and API read requests."""
        route = urlparse(self.path).path
        if route in ("/", "/index.html"):
            self._send_file(ASSETS_DIR / "index.html", "text/html; charset=utf-8")
            return
        if route.startswith("/static/"):
            name = route[len("/static/") :]
            self._send_file(ASSETS_DIR / name)
            return
        if route == "/api/config":
            try:
                self._send_json(self.app.config())
            except FsToolError as error:
                self._send_json({"error": error.message}, _http_status(error))
            return
        if route == "/api/schema":
            self._send_json(build_schema())
            return
        if route == "/api/browse":
            path = self._query().get("path", "")
            if not path:
                self._send_json({"error": "missing path"}, HTTPStatus.BAD_REQUEST)
                return
            try:
                config = read_config(self.app.config_path)
                validated = validate_path(path, config.allowed_roots)
            except FsToolError as error:
                self._send_json({"error": error.message}, _http_status(error))
                return
            if not validated.is_dir():
                self._send_json({"path": str(validated), "parent": None, "directories": []})
                return
            directories = sorted(
                (
                    entry.name
                    for entry in validated.iterdir()
                    if entry.is_dir() and not entry.name.startswith(".")
                ),
                key=str.lower,
            )
            parent = str(validated.parent) if validated.parent != validated else None
            self._send_json({"path": str(validated), "parent": parent, "directories": directories})
            return
        self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        """Handle API write requests."""
        route = urlparse(self.path).path
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            self._send_json({"error": "invalid JSON"}, HTTPStatus.BAD_REQUEST)
            return
        if not isinstance(payload, dict):
            self._send_json({"error": "expected a JSON object"}, HTTPStatus.BAD_REQUEST)
            return

        if route == "/api/config":
            try:
                self._send_json(self.app.update_config(payload))
            except FsToolError as error:
                self._send_json({"error": error.message}, _http_status(error))
            return
        if route == "/api/run":
            command_path = payload.get("command")
            if not isinstance(command_path, str) or not command_path:
                self._send_json({"error": "missing command"}, HTTPStatus.BAD_REQUEST)
                return
            params = payload.get("params") or {}
            globals_payload = payload.get("globals") or {}
            if not isinstance(params, dict) or not isinstance(globals_payload, dict):
                self._send_json(
                    {"error": "params and globals must be objects"}, HTTPStatus.BAD_REQUEST
                )
                return
            # The server's configuration file is authoritative for allowed roots.
            if self.app.config_path:
                globals_payload = {**globals_payload, "config": self.app.config_path}
            try:
                self._send_json(run_command(command_path, params, globals_payload))
            except KeyError as error:
                self._send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
            except Exception as error:  # pragma: no cover - defensive boundary
                self._send_json({"error": str(error)}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return
        self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)


def make_server(
    host: str | None = None,
    port: int | None = None,
    config_path: str | None = None,
) -> ThreadingHTTPServer:
    """Create (but do not start) the HTTP server."""
    httpd = ThreadingHTTPServer((host or DEFAULT_HOST, int(port or DEFAULT_PORT)), RequestHandler)
    httpd.app = WebApp(config_path)  # type: ignore[attr-defined]
    return httpd


def run_server(
    host: str | None = None,
    port: int | None = None,
    open_browser: bool = True,
    config_path: str | None = None,
) -> int:
    """Start the web server, optionally opening the browser."""
    httpd = make_server(host, port, config_path)
    actual_host, actual_port = cast("tuple[str, int]", httpd.server_address[:2])
    if open_browser:
        webbrowser.open(f"http://{actual_host}:{actual_port}/")
    print(f"Serving fs-tool web UI on http://{actual_host}:{actual_port}/ (Ctrl+C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0
