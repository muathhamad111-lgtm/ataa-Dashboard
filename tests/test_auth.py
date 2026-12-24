"""Sign-in, sessions and temporary passwords. Run: python3 -m unittest discover tests"""
import base64
import json
import time
import shutil
import subprocess
import sys
import unittest

from tests.helpers import ADMIN_EMAIL, ADMIN_PW, CLIENTS, DATA_FILES, REPO, Dashboard

A, B = CLIENTS["aaa"], CLIENTS["bbb"]


class Fresh(unittest.TestCase):
    """A new server, admin and client for every test."""
    ENV = {}

    def setUp(self):
        self.d = Dashboard(**self.ENV)
        self.addCleanup(self.d.close)
        self.d.start()
        self.admin = self.d.ready_admin()
        self.a = self.d.ready_client("aaa", self.admin)

    def client_open(self, s, cid="aaa"):
        return self.d.post(f"/{cid}/api/status", {}, s).status == 200 and self.d.get(f"/{cid}/data/tenants.json", s).status == 200

    def admin_open(self, s):
        return self.d.get("/admin/clients", s).status == 200

    def edit(self, body, act=""):
        r = self.d.post("/api/admin/clients/aaa" + act, body, self.admin)
        self.assertEqual(r.status, 200, r.text)


class Cookies(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = Dashboard()
        cls.addClassCleanup(cls.d.close)
        cls.d.start()
        cls.admin = cls.d.ready_admin()
        cls.a = cls.d.ready_client("aaa", cls.admin)
        cls.b = cls.d.ready_client("bbb", cls.admin)

    def bad_tokens(self, good, role, cid, ver):
        body, sig = good.split(".")
        d = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        enc = lambda o: base64.urlsafe_b64encode(json.dumps(o).encode()).decode().rstrip("=")
        t = self.d.token
        return {"empty": "", "text": "x", "dots": "..", "no signature": body, "empty signature": body + ".", "extra part": good + ".x",
                "changed signature": body + "." + ("A" if sig[0] != "A" else "B") + sig[1:], "cut signature": good[:-4],
                "longer life": enc({**d, "exp": d["exp"] + 10 ** 6}) + "." + sig, "other client": enc({**d, "id": "bbb"}) + "." + sig,
                "other role": enc({**d, "r": "a" if role == "c" else "c"}) + "." + sig,
                "other key": t(role, cid, ver, key=b"0" * 32), "empty key": t(role, cid, ver, key=b"\0"),
                "expired": t(role, cid, ver, ttl=-1), "older version": t(role, cid, ver - 1), "newer version": t(role, cid, ver + 1),
                "text version": t(role, cid, str(ver))}

    def test_hand_made_cookie_matches_the_servers(self):
        """Guards the tests below: a correct token made by the helper is accepted, so a refusal means something."""
        self.assertEqual(self.d.get("/aaa/data/tenants.json", {"ataa_client": self.d.token("c", "aaa", self.d.version("aaa"))}).status, 200)
        self.assertEqual(self.d.get("/admin/clients", {"ataa_admin": self.d.token("a", "", self.d.version())}).status, 200)

    def test_bad_client_cookies_are_rejected(self):
        for name, tok in self.bad_tokens(self.a["ataa_client"], "c", "aaa", self.d.version("aaa")).items():
            s = {"ataa_client": tok}
            with self.subTest(name):
                self.assertEqual(self.d.get("/aaa/data/tenants.json", s).status, 401)
                self.assertEqual(self.d.get("/aaa/report", s).location, "/aaa/login")
                self.assertEqual(self.d.post("/aaa/api/status", {}, s).status, 401)
                self.assertEqual(self.d.get("/bbb/data/tenants.json", s).status, 401)

    def test_bad_admin_cookies_are_rejected(self):
        for name, tok in self.bad_tokens(self.admin["ataa_admin"], "a", "", self.d.version()).items():
            s = {"ataa_admin": tok}
            with self.subTest(name):
                self.assertEqual(self.d.get("/admin/clients", s).location, "/admin")
                self.assertEqual(self.d.post("/api/admin/clients/aaa", {}, s).status, 401)
                self.assertEqual(self.d.get("/aaa/data/tenants.json", s).status, 401)

    def test_roles_do_not_cross(self):
        ca, ad, t = self.a["ataa_client"], self.admin["ataa_admin"], self.d.token
        for name, s in {"client as admin": {"ataa_admin": ca}, "signed client role": {"ataa_admin": t("c", "", self.d.version())},
                        "signed unknown role": {"ataa_admin": t("x", "", self.d.version())}}.items():
            with self.subTest(name):
                self.assertEqual(self.d.get("/admin/clients", s).status, 302)
                self.assertEqual(self.d.post("/api/admin/clients/aaa", {}, s).status, 401)
        for name, s in {"admin as client": {"ataa_client": ad}, "signed admin role": {"ataa_client": t("a", "aaa", self.d.version("aaa"))},
                        "signed other client": {"ataa_client": t("c", "bbb", self.d.version("aaa"))}, "no client": {"ataa_client": t("c", "", self.d.version("aaa"))}}.items():
            with self.subTest(name):
                self.assertEqual(self.d.get("/aaa/data/tenants.json", s).status, 401)

    def test_admin_session_does_not_act_as_the_client(self):
        for act, body in (("password", {"new": "Another-pass-55"}), ("connect", {"key": "k", "secret": "s"})):
            self.assertEqual(self.d.post(f"/aaa/api/{act}", body, self.admin).status, 401)

    def test_cookie_attributes(self):
        r = self.d.post("/aaa/api/login", {"email": A["email"], "password": A["pw"]}, X_Forwarded_Proto="https")
        c = r.cookie("ataa_client")[1]
        for part in ("HttpOnly", "SameSite=Lax", "Secure", "Path=/aaa/"):
            self.assertIn(part, c)
        c = self.d.post("/api/admin/login", {"email": ADMIN_EMAIL, "password": ADMIN_PW}, X_Forwarded_Proto="https").cookie("ataa_admin")[1]
        for part in ("HttpOnly", "SameSite=Lax", "Secure"):
            self.assertIn(part, c)


class SessionEnds(Fresh):
    def test_after_the_client_changes_its_password(self):
        other = self.d.client_login("aaa")
        self.assertTrue(self.client_open(other))
        r = self.d.post("/aaa/api/password", {"current": A["pw"], "new": "Alpha-newer-pass-3"}, self.a)
        self.assertEqual(r.status, 200)
        self.assertFalse(self.client_open(other))
        self.assertFalse(self.client_open(self.a))
        self.assertTrue(self.client_open({"ataa_client": r.cookie("ataa_client")[0]}))
        self.assertIsNone(self.d.client_login("aaa"))

    def test_after_the_admin_resets_the_password(self):
        self.edit({"password": "Reset-by-admin-4"}, "/password")
        self.assertFalse(self.client_open(self.a))

    def test_after_the_client_is_disabled(self):
        self.edit({"disabled": True})
        self.assertFalse(self.client_open(self.a))
        self.assertEqual(self.d.get("/aaa/report", self.a).status, 403)
        self.assertIsNone(self.d.client_login("aaa"))
        self.edit({"disabled": False})
        self.assertFalse(self.client_open(self.a), "the old session must not come back")
        self.assertTrue(self.client_open(self.d.client_login("aaa")))

    def test_after_the_client_is_deleted(self):
        self.edit({}, "/delete")
        self.assertEqual(self.d.get("/aaa/report", self.a).status, 404)
        self.assertFalse(self.client_open(self.a))
        self.assertIsNone(self.d.client_login("aaa"))

    def test_after_the_sign_in_email_changes(self):
        self.edit({"email": "someone-else@example.test"})
        self.assertFalse(self.client_open(self.a))

    def test_after_the_admin_changes_password(self):
        other = self.d.admin_login()
        self.assertTrue(self.admin_open(other))
        r = self.d.post("/api/admin/password", {"current": ADMIN_PW, "new": "Admin-newer-pass-3"}, self.admin)
        self.assertEqual(r.status, 200)
        self.assertFalse(self.admin_open(other))
        self.assertFalse(self.admin_open(self.admin))
        self.assertTrue(self.admin_open({"ataa_admin": r.cookie("ataa_admin")[0]}))

    def test_password_change_needs_the_current_one(self):
        for current in ("", "wrong-password-1", None):
            self.assertEqual(self.d.post("/aaa/api/password", {"current": current, "new": "Alpha-newer-pass-3"}, self.a).status, 400)
            self.assertEqual(self.d.post("/api/admin/password", {"current": current, "new": "Admin-newer-pass-3"}, self.admin).status, 400)
        self.assertTrue(self.client_open(self.a) and self.admin_open(self.admin))

    def test_sign_out_clears_the_cookie(self):
        self.assertIn("Max-Age=0", self.d.post("/aaa/api/logout", {}, self.a).cookie("ataa_client")[1])
        self.assertIn("Max-Age=0", self.d.post("/api/admin/logout", {}, self.admin).cookie("ataa_admin")[1])


class TemporaryPassword(unittest.TestCase):
    def setUp(self):
        self.d = Dashboard()
        self.addCleanup(self.d.close)
        self.d.start()

    def test_client_must_replace_it_first(self):
        admin = self.d.ready_admin()
        self.d.add_client("aaa", admin)
        self.d.link("aaa")
        r = self.d.post("/aaa/api/login", {"email": A["email"], "password": A["temp"]})
        self.assertEqual(r.json()["next"], "/aaa/password")
        s = {"ataa_client": r.cookie("ataa_client")[0]}
        for page in ("report", "connect", "nothing"):
            self.assertEqual(self.d.get(f"/aaa/{page}", s).location, "/aaa/password", page)
        for f in DATA_FILES + ("tenants.json", "report-catalog.json"):
            self.assertEqual(self.d.get(f"/aaa/data/{f}", s).status, 403, f)
        for act, body in (("status", {}), ("refresh", {}), ("connect", {"key": "k", "secret": "s"})):
            self.assertEqual(self.d.post(f"/aaa/api/{act}", body, s).status, 403, act)
        self.assertEqual(self.d.ataa.calls, [])
        for new in (A["temp"], "short1", "lettersonly", "1234567890", "", None, 1234567890, "a1" * 101):
            self.assertEqual(self.d.post("/aaa/api/password", {"new": new}, s).status, 400, new)
        r = self.d.post("/aaa/api/password", {"new": A["pw"]}, s)
        self.assertEqual(r.status, 200)
        self.assertEqual(self.d.get("/aaa/report", {"ataa_client": r.cookie("ataa_client")[0]}).status, 200)
        self.assertEqual(self.d.get("/aaa/report", s).location, "/aaa/login")
        self.assertIsNone(self.d.client_login("aaa", A["temp"]))

    def test_admin_must_replace_it_first(self):
        temp = self.d.init_admin()
        self.assertEqual((self.d.state / "admin-initial-password").stat().st_mode & 0o077, 0)
        s = self.d.admin_login(temp)
        self.assertIn("admin-password", self.d.get("/admin", s).text)
        self.assertEqual(self.d.get("/admin/clients", s).location, "/admin")
        self.assertEqual(self.d.post("/api/admin/clients", {"id": "aaa"}, s).status, 403)
        self.assertEqual(self.d.post("/api/admin/password", {"new": temp}, s).status, 400)
        r = self.d.post("/api/admin/password", {"new": ADMIN_PW}, s)
        self.assertEqual(r.status, 200)
        full = {"ataa_admin": r.cookie("ataa_admin")[0]}
        self.assertEqual(self.d.get("/admin/clients", full).status, 200)
        self.assertEqual(self.d.get("/admin/clients", s).status, 302)
        self.assertFalse((self.d.state / "admin-initial-password").exists())
        self.assertIsNone(self.d.admin_login(temp))

    def test_admin_with_a_temporary_password_sees_no_client(self):
        admin = self.d.ready_admin()
        self.d.ready_client("aaa", admin)
        f = self.d.state / "admin.json"
        f.write_text(json.dumps({**json.loads(f.read_text()), "must_change": True}))
        self.assertEqual(self.d.get("/aaa/report", admin).location, "/aaa/login")
        self.assertEqual(self.d.get("/aaa/data/meta.json", admin).status, 401)
        self.assertEqual(self.d.post("/aaa/api/refresh", {}, admin).status, 401)
        self.assertEqual(self.d.post("/api/admin/clients/aaa/delete", {}, admin).status, 403)


class TemporaryPasswordExpires(unittest.TestCase):
    HOUR = 3600

    def setUp(self):
        self.d = Dashboard()
        self.addCleanup(self.d.close)
        self.d.start()
        self.admin = self.d.ready_admin()
        self.d.add_client("aaa", self.admin)

    def stored(self, **change):
        """The client's record, after an optional change (None removes a field)."""
        f = self.d.state / "clients.json"
        cs = json.loads(f.read_text(encoding="utf-8"))
        if change:
            cs["aaa"].update(change)
            cs["aaa"] = {k: v for k, v in cs["aaa"].items() if v is not None}
            f.write_text(json.dumps(cs), encoding="utf-8")
        return cs["aaa"]

    def issued(self, hours_ago):
        self.stored(pw_temp_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - hours_ago * self.HOUR)))

    def sign_in(self, pw=A["temp"]):
        return self.d.post("/aaa/api/login", {"email": A["email"], "password": pw})

    def listed(self):
        r = self.d.post("/api/admin/clients/aaa", {}, self.admin)
        self.assertEqual(r.status, 200)
        return r.json()["client"]

    def test_works_for_three_days_only(self):
        self.issued(71)
        self.assertEqual(self.sign_in().status, 200)
        self.assertFalse(self.listed()["pw_expired"])
        self.issued(73)
        r = self.sign_in()
        self.assertEqual(r.status, 403)
        self.assertIn("اطلب من المدير", r.json()["error"])
        self.assertIsNone(r.cookie("ataa_client")[0])
        self.assertTrue(self.listed()["pw_expired"])

    def test_a_wrong_password_says_nothing_about_it(self):
        self.issued(73)
        r = self.sign_in("Not-the-password-9")
        self.assertEqual(r.status, 401)
        self.assertNotIn("المؤقتة", r.json()["error"])

    def test_an_open_session_cannot_use_it_later(self):
        s = {"ataa_client": self.sign_in().cookie("ataa_client")[0]}
        self.issued(73)
        self.assertEqual(self.d.get("/aaa/password", s).location, "/aaa/login")
        self.assertEqual(self.d.post("/aaa/api/password", {"new": A["pw"]}, s).status, 401)

    def test_a_new_one_starts_again(self):
        self.issued(73)
        r = self.d.post("/api/admin/clients/aaa/password", {"password": "Another-temporary-5"}, self.admin)
        self.assertEqual(r.status, 200)
        self.assertFalse(self.listed()["pw_expired"])
        self.assertEqual(self.sign_in("Another-temporary-5").status, 200)

    def test_the_clients_own_password_does_not_expire(self):
        s = {"ataa_client": self.sign_in().cookie("ataa_client")[0]}
        self.assertEqual(self.d.post("/aaa/api/password", {"new": A["pw"]}, s).status, 200)
        self.assertNotIn("pw_temp_at", self.stored())
        self.issued(500)
        self.assertEqual(self.sign_in(A["pw"]).status, 200)
        self.assertFalse(self.listed()["pw_expired"])

    def test_earlier_accounts_count_from_the_first_start(self):
        self.stored(pw_temp_at=None, created_at="2026-01-01T00:00:00Z")
        self.d.stop()
        self.d.start()
        first = self.stored()["pw_temp_at"]
        self.assertEqual(self.sign_in().status, 200)
        time.sleep(1.1)
        self.d.stop()
        self.d.start()
        self.assertEqual(self.stored()["pw_temp_at"], first, "a restart must not extend it")
        self.issued(73)
        self.assertEqual(self.sign_in().status, 403)


