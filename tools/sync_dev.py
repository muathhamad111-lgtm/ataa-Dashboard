#!/usr/bin/env python3
"""مزامنة بيانات عطاء المفتوحة إلى ملفات JSON تقرأها لوحة التقارير.

يسحب النقاط الأربع كاملة مع احترام حد الطلبات، ويحذف الحقول الشخصية والداخلية،
ثم يكتب الملفات في site/data/.

الاستخدام:
    python3 tools/sync_dev.py                                   # بيئة التطوير: .env ← site/data/
    python3 tools/sync_dev.py --env .env.moath --id moath  # عميل آخر ← site/data/tenants/moath/
    --out <مجلد>  يكتب البيانات في مجلد آخر بدل site/data (يُستخدم على الخادم)
كل مزامنة تحدّث فهرس العملاء site/data/tenants.json.
"""
import importlib.util
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("keystore", Path(__file__).resolve().parent / "keystore.py")
K = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(K)
OUT = ROOT / "site" / "data"
SCOPE_OF = {"beneficiaries": "beneficiaries.read", "funding-periods": "funding_periods.read",
            "funding-applications": "funding_applications.read", "projects": "projects.read"}
APP_PARTS = "items,stages,payments,tasks"  # ما تستعمله الصفحة من كل طلب منح
PER_PAGE = 30  # الحد الأعلى الفعلي للخادم
USER_AGENT = "AtaaReportsSync/1.0"  # Cloudflare يحجب المعرّفات الافتراضية لمكتبات البرمجة


def arg(name, default=None):
    a = sys.argv[1:]
    return a[a.index(name) + 1] if name in a and a.index(name) + 1 < len(a) else default


if arg("--out"):  # على الخادم: تُكتب البيانات خارج مجلد الكود
    OUT = Path(arg("--out"))

LABELS = {"beneficiaries": "الجهات المستفيدة", "funding-periods": "فترات المنح",
          "funding-applications": "طلبات المنح", "projects": "المشاريع"}


class Progress:
    """يكتب تقدم المزامنة في ملف JSON (--progress) بعد كل صفحة، لتعرضه اللوحة شريطاً."""

    def __init__(self, path):
        self.path = Path(path) if path else None
        self.t0 = time.time()
        self.phase = "counting"
        self.steps = {k: {"key": k, "label": v, "rows": 0, "total": None, "pages": 0, "total_pages": None} for k, v in LABELS.items()}
        self.write()

    def update(self, key, **kw):
        self.steps[key].update(kw)
        self.write()

    def write(self):
        if not self.path:
            return
        st = list(self.steps.values())
        known = all(x["total_pages"] is not None for x in st)
        done_p = sum(x["pages"] for x in st)
        total_p = sum(x["total_pages"] or 0 for x in st) if known else None
        el = time.time() - self.t0
        d = {"phase": self.phase, "elapsed": round(el), "pages": done_p, "total_pages": total_p,
             "percent": (100 if self.phase == "writing" else round(min(99, 100 * done_p / total_p), 1)) if total_p else 0,
             "eta": round(el / done_p * (total_p - done_p)) if total_p and done_p >= 3 and self.phase == "fetching" else None,
             "steps": st, "updated_at": time.time()}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass


PROG = None


def load_env():
    env = {}
    p = ROOT / arg("--env", ".env")
    if p.exists():
        try:  # الملف المشفّر مربوط بمعرّف العميل الذي تُكتب بياناته (--id)
            env = K.read(p, arg("--id", "dev"))
        except K.KeystoreError as e:
            sys.exit(f"client keys: {e}")
    if arg("--env") is None:
        env.update({k: v for k, v in os.environ.items() if k.startswith("ATAA_")})
    for k in ("ATAA_API_BASE", "ATAA_API_KEY", "ATAA_API_SECRET"):
        if not env.get(k):
            sys.exit(f"missing {k} in .env")
    return env


def ssl_context():
    for ca in ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt"):
        if os.path.exists(ca):
            return ssl.create_default_context(cafile=ca)
    return ssl.create_default_context()


# ---------- إلى أين يُرسل المفتاح ----------
def shared_hosts():
    """خوادم عطاء المشتركة كما في site/ds/api-hosts.js. إن تعذّرت قراءته فلا خادم مشترك مقبول."""
    try:
        m = re.search(r"ATAA_API_HOSTS\s*=\s*(\[[^\]]*\])", (ROOT / "site" / "ds" / "api-hosts.js").read_text(encoding="utf-8"))
        return [h for h in json.loads(m.group(1)) if isinstance(h, str)] if m else []
    except (OSError, ValueError):
        return []


