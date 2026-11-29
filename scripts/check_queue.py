"""Queue state for the publishing workflow.

Usage: python scripts/check_queue.py --date YYYY-MM-DD|today [--posts-dir DIR] [--github-output]

Prints key=value lines (and appends them to $GITHUB_OUTPUT with --github-output):
  date       the post date
  exists     true if posts/<date>/post.json exists
  status     its status (ready / published / empty)
  path       posts/<date>/post.json
  remaining  ready posts with a date after <date> (what is left in the queue)
  last_date  the last date in the queue (empty if none)
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history import POSTS_DIR, ScriptError, load_queue, load_settings, parse_date  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(description="Стан черги постів.")
    p.add_argument("--date", required=True)
    p.add_argument("--posts-dir", default=str(POSTS_DIR))
    p.add_argument("--github-output", action="store_true", help="дописати результат у $GITHUB_OUTPUT")
    args = p.parse_args()
    try:
        day = parse_date(args.date, load_settings().get("timezone", "Europe/Kyiv"))
        posts_dir = Path(args.posts_dir)
        queue = load_queue(posts_dir)
    except ScriptError as e:
        print(f"ПОМИЛКА: {e}", file=sys.stderr)
        return 1
    this = next((e for e in queue if e["_date"] == day), None)
    later = [e for e in queue if e["_date"] > day and e.get("status") == "ready"]
    out = {
        "date": day.isoformat(),
        "exists": "true" if this else "false",
        "status": (this or {}).get("status", ""),
        "path": f"{posts_dir.as_posix().rstrip('/')}/{day.isoformat()}/post.json",
        "remaining": str(len(later)),
        "last_date": later[-1]["date"] if later else "",
    }
    lines = [f"{k}={v}" for k, v in out.items()]
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(lines))
    if args.github_output:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
