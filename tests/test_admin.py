"""Tests for the admin API and tools/seed_admin.py, against an in-memory stand-in (no SQL runs here)."""

import contextlib
import copy
import os
import sys
import tempfile
from unittest import mock
import unittest
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import seed_admin  # noqa: E402

from app import auth, create_app  # noqa: E402
from tests.test_app import SPECIES, StubClassifier  # noqa: E402
from tests.test_contacts import EXACT_LAT, EXACT_LON, REGISTRATION, FakeDb, csrf, post_photo, register, sign_in  # noqa: E402

ADMIN_EMAIL, ADMIN_PW = "admin@example.org", "admin password 123"


class FakeAdminDb(FakeDb):
    """FakeDb plus the methods of AdminDatabase. A block that raises is rolled back, like a transaction."""

    @contextlib.contextmanager
    def connect(self):
        snapshot = copy.deepcopy((self.users, self.scans, self.alerts, self.audit))
        try:
            yield self
        except BaseException:
            self.users, self.scans, self.alerts, self.audit = snapshot
            raise

    def list_users(self, conn, status=None, role=None, limit=200):
        return [{"id": u["id"], "email": u["email"], "role": u["role"], "name": u["display_name"],
                 "organisation": u["organisation"], "organisation_type": u["organisation_type"], "status": u["status"],
                 "created_at": "2026-12-01T00:00:00+00:00", "approved_at": None, "locked": u["locked"],
                 "must_change_password": u["must_change_password"]}
                for u in self.users if (not status or u["status"] == status) and (not role or u["role"] == role)]

    def get_user(self, conn, user_id):
        u = self.users[user_id - 1] if 0 < user_id <= len(self.users) else None
        return None if u is None else {"id": u["id"], "email": u["email"], "role": u["role"], "status": u["status"]}

    def set_status(self, conn, user_id, new_status, allowed_from, admin_id=None):
        u = self.users[user_id - 1]
        if u["role"] == "admin" or u["status"] not in allowed_from:
            return False
        u["status"] = new_status
        if admin_id is not None:
            u["approved_by"] = admin_id
        return True

    def reset_password(self, conn, user_id, password_hash):
        if not 0 < user_id <= len(self.users):
            return False
        self.users[user_id - 1].update(password_hash=password_hash, must_change_password=True, failed=0, locked=False)
        return True

    def backfill_candidates(self, conn, user_id, hours):
        return [{"scan_id": s["id"], "age_hours": s["age_seconds"] / 3600, "status": s["status"], "iucn_status": "CR",
                 "alerted": s["alerted"], "duplicate_of": s["duplicate_of"],
                 "already": any(a["scan_id"] == s["id"] and a["user_id"] == user_id for a in self.alerts),
                 "in_region": True} for s in self.scans]

    def add_alert(self, conn, scan_id, user_id):
        self.alerts.append({"id": len(self.alerts) + 1, "scan_id": scan_id, "user_id": user_id,
                            "created_at": "2026-12-02T10:00:00+00:00", "acknowledged_at": None})
        return True

    def list_scans(self, conn, species=None, status=None, day_from=None, day_to=None, limit=50, offset=0):
        self.last_filters = ("scans", species, status, day_from, day_to, limit, offset)
        rows = [{"id": s["id"], "created_at": "2026-12-02T10:00:00+00:00", "species": SPECIES, "common_name": None,
                 "status": s["status"], "confidence": s["confidence"], "gps_approved": s["gps_approved"],
                 "alerted": s["alerted"], "duplicate_of": s["duplicate_of"], "user_id": None,
                 "masked": {"lat": s["masked"][0], "lon": s["masked"][1]} if s["masked"] else None,
                 "alerts": sum(1 for a in self.alerts if a["scan_id"] == s["id"])}
                for s in self.scans if status in (None, s["status"])]
        return rows, False

    def list_alerts(self, conn, species=None, seen=None, day_from=None, day_to=None, limit=50, offset=0):
        self.last_filters = ("alerts", species, seen, day_from, day_to, limit, offset)
        return [{"id": a["id"]} for a in self.alerts], False

    def list_audit(self, conn, action=None, limit=50, offset=0):
        return [a for a in self.audit if action in (None, a["action"])], False

    def audit_actions(self, conn):
        return sorted({a["action"] for a in self.audit})

    def alert_scans(self, conn, species=None, days=30, limit=200):
        ids = {v["id"]: k for k, v in self.species.items()}
        return [{"id": s["id"], "species": ids.get(s["species_id"]), "common_name": None,
                 "created_at": "2026-12-02T10:00:00+00:00"}
                for s in self.scans if s["gps_approved"] and any(a["scan_id"] == s["id"] for a in self.alerts)
                and species in (None, ids.get(s["species_id"]))]

    def exact_locations(self, conn, admin_id, scan_ids):
        found = {i: self.scans[i - 1]["exact"] for i in scan_ids
                 if 0 < i <= len(self.scans) and self.scans[i - 1]["gps_approved"] and self.scans[i - 1]["exact"]
                 and any(a["scan_id"] == i for a in self.alerts)}
        if found:
            self.add_audit(conn, admin_id, "view_exact_locations", "scans " + ",".join(map(str, scan_ids)), "admin view")
        return found


