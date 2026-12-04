"""Execute a photo-organization plan: move or copy files to their targets.

Reuses fs-tool's safety model: sources are validated as readable (copy) or
destructible (move); destinations must lie within the write roots. Dry-run
by default; nothing is written unless explicitly authorized.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from fs_tool.core.errors import ErrorCode, FsToolError
from fs_tool.core.photosort.plan import Plan
from fs_tool.safety.validation import (
    validate_destructive_path,
    validate_path,
    validate_write_path,
)

MODE_MOVE = "move"
MODE_COPY = "copy"


def apply_plan(
    plan: Plan,
    *,
    allowed_roots: tuple[Path, ...],
    write_roots: tuple[Path, ...],
    mode: str = MODE_MOVE,
    dry_run: bool = True,
    yes: bool = False,
    allow_manipulate_originals: bool = False,
) -> dict[str, Any]:
    """Execute the plan and return a result dict.

    ``mode`` is ``"move"`` or ``"copy"``. ``dry_run=True`` performs a
    preflight check without writing anything.
    """
    if mode not in (MODE_MOVE, MODE_COPY):
        raise FsToolError(
            f"Invalid mode {mode!r}; use 'move' or 'copy'.",
            code=ErrorCode.INVALID_ARGUMENT,
        )

    executed = 0
    skipped = 0
    errors: list[str] = []
    operations: list[dict[str, Any]] = []

    for m in plan.moves:
        src = Path(m.src)
        dst = Path(m.dst)

        op: dict[str, Any] = {
            "src": str(src),
            "dst": str(dst),
            "reason": m.reason,
            "mode": mode,
            "dry_run": dry_run,
            "executed": False,
        }

        # Source validation.
        try:
            if mode == MODE_MOVE:
                src_path = validate_destructive_path(
                    src, allowed_roots, write_roots, allow_manipulate_originals
                )
            else:
                src_path = validate_path(src, allowed_roots)
        except FsToolError as exc:
            skipped += 1
            errors.append(f"{src}: {exc.message}")
            op["error"] = exc.message
            operations.append(op)
            continue

        # Destination validation.
        try:
            dst_path = validate_write_path(dst, allowed_roots, write_roots)
        except FsToolError as exc:
            skipped += 1
            errors.append(f"{dst}: {exc.message}")
            op["error"] = exc.message
            operations.append(op)
            continue

        if src_path == dst_path:
            skipped += 1
            errors.append(f"{src}: source and destination are the same path")
            op["error"] = "source and destination are the same path"
            operations.append(op)
            continue

        if not src_path.exists():
            skipped += 1
            errors.append(f"{src}: source does not exist")
            op["error"] = "source does not exist"
            operations.append(op)
            continue

        if dry_run:
            executed += 1
            op["executed"] = False
            op["would_execute"] = True
            operations.append(op)
            continue

        if mode == MODE_MOVE:
            try:
                dst_path.parent.mkdir(parents=True, exist_ok=True)
                if dst_path.exists():
                    skipped += 1
                    errors.append(f"{dst_path}: destination already exists")
                    op["error"] = "destination already exists"
                    operations.append(op)
                    continue
                shutil.move(str(src_path), str(dst_path))
                executed += 1
                op["executed"] = True
            except OSError as exc:
                skipped += 1
                errors.append(f"{src}: {exc.strerror or exc}")
                op["error"] = str(exc)
        else:  # MODE_COPY
            try:
                dst_path.parent.mkdir(parents=True, exist_ok=True)
                if dst_path.exists():
                    skipped += 1
                    errors.append(f"{dst_path}: destination already exists")
                    op["error"] = "destination already exists"
                    operations.append(op)
                    continue
                shutil.copy2(str(src_path), str(dst_path))
                executed += 1
                op["executed"] = True
            except OSError as exc:
                skipped += 1
                errors.append(f"{src}: {exc.strerror or exc}")
                op["error"] = str(exc)

        operations.append(op)

    return {
        "executed": executed,
        "skipped": skipped,
        "errors": errors,
        "operations": operations,
    }
