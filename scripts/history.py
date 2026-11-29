"""Shared helpers: project paths, settings, data/history.jsonl and the post queue.

history.jsonl holds one JSON object per published post, for example:
{"date": "2026-11-28", "status": "published", "rubric": "client_tips",
 "topic": "Як обрати матеріал під задачу", "keywords": ["PETG", "міцність"], "cta": true, ...}

The queue is posts/<YYYY-MM-DD>/post.json with status "ready" (prepared, waiting)
or "published". timeline() merges both into one list of posts ordered by date,
which plan_today.py and validate_post.py use for topic repeats and cta_due.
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


class ScriptError(Exception):
    pass


def load_settings() -> dict:
    try:
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ScriptError(f"Не знайдено {SETTINGS_PATH}")
    except json.JSONDecodeError as e:
        raise ScriptError(f"Некоректний JSON у {SETTINGS_PATH}: {e}")


def today_in(tz_name: str) -> date:
    try:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    except ImportError:
        raise ScriptError("Потрібен Python 3.9+ (модуль zoneinfo).")
    for name in (tz_name, "Europe/Kiev") if tz_name == "Europe/Kyiv" else (tz_name,):
        try:
            return datetime.now(ZoneInfo(name)).date()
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


def load_history(path: Path = HISTORY_PATH) -> list[dict]:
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
        entries.append(entry)
    entries.sort(key=lambda e: e["_date"])
    return entries


def load_queue(posts_dir: Path = POSTS_DIR) -> list[dict]:
    """All posts/<date>/post.json files (any status), sorted by date."""
    entries = []
    if not posts_dir.is_dir():
        return entries
    for folder in sorted(posts_dir.iterdir()):
        pj = folder / "post.json"
        if not (folder.is_dir() and DATE_RE.fullmatch(folder.name) and pj.is_file()):
            continue
        try:
            entry = json.loads(pj.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise ScriptError(f"Некоректний JSON у {pj}: {e}")
        if not isinstance(entry, dict):
            raise ScriptError(f"{pj}: очікується JSON-об'єкт.")
        entry["date"] = folder.name
        entry["_date"] = date.fromisoformat(folder.name)
        entry["_path"] = pj
        entries.append(entry)
    return entries


def timeline(history: list[dict], queue: list[dict]) -> list[dict]:
    """Published history plus queued posts, one entry per date (history wins), by date."""
    by_date = {e["date"]: e for e in queue if e.get("status") in ("ready", "published")}
    for e in history:
        if e.get("status") == "published":
            by_date[e["date"]] = e
    return sorted(by_date.values(), key=lambda e: e["_date"])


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
