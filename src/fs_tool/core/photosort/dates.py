"""Capture-date extraction for photos.

Priority:
1. Filename (PXL_, IMG_, signal-, ISO date, compact date)
2. EXIF DateTimeOriginal / DateTimeDigitized / DateTime (needs Pillow)
3. File mtime (last resort)
"""

from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path

RE_PXL = re.compile(r"PXL_(\d{4})(\d{2})(\d{2})(?:_(\d{2})(\d{2})(\d{2}))?", re.IGNORECASE)
RE_IMG = re.compile(r"IMG_(\d{4})(\d{2})(\d{2})(?:_(\d{2})(\d{2})(\d{2}))?", re.IGNORECASE)
RE_SIGNAL = re.compile(
    r"signal-(\d{4})-(\d{2})-(\d{2})(?:-(\d{2})-(\d{2})-(\d{2}))?", re.IGNORECASE
)
RE_ISO = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
RE_COMPACT = re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)")


def _valid(y: int, m: int, d: int) -> str | None:
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def _mk(
    y: str,
    mo: str,
    d: str,
    h: str | None,
    mi: str | None,
    s: str | None,
) -> datetime | None:
    try:
        return datetime(int(y), int(mo), int(d), int(h or 0), int(mi or 0), int(s or 0))
    except ValueError:
        return None


def datetime_from_name(name: str) -> datetime | None:
    """Extract a datetime from a filename, if any date token is present."""
    for rx in (RE_PXL, RE_IMG, RE_SIGNAL):
        m = rx.search(name)
        if m:
            dt = _mk(m.group(1), m.group(2), m.group(3), m.group(4), m.group(5), m.group(6))
            if dt:
                return dt
    m = RE_ISO.search(name)
    if m:
        dt = _mk(m.group(1), m.group(2), m.group(3), "0", "0", "0")
        if dt:
            return dt
    m = RE_COMPACT.search(name)
    if m:
        dt = _mk(m.group(1), m.group(2), m.group(3), "0", "0", "0")
        if dt:
            return dt
    return None


def date_from_name(name: str) -> str | None:
    """Extract an ISO date from a filename."""
    dt = datetime_from_name(name)
    return dt.date().isoformat() if dt else None


def date_from_exif(path: Path) -> str | None:
    """Extract an ISO date from EXIF metadata (DateTimeOriginal preferred)."""
    try:
        from PIL import ExifTags, Image
    except Exception:
        return None
    try:
        with Image.open(path) as im:
            exif = im.getexif()
            if not exif:
                return None
            # Pillow's Exif.get() expects integer tag IDs, not names.
            tag_ids = (
                ExifTags.Base.DateTimeOriginal,  # 36867
                ExifTags.Base.DateTimeDigitized,  # 36868
                ExifTags.Base.DateTime,  # 306
            )
            for tag_id in tag_ids:
                val = exif.get(tag_id)
                if not val and hasattr(ExifTags, "IFD"):
                    for _name, ifd_id in vars(ExifTags.IFD).items():
                        if not isinstance(ifd_id, int):
                            continue
                        try:
                            sub = exif.get_ifd(ifd_id)
                        except Exception:
                            continue
                        for k, v in sub.items():
                            if k == tag_id:
                                val = v
                                break
                        if val:
                            break
                if val:
                    m = re.match(r"(\d{4}):(\d{2}):(\d{2})", str(val))
                    if m:
                        iso = _valid(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                        if iso:
                            return iso
    except Exception:
        return None
    return None


def photo_date(path: Path) -> tuple[str, str]:
    """Return (iso_date, origin) for a photo file.

    Origin is one of ``exif``, ``filename`` or ``mtime``.

    EXIF ``DateTimeOriginal`` takes precedence so that the actual capture
    date is used even when the filename carries a different timestamp
    (for example Signal images, whose filename reflects the send time).
    The filename is the fallback; file mtime is the last resort.
    """
    iso = date_from_exif(path)
    if iso:
        return iso, "exif"
    iso = date_from_name(path.name)
    if iso:
        return iso, "filename"
    try:
        iso = datetime.fromtimestamp(path.stat().st_mtime).date().isoformat()
        return iso, "mtime"
    except OSError:
        return "1970-01-01", "mtime"