class RepeatedAttempts(Fresh):
    def tries(self, path, body, n, cookies=None, **h):
        return [self.d.post(path, body, cookies, **h).status for _ in range(n)]

    def test_client_sign_in_is_blocked(self):
        bad, good = {"email": A["email"], "password": "wrong-password-1"}, {"email": A["email"], "password": A["pw"]}
        self.assertEqual(self.tries("/aaa/api/login", bad, 7), [401] * 5 + [429] * 2)
        self.assertEqual(self.d.post("/aaa/api/login", good).status, 429, "blocked even with the right password")
        self.assertTrue(self.client_open(self.a), "an open session is not affected")
        self.assertEqual(self.d.post("/aaa/api/login", good, X_Real_IP="192.0.2.7").status, 200, "another address is not affected")

    def test_admin_sign_in_is_blocked(self):
        for ip, body in (("192.0.2.1", {"email": ADMIN_EMAIL, "password": "wrong-password-1"}), ("192.0.2.2", {"email": "other@example.test", "password": ADMIN_PW})):
            self.assertEqual(self.tries("/api/admin/login", body, 6, X_Real_IP=ip), [401] * 5 + [429])
            self.assertIsNone(self.d.admin_login(X_Real_IP=ip))

    def test_link_attempts_are_blocked(self):
        self.assertEqual(self.tries("/aaa/api/connect", {"key": "k", "secret": "s"}, 6, self.a), [400] * 5 + [429])

    def test_same_answer_for_wrong_email_and_wrong_password(self):
        r = [self.d.post("/aaa/api/login", b) for b in ({"email": A["email"], "password": "wrong-password-1"}, {"email": "no@example.test", "password": A["pw"]})]
        self.assertEqual((r[0].status, r[0].text), (r[1].status, r[1].text))