def add_admin(db, email=ADMIN_EMAIL, password=ADMIN_PW, must_change=False):
    db.users.append({"id": len(db.users) + 1, "email": email, "password_hash": auth.hash_password(password),
                     "role": "admin", "display_name": "Admin", "organisation": "", "organisation_type": None,
                     "status": "approved", "must_change_password": must_change, "failed": 0, "locked": False})
    return len(db.users)


def make(admin_enabled=True, **settings):
    db = FakeAdminDb(species={SPECIES: {"id": 1, "common_name": "Bornean orangutan", "iucn_status": "CR"}})
    admin_db = db if admin_enabled else FakeAdminDb(enabled=False)
    app = create_app({"DATABASE_URL": None, "DATABASE_URL_CONTACT": None, **settings}, classifier=StubClassifier(),
                     db=db, contact_db=db, admin_db=admin_db)
    return app, app.test_client(), db


def admin_client(**kw):
    app, c, db = make(**kw)
    add_admin(db)
    r, headers = sign_in(c, ADMIN_EMAIL, ADMIN_PW)
    assert r.status_code == 200, r.get_json()
    return c, db, headers


def contact_pending(c, db, **change):
    """A contact signs up from another client, so the admin's session is not touched."""
    other = c.application.test_client()
    register(other, **change)
    return len(db.users)


