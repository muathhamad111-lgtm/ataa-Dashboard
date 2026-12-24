#!/usr/bin/env python3
"""خدمة التحديث على الخادم: تشغّل أداة المزامنة عند ضغط «تحديث الآن»، ومرة يومياً آخر اليوم لكل الجهات.

المفاتيح في ملف لكل جهة داخل مجلد المفاتيح (<الجهة>.env، يقرؤه مستخدم المزامنة وحده)،
ولا تصل إلى المتصفح ولا إلى مجلد الموقع. تُكتب البيانات في مجلد مستقل يقدّمه nginx تحت /data/.

الاستخدام:
    python3 tools/refresh_api.py serve      # يستمع على 127.0.0.1:8795 (POST /api/refresh?tenant=<الجهة>)
    python3 tools/refresh_api.py all        # يزامن كل الجهات (للمؤقّت اليومي)

المفاتيح مشفّرة إن حُدّد ATAA_MASTER_KEY_FILE (انظر keystore.py)، وتُفك في الذاكرة داخل أداة المزامنة وحدها.

المتغيرات: ATAA_KEYS_DIR (افتراضياً /etc/ataa-dashboard)، ATAA_OUT (افتراضياً
/var/www/ataa-dashboard/synced/data)، ATAA_PORT (افتراضياً 8795)، ATAA_COOLDOWN (600 ثانية بين مزامنة ناجحة
وتحديث يدوي بعدها)، ATAA_FAIL_COOLDOWN (60 بعد محاولة فاشلة)، ATAA_MAX_SYNCS (2: أقصى مزامنات معاً).
"""
import fcntl
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

TOOLS = Path(__file__).resolve().parent
# بالمسار الصريح: python3 -I لا يضيف مجلد الأداة إلى مسار الاستيراد
_spec = importlib.util.spec_from_file_location("keystore", TOOLS / "keystore.py")
K = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(K)
KEYS = Path(os.environ.get("ATAA_KEYS_DIR", "/etc/ataa-dashboard"))
OUT = Path(os.environ.get("ATAA_OUT", "/var/www/ataa-dashboard/synced/data"))
PORT = int(os.environ.get("ATAA_PORT", "8795"))
LOCK_FILE = OUT.parent / ".sync.lock"  # قديم: يبقى للتوافق
PROG_DIR = OUT.parent / "progress"  # تقدم المزامنة الجارية، خارج مجلد البيانات المقدَّم
# منصات الإنتاج قد تحوي آلاف الطلبات (30 سجلاً لكل طلب للواجهة)، فالحد ساعتان
SYNC_TIMEOUT = int(os.environ.get("ATAA_SYNC_TIMEOUT", "7200"))


def lock_path(tid):
    """قفل لكل جهة: مزامنة جهة كبيرة لا توقف تحديث الجهات الأخرى."""
    return OUT.parent / f".sync-{tid}.lock"


def progress_path(tid):
    return PROG_DIR / f"{tid}.json"


