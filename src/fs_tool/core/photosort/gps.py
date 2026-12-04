"""GPS extraction, GPX track parsing and reverse geocoding for photos.

EXIF GPS coordinates are read directly from image files.  Optionally a GPX
track file can be supplied to interpolate locations for photos that lack
embedded GPS (matched by capture time to the nearest track point).

Reverse geocoding (city / region / country) is delegated to an optional
``geopy`` geocoder so that no network access is required when it is not
installed or not configured.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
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


# --------------------------------------------------------------------------- #
# GPX track parsing
# --------------------------------------------------------------------------- #

_GPX_NS = {"gpx": "http://www.topografix.com/GPX/1/1"}


def _parse_gpx_time(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        text = text.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def parse_gpx_points(gpx_path: Path) -> list[tuple[datetime, float, float]]:
    """Parse a GPX file and return ``[(timestamp, lat, lon), ...]`` sorted by time.

    Only track points (``<trkpt>``) with a timestamp are considered.
    """
    try:
        tree = ET.parse(gpx_path)
    except (ET.ParseError, OSError):
        return []
    root = tree.getroot()
    points: list[tuple[datetime, float, float]] = []
    # Handle both namespaced and non-namespaced GPX.
    for trkpt in root.iter():
        if trkpt.tag.endswith("trkpt"):
            lat = trkpt.get("lat")
            lon = trkpt.get("lon")
            if lat is None or lon is None:
                continue
            time_elem = trkpt.find("gpx:time", _GPX_NS)
            if time_elem is None:
                time_elem = trkpt.find("time")
            dt = _parse_gpx_time(time_elem.text if time_elem is not None else None)
            if dt is None:
                continue
            try:
                points.append((dt, float(lat), float(lon)))
            except ValueError:
                continue
    points.sort(key=lambda p: p[0])
    return points


def nearest_gpx_point(
    photo_dt: datetime,
    points: list[tuple[datetime, float, float]],
) -> tuple[float, float] | None:
    """Return the (lat, lon) of the GPX track point closest in time to ``photo_dt``.

    Naive and aware datetimes are normalised to a common basis before comparing
    so that EXIF-derived (naive) capture times can be matched against GPX
    track points (typically aware UTC).
    """
    if not points:
        return None
    photo = photo_dt
    if photo.tzinfo is not None:
        photo = photo.replace(tzinfo=None)
    best: tuple[float, float] | None = None
    best_diff: timedelta | None = None
    for pt_dt, lat, lon in points:
        candidate = pt_dt.replace(tzinfo=None) if pt_dt.tzinfo is not None else pt_dt
        diff = abs(candidate - photo)
        if best_diff is None or diff < best_diff:
            best_diff = diff
            best = (lat, lon)
    return best


# --------------------------------------------------------------------------- #
# Reverse geocoding -> place name components
# --------------------------------------------------------------------------- #

_geo_cache: dict[tuple[float, float], dict[str, str | None] | None] = {}


def place_components_from_gps(
    lat: float,
    lon: float,
    geocoder: Any = None,
) -> dict[str, str | None] | None:
    """Reverse-geocode a position to ``{"city", "region", "country"}`` components.

    Results are cached (rounded to ~11 m precision) so that many photos taken
    at the same spot do not trigger repeated network lookups.

    Returns ``None`` when no geocoder is configured or the lookup fails.
    Country ``Deutschland`` is flagged so callers can omit it.
    """
    if geocoder is None:
        return None
    key = (round(lat, 4), round(lon, 4))
    if key in _geo_cache:
        return _geo_cache[key]
    try:
        location = geocoder.reverse((lat, lon), language="de", exactly_one=True)
    except Exception:
        _geo_cache[key] = None
        return None
    if not location:
        _geo_cache[key] = None
        return None
    raw = getattr(location, "raw", {}) or {}
    addr = raw.get("address", {}) if isinstance(raw, dict) else {}
    city = (
        addr.get("city")
        or addr.get("town")
        or addr.get("village")
        or addr.get("municipality")
        or addr.get("hamlet")
    )
    region = addr.get("state") or addr.get("region") or addr.get("county")
    country = addr.get("country")
    result = {"city": city, "region": region, "country": country}
    _geo_cache[key] = result
    return result


def format_place_name(
    cities: list[str],
    regions: list[str],
    country: str | None,
) -> str | None:
    """Build a folder name fragment from collected place components.

    Cities are joined with spaces, then region and country are appended
    separated by `` - ``.  ``Deutschland`` is omitted as country.
    """
    city_part = " ".join(c for c in cities if c)
    region_part = regions[0] if regions and regions[0] else ""
    country_part = ""
    if country and country.strip().lower() != "deutschland":
        country_part = country.strip()
    segments = [s for s in [city_part, region_part, country_part] if s]
    if not segments:
        return None
    return " - ".join(segments)


def make_geocoder() -> Any:
    """Create a geopy Nominatim geocoder, or return None if geopy is missing."""
    try:
        from geopy.geocoders import Nominatim

        return Nominatim(user_agent="fs-tool-photosort")
    except Exception:
        return None
