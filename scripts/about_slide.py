"""Second carousel slide: "About us". Three designs that rotate by date.

All text comes from config/studio.md via studio.load_studio().
"""

from __future__ import annotations

from datetime import date

from PIL import Image, ImageDraw

import render_card as rc
from studio import StudioError, load_studio

DOT = " · "


class Painter:
    """Small helper around ImageDraw with brand fonts and overflow checks."""

    def __init__(self, img: Image.Image, fonts: dict, colors: dict):
        self.img = img
        self.d = ImageDraw.Draw(img)
        self.fonts = fonts
        self.c = colors

    def font(self, kind: str, size: int):
        return rc.font(self.fonts[kind], size)

    def color(self, name: str):
        return rc.hex_rgb(self.c[name]) if isinstance(name, str) and not name.startswith("#") else rc.hex_rgb(name)

    def lines(self, text: str, kind: str, size: int, width: int, max_lines: int, what: str):
        f = self.font(kind, size)
        lines = rc.wrap_balanced(text, f, width)
        if lines is None or len(lines) > max_lines:
            raise rc.CardError(f"Слайд «Про нас»: «{what}» не вміщується ({text}). Скоротіть це в studio.md.")
        return f, lines

    def text_block(self, x, y, text, kind, size, width, fill, max_lines=2, leading=1.25,
                   align="left", what="текст") -> int:
        f, lines = self.lines(text, kind, size, width, max_lines, what)
        step = round(size * leading)
        for i, line in enumerate(lines):
            lx = x + (width - f.getlength(line)) / 2 if align == "center" else x
            self.d.text((lx, y + i * step), line, font=f, fill=self.color(fill))
        ascent, descent = f.getmetrics()
        return y + step * (len(lines) - 1) + ascent + descent

    def label(self, x, y, text, fill="accent", size=28, align="left", width=0) -> int:
        f = self.font("label", size)
        t = text.upper()
        lx = x + (width - f.getlength(t)) / 2 if align == "center" else x
        self.d.text((lx, y), t, font=f, fill=self.color(fill))
        a, dsc = f.getmetrics()
        return y + a + dsc

    def logo(self, logo: Image.Image, x, y, height) -> int:
        scaled = logo.resize((round(logo.width * height / logo.height), height), Image.LANCZOS)
        self.img.paste(scaled, (round(x), round(y)), scaled)
        return scaled.width


def facts(s: dict) -> list[tuple[str, str]]:
    return [
        ("Послуги", DOT.join(s["services"])),
        ("Технологія", s["technology"]),
        ("Матеріали", DOT.join(s["materials"])),
        ("Строки", f"{s['lead_normal']}{DOT}терміново {s['lead_urgent']}"),
    ]


def check_bottom(y: float, limit: float) -> None:
    if y > limit:
        raise rc.CardError("Слайд «Про нас»: текст не вміщується по висоті. Скоротіть дані в studio.md.")


# ---------- design 1: list ----------

def design_list(p: Painter, s: dict, logo: Image.Image) -> None:
    M, W, H = rc.MARGIN, rc.W, rc.H
    width = W - 2 * M
    rc.draw_background(p.img, p.c, rc.STYLES[1], logo)
    p.d = ImageDraw.Draw(p.img)
    top = rc.draw_pill(p.d, "Про нас", p.fonts, p.c, rc.STYLES[1])

    y = top + 70
    lw = p.logo(logo, M, y, 150)
    tx = M + lw + 36
    name_bottom = p.text_block(tx, y + 6, s["name"], "headline", 84, W - M - tx, "text", 1, what="назва")
    p.text_block(tx, name_bottom + 8, s["city"], "body", 40, W - M - tx, "text_muted", 1, what="місто")

    y += 150 + 60
    p.d.line((M, y, W - M, y), fill=p.color("surface"), width=2)
    y += 44
    for title, value in facts(s):
        y = p.label(M, y, title) + 10
        y = p.text_block(M, y, value, "body", 42, width, "text", 2, what=title) + 38

    box_top = H - M - 210
    check_bottom(y - 20, box_top)
    p.d.rounded_rectangle((M, box_top, W - M, H - M), radius=28, fill=p.color("surface"))
    yy = p.label(M + 40, box_top + 34, "Замовлення", size=26) + 16
    f = p.font("label", 40)
    for k, v in (("Direct", s["direct"]), ("Telegram", s["telegram"])):
        p.d.text((M + 40, yy), k, font=f, fill=p.color("text_muted"))
        p.d.text((M + 40 + 230, yy), v, font=f, fill=p.color("accent"))
        yy += 58


