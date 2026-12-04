"""Photo organizer: group photos into dated event folders.

This module ports the photo-sort logic (formerly ``temp/photo-sort/scripts/photosort.py``)
into fs-tool, reusing the project's safety model (allowed roots, write roots,
originals protection) and offering both move and copy modes with a
plan-first / dry-run default.

GPX track points (or embedded EXIF GPS) serve as location markers: a jump in
GPS distance starts a new event folder, while temporal cohesion is always
preserved.  Each cluster gets a folder name built from the places visited in it.
"""

from __future__ import annotations

from .apply import apply_plan
from .dates import photo_date
from .gps import (
    format_place_name,
    gps_from_exif,
    haversine_km,
    nearest_gpx_point,
    parse_gpx_points,
    place_components_from_gps,
)
from .plan import (
    DEFAULT_FAR_GPS_DIST,
    DEFAULT_MASTER_GAP,
    DEFAULT_MASTER_GPS_DIST,
    DEFAULT_MASTER_MAX_SPAN,
    DEFAULT_MAX_INTERVAL_DAYS,
    DEFAULT_MERGE_BELOW,
    DEFAULT_MIN_CLUSTER_PHOTOS,
    DEFAULT_MIN_INTERVAL_DAYS,
    PLACEHOLDER,
    Event,
    MoveOp,
    Photo,
    Plan,
    build_plan,
    render_plan_markdown,
    scan,
)

__all__ = [
    "Photo",
    "Event",
    "MoveOp",
    "Plan",
    "PLACEHOLDER",
    "DEFAULT_MASTER_GAP",
    "DEFAULT_MASTER_MAX_SPAN",
    "DEFAULT_MASTER_GPS_DIST",
    "DEFAULT_MIN_INTERVAL_DAYS",
    "DEFAULT_MAX_INTERVAL_DAYS",
    "DEFAULT_MIN_CLUSTER_PHOTOS",
    "DEFAULT_FAR_GPS_DIST",
    "DEFAULT_MERGE_BELOW",
    "scan",
    "photo_date",
    "gps_from_exif",
    "haversine_km",
    "parse_gpx_points",
    "nearest_gpx_point",
    "place_components_from_gps",
    "format_place_name",
    "build_plan",
    "render_plan_markdown",
    "apply_plan",
]
