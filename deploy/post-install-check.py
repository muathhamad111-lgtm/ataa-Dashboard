#!/usr/bin/env python3
"""Checks an installed dashboard from outside, without an account. Reads only, except --lockout.

  python3 post-install-check.py https://<domain>             # safe to repeat
  python3 post-install-check.py https://<domain> --lockout   # last: 6 wrong admin sign-ins; blocks this address for 15 minutes
  --insecure   accept a self-signed certificate (test servers only)
Exit 0 = every line OK.
"""
import http.client
import json
import socket
import ssl
import sys
import time
from urllib.parse import urlsplit

args = [a for a in sys.argv[1:] if not a.startswith("--")]
if len(args) != 1 or urlsplit(args[0]).scheme != "https":
    sys.exit(__doc__)
u = urlsplit(args[0])
HOST, PORT = u.hostname, u.port or 443
CTX = ssl.create_default_context()
if "--insecure" in sys.argv:
    CTX.check_hostname, CTX.verify_mode = False, ssl.CERT_NONE
bad = 0


def req(method, path, body=None, headers=None, plain=False):
    c = http.client.HTTPConnection(HOST, 80, timeout=15) if plain else http.client.HTTPSConnection(HOST, PORT, timeout=15, context=CTX)
    try:
        h = {"Content-Type": "application/json", **(headers or {})} if method == "POST" else headers or {}
        c.request(method, path, json.dumps(body or {}) if method == "POST" else None, h)
        r = c.getresponse()
        return r.status, r.headers, r.read().decode("utf-8", "replace")
    finally:
        c.close()


def check(name, ok, seen):
    global bad
    bad += not ok
    print(("OK    " if ok else "FAIL  ") + name + ("" if ok else f"  (got {seen})"))


s, h, _ = req("GET", "/", plain=True)
check("http redirects to https", s == 301 and (h["Location"] or "").startswith("https://"), (s, h["Location"]))
s, h, _ = req("GET", "/admin")
check("admin sign-in page opens", s == 200, s)
check("Strict-Transport-Security is sent", bool(h["Strict-Transport-Security"]), None)
check("pages cannot be framed", h["X-Frame-Options"] == "DENY", h["X-Frame-Options"])
check("server version is hidden", not any(ch.isdigit() for ch in h["Server"] or ""), h["Server"])
s, h, _ = req("GET", "/admin/clients")
check("client list needs a session", (s, h["Location"]) == (302, "/admin"), s)
s, _, _ = req("POST", "/api/admin/clients")
check("admin actions need a session", s == 401, s)
s, _, _ = req("POST", "/api/admin/logout", headers={"Origin": "https://other.example"})
check("posts from other sites are refused", s == 403, s)
s, _, _ = req("GET", "/ds/tts.dashboard.css")
check("design files open", s == 200, s)
for p in ("/_data/tenants.json", "/_data/meta.json", "/data/tenants.json", "/synced/data/tenants.json", "/tenants.json", "/.git/config", "/admin/../_data/tenants.json"):
    s, _, _ = req("GET", p)
    check(f"closed: {p}", s in (400, 403, 404), s)
for p in ("/ds/../index.html", "/ds/../data/report-catalog.json", "/ds/%2e%2e/index.html", "/x/ds/../portal.html"):
    s, _, _ = req("GET", p)
    check(f"closed: {p}", s in (400, 403, 404), s)
s, _, _ = req("GET", "/api/admin/login/")
check("sign-in address with a final slash has the sign-in rules", s == 403, s)
if socket.gethostbyname(HOST).startswith("127."):
    print("skip  application port 8795: run this from another machine")
else:
    try:
        socket.create_connection((HOST, 8795), 5).close()
        check("application port 8795 is not reachable", False, "open")
    except OSError:
        check("application port 8795 is not reachable", True, None)
if "--lockout" in sys.argv:
    time.sleep(8)  # the check above used one request of the sign-in limit
    got = [req("POST", "/api/admin/login", {"email": "nobody@example.test", "password": "wrong"}, {"X-Real-IP": f"192.0.2.{i}"}) for i in range(6)]
    codes = [g[0] for g in got]
    check("sixth wrong sign-in is blocked by the application", codes == [401] * 5 + [429] and '"ok"' in got[5][2], codes)
print("all checks passed" if not bad else f"{bad} failed")
sys.exit(1 if bad else 0)
