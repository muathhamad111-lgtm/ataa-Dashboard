"""ملاحظات العملاء وطلباتهم: قواعدها وما يراه كل طرف منها. لا يقرأ هذا الملف القرص ولا يكتبه؛ ذلك في app.py.

ملاحظات كل عميل في ملف واحد (ATAA_STATE/feedback/<العميل>.json):
    {"seq": آخر رقم, "act": عدّاد النشاط, "items": [...]}
ولكل ملاحظة سجلّ (thread) تُضاف إليه الردود وتغييرات الحالة والأولوية بوقتها وصاحبها، ولا يُعدَّل ما فيه.
الملاحظات الداخلية والأولوية لا تخرج من client_item أبداً: ما يصل العميل يُبنى حقلاً حقلاً ولا يُنسخ من السجل.
"""
import csv
import io
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone

TYPES = {"improve": "تحسين", "bug": "ملاحظة أو خطأ", "new": "إضافة جديدة", "change": "تعديل"}
OPEN = ("new", "review", "waiting", "progress")
STATUSES = {"new": "جديدة", "review": "قيد المراجعة", "waiting": "بانتظار رد العميل", "progress": "قيد التنفيذ",
            "done": "مغلقة: نُفّذت", "rejected": "مغلقة: مرفوضة"}
PRIORITIES = {"none": "غير محددة", "low": "منخفضة", "mid": "متوسطة", "high": "عالية"}
SCOPES = ("all", "tab", "card")

LIMITS = {"title": 150, "details": 4000, "sender": 80, "filters": 1000, "text": 2000}
PER_HOUR = 30        # ملاحظات جديدة لكل عميل في الساعة (الحساب مشترك بين موظفي الجهة)
REPLIES_HOUR = 60
MAX_ITEMS = 500      # لكل عميل
MAX_THREAD = 200     # في الملاحظة الواحدة؛ يوقف ردود العميل ولا يوقف المدير
MAX_BYTES = 8_000_000  # حجم ملف العميل الواحد؛ يوقف ما يرسله العميل ولا يوقف المدير

# ما يراه العميل من السجل، وما يُحسب منه رسالةً لم تُقرأ
PUBLIC_KINDS = ("question", "explain", "reply", "status", "close", "reopen")
NOTIFY_KINDS = ("question", "explain", "close", "reopen")
KINDS = PUBLIC_KINDS + ("note", "priority")
STATE_KEY = re.compile(r"[a-z]{1,12}")
MAX_STATE = 4000     # حجم الفلاتر المحفوظة مع الملاحظة الواحدة، بالبايت؛ يعرفه أيضاً نموذج الإضافة في portal.html
TAB = re.compile(r"[a-z][a-z0-9_]{0,29}")


class Refused(Exception):
    """طلب مرفوض رسالته جاهزة للعرض."""

    def __init__(self, code, error, field=None):
        super().__init__(error)
        self.code, self.error, self.field = code, error, field

    def body(self):
        return {"ok": False, "error": self.error, **({"field": self.field} if self.field else {})}


# ---------- the stored file ----------
def blank():
    return {"seq": 0, "act": 0, "items": []}


