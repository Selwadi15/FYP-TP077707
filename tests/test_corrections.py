"""Tests for "This is wrong" (app/corrections.py) and the species count (GET /api/me/species, js/found.js)."""

import io
import os
import re
import sys
import unittest
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from tests.test_app import SPECIES, StubClassifier, jpeg_bytes  # noqa: E402
from tests.test_contacts import FakeDb, post_photo, register, sign_in  # noqa: E402

OTHER = "Bos gaurus"
TABLE = {SPECIES: {"id": 1, "common_name": "Bornean orangutan", "iucn_status": "CR"},
         OTHER: {"id": 2, "common_name": "Gaur", "iucn_status": "VU"}}
JS = ROOT / "app" / "static" / "js"


def setup(**settings):
    db = FakeDb(species=TABLE)
    app = create_app({"DATABASE_URL": None, "DATABASE_URL_CONTACT": None, **settings}, classifier=StubClassifier(),
                     db=db, contact_db=db)
    return app, app.test_client(), db


def scan(client):
    return post_photo(client).get_json()


def scan_as(client, headers):
    """A scan made while signed in (the session needs the CSRF header)."""
    return client.post("/api/predict", headers=headers, content_type="multipart/form-data",
                       data={"image": (io.BytesIO(jpeg_bytes()), "p.jpg")})


def correct(client, scan_body, species=OTHER, token=None, headers=None):
    return client.post(f"/api/scans/{scan_body['scan_id']}/correction", headers=headers or {},
                       json={"species": species, "token": scan_body["correction_token"] if token is None else token})


class CorrectionTest(unittest.TestCase):
    def test_the_answer_carries_a_token_only_when_the_scan_was_saved(self):
        _, c, _ = setup()
        body = scan(c)
        self.assertEqual(len(body["correction_token"]), 32)
        db = FakeDb(enabled=False)
        app = create_app({"DATABASE_URL": None, "DATABASE_URL_CONTACT": None}, classifier=StubClassifier(), db=db, contact_db=db)
        self.assertNotIn("correction_token", post_photo(app.test_client()).get_json())

    def test_a_suggestion_is_stored_with_the_scan_and_changes_nothing_else(self):
        _, c, db = setup()
        body = scan(c)
        r = correct(c, body)
        self.assertEqual((r.status_code, r.get_json()), (201, {"status": "saved"}))
        self.assertEqual(db.corrections, [{"scan_id": body["scan_id"], "user_id": None, "species_id": 2}])
        self.assertEqual((db.scans[0]["species_id"], db.scans[0]["status"]), (1, "confirmed"))
        self.assertEqual(db.alerts, [])

    def test_only_the_person_with_the_token_can_correct(self):
        _, c, db = setup()
        first, second = scan(c), scan(c)
        for token in ("", "x" * 32, second["correction_token"], None):
            r = c.post(f"/api/scans/{first['scan_id']}/correction", json={"species": OTHER, "token": token})
            self.assertEqual(r.status_code, 403, token)
        self.assertEqual(c.post(f"/api/scans/{first['scan_id']}/correction", json={"species": OTHER}).status_code, 403)
        self.assertEqual(c.post(f"/api/scans/{first['scan_id']}/correction", data="nope").status_code, 403)
        self.assertEqual(db.corrections, [])

    def test_a_token_does_not_work_on_another_server_key(self):
        a, ca, _ = setup(SECRET_KEY="one")
        b, cb, _ = setup(SECRET_KEY="two")
        body = scan(ca)
        self.assertEqual(correct(cb, body).status_code, 403)

    def test_the_species_must_be_known_and_different(self):
        _, c, db = setup()
        body = scan(c)
        self.assertEqual(correct(c, body, species="Panthera nobody").status_code, 400)
        self.assertEqual(correct(c, body, species="").status_code, 400)
        self.assertEqual(correct(c, body, species=5).status_code, 400)
        same = correct(c, body, species=SPECIES)
        self.assertEqual((same.status_code, same.get_json()["code"]), (400, "same"))
        self.assertEqual(db.corrections, [])

    def test_an_unknown_scan_is_404(self):
        app, c, _ = setup()
        with app.app_context():
            from app.corrections import token_for
            token = token_for(99)
        self.assertEqual(c.post("/api/scans/99/correction", json={"species": OTHER, "token": token}).status_code, 404)

    def test_a_scan_older_than_a_day_cannot_be_corrected(self):
        _, c, db = setup()
        body = scan(c)
        db.age_scans(23 * 60 + 59)
        self.assertEqual(correct(c, body).status_code, 201)
        db.age_scans(2)
        r = correct(c, body)
        self.assertEqual((r.status_code, r.get_json()["code"]), (409, "too_old"))
        self.assertEqual(len(db.corrections), 1)

    def test_a_scan_takes_three_suggestions_and_each_scan_has_its_own_count(self):
        _, c, db = setup()
        a, b = scan(c), scan(c)
        self.assertEqual([correct(c, a).status_code for _ in range(4)], [201, 201, 201, 409])
        self.assertEqual(correct(c, a).get_json()["code"], "limit")
        self.assertEqual(correct(c, b).status_code, 201)
        self.assertEqual(len(db.corrections), 4)

    def test_the_limits_are_settings(self):
        _, c, db = setup(CORRECTION_MAX_PER_SCAN=1, CORRECTION_MAX_AGE_HOURS=1)
        body = scan(c)
        self.assertEqual([correct(c, body).status_code for _ in range(2)], [201, 409])
        other = scan(c)
        db.age_scans(61)
        self.assertEqual(correct(c, other).get_json()["code"], "too_old")

    def test_the_rate_limit_per_address(self):
        _, c, db = setup(RATE_CORRECTION_PER_HOUR=2, CORRECTION_MAX_PER_SCAN=10)
        body = scan(c)
        self.assertEqual([correct(c, body).status_code for _ in range(4)], [201, 201, 429, 429])
        self.assertEqual(len(db.corrections), 2)

    def test_a_signed_in_person_needs_the_csrf_token_and_is_recorded(self):
        _, c, db = setup()
        register(c)
        db.verify(1)
        _, headers = sign_in(c)
        body = scan_as(c, headers).get_json()
        self.assertEqual(correct(c, body).status_code, 403)                     # no CSRF header with a session
        self.assertEqual(correct(c, body, headers=headers).status_code, 201)
        self.assertEqual(db.corrections[0]["user_id"], 1)


