"""Guards on the text of db/roles.sql, db/check_roles.sql and the account migration. They catch a careless edit: wildlife_demo
stays SELECT only without emails or hashes, only the two location functions read an exact position, the audit log
stays append-only, and roles.sql stays safe to run again."""

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ROLES_SQL = (ROOT / "db" / "roles.sql").read_text(encoding="utf-8")
MIGRATION = (ROOT / "db" / "migrations" / "005_accounts.sql").read_text(encoding="utf-8")
SCHEMA = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")
CHECK_SQL = (ROOT / "db" / "check_roles.sql").read_text(encoding="utf-8")


def statements(text):
    """The SQL statements of a psql script, without comments."""
    without_comments = "\n".join(re.sub(r"--.*$", "", line) for line in text.splitlines())
    return [s.strip() for s in without_comments.split(";") if s.strip()]


def about(role):
    return [s for s in statements(ROLES_SQL) if role in s]


class DemoRoleTest(unittest.TestCase):
    def test_the_role_is_created_only_if_missing_and_its_password_is_a_variable(self):
        create = [s for s in about("wildlife_demo") if "CREATE ROLE" in s]
        self.assertEqual(len(create), 1)
        self.assertIn("NOT EXISTS", create[0])
        self.assertIn(":'demo_password'", ROLES_SQL)
        alter = [s for s in about("wildlife_demo") if "ALTER ROLE wildlife_demo WITH" in s]
        self.assertEqual(len(alter), 1)
        for word in ("NOSUPERUSER", "NOCREATEDB", "NOCREATEROLE", "NOREPLICATION", "NOBYPASSRLS", "LOGIN"):
            self.assertIn(word, alter[0])

    def test_everything_is_revoked_before_anything_is_granted(self):
        stmts = statements(ROLES_SQL)
        first_grant = min(i for i, s in enumerate(stmts) if s.startswith("GRANT") and "wildlife_demo" in s)
        for kind in ("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM", "REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM",
                     "REVOKE ALL ON SCHEMA public FROM"):
            positions = [i for i, s in enumerate(stmts) if s.startswith(kind) and "wildlife_demo" in s]
            self.assertTrue(positions, kind)
            self.assertLess(positions[0], first_grant, kind)

    def test_the_only_table_privilege_is_select(self):
        grants = [" ".join(s.split()) for s in about("wildlife_demo") if s.startswith("GRANT")]
        table_grants = [g for g in grants if "CONNECT" not in g and "USAGE" not in g]
        self.assertEqual(table_grants, [
            "GRANT SELECT ON scans, alerts, species, scan_corrections TO wildlife_demo",
            "GRANT SELECT (id, role, display_name, organisation_type, status, created_at, approved_at) ON users TO wildlife_demo",
            "GRANT SELECT (id, time, actor_user_id, action, target) ON audit_log TO wildlife_demo"])

    def test_no_write_right_no_email_and_no_password_hash_for_the_demo_role(self):
        for s in about("wildlife_demo"):
            if s.startswith("GRANT"):
                for word in ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER", "ALL PRIVILEGES",
                             "email", "password_hash", "detail", "model_versions", "public_scans", "EXECUTE"):
                    self.assertNotIn(word, s, s)

    def test_connection_and_schema_access_is_granted_to_all_four_roles(self):
        text = ROLES_SQL
        self.assertIn("GRANT CONNECT ON DATABASE %I TO wildlife_app, wildlife_contact, wildlife_admin, wildlife_demo", text)
        self.assertIn("GRANT USAGE ON SCHEMA public TO wildlife_app, wildlife_contact, wildlife_admin, wildlife_demo", text)

    def test_the_demo_role_is_read_only_by_default(self):
        self.assertTrue(any("ALTER ROLE wildlife_demo SET default_transaction_read_only = on" in s for s in statements(ROLES_SQL)))

    def test_future_tables_are_not_handed_out(self):
        defaults = [s for s in statements(ROLES_SQL) if s.startswith("ALTER DEFAULT PRIVILEGES")]
        self.assertTrue(defaults)
        for s in defaults:
            self.assertIn("wildlife_demo", s)

    def test_the_public_role_still_cannot_read_exact_locations(self):
        select_on_scans = [" ".join(s.split()) for s in about("wildlife_app") if s.startswith("GRANT SELECT") and "ON scans" in s]
        self.assertEqual(len(select_on_scans), 1)
        self.assertNotIn("exact_geom", select_on_scans[0])
        self.assertNotIn("GRANT SELECT ON scans", " ".join(" ".join(s.split()) for s in about("wildlife_app")))

    def test_the_password_variables_are_documented_in_the_header(self):
        self.assertIn("-v app_password=... -v contact_password=... -v demo_password=... -v admin_password=...", ROLES_SQL)


def grants_of(role):
    return [" ".join(s.split()) for s in about(role) if s.startswith("GRANT")]


