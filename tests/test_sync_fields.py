"""What the sync asks the platform for, and what it keeps. Run: python3 -m unittest discover tests"""
import json
import re
import shutil
import subprocess
import unittest

from tests.helpers import REPO, load_tool

PERSON = "اسم شخص تجريبي"


def page_sync():
    """The block of index.html that does the same work in the browser."""
    html = (REPO / "site" / "index.html").read_text(encoding="utf-8")
    start = html.index("const LS_EPS=")
    return html[start:html.index("/*LIVE-SYNC-END*/")]


class Names(unittest.TestCase):
    CASES = [  # record, type, expected name
        ({"id": 7, "organization_name": "جمعية تجريبية", "full_name": PERSON}, "association", "جمعية تجريبية"),
        ({"id": 7, "organization_name": None, "full_name": PERSON}, "association", "جهة #7"),
        ({"id": 7, "organization_name": "", "full_name": PERSON}, "company", "جهة #7"),
        ({"id": 7, "organization_name": "مؤسسة", "full_name": PERSON}, "individual", "فرد #7"),
        ({"id": 7, "full_name": PERSON}, None, "فرد #7"),
        ({"id": None, "full_name": PERSON}, "association", None),
    ]

    def test_sync_tool(self):
        t = load_tool("sync_dev")
        for rec, kind, name in self.CASES:
            self.assertEqual(t.entity_name(rec, kind)["name"], name, (rec, kind))

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_page(self):
        js = page_sync() + ";console.log(JSON.stringify(" + json.dumps([[r, k] for r, k, _ in self.CASES]) + ".map(([r,k])=>lsEnt(r,k).name)))"
        out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr[-500:])
        self.assertEqual(json.loads(out.stdout), [n for _, _, n in self.CASES])


class Requests(unittest.TestCase):
    """The page never reads the evaluation or the periodic reports, so they are not asked for."""

    def fetch(self, record):
        """Runs the whole tool against a stand-in client; returns the paths it asked for."""
        import contextlib
        import io
        import tempfile
        from pathlib import Path
        from unittest import mock
        t, paths = load_tool("sync_dev"), []

        def get(self, path):
            paths.append(path)
            return {"data": [record], "meta": {"total": 1, "last_page": 1}}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(t, "OUT", Path(d)), mock.patch.object(t.Client, "get", get), \
                mock.patch.object(t, "load_env", lambda: {"ATAA_API_BASE": "http://127.0.0.1:1", "ATAA_API_KEY": "k", "ATAA_API_SECRET": "s"}), \
                mock.patch.object(t.sys, "argv", ["sync_dev", "--id", "aaa", "--out", d]), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            t.main()
        return [p for p in paths if "per_page=1&" not in p]

    def test_only_what_is_used(self):
        asked = " ".join(self.fetch({"id": 1, "indicators": []}))
        self.assertIn("include=items,stages,payments,tasks", asked)
        self.assertNotRegex(asked, "evaluation|reports")

    def test_a_platform_that_needs_the_full_list_still_gets_it(self):
        """The indicators come unasked. If they do not, the request stays as it was, so no figure changes."""
        apps = next(p for p in self.fetch({"id": 1}) if p.startswith("/funding-applications"))
        self.assertRegex(apps, "evaluation,reports")

    def test_page_asks_for_the_same(self):
        includes = re.findall(r"&include=([a-z,]+)", page_sync().split("\n", 1)[0])
        self.assertEqual(includes, ["items,stages,payments,tasks", "payments,tasks"])


if __name__ == "__main__":
    unittest.main()
