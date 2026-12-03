"""Queue state for the publishing workflow.

Usage:
  python scripts/check_queue.py --date YYYY-MM-DD|today --slot 0900|1800 [--posts-dir DIR] [--github-output]
  python scripts/check_queue.py --now [--window-hours H] [--github-output]

--now picks today's date and the slot whose Kyiv time window contains the current
Kyiv time: from the slot time up to H hours later (default 2). If no window
matches (an extra cron run of the wrong season), it prints due=false.

Prints key=value lines (and appends them to $GITHUB_OUTPUT with --github-output):
  due        true if a slot was selected (always true with --date/--slot)
  date, slot, post_id
  exists     true if posts/<date>-<slot>/post.json exists
  status     its status (ready / published / empty)
  path       posts/<date>-<slot>/post.json
  remaining  ready posts after this one (what is left in the queue)
  last       the last queued post id (empty if none)
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history import (POSTS_DIR, ScriptError, check_slot, load_queue, load_settings,  # noqa: E402
                     now_in, parse_date, post_id)


def slot_for(now: datetime, settings: dict, window_hours: float) -> str | None:
    """The slot whose [time, time + window) contains `now` (Kyiv time), if any."""
    for slot, hhmm in sorted(settings["slots"].items()):
        h, m = map(int, hhmm.split(":"))
        start = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if start <= now < start + timedelta(hours=window_hours):
            return slot
    return None


def main() -> int:
    p = argparse.ArgumentParser(description="Стан черги постів.")
    p.add_argument("--date")
    p.add_argument("--slot")
    p.add_argument("--now", action="store_true", help="поточний слот за часом Києва")
    p.add_argument("--now-time", help=argparse.SUPPRESS)  # tests: fixed Kyiv time, e.g. 2026-12-04T09:07
    p.add_argument("--window-hours", type=float, default=2)
    p.add_argument("--posts-dir", default=str(POSTS_DIR))
    p.add_argument("--github-output", action="store_true", help="дописати результат у $GITHUB_OUTPUT")
    args = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        settings = load_settings()
        tz = settings.get("timezone", "Europe/Kyiv")
        if args.now:
            now = datetime.fromisoformat(args.now_time) if args.now_time else now_in(tz)
            day, slot = now.date(), slot_for(now, settings, args.window_hours)
        else:
            if not args.date or not args.slot:
                raise ScriptError("Потрібно --date і --slot або --now.")
            day, slot = parse_date(args.date, tz), check_slot(args.slot, settings)
        posts_dir = Path(args.posts_dir)
        queue = load_queue(posts_dir)
    except ScriptError as e:
        print(f"ПОМИЛКА: {e}", file=sys.stderr)
        return 1

    if slot is None:
        out = {"due": "false", "date": day.isoformat(), "slot": "", "post_id": "", "exists": "false",
               "status": "", "path": "", "remaining": "0", "last": ""}
    else:
        key = (day, slot)
        this = next((e for e in queue if (e["_date"], e["slot"]) == key), None)
        later = [e for e in queue if (e["_date"], e["slot"]) > key and e.get("status") == "ready"]
        pid = post_id(day, slot)
        out = {
            "due": "true",
            "date": day.isoformat(),
            "slot": slot,
            "post_id": pid,
            "exists": "true" if this else "false",
            "status": (this or {}).get("status", ""),
            "path": f"{posts_dir.as_posix().rstrip('/')}/{pid}/post.json",
            "remaining": str(len(later)),
            "last": post_id(later[-1]["date"], later[-1]["slot"]) if later else "",
        }
    lines = [f"{k}={v}" for k, v in out.items()]
    print("\n".join(lines))
    if args.github_output:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
