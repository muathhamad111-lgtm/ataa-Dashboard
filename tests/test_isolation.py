"""Each client sees its own data only. Run: python3 -m unittest discover tests"""
import base64
import json
import os
import subprocess
import sys
import threading
import time
import unittest

from tests.helpers import ADMIN_PW, APP, CLIENTS, DATA_FILES, PLATFORM, Dashboard, load_tool

A, B = CLIENTS["aaa"], CLIENTS["bbb"]


class Base(unittest.TestCase):
    """One admin and two linked, synced clients."""
    ENV = {}

    @classmethod
    def setUpClass(cls):
        cls.d = Dashboard(**cls.ENV)
        cls.addClassCleanup(cls.d.close)
        cls.d.start()
        cls.admin = cls.d.ready_admin()
        cls.a = cls.d.ready_client("aaa", cls.admin)
        cls.b = cls.d.ready_client("bbb", cls.admin)
        cls.d.sync("aaa", cls.a)
        cls.d.sync("bbb", cls.b)

    def assertNothingOf(self, client, reply, msg=None):
        for v in (client["marker"], client["key"], client["secret"]):
            self.assertNotIn(v, reply.raw, msg)


class Isolation(Base):
    def outsiders(self):
        """Every session that must not reach client B, sent straight to B's address."""
        t = self.a["ataa_client"]
        return {"none": None, "client A": self.a, "client A as admin": {"ataa_admin": t},
                "client A in both": {"ataa_admin": t, "ataa_client": t}}

    def test_the_email_in_the_header_is_shown_to_its_owner_only(self):
        for page in ("/aaa/report", "/aaa/feedback"):
            self.assertIn(A["email"], self.d.get(page, self.a).text, page)
        for page, s in (("/aaa/login", None), ("/aaa/report", None), ("/aaa/report", self.b), ("/aaa/feedback", self.b), ("/aaa/report", self.admin)):
            self.assertNotIn(A["email"], self.d.get(page, s).raw, page)

    def test_each_client_gets_its_own_data(self):
        for cid, me, other, s in (("aaa", A, B, self.a), ("bbb", B, A, self.b)):
            self.assertEqual(self.d.get(f"/{cid}/report", s).status, 200)
            for f in DATA_FILES[1:]:
                r = self.d.get(f"/{cid}/data/{f}", s)
                self.assertEqual(r.status, 200, f)
                self.assertIn(me["marker"], r.text, f)
                self.assertNothingOf(other, r, f)

    def test_client_index_lists_only_its_owner(self):
        r = self.d.get("/aaa/data/tenants.json", self.a)
        self.assertEqual([t["id"] for t in r.json()], ["aaa"])
        self.assertNotIn(B["name"], r.text)

    def test_other_clients_pages_need_their_own_login(self):
        for who, s in self.outsiders().items():
            for page in ("report", "connect", "password"):
                with self.subTest(who=who, page=page):
                    r = self.d.get(f"/bbb/{page}", s)
                    self.assertEqual((r.status, r.location), (302, "/bbb/login"))
                    self.assertNothingOf(B, r)

    def test_other_clients_data_is_refused(self):
        for who, s in self.outsiders().items():
            for f in DATA_FILES + ("tenants.json", "report-catalog.json", "bundle.js"):
                for method in ("GET", "HEAD"):
                    with self.subTest(who=who, file=f, method=method):
                        r = self.d.request(method, f"/bbb/data/{f}", cookies=s)
                        self.assertEqual(r.status, 401)
                        self.assertNothingOf(B, r)

    def test_known_file_version_does_not_open_other_data(self):
        tag = self.d.get("/bbb/data/meta.json", self.b).header("ETag")
        self.assertTrue(tag)
        self.assertEqual(self.d.get("/bbb/data/meta.json", self.a, If_None_Match=tag).status, 401)

    def test_other_clients_actions_are_refused(self):
        keys = (self.d.keys / "bbb.env").read_bytes()
        state = json.loads((self.d.state / "clients.json").read_text())["bbb"]
        meta = (self.d.out / "tenants/bbb/meta.json").read_bytes()
        calls = len([1 for k, _ in self.d.ataa.calls if k == B["key"]])
        bodies = {"status": {}, "refresh": {}, "password": {"current": B["pw"], "new": "Taken-over-pass-9"},
                  "connect": {"key": "other-key", "secret": "other-secret"}}
        for who, s in self.outsiders().items():
            for act, body in bodies.items():
                with self.subTest(who=who, act=act):
                    r = self.d.post(f"/bbb/api/{act}", body, s)
                    self.assertEqual(r.status, 401)
                    self.assertNothingOf(B, r)
        self.assertEqual((self.d.keys / "bbb.env").read_bytes(), keys)
        self.assertEqual(json.loads((self.d.state / "clients.json").read_text())["bbb"], state)
        self.assertEqual((self.d.out / "tenants/bbb/meta.json").read_bytes(), meta)
        self.assertEqual(len([1 for k, _ in self.d.ataa.calls if k == B["key"]]), calls)

    def test_names_in_the_request_do_not_change_the_client(self):
        """Extra fields, query strings and headers that name B leave A inside A."""
        r = self.d.post("/aaa/api/status?tenant=bbb&id=bbb", {"id": "bbb", "tenant": "bbb"}, self.a, X_Tenant="bbb")
        self.assertEqual(r.json()["synced_at"], json.loads((self.d.out / "tenants/aaa/meta.json").read_text())["synced_at"])
        r = self.d.get("/aaa/data/projects.json?tenant=bbb&id=bbb", self.a, X_Tenant="bbb", X_Original_URL="/bbb/data/projects.json")
        self.assertIn(A["marker"], r.text)
        self.assertNothingOf(B, r)

    def test_refresh_uses_only_the_owners_key(self):
        n = len(self.d.ataa.calls)
        self.d.sync("aaa", self.a)
        self.assertEqual({k for k, _ in self.d.ataa.calls[n:]}, {A["key"]})
        self.assertNotIn(B["marker"], (self.d.out / "tenants/aaa/projects.json").read_text())

    def test_admin_area_is_closed_to_clients(self):
        for who, s in self.outsiders().items():
            with self.subTest(who=who):
                r = self.d.get("/admin/clients", s)
                self.assertEqual((r.status, r.location), (302, "/admin"))
                self.assertNotIn("alpha@example.test", self.d.get("/admin", s).text)
                for path, body in (("clients", {"id": "ccc"}), ("clients/bbb", {"disabled": True}), ("clients/bbb/password", {"password": "Taken-over-pass-9"}),
                                   ("clients/bbb/sync", {}), ("clients/bbb/delete", {}), ("password", {"current": ADMIN_PW, "new": "Taken-over-pass-9"})):
                    self.assertEqual(self.d.post(f"/api/admin/{path}", body, s).status, 401, path)
        self.assertIsNotNone(self.d.client_login("bbb"))
        self.assertIsNotNone(self.d.admin_login())

    def test_unknown_addresses_show_nothing(self):
        for path in ("/zzz/report", "/zzz/data/meta.json", "/data/tenants.json", "/tenants/bbb/meta.json", "/_data/tenants/bbb/meta.json", "/BBB/data/meta.json"):
            with self.subTest(path=path):
                r = self.d.get(path, self.a)
                self.assertEqual(r.status, 404)
                self.assertNothingOf(B, r)


