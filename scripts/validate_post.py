"""Validate a prepared post before it is committed and published.

Usage: python scripts/validate_post.py posts/<YYYY-MM-DD>-<slot>/post.json [--before-render] [--history PATH]

--before-render checks only the text fields (run it before render_card.py);
without it the slides card.jpg and about.jpg are checked too.
Topic repeats are checked against published history and the queue
(posts/*/post.json with status ready), excluding the post itself.

Exit code 0: post is valid (warnings may be printed).
Exit code 1: errors found; each line says what to fix.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from photo import (STUDIO_DIR, ROOT, big_enough, caption_credit, crop_size, focus, is_own,  # noqa: E402
                   normalize_license, photo_file)
from history import (HISTORY_PATH, POSTS_DIR, ScriptError, load_history, load_queue,  # noqa: E402
                     load_settings, normalize_topic, repeat_window, timeline)

CAPTION_MAX = 2200
HASHTAGS_MAX = 30
HASHTAGS_TARGET = (8, 12)
MENTIONS_MAX = 20
CAPTION_TARGET = (1200, 1900)  # text without hashtags
MIN_SOURCES = 2
ALT_TEXT_MAX = 1000
CARD_SIZE = (1080, 1350)
CARD_MAX_BYTES = 8 * 1024 * 1024
TOPIC_SIMILARITY = 0.85

STR_FIELDS = ["date", "slot", "status", "rubric", "rubric_label", "topic", "headline", "card_text", "caption", "alt_text"]
LIST_FIELDS = ["keywords", "hashtags", "sources"]
STATUSES = {"ready", "published"}

HASHTAG_RE = re.compile(r"(?<![\w#])#(\w+)")
MENTION_RE = re.compile(r"(?<![\w@])@([\w.]+)")
NOT_INDEPENDENT = ("wikipedia.org",)  # starting point only, not one of the two sources


def domain(url: str) -> str:
    host = urlparse(url).hostname or ""
    return host[4:] if host.startswith("www.") else host


def valid_url(url: str) -> bool:
    try:
        u = urlparse(url)
    except ValueError:
        return False
    return u.scheme in ("http", "https") and bool(u.hostname) and "." in u.hostname and " " not in url


def check_fields(post: dict, errors: list[str]) -> None:
    for key in STR_FIELDS:
        value = post.get(key)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"Поле «{key}» відсутнє або порожнє.")
    for key in LIST_FIELDS:
        value = post.get(key)
        if not isinstance(value, list) or not value:
            errors.append(f"Поле «{key}» має бути непорожнім списком.")
    if not isinstance(post.get("cta"), bool):
        errors.append("Поле «cta» має бути true або false.")
    if isinstance(post.get("status"), str) and post["status"] and post["status"] not in STATUSES:
        errors.append(f"Поле «status» = «{post['status']}», а має бути одне з: {', '.join(sorted(STATUSES))}.")
    if isinstance(post.get("date"), str) and post["date"]:
        try:
            date.fromisoformat(post["date"])
        except ValueError:
            errors.append(f"Поле «date» = «{post['date']}» не у форматі YYYY-MM-DD.")
    if isinstance(post.get("keywords"), list) and not all(isinstance(k, str) and k.strip() for k in post["keywords"]):
        errors.append("У «keywords» є порожні або нетекстові елементи.")


def check_caption(post: dict, settings: dict, errors: list[str], warnings: list[str]) -> None:
    caption = post.get("caption")
    tags = post.get("hashtags")
    if not isinstance(caption, str) or not isinstance(tags, list):
        return

    if len(caption) > CAPTION_MAX:
        errors.append(f"Caption має {len(caption)} символів, ліміт Instagram {CAPTION_MAX}. Скоротіть текст.")
    text_len = len(" ".join(HASHTAG_RE.sub("", caption).split()))
    if not CAPTION_TARGET[0] <= text_len <= CAPTION_TARGET[1]:
        warnings.append(f"Текст caption без хештегів має {text_len} символів; ціль {CAPTION_TARGET[0]}–{CAPTION_TARGET[1]}.")

    in_caption = HASHTAG_RE.findall(caption)
    if len(in_caption) > HASHTAGS_MAX:
        errors.append(f"Хештегів у caption: {len(in_caption)}, Instagram дозволяє не більше {HASHTAGS_MAX}.")
    elif not HASHTAGS_TARGET[0] <= len(in_caption) <= HASHTAGS_TARGET[1]:
        warnings.append(f"Хештегів у caption: {len(in_caption)}; ціль {HASHTAGS_TARGET[0]}–{HASHTAGS_TARGET[1]}.")

    mentions = MENTION_RE.findall(caption)
    if len(mentions) > MENTIONS_MAX:
        errors.append(f"@згадок у caption: {len(mentions)}, Instagram дозволяє не більше {MENTIONS_MAX}.")

    bad = [t for t in tags if not isinstance(t, str) or not re.fullmatch(r"#\w+", t)]
    if bad:
        errors.append(f"Некоректні хештеги у полі «hashtags»: {bad}. Формат: #слово без пробілів і знаків.")
    field_set = {t[1:].lower() for t in tags if isinstance(t, str) and t.startswith("#")}
    caption_set = {t.lower() for t in in_caption}
    only_caption = sorted(caption_set - field_set)
    only_field = sorted(field_set - caption_set)
    if only_caption:
        errors.append("Хештеги є в caption, але не в полі «hashtags»: " + ", ".join("#" + t for t in only_caption))
    if only_field:
        errors.append("Хештеги є в полі «hashtags», але не в caption: " + ", ".join("#" + t for t in only_field))
    dupes = len(in_caption) - len(caption_set)
    if dupes:
        warnings.append(f"У caption є повтори хештегів ({dupes}).")

    brand = settings.get("hashtags", {}).get("brand", "")
    if brand and brand[1:].lower() not in caption_set:
        errors.append(f"У caption немає брендового хештегу {brand}.")


def check_sources(post: dict, errors: list[str]) -> None:
    sources = post.get("sources")
    if not isinstance(sources, list):
        return
    good_domains = set()
    for i, s in enumerate(sources, 1):
        if not isinstance(s, dict):
            errors.append(f"Джерело №{i} має бути об'єктом з title, url, claim.")
            continue
        for key in ("title", "url", "claim"):
            if not isinstance(s.get(key), str) or not s[key].strip():
                errors.append(f"Джерело №{i}: поле «{key}» порожнє.")
        url = s.get("url", "")
        if isinstance(url, str) and url.strip():
            if not valid_url(url):
                errors.append(f"Джерело №{i}: некоректний URL «{url}». Потрібна повна адреса https://…")
            elif not domain(url).endswith(NOT_INDEPENDENT):
                good_domains.add(domain(url))
    if len(good_domains) < MIN_SOURCES:
        errors.append(
            f"Потрібно щонайменше {MIN_SOURCES} джерела з різних сайтів (Вікіпедія не рахується); "
            f"зараз: {len(good_domains)} ({', '.join(sorted(good_domains)) or 'немає'})."
        )


def check_topic(post: dict, posts: list[dict], window_days: int, errors: list[str]) -> None:
    """posts = published history + queued posts (timeline); the post itself is skipped by date."""
    topic = post.get("topic")
    if not isinstance(topic, str) or not topic.strip():
        return
    try:
        day = date.fromisoformat(post.get("date", ""))
    except (TypeError, ValueError):
        return  # reported by check_fields
    window = timedelta(days=window_days)
    norm = normalize_topic(topic)
    for e in posts:
        if (e.get("date"), e.get("slot")) == (post.get("date"), post.get("slot"))                 or not day - window <= e["_date"] <= day + window:
            continue  # the post itself, or outside the repeat window
        old = normalize_topic(e.get("topic", ""))
        if not old:
            continue
        ratio = SequenceMatcher(None, norm, old).ratio()
        if ratio >= TOPIC_SIMILARITY:
            errors.append(
                f"Тема «{topic}» повторює тему від {e['date']}: «{e.get('topic')}» "
                f"(повтори заборонені {window_days} днів). Оберіть іншу тему."
            )
            return


SLIDES = ("card.jpg", "about.jpg")  # carousel order


def is_emoji(ch: str) -> bool:
    cp = ord(ch)
    return (0x1F000 <= cp <= 0x1FAFF or 0x2600 <= cp <= 0x27BF or 0x2B00 <= cp <= 0x2BFF
            or 0x231A <= cp <= 0x23FF or 0xFE00 <= cp <= 0xFE0F or cp in (0x200D, 0x20E3))


def check_card_text(post: dict, errors: list[str]) -> None:
    """Card fonts have no emoji: they would render as empty boxes or fail render_card.py."""
    for key in ("headline", "card_text"):
        value = post.get(key)
        if isinstance(value, str):
            found = sorted({ch for ch in value if is_emoji(ch)})
            if found:
                errors.append(f"У «{key}» є емодзі ({' '.join(found)}). На картці емодзі не відображаються: "
                              "приберіть їх, емодзі можна лише в caption.")
    alt = post.get("alt_text")
    if isinstance(alt, str) and len(alt) > ALT_TEXT_MAX:
        errors.append(f"alt_text має {len(alt)} знаків, Instagram дозволяє не більше {ALT_TEXT_MAX}. Скоротіть.")


def check_card(post_path: Path, errors: list[str]) -> None:
    for name in SLIDES:
        card = post_path.parent / name
        if not card.is_file():
            errors.append(f"Немає слайда {card}. Запустіть scripts/render_card.py.")
            continue
        if card.stat().st_size > CARD_MAX_BYTES:
            errors.append(f"{name} важить {card.stat().st_size // 1024} КБ, ліміт 8 МБ.")
        try:
            with Image.open(card) as im:
                fmt, size = im.format, im.size
        except OSError:
            errors.append(f"{name} пошкоджений або не є зображенням. Перерендерте слайди.")
            continue
        if fmt != "JPEG":
            errors.append(f"{name} має формат {fmt}, потрібен JPEG.")
        if size != CARD_SIZE:
            errors.append(f"{name} має розмір {size[0]}×{size[1]}, потрібно {CARD_SIZE[0]}×{CARD_SIZE[1]}.")


def check_photo(post: dict, post_path: Path, errors: list[str]) -> None:
    """Optional "photo": allowed licence, credit in the caption, big enough file."""
    photo = post.get("photo")
    if photo is None:
        return
    if not isinstance(photo, dict):
        errors.append("Поле «photo» має бути об'єктом (path, source_url, author, license, …).")
        return
    missing = [k for k in ("source_url", "author", "license") if not isinstance(photo.get(k), str) or not photo[k].strip()]
    for key in missing:
        errors.append(f"photo.{key} відсутнє або порожнє.")
    try:
        focus(photo)
    except ValueError as e:
        errors.append(str(e))
    try:
        path = photo_file(photo, post_path.parent)
        with Image.open(path) as im:
            size = im.size
        if not big_enough(*size):
            errors.append("Фото замале: після обрізання під 4:5 {}×{}, потрібно від 900×1125.".format(*crop_size(*size)))
    except ValueError as e:
        errors.append(str(e))
    except OSError:
        errors.append(f"Немає файлу фото або він пошкоджений: {photo.get('path')}.")
    if missing:
        return

    if is_own(photo):
        original = (ROOT / photo["source_url"]).resolve()
        if not original.is_relative_to(STUDIO_DIR) or not original.is_file():
            errors.append("license «own» лише для фото студії: source_url має вказувати на файл у brand/photos/.")
        return
    if normalize_license(photo["license"]) != photo["license"]:
        errors.append(f"Ліцензія фото «{photo['license']}» не дозволена. Можна лише Public domain, CC0, CC BY, CC BY-SA.")
    if not valid_url(photo["source_url"]):
        errors.append(f"photo.source_url: некоректний URL «{photo['source_url']}».")
    if photo["license"].startswith("CC") and not valid_url(str(photo.get("license_url") or "")):
        errors.append("photo.license_url: потрібне посилання на текст ліцензії.")
    caption = post.get("caption")
    if isinstance(caption, str):
        before_tags = HASHTAG_RE.split(caption, maxsplit=1)[0].strip().splitlines()
        if not before_tags or before_tags[-1].strip() != caption_credit(photo):
            errors.append(f"У caption перед хештегами має бути окремий рядок: «{caption_credit(photo)}».")


WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def check_rubric(post: dict, settings: dict, errors: list[str]) -> None:
    try:
        day = date.fromisoformat(post.get("date", ""))
    except (TypeError, ValueError):
        return
    slot = settings.get("schedule", {}).get(WEEKDAYS[day.weekday()])
    if slot and post.get("rubric") != slot["rubric"]:
        errors.append(f"Рубрика «{post.get('rubric')}» не відповідає дню {post['date']}: за розкладом "
                      f"«{slot['rubric']}» ({slot['label']}).")
    if slot and post.get("rubric_label") and post["rubric_label"] != slot["label"]:
        errors.append(f"rubric_label «{post['rubric_label']}» має бути «{slot['label']}».")


def check_folder(post: dict, post_path: Path, settings: dict, errors: list[str]) -> None:
    """Folder must be posts/<date>-<slot>/ and match the date and slot inside post.json."""
    slot = post.get("slot")
    if isinstance(slot, str) and slot and slot not in settings.get("slots", {}):
        errors.append(f"Поле «slot» = «{slot}», а має бути одне з: {', '.join(sorted(settings.get('slots', {})))}.")
    folder = post_path.parent.name
    expected = f"{post.get('date')}-{slot}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}-\d{4}", folder):
        if folder != expected:
            errors.append(f"Дата і слот у post.json ({expected}) не збігаються з папкою {folder}.")
    elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", folder):
        errors.append(f"Папка {folder} без слоту: перейменуйте на {expected}.")


def validate(post_path: Path, history_path: Path, before_render: bool = False,
             posts_dir: Path | None = None) -> tuple[list[str], list[str]]:
    try:
        post = json.loads(post_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ScriptError(f"Файл не знайдено: {post_path}")
    except json.JSONDecodeError as e:
        raise ScriptError(f"Некоректний JSON у {post_path}: {e}")
    if not isinstance(post, dict):
        raise ScriptError("post.json має містити JSON-об'єкт.")

    settings = load_settings()
    # The queue is the folder that holds posts/<date>/ (posts/ for real posts).
    posts = timeline(load_history(history_path, settings.get("legacy_slot", "1800")),
                     load_queue(posts_dir or post_path.parent.parent))
    errors: list[str] = []
    warnings: list[str] = []
    check_fields(post, errors)
    check_folder(post, post_path, settings, errors)
    check_rubric(post, settings, errors)
    check_caption(post, settings, errors, warnings)
    check_sources(post, errors)
    check_card_text(post, errors)
    check_photo(post, post_path, errors)
    check_topic(post, posts, repeat_window(settings), errors)
    if not before_render:
        check_card(post_path, errors)
    return errors, warnings


def main() -> int:
    p = argparse.ArgumentParser(description="Перевірка post.json перед публікацією.")
    p.add_argument("post_json")
    p.add_argument("--history", default=str(HISTORY_PATH), help="шлях до history.jsonl (для тестів)")
    p.add_argument("--before-render", action="store_true",
                   help="перевірити лише текст (до render_card.py), без card.jpg/about.jpg")
    p.add_argument("--posts-dir", help="папка черги (типово та, де лежить posts/<дата>/)")
    args = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        errors, warnings = validate(Path(args.post_json).resolve(), Path(args.history), args.before_render,
                                    Path(args.posts_dir) if args.posts_dir else None)
    except ScriptError as e:
        print(f"ПОМИЛКА: {e}", file=sys.stderr)
        return 1
    for w in warnings:
        print(f"Попередження: {w}")
    if errors:
        print(f"Знайдено помилок: {len(errors)}. Виправте і запустіть перевірку ще раз:", file=sys.stderr)
        for i, err in enumerate(errors, 1):
            print(f"  {i}. {err}", file=sys.stderr)
        return 1
    print(f"OK: {args.post_json} пройшов перевірку.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