class RestoredFromACopy(Fresh):
    def test_server_starts_and_everyone_signs_in_again(self):
        cfg = {"ATAA_BACKUP_DIR": str(self.d.root / "copies")}
        run = lambda *a: subprocess.run([sys.executable, "-I", str(REPO / "tools/backup.py"), *map(str, a)], env={**self.d.env, **cfg}, check=True, capture_output=True)
        run("create")
        copy = next((self.d.root / "copies").glob("*.tar.gz"))
        run("restore", copy, "--target", self.d.root / "restored")
        self.d.stop()
        shutil.rmtree(self.d.state)
        shutil.copytree(self.d.root / "restored/state", self.d.state)
        self.d.start()
        self.assertFalse(self.client_open(self.a) or self.admin_open(self.admin))
        self.assertTrue(self.client_open(self.d.client_login("aaa")) and self.admin_open(self.d.admin_login()))


class OtherSites(Fresh):
    def test_posts_from_other_origins_are_refused(self):
        self.d.ready_client("bbb", self.admin)
        both = {**self.admin, **self.a}
        host = f"127.0.0.1:{self.d.port}"
        posts = [("/api/admin/login", {"email": ADMIN_EMAIL, "password": ADMIN_PW}), ("/api/admin/logout", {}), ("/api/admin/password", {"current": ADMIN_PW, "new": "Another-pass-55"}),
                 ("/api/admin/clients", {"id": "ccc"}), ("/api/admin/clients/bbb", {"disabled": True}), ("/api/admin/clients/bbb/password", {"password": "Another-pass-55"}),
                 ("/api/admin/clients/bbb/sync", {}), ("/api/admin/clients/bbb/delete", {}), ("/aaa/api/login", {"email": A["email"], "password": A["pw"]}),
                 ("/aaa/api/logout", {}), ("/aaa/api/refresh", {}), ("/aaa/api/status", {}), ("/aaa/api/password", {"current": A["pw"], "new": "Another-pass-55"}),
                 ("/aaa/api/connect", {"key": "k", "secret": "s"})]
        for origin in ("https://other.example", "null", "http://127.0.0.1", f"http://{host}.other.example", f"http://other.example/{host}", f"http://{host}@other.example"):
            for path, body in posts:
                with self.subTest(origin=origin, path=path):
                    r = self.d.post(path, body, both, Origin=origin)
                    self.assertEqual((r.status, r.json()["error"]), (403, "origin"))
                    self.assertIsNone(r.header("Set-Cookie"))
        self.assertTrue(self.client_open(self.a) and self.admin_open(self.admin))
        self.assertEqual(self.d.ataa.calls, [])
        self.assertIsNotNone(self.d.client_login("bbb"))
        self.assertEqual(self.d.post("/aaa/api/status", {}, self.a, Origin=f"http://{host}").status, 200, "the site itself still works")

    def test_no_reply_allows_other_origins(self):
        for r in (self.d.get("/aaa/data/tenants.json", self.a, Origin="https://other.example"), self.d.request("OPTIONS", "/aaa/api/login", headers={"Origin": "https://other.example"})):
            self.assertIsNone(r.header("Access-Control-Allow-Origin"))

    def test_changes_do_not_happen_on_get(self):
        for path in ("/api/admin/clients/aaa/delete", "/aaa/api/refresh", "/aaa/api/logout", "/api/admin/logout"):
            self.d.get(path, {**self.admin, **self.a})
        self.assertTrue(self.client_open(self.a) and self.admin_open(self.admin))
        self.assertEqual(self.d.ataa.calls, [])

    def test_pages_cannot_be_framed_or_cached(self):
        for path, s in (("/admin", None), ("/admin", self.admin), ("/aaa/login", None), ("/aaa/report", self.a)):
            r = self.d.get(path, s)
            self.assertEqual((r.header("X-Frame-Options"), r.header("X-Content-Type-Options"), r.header("Cache-Control")), ("DENY", "nosniff", "no-store"), path)


if __name__ == "__main__":
    unittest.main()