def valid(b):
    """هل محتوى الملف كما يكتبه هذا الكود؟ غير ذلك ملف تالف لا يُعرض ولا يُكتب فوقه."""
    num = lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0
    txt = lambda o, *ks: all(isinstance(o.get(k), str) for k in ks)

    def entry(e):
        return (isinstance(e, dict) and num(e.get("id")) and txt(e, "at", "who", "text") and e.get("by") in ("client", "admin")
                and e.get("kind") in KINDS and all(isinstance(e.get(k, ""), str) for k in ("from", "to")))

    def place(p):
        need = {"all": (), "tab": ("tab", "tab_title"), "card": ("tab", "tab_title", "card", "card_title")}
        return isinstance(p, dict) and p.get("scope") in SCOPES and txt(p, *need[p["scope"]])

    def item(i):
        return (isinstance(i, dict) and num(i.get("id")) and num(i.get("act")) and num(i.get("client_read")) and num(i.get("admin_read"))
                and txt(i, "title", "details", "sender", "filters", "created_at", "updated_at") and i.get("type") in TYPES
                and i.get("status") in STATUSES and i.get("priority") in PRIORITIES and place(i.get("place"))
                and ("filter_state" not in i or filter_state(i["filter_state"]) is not None)
                and isinstance(i.get("thread"), list) and all(entry(e) for e in i["thread"]))

    try:
        return (isinstance(b, dict) and num(b.get("seq")) and num(b.get("act")) and isinstance(b.get("items"), list)
                and all(item(i) for i in b["items"]) and len({i["id"] for i in b["items"]}) == len(b["items"])
                and all(i["id"] <= b["seq"] for i in b["items"]))
    except TypeError:  # قائمة أو كائن مكان نص
        return False


# ---------- incoming text ----------
def text(v, name, field, limit, required=True, lines=False):
    """نص من الطلب بعد حذف محارف التحكم وقلب الاتجاه وأنصاف المحارف. لا يُعدَّل غير ذلك: الحماية عند العرض."""
    v = v if isinstance(v, str) else ""
    v = v.replace("\r\n", "\n").replace("\r", "\n")
    v = "".join(c for c in v if c in "\n\t"
                or (unicodedata.category(c) not in ("Cc", "Cs") and c not in "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"))
    v = v.strip() if lines else " ".join(v.split())
    if required and not any(unicodedata.category(c)[0] not in "ZC" for c in v):
        raise Refused(400, f"اكتب {name}.", field)
    if len(v) > limit:
        raise Refused(400, f"{name} أطول من {limit} حرف.", field)
    return v


def filter_state(v):
    """الفلاتر كما تستعملها صفحة التقارير، لتفتح بها معاينة المدير. ما لا يطابق الشكل يُترك كله، ويبقى نص الفلاتر."""
    def ok(x):
        return isinstance(x, bool) or isinstance(x, str) and len(x) <= 200

    if not isinstance(v, dict) or not 0 < len(v) <= 30:
        return None
    if not all(STATE_KEY.fullmatch(k) and (ok(x) or isinstance(x, list) and all(isinstance(i, str) and ok(i) for i in x)) for k, x in v.items()):
        return None
    try:
        return v if len(json.dumps(v, ensure_ascii=False).encode("utf-8")) <= MAX_STATE else None
    except UnicodeEncodeError:  # نصف محرف: لا يُكتب في الملف
        return None


def place_of(p):
    p = p if isinstance(p, dict) else {}
    scope = p.get("scope")
    if scope not in SCOPES:
        raise Refused(400, "اختر المكان.", "scope")
    out = {"scope": scope}
    if scope != "all":
        if not isinstance(p.get("tab"), str) or not TAB.fullmatch(p["tab"]):
            raise Refused(400, "اختر القسم.", "tab")
        out.update(tab=p["tab"], tab_title=text(p.get("tab_title"), "اسم القسم", "tab", 80))
    if scope == "card":
        out.update(card=text(p.get("card"), "البطاقة", "card", 200), card_title=text(p.get("card_title"), "اسم البطاقة", "card", 200))
    return out


# ---------- changes ----------
def find(book, n):
    """الملاحظة برقمها في ملف العميل نفسه. رقم ملاحظة عميل آخر لا يصل إلى ملفه."""
    it = next((i for i in book["items"] if str(i["id"]) == str(n)), None)
    if not it:
        raise Refused(404, "الملاحظة غير موجودة.")
    return it


def touch(book, it, at):
    book["act"] += 1
    it["act"], it["updated_at"] = book["act"], at


