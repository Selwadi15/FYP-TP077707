"""Tests for the reviewer page, its API and the admin role change. A stand-in database is used, so no SQL runs here: the
SQL of migration 007 is checked as text (like tests/test_roles_sql.py) and by db/check_roles.sql when you run it."""

import json
import os
import re
import sys
import unittest
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import auth, create_app  # noqa: E402
from tests import test_admin  # noqa: E402                # the module, not its test classes, so discovery does not run them twice
from tests.test_admin import ADMIN_EMAIL, ADMIN_PW, FakeAdminDb, add_admin  # noqa: E402
from tests.test_app import SPECIES, StubClassifier  # noqa: E402
from tests.test_contacts import EXACT_LAT, EXACT_LON, post_photo, sign_in  # noqa: E402

PASSWORD = "reviewer password 1"
VIEW_COLUMNS = {"id", "created_at", "species", "common_name", "status", "confidence", "masked", "alert_state"}


class FakeReviewerDb(FakeAdminDb):
    """FakeAdminDb plus what the reviewer page and the role change need. reviewer_scans and set_role copy the rules of the
    view and of admin_set_role in db/migrations/007_reviewer.sql."""

    def list_species(self, conn):
        return [{"scientific_name": SPECIES, "common_name": "Bornean orangutan", "iucn_status": "CR"}]

    def get_user(self, conn, user_id):
        u = self.users[user_id - 1] if 0 < user_id <= len(self.users) else None
        return None if u is None else {"id": u["id"], "email": u["email"], "role": u["role"], "status": u["status"],
                                       "organisation_type": u["organisation_type"]}

    def reviewer_scans(self, conn, species=None, day_from=None, day_to=None, alerted_only=False, limit=50, offset=0):
        self.last_filters = (species, day_from, day_to, alerted_only, limit, offset)
        names = {v["id"]: k for k, v in self.species.items()}
        rows = []
        for s in reversed(self.scans):                                        # newest first
            if s["status"] != "confirmed":                                    # the view shows confirmed scans only
                continue
            if species and names.get(s["species_id"]) != species:
                continue
            if alerted_only and not s["alerted"]:
                continue
            rows.append({"id": s["id"], "created_at": "2026-12-02T10:00:00+00:00", "species": names.get(s["species_id"]),
                         "common_name": "Bornean orangutan", "status": s["status"], "confidence": s["confidence"],
                         "masked": {"lat": s["masked"][0], "lon": s["masked"][1]} if s["masked"] else None,
                         "alert_state": "alerted" if s["alerted"] else ("duplicate" if s["duplicate_of"] else "none")})
        return rows[offset:offset + limit], len(rows) > offset + limit

    def set_role(self, conn, admin_id, user_id, role, organisation_type):
        u, actor = self.users[user_id - 1], self.users[admin_id - 1]
        if actor["role"] != "admin" or actor["status"] != "approved":
            raise RuntimeError("not an active admin")
        if role not in ("hiker", "contact", "reviewer") or admin_id == user_id or u["role"] == "admin":
            raise RuntimeError("refused")
        old, old_status = u["role"], u["status"]
        status = "pending" if role == "contact" and old != "contact" else old_status
        u.update(role=role, organisation_type=None if role == "hiker" else organisation_type, status=status)
        detail = f"{old} -> {role}" + (f", status {old_status} -> {status}" if status != old_status else "")
        self.add_audit(conn, admin_id, "change_role", f"user {user_id}", detail)
        return {"old_role": old, "role": role, "status": status}


def make():
    db = FakeReviewerDb(species={SPECIES: {"id": 1, "common_name": "Bornean orangutan", "iucn_status": "CR"}})
    app = create_app({"DATABASE_URL": None, "DATABASE_URL_CONTACT": None}, classifier=StubClassifier(),
                     db=db, contact_db=db, admin_db=db)
    return app, app.test_client(), db


