"""Render the Instagram card for a daily post.

Usage: python scripts/render_card.py posts/<YYYY-MM-DD>/post.json

Reads rubric_label, headline and card_text from post.json and writes
card.jpg (1080x1350 JPEG) next to it. Colours, fonts, logo and handle come
from config/brand.json. If the text cannot fit at the minimum font sizes,
the script exits with an error instead of cutting the text.

With a "photo" object in post.json (see photo.py) the card uses layout A: the
photo fills the slide and fades into the background colour under the text.
Without it the card keeps the plain design.
"""

from __future__ import annotations

import json
import math
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
# about_slide imports this module by name; reuse it when run as a script (one CardError class).
sys.modules.setdefault("render_card", sys.modules[__name__])

from PIL import Image, ImageDraw, ImageFont

from photo import card_credit, crop_box, focus, photo_file

ROOT = Path(__file__).resolve().parent.parent
BRAND_PATH = ROOT / "config" / "brand.json"

W, H = 1080, 1350
MARGIN = 80
MAX_BYTES = 8 * 1024 * 1024
JPEG_QUALITY = 90

# Headline: largest size that fits wins.
HEADLINE_SIZES = range(104, 55, -2)
HEADLINE_MAX_LINES = 5
# Long headlines get a smaller cap so the explanation is not dwarfed.
HEADLINE_CAP_BY_LINES = {1: 104, 2: 104, 3: 96, 4: 84, 5: 72}
HEADLINE_LEADING = 1.12
# Explanation under the headline.
BODY_MAX_SIZE, BODY_MIN_SIZE = 44, 32
BODY_MAX_LINES = 3
BODY_LEADING = 1.38
GAP_HEADLINE_BODY = 44

PILL_FONT_SIZE = 34
PILL_PAD_X, PILL_PAD_Y = 30, 16
LOGO_HEIGHT = 96
HANDLE_FONT_SIZE = 36
CONTENT_GAP = 56  # free space between header/footer and the text block

# Layout A (photo card). Fractions are of the card height.
FADE_START, FADE_MID, FADE_MID_ALPHA = 0.30, 0.60, 0.95
TOP_SHADE_PX, TOP_SHADE_ALPHA = 220, 0.40
PHOTO_TEXT_TOP = 0.54
PHOTO_HEADLINE_SIZES = range(104, 47, -2)  # less room for text than on the plain card
PHOTO_TEXT_GAP = 36       # between the text block and the footer divider
CREDIT_FONT_SIZE = 20
CREDIT_ALPHA = 0.30       # white, 70% transparent
CREDIT_Y = H - 50

# Card designs; brand.json "card_style" picks one.
STYLES = {
    1: {"align": "left", "background": "hex", "palette": "dark", "divider": True},
    2: {"align": "center", "background": "watermark", "palette": "dark", "divider": False},
    3: {"align": "left", "background": "hex", "palette": "light", "divider": True},
}

# Short Ukrainian words that should not hang at the end of a line.
GLUE_WORDS = {
    "а", "в", "у", "і", "й", "з", "із", "зі", "о", "об", "на", "до", "за",
    "по", "від", "не", "та", "чи", "що", "як", "це", "ні", "ж", "б", "для",
}
NBSP = " "


class CardError(Exception):
    pass


# ---------- helpers ----------

def hex_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    if len(value) != 6:
        raise CardError(f"Неправильний колір у brand.json: #{value}")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise CardError(f"Файл не знайдено: {path}")
    except json.JSONDecodeError as e:
        raise CardError(f"Некоректний JSON у {path}: {e}")


def font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:
        raise CardError(f"Не вдалося відкрити шрифт: {path}")


def check_glyphs(text: str, path: Path) -> None:
    """Fail if the font lacks a glyph (would render as an empty box)."""
    f = font(path, 64)
    notdef = f.getmask(chr(0x10FFFD))
    notdef_sig = (notdef.size, bytes(notdef))
    missing = []
    for ch in sorted(set(text)):
        if ch.isspace():
            continue
        m = f.getmask(ch)
        if (m.size, bytes(m)) == notdef_sig:
            missing.append(ch)
    if missing:
        listed = " ".join(f"'{c}' (U+{ord(c):04X})" for c in missing)
        raise CardError(f"У шрифті {path.name} немає символів: {listed}. Приберіть їх із тексту картки.")


