"""A state file that cannot be read is never treated as empty. Run: python3 -m unittest discover tests"""
import os
import subprocess
import sys
import unittest

from tests.helpers import ADMIN_EMAIL, ADMIN_PW, APP, CLIENTS, PLATFORM, Dashboard

A = CLIENTS["aaa"]
BROKEN = (b"", b"{cut", b"null", b"[]", b'{"aaa": 1}', b"\xff\xfe")


class Fresh(unittest.TestCase):
    def setUp(self):
        self.d = Dashboard()
        self.addCleanup(self.d.close)

    def init_admin(self):
        return subprocess.run([sys.executable, "-I", str(APP), "init-admin", "--email", ADMIN_EMAIL], env=self.d.env, capture_output=True, text=True, cwd=self.d.root)


class FirstStart(Fresh):
    def test_missing_files_are_a_normal_start(self):
        self.d.start()
        self.assertEqual(self.d.get("/admin").status, 200)
        self.assertEqual(self.d.get("/aaa/report").status, 404)
        admin = self.d.ready_admin()
        self.assertEqual(self.d.get("/admin/clients", admin).json()["clients"], [])
        self.d.add_client("aaa", admin)
        self.assertNotIn("ERROR", self.d.log())

    def test_setup_stops_before_writing(self):
        for name in ("admin.json", "clients.json"):
            f = self.d.state / name
            for bad in BROKEN:
                with self.subTest(file=name, content=bad):
                    f.write_bytes(bad)
                    r = self.init_admin()
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn(name, r.stderr)
                    self.assertNotIn("Traceback", r.stderr)
                    self.assertEqual({p.name: p.read_bytes() for p in self.d.state.iterdir()}, {name: bad})
            f.unlink()


class Unreadable(Fresh):
    def setUp(self):
        super().setUp()
        self.d.start()
        self.admin = self.d.ready_admin()
        self.a = self.d.ready_client("aaa", self.admin)

    def requests(self):
        d, new = self.d, {"id": "ccc", "name": "C", "email": "c@example.test", "platform": PLATFORM, "password": "Another-temp-3"}
        return {"add": lambda: d.post("/api/admin/clients", new, self.admin), "edit": lambda: d.post("/api/admin/clients/aaa", {"name": "N"}, self.admin),
                "delete": lambda: d.post("/api/admin/clients/aaa/delete", {}, self.admin), "list": lambda: d.get("/admin/clients", self.admin),
                "sign in": lambda: d.post("/aaa/api/login", {"email": A["email"], "password": A["pw"]}),
                "password": lambda: d.post("/aaa/api/password", {"current": A["pw"], "new": "Alpha-newer-pass-3"}, self.a),
                "report": lambda: d.get("/aaa/report", self.a), "data": lambda: d.get("/aaa/data/tenants.json", self.a)}

    def assertRefused(self, name, bad, requests):
        f = self.d.state / name
        good = f.read_bytes()
        f.write_bytes(bad)
        for what, send in requests.items():
            with self.subTest(file=name, content=bad, request=what):
                r = send()
                self.assertEqual(r.status, 503)
                self.assertNotIn(str(self.d.state), r.raw)
                self.assertEqual(f.read_bytes(), bad)
        self.assertTrue((self.d.keys / "aaa.env").exists())
        f.write_bytes(good)

    def test_clients_file(self):
        for bad in BROKEN:
            self.assertRefused("clients.json", bad, self.requests())
        self.assertEqual(self.d.get("/aaa/report", self.a).status, 200, "works again once the file is back")
        self.assertIn("ERROR state file unreadable", self.d.log())
        self.assertIn("clients.json", self.d.log())

    def test_admin_file(self):
        login = {"email": ADMIN_EMAIL, "password": ADMIN_PW}
        for bad in BROKEN + (b"{}",):
            self.assertRefused("admin.json", bad, {"page": lambda: self.d.get("/admin", self.admin), "list": lambda: self.d.get("/admin/clients", self.admin),
                                                   "sign in": lambda: self.d.post("/api/admin/login", login),
                                                   "password": lambda: self.d.post("/api/admin/password", {"current": ADMIN_PW, "new": "Admin-newer-pass-3"}, self.admin)})
        self.assertEqual(self.d.get("/admin/clients", self.admin).status, 200)
        self.assertIn("admin.json", self.d.log())

    @unittest.skipIf(os.geteuid() == 0, "root reads every file")
    def test_file_without_read_permission(self):
        for name, path in (("clients.json", "/aaa/report"), ("session.key", "/aaa/report"), ("admin.json", "/admin")):
            f = self.d.state / name
            good = f.read_bytes()
            f.chmod(0)
            self.assertEqual(self.d.get(path, self.a).status, 503, name)
            f.chmod(0o600)
            self.assertEqual(f.read_bytes(), good)
        self.assertEqual(self.d.get("/aaa/report", self.a).status, 200)

    def test_server_starts_and_explains(self):
        (self.d.state / "clients.json").write_bytes(b"{cut")
        self.d.stop()
        self.d.start()
        r = self.d.get("/aaa/report", self.a)
        self.assertEqual(r.status, 503)
        self.assertIn('"unavailable"', r.text)
        self.assertIn("clients: ERROR state file unreadable", self.d.log())


if __name__ == "__main__":
    unittest.main()
