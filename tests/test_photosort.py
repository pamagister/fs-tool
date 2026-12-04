"""Tests for the photo organizer (fs_tool.core.photosort).

All tests use ``tmp_path`` and synthetic JPEG files with EXIF metadata;
no private user images are ever touched.
"""

from __future__ import annotations

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, date, datetime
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
    DEFAULT_MAX_INTERVAL_DAYS,
    DEFAULT_MIN_INTERVAL_DAYS,
    PLACEHOLDER,
    MoveOp,
    Photo,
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
    assert DEFAULT_MASTER_GAP == 1
    assert DEFAULT_MASTER_MAX_SPAN == 14
    assert DEFAULT_MASTER_GPS_DIST == 100
    assert DEFAULT_MIN_INTERVAL_DAYS == 3
    assert DEFAULT_MAX_INTERVAL_DAYS == 14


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


# --------------------------------------------------------------------------- #
# GPX track parsing
# --------------------------------------------------------------------------- #


def _write_gpx(tmp_path: Path, points: list[tuple[str, float, float]]) -> Path:
    """Write a minimal GPX 1.1 file with timestamped track points."""
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<gpx version="1.1" creator="test" xmlns="http://www.topografix.com/GPX/1/1">',
        "  <trk><trkseg>",
    ]
    for ts, lat, lon in points:
        lines.append(f'    <trkpt lat="{lat}" lon="{lon}"><time>{ts}</time></trkpt>')
    lines += ["  </trkseg></trk>", "</gpx>"]
    p = tmp_path / "track.gpx"
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


def test_parse_gpx_points(tmp_path: Path) -> None:
    from fs_tool.core.photosort.gps import parse_gpx_points

    gpx = _write_gpx(
        tmp_path,
        [
            ("2026-10-14T08:00:00Z", 40.93, 9.50),
            ("2026-10-14T10:00:00Z", 40.92, 9.49),
            ("2026-10-16T08:00:00Z", 52.52, 13.40),
        ],
    )
    pts = parse_gpx_points(gpx)
    assert len(pts) == 3
    assert pts[0] == (datetime(2026, 10, 14, 8, 0, tzinfo=UTC), 40.93, 9.50)
    assert pts[1] == (datetime(2026, 10, 14, 10, 0, tzinfo=UTC), 40.92, 9.49)
    assert pts[2] == (datetime(2026, 10, 16, 8, 0, tzinfo=UTC), 52.52, 13.40)


def test_parse_gpx_points_empty(tmp_path: Path) -> None:
    from fs_tool.core.photosort.gps import parse_gpx_points

    p = tmp_path / "empty.gpx"
    p.write_text("<gpx></gpx>", encoding="utf-8")
    assert parse_gpx_points(p) == []


def test_nearest_gpx_point() -> None:
    from fs_tool.core.photosort.gps import nearest_gpx_point, parse_gpx_points

    gpx = _write_gpx(
        Path("/tmp"),
        [
            ("2026-10-14T08:00:00Z", 40.93, 9.50),
            ("2026-10-14T12:00:00Z", 40.92, 9.49),
            ("2026-10-14T18:00:00Z", 52.52, 13.40),
        ],
    )
    pts = parse_gpx_points(gpx)
    # 11:00 is 1h from 12:00 and 3h from 08:00 -> picks 12:00 point.
    nearest = nearest_gpx_point(datetime(2026, 10, 14, 11, 0, tzinfo=UTC), pts)
    assert nearest == (40.92, 9.49)


# --------------------------------------------------------------------------- #
# Place name formatting
# --------------------------------------------------------------------------- #


def test_format_place_name_multiple_cities() -> None:
    from fs_tool.core.photosort.gps import format_place_name

    name = format_place_name(["Olbia", "Alghero", "Sassari"], ["Sardinien"], "Italien")
    assert name == "Olbia Alghero Sassari - Sardinien - Italien"


def test_format_place_name_germany_omits_country() -> None:
    from fs_tool.core.photosort.gps import format_place_name

    name = format_place_name(["Berlin"], [], "Deutschland")
    assert name == "Berlin"


def test_format_place_name_germany_omits_country_even_with_region() -> None:
    from fs_tool.core.photosort.gps import format_place_name

    name = format_place_name(["Berlin"], ["Berlin"], "Deutschland")
    assert name == "Berlin - Berlin"


def test_format_place_name_city_only() -> None:
    from fs_tool.core.photosort.gps import format_place_name

    assert format_place_name(["Olbia"], [], None) == "Olbia"


