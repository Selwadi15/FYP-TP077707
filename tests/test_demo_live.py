"""Tests for /demo/live and its settings. Most are about who may NOT see it: DEMO_MODE, the laptop itself, no proxy or
tunnel headers, a local Host. The database is a stand-in, and the SQL text is checked by reading it."""

import contextlib
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import config, create_app, demo, demo_data  # noqa: E402
from tests.test_app import StubClassifier  # noqa: E402
from tests.test_contacts import FakeDb  # noqa: E402

EXACT = {"lat": 3.13912, "lon": 101.68734}
SCAN = {"id": 7, "created_at": "2026-12-03T10:00:00+00:00", "species": "Pongo pygmaeus", "common_name": "Bornean orangutan",
        "status": "confirmed", "confidence": 0.91, "alerted": True, "duplicate_of": None, "gps_approved": True,
        "masked": {"lat": 3.15, "lon": 101.65}, "exact": EXACT}
ALERT = {"id": 3, "scan_id": 7, "created_at": "2026-12-03T10:00:01+00:00", "contact_id": 5, "acknowledged_at": None}


class FakeDemoDb:
    enabled = True

    def __init__(self):
        self.calls = []

    def connect_readonly(self):
        self.calls.append("connect_readonly")
        return contextlib.nullcontext(self)

    def demo_scans(self, conn, limit=15):
        self.calls.append(("scans", limit))
        return [SCAN]

    def demo_alerts(self, conn, limit=15):
        self.calls.append(("alerts", limit))
        return [ALERT]

    def demo_users(self, conn, limit=15):
        return [{"id": 5, "role": "contact", "name": "Test Contact", "organisation_type": "ngo", "status": "approved",
                 "created_at": "2026-12-01T08:00:00+00:00"}]

    def demo_audit(self, conn, limit=15):
        return [{"id": 1, "time": "2026-12-03T10:00:00+00:00", "actor": 5, "action": "login", "target": None}]

    def demo_corrections(self, conn, limit=15):
        return [{"id": 1, "scan_id": 7, "created_at": "2026-12-03T10:05:00+00:00", "user_id": None,
                 "suggested": "Pongo abelii"}]


class Spy:
    """Stands for the public and contact databases: any use of them fails the test."""
    enabled = False

    def __getattr__(self, name):
        raise AssertionError(f"the presenter page used the public or contact database ({name})")


def make_app(demo_mode=True, demo_db="default", db=None):
    demo_db = FakeDemoDb() if demo_db == "default" else demo_db
    db = db if db is not None else Spy()
    app = create_app({"DATABASE_URL": None, "DATABASE_URL_CONTACT": None, "DATABASE_URL_DEMO": None,
                      "DEMO_MODE": demo_mode},
                     classifier=StubClassifier(), db=db, contact_db=db, demo_db=demo_db)
    return app, app.test_client(), demo_db


PATHS = ("/demo/live", "/demo/live/data")