class FoundSpeciesTest(unittest.TestCase):
    def test_scans_made_while_signed_in_carry_the_account_and_others_do_not(self):
        _, c, db = setup()
        register(c)
        db.verify(1)
        post_photo(c)                                                              # anonymous
        _, headers = sign_in(c)
        scan_as(c, headers)
        self.assertEqual([s["user_id"] for s in db.scans], [None, 1])

    def test_the_count_needs_a_session(self):
        _, c, _ = setup()
        self.assertEqual(c.get("/api/me/species").status_code, 401)

    def test_the_count_has_only_the_accounts_own_confirmed_species(self):
        _, c, db = setup()
        register(c)
        register(c, email="b@example.org", name="B")
        db.verify(1), db.verify(2)
        db.insert_scan(None, 1, 0.9, "confirmed", "v", False, None, None, None, user_id=1)
        db.insert_scan(None, 1, 0.9, "confirmed", "v", False, None, None, None, user_id=1)
        db.insert_scan(None, 2, 0.9, "confirmed", "v", False, None, None, None, user_id=1)
        db.insert_scan(None, 2, 0.4, "unconfirmed", "v", False, None, None, None, user_id=1)      # not confirmed
        db.insert_scan(None, 2, 0.9, "confirmed", "v", False, None, None, None, user_id=2)        # someone else
        db.insert_scan(None, 2, 0.9, "confirmed", "v", False, None, None, None, user_id=None)     # nobody
        sign_in(c)
        body = c.get("/api/me/species").get_json()
        self.assertEqual(body["total"], 2)
        self.assertEqual([(r["scientific_name"], r["count"]) for r in body["species"]], [(SPECIES, 2), (OTHER, 1)])
        self.assertEqual(c.get("/api/me/species").headers["Cache-Control"], "no-store")


class ScreenFilesTest(unittest.TestCase):
    def test_the_device_count_stays_on_the_device(self):
        found = (JS / "found.js").read_text(encoding="utf-8")
        self.assertIn("localStorage", found)
        self.assertNotRegex(found, r"fetch\(|apiFetch|XMLHttpRequest|sendBeacon")
        self.assertIn('"kenali_found_species"', found)

    def test_a_confirmed_result_is_counted_and_clearing_the_history_clears_the_count(self):
        history = (JS / "history.js").read_text(encoding="utf-8")
        self.assertRegex(history, r'if \(confirmed\) rememberFound\(top\.species')
        self.assertRegex(history, r"historyClear\(\).*\n\s*forgetFound\(\)")
        self.assertIn('"/api/me/species"', history)

    def test_the_correction_form_uses_the_session_aware_fetch_and_never_shows_server_text(self):
        code = (JS / "correction.js").read_text(encoding="utf-8")
        self.assertIn("apiFetch(", code)
        self.assertNotRegex(code, r"\bfetch\(")
        self.assertNotIn("innerHTML", code)
        self.assertNotRegex("\n".join(re.sub(r"//.*", "", ln) for ln in code.splitlines()), r"body\.(error|message)")
        result = (JS / "result.js").read_text(encoding="utf-8")
        self.assertEqual(result.count("correctionPanel(data)"), 2)                 # confirmed and unconfirmed results

    def test_the_words(self):
        strings = __import__("json").loads(re.search(r"export const STRINGS = (\{.*\});", (JS / "strings.js").read_text(encoding="utf-8"), re.S).group(1))
        self.assertEqual(strings["correction"]["button"], "This is wrong")
        self.assertEqual(strings["history"]["foundTitle"], "Species you've found")
        for text in list(strings["correction"].values()) + [v for k, v in strings["history"].items() if k.startswith("found")]:
            self.assertNotIn("\u2014", text)


if __name__ == "__main__":
    unittest.main()
