"""GPS extraction and distance helpers for photos."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any


def _dms(deg: tuple[Any, ...] | None, ref: str | None) -> float | None:
    try:
        if deg is None or ref is None:
            return None
        d = float(deg[0]) + float(deg[1]) / 60 + float(deg[2]) / 3600
        if ref in ("S", "W"):
            d = -d
        return d
    except Exception:
        return None


def gps_from_exif(path: Path) -> tuple[float, float] | None:
    """Return (latitude, longitude) from EXIF GPSInfo, if present."""
    try:
        from PIL import ExifTags, Image
    except Exception:
        return None
    try:
        with Image.open(path) as im:
            exif = im.getexif()
            gps = exif.get_ifd(ExifTags.IFD.GPSInfo) if hasattr(ExifTags, "IFD") else None
        if gps:
            lat = _dms(gps.get(2), gps.get(1))
            lon = _dms(gps.get(4), gps.get(3))
            if lat is not None and lon is not None:
                return (lat, lon)
    except Exception:
        return None
    return None


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Great-circle distance between two (lat, lon) points in kilometres."""
    r = 6371.0
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))
