"""Scripts the pages load come from the site itself. Run: python3 -m unittest discover tests"""
import hashlib
import re
import unittest

from tests.helpers import REPO, Dashboard

SITE = REPO / "site"
VENDOR = SITE / "ds" / "vendor"


class PageFiles(unittest.TestCase):
    def libs(self):
        m = re.search(r"const LIBS=\[([^\]]+)\]", (SITE / "index.html").read_text(encoding="utf-8"))
        return re.findall(r"'([^']+)'", m.group(1))

    def test_no_script_from_another_site(self):
        for page in ("index.html", "portal.html"):
            text = (SITE / page).read_text(encoding="utf-8")
            self.assertNotIn("cdnjs", text)
            for src in re.findall(r"<script[^>]*\bsrc=[\"']([^\"']+)", text):
                self.assertNotRegex(src, r"^(https?:)?//", page)
        self.assertEqual(len(self.libs()), 2)
        for src in self.libs():
            self.assertTrue((SITE / src).is_file(), src)

    def test_every_dropdown_gets_the_design_system_menu(self):
        """Both pages replace `select.form-select` only; any other <select> would open the browser's own list."""
        for page in ("index.html", "portal.html"):
            text = (SITE / page).read_text(encoding="utf-8")
            tags = [t for t in re.findall(r"<select\b[^>]*>", text) if "=" in t]  # a bare <select> is only a word in a comment
            self.assertTrue(tags, page)
            for t in tags:
                self.assertIn("form-select", t, page)

    def test_export_files_match_their_recorded_hash(self):
        table = dict(re.findall(r"\| `([^`]+\.js)` \|[^|]*\| `([0-9a-f]{64})` \|", (VENDOR / "README.md").read_text(encoding="utf-8")))
        self.assertEqual(set(table), {p.name for p in VENDOR.glob("*.js")})
        self.assertEqual(set(table), {src.rsplit("/", 1)[-1] for src in self.libs()})
        for name, digest in table.items():
            self.assertEqual(hashlib.sha256((VENDOR / name).read_bytes()).hexdigest(), digest, name)
        for name in ("jspdf-LICENSE.txt", "html2canvas-LICENSE.txt", "bundled-LICENSES.txt"):
            self.assertGreater((VENDOR / name).stat().st_size, 500, name)

    def test_served_next_to_the_report(self):
        d = Dashboard()
        self.addCleanup(d.close)
        d.start()
        d.add_client("aaa", d.ready_admin())
        for src in self.libs():
            for path in ("/" + src, "/aaa/" + src):  # /<client>/report asks for ds/… beside itself
                r = d.get(path)
                self.assertEqual((r.status, r.header("Content-Type")), (200, "application/javascript; charset=utf-8"), path)
                self.assertEqual(r.body, (SITE / src).read_bytes())
        self.assertEqual(d.get("/ds/vendor/jspdf-LICENSE.txt").header("Content-Type"), "text/plain; charset=utf-8")


if __name__ == "__main__":
    unittest.main()