class AccessTest(unittest.TestCase):
    ENDPOINTS = (("get", "/api/admin/users"), ("get", "/api/admin/scans"), ("get", "/api/admin/alerts"),
                 ("get", "/api/admin/audit"), ("get", "/api/admin/filters"), ("get", "/api/admin/model"),
                 ("post", "/api/admin/locations"), ("post", "/api/admin/users/1/approve"),
                 ("post", "/api/admin/users/1/reset-password"))

    def test_nobody_signed_in_gets_401(self):
        _, c, _ = make()
        for method, url in self.ENDPOINTS:
            self.assertEqual(getattr(c, method)(url).status_code, 401, url)
        token = csrf(c)
        for method, url in self.ENDPOINTS:
            self.assertEqual(getattr(c, method)(url, headers={"X-CSRF-Token": token}).status_code, 401, url)

    def test_a_contact_or_pending_contact_gets_403(self):
        _, c, db = make()
        register(c)
        db.verify(1)
        _, headers = sign_in(c)
        for method, url in self.ENDPOINTS:
            r = getattr(c, method)(url, headers=headers)
            self.assertEqual(r.status_code, 403, url)
        self.assertEqual(db.audit[-1]["action"], "login")                           # nothing was changed or viewed

    def test_an_admin_with_a_temporary_password_must_change_it_first(self):
        _, c, db = make()
        add_admin(db, must_change=True)
        _, headers = sign_in(c, ADMIN_EMAIL, ADMIN_PW)
        r = c.get("/api/admin/users")
        self.assertEqual((r.status_code, r.get_json()["code"]), (403, "change_password"))

    def test_a_deactivated_admin_loses_access_at_once(self):
        c, db, _ = admin_client()
        self.assertEqual(c.get("/api/admin/users").status_code, 200)
        db.users[0]["status"] = "deactivated"
        self.assertEqual(c.get("/api/admin/users").status_code, 401)

    def test_the_admin_database_must_be_configured(self):
        _, c, db = make(admin_enabled=False)
        add_admin(db)
        sign_in(c, ADMIN_EMAIL, ADMIN_PW)
        self.assertEqual(c.get("/api/admin/users").status_code, 503)

    def test_the_page_itself_holds_no_data(self):
        _, c, _ = make()
        r = c.get("/admin")
        self.assertEqual(r.status_code, 200)
        self.assertIn("admin.js", r.get_data(as_text=True))

    def test_the_admin_header_always_links_to_the_app(self):
        _, c, _ = make()
        html = c.get("/admin").get_data(as_text=True)
        self.assertIn('<a id="open-app" class="who" href="/">Open the app</a>', html)

    def test_signing_out_ends_the_session_and_the_page_goes_to_the_app(self):
        c, _, headers = admin_client()
        self.assertEqual(c.get("/api/auth/me").get_json()["user"]["role"], "admin")
        self.assertEqual(c.post("/api/auth/logout", headers=headers).status_code, 200)
        self.assertIsNone(c.get("/api/auth/me").get_json()["user"])               # the app at "/" now opens signed out
        self.assertEqual(c.get("/api/admin/users").status_code, 401)
        script = (ROOT / "app" / "static" / "admin.js").read_text(encoding="utf-8")
        after_logout = script.split('"/api/auth/logout"')[1].split("who.appendChild(out)")[0]
        self.assertIn('window.location.assign("/")', after_logout)
        self.assertNotIn('start("")', after_logout)

    def test_the_live_view_link_shows_only_in_demo_mode_on_this_laptop(self):
        class Demo:
            enabled = True
        def page(demo_mode, demo_db, **kw):
            app = create_app({"DATABASE_URL": None, "DATABASE_URL_CONTACT": None, "DATABASE_URL_DEMO": None,
                              "DEMO_MODE": demo_mode}, classifier=StubClassifier(), db=FakeDb(), contact_db=FakeDb(),
                             admin_db=FakeAdminDb(), demo_db=demo_db)
            return app.test_client().get("/admin", **kw).get_data(as_text=True)
        self.assertIn("/demo/live", page(True, Demo()))
        self.assertNotIn("/demo/live", page(False, Demo()))
        self.assertNotIn("/demo/live", page(True, None))
        self.assertNotIn("/demo/live", page(True, Demo(), headers={"CF-Connecting-IP": "1.1.1.1"}))
        self.assertNotIn("/demo/live", page(True, Demo(), environ_base={"REMOTE_ADDR": "203.0.113.9"}))

    def test_a_change_without_the_csrf_token_is_refused(self):
        c, db, headers = admin_client()
        n = contact_pending(c, db)
        self.assertEqual(c.post(f"/api/admin/users/{n}/approve").status_code, 403)
        self.assertEqual(db.users[n - 1]["status"], "pending")


