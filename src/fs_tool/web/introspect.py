"""Generic CLI parameter schema derived from the Typer/Click command tree.

The web UI renders its forms from this schema, so the interface stays in sync
with the CLI automatically. No per-command metadata is maintained by hand.
"""

from __future__ import annotations

from typing import Any

import click
from typer.main import get_command

from fs_tool.cli import app

SCHEMA_VERSION = 1

# Root-level options that are handled specially by the CLI and are not part of
# the generic per-command parameter surface.
_HIDDEN_GLOBAL_NAMES = frozenset(
    {"install_completion", "show_completion", "version", "show_config"}
)


def _param_kind(param: click.Parameter) -> str:
    """Classify a Click parameter into a coarse UI input kind."""
    if getattr(param, "is_flag", False):
        return "flag"
    type_name = getattr(param.type, "name", "text")
    if type_name in ("integer", "integer range"):
        return "int"
    if type_name in ("float", "float range"):
        return "float"
    if type_name == "path":
        return "path"
    return "str"


def _serialize_param(param: click.Parameter) -> dict[str, Any]:
    """Return a JSON-serializable description of one Click parameter."""
    is_argument = isinstance(param, click.Argument)
    kind = _param_kind(param)
    multiple = bool(getattr(param, "multiple", False))
    choices = getattr(param.type, "choices", None)
    default = param.default
    if isinstance(default, list | tuple):
        default = list(default)
    payload: dict[str, Any] = {
        "name": param.name,
        "opts": list(getattr(param, "opts", []) or []),
        "help": getattr(param, "help", None) or "",
        "required": bool(param.required),
        "default": default,
        "kind": kind,
        "value_type": kind,
        "multiple": multiple,
        "is_argument": is_argument,
        "choices": [str(choice) for choice in choices] if choices else None,
        "min": getattr(param.type, "min", None),
        "max": getattr(param.type, "max", None),
    }
    if multiple:
        # A repeatable option is rendered as a list of its base scalar type.
        payload["kind"] = "multiple"
    return payload


def _serialize_command(command: click.Command, path: str, group: str | None) -> dict[str, Any]:
    """Return a JSON-serializable description of one leaf command."""
    params = [
        _serialize_param(param) for param in command.params if not getattr(param, "hidden", False)
    ]
    return {
        "path": path,
        "name": command.name,
        "group": group,
        "help": command.help or "",
        "params": params,
    }


def build_schema() -> dict[str, Any]:
    """Walk the Typer/Click tree and return the generic schema document."""
    root = get_command(app)

    globals_payload = [
        _serialize_param(param)
        for param in root.params
        if not getattr(param, "hidden", False) and param.name not in _HIDDEN_GLOBAL_NAMES
    ]

    commands: list[dict[str, Any]] = []

    def walk(command: click.Command, prefix: str, group: str | None) -> None:
        if isinstance(command, click.Group):
            for sub in command.commands.values():
                child_prefix = f"{prefix} {sub.name}".strip()
                walk(sub, child_prefix, group or sub.name)
            return
        commands.append(_serialize_command(command, prefix, group))

    walk(root, "", None)

    return {
        "version": SCHEMA_VERSION,
        "globals": globals_payload,
        "commands": commands,
    }


def schema_json() -> str:
    """Return the schema document as a JSON string."""
    import json

    return json.dumps(build_schema())
