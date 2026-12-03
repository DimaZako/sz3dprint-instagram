---
name: weekly-batch
description: Готує чергу Instagram-постів студії на кілька днів наперед (типово 7 днів, по 2 пости на день: 09:00 і 18:00) за інструкцією daily-post, показує прев'ю і комітить чергу лише після підтвердження власника.
argument-hint: "[кількість днів, типово 7]"
disable-model-invocation: true
allowed-tools: Read Write Edit Glob Grep WebSearch WebFetch Bash(git pull) Bash(git pull --rebase) Bash(git status*) Bash(git add posts/) Bash(git commit -m *) Bash(git push) Bash(python scripts/next_dates.py *) Bash(python scripts/plan_today.py *) Bash(python scripts/render_card.py *) Bash(python scripts/validate_post.py *) Bash(python scripts/preview.py)
---

# Пачка постів на тиждень

Кількість днів: $ARGUMENTS (якщо порожньо, 7).

## 1. Свіжі дані
Запусти `git pull`, щоб мати актуальні `data/history.jsonl` і `posts/`. Якщо pull не вдався (конфлікт, немає мережі), зупинись і поясни власнику, що сталося.

## 2. Слоти
Пости виходять двічі на день: о 09:00 і 18:00 за Києвом (слоти `0900` і `1800`).
Запусти `python scripts/next_dates.py --count <N>`. Він бере, починаючи із завтра (за Києвом), перші N днів, у яких є вільний слот, і друкує всі вільні слоти цих днів, по одному в рядку: `<дата> <слот>`. Слот вільний, якщо ще немає `posts/<дата>-<слот>/post.json`. Наявні пости не чіпай і не перезаписуй.

## 3. Пости по черзі
Прочитай `.claude/skills/daily-post/SKILL.md` і для кожного слоту зі списку, у хронологічному порядку (дата, потім слот), виконай усі його кроки з цією датою і слотом (`plan_today.py --date <дата> --slot <слот>`). Два пости одного дня — в одній рубриці, але з різними темами.
- Кожен наступний пост готуй лише після того, як попередній збережено і він пройшов `validate_post.py`: plan_today.py і validate_post.py враховують пости в черзі (повтори тем і `cta_due`).
- У post.json `status: "ready"`.
- Якщо для якогось слоту не вдалося підтвердити жодну з 3 тем, пропусти його, переходь до наступного і скажи про це в підсумку.

## 4. Прев'ю і підсумок
Запусти `python scripts/preview.py`. Покажи власнику:
- шлях до `posts/preview.html` (відкрити в браузері: обидва слайди і повний caption);
- таблицю: дата і час (09:00 / 18:00), рубрика, тема, чи є CTA;
- пропущені слоти й попередження валідатора, якщо були.

Нагадай: caption можна правити прямо в `posts/<дата>-<слот>/post.json`; якщо змінено `headline` чи `card_text`, перерендер: `python scripts/render_card.py posts/<дата>-<слот>/post.json`, потім знову `python scripts/preview.py`.

## 5. Коміт тільки після «так»
Нічого не комітиш, поки власник прямо не відповість «так». Правки чи питання — це не «так»: внеси правки, перегенеруй прев'ю і спитай знову.

Після «так»:
1. `python scripts/validate_post.py posts/<дата>-<слот>/post.json` для кожного нового поста (власник міг правити файли). Якщо є помилки, покажи їх і не комить.
2. `git add posts/`
3. `git commit -m "Черга постів <перша дата>–<остання дата>"`
4. `git pull --rebase`
5. `git push`
Повідом, що чергу запушено і з якого слоту (дата й час) GitHub почне її публікувати.

## Чого ти не робиш
- Не публікуєш в Instagram і не запускаєш publish.py.
- Не змінюєш `scripts/`, `config/`, `.github/`, `data/history.jsonl` і скіли.
- Не перезаписуєш і не видаляєш пости, які вже є в `posts/`.
- Не комітиш нічого, крім `posts/`.
