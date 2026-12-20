"""Shared rules for post photos: licences, credit lines, crop maths.

Used by find_photo.py, render_card.py and validate_post.py. The "photo" object
in post.json:
  path         file next to post.json, normally "photo.jpg"
  source_url   file page (Wikimedia Commons, Openverse source) or, for the
               studio's own photos, the original "brand/photos/<file>"
  author, license, license_url
  focus_x, focus_y   0-1, which part of the frame to keep when cropping
Studio photos have license "own" and need no credit.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
STUDIO_DIR = ROOT / "brand" / "photos"
OWN = "own"

CARD_RATIO = 1080 / 1350      # 4:5
MIN_CROP = (900, 1125)        # smallest crop that still looks sharp on the card
SHARE_ALIKE_NOTE = "Картка поширюється на умовах CC BY-SA 4.0"

SOURCE_NAMES = {
    "commons.wikimedia.org": "Wikimedia Commons",
    "flickr.com": "Flickr",
}

# "CC BY 2.0", "CC BY-SA 3.0 de"; NC, ND and anything unknown do not match.
_CC_RE = re.compile(r"CC[ -]BY(-SA)?[ -](\d\.\d)(?:[ -]([a-z]{2,6}))?", re.I)


def normalize_license(name: str | None) -> str | None:
    """Canonical licence name, or None when the licence is not allowed."""
    text = " ".join((name or "").split())
    if text.lower() in {"public domain", "pdm", "public domain mark 1.0"}:
        return "Public domain"
    if text.lower() in {"cc0", "cc0 1.0", "cc-zero"}:
        return "CC0"
    m = _CC_RE.fullmatch(text)
    if not m:
        return None
    # BY-SA 1.0 has no "later version" clause, so the card could not be BY-SA 4.0.
    if m.group(1) and m.group(2) == "1.0":
        return None
    return f"CC BY{(m.group(1) or '').upper()} {m.group(2)}" + (f" {m.group(3).lower()}" if m.group(3) else "")


def is_share_alike(license_name: str) -> bool:
    return license_name.startswith("CC BY-SA")


def is_own(photo: dict) -> bool:
    return photo.get("license") == OWN


def source_name(source_url: str) -> str:
    host = (urlparse(source_url).hostname or "").removeprefix("www.")
    return SOURCE_NAMES.get(host, host)


def card_credit(photo: dict) -> str | None:
    """Text printed on the card; None for the studio's own photos."""
    if is_own(photo):
        return None
    return f"Фото: {photo['author']} / {source_name(photo['source_url'])}, {photo['license']}"


def caption_credit(photo: dict) -> str | None:
    """Line that must stand right before the hashtags in the caption."""
    credit = card_credit(photo)
    if credit is None:
        return None
    return f"📷 {credit}" + (f". {SHARE_ALIKE_NOTE}" if is_share_alike(photo["license"]) else "")


def crop_size(width: int, height: int) -> tuple[int, int]:
    """Largest 4:5 area inside the photo."""
    if width / height > CARD_RATIO:
        return round(height * CARD_RATIO), height
    return width, round(width / CARD_RATIO)


def big_enough(width: int, height: int) -> bool:
    w, h = crop_size(width, height)
    return w >= MIN_CROP[0] and h >= MIN_CROP[1]


def crop_box(width: int, height: int, focus_x: float, focus_y: float) -> tuple[int, int, int, int]:
    """4:5 box centred on the focus point, shifted to stay inside the photo."""
    w, h = crop_size(width, height)
    x = min(max(round(width * focus_x - w / 2), 0), width - w)
    y = min(max(round(height * focus_y - h / 2), 0), height - h)
    return x, y, x + w, y + h


def focus(photo: dict) -> tuple[float, float]:
    """Validated focus point; ValueError when it is not two numbers in 0-1."""
    values = []
    for key in ("focus_x", "focus_y"):
        v = photo.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1:
            raise ValueError(f"photo.{key} має бути числом від 0 до 1, а зараз: {v!r}.")
        values.append(float(v))
    return values[0], values[1]


def photo_file(photo: dict, post_dir: Path) -> Path:
    """Photo path inside the post folder; ValueError if it points elsewhere."""
    raw = photo.get("path")
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("photo.path порожнє, має бути «photo.jpg».")
    path = (post_dir / raw).resolve()
    if path.parent != post_dir.resolve():
        raise ValueError(f"photo.path = «{raw}», а файл має лежати поруч із post.json (photo.jpg).")
    return path
