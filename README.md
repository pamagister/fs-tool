<!-- This README.md is auto-generated from docs/index.md -->

# Welcome to fs-tool

fs-tool is a lightweight, secure and agent-friendly command-line application for analyzing,
organizing and restructuring local filesystems. It provides a reliable interface for inspecting
directory structures, understanding file contents and metadata, identifying duplicates, comparing
directory trees, and performing controlled file operations.

[![Github CI Status](https://github.com/pamagister/fs-tool/actions/workflows/main.yml/badge.svg)](https://github.com/pamagister/fs-tool/actions)
[![GitHub release](https://img.shields.io/github/v/release/pamagister/fs-tool)](https://github.com/pamagister/fs-tool/releases)
[![Read the Docs](https://readthedocs.org/projects/fs-tool/badge/?version=stable)](https://fs-tool.readthedocs.io/en/stable/)
[![License](https://img.shields.io/github/license/pamagister/fs-tool)](https://github.com/pamagister/fs-tool/blob/main/LICENSE)
[![GitHub issues](https://img.shields.io/github/issues/pamagister/fs-tool)](https://github.com/pamagister/fs-tool/issues)
[![PyPI](https://img.shields.io/pypi/v/fs-tool-cli)](https://pypi.org/project/fs-tool-cli/)
[![Downloads](https://pepy.tech/badge/fs-tool-cli)](https://pepy.tech/project/fs-tool-cli/)

## Documentation

- [Installation](docs/usage/installation.md) — get fs-tool running on a blank Windows or Linux machine (no Python or uv needed).
- [Command-line interface](docs/usage/cli.md) — commands, options and exit codes.
- [Web UI](docs/usage/webui.md) — local, schema-driven browser interface over the CLI.
- [Configuration](docs/usage/configuration.md) — TOML configuration and allowed roots.
- [Output formats](docs/usage/output.md) — JSON envelope and human-readable output.
- [Safety model](docs/usage/safety.md) — access restrictions, symlinks and write protection.
- [Setup](docs/usage/setup.md) — optional dependencies, capability setup and the YOLO model.
- [Examples](docs/usage/examples.md) — practical inspection, analysis and write workflows.
- [Architecture](docs/develop/architecture.md) — layers, modules and data model.
- [Contributing](docs/develop/contributing.md) — development setup, checks and conventions.
- [Funding](docs/funding/funding.md) — how to support the project.

## Quick start

On a **blank computer** with neither Python nor uv installed, follow the
step-by-step [installation guide](docs/usage/installation.md) first.

Install the published package and inspect a directory:

```bash
uv tool install fs-tool-cli
fs-tool inspect tree ~/Documents --plain
```

From a source checkout:

```bash
git clone https://github.com/pamagister/fs-tool.git
cd fs-tool
uv sync --all-groups
uv run fs-tool --help
```

## Photo organization (`fs-tool photosort`)

fs-tool can organize photos into dated event folders (`yyyy-mm-dd Title`), for example to merge a flat dump
(Signal exports, camera imports) into a curated library like your existing `2025/` and `2026/` folders.

The capture date is read from EXIF ``DateTimeOriginal`` first, falling back to the filename (useful for Signal
images whose filename carries the send time rather than the capture time), and finally to file mtime.

Workflow (plan-first, safe by default):

1. ``fs-tool photosort scan <root>`` — list photos with capture dates, origin and GPS.
2. ``fs-tool photosort group <root> --out plan.json`` — build a move/copy plan; nothing is changed on disk.
3. Review the plan, tune ``--master-gap`` / ``--master-gps-dist`` / ``--master-max-span`` /
   ``--min-interval`` / ``--max-interval`` and re-run until the clusters look right.
4. ``fs-tool photosort apply plan.json --apply --mode move`` (or ``--mode copy``) — execute;
   without ``--apply`` it is a dry run.

Capture date priority: EXIF ``DateTimeOriginal`` > filename > file mtime.

**Location-based clustering.**  GPS coordinates are read from EXIF by default.  A jump in GPS distance
beyond ``--master-gps-dist`` starts a new event folder — but only if the current cluster already spans
at least ``--min-interval`` days (default: 3).  A cluster may span at most ``--max-interval`` days
(default: 16, two weeks plus a weekend).  The last known GPS position is persisted across photos without GPS, so a run of
no-GPS photos does not break the location chain.  This guarantees temporal cohesion: photos are never
sorted purely by place; a GPS break merely marks where a new folder may begin.  Photos without GPS fall
back to date-based placement in existing event windows or monthly folders.

The defaults (``--master-gap 1`` / ``--min-interval 3`` / ``--max-interval 16``) were tuned against the
hand-maintained ``2026/`` library: treating those already-sorted photos as a flat, unsorted root and
re-clustering them reproduces the original folder grouping with ~52% exact date-prefix accuracy (up from
~27% with the previous defaults) while keeping ~82% group purity and the folder count close to the
original 36.

**Folder naming.**  Each cluster's folder name is built from the places visited in it, e.g.
``2026-10-14 Olbia Alghero Sassari - Sardinien - Italien``.  Cities are joined with spaces, then region
and country are appended separated by `` - ``.  For Germany the country name is omitted
(``Berlin`` not ``Berlin - Deutschland``).

The command reuses fs-tool's safety model (allowed roots, write roots, originals protection) and never overwrites
existing files.

## Project Vision

fs-tool should be useful both for interactive human users and for automated workflows. Its primary
purpose is to provide a reliable interface for inspecting directory structures, understanding file
contents and metadata, identifying duplicates, comparing directory trees, and performing controlled
file operations.

The primary use cases are:

- Understanding existing directory structures.
- Creating structured filesystem inventories.
- Collecting file metadata and identifying file types.
- Analyzing selected file formats and source code.
- Finding duplicate files.
- Comparing directory structures and file contents.
- Copying, moving and renaming files and directories.
  - Verifying the integrity of filesystem operations.   

## Guiding Principle

**The agent makes decisions; fs-tool provides the information and executes filesystem operations
safely and deterministically.**

The application must remain independent of any particular AI agent, MCP implementation or external
automation framework.

## Design Philosophy

- Prefer simplicity over unnecessary abstraction.
- Keep the Python filesystem core independent of the CLI.
- Use structured JSON output as the primary interface.
- Provide readable human-oriented output as an alternative.
- Make filesystem operations predictable, transparent and verifiable.
- Never silently overwrite or delete user data.
- Require explicit authorization for potentially risky operations.
- Favor deterministic results and reproducible inventories.
- Keep dependencies minimal.

## Scope

The initial release focuses exclusively on the filesystem CLI and its underlying Python library.
Agent orchestration, autonomous planning, MCP adapters and advanced LLM integrations are future
extensions and must not unnecessarily influence the initial architecture.
