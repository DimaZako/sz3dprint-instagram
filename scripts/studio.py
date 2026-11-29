"""Read studio facts from config/studio.md for the "About us" slide.

The slide shows only what is written in studio.md. If a needed field is
missing, StudioError says which one, so nothing gets invented.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STUDIO_PATH = ROOT / "config" / "studio.md"


class StudioError(Exception):
    pass


def _sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current = None
    for line in text.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            sections[current] = []
        elif current and line.lstrip().startswith("- "):
            sections[current].append(line.strip()[2:].strip())
    return sections


def _kv(items: list[str]) -> dict[str, str]:
    out = {}
    for item in items:
        m = re.match(r"\*{0,2}([^:*]+?)\*{0,2}:\*{0,2}\s*(.+)", item)
        if m:
            out[m.group(1).strip()] = m.group(2).strip()
    return out


def load_studio(path: Path = STUDIO_PATH) -> dict:
    try:
        sec = _sections(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise StudioError(f"Не знайдено {path}")

    def need(section: str, key: str | None = None):
        if section not in sec or not sec[section]:
            raise StudioError(f"У studio.md немає розділу «## {section}» або він порожній.")
        if key is None:
            return sec[section]
        value = _kv(sec[section]).get(key)
        if not value:
            raise StudioError(f"У studio.md, розділ «{section}», немає рядка «{key}: …».")
        return value

    contacts = _kv(need("Контакти для постів"))
    instagram = need("Основне", "Instagram")
    telegram = contacts.get("Telegram")
    if not telegram:
        raise StudioError("У studio.md, розділ «Контакти для постів», немає рядка «Telegram: …».")
    return {
        "name": need("Основне", "Назва"),
        "city": need("Основне", "Місто"),
        "instagram": instagram,
        "services": need("Послуги"),
        "technology": need("Технології та матеріали", "Технологія"),
        "materials": [m.strip() for m in need("Технології та матеріали", "Матеріали").split(",") if m.strip()],
        "lead_normal": need("Строки", "Звичайні"),
        "lead_urgent": need("Строки", "Термінові"),
        "direct": contacts.get("Instagram Direct", instagram),
        "telegram": telegram,
    }


def about_alt_text(s: dict) -> str:
    services = " і ".join(x[0].lower() + x[1:] for x in s["services"])
    return (
        f"Слайд «Про нас»: студія {s['name']}, {services}, {s['city']}. "
        f"Технологія {s['technology']}, матеріали: {', '.join(s['materials'])}. "
        f"Строки: звичайні {s['lead_normal']}, термінові {s['lead_urgent']}. "
        f"Замовлення: Direct {s['direct']} або Telegram {s['telegram']}."
    )
