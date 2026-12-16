"""Making an admin and removing the admin role (POST /api/admin/users/<id>/admin) and migration 008. The databases are
stand-ins, so no SQL runs here: FakeGrantDb copies the rules of admin_set_admin and the SQL files are checked as text."""

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.test_admin import ADMIN_EMAIL, ADMIN_PW, add_admin  # noqa: E402
from tests.test_reviewer import FakeReviewerDb, add_user, signed_in  # noqa: E402


class FakeGrantDb(FakeReviewerDb):
    """FakeReviewerDb plus set_admin, which follows admin_set_admin in db/migrations/008_admin_grant.sql."""

    def set_admin(self, conn, admin_id, user_id, make_admin):
        actor, u = self.users[admin_id - 1], self.users[user_id - 1]
        if actor["role"] != "admin" or actor["status"] != "approved":
            raise RuntimeError("not an active admin")
        if admin_id == user_id:
            raise RuntimeError("an admin cannot change their own role")
        old = u["role"]
        if make_admin:
            if old == "admin" or u["status"] != "approved":
                raise RuntimeError("only an approved account that is not an admin can be promoted")
            u.update(role="admin", organisation_type=None)
            self.add_audit(conn, admin_id, "grant_admin", f"user {user_id}", f"{old} -> admin")
            return {"old_role": old, "role": "admin"}
        others = [x for x in self.users if x["role"] == "admin" and x["status"] == "approved" and x["id"] != user_id]
        if old != "admin" or not others:
            raise RuntimeError("not an admin, or the last one")
        u.update(role="hiker", organisation_type=None)
        self.add_audit(conn, admin_id, "revoke_admin", f"user {user_id}", "admin -> hiker")
        return {"old_role": "admin", "role": "hiker"}


def make():
    from app import create_app
    from tests.test_app import SPECIES, StubClassifier
    db = FakeGrantDb(species={SPECIES: {"id": 1, "common_name": "Bornean orangutan", "iucn_status": "CR"}})
    app = create_app({"DATABASE_URL": None, "DATABASE_URL_CONTACT": None}, classifier=StubClassifier(),
                     db=db, contact_db=db, admin_db=db)
    return app, db


