"""Client feedback: isolation, what each side sees, statuses, limits, files, CSV. Run: python3 -m unittest discover tests"""
import csv
import io
import json
import re
import threading
import unittest

from tests.helpers import CLIENTS, Dashboard, load_tool

FB = load_tool("feedback")
SCRIPT = "</script><script>alert(1)</script><img src=x onerror=alert(2)>\"'`${1}"
NOTE = "INTERNAL-NOTE-7731"
CARD = {"scope": "card", "tab": "overview", "tab_title": "نظرة عامة", "card": "overview:قمع الطلبات", "card_title": "قمع الطلبات"}


def new(**kw):
    return {"type": "improve", "place": {"scope": "all"}, "title": "عنوان", "details": "تفاصيل", "sender": "", "filters": "", **kw}


class Base(unittest.TestCase):
    """A fresh dashboard per class; every test sends its own items."""

    @classmethod
    def setUpClass(cls):
        cls.d = Dashboard()
        cls.addClassCleanup(cls.d.close)
        cls.d.start()
        cls.admin = cls.d.ready_admin()
        cls.a = cls.d.ready_client("aaa", cls.admin)
        cls.b = cls.d.ready_client("bbb", cls.admin)

    def file(self, cid="aaa"):
        return self.d.state / "feedback" / f"{cid}.json"

    def client(self, path="", body=None, cid="aaa", s=None, code=200):
        r = self.d.post(f"/{cid}/api/feedback{path}", body, s or getattr(self, cid[0]))
        self.assertEqual(r.status, code, r.text)
        return r.json()

    def adm(self, path, body=None, code=200):
        r = self.d.post(f"/api/admin/feedback/{path}", body, self.admin)
        self.assertEqual(r.status, code, r.text)
        return r.json()

    def send(self, cid="aaa", **kw):
        return self.client("", new(**kw), cid)["item"]

    def reset(self):
        """Empties the stored files: the hourly limit counts what is in them."""
        for f in (self.d.state / "feedback").glob("*.json"):
            f.unlink()


class Access(Base):
    def setUp(self):
        self.reset()

    def test_each_client_reaches_its_own_items_only(self):
        self.send("bbb", title="other one")
        secret = self.send("bbb", title="BETA-TITLE", details="BETA-DETAILS")
        mine = self.send(title="mine")
        self.assertEqual((mine["id"], secret["id"]), (1, 2))
        self.assertNotIn("BETA", json.dumps(self.client("/list")))
        for n in ("2", "bbb-2", "../bbb", "0", "-1", "1.0", "%32"):  # numbers that exist only for the other client, or for no one
            for act in ("open", "reply"):
                r = self.d.post(f"/aaa/api/feedback/{n}/{act}", {"text": "x"}, self.a)
                self.assertEqual(r.status, 404, (n, act))
                self.assertNotIn("BETA", r.text)
        before = self.file("bbb").read_bytes()
        t = self.a["ataa_client"]
        for who, s in {"none": None, "client A": self.a, "A as admin": {"ataa_admin": t}, "admin": self.admin}.items():
            for path in ("", "/list", "/2/open", "/2/reply"):
                r = self.d.post(f"/bbb/api/feedback{path}", new(text="x"), s)
                self.assertEqual(r.status, 401, (who, path))
                self.assertNotIn("BETA", r.text)
        self.assertEqual(self.file("bbb").read_bytes(), before)

    def test_client_named_in_the_body_is_ignored(self):
        r = self.client("", {**new(), "client": "bbb", "id": 9, "status": "done", "priority": "high", "thread": [1]})["item"]
        self.assertEqual((r["id"], r["status"], r["thread"]), (1, "new", []))
        self.assertFalse(self.file("bbb").exists())

    def test_admin_routes_need_the_admin(self):
        self.send(title="ALPHA-TITLE")
        t = self.a["ataa_client"]
        for who, s in {"none": None, "client": self.a, "client as admin": {"ataa_admin": t}}.items():
            for path in ("list", "csv", "aaa/1/open", "aaa/1/note", "aaa/1/close"):
                r = self.d.post(f"/api/admin/feedback/{path}", {"text": "x", "outcome": "done"}, s)
                self.assertEqual(r.status, 401, (who, path))
                self.assertNotIn("ALPHA", r.text)
            self.assertEqual(self.d.get("/admin/feedback", s).location, "/admin")
        self.adm("zzz/1/open", code=404)
        self.adm("aaa/7/open", code=404)
        self.adm("aaa/1/nothing", {}, code=404)
        self.adm("aaa/1", {}, code=404)

    def test_pages(self):
        self.assertEqual(self.d.get("/aaa/feedback").location, "/aaa/login")
        self.assertEqual(self.d.get("/bbb/feedback", self.a).location, "/bbb/login")
        self.assertEqual(self.d.get("/aaa/feedback", self.admin).location, "/admin/feedback?client=aaa")
        page = self.d.get("/aaa/feedback", self.a)
        self.assertEqual(page.status, 200)
        cfg = re.search(r"window\.PORTAL=(\{.*?\});</script>", page.text).group(1)
        self.assertNotIn("priorit", cfg)
        self.assertIn("priorities", self.d.get("/admin/feedback", self.admin).text)

    def test_other_sites_cannot_post(self):
        for path, s in (("/aaa/api/feedback", self.a), ("/api/admin/feedback/list", self.admin)):
            self.assertEqual(self.d.post(path, new(), s, Origin="https://evil.example").status, 403)
        self.assertFalse(self.file().exists())

    def test_oversized_and_malformed_bodies(self):
        for body in (b"x" * 20001, b"{cut", b"[]", b"\xff"):
            self.assertEqual(self.d.post("/aaa/api/feedback", body, self.a).status, 400)
        self.assertFalse(self.file().exists())


