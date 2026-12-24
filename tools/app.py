#!/usr/bin/env python3
"""خادم لوحة تقارير عطاء: صفحة المدير، ورابط مستقل لكل عميل، والمزامنة.

- /admin                 صفحة المدير (بريد وكلمة مرور). يضيف العملاء ويحدد كلمات مرورهم ويرسل روابطهم.
- /<العميل>/report       تقارير العميل وحده. يدخل بكلمة المرور التي حددها المدير، ويغيّرها إلزامياً
                         في أول دخول، ثم يُدخل مفتاحَي منصته في /<العميل>/connect.
- /<العميل>/data/...     بيانات العميل، لا تُقدَّم إلا لجلسة العميل نفسه أو المدير.
- /<العميل>/feedback     ملاحظات العميل وطلباته ومحادثته مع المدير، و /admin/feedback لكل العملاء (انظر feedback.py).

الحالة (العملاء والمدير وسر الجلسات) في ATAA_STATE، ومفاتيح كل عميل في ATAA_KEYS_DIR/<العميل>.env
ولا تصل إلى المتصفح أبداً، وتُحفظ مشفّرة إن حُدّد ATAA_MASTER_KEY_FILE (انظر keystore.py). البيانات في ATAA_OUT كما تكتبها أداة المزامنة.

الاستخدام:
    python3 tools/app.py serve                         # يستمع على 127.0.0.1:ATAA_PORT
    python3 tools/app.py all                           # يزامن كل العملاء (للمؤقّت كل ساعة)
    python3 tools/app.py init-admin --email <البريد>   # ينشئ حساب المدير بكلمة مرور مؤقتة في ملف
"""
import base64
import hashlib
import hmac
import importlib.util
import json
import math
import os
import re
import secrets
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
SITE = Path(os.environ.get("ATAA_SITE", ROOT / "site"))
STATE = Path(os.environ.get("ATAA_STATE", "/var/lib/ataa-dashboard"))
PORT = int(os.environ.get("ATAA_PORT", "8795"))
ACCEL = os.environ.get("ATAA_ACCEL") == "1"  # خلف nginx: تُقدَّم ملفات البيانات عبر X-Accel-Redirect
SECURE = os.environ.get("ATAA_SECURE") == "1"  # كوكي Secure (على HTTPS)

# أدوات المزامنة الحالية (refresh_api.py) تبقى مصدر المزامنة نفسها
_spec = importlib.util.spec_from_file_location("refresh_api", TOOLS / "refresh_api.py")
R = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(R)
_spec = importlib.util.spec_from_file_location("sync_dev", TOOLS / "sync_dev.py")
S = importlib.util.module_from_spec(_spec)  # قواعد إرسال المفتاح: host_ok وopen_with_keys
_spec.loader.exec_module(S)
_spec = importlib.util.spec_from_file_location("feedback", TOOLS / "feedback.py")
FB = importlib.util.module_from_spec(_spec)  # قواعد ملاحظات العملاء
_spec.loader.exec_module(FB)
_spec = importlib.util.spec_from_file_location("attempts", TOOLS / "attempts.py")
AT = importlib.util.module_from_spec(_spec)  # حد محاولات الدخول
_spec.loader.exec_module(AT)
KEYS, OUT = R.KEYS, R.OUT
K = R.K  # تشفير ملفات المفاتيح (keystore.py)

CID = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?")
RESERVED = {"admin", "api", "ds", "img", "data", "static", "login", "logout", "report", "assets", "favicon.ico", "robots.txt", "_data"}
DATA_FILES = {"meta.json", "beneficiaries.json", "funding-periods.json", "funding-applications.json", "projects.json", "report-catalog.json"}
ADMIN_TTL = 12 * 3600
CLIENT_TTL = 7 * 24 * 3600
MIN_PW = 10
TEMP_PW_TTL = 72 * 3600  # مدة كلمة المرور المؤقتة التي يرسلها المدير
OWN_ROOT = {"dev"}  # معرّف بياناته في المجلد الرئيسي: يبقى لعميل قائم، ولا يُضاف به عميل جديد
LOCK = threading.Lock()
USER_AGENT = "AtaaReportsSync/1.0"


def log(*a):
    print(datetime.now().strftime("%F %T"), *a, file=sys.stderr, flush=True)


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------- state ----------
class StateError(Exception):
    """ملف حالة موجود لا يُقرأ. لا يُعامل كأنه فارغ أبداً، وإلا مُحي ما فيه عند أول حفظ."""
    public = "تعذّرت قراءة ملف الحسابات على الخادم، فلم يُنفَّذ الطلب ولم يُحفظ شيء. راجع سجل الخادم."


class FeedbackUnreadable(StateError):
    public = "تعذّرت قراءة ملف الملاحظات على الخادم، فلم يُحفظ شيء ولم يُحذف شيء. أبلغ مدير اللوحة."


