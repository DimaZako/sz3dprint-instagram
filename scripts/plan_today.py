"""Plan for one post: a date and a slot (09:00 or 18:00 Kyiv time).

Usage: python scripts/plan_today.py --date YYYY-MM-DD|today --slot 0900|1800
                                    [--history PATH] [--posts-dir DIR]

Prints JSON: date, slot, post_id, folder, weekday, rubric, rubric_label, cta_due,
already_published, already_exists, recent_topics.

- Both slots of a day use the rubric of that weekday (two different topics).
- "today" is the current date in settings.timezone (Europe/Kyiv).
- Published history and the queue (posts/*/post.json with status ready) both
  count: topics within settings.repeat_window_days on either side of the date
  go to recent_topics, and cta_due counts posts in date+slot order before this one.
- cta_due is always true for rubrics listed in settings.cta_always_rubrics.
- already_exists: posts/<date>-<slot>/post.json is already there (skip it).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history import (HISTORY_PATH, POSTS_DIR, ScriptError, check_slot, load_history,  # noqa: E402
                     load_queue, load_settings, parse_date, post_id, repeat_window, timeline)

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def cta_due(posts: list[dict], key: tuple, every_n: int) -> bool:
    """True if at least every_n - 1 posts come between the last CTA post and this one."""
    before = [e for e in posts if (e["_date"], e["slot"]) < key]
    since = 0
    for entry in reversed(before):
        if entry.get("cta"):
            return since >= every_n - 1
        since += 1
    return True  # no CTA post yet


def plan(day: date, slot: str, settings: dict, history: list[dict], queue: list[dict], posts_dir: Path) -> dict:
    weekday = WEEKDAYS[day.weekday()]
    rubric = settings["schedule"].get(weekday)
    if not rubric:
        raise ScriptError(f"У settings.json немає рубрики для дня «{weekday}».")

    key = (day, slot)
    posts = timeline(history, queue)
    window = timedelta(days=repeat_window(settings))
    recent = [
        {"post_id": post_id(e["date"], e["slot"]), "date": e["date"], "slot": e["slot"],
         "status": e.get("status"), "rubric": e.get("rubric", ""), "topic": e.get("topic", ""),
         "keywords": e.get("keywords", [])}
        for e in posts if (e["_date"], e["slot"]) != key and day - window <= e["_date"] <= day + window
    ]
    this = next((e for e in posts if (e["_date"], e["slot"]) == key), None)
    pid = post_id(day, slot)

    return {
        "date": day.isoformat(),
        "slot": slot,
        "post_id": pid,
        "folder": f"posts/{pid}",
        "weekday": weekday,
        "rubric": rubric["rubric"],
        "rubric_label": rubric["label"],
        # Some rubrics (Saturday client tips) always carry a CTA; otherwise every N posts.
        "cta_due": rubric["rubric"] in settings.get("cta_always_rubrics", [])
                   or cta_due(posts, key, int(settings["cta_every_n_posts"])),
        "already_published": bool(this and this.get("status") == "published"),
        "already_exists": (posts_dir / pid / "post.json").is_file(),
        "recent_topics": recent,
    }


def main() -> int:
    p = argparse.ArgumentParser(description="План поста на дату і слот.")
    p.add_argument("--date", required=True, help="YYYY-MM-DD або today (за часом Europe/Kyiv)")
    p.add_argument("--slot", required=True, help="слот публікації: 0900 або 1800")
    p.add_argument("--history", default=str(HISTORY_PATH), help="шлях до history.jsonl (для тестів)")
    p.add_argument("--posts-dir", default=str(POSTS_DIR), help="папка з чергою постів (для тестів)")
    args = p.parse_args()
    try:
        settings = load_settings()
        day = parse_date(args.date, settings.get("timezone", "Europe/Kyiv"))
        slot = check_slot(args.slot, settings)
        posts_dir = Path(args.posts_dir)
        history = load_history(Path(args.history), settings.get("legacy_slot", "1800"))
        result = plan(day, slot, settings, history, load_queue(posts_dir), posts_dir)
    except ScriptError as e:
        print(f"ПОМИЛКА: {e}", file=sys.stderr)
        return 1
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