def test_format_place_name_no_parts_returns_none() -> None:
    from fs_tool.core.photosort.gps import format_place_name

    assert format_place_name([], [], None) is None


def test_format_place_name_falls_back_to_region_when_city_missing() -> None:
    """Desert / remote photos have no city but do have region + country."""
    from fs_tool.core.photosort.gps import format_place_name

    # No city, but region and country are present -> use them (never "None").
    assert format_place_name([], ["Al-Dschiza"], "Ägypten") == "Al-Dschiza - Ägypten"
    # Only country available.
    assert format_place_name([], [], "Ägypten") == "Ägypten"
    # Defensive: None entries in the lists are filtered out.
    assert format_place_name([None], [None], None) is None


def test_format_place_name_caps_number_of_cities() -> None:
    """A trip visiting many places lists at most three cities."""
    from fs_tool.core.photosort.gps import _MAX_NAME_CITIES, format_place_name

    many = ["A", "B", "C", "D", "E", "F", "G", "H"]
    name = format_place_name(many, [], None)
    assert name is not None
    used = name.split(" ")
    assert len(used) == _MAX_NAME_CITIES
    assert used == ["A", "B", "C"]


def test_format_place_name_truncates_overlong_names() -> None:
    """A very long region name is truncated to the byte cap (no OSError later)."""
    from fs_tool.core.photosort.gps import _MAX_NAME_BYTES, format_place_name

    long_region = "Sehr Lange Region Mit Vielen Worten " * 20
    name = format_place_name([], [long_region], "Land")
    assert name is not None
    assert len(name.encode("utf-8")) <= _MAX_NAME_BYTES


def test_format_place_name_sanitizes_path_chars() -> None:
    """Slashes and other unsafe chars become hyphens (no nested folders)."""
    from fs_tool.core.photosort.gps import format_place_name

    assert format_place_name(["Garz/Rügen"], [], None) == "Garz-Rügen"
    assert format_place_name([], ["A\\B"], "C/D") == "A-B - C-D"


def test_cluster_uses_region_when_city_missing(tmp_path: Path) -> None:
    """A cluster whose photos only resolve to region + country is named by them."""
    from fs_tool.core.photosort.plan import cluster_all_photos

    geocoder = _MockGeocoder({(29.18, 29.60): {"region": "Al-Dschiza", "country": "Ägypten"}})
    root = tmp_path
    p1 = _make_photo(root / "PXL_20260208_080000.jpg", datetime(2026, 2, 8, 8, 0), 29.18, 29.60)
    p2 = _make_photo(root / "PXL_20260208_090000.jpg", datetime(2026, 2, 8, 9, 0), 29.18, 29.60)

    events, _ = cluster_all_photos(
        root,
        [p1, p2],
        gap_days=1,
        max_span=14,
        gps_dist_km=100,
        min_interval_days=3,
        max_interval_days=14,
        geocoder=geocoder,
    )

    assert len(events) == 1
    assert "Al-Dschiza - Ägypten" in events[0].name
    assert "None" not in events[0].name
    assert PLACEHOLDER not in events[0].name


# --------------------------------------------------------------------------- #
# Place components from GPS (mock geocoder)
# --------------------------------------------------------------------------- #


class _MockGeocoder:
    """Deterministic mock geocoder returning fixed address components."""

    def __init__(self, mapping: dict[tuple[float, float], dict[str, str | None]]):
        self._mapping = mapping

    def reverse(
        self,
        ll: tuple[float, float],
        language: str = "de",
        exactly_one: bool = True,
    ):
        class _Loc:
            def __init__(self, addr):
                self.raw = {"address": addr}

        addr = self._mapping.get(ll, {})
        return _Loc(addr) if addr else None


def test_place_components_from_gps_multiple_cities() -> None:
    from fs_tool.core.photosort.gps import place_components_from_gps

    geocoder = _MockGeocoder(
        {
            (40.93, 9.50): {"city": "Olbia", "region": "Sardinien", "country": "Italien"},
            (40.92, 9.49): {"city": "Alghero", "region": "Sardinien", "country": "Italien"},
            (40.91, 9.48): {"city": "Sassari", "region": "Sardinien", "country": "Italien"},
        }
    )
    comps = place_components_from_gps(40.93, 9.50, geocoder)
    assert comps == {"city": "Olbia", "region": "Sardinien", "country": "Italien"}