def add(book, it, at, by, who, kind, body="", to=None, field="status"):
    e = {"id": len(it["thread"]) + 1, "at": at, "by": by, "who": who, "kind": kind, "text": body}
    if to is not None and to != it[field]:
        e.update({"from": it[field], "to": to})
        it[field] = to
    it["thread"].append(e)
    touch(book, it, at)


def hour_ago(at):
    return (datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ") - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")


def submit(book, d, at):
    since = hour_ago(at)
    it = {"type": d.get("type"), "place": None}
    if not isinstance(it["type"], str) or it["type"] not in TYPES:
        raise Refused(400, "اختر النوع.", "type")
    it.update(place=place_of(d.get("place")), title=text(d.get("title"), "العنوان", "title", LIMITS["title"]),
              details=text(d.get("details"), "التفاصيل", "details", LIMITS["details"], lines=True),
              sender=text(d.get("sender"), "الاسم", "sender", LIMITS["sender"], required=False),
              filters=text(d.get("filters"), "الفلاتر", "filters", LIMITS["filters"], required=False))
    state = filter_state(d.get("filter_state")) if it["filters"] else None  # من حذف الفلاتر لا تُحفظ له
    if state:
        it["filter_state"] = state
    if len(book["items"]) >= MAX_ITEMS:
        raise Refused(409, "بلغت الملاحظات المحفوظة حدّها الأعلى. تواصل مع مدير اللوحة.")
    if sum(i["created_at"] > since for i in book["items"]) >= PER_HOUR:
        raise Refused(429, "أُرسلت ملاحظات كثيرة خلال الساعة الماضية. حاول بعد قليل.")
    book["seq"] += 1
    it.update(id=book["seq"], status="new", priority="none", created_at=at, thread=[], client_read=0, admin_read=0)
    touch(book, it, at)
    book["items"].append(it)
    return it


def reply(book, n, d, at):
    it = find(book, n)
    if it["status"] not in OPEN:
        raise Refused(409, "هذه الملاحظة مغلقة، فلا يمكن الرد عليها.")
    body = text(d.get("text"), "الرد", "text", LIMITS["text"], lines=True)
    who = text(d.get("sender"), "الاسم", "sender", LIMITS["sender"], required=False)
    if len(it["thread"]) >= MAX_THREAD:
        raise Refused(409, "بلغت هذه المحادثة حدّها الأعلى. أرسل ملاحظة جديدة.")
    since = hour_ago(at)
    if sum(e["by"] == "client" and e["at"] > since for i in book["items"] for e in i["thread"]) >= REPLIES_HOUR:
        raise Refused(429, "أُرسلت ردود كثيرة خلال الساعة الماضية. حاول بعد قليل.")
    add(book, it, at, "client", who, "reply", body, "review" if it["status"] == "waiting" else None)
    return it


def admin_act(book, n, act, d, who, at):
    it = find(book, n)
    opened = it["status"] in OPEN
    msg = lambda name, required=True: text(d.get("text"), name, "text", LIMITS["text"], required, lines=True)
    if act == "note":
        add(book, it, at, "admin", who, "note", msg("الملاحظة الداخلية"))
    elif act == "priority":
        v = d.get("priority")
        if not isinstance(v, str) or v not in PRIORITIES:
            raise Refused(400, "اختر الأولوية.", "priority")
        if v != it["priority"]:
            add(book, it, at, "admin", who, "priority", "", v, "priority")
    elif act == "reopen":
        if opened:
            raise Refused(409, "الملاحظة مفتوحة أصلاً.")
        add(book, it, at, "admin", who, "reopen", msg("الرسالة", False), "review")
    elif act not in ("question", "explain", "status", "close"):
        raise Refused(404, "إجراء غير معروف.")
    elif not opened:
        raise Refused(409, "الملاحظة مغلقة. أعد فتحها أولاً.")
    elif act == "question":
        add(book, it, at, "admin", who, "question", msg("السؤال"), "waiting")
    elif act == "explain":
        add(book, it, at, "admin", who, "explain", msg("التوضيح"))
    elif act == "status":
        v = d.get("status")
        if v not in ("review", "progress"):  # «بانتظار رد العميل» بإرسال سؤال، والإغلاق وإعادة الفتح بإجراء مستقل
            raise Refused(400, "لا يمكن نقل الملاحظة إلى هذه الحالة مباشرة.", "status")
        if v == it["status"]:
            raise Refused(409, "الملاحظة في هذه الحالة أصلاً.", "status")
        add(book, it, at, "admin", who, "status", "", v)
    else:
        v = d.get("outcome")
        if v not in ("done", "rejected"):
            raise Refused(400, "اختر: نُفّذت أو مرفوضة.", "outcome")
        add(book, it, at, "admin", who, "close", msg("سبب الرفض" if v == "rejected" else "الرسالة", v == "rejected"), v)
    it["admin_read"] = len(it["thread"])
    return it


