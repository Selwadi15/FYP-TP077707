"""Tests for registration, a contact's alerts and the privacy of exact locations. FakeDb stands in for app/db.py, so
column privileges are not tested here (db/check_roles.sql does that)."""

import contextlib
import io
import os
import sys
import unittest
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import contacts, create_app, privacy  # noqa: E402
from tests.test_app import SPECIES, StubClassifier, jpeg_bytes  # noqa: E402

EXACT_LAT, EXACT_LON = 3.13912, 101.68734


class FakeDb:
    """Same method names as app.db.Database; keeps everything in lists."""

    def __init__(self, enabled=True, species=None):
        self.enabled = enabled
        self.users, self.scans, self.alerts, self.audit, self.corrections = [], [], [], [], []
        self.species = species or {}              # {scientific_name: {id, common_name, iucn_status}}; empty: ids are None

    @property
    def contacts(self):
        return [u for u in self.users if u["role"] == "contact"]

    def connect(self):
        return contextlib.nullcontext(self)

    def state(self):
        return "connected" if self.enabled else "disabled"

    def exact_location_protected(self):
        return True

    # species and scans (public role)
    def list_species(self, conn):
        return []

    def species_info(self, conn, names):
        return {n: dict(self.species[n]) for n in names if n in self.species}

    def ensure_model_version(self, conn, version, calibration):
        pass

    def insert_scan(self, conn, species_id, top_confidence, status, model_version, gps_approved, exact, masked,
                    photo_path, duplicate_of=None, user_id=None):
        self.scans.append({"id": len(self.scans) + 1, "confidence": top_confidence, "status": status,
                           "gps_approved": gps_approved, "exact": exact, "masked": masked, "species_id": species_id,
                           "duplicate_of": duplicate_of, "alerted": False, "age_seconds": 0.0, "user_id": user_id})
        return len(self.scans)

    def duplicate_candidates(self, conn, species_id, window_minutes):
        return [{"id": s["id"], "age_seconds": s["age_seconds"],
                 "lat": s["masked"][0] if s["masked"] else None, "lon": s["masked"][1] if s["masked"] else None}
                for s in self.scans if s["species_id"] == species_id and s["alerted"]
                and s["age_seconds"] <= window_minutes * 60]

    def mark_alerted(self, conn, scan_id):
        self.scans[scan_id - 1]["alerted"] = True

    def age_scans(self, minutes):
        """Test helper: every stored scan becomes this many minutes older."""
        for s in self.scans:
            s["age_seconds"] += minutes * 60

    def create_alerts(self, conn, scan_id):
        made = 0
        for u in self.users:
            if u["role"] == "contact" and u["status"] == "approved":
                self.alerts.append({"id": len(self.alerts) + 1, "scan_id": scan_id, "user_id": u["id"],
                                    "created_at": "2026-12-02T10:00:00+00:00", "acknowledged_at": None})
                made += 1
        return made

    def map_squares(self, conn, species=None, days=30, limit=1000):
        ids = {v["id"]: k for k, v in self.species.items()}
        counts = {}
        for s in self.scans:
            if s["masked"] and s["status"] == "confirmed" and (species is None or ids.get(s["species_id"]) == species):
                counts[s["masked"]] = counts.get(s["masked"], 0) + 1
        return [{"lat": k[0], "lon": k[1], "count": v} for k, v in sorted(counts.items(), key=lambda kv: -kv[1])]

    def correction_context(self, conn, scan_id):
        if not 0 < scan_id <= len(self.scans):
            return None
        s = self.scans[scan_id - 1]
        return {"species_id": s["species_id"], "age_seconds": s["age_seconds"],
                "corrections": sum(1 for c in self.corrections if c["scan_id"] == scan_id)}

    def add_correction(self, conn, scan_id, user_id, species_id):
        self.corrections.append({"scan_id": scan_id, "user_id": user_id, "species_id": species_id})

    def found_species(self, conn, user_id):
        ids = {v["id"]: (k, v.get("common_name")) for k, v in self.species.items()}
        counts = {}
        for s in self.scans:
            if s.get("user_id") == user_id and s["status"] == "confirmed" and s["species_id"] in ids:
                counts[ids[s["species_id"]]] = counts.get(ids[s["species_id"]], 0) + 1
        return [{"scientific_name": k[0], "common_name": k[1], "count": n} for k, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]

    # accounts (the account role)
    def register_user(self, conn, email, password_hash, role, display_name, organisation, organisation_type):
        if any(u["email"] == email for u in self.users):
            return False
        # like the trigger on users: a contact is always pending, a hiker is approved
        self.users.append({"id": len(self.users) + 1, "email": email, "password_hash": password_hash, "role": role,
                           "display_name": display_name, "organisation": organisation,
                           "organisation_type": organisation_type, "status": "pending" if role == "contact" else "approved",
                           "must_change_password": False, "failed": 0, "locked": False})
        return True

    def _public(self, u, with_hash):
        out = {k: u[k] for k in ("id", "email", "role", "display_name", "organisation", "organisation_type", "status",
                                 "must_change_password", "locked")}
        if with_hash:
            out["password_hash"] = u["password_hash"]
        return out

    def user_by_email(self, conn, email):
        for u in self.users:
            if u["email"] == email:
                return self._public(u, True)
        return None

    def user_by_id(self, conn, user_id, with_hash=False):
        for u in self.users:
            if u["id"] == user_id:
                return self._public(u, with_hash)
        return None

    def record_failed_login(self, conn, user_id, max_failed, lock_minutes):
        u = self.users[user_id - 1]
        u["failed"] += 1
        if u["failed"] >= max_failed:
            u["failed"], u["locked"] = 0, True
            return True
        return False

    def record_login_ok(self, conn, user_id):
        self.users[user_id - 1].update(failed=0, locked=False)

    def set_password(self, conn, user_id, password_hash):
        self.users[user_id - 1].update(password_hash=password_hash, must_change_password=False, failed=0, locked=False)

    def add_audit(self, conn, actor_user_id, action, target=None, detail=None):
        self.audit.append({"actor": actor_user_id, "action": action, "target": target, "detail": detail})

    def unread_alert_count(self, conn, user_id):
        return sum(1 for a in self.alerts if a["user_id"] == user_id and a["acknowledged_at"] is None)

    def contact_alerts(self, conn, user_id):
        out = []
        for a in self.alerts:
            if a["user_id"] != user_id:
                continue
            scan = self.scans[a["scan_id"] - 1]
            out.append({"id": a["id"], "created_at": a["created_at"], "acknowledged_at": a["acknowledged_at"],
                        "confidence": scan["confidence"], "status": scan["status"], "species": SPECIES,
                        "common_name": "Bornean orangutan", "iucn_status": "CR", "gps_approved": scan["gps_approved"],
                        "location": None})
        return out

    def alert_locations(self, conn, user_id):
        places = {}
        for a in self.alerts:
            scan = self.scans[a["scan_id"] - 1]
            if a["user_id"] == user_id and scan["gps_approved"] and scan["exact"]:
                places[a["id"]] = scan["exact"]
        if places:
            self.add_audit(conn, user_id, "view_exact_locations", "own alerts", "contact view")
        return places

    def acknowledge_alert(self, conn, user_id, alert_id):
        for a in self.alerts:
            if a["id"] == alert_id and a["user_id"] == user_id:
                a["acknowledged_at"] = a["acknowledged_at"] or "2026-12-02T11:00:00+00:00"
                return True
        return False

    # test helpers: an older way to make a contact, and what the admin approval does
    def register_contact(self, conn, name, organisation, role, email):
        return self.register_user(conn, email, "!", "contact", name, organisation, role)

    def verify(self, user_id):
        self.users[user_id - 1]["status"] = "approved"


