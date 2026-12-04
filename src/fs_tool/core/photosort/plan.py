"""Plan building for photo organization.

Scans a root directory, derives event windows from date-prefixed master
folders, clusters loose master images into placeholder events, assigns
secondary sources (e.g. Signal) to event windows, and leftovers to monthly
folders. Produces a move/copy plan without touching the filesystem.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from fs_tool.core.photosort.dates import datetime_from_name, photo_date
from fs_tool.core.photosort.gps import gps_from_exif, haversine_km

IMAGE_EXTS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".heic",
    ".heif",
    ".gif",
    ".bmp",
    ".tiff",
    ".tif",
    ".webp",
    ".mp4",
    ".mov",
    ".m4v",
    ".avi",
    ".mkv",
}

RE_FOLDER_DATE = re.compile(r"^(\d{4})-(\d{2})(?:-(\d{2}))?")

DEFAULT_MASTER_GAP = 2  # days
DEFAULT_MASTER_MAX_SPAN = 14  # days
DEFAULT_MASTER_GPS_DIST = 100  # km; 0 disables GPS-based splitting
PLACEHOLDER = "Unbenannt"


@dataclass
class Photo:
    path: str
    source: str
    date: str
    date_origin: str


@dataclass
class Event:
    name: str
    dir: str
    start: str
    end: str
    is_master: bool


@dataclass
class MoveOp:
    src: str
    dst: str
    reason: str


@dataclass
class Plan:
    root: str
    photos: int = 0
    events: list[Event] = field(default_factory=list)
    moves: list[MoveOp] = field(default_factory=list)
    unassigned: list[str] = field(default_factory=list)


def is_image(path: Path) -> bool:
    return path.suffix.lower() in IMAGE_EXTS


def scan(root: Path, ignore_aux: bool = True) -> list[Photo]:
    """Scan ``root`` for photos and extract capture dates."""
    photos: list[Photo] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dp = Path(dirpath)
        if ignore_aux:
            dirnames[:] = [d for d in dirnames if d != ".aux"]
        rel = dp.relative_to(root)
        source = rel.parts[0] if rel.parts else ""
        for fn in filenames:
            p = dp / fn
            if not is_image(p):
                continue
            iso, origin = photo_date(p)
            photos.append(Photo(str(p), source, iso, origin))
    return photos


def month_bounds(y: int, m: int) -> tuple[str, str]:
    start = date(y, m, 1)
    end = (date(y, m, 1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return start.isoformat(), end.isoformat()


def _span(s: str, e: str) -> int:
    return date.fromisoformat(e).toordinal() - date.fromisoformat(s).toordinal()


def _narrowest(matches: list[Event]) -> Event:
    matches.sort(key=lambda e: (_span(e.start, e.end), e.start, e.name))
    return matches[0]


def derive_master_events(
    root: Path, photos: list[Photo], ignore_aux: bool = True
) -> tuple[str, list[Event]]:
    """Derive the master source and its existing event windows."""
    sources = sorted({p.source for p in photos})
    master_source = ""
    for src in sources:
        sdir = root / src
        if not sdir.is_dir():
            continue
        for child in sdir.iterdir():
            if child.is_dir() and child.name != ".aux" and RE_FOLDER_DATE.match(child.name):
                master_source = src
                break
        if master_source:
            break
    if not master_source:
        return "", []

    events: list[Event] = []
    sdir = root / master_source
    for child in sorted(sdir.iterdir()):
        if not child.is_dir() or child.name == ".aux":
            continue
        m = RE_FOLDER_DATE.match(child.name)
        if not m:
            continue
        y, mo = int(m.group(1)), int(m.group(2))
        d = m.group(3)
        if mo == 0:
            continue
        if d:
            start = _valid_date(y, mo, int(d))
            if not start:
                continue
            end = start
        else:
            start, end = month_bounds(y, mo)
        dates = [
            p.date for p in photos if p.source == master_source and Path(p.path).parent == child
        ]
        if dates:
            mn, mx = min(dates), max(dates)
            if mn < start:
                start = mn
            if mx > end:
                end = mx
        events.append(Event(child.name, str(child), start, end, True))
    return master_source, events


def _valid_date(y: int, m: int, d: int) -> str | None:
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def cluster_loose_master(
    root: Path,
    photos: list[Photo],
    master_source: str,
    existing: list[Event],
    gap_days: int,
    max_span: int,
    gps_dist_km: float,
) -> tuple[list[Event], dict[str, tuple[str, str]]]:
    """Cluster loose master images into placeholder events.

    Returns (new_events, loose_map) where loose_map maps a loose photo path to
    (target_dir, reason).
    """
    if not master_source:
        return [], {}
    mroot = root / master_source
    loose = [p for p in photos if p.source == master_source and Path(p.path).parent == mroot]
    loose_map: dict[str, tuple[str, str]] = {}
    remaining: list[Photo] = []
    for p in loose:
        matches = [e for e in existing if e.start <= p.date <= e.end]
        if matches:
            loose_map[p.path] = (_narrowest(matches).dir, "master-window")
        else:
            remaining.append(p)

    items = []
    for p in remaining:
        dt = datetime_from_name(Path(p.path).name) or datetime.fromisoformat(p.date)
        gps = gps_from_exif(Path(p.path)) if gps_dist_km else None
        items.append((dt, p, gps))
    items.sort(key=lambda t: (t[0], t[1].path))

    clusters: list[list[tuple[Any, ...]]] = []
    cur: list[tuple[Any, ...]] = []
    prev_dt: datetime | None = None
    prev_gps: tuple[float, float] | None = None
    for dt, p, gps in items:
        split = False
        if cur:
            if (dt - cur[0][0]).days > max_span:
                split = True
            if prev_dt is not None and (dt - prev_dt).days > gap_days:
                split = True
            if gps_dist_km and gps and prev_gps and haversine_km(prev_gps, gps) > gps_dist_km:
                split = True
        if split and cur:
            clusters.append(cur)
            cur = []
        cur.append((dt, p, gps))
        if gps:
            prev_gps = gps
        prev_dt = dt
    if cur:
        clusters.append(cur)

    new_events: list[Event] = []
    for cl in clusters:
        start, end = cl[0][1].date, cl[-1][1].date
        name = f"{start} {PLACEHOLDER}"
        d = mroot / name
        new_events.append(Event(name, str(d), start, end, True))
        for _dt, p, _gps in cl:
            loose_map[p.path] = (str(d), "master-loose")
    return new_events, loose_map


def assign_secondary(
    photos: list[Photo], master_source: str, events: list[Event]
) -> tuple[dict[str, str], list[Photo]]:
    """Assign secondary-source photos to the narrowest containing event window."""
    assignment: dict[str, str] = {}
    unassigned: list[Photo] = []
    for p in photos:
        if p.source == master_source:
            continue
        matches = [e for e in events if e.start <= p.date <= e.end]
        if matches:
            assignment[p.path] = _narrowest(matches).dir
        else:
            unassigned.append(p)
    return assignment, unassigned


def monthly_events(root: Path, unassigned: list[Photo], monthly_parent: str) -> list[Event]:
    by_month: dict[str, list[Photo]] = {}
    for p in unassigned:
        by_month.setdefault(p.date[:7], []).append(p)
    events: list[Event] = []
    parent = root / monthly_parent if monthly_parent else root
    for ym in sorted(by_month):
        start, end = month_bounds(int(ym[:4]), int(ym[5:7]))
        events.append(Event(ym, str(parent / ym), start, end, False))
    return events


def collision_free(dst: Path, used: set[str]) -> str:
    if not dst.exists() and str(dst) not in used:
        return str(dst)
    stem, suf = dst.stem, dst.suffix
    i = 1
    while True:
        cand = dst.with_name(f"{stem}_{i}{suf}")
        if not cand.exists() and str(cand) not in used:
            return str(cand)
        i += 1


def _make_move(src: str, target_dir: str, reason: str, used: set[str]) -> MoveOp:
    dst = Path(target_dir) / Path(src).name
    dst_s = collision_free(dst, used)
    used.add(dst_s)
    return MoveOp(src=src, dst=dst_s, reason=reason)


def build_plan(
    root: Path,
    monthly_parent: str = "",
    ignore_aux: bool = True,
    master_gap: int = DEFAULT_MASTER_GAP,
    master_max_span: int = DEFAULT_MASTER_MAX_SPAN,
    master_gps_dist: float = DEFAULT_MASTER_GPS_DIST,
) -> Plan:
    """Build a move/copy plan for all photos under ``root``.

    The plan is a pure description; nothing on disk is changed.
    """
    photos = scan(root, ignore_aux=ignore_aux)
    master_source, existing = derive_master_events(root, photos, ignore_aux=ignore_aux)
    new_events, loose_map = cluster_loose_master(
        root, photos, master_source, existing, master_gap, master_max_span, master_gps_dist
    )
    signal_events = existing + new_events
    assignment, unassigned = assign_secondary(photos, master_source, signal_events)
    m_events = monthly_events(root, unassigned, monthly_parent)
    all_events = existing + new_events + m_events

    plan = Plan(root=str(root), photos=len(photos))
    plan.events = all_events

    used: set[str] = set()
    moves: list[MoveOp] = []

    # 1) Loose master images -> existing event or new placeholder cluster.
    for p in photos:
        if p.source == master_source and Path(p.path).parent == root / master_source:
            tgt = loose_map.get(p.path)
            if tgt is None:
                plan.unassigned.append(p.path)
                continue
            if Path(p.path).parent == Path(tgt[0]):
                continue  # already in place (idempotent re-run)
            moves.append(_make_move(p.path, tgt[0], tgt[1], used))

    # 2) Secondary images -> event window or monthly folder.
    for p in photos:
        if p.source == master_source:
            continue
        target_dir = assignment.get(p.path)
        reason = "event-window"
        if target_dir is None:
            ev = next((e for e in m_events if e.name == p.date[:7]), None)
            if ev is None:
                plan.unassigned.append(p.path)
                continue
            target_dir = ev.dir
            reason = "monthly"
        if Path(p.path).parent == Path(target_dir):
            continue  # already in place (idempotent re-run)
        moves.append(_make_move(p.path, target_dir, reason, used))

    plan.moves = moves
    return plan