def test_place_components_from_gps_no_geocoder() -> None:
    from fs_tool.core.photosort.gps import place_components_from_gps

    assert place_components_from_gps(40.93, 9.50, None) is None


# --------------------------------------------------------------------------- #
# Cached / throttled geocoder wrapper
# --------------------------------------------------------------------------- #


class _CountingGeocoder:
    """Fake inner geocoder that records calls and returns a fixed address."""

    def __init__(self) -> None:
        self.calls: list[tuple[float, float]] = []

    def reverse(self, query, language="de", exactly_one=True):
        self.calls.append(query)

        class _Loc:
            def __init__(self, q):
                self.raw = {
                    "address": {"city": f"city_{q[0]}_{q[1]}", "state": "R", "country": "X"}
                }

        return _Loc(query)


def test_geocoder_region_cache_reuses_within_radius(tmp_path: Path, monkeypatch) -> None:
    import fs_tool.core.photosort.gps as gpsmod

    monkeypatch.setattr(gpsmod.time, "sleep", lambda _s: None)
    inner = _CountingGeocoder()
    geo = gpsmod._CachedThrottledGeocoder(
        inner, tmp_path / "geo.json", radius_km=5.0, min_interval=0
    )

    r1 = geo.reverse((48.0, 12.0))
    # ~1 km north: within the 5 km region -> cached, no new network call.
    r2 = geo.reverse((48.009, 12.0))
    assert len(inner.calls) == 1
    assert r1.raw == r2.raw

    # ~11 km north: outside the region -> a second lookup happens.
    geo.reverse((48.1, 12.0))
    assert len(inner.calls) == 2


def test_geocoder_persists_regions_to_disk(tmp_path: Path, monkeypatch) -> None:
    import fs_tool.core.photosort.gps as gpsmod

    monkeypatch.setattr(gpsmod.time, "sleep", lambda _s: None)
    cache = tmp_path / "geo.json"

    inner1 = _CountingGeocoder()
    gpsmod._CachedThrottledGeocoder(inner1, cache, min_interval=0).reverse((48.0, 12.0))
    assert cache.exists()
    # Human-readable (indented) JSON, not a single line.
    assert "\n" in cache.read_text(encoding="utf-8")

    # A fresh wrapper loads the region from disk -> no new network call.
    inner2 = _CountingGeocoder()
    geo2 = gpsmod._CachedThrottledGeocoder(inner2, cache, min_interval=0)
    result = geo2.reverse((48.0, 12.0))
    assert len(inner2.calls) == 0
    assert result is not None and result.raw["address"]["city"].startswith("city_")


def test_geocoder_retries_then_returns_none(tmp_path: Path, monkeypatch) -> None:
    import fs_tool.core.photosort.gps as gpsmod

    monkeypatch.setattr(gpsmod.time, "sleep", lambda _s: None)

    class _FailGeocoder:
        def __init__(self) -> None:
            self.calls = 0

        def reverse(self, *args, **kwargs):
            self.calls += 1
            raise RuntimeError("boom")

    inner = _FailGeocoder()
    geo = gpsmod._CachedThrottledGeocoder(inner, tmp_path / "geo.json", min_interval=0, retries=3)
    assert geo.reverse((48.0, 12.0)) is None
    assert inner.calls == 3
    # Failed lookups are not persisted.
    assert not (tmp_path / "geo.json").exists()


# --------------------------------------------------------------------------- #
# Clustering with GPS jumps and place names
# --------------------------------------------------------------------------- #


def _make_photo(
    path: Path, dt: datetime, lat: float | None = None, lon: float | None = None
) -> Photo:
    iso = dt.date().isoformat()
    return Photo(str(path), "Camera", iso, "filename", dt, lat, lon)


