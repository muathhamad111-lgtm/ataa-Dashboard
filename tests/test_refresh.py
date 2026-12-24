"""How often and how many syncs run. Run: python3 -m unittest discover tests"""
import json
import subprocess
import sys
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from tests.helpers import APP, CLIENTS, PLATFORM, Dashboard, load_tool


class Refresh(unittest.TestCase):
    ENV = {"ATAA_COOLDOWN": "600", "ATAA_FAIL_COOLDOWN": "60"}

    def setUp(self):
        self.d = Dashboard(**self.ENV)
        self.addCleanup(self.d.close)
        self.d.start()
        self.admin = self.d.ready_admin()
        self.a = self.d.ready_client("aaa", self.admin)

    def refresh(self, cid="aaa", s=None):
        return self.d.post(f"/{cid}/api/refresh", {}, s or self.a)

    def state(self, cid="aaa"):
        return self.d.post(f"/{cid}/api/status", {}, self.admin).json()["sync"]

    def aged(self, sec, cid="aaa"):
        """Makes the last successful sync look `sec` seconds old."""
        f = self.d.out / f"tenants/{cid}/meta.json"
        at = (datetime.now(timezone.utc) - timedelta(seconds=sec)).isoformat(timespec="seconds").replace("+00:00", "Z")
        f.write_text(json.dumps({**json.loads(f.read_text()), "synced_at": at}))

    def until(self, ok, msg):
        end = time.time() + 15
        while not ok():
            self.assertLess(time.time(), end, msg)
            time.sleep(0.05)


class Cooldown(Refresh):
    def test_after_a_successful_sync(self):
        self.assertAlmostEqual(self.d.sync("aaa", self.a)["sync"]["wait"], 600, delta=5)  # a busy machine may answer a second later
        n = len(self.d.ataa.calls)
        for r in (self.refresh(), self.refresh(s=self.admin), self.d.post("/api/admin/clients/aaa/sync", {}, self.admin)):
            self.assertEqual(r.status, 429)
            self.assertIn(r.json()["wait"], range(590, 601))
            self.assertEqual(r.json()["error"], "حُدّثت البيانات قبل قليل. يمكنك التحديث بعد 10 دقائق.")
        self.assertEqual(len(self.d.ataa.calls), n)
        row = self.d.get("/admin/clients", self.admin).json()["clients"][0]
        self.assertIn(row["sync"]["wait"], range(590, 601))
        self.d.stop()
        self.d.start()
        self.assertEqual(self.refresh().status, 429, "a restart does not cancel it")
        self.aged(200)
        self.assertEqual(self.refresh().json()["error"], "حُدّثت البيانات قبل قليل. يمكنك التحديث بعد 7 دقائق.")
        self.aged(601)
        self.assertEqual(self.refresh().status, 202)

    def test_other_clients_are_not_affected(self):
        b = self.d.ready_client("bbb", self.admin)
        self.d.sync("aaa", self.a)
        self.d.sync("bbb", b)

    def test_shorter_after_a_failure(self):
        self.d.ataa.fail = True
        st = self.d.sync("aaa", self.a)["sync"]
        self.assertEqual((st["error"], st["wait"]), ("failed", 60))
        r = self.refresh()
        self.assertEqual((r.status, r.json()["error"]), (429, "تعذّرت آخر محاولة. يمكنك التحديث بعد دقيقة."))

    def test_time_in_the_future_does_not_block(self):
        self.d.sync("aaa", self.a)
        self.aged(-86400)
        self.assertEqual(self.refresh().status, 202)

    def test_daily_sync_is_not_held(self):
        self.d.sync("aaa", self.a)
        n = len(self.d.ataa.calls)
        self.assertEqual(subprocess.run([sys.executable, "-I", str(APP), "all"], env=self.d.env, cwd=self.d.root, capture_output=True).returncode, 0)
        self.assertGreater(len(self.d.ataa.calls), n)

    def test_removed_client_leaves_no_wait(self):
        self.d.sync("aaa", self.a)
        self.assertEqual(self.d.post("/api/admin/clients/aaa/delete", {}, self.admin).status, 200)
        self.d.sync("aaa", self.d.ready_client("aaa", self.admin))

    def test_new_key_syncs_at_once_and_the_same_key_waits(self):
        app = load_tool("app", **{k: v for k, v in self.d.env.items() if k.startswith("ATAA_")})
        app.log = lambda *a: None
        app.probe = lambda *a: (self.d.ataa.base, None, None)  # the platform check itself is covered in test_key_hosts
        srv = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.d.sync("aaa", self.a)
        self.d.port = srv.server_address[1]
        c, n = CLIENTS["aaa"], len(self.d.ataa.calls)
        link = lambda key: self.d.post("/aaa/api/connect", {"key": key, "secret": c["secret"]}, self.a).status
        for _ in range(3):
            self.assertEqual(link(c["key"]), 200)
            self.d.wait_sync("aaa", self.a)
        self.assertEqual(len(self.d.ataa.calls), n)
        self.assertEqual(link("KEY-changed"), 200)
        self.until(lambda: len(self.d.ataa.calls) > n, "the new key did not start a sync")
        self.d.wait_sync("aaa", self.a)


