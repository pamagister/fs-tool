"""Plan building for photo organization.

Scans a root directory, derives event windows from date-prefixed master
folders, clusters loose master images into placeholder events, assigns
secondary sources (e.g. Signal) to event windows, and leftovers to monthly
folders. Produces a move/copy plan without touching the filesystem.

GPX track points (or embedded EXIF GPS) serve as location markers: a jump in
GPS distance starts a new event folder, while the temporal cohesion of the
cluster is always preserved (never sort purely by place).  Each cluster gets
a folder name built from the places visited in it
(e.g. ``2026-10-14 Olbia Alghero Sassari - Sardinien - Italien``).
"""

from __future__ import annotations

import os
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from fs_tool.core.photosort.dates import datetime_from_name, photo_date
from fs_tool.core.photosort.gps import (
    format_place_name,
    gps_from_exif,
    haversine_km,
    place_components_from_gps,
)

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

DEFAULT_MASTER_GAP = 1  # days between consecutive photos before split
DEFAULT_MASTER_MAX_SPAN = 14  # days; max duration of a loose-master cluster
DEFAULT_MASTER_GPS_DIST = 100  # km; 0 disables GPS-based splitting
DEFAULT_MIN_INTERVAL_DAYS = 3  # min duration of an event interval (days)
DEFAULT_MAX_INTERVAL_DAYS = 16  # max duration of an event interval (days)
DEFAULT_MIN_CLUSTER_PHOTOS = 200  # count-based hard cut before a GPS split
DEFAULT_FAR_GPS_DIST = 300.0  # km; a jump beyond this always splits
DEFAULT_MERGE_BELOW = 20  # merge clusters smaller than this into a neighbour
PLACEHOLDER = "Unbenannt"


@dataclass
class Photo:
    path: str
    source: str
    date: str  # ISO date
    date_origin: str  # exif / filename / mtime
    dt: datetime  # capture datetime (for sorting / GPX matching)
    lat: float | None = None
    lon: float | None = None


@dataclass
class Event:
    name: str
    dir: str
    start: str
    end: str
    is_master: bool
    places: list[str] = field(default_factory=list)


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
    """Scan ``root`` for photos and extract capture dates + GPS."""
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
            dt = datetime_from_name(p.name)
            if dt is None:
                dt = datetime.fromisoformat(iso)
            gps = gps_from_exif(p)
            lat, lon = gps if gps else (None, None)
            photos.append(Photo(str(p), source, iso, origin, dt, lat, lon))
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


def _collect_places(
    cluster: list[tuple[datetime, Photo]],
    geocoder: Any,
) -> tuple[list[str], list[str], str | None]:
    """Collect unique city / region / country components from a cluster's GPS points."""
    cities: list[str] = []
    regions: list[str] = []
    countries: list[str] = []
    seen_cities: set[str] = set()
    seen_regions: set[str] = set()
    seen_countries: set[str] = set()
    for _dt, p in cluster:
        if p.lat is None or p.lon is None:
            continue
        comp = place_components_from_gps(p.lat, p.lon, geocoder)
        if not comp:
            continue
        city = comp.get("city")
        if city and city not in seen_cities:
            seen_cities.add(city)
            cities.append(city)
        region = comp.get("region")
        if region and region not in seen_regions:
            seen_regions.add(region)
            regions.append(region)
        country = comp.get("country")
        if country and country not in seen_countries:
            seen_countries.add(country)
            countries.append(country)
    country = countries[0] if countries else None
    return cities, regions, country


def _cluster_name(start_date: str, places: tuple[list[str], list[str], str | None]) -> str:
    cities, regions, country = places
    place_name = format_place_name(cities, regions, country)
    if place_name:
        return f"{start_date} {place_name}"
    return f"{start_date} {PLACEHOLDER}"


