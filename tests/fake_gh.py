"""Fake `gh` for refresh_token.py tests: records argv and stdin, never calls GitHub.

Env: FAKE_GH_OUT (file to write JSON with args/stdin), FAKE_GH_EXIT (exit code, default 0).
"""

import json
import os
import sys

with open(os.environ["FAKE_GH_OUT"], "w", encoding="utf-8") as f:
    json.dump({"args": sys.argv[1:], "stdin": sys.stdin.read(), "gh_token_set": bool(os.environ.get("GH_TOKEN"))}, f)
code = int(os.environ.get("FAKE_GH_EXIT", "0"))
if code:
    print("HTTP 403: Resource not accessible by personal access token", file=sys.stderr)
sys.exit(code)