def host_ok(host, platform):
    """المفتاح يُرسل إلى نطاق منصة العميل، أو خادم api الخاص بها، أو خادم مشترك معروف فقط."""
    return bool(host) and (host in (platform, "api." + platform) or host in shared_hosts())


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None  # يصل التحويل خطأً برمزه، ولا يُرسل المفتاح إلى الوجهة الجديدة


def open_with_keys(req, timeout, context):
    """كل طلب يحمل المفتاح يمر من هنا."""
    return urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=context)).open(req, timeout=timeout)


class Client:
    def __init__(self, env):
        self.base = env["ATAA_API_BASE"].rstrip("/")
        tenant = env.get("ATAA_TENANT")
        if tenant and not host_ok(urlsplit(self.base).hostname, tenant):
            raise SystemExit("ATAA_API_BASE is not an allowed host for this platform; link the platform again")
        self.headers = {
            "X-Api-Key": env["ATAA_API_KEY"],
            "Authorization": "Bearer " + env["ATAA_API_SECRET"],
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        if env.get("ATAA_TENANT"):  # منصات الإنتاج تشترك في خادم واحد ويُعرَّف العميل بنطاقه
            self.headers["X-Tenant"] = env["ATAA_TENANT"]
        self.ctx = ssl_context()
        self.calls = 0
        self.first = None

    def get(self, path):
        req = urllib.request.Request(self.base + path, headers=self.headers)
        for attempt in range(6):
            try:
                with open_with_keys(req, 60, self.ctx) as r:
                    self.calls += 1
                    remaining = int(r.headers.get("x-ratelimit-remaining", "10"))
                    data = json.load(r)
                    if remaining < 3:
                        time.sleep(20)
                    return data
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    time.sleep(int(e.headers.get("retry-after") or 30))
                    continue
                if e.code in (500, 502, 503, 504, 520, 521, 522, 523, 524) and attempt < 3:
                    time.sleep(3 * (attempt + 1))  # عطل مؤقت في خادم المنصة أو Cloudflare
                    continue
                body = e.read()[:300].decode("utf-8", "replace")
                raise SystemExit(f"HTTP {e.code} on {path}: {body}")
            except urllib.error.URLError:
                time.sleep(2 * (attempt + 1))
        raise SystemExit(f"failed after retries: {path}")

    def count(self, endpoint, extra=""):
        """عدد السجلات قبل السحب، ليُعرف المتبقي من البداية. ويُحفظ أول سجل في first."""
        d = self.get(f"/{endpoint}?per_page=1&page=1{extra}")
        self.first = next(iter(d.get("data") or []), None)
        m = d.get("meta") or {}
        total = m.get("total")
        if total is None:
            total = m.get("last_page")
        if total is None:
            return None
        return int(total)

    def all(self, endpoint, extra=""):
        rows, page = [], 1
        while True:
            d = self.get(f"/{endpoint}?per_page={PER_PAGE}&page={page}{extra}")
            rows += d.get("data") or []
            last = (d.get("meta") or {}).get("last_page") or 1
            if PROG:
                PROG.update(endpoint, rows=len(rows), pages=page, total_pages=max(last, page))
            if page >= last:
                return rows
            page += 1
            time.sleep(0.4)


# ---------- التنقية: الإبقاء على الحقول التحليلية فقط ----------

def pick(rec, keys):
    return {k: rec.get(k) for k in keys if k in rec}


def whole_ids(o, where):
    """كل معرّف (id و*_id) عدد صحيح أو فارغ، في السجل وما بداخله. غير ذلك يوقف المزامنة وتبقى البيانات السابقة، فلا يسقط سجل بصمت."""
    if isinstance(o, list):
        for x in o:
            whole_ids(x, where)
    elif isinstance(o, dict):
        for k, v in o.items():
            if k == "id" or k.endswith("_id"):
                if isinstance(v, str) and re.fullmatch(r"[0-9]{1,18}", v):
                    o[k] = int(v)
                elif v is not None and (isinstance(v, bool) or not isinstance(v, int)):
                    raise SystemExit(f"unexpected {k} in {where}: {type(v).__name__} instead of a whole number")
            else:
                whole_ids(v, where)


def ref(obj):
    obj = obj or {}
    return {"id": obj.get("id"), "name": obj.get("name")}


def entity_name(obj, btype=None):
    """اسم المنظمة. لا يُعرض اسم شخص أبداً، فمن لا اسم منظمة له يظهر برقمه."""
    obj = obj or {}
    if obj.get("id") is None:
        return {"id": None, "name": None}
    if btype == "individual" or (not obj.get("organization_name") and btype is None):
        return {"id": obj.get("id"), "name": f"فرد #{obj.get('id')}"}
    return {"id": obj.get("id"), "name": obj.get("organization_name") or f"جهة #{obj.get('id')}"}


BEN_KEYS = ["id", "beneficiary_type", "user_type", "status", "is_imported",
            "license_expired_at", "establishment_at", "board_end_at",
            "created_at", "updated_at", "deleted_at"]

PERIOD_KEYS = ["id", "name", "period_type", "competition_type", "allowed_count",
               "announcement_start_at", "start_at", "end_at", "is_published",
               "is_opened", "is_upcoming", "can_register", "requires_guarantee",
               "is_contract_allowed", "max_active_projects", "user_types",
               "receiving_workflow_id", "reviewing_workflow_id", "approving_workflow_id",
               "strategic_plan_id", "allow_funding_area", "initiative_type_id",
               "project_plan_workflow_id", "evaluate_workflow_id", "unified_workflow",
               "created_at", "updated_at", "deleted_at"]

APP_KEYS = ["id", "funding_application_type", "application_number", "project_number",
            "project_title", "project_duration", "target_group",
            "is_project_public_benefit", "is_imported", "is_contract_allowed",
            "beneficiaries_count", "requested_amount", "approved_amount", "project_amount",
            "status", "average_criteria_score", "support_status", "project_status",
            "implementation_type", "has_milestones", "funding_period_id",
            "funding_area_id", "strategic_goal_id", "strategic_plan_level_id", "initiative_id", "product_id",
            "reason_closing",
            "collaborative_interest_id", "beneficiary_feedback_enabled",
            "beneficiary_feedback_channel", "closed_at", "stumbled_at", "completed_at",
            "completion_rate", "is_account_holder_matched", "deportation_id",
            "created_at", "updated_at", "deleted_at"]

STAGE_KEYS = ["stage_type", "stage_group", "status", "display_order", "started_at", "completed_at"]
TASK_KEYS = ["id", "title", "weight", "is_activity", "status", "start_at", "end_at"]
PAY_KEYS = ["id", "funding_application_id", "title", "amount", "status",
            "paid_at", "transfer_at", "receipted_at", "created_at", "deleted_at"]
ITEM_KEYS = ["name", "quantity", "amount", "approved_amount", "approved_quantity", "is_custom_item"]


def clean_beneficiary(b):
    out = pick(b, BEN_KEYS)
    out["name"] = entity_name(b, b.get("beneficiary_type"))["name"]
    for k in ("region", "city", "category", "sub_category", "supervising_entity", "activity"):
        out[k] = ref(b.get(k))
    out["has_license_number"] = bool(b.get("license_number"))
    out["has_unified_number"] = bool(b.get("unified_number"))
    return out


def clean_app(a, ben_types):
    out = pick(a, APP_KEYS)
    out["has_note_closing"] = bool((a.get("note_closing") or "").strip())
    out["period"] = ref(a.get("period"))
    who = a.get("beneficiary") or a.get("implementing_entity")
    btype = ben_types.get((who or {}).get("id"))
    key = "beneficiary" if "beneficiary" in a else "implementing_entity"
    out[key] = entity_name(who, btype)
    out["stages"] = [dict(pick(s, STAGE_KEYS), approvals_count=len(s.get("approvals") or []))
                     for s in (a.get("stages") or []) if not s.get("deleted_at")]
    out["tasks"] = [pick(t, TASK_KEYS) for t in (a.get("tasks") or []) if not t.get("deleted_at")]
    out["financial_payments"] = [pick(p, PAY_KEYS) for p in (a.get("financial_payments") or [])
                                 if not p.get("deleted_at")]
    out["product_items"] = [pick(i, ITEM_KEYS) for i in (a.get("product_items") or [])
                            if not i.get("deleted_at")]
    out["indicators"] = [{"id": i.get("id"), "name": i.get("name"),
                          "indicator_type": i.get("indicator_type"),
                          "requested_value": (i.get("pivot") or {}).get("requested_value"),
                          "approved_value": (i.get("pivot") or {}).get("approved_value")}
                         for i in (a.get("indicators") or []) if not i.get("deleted_at")]
    return out


def main():
    env = load_env()
    tid = arg("--id", "dev")
    out_dir = OUT if tid == "dev" else OUT / "tenants" / tid
    c = Client(env)
    t0 = time.time()
    global PROG
    PROG = Progress(arg("--progress"))
    parts = APP_PARTS
    for k in LABELS:
        n = c.count(k, f"&include={APP_PARTS}" if k == "funding-applications" else "")
        if k == "funding-applications" and c.first and "indicators" not in c.first:
            parts += ",evaluation,reports"  # المؤشرات تصل دون طلب صريح، ومنصة لا ترسلها إلا مع هذين يبقى طلبها كما كان
            print("indicators need the full include list", file=sys.stderr)
        PROG.update(k, total=n, total_pages=None if n is None else max(1, -(-n // PER_PAGE)))
    PROG.phase = "fetching"
    PROG.write()
    raw = {
        "beneficiaries": c.all("beneficiaries"),
        "funding-periods": c.all("funding-periods"),
        "funding-applications": c.all("funding-applications", f"&include={parts}"),
        "projects": c.all("projects", "&include=payments,tasks"),
    }
    PROG.phase = "writing"
    PROG.write()
    ben_types = {b["id"]: b.get("beneficiary_type") for b in raw["beneficiaries"]}
    live = lambda rows: [r for r in rows if not r.get("deleted_at")]
    data = {
        "beneficiaries": [clean_beneficiary(b) for b in live(raw["beneficiaries"])],
        "funding-periods": [pick(p, PERIOD_KEYS) for p in live(raw["funding-periods"])],
        "funding-applications": [clean_app(a, ben_types) for a in live(raw["funding-applications"])],
        "projects": [clean_app(p, ben_types) for p in live(raw["projects"])],
    }
    for name, rows in data.items():
        whole_ids(rows, name)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, rows in data.items():
        tmp = out_dir / f"{name}.json.tmp"
        tmp.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        tmp.replace(out_dir / f"{name}.json")
    host = env["ATAA_API_BASE"].split("//")[-1].split("/")[0]
    meta = {
        "synced_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "source": ("بيئة التطوير" if ".dev." in host else "بيئة الإنتاج") + " — " + (env.get("ATAA_TENANT") or host),
        "tenant_id": tid,
        "entity_name": env.get("ATAA_ENTITY_NAME", "منصة عطاء"),
        "counts": {
            "beneficiaries": len(data["beneficiaries"]),
            "funding_periods": len(data["funding-periods"]),
            "funding_applications": len(data["funding-applications"]),
            "projects": len(data["projects"]),
        },
        "excluded_deleted": {k: len(raw[k]) - len(data[k]) for k in raw},
        # a scope counts as granted only when its endpoint answered in this run
        "scopes": [SCOPE_OF[k] for k in raw if k in SCOPE_OF and raw[k] is not None],
        "api_calls": c.calls,
        "duration_seconds": round(time.time() - t0, 1),
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    # same data as one script, so the page also works when opened straight from disk (file://)
    bundle = {"meta": meta, "beneficiaries": data["beneficiaries"], "periods": data["funding-periods"],
              "applications": data["funding-applications"], "projects": data["projects"]}
    tmp = out_dir / "bundle.js.tmp"
    tmp.write_text("window.ATAA_DATA=" + json.dumps(bundle, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
    tmp.replace(out_dir / "bundle.js")
    # فهرس العملاء: سطر لكل عميل مربوط، بلا أي مفاتيح
    idx_p = OUT / "tenants.json"
    try:
        idx = json.loads(idx_p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        idx = []
    idx = [t for t in idx if t.get("id") != tid]
    idx.append({"id": tid, "dir": "data" if tid == "dev" else f"data/tenants/{tid}", "meta": meta})
    idx.sort(key=lambda t: (t["id"] != "dev", t["id"]))
    idx_p.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(meta, ensure_ascii=False))


if __name__ == "__main__":
    main()