def _cluster_items(
    items: list[tuple[datetime, Photo]],
    target_root: Path,
    gap_days: int,
    max_span: int,
    gps_dist_km: float,
    min_interval_days: int,
    max_interval_days: int,
    geocoder: Any,
    reason_prefix: str,
    min_cluster_photos: int = 0,
    far_gps_dist_km: float = 0.0,
) -> tuple[list[Event], dict[str, tuple[str, str]]]:
    """Cluster a sorted list of ``(datetime, Photo)`` items into events.

    Splitting rules (a new cluster starts when *any* condition holds):
      * time gap between consecutive photos > ``gap_days``
      * cluster duration from its start > ``max_interval_days`` (hard cap)
      * GPS distance between consecutive photos > ``gps_dist_km`` (location marker,
        only when both photos have GPS).  Such a jump splits when *any* of:
        - the jump is ``far_gps_dist_km`` or more (different region/country) --
          always, regardless of cluster age or size;
        - the current cluster already holds ``min_cluster_photos`` photos -- a
          hard cut so a long holiday splits by location even within one day;
        - the cluster already spans ``min_interval_days`` (so single-day trips
          are never fragmented by a GPS blip).

    The last known GPS position is *persisted* across photos that lack GPS: a
    run of no-GPS photos does not break the location chain, so a later GPS
    photo is still compared against the most recent known position.  Without
    this, the ~50% of photos without EXIF GPS would constantly reset the chain
    and GPS-based splitting would almost never fire.

    Returns (new_events, cluster_map) where cluster_map maps a photo path to
    (target_dir, reason).
    """
    cluster_map: dict[str, tuple[str, str]] = {}
    clusters: list[list[tuple[datetime, Photo]]] = []
    cur: list[tuple[datetime, Photo]] = []
    prev_dt: datetime | None = None
    prev_gps: tuple[float, float] | None = None
    cluster_start_dt: datetime | None = None

    for dt, p in items:
        split = False
        p_lat, p_lon = p.lat, p.lon
        if cur:
            if cluster_start_dt is not None and (dt - cluster_start_dt).days > max_interval_days:
                split = True
            if prev_dt is not None and (dt - prev_dt).days > gap_days:
                split = True
            if gps_dist_km and p_lat is not None and p_lon is not None and prev_gps is not None:
                jump = haversine_km(prev_gps, (p_lat, p_lon))
                if jump > gps_dist_km:
                    span = (dt - cluster_start_dt).days if cluster_start_dt is not None else 0
                    if far_gps_dist_km and jump > far_gps_dist_km:
                        split = True
                    elif min_cluster_photos and len(cur) >= min_cluster_photos:
                        split = True
                    elif cluster_start_dt is not None and span >= min_interval_days:
                        split = True
        if split and cur:
            clusters.append(cur)
            cur = []
        if not cur:
            cluster_start_dt = dt
        cur.append((dt, p))
        # Persist the last known GPS; do NOT reset it on no-GPS photos so the
        # location chain survives gaps in EXIF coverage.
        if p_lat is not None and p_lon is not None:
            prev_gps = (p_lat, p_lon)
        prev_dt = dt
    if cur:
        clusters.append(cur)

    new_events: list[Event] = []
    for cl in clusters:
        start, end = cl[0][1].date, cl[-1][1].date
        places = _collect_places(cl, geocoder)
        name = _cluster_name(start, places)
        d = target_root / name
        new_events.append(Event(name, str(d), start, end, True, places=list(places[0])))
        for _dt, p in cl:
            cluster_map[p.path] = (str(d), reason_prefix)
    return new_events, cluster_map


