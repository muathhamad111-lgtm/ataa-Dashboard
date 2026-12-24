"""اختبارات تشفير مفاتيح العملاء. كل القيم وهمية ومولّدة هنا، ولا يُقرأ أي ملف مفاتيح حقيقي.

التشغيل:  python3 -m unittest tests.test_keystore -v     (يلزم python3-cryptography)
"""
import contextlib
import importlib.util
import io
import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parent.parent / "tools"
HAS_CRYPTO = importlib.util.find_spec("cryptography") is not None
KEY, SECRET = "dummy-key-0001", "dummy-secret-0001"
PLAIN = f"ATAA_API_BASE=https://platform.invalid/api/v1/open\nATAA_API_KEY={KEY}\nATAA_API_SECRET={SECRET}\nATAA_ENTITY_NAME=جهة تجريبية\n"


def load(name):
    spec = importlib.util.spec_from_file_location(name + "_under_test", TOOLS / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        root = Path(t.name)
        self.keys, self.state, self.out = root / "keys", root / "state", root / "out" / "data"
        self.mk = root / "master" / "master.key"
        for d in (self.keys, self.state, self.out, self.mk.parent):
            d.mkdir(parents=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith("ATAA_")}
        env.update(ATAA_KEYS_DIR=str(self.keys), ATAA_STATE=str(self.state), ATAA_OUT=str(self.out))
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.K = load("keystore")

    def plain(self, cid="alpha", text=PLAIN, mode=0o600):
        p = self.keys / f"{cid}.env"
        p.write_text(text, encoding="utf-8")
        p.chmod(mode)
        return p

    def enable(self):
        os.environ["ATAA_MASTER_KEY_FILE"] = str(self.mk)
        if not self.mk.exists():
            self.assertEqual(self.cmd("generate"), 0, self.err)

    def cmd(self, name):
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            code = self.K.main([name])
        self.out_text, self.err = o.getvalue(), e.getvalue()
        for s in (KEY, SECRET):
            self.assertNotIn(s, self.out_text + self.err)
        return code

    def assertNoPlaintext(self):
        for p in self.keys.rglob("*"):
            if p.is_file():
                self.assertNotRegex(p.read_bytes().decode("latin1"), re.escape(KEY) + "|" + re.escape(SECRET) + "|ATAA_API", p.name)

    def run_tool(self, tool, *args):
        return subprocess.run([sys.executable, "-I", str(TOOLS / tool), *args], capture_output=True, text=True, timeout=60)


class Unset(Base):
    """ATAA_MASTER_KEY_FILE غير محدد: السلوك القديم كما هو، ولا حاجة إلى حزمة cryptography."""

    def test_write_and_read_plaintext_as_before(self):
        self.K.write(self.keys, "alpha", PLAIN)
        p = self.keys / "alpha.env"
        self.assertEqual(p.read_text(encoding="utf-8"), PLAIN)
        self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
        self.assertEqual(self.K.read(p, "alpha")["ATAA_API_SECRET"], SECRET)

    def test_one_warning(self):
        lines = []
        for _ in range(3):
            self.K.report(self.keys, lambda *a: lines.append(" ".join(map(str, a))))
        self.assertEqual(len(lines), 1)
        self.assertIn("WARNING: ATAA_MASTER_KEY_FILE is not set", lines[0])

    def test_empty_value_counts_as_unset(self):
        os.environ["ATAA_MASTER_KEY_FILE"] = ""
        self.assertIsNone(self.K.key_file())

    def test_commands_need_the_variable(self):
        self.plain()
        for c in ("generate", "migrate", "check", "rotate"):
            self.assertEqual(self.cmd(c), 1, c)
            self.assertIn("ATAA_MASTER_KEY_FILE", self.err)
        self.assertEqual((self.keys / "alpha.env").read_text(encoding="utf-8"), PLAIN)


class MasterKey(Base):
    def test_generate_mode_and_no_overwrite(self):
        old = os.umask(0)
        self.addCleanup(os.umask, old)
        self.enable()
        self.assertEqual(stat.S_IMODE(self.mk.stat().st_mode), 0o600)
        before = self.mk.read_bytes()
        self.assertNotIn(before.decode().strip(), self.out_text)
        self.assertEqual(self.cmd("generate"), 1)
        self.assertIn("already exists", self.err)
        self.assertEqual(self.mk.read_bytes(), before)

    def test_refuses_to_live_beside_the_data(self):
        for d in (self.keys, self.state):
            os.environ["ATAA_MASTER_KEY_FILE"] = str(d / "master.key")
            self.assertEqual(self.cmd("generate"), 1)
            self.assertIn("must live outside", self.err)
            self.assertFalse((d / "master.key").exists())

    def test_bad_master_key_never_falls_back_to_plaintext(self):
        os.environ["ATAA_MASTER_KEY_FILE"] = str(self.mk)
        cases = {"missing": None, "empty": (b"", 0o600), "short": (b"ab12\n", 0o600), "not hex": (b"z" * 64, 0o600),
                 "open to others": (b"a" * 64, 0o644)}
        for name, c in cases.items():
            with self.subTest(name):
                if c:
                    self.mk.write_bytes(c[0])
                    self.mk.chmod(c[1])
                with self.assertRaisesRegex(self.K.KeystoreError, "master key"):
                    self.K.write(self.keys, "alpha", PLAIN)
                self.assertEqual(list(self.keys.iterdir()), [])
                self.plain("beta")
                self.assertEqual(self.cmd("migrate"), 1)
                self.assertEqual((self.keys / "beta.env").read_text(encoding="utf-8"), PLAIN)
                (self.keys / "beta.env").unlink()

    def test_missing_package_fails_closed(self):
        self.enable()
        with mock.patch.dict(sys.modules, {"cryptography.hazmat.primitives.ciphers.aead": None}):
            with self.assertRaisesRegex(self.K.KeystoreError, "python3-cryptography"):
                self.K.write(self.keys, "alpha", PLAIN)
        self.assertEqual(list(self.keys.iterdir()), [])


@unittest.skipUnless(HAS_CRYPTO, "cryptography is not installed")
class Encrypted(Base):
    def setUp(self):
        super().setUp()
        self.enable()

    def swap_master(self):
        self.mk.write_text(os.urandom(32).hex() + "\n")

    def test_round_trip(self):
        self.K.write(self.keys, "alpha", PLAIN)
        p = self.keys / "alpha.env"
        self.assertNoPlaintext()
        self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
        self.assertEqual(self.K.read(p, "alpha"), {
            "ATAA_API_BASE": "https://platform.invalid/api/v1/open", "ATAA_API_KEY": KEY,
            "ATAA_API_SECRET": SECRET, "ATAA_ENTITY_NAME": "جهة تجريبية"})
        first = p.read_bytes()
        self.K.write(self.keys, "alpha", PLAIN)
        self.assertNotEqual(first, p.read_bytes())  # nonce جديد في كل كتابة

    def test_wrong_master_key(self):
        self.K.write(self.keys, "alpha", PLAIN)
        before = (self.keys / "alpha.env").read_bytes()
        self.swap_master()
        with self.assertRaisesRegex(self.K.KeystoreError, "different master key"):
            self.K.read(self.keys / "alpha.env", "alpha")
        with self.assertRaisesRegex(self.K.KeystoreError, "refusing to write"):
            self.K.write(self.keys, "beta", PLAIN)
        self.plain("gamma")
        for c in ("migrate", "rotate", "check"):  # لا يُشفَّر شيء بمفتاح خاطئ
            self.assertEqual(self.cmd(c), 1, c)
        self.assertEqual((self.keys / "alpha.env").read_bytes(), before)
        self.assertEqual((self.keys / "gamma.env").read_text(encoding="utf-8"), PLAIN)
        self.assertFalse((self.keys / "beta.env").exists())

    def test_any_changed_byte_is_rejected(self):
        self.K.write(self.keys, "alpha", PLAIN)
        p = self.keys / "alpha.env"
        good = p.read_bytes()
        for i in range(len(good) - 1):
            bad = bytearray(good)
            bad[i] = ord("A") if bad[i] != ord("A") else ord("B")
            p.write_bytes(bytes(bad))
            with self.assertRaises(self.K.KeystoreError, msg=f"byte {i}"):
                self.K.read(p, "alpha")
        for cut in (good[:-10], good[:30]):
            p.write_bytes(cut)
            with self.assertRaises(self.K.KeystoreError):
                self.K.read(p, "alpha")

    def test_swapped_client_file(self):
        self.K.write(self.keys, "alpha", PLAIN)
        (self.keys / "beta.env").write_bytes((self.keys / "alpha.env").read_bytes())
        with self.assertRaisesRegex(self.K.KeystoreError, "belongs to another client"):
            self.K.read(self.keys / "beta.env", "beta")
        self.assertEqual(self.cmd("check"), 1)

    def test_variable_lost_after_encryption(self):
        self.K.write(self.keys, "alpha", PLAIN)
        del os.environ["ATAA_MASTER_KEY_FILE"]
        with self.assertRaisesRegex(self.K.KeystoreError, "not set"):
            self.K.read(self.keys / "alpha.env", "alpha")
        with self.assertRaisesRegex(self.K.KeystoreError, "refusing to write plaintext"):
            self.K.write(self.keys, "beta", PLAIN)
        self.assertFalse((self.keys / "beta.env").exists())

    def test_plaintext_readable_until_migrated(self):
        p = self.plain()
        self.assertEqual(self.K.read(p, "alpha")["ATAA_API_KEY"], KEY)
        self.assertEqual(self.cmd("check"), 1)
        self.assertIn("still in plaintext", self.err)

    def test_migrate_twice_keeps_mode_and_owner(self):
        self.plain("alpha", mode=0o640)
        self.plain("beta")
        (self.keys / ".alpha.env.tmp").write_text(PLAIN, encoding="utf-8")  # كتابة قديمة انقطعت
        owner = [(s.st_uid, s.st_gid) for s in (p.stat() for p in sorted(self.keys.glob("*.env")))]
        self.assertEqual(self.cmd("migrate"), 0, self.err)
        self.assertIn("encrypted now: 2", self.out_text)
        self.assertNoPlaintext()
        self.assertEqual(sorted(p.name for p in self.keys.iterdir()), ["alpha.env", "beta.env"])
        self.assertEqual(stat.S_IMODE((self.keys / "alpha.env").stat().st_mode), 0o640)
        self.assertEqual([(s.st_uid, s.st_gid) for s in (p.stat() for p in sorted(self.keys.glob("*.env")))], owner)
        raw = (self.keys / "alpha.env").read_bytes()
        self.assertEqual(self.cmd("migrate"), 0)
        self.assertIn("encrypted now: 0; already encrypted: 2", self.out_text)
        self.assertEqual((self.keys / "alpha.env").read_bytes(), raw)
        self.assertEqual(self.cmd("check"), 0, self.err)

    def test_migrate_reports_stray_plaintext_copies(self):
        self.plain()
        (self.keys / "alpha.env.bak").write_text(PLAIN, encoding="utf-8")
        self.assertEqual(self.cmd("migrate"), 1)
        self.assertIn("alpha.env.bak", self.err)
        self.assertTrue((self.keys / "alpha.env.bak").exists())

    def test_ownership_is_checked_before_any_change(self):
        p = self.plain()
        master = self.mk.read_bytes()
        with mock.patch.object(self.K.os, "geteuid", return_value=os.geteuid() + 1):  # الملف لمستخدم آخر
            for c in ("migrate", "rotate"):
                self.assertEqual(self.cmd(c), 1)
                self.assertIn("run the command as root", self.err)
        self.assertEqual((p.read_text(encoding="utf-8"), self.mk.read_bytes()), (PLAIN, master))

    def test_migrate_failure_keeps_the_original(self):
        p = self.plain()
        with mock.patch.object(self.K.os, "replace", side_effect=OSError(28, "No space left on device")):
            self.assertEqual(self.cmd("migrate"), 1)
        self.assertEqual(p.read_text(encoding="utf-8"), PLAIN)
        self.assertEqual([x.name for x in self.keys.iterdir()], ["alpha.env"])

    def test_rotation(self):
        for c in ("alpha", "beta"):
            self.K.write(self.keys, c, PLAIN)
        old_master, old_file = self.mk.read_bytes(), (self.keys / "alpha.env").read_bytes()
        self.assertEqual(self.cmd("rotate"), 0, self.err)
        self.assertNotEqual(self.mk.read_bytes(), old_master)
        self.assertEqual(len(self.mk.read_text().split()), 1)
        self.assertEqual(stat.S_IMODE(self.mk.stat().st_mode), 0o600)
        self.assertNotIn(self.mk.read_text().strip(), self.out_text)
        for c in ("alpha", "beta"):
            self.assertEqual(self.K.read(self.keys / f"{c}.env", c)["ATAA_API_SECRET"], SECRET)
        self.assertEqual(self.cmd("check"), 0, self.err)
        (self.keys / "alpha.env").write_bytes(old_file)  # ملف قديم لا يفتحه المفتاح الجديد
        with self.assertRaisesRegex(self.K.KeystoreError, "different master key"):
            self.K.read(self.keys / "alpha.env", "alpha")

    def test_interrupted_rotation_resumes_at_every_step(self):
        for stop in range(1, 5):  # المفتاحان، ثم alpha، ثم beta، ثم المفتاح الجديد وحده
            with self.subTest(stop=stop):
                for c in ("alpha", "beta"):
                    self.K.write(self.keys, c, PLAIN)
                real, n = self.K._replace, [0]

                def flaky(*a, **k):
                    n[0] += 1
                    if n[0] == stop:
                        raise OSError(5, "Input/output error")
                    return real(*a, **k)

                with mock.patch.object(self.K, "_replace", flaky):
                    self.assertEqual(self.cmd("rotate"), 1)
                for c in ("alpha", "beta"):
                    self.assertEqual(self.K.read(self.keys / f"{c}.env", c)["ATAA_API_SECRET"], SECRET)
                self.assertEqual(self.cmd("rotate"), 0, self.err)
                self.assertEqual(self.cmd("check"), 0, self.err)

    def test_reads_and_writes_during_rotation(self):
        for c in ("alpha", "beta"):
            self.K.write(self.keys, c, PLAIN)
        errors, stop = [], threading.Event()

        def work(fn):
            while not stop.is_set():
                try:
                    fn()
                except Exception as e:  # noqa: BLE001
                    errors.append(repr(e))

        ts = [threading.Thread(target=work, args=(f,)) for f in (
            lambda: self.K.read(self.keys / "alpha.env", "alpha"), lambda: self.K.write(self.keys, "beta", PLAIN))]
        for t in ts:
            t.start()
        codes = [self.cmd("rotate") for _ in range(10)]
        stop.set()
        for t in ts:
            t.join()
        self.assertEqual((errors[:3], set(codes)), ([], {0}))
        self.assertEqual(self.cmd("check"), 0, self.err)

    def test_remove(self):
        self.K.write(self.keys, "alpha", PLAIN)
        self.K.remove(self.keys, "alpha")
        self.K.remove(self.keys, "alpha")
        self.assertEqual(list(self.keys.iterdir()), [])


@unittest.skipUnless(HAS_CRYPTO, "cryptography is not installed")
class Tools(Base):
    """المسارات التي تستخدم المخزن فعلاً: app.py وsync_dev.py كما تشغّلهما الخدمة (python3 -I)."""

    def test_write_env_then_sync_reads_it(self):
        self.enable()
        app = load("app")
        # منفذ مغلق على الجهاز نفسه: الوصول إلى مرحلة الاتصال يعني أن الملف فُكّ
        app.write_env("alpha", "https://127.0.0.1:9", None, KEY, SECRET, "جهة")
        self.assertNoPlaintext()
        env = str(self.keys / "alpha.env")
        code = ("import sys, runpy; sys.argv=['sync_dev.py','--env',%r,'--id',%r]; "
                "m=runpy.run_path(%r); e=m['load_env'](); print(e['ATAA_API_SECRET']==%r)")
        ok = subprocess.run([sys.executable, "-I", "-c", code % (env, "alpha", str(TOOLS / "sync_dev.py"), SECRET)], capture_output=True, text=True)
        self.assertEqual(ok.stdout.strip(), "True", ok.stderr)
        r = self.run_tool("sync_dev.py", "--env", env, "--id", "beta", "--out", str(self.out))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("belongs to another client", r.stderr)
        self.assertNotIn(SECRET, r.stdout + r.stderr)

    def test_sync_with_missing_master_key(self):
        self.enable()
        self.K.write(self.keys, "alpha", PLAIN)
        self.mk.unlink()
        r = self.run_tool("refresh_api.py", "all")
        self.assertEqual(r.returncode, 1)
        self.assertIn("cannot read master key", r.stderr)
        self.assertNotIn(SECRET, r.stdout + r.stderr)

    def test_init_admin_reads_encrypted_files(self):
        self.enable()
        self.K.write(self.keys, "alpha", PLAIN)
        good = self.mk.read_bytes()
        self.mk.write_text("0" * 64 + "\n")
        r = self.run_tool("app.py", "init-admin", "--email", "admin@example.com")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((self.state / "admin.json").exists())  # لا إعداد ناقص
        self.mk.write_bytes(good)
        r = self.run_tool("app.py", "init-admin", "--email", "admin@example.com")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("جهة تجريبية", (self.state / "clients.json").read_text(encoding="utf-8"))
        self.assertNotIn(SECRET, (self.state / "clients.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
