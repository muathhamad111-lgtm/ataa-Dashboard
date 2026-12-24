#!/usr/bin/env python3
"""النسخ الاحتياطي للوحة تقارير عطاء: حالة الخادم وملفات مفاتيح العملاء، مع استعادة مُتحقَّق منها.

يؤرشف ATAA_STATE و ATAA_KEYS_DIR في ملف واحد بالصلاحيات 600، ومعه ملف بصمة ‎.sha256.
لا يشمل البيانات المتزامنة (تُسحب من عطاء من جديد)، ولا المفتاح الرئيسي للتشفير أبداً:
احفظ المفتاح الرئيسي في مكان آخر، فالمفاتيح المشفّرة لا تُقرأ من دونه.
ولا يشمل سر الجلسات ولا كلمة مرور المدير الأولى ولا عدّاد محاولات الدخول، ولا يستعيدها من نسخة قديمة:
ينشئ الخادم سراً جديداً، فيدخل الجميع من جديد بكلمات مرورهم.

الاستخدام:
    python3 tools/backup.py create                       # نسخة جديدة، ثم حذف ما زاد على العدد المحدد
    python3 tools/backup.py verify [الملف]               # يفحص آخر نسخة، أو النسخة المذكورة
    python3 tools/backup.py restore <الملف> --target <مجلد> [--force]
                                                         # يستعيد في <مجلد>/state و <مجلد>/keys

المتغيرات:
    ATAA_STATE            /var/lib/ataa-dashboard
    ATAA_KEYS_DIR         /etc/ataa-dashboard
    ATAA_OUT              /var/www/ataa-dashboard/synced/data   (يُستثنى إن كان داخل أحد المجلدين)
    ATAA_BACKUP_DIR       /var/lib/ataa-dashboard-backups
    ATAA_BACKUP_KEEP      14   عدد النسخ المحفوظة
    ATAA_MASTER_KEY_FILE  مسار المفتاح الرئيسي؛ وجوده داخل مجلد يُؤرشَف يوقف النسخ
"""
import argparse
import fcntl
import gzip
import hashlib
import io
import json
import os
import re
import stat
import sys
import tarfile
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = re.compile(r"ataa-backup-(\d{8}T\d{6}Z)\.tar\.gz")
MANIFEST = "manifest.json"
SECTIONS = ("state", "keys")
ENCRYPTED = b"ATAA-ENC"  # بداية كل ملف مشفّر، كما في keystore.py
# لا تُنسخ ولا تُستعاد: تخص الخادم الذي أنشأها وحده
LOCAL_ONLY = {"state/session.key", "state/admin-initial-password", "state/login-attempts.json"}
SECRET_LINE = re.compile(rb"ATAA_API_(?:KEY|SECRET)\s*=")


class BackupError(Exception):
    """خطأ متوقع رسالته جاهزة للعرض."""


def say(*a):
    print(*a, flush=True)


def warn(*a):
    print("تحذير:", *a, file=sys.stderr, flush=True)


def config():
    e = os.environ.get
    keep = e("ATAA_BACKUP_KEEP", "14")
    if not re.fullmatch(r"[1-9]\d{0,4}", keep):
        raise BackupError("ATAA_BACKUP_KEEP يجب أن يكون عدداً صحيحاً من 1 فأكثر")
    master = e("ATAA_MASTER_KEY_FILE", "").strip()
    return {
        "state": Path(e("ATAA_STATE", "/var/lib/ataa-dashboard")),
        "keys": Path(e("ATAA_KEYS_DIR", "/etc/ataa-dashboard")),
        "out": Path(e("ATAA_OUT", "/var/www/ataa-dashboard/synced/data")),
        "dir": Path(e("ATAA_BACKUP_DIR", "/var/lib/ataa-dashboard-backups")),
        "keep": int(keep),
        "master": Path(master) if master else None,
    }


def real(p):
    return Path(os.path.realpath(p))


def inside(p, parent):
    p, parent = real(p), real(parent)
    return p == parent or parent in p.parents


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sidecar(p):
    return p.with_name(p.name + ".sha256")


# ---------- create ----------
def check_layout(cfg):
    for s in SECTIONS:
        if not cfg[s].is_dir():
            raise BackupError(f"المجلد غير موجود: {cfg[s]}")
        # المسار كما كُتب وبعد تتبع الروابط: رابط داخل المجلد إلى المفتاح مرفوض أيضاً
        m = cfg["master"]
        if m and (inside(m, cfg[s]) or real(cfg[s]) in Path(os.path.abspath(m)).parents):
            raise BackupError(f"المفتاح الرئيسي ({m}) داخل مجلد يُؤرشَف ({cfg[s]}). "
                              "انقله إلى مكان آخر وحدّث ATAA_MASTER_KEY_FILE، ثم أعد النسخ. لم تُنشأ أي نسخة.")
        if inside(cfg["dir"], cfg[s]):
            raise BackupError(f"مجلد النسخ ({cfg['dir']}) داخل مجلد يُؤرشَف ({cfg[s]}). اختر مجلداً آخر.")
    if inside(cfg["dir"], ROOT) or inside(cfg["dir"], cfg["out"]):
        raise BackupError(f"مجلد النسخ ({cfg['dir']}) داخل مجلد الموقع أو البيانات المنشورة. اختر مجلداً آخر.")


