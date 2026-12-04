"""Photo organizer: group photos into dated event folders.

This module ports the photo-sort logic (formerly ``temp/photo-sort/scripts/photosort.py``)
into fs-tool, reusing the project's safety model (allowed roots, write roots,
originals protection) and offering both move and copy modes with a
plan-first / dry-run default.
"""

from __future__ import annotations

from .apply import apply_plan
from .dates import photo_date
from .gps import gps_from_exif, haversine_km
from .plan import (
    DEFAULT_MASTER_GAP,
    DEFAULT_MASTER_GPS_DIST,
    DEFAULT_MASTER_MAX_SPAN,
    PLACEHOLDER,
    Event,
    MoveOp,
    Photo,
    Plan,
    build_plan,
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
    "scan",
    "photo_date",
    "gps_from_exif",
    "haversine_km",
    "build_plan",
    "apply_plan",
]