def add_user(db, role, email, status="approved", must_change=False, org=None):
    db.users.append({"id": len(db.users) + 1, "email": email, "password_hash": auth.hash_password(PASSWORD), "role": role,
                     "display_name": email.split("@")[0], "organisation": "Org", "organisation_type": org, "status": status,
                     "must_change_password": must_change, "failed": 0, "locked": False})
    return len(db.users)


def signed_in(app, email, password=PASSWORD):
    c = app.test_client()
    r, headers = sign_in(c, email, password)
    assert r.status_code == 200, r.get_json()
    return c, headers


def add_scan(db, status="confirmed", masked=(3.1, 101.7), alerted=False, duplicate_of=None, exact=(EXACT_LAT, EXACT_LON)):
    db.scans.append({"id": len(db.scans) + 1, "confidence": 0.9, "status": status, "gps_approved": masked is not None,
                     "exact": exact, "masked": masked, "species_id": 1, "duplicate_of": duplicate_of, "alerted": alerted,
                     "age_seconds": 0.0, "user_id": None})


class ReviewerAccessTest(unittest.TestCase):
    def test_visitor_contact_pending_reviewer_and_admin_get_403_unless_an_approved_reviewer(self):
        app, _, db = make()
        add_admin(db)
        add_user(db, "hiker", "visitor@example.org")
        add_user(db, "contact", "contact@example.org", org="ngo")
        add_user(db, "contact", "pending@example.org", status="pending", org="ngo")
        add_user(db, "reviewer", "newreviewer@example.org", status="pending")
        for email, password in (("visitor@example.org", PASSWORD), ("contact@example.org", PASSWORD),
                                ("pending@example.org", PASSWORD), ("newreviewer@example.org", PASSWORD),
                                (ADMIN_EMAIL, ADMIN_PW)):
            c, _ = signed_in(app, email, password)
            for url in ("/reviewer", "/api/reviewer/scans", "/api/reviewer/filters"):
                self.assertEqual(c.get(url).status_code, 403, (email, url))

    def test_nobody_signed_in_is_sent_to_the_sign_in_or_gets_401(self):
        app, c, _ = make()
        r = c.get("/reviewer")
        self.assertEqual((r.status_code, r.headers["Location"].endswith("/contact")), (302, True))
        for url in ("/api/reviewer/scans", "/api/reviewer/filters"):
            self.assertEqual(c.get(url).status_code, 401, url)

    def test_an_approved_reviewer_gets_the_page_and_the_data(self):
        app, _, db = make()
        add_user(db, "reviewer", "rev@example.org", org="ranger")
        c, _ = signed_in(app, "rev@example.org")
        r = c.get("/reviewer")
        self.assertEqual(r.status_code, 200)
        page = r.get_data(as_text=True)
        self.assertIn("reviewer.js", page)
        self.assertIn('<a id="open-app" class="who" href="/">Back to the app</a>', page)
        script = (ROOT / "app" / "static" / "reviewer.js").read_text(encoding="utf-8")
        self.assertIn('el("button", "Sign out"', script)
        self.assertIn('"/api/auth/logout"', script)
        self.assertEqual(c.get("/api/reviewer/scans").status_code, 200)
        self.assertEqual(c.get("/api/reviewer/filters").get_json()["species"][0]["scientific_name"], SPECIES)

    def test_a_reviewer_with_a_temporary_password_must_change_it_first(self):
        app, _, db = make()
        add_user(db, "reviewer", "rev@example.org", must_change=True)
        c, _ = signed_in(app, "rev@example.org")
        self.assertEqual(c.get("/reviewer").status_code, 302)
        r = c.get("/api/reviewer/scans")
        self.assertEqual((r.status_code, r.get_json()["code"]), (403, "change_password"))

    def test_a_deactivated_reviewer_loses_access_at_once(self):
        app, _, db = make()
        add_user(db, "reviewer", "rev@example.org")
        c, _ = signed_in(app, "rev@example.org")
        db.users[0]["status"] = "deactivated"
        self.assertEqual(c.get("/api/reviewer/scans").status_code, 401)

    def test_the_page_is_not_in_the_service_worker_shell(self):
        app, c, _ = make()
        body = c.get("/sw.js").get_data(as_text=True)
        self.assertNotIn("reviewer", body)