def test_cluster_gps_jump_creates_new_event_with_place_names(tmp_path: Path) -> None:
    from fs_tool.core.photosort.plan import cluster_loose_master, derive_master_events

    geocoder = _MockGeocoder(
        {
            (40.93, 9.50): {"city": "Olbia", "region": "Sardinien", "country": "Italien"},
            (40.92, 9.49): {"city": "Alghero", "region": "Sardinien", "country": "Italien"},
            (40.91, 9.48): {"city": "Sassari", "region": "Sardinien", "country": "Italien"},
            (52.52, 13.40): {"city": "Berlin", "region": None, "country": "Deutschland"},
        }
    )

    root = tmp_path
    camera = root / "Camera"
    camera.mkdir()

    # Two days in Sardinia (close together), then a jump to Berlin.
    p1 = _make_photo(camera / "PXL_20261014_080000.jpg", datetime(2026, 10, 14, 8, 0), 40.93, 9.50)
    p2 = _make_photo(camera / "PXL_20261014_100000.jpg", datetime(2026, 10, 14, 10, 0), 40.92, 9.49)
    p3 = _make_photo(camera / "PXL_20261016_080000.jpg", datetime(2026, 10, 16, 8, 0), 52.52, 13.40)

    photos = [p1, p2, p3]
    # Ensure Camera is recognised as master source by having a date-prefixed event folder.
    (camera / "2026-03-10 Existing Event").mkdir()
    master_source, existing = derive_master_events(root, photos)
    assert master_source == "Camera"
    assert len(existing) == 1

    new_events, _ = cluster_loose_master(
        root,
        photos,
        master_source,
        existing,
        gap_days=2,
        max_span=14,
        gps_dist_km=100,
        min_interval_days=2,
        max_interval_days=24,
        gpx_points=[],
        geocoder=geocoder,
    )

    names = {e.name for e in new_events}
    assert len(new_events) == 2
    sardinia = [n for n in names if "Sardinien" in n]
    berlin = [n for n in names if "Berlin" in n]
    assert len(sardinia) == 1
    assert "Olbia Alghero" in sardinia[0]
    assert "Sardinien - Italien" in sardinia[0]
    assert len(berlin) == 1
    assert berlin[0].startswith("2026-10-16 Berlin")


def test_cluster_gps_jump_respected_min_interval_no_split(tmp_path: Path) -> None:
    """A GPS jump within min_interval_days must not split the cluster."""
    from fs_tool.core.photosort.plan import cluster_loose_master, derive_master_events

    geocoder = _MockGeocoder(
        {
            (40.93, 9.50): {"city": "Olbia", "region": "Sardinien", "country": "Italien"},
            (52.52, 13.40): {"city": "Berlin", "region": None, "country": "Deutschland"},
        }
    )

    root = tmp_path
    camera = root / "Camera"
    camera.mkdir()

    # Same day, GPS jump but min_interval_days=2 prevents split.
    p1 = _make_photo(camera / "a.jpg", datetime(2026, 10, 14, 8, 0), 40.93, 9.50)
    p2 = _make_photo(camera / "b.jpg", datetime(2026, 10, 14, 10, 0), 52.52, 13.40)

    photos = [p1, p2]
    (camera / "2026-03-10 Existing Event").mkdir()
    master_source, existing = derive_master_events(root, photos)
    new_events, _ = cluster_loose_master(
        root,
        photos,
        master_source,
        existing,
        gap_days=2,
        max_span=14,
        gps_dist_km=100,
        min_interval_days=2,  # need 2 days before GPS split allowed
        max_interval_days=24,
        gpx_points=[],
        geocoder=geocoder,
    )

    assert len(new_events) == 1  # GPS jump within min_interval_days -> no split
    assert "Olbia" in new_events[0].name
    assert "Berlin" in new_events[0].name
    assert "Sardinien - Italien" in new_events[0].name


def test_cluster_persists_gps_across_nogps_photos(tmp_path: Path) -> None:
    """A no-GPS photo must not break the GPS chain.

    Without persistence the last known GPS is reset to ``None`` on a no-GPS
    photo, so a later far-away GPS photo would not split.  With persistence the
    far jump is still detected and starts a new event.
    """
    from fs_tool.core.photosort.plan import cluster_all_photos

    geocoder = _MockGeocoder(
        {
            (40.93, 9.50): {"city": "Olbia", "region": "Sardinien", "country": "Italien"},
            (52.52, 13.40): {"city": "Berlin", "region": None, "country": "Deutschland"},
        }
    )

    root = tmp_path
    # Day 1 Sardinia (GPS), day 2 no GPS (bridge), day 3 Berlin (GPS, far away).
    p1 = _make_photo(root / "PXL_20261014_080000.jpg", datetime(2026, 10, 14, 8, 0), 40.93, 9.50)
    p2 = _make_photo(root / "PXL_20261015_080000.jpg", datetime(2026, 10, 15, 8, 0), None, None)
    p3 = _make_photo(root / "PXL_20261016_080000.jpg", datetime(2026, 10, 16, 8, 0), 52.52, 13.40)

    new_events, cluster_map = cluster_all_photos(
        root,
        [p1, p2, p3],
        gap_days=2,
        max_span=14,
        gps_dist_km=100,
        min_interval_days=2,  # cluster spans 2 days at the Berlin photo -> split allowed
        max_interval_days=24,
        geocoder=geocoder,
    )

    # The far GPS jump splits despite the no-GPS bridge photo.
    assert len(new_events) == 2
    assert cluster_map[p1.path][0] != cluster_map[p3.path][0]
    # The no-GPS bridge photo joins the first (Sardinia) cluster.
    assert cluster_map[p2.path][0] == cluster_map[p1.path][0]
    names = {e.name for e in new_events}
    assert any("Sardinien" in n for n in names)
    assert any("Berlin" in n for n in names)


