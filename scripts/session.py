"""Book storage and spoiler-bounded context shared by chat and browser."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
from contextlib import contextmanager

from ebook import BookError, load_book


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def home():
    root = Path(os.getenv("READING_CIRCLE_HOME", "~/.reading-circle")).expanduser()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return root


def resolve(key=None):
    if not key:
        try:
            key = (home() / "current").read_text().strip()
        except FileNotFoundError:
            raise BookError("请先用 open 打开一本电子书。")
    if not re.fullmatch("[0-9a-f]{20}", key) or not (home() / (key+".db")).is_file():
        raise BookError("找不到这本书，请重新打开原文件。")
    return key


def pieces(line):
    # Limit giant unbroken paragraphs, preferring sentence boundaries.
    while len(line) > 560:
        ends = list(re.finditer(r'[。！？!?；;…]|[.] ', line[:540]))
        cut = ends[-1].end() if ends and ends[-1].end() > 180 else 540
        while cut < len(line) and line[cut] in '」”’』）':
            cut += 1
        yield line[:cut]
        line = line[cut:]
    if line.strip():
        yield line


def open_book(path):
    file = Path(path).expanduser()
    if not file.is_file():
        raise BookError("找不到电子书，请检查路径。")
    digest = hashlib.sha256()
    with file.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    key = digest.hexdigest()[:20]
    target = home() / (key+".db")
    if not target.exists():
        book = load_book(file)
        tmp = target.with_suffix("." + secrets.token_hex(8))
        db = sqlite3.connect(tmp)
        try:
            db.execute("CREATE TABLE text(pos INTEGER PRIMARY KEY, section TEXT, body TEXT, start INTEGER)")
            db.execute("CREATE TABLE session(title TEXT, data TEXT)")
            for section in book["sections"]:
                paragraphs = (part for line in section["paragraphs"] for part in pieces(line))
                db.executemany("INSERT INTO text(section,body,start) VALUES(?,?,?)",
                               ((section["title"], t, i == 0) for i, t in enumerate(paragraphs)))
            db.execute("CREATE INDEX contents ON text(start)")
            state = dict(pos=1, cut=None, cast=[], rooms={}, room=[], pending=None, notice="")
            db.execute("INSERT INTO session VALUES(?,?)", (book["title"], encode(state)))
            db.commit()
        finally:
            db.close()
        tmp.chmod(0o600)
        tmp.replace(target)
    (home() / "current").write_text(key)
    return key


@contextmanager
def session(key=None, *, write=False):
    key = resolve(key)
    db = sqlite3.connect(home() / (key+".db"), timeout=10)
    try:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        book = Session(key, db)
        yield book
        if write:
            db.execute("UPDATE session SET data=?", (encode(book.s),))
            db.commit()
    finally:
        db.close()


def clean(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise BookError(f"请输入 1 到 {limit} 个字。")
    return value.strip()


def name(value):
    result = clean(value, 40)
    if result == "我" or not result.isprintable():
        raise BookError("请给角色取一个明确的名字，‘我’留给读者。")
    return result


class Session:
    def __init__(self, key, db):
        self.key, self.db = key, db
        self.title, data = db.execute("SELECT * FROM session").fetchone()
        self.s = json.loads(data)
        self.total = db.execute("SELECT max(pos) FROM text").fetchone()[0]

    @property
    def pos(self):
        return self.s["pos"]

    @property
    def stamp(self):
        return [self.pos, self.s["cut"] or 999999]

    def idle(self):
        if self.s["pending"]:
            raise BookError("请先等待回复或撤回问题。")

    def move(self, pos, cut=None):
        self.idle()
        if type(pos) is not int or not 1 <= pos <= self.total:
            raise BookError(f"段号应在 1 到 {self.total} 之间。")
        self.s.update(pos=pos, cut=cut, notice="")
        if not set(self.s["room"]).issubset(self.people()):
            self.s["room"] = []

    def locate(self, until):
        # Never print matches from future paragraphs while resolving ambiguity.
        needle = clean(until, 560)
        found = self.db.execute("SELECT pos,body FROM text WHERE instr(body,?)>0 LIMIT 2", (needle,)).fetchall()
        if not found:
            raise BookError("没找到这句，请复制同一段中有辨识度的最后几个字。")
        pos, text = found[0]
        if len(found) > 1 or text.count(needle) > 1:
            raise BookError("这句话有多处，请提供更长的原句或直接指定段号。")
        end = text.index(needle) + len(needle)
        self.move(pos, end if end < len(text) else None)

    def quote(self, pos):
        if type(pos) is not int or not 1 <= pos <= self.pos:
            raise BookError("只能查看已读原文。")
        chapter, text = self.db.execute("SELECT section,body FROM text WHERE pos=?", (pos,)).fetchone()
        if pos == self.pos:
            text = text[:self.s["cut"]]
        return dict(pos=pos, section=chapter, text=text)

    def people(self):
        people = {}
        for card in self.s["cast"]:
            if card["at"] <= self.stamp:
                people[card["name"]] = card["aliases"]
        return people

    def cast(self, cards):
        if not isinstance(cards, dict) or len(cards) > 50:
            raise BookError('请用 {"角色":["别名"]} 格式登记。')
        for who, aliases in cards.items():
            if not isinstance(aliases, list) or len(aliases) > 20:
                raise BookError("别名应为列表。")
            who = name(who)
            aliases = list(dict.fromkeys(name(a) for a in aliases if a != who))
            if self.people().get(who) != aliases:
                self.s["cast"].append(dict(at=self.stamp, name=who, aliases=aliases))

    def room(self, names):
        self.idle()
        if not isinstance(names, list) or not 1 <= len(names) <= 5:
            raise BookError("请邀请 1 到 5 位角色。")
        names = [name(n) for n in names]
        if len(set(names)) != len(names):
            raise BookError("这个人已经在场了。")
        self.cast({n: [] for n in names if n not in self.people()})
        self.s.update(room=names, notice="")

    def thread(self):
        return self.s["rooms"].get(encode(sorted(self.s["room"])), [])

    def history(self):
        return [m for m in self.thread() if m["at"] <= self.stamp]

    def state(self, mode="workbuddy"):
        paras = [self.quote(i) for i in range(max(1, self.pos-8), self.pos+1)]
        # Don't expose future chapter titles, even in the table of contents.
        sections = [dict(pos=p, title=t if p <= self.pos else f"第 {i} 节 · 未读")
                    for i, (p, t) in enumerate(self.db.execute(
                        "SELECT pos,section FROM text WHERE start=1 ORDER BY pos"), 1)]
        messages = self.history()[-120:]
        if self.s["pending"]:
            messages.append(dict(speaker="我", text=self.s["pending"]["text"], refs=[]))
        return dict(book=self.key, title=self.title, pos=self.pos, total=self.total,
                    section=paras[-1]["section"], sections=sections, paragraphs=paras,
                    partial=bool(self.s["cut"]), room=self.s["room"], messages=messages,
                    people=[dict(name=n, aliases=a) for n, a in self.people().items()],
                    pending=bool(self.s["pending"]), mode=mode, notice=self.s["notice"])

    def excerpt(self, keywords):
        hits = set()
        for k in list(dict.fromkeys(keywords))[:20]:
            if not k:
                continue
            # Include both early characterization and recent relevant scenes.
            for order, limit in (("ASC", 2), ("DESC", 4)):
                rows = self.db.execute("SELECT pos FROM text WHERE pos<? AND instr(body,?)>0 "
                                       f"ORDER BY pos {order} LIMIT ?", (self.pos, k, limit))
                hits.update(x[0] for x in rows)
        return sorted(hits)

    def ask(self, text):
        self.idle()
        if not self.s["room"]:
            self.room(["共读者"])
        self.s.update(pending=dict(id=secrets.token_hex(8), text=clean(text, 2000)), notice="")
        return self.context()

    def context(self):
        pending = self.s["pending"]
        if not pending:
            return None
        cast = self.people()
        room = {n: cast[n] for n in self.s["room"]}
        keywords = [*room] + [a for aliases in room.values() for a in aliases]
        # Extract short cues such as an object named by the reader.
        keywords += re.findall(r"[\w·]{2,15}", pending["text"])
        nearby = set(range(max(1, self.pos - 9), self.pos + 1))
        extra = sorted(set(self.excerpt(keywords)) - nearby)
        selected = nearby.union(extra[:6], extra[-10:])
        return dict(id=pending["id"], book=self.key, title=self.title, pos=self.pos,
                    room=room, passages=[self.quote(p) for p in sorted(selected)],
                    history=self.history()[-14:], question=pending["text"])

    def cancel(self):
        self.s.update(pending=None, notice="")

    def reply(self, turn, replies, cards=None):
        pending = self.s["pending"]
        if not pending or turn != pending["id"]:
            raise BookError("此问题已撤回或已回答。")
        if not isinstance(replies, list) or not 1 <= len(replies) <= 8:
            raise BookError("请返回 1 到 8 条发言。")
        messages = [dict(at=self.stamp, speaker="我", text=pending["text"], refs=[])]
        for r in replies:
            if not isinstance(r, dict) or r.get("speaker") not in self.s["room"]:
                raise BookError("发言人不在当前房间。")
            refs = r.get("refs", [])
            if not isinstance(refs, list) or len(refs) > 5:
                raise BookError("每条发言最多引用五段原文。")
            for pos in refs:
                self.quote(pos)
            messages.append(dict(at=self.stamp, speaker=r["speaker"],
                                 text=clean(r.get("text"), 2000), refs=refs))
        if cards:
            self.cast(cards)
        self.s["rooms"].setdefault(encode(sorted(self.s["room"])), []).extend(messages)
        self.cancel()
        return messages[1:]
