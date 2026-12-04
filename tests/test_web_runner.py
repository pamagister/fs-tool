"""Tests for the in-process command runner (Phase 3)."""

from __future__ import annotations

from pathlib import Path

import pytest

from fs_tool.web.runner import build_argv, run_command


def test_build_argv_orders_globals_command_and_params() -> None:
    argv = build_argv(
        "inspect tree",
        {
            "source": "/tmp/x",
            "max_depth": 1,
            "dirs_only": True,
            "ignore_dir": ["a", "b"],
            "sort_by": "name",
        },
        {"format_value": "json"},
    )
    assert argv == [
        "--json",
        "inspect",
        "tree",
        "/tmp/x",
        "--max-depth",
        "1",
        "--dirs-only",
        "--ignore-dir",
        "a",
        "--ignore-dir",
        "b",
        "--sort-by",
        "name",
    ]


def test_build_argv_omits_unset_flags_and_empty_lists() -> None:
    argv = build_argv("inspect tree", {"source": "/tmp/x"}, {})
    assert "--dirs-only" not in argv
    assert "--ignore-dir" not in argv
    # Default to JSON so the UI receives an envelope.
    assert argv[0] == "--json"


def test_build_argv_expands_globals() -> None:
    argv = build_argv(
        "find",
        {"source": "/tmp"},
        {"allow_root": ["/a", "/b"], "format_value": "plain", "verbose": True},
    )
    assert argv[:6] == ["--allow-root", "/a", "--allow-root", "/b", "--plain", "--verbose"]
    assert argv[6:] == ["find", "/tmp"]


def test_run_command_returns_envelope(tmp_path: Path) -> None:
    (tmp_path / "file.txt").write_text("hello", encoding="utf-8")

    result = run_command(
        "inspect tree",
        {"source": str(tmp_path)},
        {"allow_root": [str(tmp_path)], "format_value": "json"},
    )

    assert result["exit_code"] == 0
    assert result["envelope"] is not None
    assert result["envelope"]["success"] is True
    assert result["envelope"]["command"] == "inspect.tree"
    assert result["envelope"]["result"]["count"] == 1


def test_run_command_reports_outside_root(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()

    result = run_command(
        "inspect tree",
        {"source": str(outside)},
        {"allow_root": [str(allowed)], "format_value": "json"},
    )

    # Path validation aborts before an envelope is written; the CLI reports the
    # error on stderr and returns the access-denied exit code.
    assert result["exit_code"] == 3
    assert result["envelope"] is None
    assert "not allowed" in result["stderr"].lower()


def test_run_command_unknown_command_raises() -> None:
    with pytest.raises(KeyError):
        run_command("does not exist", {}, {})


def test_write_mkdir_dry_run_does_not_create(tmp_path: Path) -> None:
    target = tmp_path / "newdir"

    result = run_command(
        "write mkdir",
        {"destination": str(target), "dry_run": True},
        {"allow_root": [str(tmp_path)], "format_value": "json"},
    )

    assert result["exit_code"] == 0
    assert not target.exists()


def test_write_mkdir_executes_with_yes(tmp_path: Path) -> None:
    target = tmp_path / "newdir"

    result = run_command(
        "write mkdir",
        {"destination": str(target), "yes": True},
        {"allow_root": [str(tmp_path)], "format_value": "json"},
    )

    assert result["exit_code"] == 0
    assert target.is_dir()