class Accounts(Base):
    def test_password_change_comes_first(self):
        s = self.d.client_login("aaa") or self.a
        self.d.post("/api/admin/clients/aaa/password", {"password": "Alpha-temporary-9"}, self.admin)
        s = self.d.client_login("aaa", "Alpha-temporary-9")
        self.assertEqual(self.d.get("/aaa/feedback", s).location, "/aaa/password")
        for path in ("", "/list", "/1/open"):
            self.assertEqual(self.d.post(f"/aaa/api/feedback{path}", new(), s).status, 403)
        self.assertFalse(self.file().exists())

    def test_disabled_client_is_blocked_and_the_admin_still_reads(self):
        self.send("bbb", title="kept")
        self.d.post("/api/admin/clients/bbb", {"disabled": True}, self.admin)
        for path in ("", "/list", "/1/open", "/1/reply"):
            self.assertEqual(self.d.post(f"/bbb/api/feedback{path}", new(text="x"), self.b).status, 404)
        self.assertEqual(self.d.get("/bbb/feedback", self.b).status, 403)
        self.assertEqual(self.adm("bbb/1/open")["item"]["title"], "kept")


class TemporaryAdmin(unittest.TestCase):
    def test_admin_password_change_comes_first(self):
        d = Dashboard()
        self.addCleanup(d.close)
        d.start()
        s = d.admin_login(d.init_admin())
        self.assertEqual(d.get("/admin/feedback", s).location, "/admin")
        self.assertEqual(d.post("/api/admin/feedback/list", {}, s).status, 403)


class Privacy(Base):
    def test_internal_data_never_reaches_the_client(self):
        self.send(place=CARD)
        self.adm("aaa/1/explain", {"text": "public words"})
        seen = self.client("/list")["items"]
        file = self.file()
        book = json.loads(file.read_text())
        book["items"][0]["thread"][0]["at"] = book["items"][0]["updated_at"] = "2026-01-01T00:00:00Z"  # so that a leak through the time would show
        file.write_text(json.dumps(book))
        seen = self.client("/list")
        self.adm("aaa/1/note", {"text": NOTE})
        self.adm("aaa/1/priority", {"priority": "high"})
        self.assertEqual(self.client("/list"), seen, "nothing on the client's list may change")
        self.assertEqual(self.client("/1/open")["item"]["messages"], 1)
        replies = [self.d.post("/aaa/api/feedback/list", {}, self.a), self.d.post("/aaa/api/feedback/1/open", {}, self.a),
                   self.d.post("/aaa/api/feedback/1/reply", {"text": "ok"}, self.a), self.d.post("/aaa/api/feedback", new(), self.a),
                   self.d.get("/aaa/report", self.a), self.d.post("/aaa/api/status", {}, self.a)]
        for r in replies:
            self.assertEqual(r.status, 200)
            for word in (NOTE, "admin@example.test", "admin_read", "client_read"):
                self.assertNotIn(word, r.raw)
        for r in replies[:4]:
            self.assertNotIn("priority", r.raw)
            self.assertNotIn('"note"', r.raw)
        for e in replies[1].json()["item"]["thread"]:
            self.assertEqual(set(e), {"at", "by", "who", "kind", "text", "from", "to"})
        admin = self.adm("aaa/1/open")["item"]
        self.assertEqual(admin["priority"], "high")
        self.assertIn(NOTE, json.dumps(admin))
        self.assertEqual([(e["kind"], e["who"]) for e in admin["thread"]],
                         [("explain", "admin@example.test"), ("note", "admin@example.test"), ("priority", "admin@example.test"), ("reply", "")])


