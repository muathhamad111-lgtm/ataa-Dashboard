"""Limits on repeated sign-in attempts. Run: python3 -m unittest discover tests"""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import ADMIN_EMAIL, ADMIN_PW, CLIENTS, Dashboard, load_tool

A = CLIENTS["aaa"]
AT = load_tool("attempts")


class Clock(unittest.TestCase):
    """The rules alone, with a clock the test moves."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path = Path(t.name) / "login-attempts.json"
        self.now = 1_800_000_000.0
        p = mock.patch.object(AT.time, "time", lambda: self.now)
        p.start()
        self.addCleanup(p.stop)
        self.logged = []
        self.at = self.open()

    def open(self):
        return AT.Attempts(self.path, lambda *a: self.logged.append(a))

    def wrong(self, ip, account="a@example.test", scope="aaa"):
        """Seconds to wait, 0 when the attempt was allowed (and counted)."""
        return self.at.reserve(ip, scope, account)[1]

    def right(self, ip, account="a@example.test", scope="aaa"):
        ticket, wait = self.at.reserve(ip, scope, account)
        if ticket:
            self.at.success(ticket)
        return wait

    def many(self, n, account="a@example.test"):
        for i in range(n):
            while self.wrong(f"198.51.{i // 250}.{i % 250}", account):
                self.now += 1

    def test_address_window(self):
        self.assertEqual([self.wrong("192.0.2.1", f"{i}@example.test") for i in range(6)], [0] * 5 + [900])
        self.now += 600
        self.assertEqual(self.wrong("192.0.2.1"), 300)
        self.now += 300
        self.assertEqual(self.wrong("192.0.2.1"), 0)

    def test_ipv6_counts_as_one_network(self):
        r = [self.wrong(f"2001:db8:1:2:{i:x}::{i:x}", f"{i}@example.test") for i in range(1, 7)]
        self.assertEqual(r, [0] * 5 + [900])
        self.assertEqual(self.wrong("2001:db8:1:3::1"), 0, "the next network is separate")
        self.assertEqual(AT.network("::ffff:192.0.2.9"), "192.0.2.9")
        self.assertEqual(AT.network("fe80::1%en0"), "fe80::/64")
        self.assertEqual(AT.network("not an address"), "not an address")

    def test_account_slows_down_and_never_closes(self):
        waits = []
        for i in range(20):
            ip = f"198.51.100.{i}"
            w = self.wrong(ip)
            waits.append(w)
            self.now += w
            if w:
                self.assertEqual(self.wrong(ip), 0, "allowed once the wait is over")
        self.assertEqual(waits, [0] * 10 + [5, 10, 20, 40] + [60] * 6)

    def test_refused_attempts_do_not_extend_the_wait(self):
        self.many(10)
        self.assertEqual([self.wrong(f"203.0.113.{i}") for i in range(50)], [5] * 50)
        self.now += 5
        self.assertEqual(self.right("203.0.113.99"), 0)

    def test_owner_is_not_held_up_by_others(self):
        self.assertEqual(self.right("192.0.2.50"), 0)
        self.many(40)
        self.assertGreater(self.wrong("203.0.113.1"), 0)
        self.assertEqual(self.right("192.0.2.50"), 0)
        self.assertGreater(self.wrong("203.0.113.1"), 0, "the owner's sign-in does not clear what others tried")
        self.assertEqual([self.wrong("192.0.2.50") for _ in range(6)][:5], [0] * 5)
        self.assertGreater(self.wrong("192.0.2.50"), 0, "a known address keeps its own limit")

    def test_accounts_and_clients_are_separate(self):
        self.many(12)
        self.assertEqual(self.wrong("203.0.113.1", "b@example.test"), 0)
        self.assertEqual(self.wrong("203.0.113.1", scope="bbb"), 0)

    def test_success_gives_back_its_own_attempt_only(self):
        for _ in range(4):
            self.wrong("192.0.2.1")
        for _ in range(3):
            self.assertEqual(self.right("192.0.2.1"), 0)
        self.assertEqual([self.wrong("192.0.2.1") for _ in range(2)], [0, 900])

    def test_forgotten_after_an_hour(self):
        self.many(14)
        self.now += 3601
        self.assertEqual([self.wrong(f"203.0.113.{i}") for i in range(10)], [0] * 10)

    def test_kept_after_a_restart_without_names_or_addresses(self):
        self.right("192.0.2.50")
        self.many(14)
        for _ in range(5):
            self.wrong("192.0.2.1", "x@example.test")
        self.at = self.open()
        self.assertGreater(self.wrong("192.0.2.1", "x@example.test"), 800)
        self.assertGreater(self.wrong("203.0.113.1"), 0)
        self.assertEqual(self.right("192.0.2.50"), 0)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        for v in ("192.0.2", "198.51", "example.test"):
            self.assertNotIn(v, self.path.read_text())

    def test_damaged_file_starts_again_and_still_counts(self):
        for body in (b"", b"{", b"[]", b"null", b"\xff\xfe", b'{"addresses":[],"accounts":{},"known":{}}', b'{"addresses":{"a":5},"accounts":{},"known":{}}',
                     b'{"addresses":{},"accounts":{"a":[1]},"known":{}}', b'{"addresses":{},"accounts":{},"known":{"a":[1]}}', b" " * (AT.MAX_BYTES + 1)):
            with self.subTest(body[:40]):
                self.path.write_bytes(body)
                self.logged.clear()
                self.at = self.open()
                self.assertEqual(len(self.logged), 1)
                self.assertEqual([self.wrong("192.0.2.1", f"{i}@example.test") for i in range(6)], [0] * 5 + [900])
                self.assertEqual(self.open().addresses, self.at.addresses, "the file is good again")

    def test_odd_numbers_in_the_file_do_not_lengthen_a_wait(self):
        c = AT.tag("account", "aaa", "a@example.test")
        self.path.write_text('{"addresses":{},"accounts":{"%s":[1e300,9e99],"b":[NaN,1],"d":[Infinity,1]},"known":{}}' % c)
        self.at = self.open()
        self.assertEqual(self.wrong("203.0.113.1"), 60)

    def test_unwritable_folder_does_not_stop_sign_in(self):
        self.at.path = self.path / "nowhere" / "x.json"
        self.path.write_text("a file, not a folder")
        self.assertEqual([self.wrong("192.0.2.1", f"{i}@example.test") for i in range(6)], [0] * 5 + [900])

    def test_file_stays_small(self):
        self.many(20)
        with mock.patch.object(AT, "MAX_ROWS", 50):
            for i in range(300):
                self.wrong(f"203.0.{i // 250}.{i % 250}", f"{i}@example.test")
            self.assertLessEqual(max(len(self.at.addresses), len(self.at.accounts)), 50)
        self.assertGreater(self.wrong("192.0.2.200"), 0, "other names do not push out the account being tried")


class Server(unittest.TestCase):
    def setUp(self):
        self.d = Dashboard()
        self.addCleanup(self.d.close)
        self.d.start()
        self.admin = self.d.ready_admin()
        self.a = self.d.ready_client("aaa", self.admin)
        self.paths = (("/aaa/api/login", A["email"], A["pw"]), ("/api/admin/login", ADMIN_EMAIL, ADMIN_PW))

    def sign_in(self, path, email, pw, ip):
        return self.d.post(path, {"email": email, "password": pw}, X_Real_IP=ip)

    def together(self, n, call):
        out, go = [], threading.Barrier(n)

        def one(i):
            go.wait()
            out.append(call(i).status)
        ts = [threading.Thread(target=one, args=(i,)) for i in range(n)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        return out

    def test_simultaneous_attempts(self):
        for path, email, _ in self.paths:
            with self.subTest(path + " one address"):
                r = self.together(40, lambda i: self.sign_in(path, "x@example.test", "wrong-password-1", "203.0.113.5"))
                self.assertEqual((r.count(401), r.count(429)), (5, 35))
            with self.subTest(path + " many addresses"):
                r = self.together(40, lambda i: self.sign_in(path, email, "wrong-password-1", f"198.51.100.{i}"))
                self.assertEqual((r.count(401), r.count(429)), (10, 30))

    def test_many_addresses_one_account(self):
        for path, email, pw in self.paths:
            for name in (email, "nobody@example.test"):
                with self.subTest(path=path, name=name):
                    r = [self.sign_in(path, name, "wrong-password-1", f"192.0.2.{i}") for i in range(12)]
                    self.assertEqual([x.status for x in r], [401] * 10 + [429] * 2)
                    self.assertEqual({x.text for x in r[:10]}, {r[0].text})
                    self.assertIn(int(r[11].header("Retry-After")), range(1, 6))
                    self.assertRegex(r[11].json()["error"], r"^محاولات كثيرة\. حاول بعد (ثانية|ثانيتين|\d ثوانٍ)\.$")
            self.assertEqual(self.sign_in(path, email, pw, "127.0.0.1").status, 200, "the owner's own address still opens")

    def test_block_survives_a_restart(self):
        for path, email, pw in self.paths:
            for _ in range(5):
                self.sign_in(path, email, "wrong-password-1", "203.0.113.5")
        self.d.stop()
        self.d.start()
        for path, email, pw in self.paths:
            self.assertEqual(self.sign_in(path, email, pw, "203.0.113.5").status, 429)
        (self.d.state / "login-attempts.json").write_text("{damaged")
        self.d.stop()
        self.d.start()
        for path, email, pw in self.paths:
            self.assertEqual(self.sign_in(path, email, pw, "203.0.113.5").status, 200)
            self.assertEqual([self.sign_in(path, email, "x", "203.0.113.6").status for _ in range(6)], [401] * 5 + [429])

    def test_any_characters_get_the_same_answer(self):
        for path, email, _ in self.paths:
            for name in ("بريد@example.test", "\ud800@example.test", "", None, ["x"], "a" * 5000):
                with self.subTest(path=path, name=str(name)[:20].encode("ascii", "replace")):
                    r = self.d.post(path, {"email": name, "password": "كلمة-1"}, X_Real_IP="203.0.113.%d" % (len(str(name)) % 200))
                    self.assertEqual(r.status, 401)

    def test_same_time_for_known_and_unknown_names(self):
        app = load_tool("app", **{k: v for k, v in self.d.env.items() if k.startswith("ATAA_")})
        self.assertEqual(app.NO_PW.split("$")[:4], app.hash_pw("x").split("$")[:4])
        seen = []
        real = app.check_pw
        app.check_pw = lambda pw, stored: seen.append(stored) or real(pw, stored)
        app.log = lambda *a: None
        srv = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.d.port = srv.server_address[1]
        for path, email, _ in self.paths:
            for name in (email, "nobody@example.test"):
                seen.clear()
                self.sign_in(path, name, "wrong-password-1", "192.0.2.77")
                self.assertEqual(len(seen), 1, "one password check for every answer")


if __name__ == "__main__":
    unittest.main()
