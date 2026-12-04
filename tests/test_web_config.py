"""Tests for the web configuration writer and helpers (Phase 1)."""

from __future__ import annotations

from pathlib import Path

import pytest

from fs_tool.core.config import ConfigError, load_config, write_config
from fs_tool.web.config_io import config_payload, read_config, update_config


def test_write_config_round_trip(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    allowed = [tmp_path / "allowed"]
    write = [tmp_path / "allowed" / "sorted"]

    write_config(allowed, write, allow_manipulate_originals=True, config_path=config_path)
    config = load_config(config_path)

    assert config.allowed_roots == tuple(allowed)
    assert config.write_roots == tuple(write)
    assert config.allow_manipulate_originals is True


def test_write_config_defaults_write_roots_to_allowed(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    allowed = [tmp_path / "allowed"]

    write_config(allowed, config_path=config_path)
    config = load_config(config_path)

    assert config.write_roots == config.allowed_roots
    assert config.allow_manipulate_originals is False


def test_write_config_is_atomic_and_leaves_no_temp(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    write_config([tmp_path], config_path=config_path)

    assert config_path.is_file()
    assert not list(tmp_path.glob(".config.toml.tmp"))


def test_update_config_persists_changes(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    allowed = tmp_path / "allowed"
    allowed.mkdir()

    config = update_config(
        config_path,
        allowed_roots=[str(allowed)],
        allow_manipulate_originals=True,
    )

    assert config.allowed_roots == (allowed,)
    assert config.allow_manipulate_originals is True
    reloaded = read_config(config_path)
    assert reloaded.allowed_roots == (allowed,)


def test_update_config_rejects_write_roots_outside_allowed(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()

    with pytest.raises(ConfigError):
        update_config(
            config_path,
            allowed_roots=[str(allowed)],
            write_roots=[str(outside)],
        )

    # Nothing is written on invalid input.
    assert not config_path.exists()


def test_update_config_narrows_write_roots_when_allowed_shrinks(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    broad = tmp_path / "broad"
    nested = broad / "nested"
    nested.mkdir(parents=True)
    write_config([broad], config_path=config_path)

    config = update_config(config_path, allowed_roots=[str(nested)])

    # Write roots that fall outside the new allowed set are reset to allowed.
    assert config.write_roots == (nested,)


def test_config_payload_is_json_serializable(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    write_config([tmp_path], config_path=config_path)

    payload = config_payload(read_config(config_path))

    assert payload["config_path"] == str(config_path)
    assert payload["allowed_roots"] == [str(tmp_path)]
    assert payload["allow_manipulate_originals"] is False