def test_cluster_count_based_split(tmp_path: Path) -> None:
    """A GPS jump splits once the cluster holds enough photos, even within a day."""
    from fs_tool.core.photosort.plan import cluster_all_photos

    geocoder = _MockGeocoder(
        {
            (40.0, 9.0): {"city": "A", "region": "R", "country": "X"},
            (41.0, 9.0): {"city": "B", "region": "R", "country": "X"},
        }
    )
    root = tmp_path
    # 6 photos at A on one day (count threshold 5), then a 111 km jump to B.
    photos = [
        _make_photo(root / f"PXL_20260301_0{i}0000.jpg", datetime(2026, 3, 1, i, 0), 40.0, 9.0)
        for i in range(6)
    ]
    photos.append(
        _make_photo(root / "PXL_20260301_090000.jpg", datetime(2026, 3, 1, 9, 0), 41.0, 9.0)
    )

    events, cluster_map = cluster_all_photos(
        root,
        photos,
        gap_days=1,
        max_span=14,
        gps_dist_km=100,
        min_interval_days=10,  # span rule cannot fire (same day)
        max_interval_days=14,
        geocoder=geocoder,
        min_cluster_photos=5,
        far_gps_dist_km=1000,  # 111 km is not a "far" jump
        merge_below=0,
    )
    # Count rule splits A (6 photos) from B (1 photo).
    assert len(events) == 2
    assert cluster_map[photos[0].path][0] != cluster_map[photos[-1].path][0]


def test_cluster_far_jump_always_splits(tmp_path: Path) -> None:
    """A jump beyond far_gps_dist splits regardless of cluster age or size."""
    from fs_tool.core.photosort.plan import cluster_all_photos

    geocoder = _MockGeocoder(
        {
            (40.0, 9.0): {"city": "A", "region": "R", "country": "X"},
            (52.0, 13.0): {"city": "B", "region": "R", "country": "X"},
        }
    )
    root = tmp_path
    # 2 photos at A, then a ~1300 km jump to B on the same day.
    p1 = _make_photo(root / "a.jpg", datetime(2026, 3, 1, 8, 0), 40.0, 9.0)
    p2 = _make_photo(root / "b.jpg", datetime(2026, 3, 1, 9, 0), 52.0, 13.0)

    events, cluster_map = cluster_all_photos(
        root,
        [p1, p2],
        gap_days=1,
        max_span=14,
        gps_dist_km=100,
        min_interval_days=10,
        max_interval_days=14,
        geocoder=geocoder,
        min_cluster_photos=1000,
        far_gps_dist_km=300,
        merge_below=0,
    )
    assert len(events) == 2
    assert cluster_map[p1.path][0] != cluster_map[p2.path][0]


def test_merge_small_cluster_into_neighbour(tmp_path: Path) -> None:
    """A tiny cluster is folded into the nearest larger cluster."""
    from fs_tool.core.photosort.plan import cluster_all_photos

    geocoder = _MockGeocoder({})
    root = tmp_path
    # Large cluster: 10 photos on day 1-2. Tiny cluster: 2 photos on day 10.
    photos = [
        _make_photo(root / f"PXL_202603{d:02d}_0{i}0000.jpg", datetime(2026, 3, d, i))
        for d in (1, 2)
        for i in range(5)
    ]
    photos += [
        _make_photo(root / f"PXL_20260310_0{i}0000.jpg", datetime(2026, 3, 10, i)) for i in range(2)
    ]

    events, cluster_map = cluster_all_photos(
        root,
        photos,
        gap_days=2,
        max_span=14,
        gps_dist_km=100,
        min_interval_days=3,
        max_interval_days=24,
        geocoder=geocoder,
        min_cluster_photos=0,
        far_gps_dist_km=0,
        merge_below=5,  # the 2-photo cluster is below this
    )
    # Everything ends up in a single (merged) folder.
    assert len({cluster_map[p.path][0] for p in photos}) == 1