def _merge_small_events(
    events: list[Event],
    cluster_map: dict[str, tuple[str, str]],
    merge_below: int,
) -> tuple[list[Event], dict[str, tuple[str, str]]]:
    """Merge clusters smaller than ``merge_below`` photos into the nearest larger one.

    A tiny cluster (e.g. a handful of photos from the last morning of a trip)
    is folded into the temporally closest cluster that is itself large enough,
    preferring the preceding one.  The larger cluster keeps its name; its date
    range is widened to cover the merged photos.  Repeat until stable.
    """
    if merge_below <= 1:
        return events, cluster_map
    ev_by_dir: dict[str, Event] = {e.dir: e for e in events}
    changed = True
    while changed:
        changed = False
        counts: Counter[str] = Counter()
        for _path, (d, _r) in cluster_map.items():
            counts[d] += 1
        for sd in [d for d in ev_by_dir if counts[d] < merge_below]:
            if sd not in ev_by_dir:
                continue
            se = ev_by_dir[sd]
            s_start, s_end = date.fromisoformat(se.start), date.fromisoformat(se.end)
            best: str | None = None
            best_dist: int | None = None
            for od, oe in ev_by_dir.items():
                if od == sd or counts[od] < merge_below:
                    continue
                o_start, o_end = date.fromisoformat(oe.start), date.fromisoformat(oe.end)
                if o_end < s_start:
                    dist = (s_start - o_end).days
                elif s_end < o_start:
                    dist = (o_start - s_end).days
                else:
                    dist = 0
                if best_dist is None or dist < best_dist:
                    best_dist, best = dist, od
            if best is not None:
                for path, (d, r) in list(cluster_map.items()):
                    if d == sd:
                        cluster_map[path] = (best, r)
                be = ev_by_dir[best]
                be.start = min(be.start, se.start)
                be.end = max(be.end, se.end)
                del ev_by_dir[sd]
                changed = True
    return list(ev_by_dir.values()), cluster_map


def cluster_loose_master(
    root: Path,
    photos: list[Photo],
    master_source: str,
    existing: list[Event],
    gap_days: int,
    max_span: int,
    gps_dist_km: float,
    min_interval_days: int,
    max_interval_days: int,
    gpx_points: list[tuple[datetime, float, float]],
    geocoder: Any,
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

    items = [(p.dt, p) for p in remaining]
    items.sort(key=lambda t: (t[0], t[1].path))

    new_events, cluster_map = _cluster_items(
        items,
        mroot,
        gap_days,
        max_span,
        gps_dist_km,
        min_interval_days,
        max_interval_days,
        geocoder,
        "master-loose",
    )
    loose_map.update(cluster_map)
    return new_events, loose_map


def cluster_all_photos(
    root: Path,
    photos: list[Photo],
    gap_days: int,
    max_span: int,
    gps_dist_km: float,
    min_interval_days: int,
    max_interval_days: int,
    geocoder: Any,
    min_cluster_photos: int = 0,
    far_gps_dist_km: float = 0.0,
    merge_below: int = 0,
    dest_root: Path | None = None,
) -> tuple[list[Event], dict[str, tuple[str, str]]]:
    """Cluster *all* photos (ignoring source) into place-based event folders.

    Used when there is no date-prefixed master folder.  Photos are sorted by
    capture date and clustered by time gap, max span and GPS jump (with the
    count-based and far-jump hard cuts).  Small clusters are then merged into
    the nearest larger neighbour.  Photos without GPS simply join the current
    cluster when their date fits; they do not trigger a GPS split.

    ``dest_root`` overrides the directory that target folders are created under
    (defaults to ``root``); the scanned source paths are unaffected.

    Returns (new_events, cluster_map).
    """
    items = [(p.dt, p) for p in photos]
    items.sort(key=lambda t: (t[0], t[1].path))
    target_root = dest_root if dest_root is not None else root
    new_events, cluster_map = _cluster_items(
        items,
        target_root,
        gap_days,
        max_span,
        gps_dist_km,
        min_interval_days,
        max_interval_days,
        geocoder,
        "event",
        min_cluster_photos,
        far_gps_dist_km,
    )
    if merge_below > 1:
        new_events, cluster_map = _merge_small_events(new_events, cluster_map, merge_below)
    return new_events, cluster_map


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
    min_interval_days: int = DEFAULT_MIN_INTERVAL_DAYS,
    max_interval_days: int = DEFAULT_MAX_INTERVAL_DAYS,
    geocoder: Any = None,
    min_cluster_photos: int = DEFAULT_MIN_CLUSTER_PHOTOS,
    far_gps_dist: float = DEFAULT_FAR_GPS_DIST,
    merge_below: int = DEFAULT_MERGE_BELOW,
    dest_root: Path | None = None,
) -> Plan:
    """Build a move/copy plan for all photos under ``root``.

    The plan is a pure description; nothing on disk is changed.

    When a date-prefixed master folder exists (e.g. ``Camera/2026-03-10 ...``),
    that master's event windows drive the placement.  Otherwise *all* photos
    (regardless of source) are clustered together by capture date and GPS
    location into place-named event folders.

    ``dest_root`` redirects the *target* folders to a different directory than
    the scanned ``root`` (the source paths are unchanged), which is useful for
    copying into a separate sorted tree without touching the originals.
    """
    photos = scan(root, ignore_aux=ignore_aux)
    master_source, existing = derive_master_events(root, photos, ignore_aux=ignore_aux)

    plan = Plan(root=str(root), photos=len(photos))
    used: set[str] = set()
    moves: list[MoveOp] = []

    if master_source:
        # --- Master folder exists: existing windows + loose master clustering ---
        new_events, loose_map = cluster_loose_master(
            root,
            photos,
            master_source,
            existing,
            master_gap,
            master_max_span,
            master_gps_dist,
            min_interval_days,
            max_interval_days,
            [],
            geocoder,
        )
        signal_events = existing + new_events
        assignment, unassigned = assign_secondary(photos, master_source, signal_events)
        m_events = monthly_events(root, unassigned, monthly_parent)
        plan.events = existing + new_events + m_events

        # 1) Loose master images -> existing event or new cluster.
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
    else:
        # --- No master folder: cluster ALL photos by date + GPS ---
        new_events, cluster_map = cluster_all_photos(
            root,
            photos,
            master_gap,
            master_max_span,
            master_gps_dist,
            min_interval_days,
            max_interval_days,
            geocoder,
            min_cluster_photos,
            far_gps_dist,
            merge_below,
            dest_root,
        )
        plan.events = new_events

        for p in photos:
            tgt = cluster_map.get(p.path)
            if tgt is None:
                plan.unassigned.append(p.path)
                continue
            if Path(p.path).parent == Path(tgt[0]):
                continue  # already in place (idempotent re-run)
            moves.append(_make_move(p.path, tgt[0], tgt[1], used))

    plan.moves = moves
    return plan