# Written as they travel on the wire; `{f}` is a file of client B
TRICKS = ("../bbb/{f}", "..%2fbbb%2f{f}", "%2e%2e/bbb/{f}", "%2e%2e%2fbbb%2f{f}", "..%252fbbb%252f{f}", "..\\bbb\\{f}", "..%5cbbb%5c{f}",
          "....//bbb/{f}", "../../tenants/bbb/{f}", "tenants/bbb/{f}", "./../bbb/{f}", "../../bbb/data/{f}", "../../../bbb/data/{f}",
          "//bbb/{f}", "{f}/../../bbb/{f}", "..;/bbb/{f}", "{f}%00/../../bbb/{f}", "..%c0%afbbb%c0%af{f}")
OUTSIDE = ("../../../../state/clients.json", "../../../../keys/bbb.env", "../../../../state/session.key", "../tenants.json", "../../tenants.json",
           "%2e%2e/%2e%2e/tenants.json", "bundle.js", "meta.json.tmp", ".hidden", "", "%2fetc%2fpasswd", "/etc/passwd")


class PathTricks(Base):
    def private(self):
        return [B["marker"], B["key"], B["secret"], "scrypt$", '"bbb"', "root:"]

    def assertClosed(self, reply, path):
        for v in self.private():
            self.assertNotIn(v, reply.raw, path)

    def test_data_paths_stay_with_the_client(self):
        for t in [t.format(f=f) for t in TRICKS for f in ("projects.json", "meta.json")] + list(OUTSIDE):
            for s in (self.a, None):
                path = "/aaa/data/" + t
                with self.subTest(path=path, session=bool(s)):
                    self.assertClosed(self.d.get(path, s), path)

    def test_static_paths_stay_in_the_site(self):
        up = ["../" * n for n in range(1, 8)] + ["%2e%2e/" * n for n in (2, 4)] + ["..%2f" * 4, "..\\" * 4, "./.././../"]
        ends = ("state/clients.json", "state/session.key", "keys/bbb.env", "synced/data/tenants/bbb/projects.json", "etc/passwd", "tools/app.py")
        for start in ("/ds/", "/img/", "/aaa/ds/", "/aaa/img/"):
            for u in up:
                for e in ends:
                    path = start + u + e
                    with self.subTest(path=path):
                        r = self.d.get(path)
                        self.assertNotEqual(r.status, 200)
                        self.assertClosed(r, path)

    def test_static_folders_serve_their_own_files(self):
        for path in ("/ds/tts.dashboard.css", "/aaa/ds/tts.dashboard.css"):
            self.assertEqual(self.d.get(path).status, 200)