class Flow(Base):
    def setUp(self):
        self.reset()

    def at(self, status):
        """An item brought to a status by the routes themselves."""
        n = self.send()["id"]
        for act, body in {"new": [], "review": [("status", {"status": "review"})], "waiting": [("question", {"text": "?"})],
                          "progress": [("status", {"status": "progress"})], "done": [("close", {"outcome": "done"})],
                          "rejected": [("close", {"outcome": "rejected", "text": "no"})]}[status]:
            self.adm(f"aaa/{n}/{act}", body)
        return n

    def test_every_transition(self):
        actions = {
            "question": ("question", {"text": "?"}), "explain": ("explain", {"text": "."}), "note": ("note", {"text": "."}),
            "to review": ("status", {"status": "review"}), "to progress": ("status", {"status": "progress"}),
            "to waiting": ("status", {"status": "waiting"}), "to new": ("status", {"status": "new"}), "to done": ("status", {"status": "done"}),
            "close done": ("close", {"outcome": "done"}), "close rejected": ("close", {"outcome": "rejected", "text": "why"}),
            "close other": ("close", {"outcome": "review", "text": "x"}), "reopen": ("reopen", {}), "reply": ("reply", {"text": "."})}
        # the status after each action, or the refusal code
        open_ = {"question": "waiting", "explain": None, "note": None, "to review": "review", "to progress": "progress", "to waiting": 400, "to new": 400,
                 "to done": 400, "close done": "done", "close rejected": "rejected", "close other": 400, "reopen": 409, "reply": None}
        shut = {k: 409 for k in actions} | {"note": None, "reopen": "review"}
        table = {"new": open_, "review": {**open_, "to review": 409}, "waiting": {**open_, "reply": "review"},
                 "progress": {**open_, "to progress": 409}, "done": shut, "rejected": shut}
        self.assertEqual(set(table), set(FB.STATUSES))
        for start, row in table.items():
            for name, want in row.items():
                if len(json.loads(self.file().read_text())["items"] if self.file().exists() else []) >= FB.PER_HOUR:
                    self.reset()
                n = self.at(start)
                act, body = actions[name]
                with self.subTest(start=start, action=name):
                    path = (f"/aaa/api/feedback/{n}/reply", self.a) if act == "reply" else (f"/api/admin/feedback/aaa/{n}/{act}", self.admin)
                    before = self.file().read_bytes()
                    r = self.d.post(path[0], body, path[1])
                    if isinstance(want, int):
                        self.assertEqual(r.status, want, r.text)
                        self.assertEqual(self.file().read_bytes(), before)
                    else:
                        self.assertEqual(r.status, 200, r.text)
                        self.assertEqual(r.json()["item"]["status"], want or start)

    def test_full_cycle_and_its_record(self):
        self.send(sender="سارة")
        self.adm("aaa/1/question", {"text": "أي شهر؟"})
        self.assertEqual(self.client("/list")["unread"], 1)
        got = self.client("/1/open")
        self.assertEqual((got["unread"], got["item"]["status"]), (0, "waiting"))
        self.client("/1/reply", {"text": "محرم", "sender": "سارة"})
        self.assertTrue(self.adm("list")["items"][0]["unread"])
        self.assertFalse(self.adm("aaa/1/open")["item"]["unread"])
        self.adm("aaa/1/status", {"status": "progress"})
        self.assertEqual(self.client("/list")["unread"], 0, "a status change alone is not a message")
        self.adm("aaa/1/close", {"outcome": "done", "text": "تم"})
        self.assertEqual(self.client("/list")["unread"], 1)
        t = self.client("/1/open")["item"]["thread"]
        self.assertEqual([(e["by"], e["who"], e["kind"], e["from"], e["to"]) for e in t], [
            ("admin", "", "question", "new", "waiting"), ("client", "سارة", "reply", "waiting", "review"),
            ("admin", "", "status", "review", "progress"), ("admin", "", "close", "progress", "done")])
        self.assertTrue(all(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", e["at"]) for e in t))

    def test_required_messages(self):
        n = self.send()["id"]
        for act, body in (("close", {"outcome": "rejected"}), ("close", {"outcome": "rejected", "text": " \n\u200b"}), ("question", {}),
                          ("explain", {"text": ""}), ("note", {"text": None}), ("priority", {"priority": "x"}), ("priority", {"priority": []}),
                          ("status", {"status": ["review"]}), ("close", {"outcome": {}})):
            self.adm(f"aaa/{n}/{act}", body, 400)
        self.client(f"/{n}/reply", {"text": "  "}, code=400)
        self.assertEqual(self.adm("aaa/1/open")["item"]["thread"], [])

    def test_counts_on_the_admin_page(self):
        self.send()
        self.send("bbb")
        self.adm("bbb/1/question", {"text": "?"})
        self.client("/1/reply", {"text": "x"}, "bbb")
        r = self.d.get("/admin/clients", self.admin).json()
        self.assertEqual(r["feedback"], {"new": 1, "replies": 1, "broken": 0})


class Input(Base):
    def setUp(self):
        self.reset()

    def test_script_text_in_every_field(self):
        place = {**CARD, "tab_title": SCRIPT[:80], "card": SCRIPT, "card_title": SCRIPT}
        self.send(title=SCRIPT, details=SCRIPT, sender=SCRIPT, filters=SCRIPT, place=place)
        self.adm("aaa/1/question", {"text": SCRIPT})
        self.client("/1/reply", {"text": SCRIPT, "sender": SCRIPT})
        it = self.adm("aaa/1/open")["item"]
        self.assertEqual([it["title"], it["details"], it["sender"], it["filters"], it["place"]["card"], it["thread"][1]["who"]], [SCRIPT] * 6)
        for path, s in (("/aaa/feedback", self.a), ("/aaa/report", self.a), ("/admin/feedback", self.admin), ("/admin", self.admin)):
            self.assertNotIn("alert(1)", self.d.get(path, s).text, "stored text is never written into a page")
        for path, s in (("/aaa/api/feedback/1/open", self.a), ("/api/admin/feedback/list", self.admin)):
            r = self.d.post(path, {}, s)
            self.assertTrue(r.header("Content-Type").startswith("application/json"))
            self.assertEqual(r.header("X-Content-Type-Options"), "nosniff")

    def test_bad_fields(self):
        for bad in ({"type": "x"}, {"type": ["bug"]}, {"type": None}, {"title": ""}, {"title": " \u200f\u200b "}, {"title": 5}, {"details": ""}, {"place": None},
                    {"place": {"scope": "tab"}}, {"place": {"scope": "tab", "tab": "../x", "tab_title": "x"}}, {"place": {"scope": ["all"]}},
                    {"place": {"scope": "tab", "tab": '"><b', "tab_title": "x"}}, {"place": {**CARD, "card": ""}}, {"place": {**CARD, "card_title": None}},
                    {"title": "x" * 151}, {"details": "x" * 4001}, {"sender": "x" * 81}, {"filters": "x" * 1001}, {"place": {**CARD, "card": "x" * 201}}):
            with self.subTest(bad=str(bad)[:60]):
                self.assertTrue(self.client("", new(**bad), code=400)["field"])
        self.assertFalse(self.file().exists())
        longest = new(title="ع" * 150, details="ع" * 4000, sender="ع" * 80, filters="ع" * 1000)
        self.client("", json.dumps(longest, ensure_ascii=False).encode())  # as a browser sends it
        self.client("/1/reply", {"text": "x" * 2001}, code=400)
        self.adm("aaa/1/explain", {"text": "x" * 2001}, 400)

    def test_filters_kept_for_the_preview(self):
        state = {"reg": ["r1", "منطقة"], "from": "2026-01-01", "out": True}
        self.assertNotIn("filter_state", self.send(filters="المنطقة: الرياض", filter_state=state), "the client has no use for it")
        self.assertEqual(self.adm("aaa/1/open")["item"]["filter_state"], state)
        self.assertNotIn("filter_state", self.adm("list")["items"][0])
        self.send(filters="", filter_state=state)  # the client removed the filters
        self.assertIsNone(self.adm("aaa/2/open")["item"]["filter_state"])
        for n, bad in enumerate(([], "x", {}, {"A": "x"}, {"a": 5}, {"a": [1]}, {"a": [["x"]]}, {"a": {"b": "c"}}, {"a": "x" * 201},
                                 {"a": ["x" * 200] * 25}, {"a": "\ud800"}, {"a": ["\udfff"]}, {"a" * i: "x" for i in range(1, 40)}), 3):
            with self.subTest(bad=str(bad)[:40]):
                self.assertEqual(self.send(filters="نص", filter_state=bad)["id"], n)
                it = self.adm(f"aaa/{n}/open")["item"]
                self.assertEqual((it["filters"], it["filter_state"]), ("نص", None))
        self.assertEqual(self.client("/list")["items"][0]["id"], n, "the file is still valid")

    def test_preview_page_is_the_administrators(self):
        both = {**self.a, **self.admin}
        viewer = lambda path, s: json.loads(self.d.get(path, s).text.split("window.ATAA_CLIENT=", 1)[1].split(";</script>", 1)[0])["viewer"]
        self.assertEqual([viewer("/aaa/report", both), viewer("/aaa/report?fb=1", both), viewer("/aaa/report?fb=1", self.a)], ["client", "admin", "client"])

    def test_unstorable_characters(self):
        it = self.send(title="a\ud800b\x00c\u202ed\ne", details="1\r\n2\x07\udfff", place=CARD)
        self.assertEqual((it["title"], it["details"]), ("abcd e", "1\n2"))
        self.assertEqual(self.client("/list")["items"][0]["title"], "abcd e")

    def test_hourly_limit_and_caps(self):
        for _ in range(FB.PER_HOUR):
            self.send()
        self.client("", new(), code=429)
        self.send("bbb")  # another client is not affected
        for _ in range(FB.REPLIES_HOUR):
            self.client("/1/reply", {"text": "x"})
        self.client("/2/reply", {"text": "x"}, code=429)
        book = json.loads(self.file().read_text())
        for i in book["items"]:
            i["created_at"] = "2026-01-01T00:00:00Z"
            for e in i["thread"]:
                e["at"] = "2026-01-01T00:00:00Z"
        self.file().write_text(json.dumps(book))
        self.client("/2/reply", {"text": "x"})
        self.send()
        i0 = book["items"][0]
        i0["thread"] = [{**i0["thread"][0], "id": n + 1} for n in range(FB.MAX_THREAD)]
        book["items"] = [{**i0, "id": n + 1} for n in range(FB.MAX_ITEMS)]
        book["seq"] = FB.MAX_ITEMS
        self.file().write_text(json.dumps(book))
        self.client("", new(), code=409)
        self.client("/1/reply", {"text": "x"}, code=409)
        self.adm("aaa/1/close", {"outcome": "done"})  # the administrator is never locked out
        for i in book["items"]:
            i["thread"] = []
        book["items"] = book["items"][:3]
        book["items"][0]["details"] = "x" * FB.MAX_BYTES
        self.file().write_text(json.dumps(book))
        self.client("", new(), code=409)
        self.adm("aaa/2/close", {"outcome": "done"})


class Files(Base):
    def setUp(self):
        self.reset()

    def test_simultaneous_writes_lose_nothing(self):
        codes, n = [], 24
        def go(i):
            codes.append(self.d.post("/aaa/api/feedback", new(title=f"t{i}"), self.a).status)
        def run(ts):
            [t.start() for t in ts]
            [t.join() for t in ts]
        run([threading.Thread(target=go, args=(i,)) for i in range(n)])
        items = self.client("/list")["items"]
        self.assertEqual(codes, [200] * n)
        self.assertEqual(sorted(i["title"] for i in items), sorted(f"t{i}" for i in range(n)))
        self.assertEqual(sorted(i["id"] for i in items), list(range(1, n + 1)))
        run([threading.Thread(target=self.client, args=("/1/reply", {"text": f"c{i}"})) for i in range(12)]
            + [threading.Thread(target=self.adm, args=("aaa/1/explain", {"text": f"a{i}"})) for i in range(12)])
        t = self.adm("aaa/1/open")["item"]["thread"]
        self.assertEqual(sorted(e["text"] for e in t), sorted([f"c{i}" for i in range(12)] + [f"a{i}" for i in range(12)]))
        self.assertEqual([e["id"] for e in t], list(range(1, 25)))

    def test_unreadable_file_is_never_replaced(self):
        self.send(title="good")
        self.send("bbb", title="BETA-FINE")
        good = self.file().read_bytes()
        no_status = json.loads(good)
        del no_status["items"][0]["status"]
        odd = json.loads(good)
        odd["items"][0]["type"] = ["bug"]
        for bad in (b"", b"{cut", b"null", b"[]", b"{}", b"\xff\xfe", good[:-20], json.dumps(no_status).encode(), json.dumps(odd).encode()):
            self.file().write_bytes(bad)
            with self.subTest(content=bad[:20]):
                for path in ("", "/list", "/1/open", "/1/reply"):
                    r = self.d.post(f"/aaa/api/feedback{path}", new(text="x"), self.a)
                    self.assertEqual(r.status, 503)
                    self.assertNotIn(str(self.d.state), r.raw)
                for act in ("open", "note", "close"):
                    self.adm(f"aaa/1/{act}", {"text": "x", "outcome": "done"}, 503)
                self.assertEqual(self.file().read_bytes(), bad)
                r = self.adm("list")  # the others stay readable, and the page says whose file is not
                self.assertEqual(([i["title"] for i in r["items"]], r["broken"]), (["BETA-FINE"], [CLIENTS["aaa"]["name"]]))
                self.assertEqual(self.d.get("/admin/clients", self.admin).json()["feedback"]["broken"], 1)
                self.assertEqual(self.d.get("/aaa/report", self.a).status, 200)
        self.file().write_bytes(good)
        self.assertEqual(self.client("/1/open")["item"]["title"], "good")
        self.assertIn("ERROR feedback file unreadable", self.d.log())

    def test_file_is_private(self):
        self.send()
        self.assertEqual((self.file().stat().st_mode & 0o777, self.file().parent.stat().st_mode & 0o777), (0o600, 0o700))

    def test_backup_includes_it(self):
        self.send(title="in the backup")
        self.d.link("aaa")
        b = load_tool("backup", ATAA_STATE=str(self.d.state))
        cfg = {"state": self.d.state, "keys": self.d.keys, "out": self.d.out, "dir": self.d.root / "backups", "keep": 2, "master": None}
        b.restore(b.create(cfg), self.d.root / "restored")
        self.assertEqual((self.d.root / "restored/state/feedback/aaa.json").read_bytes(), self.file().read_bytes())


class Deletion(unittest.TestCase):
    def test_deleted_with_the_client_and_a_new_one_starts_empty(self):
        d = Dashboard()
        self.addCleanup(d.close)
        d.start()
        admin = d.ready_admin()
        a = d.ready_client("aaa", admin)
        f = d.state / "feedback" / "aaa.json"
        d.post("/aaa/api/feedback", new(title="OLD-ITEM"), a)
        old = f.read_bytes()
        codes = []  # submissions racing with the deletion must not bring the file back
        ts = [threading.Thread(target=lambda: codes.append(d.post("/aaa/api/feedback", new(), a).status)) for _ in range(10)]
        [t.start() for t in ts]
        self.assertEqual(d.post("/api/admin/clients/aaa/delete", {}, admin).status, 200)
        [t.join() for t in ts]
        self.assertLessEqual(set(codes), {200, 401, 404})
        self.assertFalse(f.exists())
        self.assertEqual(d.post("/api/admin/feedback/aaa/1/open", {}, admin).status, 404)
        f.write_bytes(old)  # a leftover, as after restoring a backup taken before the deletion
        self.assertEqual(d.post("/api/admin/feedback/list", {}, admin).json()["total"], 0)
        a2 = d.ready_client("aaa", admin)
        self.assertEqual(d.post("/aaa/api/feedback/list", {}, a2).json()["items"], [])
        self.assertEqual(d.post("/aaa/api/feedback", new(), a).status, 401, "the old session does not open the new client")
        f.write_bytes(b"{cut")  # an unreadable file does not block the deletion
        self.assertEqual(d.post("/api/admin/clients/aaa/delete", {}, admin).status, 200)
        self.assertFalse(f.exists())


class AdminList(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        t = cls()
        t.send(type="bug", place=CARD, title="=HYPERLINK(\"http://evil\")", details="+1\n=2", sender="@SUM(A1)", filters="-3")
        t.send(type="new", place={"scope": "tab", "tab": "finance", "tab_title": "المالية والصرف"}, title="إضافة مؤشّر", details='قال "نعم"، ثم\nسطر')
        t.send("bbb", title="\u200f=1+1", details="＝1")
        t.adm("aaa/1/question", {"text": "=cmd|' /C calc'!A0"})
        t.adm("aaa/1/note", {"text": NOTE})
        t.adm("aaa/2/priority", {"priority": "high"})

    def ids(self, **f):
        return [f"{i['client']}-{i['id']}" for i in self.adm("list", f)["items"]]

    def rows(self, **f):
        r = self.d.post("/api/admin/feedback/csv", f, self.admin)
        self.assertEqual((r.status, r.header("Content-Type")), (200, "text/csv; charset=utf-8"))
        self.assertTrue(r.body.startswith(b"\xef\xbb\xbf"))
        return list(csv.reader(io.StringIO(r.body.decode("utf-8-sig"), newline=""), strict=True)), r

    def test_filters(self):
        for f, want in (({}, ["aaa-1", "aaa-2", "bbb-1"]), ({"client": "bbb"}, ["bbb-1"]), ({"status": "waiting"}, ["aaa-1"]), ({"type": "new"}, ["aaa-2"]),
                        ({"tab": "finance"}, ["aaa-2"]), ({"tab": "all"}, ["bbb-1"]), ({"q": "اضافه مؤشر"}, ["aaa-2"]), ({"q": "beta"}, ["bbb-1"]),
                        ({"q": NOTE}, ["aaa-1"]), ({"q": "aaa-2"}, ["aaa-2"]), ({"client": "aaa", "type": "improve"}, []), ({"q": ["x"], "client": 5}, ["aaa-1", "aaa-2", "bbb-1"])):
            with self.subTest(f=f):
                self.assertEqual(sorted(self.ids(**f)), want)
                self.assertEqual(sorted(r[0] for r in self.rows(**f)[0][1:]), want)

    def test_order_counts_and_paging(self):
        r = self.adm("list", {"status": "new", "limit": 1})
        self.assertEqual((len(r["items"]), r["total"], r["counts"]["waiting"], r["counts"]["new"]), (1, 2, 1, 2))
        self.assertEqual(r["tabs"], [["finance", "المالية والصرف"], ["overview", "نظرة عامة"]])
        self.assertEqual(self.ids()[0], "aaa-2", "the last one touched comes first")

    def test_csv_is_safe_and_complete(self):
        rows, r = self.rows()
        self.assertEqual({len(x) for x in rows}, {len(rows[0])})
        for x in rows[1:]:
            for v in x:
                self.assertNotRegex(v.lstrip("\u200e\u200f\ufeff \t\r\n"), r"^[=+\-@＝＋－＠|%]")
        by = {x[0]: dict(zip(rows[0], x)) for x in rows[1:]}
        self.assertEqual(by["aaa-2"]["التفاصيل"], 'قال "نعم"، ثم\nسطر')
        self.assertEqual((by["aaa-2"]["الأولوية"], by["aaa-2"]["القسم"], by["aaa-1"]["البطاقة"]), ("عالية", "المالية والصرف", "قمع الطلبات"))
        self.assertIn("=cmd", by["aaa-1"]["المحادثة"])
        self.assertNotIn(NOTE, r.text, "internal notes stay out of the file handed over")
        self.assertIn(b"\r\n", r.body)

    def test_long_cells_fit_excel(self):
        self.assertLess(len(FB.cell("=" + "x" * 50000)), 32767)


if __name__ == "__main__":
    unittest.main()
