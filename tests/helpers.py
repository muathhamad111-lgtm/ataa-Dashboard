"""A throwaway copy of the dashboard for the tests: temporary folders, dummy accounts, a stand-in for the Ataa API.

Everything listens on 127.0.0.1. No real key file, account or platform is read or contacted.
"""
import base64
import hashlib
import hmac
import http.client
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

REPO = Path(__file__).resolve().parent.parent
APP = REPO / "tools" / "app.py"
DATA_FILES = ("meta.json", "beneficiaries.json", "funding-periods.json", "funding-applications.json", "projects.json")

ADMIN_EMAIL = "admin@example.test"
ADMIN_PW = "Dummy-admin-pass-1"
CLIENTS = {
    "aaa": {"name": "Client Alpha", "email": "alpha@example.test", "temp": "Alpha-temporary-1", "pw": "Alpha-own-pass-2",
            "key": "KEY-alpha-1f0c", "secret": "SECRET-alpha-77aa", "marker": "MARKER-ALPHA-DATA"},
    "bbb": {"name": "Client Beta", "email": "beta@example.test", "temp": "Beta-temporary-1", "pw": "Beta-own-pass-2",
            "key": "KEY-beta-9d3e", "secret": "SECRET-beta-55bb", "marker": "MARKER-BETA-DATA"},
}
PLATFORM = "https://127.0.0.1/api/v1/open"  # nothing listens there, so a link attempt fails without leaving the machine


class Reply:
    def __init__(self, status, headers, body):
        self.status, self.headers, self.body = status, headers, body

    @property
    def text(self):
        return self.body.decode("utf-8", "replace")

    @property
    def location(self):
        return self.header("Location")

    @property
    def raw(self):
        """Headers and body together, for searching."""
        return "\n".join(f"{k}: {v}" for k, v in self.headers) + "\n\n" + self.text

    def header(self, name):
        return next((v for k, v in self.headers if k.lower() == name.lower()), None)

    def json(self):
        return json.loads(self.text)

    def cookie(self, name):
        """(value, full Set-Cookie line) or (None, None)."""
        for k, v in self.headers:
            if k.lower() == "set-cookie" and v.startswith(name + "="):
                return v.split(";", 1)[0].split("=", 1)[1], v
        return None, None


class FakeAtaa:
    """The four open-data endpoints. Each API key gets its own records, so a mix-up between clients is visible."""

    def __init__(self):
        self.calls = []
        self.fail = False
        self.record_id = 1
        self.gate = threading.Event()
        self.gate.set()
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                key, secret = self.headers.get("X-Api-Key"), self.headers.get("Authorization")
                outer.calls.append((key, self.path))
                outer.gate.wait(20)
                owner = next((c for c in CLIENTS.values() if c["key"] == key and secret == "Bearer " + c["secret"]), None)
                code = 401 if owner is None else 418 if outer.fail else 200
                ep = urlsplit(self.path).path.strip("/")
                rec = {"id": outer.record_id, "created_at": "2026-01-01T00:00:00Z"}
                if owner:
                    rec.update({"beneficiaries": {"beneficiary_type": "commercial", "organization_name": owner["marker"]},
                                "funding-periods": {"name": owner["marker"]}}.get(ep, {"project_title": owner["marker"]}))
                body = json.dumps({"data": [rec], "meta": {"total": 1, "last_page": 1}} if code == 200 else {"message": f"refused {key}"}).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.gate.set()
        self.httpd.shutdown()
        self.httpd.server_close()