class ApprovalTest(unittest.TestCase):
    def test_approve_stamps_the_admin_logs_it_and_gives_earlier_alerts(self):
        c, db, headers = admin_client()
        n = contact_pending(c, db)
        post_photo(c.application.test_client())                         # a confirmed scan, but nobody approved yet
        db.scans[0]["alerted"] = True
        r = c.post(f"/api/admin/users/{n}/approve", headers=headers)
        self.assertEqual((r.status_code, r.get_json()["status"]), (200, "approved"))
        self.assertEqual(r.get_json()["alerts_given"], 1)
        self.assertEqual((db.users[n - 1]["status"], db.users[n - 1]["approved_by"]), ("approved", 1))
        self.assertEqual([a["user_id"] for a in db.alerts], [n])
        self.assertEqual(db.audit[-1]["action"], "approve_user")
        self.assertEqual(db.audit[-1]["actor"], 1)

    def test_backfill_hours_zero_gives_no_earlier_alerts(self):
        c, db, headers = admin_client(BACKFILL_HOURS=0)
        n = contact_pending(c, db)
        post_photo(c.application.test_client())
        db.scans[0]["alerted"] = True
        c.post(f"/api/admin/users/{n}/approve", headers=headers)
        self.assertEqual(db.alerts, [])

    def test_the_approved_contact_can_then_see_alerts(self):
        c, db, headers = admin_client()
        n = contact_pending(c, db)
        contact = c.application.test_client()
        sign_in(contact)
        self.assertEqual(contact.get("/api/contact/alerts").status_code, 403)
        c.post(f"/api/admin/users/{n}/approve", headers=headers)
        self.assertEqual(contact.get("/api/contact/alerts").status_code, 200)

    def test_reject_deactivate_reactivate_follow_the_allowed_steps(self):
        c, db, headers = admin_client()
        n = contact_pending(c, db)
        url = lambda a: f"/api/admin/users/{n}/{a}"
        self.assertEqual(c.post(url("deactivate"), headers=headers).status_code, 409)       # pending cannot be deactivated
        self.assertEqual(c.post(url("reject"), headers=headers).status_code, 200)
        self.assertEqual(c.post(url("reject"), headers=headers).status_code, 409)
        self.assertEqual(c.post(url("approve"), headers=headers).status_code, 200)          # a rejected one can be approved
        self.assertEqual(c.post(url("reactivate"), headers=headers).status_code, 409)
        self.assertEqual(c.post(url("deactivate"), headers=headers).status_code, 200)
        self.assertEqual(c.post(url("reactivate"), headers=headers).status_code, 200)
        self.assertEqual([a["action"] for a in db.audit if a["action"].endswith("_user")],
                         ["reject_user", "approve_user", "deactivate_user", "reactivate_user"])
        self.assertEqual(c.post(url("explode"), headers=headers).status_code, 404)

    def test_an_admin_account_cannot_be_changed_from_here(self):
        c, db, headers = admin_client()
        other = add_admin(db, "second@example.org")
        for target in (1, other):
            self.assertEqual(c.post(f"/api/admin/users/{target}/deactivate", headers=headers).status_code, 403)
        self.assertEqual(c.post("/api/admin/users/999/approve", headers=headers).status_code, 404)
        self.assertEqual(db.users[other - 1]["status"], "approved")

    def test_a_contact_cannot_become_an_admin_through_the_sign_up(self):
        c, db, headers = admin_client()
        contact_pending(c, db, role="admin")
        self.assertEqual([u["role"] for u in db.users], ["admin"])