class BehindNginx(Base):
    """With ATAA_ACCEL=1 the server names the file and nginx sends it."""
    ENV = {"ATAA_ACCEL": "1"}

    def test_named_file_is_always_the_clients_own(self):
        for f in DATA_FILES:
            self.assertEqual(self.d.get(f"/aaa/data/{f}", self.a).header("X-Accel-Redirect"), f"/_data/tenants/aaa/{f}")
        for t in [t.format(f="projects.json") for t in TRICKS] + list(OUTSIDE):
            with self.subTest(path=t):
                self.assertIsNone(self.d.get("/aaa/data/" + t, self.a).header("X-Accel-Redirect"))

    def test_no_file_is_named_without_the_right_session(self):
        for s in (None, self.a):
            for f in DATA_FILES:
                r = self.d.get(f"/bbb/data/{f}", s)
                self.assertEqual(r.status, 401)
                self.assertIsNone(r.header("X-Accel-Redirect"))


class StoredSecrets(Base):
    def test_no_reply_contains_a_stored_secret(self):
        d = self.d
        clients = json.loads((d.state / "clients.json").read_text())
        key = (d.state / "session.key").read_bytes()
        hidden = [c[k] for c in CLIENTS.values() for k in ("key", "secret")] + [c["pw"] for c in clients.values()]
        hidden += [json.loads((d.state / "admin.json").read_text())["pw"], "scrypt$", key.hex()]
        hidden += [f(key).decode().rstrip("=") for f in (base64.b64encode, base64.urlsafe_b64encode)]
        replies = []
        for s in (None, self.a, self.b, self.admin):
            for path in ["/", "/admin", "/admin/password", "/admin/clients", "/nothing"] + [
                    f"/{c}/{p}" for c in ("aaa", "bbb") for p in ("", "login", "report", "connect", "password", "nothing", "data/tenants.json",
                                                                  "data/report-catalog.json", "data/bundle.js", *("data/" + f for f in DATA_FILES))]:
                replies.append((path, d.get(path, s)))
            for path, body in [(f"/{c}/api/{p}", b) for c in ("aaa", "bbb") for p, b in (("status", {}), ("nothing", {}), ("password", {"new": "x"}),
                                                                                         ("connect", {}), ("connect", {"key": "k", "secret": "s"}))] + [
                    ("/api/admin/clients", {"id": "aaa"}), ("/api/admin/clients/aaa", {"name": A["name"]}), ("/api/admin/clients/aaa/nothing", {})]:
                replies.append((path, d.post(path, body, s)))
        # a sync the platform refuses, with an error text that repeats the key
        d.ataa.fail = True
        self.addCleanup(setattr, d.ataa, "fail", False)
        r = d.sync("aaa", self.a)
        self.assertEqual(r["sync"].get("error"), "failed")
        replies += [("status after failure", d.post("/aaa/api/status", {}, self.a)), ("list after failure", d.get("/admin/clients", self.admin))]
        self.assertGreater(len([1 for _, r in replies if r.status == 200]), 30)
        for path, r in replies:
            for h in hidden:
                self.assertNotIn(h, r.raw, path)

    def test_new_passwords_are_not_repeated_back(self):
        r = self.d.post("/api/admin/clients/bbb/password", {"password": "Another-temp-pass-3"}, self.admin)
        self.assertEqual(r.status, 200)
        self.assertNotIn("Another-temp-pass-3", r.raw)
        self.assertNotIn("Another-temp-pass-3", self.d.log())


