"""Where a client's key may be sent, and which record ids are accepted. Run: python3 -m unittest discover tests"""
import io
import json
import re
import shutil
import subprocess
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
from urllib.parse import urlsplit

from tests.helpers import CLIENTS, REPO, Dashboard, load_tool

SHARED, DEV = "api.grants.mytts.sa", "api.dev.grants.pd.tts.live"
PAGE = (REPO / "site" / "index.html").read_text(encoding="utf-8")
NODE = shutil.which("node")


class Recorder:
    """A local server that notes every request. With `to`, it answers with a redirect."""

    def __init__(self, to=None, code=302):
        self.seen = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                outer.seen.append(dict(self.headers))
                body = b"" if to else b'{"data": [], "meta": {}}'
                self.send_response(code if to else 200)
                if to:
                    self.send_header("Location", to)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class Hosts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app, cls.sync = load_tool("app"), load_tool("sync_dev")

    def candidates(self, platform, homepage=""):
        page = io.BytesIO(homepage.encode())
        with mock.patch.object(self.app.urllib.request, "urlopen", return_value=page):
            return [(urlsplit(b).hostname, t) for b, t in self.app.candidates(self.app.platform_ok(platform))]

    def test_key_goes_only_to_the_platform_or_a_known_host(self):
        for p in ("grants.example.org.sa", "example.org.sa", "client.example.sa", "a.b.example.com", "x.grants.mytts.sa.example.com", "localhost"):
            with self.subTest(p):
                self.assertEqual({h for h, _ in self.candidates("https://" + p)}, {p, "api." + p})

    def test_shared_hosts_are_tried_for_their_own_platforms(self):
        for p, shared in (("subsc000.grants.mytts.sa", SHARED), ("client.app.dev.grants.pd.tts.live", DEV)):
            got = self.candidates("https://" + p)
            self.assertIn((shared, p), got)
            self.assertEqual({h for h, _ in got}, {p, "api." + p, shared})

    def test_own_domain_that_declares_the_shared_host(self):
        for quote in "'\"":
            page = f"<script>var api_url = {quote}https://{SHARED}/{quote};</script>"
            self.assertEqual(self.candidates("https://grants.example.org.sa", page)[0], (SHARED, "grants.example.org.sa"))
        self.assertEqual(self.candidates("https://grants.example.org.sa", "api_url='https://api.grants.example.org.sa'")[0][0], "api.grants.example.org.sa")

    def test_other_declared_hosts_are_ignored(self):
        for h in ("collector.example.net", "api.org.sa", "api.example.org.sa", SHARED + ".example.net", "x." + SHARED, SHARED + "."):
            with self.subTest(h):
                got = self.candidates("https://grants.example.org.sa", f"api_url='https://{h}/'")
                self.assertEqual({x for x, _ in got}, {"grants.example.org.sa", "api.grants.example.org.sa"})

    def test_a_data_address_is_used_as_given(self):
        self.assertEqual(self.app.candidates(f"https://{SHARED}/api/v1/open"), [(f"https://{SHARED}/api/v1/open", None)])

    def env(self, base, tenant=None):
        return {"ATAA_API_BASE": base, "ATAA_API_KEY": "KEY-dummy", "ATAA_API_SECRET": "SECRET-dummy", **({"ATAA_TENANT": tenant} if tenant else {})}

    def test_linked_clients_still_sync(self):
        for host, tenant in ((SHARED, "subsc000.grants.mytts.sa"), (SHARED, "grants.example.org.sa"), (DEV, "client.app.dev.grants.pd.tts.live"),
                             (DEV, None), ("grants.example.org.sa", None), ("api.grants.example.org.sa", "grants.example.org.sa")):
            self.assertEqual(self.sync.Client(self.env(f"https://{host}/api/v1/open", tenant)).headers.get("X-Tenant"), tenant)

    def test_stored_address_outside_the_rule_is_refused(self):
        with self.assertRaises(SystemExit):
            self.sync.Client(self.env("https://api.org.sa/api/v1/open", "grants.example.org.sa"))

    def test_no_shared_host_without_the_list(self):
        with mock.patch.object(self.sync, "ROOT", REPO / "missing"):
            self.assertEqual(self.sync.shared_hosts(), [])
            self.assertFalse(self.sync.host_ok(SHARED, "grants.example.org.sa"))

    def test_redirects_are_not_followed_with_the_key(self):
        target = Recorder()
        self.addCleanup(target.close)
        for code in (301, 302, 303, 307, 308):
            first = Recorder(target.url + "/other", code)
            self.addCleanup(first.close)
            with self.subTest(code=code):
                with mock.patch.object(self.app, "candidates", return_value=[(first.url, None)]):
                    self.assertEqual(self.app.probe("x", "KEY-dummy", "SECRET-dummy"), (None, None, str(code)))
                with self.assertRaises(SystemExit):
                    self.sync.Client(self.env(first.url)).get("/projects")
                self.assertEqual([r["X-Api-Key"] for r in first.seen], ["KEY-dummy"] * 2)
        self.assertEqual(target.seen, [])

    def test_the_list_is_kept_in_one_place(self):
        self.assertEqual(self.sync.shared_hosts(), [SHARED, DEV])
        self.assertIn('<script src="ds/api-hosts.js"></script>', PAGE)
        for f in ("tools/app.py", "tools/sync_dev.py", "tools/refresh_api.py", "site/index.html"):
            self.assertNotIn(f'"{SHARED}"', (REPO / f).read_text(encoding="utf-8"), f)


