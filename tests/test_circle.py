import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from session import BookError, encode, open_book, session
from reader import create, respond, generate, api_config


class CircleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        patch = mock.patch.dict(os.environ, READING_CIRCLE_HOME=str(self.root / "data"))
        patch.start()
        self.addCleanup(patch.stop)
        self.file = self.root / "A.md"
        self.file.write_text("# 渡口\n阿满在岸边。\n父亲拾起钥匙。他离开了。\n# 揭晓\n另一人出现。\n", encoding="utf8")
        self.key = open_book(self.file)

    def test_until_boundary_and_rewind(self):
        with session(write=True) as b:
            b.move(3)
            b.room(["另一人"])
            q = b.ask("后来怎样")
            b.reply(q["id"], [{"speaker": "另一人", "text": "保密", "refs": [3]}])
            b.locate("拾起钥匙。")
            self.assertEqual(b.quote(2)["text"], "父亲拾起钥匙。")
            with self.assertRaises(BookError):
                b.quote(3)
            b.room(["阿满"])
            q = b.ask("钥匙呢")
            for word in ["揭晓", "另一人", "保密", "离开了", "后来怎样"]:
                self.assertNotIn(word, encode([q, b.state()]))
            with self.assertRaises(BookError):
                b.reply(q["id"], [{"speaker": "阿满", "text": "猜想", "refs": [3]}])
            b.cancel()
            self.assertFalse(b.state()["messages"])
            b.move(3)
            b.room(["另一人"])
            self.assertEqual(b.history()[-1]["text"], "保密")

    def test_book_and_room_isolation(self):
        with session(write=True) as b:
            b.move(2)
            b.room(["阿满"])
            q = b.ask("你有秘密吗")
            b.reply(q["id"], [{"speaker": "阿满", "text": "嘘", "refs": [1]}])
            b.room(["阿满", "父亲"])
            self.assertNotIn("秘密", encode(b.ask("为什么")))
            b.cancel()
            b.room(["阿满"])
            self.assertEqual(b.history()[-1]["text"], "嘘")
        other = self.root / "B.txt"
        other.write_text("无关书籍", encoding="utf8")
        open_book(other)
        with session() as b:
            self.assertEqual(b.pos, 1)
            self.assertFalse(b.people())
        open_book(self.file)
        with session() as b:
            self.assertEqual(b.pos, 2)
            self.assertEqual(b.history()[-1]["text"], "嘘")

    def test_stale_reply_and_pending(self):
        with session(write=True) as b:
            old = b.ask("A")
            with self.assertRaises(BookError):
                b.move(2)
            b.cancel()
            latest = b.ask("B")
            with self.assertRaises(BookError):
                b.reply(old["id"], [{"speaker": "共读者", "text": "wrong"}])
            with self.assertRaises(BookError):
                b.reply(latest["id"], [{"speaker": "陌生人", "text": "wrong"}])
            self.assertEqual(b.context()["question"], "B")

    def test_local_reader_bridge(self):
        server = create(self.key)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)

        def call(path, body=None, token=server.token):
            request = Request(f"http://127.0.0.1:{server.server_port}"+path,
                              data=encode(body).encode() if body is not None else None,
                              headers={"Content-Type": "application/json", "X-Circle": token})
            with urlopen(request, timeout=3) as response:
                return json.load(response)
        with self.assertRaises(HTTPError) as exc:
            call("/state", token="wrong")
        self.assertEqual(exc.exception.code, 403)
        self.assertEqual(call("/state")["mode"], "workbuddy")
        with self.assertRaises(HTTPError):
            call("/quote?pos=2")
        call("/move", {"pos": 2})
        call("/room", {"names": ["阿满", "父亲"]})
        self.assertTrue(call("/ask", {"text": "怎么回事"})["pending"])
        with session(write=True) as b:
            q = b.context()
            self.assertEqual(q["question"], "怎么回事")
            b.reply(q["id"], [{"speaker": "父亲", "text": "你也在啊", "refs": [1]},
                              {"speaker": "阿满", "text": "是的"}])
        self.assertEqual(len(call("/state")["messages"]), 3)
        self.assertEqual(call("/quote?pos=2")["text"], "父亲拾起钥匙。他离开了。")
        self.assertFalse(call("/room", {"names": ["阿满"]})["messages"])

    def test_api_response_is_bounded(self):
        with session(write=True) as b:
            q = b.ask("她在哪")
        with mock.patch.dict(os.environ, CIRCLE_ENDPOINT="http://external.invalid", CIRCLE_MODEL="test"):
            with self.assertRaises(BookError):
                api_config()
        import io
        def result(n):
            answer = {"replies": [{"speaker": "共读者", "text": "岸边", "refs": [n]}]}
            return io.BytesIO(encode({"choices": [{"message": {"content": encode(answer)}}]}).encode())
        with mock.patch("reader.build_opener") as opener:
            config = ("https://example.invalid/test", "test", None)
            opener.return_value.open.return_value = result(2)
            with self.assertRaises(BookError):
                generate(config, q)
            opener.return_value.open.return_value = result(1)
            respond(self.key, config, q)
            prompt = json.loads(opener.return_value.open.call_args[0][0].data)["messages"][-1]["content"]
            self.assertNotIn("揭晓", prompt)
            self.assertNotIn("另一人出现", prompt)
        with session() as b:
            self.assertEqual(b.history()[-1]["text"], "岸边")
