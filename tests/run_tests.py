"""Tests for the scripts and workflows. Never talks to Instagram or GitHub.

Usage: python tests/run_tests.py
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
HISTORY = "tests/data/history.jsonl"
failures = 0


def run(*args):
    r = subprocess.run([PY, *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                       env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
    return r.returncode, r.stdout, r.stderr


def check(name, cond, detail=""):
    global failures
    print(f"[{'OK ' if cond else 'FAIL'}] {name}" + (f"\n       {detail}" if detail and not cond else ""))
    failures += not cond


NO_POSTS = "tests/data/no_posts"   # does not exist: empty queue
QUEUE = "tests/data/queue"         # slot 1800: 2026-12-01 ready+CTA, 2026-12-02 ready, 2026-12-03 published


def plan(date, history=HISTORY, posts_dir=NO_POSTS, slot="1800"):
    code, out, err = run("scripts/plan_today.py", "--date", date, "--slot", slot, "--history", history,
                         "--posts-dir", posts_dir)
    return code, (json.loads(out) if code == 0 else None), err


# ---------- plan_today.py ----------
print("== plan_today.py")
code, p, err = plan("2026-11-29")
check("неділя -> fdm_tips / Поради FDM", code == 0 and p["rubric"] == "fdm_tips" and p["rubric_label"] == "Поради FDM", err)
check("29.11: CTA був учора -> cta_due=false", p and p["cta_due"] is False)
check("29.11: ще не опубліковано", p and p["already_published"] is False)
check("recent_topics: вікно repeat_window_days=180, лише published (6 записів, без 01.04)",
      p and [t["date"] for t in p["recent_topics"]] == ["2026-08-01", "2026-11-20", "2026-11-21", "2026-11-22", "2026-11-24", "2026-11-28"],
      p and [t["date"] for t in p["recent_topics"]])
check("recent_topics містить теми і ключові слова",
      p and p["recent_topics"][1]["topic"] == "3D-друковані протези для дітей" and p["recent_topics"][1]["keywords"] == ["протези", "медицина"])

code, p, err = plan("2026-11-28")
check("28.11: уже опубліковано -> already_published=true", code == 0 and p["already_published"] is True, err)
check("28.11: після CTA 20.11 вийшло 3 пости -> cta_due=true", p and p["cta_due"] is True)
check("28.11: субота -> client_tips", p and p["rubric"] == "client_tips")

code, p, _ = plan("2026-11-23")
check("23.11: після CTA 2 пости (21, 22) -> cta_due=true", p and p["cta_due"] is True)
check("23.11: запис зі статусом failed не рахується опублікованим", p and p["already_published"] is False)

code, p, _ = plan("2026-11-22")
check("22.11: після CTA лише 1 пост -> cta_due=false", p and p["cta_due"] is False)

with tempfile.TemporaryDirectory() as tmp:
    empty = Path(tmp) / "history.jsonl"
    empty.write_text("", encoding="utf-8")
    code, p, _ = plan("2026-11-30", str(empty))
    check("порожня історія -> cta_due=true; понеділок -> history_records / Історія і рекорди",
          p and p["cta_due"] is True and p["rubric"] == "history_records" and p["rubric_label"] == "Історія і рекорди")
    fri = Path(tmp) / "fri.jsonl"
    fri.write_text('{"date": "2026-12-04", "status": "published", "topic": "x", "cta": true}\n', encoding="utf-8")
    _, p, _ = plan("2026-12-05", str(fri))
    check("субота одразу після поста з CTA -> cta_due=true (cta_always_rubrics)", p and p["cta_due"] is True, str(p))
    _, p, _ = plan("2026-12-06", str(fri))
    check("неділя одразу після поста з CTA -> cta_due=false", p and p["cta_due"] is False, str(p))
    broken = Path(tmp) / "broken.jsonl"
    broken.write_text('{"date": "2026-11-01"}\nне json\n', encoding="utf-8")
    code, _, err = plan("2026-11-30", str(broken))
    check("зламаний history.jsonl -> помилка з номером рядка", code == 1 and "рядок 2" in err, err)

code, p, err = plan("today")
check("--date today працює (Europe/Kyiv)", code == 0 and len(p["date"]) == 10, err)
code, _, err = plan("2026-13-01")
check("неправильна дата -> код 1 і пояснення", code == 1 and "YYYY-MM-DD" in err, err)

print("== черга (posts/ зі статусом ready)")
_, p, _ = plan("2026-12-04")
check("без черги: після CTA 28.11 нічого -> cta_due=false", p and p["cta_due"] is False, str(p))
_, p, err = plan("2026-12-04", posts_dir=QUEUE)
check("з чергою: CTA 01.12 (ready), далі 02.12 і 03.12 -> cta_due=true", p and p["cta_due"] is True, err or str(p))
check("recent_topics бере теми з черги (status ready) і published",
      p and {"Сушіння філаменту перед друком", "Опублікований пост у черзі"} <= {t["topic"] for t in p["recent_topics"]}
      and any(t["status"] == "ready" for t in p["recent_topics"]), str(p and p["recent_topics"]))
_, p, _ = plan("2026-12-02", posts_dir=QUEUE)
check("02.12: CTA був у черзі 01.12 -> cta_due=false", p and p["cta_due"] is False, str(p))
check("02.12: already_exists=true, already_published=false", p and p["already_exists"] is True and p["already_published"] is False)
check("02.12: власна тема не потрапляє в recent_topics", p and all(t["date"] != "2026-12-02" for t in p["recent_topics"]))
_, p, _ = plan("2026-12-03", posts_dir=QUEUE)
check("03.12: post.json зі status published -> already_published=true", p and p["already_published"] is True)
_, p, _ = plan("2026-12-05", posts_dir=QUEUE)
check("05.12: поста немає -> already_exists=false", p and p["already_exists"] is False)

print("== два слоти на день (09:00 і 18:00)")
_, p, err = plan("2026-12-02", posts_dir=QUEUE, slot="0900")
check("02.12 09:00: та сама рубрика дня, слот і папка posts/2026-12-02-0900",
      p and p["slot"] == "0900" and p["post_id"] == "2026-12-02-0900" and p["folder"] == "posts/2026-12-02-0900"
      and p["rubric"] == "technologies", err or str(p))
check("02.12 09:00: слот 18:00 цього дня зайнятий, а 09:00 вільний -> already_exists=false",
      p and p["already_exists"] is False)
check("02.12 09:00: CTA був 01.12 18:00, між ними 0 постів -> cta_due=false", p and p["cta_due"] is False, str(p))
check("02.12 09:00: тема з 02.12 18:00 (той самий день) є в recent_topics",
      p and any(t["post_id"] == "2026-12-02-1800" for t in p["recent_topics"]), str(p and p["recent_topics"]))
_, p, _ = plan("2026-12-04", posts_dir=QUEUE, slot="0900")
check("04.12 09:00: після CTA 01.12 18:00 пости 02.12 і 03.12 -> cta_due=true", p and p["cta_due"] is True, str(p))
code, _, err = plan("2026-12-04", posts_dir=QUEUE, slot="1200")
check("невідомий слот 1200 -> помилка з переліком слотів", code == 1 and "0900" in err and "1800" in err, err)
_, p, _ = plan("2026-11-28")
check("старий запис history без slot рахується як 18:00", p and p["already_published"] is True)
_, p, _ = plan("2026-11-28", slot="0900")
check("той самий день, слот 09:00 -> не опублікований", p and p["already_published"] is False)

print("== next_dates.py / check_queue.py")
code, out, err = run("scripts/next_dates.py", "--start", "2026-12-01", "--count", "3", "--posts-dir", QUEUE)
check("next_dates: у 01–03.12 зайнято 18:00 -> вільні лише 09:00",
      code == 0 and out.splitlines() == ["2026-12-01 0900", "2026-12-02 0900", "2026-12-03 0900"], out + err)
code, out, err = run("scripts/next_dates.py", "--start", "2026-11-30", "--count", "2", "--posts-dir", QUEUE)
check("next_dates: 30.11 обидва слоти вільні, 01.12 лише 09:00",
      out.splitlines() == ["2026-11-30 0900", "2026-11-30 1800", "2026-12-01 0900"], out)
code, out, err = run("scripts/next_dates.py", "--posts-dir", NO_POSTS)
check("next_dates: типово 7 днів по 2 слоти, починаючи із завтра", code == 0 and len(out.splitlines()) == 14, out + err)


def queue_state(date, posts_dir=QUEUE, slot="1800"):
    code, out, err = run("scripts/check_queue.py", "--date", date, "--slot", slot, "--posts-dir", posts_dir)
    return code, dict(line.split("=", 1) for line in out.split("\n") if "=" in line), err


code, q, err = queue_state("2026-12-01")
check("check_queue 01.12 18:00: exists, ready, лишилось 1 (02.12 18:00)",
      code == 0 and q.get("exists") == "true" and q.get("status") == "ready" and q.get("remaining") == "1"
      and q.get("last") == "2026-12-02-1800" and q.get("post_id") == "2026-12-01-1800", str(q) + err)
_, q, _ = queue_state("2026-12-01", slot="0900")
check("check_queue 01.12 09:00: поста немає, але далі в черзі 2 пости", q.get("exists") == "false"
      and q.get("remaining") == "2", str(q))


def now_state(when):
    code, out, err = run("scripts/check_queue.py", "--now", "--now-time", when, "--posts-dir", QUEUE)
    return dict(line.split("=", 1) for line in out.split("\n") if "=" in line)


# QUEUE has no 09:00 posts: an empty 09:00 slot is reported only for 60 minutes, the
# 18:00 post (exists) stays due until midnight (catch-up for late GitHub runs).
for when, due, slot in [("2026-12-02T08:59", "false", ""), ("2026-12-02T09:00", "true", "0900"),
                        ("2026-12-02T09:07", "true", "0900"), ("2026-12-02T09:59", "true", "0900"),
                        ("2026-12-02T10:00", "false", ""), ("2026-12-02T17:59", "false", ""),
                        ("2026-12-02T18:03", "true", "1800"), ("2026-12-02T19:59", "true", "1800"),
                        ("2026-12-02T20:00", "true", "1800"), ("2026-12-02T23:59", "true", "1800")]:
    q = now_state(when)
    check(f"--now {when[11:]} за Києвом -> due={due} {slot}", q.get("due") == due and q.get("slot") == slot, str(q))
q = now_state("2026-12-02T18:10")
check("--now 18:10 02.12 -> post_id 2026-12-02-1800, exists", q.get("post_id") == "2026-12-02-1800" and q.get("exists") == "true", str(q))
check("--now 18:10 02.12 -> missed: 2026-12-01-1800 (ready, час минув)", q.get("missed") == "2026-12-01-1800", str(q))
q = now_state("2026-12-03T21:47")
check("--now 21:47 03.12 -> пост 18:00 уже published, повторно не публікується",
      q.get("due") == "true" and q.get("status") == "published", str(q))
with tempfile.TemporaryDirectory() as tmp:
    for name, status in (("2026-12-04-0900", "ready"), ("2026-12-04-1800", "ready")):
        (Path(tmp) / name).mkdir()
        (Path(tmp) / name / "post.json").write_text(json.dumps({"status": status}), encoding="utf-8")
    def now_tmp(when):
        code, out, err = run("scripts/check_queue.py", "--now", "--now-time", when, "--posts-dir", tmp)
        return dict(line.split("=", 1) for line in out.split("\n") if "=" in line)
    q = now_tmp("2026-12-04T15:47")
    check("наздоганяння: запуск запізнився до 15:47 -> пост 09:00 усе ще публікується",
          q.get("due") == "true" and q.get("post_id") == "2026-12-04-0900" and q.get("exists") == "true", str(q))
    q = now_tmp("2026-12-04T18:17")
    check("о 18:17 -> пост 18:00; неопублікований 09:00 потрапляє в missed",
          q.get("post_id") == "2026-12-04-1800" and q.get("missed") == "2026-12-04-0900", str(q))
_, q, _ = queue_state("2026-12-03")
check("check_queue 03.12: status published", q.get("status") == "published" and q.get("remaining") == "0")
_, q, _ = queue_state("2026-12-10")
check("check_queue 10.12: exists=false (порожня черга)", q.get("exists") == "false" and q.get("status") == "")
with tempfile.TemporaryDirectory() as tmp:
    gh_out = Path(tmp) / "out.txt"
    r = subprocess.run([PY, "scripts/check_queue.py", "--date", "2026-12-01", "--slot", "1800", "--posts-dir", QUEUE,
                        "--github-output"],
                       cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                       env={**__import__("os").environ, "GITHUB_OUTPUT": str(gh_out)})
    check("check_queue --github-output пише в $GITHUB_OUTPUT",
          r.returncode == 0 and "status=ready" in gh_out.read_text(encoding="utf-8"), r.stderr)

# ---------- validate_post.py ----------
print("== validate_post.py")
good = "tests/validate/2026-11-30-1800/post.json"
code, out, err = run("scripts/render_card.py", good)
check("рендер картки для валідного поста", code == 0, err)
check("  рендер робить і about.jpg (слайд «Про нас»)",
      code == 0 and (ROOT / "tests/validate/2026-11-30-1800/about.jpg").is_file() and "Про нас" in out, out + err)
check("  слайд «Про нас» завжди в дизайні 1 «Список» (brand.json)", "дизайн 1)" in out, out)
for extra_day in ("2026-12-01", "2026-12-02"):
    with tempfile.TemporaryDirectory() as tmp:
        pj = Path(tmp) / "post.json"
        pj.write_text(json.dumps({"date": extra_day, "rubric_label": "Матеріали", "headline": "Тест дизайну",
                                  "card_text": "Перевірка, що дизайн не чергується."}, ensure_ascii=False), encoding="utf-8")
        _, o2, _ = run("scripts/render_card.py", str(pj))
        check(f"  {extra_day}: теж дизайн 1", "дизайн 1)" in o2, o2)
sys.path.insert(0, str(ROOT / "scripts"))
from datetime import date as _date, timedelta as _td  # noqa: E402
from about_slide import variant_for  # noqa: E402
seq = [variant_for(_date(2026, 11, 30) + _td(days=i), [1, 2, 3]) for i in range(6)]
check("дизайни «Про нас» чергуються, сусідні дні різні",
      sorted(set(seq)) == [1, 2, 3] and all(a != b for a, b in zip(seq, seq[1:])), str(seq))
from studio import load_studio, about_alt_text  # noqa: E402
st = load_studio()
check("дані слайда зі studio.md: назва, місто, матеріали, строки, контакти",
      st["name"] == "SZ.3dprint" and st["city"] == "Київ" and st["materials"] == ["PLA", "PETG", "ABS", "TPU"]
      and st["lead_normal"] == "5–7 днів" and st["telegram"] == "@Gregolar" and st["direct"] == "@sz.3dprint", str(st))
check("alt_text слайда «Про нас» до 1000 символів", 0 < len(about_alt_text(st)) <= 1000)
with tempfile.TemporaryDirectory() as tmp:
    bad_studio = Path(tmp) / "studio.md"
    bad_studio.write_text("## Основне\n- **Назва:** X\n", encoding="utf-8")
    try:
        load_studio(bad_studio)
        check("studio.md без потрібного поля -> помилка", False)
    except Exception as e:  # noqa: BLE001
        check("studio.md без потрібного поля -> зрозуміла помилка", "studio.md" in str(e), str(e))
code, out, err = run("scripts/validate_post.py", good, "--history", HISTORY)
check("валідний пост проходить (код 0)", code == 0, out + err)

code, out, err = run("scripts/validate_post.py", "tests/validate/bad/post.json", "--history", HISTORY)
expected = [
    "«status» = «draft»", "«keywords» має бути", "«card_text» відсутнє", "«alt_text» відсутнє",
    "«cta» має бути", "Некоректні хештеги", "в caption, але не в полі", "в полі «hashtags», але не в caption",
    "брендового хештегу", "некоректний URL", "Вікіпедія не рахується", "повторює тему від 2026-11-24",
    "Немає слайда", "не відповідає дню 2026-11-29", "«slot» відсутнє",
]
check("поганий пост -> код 1", code == 1)
for e in expected:
    check(f"  є помилка: {e}", e in err, err)

with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp) / "2026-11-30-1800"
    shutil.copytree(ROOT / "tests/validate/2026-11-30-1800", d)
    post = json.loads((d / "post.json").read_text(encoding="utf-8"))

    def variant(mutate, card=None):
        p2 = json.loads(json.dumps(post))
        mutate(p2)
        (d / "post.json").write_text(json.dumps(p2, ensure_ascii=False), encoding="utf-8")
        if card:
            card(d / "card.jpg")
        return run("scripts/validate_post.py", str(d / "post.json"), "--history", HISTORY)

    def long_caption(p2):
        p2["caption"] = "а" * 2300 + " " + " ".join(p2["hashtags"])
    code, _, err = variant(long_caption)
    check("caption > 2200 -> помилка", code == 1 and "ліміт Instagram 2200" in err, err)

    def many_tags(p2):
        tags = [f"#тег{i}" for i in range(31)] + ["#sz3dprint"]
        p2["hashtags"] = tags
        p2["caption"] = "Текст. " + " ".join(tags)
    code, _, err = variant(many_tags)
    check("31+ хештегів -> помилка", code == 1 and "не більше 30" in err, err)

    def many_mentions(p2):
        p2["caption"] = " ".join(f"@user{i}" for i in range(21)) + " " + " ".join(p2["hashtags"])
    code, _, err = variant(many_mentions)
    check("21 @згадка -> помилка", code == 1 and "@згадок" in err, err)

    def few_tags(p2):
        p2["hashtags"] = ["#3ddruk", "#sz3dprint"]
        p2["caption"] = p2["caption"].split("#")[0] + "#3ddruk #sz3dprint"
    code, out, err = variant(few_tags)
    check("2 хештеги -> лише попередження (ціль 8–12), код 0", code == 0 and "ціль 8–12" in out, out + err)

    def wrong_size(card):
        from PIL import Image
        Image.new("RGB", (1080, 1080)).save(card, "JPEG")
    code, _, err = variant(lambda p2: None, wrong_size)
    check("картка 1080×1080 -> помилка розміру", code == 1 and "1080×1080" in err, err)

    def png_card(card):
        from PIL import Image
        Image.new("RGB", (1080, 1350)).save(card, "PNG")
    code, _, err = variant(lambda p2: None, png_card)
    check("PNG під назвою card.jpg -> помилка формату", code == 1 and "потрібен JPEG" in err, err)

    # repeat window = 180 days
    code, _, err = variant(lambda p2: p2.update(topic="Стара тема поза вікном 180 днів"))
    check("тема 243-денної давнини (поза 180 днями) -> можна повторити", "повторює тему" not in err, err)
    code, _, err = variant(lambda p2: p2.update(topic="Тема всередині вікна 180 днів"))
    check("тема 121-денної давнини (у 180 днях) -> помилка повтору",
          code == 1 and "повторює тему від 2026-08-01" in err and "180 днів" in err, err)

    # emoji on the card
    code, _, err = variant(lambda p2: p2.update(headline="Човен 🚤 вагою дві тонни", card_text="Рекорд ✅ Ґіннесса"))
    check("емодзі в headline і card_text -> зрозуміла помилка",
          code == 1 and "У «headline» є емодзі (🚤)" in err and "У «card_text» є емодзі (✅)" in err, err)
    code, _, err = variant(lambda p2: p2.update(headline="«Тест» — 230–250 °C, м’ята… №1 ±0,2 мм ⌀1,75"))
    check("типографіка (« » — – ’ … ° ± ⌀) не вважається емодзі", "емодзі" not in err, err)

    # alt_text length
    code, _, err = variant(lambda p2: p2.update(alt_text="а" * 1001))
    check("alt_text 1001 знак -> помилка", code == 1 and "alt_text має 1001 знаків" in err, err)
    code, _, err = variant(lambda p2: p2.update(alt_text="а" * 1000))
    check("alt_text 1000 знаків -> без помилки", "alt_text має" not in err, err)

with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp) / "2026-11-30-1800"
    d.mkdir()
    shutil.copy(ROOT / "tests/validate/2026-11-30-1800/post.json", d / "post.json")
    code, out, err = run("scripts/validate_post.py", str(d / "post.json"), "--history", HISTORY, "--before-render")
    check("--before-render: без слайдів, але текст правильний -> код 0", code == 0, out + err)
    code, out, err = run("scripts/validate_post.py", str(d / "post.json"), "--history", HISTORY)
    check("без --before-render ті самі файли -> помилка «Немає слайда»", code == 1 and "Немає слайда" in err, err)
    p3 = json.loads((d / "post.json").read_text(encoding="utf-8"))
    p3["headline"] = "Факт 🔥"
    (d / "post.json").write_text(json.dumps(p3, ensure_ascii=False), encoding="utf-8")
    code, out, err = run("scripts/validate_post.py", str(d / "post.json"), "--history", HISTORY, "--before-render")
    check("--before-render ловить емодзі ще до рендеру", code == 1 and "емодзі" in err, err)

# folder and slot must match
with tempfile.TemporaryDirectory() as tmp:
    for folder, slot, expect in [("2026-11-30-0900", "1800", "не збігаються з папкою 2026-11-30-0900"),
                                 ("2026-11-30", "1800", "без слоту"),
                                 ("2026-11-30-1200", "1200", "«slot» = «1200»")]:
        d2 = Path(tmp) / folder
        d2.mkdir()
        p5 = json.loads((ROOT / "tests/validate/2026-11-30-1800/post.json").read_text(encoding="utf-8"))
        p5["slot"] = slot
        (d2 / "post.json").write_text(json.dumps(p5, ensure_ascii=False), encoding="utf-8")
        code, out, err = run("scripts/validate_post.py", str(d2 / "post.json"), "--history", HISTORY, "--before-render")
        check(f"папка {folder}, slot {slot} -> помилка «{expect}»", code == 1 and expect in err, err)

# validate_post.py with a queue next to the post
with tempfile.TemporaryDirectory() as tmp:
    shutil.copytree(ROOT / "tests/validate/2026-11-30-1800", Path(tmp) / "2026-11-30-1800")
    for qd in ("2026-12-01-1800", "2026-12-02-1800", "2026-12-03-1800"):
        shutil.copytree(ROOT / QUEUE / qd, Path(tmp) / qd)
    pj = Path(tmp) / "2026-11-30-1800" / "post.json"
    code, out, err = run("scripts/validate_post.py", str(pj), "--history", HISTORY)
    check("пост із чергою поруч: власна тема не вважається повтором", code == 0, out + err)
    p4 = json.loads(pj.read_text(encoding="utf-8"))
    p4["topic"] = "Сушіння філаменту перед друком"
    pj.write_text(json.dumps(p4, ensure_ascii=False), encoding="utf-8")
    code, out, err = run("scripts/validate_post.py", str(pj), "--history", HISTORY)
    check("тема збігається з постом у черзі (ready, 01.12) -> помилка повтору",
          code == 1 and "повторює тему від 2026-12-01" in err, err)

# ---------- preview.py ----------
print("== preview.py")
with tempfile.TemporaryDirectory() as tmp:
    shutil.copytree(ROOT / "tests/validate/2026-11-30-1800", Path(tmp) / "2026-11-30-1800")
    for qd in ("2026-12-01-1800", "2026-12-02-1800", "2026-12-03-1800"):
        shutil.copytree(ROOT / QUEUE / qd, Path(tmp) / qd)
    code, out, err = run("scripts/preview.py", "--posts-dir", tmp)
    page = (Path(tmp) / "preview.html").read_text(encoding="utf-8") if (Path(tmp) / "preview.html").exists() else ""
    check("preview.html створено, у підсумку 3 пости ready", code == 0 and "постів у черзі: 3" in out, out + err)
    check("  обидва слайди поруч для 30.11", 'src="2026-11-30-1800/card.jpg"' in page and 'src="2026-11-30-1800/about.jpg"' in page)
    check("  повний caption і хештеги", "Човен вагою понад дві тонни" in page and 'class="tag">#sz3dprint' in page)
    check("  опублікований пост (03.12) не показується", "Опублікований пост у черзі" not in page)
    check("  немає слайдів -> видиме попередження", "Немає card.jpg" in page)
    check("  HTML екранується (тема і caption з тегами)", "<script>x</script>" not in page and "&lt;b&gt;тегом" in page)
    check("  CTA видно в підсумку і на картці поста", "<td>так</td>" in page and 'class="pill cta"' in page)
gi = (ROOT / ".gitignore").read_text(encoding="utf-8")
check("posts/preview.html у .gitignore", "posts/preview.html" in gi.split())

# ---------- publish.py (dry-run + local mock of the Graph API) ----------
print("== publish.py")
import os  # noqa: E402
sys.path.insert(0, str(ROOT / "tests"))
import mock_graph  # noqa: E402

server = mock_graph.start()
base = f"http://127.0.0.1:{server.server_port}"
GOOD = "tests/validate/2026-11-30-1800/post.json"
FAST = ["--poll-interval", "0.05", "--url-retry-pause", "0.05", "--retry-backoff-scale", "0.01"]


LAST_POST = {}  # post.json after the last publish() call


def publish(*extra, env_token=mock_graph.TOKEN, history_text=None, post_status=None):
    """Run publish.py on a temp copy of the fixture post (publish.py rewrites post.json)."""
    with tempfile.TemporaryDirectory() as tmp:
        hist = Path(tmp) / "history.jsonl"
        hist.write_text(history_text if history_text is not None else
                        (ROOT / HISTORY).read_text(encoding="utf-8"), encoding="utf-8")
        post_dir = Path(tmp) / "posts" / "2026-11-30-1800"
        shutil.copytree(ROOT / "tests/validate/2026-11-30-1800", post_dir)
        if post_status:
            pj = json.loads((post_dir / "post.json").read_text(encoding="utf-8"))
            pj["status"] = post_status
            (post_dir / "post.json").write_text(json.dumps(pj, ensure_ascii=False), encoding="utf-8")
        before = hist.read_text(encoding="utf-8")
        env = {**os.environ, "IG_ACCESS_TOKEN": env_token, "IG_USER_ID": mock_graph.USER_ID}
        r = subprocess.run([PY, "scripts/publish.py", str(post_dir / "post.json"), "--history", str(hist), *FAST, *extra],
                           cwd=ROOT, capture_output=True, text=True, encoding="utf-8", env=env)
        after = hist.read_text(encoding="utf-8")
        added = after[len(before):].strip()
        LAST_POST.clear()
        LAST_POST.update(json.loads((post_dir / "post.json").read_text(encoding="utf-8")))
        return r.returncode, r.stdout + r.stderr, before != after, added


def stats():
    import requests
    return requests.get(f"{base}/_stats", timeout=5).json()


def no_secrets(out):
    return mock_graph.TOKEN not in out and mock_graph.USER_ID not in out


# dry-run: real Instagram host, nothing sent
code, out, changed, _ = publish("--dry-run", "--repo", "owner/repo", "--sha", "abc123")
check("dry-run: код 0, history і post.json не змінено", code == 0 and not changed and LAST_POST.get("status") == "ready", out)
check("dry-run: показано POST /media, GET status, POST /media_publish, GET permalink",
      all(s in out for s in ["POST https://graph.facebook.com/v27.0/", "/<IG_USER_ID>/media\n", "status_code",
                              "/<IG_USER_ID>/media_publish", "permalink"]), out)
check("dry-run: обидва слайди з raw.githubusercontent.com/<owner>/<repo>/<sha>",
      "https://raw.githubusercontent.com/owner/repo/abc123/posts/2026-11-30-1800/card.jpg" in out
      and "https://raw.githubusercontent.com/owner/repo/abc123/posts/2026-11-30-1800/about.jpg" in out, out)
check("dry-run: карусель: 2 дочірні контейнери з alt_text, батьківський з caption",
      out.count('"is_carousel_item": true') == 2 and '"media_type": "CAROUSEL"' in out
      and '"children": "<child_1>,<child_2>"' in out and out.count('"alt_text"') == 2
      and out.count('"caption"') == 1 and "Слайд «Про нас»: студія SZ.3dprint" in out, out)
check("dry-run: токен і IG_USER_ID не виводяться", no_secrets(out) and "Bearer ***" in out, out)
if os.environ.get("SHOW_DRY_RUN"):
    print("\n----- вивід --dry-run -----\n" + out.strip() + "\n---------------------------\n")

code, out, _, _ = publish("--dry-run")
check("без --repo/--sha і --image-url -> зрозуміла помилка", code == 1 and "--image-url" in out, out)

# full flow against the mock
img = f"{base}/img/card.jpg"
code, out, changed, added = publish("--image-url", img, "--api-base", f"{base}/ok")
rec = json.loads(added) if added else {}
check("публікація (мок): код 0", code == 0, out)
check("  history: додано запис published з media_id і permalink",
      rec.get("status") == "published" and rec.get("media_id") == "M1"
      and rec.get("permalink") == "https://www.instagram.com/p/TESTPOST/", added)
check("  history: дата, рубрика, тема, ключові слова, джерела, час, CAROUSEL",
      rec.get("date") == "2026-11-30" and rec.get("slot") == "1800" and rec.get("rubric") == "history_records" and rec.get("topic")
      and rec.get("keywords") and len(rec.get("sources", [])) == 2 and rec.get("published_at")
      and rec.get("media_type") == "CAROUSEL", added)
check("  мок отримав 2 дочірні контейнери і карусель", stats().get("ok:child") == 2, str(stats()))
check("  post.json: status published, media_id, permalink, published_at",
      LAST_POST.get("status") == "published" and LAST_POST.get("media_id") == "M1"
      and LAST_POST.get("permalink") and LAST_POST.get("published_at") and LAST_POST.get("caption"), str(LAST_POST)[:300])
check("  статус опитувався до FINISHED", "IN_PROGRESS" in out and "FINISHED" in out, out)
check("  токен і IG_USER_ID не потрапили у вивід", no_secrets(out), out)

s0 = stats()
code, out, changed, _ = publish("--image-url", img, "--api-base", f"{base}/ok", post_status="published")
check("post.json уже published -> код 0, без запитів", code == 0 and "уже має status published" in out
      and not changed and stats() == s0, out)
code, out, changed, _ = publish("--image-url", img, "--api-base", f"{base}/ok", post_status="draft")
check("post.json зі status draft -> помилка, без запитів", code == 1 and "status ready" in out and stats() == s0, out)

already = (ROOT / HISTORY).read_text(encoding="utf-8") + json.dumps({"date": "2026-11-30", "status": "published"}) + "\n"
s0 = stats()
code, out, changed, _ = publish("--image-url", img, "--api-base", f"{base}/ok", history_text=already)
check("уже опубліковано -> код 0, без запитів, history не змінено",
      code == 0 and "уже опубліковано" in out and not changed and stats() == s0, out)

code, out, changed, _ = publish("--container-only", "--image-url", img, "--api-base", f"{base}/ok")
check("--container-only: контейнер FINISHED, media_publish НЕ викликано, history не змінено",
      code == 0 and "НЕ опублікований" in out and not changed and stats().get("ok:publish") == 1, out)

code, out, changed, _ = publish("--image-url", img, "--api-base", f"{base}/err5xx")
check("5xx -> повтор і успіх (4 POST /media: слайд 1 двічі, слайд 2, карусель)",
      code == 0 and "HTTP 500" in out and "Повтор 2/4" in out and stats().get("err5xx:media") == 4, out)

code, out, changed, _ = publish("--image-url", img, "--api-base", f"{base}/err4xx")
check("4xx -> без повтору, код 1, текст помилки Instagram",
      code == 1 and stats().get("err4xx:media") == 1 and "Invalid parameter" in out and not changed, out)

code, out, changed, _ = publish("--image-url", img, "--api-base", f"{base}/staterr")
check("status_code ERROR -> помилка, без публікації",
      code == 1 and "ERROR" in out and not stats().get("staterr:publish") and not changed, out)

code, out, _, _ = publish("--image-url", img, "--api-base", f"{base}/ok", env_token="WRONG_TOKEN_xyz")
check("неправильний токен -> 401 без повтору, токен не виведено",
      code == 1 and "HTTP 401" in out and "WRONG_TOKEN_xyz" not in out, out)

s0 = stats()
code, out, _, _ = publish("--image-url", f"{base}/img/missing", "--about-url", img.replace("card", "about"),
                          "--api-base", f"{base}/ok")
check("картка 404 -> 5 спроб і помилка, у Instagram нічого не надіслано",
      code == 1 and "після 5 спроб" in out and stats().get("img:missing") == 5
      and stats().get("ok:child") == s0.get("ok:child"), out)

code, out, _, _ = publish("--image-url", img, "--about-url", f"{base}/img/missing", "--api-base", f"{base}/ok")
check("слайд «Про нас» 404 -> помилка до будь-яких запитів в Instagram",
      code == 1 and "about" not in out.lower().split("img/")[0] and stats().get("ok:child") == s0.get("ok:child"), out)

code, out, _, _ = publish("--image-url", f"{base}/img/flaky", "--about-url", img.replace("card", "about"),
                          "--api-base", f"{base}/ok")
check("картка з'являється з 3-ї спроби -> публікація проходить", code == 0 and stats().get("img:flaky") == 3, out)

code, out, _, _ = publish("--image-url", img, "--api-base", "https://evil.example.com")
check("--api-base не на localhost -> відмова", code == 1 and "localhost" in out, out)

code, out, _, _ = publish("--image-url", img, env_token="")
check("без IG_ACCESS_TOKEN -> помилка", code == 1 and "IG_ACCESS_TOKEN" in out, out)

# ---------- check_token.py ----------
print("== check_token.py")


def check_tok(scenario="ok", token=mock_graph.TOKEN, user_id=mock_graph.USER_ID):
    env = {**os.environ, "IG_ACCESS_TOKEN": token, "IG_USER_ID": user_id}
    r = subprocess.run([PY, "scripts/check_token.py", "--api-base", f"{base}/{scenario}", "--retry-pause", "0.01"],
                       cwd=ROOT, capture_output=True, text=True, encoding="utf-8", env=env)
    return r.returncode, r.stdout + r.stderr


code, out = check_tok()
check("check_token: маркер робочий -> код 0, видно @sz.3dprint", code == 0 and "@sz.3dprint" in out, out)
check("  токен і IG_USER_ID не виводяться", no_secrets(out), out)
code, out = check_tok(token="BAD_TOKEN_qqq")
check("поганий маркер -> код 1 (HTTP 401), без повтору, токен не виведено",
      code == 1 and "HTTP 401" in out and "BAD_TOKEN_qqq" not in out and "IG_ACCESS_TOKEN" in out, out)
code, out = check_tok(scenario="err5xx")
check("5xx -> повтор і успіх", code == 0 and stats().get("err5xx:me") == 2, out)
code, out = check_tok(scenario="otherid")
check("інший акаунт у відповіді -> помилка", code == 1 and "інший акаунт" in out, out)
code, out = check_tok(token="")
check("без IG_ACCESS_TOKEN -> помилка", code == 1 and "IG_ACCESS_TOKEN" in out, out)
r = subprocess.run([PY, "scripts/check_token.py", "--api-base", "https://evil.example.com"], cwd=ROOT,
                   capture_output=True, text=True, encoding="utf-8",
                   env={**os.environ, "IG_ACCESS_TOKEN": "x", "IG_USER_ID": "1"})
check("--api-base не на localhost -> відмова", r.returncode == 1 and "localhost" in r.stderr, r.stderr)

server.shutdown()

# ---------- workflows ----------
print("== workflows")
try:
    import yaml
except ImportError:
    yaml = None
    check("PyYAML для перевірки workflow (pip install pyyaml)", False)
if yaml:
    wf_dir = ROOT / ".github" / "workflows"
    daily = yaml.safe_load((wf_dir / "daily-post.yml").read_text(encoding="utf-8"))
    check_wf = yaml.safe_load((wf_dir / "check-token.yml").read_text(encoding="utf-8"))
    on = daily.get("on", daily.get(True))
    job = daily["jobs"]["publish"]
    steps = {s.get("name"): s for s in job["steps"]}
    crons = sorted(c["cron"] for c in on["schedule"])
    check("daily-post: cron двічі на годину о :17 і :47, 06-21 UTC (09:00-24:00 Києва взимку й улітку)",
          crons == ["17,47 6-21 * * *"], str(crons))
    check("daily-post: попередження про пропущені пости (missed)",
          "missed" in steps["Warn about missed posts"]["if"] and "::warning::" in steps["Warn about missed posts"]["run"])
    inputs = on["workflow_dispatch"]["inputs"]
    check("daily-post: ручний запуск dry_run=true і вибір слоту auto/0900/1800",
          inputs["dry_run"]["default"] is True and inputs["slot"]["options"] == ["auto", "0900", "1800"]
          and inputs["slot"]["default"] == "auto")
    check("daily-post: слот за часом Києва (check_queue --now), коли нема що публікувати, нічого не робить",
          "--now" in steps["Check queue"]["run"] and "due != 'true'" in steps["Not a posting time"]["if"]
          and "due == 'true'" in steps["Queue is empty"]["if"])
    check("daily-post: concurrency daily-post, timeout 10, contents+issues write",
          daily["concurrency"]["group"] == "daily-post" and job["timeout-minutes"] == 10
          and daily["permissions"] == {"contents": "write", "issues": "write"})
    text = (wf_dir / "daily-post.yml").read_text(encoding="utf-8") + (wf_dir / "check-token.yml").read_text(encoding="utf-8")
    used = set(__import__("re").findall(r"secrets\.(\w+)", text))
    check("секрети лише IG_ACCESS_TOKEN і IG_USER_ID; Claude не використовується",
          used == {"IG_ACCESS_TOKEN", "IG_USER_ID"}
          and not any(s in text.lower() for s in ("anthropic", "claude-code-action", "claude_code_oauth", "id-token")),
          str(used))
    ig_steps = [n for n, s in steps.items() if "IG_ACCESS_TOKEN" in json.dumps(s)]
    check("IG-секрети передаються лише в крок публікації", ig_steps == ["Publish to Instagram"], str(ig_steps))
    check("порожня черга -> крок з exit 1 і текстом «Черга постів порожня, запусти /weekly-batch»",
          "exit 1" in steps["Queue is empty"]["run"] and "Черга постів порожня, запусти /weekly-batch" in steps["Queue is empty"]["run"])
    check("публікація лише при PUBLISH_ENABLED == 'true' і не dry_run",
          "vars.PUBLISH_ENABLED" in json.dumps(steps["Decide mode"]) and "inputs.dry_run" in json.dumps(steps["Decide mode"])
          and "steps.mode.outputs.publish == 'true'" in steps["Publish to Instagram"]["if"])
    check("image_url через коміт, який реально витягнуто (git rev-parse HEAD)",
          "git rev-parse HEAD" in steps["Publish to Instagram"]["run"]
          and "git rev-parse HEAD" in steps["Publish (dry run)"]["run"])
    check("checkout бере свіжу гілку (ref: github.ref_name), щоб запуск у черзі бачив published",
          steps["Checkout"].get("with", {}).get("ref") == "${{ github.ref_name }}")
    check("коміт від github-actions[bot] з history.jsonl і post.json",
          "github-actions[bot]" in steps["Commit status and history"]["run"]
          and "data/history.jsonl" in steps["Commit status and history"]["run"])
    low = steps["Warn when queue runs low"]
    check("issue «Черга постів закінчується» при ≤2 постах, з GITHUB_TOKEN, створити або оновити",
          "<= 2" in low["if"] and low["env"]["GH_TOKEN"] == "${{ github.token }}"
          and "gh issue create" in low["run"] and "gh issue comment" in low["run"])
    con = check_wf.get("on", check_wf.get(True))
    csteps = {st.get("name"): st for st in check_wf["jobs"]["check"]["steps"]}
    check("check-token: щонеділі (cron ... * * 0) і вручну, issues: write",
          con["schedule"][0]["cron"].endswith("* * 0") and "workflow_dispatch" in con
          and check_wf["permissions"].get("issues") == "write")
    check("check-token: IG-секрети лише в кроці перевірки; при збої issue з GITHUB_TOKEN",
          "secrets.IG_ACCESS_TOKEN" in json.dumps(csteps["Check token"])
          and "secrets." not in json.dumps(csteps["Open issue if the token is broken"])
          and "failure()" in csteps["Open issue if the token is broken"]["if"]
          and csteps["Open issue if the token is broken"]["env"]["GH_TOKEN"] == "${{ github.token }}")
    check("refresh-token.yml і refresh_token.py прибрано",
          not (wf_dir / "refresh-token.yml").exists() and not (ROOT / "scripts/refresh_token.py").exists())

print("== фото (tests/test_photo.py)")
code, out, err = run("tests/test_photo.py")
print(out.rstrip())
check("tests/test_photo.py", code == 0, err)

print()
print("УСІ ТЕСТИ ПРОЙШЛИ" if not failures else f"НЕ ПРОЙШЛО: {failures}")
sys.exit(1 if failures else 0)