# ---------- design 2: tiles ----------

def design_tiles(p: Painter, s: dict, logo: Image.Image) -> None:
    M, W, H = rc.MARGIN, rc.W, rc.H
    width = W - 2 * M
    rc.draw_background(p.img, p.c, rc.STYLES[2], logo)
    p.d = ImageDraw.Draw(p.img)

    lh = 120
    lw = round(logo.width * lh / logo.height)
    p.logo(logo, (W - lw) / 2, M, lh)
    y = p.text_block(M, M + lh + 24, s["name"], "headline", 84, width, "text", 1, align="center", what="назва")
    y = p.text_block(M, y + 4, s["city"], "body", 40, width, "text_muted", 1, align="center", what="місто")

    gap = 24
    bar_h = 190
    bar_top = H - M - bar_h
    gy = y + 44
    tw = (width - gap) // 2
    th = (bar_top - 36 - gy - gap) // 2
    tile_values = {
        "Послуги": s["services"],
        "Технологія": [s["technology"]],
        "Матеріали": [", ".join(s["materials"])],
        "Строки": [s["lead_normal"], f"терміново {s['lead_urgent']}"],
    }
    for i, (title, parts) in enumerate(tile_values.items()):
        x0 = M + (i % 2) * (tw + gap)
        y0 = gy + (i // 2) * (th + gap)
        p.d.rounded_rectangle((x0, y0, x0 + tw, y0 + th), radius=26, fill=p.color("surface"))
        ty = p.label(x0 + 32, y0 + 30, title, size=26) + 14
        for part in parts:
            ty = p.text_block(x0 + 32, ty, part, "body", 36, tw - 64, "text", 2, leading=1.22, what=title) + 6
        check_bottom(ty, y0 + th - 10)

    p.d.rounded_rectangle((M, bar_top, W - M, H - M), radius=28, fill=p.color("primary"))
    f = p.font("label", 40)
    line = f"Direct {s['direct']}{DOT}Telegram {s['telegram']}"
    if f.getlength(line) > width - 60:
        f = p.font("label", 34)
    cy = (bar_top + H - M) / 2
    p.label(M, cy - 62, "Замовлення", fill="#FFFFFF", size=26, align="center", width=width)
    p.d.text((W / 2, cy + 18), line, font=f, fill=(255, 255, 255), anchor="mm")


# ---------- design 3: accent ----------

def design_accent(p: Painter, s: dict, logo: Image.Image) -> None:
    M, W, H = rc.MARGIN, rc.W, rc.H
    width = W - 2 * M
    top_c, bottom_c = p.color("primary_dark"), p.color("primary")
    grad = Image.new("RGB", (1, H))
    for yy in range(H):
        t = yy / (H - 1)
        grad.putpixel((0, yy), tuple(round(a + (b - a) * t) for a, b in zip(top_c, bottom_c)))
    p.img.paste(grad.resize((W, H)))
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for yy in range(0, H, 14):
        od.line((0, yy, W, yy), fill=(255, 255, 255, 12), width=1)
    p.img.paste(overlay, (0, 0), overlay)
    p.d = ImageDraw.Draw(p.img)

    badge = 170
    p.d.ellipse((M, M, M + badge, M + badge), fill=p.color("background"))
    lh = 104
    lw = round(logo.width * lh / logo.height)
    p.logo(logo, M + (badge - lw) / 2, M + (badge - lh) / 2, lh)
    p.label(M + badge + 36, M + badge / 2 - 18, "Про нас", fill="#FFFFFF", size=32)

    y = M + badge + 70
    y = p.text_block(M, y, s["name"], "headline", 112, width, "#FFFFFF", 1, what="назва") + 14
    services = " і ".join([s["services"][0]] + [x[0].lower() + x[1:] for x in s["services"][1:]])
    y = p.text_block(M, y, f"{services}{DOT}{s['city']}", "body", 42, width, "#E6F1FC", 2, what="послуги") + 56

    y = p.label(M, y, "Матеріали", fill="#BFE3FF", size=26) + 16
    f = p.font("label", 40)
    x = M
    chip_h = 74
    for m in s["materials"]:
        cw = f.getlength(m) + 64
        if x + cw > W - M:
            x, y = M, y + chip_h + 16
        p.d.rounded_rectangle((x, y, x + cw, y + chip_h), radius=chip_h // 2, outline=(255, 255, 255), width=3)
        p.d.text((x + cw / 2, y + chip_h / 2), m, font=f, fill=(255, 255, 255), anchor="mm")
        x += cw + 16
    y += chip_h + 50

    col = (width - 40) // 2
    y1 = p.label(M, y, "Технологія", fill="#BFE3FF", size=26) + 12
    p.text_block(M, y1, s["technology"], "headline", 56, col, "#FFFFFF", 1, what="технологія")
    y2 = p.label(M + col + 40, y, "Строки", fill="#BFE3FF", size=26) + 12
    y2 = p.text_block(M + col + 40, y2, s["lead_normal"], "body", 40, col, "#FFFFFF", 1, what="строки") + 4
    y2 = p.text_block(M + col + 40, y2, f"терміново {s['lead_urgent']}", "body", 34, col, "#E6F1FC", 1, what="строки")

    box_top = H - M - 200
    check_bottom(y2 + 30, box_top)
    p.d.rounded_rectangle((M, box_top, W - M, H - M), radius=28, fill=p.color("background"))
    yy = p.label(M + 40, box_top + 32, "Замовлення", size=26) + 16
    f = p.font("label", 40)
    for k, v in (("Direct", s["direct"]), ("Telegram", s["telegram"])):
        p.d.text((M + 40, yy), k, font=f, fill=p.color("text_muted"))
        p.d.text((M + 40 + 230, yy), v, font=f, fill=p.color("accent"))
        yy += 56


DESIGNS = {1: design_list, 2: design_tiles, 3: design_accent}


def variant_for(day: date, rotation: list[int]) -> int:
    """Rotate designs by calendar day, so neighbouring days always differ."""
    return rotation[day.toordinal() % len(rotation)]


def render_about(out, day: date, brand: dict, fonts: dict, logo: Image.Image, variant: int | None = None) -> int:
    try:
        studio = load_studio()
    except StudioError as e:
        raise rc.CardError(str(e))
    rotation = brand.get("about_rotation", [1, 2, 3])
    variant = variant or variant_for(day, rotation)
    if variant not in DESIGNS:
        raise rc.CardError(f"Невідомий дизайн слайда «Про нас»: {variant}. Доступні: 1, 2, 3.")
    colors = rc.card_colors(brand, rc.STYLES[1])
    all_text = " ".join([*map(str, studio.values()), "ПРО НАС ЗАМОВЛЕННЯ ПОСЛУГИ ТЕХНОЛОГІЯ МАТЕРІАЛИ СТРОКИ терміново ·"])
    for kind in ("headline", "label", "body"):
        rc.check_glyphs(all_text.replace("[", "").replace("]", "").replace("'", ""), fonts[kind])

    img = Image.new("RGB", (rc.W, rc.H))
    DESIGNS[variant](Painter(img, fonts, colors), studio, logo)
    rc.save_jpeg(img, out)
    return variant
