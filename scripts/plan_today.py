"""Plan for one post date.

Usage: python scripts/plan_today.py --date YYYY-MM-DD|today [--history PATH] [--posts-dir DIR]

Prints JSON: date, weekday, rubric, rubric_label, cta_due, already_published,
already_exists, recent_topics.

- "today" is the current date in settings.timezone (Europe/Kyiv).
- Both published history and the queue (posts/*/post.json with status ready)
  count: topics within settings.repeat_window_days on either side of the date
  go to recent_topics, and cta_due counts posts in date order before this date.
- cta_due is always true for rubrics listed in settings.cta_always_rubrics.
- already_exists: posts/<date>/post.json is already there (skip this date).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history import (HISTORY_PATH, POSTS_DIR, ScriptError, load_history, load_queue,  # noqa: E402
                     load_settings, parse_date, repeat_window, timeline)

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def cta_due(posts: list[dict], day: date, every_n: int) -> bool:
    """True if at least every_n - 1 posts come between the last CTA post and this date."""
    before = [e for e in posts if e["_date"] < day]
    since = 0
    for entry in reversed(before):
        if entry.get("cta"):
            return since >= every_n - 1
        since += 1
    return True  # no CTA post yet


def plan(day: date, settings: dict, history: list[dict], queue: list[dict], posts_dir: Path) -> dict:
    weekday = WEEKDAYS[day.weekday()]
    slot = settings["schedule"].get(weekday)
    if not slot:
        raise ScriptError(f"У settings.json немає рубрики для дня «{weekday}».")

    posts = timeline(history, queue)
    window = timedelta(days=repeat_window(settings))
    recent = [
        {"date": e["date"], "status": e.get("status"), "rubric": e.get("rubric", ""),
         "topic": e.get("topic", ""), "keywords": e.get("keywords", [])}
        for e in posts if e["_date"] != day and day - window <= e["_date"] <= day + window
    ]
    this_day = next((e for e in posts if e["_date"] == day), None)

    return {
        "date": day.isoformat(),
        "weekday": weekday,
        "rubric": slot["rubric"],
        "rubric_label": slot["label"],
        # Some rubrics (Saturday client tips) always carry a CTA; otherwise every N posts.
        "cta_due": slot["rubric"] in settings.get("cta_always_rubrics", [])
                   or cta_due(posts, day, int(settings["cta_every_n_posts"])),
        "already_published": bool(this_day and this_day.get("status") == "published"),
        "already_exists": (posts_dir / day.isoformat() / "post.json").is_file(),
        "recent_topics": recent,
    }


def main() -> int:
    p = argparse.ArgumentParser(description="План поста на дату.")
    p.add_argument("--date", required=True, help="YYYY-MM-DD або today (за часом Europe/Kyiv)")
    p.add_argument("--history", default=str(HISTORY_PATH), help="шлях до history.jsonl (для тестів)")
    p.add_argument("--posts-dir", default=str(POSTS_DIR), help="папка з чергою постів (для тестів)")
    args = p.parse_args()
    try:
        settings = load_settings()
        day = parse_date(args.date, settings.get("timezone", "Europe/Kyiv"))
        posts_dir = Path(args.posts_dir)
        result = plan(day, settings, load_history(Path(args.history)), load_queue(posts_dir), posts_dir)
    except ScriptError as e:
        print(f"ПОМИЛКА: {e}", file=sys.stderr)
        return 1
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
