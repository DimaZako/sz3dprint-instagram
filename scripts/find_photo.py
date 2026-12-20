"""Find a freely licensed photo for a post.

Search (prints candidates as JSON, optionally downloads them):
  python scripts/find_photo.py "RepRap Darwin 3D printer" "RepRap printer" --download posts/<id>/candidates
Take a downloaded candidate (writes photo.jpg, prints the "photo" block for post.json):
  python scripts/find_photo.py --pick 2 --post-dir posts/<id> --focus 0.5 0.4
Take one of the studio's own photos:
  python scripts/find_photo.py --studio brand/photos/<file> --post-dir posts/<id> --focus 0.5 0.4

Searches Wikimedia Commons; Openverse is used only when Commons has nothing
suitable (or with --openverse). Only Public domain, CC0, CC BY and CC BY-SA
photos that are large enough for a 4:5 crop are returned.
"""

from __future__ import annotations

import argparse
import html
import io
import json
import re
import sys
import time
from itertools import zip_longest
from pathlib import Path

import requests
from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history import ScriptError, load_settings  # noqa: E402
from photo import OWN, ROOT, STUDIO_DIR, big_enough, crop_size, normalize_license  # noqa: E402

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
OPENVERSE_API = "https://api.openverse.org/v1/images/"
TIMEOUT = 40
RETRY_WAITS = (5, 15, 30)  # seconds
MAX_DOWNLOAD = 40 * 1024 * 1024
# Wikimedia asks bots to take thumbnails in standard sizes instead of originals.
THUMB_WIDTHS = (1920, 3840)
GOOD_CROP_HEIGHT = 1250           # nearly the card height, so the upscale is invisible
DOWNLOAD_PAUSE = 1.5              # seconds between files
MAX_RETRY_AFTER = 45
SAVE_CROP_HEIGHT = 2025           # 1.5x the card: sharp, but the repo stays small
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}


class RateLimited(ScriptError):
    """The server asked to slow down; more requests would only make it worse."""


def user_agent() -> str:
    """Wikimedia policy: client/version (contact) library/version."""
    contact = load_settings().get("photo_search", {}).get("contact", "").strip()
    if not contact:
        print("Попередження: у settings.json немає photo_search.contact; політика Wikimedia просить "
              "вказувати контакт (URL або пошту) в User-Agent.", file=sys.stderr)
    return f"PostPhotoFinder/1.0{f' ({contact})' if contact else ''} python-requests/{requests.__version__}"


def get_json(session: requests.Session, url: str, params: dict) -> dict:
    """GET with a few polite retries: Commons search is sometimes "too busy"."""
    problem = ""
    for wait in (*RETRY_WAITS, None):
        try:
            r = session.get(url, params=params, timeout=TIMEOUT)
            r.raise_for_status()
            data = r.json()
            if "error" not in data:
                return data
            problem = data["error"].get("info", "") if isinstance(data["error"], dict) else data["error"]
        except (requests.RequestException, ValueError) as e:
            problem = str(e)
        if wait is not None:
            time.sleep(wait)
    raise ScriptError(f"Пошук фото не вдався ({url}): {problem}")


