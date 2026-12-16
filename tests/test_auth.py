"""Tests for sign in, lockout, the session, CSRF and the rate limit. They run against FakeDb (tests/test_contacts.py), so
no database is used. Run from the project folder:   .\\.venv\\Scripts\\python.exe -m unittest tests.test_auth -v
"""

import io
import os
import sys
import unittest
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import auth, create_app  # noqa: E402
from tests.test_app import StubClassifier, jpeg_bytes  # noqa: E402
from tests.test_contacts import REGISTRATION, FakeDb, csrf, make_app, post_photo, register, sign_in  # noqa: E402

PW = REGISTRATION["password"]
EMAIL = REGISTRATION["email"].lower()


def app_with(**settings):
    db = FakeDb()
    app = create_app({"DATABASE_URL": None, "DATABASE_URL_CONTACT": None, **settings}, classifier=StubClassifier(),
                     db=db, contact_db=db)
    return app, app.test_client(), db


def make_contact(c, db, approve=True):
    register(c)
    if approve:
        db.verify(1)


class LoginTest(unittest.TestCase):
    def test_a_good_login_starts_a_session_and_is_logged(self):
        _, c, db = make_app()
        make_contact(c, db)
        r, _ = sign_in(c)
        self.assertEqual(r.status_code, 200)
        user = r.get_json()["user"]
        self.assertEqual((user["email"], user["verified"], user["role"]), (EMAIL, True, "contact"))
        self.assertNotIn("password", str(r.get_json()).lower().replace("must_change_password", ""))
        self.assertEqual(c.get("/api/auth/me").get_json()["user"]["email"], EMAIL)
        self.assertEqual([a["action"] for a in db.audit], ["login"])

    def test_the_email_is_not_case_sensitive(self):
        _, c, db = make_app()
        make_contact(c, db)
        self.assertEqual(sign_in(c, email="A.TAN@Example.org")[0].status_code, 200)

    def test_wrong_email_and_wrong_password_look_the_same(self):
        _, c, db = make_app()
        make_contact(c, db)
        wrong_pw, _ = sign_in(c, password="not the password")
        wrong_email, _ = sign_in(c, email="nobody@example.org")
        garbage, _ = sign_in(c, email="not an email")
        for r in (wrong_pw, wrong_email, garbage):
            self.assertEqual(r.status_code, 401)
        self.assertEqual(wrong_pw.get_json(), wrong_email.get_json())
        self.assertEqual(c.get("/api/auth/me").get_json()["user"], None)
        self.assertIn("login_failed", [a["action"] for a in db.audit])

    def test_five_wrong_passwords_lock_the_account_even_for_the_right_password(self):
        _, c, db = make_app()
        make_contact(c, db)
        codes = [sign_in(c, password="wrong password")[0].status_code for _ in range(5)]
        self.assertEqual(codes, [401] * 5)
        self.assertEqual([a["action"] for a in db.audit].count("login_lockout"), 1)
        self.assertEqual(sign_in(c)[0].status_code, 429)                           # the right password, but locked
        db.users[0]["locked"] = False                                              # the 15 minutes are over
        self.assertEqual(sign_in(c)[0].status_code, 200)
        self.assertEqual(db.users[0]["failed"], 0)

    def test_a_right_password_resets_the_count(self):
        _, c, db = make_app()
        make_contact(c, db)
        for _ in range(4):
            sign_in(c, password="wrong password")
        self.assertEqual(sign_in(c)[0].status_code, 200)
        for _ in range(4):
            sign_in(c, password="wrong password")
        self.assertEqual(sign_in(c)[0].status_code, 200)

    def test_an_account_with_no_password_cannot_sign_in(self):
        _, c, db = make_app()
        db.register_contact(None, "Old", "Trust", "vet", "old@example.org")
        self.assertEqual(sign_in(c, email="old@example.org", password="!")[0].status_code, 401)
        self.assertEqual(sign_in(c, email="old@example.org", password="")[0].status_code, 401)

    def test_rejected_and_deactivated_accounts_have_no_session(self):
        _, c, db = make_app()
        make_contact(c, db)
        for status in ("rejected", "deactivated"):
            db.users[0]["status"] = status
            r, _ = sign_in(c)
            self.assertEqual((r.status_code, r.get_json()["code"]), (403, "inactive"))
            self.assertIsNone(c.get("/api/auth/me").get_json()["user"])

    def test_a_pending_contact_can_sign_in_but_is_not_verified(self):
        _, c, db = make_app()
        make_contact(c, db, approve=False)
        r, _ = sign_in(c)
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.get_json()["user"]["verified"], r.get_json()["user"]["status"]), (False, "pending"))
        self.assertEqual(c.get("/api/contact/alerts").status_code, 403)

    def test_the_rate_limit_per_address(self):
        _, c, _ = app_with(RATE_LOGIN_PER_10_MIN=3)
        codes = [sign_in(c, email="x@example.org", password="wrong password")[0].status_code for _ in range(5)]
        self.assertEqual(codes, [401, 401, 401, 429, 429])
        _, c, _ = app_with(RATE_REGISTER_PER_HOUR=2)
        self.assertEqual([register(c, email=f"u{i}@example.org").status_code for i in range(4)], [202, 202, 429, 429])