def master_secret(cfg):
    """(هوية ملف المفتاح الرئيسي، المفاتيح فيه) لكشف نسخة منه باسم آخر، إن أمكنت قراءته."""
    if not cfg["master"]:
        return None, []
    try:
        st = os.stat(cfg["master"])
        # سطر لكل مفتاح (سطران أثناء التبديل)؛ والأقصر من 16 قد يطابق مصادفة
        return (st.st_dev, st.st_ino), [x for x in Path(cfg["master"]).read_bytes().split() if len(x) >= 16]
    except OSError:
        return None, []


def collect(cfg):
    """يقرأ محتوى المجلدين في الذاكرة (ملفات صغيرة). يرجع (المجلدات، الملفات)."""
    dirs, files = [], []
    m_id, m_keys = master_secret(cfg)
    skip = real(cfg["out"])

    def walk(d, arc):
        dirs.append({"name": arc, "mode": stat.S_IMODE(os.stat(d).st_mode) & 0o777})
        for name in sorted(os.listdir(d)):
            p = d / name
            if real(p) == skip or name.endswith((".tmp", ".partial")) or f"{arc}/{name}" in LOCAL_ONLY:
                continue  # بيانات متزامنة، أو كتابة لم تكتمل، أو ملف لا يغادر الخادم
            try:
                st = os.lstat(p)
                if stat.S_ISDIR(st.st_mode):
                    walk(p, f"{arc}/{name}")
                    continue
                if not stat.S_ISREG(st.st_mode):
                    raise BackupError(f"ليس ملفاً عادياً: {p}. الروابط والملفات الخاصة لا تُنسخ، "
                                      "فأزله أو ضع الملف نفسه مكانه حتى لا تكون النسخة ناقصة.")
                fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
                with os.fdopen(fd, "rb") as f:
                    st = os.fstat(f.fileno())
                    data = f.read()
            except FileNotFoundError:
                continue  # حُذف أثناء النسخ (حذف عميل مثلاً)
            if (st.st_dev, st.st_ino) == m_id or any(k in data for k in m_keys):
                raise BackupError(f"الملف {p} يحوي المفتاح الرئيسي. أزله من هذا المجلد ثم أعد النسخ. لم تُنشأ أي نسخة.")
            files.append({"name": f"{arc}/{name}", "mode": stat.S_IMODE(st.st_mode) & 0o777,
                          "mtime": int(st.st_mtime), "data": data})

    fd = os.open(cfg["keys"], os.O_RDONLY | os.O_DIRECTORY)
    try:  # القفل نفسه في keystore.py: لا تُنسخ المفاتيح في منتصف تبديل المفتاح الرئيسي
        fcntl.flock(fd, fcntl.LOCK_SH)
        for s in SECTIONS:
            walk(real(cfg[s]), s)
    finally:
        os.close(fd)
    if not any(f["name"].startswith("state/") for f in files):
        raise BackupError(f"مجلد الحالة فارغ ({cfg['state']})، فلم تُنشأ نسخة حتى لا تحل محل النسخ السليمة.")
    return dirs, files


def pack(dirs, files, created):
    manifest = {"version": 1, "created_at": created, "dirs": dirs,
                "files": [{"name": f["name"], "mode": f["mode"], "size": len(f["data"]), "sha256": digest(f["data"])} for f in files]}
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.PAX_FORMAT) as t:
        def add(name, data, mode, mtime, kind=tarfile.REGTYPE):
            ti = tarfile.TarInfo(name)
            ti.type, ti.mode, ti.mtime, ti.size = kind, mode, mtime, len(data)
            t.addfile(ti, io.BytesIO(data))
        now = int(time.time())
        add(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=1).encode("utf-8"), 0o600, now)
        for d in dirs:
            add(d["name"], b"", d["mode"], now, tarfile.DIRTYPE)
        for f in files:
            add(f["name"], f["data"], f["mode"], f["mtime"])
    return buf.getvalue()


