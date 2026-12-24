#!/usr/bin/env python3
"""فحص سلامة لوحة تقارير عطاء، ومسار التنبيه الوحيد لكل الأعطال.

يفحص أن الخادم يجيب محلياً، وأن آخر مزامنة ناجحة لكل عميل مربوط حديثة، وأن آخر نسخة احتياطية
حديثة وسليمة، وأن مساحة القرص كافية. يخرج بالرمز 1 عند وجود مشكلة.

التنبيه يُكتب في سجل النظام دائماً، ويُرسل إلى ويبهوك فقط إن وُجد رابطه في ملف خارج المستودع.
الرسالة المرسلة لا تحوي أسماء العملاء ولا معرّفاتهم ولا أي سر؛ التفاصيل في سجل الخادم وحده.
لا يتكرر التنبيه نفسه في كل فحص، وتُرسل رسالة واحدة عند زوال كل المشكلات.

الاستخدام:
    python3 tools/healthcheck.py                    # فحص وتنبيه (للمؤقّت)
    python3 tools/healthcheck.py check --no-alert   # فحص وعرض فقط، بلا إرسال ولا تغيير للحالة
    python3 tools/healthcheck.py unit-failed <وحدة> # يستدعيه systemd عبر OnFailure
    python3 tools/healthcheck.py test-alert         # رسالة تجريبية على المسار نفسه

المتغيرات:
    ATAA_PORT                   8795
    ATAA_STATE و ATAA_KEYS_DIR و ATAA_OUT و ATAA_BACKUP_DIR   كما في backup.py
    ATAA_HEALTH_SYNC_MAX_HOURS    26    أقصى عمر لآخر مزامنة ناجحة
    ATAA_HEALTH_BACKUP_MAX_HOURS  26    أقصى عمر لآخر نسخة احتياطية
    ATAA_HEALTH_NEW_CLIENT_HOURS  2     مهلة أول مزامنة بعد حفظ مفاتيح العميل
    ATAA_HEALTH_MIN_FREE_MB       2048  أقل مساحة حرة على كل قرص مستخدم
    ATAA_ALERT_WEBHOOK_FILE       /etc/ataa-dashboard-alert.webhook   ملف فيه رابط الويبهوك وحده
    ATAA_ALERT_REPEAT_HOURS       24    تذكير بالمشكلة المستمرة؛ 0 = بلا تذكير
    ATAA_ALERT_NAME               لوحة تقارير عطاء   الاسم في أول الرسالة
    ATAA_ALERT_STATE              /var/lib/ataa-dashboard-health
"""
import argparse
import fcntl
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import namedtuple
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

_spec = importlib.util.spec_from_file_location("ataa_backup", Path(__file__).resolve().parent / "backup.py")
B = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(B)

TID = re.compile(r"[a-z0-9_-]{1,40}")  # كما في refresh_api.py
UNIT = re.compile(r"[A-Za-z0-9:_.@\\-]{1,200}")
UNIT_NAMES = {"ataa-dashboard-app.service": "خادم اللوحة", "ataa-dashboard-sync.service": "المزامنة اليومية",
              "ataa-dashboard-backup.service": "النسخ الاحتياطي"}
APP_TRIES, APP_WAIT = 3, 6  # الخادم يعيد تشغيل نفسه بعد كل نشر خلال ثوانٍ
CLOCK_SKEW = 3600  # تاريخ في المستقبل بأكثر من ساعة غير موثوق

# key: لمنع التكرار؛ public: يُرسل إلى الويبهوك؛ detail: لسجل الخادم فقط
Problem = namedtuple("Problem", "key public detail")


class ConfigError(Exception):
    pass


def number(name, default):
    v = os.environ.get(name, "").strip() or str(default)
    if not re.fullmatch(r"\d{1,9}(\.\d{1,6})?", v):
        raise ConfigError(f"{name} يجب أن يكون رقماً موجباً")
    return float(v)