class ResetAndListsTest(unittest.TestCase):
    def test_reset_password_gives_a_temporary_password_once_and_forces_a_change(self):
        c, db, headers = admin_client()
        n = contact_pending(c, db)
        db.verify(n)
        r = c.post(f"/api/admin/users/{n}/reset-password", headers=headers)
        temp = r.get_json()["temporary_password"]
        self.assertGreaterEqual(len(temp), 12)
        self.assertNotIn(temp, db.users[n - 1]["password_hash"])
        self.assertTrue(db.users[n - 1]["must_change_password"])
        self.assertEqual(db.audit[-1]["action"], "password_reset")
        self.assertNotIn(temp, str(db.audit))
        contact = c.application.test_client()
        self.assertEqual(sign_in(contact)[0].status_code, 401)                       # the old password stopped working
        r, headers_c = sign_in(contact, password=temp)
        self.assertEqual((r.status_code, r.get_json()["user"]["must_change_password"]), (200, True))
        self.assertEqual(contact.get("/api/contact/alerts").status_code, 403)
        self.assertNotEqual(temp, c.post(f"/api/admin/users/{n}/reset-password", headers=headers).get_json()["temporary_password"])

    def test_reset_unlocks_a_locked_account_and_not_your_own(self):
        c, db, headers = admin_client()
        n = contact_pending(c, db)
        db.users[n - 1]["locked"] = True
        c.post(f"/api/admin/users/{n}/reset-password", headers=headers)
        self.assertFalse(db.users[n - 1]["locked"])
        self.assertEqual(c.post("/api/admin/users/1/reset-password", headers=headers).status_code, 403)
        self.assertEqual(c.post("/api/admin/users/99/reset-password", headers=headers).status_code, 404)

    def test_the_user_list_has_no_password_hash(self):
        c, db, _ = admin_client()
        contact_pending(c, db)
        body = c.get("/api/admin/users?status=pending").get_json()
        self.assertEqual(len(body["rows"]), 1)
        self.assertNotIn("password", str(body).replace("must_change_password", ""))
        self.assertEqual(c.get("/api/admin/users?status=bogus").status_code, 400)

    def test_filters_are_passed_on_and_bad_dates_give_400(self):
        c, db, _ = admin_client()
        r = c.get("/api/admin/scans?species=Pongo+pygmaeus&status=confirmed&from=2026-12-01&to=2026-12-31&page=3")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(db.last_filters[1:3], ("Pongo pygmaeus", "confirmed"))
        self.assertEqual(db.last_filters[3].isoformat(), "2026-12-01")
        self.assertEqual(db.last_filters[-2:], (50, 100))                                   # page 3 of 50
        self.assertEqual(c.get("/api/admin/scans?from=yesterday").status_code, 400)
        self.assertEqual(c.get("/api/admin/scans?status=bogus").status_code, 400)
        self.assertEqual(c.get("/api/admin/alerts?status=bogus").status_code, 400)
        c.get("/api/admin/alerts?status=seen")
        self.assertEqual(db.last_filters[2], True)

    def test_the_audit_log_shows_logins_and_filters_by_action(self):
        c, db, _ = admin_client()
        c.application.test_client().post("/api/auth/login", json={})                         # refused (CSRF)
        other = c.application.test_client()
        sign_in(other, "nobody@example.org", "wrong password")
        rows = c.get("/api/admin/audit").get_json()["rows"]
        self.assertEqual([r["action"] for r in rows], ["login", "login_failed"])
        only = c.get("/api/admin/audit?action=login_failed").get_json()["rows"]
        self.assertEqual([r["action"] for r in only], ["login_failed"])
        self.assertIn("login_failed", c.get("/api/admin/filters").get_json()["actions"])

    def test_the_model_page_is_read_only_and_shows_the_settings(self):
        c, db, headers = admin_client()
        m = c.get("/api/admin/model").get_json()
        self.assertEqual((m["threshold"], m["temperature"], m["species_count"]), (0.7, 1.0, 2))
        self.assertEqual(m["alert_statuses"], ["VU", "EN", "CR"])
        self.assertEqual(c.post("/api/admin/model", headers=headers).status_code, 405)
        self.assertEqual(c.put("/api/admin/model", headers=headers).status_code, 405)


