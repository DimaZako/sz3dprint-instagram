"""Tests for post photos: find_photo.py, layout A, validate_post.py. No network.

Usage: python tests/test_photo.py (also run by tests/run_tests.py)
"""

import json
import shutil
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import find_photo as fp  # noqa: E402
import photo as ph  # noqa: E402
import render_card as rc  # noqa: E402
import validate_post as vp  # noqa: E402

failures = 0


def check(name, cond, detail=""):
    global failures
    print(f"[{'OK ' if cond else 'FAIL'}] {name}" + (f"\n       {detail}" if detail and not cond else ""))
    failures += not cond


def raises(fn, kind):
    try:
        fn()
    except kind as e:
        return str(e)
    return ""


print("== photo.py: ліцензії, кредит, обрізання")
good = {"Public domain": "Public domain", "CC0": "CC0", "CC0 1.0": "CC0", "CC BY 2.0": "CC BY 2.0",
        "cc-by-4.0": "CC BY 4.0", "CC BY-SA 3.0 de": "CC BY-SA 3.0 de"}
check("дозволені ліцензії", all(ph.normalize_license(k) == v for k, v in good.items()),
      str({k: ph.normalize_license(k) for k in good}))
bad = ["CC BY-NC 2.0", "CC BY-ND 4.0", "CC BY-NC-SA 4.0", "CC BY-NC-ND 4.0", "Fair use", "GFDL", "", None, "Attribution",
       "CC BY-SA 1.0", "CC BY"]
check("NC, ND, fair use, GFDL, невідомі -> відхилено", not any(ph.normalize_license(b) for b in bad),
      str([b for b in bad if ph.normalize_license(b)]))
P = {"path": "photo.jpg", "source_url": "https://commons.wikimedia.org/wiki/File:X.jpg", "author": "Adrianreprap",
     "license": "CC BY-SA 4.0", "license_url": "https://creativecommons.org/licenses/by-sa/4.0", "focus_x": 0.5, "focus_y": 0.5}
check("кредит CC BY-SA з припискою про картку", ph.caption_credit(P) ==
      "📷 Фото: Adrianreprap / Wikimedia Commons, CC BY-SA 4.0. Картка поширюється на умовах CC BY-SA 4.0", ph.caption_credit(P))
check("кредит CC BY без приписки", ph.caption_credit({**P, "license": "CC BY 2.0"}) ==
      "📷 Фото: Adrianreprap / Wikimedia Commons, CC BY 2.0")
check("фото студії: кредит не потрібен", ph.caption_credit({**P, "license": "own"}) is None)
check("мінімум після обрізання 900×1125", ph.big_enough(900, 1125) and not ph.big_enough(899, 2000)
      and ph.big_enough(1500, 1125) and not ph.big_enough(1920, 1080))
check("focus зсуває кадр, але не виходить за фото", ph.crop_box(2000, 1250, 0, .5) == (0, 0, 1000, 1250)
      and ph.crop_box(2000, 1250, 1, .5) == (1000, 0, 2000, 1250) and ph.crop_box(1000, 2000, .5, .5) == (0, 375, 1000, 1625))

print("== find_photo.py (підставлені відповіді API)")


def page(title, lic, w=4000, h=3000, artist="<a href='x'>Jane &amp; Co</a>", mime="image/jpeg", **extra):
    meta = {"LicenseShortName": {"value": lic}, "Artist": {"value": artist}, "LicenseUrl": {"value": "https://cc/x"}}
    meta.update({k: {"value": v} for k, v in extra.items()})
    return {"title": title, "index": 1, "imageinfo": [{
        "width": w, "height": h, "mime": mime, "size": 1, "url": "https://u/orig.jpg", "thumburl": "https://u/1920px-a.jpg",
        "descriptionurl": f"https://commons.wikimedia.org/wiki/{title}", "extmetadata": meta}]}