REGISTRATION = {"name": "Dr A. Tan", "organisation": "Wildlife Trust", "role": "scientist", "email": "A.Tan@example.org",
                "password": "long enough pw"}


def make_app(db=None, contact_db=None):
    db = db if db is not None else FakeDb()
    contact_db = contact_db if contact_db is not None else db
    app = create_app({"DATABASE_URL": None, "DATABASE_URL_CONTACT": None}, classifier=StubClassifier(),
                     db=db, contact_db=contact_db)
    app.extensions["wildlife"]["seed"][SPECIES] = {"common_name": "Bornean orangutan", "iucn_status": "CR"}
    return app, app.test_client(), db


def post_photo(client, **form):
    form["image"] = (io.BytesIO(jpeg_bytes()), "p.jpg")
    return client.post("/api/predict", data=form, content_type="multipart/form-data")


def csrf(client):
    """Starts a session on the client and returns the CSRF token the page would use."""
    return client.get("/api/auth/me").get_json()["csrf"]


def register(client, **change):
    return client.post("/api/contacts/register", json={**REGISTRATION, **change}, headers={"X-CSRF-Token": csrf(client)})


def sign_in(client, email=REGISTRATION["email"], password=REGISTRATION["password"]):
    """Signs in and returns (response, headers with the new CSRF token)."""
    r = client.post("/api/auth/login", json={"email": email, "password": password}, headers={"X-CSRF-Token": csrf(client)})
    token = r.get_json().get("csrf") if r.status_code == 200 else None
    return r, {"X-CSRF-Token": token} if token else {}