class SessionTest(unittest.TestCase):
    def test_the_cookie_flags(self):
        _, c, db = make_app()
        make_contact(c, db)
        r, _ = sign_in(c)
        cookie = r.headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.assertNotIn("Secure", cookie)                                         # off by default for local use
        _, c, db = app_with(SESSION_COOKIE_SECURE=True)
        make_contact(c, db)
        self.assertIn("Secure", sign_in(c)[0].headers.get("Set-Cookie", ""))

    def test_logout_ends_the_session(self):
        _, c, db = make_app()
        make_contact(c, db)
        _, headers = sign_in(c)
        self.assertEqual(c.post("/api/auth/logout", headers=headers).status_code, 200)
        self.assertIsNone(c.get("/api/auth/me").get_json()["user"])
        self.assertEqual(c.get("/api/contact/alerts").status_code, 401)

    def test_an_idle_session_times_out(self):
        _, c, db = app_with(SESSION_IDLE_MINUTES=30)
        make_contact(c, db)
        sign_in(c)
        with c.session_transaction() as s:
            s["last"] -= 31 * 60
        self.assertIsNone(c.get("/api/auth/me").get_json()["user"])

    def test_a_long_session_times_out_even_if_it_is_used(self):
        _, c, db = app_with(SESSION_ABSOLUTE_HOURS=8)
        make_contact(c, db)
        sign_in(c)
        with c.session_transaction() as s:
            s["start"] -= 9 * 3600
        self.assertIsNone(c.get("/api/auth/me").get_json()["user"])

    def test_using_the_session_keeps_it_alive(self):
        _, c, db = app_with(SESSION_IDLE_MINUTES=30)
        make_contact(c, db)
        sign_in(c)
        with c.session_transaction() as s:
            s["last"] -= 20 * 60
        c.get("/api/auth/me")
        with c.session_transaction() as s:
            s["last"] -= 20 * 60                                                   # 20 minutes since the last request
        self.assertIsNotNone(c.get("/api/auth/me").get_json()["user"])

    def test_deactivating_an_account_ends_its_session_at_once(self):
        _, c, db = make_app()
        make_contact(c, db)
        sign_in(c)
        self.assertEqual(c.get("/api/contact/alerts").status_code, 200)
        db.users[0]["status"] = "deactivated"
        self.assertEqual(c.get("/api/contact/alerts").status_code, 401)
        self.assertIsNone(c.get("/api/auth/me").get_json()["user"])

    def test_an_approval_takes_effect_without_signing_in_again(self):
        _, c, db = make_app()
        make_contact(c, db, approve=False)
        sign_in(c)
        self.assertEqual(c.get("/api/contact/alerts").status_code, 403)
        db.verify(1)
        self.assertEqual(c.get("/api/contact/alerts").status_code, 200)

    def test_the_session_key_is_random_when_none_is_set(self):
        a, _, _ = app_with()
        b, _, _ = app_with()
        self.assertNotEqual(a.config["SECRET_KEY"], b.config["SECRET_KEY"])
        self.assertEqual(app_with(SECRET_KEY="fixed")[0].config["SECRET_KEY"], "fixed")


class CsrfTest(unittest.TestCase):
    def test_login_and_register_need_the_token(self):
        _, c, db = make_app()
        body = {"email": EMAIL, "password": PW}
        self.assertEqual(c.post("/api/auth/login", json=body).status_code, 403)
        csrf(c)
        self.assertEqual(c.post("/api/auth/login", json=body, headers={"X-CSRF-Token": "wrong"}).status_code, 403)
        self.assertEqual(c.post("/api/contacts/register", json=REGISTRATION).status_code, 403)
        self.assertEqual(db.users, [])

    def test_a_signed_in_session_needs_the_token_on_every_change(self):
        _, c, db = make_app()
        make_contact(c, db)
        post_ok, headers = sign_in(c)
        self.assertEqual(post_ok.status_code, 200)
        for url in ("/api/contact/alerts/1/acknowledge", "/api/auth/logout", "/api/auth/password"):
            self.assertEqual(c.post(url).status_code, 403, url)                                   # no header
            self.assertEqual(c.post(url, headers={"X-CSRF-Token": "x" * 32}).status_code, 403, url)  # wrong header
        self.assertEqual(c.post("/api/auth/logout", headers=headers).status_code, 200)

    def test_the_token_changes_at_sign_in(self):
        _, c, db = make_app()
        make_contact(c, db)
        before = csrf(c)
        _, headers = sign_in(c)
        self.assertNotEqual(before, headers["X-CSRF-Token"])
        self.assertEqual(c.get("/api/auth/me").get_json()["csrf"], headers["X-CSRF-Token"])
        c.post("/api/auth/logout", headers=headers)
        self.assertNotEqual(c.get("/api/auth/me").get_json()["csrf"], headers["X-CSRF-Token"])

    def test_scanning_without_an_account_is_unchanged_and_a_signed_in_scan_needs_the_token(self):
        _, c, db = make_app()
        self.assertEqual(post_photo(c).status_code, 200)                           # no session at all
        make_contact(c, db)
        _, headers = sign_in(c)
        self.assertEqual(post_photo(c).status_code, 403)
        sent = c.post("/api/predict", headers=headers, data={"image": (io.BytesIO(jpeg_bytes()), "p.jpg")},
                      content_type="multipart/form-data")
        self.assertEqual(sent.status_code, 200)


