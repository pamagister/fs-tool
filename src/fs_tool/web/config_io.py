"""Configuration read/update helpers for the web UI.

These helpers wrap :mod:`fs_tool.core.config` so the web layer can read the
resolved configuration and persist changes to ``config.toml`` without
duplicating validation logic. All root validation is delegated to the core
loader/writer so the safety model stays authoritative.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fs_tool.core.config import AppConfig, ConfigError, load_config, write_config
from fs_tool.core.filesystem import normalize_path
from fs_tool.safety.validation import is_within_any


def read_config(config_path: str | Path | None = None) -> AppConfig:
    """Return the resolved configuration for ``config_path``."""
    return load_config(config_path=config_path)


def config_payload(config: AppConfig) -> dict[str, Any]:
    """Return a JSON-serializable view of the resolved configuration."""
    return {
        "config_path": str(config.config_path),
        "allowed_roots": [str(root) for root in config.allowed_roots],
        "write_roots": [str(root) for root in config.write_roots],
        "allow_manipulate_originals": config.allow_manipulate_originals,
    }


def update_config(
    config_path: str | Path | None,
    allowed_roots: Sequence[str] | None = None,
    write_roots: Sequence[str] | None = None,
    allow_manipulate_originals: bool | None = None,
) -> AppConfig:
    """Validate and persist configuration changes, returning the result.

    ``write_roots`` must lie within ``allowed_roots``. When
    ``allow_manipulate_originals`` is not provided the current value is kept.
    Raises :class:`ConfigError` (exit code 2) on invalid input without
    writing anything.
    """
    current = load_config(config_path=config_path)

    new_allowed = (
        tuple(dict.fromkeys(normalize_path(root) for root in allowed_roots))
        if allowed_roots is not None
        else current.allowed_roots
    )
    if not new_allowed:
        raise ConfigError("No allowed roots configured.")

    if write_roots is not None:
        new_write = tuple(dict.fromkeys(normalize_path(root) for root in write_roots))
        invalid = [root for root in new_write if not is_within_any(root, new_allowed)]
        if invalid:
            raise ConfigError(
                "write_roots must be within allowed_roots; "
                f"invalid: {', '.join(str(root) for root in invalid)}"
            )
    else:
        # Keep configured write roots only if still within the new allowed set.
        if all(is_within_any(root, new_allowed) for root in current.write_roots):
            new_write = current.write_roots
        else:
            new_write = new_allowed

    new_originals = (
        allow_manipulate_originals
        if allow_manipulate_originals is not None
        else current.allow_manipulate_originals
    )

    write_config(
        allowed_roots=new_allowed,
        write_roots=new_write,
        allow_manipulate_originals=new_originals,
        config_path=config_path,
    )
    return load_config(config_path=config_path)


def config_as_dict(config: AppConfig) -> dict[str, Any]:
    """Return the raw dataclass fields (kept for callers that need them)."""
    return asdict(config)