class Response:
    def __init__(self, data=None, status=200, body=b"", headers=None):
        self.data, self.status_code, self.body, self.headers = data, status, body, headers or {}

    def __enter__(self): return self
    def __exit__(self, *a): return False
    def json(self): return self.data
    def iter_content(self, n): return [self.body]

    def raise_for_status(self):
        if self.status_code >= 400:
            raise fp.requests.HTTPError(str(self.status_code))


class Session:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def get(self, url, **kw):
        self.calls.append((url, kw))
        return self.replies.pop(0)


def commons(*pages):
    return Response({"query": {"pages": list(pages)}})


waits = []
fp.time.sleep = waits.append
found = fp.search(Session([commons(page("A", "CC BY 2.0"), page("B", "CC BY-NC 2.0"), page("C", "Fair use"),
                                   page("D", "Public domain", w=1000, h=700), page("E", "CC0", mime="image/svg+xml"),
                                   page("F", "CC BY 4.0", artist=""), page("G", "CC0", NonFree="true"))]), ["q"], 20, False)
check("лишається тільки велике фото з дозволеною ліцензією й автором", [c["title"] for c in found] == ["A"], str(found))
check("автор без HTML", found and found[0]["author"] == "Jane & Co")
check("стандартна мініатюра замість оригіналу", found and found[0]["url"] == "https://u/1920px-a.jpg", str(found))
wide = fp.commons_candidate(page("W", "CC0", w=8000, h=4500))
check("для широкого фото береться 3840 px", wide and wide["url"] == "https://u/3840px-a.jpg", str(wide))
s = Session([commons(), Response({"results": [
    {"title": "O", "license": "by", "license_version": "2.0", "width": 3000, "height": 3000, "creator": "Bob",
     "url": "https://f/o.jpg", "license_url": "https://cc/by", "foreign_landing_url": "https://www.flickr.com/photos/1"},
    {"title": "N", "license": "by-nc", "license_version": "2.0", "width": 3000, "height": 3000, "creator": "Bob",
     "url": "https://f/n.jpg", "foreign_landing_url": "https://www.flickr.com/photos/2"}]})])
found = fp.search(s, ["q"], 20, False)
check("порожній Commons -> Openverse, NC відкинуто", [c["title"] for c in found] == ["O"]
      and s.calls[1][1]["params"]["license_type"] == "commercial,modification", str(found))
check("назва джерела Flickr у кредиті", found and ph.source_name(found[0]["source_url"]) == "Flickr")
busy = Response({"error": {"info": "too busy"}})
check("«too busy» -> повторна спроба", fp.search(Session([busy, commons(page("A", "CC0"))]), ["q"], 5, False)[0]["title"] == "A")

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    Image.new("RGB", (3000, 3000), "red").save(tmp / "src.jpg")
    body = (tmp / "src.jpg").read_bytes()
    cand = [{"title": t, "url": f"https://u/{t}", "author": "A", "license": "CC0", "license_url": "", "source_url": "https://s/" + t}
            for t in "abc"]
    folder = tmp / "post" / "candidates"
    s = Session([Response(body=body)] + [Response(status=429, headers={"Retry-After": "1"})] * 2)
    saved = fp.download_candidates(s, cand, folder, 3)
    check("429 -> одна повторна спроба, далі зупинка, збережене лишається", len(saved) == 1 and len(s.calls) == 3
          and (folder / "1.jpg").is_file(), str(len(s.calls)))
    block = fp.pick(1, tmp / "post", [0.4, 0.3])
    with Image.open(tmp / "post/photo.jpg") as im:
        check("--pick: photo.jpg і блок для post.json", block["source_url"] == "https://s/a" and block["focus_y"] == 0.3
              and ph.big_enough(*im.size) and im.height <= fp.SAVE_CROP_HEIGHT, str(block))
    Image.new("RGB", (800, 800)).save(tmp / "small.jpg")
    check("замале фото -> помилка", "замале" in raises(lambda: fp.save_photo(tmp / "small.jpg", tmp / "x.jpg"), fp.ScriptError))
    check("фото студії лише з brand/photos/",
          "brand/photos" in raises(lambda: fp.pick_studio(tmp / "src.jpg", tmp, [0.5, 0.5]), fp.ScriptError))

