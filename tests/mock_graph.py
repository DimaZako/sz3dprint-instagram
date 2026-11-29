"""Local fake of graph.instagram.com for publish.py tests. Never talks to the internet.

URL layout: http://127.0.0.1:<port>/<scenario>/... where scenario picks the behaviour:
  ok        normal flow (container IN_PROGRESS once, then FINISHED)
  err5xx    first POST /media answers 500, then OK
  err4xx    POST /media answers 400 (no retry expected)
  staterr   container status ERROR
Images: /img/card.jpg (200 image/jpeg), /img/missing (404), /img/flaky (404 twice, then 200).
Stats:  GET /_stats -> request counters.
"""

import json
import threading
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOKEN = "TEST_TOKEN_abc123"
NEW_TOKEN = "NEW_TOKEN_zzz789"
USER_ID = "17841400000000001"
CARD = Path(__file__).resolve().parent / "validate" / "2026-11-30" / "card.jpg"

stats = Counter()
lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, obj=None, body=None, ctype="application/json"):
        data = body if body is not None else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def count(self, key):
        with lock:
            stats[key] += 1
            return stats[key]

    def route(self, method):
        path = self.path.split("?")[0].strip("/")
        if path == "_stats":
            return self.send(200, dict(stats))
        if path.startswith("img/"):
            name = path[4:]
            n = self.count(f"img:{name}")
            if name in ("card.jpg", "about.jpg") or (name == "flaky" and n > 2):
                return self.send(200, body=CARD.read_bytes(), ctype="image/jpeg")
            return self.send(404, body=b"not found", ctype="text/plain")

        if path == "refresh_access_token":
            from urllib.parse import parse_qs, urlparse
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            self.count("refresh")
            if q.get("grant_type") != "ig_refresh_token" or q.get("access_token") != TOKEN:
                return self.send(400, {"error": {"message": "Invalid OAuth access token", "code": 190}})
            return self.send(200, {"access_token": NEW_TOKEN, "token_type": "bearer", "expires_in": 5184000})

        scenario, _, rest = path.partition("/")
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            return self.send(401, {"error": {"message": "Invalid OAuth access token", "code": 190}})
        body = {}
        if method == "POST":
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")

        if method == "POST" and rest == f"{USER_ID}/media":
            n = self.count(f"{scenario}:media")
            if scenario == "err5xx" and n == 1:
                return self.send(500, {"error": {"message": "Temporary error", "code": 2}})
            if scenario == "err4xx":
                return self.send(400, {"error": {"message": "Invalid parameter", "code": 100,
                                                 "error_subcode": 2207052, "fbtrace_id": "AbC"}})
            if body.get("is_carousel_item") is True:
                if not body.get("image_url") or not body.get("alt_text") or "caption" in body:
                    return self.send(400, {"error": {"message": "bad carousel item", "code": 100}})
                k = self.count(f"{scenario}:child")
                return self.send(200, {"id": f"K{k}"})
            if body.get("media_type") == "CAROUSEL":
                kids = str(body.get("children", "")).split(",")
                if len(kids) != 2 or not all(k.startswith("K") for k in kids) or not body.get("caption"):
                    return self.send(400, {"error": {"message": "bad carousel parent", "code": 100}})
                return self.send(200, {"id": "C1"})
            return self.send(400, {"error": {"message": "expected carousel", "code": 100}})
        if method == "GET" and rest.startswith("K"):
            return self.send(200, {"status_code": "FINISHED", "id": rest})
        if method == "GET" and rest == "C1":
            n = self.count(f"{scenario}:status")
            if scenario == "staterr":
                return self.send(200, {"status_code": "ERROR", "id": "C1"})
            return self.send(200, {"status_code": "IN_PROGRESS" if n == 1 else "FINISHED", "id": "C1"})
        if method == "POST" and rest == f"{USER_ID}/media_publish":
            self.count(f"{scenario}:publish")
            return self.send(200, {"id": "M1"} if body.get("creation_id") == "C1" else {"error": "bad"})
        if method == "GET" and rest == "M1":
            return self.send(200, {"permalink": "https://www.instagram.com/p/TESTPOST/", "id": "M1"})
        return self.send(404, {"error": {"message": f"unknown {method} {rest}", "code": 803}})

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")


def start():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