class RegistrationTest(unittest.TestCase):
    def test_registration_stays_pending_and_stores_only_a_hash(self):
        _, c, db = make_app()
        r = register(c)
        self.assertEqual((r.status_code, r.get_json()["status"]), (202, "pending"))
        self.assertEqual(len(db.contacts), 1)
        user = db.contacts[0]
        self.assertEqual((user["status"], user["role"], user["organisation_type"]), ("pending", "contact", "scientist"))
        self.assertEqual(user["email"], "a.tan@example.org")                       # stored in lower case
        self.assertNotIn(REGISTRATION["password"], user["password_hash"])
        # a pending contact receives no alerts and sees none
        post_photo(c, gps_approved="true", lat="3.1", lon="101.6")
        self.assertEqual(db.alerts, [])
        _, headers = sign_in(c)
        self.assertEqual(c.get("/api/contact/alerts").status_code, 403)

    def test_bad_registrations_give_400(self):
        _, c, db = make_app()
        for change in ({"role": "tourist"}, {"email": "not an email"}, {"name": ""}, {"organisation": "x" * 500},
                       {"name": "a\nb"}, {"password": "short"}, {"password": ""}):
            self.assertEqual(register(c, **change).status_code, 400, change)
        no_password = {k: v for k, v in REGISTRATION.items() if k != "password"}
        self.assertEqual(c.post("/api/contacts/register", json=no_password, headers={"X-CSRF-Token": csrf(c)}).status_code, 400)
        self.assertEqual(c.post("/api/contacts/register", json={"name": "only"}, headers={"X-CSRF-Token": csrf(c)}).status_code, 400)
        self.assertEqual(db.users, [])

    def test_a_contact_cannot_register_as_admin_or_approved(self):
        _, c, db = make_app()
        register(c, role="admin")
        register(c, status="approved", email="b@example.org")
        self.assertEqual([(u["role"], u["status"]) for u in db.users], [("contact", "pending")])

    def test_repeated_email_does_not_create_a_second_account_or_reveal_it(self):
        _, c, db = make_app()
        first = register(c)
        second = register(c, name="Someone Else", password="another long pw")
        self.assertEqual((first.status_code, second.status_code), (202, 202))
        self.assertEqual(first.get_json(), second.get_json())
        self.assertEqual(len(db.users), 1)

    def test_registration_needs_the_database(self):
        _, c, _ = make_app(contact_db=FakeDb(enabled=False))
        self.assertEqual(register(c).status_code, 503)

    def test_input_cleaning(self):
        clean = contacts.clean_registration({**REGISTRATION, "role": "Ranger ", "name": "  Dr A. Tan "})
        self.assertEqual((clean["role"], clean["name"], clean["email"]), ("ranger", "Dr A. Tan", "a.tan@example.org"))


