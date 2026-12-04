"""Tests for the photo organizer (fs_tool.core.photosort).

All tests use ``tmp_path`` and synthetic JPEG files with EXIF metadata;
no private user images are ever touched.
"""

from __future__ import annotations

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

from PIL import ExifTags, Image

from fs_tool.cli import (
    EXIT_INVALID_ARGS,
    EXIT_SUCCESS,
)
from fs_tool.core.photosort.apply import MODE_COPY, MODE_MOVE, apply_plan
from fs_tool.core.photosort.dates import (
    date_from_exif,
    date_from_name,
    datetime_from_name,
    photo_date,
)
from fs_tool.core.photosort.gps import gps_from_exif, haversine_km
from fs_tool.core.photosort.plan import (
    DEFAULT_MASTER_GAP,
    DEFAULT_MASTER_GPS_DIST,
    DEFAULT_MASTER_MAX_SPAN,
    PLACEHOLDER,
    MoveOp,
    Plan,
    build_plan,
    collision_free,
    scan,
)

# --------------------------------------------------------------------------- #
# Helpers: synthetic JPEG with EXIF
# --------------------------------------------------------------------------- #


def _make_jpeg(path: Path, *, date_str: str | None = None) -> None:
    """Create a minimal JPEG with optional EXIF DateTimeOriginal.

    GPS EXIF cannot be written with this Pillow build (no ``set_ifd``), so
    GPS is exercised through ``haversine_km`` directly and through the
    negative branch of ``gps_from_exif``.
    """
    im = Image.new("RGB", (8, 8), color="red")
    exif = im.getexif()
    if date_str is not None:
        exif[ExifTags.Base.DateTimeOriginal] = date_str
    im.save(path, exif=exif)


def _write_plan_json(tmp_path: Path, moves: list[dict[str, Any]]) -> Path:
    plan = {
        "root": str(tmp_path),
        "photos": len(moves),
        "events": [],
        "moves": moves,
        "unassigned": [],
    }
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(plan), encoding="utf-8")
    return p


# --------------------------------------------------------------------------- #
# Date extraction from filename
# --------------------------------------------------------------------------- #


def test_date_from_name_pxl() -> None:
    assert date_from_name("PXL_20260315_123000.jpg") == "2026-03-15"


def test_date_from_name_img() -> None:
    assert date_from_name("IMG_20260102.jpg") == "2026-01-02"


def test_date_from_name_signal() -> None:
    assert date_from_name("signal-2026-03-15-12-30-00.jpg") == "2026-03-15"


def test_date_from_name_iso_token() -> None:
    assert date_from_name("vacation-2026-07-04-beach.jpg") == "2026-07-04"


def test_date_from_name_compact_token() -> None:
    assert date_from_name("trip20260704.jpg") == "2026-07-04"


def test_date_from_name_no_date() -> None:
    assert date_from_name("dsc00123.jpg") is None


def test_datetime_from_name_signal_with_time() -> None:
    dt = datetime_from_name("signal-2026-03-15-12-30-00.jpg")
    assert dt is not None
    assert dt.year == 2026 and dt.month == 3 and dt.day == 15
    assert dt.hour == 12 and dt.minute == 30 and dt.second == 0


# --------------------------------------------------------------------------- #
# EXIF + priority (EXIF > filename > mtime)
# --------------------------------------------------------------------------- #


def test_photo_date_exif_priority(tmp_path: Path) -> None:
    """EXIF DateTimeOriginal wins over filename when both disagree."""
    p = tmp_path / "PXL_20200101_000000.jpg"
    _make_jpeg(p, date_str="2026:06:15 10:00:00")
    iso, origin = photo_date(p)
    assert iso == "2026-06-15"
    assert origin == "exif"


def test_photo_date_filename_fallback(tmp_path: Path) -> None:
    """Filename date is used when there is no EXIF."""
    p = tmp_path / "signal-2026-03-15-12-30-00.jpg"
    _make_jpeg(p)  # no EXIF date
    iso, origin = photo_date(p)
    assert iso == "2026-03-15"
    assert origin == "filename"