class Together(Refresh):
    ENV = {"ATAA_COOLDOWN": "600", "ATAA_FAIL_COOLDOWN": "0"}

    def busy(self):
        """Two clients syncing, held open by the stand-in platform."""
        self.d.ready_client("bbb", self.admin)
        self.d.ataa.gate.clear()
        self.addCleanup(self.d.ataa.gate.set)
        for cid in ("aaa", "bbb"):
            self.assertEqual(self.refresh(cid, self.admin).status, 202)
        self.until(lambda: {k for k, _ in self.d.ataa.calls} == {CLIENTS[c]["key"] for c in ("aaa", "bbb")}, "two syncs did not start")

    def third(self):
        with mock.patch.dict(CLIENTS, ccc={**CLIENTS["aaa"], "name": "Client Gamma", "email": "gamma@example.test"}):
            self.d.ready_client("ccc", self.admin)

    def test_a_third_waits_for_its_turn(self):
        self.busy()
        self.third()
        n = len(self.d.ataa.calls)
        self.assertEqual(self.refresh("ccc", self.admin).status, 202)
        self.until(lambda: (self.state("ccc")["progress"] or {}).get("phase") == "waiting", "not shown as waiting")
        self.assertTrue(self.state("ccc")["running"])
        self.assertEqual(self.refresh("ccc", self.admin).json()["started"], False)
        time.sleep(1.2)
        self.assertEqual(len(self.d.ataa.calls), n)
        self.d.ataa.gate.set()
        self.d.wait_sync("ccc", self.admin)
        self.assertTrue((self.d.out / "tenants/ccc/meta.json").exists())

    def test_daily_sync_counts_too(self):
        self.busy()
        n = len(self.d.ataa.calls)
        self.third()
        daily = subprocess.Popen([sys.executable, "-I", str(APP), "all"], env=self.d.env, cwd=self.d.root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(daily.wait)
        self.addCleanup(self.d.ataa.gate.set)
        self.until(lambda: (self.state("ccc")["progress"] or {}).get("phase") == "waiting", "the daily sync did not wait")
        self.assertEqual(len(self.d.ataa.calls), n)
        self.d.ataa.gate.set()
        self.assertEqual(daily.wait(30), 0)
        self.assertTrue((self.d.out / "tenants/ccc/meta.json").exists())

    def test_client_removed_while_waiting(self):
        self.busy()
        self.third()
        self.assertEqual(self.refresh("ccc", self.admin).status, 202)
        self.until(lambda: (self.state("ccc")["progress"] or {}).get("phase") == "waiting", "not waiting")
        self.assertEqual(self.d.post("/api/admin/clients/ccc/delete", {}, self.admin).status, 200)
        again = {"id": "ccc", "name": "Next", "email": "next@example.test", "platform": PLATFORM, "password": "Next-temporary-1"}
        self.assertEqual(self.d.post("/api/admin/clients", again, self.admin).status, 200)
        self.assertFalse((self.d.out.parent / "progress/ccc.json").exists())
        self.assertNotIn(True, [self.state("ccc")["running"]])


if __name__ == "__main__":
    unittest.main()