class AdminRoleTest(unittest.TestCase):
    def test_the_role_is_made_like_the_others(self):
        create = [s for s in about("wildlife_admin") if "CREATE ROLE" in s]
        self.assertEqual(len(create), 1)
        self.assertIn("NOT EXISTS", create[0])
        self.assertIn(":'admin_password'", ROLES_SQL)
        alter = [s for s in about("wildlife_admin") if "ALTER ROLE wildlife_admin WITH" in s]
        self.assertEqual(len(alter), 1)
        for word in ("NOSUPERUSER", "NOCREATEDB", "NOCREATEROLE", "NOREPLICATION", "NOBYPASSRLS", "LOGIN"):
            self.assertIn(word, alter[0])

    def test_it_never_gets_the_password_hash_to_read_or_a_delete_or_an_exact_position(self):
        for g in grants_of("wildlife_admin"):
            self.assertNotIn("DELETE", g)
            self.assertNotIn("TRUNCATE", g)
            if g.startswith("GRANT SELECT"):
                self.assertNotIn("password_hash", g)
                self.assertNotIn("exact_geom", g)
                self.assertNotIn("photo_path", g)
        select_scans = [g for g in grants_of("wildlife_admin") if g.startswith("GRANT SELECT") and "ON scans" in g]
        self.assertEqual(len(select_scans), 1)

    def test_it_may_only_replace_a_password_and_change_the_account_state(self):
        update = [g for g in grants_of("wildlife_admin") if g.startswith("GRANT UPDATE") and "ON users" in g]
        self.assertEqual(update, ["GRANT UPDATE (status, approved_by, approved_at, password_hash, must_change_password, "
                                  "failed_login_count, locked_until) ON users TO wildlife_admin;"[:-1]])
        self.assertFalse([g for g in grants_of("wildlife_admin") if g.startswith("GRANT INSERT") and "ON users" in g])

    def test_the_audit_log_can_only_be_added_to(self):
        for role in ("wildlife_app", "wildlife_contact", "wildlife_admin", "wildlife_demo"):
            for g in grants_of(role):
                if "ON audit_log" in g:
                    self.assertRegex(g, r"^GRANT (SELECT|INSERT)\b", g)
                    self.assertNotIn("UPDATE", g)
                    self.assertNotIn("DELETE", g)
        self.assertFalse([g for g in grants_of("wildlife_app") if "audit_log" in g])

    def test_only_the_right_login_may_run_each_location_function(self):
        mine = "view_my_alert_locations(integer)"
        admin = "admin_view_locations(integer, bigint[])"
        executes = [g for r in ("wildlife_app", "wildlife_contact", "wildlife_admin", "wildlife_demo")
                    for g in grants_of(r) if g.startswith("GRANT EXECUTE")]
        role = "admin_set_role(integer, integer, text, text)"                  # added by migration 007, for the admin login only
        grant = "admin_set_admin(integer, integer, boolean)"                   # added by migration 008, for the admin login only
        self.assertEqual(sorted(executes), sorted([f"GRANT EXECUTE ON FUNCTION {mine} TO wildlife_contact",
                                                   f"GRANT EXECUTE ON FUNCTION {admin} TO wildlife_admin",
                                                   f"GRANT EXECUTE ON FUNCTION {role} TO wildlife_admin",
                                                   f"GRANT EXECUTE ON FUNCTION {grant} TO wildlife_admin"]))

    def test_the_contact_login_cannot_read_an_exact_position_or_change_who_it_is(self):
        for g in grants_of("wildlife_contact"):
            if g.startswith("GRANT SELECT") and "ON scans" in g:
                self.assertNotIn("exact_geom", g)
                self.assertNotIn("photo_path", g)
            if g.startswith("GRANT UPDATE") and "ON users" in g:
                for word in ("role", "status", "email", "approved"):
                    self.assertNotIn(word, g)