def sticks_to_next(word: str) -> bool:
    """Short words and bare numbers should not end a line ("у", "Її", "1984 року")."""
    if word[-1] in ".,:;!?»)…":
        return False
    core = word.strip("«(\"'").lower()
    return core in GLUE_WORDS or core.isdigit() or (core.isalpha() and len(core) <= 2)


def glue_short_words(text: str) -> str:
    """Bind short words/numbers to the next word and dashes to the previous one."""
    out: list[str] = []
    for w in text.split():
        if out and (w in {"—", "–", "·"} or sticks_to_next(out[-1].split(NBSP)[-1])):
            out[-1] = out[-1] + NBSP + w
        else:
            out.append(w)
    return " ".join(out)


def wrap(text: str, f: ImageFont.FreeTypeFont, width: int) -> list[str] | None:
    """Greedy word wrap. Returns None if a single word is wider than width."""
    lines: list[str] = []
    current = ""
    for word in glue_short_words(text).split(" "):
        if f.getlength(word) > width:
            return None
        trial = word if not current else f"{current} {word}"
        if f.getlength(trial) <= width:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def wrap_balanced(text: str, f: ImageFont.FreeTypeFont, width: int) -> list[str] | None:
    """Same line count as greedy wrap, but with even line lengths (no lone last word)."""
    lines = wrap(text, f, width)
    if lines is None or len(lines) < 2:
        return lines
    best = lines
    w = width
    while w > width * 0.55:
        w -= 8
        trial = wrap(text, f, w)
        if trial is None or len(trial) != len(lines):
            break
        best = trial
    return best


def line_step(f: ImageFont.FreeTypeFont, leading: float) -> int:
    return round(f.size * leading)


def block_height(lines: list[str], f: ImageFont.FreeTypeFont, leading: float) -> int:
    ascent, descent = f.getmetrics()
    return line_step(f, leading) * (len(lines) - 1) + ascent + descent


# ---------- layout ----------

def fit_text(headline: str, body: str, fonts: dict, width: int, height: int, sizes: range = HEADLINE_SIZES):
    """Pick the biggest headline size (and matching body size) that fits."""
    reasons = set()
    for hs in sizes:
        hf = font(fonts["headline"], hs)
        h_lines = wrap_balanced(headline, hf, width)
        if h_lines is None:
            reasons.add("у заголовку є слово, ширше за картку")
            continue
        if len(h_lines) > HEADLINE_MAX_LINES:
            reasons.add(f"заголовок займає понад {HEADLINE_MAX_LINES} рядків")
            continue
        if hs > HEADLINE_CAP_BY_LINES[len(h_lines)]:
            continue
        h_h = block_height(h_lines, hf, HEADLINE_LEADING)

        start = min(BODY_MAX_SIZE, max(BODY_MIN_SIZE, round(hs * 0.46)))
        for bs in range(start, BODY_MIN_SIZE - 1, -1):
            bf = font(fonts["body"], bs)
            b_lines = wrap_balanced(body, bf, width)
            if b_lines is None:
                reasons.add("у поясненні є слово, ширше за картку")
                continue
            if len(b_lines) > BODY_MAX_LINES:
                reasons.add(f"пояснення займає понад {BODY_MAX_LINES} рядки")
                continue
            total = h_h + GAP_HEADLINE_BODY + block_height(b_lines, bf, BODY_LEADING)
            if total <= height:
                return hf, h_lines, bf, b_lines
            reasons.add("заголовок і пояснення разом не влазять по висоті")
    why = "; ".join(sorted(reasons)) or "невідома причина"
    raise CardError(
        "Текст не вміщується на картку навіть за мінімального шрифту "
        f"(заголовок {sizes[-1]} px, пояснення {BODY_MIN_SIZE} px): {why}. "
        f"Скоротіть headline (слів: {len(headline.split())}) або card_text (слів: {len(body.split())})."
    )


# ---------- drawing ----------

def hexagon(cx: float, cy: float, r: float) -> list[tuple[float, float]]:
    return [(cx + r * math.cos(math.radians(60 * i + 30)),
             cy + r * math.sin(math.radians(60 * i + 30))) for i in range(6)]