def test_photo_date_mtime_last_resort(tmp_path: Path) -> None:
    """File mtime is the last resort."""
    p = tmp_path / "dsc00123.jpg"
    p.write_bytes(b"\xff\xd8\xff\xe0")  # fake jpeg header, not parseable
    iso, origin = photo_date(p)
    assert origin == "mtime"


def test_date_from_exif_none_without_pillow_like_file(tmp_path: Path) -> None:
    p = tmp_path / "notanimage.txt"
    p.write_text("hello")
    assert date_from_exif(p) is None


# --------------------------------------------------------------------------- #
# GPS
# --------------------------------------------------------------------------- #


def test_gps_from_exif_absent(tmp_path: Path) -> None:
    p = tmp_path / "no_gps.jpg"
    _make_jpeg(p, date_str="2026:06:15 10:00:00")
    assert gps_from_exif(p) is None


def test_haversine_km_known_distance() -> None:
    # Berlin (52.52, 13.405) to Dresden (51.05, 13.737) ~ 165 km
    d = haversine_km((52.52, 13.405), (51.05, 13.737))
    assert 160 < d < 170


def test_haversine_km_same_point() -> None:
    assert haversine_km((51.05, 13.737), (51.05, 13.737)) == 0.0


# --------------------------------------------------------------------------- #
# Scan
# --------------------------------------------------------------------------- #


def test_scan_ignores_non_images(tmp_path: Path) -> None:
    (tmp_path / "a.jpg").write_bytes(b"\xff\xd8\xff")
    (tmp_path / "b.txt").write_text("not an image")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "c.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    photos = scan(tmp_path)
    assert len(photos) == 2
    sources = {p.source for p in photos}
    assert sources == {"", "sub"}


def test_scan_source_is_top_level_folder(tmp_path: Path) -> None:
    camera = tmp_path / "Camera"
    camera.mkdir()
    (camera / "a.jpg").write_bytes(b"\xff\xd8\xff")
    signal = tmp_path / "Signal"
    signal.mkdir()
    (signal / "b.jpg").write_bytes(b"\xff\xd8\xff")
    photos = scan(tmp_path)
    sources = {p.source for p in photos}
    assert sources == {"Camera", "Signal"}


def test_scan_ignores_aux_by_default(tmp_path: Path) -> None:
    aux = tmp_path / ".aux"
    aux.mkdir()
    (aux / "hidden.jpg").write_bytes(b"\xff\xd8\xff")
    (tmp_path / "visible.jpg").write_bytes(b"\xff\xd8\xff")
    photos = scan(tmp_path)
    assert len(photos) == 1
    assert photos[0].path.endswith("visible.jpg")


# --------------------------------------------------------------------------- #
# Build plan
# --------------------------------------------------------------------------- #


def _seed_photos(root: Path) -> None:
    """Create a Camera master with events + loose images, and Signal images.

    Images inside event folders carry a date in their filename so the event
    window is derived from them rather than from mtime. Event A spans
    2026-03-10 to 2026-03-13 so that 2026-03-11 and 2026-03-12 fall inside.
    """
    camera = root / "Camera"
    e1 = camera / "2026-03-10 Event A"
    e1.mkdir(parents=True)
    (e1 / "PXL_20260310_000000.jpg").write_bytes(b"\xff\xd8\xff")
    (e1 / "PXL_20260313_000000.jpg").write_bytes(b"\xff\xd8\xff")  # widens window to 03-13
    e2 = camera / "2026-03-20 Event B"
    e2.mkdir(parents=True)
    (e2 / "PXL_20260320_000000.jpg").write_bytes(b"\xff\xd8\xff")

    # Loose master images directly in Camera root
    (camera / "PXL_20260312_000000.jpg").write_bytes(b"\xff\xd8\xff")  # in event A window
    (camera / "PXL_20260325_000000.jpg").write_bytes(b"\xff\xd8\xff")  # new cluster

    signal = root / "Signal"
    signal.mkdir()
    (signal / "signal-2026-03-11-00-00-00.jpg").write_bytes(b"\xff\xd8\xff")  # in event A
    (signal / "signal-2026-04-01-00-00-00.jpg").write_bytes(b"\xff\xd8\xff")  # leftover -> monthly