class PresenterRulesTest(unittest.TestCase):
    def test_the_pure_rule(self):
        ok = demo.presenter_request(True, "127.0.0.1", {}, "localhost:8000")
        self.assertTrue(ok)
        self.assertFalse(demo.presenter_request(False, "127.0.0.1", {}, "localhost"))
        self.assertFalse(demo.presenter_request(True, "10.0.0.5", {}, "localhost"))
        self.assertFalse(demo.presenter_request(True, "127.0.0.1", {"x-forwarded-for": "1.2.3.4"}, "localhost"))
        self.assertFalse(demo.presenter_request(True, "127.0.0.1", {}, "abc.trycloudflare.com"))
        self.assertFalse(demo.presenter_request(True, "127.0.0.1", {}, ""))

    def test_demo_mode_off_means_404_even_from_the_laptop(self):
        _, c, db = make_app(demo_mode=False)
        for path in PATHS:
            self.assertEqual(c.get(path).status_code, 404, path)
        self.assertEqual(db.calls, [])

    def test_the_laptop_itself_is_served(self):
        _, c, db = make_app()
        page = c.get("/demo/live")
        self.assertEqual(page.status_code, 200)
        self.assertIn("EXACT locations", page.get_data(as_text=True))
        self.assertEqual(page.headers["Cache-Control"], "no-store")
        data = c.get("/demo/live/data")
        self.assertEqual(data.status_code, 200)
        body = data.get_json()
        self.assertEqual(body["scans"][0]["exact"], EXACT)
        self.assertEqual(body["alerts"][0]["contact_id"], 5)
        self.assertNotIn("Dr A. Tan", data.get_data(as_text=True))                  # no contact names on this page
        self.assertEqual(data.headers["Cache-Control"], "no-store")
        self.assertIn(("scans", 15), db.calls)
        self.assertIn(("alerts", 15), db.calls)

    def test_local_host_names_with_a_port_are_served(self):
        _, c, _ = make_app()
        for host in ("127.0.0.1", "127.0.0.1:8000", "localhost", "localhost:5000", "LOCALHOST:8000"):
            self.assertEqual(c.get("/demo/live/data", headers={"Host": host}).status_code, 200, host)

    def test_the_ipv6_loopback_address_is_served(self):
        _, c, _ = make_app()
        self.assertEqual(c.get("/demo/live/data", environ_base={"REMOTE_ADDR": "::1"}).status_code, 200)

    def test_any_other_address_is_refused(self):
        _, c, _ = make_app()
        for addr in ("203.0.113.9", "192.168.1.20", "10.0.0.2", "2001:db8::1"):
            for path in PATHS:
                self.assertEqual(c.get(path, environ_base={"REMOTE_ADDR": addr}).status_code, 404, (addr, path))

    def test_each_forwarding_header_is_refused_even_from_127_0_0_1(self):
        _, c, db = make_app()
        for header in demo.FORWARD_HEADERS:
            for path in PATHS:
                for name in (header, header.lower(), header.upper()):
                    self.assertEqual(c.get(path, headers={name: "198.51.100.7"}).status_code, 404, (name, path))
        for header in ("X-Forwarded-For", "CF-Connecting-IP", "Forwarded"):                 # the headers a proxy or tunnel adds
            self.assertIn(header, demo.FORWARD_HEADERS)
            self.assertEqual(c.get("/demo/live", headers={header: ""}).status_code, 404, header)   # an empty value counts
        self.assertEqual(db.calls, [])                                                       # the database was never read

    def test_a_host_header_that_is_not_local_is_refused(self):
        _, c, db = make_app()
        for host in ("abc-def.trycloudflare.com", "127.0.0.1.evil.example", "localhost.evil.example", "evil.example:8000",
                     "0.0.0.0:8000", "192.168.1.20", "[::1]:8000", "localhost:abc", "127.0.0.1:123456", "127.0.0.1 evil"):
            for path in PATHS:
                self.assertEqual(c.get(path, headers={"Host": host}).status_code, 404, (host, path))
        self.assertEqual(db.calls, [])

    def test_traffic_through_a_tunnel_looks_like_this_and_is_refused(self):
        _, c, _ = make_app()
        tunnel = {"Host": "abc-def.trycloudflare.com", "CF-Connecting-IP": "198.51.100.7", "X-Forwarded-For": "198.51.100.7",
                  "CF-Ray": "8a1b2c3d4e5f", "X-Forwarded-Proto": "https"}
        for path in PATHS:
            self.assertEqual(c.get(path, headers=tunnel).status_code, 404, path)
        # a tunnel that hides its headers but keeps the public name is still refused by the Host check
        self.assertEqual(c.get("/demo/live", headers={"Host": "abc-def.trycloudflare.com"}).status_code, 404)

    def test_a_refusal_looks_like_any_missing_page(self):
        _, c, _ = make_app()
        refused = c.get("/demo/live", headers={"X-Forwarded-For": "1.2.3.4"})
        missing = c.get("/no-such-page")
        self.assertEqual((refused.status_code, refused.get_json()), (missing.status_code, missing.get_json()))
        off = make_app(demo_mode=False)[1].get("/demo/live")
        self.assertEqual(off.get_json(), missing.get_json())

    def test_a_refused_request_never_receives_a_coordinate(self):
        _, c, _ = make_app()
        for kwargs in ({"environ_base": {"REMOTE_ADDR": "203.0.113.9"}}, {"headers": {"CF-Connecting-IP": "1.1.1.1"}},
                       {"headers": {"Host": "x.trycloudflare.com"}}):
            raw = c.get("/demo/live/data", **kwargs).get_data(as_text=True)
            for needle in (str(EXACT["lat"]), str(EXACT["lon"]), "3.13912", "101.68734"):
                self.assertNotIn(needle, raw)

    def test_the_page_does_not_use_the_public_or_contact_database(self):
        _, c, _ = make_app()                                   # db and contact_db are spies that fail on any use
        self.assertEqual(c.get("/demo/live").status_code, 200)
        self.assertEqual(c.get("/demo/live/data").status_code, 200)

    def test_without_the_demo_url_the_data_route_says_so(self):
        _, c, _ = make_app(demo_db=None)
        r = c.get("/demo/live/data")
        self.assertEqual(r.status_code, 503)
        self.assertIn("DATABASE_URL_DEMO", r.get_json()["error"])

    def test_a_database_failure_is_a_503_without_details(self):
        bad = FakeDemoDb()
        bad.demo_scans = mock.Mock(side_effect=RuntimeError("password=secret"))
        app, c, _ = make_app(demo_db=bad)
        with self.assertLogs(app.logger, level="ERROR"):                 # the error goes to the log, not to the browser
            r = c.get("/demo/live/data")
        self.assertEqual(r.status_code, 503)
        self.assertNotIn("secret", r.get_data(as_text=True))


