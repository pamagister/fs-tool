"""GPS extraction, GPX track parsing and reverse geocoding for photos.

EXIF GPS coordinates are read directly from image files.  Optionally a GPX
track file can be supplied to interpolate locations for photos that lack
embedded GPS (matched by capture time to the nearest track point).

Reverse geocoding (city / region / country) is delegated to an optional
``geopy`` geocoder so that no network access is required when it is not
installed or not configured.
"""

from __future__ import annotations

import json
import math
import time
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

# Exact-coordinate cache precision (~1.1 km) for the per-run fast path in
# ``place_components_from_gps``.  City/region naming does not need finer
# resolution.
_GEO_CACHE_PRECISION = 2
# A new photo only triggers a geocoder lookup when it lies farther than this
# radius from every already-geocoded location.  Photos taken metres apart (the
# common case) reuse the cached region, which keeps the number of network
# requests low and the dry-run fast.
_GEO_REGION_RADIUS_KM = 5.0
# Nominatim's usage policy allows at most 1 request/second; stay just above it.
_GEO_MIN_INTERVAL_S = 1.1
_GEO_RETRIES = 3
_GEO_CACHE_PATH = Path.home() / ".cache" / "fs-tool" / "photosort-geo.json"
# Folder-name limits: a trip may visit many places, but listing them all is
# unreadable and can exceed the 255-byte filesystem component limit.
_MAX_NAME_CITIES = 3
_MAX_NAME_BYTES = 200

_geo_cache: dict[tuple[float, float], dict[str, str | None] | None] = {}


class _CachedLocation:
    """Minimal stand-in for a geopy location, rebuilt from cached raw JSON."""

    def __init__(self, raw: dict[str, Any]) -> None:
        self.raw = raw


class _CachedThrottledGeocoder:
    """Wrap a geocoder with a radius-based region cache, rate limiting, retries.

    Only the *real* geocoder (created by :func:`make_geocoder`) is wrapped, so
    tests that inject a mock geocoder never touch the network, the throttle or
    the disk cache.

    A lookup is only performed when the requested position is farther than
    ``radius_km`` from every previously geocoded location; otherwise the cached
    region is reused.  Successful regions are persisted to ``cache_path`` so
    repeated dry-runs are fast.  Failed lookups are not persisted and are
    retried on the next run.
    """

    def __init__(
        self,
        inner: Any,
        cache_path: Path,
        radius_km: float = _GEO_REGION_RADIUS_KM,
        min_interval: float = _GEO_MIN_INTERVAL_S,
        retries: int = _GEO_RETRIES,
    ) -> None:
        self._inner = inner
        self._cache_path = cache_path
        self._radius_km = radius_km
        self._min_interval = min_interval
        self._retries = retries
        self._last_request = 0.0
        self._regions: list[dict[str, Any]] = self._load()

    def _load(self) -> list[dict[str, Any]]:
        try:
            raw = json.loads(self._cache_path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                return [r for r in raw if isinstance(r, dict) and "lat" in r and "lon" in r]
        except (OSError, ValueError):
            pass
        return []

    def _save(self) -> None:
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            self._cache_path.write_text(
                json.dumps(self._regions, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass

    def _cached_region(self, lat: float, lon: float) -> dict[str, Any] | None:
        for region in self._regions:
            if haversine_km((lat, lon), (region["lat"], region["lon"])) <= self._radius_km:
                return region
        return None

    def reverse(self, query: Any, language: str = "de", exactly_one: bool = True) -> Any:
        lat, lon = query
        region = self._cached_region(lat, lon)
        if region is not None:
            return _CachedLocation(region.get("raw", {}) or {})
        for attempt in range(self._retries):
            wait = self._min_interval - (time.monotonic() - self._last_request)
            if wait > 0:
                time.sleep(wait)
            try:
                result = self._inner.reverse(query, language=language, exactly_one=exactly_one)
            except Exception:
                result = None
            self._last_request = time.monotonic()
            if result is not None:
                raw = getattr(result, "raw", {}) or {}
                self._regions.append({"lat": lat, "lon": lon, "raw": raw})
                self._save()
                return result
            if attempt < self._retries - 1:
                time.sleep(2**attempt)
        return None


def place_components_from_gps(
    lat: float,
    lon: float,
    geocoder: Any = None,
) -> dict[str, str | None] | None:
    """Reverse-geocode a position to ``{"city", "region", "country"}`` components.

    Results are cached per run (exact coordinates, rounded to ~1.1 km) so that
    many photos taken at the same spot do not trigger repeated lookups.  The
    real geocoder additionally applies a 10 km region cache, rate limiting and a
    persistent disk cache (see :class:`_CachedThrottledGeocoder`); mock geocoders
    used in tests bypass all of that.

    Returns ``None`` when no geocoder is configured or the lookup fails.
    Country ``Deutschland`` is flagged so callers can omit it.
    """
    if geocoder is None:
        return None
    key = (round(lat, _GEO_CACHE_PRECISION), round(lon, _GEO_CACHE_PRECISION))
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

    Only the first ``_MAX_NAME_CITIES`` cities are used: a long trip can visit
    a dozen places, but a folder name listing all of them becomes unreadable and
    can exceed the filesystem's 255-byte component limit.  A final byte cap is a
    safety net against path-length errors.
    """
    city_part = " ".join([c for c in cities if c][:_MAX_NAME_CITIES])
    region_part = regions[0] if regions and regions[0] else ""
    country_part = ""
    if country and country.strip().lower() != "deutschland":
        country_part = country.strip()
    segments = [s for s in [city_part, region_part, country_part] if s]
    if not segments:
        return None
    return _truncate_utf8(_sanitize_path_chars(" - ".join(segments)), _MAX_NAME_BYTES)


# Characters that are unsafe in a single path component (slashes would create
# unintended nested folders; the others break on Windows/edge cases).
_UNSAFE_PATH_CHARS = '/\\:*?"<>|'


def _sanitize_path_chars(text: str) -> str:
    """Replace path-unsafe characters with a hyphen (e.g. ``Garz/Rügen``)."""
    for ch in _UNSAFE_PATH_CHARS:
        text = text.replace(ch, "-")
    return text


def _truncate_utf8(text: str, max_bytes: int) -> str:
    """Truncate ``text`` to at most ``max_bytes`` UTF-8 bytes on a char boundary."""
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    return encoded[:max_bytes].decode("utf-8", errors="ignore").rstrip()


def make_geocoder() -> Any:
    """Create a rate-limited, region-cached Nominatim geocoder.

    Returns ``None`` if geopy is missing.  The real geocoder is wrapped so that
    lookups are throttled to Nominatim's 1 req/s policy, cached per 5 km region
    and persisted to disk; this prevents the IP blocks that occur when thousands
    of photos are geocoded in a single dry-run.
    """
    try:
        from geopy.geocoders import Nominatim

        inner = Nominatim(user_agent="fs-tool-photosort")
        return _CachedThrottledGeocoder(inner, _GEO_CACHE_PATH)
    except Exception:
        return None
