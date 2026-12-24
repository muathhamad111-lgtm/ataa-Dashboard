"""حد محاولات الدخول: لكل عنوان، ولكل حساب مهما تعددت العناوين.

- العنوان: خمس محاولات خاطئة كل 15 دقيقة، ثم يُوقف حتى تمضي. عنوان IPv6 يُحسب بشبكته (/64).
- الحساب: بعد عشر محاولات خاطئة من أي عناوين تصبح بين كل محاولة والتي تليها مهلة تتضاعف حتى دقيقة، ولا يُغلق أبداً.
  الشبكة التي سبق أن دخل منها صاحب الحساب لا تشملها هذه المهلة، فلا يوقف أحد دخول غيره.
- الحساب غير الموجود يُعامل كالموجود تماماً.

تُحجز المحاولة قبل فحص كلمة المرور، ثم يُلغى الحجز إن نجحت، فلا تتجاوز المحاولات المتزامنة الحد.
العدّاد في الذاكرة، ومنه نسخة في ملف ليبقى بعد إعادة التشغيل. ملف تالف أو قرص ممتلئ لا يمنع الدخول ولا يوقف العدّ.
لا يحوي الملف عناوين ولا بريداً، بل بصمات لا تُقرأ.
"""
import hashlib
import ipaddress
import json
import math
import os
import threading
import time

ADDRESS_TRIES, ADDRESS_WINDOW = 5, 900
ACCOUNT_TRIES, ACCOUNT_WINDOW = 10, 3600  # يُنسى العدّ بعد ساعة بلا محاولة خاطئة
FIRST_WAIT, MAX_WAIT = 5, 60
KNOWN_NETS, KNOWN_FOR = 10, 90 * 86400  # شبكات كل حساب التي دخل منها صاحبه
MAX_ROWS = 4000  # في كل جدول
MAX_BYTES = 4_000_000


def network(ip):
    """العنوان كما يُعدّ: IPv4 كما هو، وIPv6 بشبكته /64."""
    try:
        a = ipaddress.ip_address(str(ip).strip().split("%")[0])
    except ValueError:
        return str(ip)[:100]
    a = getattr(a, "ipv4_mapped", None) or a
    return str(a) if a.version == 4 else str(ipaddress.ip_network((a, 64), strict=False))


def tag(*parts):
    return hashlib.sha256("\0".join(parts).encode("utf-8", "surrogatepass")).hexdigest()[:24]


def account_wait(n):
    """ثواني الانتظار بعد المحاولة الخاطئة رقم n على الحساب."""
    return 0 if n < ACCOUNT_TRIES else min(MAX_WAIT, FIRST_WAIT * 2 ** min(n - ACCOUNT_TRIES, 10))


class Attempts:
    def __init__(self, path, log=lambda *a: None):
        self.path, self.log, self.lock = path, log, threading.Lock()
        self.addresses = {}  # بصمة ← أوقات المحاولات الخاطئة
        self.accounts = {}   # بصمة ← [عددها، وقت آخرها]
        self.known = {}      # بصمة الحساب ← {بصمة الشبكة: آخر دخول ناجح}
        self.load()

    # ----- file -----
    def load(self):
        num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
        try:
            if self.path.stat().st_size > MAX_BYTES:
                raise ValueError("too large")
            d = json.loads(self.path.read_text(encoding="utf-8"))
            a, c, k = d["addresses"], d["accounts"], d["known"]
            now = time.time()  # وقت في المستقبل (ساعة الخادم تغيّرت) يُحسب الآن، فلا تطول المهلة
            a = {str(x): [min(t, now) for t in v if num(t)][-ADDRESS_TRIES:] for x, v in a.items()}
            c = {str(x): [max(0, int(n)), min(t, now)] for x, (n, t) in c.items() if num(n) and num(t)}
            k = {str(x): {str(y): min(t, now) for y, t in v.items() if num(t)} for x, v in k.items()}
        except FileNotFoundError:
            return
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            self.log("sign-in counters unreadable, starting from zero:", type(e).__name__)
            return
        self.addresses, self.accounts, self.known = a, c, k

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
                json.dump({"addresses": self.addresses, "accounts": self.accounts, "known": self.known}, f, separators=(",", ":"))
            os.replace(tmp, self.path)
        except OSError as e:  # يستمر العدّ من الذاكرة
            self.log("sign-in counters not saved:", type(e).__name__)

    # ----- rules -----
    def trim(self, now):
        self.addresses = {k: v for k, v in self.addresses.items() if v and now - v[-1] < ADDRESS_WINDOW}
        self.accounts = {k: v for k, v in self.accounts.items() if v[0] > 0 and now - v[1] < ACCOUNT_WINDOW}
        self.known = {k: v for k, v in self.known.items() if v and now - max(v.values()) < KNOWN_FOR}
        # عند الامتلاء يُحذف الأقل محاولات ثم الأقدم، فلا يُمحى عدّ حساب مستهدف بإغراق الجدول بأسماء أخرى
        for name, rank in (("addresses", lambda v: (len(v), v[-1])), ("accounts", tuple), ("known", lambda v: max(v.values()))):
            rows = getattr(self, name)
            if len(rows) > MAX_ROWS:
                setattr(self, name, dict(sorted(rows.items(), key=lambda r: rank(r[1]))[-MAX_ROWS:]))

    def reserve(self, ip, scope, account=None):
        """يحجز محاولة. يرجع (الحجز، 0)، أو (None، ثواني الانتظار) إن كانت موقوفة؛ والموقوفة لا تُعدّ."""
        now = time.time()
        a = tag("ip", scope, network(ip))
        c = None if account is None else tag("account", scope, account)
        counted = False
        with self.lock:
            tries = [min(t, now) for t in self.addresses.get(a, []) if now - t < ADDRESS_WINDOW]
            wait = ADDRESS_WINDOW - (now - tries[-ADDRESS_TRIES]) if len(tries) >= ADDRESS_TRIES else 0
            if c and not wait:
                n, last = self.accounts.get(c, (0, 0))
                gone = max(0, now - last)
                n = 0 if gone >= ACCOUNT_WINDOW else n
                if now - self.known.get(c, {}).get(a, 0) >= KNOWN_FOR:
                    wait = max(0, account_wait(n) - gone)
                    if not wait:
                        self.accounts[c], counted = [n + 1, now], True
            if wait:
                return None, math.ceil(wait)
            self.addresses[a] = tries + [now]
            self.trim(now)
            self.save()
        return (a, c, now, counted), 0

    def success(self, ticket, known=True):
        """محاولة صحيحة: يُلغى حجزها وحده، وتُعرف الشبكة إن اكتمل الدخول. محاولات غيره على الحساب تبقى معدودة."""
        a, c, at, counted = ticket
        with self.lock:
            if at in self.addresses.get(a, []):
                self.addresses[a].remove(at)
            if counted and c in self.accounts:
                self.accounts[c][0] -= 1
            if c and known:
                nets = {**self.known.get(c, {}), a: at}
                self.known[c] = dict(sorted(nets.items(), key=lambda x: x[1])[-KNOWN_NETS:])
            self.save()