class ReviewerDataTest(unittest.TestCase):
    def reviewer(self):
        app, _, db = make()
        add_user(db, "reviewer", "rev@example.org", org="scientist")
        c, _ = signed_in(app, "rev@example.org")
        return c, db

    def test_only_confirmed_scans_with_a_masked_place_and_nothing_else(self):
        c, db = self.reviewer()
        add_scan(db)                                                   # 1 confirmed, alerted below
        add_scan(db, status="unconfirmed")                             # 2 not shown
        add_scan(db, masked=None, exact=None)                          # 3 confirmed, no place shared
        db.scans[0]["alerted"] = True
        r = c.get("/api/reviewer/scans")
        rows = r.get_json()["rows"]
        self.assertEqual([x["id"] for x in rows], [3, 1])             # newest first, the unconfirmed one is not listed
        for row in rows:
            self.assertEqual(set(row), VIEW_COLUMNS)
            self.assertEqual(row["status"], "confirmed")
        self.assertIsNone(rows[0]["masked"])
        self.assertEqual(rows[1]["masked"], {"lat": 3.1, "lon": 101.7})
        self.assertEqual(rows[1]["alert_state"], "alerted")
        text = r.get_data(as_text=True).lower()
        for secret in (str(EXACT_LAT), str(EXACT_LON), "exact", "email", "password", "token", "photo", "user_id"):
            self.assertNotIn(secret, text, secret)

    def test_a_scan_made_through_the_app_shows_only_its_masked_place(self):
        c, db = self.reviewer()
        post_photo(c.application.test_client(), gps_approved="true", lat=str(EXACT_LAT), lon=str(EXACT_LON))
        text = c.get("/api/reviewer/scans").get_data(as_text=True)
        self.assertIn('"masked"', text)
        self.assertNotIn(str(EXACT_LAT), text)
        self.assertNotIn(str(EXACT_LON), text)

    def test_the_filters_are_passed_on_and_a_bad_date_gives_400(self):
        c, db = self.reviewer()
        add_scan(db, alerted=True)
        add_scan(db)
        r = c.get(f"/api/reviewer/scans?species={SPECIES}&from=2026-12-01&to=2026-12-31&alerted=1&page=2")
        self.assertEqual(r.status_code, 200)
        species, day_from, day_to, alerted_only, limit, offset = db.last_filters
        self.assertEqual((species, str(day_from), str(day_to), alerted_only, limit, offset),
                         (SPECIES, "2026-12-01", "2026-12-31", True, 50, 50))
        self.assertEqual(c.get("/api/reviewer/scans?from=yesterday").status_code, 400)
        self.assertEqual([x["id"] for x in c.get("/api/reviewer/scans?alerted=1").get_json()["rows"]], [1])
        self.assertEqual(len(c.get("/api/reviewer/scans").get_json()["rows"]), 2)

    def test_pages_have_50_rows_and_say_if_there_is_more(self):
        c, db = self.reviewer()
        for _ in range(51):
            add_scan(db)
        first = c.get("/api/reviewer/scans").get_json()
        self.assertEqual((len(first["rows"]), first["more"], first["page"]), (50, True, 1))
        second = c.get("/api/reviewer/scans?page=2").get_json()
        self.assertEqual((len(second["rows"]), second["more"]), (1, False))

    def test_the_reviewer_cannot_change_anything_here(self):
        c, db = self.reviewer()
        headers = {"X-CSRF-Token": c.get("/api/auth/me").get_json()["csrf"]}
        for url in ("/api/reviewer/scans", "/api/reviewer/filters", "/reviewer"):
            self.assertEqual(c.post(url, headers=headers).status_code, 405, url)