class ContactAlertsTest(unittest.TestCase):
    def approved_pair(self):
        _, c, db = make_app()
        register(c)
        register(c, email="b@example.org", name="B")
        db.verify(1), db.verify(2)
        return c, db

    def test_the_alerts_need_a_signed_in_approved_contact(self):
        c, db = self.approved_pair()
        self.assertEqual(c.get("/api/contact/alerts").status_code, 401)
        self.assertEqual(c.post("/api/contact/alerts/1/acknowledge").status_code, 401)
        r, _ = sign_in(c)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(c.get("/api/contact/alerts").status_code, 200)
        me = c.get("/api/auth/me").get_json()["user"]
        self.assertEqual((me["verified"], me["role"]), (True, "contact"))

    def test_a_contact_sees_only_its_own_alerts(self):
        c, db = self.approved_pair()
        post_photo(c, gps_approved="true", lat=str(EXACT_LAT), lon=str(EXACT_LON))
        post_photo(c)
        _, headers_a = sign_in(c)
        a = c.get("/api/contact/alerts").get_json()
        self.assertEqual(len(a["alerts"]), 2)
        self.assertEqual(a["contact"]["name"], "Dr A. Tan")
        self.assertEqual({x["id"] for x in a["alerts"]}, {1, 3})                    # alerts 2 and 4 belong to contact B
        # acknowledging someone else's alert fails and changes nothing
        self.assertEqual(c.post("/api/contact/alerts/2/acknowledge", headers=headers_a).status_code, 404)
        self.assertIsNone(db.alerts[1]["acknowledged_at"])
        self.assertEqual(c.post("/api/contact/alerts/1/acknowledge", headers=headers_a).status_code, 200)
        self.assertIsNotNone(db.alerts[0]["acknowledged_at"])

    def test_exact_coordinates_only_when_the_scan_was_approved_and_each_view_is_logged(self):
        c, db = self.approved_pair()
        post_photo(c, gps_approved="true", lat=str(EXACT_LAT), lon=str(EXACT_LON))
        post_photo(c, lat=str(EXACT_LAT), lon=str(EXACT_LON))                      # not approved
        sign_in(c)
        db.audit.clear()
        alerts = c.get("/api/contact/alerts").get_json()["alerts"]
        by_location = {a["id"]: a["location"] for a in alerts}
        self.assertEqual(by_location[1], {"lat": EXACT_LAT, "lon": EXACT_LON})
        self.assertIsNone(by_location[3])
        self.assertEqual([a["action"] for a in db.audit], ["view_exact_locations"])
        self.assertNotIn("gps_approved", alerts[0])

    def test_the_unread_count_follows_the_alerts_and_logs_nothing(self):
        c, db = self.approved_pair()
        self.assertEqual(c.get("/api/contact/unread").status_code, 401)
        post_photo(c, gps_approved="true", lat=str(EXACT_LAT), lon=str(EXACT_LON))
        post_photo(c)
        _, headers = sign_in(c)
        db.audit.clear()
        self.assertEqual(c.get("/api/contact/unread").get_json(), {"unread": 2})        # contact B has its own two
        self.assertEqual(db.audit, [])                                                  # the count never opens a position
        c.post("/api/contact/alerts/1/acknowledge", headers=headers)
        self.assertEqual(c.get("/api/contact/unread").get_json(), {"unread": 1})
        c.post("/api/contact/alerts/3/acknowledge", headers=headers)
        self.assertEqual(c.get("/api/contact/unread").get_json(), {"unread": 0})

    def test_the_unread_count_is_for_approved_contacts_only(self):
        _, c, db = make_app()
        register(c)
        sign_in(c)
        self.assertEqual(c.get("/api/contact/unread").status_code, 403)                 # still pending
        db.verify(1)
        self.assertEqual(c.get("/api/contact/unread").status_code, 200)

    def test_no_position_is_looked_up_or_logged_when_no_scan_shared_one(self):
        c, db = self.approved_pair()
        post_photo(c)
        sign_in(c)
        db.audit.clear()
        c.get("/api/contact/alerts")
        self.assertEqual(db.audit, [])

    def test_the_account_routes_need_their_own_database_url(self):
        _, c, _ = make_app(contact_db=FakeDb(enabled=False))
        self.assertEqual(sign_in(c)[0].status_code, 503)

    def test_alerts_are_not_cached(self):
        c, db = self.approved_pair()
        sign_in(c)
        self.assertEqual(c.get("/api/contact/alerts").headers["Cache-Control"], "no-store")


class LocationPrivacyTest(unittest.TestCase):
    def test_scan_without_gps_approval_stores_no_location(self):
        _, c, db = make_app()
        r = post_photo(c, lat=str(EXACT_LAT), lon=str(EXACT_LON))                   # coordinates sent, not approved
        self.assertEqual(r.status_code, 200)
        scan = db.scans[-1]
        self.assertEqual((scan["gps_approved"], scan["exact"], scan["masked"]), (False, None, None))
        post_photo(c, lat=str(EXACT_LAT), lon=str(EXACT_LON), gps_approved="false")
        self.assertEqual((db.scans[-1]["exact"], db.scans[-1]["masked"]), (None, None))

    def test_approved_scan_stores_the_exact_point_and_a_masked_one(self):
        _, c, db = make_app()
        post_photo(c, gps_approved="true", lat=str(EXACT_LAT), lon=str(EXACT_LON))
        scan = db.scans[-1]
        self.assertEqual(scan["exact"], (EXACT_LAT, EXACT_LON))
        self.assertEqual(scan["masked"], privacy.mask_point(EXACT_LAT, EXACT_LON, 0.1))
        self.assertNotEqual(scan["masked"], scan["exact"])

    def test_no_public_endpoint_returns_exact_coordinates(self):
        _, c, db = make_app()
        register(c)
        db.verify(1)
        responses = [
            post_photo(c, gps_approved="true", lat=str(EXACT_LAT), lon=str(EXACT_LON)),
            c.get("/"), c.get("/contact"), c.get("/api/health"), c.get("/api/species"),
            register(c),
            c.get("/api/auth/me"),
            c.get("/api/contact/alerts"),                                           # not signed in
        ]
        for r in responses:
            text = r.get_data(as_text=True)
            for needle in (str(EXACT_LAT), str(EXACT_LON), "3.13", "101.68"):
                self.assertNotIn(needle, text, (r.request.path, needle))
        body = responses[0].get_json()
        self.assertNotIn("location", body)
        self.assertNotIn("lat", body)
        self.assertNotIn("exact", str(body).lower())

    def test_contact_page_is_served(self):
        _, c, _ = make_app()
        r = c.get("/contact")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Kenali", r.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
