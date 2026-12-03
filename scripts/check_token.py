"""Weekly check that the Instagram token still works (read-only, publishes nothing).

Usage (GitHub Actions): python scripts/check_token.py
Env: IG_ACCESS_TOKEN, IG_USER_ID.

The app uses Instagram API with Unified login: a System User token that never
expires (checked in Meta's Access Token Debugger). It can still stop working if
it is revoked, the app loses access or permissions change, so we ask
GET https://graph.facebook.com/<version>/<IG_USER_ID>?fields=id,username
and fail (exit 1) if the answer is not our account. The token goes in the
Authorization header and is never printed.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history import ScriptError, load_settings  # noqa: E402

TIMEOUT = 30
ATTEMPTS = 3


def mask(text: str, secrets: list[str]) -> str:
    for s in secrets:
        if s:
            text = text.replace(s, "***")
    return text


def check(base: str, token: str, user_id: str, pause: float) -> str:
    url = f"{base.rstrip('/')}/{user_id}"
    last = ""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            r = requests.get(url, params={"fields": "id,username"},
                             headers={"Authorization": f"Bearer {token}"}, timeout=TIMEOUT)
        except requests.RequestException as e:
            last = f"мережева помилка: {type(e).__name__}"
        else:
            try:
                data = r.json()
            except ValueError:
                data = {}
            if r.status_code == 200:
                if str(data.get("id")) != user_id:
                    raise ScriptError("Instagram повернув інший акаунт, ніж IG_USER_ID. Перевірте секрети.")
                return data.get("username", "")
            err = data.get("error", {}) if isinstance(data, dict) else {}
            last = f"HTTP {r.status_code}: {err.get('message', 'без опису')} (code={err.get('code')})"
            if r.status_code < 500:
                break  # 4xx: token revoked/invalid or no permission; retrying will not help
        if attempt < ATTEMPTS:
            time.sleep(pause)
    raise ScriptError(f"Маркер Instagram не працює ({last}). Згенеруйте новий у панелі Meta "
                      "(Instagram API → Unified login → «Сгенерировать маркер») і оновіть секрет IG_ACCESS_TOKEN.")


def main() -> int:
    p = argparse.ArgumentParser(description="Перевірка маркера Instagram.")
    p.add_argument("--api-base", help=argparse.SUPPRESS)  # local mock server only
    p.add_argument("--retry-pause", type=float, default=10, help=argparse.SUPPRESS)
    args = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    token = os.environ.get("IG_ACCESS_TOKEN", "")
    user_id = os.environ.get("IG_USER_ID", "")
    secrets = [token, user_id]
    try:
        if not token or not user_id:
            raise ScriptError("Немає IG_ACCESS_TOKEN або IG_USER_ID у змінних середовища.")
        ig = load_settings()["instagram"]
        base = args.api_base or f"https://{ig['api_host']}/{ig['graph_api_version']}"
        if args.api_base and urlparse(args.api_base).hostname not in ("127.0.0.1", "localhost"):
            raise ScriptError("--api-base дозволено лише для localhost.")
        username = check(base, token, user_id, args.retry_pause)
        print(f"Маркер працює: акаунт @{username}.")
        return 0
    except ScriptError as e:
        print(f"ПОМИЛКА: {mask(str(e), secrets)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