def render_plan_markdown(plan: Plan) -> str:
    """Render a plan as a human-readable Markdown file tree.

    Each event folder becomes a ``##`` heading; the files that will be moved
    into it are listed as ``- filename`` bullet points.  Folders that already
    contain their files (no moves) are shown with a ``_(already in place)_``
    note so the preview reflects the full target structure.
    """
    # Group moves by target directory.
    by_dir: dict[str, list[str]] = {}
    for m in plan.moves:
        target_dir = str(Path(m.dst).parent)
        by_dir.setdefault(target_dir, []).append(Path(m.src).name)

    lines: list[str] = ["# Photo Sort Preview", ""]
    lines.append(f"Root: `{plan.root}`  ")
    lines.append(
        f"Photos: {plan.photos}  |  Events: {len(plan.events)}  |  Moves: {len(plan.moves)}"
    )
    lines.append("")

    # Show events in chronological order; include events with no moves as
    # \"already in place\" so the preview mirrors the target tree.
    for ev in sorted(plan.events, key=lambda e: (e.start, e.name)):
        files = by_dir.get(ev.dir, [])
        lines.append(f"## {ev.name}")
        if files:
            for fn in sorted(files):
                lines.append(f"- {fn}")
        else:
            lines.append("_(already in place)_")
        lines.append("")

    # Leftover moves whose target is not a known event (should not happen, but
    # surface them so nothing is silently dropped from the preview).
    known_dirs = {ev.dir for ev in plan.events}
    for target_dir, files in by_dir.items():
        if target_dir not in known_dirs:
            lines.append(f"## {Path(target_dir).name} _(unassigned target)_")
            for fn in sorted(files):
                lines.append(f"- {fn}")
            lines.append("")

    if plan.unassigned:
        lines.append("## Unassigned")
        for p in plan.unassigned:
            lines.append(f"- {Path(p).name}")
        lines.append("")

    return "\n".join(lines)
