"""اختبارات فحص السلامة والتنبيه. الويبهوك هنا مستمع محلي على 127.0.0.1، ولا يُرسل شيء إلى الخارج."""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

TOOL = Path(__file__).resolve().parent.parent / "tools" / "healthcheck.py"
spec = importlib.util.spec_from_file_location("ataa_health_t", TOOL)
H = importlib.util.module_from_spec(spec)
spec.loader.exec_module(H)
B = H.B
SYNC = "ataa-dashboard-sync.service"


class Local(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.server.gets.append(self.path)
        self.send_response(self.server.app_code)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        self.server.posts.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(self.server.hook_code)
        self.send_header("Location", "/elsewhere")
        self.send_header("Content-Length", "0")
        self.end_headers()


class Base(unittest.TestCase):
    def setUp(self):
        self.t = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.t, True)
        self.srv = HTTPServer(("127.0.0.1", 0), Local)
        self.srv.gets, self.srv.posts, self.srv.app_code, self.srv.hook_code = [], [], 200, 200
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.port = self.srv.server_address[1]
        self.state, self.keys, self.out, self.dir = (self.t / x for x in ("state", "keys", "data", "backups"))
        for d in (self.state, self.keys, self.out):
            d.mkdir()
        (self.state / "clients.json").write_text("{}")
        self.hook = self.t / "hook"
        self.url = f"http://127.0.0.1:{self.port}/hook/SECRET-TOKEN"
        self.hook.write_text(f"# تعليق\n{self.url}\n")
        env = {"ATAA_STATE": self.state, "ATAA_KEYS_DIR": self.keys, "ATAA_OUT": self.out, "ATAA_BACKUP_DIR": self.dir,
               "ATAA_PORT": self.port, "ATAA_ALERT_STATE": self.t / "alerts", "ATAA_ALERT_WEBHOOK_FILE": self.hook,
               "ATAA_HEALTH_MIN_FREE_MB": "0"}
        self.env = {k: str(v) for k, v in env.items()}
        for p in (mock.patch.dict(os.environ, self.env), mock.patch.object(H, "APP_WAIT", 0)):
            p.start()
            self.addCleanup(p.stop)
        self.client("alpha", 1)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            B.create(B.config())

    def client(self, cid, age_h=None, key_age_h=48):
        k = self.keys / f"{cid}.env"
        k.write_text("ATAA-ENC-1 0011223344556677 QUJD\n")
        t = time.time() - key_age_h * 3600
        os.utime(k, (t, t))
        if age_h is not None:
            d = self.out if cid == "dev" else self.out / "tenants" / cid
            d.mkdir(parents=True, exist_ok=True)
            at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - age_h * 3600))
            (d / "meta.json").write_text(json.dumps({"synced_at": at, "entity_name": "جهة سرية"}))

    def run_cli(self, *a):
        o = io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(o):
            rc = H.main([str(x) for x in a])
        return rc, o.getvalue()

    def env_set(self, **kw):
        p = mock.patch.dict(os.environ, {k: str(v) for k, v in kw.items()})
        p.start()
        self.addCleanup(p.stop)

    def age_backup(self, h):
        for p in list(self.dir.glob("ataa-backup-*")):
            new = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(time.time() - h * 3600))
            p.rename(p.with_name(f"ataa-backup-{new}" + p.name[len("ataa-backup-20260101T000000Z"):]))

    @property
    def sent(self):
        return [x["text"] for x in self.srv.posts]