def draw_background(img: Image.Image, colors: dict, style: dict, logo: Image.Image) -> None:
    bg = hex_rgb(colors["background"])
    surface = hex_rgb(colors["surface"])
    primary = hex_rgb(colors["primary"])

    if style["background"] == "watermark":
        img.paste(Image.new("RGB", (W, H), bg))
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        for y in range(0, H, 14):
            d.line((0, y, W, y), fill=(*surface, 40), width=1)
        # Big faint brand cube behind the text.
        size = 980
        mark = logo.resize((round(logo.width * size / logo.height), size), Image.LANCZOS)
        a = mark.getchannel("A").point(lambda v: v * 14 // 255)
        mark.putalpha(a)
        layer.alpha_composite(mark, ((W - mark.width) // 2, (H - mark.height) // 2 - 20))
        img.paste(layer, (0, 0), layer)
        return

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    # Soft glow behind the text block.
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for i in range(40, 0, -1):
        r = 18 * i
        alpha = int(26 * (1 - i / 40) ** 1.6)
        gd.ellipse((W / 2 - r, H * 0.48 - r, W / 2 + r, H * 0.48 + r), fill=(*surface, alpha))
    layer = Image.alpha_composite(layer, glow)
    d = ImageDraw.Draw(layer)

    # Print-layer lines across the whole card.
    for y in range(0, H, 14):
        d.line((0, y, W, y), fill=(*surface, 34), width=1)

    # Hexagon cluster, partly off-canvas, top right and bottom left.
    r = 70
    dx, dy = r * math.sqrt(3), r * 1.5
    for row in range(-1, 5):
        for col in range(-1, 5):
            cx = W - col * dx - (dx / 2 if row % 2 else 0) + 30
            cy = row * dy - 40
            fade = max(0, 1 - (col + row) / 5)
            if fade > 0:
                d.polygon(hexagon(cx, cy, r - 4), outline=(*primary, int(46 * fade)), width=2)
            cx2 = col * dx + (dx / 2 if row % 2 else 0) - 30
            cy2 = H - row * dy + 40
            if fade > 0:
                d.polygon(hexagon(cx2, cy2, r - 4), outline=(*primary, int(30 * fade)), width=2)

    img.paste(Image.new("RGB", (W, H), bg))
    img.paste(layer, (0, 0), layer)


def draw_photo_background(img: Image.Image, photo: dict, post_dir: Path, colors: dict) -> None:
    """Photo cropped to the card, darkened to the background colour at the bottom and a bit at the top."""
    try:
        path = photo_file(photo, post_dir)
        fx, fy = focus(photo)
    except ValueError as e:
        raise CardError(str(e))
    try:
        with Image.open(path) as im:
            pic = im.convert("RGB")
    except OSError:
        raise CardError(f"Не вдалося відкрити фото: {path}")
    img.paste(pic.resize((W, H), Image.LANCZOS, box=crop_box(*pic.size, fx, fy)))

    shade = Image.new("L", (1, H))
    for y in range(H):
        pos = y / H
        if pos < FADE_START:
            bottom = 0.0
        elif pos < FADE_MID:
            bottom = FADE_MID_ALPHA * (pos - FADE_START) / (FADE_MID - FADE_START)
        else:
            bottom = FADE_MID_ALPHA + (1 - FADE_MID_ALPHA) * (y - FADE_MID * H) / (H - 1 - FADE_MID * H)
        top = TOP_SHADE_ALPHA * max(0.0, 1 - y / TOP_SHADE_PX)
        shade.putpixel((0, y), round(255 * max(top, bottom)))
    img.paste(Image.new("RGB", (W, H), hex_rgb(colors["background"])), (0, 0), shade.resize((W, H)))


def draw_credit(img: Image.Image, text: str, fonts: dict) -> None:
    f = font(fonts["body"], CREDIT_FONT_SIZE)
    if f.getlength(text) > W - 2 * MARGIN:
        raise CardError(f"Кредит фото не вміщується в один рядок: «{text}». Скоротіть photo.author до імені автора.")
    layer = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    ImageDraw.Draw(layer).text((MARGIN, CREDIT_Y), text, font=f, anchor="lt",
                               fill=(255, 255, 255, round(255 * CREDIT_ALPHA)))
    img.paste(layer, (0, 0), layer)


def x_for(width: float, align: str) -> float:
    return (W - width) / 2 if align == "center" else MARGIN


def draw_pill(d: ImageDraw.ImageDraw, label: str, fonts: dict, colors: dict, style: dict) -> int:
    f = font(fonts["label"], PILL_FONT_SIZE)
    label = label.upper()
    text_w = f.getlength(label)
    if text_w + 2 * PILL_PAD_X > W - 2 * MARGIN:
        raise CardError(f"Назва рубрики задовга для плашки: «{label}»")
    ascent, descent = f.getmetrics()
    box_h = ascent + descent + 2 * PILL_PAD_Y
    x0 = x_for(text_w + 2 * PILL_PAD_X, style["align"])
    box = (x0, MARGIN, x0 + text_w + 2 * PILL_PAD_X, MARGIN + box_h)
    d.rounded_rectangle(box, radius=box_h // 2, fill=hex_rgb(colors["primary"]))
    d.text((x0 + PILL_PAD_X, MARGIN + PILL_PAD_Y), label, font=f, fill=hex_rgb(colors["pill_text"]))
    return box[3]


def load_logo(brand: dict) -> Image.Image:
    logo_path = ROOT / brand["logo_path"]
    if not logo_path.is_file():
        raise CardError(f"Лого не знайдено: {brand['logo_path']}. Картку без лого не створюю, поверніть файл.")
    try:
        return Image.open(logo_path).convert("RGBA")
    except OSError:
        raise CardError(f"Не вдалося відкрити лого: {brand['logo_path']}")


def draw_footer(img, d, brand: dict, logo: Image.Image, fonts: dict, colors: dict, style: dict) -> int:
    bottom = H - MARGIN
    top = bottom - LOGO_HEIGHT
    scale = LOGO_HEIGHT / logo.height
    logo = logo.resize((max(1, round(logo.width * scale)), LOGO_HEIGHT), Image.LANCZOS)
    f = font(fonts["label"], HANDLE_FONT_SIZE)
    handle = brand["instagram_handle"]
    group_w = logo.width + 24 + f.getlength(handle)
    x = round(x_for(group_w, style["align"]))
    img.paste(logo, (x, top), logo)
    d.text((x + logo.width + 24, top + LOGO_HEIGHT / 2), handle, font=f,
           fill=hex_rgb(colors["handle"]), anchor="lm")
    if style["divider"]:
        d.line((MARGIN, top - 32, W - MARGIN, top - 32), fill=hex_rgb(colors["surface"]), width=2)
    return top - 32


def draw_text_block(d, hf, h_lines, bf, b_lines, top, bottom, colors, style, centered=True) -> None:
    align = style["align"]
    h_h = block_height(h_lines, hf, HEADLINE_LEADING)
    b_h = block_height(b_lines, bf, BODY_LEADING)
    total = h_h + GAP_HEADLINE_BODY + b_h
    y = top + (bottom - top - total) / 2 if centered else top

    # Accent bar above the headline.
    bx = x_for(96, align)
    d.rounded_rectangle((bx, y - 34, bx + 96, y - 24), radius=5, fill=hex_rgb(colors["accent"]))

    step = line_step(hf, HEADLINE_LEADING)
    for i, line in enumerate(h_lines):
        d.text((x_for(hf.getlength(line), align), y + i * step), line, font=hf, fill=hex_rgb(colors["text"]))
    y += h_h + GAP_HEADLINE_BODY

    step = line_step(bf, BODY_LEADING)
    for i, line in enumerate(b_lines):
        d.text((x_for(bf.getlength(line), align), y + i * step), line, font=bf,
               fill=hex_rgb(colors["text_muted"]))


def save_jpeg(img: Image.Image, out: Path) -> None:
    for quality in (JPEG_QUALITY, 85, 80, 75):
        img.save(out, "JPEG", quality=quality, optimize=True, progressive=True, subsampling=0)
        if out.stat().st_size <= MAX_BYTES:
            return
    raise CardError(f"card.jpg більший за 8 МБ навіть за якості 75: {out}")


# ---------- main ----------

def card_colors(brand: dict, style: dict) -> dict:
    c = dict(brand["colors"])
    c.setdefault("pill_text", c["text"])
    c.setdefault("handle", c["accent"])
    if style["palette"] == "light":
        c.update({
            "background": "#F3F6F9", "surface": "#DCE3EA", "text": c["background"],
            "text_muted": "#4A5663", "pill_text": "#FFFFFF", "accent": c["primary"],
            "handle": c["primary_dark"],
        })
    return c


def render(post_path: Path, style_id: int | None = None, out: Path | None = None,
           about_variant: int | None = None) -> Path:
    post = load_json(post_path)
    brand = load_json(BRAND_PATH)
    style_id = style_id or int(brand.get("card_style", 1))
    if style_id not in STYLES:
        raise CardError(f"Невідомий card_style: {style_id}. Доступні: {', '.join(map(str, STYLES))}.")
    photo = post.get("photo")
    if photo is not None and not isinstance(photo, dict):
        raise CardError("Поле «photo» має бути об'єктом (path, source_url, author, license, …).")
    style = STYLES[1 if photo else style_id]  # layout A is built on design 1
    colors = card_colors(brand, style)
    fonts = {k: ROOT / v for k, v in brand["fonts"].items()}
    logo = load_logo(brand)

    fields = {}
    for key in ("rubric_label", "headline", "card_text"):
        value = post.get(key)
        if not isinstance(value, str) or not value.strip():
            raise CardError(f"У {post_path} немає поля «{key}» або воно порожнє.")
        fields[key] = " ".join(value.split())

    check_glyphs(fields["rubric_label"].upper(), fonts["label"])
    check_glyphs(fields["headline"], fonts["headline"])
    check_glyphs(fields["card_text"], fonts["body"])
    check_glyphs(brand["instagram_handle"], fonts["label"])
    credit = None
    if photo:
        try:
            credit = card_credit(photo)
        except KeyError as e:
            raise CardError(f"У photo немає поля {e}.")
        check_glyphs(credit or "", fonts["body"])

    img = Image.new("RGB", (W, H))
    if photo:
        draw_photo_background(img, photo, post_path.parent, colors)
    else:
        draw_background(img, colors, style, logo)
    d = ImageDraw.Draw(img)

    pill_bottom = draw_pill(d, fields["rubric_label"], fonts, colors, style)
    footer_top = draw_footer(img, d, brand, logo, fonts, colors, style)

    area_top = pill_bottom + CONTENT_GAP + 34  # room for the accent bar
    area_bottom = footer_top - CONTENT_GAP
    if photo:
        area_top = round(H * PHOTO_TEXT_TOP) + 25  # accent bar sits just above
        area_bottom = footer_top - PHOTO_TEXT_GAP
        if credit:
            draw_credit(img, credit, fonts)
    hf, h_lines, bf, b_lines = fit_text(
        fields["headline"], fields["card_text"], fonts, W - 2 * MARGIN, area_bottom - area_top,
        PHOTO_HEADLINE_SIZES if photo else HEADLINE_SIZES,
    )
    draw_text_block(d, hf, h_lines, bf, b_lines, area_top, area_bottom, colors, style, centered=not photo)

    out = out or post_path.parent / "card.jpg"
    save_jpeg(img, out)
    print(f"OK: {out} ({out.stat().st_size // 1024} КБ, заголовок {hf.size} px, "
          f"{len(h_lines)} ряд.; пояснення {bf.size} px, {len(b_lines)} ряд.)")

    # Second carousel slide.
    from about_slide import render_about
    try:
        day = date.fromisoformat(post.get("date", ""))
    except (TypeError, ValueError):
        day = date.today()
    about_out = post_path.parent / "about.jpg" if out.name == "card.jpg" else out.with_name(out.stem + "-about.jpg")
    variant = render_about(about_out, day, brand, fonts, logo, about_variant)
    print(f"OK: {about_out} (слайд «Про нас», дизайн {variant})")
    return out


def main() -> int:
    import argparse
    p = argparse.ArgumentParser(description="Рендер картки до поста.")
    p.add_argument("post_json", help="posts/<YYYY-MM-DD>/post.json")
    p.add_argument("--style", type=int, help="перевизначити card_style з brand.json (для превʼю)")
    p.add_argument("--out", help="куди зберегти JPEG (типово card.jpg поруч із post.json)")
    p.add_argument("--about-variant", type=int, help="дизайн слайда «Про нас» 1–3 (типово чергується за датою)")
    args = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        render(Path(args.post_json).resolve(), args.style, Path(args.out).resolve() if args.out else None,
               args.about_variant)
    except CardError as e:
        print(f"ПОМИЛКА: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