def test_build_plan_derives_master_and_events(tmp_path: Path) -> None:
    _seed_photos(tmp_path)
    plan = build_plan(tmp_path)
    assert plan.photos == 7
    master_events = [e for e in plan.events if e.is_master]
    names = {e.name for e in master_events}
    assert "2026-03-10 Event A" in names
    assert "2026-03-20 Event B" in names


def test_build_plan_loose_master_in_window_moves_to_event(tmp_path: Path) -> None:
    _seed_photos(tmp_path)
    plan = build_plan(tmp_path)
    loose_moves = [m for m in plan.moves if m.reason == "master-window"]
    assert any("PXL_20260312_000000.jpg" in m.src for m in loose_moves)


def test_build_plan_loose_master_cluster_placeholder(tmp_path: Path) -> None:
    _seed_photos(tmp_path)
    plan = build_plan(tmp_path)
    placeholder_events = [e for e in plan.events if PLACEHOLDER in e.name]
    assert len(placeholder_events) >= 1
    loose_moves = [m for m in plan.moves if m.reason == "master-loose"]
    assert len(loose_moves) >= 1


def test_build_plan_secondary_to_event_and_monthly(tmp_path: Path) -> None:
    _seed_photos(tmp_path)
    plan = build_plan(tmp_path)
    event_moves = [m for m in plan.moves if m.reason == "event-window"]
    monthly_moves = [m for m in plan.moves if m.reason == "monthly"]
    assert any("signal-2026-03-11" in m.src for m in event_moves)
    assert any("signal-2026-04-01" in m.src for m in monthly_moves)


def test_build_plan_configurable_tolerances(tmp_path: Path) -> None:
    _seed_photos(tmp_path)
    plan_tight = build_plan(tmp_path, master_gap=0, master_max_span=0, master_gps_dist=0)
    plan_loose = build_plan(tmp_path, master_gap=30, master_max_span=60, master_gps_dist=1000)
    ph_tight = [e for e in plan_tight.events if PLACEHOLDER in e.name]
    ph_loose = [e for e in plan_loose.events if PLACEHOLDER in e.name]
    assert len(ph_loose) <= len(ph_tight)


def test_build_plan_defaults_match_constants() -> None:
    assert DEFAULT_MASTER_GAP == 2
    assert DEFAULT_MASTER_MAX_SPAN == 14
    assert DEFAULT_MASTER_GPS_DIST == 100


# --------------------------------------------------------------------------- #
# collision_free
# --------------------------------------------------------------------------- #


def test_collision_free_no_collision(tmp_path: Path) -> None:
    dst = tmp_path / "photo.jpg"
    assert collision_free(dst, set()) == str(dst)


def test_collision_free_with_collision(tmp_path: Path) -> None:
    dst = tmp_path / "photo.jpg"
    dst.write_text("x")
    result = collision_free(dst, set())
    assert result != str(dst)
    assert result.endswith("photo_1.jpg")


# --------------------------------------------------------------------------- #
# Apply (dry-run and real)
# --------------------------------------------------------------------------- #


def _setup_roots(tmp_path: Path) -> tuple[tuple[Path, ...], tuple[Path, ...]]:
    return (tmp_path,), (tmp_path,)


def test_apply_dry_run_does_not_write(tmp_path: Path) -> None:
    allowed, write = _setup_roots(tmp_path)
    src = tmp_path / "source.jpg"
    src.write_bytes(b"\xff\xd8\xff")
    dst_dir = tmp_path / "dest"
    dst_dir.mkdir()
    moves = [MoveOp(src=str(src), dst=str(dst_dir / "source.jpg"), reason="test")]
    plan = Plan(root=str(tmp_path), photos=1, events=[], moves=moves, unassigned=[])

    result = apply_plan(
        plan,
        allowed_roots=allowed,
        write_roots=write,
        mode=MODE_MOVE,
        dry_run=True,
        yes=False,
    )
    assert result["executed"] == 1
    assert result["skipped"] == 0
    assert result["errors"] == []
    # Nothing moved on disk.
    assert src.exists()
    assert not (dst_dir / "source.jpg").exists()