def config():
    e = os.environ.get
    try:
        c = B.config()
    except B.BackupError as err:
        raise ConfigError(str(err)) from None
    port = e("ATAA_PORT", "8795")
    if not re.fullmatch(r"\d{1,5}", port):
        raise ConfigError("ATAA_PORT يجب أن يكون رقم منفذ")
    c.update(port=int(port), sync_h=number("ATAA_HEALTH_SYNC_MAX_HOURS", 26), backup_h=number("ATAA_HEALTH_BACKUP_MAX_HOURS", 26),
             new_h=number("ATAA_HEALTH_NEW_CLIENT_HOURS", 2), free_mb=number("ATAA_HEALTH_MIN_FREE_MB", 2048))
    return c


# ---------- الفحوص ----------
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def check_app(cfg):
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
    why = ""
    for i in range(APP_TRIES):
        if i:
            time.sleep(APP_WAIT)
        try:
            with op.open(f"http://127.0.0.1:{cfg['port']}/admin", timeout=10) as r:
                if r.status == 200:
                    return []
                why = f"HTTP {r.status}"
        except urllib.error.HTTPError as e:
            why = f"HTTP {e.code}"
            e.close()
        except Exception as e:  # اتصال مرفوض أو مهلة أو رد غير مفهوم
            why = type(getattr(e, "reason", None) or e).__name__
    return [Problem("app", "الخادم لا يجيب محلياً", f"الخادم لا يجيب على المنفذ {cfg['port']} ({why})")]


def hours(sec):
    return f"{sec / 3600:.0f} ساعة"


def check_sync(cfg):
    """العميل المربوط هو من له ملف مفاتيح، كما في المزامنة اليومية."""
    try:
        linked = sorted(n[:-4] for n in os.listdir(cfg["keys"]) if n.endswith(".env") and TID.fullmatch(n[:-4]))
    except OSError as e:
        return [Problem("sync:list", "تعذّرت قراءة قائمة العملاء المربوطين", f"تعذّرت قراءة {cfg['keys']} ({e.strerror})")], []
    out, notes, now = [], [], time.time()
    for tid in linked:
        p = cfg["out"] / "meta.json" if tid == "dev" else cfg["out"] / "tenants" / tid / "meta.json"
        try:
            meta = json.loads(p.read_text(encoding="utf-8"))
        except FileNotFoundError:
            try:
                new = now - os.stat(cfg["keys"] / f"{tid}.env").st_mtime < cfg["new_h"] * 3600
            except OSError:
                continue  # حُذف العميل أثناء الفحص
            if new:
                notes.append(f"العميل {tid}: لم تتم أي مزامنة بعد، ومفاتيحه محفوظة حديثاً")
            else:
                out.append(Problem(f"sync:never:{tid}", "", f"العميل {tid}: لم تتم له أي مزامنة ناجحة قط"))
            continue
        except (OSError, ValueError):
            meta = None
        try:
            age = now - datetime.fromisoformat(meta["synced_at"].replace("Z", "+00:00")).timestamp()
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            age = None
        if age is None or age < -CLOCK_SKEW:
            out.append(Problem(f"sync:bad:{tid}", "", f"العميل {tid}: تعذّرت معرفة وقت آخر مزامنة من meta.json"))
        elif age > cfg["sync_h"] * 3600:
            out.append(Problem(f"sync:old:{tid}", "", f"العميل {tid}: آخر مزامنة ناجحة قبل {hours(age)} (الحد {cfg['sync_h']:g})"))
    return out, notes


