"""Free post slots for the next weekly batch.

Usage: python scripts/next_dates.py [--count N] [--start YYYY-MM-DD] [--posts-dir DIR]

Starting from tomorrow (Europe/Kyiv), takes the first N days that still have a
free slot and prints every free slot of those days as <date> <slot>, one per
line, in order (for example "2026-12-07 0900"). A slot is free when
posts/<date>-<slot>/post.json does not exist; existing posts are never touched.
"""

from __future__ import annotations

import argparse
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history import POSTS_DIR, ScriptError, load_settings, parse_date, post_id, slots, today_in  # noqa: E402

MAX_LOOKAHEAD = 366


def main() -> int:
    p = argparse.ArgumentParser(description="Вільні слоти для пачки постів.")
    p.add_argument("--count", type=int, default=7, help="скільки днів із вільними слотами (типово 7)")
    p.add_argument("--start", help="перша дата для перевірки (типово завтра за Києвом)")
    p.add_argument("--posts-dir", default=str(POSTS_DIR))
    args = p.parse_args()
    try:
        if not 1 <= args.count <= 60:
            raise ScriptError("--count має бути від 1 до 60.")
        settings = load_settings()
        tz = settings.get("timezone", "Europe/Kyiv")
        day = parse_date(args.start, tz) if args.start else today_in(tz) + timedelta(days=1)
        posts_dir = Path(args.posts_dir)
        found, days = [], 0
        for _ in range(MAX_LOOKAHEAD):
            free = [s for s in slots(settings) if not (posts_dir / post_id(day, s) / "post.json").is_file()]
            if free:
                found += [f"{day.isoformat()} {s}" for s in free]
                days += 1
                if days == args.count:
                    break
            day += timedelta(days=1)
    except ScriptError as e:
        print(f"ПОМИЛКА: {e}", file=sys.stderr)
        return 1
    print("\n".join(found))
    return 0


if __name__ == "__main__":
    sys.exit(main())
