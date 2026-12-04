"""Tests for the generic CLI introspection schema (Phase 2)."""

from __future__ import annotations

import json

from fs_tool.web.introspect import build_schema, schema_json


def _commands(schema: dict) -> dict[str, dict]:
    return {command["path"]: command for command in schema["commands"]}


def test_schema_has_version_globals_and_commands() -> None:
    schema = build_schema()
    assert schema["version"] == 1
    assert isinstance(schema["globals"], list)
    assert isinstance(schema["commands"], list)


def test_schema_lists_all_command_groups() -> None:
    paths = set(_commands(build_schema()))
    expected = {
        "inspect tree",
        "inspect info",
        "inspect analyze",
        "inspect inventory",
        "inspect read",
        "verify inventory",
        "verify tree",
        "write apply",
        "write mkdir",
        "write copy",
        "write move",
        "write rmdir",
        "photosort scan",
        "photosort group",
        "photosort apply",
        "find",
        "duplicates",
        "compare",
        "capabilities",
        "setup",
        "gui",
    }
    assert expected <= paths


def test_global_options_exclude_hidden_and_special() -> None:
    names = {param["name"] for param in build_schema()["globals"]}
    assert {"allow_root", "config", "format_value", "verbose"} <= names
    assert "install_completion" not in names
    assert "show_completion" not in names


def test_parameter_kinds_are_classified() -> None:
    commands = _commands(build_schema())
    tree = {param["name"]: param for param in commands["inspect tree"]["params"]}

    assert tree["source"]["is_argument"] is True
    assert tree["source"]["kind"] == "path"
    assert tree["source"]["required"] is True
    assert tree["dirs_only"]["kind"] == "flag"
    assert tree["max_depth"]["kind"] == "int"
    assert tree["ignore_dir"]["kind"] == "multiple"
    assert tree["ignore_dir"]["value_type"] == "str"
    assert tree["ignore_dir"]["multiple"] is True


def test_float_parameter_is_classified() -> None:
    commands = _commands(build_schema())
    group = {param["name"]: param for param in commands["photosort group"]["params"]}
    assert group["master_gps_dist"]["kind"] == "float"


def test_schema_json_is_valid() -> None:
    parsed = json.loads(schema_json())
    assert parsed["version"] == 1
    assert any(command["path"] == "inspect tree" for command in parsed["commands"])