class RemovedClient(unittest.TestCase):
    def setUp(self):
        self.d = Dashboard()
        self.addCleanup(self.d.close)
        self.d.start()
        self.admin = self.d.ready_admin()

    def remove(self, cid):
        self.assertEqual(self.d.post(f"/api/admin/clients/{cid}/delete", {}, self.admin).status, 200)

    def test_removal_deletes_key_and_data(self):
        s = self.d.ready_client("aaa", self.admin)
        self.d.sync("aaa", s)
        self.remove("aaa")
        self.assertFalse((self.d.keys / "aaa.env").exists())
        self.assertFalse((self.d.out / "tenants/aaa").exists())
        self.assertEqual(self.d.get("/aaa/data/projects.json", s).status, 404)

    def wait_for_call(self):
        end = time.time() + 15
        while not self.d.ataa.calls:
            self.assertLess(time.time(), end, "the sync did not start")
            time.sleep(0.05)

    def assertNoTrace(self, cid):
        self.assertFalse((self.d.out / "tenants" / cid).exists())
        self.assertFalse((self.d.keys / f"{cid}.env").exists())
        index = self.d.out / "tenants.json"
        self.assertNotIn(cid, [t["id"] for t in json.loads(index.read_text())] if index.exists() else [])

    def test_removal_during_a_sync_leaves_no_data(self):
        s = self.d.ready_client("aaa", self.admin)
        self.d.ataa.gate.clear()
        self.assertEqual(self.d.post("/aaa/api/refresh", {}, s).status, 202)
        self.wait_for_call()
        self.remove("aaa")
        self.d.add_client("aaa", self.admin)  # waits for the stopped sync to end
        self.d.ataa.gate.set()
        self.assertNoTrace("aaa")
        state = self.d.wait_sync("aaa", self.admin)
        self.assertEqual((state["sync"].get("error"), state["synced_at"]), (None, None))

    def test_removal_during_the_daily_sync_leaves_no_data(self):
        """The daily job is another process, which the server cannot stop: the address stays taken until it ends."""
        self.d.ready_client("aaa", self.admin)
        self.d.ataa.gate.clear()
        daily = subprocess.Popen([sys.executable, "-I", str(APP), "all"], env=self.d.env, cwd=self.d.root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(daily.wait)
        self.addCleanup(self.d.ataa.gate.set)
        self.wait_for_call()
        self.remove("aaa")
        again = {"id": "aaa", "name": "Next", "email": A["email"], "platform": PLATFORM, "password": A["temp"]}
        self.assertEqual(self.d.post("/api/admin/clients", again, self.admin).status, 409)
        self.d.ataa.gate.set()
        self.assertEqual(daily.wait(30), 0)
        self.assertNoTrace("aaa")
        self.assertEqual(self.d.post("/api/admin/clients", again, self.admin).status, 200)

    @unittest.skipIf(os.geteuid() == 0, "root reads every folder")
    def test_unreadable_key_folder_is_not_a_removal(self):
        s = self.d.ready_client("aaa", self.admin)
        self.d.sync("aaa", s)
        tool = load_tool("refresh_api", **{k: v for k, v in self.d.env.items() if k.startswith("ATAA_")})
        self.addCleanup(self.d.keys.chmod, 0o700)
        self.d.keys.chmod(0)
        self.assertEqual(tool.sync("aaa"), (None, "failed"))
        self.assertTrue((self.d.out / "tenants/aaa/projects.json").exists())

    def test_data_left_by_an_earlier_client_is_not_inherited(self):
        left = self.d.out / "tenants/aaa"
        left.mkdir(parents=True)
        (left / "projects.json").write_text(json.dumps([B["marker"]]))
        self.d.add_client("aaa", self.admin)
        self.assertNoTrace("aaa")

    def test_removal_while_linking_leaves_no_key(self):
        app = load_tool("app", **{k: v for k, v in self.d.env.items() if k.startswith("ATAA_")})
        app.log = lambda *a: None
        srv = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        s = self.d.ready_client("aaa", self.admin, link=False)
        checking, go, got = threading.Event(), threading.Event(), []

        def probe(*a):
            checking.set()
            go.wait(20)
            return self.d.ataa.base, None, None
        app.probe = probe
        self.d.port = srv.server_address[1]  # same folders, with the platform check held open
        link = threading.Thread(target=lambda: got.append(self.d.post("/aaa/api/connect", {"key": A["key"], "secret": A["secret"]}, s).status))
        link.start()
        self.assertTrue(checking.wait(15))
        self.remove("aaa")
        again = {"id": "aaa", "name": "Next", "email": A["email"], "platform": PLATFORM, "password": A["temp"]}
        self.assertEqual(self.d.post("/api/admin/clients", again, self.admin).status, 409)
        go.set()
        link.join(20)
        self.assertEqual(got, [404])
        self.assertNoTrace("aaa")
        self.assertEqual(self.d.ataa.calls, [])
        self.assertEqual(self.d.post("/api/admin/clients", again, self.admin).status, 200)

    def test_reused_address_starts_clean(self):
        old = self.d.ready_client("aaa", self.admin)
        self.remove("aaa")
        self.d.ready_client("aaa", self.admin)
        self.assertEqual(self.d.get("/aaa/data/tenants.json", old).status, 401)


class RootClient(unittest.TestCase):
    """A client whose files are in the main data folder, as one added before that address was set aside."""
    TOP = DATA_FILES + ("bundle.js",)

    def setUp(self):
        self.d = Dashboard()
        self.addCleanup(self.d.close)
        self.d.start()
        self.admin = self.d.ready_admin()
        self.other = self.d.ready_client("aaa", self.admin)
        self.d.sync("aaa", self.other)

    def existing(self, **change):
        """Client B's account under that address, with its key."""
        self.d.ready_client("bbb", self.admin)
        f = self.d.state / "clients.json"
        cs = json.loads(f.read_text(encoding="utf-8"))
        cs["dev"] = {**cs.pop("bbb"), **change}
        f.write_text(json.dumps(cs), encoding="utf-8")
        (self.d.keys / "bbb.env").rename(self.d.keys / "dev.env")
        r = self.d.post("/dev/api/login", {"email": B["email"], "password": B["pw"]})
        return {"ataa_client": r.cookie("ataa_client")[0]}

    def leave_files(self, at="2026-01-01T00:00:00Z"):
        for n in self.TOP:
            (self.d.out / n).write_text(json.dumps({"synced_at": at, "entity_name": "EARLIER"} if n == "meta.json" else ["EARLIER"]))

    def test_no_new_client_gets_the_address(self):
        new = {"id": "dev", "name": "New", "email": B["email"], "platform": PLATFORM, "password": B["temp"]}
        self.leave_files()
        r = self.d.post("/api/admin/clients", new, self.admin)
        self.assertEqual((r.status, r.json()["field"]), (400, "id"))
        self.assertTrue((self.d.out / "projects.json").exists())

    def test_the_existing_client_keeps_working(self):
        s = self.existing()
        self.assertEqual(self.d.get("/dev/report", s).status, 200)
        self.d.sync("dev", s)
        for f in DATA_FILES[1:]:
            r = self.d.get(f"/dev/data/{f}", s)
            self.assertEqual(r.status, 200, f)
            self.assertIn(B["marker"], r.text, f)
        self.assertTrue(self.d.get("/dev/data/tenants.json", s).json()[0]["meta"]["synced_at"])

    def test_files_older_than_the_client_are_not_its_own(self):
        self.leave_files()
        s = self.existing()
        for f in DATA_FILES + ("tenants.json",):
            self.assertNotIn("EARLIER", self.d.get(f"/dev/data/{f}", s).text, f)
        self.assertIsNone(self.d.post("/dev/api/status", {}, s).json()["synced_at"])
        self.d.sync("dev", s)
        self.assertIn(B["marker"], self.d.get("/dev/data/projects.json", s).text)

    def test_a_client_moved_from_the_earlier_setup_keeps_its_data(self):
        self.leave_files()
        s = self.existing(keys_set_at="2026-01-01T00:00:00Z")
        self.assertIn("EARLIER", self.d.get("/dev/data/projects.json", s).text)

    def test_removal_erases_its_files_and_no_others(self):
        s = self.existing()
        self.d.sync("dev", s)
        (self.d.out / "projects.json.tmp").write_text("half")
        (self.d.out / "report-catalog.json").write_text("{}")
        self.assertEqual(self.d.post("/api/admin/clients/dev/delete", {}, self.admin).status, 200)
        left = sorted(p.name for p in self.d.out.iterdir())
        self.assertEqual(left, ["report-catalog.json", "tenants", "tenants.json"])
        self.assertEqual([t["id"] for t in json.loads((self.d.out / "tenants.json").read_text())], ["aaa"])
        self.assertIn(A["marker"], self.d.get("/aaa/data/projects.json", self.other).text)
        self.assertEqual(self.d.get("/dev/report", s).status, 404)


if __name__ == "__main__":
    unittest.main()
