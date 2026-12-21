#!/usr/bin/env python3
"""围读 · CLI for the host assistant and the local split reader."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

from session import BookError, clean, encode, home, open_book, resolve, session


def parser():
    root = argparse.ArgumentParser(description="围读 · 从一段原文开始对话")
    root.add_argument("--book", help="前次打开返回的 book ID，默认最近一本")
    actions = root.add_subparsers(dest="action", required=True)
    for action in ("open", "read"):
        view = actions.add_parser(action)
        if action == "open":
            view.add_argument("path")
        locate = view.add_mutually_exclusive_group()
        locate.add_argument("--at", type=int, help="跳到段号")
        locate.add_argument("--until", help="精确停在唯一短句结尾")
        if action == "read":
            locate.add_argument("--next", type=int, help="前进 N 段，负数可后退")
    actions.add_parser("room").add_argument("names", nargs="+")
    actions.add_parser("cast", help="stdin 读取人物别名 JSON")
    actions.add_parser("find").add_argument("words", nargs="+")
    actions.add_parser("quote").add_argument("pos", type=int)
    actions.add_parser("ask", help="stdin 读取纯文本问题")
    actions.add_parser("cancel")
    for verb in ("wait", "reply"):
        cmd = actions.add_parser(verb, help="查看待答问题" if verb == "wait" else "stdin 读取回复 JSON")
        cmd.add_argument("--seconds", type=int, default=0, help="最多等待下一问的秒数")
    serve = actions.add_parser("serve")
    serve.add_argument("--api", action="store_true", help="明确使用配置的模型端点")
    serve.add_argument("--background", action="store_true")
    serve.add_argument("--browse", action="store_true", help="后台模式打开系统浏览器")
    serve.add_argument("--ready", help=argparse.SUPPRESS)
    return root


def launch(key, args):
    from reader import run, api_config
    if args.api:
        api_config()
    if not args.background:
        if args.ready and (not args.ready.isalnum() or len(args.ready) != 24):
            raise BookError("无效的启动参数。")
        return run(key, args.api, args.ready)
    ready = home() / secrets.token_hex(12)
    cmd = [sys.executable, str(Path(__file__).resolve()), "--book", key, "serve", "--ready", ready.name]
    if args.api:
        cmd.append("--api")
    options = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        options["start_new_session"] = True
    proc = subprocess.Popen(cmd, **options)
    for _ in range(100):
        if ready.exists() and ready.stat().st_size:
            url = ready.read_text()
            ready.unlink()
            if args.browse:
                import webbrowser
                webbrowser.open(url)
            return dict(book=key, url=url, pid=proc.pid, mode="api" if args.api else "workbuddy")
        if proc.poll() is not None:
            break
        time.sleep(.1)
    raise BookError("无法启动本地网页，请检查本机端口权限。仍可用对话模式共读。")


def poll(key, seconds):
    end = time.monotonic() + min(300, max(0, seconds))
    while True:
        with session(key) as b:
            if b.s["pending"]:
                return b.context()
        if time.monotonic() >= end:
            return {"pending": False, "book": key}
        time.sleep(.5)


def cli(args):
    action = args.action
    key = open_book(args.path) if action == "open" else resolve(args.book)
    if action == "serve":
        return launch(key, args)
    if action == "wait":
        return poll(key, args.seconds)
    with session(key, write=action not in ("find", "quote")) as b:
        if action in ("open", "read"):
            if args.at is not None:
                b.move(args.at)
            elif args.until:
                b.locate(args.until)
            elif getattr(args, "next", None):
                advance = args.next
                if advance > 0 and b.s["cut"]:
                    advance -= 1  # finish the partial paragraph first
                b.move(min(b.total, max(1, b.pos + advance)))
        elif action == "quote":
            return b.quote(args.pos)
        elif action == "find":
            words = [clean(w, 100) for w in args.words]
            found = b.excerpt(words)
            if any(w in b.quote(b.pos)["text"] for w in words):
                found.append(b.pos)
            return [b.quote(p) for p in found[-14:]]
        elif action == "room":
            b.room(args.names)
        elif action == "cast":
            b.cast(json.load(sys.stdin))
        elif action == "ask":
            return b.ask(sys.stdin.read())
        elif action == "cancel":
            b.cancel()
        elif action == "reply":
            data = json.load(sys.stdin)
            if not isinstance(data, dict):
                raise BookError("请用 JSON 对象回复。")
            result = b.reply(data["id"], data["replies"], data.get("cast"))
            if not args.seconds:
                return result
        if action != "reply":
            state = b.state()
            state.pop("sections")
            state["messages"] = state["messages"][-10:]
            return state
    # Commit the last answer before waiting for another one.
    return poll(key, args.seconds)


if __name__ == "__main__":
    try:
        result = cli(parser().parse_args())
        if result is not None:
            print(encode(result))
    except (BookError, OSError, ValueError, KeyError) as exc:
        print(encode({"error": str(exc)}), file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        pass