def load_tool(name, **env):
    """A file of tools/ as a module, with the given settings."""
    spec = importlib.util.spec_from_file_location(f"tool_{name}", REPO / "tools" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    with mock.patch.dict(os.environ, env), mock.patch.object(sys, "argv", [name]):
        spec.loader.exec_module(m)
    return m


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Dashboard:
    """tools/app.py running on a free port with its own temporary state, keys and data."""

    def __init__(self, **env):
        self.root = Path(tempfile.mkdtemp(prefix="ataa-test-")).resolve()
        self.state, self.keys, self.out, self.site = (self.root / n for n in ("state", "keys", "synced/data", "site"))
        for d in (self.state, self.keys, self.out):
            d.mkdir(parents=True)
        shutil.copytree(REPO / "site", self.site, ignore=lambda d, names: [n for n in names if Path(d).name == "data" and n != "report-catalog.json"])
        self.env = {"PATH": os.environ.get("PATH", ""), "PYTHONDONTWRITEBYTECODE": "1", "ATAA_STATE": str(self.state),
                    "ATAA_KEYS_DIR": str(self.keys), "ATAA_OUT": str(self.out), "ATAA_SITE": str(self.site),
                    "ATAA_COOLDOWN": "0", "ATAA_FAIL_COOLDOWN": "0", **env}  # no waiting between syncs unless a test asks for it
        self.logfile = self.root / "server.log"
        self.proc = None
        self.ataa = FakeAtaa()

    # ----- process -----
    def start(self):
        for _ in range(5):  # the port can be taken between choosing it and binding it
            self.port = free_port()
            with open(self.logfile, "ab") as f:
                self.proc = subprocess.Popen([sys.executable, "-I", str(APP), "serve"], env={**self.env, "ATAA_PORT": str(self.port)},
                                             stdout=f, stderr=f, cwd=self.root)
            end = time.time() + 15
            while time.time() < end and self.proc.poll() is None:
                try:
                    socket.create_connection(("127.0.0.1", self.port), 1).close()
                    return self
                except OSError:
                    time.sleep(0.05)
            self.stop()
        raise RuntimeError("server did not start:\n" + self.log())

    def stop(self):
        if self.proc:
            if self.proc.poll() is None:
                self.proc.terminate()
            self.proc.wait(10)
            self.proc = None

    def close(self):
        self.ataa.close()
        self.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def log(self):
        return self.logfile.read_text(encoding="utf-8", errors="replace") if self.logfile.exists() else ""

    # ----- requests -----
    def request(self, method, path, body=None, cookies=None, headers=None):
        """Sends the path exactly as written (no normalisation)."""
        h = dict(headers or {})
        if cookies:
            h["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
        data = None
        if method == "POST":
            data = body if isinstance(body, bytes) else json.dumps(body or {}).encode()
            h.setdefault("Content-Type", "application/json")
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            c.request(method, path, data, h)
            r = c.getresponse()
            return Reply(r.status, r.getheaders(), r.read())
        finally:
            c.close()

    def get(self, path, cookies=None, **headers):
        return self.request("GET", path, cookies=cookies, headers={k.replace("_", "-"): v for k, v in headers.items()})

    def post(self, path, body=None, cookies=None, **headers):
        return self.request("POST", path, body, cookies, {k.replace("_", "-"): v for k, v in headers.items()})

    # ----- accounts -----
    def init_admin(self):
        """Creates the admin; returns the temporary password."""
        subprocess.run([sys.executable, "-I", str(APP), "init-admin", "--email", ADMIN_EMAIL], env=self.env, check=True, capture_output=True, cwd=self.root)
        return (self.state / "admin-initial-password").read_text().strip()

    def admin_login(self, pw=ADMIN_PW, **headers):
        r = self.post("/api/admin/login", {"email": ADMIN_EMAIL, "password": pw}, **headers)
        return {"ataa_admin": r.cookie("ataa_admin")[0]} if r.status == 200 else None

    def client_login(self, cid, pw=None, **headers):
        r = self.post(f"/{cid}/api/login", {"email": CLIENTS[cid]["email"], "password": pw or CLIENTS[cid]["pw"]}, **headers)
        return {"ataa_client": r.cookie("ataa_client")[0]} if r.status == 200 else None

    def ready_admin(self):
        s = self.admin_login(self.init_admin())
        r = self.post("/api/admin/password", {"new": ADMIN_PW}, s)
        return {"ataa_admin": r.cookie("ataa_admin")[0]}

    def add_client(self, cid, admin):
        c = CLIENTS[cid]
        r = self.post("/api/admin/clients", {"id": cid, "name": c["name"], "email": c["email"], "platform": PLATFORM, "password": c["temp"]}, admin)
        assert r.status == 200, r.text

    def ready_client(self, cid, admin, link=True):
        """Adds a client, replaces its temporary password and links it to the stand-in API. Returns its session."""
        self.add_client(cid, admin)
        s = self.client_login(cid, CLIENTS[cid]["temp"])
        r = self.post(f"/{cid}/api/password", {"new": CLIENTS[cid]["pw"]}, s)
        assert r.status == 200, r.text
        if link:
            self.link(cid)
        return {"ataa_client": r.cookie("ataa_client")[0]}

    def link(self, cid):
        c = CLIENTS[cid]
        p = self.keys / f"{cid}.env"
        p.write_text(f"ATAA_API_BASE={self.ataa.base}\nATAA_API_KEY={c['key']}\nATAA_API_SECRET={c['secret']}\nATAA_ENTITY_NAME={c['name']}\n")
        p.chmod(0o600)

    def wait_sync(self, cid, session, timeout=30):
        end = time.time() + timeout
        while time.time() < end:
            r = self.post(f"/{cid}/api/status", {}, session).json()
            if not r["sync"]["running"]:
                return r
            time.sleep(0.1)
        raise AssertionError("sync did not finish")

    def sync(self, cid, session):
        r = self.post(f"/{cid}/api/refresh", {}, session)
        assert r.status == 202, r.text
        return self.wait_sync(cid, session)

    # ----- hand-made session cookies -----
    def token(self, role, cid, ver, ttl=3600, key=None):
        """A cookie built the way the server builds it; `key` replaces the server's own signing key."""
        b64 = lambda b: base64.urlsafe_b64encode(b).decode().rstrip("=")
        key = key or (self.state / "session.key").read_bytes()
        body = b64(json.dumps({"r": role, "id": cid, "v": ver, "exp": int(time.time()) + ttl}).encode())
        return body + "." + b64(hmac.new(key, body.encode(), hashlib.sha256).digest())

    def version(self, cid=None):
        name = "clients.json" if cid else "admin.json"
        d = json.loads((self.state / name).read_text(encoding="utf-8"))
        return (d[cid] if cid else d)["ver"]