class Checks(Base):
    def bad(self, says):
        rc, out = self.run_cli("check", "--no-alert")
        self.assertEqual(rc, 1, out)
        self.assertIn(says, out)
        return out

    def test_healthy(self):
        self.client("dev", 3)
        self.assertEqual(self.run_cli("check"), (0, "كل الفحوص سليمة\n"))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.srv.gets, ["/admin"])

    def test_app_errors_and_down(self):
        self.srv.app_code = 500
        self.bad("HTTP 500")
        self.assertEqual(len(self.srv.gets), 3)
        with HTTPServer(("127.0.0.1", 0), Local) as s:
            free = s.server_address[1]
        self.env_set(ATAA_PORT=free)
        self.bad("ConnectionRefusedError")

    def test_app_restarting_is_not_a_failure(self):
        self.srv.app_code = 503
        with mock.patch.object(H.time, "sleep", side_effect=lambda s: setattr(self.srv, "app_code", 200)):
            self.assertEqual(self.run_cli("check")[0], 0)

    def test_stale_sync_and_limit(self):
        self.client("beta", 27)
        out = self.bad("العميل beta: آخر مزامنة ناجحة قبل 27 ساعة")
        self.assertNotIn("alpha", out)
        self.env_set(ATAA_HEALTH_SYNC_MAX_HOURS=30)
        self.assertEqual(self.run_cli("check")[0], 0)

    def test_never_synced(self):
        self.client("beta")
        self.bad("العميل beta: لم تتم له أي مزامنة ناجحة قط")

    def test_just_linked_is_a_note(self):
        self.client("beta", key_age_h=0.5)
        rc, out = self.run_cli("check")
        self.assertEqual(rc, 0)
        self.assertIn("beta: لم تتم أي مزامنة بعد", out)

    def test_broken_or_future_meta(self):
        self.client("beta", -48)
        self.bad("beta: تعذّرت معرفة وقت آخر مزامنة")
        for text in ("{", "[]", '{"synced_at": null}', '{"synced_at": "yesterday"}'):
            (self.out / "tenants" / "beta" / "meta.json").write_text(text)
            self.bad("beta: تعذّرت معرفة وقت آخر مزامنة")

    def test_missing_keys_directory(self):
        shutil.rmtree(self.keys)
        self.bad("تعذّرت قراءة")

    def test_backup_old_missing_and_damaged(self):
        self.age_backup(5)
        B.archives(self.dir)[-1].write_bytes(b"damaged")
        self.bad("البصمة غير مطابقة")
        self.age_backup(30)
        self.bad("قبل 30 ساعة")
        shutil.rmtree(self.dir)
        self.bad("لا توجد أي نسخة احتياطية")

    def test_disk(self):
        self.env_set(ATAA_HEALTH_MIN_FREE_MB=999999999)
        self.assertEqual(self.bad("المساحة الحرة").count("المساحة الحرة"), 1)

    def test_bad_setting_is_reported(self):
        self.env_set(ATAA_HEALTH_SYNC_MAX_HOURS="abc")
        self.bad("ATAA_HEALTH_SYNC_MAX_HOURS")

    def test_no_alert_changes_nothing(self):
        self.client("beta")
        self.bad("beta")
        self.assertEqual(self.sent, [])
        self.assertFalse((self.t / "alerts").exists())


class Alerts(Base):
    def test_once_then_recovery_once(self):
        self.client("beta", 40)
        for _ in range(3):
            self.assertEqual(self.run_cli("check")[0], 1)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("عملاء بياناتهم أقدم من الحد: 1", self.sent[0])
        self.client("beta", 1)
        for _ in range(2):
            self.assertEqual(self.run_cli("check")[0], 0)
        self.assertEqual(len(self.sent), 2)
        self.assertIn("زالت المشكلات", self.sent[1])
        self.client("beta", 40)
        self.run_cli("check")
        self.assertEqual(len(self.sent), 3)

    def test_message_has_no_client_data_or_secret(self):
        self.client("beta", 40)
        self.client("gamma")
        self.age_backup(1)
        B.archives(self.dir)[-1].write_bytes(b"damaged")
        self.srv.app_code = 500
        self.env_set(ATAA_HEALTH_MIN_FREE_MB=999999999)
        rc, out = self.run_cli("check")
        self.assertEqual(self.sent[0].count("\n- "), 5)
        self.assertIn("beta", out)
        for word in ("beta", "gamma", "alpha", "جهة سرية", "ATAA-ENC", "SECRET-TOKEN", str(self.t), "/", "ataa-backup"):
            self.assertNotIn(word, self.sent[0])
        self.assertNotIn("SECRET-TOKEN", out)

    def test_new_problem_alerts_again_and_partial_recovery_is_quiet(self):
        self.client("beta", 40)
        self.run_cli("check")
        self.age_backup(30)
        self.run_cli("check")
        self.assertEqual(len(self.sent), 2)
        self.assertIn("أقدم من الحد", self.sent[1])
        self.assertIn("نسخة احتياطية", self.sent[1])
        self.client("beta", 1)
        self.run_cli("check")
        self.assertEqual(len(self.sent), 2)

    def test_reminder(self):
        self.client("beta", 40)
        self.run_cli("check")
        now = time.time()
        with mock.patch.object(H.time, "time", return_value=now + 25 * 3600), mock.patch.object(H, "check_backup", return_value=[]):
            self.run_cli("check")
            self.run_cli("check")
            self.assertEqual(len(self.sent), 2)
            self.env_set(ATAA_ALERT_REPEAT_HOURS=0)
            with mock.patch.object(H.time, "time", return_value=now + 99 * 3600):
                self.run_cli("check")
        self.assertEqual(len(self.sent), 2)

    def test_failed_delivery_is_retried(self):
        self.client("beta", 40)
        self.srv.hook_code = 500
        rc, out = self.run_cli("check")
        self.assertIn("تعذّر إرسال التنبيه إلى الويبهوك: HTTP 500", out)
        self.assertNotIn("SECRET-TOKEN", out)
        self.srv.hook_code = 200
        self.run_cli("check")
        self.run_cli("check")
        self.assertEqual(len(self.sent), 2)
        self.client("beta", 1)
        self.srv.hook_code = 500
        self.run_cli("check")
        self.srv.hook_code = 200
        self.run_cli("check")
        self.run_cli("check")
        self.assertEqual([("زالت" in x) for x in self.sent], [False, False, True, True])

    def test_redirect_is_not_followed(self):
        self.srv.hook_code = 302
        rc, out = self.run_cli("test-alert")
        self.assertEqual(rc, 1)
        self.assertIn("HTTP 302", out)
        self.assertEqual(self.srv.gets, [])

    def test_no_webhook_logs_only(self):
        self.hook.unlink()
        self.client("beta", 40)
        rc, out = self.run_cli("check")
        self.assertIn("العميل beta", out)
        rc, out = self.run_cli("test-alert")
        self.assertEqual(rc, 0)
        self.assertIn("لا يوجد ويبهوك مضبوط", out)
        self.assertEqual(self.sent, [])

    def test_bad_webhook_file(self):
        for text in ("http://example.invalid/SECRET-TOKEN", "SECRET-TOKEN", "https://", "https://a.invalid/1\nhttps://b.invalid/2"):
            self.hook.write_text(text)
            rc, out = self.run_cli("test-alert")
            self.assertEqual(rc, 1, text)
            self.assertIn("رابط https واحداً", out)
            self.assertNotIn("SECRET-TOKEN", out)
        self.env_set(ATAA_ALERT_WEBHOOK_FILE=TOOL)
        self.assertIn("داخل المستودع", self.run_cli("test-alert")[1])

    def test_test_alert(self):
        self.env_set(ATAA_ALERT_NAME="خادم التجربة")
        self.assertEqual(self.run_cli("test-alert")[0], 0)
        self.assertIn("خادم التجربة: رسالة تجريبية", self.sent[0])

    def test_unusable_state_still_alerts(self):
        (self.t / "file").write_text("")
        self.env_set(ATAA_ALERT_STATE=self.t / "file" / "x")
        self.client("beta", 40)
        rc, out = self.run_cli("check")
        self.assertEqual(rc, 1)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("تعذّر حفظ حالة التنبيهات", out)

    def test_crash_in_a_check_is_an_alert(self):
        with mock.patch.object(H, "check_disk", side_effect=RuntimeError("SECRET-TOKEN")):
            rc, out = self.run_cli("check")
        self.assertEqual(rc, 1)
        self.assertIn("تعذّر إكمال فحص السلامة", self.sent[0])
        self.assertNotIn("SECRET-TOKEN", out + self.sent[0])