class NewTablesTest(unittest.TestCase):
    def test_the_data_has_accounts_corrections_and_the_audit_log(self):
        _, c, _ = make_app()
        data = c.get("/demo/live/data").get_json()
        self.assertEqual(data["users"][0]["role"], "contact")
        self.assertEqual(data["corrections"][0]["suggested"], "Pongo abelii")
        self.assertEqual(data["audit"][0]["action"], "login")
        for key in ("email", "password_hash", "detail"):
            self.assertNotIn(key, c.get("/demo/live/data").get_data(as_text=True))


class LookTest(unittest.TestCase):
    def test_the_page_uses_the_admin_look_and_loads_nothing_from_outside(self):
        _, c, _ = make_app()
        html = c.get("/demo/live").get_data(as_text=True)
        for name in ("css/theme.css", "admin.css", "demo.css", "demo_live.js"):
            self.assertIn(name, html)
        self.assertNotIn("http://", html.replace("http://www.w3.org", ""))
        self.assertNotIn("https://", html)


    def test_the_header_links_to_the_app_and_the_admin_pages(self):
        _, c, _ = make_app()
        html = c.get("/demo/live").get_data(as_text=True)
        self.assertIn('<a id="open-app" href="/">Open the app</a>', html)
        self.assertIn('<a href="/admin">Admin pages</a>', html)


class HealthTest(unittest.TestCase):
    def health(self, **kw):
        _, c, _ = make_app(db=FakeDb(), **kw)
        return c.get("/api/health").get_json()

    def test_demo_live_is_on_or_off(self):
        self.assertEqual(self.health(demo_mode=True)["demo_live"], "on")
        self.assertEqual(self.health(demo_mode=False)["demo_live"], "off")
        self.assertEqual(self.health(demo_mode=True, demo_db=None)["demo_live"], "off")


ALL_SQL = (demo_data.DEMO_SCANS_SQL, demo_data.DEMO_ALERTS_SQL, demo_data.DEMO_USERS_SQL, demo_data.DEMO_AUDIT_SQL,
           demo_data.DEMO_CORRECTIONS_SQL)


class ReadOnlyConnectionTest(unittest.TestCase):
    def test_the_connection_is_set_to_read_only(self):
        with mock.patch("psycopg2.connect") as connect:
            demo_data.DemoDatabase("postgresql://x").connect_readonly()
        connect.return_value.set_session.assert_called_once_with(readonly=True)

    def test_the_presenter_queries_are_select_only(self):
        for sql in ALL_SQL:
            self.assertTrue(sql.lstrip().upper().startswith("SELECT"))
            self.assertIsNone(re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE|GRANT|COPY)\b", sql.upper()))

    def test_the_demo_methods_run_only_those_queries(self):
        seen = []

        class Conn:
            def execute(self, sql, params=None):
                seen.append(sql)
                return mock.Mock(fetchall=lambda: [])

        db = demo_data.DemoDatabase("postgresql://x")
        db.demo_scans(Conn(), 15)
        db.demo_alerts(Conn(), 15)
        db.demo_users(Conn(), 15)
        db.demo_audit(Conn(), 15)
        db.demo_corrections(Conn(), 15)
        self.assertEqual(seen, list(ALL_SQL))

    def test_the_presenter_queries_do_not_touch_contacts(self):
        for sql in ALL_SQL:
            for word in ("email", "password", "detail", "token"):
                self.assertNotIn(word, sql.lower())

    def test_without_the_url_there_is_no_connection(self):
        with self.assertRaises(RuntimeError):
            demo_data.DemoDatabase(None).connect_readonly()