def _read(name, default, valid):
    try:
        d = json.loads((STATE / name).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default  # أول تشغيل
    except (OSError, ValueError) as e:
        raise StateError(f"{STATE / name}: {type(e).__name__}") from e
    if not valid(d):
        raise StateError(f"{STATE / name}: unexpected content")
    return d


def _write(name, obj):
    STATE.mkdir(parents=True, exist_ok=True)
    p = STATE / name
    p.parent.mkdir(mode=0o700, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def clients():
    return _read("clients.json", {}, lambda d: isinstance(d, dict) and all(isinstance(c, dict) for c in d.values()))


def admin():
    return _read("admin.json", None, lambda d: isinstance(d, dict) and d.get("email") and d.get("pw"))


def feedback(cid):
    """ملاحظات عميل. من يغيّرها يقرؤها ويحفظها داخل LOCK نفسه، فلا تضيع ملاحظتان أُرسلتا معاً."""
    try:
        return _read(f"feedback/{cid}.json", FB.blank(), FB.valid)
    except StateError as e:
        raise FeedbackUnreadable(*e.args) from e


def save_feedback(cid, book):
    _write(f"feedback/{cid}.json", book)


def feedback_room(cid):
    """يوقف ما يرسله العميل إن بلغ ملفه الحد، فلا يملأ قرص الخادم."""
    try:
        full = (STATE / "feedback" / f"{cid}.json").stat().st_size >= FB.MAX_BYTES
    except FileNotFoundError:
        full = False
    if full:
        raise FB.Refused(409, "بلغت الملاحظات المحفوظة حدّها الأعلى. تواصل مع مدير اللوحة.")


def drop_feedback(cid):
    for ext in ("json", "tmp"):
        (STATE / "feedback" / f"{cid}.{ext}").unlink(missing_ok=True)


def all_feedback():
    """(صفوف كل العملاء، أسماء من تعذّرت قراءة ملفه). ملف تالف لعميل لا يحجب ملاحظات غيره."""
    rows, broken = [], []
    for cid, c in sorted(clients().items()):
        name = c.get("name") or cid
        try:
            rows += [(cid, name, it) for it in feedback(cid)["items"]]
        except FeedbackUnreadable as e:
            log("ERROR feedback file unreadable:", e)
            broken.append(name)
    return rows, broken


def session_key():
    p = STATE / "session.key"
    try:
        k = p.read_bytes()
        if len(k) >= 32:
            return k
    except FileNotFoundError:
        pass
    except OSError as e:
        raise StateError(f"{p}: {type(e).__name__}") from e
    STATE.mkdir(parents=True, exist_ok=True)
    k = secrets.token_bytes(32)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(k)
    return k


# ---------- passwords ----------
def hash_pw(pw):
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return "scrypt$16384$8$1$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(h).decode()


def check_pw(pw, stored):
    try:
        _, n, r, p, salt, h = stored.split("$")
        got = hashlib.scrypt(pw.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(got, base64.b64decode(h))
    except (ValueError, AttributeError, TypeError):
        return False


def pw_problem(pw):
    if not isinstance(pw, str) or len(pw) < MIN_PW:
        return f"كلمة المرور {MIN_PW} أحرف على الأقل."
    if len(pw) > 200:
        return "كلمة المرور طويلة جداً."
    if not re.search(r"[A-Za-z؀-ۿ]", pw) or not re.search(r"\d", pw):
        return "كلمة المرور تجمع حروفاً وأرقاماً."
    return None


# ---------- sessions ----------
def b64(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make_token(role, cid, ver, ttl):
    body = b64(json.dumps({"r": role, "id": cid, "v": ver, "exp": int(time.time()) + ttl}).encode())
    sig = b64(hmac.new(session_key(), body.encode(), hashlib.sha256).digest())
    return body + "." + sig


def read_token(tok):
    try:
        body, sig = tok.split(".")
        want = b64(hmac.new(session_key(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, want):
            return None
        d = json.loads(unb64(body))
        return d if d.get("exp", 0) > time.time() else None
    except (ValueError, AttributeError):
        return None


ATTEMPTS = AT.Attempts(STATE / "login-attempts.json", log)
NO_PW = hash_pw(secrets.token_hex(16))  # يُفحص مكان كلمة حساب غير موجود، فلا يدل زمن الرد على وجوده


def same(a, b):
    """مقارنة بزمن ثابت، لأي حروف."""
    return hmac.compare_digest(str(a).encode("utf-8", "surrogatepass"), str(b).encode("utf-8", "surrogatepass"))


def in_time(sec):
    """المدة بالعربية، مقرّبة إلى أعلى: «دقيقتين»، «7 دقائق»."""
    n, one, two, few, many = (sec, "ثانية", "ثانيتين", "ثوانٍ", "ثانية") if sec < 60 else (-(-sec // 60), "دقيقة", "دقيقتين", "دقائق", "دقيقة")
    return one if n <= 1 else two if n == 2 else f"{n} {few}" if n <= 10 else f"{n} {many}"


# ---------- linking a client's platform ----------
def ssl_ctx():
    for ca in ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt"):
        if os.path.exists(ca):
            return ssl.create_default_context(cafile=ca)
    return ssl.create_default_context()


def platform_ok(u):
    try:
        x = urlsplit(str(u).strip())
    except ValueError:
        return None
    if x.scheme != "https" or not x.hostname or not re.fullmatch(r"[a-z0-9.-]+", x.hostname):
        return None
    return f"https://{x.hostname}" + (x.path.rstrip("/") if "/api/" in x.path + "/" else "")


def declared_api(host):
    """عنوان الواجهة المكتوب في الصفحة الرئيسية للمنصة (api_url = 'https://…/') إن كان مسموحاً، أو None."""
    try:
        req = urllib.request.Request(f"https://{host}/", headers={"User-Agent": USER_AGENT, "Accept": "text/html"})
        with urllib.request.urlopen(req, timeout=15, context=ssl_ctx()) as r:
            html = r.read(600_000).decode("utf-8", "replace")
    except (urllib.error.URLError, OSError, ValueError):
        return None
    m = re.search(r"""api_url\s*=\s*['"]https://([a-z0-9.-]+)/?['"]""", html)
    return "https://" + m.group(1) if m and S.host_ok(m.group(1), host) else None


def candidates(platform):
    """عنوان البيانات المفتوحة كما تحسبه الصفحة: الرابط نفسه، أو خادم api المشترك مع X-Tenant."""
    x = urlsplit(platform)
    if "/api/" in x.path + "/":
        return [(platform, None)]
    host = x.hostname
    out = []
    # المنصة تعلن عنوان واجهتها في صفحتها الرئيسية (api_url)، كما في grants.rf.org.sa ← api.grants.mytts.sa
    declared = declared_api(host)
    if declared:
        out.append((declared + "/api/v1/open", host))
    out.append((f"https://{host}/api/v1/open", None))
    if not host.startswith("api."):
        out.append((f"https://api.{host}/api/v1/open", None))
        # الخادم المشترك: subsc000.grants.mytts.sa ← api.grants.mytts.sa، و moath.app.dev.… ← api.dev.…
        out += [(f"https://{h}/api/v1/open", host) for h in S.shared_hosts() if host.endswith("." + h.removeprefix("api."))]
    return out


def probe(platform, key, secret):
    """يرجع (base, tenant, None) أو (None, None, رمز الخطأ)."""
    last = "net"
    for base, tenant in candidates(platform):
        h = {"X-Api-Key": key, "Authorization": "Bearer " + secret, "Accept": "application/json", "User-Agent": USER_AGENT}
        if tenant:
            h["X-Tenant"] = tenant
        try:
            with S.open_with_keys(urllib.request.Request(base + "/funding-periods?per_page=1", headers=h), 20, ssl_ctx()) as r:
                d = json.loads(r.read().decode("utf-8"))
                if isinstance(d, dict) and isinstance(d.get("data"), list):
                    return base, tenant, None
                if last == "net":
                    last = "shape"
        except urllib.error.HTTPError as e:
            # رفض المفتاح أوضح سبب يُعرض، فيبقى ولو فشلت العناوين التالية لسبب آخر
            if e.code in (401, 403) or last not in ("401", "403"):
                last = str(e.code)
        except (urllib.error.URLError, OSError, ValueError):
            pass  # عنوان غير موجود: يُجرَّب التالي
    return None, None, last


def clean(v):
    v = str(v or "").strip()
    return v if v and len(v) <= 300 and re.fullmatch(r"[\x21-\x7e]+", v) else None


def write_env(cid, base, tenant, key, secret, name):
    lines = [f"ATAA_API_BASE={base}"]
    if tenant:
        lines.append(f"ATAA_TENANT={tenant}")
    lines += [f"ATAA_API_KEY={key}", f"ATAA_API_SECRET={secret}", "ATAA_ENTITY_NAME=" + re.sub(r"[\r\n=]", " ", name)]
    K.write(KEYS, cid, "\n".join(lines) + "\n")


def saved(cid, base, tenant, key, secret):
    """هل هذه مفاتيح العميل المحفوظة نفسها؟"""
    try:
        e = K.read(KEYS / f"{cid}.env", cid)
    except (K.KeystoreError, OSError):
        return False
    pairs = (("ATAA_API_BASE", base), ("ATAA_TENANT", tenant or ""), ("ATAA_API_KEY", key), ("ATAA_API_SECRET", secret))
    return all([same(e.get(k) or "", v) for k, v in pairs])


def when(iso):
    """الوقت بالثواني، أو None لنص غير صالح."""
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def meta_of(cid, c):
    """وصف آخر مزامنة للعميل. بيانات dev في المجلد الرئيسي، وقد تكون أقدم من العميل نفسه، فلا تُعد له إلا ما سُحب بعد إضافته."""
    m = R.meta_of(cid)
    if m and cid == "dev":
        born = [t for t in (when(c.get("created_at")), when(c.get("keys_set_at"))) if t]  # عميل نُقل من النظام السابق: وقت أول مزامنة له
        if born and (when(m.get("synced_at")) or 0) < min(born):
            return None
    return m


def temp_expired(c):
    """كلمة مؤقتة لم تُستبدل خلال مدتها. بلا وقت إصدار تُعد سارية حتى يُسجَّل لها وقت (date_temporary)."""
    t = when(c.get("pw_temp_at")) if c.get("must_change") and c.get("pw") else None
    return t is not None and time.time() - t >= TEMP_PW_TTL


def date_temporary():
    """حسابات أُنشئت قبل تسجيل وقت الإصدار: تبدأ مدتها من أول تشغيل."""
    with LOCK:
        cs = clients()
        old = [c for c in cs.values() if c.get("must_change") and c.get("pw") and when(c.get("pw_temp_at")) is None]
        for c in old:
            c["pw_temp_at"] = now_iso()
        if old:
            _write("clients.json", cs)
            log("temporary passwords dated now:", len(old))


def data_dir(cid):
    return OUT if cid == "dev" else OUT / "tenants" / cid


def drop_data(cid):
    """يحذف بيانات عميل محذوف بعد حذف مفتاحه. المزامنة الجارية تتوقف وتحذف ما كتبته (refresh_api.sync)."""
    R.stop(cid)
    R.drop_data(cid)
    JOBS.pop(cid, None)


JOBS = {}  # آخر نتيجة مزامنة لكل عميل في هذه العملية: {"error", "finished"}
ACTIVE = set()  # مزامنات تعمل الآن من هذه العملية؛ إعادة التشغيل بعد النشر تنتظرها
LINKING = []  # عملاء يُتحقق من مفاتيحهم الآن


def vacant(cid):
    """هل المعرّف خالٍ من أثر عميل سابق؟ لا يُعاد استخدامه قبل أن ينتهي ربطه ومزامنته، ثم تُحذف أي بيانات باقية."""
    import fcntl
    if cid in LINKING:
        return False
    OUT.mkdir(parents=True, exist_ok=True)
    with open(R.lock_path(cid), "a") as lk:
        for _ in range(30):  # المزامنة التي أوقفها الحذف تنتهي في لحظات
            try:
                fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                time.sleep(0.1)
                continue
            R.drop_data(cid)
            drop_feedback(cid)
            return True
    return False


def cooldown(cid):
    """الثواني الباقية قبل أن يُسمح بتحديث يدوي: بعد مزامنة ناجحة، ومهلة أقصر بعد محاولة فاشلة."""
    j = JOBS.get(cid)
    left = R.FAIL_COOLDOWN - (time.time() - j["finished"]) if j and j.get("error") else 0
    return max(R.cooldown(cid), math.ceil(left) if 0 < left <= R.FAIL_COOLDOWN else 0)


def start_sync(cid, first=False):
    """يبدأ المزامنة في الخلفية ويعود فوراً بـ (هل بدأت؟، ثواني الانتظار إن رُفضت). `first`: بعد ربط مفتاح جديد، بلا مهلة."""
    import fcntl
    OUT.mkdir(parents=True, exist_ok=True)
    lk = open(R.lock_path(cid), "a")
    try:
        fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lk.close()
        return False, 0
    wait = 0 if first else cooldown(cid)
    if wait:
        lk.close()
        return False, wait
    JOBS.pop(cid, None)
    ACTIVE.add(cid)

    def run():
        try:
            meta, err = R.sync(cid)
            if err != "removed":
                JOBS[cid] = {"error": err, "finished": time.time()}
            log("sync", cid, err or json.dumps((meta or {}).get("counts")))
        finally:
            ACTIVE.discard(cid)
            lk.close()

    threading.Thread(target=run, daemon=True).start()
    return True, 0


def too_soon(cid, wait):
    why = "حُدّثت البيانات قبل قليل" if R.cooldown(cid) else "تعذّرت آخر محاولة"
    return {"ok": False, "error": f"{why}. يمكنك التحديث بعد {in_time(wait)}.", "wait": wait}


def sync_state(cid):
    running = R.is_running(cid)
    st = {"running": running, "progress": R.progress_of(cid) if running else None, "wait": 0 if running else cooldown(cid)}
    j = JOBS.get(cid)
    if not running and j and j.get("error") and time.time() - j["finished"] < 3600:
        st["error"] = j["error"]
    return st


EMAIL = re.compile(r"[^@\s]{1,64}@[a-z0-9-]+(\.[a-z0-9-]+)+")


def email_ok(v):
    e = str(v or "").strip().lower()
    return e if len(e) <= 120 and EMAIL.fullmatch(e) else None


def client_view(cid, c):
    m = meta_of(cid, c) or {}
    return {
        "id": cid, "name": c.get("name") or cid, "platform": c.get("platform") or "", "email": c.get("email") or "",
        "disabled": bool(c.get("disabled")), "has_password": bool(c.get("pw")),
        "must_change": bool(c.get("must_change")), "pw_expired": temp_expired(c), "linked": (KEYS / f"{cid}.env").is_file(),
        "keys_set_at": c.get("keys_set_at"), "last_login": c.get("last_login"), "created_at": c.get("created_at"),
        "synced_at": m.get("synced_at"), "counts": m.get("counts") or {}, "sync": sync_state(cid),
    }


# ---------- pages ----------
def portal(page, extra=None):
    cfg = {"page": page, **(extra or {})}
    html = (SITE / "portal.html").read_text(encoding="utf-8")
    js = json.dumps(cfg, ensure_ascii=False).replace("<", "\\u003c")
    return html.replace("/*PORTAL-CONFIG*/", "window.PORTAL=" + js + ";", 1)


def report_html(cid, c, viewer):
    html = (SITE / "index.html").read_text(encoding="utf-8")
    cfg = {"id": cid, "name": c.get("name") or cid, "viewer": viewer}
    if viewer == "client":
        cfg["email"] = c.get("email") or ""  # يظهر في ترويسة العميل نفسه، ولا يصل لمعاينة المدير
        cfg["feedback"] = {"limits": FB.LIMITS}
        try:
            cfg["feedback"]["unread"] = FB.client_list(feedback(cid))["unread"]
        except FeedbackUnreadable as e:  # التقارير نفسها لا تتوقف على ملف الملاحظات
            log("ERROR feedback file unreadable:", e)
    js = "<script>window.ATAA_CLIENT=" + json.dumps(cfg, ensure_ascii=False).replace("<", "\\u003c") + ";</script>"
    return html.replace("<head>", "<head>\n" + js, 1)


CTYPES = {".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".json": "application/json; charset=utf-8",
          ".md": "text/plain; charset=utf-8", ".txt": "text/plain; charset=utf-8", ".js": "application/javascript; charset=utf-8", ".png": "image/png"}


class Handler(BaseHTTPRequestHandler):
    server_version = "ataa"
    sys_version = ""

    def log_message(self, fmt, *args):
        log(self.ip(), fmt % args)

    def ip(self):
        return self.headers.get("X-Real-IP") or self.client_address[0]

    def secure(self):
        return SECURE or self.headers.get("X-Forwarded-Proto") == "https"

    # ----- responses -----
    def send(self, code, body, ctype="text/html; charset=utf-8", headers=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        for k, v in (headers or []):
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def json(self, code, obj, headers=None):
        self.send(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8", headers)

    def redirect(self, to, headers=None):
        self.send_response(302)
        self.send_header("Location", to)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or []):
            self.send_header(k, v)
        self.end_headers()

    def cookie(self, name, value, path, ttl):
        # بلا Max-Age عند الدخول: تنتهي الجلسة بإغلاق المتصفح، ومدة الرمز نفسه حدٌّ أعلى
        attrs = f"{name}={value}; Path={path}; HttpOnly; SameSite=Lax" + ("" if ttl else "; Max-Age=0")
        return ("Set-Cookie", attrs + ("; Secure" if self.secure() else ""))

    def not_found(self):
        self.send(404, portal("notfound"))

    def static(self, rel):
        p = (SITE / rel).resolve()
        if SITE.resolve() not in p.parents or not p.is_file() or p.name.startswith("."):
            return self.send(404, "not found", "text/plain; charset=utf-8")
        self.send(200, p.read_bytes(), CTYPES.get(p.suffix, "application/octet-stream"))

    # ----- sessions -----
    def cookies(self):
        out = {}
        for part in (self.headers.get("Cookie") or "").split(";"):
            if "=" in part:
                k, v = part.strip().split("=", 1)
                out.setdefault(k, v)
        return out

    def admin_session(self):
        a = admin()
        t = read_token(self.cookies().get("ataa_admin", ""))
        if a and t and t.get("r") == "a" and t.get("v") == a.get("ver", 0):
            return a
        return None

    def client_session(self, cid):
        c = clients().get(cid)
        t = read_token(self.cookies().get("ataa_client", ""))
        if c and not c.get("disabled") and t and t.get("r") == "c" and t.get("id") == cid and t.get("v") == c.get("ver", 0) and not temp_expired(c):
            return c
        return None

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 20000:
            return None
        try:
            d = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
            return d if isinstance(d, dict) else None
        except (ValueError, UnicodeDecodeError):
            return None

    def same_origin(self):
        o = self.headers.get("Origin")
        if not o:
            return True
        host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or ""
        return urlsplit(o).netloc == host

    # ----- routing -----
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        self.guarded(self.route_get)

    def do_POST(self):
        self.guarded(self.route_post)

    def guarded(self, route):
        try:
            route()
        except StateError as e:
            log("ERROR state file unreadable, nothing written:", e)
            path = urlsplit(self.path).path
            if self.command == "POST" or "/data/" in path or path == "/admin/clients":
                return self.json(503, {"ok": False, "error": e.public})
            self.send(503, portal("unavailable"))

    def route_get(self):
        path = urlsplit(self.path).path
        parts = [p for p in path.split("/") if p]
        if not parts:
            return self.redirect("/admin")
        if parts[0] in ("ds", "img"):
            return self.static("/".join(parts))
        if parts[0] == "admin":
            a = admin()
            s = self.admin_session()
            if len(parts) == 1:
                if not s:
                    return self.send(200, portal("admin-login", {"ready": bool(a)}))
                return self.send(200, portal("admin-password" if s.get("must_change") else "admin", {"email": s["email"]}))
            if parts[1:] == ["password"] and s:
                return self.send(200, portal("admin-password", {"email": s["email"], "voluntary": not s.get("must_change")}))
            if parts[1:] == ["clients"] and s and not s.get("must_change"):
                cs = clients()
                rows, broken = all_feedback()
                return self.json(200, {"ok": True, "clients": [client_view(k, v) for k, v in sorted(cs.items())],
                                       "feedback": {**FB.attention({"items": [r[2] for r in rows]}), "broken": len(broken)}})
            if parts[1:] == ["feedback"] and s and not s.get("must_change"):
                return self.send(200, portal("admin-feedback", {"email": s["email"], "feedback": {
                    "types": FB.TYPES, "statuses": FB.STATUSES, "priorities": FB.PRIORITIES, "limits": FB.LIMITS}}))
            return self.redirect("/admin")
        cid = parts[0]
        c = clients().get(cid) if CID.fullmatch(cid) and cid not in RESERVED else None
        if not c:
            return self.not_found()
        rest = parts[1:]
        if rest and rest[0] in ("ds", "img"):
            return self.static("/".join(rest))
        a = self.admin_session()
        a = a if a and not a.get("must_change") else None
        s = self.client_session(cid)
        if c.get("disabled") and not a:
            return self.send(403, portal("disabled", {"client": {"id": cid, "name": c.get("name") or cid}}))
        info = {"client": {"id": cid, "name": c.get("name") or cid, "platform": c.get("platform") or ""}}
        if not rest:
            return self.redirect(f"/{cid}/report")
        if rest == ["login"]:
            if s and not s.get("must_change"):
                return self.redirect(f"/{cid}/report")
            return self.send(200, portal("client-login", info))
        if not s and not a:
            if rest[0] == "data":
                return self.json(401, {"ok": False, "error": "login"})
            return self.redirect(f"/{cid}/login")
        if s and s.get("must_change") and rest != ["password"]:
            if rest[0] == "data":
                return self.json(403, {"ok": False, "error": "password"})
            return self.redirect(f"/{cid}/password")
        if rest == ["password"]:
            if not s:
                return self.redirect(f"/{cid}/report")
            return self.send(200, portal("client-password", {**info, "forced": bool(s.get("must_change"))}))
        linked = (KEYS / f"{cid}.env").is_file()
        if rest == ["feedback"]:
            if not s:
                return self.redirect(f"/admin/feedback?client={cid}")
            info["client"]["email"] = c.get("email") or ""
            return self.send(200, portal("client-feedback", {**info, "linked": linked, "feedback": {
                "types": FB.TYPES, "statuses": FB.STATUSES, "limits": FB.LIMITS}}))
        if rest == ["connect"]:
            if not s:
                return self.redirect(f"/{cid}/report")
            info["linked"] = linked
            info["keys_set_at"] = c.get("keys_set_at")
            return self.send(200, portal("client-connect", info))
        if rest == ["report"]:
            if s and not linked:
                return self.redirect(f"/{cid}/connect")
            preview = "fb" in parse_qs(urlsplit(self.path).query)  # معاينة ملاحظة: للمدير ولو كان داخلاً بحساب العميل أيضاً
            return self.send(200, report_html(cid, c, "admin" if a and (preview or not s) else "client"))
        if rest[0] == "data" and len(rest) == 2:
            name = rest[1]
            if name == "tenants.json":
                return self.json(200, [{"id": cid, "dir": "data", "meta": meta_of(cid, c) or {}}])
            if name == "report-catalog.json":
                return self.static("data/report-catalog.json") if not (OUT / name).is_file() else self.file(OUT / name, "/_data/" + name)
            if name not in DATA_FILES:
                return self.json(404, {"ok": False})
            if cid in OWN_ROOT and not meta_of(cid, c):
                return self.json(404, {"ok": False})
            d = data_dir(cid)
            rel = ("" if cid == "dev" else f"tenants/{cid}/") + name
            return self.file(d / name, "/_data/" + rel)
        return self.not_found()

    def file(self, p, accel):
        # يحتفظ المتصفح بنسخة خاصة ويتحقق في كل تحميل: إن لم تتغير البيانات منذ آخر مزامنة يرد الخادم 304 بلا تنزيل
        if ACCEL:
            self.send_response(200)
            self.send_header("X-Accel-Redirect", accel)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "private, no-cache")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if not p.is_file():
            return self.json(404, {"ok": False})
        st = p.stat()
        tag = f'"{int(st.st_mtime):x}-{st.st_size:x}"'
        if self.headers.get("If-None-Match") == tag:
            self.send_response(304)
            self.send_header("ETag", tag)
            self.send_header("Cache-Control", "private, no-cache")
            self.end_headers()
            return
        body = p.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("ETag", tag)
        self.send_header("Cache-Control", "private, no-cache")
        self.end_headers()
        self.wfile.write(body)

    def route_post(self):
        if not self.same_origin():
            return self.json(403, {"ok": False, "error": "origin"})
        parts = [p for p in urlsplit(self.path).path.split("/") if p]
        if parts[:2] == ["api", "admin"]:
            return self.admin_api(parts[2:])
        if len(parts) >= 3 and parts[1] == "api" and CID.fullmatch(parts[0]):
            if parts[2:] != ["connect"]:
                return self.client_api(parts[0], parts[2:])
            LINKING.append(parts[0])
            try:
                return self.client_api(parts[0], parts[2:])
            finally:
                LINKING.remove(parts[0])
        return self.json(404, {"ok": False})

    def slow_down(self, wait):
        self.json(429, {"ok": False, "error": f"محاولات كثيرة. حاول بعد {in_time(wait)}.", "wait": wait}, [("Retry-After", str(wait))])

    # ----- admin api -----
    def admin_api(self, rest):
        d = self.body()
        if d is None:
            return self.json(400, {"ok": False, "error": "طلب غير صالح"})
        ip = self.ip()
        if rest == ["login"]:
            a = admin()
            email = str(d.get("email") or "").strip().lower()
            ticket, wait = ATTEMPTS.reserve(ip, "admin", email)
            if not ticket:
                return self.slow_down(wait)
            pw_ok = check_pw(str(d.get("password") or ""), a["pw"] if a else NO_PW)  # يُحسب دائماً، كما في دخول العميل
            if not a or not same(email, a["email"]) or not pw_ok:
                log("admin login failed", ip)
                return self.json(401, {"ok": False, "error": "البريد أو كلمة المرور غير صحيحة."})
            ATTEMPTS.success(ticket)
            with LOCK:
                a = admin()
                a["last_login"] = now_iso()
                _write("admin.json", a)
            log("admin login", ip)
            return self.json(200, {"ok": True, "must_change": bool(a.get("must_change"))},
                             [self.cookie("ataa_admin", make_token("a", "", a.get("ver", 0), ADMIN_TTL), "/", ADMIN_TTL)])
        if rest == ["logout"]:
            return self.json(200, {"ok": True}, [self.cookie("ataa_admin", "", "/", 0), ("Clear-Site-Data", '"cache"')])
        s = self.admin_session()
        if not s:
            return self.json(401, {"ok": False, "error": "انتهت الجلسة. سجّل الدخول من جديد."})
        if rest == ["password"]:
            # أول دخول بكلمة مؤقتة: يكفي أنه دخل بها، فلا تُطلب مرة أخرى
            if not s.get("must_change") and not check_pw(str(d.get("current") or ""), s["pw"]):
                return self.json(400, {"ok": False, "error": "كلمة المرور الحالية غير صحيحة.", "field": "current"})
            new = d.get("new")
            bad = pw_problem(new)
            if bad or check_pw(str(new), s["pw"]):
                return self.json(400, {"ok": False, "error": bad or "اختر كلمة مرور مختلفة عن الحالية.", "field": "new"})
            with LOCK:
                a = admin()
                a.update(pw=hash_pw(new), must_change=False, ver=a.get("ver", 0) + 1, pw_changed_at=now_iso())
                _write("admin.json", a)
            p = STATE / "admin-initial-password"
            if p.exists():
                p.unlink()
            log("admin password changed", ip)
            return self.json(200, {"ok": True}, [self.cookie("ataa_admin", make_token("a", "", a["ver"], ADMIN_TTL), "/", ADMIN_TTL)])
        if s.get("must_change"):
            return self.json(403, {"ok": False, "error": "غيّر كلمة المرور المؤقتة أولاً."})
        if rest[:1] == ["feedback"]:
            return self.admin_feedback(rest[1:], d, s["email"])
        if rest == ["clients"]:
            cid = str(d.get("id") or "").strip().lower()
            name = str(d.get("name") or "").strip()
            plat = platform_ok(d.get("platform"))
            email = email_ok(d.get("email"))
            pw = d.get("password")
            if not CID.fullmatch(cid) or cid in RESERVED:
                return self.json(400, {"ok": False, "field": "id", "error": "المعرّف حروف إنجليزية صغيرة وأرقام وشرطة (-) فقط، من 1 إلى 40 حرفاً."})
            if cid in OWN_ROOT:
                return self.json(400, {"ok": False, "field": "id", "error": "هذا المعرّف محجوز. اختر معرّفاً آخر."})
            if not name or len(name) > 120:
                return self.json(400, {"ok": False, "field": "name", "error": "اكتب اسم العميل."})
            if not plat:
                return self.json(400, {"ok": False, "field": "platform", "error": "رابط المنصة يبدأ بـ https://"})
            if not email:
                return self.json(400, {"ok": False, "field": "email", "error": "اكتب بريد العميل الذي يدخل به."})
            bad = pw_problem(pw)
            if bad:
                return self.json(400, {"ok": False, "field": "password", "error": bad})
            with LOCK:
                cs = clients()
                if cid in cs:
                    return self.json(409, {"ok": False, "field": "id", "error": "هذا المعرّف مستخدم لعميل آخر."})
                if not vacant(cid):
                    return self.json(409, {"ok": False, "field": "id", "error": "ما زالت بيانات العميل السابق بهذا المعرّف تُحذف. حاول بعد قليل."})
                cs[cid] = {"name": name, "platform": plat, "email": email, "pw": hash_pw(pw), "must_change": True, "pw_temp_at": now_iso(),
                           "ver": secrets.randbits(48), "created_at": now_iso()}  # رقم جلسات لا يتكرر بين عميل وآخر
                _write("clients.json", cs)
            log("client added", cid, ip)
            return self.json(200, {"ok": True, "client": client_view(cid, cs[cid])})
        if len(rest) >= 2 and rest[0] == "clients" and CID.fullmatch(rest[1]):
            cid, act = rest[1], (rest[2] if len(rest) > 2 else "")
            with LOCK:
                cs = clients()
                c = cs.get(cid)
                if not c:
                    return self.json(404, {"ok": False, "error": "عميل غير موجود"})
                if act == "":
                    if "name" in d:
                        name = str(d.get("name") or "").strip()
                        if not name or len(name) > 120:
                            return self.json(400, {"ok": False, "field": "name", "error": "اكتب اسم العميل."})
                        c["name"] = name
                    if "platform" in d:
                        plat = platform_ok(d.get("platform"))
                        if not plat:
                            return self.json(400, {"ok": False, "field": "platform", "error": "رابط المنصة يبدأ بـ https://"})
                        c["platform"] = plat
                    if "email" in d:
                        email = email_ok(d.get("email"))
                        if not email:
                            return self.json(400, {"ok": False, "field": "email", "error": "اكتب بريد العميل الذي يدخل به."})
                        if email != c.get("email"):
                            c["email"] = email
                            c["ver"] = c.get("ver", 0) + 1
                    if "disabled" in d:
                        c["disabled"] = bool(d["disabled"])
                        c["ver"] = c.get("ver", 0) + 1  # يُخرج العميل من جلسته
                elif act == "password":
                    bad = pw_problem(d.get("password"))
                    if bad:
                        return self.json(400, {"ok": False, "field": "password", "error": bad})
                    c.update(pw=hash_pw(d["password"]), must_change=True, pw_temp_at=now_iso(), ver=c.get("ver", 0) + 1)
                elif act == "delete":
                    cs.pop(cid)
                    _write("clients.json", cs)
                    drop_feedback(cid)
                    K.remove(KEYS, cid)
                    drop_data(cid)
                    log("client deleted", cid, ip)
                    return self.json(200, {"ok": True})
                elif act != "sync":
                    return self.json(404, {"ok": False})
                _write("clients.json", cs)
            if act == "sync":
                if not (KEYS / f"{cid}.env").is_file():
                    return self.json(400, {"ok": False, "error": "لم يُدخل العميل مفاتيح منصته بعد."})
                _, wait = start_sync(cid)  # إن كانت جارية فالعرض يتابعها
                if wait:
                    return self.json(429, too_soon(cid, wait))
            log("client updated", cid, act or "edit", ip)
            return self.json(200, {"ok": True, "client": client_view(cid, clients()[cid])})
        return self.json(404, {"ok": False})

    # ----- client api -----
    def client_api(self, cid, rest):
        d = self.body()
        if d is None:
            return self.json(400, {"ok": False, "error": "طلب غير صالح"})
        ip = self.ip()
        c = clients().get(cid)
        if not c or c.get("disabled"):
            return self.json(404, {"ok": False, "error": "غير موجود"})
        if rest == ["login"]:
            email_in = str(d.get("email") or "").strip().lower()
            ticket, wait = ATTEMPTS.reserve(ip, cid, email_in)
            if not ticket:
                return self.slow_down(wait)
            pw_ok = check_pw(str(d.get("password") or ""), c.get("pw") or NO_PW) and bool(c.get("pw"))  # يُحسب دائماً فلا يكشف التوقيت أيّهما الخطأ
            if not c.get("email") or not same(email_in, c["email"]) or not pw_ok:
                log("client login failed", cid, ip)
                return self.json(401, {"ok": False, "error": "البريد أو كلمة المرور غير صحيحة."})
            if temp_expired(c):  # بعد التحقق منها، فلا تكشف الرسالة شيئاً لمن لا يعرفها
                ATTEMPTS.success(ticket, known=False)
                log("temporary password expired", cid, ip)
                return self.json(403, {"ok": False, "error": "انتهت صلاحية كلمة المرور المؤقتة. اطلب من المدير كلمة جديدة."})
            ATTEMPTS.success(ticket)
            with LOCK:
                cs = clients()
                cs[cid]["last_login"] = now_iso()
                _write("clients.json", cs)
            log("client login", cid, ip)
            nxt = "password" if c.get("must_change") else ("report" if (KEYS / f"{cid}.env").is_file() else "connect")
            return self.json(200, {"ok": True, "next": f"/{cid}/{nxt}"},
                             [self.cookie("ataa_client", make_token("c", cid, c.get("ver", 0), CLIENT_TTL), f"/{cid}/", CLIENT_TTL)])
        if rest == ["logout"]:
            return self.json(200, {"ok": True}, [self.cookie("ataa_client", "", f"/{cid}/", 0), ("Clear-Site-Data", '"cache"')])
        s = self.client_session(cid)
        a = self.admin_session()
        if rest == ["refresh"] and (s and not s.get("must_change") or a and not a.get("must_change")):
            if not (KEYS / f"{cid}.env").is_file():
                return self.json(404, {"ok": False, "error": "لم تُربط المنصة بعد"})
            started, wait = start_sync(cid)
            log("refresh", cid, "started" if started else "too soon" if wait else "already running")
            if wait:
                return self.json(429, too_soon(cid, wait))
            return self.json(202, {"ok": True, "started": started, "sync": sync_state(cid)})
        if rest == ["status"] and (s and not s.get("must_change") or a and not a.get("must_change")):
            return self.json(200, {"ok": True, "sync": sync_state(cid), "synced_at": (meta_of(cid, c) or {}).get("synced_at")})
        if not s:
            return self.json(401, {"ok": False, "error": "انتهت الجلسة. سجّل الدخول من جديد."})
        if rest == ["password"]:
            if not s.get("must_change") and not check_pw(str(d.get("current") or ""), s["pw"]):
                return self.json(400, {"ok": False, "field": "current", "error": "كلمة المرور الحالية غير صحيحة."})
            new = d.get("new")
            bad = pw_problem(new)
            if bad or check_pw(str(new), s["pw"]):
                return self.json(400, {"ok": False, "field": "new", "error": bad or "اختر كلمة مرور مختلفة عن التي أرسلها المدير."})
            with LOCK:
                cs = clients()
                cc = cs[cid]
                cc.update(pw=hash_pw(new), must_change=False, ver=cc.get("ver", 0) + 1, pw_changed_at=now_iso())
                cc.pop("pw_temp_at", None)
                _write("clients.json", cs)
            log("client password changed", cid, ip)
            nxt = "report" if (KEYS / f"{cid}.env").is_file() else "connect"
            return self.json(200, {"ok": True, "next": f"/{cid}/{nxt}"},
                             [self.cookie("ataa_client", make_token("c", cid, cc["ver"], CLIENT_TTL), f"/{cid}/", CLIENT_TTL)])
        if s.get("must_change"):
            return self.json(403, {"ok": False, "error": "غيّر كلمة المرور أولاً."})
        if rest[:1] == ["feedback"]:
            return self.client_feedback(cid, rest[1:], d)
        if rest == ["connect"]:
            key, secret = clean(d.get("key")), clean(d.get("secret"))
            if not key or not secret:
                return self.json(400, {"ok": False, "error": "أدخل المفتاح والسر كما يظهران في منصتك."})
            plat = s.get("platform")
            if not plat:
                return self.json(400, {"ok": False, "error": "لم يحدد المدير رابط منصتك بعد. تواصل معه."})
            ticket, wait = ATTEMPTS.reserve(ip, "connect:" + cid)
            if not ticket:
                return self.slow_down(wait)
            base, tenant, err = probe(plat, key, secret)
            if err:
                msg = {"401": "المفتاح أو السر غير صحيح، أو انتهت صلاحيته.", "403": "المفتاح صحيح لكنه لا يملك صلاحية قراءة.",
                       "net": "تعذّر الوصول إلى منصتك. تأكد من رابط المنصة مع المدير.", "shape": "ردّت المنصة ببيانات غير متوقعة."}.get(err, f"تعذّر الربط (رمز {err}).")
                return self.json(400, {"ok": False, "error": msg})
            ATTEMPTS.success(ticket)
            new = not saved(cid, base, tenant, key, secret)
            try:
                write_env(cid, base, tenant, key, secret, s.get("name") or cid)
            except K.KeystoreError as e:
                log("client keys not saved", cid, e)
                return self.json(503, {"ok": False, "error": "تعذّر حفظ المفاتيح بأمان، فلم تُحفظ. تواصل مع المدير."})
            with LOCK:
                cs = clients()
                if cid not in cs:  # حُذف العميل أثناء التحقق من المفتاح
                    (KEYS / f"{cid}.env").unlink(missing_ok=True)
                    return self.json(404, {"ok": False, "error": "غير موجود"})
                cs[cid]["keys_set_at"] = now_iso()
                _write("clients.json", cs)
            log("client linked", cid, ip)
            start_sync(cid, first=new)
            return self.json(200, {"ok": True, "next": f"/{cid}/report"})
        return self.json(404, {"ok": False})

    # ----- feedback -----
    def client_feedback(self, cid, rest, d):
        """العميل: list، أو ملاحظة جديدة (بلا شيء)، أو <الرقم>/open و <الرقم>/reply. لا يُفتح إلا ملف صاحب الجلسة."""
        try:
            with LOCK:
                c = self.client_session(cid)  # قد يُحذف العميل أو يُوقف أثناء الطلب، فلا يُكتب ملفه بعد حذفه
                if not c or c.get("must_change"):
                    raise FB.Refused(401, "انتهت الجلسة. سجّل الدخول من جديد.")
                book = feedback(cid)
                if rest == ["list"]:
                    out = FB.client_list(book)
                else:
                    act = "submit" if not rest else rest[1] if len(rest) == 2 else ""
                    if act == "open":
                        it = FB.find(book, rest[0])
                    elif act in ("submit", "reply"):
                        feedback_room(cid)
                        it = FB.submit(book, d, now_iso()) if act == "submit" else FB.reply(book, rest[0], d, now_iso())
                    else:
                        raise FB.Refused(404, "غير موجود")
                    if FB.mark_read(it, "client") or act != "open":
                        save_feedback(cid, book)
                    if act != "open":
                        log("feedback", act, cid, it["id"], self.ip())
                    out = {"item": FB.client_item(it, True), "unread": FB.client_list(book)["unread"]}
        except FB.Refused as e:
            return self.json(e.code, e.body())
        return self.json(200, {"ok": True, **out})

    def admin_feedback(self, rest, d, who):
        """المدير: list و csv بالفلاتر نفسها، و <العميل>/<الرقم>/<الإجراء>."""
        f = {k: d[k][:200] for k in ("client", "status", "type", "tab", "q") if isinstance(d.get(k), str)}
        try:
            if rest in (["list"], ["csv"]):
                rows, broken = all_feedback()
                if rest == ["csv"]:
                    log("feedback exported", self.ip())
                    return self.send(200, FB.to_csv(rows, f), "text/csv; charset=utf-8")
                n = d.get("limit")
                n = n if isinstance(n, int) and 0 < n <= 100_000 else 50
                return self.json(200, {"ok": True, **FB.admin_list(rows, f, n), "broken": broken,
                                       "clients": [[k, c.get("name") or k] for k, c in sorted(clients().items())]})
            if len(rest) != 3:
                raise FB.Refused(404, "غير موجود")
            cid, n, act = rest
            with LOCK:
                c = clients().get(cid)
                if not c:
                    raise FB.Refused(404, "عميل غير موجود")
                book = feedback(cid)
                if act == "open":
                    it = FB.find(book, n)
                else:
                    it = FB.admin_act(book, n, act, d, who, now_iso())
                if FB.mark_read(it, "admin") or act != "open":
                    save_feedback(cid, book)
                out = FB.admin_item(it, cid, c.get("name") or cid, True)
            if act != "open":
                log("feedback", act, cid, out["id"], self.ip())
        except FB.Refused as e:
            return self.json(e.code, e.body())
        return self.json(200, {"ok": True, "item": out})


# ---------- commands ----------
def init_admin(email):
    email = email.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", email):
        sys.exit("بريد غير صالح")
    if admin():
        sys.exit("حساب المدير موجود بالفعل")
    # العملاء الذين لهم ملف مفاتيح قبل هذا النظام. تُقرأ ملفاتهم قبل أي كتابة، فلا يبقى الإعداد ناقصاً إن تعذّر فكّها
    cs = clients()
    try:
        envs = {tid: K.read(KEYS / f"{tid}.env", tid) for tid in R.tenants() if tid not in cs}
    except K.KeystoreError as e:
        sys.exit(f"client keys: {e}")
    pw = secrets.token_urlsafe(12) + "7a"
    _write("admin.json", {"email": email, "pw": hash_pw(pw), "must_change": True, "ver": 1, "created_at": now_iso()})
    p = STATE / "admin-initial-password"
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(pw + "\n")
    # يُضافون بلا كلمة مرور حتى يحددها المدير
    for tid, env in envs.items():
        plat = ("https://" + env["ATAA_TENANT"]) if env.get("ATAA_TENANT") else env.get("ATAA_API_BASE", "")
        m = R.meta_of(tid) or {}
        cs[tid] = {"name": env.get("ATAA_ENTITY_NAME") or m.get("entity_name") or tid, "platform": plat, "pw": None,
                   "must_change": True, "ver": 1, "created_at": now_iso(), "keys_set_at": m.get("synced_at")}
    _write("clients.json", cs)
    print(f"admin: {email}; temporary password in {p}; clients: {', '.join(sorted(cs)) or '-'}")


if __name__ == "__main__":
    cmd = sys.argv[1:2]
    if cmd == ["all"]:
        sys.exit(R.run_all())
    if cmd == ["init-admin"]:
        a = sys.argv[2:]
        try:
            clients()  # ملف عملاء تالف يوقف الإعداد قبل كتابة أي شيء
            init_admin(a[a.index("--email") + 1] if "--email" in a else "")
        except StateError as e:
            sys.exit(f"state file unreadable, nothing written: {e}")
        sys.exit(0)
    session_key()
    try:
        date_temporary()
    except StateError as e:  # يبقى الخادم ليعرض الخطأ
        log("ERROR state file unreadable:", e)

    def watch():
        """النشر من GitHub يحدّث الكود دون صلاحية إعادة تشغيل الخدمة، فيخرج الخادم عند تغيّر ملفاته ويعيده systemd."""
        files = [TOOLS / "app.py", TOOLS / "refresh_api.py", TOOLS / "sync_dev.py", TOOLS / "keystore.py", TOOLS / "feedback.py", TOOLS / "attempts.py"]
        stamp = [f.stat().st_mtime if f.exists() else 0 for f in files]
        while True:
            time.sleep(20)
            if [f.stat().st_mtime if f.exists() else 0 for f in files] != stamp:
                if ACTIVE:  # إعادة التشغيل توقف المزامنة الجارية، فتُؤجَّل حتى تنتهي
                    continue
                log("code changed, restarting")
                os._exit(3)

    threading.Thread(target=watch, daemon=True).start()
    K.report(KEYS, log)
    httpd = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    try:
        names = ", ".join(sorted(clients())) or "-"
    except StateError as e:  # يبقى الخادم ليعرض الخطأ، ويرفض كل ما يحتاج الملف
        names = f"ERROR state file unreadable: {e}"
    log(f"ataa app on 127.0.0.1:{PORT}; clients: {names}")
    httpd.serve_forever()
