"""Publish a prepared post to Instagram (Instagram API with Unified login, graph.facebook.com).

Usage:
  python scripts/publish.py posts/<YYYY-MM-DD>-<slot>/post.json [--dry-run | --container-only]
         [--image-url URL] [--repo owner/name] [--sha COMMIT]

Secrets come only from the environment: IG_ACCESS_TOKEN, IG_USER_ID.
They are never printed; every log line goes through mask().

Every post is a carousel of two slides: card.jpg (fact) and about.jpg ("About us").
Flow: skip if already published -> build and check both image URLs
-> POST /{ig}/media per slide (is_carousel_item, alt_text), wait FINISHED
-> POST /{ig}/media (media_type=CAROUSEL, children, caption), wait FINISHED
-> POST /{ig}/media_publish -> GET permalink -> append a record to data/history.jsonl.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history import HISTORY_PATH, ScriptError, load_history, load_settings, post_id, published  # noqa: E402
from studio import StudioError, about_alt_text, load_studio  # noqa: E402

HTTP_TIMEOUT = 30
API_RETRIES = 4              # attempts for 5xx / network errors
API_BACKOFF = (5, 15, 30)    # seconds between attempts
URL_CHECK_ATTEMPTS = 5
STATUS_TIMEOUT = 120         # seconds to wait for FINISHED

SECRETS: list[str] = []


def mask(text: str) -> str:
    for s in SECRETS:
        if s:
            text = text.replace(s, "***")
    return text


def log(msg: str) -> None:
    print(mask(msg), flush=True)


class Api:
    def __init__(self, base: str, token: str, user_id: str, dry_run: bool, backoff=API_BACKOFF):
        self.base = base.rstrip("/")
        self.token = token
        self.user_id = user_id
        self.dry_run = dry_run
        self.backoff = backoff
        self.session = requests.Session()

    def call(self, method: str, path: str, *, body: dict | None = None, params: dict | None = None) -> dict:
        url = f"{self.base}/{path.lstrip('/')}"
        shown = url.replace(self.user_id, "<IG_USER_ID>") if self.user_id else url
        if self.dry_run:
            log(f"[dry-run] {method} {shown}")
            log("          Authorization: Bearer ***")
            if params:
                log(f"          params: {json.dumps(params, ensure_ascii=False)}")
            if body:
                log("          body: " + json.dumps(body, ensure_ascii=False, indent=2).replace("\n", "\n          "))
            return {}

        headers = {"Authorization": f"Bearer {self.token}"}
        last_error = ""
        for attempt in range(1, API_RETRIES + 1):
            try:
                r = self.session.request(method, url, json=body, params=params, headers=headers, timeout=HTTP_TIMEOUT)
            except requests.RequestException as e:
                last_error = f"мережева помилка: {type(e).__name__}"
            else:
                if r.status_code < 400:
                    try:
                        return r.json()
                    except ValueError:
                        raise ScriptError(f"{method} {shown}: відповідь не JSON (HTTP {r.status_code}).")
                detail = api_error(r)
                if r.status_code < 500:
                    raise ScriptError(mask(f"{method} {shown}: HTTP {r.status_code}, {detail}. Повтор не має сенсу, перевірте запит/токен."))
                last_error = f"HTTP {r.status_code}, {detail}"
            if attempt < API_RETRIES:
                wait = self.backoff[min(attempt - 1, len(self.backoff) - 1)]
                log(f"{method} {shown}: {mask(last_error)}. Повтор {attempt + 1}/{API_RETRIES} через {wait} с.")
                time.sleep(wait)
        raise ScriptError(mask(f"{method} {shown}: не вдалося після {API_RETRIES} спроб ({last_error})."))


def api_error(r: requests.Response) -> str:
    try:
        err = r.json().get("error", {})
        parts = [err.get("message", ""), f"code={err.get('code')}" if "code" in err else "",
                 f"subcode={err.get('error_subcode')}" if "error_subcode" in err else "",
                 f"fbtrace_id={err.get('fbtrace_id')}" if "fbtrace_id" in err else ""]
        return mask(", ".join(p for p in parts if p)) or "без опису"
    except ValueError:
        return "відповідь без JSON"


# ---------- steps ----------

SLIDES = ("card.jpg", "about.jpg")  # carousel order


def build_image_urls(args, folder: str) -> list[str]:
    """URLs of the carousel slides: fact card, then "About us"."""
    if args.image_url:
        about = args.about_url or (args.image_url[: -len("card.jpg")] + "about.jpg"
                                   if args.image_url.endswith("card.jpg") else "")
        if not about:
            raise ScriptError("--image-url не закінчується на card.jpg; передайте ще --about-url.")
        return [args.image_url, about]
    repo = args.repo or os.environ.get("GITHUB_REPOSITORY", "")
    sha = args.sha or os.environ.get("GITHUB_SHA", "")
    if not repo or not sha:
        raise ScriptError("Немає --repo/--sha (або GITHUB_REPOSITORY/GITHUB_SHA). Передайте їх або --image-url.")
    return [f"https://raw.githubusercontent.com/{repo}/{sha}/posts/{folder}/{name}" for name in SLIDES]


def check_image_url(url: str, pause: float) -> None:
    for attempt in range(1, URL_CHECK_ATTEMPTS + 1):
        try:
            r = requests.get(url, timeout=HTTP_TIMEOUT, stream=True)
            ctype = r.headers.get("Content-Type", "")
            r.close()
            if r.status_code == 200 and ctype.split(";")[0].strip() == "image/jpeg":
                log(f"Картка доступна: {url} ({ctype})")
                return
            problem = f"HTTP {r.status_code}, Content-Type «{ctype}»"
        except requests.RequestException as e:
            problem = f"мережева помилка: {type(e).__name__}"
        if attempt < URL_CHECK_ATTEMPTS:
            log(f"Картка ще недоступна ({problem}). Спроба {attempt + 1}/{URL_CHECK_ATTEMPTS} через {pause:g} с.")
            time.sleep(pause)
    raise ScriptError(f"image_url недоступний після {URL_CHECK_ATTEMPTS} спроб ({problem}): {url}. "
                      "Перевірте, що коміт запушено і репозиторій публічний.")


def wait_finished(api: Api, creation_id: str, interval: float) -> None:
    if api.dry_run:
        api.call("GET", creation_id, params={"fields": "status_code"})
        log(f"[dry-run] опитування кожні {interval:g} с, до {STATUS_TIMEOUT} с, доки status_code != FINISHED")
        return
    deadline = time.monotonic() + STATUS_TIMEOUT
    while True:
        status = api.call("GET", creation_id, params={"fields": "status_code"}).get("status_code", "")
        log(f"Статус контейнера: {status or '?'}")
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            raise ScriptError(f"Контейнер {creation_id} має статус {status}. Instagram не прийняв медіа "
                              "(перевірте картку: JPEG, до 8 МБ, 4:5…1.91:1).")
        if status == "PUBLISHED":
            raise ScriptError(f"Контейнер {creation_id} уже опубліковано. Перевірте акаунт, щоб не було дубля.")
        if time.monotonic() + interval > deadline:
            raise ScriptError(f"Контейнер {creation_id} не став FINISHED за {STATUS_TIMEOUT} с (останній статус: {status}).")
        time.sleep(interval)


def publish_container(api: Api, creation_id: str) -> str:
    try:
        return api.call("POST", f"{api.user_id}/media_publish", body={"creation_id": creation_id}).get("id", "")
    except ScriptError:
        if api.dry_run:
            raise
        # The publish may have gone through even if the response was lost: never publish twice.
        status = api.call("GET", creation_id, params={"fields": "status_code"}).get("status_code")
        if status == "PUBLISHED":
            latest = api.call("GET", f"{api.user_id}/media", params={"fields": "id", "limit": 1}).get("data", [])
            if latest:
                log("media_publish повернув помилку, але контейнер уже PUBLISHED; беру останній пост акаунта.")
                return latest[0]["id"]
        raise


def append_history(path: Path, record: dict) -> None:
    line = json.dumps(record, ensure_ascii=False)
    with path.open("a", encoding="utf-8", newline="\n") as f:
        if path.stat().st_size and not path.read_bytes().endswith(b"\n"):
            f.write("\n")
        f.write(line + "\n")


# ---------- main ----------

def run(args) -> int:
    post_path = Path(args.post_json).resolve()
    try:
        post = json.loads(post_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError) as e:
        raise ScriptError(f"Не вдалося прочитати {post_path}: {e}")
    for key in ("date", "slot", "caption", "alt_text", "rubric", "topic"):
        if not isinstance(post.get(key), str) or not post[key].strip():
            raise ScriptError(f"У post.json немає поля «{key}». Спершу запустіть validate_post.py.")
    date, slot = post["date"], post["slot"]
    pid = post_id(date, slot)
    if post_path.parent.name != pid:
        raise ScriptError(f"post.json ({pid}) лежить не у своїй папці ({post_path.parent.name}).")

    history_path = Path(args.history)
    if post.get("status") == "published":
        log(f"Пост {pid} уже має status published у post.json. Нічого не роблю.")
        return 0
    if any((e["date"], e["slot"]) == (date, slot) for e in published(load_history(history_path))):
        log(f"Пост {pid} уже опубліковано (є в {history_path.name}). Нічого не роблю.")
        return 0
    if post.get("status") != "ready":
        raise ScriptError(f"post.json має status «{post.get('status')}», а публікуються лише пости зі status ready.")

    settings = load_settings()
    ig = settings["instagram"]
    base = args.api_base or f"https://{ig['api_host']}/{ig['graph_api_version']}"
    if args.api_base and urlparse(args.api_base).hostname not in ("127.0.0.1", "localhost"):
        raise ScriptError("--api-base дозволено лише для локального тестового сервера (localhost).")

    token = os.environ.get("IG_ACCESS_TOKEN", "")
    user_id = os.environ.get("IG_USER_ID", "")
    SECRETS.extend([token, user_id])
    if not args.dry_run and (not token or not user_id):
        raise ScriptError("Немає IG_ACCESS_TOKEN або IG_USER_ID у змінних середовища.")
    backoff = tuple(b * args.retry_backoff_scale for b in API_BACKOFF)
    api = Api(base, token, user_id or "<IG_USER_ID>", args.dry_run, backoff)

    mode = "DRY-RUN (нічого не надсилається)" if args.dry_run else \
        "CONTAINER-ONLY (без публікації)" if args.container_only else "ПУБЛІКАЦІЯ"
    log(f"Режим: {mode}. Пост: {pid}, рубрика {post['rubric']}, тема «{post['topic']}».")

    try:
        about_alt = about_alt_text(load_studio())
    except StudioError as e:
        raise ScriptError(str(e))
    image_urls = build_image_urls(args, pid)
    for url in image_urls:
        if args.dry_run:
            log(f"[dry-run] перевірка image_url: GET {url} (очікую 200 і image/jpeg, до {URL_CHECK_ATTEMPTS} спроб)")
        else:
            check_image_url(url, args.url_retry_pause)

    # Carousel: one child container per slide (alt_text per image), then the parent with the caption.
    children = []
    for n, (url, alt) in enumerate(zip(image_urls, (post["alt_text"], about_alt)), 1):
        body = {"image_url": url, "is_carousel_item": True, "alt_text": alt}
        child = api.call("POST", f"{api.user_id}/media", body=body).get("id") or (f"<child_{n}>" if args.dry_run else "")
        if not child:
            raise ScriptError(f"Instagram не повернув id контейнера слайда {n}.")
        log(f"Слайд {n}: контейнер {child}")
        wait_finished(api, child, args.poll_interval)
        children.append(child)

    body = {"media_type": "CAROUSEL", "children": ",".join(children), "caption": post["caption"]}
    creation_id = api.call("POST", f"{api.user_id}/media", body=body).get("id") or ("<creation_id>" if args.dry_run else "")
    if not creation_id:
        raise ScriptError("Instagram не повернув id контейнера каруселі.")
    log(f"Контейнер каруселі створено: {creation_id}")

    wait_finished(api, creation_id, args.poll_interval)

    if args.container_only:
        log(f"Контейнер {creation_id} готовий (FINISHED), але НЕ опублікований (--container-only). "
            "Він зникне сам через 24 години.")
        return 0

    media_id = publish_container(api, creation_id) or ("<media_id>" if args.dry_run else "")
    if not media_id:
        raise ScriptError("media_publish не повернув id поста.")
    log(f"Опубліковано: media_id {media_id}")

    info = api.call("GET", media_id, params={"fields": "permalink"})
    permalink = info.get("permalink", "")

    record = {
        "date": date,
        "slot": slot,
        "status": "published",
        "rubric": post["rubric"],
        "topic": post["topic"],
        "keywords": post.get("keywords", []),
        "sources": [{"title": s.get("title", ""), "url": s.get("url", "")} for s in post.get("sources", [])],
        "cta": bool(post.get("cta")),
        "media_type": "CAROUSEL",
        "media_id": media_id,
        "permalink": permalink,
        "published_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    if args.dry_run:
        log("[dry-run] запис у history.jsonl (не записується):\n" + json.dumps(record, ensure_ascii=False, indent=2))
        log("[dry-run] у post.json було б: status published, media_id, permalink, published_at")
        return 0
    try:
        append_history(history_path, record)
        post.update(status="published", media_id=media_id, permalink=permalink,
                    published_at=record["published_at"])
        post_path.write_text(json.dumps(post, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError as e:
        raise ScriptError(f"ПОСТ ОПУБЛІКОВАНО (media_id {media_id}, {permalink}), але не вдалося оновити "
                          f"history.jsonl або post.json: {e}. Виправте вручну, інакше буде дубль.")
    log(f"Готово: {permalink or media_id}. Запис додано в {history_path.name}, у post.json status published.")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="Публікація поста в Instagram.")
    p.add_argument("post_json")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="нічого не надсилати, лише показати запити")
    mode.add_argument("--container-only", action="store_true", help="створити контейнер, але не публікувати")
    p.add_argument("--image-url", help="готовий публічний URL card.jpg (для тестів); about.jpg шукається поруч")
    p.add_argument("--about-url", help="URL слайда «Про нас», якщо він не поруч із --image-url")
    p.add_argument("--repo", help="owner/repo (типово GITHUB_REPOSITORY)")
    p.add_argument("--sha", help="коміт із карткою (типово GITHUB_SHA)")
    p.add_argument("--history", default=str(HISTORY_PATH))
    p.add_argument("--api-base", help=argparse.SUPPRESS)  # local mock server only
    p.add_argument("--poll-interval", type=float, default=10, help=argparse.SUPPRESS)
    p.add_argument("--url-retry-pause", type=float, default=15, help=argparse.SUPPRESS)
    p.add_argument("--retry-backoff-scale", type=float, default=1.0, help=argparse.SUPPRESS)
    args = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        return run(args)
    except ScriptError as e:
        print(f"ПОМИЛКА: {mask(str(e))}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
