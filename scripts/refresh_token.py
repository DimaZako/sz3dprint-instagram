"""Refresh the long-lived Instagram token and store it as the repo secret IG_ACCESS_TOKEN.

Usage (GitHub Actions): python scripts/refresh_token.py
Env: IG_ACCESS_TOKEN (current token), GH_TOKEN (PAT allowed to write repo secrets),
     GITHUB_REPOSITORY (owner/repo).

GET https://graph.instagram.com/refresh_access_token?grant_type=ig_refresh_token&access_token=...
The new token is masked with ::add-mask:: before anything else is printed and is
passed to `gh secret set` via stdin, never as a command-line argument.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from urllib.parse import urlparse

import requests

API_BASE = "https://graph.instagram.com"
TIMEOUT = 30
ATTEMPTS = 3


class TokenError(Exception):
    pass


def mask(text: str, secrets: list[str]) -> str:
    for s in secrets:
        if s:
            text = text.replace(s, "***")
    return text


def refresh(base: str, token: str) -> tuple[str, int]:
    url = f"{base.rstrip('/')}/refresh_access_token"
    params = {"grant_type": "ig_refresh_token", "access_token": token}
    last = ""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            r = requests.get(url, params=params, timeout=TIMEOUT)
        except requests.RequestException as e:
            last = f"мережева помилка: {type(e).__name__}"  # no message: it may contain the URL with the token
            continue
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code == 200 and data.get("access_token"):
            return data["access_token"], int(data.get("expires_in", 0))
        err = data.get("error", {}) if isinstance(data, dict) else {}
        last = f"HTTP {r.status_code}: {err.get('message', 'без опису')}"
        if r.status_code < 500:
            break  # 4xx: retrying will not help (expired token, too fresh, wrong token)
    raise TokenError(f"Не вдалося оновити токен ({last}). Якщо токен прострочено, отримайте новий вручну.")


def save_secret(new_token: str, repo: str, gh_cmd: list[str]) -> None:
    r = subprocess.run([*gh_cmd, "secret", "set", "IG_ACCESS_TOKEN", "--repo", repo],
                       input=new_token, text=True, capture_output=True)
    if r.returncode != 0:
        raise TokenError(f"gh secret set завершився з кодом {r.returncode}: {r.stderr.strip()[:300]}")


def main() -> int:
    p = argparse.ArgumentParser(description="Оновлення токена Instagram.")
    p.add_argument("--api-base", help=argparse.SUPPRESS)   # local mock server only
    p.add_argument("--gh-script", help=argparse.SUPPRESS)  # fake gh for tests (python script)
    args = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

    token = os.environ.get("IG_ACCESS_TOKEN", "")
    secrets = [token]
    try:
        if not token:
            raise TokenError("Немає IG_ACCESS_TOKEN у змінних середовища.")
        repo = os.environ.get("GITHUB_REPOSITORY", "")
        if not repo:
            raise TokenError("Немає GITHUB_REPOSITORY (owner/repo).")
        if not os.environ.get("GH_TOKEN"):
            raise TokenError("Немає GH_TOKEN: потрібен secrets.GH_PAT_SECRETS з правом запису секретів.")
        base = args.api_base or API_BASE
        if args.api_base and urlparse(args.api_base).hostname not in ("127.0.0.1", "localhost"):
            raise TokenError("--api-base дозволено лише для localhost.")

        new_token, expires_in = refresh(base, token)
        secrets.append(new_token)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::add-mask::{new_token}", flush=True)  # hide it in all further log lines

        gh_cmd = [sys.executable, args.gh_script] if args.gh_script else ["gh"]
        save_secret(new_token, repo, gh_cmd)
        days = expires_in // 86400
        print(f"Токен оновлено і збережено в секреті IG_ACCESS_TOKEN ({repo}). Діє ще приблизно {days} дн.")
        return 0
    except TokenError as e:
        print(f"ПОМИЛКА: {mask(str(e), secrets)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