def write_private(p, data):
    """يكتب ملفاً بالصلاحيات 600 كتابة ذرّية: لا يظهر باسمه النهائي إلا مكتملاً."""
    tmp = p.with_name("." + p.name + ".partial")
    try:
        tmp.unlink()
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def sync_dir(d):
    fd = os.open(d, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def archives(d):
    """النسخ في المجلد من الأقدم إلى الأحدث."""
    try:
        return sorted(p for p in Path(d).iterdir() if NAME.fullmatch(p.name) and p.is_file())
    except FileNotFoundError:
        return []


def taken_at(p):
    """وقت النسخة من اسمها (ثوانٍ)، أو None."""
    m = NAME.fullmatch(Path(p).name)
    try:
        return datetime.strptime(m.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp() if m else None
    except ValueError:
        return None


def prune(d, keep):
    old = archives(d)[:-keep]
    for p in old:
        p.unlink(missing_ok=True)
        sidecar(p).unlink(missing_ok=True)
    for p in Path(d).glob(".ataa-backup-*.partial"):  # بقايا نسخ انقطع
        p.unlink(missing_ok=True)
    return len(old)


def create(cfg):
    check_layout(cfg)
    dirs, files = collect(cfg)
    keys = [f for f in files if f["name"].startswith("keys/")]
    plain = [f["name"][5:] for f in keys if not f["data"].lstrip().startswith(ENCRYPTED)
             and (f["name"].endswith(".env") or SECRET_LINE.search(f["data"]))]
    d = cfg["dir"]
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(os.open(d / ".lock", os.O_RDWR | os.O_CREAT, 0o600), "w") as lk:
        try:
            fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise BackupError("نسخ احتياطي آخر يعمل الآن") from None
        while True:  # اسم بالثانية، ولا تُستبدل نسخة موجودة
            now = datetime.now(timezone.utc)
            p = d / f"ataa-backup-{now:%Y%m%dT%H%M%SZ}.tar.gz"
            if not p.exists():
                break
            time.sleep(0.1)
        blob = pack(dirs, files, f"{now:%Y-%m-%dT%H:%M:%SZ}")
        # البصمة أولاً، فلا تظهر نسخة بلا بصمتها
        write_private(sidecar(p), f"{digest(blob)}  {p.name}\n".encode("ascii"))
        write_private(p, blob)
        sync_dir(d)
        try:
            load(p)  # تُقرأ من القرص وتُفحص قبل حذف أي نسخة قديمة
        except BackupError:
            p.unlink(missing_ok=True)
            sidecar(p).unlink(missing_ok=True)
            raise
        removed = prune(d, cfg["keep"])
    say(f"نسخة احتياطية: {p}")
    say(f"الملفات: {len(files)} (منها {len(keys)} في مجلد المفاتيح)، الحجم: {len(blob)} بايت، "
        f"المحفوظ: {len(archives(d))} نسخة" + (f"، حُذف القديم: {removed}" if removed else ""))
    if plain:
        warn(f"{len(plain)} من ملفات المفاتيح غير مشفّر، والنسخة تحويه كما هو: {'، '.join(plain)}. "
             "عامل النسخة كسرّ، وشفّر هذه الملفات.")
    if len(plain) < len(keys):
        if not cfg["master"]:
            warn("ATAA_MASTER_KEY_FILE غير محدد، فلا يمكن التأكد من أن المفتاح الرئيسي خارج المجلدات المؤرشفة.")
        say("تذكير: المفتاح الرئيسي غير مشمول في النسخة. احفظه منفصلاً، فالمفاتيح المشفّرة لا تُقرأ من دونه.")
    return p


# ---------- verify / restore ----------
def safe_name(name):
    parts = name.split("/")
    return (parts[0] in SECTIONS and "\0" not in name and "\\" not in name
            and all(x not in ("", ".", "..") for x in parts))


def load(p):
    """يتحقق من البصمة ومن كل مدخل في الأرشيف، ويرجع (الفهرس، {الاسم: المحتوى}). لا يكتب شيئاً."""
    p = Path(p)
    try:
        blob = p.read_bytes()
    except OSError as e:
        raise BackupError(f"تعذّرت قراءة النسخة {p}: {e.strerror}") from None
    try:
        want = sidecar(p).read_text(encoding="ascii").split()[0].lower()
    except FileNotFoundError:
        raise BackupError(f"ملف البصمة غير موجود: {sidecar(p)}. انسخه مع النسخة نفسها.") from None
    except (OSError, ValueError, IndexError):
        raise BackupError(f"تعذّرت قراءة ملف البصمة: {sidecar(p)}") from None
    if digest(blob) != want:
        raise BackupError(f"البصمة غير مطابقة: النسخة {p.name} تالفة أو معدَّلة. لم يُستعد شيء.")
    data, seen = {}, set()
    try:
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as t:
            for ti in t:
                if ti.name in seen or not (ti.name == MANIFEST and ti.isreg() or safe_name(ti.name)):
                    raise BackupError(f"مدخل مرفوض في الأرشيف (خارج المجلد الهدف أو مكرر): {ti.name!r}. لم يُستعد شيء.")
                if not (ti.isreg() or ti.isdir()):
                    raise BackupError(f"مدخل مرفوض في الأرشيف (رابط أو ملف خاص): {ti.name!r}. لم يُستعد شيء.")
                seen.add(ti.name)
                if ti.isreg():
                    data[ti.name] = (t.extractfile(ti).read(), ti.mtime)
        man = json.loads(data.pop(MANIFEST)[0])
        if man["version"] != 1:
            raise BackupError(f"إصدار نسخة غير مدعوم: {man['version']}")
        ok = ({f["name"]: f["sha256"] for f in man["files"]} == {n: digest(d) for n, (d, _) in data.items()}
              and {x["name"] for x in man["dirs"]} == seen - set(data) - {MANIFEST}
              and all(isinstance(x["mode"], int) for x in man["files"] + man["dirs"]))
    except (tarfile.TarError, gzip.BadGzipFile, zlib.error, EOFError, OSError, KeyError, TypeError, ValueError):
        raise BackupError(f"النسخة {p.name} غير صالحة: تعذّرت قراءة الأرشيف أو فهرسه.") from None
    if not ok:
        raise BackupError(f"محتوى النسخة {p.name} لا يطابق فهرسها.")
    return man, data


def restore(p, target, force=False):
    man, data = load(p)
    kept = [x for x in man["files"] if x["name"] not in LOCAL_ONLY]
    target = Path(target)
    if target.exists() and not target.is_dir():
        raise BackupError(f"الهدف ليس مجلداً: {target}")
    if target.is_dir() and any(target.iterdir()) and not force:
        raise BackupError(f"المجلد الهدف غير فارغ: {target}. اختر مجلداً فارغاً، أو أضف --force لاستبدال الملفات المتطابقة أسماؤها.")
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    base = real(target)
    dirs = sorted(man["dirs"], key=lambda x: x["name"].count("/"))
    # تُفحص كل المسارات قبل كتابة أي ملف: رابط قائم في الهدف قد يقود إلى خارجه
    for x in dirs + kept:
        q = base / x["name"]
        is_dir = "sha256" not in x
        if real(q.parent) != q.parent or (is_dir and (q.is_symlink() or q.exists() and not q.is_dir())) \
                or (not is_dir and q.is_dir() and not q.is_symlink()):
            raise BackupError(f"مسار في المجلد الهدف يتعارض مع النسخة أو يقود إلى خارجه: {q}. لم يُستعد شيء.")
    for x in dirs:
        q = base / x["name"]
        q.mkdir(mode=0o700, exist_ok=True)
        os.chmod(q, 0o700)
    for x in kept:
        q = base / x["name"]
        body, mtime = data[x["name"]]
        write_private(q, body)
        os.chmod(q, x["mode"] & 0o777)
        os.utime(q, (mtime, mtime))
    for x in reversed(dirs):  # صلاحيات المجلدات في الآخر، فقد تمنع الكتابة
        os.chmod(base / x["name"], x["mode"] & 0o777)
    say(f"استُعيد {len(kept)} ملفاً من نسخة {man['created_at']} في {target} (state و keys).")
    say("سر الجلسات لا يُستعاد: ينشئ الخادم سراً جديداً عند تشغيله، ويدخل الجميع من جديد.")
    if os.geteuid() == 0:
        warn("الملفات المستعادة مملوكة لـ root. اجعل مالكها مستخدم الخدمة قبل تشغيلها (chown).")
    return man


def verify(cfg, p=None):
    if p is None:
        have = archives(cfg["dir"])
        if not have:
            raise BackupError(f"لا توجد أي نسخة احتياطية في {cfg['dir']}")
        p = have[-1]
    man, data = load(p)
    say(f"النسخة سليمة: {p}، أُنشئت {man['created_at']}، عدد الملفات {len(data)}.")
    return man


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="backslashreplace")
    ap = argparse.ArgumentParser(prog="backup.py", description="النسخ الاحتياطي للوحة تقارير عطاء")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("create", help="ينشئ نسخة جديدة")
    v = sub.add_parser("verify", help="يفحص آخر نسخة")
    v.add_argument("file", nargs="?")
    r = sub.add_parser("restore", help="يستعيد نسخة في مجلد")
    r.add_argument("file")
    r.add_argument("--target", required=True, help="المجلد الهدف؛ يُنشأ إن لم يوجد")
    r.add_argument("--force", action="store_true", help="يستعيد فوق مجلد غير فارغ؛ لا يحذف الملفات الزائدة")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "create":
            create(config())
        elif a.cmd == "verify":
            verify(config(), a.file)
        else:
            restore(a.file, a.target, a.force)
    except BackupError as e:
        print("خطأ:", e, file=sys.stderr, flush=True)
        return 1
    except OSError as e:
        print(f"خطأ: {e.strerror or type(e).__name__}: {e.filename or ''}", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
