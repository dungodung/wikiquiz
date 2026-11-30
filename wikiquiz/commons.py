"""Wikimedia Commons image lookup: file-name normalisation, thumbnails, attribution.

Only the file name is stored on sections/questions; thumbnail URL and
attribution are resolved through the Commons API and cached in the database.
"""

from __future__ import annotations

import re
from datetime import timedelta
from urllib.parse import parse_qs, unquote, urlparse

import requests
from bs4 import BeautifulSoup
from flask import current_app

from .extensions import db
from .models import CommonsImage, utcnow

API_URL = "https://commons.wikimedia.org/w/api.php"
THUMB_WIDTH = 1280
CACHE_TTL = timedelta(days=7)
MISSING_TTL = timedelta(hours=1)

# File namespace names (canonical, alias and common localisations) to strip.
FILE_PREFIXES = {
    "file", "image", "datoteka", "датотека", "slika", "слика", "fichier", "datei", "archivo",
    "plik", "bestand", "файл", "ficheiro", "arquivo", "immagine", "file", "soubor", "súbor",
    "fil", "tiedosto", "kép", "dosya", "αρχείο", "קובץ", "ملف", "파일", "ファイル", "文件",
}

_IMAGE_EXT = re.compile(r"\.(jpe?g|png|gif|svg|webp|tiff?|xcf|bmp)$", re.I)


def normalize_filename(value: str | None) -> str:
    """Turn a file name, File: link or Commons/upload URL into a bare file name.

    Returns "" for empty input. Does not check that the file exists.
    """
    v = (value or "").strip()
    if not v:
        return ""
    if v.startswith("//"):
        v = "https:" + v
    if re.match(r"^https?://", v, re.I):
        u = urlparse(v)
        path = unquote(u.path)
        fragment = unquote(u.fragment)
        if u.netloc.lower() == "upload.wikimedia.org":
            parts = [p for p in path.split("/") if p]
            if "thumb" in parts and len(parts) > parts.index("thumb") + 3:
                name = parts[parts.index("thumb") + 3]
            else:
                name = parts[-1] if parts else ""
        elif fragment.startswith("/media/"):
            name = fragment[len("/media/"):]
        elif path.startswith("/wiki/"):
            name = path[len("/wiki/"):]
        else:
            name = parse_qs(u.query).get("title", [""])[0]
        v = name
    v = v.replace("_", " ")
    if ":" in v:
        prefix, rest = v.split(":", 1)
        if prefix.strip().casefold() in FILE_PREFIXES:
            v = rest
    v = " ".join(v.split())
    if v:
        v = v[0].upper() + v[1:]
    return v[:255]


def looks_like_file(name: str) -> bool:
    return bool(_IMAGE_EXT.search(name or ""))


def _strip_html(html: str) -> str:
    return " ".join(BeautifulSoup(html or "", "html.parser").get_text(" ").split())


def _fetch(filename: str) -> dict | None:
    """Query Commons. Returns a dict of CommonsImage fields, or None on network error."""
    try:
        resp = requests.get(
            API_URL,
            params={
                "action": "query",
                "format": "json",
                "formatversion": "2",
                "redirects": "1",
                "titles": f"File:{filename}",
                "prop": "imageinfo",
                "iiprop": "url|size|extmetadata",
                "iiurlwidth": str(THUMB_WIDTH),
                "iiextmetadatafilter": "Artist|LicenseShortName",
            },
            headers={"User-Agent": current_app.config["WIKIQUIZ_USER_AGENT"]},
            timeout=8,
        )
        resp.raise_for_status()
        data = resp.json()
    except (requests.RequestException, ValueError):
        current_app.logger.warning("Commons lookup failed for %r", filename, exc_info=True)
        return None
    pages = data.get("query", {}).get("pages", [])
    page = pages[0] if pages else {}
    info = (page.get("imageinfo") or [None])[0]
    if page.get("missing") or page.get("invalid") or not info:
        return {"exists": False}
    meta = info.get("extmetadata") or {}
    return {
        "exists": True,
        "thumb_url": info.get("thumburl") or info.get("url") or "",
        "width": int(info.get("thumbwidth") or info.get("width") or 0),
        "height": int(info.get("thumbheight") or info.get("height") or 0),
        "artist": _strip_html(meta.get("Artist", {}).get("value", ""))[:512],
        "license": _strip_html(meta.get("LicenseShortName", {}).get("value", ""))[:128],
        "descr_url": info.get("descriptionurl") or "",
    }


def _as_dict(row: CommonsImage) -> dict | None:
    if not row.exists:
        return None
    return {
        "file": row.filename,
        "thumb": row.thumb_url,
        "width": row.width,
        "height": row.height,
        "artist": row.artist,
        "license": row.license,
        "page": row.descr_url or f"https://commons.wikimedia.org/wiki/File:{row.filename.replace(' ', '_')}",
    }


def get_image(value: str | None, *, refresh: bool = True) -> dict | None:
    """Image info for a Commons file (thumbnail URL + attribution), or None.

    With refresh=False only the cache is consulted (used on hot live-game paths).
    """
    name = normalize_filename(value)
    if not name:
        return None
    row = db.session.get(CommonsImage, name)
    now = utcnow()
    fresh = row is not None and (now - row.fetched_at) < (CACHE_TTL if row.exists else MISSING_TTL)
    if fresh or not refresh or not current_app.config.get("WIKIQUIZ_COMMONS_ONLINE", True):
        return _as_dict(row) if row is not None else None
    fetched = _fetch(name)
    if fetched is None:
        return _as_dict(row) if row is not None else None
    if row is None:
        row = CommonsImage(filename=name)
        db.session.add(row)
    for key, val in fetched.items():
        setattr(row, key, val)
    row.fetched_at = now
    db.session.commit()
    return _as_dict(row)


def warm_cache(names) -> None:
    for name in {normalize_filename(n) for n in names if n}:
        get_image(name)