class EmailTest(unittest.TestCase):
    GOOD = ("a@b.co", "Name.Surname+tag@Mail.Example.org", "x_1@sub-domain.example.com", "7up@x.io", "  a@b.co ")
    BAD = ("", "a@b", "a@b.c", "a@b.c1", "a@b.12", "@b.co", ".a@b.co", "_a@b.co", "-a@b.co", "a b@c.co", "a@-b.co",
           "a@b-.co", "a@b..co", "a@.co", "a@b.co.", "a@@b.co", "a@b_c.co", "ab.co", "a@b.co\nx", "a@b.co\x00",
           "x" * 65 + "@b.co", "a@" + "b" * 250 + ".co", None, 5)

    def test_good_addresses_are_accepted_and_lowercased(self):
        for email in self.GOOD:
            self.assertEqual(auth.clean_email(email), email.strip().lower())

    def test_bad_addresses_are_refused(self):
        for email in self.BAD:
            with self.assertRaises(auth.InputError, msg=repr(email)):
                auth.clean_email(email)

    def test_registration_and_login_use_the_same_rule(self):
        _, c, db = make_app()
        for email in ("a@b", "a@b.c", "no at sign.org", "a@b.c1"):
            self.assertEqual(register(c, email=email).status_code, 400, email)
        self.assertEqual(db.users, [])
        self.assertEqual(register(c, email="ok.name@example.org").status_code, 202)
        self.assertEqual(sign_in(c, email="a@b")[0].status_code, 401)                 # refused like a wrong password

    def test_the_page_checks_the_same_rule(self):
        js = (ROOT / "app" / "static" / "js" / "api.js").read_text(encoding="utf-8")
        pattern = js.split("const EMAIL = /")[1].split("/;")[0]
        self.assertEqual(pattern, auth.EMAIL_RE.pattern)


class PasswordTest(unittest.TestCase):
    def test_hashing(self):
        h = auth.hash_password("a long password")
        self.assertNotIn("a long password", h)
        self.assertTrue(auth.check_password(h, "a long password"))
        self.assertFalse(auth.check_password(h, "another one"))
        self.assertFalse(auth.check_password("!", "!"))
        self.assertFalse(auth.check_password("", ""))
        self.assertFalse(auth.check_password("not a hash", "x"))
        self.assertNotEqual(auth.hash_password("same"), auth.hash_password("same"))      # salted

    def test_the_rules(self):
        for bad in ("short", "x" * 201, None, 12345678901):
            with self.assertRaises(auth.InputError):
                auth.clean_password(bad)
        self.assertEqual(auth.clean_password("0123456789"), "0123456789")
        self.assertEqual(auth.clean_email("  A@B.org "), "a@b.org")

    def test_a_temporary_password_must_be_changed_before_anything_else(self):
        _, c, db = make_app()
        make_contact(c, db)
        db.users[0].update(password_hash=auth.hash_password("temporary password"), must_change_password=True)
        r, headers = sign_in(c, password="temporary password")
        self.assertEqual((r.status_code, r.get_json()["user"]["must_change_password"]), (200, True))
        self.assertEqual(c.get("/api/contact/alerts").status_code, 403)
        for bad in ({"current_password": "wrong", "new_password": "a new long password"},
                    {"current_password": "temporary password", "new_password": "short"},
                    {"current_password": "temporary password", "new_password": "temporary password"}):
            self.assertIn(c.post("/api/auth/password", json=bad, headers=headers).status_code, (400, 403))
        self.assertTrue(db.users[0]["must_change_password"])
        ok = c.post("/api/auth/password", json={"current_password": "temporary password",
                                                "new_password": "a new long password"}, headers=headers)
        self.assertEqual(ok.status_code, 200)
        self.assertFalse(db.users[0]["must_change_password"])
        self.assertEqual(c.get("/api/contact/alerts").status_code, 200)
        self.assertIn("password_changed", [a["action"] for a in db.audit])
        c.post("/api/auth/logout", headers=headers)
        self.assertEqual(sign_in(c, password="temporary password")[0].status_code, 401)
        self.assertEqual(sign_in(c, password="a new long password")[0].status_code, 200)

    def test_changing_the_password_needs_a_session(self):
        _, c, _ = make_app()
        self.assertEqual(c.post("/api/auth/password", json={}, headers={"X-CSRF-Token": csrf(c)}).status_code, 401)


if __name__ == "__main__":
    unittest.main()