def mark_read(it, side):
    """يسجّل أن الطرف فتح الملاحظة. True إن تغيّر شيء."""
    n, k = len(it["thread"]), side + "_read"
    if it[k] == n:
        return False
    it[k] = n
    return True


# ---------- what each side sees ----------
def client_unread(it):
    return any(e["id"] > it["client_read"] and e["kind"] in NOTIFY_KINDS for e in it["thread"])


def admin_unread(it):
    return any(e["id"] > it["admin_read"] and e["kind"] == "reply" for e in it["thread"])


def client_item(it, full=False):
    """ما يصل العميل. الحقول مذكورة واحداً واحداً، ووقت آخر نشاط من الظاهر له وحده فلا يدل على ملاحظة داخلية."""
    pub = [e for e in it["thread"] if e["kind"] in PUBLIC_KINDS]
    out = {"id": it["id"], "type": it["type"], "place": it["place"], "title": it["title"], "sender": it["sender"], "status": it["status"],
           "created_at": it["created_at"], "updated_at": pub[-1]["at"] if pub else it["created_at"],
           "unread": client_unread(it), "messages": sum(bool(e["text"]) for e in pub)}
    if full:
        out.update(details=it["details"], filters=it["filters"], thread=[
            {"at": e["at"], "by": e["by"], "who": e["who"] if e["by"] == "client" else "", "kind": e["kind"], "text": e["text"],
             "from": e.get("from", ""), "to": e.get("to", "")} for e in pub])
    return out


def client_list(book):
    rows = sorted((client_item(i) for i in book["items"]), key=lambda r: (r["updated_at"], r["id"]), reverse=True)
    return {"items": rows, "unread": sum(r["unread"] for r in rows)}


def admin_item(it, cid, name, full=False):
    out = {k: it[k] for k in ("id", "type", "place", "title", "sender", "status", "priority", "created_at", "updated_at")}
    out.update(client=cid, client_name=name, unread=admin_unread(it), messages=sum(bool(e["text"]) for e in it["thread"]))
    if full:
        out.update(details=it["details"], filters=it["filters"], filter_state=it.get("filter_state"), thread=it["thread"])
    return out


def attention(book):
    return {"new": sum(i["status"] == "new" for i in book["items"]), "replies": sum(admin_unread(i) for i in book["items"])}


# ---------- the administrator's list ----------
def norm(s):
    s = re.sub("[أإآ]", "ا", str(s).lower()).replace("ة", "ه").replace("ى", "ي")
    return " ".join(re.sub("[\u064b-\u0652\u0640]", "", s).split())


def ref(cid, it):
    return f"{cid}-{it['id']}"