def test_cluster_max_interval_hard_cap(tmp_path: Path) -> None:
    """A cluster must not exceed max_interval_days from its start."""
    from fs_tool.core.photosort.plan import cluster_loose_master, derive_master_events

    geocoder = _MockGeocoder({})

    root = tmp_path
    camera = root / "Camera"
    camera.mkdir()

    # 30 days span with max_interval_days=7 -> multiple clusters.
    photos = [
        _make_photo(camera / f"PXL_202610{d:02d}_000000.jpg", datetime(2026, 10, d))
        for d in range(1, 31)
    ]
    (camera / "2026-03-10 Existing Event").mkdir()
    master_source, existing = derive_master_events(root, photos)
    new_events, _ = cluster_loose_master(
        root,
        photos,
        master_source,
        existing,
        gap_days=2,
        max_span=14,
        gps_dist_km=0,
        min_interval_days=2,
        max_interval_days=7,
        gpx_points=[],
        geocoder=geocoder,
    )

    assert len(new_events) > 1
    for ev in new_events:
        span = date.fromisoformat(ev.end).toordinal() - date.fromisoformat(ev.start).toordinal()
        assert span <= 7


# --------------------------------------------------------------------------- #
# build_plan end-to-end with GPX and geocode
# --------------------------------------------------------------------------- #


def test_photos_are_placed_by_date_when_no_gps(tmp_path: Path) -> None:
    """Photos without GPS fall back to date-based monthly/event windows."""
    from fs_tool.core.photosort.plan import build_plan

    camera = tmp_path / "Camera"
    camera.mkdir()
    e1 = camera / "2026-03-10 Event A"
    e1.mkdir()
    (e1 / "PXL_20260310_000000.jpg").write_bytes(b"\xff\xd8\xff")
    (e1 / "PXL_20260313_000000.jpg").write_bytes(b"\xff\xd8\xff")
    (camera / "PXL_20260312_000000.jpg").write_bytes(b"\xff\xd8\xff")  # loose, in event window

    signal = tmp_path / "Signal"
    signal.mkdir()
    (signal / "signal-2026-04-01-00-00-00.jpg").write_bytes(b"\xff\xd8\xff")  # leftover

    plan = build_plan(tmp_path)

    # The loose master image goes into the event window.
    assert any("PXL_20260312" in m.src for m in plan.moves if m.reason == "master-window")
    # The Signal leftover goes into a monthly folder.
    assert any("signal-2026-04-01" in m.src for m in plan.moves if m.reason == "monthly")


# --------------------------------------------------------------------------- #
# Markdown preview
# --------------------------------------------------------------------------- #


def test_render_plan_markdown_lists_events_and_files(tmp_path: Path) -> None:
    from fs_tool.core.photosort.plan import MoveOp, Plan, render_plan_markdown

    plan = Plan(
        root=str(tmp_path),
        photos=2,
        events=[],
        moves=[
            MoveOp(
                src=str(tmp_path / "a.jpg"),
                dst=str(tmp_path / "2026-01-06 Event A" / "a.jpg"),
                reason="event",
            ),
            MoveOp(
                src=str(tmp_path / "b.jpg"),
                dst=str(tmp_path / "2026-01-06 Event A" / "b.jpg"),
                reason="event",
            ),
        ],
        unassigned=[],
    )
    md = render_plan_markdown(plan)
    assert "## " in md
    assert "a.jpg" in md
    assert "b.jpg" in md


def test_render_plan_markdown_shows_already_in_place(tmp_path: Path) -> None:
    from fs_tool.core.photosort.plan import Event, Plan, render_plan_markdown

    plan = Plan(
        root=str(tmp_path),
        photos=1,
        events=[
            Event(
                name="2026-01-06 Event A",
                dir=str(tmp_path / "2026-01-06 Event A"),
                start="2026-01-06",
                end="2026-01-06",
                is_master=True,
            )
        ],
        moves=[],
        unassigned=[],
    )
    md = render_plan_markdown(plan)
    assert "already in place" in md


def test_cli_photosort_group_writes_preview(tmp_path: Path, cli: Any) -> None:
    _seed_photos(tmp_path)
    plan_path = tmp_path / "plan.json"
    preview_path = tmp_path / "preview.md"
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
            "--preview",
            str(preview_path),
        ],
    )
    assert code == EXIT_SUCCESS
    assert preview_path.exists()
    content = preview_path.read_text(encoding="utf-8")
    assert "## " in content
    assert "PXL_" in content or "signal-" in content