def check_backup(cfg):
    try:
        have = B.archives(cfg["dir"])
    except OSError as e:
        return [Problem("backup", "تعذّرت قراءة مجلد النسخ الاحتياطية", f"تعذّرت قراءة {cfg['dir']} ({e.strerror})")]
    if not have:
        return [Problem("backup", "لا توجد أي نسخة احتياطية", f"لا توجد أي نسخة احتياطية في {cfg['dir']}")]
    last, ts = have[-1], B.taken_at(have[-1])
    age = None if ts is None else time.time() - ts
    if age is None or age < -CLOCK_SKEW:
        return [Problem("backup", "تاريخ آخر نسخة احتياطية غير صالح", f"تاريخ النسخة غير صالح: {last.name}")]
    if age > cfg["backup_h"] * 3600:
        return [Problem("backup", f"آخر نسخة احتياطية قبل {hours(age)}", f"آخر نسخة احتياطية {last.name} قبل {hours(age)} (الحد {cfg['backup_h']:g})")]
    try:
        B.load(last)
    except B.BackupError as e:
        return [Problem("backup:bad", "آخر نسخة احتياطية غير سليمة", str(e))]
    return []


def check_disk(cfg):
    seen, out = set(), []
    for p in (cfg["state"], cfg["out"], cfg["dir"]):
        q = Path(os.path.abspath(p))
        while not q.exists() and q != q.parent:
            q = q.parent
        try:
            dev = os.stat(q).st_dev
            free = shutil.disk_usage(q).free / 1048576
        except OSError as e:
            out.append(Problem("disk", "تعذّر قياس مساحة القرص", f"تعذّر قياس مساحة القرص عند {q} ({e.strerror})"))
            continue
        if dev not in seen and free < cfg["free_mb"]:
            out.append(Problem("disk", f"مساحة القرص الحرة منخفضة ({free:.0f} ميجابايت)",
                               f"المساحة الحرة عند {q}: {free:.0f} ميجابايت (الحد {cfg['free_mb']:.0f})"))
        seen.add(dev)
    return out


def run_checks(cfg):
    sync, notes = check_sync(cfg)
    return check_app(cfg) + sync + check_backup(cfg) + check_disk(cfg), notes


# ---------- مسار التنبيه ----------
def journal(text, prio=3):
    """يكتب في سجل النظام: مباشرة تحت systemd، وعبر syslog عند التشغيل اليدوي على الخادم."""
    under = False
    try:
        st = os.fstat(sys.stderr.fileno())
        under = os.environ.get("JOURNAL_STREAM") == f"{st.st_dev}:{st.st_ino}"
    except (OSError, ValueError, AttributeError):
        pass
    for line in text.splitlines():
        print(f"<{prio}>{line}" if under else line, file=sys.stderr, flush=True)
    if not under and sys.platform == "linux":
        import syslog
        syslog.openlog("ataa-dashboard-alert")
        for line in text.splitlines():
            syslog.syslog(prio, line)


def webhook_url():
    """رابط الويبهوك أو None إن لم يُضبط. لا يُطبع الرابط أبداً، فهو سر."""
    p = Path(os.environ.get("ATAA_ALERT_WEBHOOK_FILE", "/etc/ataa-dashboard-alert.webhook"))
    if B.inside(p, B.ROOT):
        raise ConfigError("ملف الويبهوك داخل المستودع العام. انقله إلى خارجه")
    try:
        lines = [x.strip() for x in p.read_text(encoding="utf-8").splitlines()]
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise ConfigError(f"تعذّرت قراءة ملف الويبهوك {p}") from None
    lines = [x for x in lines if x and not x.startswith("#")]
    if not lines:
        return None
    try:
        u = urlsplit(lines[0])
        local = u.hostname in ("127.0.0.1", "localhost", "::1")
        ok = len(lines) == 1 and u.hostname and (u.scheme == "https" or u.scheme == "http" and local)
    except ValueError:
        ok = False
    if not ok:
        raise ConfigError(f"ملف الويبهوك {p} يجب أن يحوي رابط https واحداً")
    return lines[0]