class Ids(unittest.TestCase):
    def test_whole_numbers_only(self):
        S = load_tool("sync_dev")
        rec = [{"id": 5, "product_id": "17", "region": {"id": None}, "tasks": [{"id": 9}], "application_number": "A-1"}]
        S.whole_ids(rec, "x")
        self.assertEqual(rec, [{"id": 5, "product_id": 17, "region": {"id": None}, "tasks": [{"id": 9}], "application_number": "A-1"}])
        for bad in ('5"><b>', "", " 5", "٥", "1e3", 5.5, True, [5], {"a": 1}):
            for r in ({"id": bad}, {"id": 1, "product_id": bad}, {"id": 1, "region": {"id": bad}}, {"id": 1, "tasks": [{"id": bad}]}):
                with self.subTest(r), self.assertRaises(SystemExit) as e:
                    S.whole_ids([r], "x")
                self.assertNotIn("<b>", str(e.exception))

    def test_sync_stops_and_keeps_the_last_good_data(self):
        d = Dashboard()
        self.addCleanup(d.close)
        d.start()
        s = d.ready_client("aaa", d.ready_admin())
        self.assertNotIn("error", d.sync("aaa", s)["sync"])
        before = d.get("/aaa/data/projects.json", s).text
        self.assertIn(CLIENTS["aaa"]["marker"], before)
        d.ataa.record_id = '7"><b data-x="1">'
        self.assertEqual(d.sync("aaa", s)["sync"].get("error"), "failed")
        self.assertEqual(d.get("/aaa/data/projects.json", s).text, before)
        self.assertIn("unexpected id in", d.log())
        d.ataa.record_id = "7"
        self.assertNotIn("error", d.sync("aaa", s)["sync"])
        self.assertEqual(d.get("/aaa/data/projects.json", s).json()[0]["id"], 7)


@unittest.skipUnless(NODE, "needs node")
class Page(unittest.TestCase):
    """The same rules in the report page, taken from site/index.html as it is."""

    def run_js(self, code):
        ids = re.search(r"^function wholeIds\(raw\)\{.*?return raw\}$", PAGE, re.S | re.M).group(0)
        link = re.search(r"/\*LIVE-SYNC-START\*/.*?/\*LIVE-SYNC-END\*/", PAGE, re.S).group(0)
        js = "globalThis.window=globalThis;" + (REPO / "site/ds/api-hosts.js").read_text(encoding="utf-8") + ids + link
        r = subprocess.run([NODE, "-e", js + f";(async()=>{{{code}}})()"], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        return json.loads(r.stdout)

    def test_key_goes_only_to_the_platform_or_a_known_host(self):
        ps = ["grants.example.org.sa", "example.org.sa", "subsc000.grants.mytts.sa", "client.app.dev.grants.pd.tts.live", "x.grants.mytts.sa.example.com"]
        got = self.run_js(f"console.log(JSON.stringify({json.dumps(ps)}.map(p=>lsCands('https://'+p).map(c=>[new URL(c.base).host,c.tenant]))))")
        for p, g in zip(ps, got):
            shared = {SHARED} if p.endswith(".grants.mytts.sa") else {DEV} if p.endswith("tts.live") else set()
            self.assertEqual({h for h, _ in g}, {p, "api." + p} | shared)
            self.assertEqual({t for h, t in g if h in shared}, {p} if shared else set())

    def test_redirects_are_not_followed_with_the_key(self):
        target = Recorder()
        self.addCleanup(target.close)
        first = Recorder(target.url + "/other")
        self.addCleanup(first.close)
        got = self.run_js(f"let e=null;try{{await lsGet({{base:'{first.url}',h:{{'X-Api-Key':'KEY-dummy'}},calls:0}},'/projects')}}catch(x){{e=x.message}}console.log(JSON.stringify(e))")
        self.assertEqual((got, len(first.seen), target.seen), ("net", 1, []))

    def test_ids_in_saved_files_become_numbers(self):
        x = '5"><img src=x>'
        self.assertIn("function normalize(raw){\n wholeIds(raw);", PAGE, "every way of loading data passes here first")
        raw = {"meta": {"id": x}, "beneficiaries": [{"id": 1, "region": {"id": x, "name": x}}, {"id": x}], "periods": None,
               "applications": [{"id": "12", "product_id": x, "beneficiary": {"id": x}, "tasks": [{"id": [1]}], "funding_area_id": None}], "projects": [{"id": 3, "period": {"id": "y"}}]}
        got = self.run_js(f"console.log(JSON.stringify(wholeIds({json.dumps(raw)})))")
        self.assertEqual(got["beneficiaries"], [{"id": 1, "region": {"id": -1, "name": x}}, {"id": -1}], "same value, same stand-in; names are kept")
        self.assertEqual(got["applications"], [{"id": "12", "product_id": -1, "beneficiary": {"id": -1}, "tasks": [{"id": -2}], "funding_area_id": None}])
        self.assertEqual(got["projects"], [{"id": 3, "period": {"id": -3}}])


if __name__ == "__main__":
    unittest.main()