class ExactLocationTest(unittest.TestCase):
    def test_only_scans_with_alerts_give_a_position_and_each_call_is_logged(self):
        c, db, headers = admin_client()
        n = contact_pending(c, db)
        db.verify(n)
        visitor = c.application.test_client()
        post_photo(visitor, gps_approved="true", lat=str(EXACT_LAT), lon=str(EXACT_LON))     # scan 1, alert 1
        post_photo(visitor, lat=str(EXACT_LAT), lon=str(EXACT_LON))                           # scan 2, no location shared
        db.audit.clear()
        r = c.post("/api/admin/locations", json={"scan_ids": [1, 2, 3]}, headers=headers)
        self.assertEqual(r.get_json()["locations"], {"1": {"lat": EXACT_LAT, "lon": EXACT_LON}})
        self.assertEqual([a["action"] for a in db.audit], ["view_exact_locations"])
        self.assertEqual(db.audit[0]["actor"], 1)

    def test_nothing_found_logs_nothing_and_bad_input_is_refused(self):
        c, db, headers = admin_client()
        self.assertEqual(c.post("/api/admin/locations", json={"scan_ids": [5]}, headers=headers).get_json()["locations"], {})
        self.assertEqual(db.audit[-1]["action"], "login")
        for bad in ({}, {"scan_ids": []}, {"scan_ids": "1"}, {"scan_ids": ["1"]}, {"scan_ids": [True]}, {"scan_ids": [0]},
                    {"scan_ids": list(range(1, 102))}):
            self.assertEqual(c.post("/api/admin/locations", json=bad, headers=headers).status_code, 400, bad)

    def test_no_other_admin_answer_contains_an_exact_position(self):
        c, db, headers = admin_client()
        n = contact_pending(c, db)
        db.verify(n)
        post_photo(c.application.test_client(), gps_approved="true", lat=str(EXACT_LAT), lon=str(EXACT_LON))
        for url in ("/api/admin/users", "/api/admin/scans", "/api/admin/alerts", "/api/admin/audit", "/api/admin/model"):
            text = c.get(url).get_data(as_text=True)
            for needle in (str(EXACT_LAT), str(EXACT_LON)):
                self.assertNotIn(needle, text, url)