class GrantRouteTest(unittest.TestCase):
    def setUp(self):
        self.app, self.db = make()
        self.admin = add_admin(self.db)
        self.c, self.headers = signed_in(self.app, ADMIN_EMAIL, ADMIN_PW)

    def post(self, user_id, **body):
        return self.c.post(f"/api/admin/users/{user_id}/admin", json=body, headers=self.headers)

    def actions(self):
        return [a["action"] for a in self.db.audit if a["action"] in ("grant_admin", "revoke_admin")]

    # who may call it

    def test_a_reviewer_a_contact_and_a_visitor_get_403_and_nothing_changes(self):
        target = add_user(self.db, "hiker", "target@example.org")
        add_user(self.db, "reviewer", "rev@example.org")
        add_user(self.db, "contact", "con@example.org", org="ngo")
        add_user(self.db, "hiker", "vis@example.org")
        for email in ("rev@example.org", "con@example.org", "vis@example.org"):
            c, headers = signed_in(self.app, email)
            r = c.post(f"/api/admin/users/{target}/admin", json={"make_admin": True, "confirm_email": "target@example.org"},
                       headers=headers)
            self.assertEqual(r.status_code, 403, email)
        self.assertEqual(self.db.users[target - 1]["role"], "hiker")
        self.assertEqual(self.actions(), [])

    def test_nobody_signed_in_gets_401(self):
        target = add_user(self.db, "hiker", "target@example.org")
        r = self.app.test_client().post(f"/api/admin/users/{target}/admin",
                                        json={"make_admin": True, "confirm_email": "target@example.org"})
        self.assertEqual(r.status_code, 401)

    # promote

    def test_an_approved_account_becomes_an_admin_and_the_audit_row_says_who_and_whom(self):
        target = add_user(self.db, "reviewer", "target@example.org", org="ngo")
        r = self.post(target, make_admin=True, confirm_email="target@example.org")
        self.assertEqual((r.status_code, r.get_json()), (200, {"old_role": "reviewer", "role": "admin"}))
        self.assertEqual((self.db.users[target - 1]["role"], self.db.users[target - 1]["organisation_type"]), ("admin", None))
        last = self.db.audit[-1]
        self.assertEqual((last["actor"], last["action"], last["target"], last["detail"]),
                         (self.admin, "grant_admin", f"user {target}", "reviewer -> admin"))

    def test_promote_needs_an_approved_account(self):
        for status in ("pending", "rejected", "deactivated"):
            n = add_user(self.db, "hiker", f"{status}@example.org", status=status)
            r = self.post(n, make_admin=True, confirm_email=f"{status}@example.org")
            self.assertEqual(r.status_code, 409, status)
            self.assertEqual(self.db.users[n - 1]["role"], "hiker")
        self.assertEqual(self.actions(), [])

    def test_an_admin_cannot_be_promoted_again(self):
        other = add_user(self.db, "admin", "second@example.org")
        self.assertEqual(self.post(other, make_admin=True, confirm_email="second@example.org").status_code, 409)

    # the typed email

    def test_a_wrong_email_is_refused_and_nothing_changes(self):
        target = add_user(self.db, "hiker", "target@example.org")
        for typed in ("", "other@example.org", "target@example.or", "target@example.org.x"):
            self.assertEqual(self.post(target, make_admin=True, confirm_email=typed).status_code, 400, typed)
        self.assertEqual(self.db.users[target - 1]["role"], "hiker")
        self.assertEqual(self.actions(), [])

    def test_spaces_and_capitals_in_the_typed_email_do_not_count(self):
        target = add_user(self.db, "hiker", "target@example.org")
        self.assertEqual(self.post(target, make_admin=True, confirm_email="  Target@Example.ORG ").status_code, 200)

    def test_a_missing_or_wrong_typed_field_is_a_400(self):
        target = add_user(self.db, "hiker", "target@example.org")
        self.assertEqual(self.post(target, make_admin=True).status_code, 400)
        self.assertEqual(self.post(target, make_admin="yes", confirm_email="target@example.org").status_code, 400)
        self.assertEqual(self.post(target, confirm_email="target@example.org").status_code, 400)
        self.assertEqual(self.post(target, make_admin=True, confirm_email=5).status_code, 400)
        self.assertEqual(self.post(999, make_admin=True, confirm_email="x@example.org").status_code, 404)

    # demote

    def test_another_admin_is_turned_into_a_visitor_with_an_audit_row(self):
        other = add_user(self.db, "admin", "second@example.org")
        r = self.post(other, make_admin=False, confirm_email="second@example.org")
        self.assertEqual((r.status_code, r.get_json()), (200, {"old_role": "admin", "role": "hiker"}))
        self.assertEqual((self.db.users[other - 1]["role"], self.db.users[other - 1]["organisation_type"]), ("hiker", None))
        last = self.db.audit[-1]
        self.assertEqual((last["actor"], last["action"], last["target"], last["detail"]),
                         (self.admin, "revoke_admin", f"user {other}", "admin -> hiker"))

    def test_you_cannot_demote_yourself_so_the_only_admin_stays(self):
        # the caller is always an approved admin other than the target, so one approved admin always remains; the
        # function checks that again (others < 1), which the SQL text test below looks for
        r = self.post(self.admin, make_admin=False, confirm_email=ADMIN_EMAIL)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.db.users[self.admin - 1]["role"], "admin")
        self.assertEqual(self.post(self.admin, make_admin=True, confirm_email=ADMIN_EMAIL).status_code, 403)
        self.assertEqual(self.actions(), [])

    def test_a_non_admin_cannot_be_demoted(self):
        target = add_user(self.db, "reviewer", "target@example.org")
        self.assertEqual(self.post(target, make_admin=False, confirm_email="target@example.org").status_code, 409)

    def test_a_demoted_admin_gets_403_on_the_next_request(self):
        other = add_user(self.db, "admin", "second@example.org")
        second, _ = signed_in(self.app, "second@example.org")
        self.assertEqual(second.get("/api/admin/users").status_code, 200)
        self.assertEqual(self.post(other, make_admin=False, confirm_email="second@example.org").status_code, 200)
        for url in ("/api/admin/users", "/api/admin/scans", "/api/admin/alerts", "/api/admin/audit"):
            self.assertEqual(second.get(url).status_code, 403, url)

    def test_a_promoted_account_gets_in_on_its_next_request(self):
        target = add_user(self.db, "hiker", "target@example.org")
        new, _ = signed_in(self.app, "target@example.org")
        self.assertEqual(new.get("/api/admin/users").status_code, 403)
        self.assertEqual(self.post(target, make_admin=True, confirm_email="target@example.org").status_code, 200)
        self.assertEqual(new.get("/api/admin/users").status_code, 200)

    def test_the_old_role_route_still_refuses_admins_and_the_admin_role(self):
        other = add_user(self.db, "admin", "second@example.org")
        target = add_user(self.db, "hiker", "target@example.org")
        self.assertEqual(self.c.post(f"/api/admin/users/{other}/role", json={"role": "hiker"}, headers=self.headers).status_code, 403)
        self.assertEqual(self.c.post(f"/api/admin/users/{target}/role", json={"role": "admin"}, headers=self.headers).status_code, 400)


def code(text):
    return " ".join(re.sub(r"--.*$", "", text, flags=re.M).split())


def function_text(text):
    body = code(text)
    at = body.index("CREATE FUNCTION admin_set_admin")
    return body[at:body.index("END $$;", at) + len("END $$;")]