class AdminClosedToReviewerTest(unittest.TestCase):
    def test_a_reviewer_gets_403_on_every_admin_route(self):
        app, _, db = make()
        add_user(db, "reviewer", "rev@example.org")
        c, headers = signed_in(app, "rev@example.org")
        endpoints = test_admin.AccessTest.ENDPOINTS + (("post", "/api/admin/users/1/role"), ("get", "/api/admin/map"))
        for method, url in endpoints:
            kwargs = {"headers": headers}
            if url.endswith("/role"):
                kwargs["json"] = {"role": "hiker"}
            self.assertEqual(getattr(c, method)(url, **kwargs).status_code, 403, url)
        self.assertEqual([a["action"] for a in db.audit if a["action"] == "change_role"], [])

    def test_the_admin_page_shell_is_unchanged(self):
        _, c, _ = make()
        self.assertEqual(c.get("/admin").status_code, 200)


class RoleChangeTest(unittest.TestCase):
    def setUp(self):
        self.app, _, self.db = make()
        self.admin = add_admin(self.db)
        self.c, self.headers = signed_in(self.app, ADMIN_EMAIL, ADMIN_PW)

    def change(self, user_id, **body):
        return self.c.post(f"/api/admin/users/{user_id}/role", json=body, headers=self.headers)

    def test_a_visitor_becomes_a_reviewer_and_the_audit_row_says_who_whom_old_and_new(self):
        n = add_user(self.db, "hiker", "visitor@example.org")
        r = self.change(n, role="reviewer", organisation_type="ngo")
        self.assertEqual((r.status_code, r.get_json()["role"], r.get_json()["old_role"]), (200, "reviewer", "hiker"))
        self.assertEqual((self.db.users[n - 1]["role"], self.db.users[n - 1]["organisation_type"]), ("reviewer", "ngo"))
        last = self.db.audit[-1]
        self.assertEqual((last["actor"], last["action"], last["target"], last["detail"]),
                         (self.admin, "change_role", f"user {n}", "hiker -> reviewer"))
        reviewer, _ = signed_in(self.app, "visitor@example.org")
        self.assertEqual(reviewer.get("/reviewer").status_code, 200)

    def test_a_contact_who_becomes_a_reviewer_stops_getting_alerts_and_the_contact_pages(self):
        n = add_user(self.db, "contact", "contact@example.org", org="scientist")
        contact, _ = signed_in(self.app, "contact@example.org")
        self.assertEqual(contact.get("/api/contact/alerts").status_code, 200)
        self.assertEqual(self.change(n, role="reviewer").status_code, 200)
        self.assertEqual(self.db.users[n - 1]["organisation_type"], "scientist")               # the type is kept
        post_photo(self.app.test_client())
        self.assertEqual(self.db.alerts, [])
        self.assertEqual(contact.get("/api/contact/alerts").status_code, 403)

    def test_a_new_contact_is_pending_until_the_admin_approves_it(self):
        n = add_user(self.db, "hiker", "visitor@example.org")
        self.assertEqual(self.change(n, role="contact").status_code, 400)                      # a type is needed
        r = self.change(n, role="contact", organisation_type="vet")
        self.assertEqual((r.status_code, r.get_json()["status"]), (200, "pending"))
        self.assertIn("status approved -> pending", self.db.audit[-1]["detail"])
        contact, _ = signed_in(self.app, "visitor@example.org")
        self.assertEqual(contact.get("/api/contact/alerts").status_code, 403)

    def test_only_visitor_contact_and_reviewer_can_be_given(self):
        n = add_user(self.db, "hiker", "visitor@example.org")
        for body in ({"role": "admin"}, {"role": "superuser"}, {"role": ""}, {}, {"role": None}, {"role": ["reviewer"]}):
            self.assertEqual(self.change(n, **body).status_code, 400, body)
        self.assertEqual(self.change(n, role="reviewer", organisation_type="pilot").status_code, 400)
        self.assertEqual(self.db.users[n - 1]["role"], "hiker")
        self.assertEqual([a for a in self.db.audit if a["action"] == "change_role"], [])

    def test_an_admin_account_cannot_be_changed_and_an_unknown_one_gives_404(self):
        other = add_admin(self.db, "second@example.org")
        self.assertEqual(self.change(other, role="hiker").status_code, 403)
        self.assertEqual(self.change(999, role="hiker").status_code, 404)
        self.assertEqual(self.db.users[other - 1]["role"], "admin")

    def test_the_admin_cannot_change_their_own_role(self):
        for role in ("hiker", "contact", "reviewer"):
            self.assertEqual(self.change(self.admin, role=role, organisation_type="ngo").status_code, 403, role)
        self.assertEqual(self.change(self.admin, role="admin").status_code, 400)               # admin is never offered
        self.assertEqual(self.db.users[self.admin - 1]["role"], "admin")
        self.assertEqual([a for a in self.db.audit if a["action"] == "change_role"], [])

    def test_the_same_role_gives_409_and_a_change_needs_the_csrf_token(self):
        n = add_user(self.db, "reviewer", "rev@example.org", org="ngo")
        self.assertEqual(self.change(n, role="reviewer").status_code, 409)
        self.assertEqual(self.change(n, role="reviewer", organisation_type="ranger").status_code, 200)      # only the type changes
        r = self.c.post(f"/api/admin/users/{n}/role", json={"role": "hiker"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.db.users[n - 1]["role"], "reviewer")

    def test_the_account_list_can_be_filtered_by_the_reviewer_role(self):
        add_user(self.db, "reviewer", "rev@example.org")
        r = self.c.get("/api/admin/users?role=reviewer")
        self.assertEqual([u["role"] for u in r.get_json()["rows"]], ["reviewer"])
        self.assertEqual(self.c.get("/api/admin/users?role=boss").status_code, 400)


# the SQL, as text

SCHEMA = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")
UP = (ROOT / "db" / "migrations" / "007_reviewer.sql").read_text(encoding="utf-8")
DOWN = (ROOT / "db" / "migrations" / "007_reviewer_down.sql").read_text(encoding="utf-8")
ROLES_SQL = (ROOT / "db" / "roles.sql").read_text(encoding="utf-8")
CHECK_SQL = (ROOT / "db" / "check_roles.sql").read_text(encoding="utf-8")


def code(text):
    """The SQL without comments, with one space between words."""
    return " ".join(re.sub(r"--.*$", "", text, flags=re.M).split())


def statement(text, start):
    """The statement that starts with `start`, up to its closing ; (a function body ends with END $$;)."""
    body = code(text)
    at = body.index(start)
    end = "END $$;" if "FUNCTION" in start else ";"
    return body[at:body.index(end, at) + len(end)]


class SqlTextTest(unittest.TestCase):
    def test_the_view_shows_confirmed_scans_and_no_secret_column(self):
        view = statement(UP, "CREATE VIEW reviewer_scans")
        self.assertEqual(view, statement(SCHEMA, "CREATE VIEW reviewer_scans"))
        self.assertIn("security_barrier = true", view)
        self.assertIn("WHERE s.status = 'confirmed'", view)
        for word in ("email", "password", "token", "exact_geom", "photo_path", "user_id", "locked", "region"):
            self.assertNotIn(word, view, word)
        for column in ("s.id", "s.created_at", "AS species", "common_name", "s.status", "AS confidence", "s.masked_geom",
                       "AS alert_state"):
            self.assertIn(column, view, column)

    def test_only_the_account_login_reads_the_view_and_only_the_admin_login_runs_the_function(self):
        grants = [code(s) for s in ROLES_SQL.split(";") if "reviewer_scans" in s and "GRANT" in code(s)]
        self.assertEqual([g.split("GRANT", 1)[1].strip() for g in grants], ["SELECT ON reviewer_scans TO wildlife_contact"])
        self.assertIn("GRANT EXECUTE ON FUNCTION admin_set_role(integer, integer, text, text) TO wildlife_admin;", code(ROLES_SQL))
        self.assertNotRegex(code(ROLES_SQL), r"GRANT UPDATE \([^)]*\brole\b[^)]*\) ON users")      # still no UPDATE on role
        self.assertIn("REVOKE ALL ON FUNCTION admin_set_role(integer, integer, text, text) FROM PUBLIC;", code(UP))

    def test_the_function_checks_the_admin_never_touches_an_admin_or_yourself_and_writes_the_audit_row(self):
        body = statement(UP, "CREATE FUNCTION admin_set_role")
        self.assertEqual(body, statement(SCHEMA, "CREATE FUNCTION admin_set_role"))
        for needle in ("SECURITY DEFINER", "SET search_path = public, pg_temp", "role = 'admin' AND status = 'approved'",
                       "p_role NOT IN ('hiker', 'contact', 'reviewer')", "p_actor = p_user", "t.role = 'admin'",
                       "INSERT INTO audit_log", "'change_role'", "t.role || ' -> ' || p_role",
                       "p_role = 'contact' AND t.role <> 'contact' THEN 'pending'"):
            self.assertIn(needle, body, needle)

    def test_the_role_checks_know_the_reviewer_and_the_old_organisation_check_is_replaced(self):
        for text in (UP, SCHEMA):
            self.assertIn("CHECK (role IN ('hiker', 'contact', 'reviewer', 'admin'))", code(text))
            self.assertIn("(role = 'contact' AND organisation_type IS NOT NULL) OR role = 'reviewer' "
                          "OR (role IN ('hiker', 'admin') AND organisation_type IS NULL)", code(text))
        self.assertNotIn("users_org_type_only_contacts CHECK", code(SCHEMA))

    def test_the_migration_drops_no_table_and_deletes_no_row(self):
        for text in (UP, DOWN):
            for word in ("DROP TABLE", "DROP COLUMN", "DELETE FROM", "TRUNCATE"):
                self.assertNotIn(word, text)
            self.assertTrue(code(text).startswith("BEGIN;") or "BEGIN;" in code(text))
            self.assertTrue(code(text).endswith("COMMIT;"))

    def test_the_down_migration_reverses_the_up_migration(self):
        down = code(DOWN)
        for needle in ("DROP VIEW reviewer_scans;", "DROP FUNCTION admin_set_role(integer, integer, text, text);",
                       "DROP CONSTRAINT users_org_type_by_role", "DROP CONSTRAINT users_role_check",
                       "ADD CONSTRAINT users_role_check CHECK (role IN ('hiker', 'contact', 'admin'))",
                       "ADD CONSTRAINT users_org_type_only_contacts CHECK ((role = 'contact') = (organisation_type IS NOT NULL))",
                       "UPDATE users SET role = 'hiker', organisation_type = NULL WHERE role = 'reviewer'",
                       "INSERT INTO audit_log"):
            self.assertIn(needle, down, needle)
        self.assertLess(down.index("UPDATE users SET role = 'hiker'"), down.index("ADD CONSTRAINT users_role_check"))
        up = code(UP)
        for needle in ("CREATE VIEW reviewer_scans", "CREATE FUNCTION admin_set_role", "ADD CONSTRAINT users_org_type_by_role"):
            self.assertIn(needle, up)

    def test_the_header_of_the_migration_has_the_backup_command(self):
        self.assertIn("pg_dump.exe", UP)
        self.assertIn("-Fc", UP)

    def test_check_roles_covers_the_view_and_the_function(self):
        for needle in ("reviewer_scans", "admin_set_role(integer, integer, text, text)", "reviewer view has no secret column"):
            self.assertIn(needle, CHECK_SQL, needle)


if __name__ == "__main__":
    unittest.main()
