"""In-process command runner for the web UI.

The runner turns generic form values into a canonical argv list, executes the
real CLI entry point in-process, and captures the JSON envelope plus any raw
streams. Because it calls :func:`fs_tool.cli.main`, the safety model and output
schema are never bypassed or duplicated.
"""

from __future__ import annotations

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from typing import Any, cast

from fs_tool.cli import main
from fs_tool.web.introspect import build_schema

# Cache the static schema; the CLI tree does not change at runtime.
_SCHEMA: dict[str, Any] | None = None


def _schema() -> dict[str, Any]:
    global _SCHEMA
    if _SCHEMA is None:
        _SCHEMA = build_schema()
    return _SCHEMA


def _find_command(command_path: str) -> dict[str, Any]:
    for command in _schema()["commands"]:
        if command["path"] == command_path:
            return cast(dict[str, Any], command)
    raise KeyError(f"Unknown command: {command_path!r}")


def _append_globals(argv: list[str], globals_payload: dict[str, Any]) -> None:
    """Append root-level global options in canonical order."""
    allow_root = globals_payload.get("allow_root") or []
    for root in allow_root:
        argv.extend(["--allow-root", str(root)])

    config = globals_payload.get("config")
    if config:
        argv.extend(["--config", str(config)])

    json_output = bool(globals_payload.get("json_output"))
    plain_output = bool(globals_payload.get("plain_output"))
    format_value = globals_payload.get("format_value") or "auto"

    if json_output:
        argv.append("--json")
    elif plain_output:
        argv.append("--plain")
    elif format_value == "json":
        argv.append("--json")
    elif format_value == "plain":
        argv.append("--plain")
    elif format_value in ("csv", "tsv"):
        argv.extend(["--format", format_value])
    else:
        # Default to JSON so the UI always receives a parseable envelope.
        argv.append("--json")

    if globals_payload.get("verbose"):
        argv.append("--verbose")


def _append_params(argv: list[str], command: dict[str, Any], params: dict[str, Any]) -> None:
    """Append command parameters in schema order from form values."""
    for spec in command["params"]:
        name = spec["name"]
        if name not in params:
            continue
        value = params[name]
        kind = spec["kind"]
        opts = spec["opts"]

        if spec["is_argument"]:
            if value is None or value == "":
                continue
            argv.append(str(value))
            continue

        if kind == "flag":
            if value:
                argv.append(opts[0])
            continue

        if kind == "multiple":
            for item in value or []:
                argv.extend([opts[0], str(item)])
            continue

        if value is None or value == "":
            continue
        argv.extend([opts[0], str(value)])


def build_argv(
    command_path: str,
    params: dict[str, Any],
    globals_payload: dict[str, Any] | None = None,
) -> list[str]:
    """Build a canonical argv list for ``command_path`` from form values."""
    command = _find_command(command_path)
    argv: list[str] = []
    _append_globals(argv, globals_payload or {})
    argv.extend(command_path.split())
    _append_params(argv, command, params)
    return argv


def _parse_envelope(stdout: str) -> dict[str, Any] | None:
    """Return the parsed JSON envelope from stdout, if present."""
    text = stdout.strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, dict) and ("schema_version" in parsed or "command" in parsed):
        return parsed
    return None


def run_command(
    command_path: str,
    params: dict[str, Any],
    globals_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute ``command_path`` in-process and return argv/exit/envelope/streams."""
    argv = build_argv(command_path, params, globals_payload)

    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        exit_code = main(argv)

    stdout = out.getvalue()
    stderr = err.getvalue()
    return {
        "argv": argv,
        "exit_code": exit_code,
        "envelope": _parse_envelope(stdout),
        "stdout": stdout,
        "stderr": stderr,
    }