def plain(value: str) -> str:
    """Commons metadata is HTML; keep the text only."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", value or "")).split())


# ---------- search ----------

def commons_url(info: dict) -> str:
    """Smallest standard thumbnail that is still sharp on the card (original if it is small)."""
    w, h, thumb = info["width"], info["height"], info.get("thumburl", "")
    small, large = THUMB_WIDTHS
    if w <= small or f"/{small}px-" not in thumb:
        return info["url"]
    if w > large and crop_size(small, round(h * small / w))[1] < GOOD_CROP_HEIGHT:
        return thumb.replace(f"/{small}px-", f"/{large}px-")
    return thumb


def commons_candidate(page: dict) -> dict | None:
    info = (page.get("imageinfo") or [{}])[0]
    meta = {k: plain(str(v.get("value", ""))) for k, v in (info.get("extmetadata") or {}).items()}
    license_name = normalize_license(meta.get("LicenseShortName"))
    if not license_name or meta.get("NonFree", "").lower() in {"true", "1", "yes"}:
        return None
    w, h = info.get("width", 0), info.get("height", 0)
    if info.get("mime") not in IMAGE_TYPES or not w or not h or not big_enough(w, h):
        return None
    author = meta.get("Artist", "")
    if not author:
        if license_name.startswith("CC BY"):
            return None  # attribution is mandatory, but nobody to credit
        author = "невідомий автор"
    return {
        "title": page.get("title", ""), "description": meta.get("ImageDescription", "")[:300],
        "url": commons_url(info),
        "width": w, "height": h, "author": author, "license": license_name,
        "license_url": meta.get("LicenseUrl", ""), "source_url": info.get("descriptionurl", ""),
    }


def search_commons(session: requests.Session, query: str, limit: int) -> list[dict]:
    data = get_json(session, COMMONS_API, {
        "action": "query", "format": "json", "formatversion": 2, "maxlag": 5,
        "generator": "search", "gsrnamespace": 6, "gsrlimit": limit,
        "gsrsearch": f"{query} filetype:bitmap",
        "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": THUMB_WIDTHS[0],
    })
    pages = sorted(data.get("query", {}).get("pages", []), key=lambda p: p.get("index", 0))
    return [c for c in map(commons_candidate, pages) if c]


OPENVERSE_LICENSES = {"pdm": "Public domain", "cc0": "CC0", "by": "CC BY {v}", "by-sa": "CC BY-SA {v}"}


def openverse_candidate(item: dict) -> dict | None:
    pattern = OPENVERSE_LICENSES.get(str(item.get("license", "")).lower())
    license_name = normalize_license(pattern.format(v=item.get("license_version"))) if pattern else None
    w, h = item.get("width") or 0, item.get("height") or 0
    if not license_name or not w or not h or not big_enough(w, h):
        return None
    author = plain(item.get("creator") or "")
    if not author:
        if license_name.startswith("CC BY"):
            return None
        author = "невідомий автор"
    return {
        "title": item.get("title") or "", "description": "", "url": item.get("url", ""),
        "width": w, "height": h, "author": author, "license": license_name,
        "license_url": item.get("license_url") or "", "source_url": item.get("foreign_landing_url") or "",
    }


def search_openverse(session: requests.Session, query: str, limit: int) -> list[dict]:
    data = get_json(session, OPENVERSE_API, {
        "q": query, "page_size": min(limit, 20), "license": "pdm,cc0,by,by-sa",
        "license_type": "commercial,modification",
    })
    return [c for c in map(openverse_candidate, data.get("results", [])) if c]


def search(session: requests.Session, queries: list[str], limit: int, openverse: bool) -> list[dict]:
    for engine in ([search_openverse] if openverse else [search_commons, search_openverse]):
        found, seen = [], set()
        # Interleave so that every query gets its best hits into the top.
        for row in zip_longest(*(engine(session, q, limit) for q in queries)):
            for c in row:
                if c and c["source_url"] and c["source_url"] not in seen:
                    seen.add(c["source_url"])
                    found.append(c)
        if found:
            return found
    return []


# ---------- files ----------

def save_photo(data: bytes | Path, out: Path) -> tuple[int, int]:
    """Re-encode as JPEG without EXIF, scaled down to what the card needs."""
    try:
        with Image.open(io.BytesIO(data) if isinstance(data, bytes) else data) as im:
            img = ImageOps.exif_transpose(im).convert("RGB")
    except (OSError, Image.DecompressionBombError) as e:
        raise ScriptError(f"Файл не є придатним зображенням: {e}")
    if not big_enough(*img.size):
        raise ScriptError(f"Фото замале: {img.width}×{img.height}, після обрізання під 4:5 "
                          f"{crop_size(*img.size)[0]}×{crop_size(*img.size)[1]}, потрібно від 900×1125.")
    scale = SAVE_CROP_HEIGHT / crop_size(*img.size)[1]
    if scale < 1:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, "JPEG", quality=90, optimize=True)
    return img.size


def download(session: requests.Session, url: str, retry: bool = True) -> bytes:
    if not url.startswith("https://"):
        raise ScriptError(f"Завантажую лише за https: {url}")
    try:
        with session.get(url, timeout=TIMEOUT, stream=True) as r:
            if r.status_code == 429:
                after = r.headers.get("Retry-After", "")
                wait = int(after) if after.isdigit() else 20
                if not retry or wait > MAX_RETRY_AFTER:
                    raise RateLimited(f"сервер обмежив завантаження (429), спробуйте за {max(wait, 60)} с")
                time.sleep(wait)
                return download(session, url, retry=False)
            r.raise_for_status()
            buf = bytearray()
            for chunk in r.iter_content(1 << 16):
                buf += chunk
                if len(buf) > MAX_DOWNLOAD:
                    raise ScriptError(f"Файл більший за {MAX_DOWNLOAD // 1024 // 1024} МБ: {url}")
            return bytes(buf)
    except requests.RequestException as e:
        raise ScriptError(f"Не вдалося завантажити {url}: {e}")


def download_candidates(session: requests.Session, found: list[dict], folder: Path, count: int) -> list[dict]:
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.jpg"):
        if old.stem.isdigit():  # only our own numbered candidates
            old.unlink()
    saved: list[dict] = []
    for c in found:
        if len(saved) == count:
            break
        name = f"{len(saved) + 1}.jpg"
        if saved:
            time.sleep(DOWNLOAD_PAUSE)
        try:
            save_photo(download(session, c["url"]), folder / name)
        except RateLimited as e:
            print(f"Попередження: зупиняю завантаження: {e}", file=sys.stderr)
            break
        except ScriptError as e:
            print(f"Попередження: пропускаю «{c['title']}»: {e}", file=sys.stderr)
            continue
        saved.append({"file": name, **c})
    (folder / "candidates.json").write_text(json.dumps(saved, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return saved


def photo_block(source_url: str, author: str, license_name: str, license_url: str, focus: list[float]) -> dict:
    return {"path": "photo.jpg", "source_url": source_url, "author": author, "license": license_name,
            "license_url": license_url, "focus_x": focus[0], "focus_y": focus[1]}


def pick(number: int, post_dir: Path, focus: list[float]) -> dict:
    listing = post_dir / "candidates" / "candidates.json"
    try:
        saved = json.loads(listing.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ScriptError(f"Немає {listing}. Спершу запустіть пошук з --download {post_dir}/candidates.")
    c = next((c for c in saved if c["file"] == f"{number}.jpg"), None)
    if c is None:
        raise ScriptError(f"Кандидата №{number} немає; є: {', '.join(c['file'] for c in saved) or 'жодного'}.")
    save_photo(post_dir / "candidates" / c["file"], post_dir / "photo.jpg")
    return photo_block(c["source_url"], c["author"], c["license"], c["license_url"], focus)


def pick_studio(file: Path, post_dir: Path, focus: list[float]) -> dict:
    file = file.resolve()
    if not file.is_file() or not file.is_relative_to(STUDIO_DIR):
        raise ScriptError(f"Фото студії має лежати в brand/photos/: {file}")
    save_photo(file, post_dir / "photo.jpg")
    return photo_block(file.relative_to(ROOT).as_posix(), "SZ.3dprint", OWN, "", focus)


def main() -> int:
    p = argparse.ArgumentParser(description="Пошук фото з вільною ліцензією для поста.")
    p.add_argument("queries", nargs="*", help="1–3 пошукові запити, краще англійською")
    p.add_argument("--limit", type=int, default=20, help="скільки результатів переглянути на запит")
    p.add_argument("--openverse", action="store_true", help="шукати одразу в Openverse")
    p.add_argument("--download", metavar="DIR", help="завантажити найкращих кандидатів у папку")
    p.add_argument("--count", type=int, default=5, choices=range(1, 11), metavar="N", help="скільки завантажити")
    p.add_argument("--pick", type=int, metavar="N", help="взяти кандидата N як photo.jpg")
    p.add_argument("--studio", metavar="FILE", help="взяти фото з brand/photos/")
    p.add_argument("--post-dir", metavar="DIR", help="папка поста для --pick і --studio")
    p.add_argument("--focus", type=float, nargs=2, default=[0.5, 0.5], metavar=("X", "Y"))
    args = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        if args.pick is not None or args.studio:
            if not args.post_dir:
                raise ScriptError("Вкажіть --post-dir posts/<id>.")
            if not all(0 <= f <= 1 for f in args.focus):
                raise ScriptError("--focus: два числа від 0 до 1.")
            post_dir = Path(args.post_dir)
            result = (pick_studio(Path(args.studio), post_dir, args.focus) if args.studio
                      else pick(args.pick, post_dir, args.focus))
        else:
            if not args.queries:
                raise ScriptError("Вкажіть хоча б один пошуковий запит.")
            session = requests.Session()
            session.headers["User-Agent"] = user_agent()
            result = search(session, args.queries, args.limit, args.openverse)
            if args.download:
                result = download_candidates(session, result, Path(args.download), args.count)
    except ScriptError as e:
        print(f"ПОМИЛКА: {e}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
