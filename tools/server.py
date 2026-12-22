#!/usr/bin/env python3
"""خادم محلي للوحة التقارير: يعرض مجلد site/ ويوفّر POST /api/refresh لإعادة المزامنة.

المفاتيح تبقى في .env على الخادم ولا تصل للمتصفح أبداً.

الاستخدام:
    python3 tools/server.py            # http://127.0.0.1:8765
"""
import json
import subprocess
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
LOCK = threading.Lock()


class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        if self.path.startswith("/data/"):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        from urllib.parse import urlsplit, parse_qs
        u = urlsplit(self.path)
        if u.path != "/api/refresh":
            return self._json(404, {"ok": False, "error": "not found"})
        tid = (parse_qs(u.query).get("tenant") or ["dev"])[0]
        args = []
        if tid != "dev":
            import re
            if not re.fullmatch(r"[a-z0-9_-]{1,40}", tid) or not (ROOT / f".env.{tid}").is_file():
                return self._json(404, {"ok": False, "error": "عميل غير معروف"})
            args = ["--env", f".env.{tid}", "--id", tid]
        if not LOCK.acquire(blocking=False):
            return self._json(409, {"ok": False, "error": "مزامنة جارية بالفعل"})
        try:
            r = subprocess.run([sys.executable, "-I", str(ROOT / "tools" / "sync_dev.py"), *args],
                               capture_output=True, text=True, timeout=900)
            if r.returncode != 0:
                return self._json(502, {"ok": False, "error": (r.stderr or r.stdout)[-400:]})
            meta = json.loads(r.stdout.strip().splitlines()[-1])
            return self._json(200, {"ok": True, "meta": meta})
        except subprocess.TimeoutExpired:
            return self._json(504, {"ok": False, "error": "انتهت مهلة المزامنة"})
        finally:
            LOCK.release()


if __name__ == "__main__":
    httpd = ThreadingHTTPServer(("127.0.0.1", PORT), partial(Handler, directory=str(SITE)))
    print(f"Ataa reports: http://127.0.0.1:{PORT}/", flush=True)
    httpd.serve_forever()
