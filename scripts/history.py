"""Shared helpers: project paths, settings, data/history.jsonl and the post queue.

Posts go out twice a day, in slots from settings.slots ("0900" and "1800",
Kyiv time). A post is identified by its date and slot; its folder is
posts/<YYYY-MM-DD>-<slot>/ (for example posts/2026-12-04-0900/).

history.jsonl holds one JSON object per published post, for example:
{"date": "2026-11-28", "slot": "1800", "status": "published", "rubric": "client_tips",
 "topic": "Як обрати матеріал під задачу", "keywords": ["PETG"], "cta": true, ...}
Records without "slot" (made before slots existed) count as settings.legacy_slot.

The queue is posts/<date>-<slot>/post.json with status "ready" (prepared,
waiting) or "published". timeline() merges history and queue into one list of
posts ordered by date and slot, which plan_today.py and validate_post.py use for
topic repeats and cta_due.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTINGS_PATH = ROOT / "config" / "settings.json"
HISTORY_PATH = ROOT / "data" / "history.jsonl"
POSTS_DIR = ROOT / "posts"
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
FOLDER_RE = re.compile(r"(\d{4}-\d{2}-\d{2})-(\d{4})")
DEFAULT_LEGACY_SLOT = "1800"


class ScriptError(Exception):
    pass


def load_settings() -> dict:
    try:
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ScriptError(f"Не знайдено {SETTINGS_PATH}")
    except json.JSONDecodeError as e:
        raise ScriptError(f"Некоректний JSON у {SETTINGS_PATH}: {e}")


def slots(settings: dict) -> list[str]:
    """Slot ids in time order, e.g. ["0900", "1800"]."""
    s = settings.get("slots") or {}
    if not s:
        raise ScriptError("У settings.json немає параметра slots.")
    return sorted(s)


def check_slot(slot: str, settings: dict) -> str:
    if slot not in slots(settings):
        raise ScriptError(f"Невідомий слот «{slot}». Доступні: {', '.join(slots(settings))}.")
    return slot


def post_id(day: date | str, slot: str) -> str:
    """Folder name and id of a post: 2026-12-04-0900."""
    return f"{day if isinstance(day, str) else day.isoformat()}-{slot}"


def today_in(tz_name: str) -> date:
    return now_in(tz_name).date()


def now_in(tz_name: str) -> datetime:
    try:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    except ImportError:
        raise ScriptError("Потрібен Python 3.9+ (модуль zoneinfo).")
    for name in (tz_name, "Europe/Kiev") if tz_name == "Europe/Kyiv" else (tz_name,):
        try:
            return datetime.now(ZoneInfo(name))
        except ZoneInfoNotFoundError:
            continue
    raise ScriptError(f"Не знайдено часовий пояс {tz_name}. Встановіть залежності: pip install -r requirements.txt")


def parse_date(value: str, tz_name: str) -> date:
    if value == "today":
        return today_in(tz_name)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ScriptError(f"Неправильна дата «{value}». Формат: YYYY-MM-DD або today.")


def _key(entry: dict) -> tuple:
    return (entry["_date"], entry["slot"])


def load_history(path: Path = HISTORY_PATH, legacy_slot: str = DEFAULT_LEGACY_SLOT) -> list[dict]:
    """Read history.jsonl; skips blank lines, fails loudly on broken ones."""
    if not path.exists():
        return []
    entries = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
            entry["_date"] = date.fromisoformat(entry["date"])
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
            raise ScriptError(f"{path.name}, рядок {n}: некоректний запис ({e}).")
        entry["slot"] = str(entry.get("slot") or legacy_slot)
        entries.append(entry)
    entries.sort(key=_key)
    return entries


def load_queue(posts_dir: Path = POSTS_DIR) -> list[dict]:
    """All posts/<date>-<slot>/post.json files (any status), sorted by date and slot."""
    entries = []
    if not posts_dir.is_dir():
        return entries
    for folder in sorted(posts_dir.iterdir()):
        m = FOLDER_RE.fullmatch(folder.name)
        pj = folder / "post.json"
        if not (folder.is_dir() and m and pj.is_file()):
            continue
        try:
            entry = json.loads(pj.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise ScriptError(f"Некоректний JSON у {pj}: {e}")
        if not isinstance(entry, dict):
            raise ScriptError(f"{pj}: очікується JSON-об'єкт.")
        entry["date"], entry["slot"] = m.group(1), m.group(2)
        entry["_date"] = date.fromisoformat(m.group(1))
        entry["_path"] = pj
        entries.append(entry)
    entries.sort(key=_key)
    return entries


def timeline(history: list[dict], queue: list[dict]) -> list[dict]:
    """Published history plus queued posts, one entry per date+slot (history wins), in order."""
    by_key = {_key(e): e for e in queue if e.get("status") in ("ready", "published")}
    for e in history:
        if e.get("status") == "published":
            by_key[_key(e)] = e
    return [by_key[k] for k in sorted(by_key)]


def repeat_window(settings: dict) -> int:
    """Days during which a topic must not repeat (shared by plan_today and validate_post)."""
    try:
        return int(settings["repeat_window_days"])
    except (KeyError, TypeError, ValueError):
        raise ScriptError("У settings.json немає коректного параметра repeat_window_days.")


def published(entries: list[dict]) -> list[dict]:
    return [e for e in entries if e.get("status") == "published"]


def normalize_topic(text: str) -> str:
    text = text.lower().replace("’", "'").replace("ʼ", "'")
    text = re.sub(r"[^\w' ]+", " ", text)
    return " ".join(text.split())