def post(text):
    """يرسل إلى الويبهوك إن ضُبط. True إن أُرسل أو لم يُضبط ويبهوك، وFalse إن فشل الإرسال."""
    try:
        url = webhook_url()
        if not url:
            return True
        req = urllib.request.Request(url, json.dumps({"text": text}, ensure_ascii=False).encode("utf-8"), method="POST",
                                     headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "AtaaDashboardAlert/1.0"})
        with urllib.request.build_opener(NoRedirect).open(req, timeout=10) as r:
            if 200 <= r.status < 300:
                return True
            why = f"HTTP {r.status}"
    except ConfigError as e:
        why = str(e)
    except urllib.error.HTTPError as e:
        why = f"HTTP {e.code}"
        e.close()
    except Exception as e:  # النوع فقط: نص الخطأ قد يحوي الرابط
        why = type(getattr(e, "reason", None) or e).__name__
    journal(f"تعذّر إرسال التنبيه إلى الويبهوك: {why}")
    return False


def title(icon, text):
    name = os.environ.get("ATAA_ALERT_NAME", "").strip() or "لوحة تقارير عطاء"
    return f"{icon} {name}: {text}"


class State:
    """المشكلات المفتوحة ومتى أُرسل تنبيه كل منها. قفل واحد لأن الفحص وOnFailure قد يعملان معاً."""

    def __enter__(self):
        d = Path(os.environ.get("ATAA_ALERT_STATE", "/var/lib/ataa-dashboard-health"))
        self.path, self.lock, self.open = d / "alerts.json", None, {}
        try:
            d.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.lock = open(os.open(d / ".lock", os.O_RDWR | os.O_CREAT, 0o600), "w")
            fcntl.flock(self.lock, fcntl.LOCK_EX)
        except OSError:
            pass  # تنبيه مكرر خير من تنبيه ضائع؛ save يذكر السبب
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))["open"]
            self.open = {k: {"sent": v["sent"] if isinstance(v["sent"], (int, float)) else None} for k, v in raw.items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass  # أول تشغيل أو ملف تالف: قد يتكرر تنبيه، ولا يضيع
        return self

    def save(self):
        try:
            B.write_private(self.path, json.dumps({"open": self.open}, ensure_ascii=False, indent=1).encode("utf-8"))
        except OSError as e:
            journal(f"تعذّر حفظ حالة التنبيهات، وقد يتكرر التنبيه: {self.path} ({e.strerror})")

    def __exit__(self, *a):
        if self.lock:
            self.lock.close()


def public_lines(problems):
    """أسطر الرسالة المرسلة: مشكلات المزامنة أعداد فقط، بلا معرّف أي عميل."""
    out, n = [], {"never": 0, "old": 0, "bad": 0}
    for p in problems:
        kind = p.key.split(":")[1] if p.key.startswith("sync:") else ""
        if kind in n:
            n[kind] += 1
        elif p.public not in out:
            out.append(p.public)
    for kind, text in (("never", "عملاء مربوطون لم تتم لهم أي مزامنة"), ("old", "عملاء بياناتهم أقدم من الحد"),
                       ("bad", "عملاء تعذّرت معرفة وقت مزامنتهم")):
        if n[kind]:
            out.append(f"{text}: {n[kind]}")
    return out


def unit_problem(unit):
    text = f"فشل تشغيل: {UNIT_NAMES.get(unit, unit)}"
    return Problem(f"unit:{unit}", text, f"{text} ({unit})")


def unit_ok(unit):
    """هل زال فشل الوحدة؟ يبقى التنبيه مفتوحاً إن تعذّر السؤال أو كانت تعمل الآن."""
    try:
        r = subprocess.run(["systemctl", "show", "--property=ActiveState,Result", "--", unit], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    v = dict(x.split("=", 1) for x in r.stdout.splitlines() if "=" in x)
    return r.returncode == 0 and v.get("Result") == "success" and v.get("ActiveState") in ("active", "inactive")


def alert(problems, whole=True):
    """المسار الوحيد للتنبيه. whole: القائمة هي كل المشكلات الحالية، فما غاب عنها قد زال.

    يرسل عند ظهور مشكلة جديدة، أو تذكيراً بعد ATAA_ALERT_REPEAT_HOURS، ورسالة واحدة عند زوال الكل.
    ما فشل إرساله يُعاد في الفحص التالي. يرجع (هل نجح الإرسال، المشكلات ومعها الوحدات التي ما زالت فاشلة)."""
    try:
        repeat = number("ATAA_ALERT_REPEAT_HOURS", 24) * 3600
    except ConfigError as e:
        journal(f"{e}؛ استُخدمت 24")
        repeat = 24 * 3600
    now = time.time()
    with State() as st:
        before = dict(st.open)
        if whole:
            problems = problems + [unit_problem(k[5:]) for k in before if k.startswith("unit:") and not unit_ok(k[5:])]
            st.open = {}
        for p in problems:
            st.open[p.key] = before.get(p.key, {"sent": None})
        if problems:
            journal(title("⛔", "توجد مشكلة") + "\n" + "\n".join("- " + p.detail for p in problems))
            due = [p for p in problems if st.open[p.key]["sent"] is None or repeat and now - st.open[p.key]["sent"] >= repeat]
            sent = not due or post(title("⛔", "توجد مشكلة") + "\n" + "\n".join("- " + x for x in public_lines(problems))
                                   + "\nالتفاصيل في سجل الخادم.")
            if due and sent:
                for p in problems:
                    st.open[p.key] = {"sent": now}
        else:
            sent = True
            told = {k: v for k, v in before.items() if v["sent"] is not None}
            if whole and before:
                text = title("✅", "زالت المشكلات، وكل الفحوص سليمة.")
                journal(text, 5)
                if told and not post(text):  # من لم يصله التنبيه لا يحتاج رسالة زواله
                    sent, st.open = False, told
        st.save()
    return sent, problems


# ---------- الأوامر ----------
def cmd_check(no_alert):
    try:
        problems, notes = run_checks(config())
    except Exception as e:  # خلل في الفحص نفسه لا يمر بصمت
        why = str(e) if isinstance(e, ConfigError) else type(e).__name__
        problems, notes = [Problem("check", "تعذّر إكمال فحص السلامة", f"تعذّر إكمال فحص السلامة: {why}")], []
    for n in notes:
        print("ملاحظة:", n, flush=True)
    if no_alert:
        for p in problems:
            print("مشكلة:", p.detail, flush=True)
    else:
        problems = alert(problems)[1]
    if problems:
        return 1
    print("كل الفحوص سليمة", flush=True)
    return 0


def cmd_unit_failed(unit):
    if not UNIT.fullmatch(unit):
        print("اسم وحدة غير صالح", file=sys.stderr)
        return 2
    return 0 if alert([unit_problem(unit)], whole=False)[0] else 1


def cmd_test():
    text = title("🔔", "رسالة تجريبية. مسار التنبيه يعمل، ولا توجد مشكلة.")
    journal(text, 5)
    try:
        configured = webhook_url() is not None
    except ConfigError:
        configured = True  # يذكر post السبب
    if not configured:
        print("لا يوجد ويبهوك مضبوط: كُتبت الرسالة في السجل فقط", flush=True)
        return 0
    if not post(text):
        return 1
    print("أُرسلت الرسالة إلى الويبهوك", flush=True)
    return 0


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="backslashreplace")
    ap = argparse.ArgumentParser(prog="healthcheck.py", description="فحص سلامة لوحة تقارير عطاء وتنبيهاتها")
    sub = ap.add_subparsers(dest="cmd")
    c = sub.add_parser("check", help="يفحص وينبّه (الافتراضي)")
    c.add_argument("--no-alert", action="store_true", help="عرض النتيجة فقط")
    u = sub.add_parser("unit-failed", help="تنبيه بفشل وحدة systemd")
    u.add_argument("unit")
    sub.add_parser("test-alert", help="يرسل رسالة تجريبية")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "unit-failed":
            return cmd_unit_failed(a.unit)
        if a.cmd == "test-alert":
            return cmd_test()
        return cmd_check(getattr(a, "no_alert", False))
    except (ConfigError, OSError) as e:
        why = str(e) if isinstance(e, ConfigError) else f"{e.strerror or type(e).__name__}: {e.filename or ''}"
        journal(f"تعذّر التنبيه: {why}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
