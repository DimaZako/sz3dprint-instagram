"""Dates for the next weekly batch.

Usage: python scripts/next_dates.py [--count N] [--start YYYY-MM-DD] [--posts-dir DIR]

Starting from tomorrow (Europe/Kyiv) prints the first N dates (one per line)
that have no posts/<date>/post.json yet. Existing posts are skipped, not counted.
"""

from __future__ import annotations

import argparse
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history import POSTS_DIR, ScriptError, load_settings, parse_date, today_in  # noqa: E402

MAX_LOOKAHEAD = 366


def main() -> int:
    p = argparse.ArgumentParser(description="Дати для пачки постів.")
    p.add_argument("--count", type=int, default=7, help="скільки дат потрібно (типово 7)")
    p.add_argument("--start", help="перша дата для перевірки (типово завтра за Києвом)")
    p.add_argument("--posts-dir", default=str(POSTS_DIR))
    args = p.parse_args()
    try:
        if not 1 <= args.count <= 60:
            raise ScriptError("--count має бути від 1 до 60.")
        tz = load_settings().get("timezone", "Europe/Kyiv")
        day = parse_date(args.start, tz) if args.start else today_in(tz) + timedelta(days=1)
        posts_dir = Path(args.posts_dir)
        found = []
        for _ in range(MAX_LOOKAHEAD):
            if not (posts_dir / day.isoformat() / "post.json").is_file():
                found.append(day.isoformat())
                if len(found) == args.count:
                    break
            day += timedelta(days=1)
    except ScriptError as e:
        print(f"ПОМИЛКА: {e}", file=sys.stderr)
        return 1
    print("\n".join(found))
    return 0


if __name__ == "__main__":
    sys.exit(main())