class SettingsTest(unittest.TestCase):
    def test_the_demo_url_is_only_in_the_settings_when_demo_mode_is_on(self):
        url = "postgresql://wildlife_demo:x@localhost/db"
        with mock.patch.dict(os.environ, {"DATABASE_URL_DEMO": url, "DEMO_MODE": "false"}):
            self.assertIsNone(config.load_config()["DATABASE_URL_DEMO"])
            self.assertFalse(config.load_config()["DEMO_MODE"])
        with mock.patch.dict(os.environ, {"DATABASE_URL_DEMO": url, "DEMO_MODE": "true"}):
            self.assertEqual(config.load_config()["DATABASE_URL_DEMO"], url)
            self.assertTrue(config.load_config()["DEMO_MODE"])

    def test_the_app_never_loads_the_owner_url(self):
        owner = "postgresql://postgres:secret@localhost/db"
        with mock.patch.dict(os.environ, {"DATABASE_URL_ADMIN": owner, "DEMO_MODE": "true"}):
            settings = config.load_config()
            self.assertNotIn("DATABASE_URL_ADMIN", settings)
            self.assertNotIn(owner, str(settings))
            app, _, _ = make_app()
            self.assertNotIn(owner, str(app.extensions["wildlife"]["config"]))

    def test_the_env_files_never_put_the_owner_url_into_the_app_environment(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / ".env.local").write_text("DATABASE_URL_ADMIN=postgresql://postgres:secret@localhost/db\n"
                                                "WILDLIFE_TEST_C=kept\n", encoding="utf-8")
            with mock.patch.dict(os.environ, clear=False):
                os.environ.pop("DATABASE_URL_ADMIN", None)
                os.environ.pop("WILDLIFE_TEST_C", None)
                config.load_env_files(Path(d))
                self.assertNotIn("DATABASE_URL_ADMIN", os.environ)             # skipped on purpose
                self.assertEqual(os.environ["WILDLIFE_TEST_C"], "kept")        # other settings are loaded
                os.environ.pop("WILDLIFE_TEST_C", None)

    def test_the_web_app_code_never_reads_the_owner_login(self):
        for path in (ROOT / "app").glob("*.py"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("os.environ.get(\"DATABASE_URL_ADMIN\")", text, path.name)
            self.assertNotRegex(text, r"DATABASE_URL_ADMIN[\"']\s*\)", path.name)

    def test_demo_mode_is_off_by_default(self):
        with mock.patch.dict(os.environ, clear=False):
            os.environ.pop("DEMO_MODE", None)
            self.assertFalse(config.load_config()["DEMO_MODE"])

    def test_backfill_hours_default_and_override(self):
        with mock.patch.dict(os.environ, clear=False):
            os.environ.pop("BACKFILL_HOURS", None)
            self.assertEqual(config.load_config()["BACKFILL_HOURS"], 24)
        with mock.patch.dict(os.environ, {"BACKFILL_HOURS": "0"}):
            self.assertEqual(config.load_config()["BACKFILL_HOURS"], 0)

    def test_env_local_wins_over_env_and_the_real_environment_wins_over_both(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / ".env").write_text("WILDLIFE_TEST_A=from_env\nWILDLIFE_TEST_B=from_env\n", encoding="utf-8")
            (Path(d) / ".env.local").write_text("WILDLIFE_TEST_A=from_local\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"WILDLIFE_TEST_B": "real"}):
                os.environ.pop("WILDLIFE_TEST_A", None)
                config.load_env_files(Path(d))
                self.assertEqual(os.environ["WILDLIFE_TEST_A"], "from_local")
                self.assertEqual(os.environ["WILDLIFE_TEST_B"], "real")
                os.environ.pop("WILDLIFE_TEST_A", None)

    def test_the_local_files_are_not_committed_and_the_example_has_no_real_password(self):
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn(".env.local", ignore)
        self.assertIn(".demo/", ignore)
        example = (ROOT / ".env.local.example").read_text(encoding="utf-8")
        for line in example.splitlines():
            if line.startswith("DATABASE_URL"):
                self.assertIn(":CHANGE_ME@", line)


if __name__ == "__main__":
    unittest.main()