def matches(row, f, skip=None):
    """row = (معرّف العميل، اسمه، الملاحظة). القسم «all» للملاحظات على التقارير كلها."""
    cid, name, it = row
    p = it["place"]
    for k, v in (("client", cid), ("status", it["status"]), ("type", it["type"]), ("tab", p.get("tab", "all"))):
        if k != skip and f.get(k) and f[k] != v:
            return False
    q = norm(f.get("q") or "")
    return not q or q in norm("\n".join([ref(cid, it), name, it["title"], it["details"], it["sender"], p.get("tab_title", ""),
                                        p.get("card_title", "")] + [e["text"] for e in it["thread"]]))


def newest(rows):
    return sorted(rows, key=lambda r: (r[2]["updated_at"], r[2]["act"]), reverse=True)


def admin_list(rows, f, limit):
    counts = {s: 0 for s in STATUSES}
    for r in rows:
        if matches(r, f, "status"):
            counts[r[2]["status"]] += 1
    tabs = {r[2]["place"]["tab"]: r[2]["place"]["tab_title"] for r in reversed(newest(rows)) if r[2]["place"]["scope"] != "all"}
    hit = newest([r for r in rows if matches(r, f)])
    return {"items": [admin_item(it, cid, name) for cid, name, it in hit[:limit]], "total": len(hit), "counts": counts,
            "tabs": sorted(tabs.items())}


# ---------- CSV ----------
RIYADH = timezone(timedelta(hours=3))
FORMULA = re.compile(r"^[\s\"'\u200b-\u200f\ufeff]*[=+\-@|%＝＋－＠]")
CELL = 32000  # حد خلية Excel‏ 32767 حرفاً


def local(at):
    return datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(RIYADH).strftime("%Y-%m-%d %H:%M")


def cell(v):
    """قيمة آمنة في Excel: ما يبدأ برمز معادلة تسبقه علامة ' فيُعرض نصاً."""
    v = str(v)
    if FORMULA.match(v) or v[:1] in "\t\r\n" and v:
        v = "'" + v
    return v if len(v) <= CELL else v[:CELL] + "…"


def talk(it):
    """المحادثة المتبادلة مع العميل. الملاحظات الداخلية لا تُصدَّر."""
    out = []
    for e in it["thread"]:
        if e["kind"] in PUBLIC_KINDS and (e["text"] or e.get("to")):
            who = ("العميل" + (f" ({e['who']})" if e["who"] else "")) if e["by"] == "client" else "المدير"
            move = f"[{STATUSES[e['to']]}] " if e.get("to") in STATUSES else ""
            out.append(f"{local(e['at'])} {who}: {move}{e['text']}".rstrip())
    return "\n".join(out)


def to_csv(rows, f):
    p = lambda it, k: it["place"].get(k, "")
    cols = [("الرقم", lambda c, n, i: ref(c, i)), ("العميل", lambda c, n, i: n), ("النوع", lambda c, n, i: TYPES[i["type"]]),
            ("الحالة", lambda c, n, i: STATUSES[i["status"]]), ("الأولوية", lambda c, n, i: PRIORITIES[i["priority"]]),
            ("القسم", lambda c, n, i: p(i, "tab_title") or "التقارير كلها"), ("البطاقة", lambda c, n, i: p(i, "card_title")),
            ("العنوان", lambda c, n, i: i["title"]), ("التفاصيل", lambda c, n, i: i["details"]), ("المرسل", lambda c, n, i: i["sender"]),
            ("الفلاتر وقت الإرسال", lambda c, n, i: i["filters"]), ("تاريخ الإرسال (الرياض)", lambda c, n, i: local(i["created_at"])),
            ("آخر نشاط (الرياض)", lambda c, n, i: local(i["updated_at"])), ("المحادثة", lambda c, n, i: talk(i)),
            ("معرّف القسم", lambda c, n, i: p(i, "tab")), ("معرّف البطاقة", lambda c, n, i: p(i, "card"))]
    out = io.StringIO()
    w = csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    w.writerow([c[0] for c in cols])
    for r in newest([r for r in rows if matches(r, f)]):
        w.writerow([cell(c[1](*r)) for c in cols])
    return "\ufeff" + out.getvalue()