class MigrationTest(unittest.TestCase):
    def test_the_users_table_has_the_agreed_columns_and_checks(self):
        users = MIGRATION.split("CREATE TABLE users (")[1].split(");")[0]
        for col in ("email", "password_hash", "role", "display_name", "organisation_type", "status", "approved_by",
                    "approved_at", "created_at", "failed_login_count", "locked_until", "must_change_password"):
            self.assertRegex(users, r"\b" + col + r"\b")
        self.assertIn("'hiker', 'contact', 'admin'", users)
        self.assertIn("'pending', 'approved', 'rejected', 'deactivated'", users)
        self.assertIn("email = lower(email)", users)
        self.assertIn("(role = 'contact') = (organisation_type IS NOT NULL)", users)

    def test_only_the_owner_can_make_an_admin_or_an_approved_contact(self):
        guard = MIGRATION.split("CREATE FUNCTION users_insert_guard()")[1].split("END $$;")[0]
        self.assertIn("pg_get_userbyid(relowner)", guard)
        self.assertIn("NEW.role = 'contact' THEN\n            NEW.status := 'pending'", guard)
        self.assertIn("NEW.role = 'hiker' THEN\n            NEW.status := 'approved'", guard)
        self.assertIn("RAISE EXCEPTION", guard)
        self.assertIn("BEFORE INSERT ON users", MIGRATION)

    def test_nothing_is_dropped_and_the_old_contacts_are_kept(self):
        for word in ("DROP TABLE", "DROP COLUMN", "DELETE FROM", "TRUNCATE"):
            self.assertNotIn(word, MIGRATION)
        self.assertIn("RENAME TO stakeholders_old", MIGRATION)
        self.assertIn("CASE status WHEN 'verified' THEN 'approved' WHEN 'pending' THEN 'pending' ELSE 'deactivated' END", MIGRATION)

    def test_the_location_functions_log_every_call_and_are_not_public(self):
        for name in ("view_my_alert_locations", "admin_view_locations"):
            body = MIGRATION.split(f"CREATE FUNCTION {name}")[1].split("END $$;")[0]
            self.assertIn("SECURITY DEFINER", body)
            self.assertIn("SET search_path", body)
            self.assertIn("INSERT INTO audit_log", body)
            self.assertIn("'view_exact_locations'", body)
            self.assertIn("exact_geom", body)
        self.assertIn("FROM alerts a", MIGRATION.split("CREATE FUNCTION view_my_alert_locations")[1])
        self.assertIn("EXISTS (SELECT 1 FROM alerts a", MIGRATION.split("CREATE FUNCTION admin_view_locations")[1])
        self.assertIn("role = 'admin' AND status = 'approved'", MIGRATION)
        self.assertIn("REVOKE ALL ON FUNCTION view_my_alert_locations(integer) FROM PUBLIC", MIGRATION)
        self.assertIn("REVOKE ALL ON FUNCTION admin_view_locations(integer, bigint[]) FROM PUBLIC", MIGRATION)

    def test_the_schema_file_is_the_end_state(self):
        for word in ("CREATE TABLE users (", "CREATE TABLE audit_log (", "CREATE TABLE scan_corrections (",
                     "user_id         integer REFERENCES users (id)", "UNIQUE (scan_id, user_id)",
                     "CREATE FUNCTION view_my_alert_locations", "CREATE FUNCTION admin_view_locations"):
            self.assertIn(word, SCHEMA)
        self.assertNotIn("CREATE TABLE stakeholders", SCHEMA)
        self.assertLess(SCHEMA.index("CREATE TABLE users ("), SCHEMA.index("CREATE TABLE scans ("))


class SpeciesDietTest(unittest.TestCase):
    def test_the_diet_column_is_public_text_in_the_schema_the_grant_the_check_and_the_migration(self):
        diet_migration = (ROOT / "db" / "migrations" / "006_species_diet.sql").read_text(encoding="utf-8")
        self.assertIn("ALTER TABLE species ADD COLUMN diet text", diet_migration)
        self.assertRegex(SCHEMA, r"diet\s+text")
        grant = [s for s in about("wildlife_app") if s.startswith("GRANT SELECT (") and "ON species" in s]
        self.assertEqual(len(grant), 1)
        self.assertIn("diet", grant[0])
        self.assertIn("'species', 'diet', 'SELECT'", CHECK_SQL)


class CheckScriptTest(unittest.TestCase):
    def test_it_checks_what_the_demo_role_can_and_cannot_do(self):
        self.assertIn("DEMO ROLE (wildlife_demo)", CHECK_SQL)
        demo_part = CHECK_SQL.split("DEMO ROLE (wildlife_demo)")[1].split("\\echo")[0]
        for needle in ("exact_geom", "'SELECT'", "INSERT", "UPDATE", "DELETE", "password_hash", "alerts",
                       "species", "expect t", "expect f"):
            self.assertIn(needle, demo_part, needle)

    def test_it_checks_the_account_and_admin_roles_and_the_functions(self):
        for heading in ("ACCOUNT ROLE (wildlife_contact)", "ADMIN ROLE (wildlife_admin)"):
            self.assertIn(heading, CHECK_SQL)
        self.assertIn("has_function_privilege('wildlife_contact', 'view_my_alert_locations(integer)'", CHECK_SQL)
        self.assertIn("has_function_privilege('wildlife_admin', 'admin_view_locations(integer, bigint[])'", CHECK_SQL)
        self.assertIn("SET ROLE wildlife_admin;\nSELECT password_hash FROM users LIMIT 1;", CHECK_SQL)

    def test_the_leftover_checks_include_the_demo_role(self):
        leftovers = CHECK_SQL.split("LEFTOVERS FROM EARLIER GRANTS")[1]
        self.assertEqual(leftovers.count("'wildlife_demo'"), 3)


if __name__ == "__main__":
    unittest.main()