def test_apply_move_for_real(tmp_path: Path) -> None:
    allowed, write = _setup_roots(tmp_path)
    src = tmp_path / "source.jpg"
    src.write_bytes(b"\xff\xd8\xff")
    dst_dir = tmp_path / "dest"
    dst_dir.mkdir()
    moves = [MoveOp(src=str(src), dst=str(dst_dir / "source.jpg"), reason="test")]
    plan = Plan(root=str(tmp_path), photos=1, events=[], moves=moves, unassigned=[])

    result = apply_plan(
        plan,
        allowed_roots=allowed,
        write_roots=write,
        mode=MODE_MOVE,
        dry_run=False,
        yes=True,
    )
    assert result["executed"] == 1
    assert not src.exists()
    assert (dst_dir / "source.jpg").exists()


def test_apply_copy_for_real_keeps_source(tmp_path: Path) -> None:
    allowed, write = _setup_roots(tmp_path)
    src = tmp_path / "source.jpg"
    src.write_bytes(b"\xff\xd8\xff")
    dst_dir = tmp_path / "dest"
    dst_dir.mkdir()
    moves = [MoveOp(src=str(src), dst=str(dst_dir / "source.jpg"), reason="test")]
    plan = Plan(root=str(tmp_path), photos=1, events=[], moves=moves, unassigned=[])

    result = apply_plan(
        plan,
        allowed_roots=allowed,
        write_roots=write,
        mode=MODE_COPY,
        dry_run=False,
        yes=True,
    )
    assert result["executed"] == 1
    assert src.exists()  # source kept
    assert (dst_dir / "source.jpg").exists()


def test_apply_does_not_overwrite_existing_destination(tmp_path: Path) -> None:
    allowed, write = _setup_roots(tmp_path)
    src = tmp_path / "source.jpg"
    src.write_bytes(b"new")
    dst_dir = tmp_path / "dest"
    dst_dir.mkdir()
    existing = dst_dir / "source.jpg"
    existing.write_text("old")
    moves = [MoveOp(src=str(src), dst=str(existing), reason="test")]
    plan = Plan(root=str(tmp_path), photos=1, events=[], moves=moves, unassigned=[])

    result = apply_plan(
        plan,
        allowed_roots=allowed,
        write_roots=write,
        mode=MODE_MOVE,
        dry_run=False,
        yes=True,
    )
    assert result["executed"] == 0
    assert result["skipped"] == 1
    assert existing.read_text() == "old"  # untouched
    assert src.exists()  # not moved


def test_apply_rejects_outside_write_root(tmp_path: Path) -> None:
    allowed = (tmp_path,)
    outside = tmp_path.parent / "outside-root"
    outside.mkdir(exist_ok=True)
    write = (tmp_path,)  # outside is NOT a write root
    src = tmp_path / "source.jpg"
    src.write_bytes(b"\xff\xd8\xff")
    moves = [MoveOp(src=str(src), dst=str(outside / "source.jpg"), reason="test")]
    plan = Plan(root=str(tmp_path), photos=1, events=[], moves=moves, unassigned=[])

    result = apply_plan(
        plan,
        allowed_roots=allowed,
        write_roots=write,
        mode=MODE_MOVE,
        dry_run=False,
        yes=True,
    )
    assert result["executed"] == 0
    assert result["skipped"] == 1
    assert len(result["errors"]) == 1


# --------------------------------------------------------------------------- #
# CLI end-to-end
# --------------------------------------------------------------------------- #


def run_cli(cli: Any, argv: list[str]) -> tuple[int, str]:
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli(argv)
    return code, out.getvalue()


