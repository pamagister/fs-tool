"""Tests for the web server endpoints (Phase 1)."""

from __future__ import annotations

import json
import threading
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote

import pytest

from fs_tool.web.server import make_server


@pytest.fixture
def server(tmp_path: Path) -> Iterator[tuple[int, Path]]:
    config_path = tmp_path / "config.toml"
    httpd = make_server("127.0.0.1", 0, str(config_path))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    host, port = httpd.server_address[:2]
    try:
        yield int(port), config_path
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def _get(port: int, path: str) -> tuple[int, str]:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}") as response:
        return response.status, response.read().decode("utf-8")


def _post(port: int, path: str, payload: dict) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def test_index_is_served(server: tuple[int, Path]) -> None:
    port, _ = server
    status, body = _get(port, "/")
    assert status == 200
    assert "fs-tool" in body


def test_config_get_returns_defaults(server: tuple[int, Path]) -> None:
    port, config_path = server
    status, body = _get(port, "/api/config")
    assert status == 200
    payload = json.loads(body)
    assert payload["config_path"] == str(config_path)


def test_config_post_persists(server: tuple[int, Path]) -> None:
    port, _ = server
    status, payload = _post(port, "/api/config", {"allow_manipulate_originals": True})
    assert status == 200
    assert payload["allow_manipulate_originals"] is True


def test_unknown_route_is_404(server: tuple[int, Path]) -> None:
    port, _ = server
    with pytest.raises(urllib.error.HTTPError) as exc:
        _get(port, "/api/unknown")
    assert exc.value.code == 404


def test_schema_endpoint_lists_commands(server: tuple[int, Path]) -> None:
    port, _ = server
    status, body = _get(port, "/api/schema")
    assert status == 200
    schema = json.loads(body)
    paths = {command["path"] for command in schema["commands"]}
    assert "inspect tree" in paths
    assert "write copy" in paths


def test_run_endpoint_executes_command(server: tuple[int, Path]) -> None:
    port, config_path = server
    root = config_path.parent / "data"
    root.mkdir()
    (root / "a.txt").write_text("x", encoding="utf-8")

    status, payload = _post(
        port,
        "/api/run",
        {
            "command": "inspect tree",
            "params": {"source": str(root)},
            "globals": {"allow_root": [str(root)], "format_value": "json"},
        },
    )
    assert status == 200
    assert payload["exit_code"] == 0
    assert payload["envelope"]["command"] == "inspect.tree"


def test_run_endpoint_rejects_missing_command(server: tuple[int, Path]) -> None:
    port, _ = server
    with pytest.raises(urllib.error.HTTPError) as exc:
        _post(port, "/api/run", {"params": {}})
    assert exc.value.code == 400


def test_static_assets_are_served(server: tuple[int, Path]) -> None:
    port, _ = server
    _, app_js = _get(port, "/static/app.js")
    _, style_css = _get(port, "/static/style.css")
    assert "/api/schema" in app_js
    assert "/api/run" in app_js
    assert "--accent" in style_css


def test_index_references_assets(server: tuple[int, Path]) -> None:
    port, _ = server
    _, body = _get(port, "/")
    assert "/static/app.js" in body
    assert "/static/style.css" in body
    assert 'id="sidebar"' in body


def test_browse_lists_directories(server: tuple[int, Path]) -> None:
    port, config_path = server
    root = config_path.parent / "tree"
    (root / "sub").mkdir(parents=True)
    (root / "file.txt").write_text("x", encoding="utf-8")
    _post(port, "/api/config", {"allowed_roots": [str(root)]})

    status, body = _get(port, f"/api/browse?path={quote(str(root))}")
    data = json.loads(body)
    assert status == 200
    assert data["directories"] == ["sub"]
    assert data["path"] == str(root)


def test_browse_rejects_outside_allowed(server: tuple[int, Path]) -> None:
    port, config_path = server
    allowed = config_path.parent / "allowed"
    allowed.mkdir()
    outside = config_path.parent / "outside"
    outside.mkdir()
    _post(port, "/api/config", {"allowed_roots": [str(allowed)]})

    with pytest.raises(urllib.error.HTTPError) as exc:
        _get(port, f"/api/browse?path={quote(str(outside))}")
    assert exc.value.code == 403
