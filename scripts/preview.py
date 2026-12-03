"""Build posts/preview.html with every queued post (status ready).

Usage: python scripts/preview.py [--posts-dir DIR]

For each post: date, rubric, topic, CTA, both slides side by side and the
full caption. Open the file in a browser. To change the caption, edit
posts/<date>-<slot>/post.json; after changing headline or card_text re-render with
python scripts/render_card.py posts/<date>-<slot>/post.json and rebuild the preview.
"""

from __future__ import annotations

import argparse
import html
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history import POSTS_DIR, ScriptError, load_queue, load_settings, post_id  # noqa: E402

HASHTAG_RE = re.compile(r"(?<![\w#])#\w+")
WEEKDAYS_UA = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"]

CSS = """
:root { --bg:#14171B; --card:#1D2126; --line:#2C3238; --text:#E9EEF3; --muted:#A9B4C0; --accent:#3FD0F5; --ok:#3ECF8E; --warn:#F5B83F; }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--text); font:16px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
header { padding:24px 16px 8px; max-width:1180px; margin:0 auto; }
h1 { margin:0 0 4px; font-size:24px; }
.sub { color:var(--muted); font-size:14px; }
table.sum { border-collapse:collapse; margin:16px 0 8px; width:100%; font-size:14px; }
.sum th, .sum td { text-align:left; padding:6px 10px; border-bottom:1px solid var(--line); }
.sum th { color:var(--muted); font-weight:600; }
main { max-width:1180px; margin:0 auto; padding:0 16px 48px; }
article { background:var(--card); border:1px solid var(--line); border-radius:14px; padding:18px; margin:22px 0; }
.meta { display:flex; flex-wrap:wrap; gap:8px 14px; align-items:baseline; margin-bottom:14px; }
.date { font-weight:700; font-size:18px; }
.pill { font-size:12px; padding:2px 10px; border-radius:99px; border:1px solid var(--line); color:var(--muted); }
.pill.cta { color:var(--ok); border-color:var(--ok); }
.topic { font-weight:600; }
.slides { display:grid; grid-template-columns:1fr 1fr; gap:12px; }
.slides img { width:100%; height:auto; border-radius:8px; display:block; border:1px solid var(--line); }
.caption { white-space:pre-wrap; margin-top:16px; padding:14px; background:var(--bg); border-radius:10px; }
.caption .tag { color:var(--accent); }
.stats { color:var(--muted); font-size:13px; margin-top:8px; }
.stats .bad { color:var(--warn); }
.path { color:var(--muted); font-size:13px; font-family:ui-monospace, Consolas, monospace; }
.missing { padding:40px 10px; text-align:center; color:var(--warn); border:1px dashed var(--warn); border-radius:8px; }
@media (max-width:700px) { .slides { grid-template-columns:1fr; } }
"""


def slide(folder: Path, name: str, pid: str) -> str:
    if (folder / name).is_file():
        return f'<img src="{pid}/{name}" alt="{name}">'
    return f'<div class="missing">Немає {name}: запустіть render_card.py</div>'


def caption_html(text: str) -> str:
    escaped = html.escape(text)
    return HASHTAG_RE.sub(lambda m: f'<span class="tag">{m.group(0)}</span>', escaped)


def build(posts_dir: Path) -> tuple[Path, list[dict]]:
    ready = [e for e in load_queue(posts_dir) if e.get("status") == "ready"]
    times = load_settings().get("slots", {})
    rows, articles = [], []
    for e in ready:
        d = e["date"]
        pid = post_id(d, e["slot"])
        when = f"{d} {times.get(e['slot'], e['slot'])}"
        cap = e.get("caption", "") or ""
        text_len = len(" ".join(HASHTAG_RE.sub("", cap).split()))
        tags = len(HASHTAG_RE.findall(cap))
        cta = "так" if e.get("cta") else "ні"
        wd = WEEKDAYS_UA[e["_date"].weekday()]
        rows.append(f"<tr><td>{when} ({wd})</td><td>{html.escape(str(e.get('rubric_label', '')))}</td>"
                    f"<td>{html.escape(str(e.get('topic', '')))}</td><td>{cta}</td></tr>")
        len_cls = "" if 1200 <= text_len <= 1900 and len(cap) <= 2200 else ' class="bad"'
        articles.append(f"""
<article id="{pid}">
  <div class="meta">
    <span class="date">{when} ({wd})</span>
    <span class="pill">{html.escape(str(e.get('rubric_label', '')))}</span>
    {'<span class="pill cta">CTA</span>' if e.get('cta') else ''}
    <span class="topic">{html.escape(str(e.get('topic', '')))}</span>
  </div>
  <div class="slides">{slide(e['_path'].parent, 'card.jpg', pid)}{slide(e['_path'].parent, 'about.jpg', pid)}</div>
  <div class="caption">{caption_html(cap)}</div>
  <div class="stats"><span{len_cls}>Текст без хештегів: {text_len} знаків · усього {len(cap)}/2200</span> · хештегів: {tags}</div>
  <div class="path">posts/{pid}/post.json</div>
</article>""")

    generated = datetime.now().strftime("%Y-%m-%d %H:%M")
    body = (f"<table class='sum'><tr><th>Дата</th><th>Рубрика</th><th>Тема</th><th>CTA</th></tr>{''.join(rows)}</table>"
            if rows else "<p>У черзі немає постів зі статусом ready.</p>")
    page = f"""<!doctype html>
<html lang="uk"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Черга постів</title><style>{CSS}</style></head>
<body><header><h1>Черга постів SZ.3dprint</h1>
<div class="sub">Постів у черзі: {len(ready)} · згенеровано {generated}. Правки caption: posts/&lt;дата&gt;-&lt;слот&gt;/post.json, потім знову python scripts/preview.py</div>
{body}</header><main>{''.join(articles)}</main></body></html>
"""
    out = posts_dir / "preview.html"
    out.write_text(page, encoding="utf-8")
    return out, ready


def main() -> int:
    p = argparse.ArgumentParser(description="HTML-прев'ю черги постів.")
    p.add_argument("--posts-dir", default=str(POSTS_DIR))
    args = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        out, ready = build(Path(args.posts_dir))
    except ScriptError as e:
        print(f"ПОМИЛКА: {e}", file=sys.stderr)
        return 1
    print(f"Прев'ю: {out} (постів у черзі: {len(ready)})")
    for e in ready:
        print(f"  {e['date']} {e['slot']}  {e.get('rubric_label', '')}  «{e.get('topic', '')}»  CTA: {'так' if e.get('cta') else 'ні'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