print("== render_card.py, макет A, і validate_post.py")
with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp) / "2026-11-30-1800"
    d.mkdir()
    shutil.copy(ROOT / "tests/validate/2026-11-30-1800/post.json", d)
    pj = d / "post.json"
    base = json.loads(pj.read_text(encoding="utf-8"))

    def save(photo, credit=True, **fields):
        post = {**base, **fields, "photo": photo}
        if credit and isinstance(photo, dict):
            text, _, tags = post["caption"].partition("#")
            post["caption"] = f"{text.rstrip()}\n\n{ph.caption_credit(photo)}\n\n#{tags}"
        pj.write_text(json.dumps(post, ensure_ascii=False), encoding="utf-8")

    def errors():
        return "\n".join(vp.validate(pj, ROOT / "tests/data/history.jsonl", before_render=True)[0])

    Image.new("RGB", (1200, 1500), "white").save(d / "photo.jpg")
    short = {"headline": "Принтер надрукував деталі для копії", "card_text": "Коротке пояснення до факту про принтер."}
    save(P, **short)
    rc.render(pj)
    with Image.open(d / "card.jpg") as im:
        size, px = im.size, {y: im.getpixel((1060, y))[0] for y in (2, 300, 404, 600, 810, 1345)}
    check("картка 1080×1350", size == (1080, 1350))
    # white photo over background #14171B (red channel 20)
    check("затемнення: 40% зверху, чисте фото до 30%, 95% на 60%, фон унизу",
          abs(px[2] - 162) < 5 and px[300] > 250 and px[404] > 250 and 120 < px[600] < 160
          and abs(px[810] - 32) < 5 and px[1345] < 24, str(px))
    check("валідний пост з фото: без помилок", errors() == "", errors())

    img = Image.new("RGB", (1080, 1350))
    fonts = {k: ROOT / v for k, v in rc.load_json(rc.BRAND_PATH)["fonts"].items()}
    rc.draw_credit(img, ph.card_credit(P), fonts)
    box = img.getbbox()
    check("кредит: лівий відступ 80, ~50 px від низу, 30% білого",
          abs(box[0] - 80) <= 3 and 1296 <= box[1] <= 1304 and max(v for _, v in [(0, img.getextrema()[0][1])]) <= 77, str((box, img.getextrema())))
    check("задовгий автор -> зрозуміла помилка",
          "photo.author" in raises(lambda: rc.draw_credit(img, "Фото: " + "Довге ім'я " * 20, fonts), rc.CardError))

    save(P, credit=False)
    check("без кредиту в caption -> помилка", "окремий рядок" in errors(), errors())
    save({**P, "license": "CC BY-NC 4.0"})
    check("ліцензія NC -> помилка", "не дозволена" in errors(), errors())
    save({**P, "focus_x": 1.5})
    check("focus поза 0–1 -> помилка", "focus_x" in errors(), errors())
    save({**P, "path": "../photo.jpg"})
    check("photo.path поза папкою поста -> помилка", "поруч із post.json" in errors(), errors())
    save({**P, "license": "own", "source_url": "brand/photos/nema.jpg"}, credit=False)
    check("«own» без файлу в brand/photos/ -> помилка", "brand/photos/" in errors(), errors())
    save({**P, "author": ""}, credit=False)
    check("без автора -> помилка", "photo.author" in errors(), errors())
    Image.new("RGB", (800, 1000)).save(d / "photo.jpg")
    save(P)
    check("замале фото -> помилка", "замале" in errors(), errors())
    (d / "photo.jpg").unlink()
    check("немає photo.jpg -> помилка", "Немає файлу фото" in errors(), errors())

print()
print("ФОТО: УСІ ТЕСТИ ПРОЙШЛИ" if not failures else f"ФОТО: НЕ ПРОЙШЛО: {failures}")
sys.exit(1 if failures else 0)