def test_cli_photosort_scan(tmp_path: Path, cli: Any) -> None:
    (tmp_path / "PXL_20260315_000000.jpg").write_bytes(b"\xff\xd8\xff")
    code, out = run_cli(
        cli,
        ["--allow-root", str(tmp_path), "photosort", "scan", str(tmp_path)],
    )
    assert code == EXIT_SUCCESS
    assert "2026-03-15" in out


def test_cli_photosort_group_writes_plan(tmp_path: Path, cli: Any) -> None:
    _seed_photos(tmp_path)
    plan_path = tmp_path / "photosort-plan.json"
    code, out = run_cli(
        cli,
        [
            "--allow-root",
            str(tmp_path),
            "photosort",
            "group",
            str(tmp_path),
            "--out",
            str(plan_path),
        ],
    )
    assert code == EXIT_SUCCESS
    assert plan_path.exists()
    data = json.loads(plan_path.read_text(encoding="utf-8"))
    assert data["photos"] == 7
    assert len(data["moves"]) > 0


def test_cli_photosort_apply_dry_run(tmp_path: Path, cli: Any) -> None:
    _seed_photos(tmp_path)
    plan_path = tmp_path / "plan.json"
    run_cli(
        cli,
        [
            "--allow-root",
            str(tmp_path),
            "photosort",
            "group",
            str(tmp_path),
            "--out",
            str(plan_path),
        ],
    )
    # Dry run (no --apply): nothing changes.
    before = {p.name for p in (tmp_path / "Camera").iterdir() if p.is_file()}
    code, out = run_cli(
        cli,
        ["--allow-root", str(tmp_path), "photosort", "apply", str(plan_path)],
    )
    assert code == EXIT_SUCCESS
    after = {p.name for p in (tmp_path / "Camera").iterdir() if p.is_file()}
    assert before == after  # dry run changed nothing


def test_cli_photosort_apply_move_for_real(tmp_path: Path, cli: Any) -> None:
    _seed_photos(tmp_path)
    plan_path = tmp_path / "plan.json"
    run_cli(
        cli,
        [
            "--allow-root",
            str(tmp_path),
            "photosort",
            "group",
            str(tmp_path),
            "--out",
            str(plan_path),
        ],
    )
    code, out = run_cli(
        cli,
        [
            "--allow-root",
            str(tmp_path),
            "photosort",
            "apply",
            str(plan_path),
            "--apply",
            "--mode",
            "move",
        ],
    )
    assert code == EXIT_SUCCESS
    # The loose PXL image that fell into an event window should now be inside it.
    event_a = tmp_path / "Camera" / "2026-03-10 Event A"
    assert (event_a / "PXL_20260312_000000.jpg").exists()


def test_cli_photosort_apply_copy_for_real(tmp_path: Path, cli: Any) -> None:
    _seed_photos(tmp_path)
    plan_path = tmp_path / "plan.json"
    run_cli(
        cli,
        [
            "--allow-root",
            str(tmp_path),
            "photosort",
            "group",
            str(tmp_path),
            "--out",
            str(plan_path),
        ],
    )
    code, out = run_cli(
        cli,
        [
            "--allow-root",
            str(tmp_path),
            "photosort",
            "apply",
            str(plan_path),
            "--apply",
            "--mode",
            "copy",
        ],
    )
    assert code == EXIT_SUCCESS
    # Source kept, copy created.
    assert (tmp_path / "Camera" / "PXL_20260312_000000.jpg").exists()
    event_a = tmp_path / "Camera" / "2026-03-10 Event A"
    assert (event_a / "PXL_20260312_000000.jpg").exists()


def test_cli_photosort_invalid_mode(tmp_path: Path, cli: Any) -> None:
    plan_path = _write_plan_json(tmp_path, [])
    code, out = run_cli(
        cli,
        ["--allow-root", str(tmp_path), "photosort", "apply", str(plan_path), "--mode", "bogus"],
    )
    assert code == EXIT_INVALID_ARGS
