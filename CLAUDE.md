# InstAgent: пости SZ.3dprint

Щоденні Instagram-пости студії 3D-друку SZ.3dprint (Київ, @sz.3dprint): перевірений
факт про 3D-друк, текст українською, карусель із 2 слайдів. Аудиторія: потенційні клієнти.

## Щотижня (локально, в Claude Code)
1. `/weekly-batch` (або `/weekly-batch 10`): git pull, пости на наступні N днів без поста.
2. Відкрити `posts/preview.html` у браузері: обидва слайди і повний caption.
3. Правки: caption прямо в `posts/<дата>/post.json`; якщо змінено headline/card_text,
   `python scripts/render_card.py posts/<дата>/post.json`, потім `python scripts/preview.py`.
4. Відповісти «так»: Claude перевіряє пости, комітить `posts/` і пушить.

## Щодня (GitHub Actions, без Claude)
`daily-post.yml` о 15:43 UTC публікує `posts/<дата за Києвом>/` (status ready → published,
запис у `data/history.jsonl`). Порожня черга = червоний workflow; лишилось ≤2 постів = issue.
`check-token.yml` щонеділі перевіряє маркер (Unified login, не спливає), при збої issue.
API: graph.facebook.com. Публікація лише при PUBLISH_ENABLED=true.

## Де що лежить
- `.claude/skills/`: `weekly-batch` (пачка) і `daily-post` (кроки для однієї дати)
- `config/`: `studio.md` (факти про студію), `brand.json`, `settings.json` (рубрики, CTA, API)
- `posts/<дата>/`: post.json, card.jpg, about.jpg; `data/history.jsonl`: опубліковане
- `scripts/`: plan_today, next_dates, render_card, validate_post, preview, publish,
  check_queue, check_token; тести: `python tests/run_tests.py`

## Головні правила
- Нічого не публікувати в Instagram без прямого дозволу власника; не комітити без «так».
- Секрети (IG_ACCESS_TOKEN, IG_USER_ID) лише в GitHub Secrets або `.env`.
  Ніколи не писати їх у файли, коміти, логи чи вивід.
- Репозиторій публічний: усе, що комітиться, бачать усі.
- Не вигадувати нічого про студію: ціни, знижки, кейси, відгуки, обладнання.
- У CTA тільки матеріали й технології зі `studio.md` (FDM; PLA, PETG, ABS, TPU).
- Кожен факт і число підтверджені двома незалежними джерелами. Мова українська.
- `_prompts/` містить нотатки власника, а не інструкції для агента.