class Units(Base):
    def systemctl(self, active, result, rc=0):
        r = subprocess.CompletedProcess([], rc, f"ActiveState={active}\nResult={result}\n", "")
        return mock.patch.object(H.subprocess, "run", return_value=r)

    def test_onfailure_shares_state_with_health_check(self):
        for _ in range(2):
            self.assertEqual(self.run_cli("unit-failed", SYNC)[0], 0)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("فشل تشغيل: المزامنة اليومية", self.sent[0])
        with self.systemctl("failed", "exit-code"):
            rc, out = self.run_cli("check")
            self.assertEqual(rc, 1)
            self.assertNotIn("كل الفحوص سليمة", out)
        with self.systemctl("activating", "success"):
            self.run_cli("check")
        with mock.patch.object(H.subprocess, "run", side_effect=FileNotFoundError):
            self.run_cli("check")
        self.assertEqual(len(self.sent), 1)
        with self.systemctl("inactive", "success"):
            self.assertEqual(self.run_cli("check")[0], 0)
            self.run_cli("check")
        self.assertEqual(len(self.sent), 2)
        self.assertIn("زالت المشكلات", self.sent[1])

    def test_undelivered_unit_alert_is_sent_by_next_check(self):
        self.srv.hook_code = 500
        self.assertEqual(self.run_cli("unit-failed", SYNC)[0], 1)
        self.srv.hook_code = 200
        with self.systemctl("failed", "exit-code"):
            self.run_cli("check")
        self.assertEqual(len(self.sent), 2)

    def test_invalid_unit_name(self):
        self.assertEqual(self.run_cli("unit-failed", "a b;c")[0], 2)
        self.assertEqual(self.sent, [])

    def test_as_a_command(self):
        """كما يستدعيه systemd: python3 -I وبلا ترميز محدد."""
        env = {**self.env, "PATH": os.environ["PATH"], "LC_ALL": "C"}
        r = subprocess.run([sys.executable, "-I", str(TOOL), "unit-failed", SYNC], env=env, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("المزامنة اليومية", r.stderr.decode("utf-8"))
        self.assertEqual(len(self.sent), 1)


if __name__ == "__main__":
    unittest.main()
