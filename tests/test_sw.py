"""Tests for the pages and the service worker: / and /contact serve the same app and /sw.js follows the shell files."""

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import shell  # noqa: E402
from tests.test_guide import make  # noqa: E402

STATIC = ROOT / "app" / "static"


def worker(c):
    return c.get("/sw.js")


class PagesTest(unittest.TestCase):
    def test_root_and_contact_serve_the_same_app(self):
        _, c = make()
        a, b = c.get("/"), c.get("/contact")
        self.assertEqual((a.status_code, b.status_code), (200, 200))
        self.assertEqual(a.get_data(), b.get_data())
        self.assertIn("sign in", b.get_data(as_text=True))               # kept in the page text (the noscript note)
        self.assertIn('id="screen-contact"', b.get_data(as_text=True))

    def test_the_old_pages_and_files_are_gone(self):
        _, c = make()
        for path in ("/static/style.css", "/static/contact.js", "/static/app.js", "/static/sw.js"):
            self.assertEqual(c.get(path).status_code, 404, path)
        self.assertFalse((ROOT / "app" / "templates" / "contact.html").exists())

    def test_the_presenter_page_has_its_own_style(self):
        text = (ROOT / "app" / "templates" / "demo_live.html").read_text(encoding="utf-8")
        self.assertIn("demo.css", text)
        self.assertNotIn("style.css", text)
        self.assertTrue((STATIC / "demo.css").is_file())


class ServiceWorkerRouteTest(unittest.TestCase):
    def test_headers(self):
        _, c = make()
        r = worker(c)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["Service-Worker-Allowed"], "/")
        self.assertEqual(r.headers["Cache-Control"], "no-cache")
        self.assertIn("javascript", r.headers["Content-Type"])

    def test_the_template_is_filled_in(self):
        _, c = make()
        body = worker(c).get_data(as_text=True)
        self.assertNotIn("{{", body)
        self.assertNotIn("{%", body)
        self.assertRegex(body, r'const CACHE = "kenali-[0-9a-f]{12}";')

    def test_the_shell_list_is_made_from_the_static_folder(self):
        _, c = make()
        body = worker(c).get_data(as_text=True)
        listed = set(re.findall(r'"(/[^"]*)"', body.split("const SHELL = ")[1].split(";")[0]))
        files = {"/static/" + p.relative_to(STATIC).as_posix() for p in STATIC.rglob("*")
                 if p.is_file() and p.suffix in (".css", ".js", ".png", ".webmanifest")
                 and p.name not in ("demo.css", "demo_live.js", "admin.css", "admin.js", "reviewer.js")}
        self.assertEqual(listed, files | {"/"})
        for needed in ("/static/js/guide.js", "/static/js/history.js", "/static/js/account.js", "/static/js/about.js",
                       "/static/js/update.js", "/static/css/app.css", "/static/icons/icon-maskable-512.png"):
            self.assertIn(needed, listed)
        self.assertFalse([p for p in listed if p.startswith("/api/")])
        self.assertNotIn("/static/demo.css", listed)

    def test_a_new_worker_waits_for_the_person(self):
        _, c = make()
        body = worker(c).get_data(as_text=True)
        self.assertEqual(body.count("skipWaiting"), 1)                    # only in the message handler, never in install
        self.assertIn("SKIP_WAITING", body)
        install = body.split('addEventListener("install"')[1].split("});")[0]
        self.assertNotIn("skipWaiting", install)

    def test_only_the_species_guide_is_cached_from_the_api(self):
        _, c = make()
        body = worker(c).get_data(as_text=True)
        self.assertIn('const GUIDE = "/api/species/guide";', body)
        self.assertIn('const DATA_CACHE = "kenali-data-v1";', body)
        self.assertIn('url.pathname.startsWith("/api/")) return;', body)
        self.assertIn('req.method !== "GET"', body)
        self.assertIn('url.pathname === "/contact"', body)                 # offline, /contact falls back to the shell
        self.assertNotIn("alerts", body)

    def test_old_caches_are_removed_but_the_guide_and_photo_caches_are_kept(self):
        _, c = make()
        body = worker(c).get_data(as_text=True)
        self.assertIn("k !== CACHE && k !== DATA_CACHE && k !== PHOTO_CACHE", body)

    def test_photos_are_cached_lazily_and_are_not_in_the_install_list(self):
        _, c = make()
        body = worker(c).get_data(as_text=True)
        self.assertIn('const PHOTO_CACHE = "kenali-photos-v1";', body)
        self.assertIn('const PHOTOS = "/static/species/";', body)
        self.assertIn("url.pathname.startsWith(PHOTOS)", body)
        self.assertIn("cache.match(req).then((hit) => hit || fetch(req)", body)         # cache first, then the network
        install = body[body.index('addEventListener("install"'):body.index('addEventListener("message"')]
        self.assertNotIn("PHOTO", install)
        self.assertFalse([u for u in shell.shell_urls(STATIC) if "/species/" in u])      # no photo in the shell list

    def test_the_version_follows_the_shell_files(self):
        _, c = make()
        first = re.search(r'kenali-([0-9a-f]{12})', worker(c).get_data(as_text=True)).group(1)
        again = re.search(r'kenali-([0-9a-f]{12})', worker(c).get_data(as_text=True)).group(1)
        self.assertEqual(first, again)


class ShellVersionTest(unittest.TestCase):
    def test_changing_a_file_changes_the_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "js").mkdir()
            (root / "js" / "a.js").write_text("one", encoding="utf-8")
            (root / "x.css").write_text("body{}", encoding="utf-8")
            (root / "demo.css").write_text("ignored", encoding="utf-8")
            v1 = shell.version(root)
            self.assertEqual(v1, shell.version(root))
            (root / "js" / "a.js").write_text("two!", encoding="utf-8")
            v2 = shell.version(root)
            self.assertNotEqual(v1, v2)
            (root / "demo.css").write_text("still ignored", encoding="utf-8")
            self.assertEqual(v2, shell.version(root))
            (root / "js" / "b.js").write_text("new file", encoding="utf-8")
            self.assertNotEqual(v2, shell.version(root))
            self.assertEqual(shell.shell_urls(root), ["/static/js/a.js", "/static/js/b.js", "/static/x.css"])


if __name__ == "__main__":
    unittest.main()