def progress_of(tid):
    try:
        return json.loads(progress_path(tid).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def is_running(tid):
    try:
        with open(lock_path(tid), "a") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(lk, fcntl.LOCK_UN)
            return False
    except BlockingIOError:
        return True
    except OSError:
        return False


COOLDOWN = int(os.environ.get("ATAA_COOLDOWN", "600"))  # ثواني بعد آخر مزامنة ناجحة لا يبدأ فيها تحديث يدوي للجهة نفسها
FAIL_COOLDOWN = int(os.environ.get("ATAA_FAIL_COOLDOWN", "60"))  # وبعد محاولة فاشلة
SLOTS = max(1, int(os.environ.get("ATAA_MAX_SYNCS", "2")))  # أقصى مزامنات تعمل معاً على الخادم كله، ومنها اليومية
TID = re.compile(r"[a-z0-9_-]{1,40}")


def log(*a):
    print(datetime.now().strftime("%F %T"), *a, file=sys.stderr, flush=True)


def tenants():
    return sorted(p.stem for p in KEYS.glob("*.env") if TID.fullmatch(p.stem))


def meta_of(tid):
    p = OUT / "meta.json" if tid == "dev" else OUT / "tenants" / tid / "meta.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def age(meta):
    try:
        return time.time() - datetime.fromisoformat(meta["synced_at"].replace("Z", "+00:00")).timestamp()
    except (KeyError, TypeError, ValueError):
        return 1e9


def cooldown(tid):
    """الثواني الباقية حتى يُسمح بتحديث يدوي بعد آخر مزامنة ناجحة. وقت في المستقبل لا يُعتمد عليه."""
    a = age(meta_of(tid))
    return math.ceil(COOLDOWN - a) if 0 <= a < COOLDOWN else 0


PROCS = {}  # أدوات المزامنة التي شغّلتها هذه العملية


def stop(tid):
    """يوقف مزامنة الجهة إن كانت من هذه العملية."""
    p = PROCS.get(tid)
    if p:
        p.terminate()


def drop_data(tid):
    """يحذف بيانات جهة ويُخرجها من الفهرس. بيانات dev ملفات في الجذر، فتُحذف بأسمائها ولا يُمس مجلد بقية الجهات."""
    if tid == "dev":
        for name in ("meta.json", "beneficiaries.json", "funding-periods.json", "funding-applications.json", "projects.json", "bundle.js"):
            for f in (OUT / name, OUT / (name + ".tmp")):
                try:
                    f.unlink(missing_ok=True)
                except OSError as e:
                    log("could not delete", f.name, type(e).__name__)
    else:
        shutil.rmtree(OUT / "tenants" / tid, ignore_errors=True)
    p = OUT / "tenants.json"
    try:
        idx = json.loads(p.read_text(encoding="utf-8"))
        if any(t.get("id") == tid for t in idx):
            p.write_text(json.dumps([t for t in idx if t.get("id") != tid], ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    except (OSError, ValueError):
        pass


def free_slot():
    """ملف مقفل ما دام مفتوحاً، أو None إن كان العدد المسموح يعمل. القفل على مستوى الخادم، فيشمل المزامنة اليومية وهي عملية أخرى."""
    for i in range(SLOTS):
        f = open(OUT.parent / f".sync-slot-{i + 1}.lock", "a")
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except BlockingIOError:
            f.close()
    return None


def wait_slot(tid):
    """ينتظر دور الجهة، ويعرض تقدمُها أنها تنتظر. None إن حُذف مفتاحها أو طال الانتظار."""
    end = time.time() + SYNC_TIMEOUT
    slot, told = free_slot(), False
    while not slot and time.time() < end and os.path.exists(KEYS / f"{tid}.env"):
        if not told:
            told = True
            log("sync", tid, "waiting: other syncs are running")
            try:
                PROG_DIR.mkdir(parents=True, exist_ok=True)
                progress_path(tid).write_text('{"phase":"waiting"}', encoding="utf-8")
            except OSError:
                pass  # التقدم للعرض فقط
        time.sleep(0.5)
        slot = free_slot()
    if told:
        progress_path(tid).unlink(missing_ok=True)
    return slot


def sync(tid):
    """مزامنة جهة واحدة بعد أن يأتي دورها، ومن يستدعيها يمسك قفلها. يرجع (meta, None) أو (None, سبب الخطأ)."""
    slot = wait_slot(tid)
    if slot:
        with slot:
            res = run_tool(tid)
    else:
        res = None, "timeout"
    try:
        (KEYS / f"{tid}.env").stat()
    except FileNotFoundError:  # حُذف العميل أثناء المزامنة: لا يبقى ما كتبته
        drop_data(tid)
        return None, "removed"
    except OSError:  # تعذّر الوصول إلى المجلد ليس حذفاً، فتبقى البيانات
        pass
    return res


def run_tool(tid):
    cmd = [sys.executable, "-I", str(TOOLS / "sync_dev.py"), "--env", str(KEYS / f"{tid}.env"), "--id", tid, "--out", str(OUT),
           "--progress", str(progress_path(tid))]
    try:
        p = PROCS[tid] = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        out, err = p.communicate(timeout=SYNC_TIMEOUT)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        return None, "timeout"
    finally:
        PROCS.pop(tid, None)
        try:
            progress_path(tid).unlink()
        except OSError:
            pass
    if p.returncode != 0:
        log("sync failed", tid, (err or out)[-600:])
        return None, "failed"
    try:
        return json.loads(out.strip().splitlines()[-1]), None
    except (ValueError, IndexError):
        return meta_of(tid), None


class Handler(BaseHTTPRequestHandler):
    server_version = "ataa-refresh"
    sys_version = ""

    def log_message(self, fmt, *args):
        log(self.headers.get("X-Real-IP", "-"), fmt % args)

    def _json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._json(405, {"ok": False, "error": "POST فقط"})

    def do_POST(self):
        u = urlsplit(self.path)
        if u.path != "/api/refresh":
            return self._json(404, {"ok": False, "error": "غير موجود"})
        tid = (parse_qs(u.query).get("tenant") or ["dev"])[0]
        if not TID.fullmatch(tid) or not (KEYS / f"{tid}.env").is_file():
            return self._json(404, {"ok": False, "error": "جهة غير معروفة"})
        if cooldown(tid):
            return self._json(200, {"ok": True, "fresh": False, "meta": meta_of(tid)})
        with open(lock_path(tid), "a") as lk:
            try:
                fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return self._json(409, {"ok": False, "error": "مزامنة جارية بالفعل"})
            meta, err = sync(tid)
        if err == "timeout":
            return self._json(504, {"ok": False, "error": "انتهت مهلة المزامنة"})
        if err:
            return self._json(502, {"ok": False, "error": "تعذّر سحب البيانات من منصة الجهة"})
        log("synced", tid, json.dumps((meta or {}).get("counts")))
        return self._json(200, {"ok": True, "fresh": True, "meta": meta})


def run_all():
    bad = 0
    K.report(KEYS, log)
    for tid in tenants():
        with open(lock_path(tid), "a") as lk:
            try:
                fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                log("daily", tid, "skipped: already syncing")  # مزامنة الجهة جارية، فلا تُكرَّر
                continue
            meta, err = sync(tid)
        log("daily", tid, err or json.dumps(meta.get("counts")))
        bad += bool(err) and err != "removed"
    return 1 if bad else 0


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    if sys.argv[1:2] == ["all"]:
        sys.exit(run_all())
    K.report(KEYS, log)
    httpd = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    log(f"ataa refresh api on 127.0.0.1:{PORT}, tenants: {', '.join(tenants())}")
    httpd.serve_forever()