class SeedAdminTest(unittest.TestCase):
    class Cur:
        def __init__(self, rowcount):
            self.rowcount, self.calls = rowcount, []

        def execute(self, sql, params=None):
            self.calls.append((sql, params))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class Conn:
        def __init__(self, cur):
            self.cur, self.closed = cur, False

        def cursor(self):
            return self.cur

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def close(self):
            self.closed = True

    def go(self, argv, passwords=("a long password", "a long password"), rowcount=1, url="postgresql://owner@localhost/db"):
        cur = self.Cur(rowcount)
        conn = self.Conn(cur)
        answers, lines = iter(passwords), []
        with tempfile.TemporaryDirectory() as empty:                              # no .env files here, so the real ones are not read
            code = seed_admin.main(argv, ask=lambda prompt: next(answers), out=lines.append, connector=lambda u: conn,
                                   root=Path(empty), env={"DATABASE_URL_ADMIN": url} if url else {})
        return code, lines, cur, conn

    def test_creates_an_admin_with_a_hashed_password(self):
        code, lines, cur, conn = self.go(["--email", "Boss@Example.org", "--name", "The Boss"])
        self.assertEqual(code, 0)
        sql, params = cur.calls[0]
        self.assertIn("'admin'", sql)
        self.assertEqual((params[0], params[2]), ("boss@example.org", "The Boss"))
        self.assertTrue(auth.check_password(params[1], "a long password"))
        self.assertNotIn("a long password", " ".join(lines) + str(params[0]) + params[2])
        self.assertTrue(conn.closed)

    def test_demo_contacts_are_approved_contacts_with_a_hashed_password(self):
        code, lines, cur, conn = self.go(["--demo-contacts"])
        self.assertEqual(code, 0)
        self.assertEqual(len(cur.calls), 3)
        for sql, params in cur.calls:
            self.assertIn("'contact'", sql)
            self.assertIn("'approved'", sql)
            self.assertTrue(auth.check_password(params[1], "a long password"))
        self.assertEqual({p[0] for _, p in cur.calls}, {e for e, _, _ in seed_admin.DEMO_CONTACTS})
        self.assertNotIn("a long password", " ".join(lines))
        self.assertTrue(conn.closed)

    def test_demo_contacts_that_exist_are_left_alone(self):
        code, lines, _, _ = self.go(["--demo-contacts"], rowcount=0)
        self.assertEqual(code, 0)
        self.assertEqual([l for l in lines if l.startswith("Skipped")].__len__(), 3)
        self.assertFalse([l for l in lines if l.startswith("Created")])
        self.assertIn("0 created, 3 skipped", lines[-1])

    def test_demo_contacts_say_which_were_created(self):
        code, lines, _, _ = self.go(["--demo-contacts"])
        self.assertEqual(code, 0)
        for email, _, _ in seed_admin.DEMO_CONTACTS:
            self.assertIn(f"Created {email} (approved)", lines)
        self.assertIn("3 created, 0 skipped", lines[-1])

    def test_a_connection_failure_is_reported(self):
        def boom(url):
            raise OSError("refused")
        lines = []
        with tempfile.TemporaryDirectory() as empty:
            code = seed_admin.main(["--demo-contacts"], ask=lambda p: "a long password", out=lines.append, connector=boom,
                                   root=Path(empty), env={"DATABASE_URL_ADMIN": "postgresql://owner@localhost/db"})
        self.assertEqual(code, 1)
        self.assertIn("Could not connect", lines[-1])

    def test_the_password_prompt_does_not_hang_without_a_terminal(self):
        import io
        with mock.patch.object(seed_admin.sys, "stdin", io.StringIO("a long password"+chr(10))),                 mock.patch("builtins.print") as shown:
            self.assertEqual(seed_admin.ask_hidden("Password: "), "a long password")
        self.assertIn("not a terminal", shown.call_args[0][0])

    def test_an_admin_needs_an_email(self):
        code, lines, cur, _ = self.go([])
        self.assertEqual(code, 2)
        self.assertEqual(cur.calls, [])

    def test_an_existing_email_is_not_overwritten(self):
        code, lines, cur, _ = self.go(["--email", "boss@example.org"], rowcount=0)
        self.assertEqual(code, 1)
        self.assertIn("already has an account", lines[-1])

    def test_reset_changes_only_an_admin(self):
        code, lines, cur, _ = self.go(["--email", "boss@example.org", "--reset"])
        self.assertEqual(code, 0)
        self.assertIn("role = 'admin'", cur.calls[0][0])
        code, lines, _, _ = self.go(["--email", "boss@example.org", "--reset"], rowcount=0)
        self.assertEqual((code, lines[-1]), (1, "There is no admin with that email."))

    def test_bad_input_changes_nothing(self):
        for argv, passwords in ((["--email", "nope"], ("a long password",) * 2),
                                (["--email", "a@b.org"], ("short", "short")),
                                (["--email", "a@b.org"], ("a long password", "another long one"))):
            code, lines, cur, conn = self.go(argv, passwords)
            self.assertNotEqual(code, 0)
            self.assertEqual(cur.calls, [])
        code, lines, _, _ = self.go(["--email", "a@b.org"], url=None)
        self.assertEqual((code, "DATABASE_URL_ADMIN" in lines[0]), (2, True))

    def test_the_owner_url_comes_from_the_environment_then_the_files(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / ".env.local").write_text("DATABASE_URL_ADMIN=postgresql://local@h/db\n", encoding="utf-8")
            (Path(d) / ".env").write_text("DATABASE_URL_ADMIN=postgresql://dotenv@h/db\n", encoding="utf-8")
            self.assertEqual(seed_admin.admin_url(d, {"DATABASE_URL_ADMIN": "postgresql://env@h/db"}), "postgresql://env@h/db")
            self.assertEqual(seed_admin.admin_url(d, {}), "postgresql://local@h/db")
            (Path(d) / ".env.local").unlink()
            self.assertEqual(seed_admin.admin_url(d, {}), "postgresql://dotenv@h/db")
            (Path(d) / ".env").unlink()
            self.assertIsNone(seed_admin.admin_url(d, {}))


if __name__ == "__main__":
    unittest.main()