SCHEMA = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")
UP = (ROOT / "db" / "migrations" / "008_admin_grant.sql").read_text(encoding="utf-8")
DOWN = (ROOT / "db" / "migrations" / "008_admin_grant_down.sql").read_text(encoding="utf-8")
ROLES_SQL = (ROOT / "db" / "roles.sql").read_text(encoding="utf-8")
CHECK_SQL = (ROOT / "db" / "check_roles.sql").read_text(encoding="utf-8")
SIGNATURE = "admin_set_admin(integer, integer, boolean)"


class GrantSqlTest(unittest.TestCase):
    def test_the_function_is_the_same_in_the_migration_and_in_schema_sql(self):
        self.assertEqual(function_text(UP), function_text(SCHEMA))
        self.assertIn(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC;", code(UP))
        self.assertIn(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC;", code(SCHEMA))

    def test_the_function_runs_as_owner_with_a_pinned_search_path(self):
        body = function_text(UP)
        self.assertIn("SECURITY DEFINER SET search_path = public, pg_temp", body)

    def test_the_function_checks_the_caller_the_target_and_the_last_admin(self):
        body = function_text(UP)
        for needle in ("id = p_actor AND role = 'admin' AND status = 'approved'", "IF p_actor = p_user",
                       "t.status <> 'approved'", "role = 'admin', organisation_type = NULL",
                       "role = 'hiker', organisation_type = NULL", "id <> p_user", "others < 1",
                       "'grant_admin'", "'revoke_admin'", "INSERT INTO audit_log"):
            self.assertIn(needle, body, needle)

    def test_the_function_does_not_change_admin_set_role(self):
        self.assertNotIn("admin_set_role", code(UP))
        self.assertNotIn("DROP", code(UP))

    def test_only_the_admin_login_may_run_it(self):
        grants = [g.strip() for g in code(ROLES_SQL).split(";") if SIGNATURE in g and "GRANT EXECUTE" in g]
        self.assertEqual(grants, [f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO wildlife_admin"])
        self.assertIn(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM wildlife_app, wildlife_contact, wildlife_admin, wildlife_demo;",
                      code(ROLES_SQL))

    def test_wildlife_admin_still_has_no_update_on_role(self):
        for statement in code(ROLES_SQL).split(";"):
            if "GRANT UPDATE" in statement and "wildlife_admin" in statement and " users " in statement + " ":
                self.assertNotRegex(statement, r"\brole\b")
        self.assertIn("'change role, email or name', has_column_privilege('wildlife_admin', 'users', 'role', 'UPDATE')", code(CHECK_SQL))

    def test_check_roles_has_a_row_for_every_login(self):
        check = code(CHECK_SQL)
        for login, expect in (("wildlife_app", "f"), ("wildlife_contact", "f"), ("wildlife_demo", "f"), ("wildlife_admin", "t")):
            self.assertIn(f"has_function_privilege('{login}', '{SIGNATURE}', 'EXECUTE')", check, login)
        self.assertIn(f"has_function_privilege('wildlife_admin', '{SIGNATURE}', 'EXECUTE'), 'expect t'", check)

    def test_the_header_has_the_backup_and_the_run_command(self):
        self.assertIn("pg_dump.exe", UP)
        self.assertIn("wildlife_before_008.dump", UP)
        self.assertIn("ON_ERROR_STOP=1 -f db/migrations/008_admin_grant.sql", UP)
        self.assertTrue(code(UP).startswith("BEGIN;") and code(UP).endswith("COMMIT;"))

    def test_the_down_file_only_drops_the_function(self):
        self.assertEqual(code(DOWN), f"BEGIN; DROP FUNCTION {SIGNATURE}; COMMIT;")


class GrantPageTest(unittest.TestCase):
    def test_the_accounts_tab_has_both_buttons_and_the_typed_email_box(self):
        script = (ROOT / "app" / "static" / "admin.js").read_text(encoding="utf-8")
        for needle in ('"Make admin"', '"Remove admin"', 'base + "admin"', "make_admin: makeAdmin", "confirm_email: typed.value",
                       "go.disabled = true;", "u.id !== myId"):
            self.assertIn(needle, script, needle)
        self.assertIn("toLowerCase() !== u.email.toLowerCase()", script)

    def test_the_checkbox_is_styled_in_the_theme(self):
        css = (ROOT / "app" / "static" / "admin.css").read_text(encoding="utf-8")
        self.assertIn('input[type="checkbox"] { appearance: none;', css)
        self.assertIn('input[type="checkbox"]:checked { background: var(--accent);', css)
        self.assertIn(".field.check", css)
        script = (ROOT / "app" / "static" / "reviewer.js").read_text(encoding="utf-8")
        self.assertIn('alertedField.classList.add("check")', script)


if __name__ == "__main__":
    unittest.main()
