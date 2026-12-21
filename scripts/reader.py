"""Loopback reader. WorkBuddy handles questions with wait/reply by default."""
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import threading
import time
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener

from session import BookError, encode, home, session

ROOT = Path(__file__).resolve().parent.parent
STATIC = {"/": ("index.html", "text/html"), "/reader.js": ("reader.js", "text/javascript"),
          "/reader.css": ("reader.css", "text/css")}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def api_config():
    url = os.getenv("CIRCLE_ENDPOINT", "")
    model = os.getenv("CIRCLE_MODEL", "")
    parsed = urlsplit(url)
    local = parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "::1")
    if not (local or parsed.scheme == "https") or not parsed.hostname or not model or parsed.username:
        raise BookError("设置 CIRCLE_ENDPOINT（完整 HTTPS 地址或本地 HTTP）与 CIRCLE_MODEL 后再用 --api。")
    return url, model, os.getenv("CIRCLE_API_KEY")


def generate(config, payload):
    url, model, key = config
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    system = (ROOT / "references" / "voices.md").read_text(encoding="utf-8")
    message = {"model": model, "messages": [
        {"role": "system", "content": system},
        {"role": "user", "content": encode(payload)}]}
    req = Request(url, data=encode(message).encode(), headers=headers)
    with build_opener(NoRedirect).open(req, timeout=90) as response:
        result = json.load(response)["choices"][0]["message"]["content"].strip()
    if result.startswith("```"):
        result = result[3:-3].removeprefix("json")
    answer = json.loads(result)
    available = {p["pos"] for p in payload["passages"]}
    if any(n not in available for r in answer["replies"] for n in r.get("refs", [])):
        raise BookError("模型引用了未提供的原文。")
    return answer


def respond(key, config, payload):
    try:
        body = generate(config, payload)
        with session(key, write=True) as b:
            b.reply(payload["id"], body["replies"], body.get("cast"))
    except Exception:
        # Do not reveal provider bodies, file paths or tokens to the page.
        with session(key, write=True) as b:
            if (b.s["pending"] or {}).get("id") == payload["id"]:
                b.s["notice"] = "模型未返回有效回答。请撤回后重试，或检查模型设置。"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, data, kind="application/json", status=200):
        if not isinstance(data, bytes):
            data = encode(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", kind+"; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(data)

    def handle_route(self):
        server = self.server
        host = f"127.0.0.1:{server.server_port}"
        if self.headers.get("Host") != host or self.headers.get("Origin", "http://"+host) != "http://"+host:
            return self.send({"error": "仅限本机。"}, status=403)
        request = urlsplit(self.path)
        route = request.path
        post = self.command == "POST"
        if not post and route in STATIC:
            filename, kind = STATIC[route]
            return self.send((ROOT / "web" / filename).read_bytes(), kind)
        if not hmac.compare_digest(self.headers.get("X-Circle", "").encode(), server.token.encode()):
            return self.send({"error": "请用这次启动的完整链接打开阅读器。"}, status=403)
        server.last_used = time.monotonic()
        payload = None
        if post:
            length = int(self.headers.get("Content-Length", "-1"))
            if not 0 <= length <= 32768 or self.headers.get_content_type() != "application/json":
                raise BookError("请提交有效的提问。")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise BookError("请求格式不正确。")
        with session(server.key, write=post) as b:
            if not post and route == "/quote":
                result = b.quote(int(parse_qs(request.query)["pos"][0]))
            else:
                if post and route == "/move":
                    b.move(body["pos"])
                elif post and route == "/ask":
                    payload = b.ask(body["text"])
                elif post and route == "/cancel":
                    b.cancel()
                elif post and route == "/room":
                    b.room(body["names"])
                elif post or route != "/state":
                    raise BookError("未知操作。")
                result = b.state("api" if server.config else "workbuddy")
        if payload and server.config:
            threading.Thread(target=respond, args=(server.key, server.config, payload), daemon=True).start()
        self.send(result)

    def do_GET(self):
        try:
            self.handle_route()
        except BookError as exc:
            self.send({"error": str(exc)}, status=400)
        except (ValueError, TypeError, KeyError, IndexError):
            self.send({"error": "参数不正确。"}, status=400)
        except (ConnectionError, TimeoutError):
            pass

    do_POST = do_GET


def create(key, config=None):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.token = secrets.token_urlsafe(24)
    server.key = key
    server.config = config
    server.last_used = time.monotonic()
    return server


def run(key, api, ready=None):
    config = api_config() if api else None
    with create(key, config) as server:
        url = f"http://127.0.0.1:{server.server_port}/#{server.token}"
        if ready:
            (home() / ready).write_text(url)
        else:
            print(url, flush=True)
        server.timeout = 5
        while time.monotonic() - server.last_used < 7200:
            server.handle_request()
