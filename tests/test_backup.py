"""اختبارات النسخ الاحتياطي. كل البيانات مولَّدة في مجلدات مؤقتة: python3 -m unittest discover -s tests"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOL = Path(__file__).resolve().parent.parent / "tools" / "backup.py"
spec = importlib.util.spec_from_file_location("ataa_backup_t", TOOL)
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)


def snapshot(d):
    """{المسار: (الصلاحيات، المحتوى أو None للمجلد)}"""
    d = Path(d)
    return {str(p.relative_to(d)): (p.stat().st_mode & 0o777, None if p.is_dir() else p.read_bytes())
            for p in [d, *d.rglob("*")]}


ONLY_HERE = ("session.key", "admin-initial-password", "login-attempts.json")


def kept(snap):
    """ما يُتوقع بقاؤه في النسخة من مجلد الحالة."""
    return {k: v for k, v in snap.items() if k not in ONLY_HERE}


def write(p, data, mode=0o600):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    p.chmod(mode)


class Base(unittest.TestCase):
    def setUp(self):
        self.t = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.t, True)
        self.state, self.keys, self.out, self.dir = (self.t / x for x in ("state", "keys", "synced/data", "backups"))
        self.secret = "S" + secrets.token_hex(12)
        write(self.state / "clients.json", json.dumps({"alpha": {"name": "جهة تجريبية"}}, ensure_ascii=False))
        write(self.state / "admin.json", "{}", 0o640)
        write(self.state / "session.key", secrets.token_bytes(32))
        write(self.state / "admin-initial-password", "first-" + secrets.token_hex(8))
        write(self.state / "login-attempts.json", '{"addresses":{},"accounts":{},"known":{}}')
        write(self.state / "feedback" / "alpha.json", json.dumps({"seq": 1, "act": 1, "items": []}))
        write(self.state / "sub" / "note.txt", "x", 0o644)
        (self.state / "empty").mkdir(mode=0o750)
        self.state.chmod(0o700)
        write(self.keys / "alpha.env", "ATAA-ENC-1 0011223344556677 QUJD\n")
        write(self.keys / "beta.env", "ATAA-ENC-1 0011223344556677 REVG\n", 0o400)
        write(self.out / "meta.json", "{}")
        self.master = self.t / "elsewhere" / "master.key"
        write(self.master, secrets.token_hex(32) + "\n")
        env = {"ATAA_STATE": self.state, "ATAA_KEYS_DIR": self.keys, "ATAA_OUT": self.out, "ATAA_BACKUP_DIR": self.dir,
               "ATAA_MASTER_KEY_FILE": self.master, "ATAA_BACKUP_KEEP": "3"}
        self.env = {k: str(v) for k, v in env.items()}
        p = mock.patch.dict(os.environ, self.env)
        p.start()
        self.addCleanup(p.stop)

    def run_cli(self, *a):
        """(رمز الخروج، المخرجات كلها)"""
        o = io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(o):
            rc = B.main([str(x) for x in a])
        return rc, o.getvalue()

    def create(self):
        rc, out = self.run_cli("create")
        self.assertEqual(rc, 0, out)
        return B.archives(self.dir)[-1]

    def refused(self, *a, says=""):
        rc, out = self.run_cli(*a)
        self.assertEqual(rc, 1, out)
        self.assertIn(says, out)
        return out


class Create(Base):
    def test_name_modes_and_checksum(self):
        p = self.create()
        self.assertRegex(p.name, r"^ataa-backup-\d{8}T\d{6}Z\.tar\.gz$")
        for q in (p, B.sidecar(p)):
            self.assertEqual(q.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.dir.stat().st_mode & 0o777, 0o700)
        self.assertEqual(B.sidecar(p).read_text(), f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n")
        self.assertEqual({x.name for x in self.dir.iterdir()}, {".lock", p.name, p.name + ".sha256"})

    def test_mode_600_with_open_umask(self):
        old = os.umask(0)
        self.addCleanup(os.umask, old)
        p = self.create()
        self.assertEqual(p.stat().st_mode & 0o777, 0o600)

    def test_skips_synced_data_and_unfinished_writes(self):
        inner = self.state / "synced"
        write(inner / "projects.json", "[]")
        write(self.keys / ".alpha.env.tmp", "ATAA_API_KEY=half")
        with mock.patch.dict(os.environ, ATAA_OUT=str(inner)):
            names = B.load(self.create())[1]
        self.assertEqual(set(names), {"state/clients.json", "state/admin.json", "state/feedback/alpha.json", "state/sub/note.txt",
                                      "keys/alpha.env", "keys/beta.env"})

    def test_server_only_files_stay_on_the_server(self):
        names, blob = B.load(self.create())[1], b""
        for body, _ in names.values():
            blob += body
        for f in ONLY_HERE:
            self.assertNotIn(f"state/{f}", names)
            self.assertNotIn((self.state / f).read_bytes(), blob)
            self.assertTrue((self.state / f).exists())

    def test_same_names_elsewhere_are_kept(self):
        write(self.state / "sub" / "session.key", "other")
        self.assertIn("state/sub/session.key", B.load(self.create())[1])

    def test_feedback_is_kept(self):
        t = self.t / "r"
        self.assertEqual(self.run_cli("restore", self.create(), "--target", t)[0], 0)
        self.assertEqual((t / "state/feedback/alpha.json").read_bytes(), (self.state / "feedback/alpha.json").read_bytes())

    def test_keeps_configured_number(self):
        for i in range(1, 6):
            write(self.dir / f"ataa-backup-2026010{i}T000000Z.tar.gz", "old")
            write(self.dir / f"ataa-backup-2026010{i}T000000Z.tar.gz.sha256", "old")
        write(self.dir / "unrelated.txt", "keep me")
        write(self.dir / ".ataa-backup-20260101T000000Z.tar.gz.partial", "junk")
        new = self.create()
        self.assertEqual([p.name for p in B.archives(self.dir)],
                         ["ataa-backup-20260104T000000Z.tar.gz", "ataa-backup-20260105T000000Z.tar.gz", new.name])
        self.assertEqual(len(list(self.dir.glob("*.sha256"))), 3)
        self.assertTrue((self.dir / "unrelated.txt").exists())
        self.assertEqual(list(self.dir.glob(".*.partial")), [])

    def test_failed_create_deletes_no_old_copy(self):
        old = [self.dir / f"ataa-backup-2026010{i}T000000Z.tar.gz" for i in range(1, 6)]
        for p in old:
            write(p, "old")
        with mock.patch.object(B, "load", side_effect=B.BackupError("bad read-back")):
            self.refused("create", says="bad read-back")
        self.assertEqual(B.archives(self.dir), old)

    def test_two_in_one_second_do_not_overwrite(self):
        self.assertNotEqual(self.create(), self.create())

    def test_invalid_keep(self):
        for v in ("0", "-1", "x", ""):
            with mock.patch.dict(os.environ, ATAA_BACKUP_KEEP=v):
                self.refused("create", says="ATAA_BACKUP_KEEP")

    def test_empty_state_never_rotates_good_copies(self):
        shutil.rmtree(self.state)
        self.state.mkdir()
        self.refused("create", says="فارغ")
        self.assertEqual(B.archives(self.dir), [])

    def test_backup_dir_inside_archived_or_repo(self):
        for d in (self.state / "b", self.keys, TOOL.parent / "b", self.out / "b"):
            with mock.patch.dict(os.environ, ATAA_BACKUP_DIR=str(d)):
                self.refused("create", says="مجلد النسخ")
            self.assertFalse((d / ".lock").exists())

    def test_symlink_stops_instead_of_incomplete_copy(self):
        (self.state / "link").symlink_to(self.t / "x")
        self.refused("create", says="ليس ملفاً عادياً")


class MasterKey(Base):
    def stopped(self, text):
        out = self.refused("create", says=text)
        self.assertNotIn(self.master.read_text().strip(), out)
        self.assertEqual(B.archives(self.dir), [])

    def test_inside_either_directory(self):
        for d in (self.state, self.keys, self.keys / "deep"):
            k = d / "master.key"
            write(k, self.master.read_bytes())
            with mock.patch.dict(os.environ, ATAA_MASTER_KEY_FILE=str(k)):
                self.stopped("المفتاح الرئيسي")
            k.unlink()

    def test_path_through_symlink(self):
        write(self.keys / "m", self.master.read_bytes())
        outside = self.t / "outside.key"
        outside.symlink_to(self.keys / "m")
        with mock.patch.dict(os.environ, ATAA_MASTER_KEY_FILE=str(outside)):
            self.stopped("داخل مجلد يُؤرشَف")
        (self.keys / "m").unlink()
        (self.keys / "k").symlink_to(self.master)
        with mock.patch.dict(os.environ, ATAA_MASTER_KEY_FILE=str(self.keys / "k")):
            self.stopped("داخل مجلد يُؤرشَف")

    def test_copy_under_another_name(self):
        write(self.state / "copy.bak", b"x=" + self.master.read_bytes())
        self.stopped("يحوي المفتاح الرئيسي")

    def test_copy_of_old_key_during_rotation(self):
        old = self.master.read_bytes()
        write(self.master, secrets.token_hex(32).encode() + b"\n" + old)
        write(self.state / "copy.bak", old)
        self.stopped("يحوي المفتاح الرئيسي")

    def test_not_in_archive(self):
        p = self.create()
        body = b"".join(d for d, _ in B.load(p)[1].values())
        self.assertNotIn(self.master.read_bytes().strip(), body)

    def test_unset_path_warns(self):
        with mock.patch.dict(os.environ, ATAA_MASTER_KEY_FILE=""):
            rc, out = self.run_cli("create")
        self.assertEqual(rc, 0)
        self.assertIn("ATAA_MASTER_KEY_FILE غير محدد", out)


class Plaintext(Base):
    def test_warns_without_contents(self):
        write(self.keys / "gamma.env", f"ATAA_API_BASE=https://x.invalid\nATAA_API_KEY={self.secret}\nATAA_API_SECRET={self.secret}\n")
        rc, out = self.run_cli("create")
        self.assertEqual(rc, 0)
        self.assertIn("غير مشفّر", out)
        self.assertIn("gamma.env", out)
        self.assertNotIn("alpha.env", out)
        self.assertNotIn(self.secret, out)

    def test_manual_copy_beside_encrypted_file(self):
        write(self.keys / "alpha.env.bak", f"ATAA_API_KEY={self.secret}\n")
        write(self.keys / "README", "no keys here")
        out = self.run_cli("create")[1]
        self.assertIn("alpha.env.bak", out)
        self.assertNotIn("README", out)
        self.assertNotIn(self.secret, out)

    def test_silent_when_all_encrypted(self):
        self.assertNotIn("غير مشفّر", self.run_cli("create")[1])


class Restore(Base):
    def test_round_trip(self):
        """إنشاء، ثم إتلاف وحذف، ثم استعادة، ومطابقة المحتوى والصلاحيات."""
        before = {"state": kept(snapshot(self.state)), "keys": snapshot(self.keys)}
        p = self.create()
        (self.state / "clients.json").write_text("damaged")
        (self.state / "admin.json").chmod(0o666)
        shutil.rmtree(self.keys)
        target = self.t / "restored"
        rc, out = self.run_cli("restore", p, "--target", target)
        self.assertEqual(rc, 0, out)
        self.assertEqual({"state": snapshot(target / "state"), "keys": snapshot(target / "keys")}, before)
        self.assertNotEqual(snapshot(self.state), before["state"])

    def test_older_copy_restores_without_server_only_files(self):
        """نسخة أُنشئت قبل هذا الاستثناء تُفحص وتُستعاد، ولا يُكتب منها الملفان ولا يُستبدل القائم منهما."""
        with mock.patch.object(B, "LOCAL_ONLY", set()):
            p = self.create()
        self.assertIn("state/session.key", B.load(p)[1])
        self.assertEqual(self.run_cli("verify", p)[0], 0)
        new, live = self.t / "new", self.t / "live"
        write(live / "state" / "session.key", "in use")
        for t, extra in ((new, ()), (live, ("--force",))):
            rc, out = self.run_cli("restore", p, "--target", t, *extra)
            self.assertEqual(rc, 0, out)
            self.assertTrue((t / "state" / "clients.json").exists())
            self.assertFalse((t / "state" / "admin-initial-password").exists())
        self.assertFalse((new / "state" / "session.key").exists())
        self.assertEqual((live / "state" / "session.key").read_text(), "in use")

    def test_round_trip_as_a_command(self):
        """الأمر نفسه كما تشغّله الوحدة: python3 -I ببيئة بلا ترميز محدد."""
        before = kept(snapshot(self.state))
        env = {**self.env, "PATH": os.environ["PATH"], "LC_ALL": "C"}
        run = lambda *a: subprocess.run([sys.executable, "-I", str(TOOL), *map(str, a)], env=env, capture_output=True)
        r = run("create")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("نسخة احتياطية", r.stdout.decode("utf-8"))
        self.assertEqual(run("verify").returncode, 0)
        self.assertEqual(run("restore", B.archives(self.dir)[-1], "--target", self.t / "r").returncode, 0)
        self.assertEqual(snapshot(self.t / "r" / "state"), before)

    def test_damaged_archive(self):
        p = self.create()
        b = bytearray(p.read_bytes())
        b[len(b) // 2] ^= 1
        p.write_bytes(b)
        self.refused("verify", says="البصمة غير مطابقة")
        self.refused("restore", p, "--target", self.t / "r", says="البصمة غير مطابقة")
        self.assertFalse((self.t / "r").exists())

    def test_missing_checksum(self):
        p = self.create()
        B.sidecar(p).unlink()
        self.refused("restore", p, "--target", self.t / "r", says="ملف البصمة غير موجود")

    def test_non_empty_target(self):
        p = self.create()
        t = self.t / "r"
        write(t / "state" / "clients.json", "live", 0o644)
        write(t / "other", "stay")
        self.refused("restore", p, "--target", t, says="غير فارغ")
        self.assertEqual((t / "state" / "clients.json").read_text(), "live")
        self.assertEqual(self.run_cli("restore", p, "--target", t, "--force")[0], 0)
        self.assertEqual((t / "state" / "clients.json").read_bytes(), (self.state / "clients.json").read_bytes())
        self.assertEqual((t / "state" / "clients.json").stat().st_mode & 0o777, 0o600)
        self.assertEqual((t / "other").read_text(), "stay")

    def test_force_does_not_follow_symlinks(self):
        p = self.create()
        t, victim = self.t / "r", self.t / "victim"
        victim.mkdir()
        write(victim / "f", "safe")
        t.mkdir()
        (t / "state").symlink_to(victim)
        self.refused("restore", p, "--target", t, "--force", says="يقود إلى خارجه")
        self.assertEqual([x.name for x in victim.iterdir()], ["f"])
        (t / "state").unlink()
        (t / "state").mkdir()
        (t / "state" / "clients.json").symlink_to(victim / "f")
        self.assertEqual(self.run_cli("restore", p, "--target", t, "--force")[0], 0)
        self.assertEqual((victim / "f").read_text(), "safe")
        self.assertFalse((t / "state" / "clients.json").is_symlink())

    def crafted(self, *members):
        """أرشيف بصمته صحيحة ومدخلاته خبيثة."""
        p = self.t / "ataa-backup-20260101T000000Z.tar.gz"
        with tarfile.open(p, "w:gz") as t:
            for name, kind, link in members:
                ti = tarfile.TarInfo(name)
                ti.type, ti.linkname, ti.size = kind, link, 1 if kind == tarfile.REGTYPE else 0
                t.addfile(ti, io.BytesIO(b"x"))
        B.sidecar(p).write_text(f"{B.digest(p.read_bytes())}  {p.name}\n")
        return p

    def test_rejects_entries_outside_target(self):
        for name in ("../evil", "/tmp/evil", "state/../../evil", "state/./x", "state//x", "other/x", "evil", "state\\..\\x"):
            p = self.crafted(("state", tarfile.DIRTYPE, ""), (name, tarfile.REGTYPE, ""))
            self.refused("restore", p, "--target", self.t / "a" / "r", says="مدخل مرفوض")
            self.assertFalse((self.t / "a").exists(), name)

    def test_rejects_links_special_files_and_duplicates(self):
        for m in (("state/l", tarfile.SYMTYPE, "/etc"), ("state/l", tarfile.LNKTYPE, "../x"), ("state/p", tarfile.FIFOTYPE, "")):
            self.refused("restore", self.crafted(m), "--target", self.t / "r", says="مدخل مرفوض")
        twice = ("state/x", tarfile.REGTYPE, "")
        self.refused("restore", self.crafted(twice, twice), "--target", self.t / "r", says="مدخل مرفوض")

    def test_archive_without_valid_manifest(self):
        self.refused("restore", self.crafted(("state/x", tarfile.REGTYPE, "")), "--target", self.t / "r", says="غير صالحة")
        p = self.crafted()
        p.write_bytes(b"not a tar")
        B.sidecar(p).write_text(B.digest(b"not a tar"))
        self.refused("restore", p, "--target", self.t / "r", says="غير صالحة")


class Verify(Base):
    def test_latest_only(self):
        write(self.dir / "ataa-backup-20260101T000000Z.tar.gz", "older and broken")
        p = self.create()
        rc, out = self.run_cli("verify")
        self.assertEqual(rc, 0, out)
        self.assertIn(p.name, out)

    def test_none(self):
        self.refused("verify", says="لا توجد أي نسخة")


if __name__ == "__main__":
    unittest.main()
