"""Tests for the map: public squares, the exact places a contact or admin may add, and the map screen files. The query
text and the roles file are checked here, the SQL itself is not run."""

import inspect
import os
import re
import sys
import unittest
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from app import create_app, db as dbmodule, privacy  # noqa: E402
from tests.test_admin import ADMIN_EMAIL, ADMIN_PW, FakeAdminDb, add_admin  # noqa: E402
from tests.test_app import SPECIES, StubClassifier  # noqa: E402
from tests.test_contacts import EXACT_LAT, EXACT_LON, post_photo, register, sign_in  # noqa: E402

OTHER = "Bos gaurus"
TABLE = {SPECIES: {"id": 1, "common_name": "Bornean orangutan", "iucn_status": "CR"},
         OTHER: {"id": 2, "common_name": "Gaur", "iucn_status": "VU"}}
MASKED = privacy.mask_point(EXACT_LAT, EXACT_LON, 0.1)
JS = ROOT / "app" / "static" / "js"


def setup():
    db = FakeAdminDb(species=TABLE)
    app = create_app({"DATABASE_URL": None, "DATABASE_URL_CONTACT": None}, classifier=StubClassifier(), db=db,
                     contact_db=db, admin_db=db)
    return app, db


def add_scan(db, species_id, exact, status="confirmed"):
    masked = privacy.mask_point(*exact, 0.1) if exact else None
    return db.insert_scan(None, species_id, 0.9, status, "v", bool(exact), exact, masked, None)


class PublicMapTest(unittest.TestCase):
    def test_squares_are_counted_per_masked_cell(self):
        app, db = setup()
        c = app.test_client()
        for _ in range(3):
            post_photo(c, gps_approved="true", lat=str(EXACT_LAT), lon=str(EXACT_LON))
        post_photo(c, gps_approved="true", lat="5.55", lon="100.30")
        post_photo(c)                                                              # no location: not on the map
        body = c.get("/api/map").get_json()
        self.assertEqual(body["cell"], 0.1)
        self.assertEqual(body["squares"][0], {"lat": MASKED[0], "lon": MASKED[1], "count": 3})
        self.assertEqual(len(body["squares"]), 2)
        self.assertEqual(sum(s["count"] for s in body["squares"]), 4)

    def test_only_confirmed_scans_count(self):
        app, db = setup()
        add_scan(db, 1, (EXACT_LAT, EXACT_LON), status="unconfirmed")
        self.assertEqual(app.test_client().get("/api/map").get_json()["squares"], [])

    def test_the_species_filter(self):
        app, db = setup()
        add_scan(db, 1, (EXACT_LAT, EXACT_LON))
        add_scan(db, 2, (EXACT_LAT, EXACT_LON))
        add_scan(db, 2, (5.55, 100.30))
        c = app.test_client()
        self.assertEqual(sum(s["count"] for s in c.get("/api/map").get_json()["squares"]), 3)
        only = c.get("/api/map?species=Bos+gaurus").get_json()
        self.assertEqual((only["species"], sum(s["count"] for s in only["squares"]), len(only["squares"])), (OTHER, 2, 2))
        self.assertEqual(c.get("/api/map?species=Panthera+nobody").status_code, 400)

    def test_bad_days_are_refused(self):
        app, _ = setup()
        c = app.test_client()
        for days in ("0", "91", "x", "-3"):
            self.assertEqual(c.get(f"/api/map?days={days}").status_code, 400, days)
        self.assertEqual(c.get("/api/map?days=7").get_json()["days"], 7)

    def test_the_public_answer_holds_no_exact_place_and_no_ids(self):
        app, db = setup()
        c = app.test_client()
        post_photo(c, gps_approved="true", lat=str(EXACT_LAT), lon=str(EXACT_LON))
        r = c.get("/api/map")
        text = r.get_data(as_text=True)
        for needle in (str(EXACT_LAT), str(EXACT_LON), "3.139", "101.687", "scan", "user", "exact"):
            self.assertNotIn(needle, text)
        for square in r.get_json()["squares"]:
            self.assertEqual(set(square), {"lat", "lon", "count"})
            self.assertEqual((square["lat"], square["lon"]), MASKED)
        self.assertNotEqual(MASKED, (EXACT_LAT, EXACT_LON))

    def test_it_needs_no_sign_in_and_is_not_cached(self):
        app, _ = setup()
        r = app.test_client().get("/api/map")
        self.assertEqual((r.status_code, r.headers["Cache-Control"]), (200, "no-store"))

    def test_without_a_database_it_says_so(self):
        db = FakeAdminDb(enabled=False)
        app = create_app({"DATABASE_URL": None, "DATABASE_URL_CONTACT": None}, classifier=StubClassifier(), db=db,
                         contact_db=db, admin_db=db)
        self.assertEqual(app.test_client().get("/api/map").status_code, 503)

    def test_the_query_reads_only_the_public_view(self):
        source = inspect.getsource(dbmodule.Database.map_squares)
        self.assertIn("public_scans", source)
        self.assertNotIn("exact_geom", source)
        self.assertNotIn("FROM scans", source)
        roles = (ROOT / "db" / "roles.sql").read_text(encoding="utf-8")
        public = roles.split("-- account routes")[0]
        self.assertIn("GRANT SELECT ON public_scans TO wildlife_app", public)
        self.assertNotRegex(public, r"SELECT \([^)]*exact_geom")                      # the public role cannot read it


class ExactPlacesTest(unittest.TestCase):
    def contact_with_alert(self):
        app, db = setup()
        c = app.test_client()
        register(c)
        db.verify(1)
        visitor = app.test_client()
        post_photo(visitor, gps_approved="true", lat=str(EXACT_LAT), lon=str(EXACT_LON))      # alert 1
        post_photo(visitor)                                                                   # alert 2, no location
        return app, db, c

    def test_the_contact_map_needs_an_approved_contact(self):
        app, db, c = self.contact_with_alert()
        self.assertEqual(c.get("/api/contact/map").status_code, 401)
        sign_in(c)
        self.assertEqual(c.get("/api/contact/map").status_code, 200)
        other = app.test_client()
        register(other, email="pending@example.org")
        sign_in(other, "pending@example.org")
        self.assertEqual(other.get("/api/contact/map").status_code, 403)                      # pending

    def test_the_contact_sees_its_own_exact_places_and_the_view_is_logged(self):
        app, db, c = self.contact_with_alert()
        sign_in(c)
        db.audit.clear()
        points = c.get("/api/contact/map").get_json()["points"]
        self.assertEqual([(p["lat"], p["lon"]) for p in points], [(EXACT_LAT, EXACT_LON)])
        self.assertEqual([a["action"] for a in db.audit], ["view_exact_locations"])

    def test_another_contact_gets_none_of_them(self):
        app, db, c = self.contact_with_alert()
        late = app.test_client()
        register(late, email="late@example.org")
        db.verify(2)                                                                           # approved after the scans
        sign_in(late, "late@example.org")
        self.assertEqual(late.get("/api/contact/map").get_json()["points"], [])

    def test_the_contact_species_filter(self):
        app, db, c = self.contact_with_alert()
        sign_in(c)
        self.assertEqual(len(c.get(f"/api/contact/map?species={SPECIES.replace(' ', '+')}").get_json()["points"]), 1)
        self.assertEqual(c.get("/api/contact/map?species=Bos+gaurus").get_json()["points"], [])

    def test_the_admin_map(self):
        app, db, c = self.contact_with_alert()
        sign_in(c)
        self.assertEqual(c.get("/api/admin/map").status_code, 403)                            # a contact is not an admin
        self.assertEqual(app.test_client().get("/api/admin/map").status_code, 401)
        add_admin(db)
        a = app.test_client()
        sign_in(a, ADMIN_EMAIL, ADMIN_PW)
        db.audit.clear()
        points = a.get("/api/admin/map").get_json()["points"]
        self.assertEqual([(p["lat"], p["lon"]) for p in points], [(EXACT_LAT, EXACT_LON)])
        self.assertEqual([x["action"] for x in db.audit], ["view_exact_locations"])
        self.assertEqual(a.get("/api/admin/map?days=0").status_code, 400)

    def test_a_scan_without_an_alert_never_gets_an_exact_place_on_the_admin_map(self):
        app, db = setup()
        add_scan(db, 1, (EXACT_LAT, EXACT_LON))                                                # no contact, so no alert
        add_admin(db)
        a = app.test_client()
        sign_in(a, ADMIN_EMAIL, ADMIN_PW)
        self.assertEqual(a.get("/api/admin/map").get_json()["points"], [])
        self.assertEqual(db.audit[-1]["action"], "login")


class MapScreenFilesTest(unittest.TestCase):
    code = (JS / "map.js").read_text(encoding="utf-8")
    index = (ROOT / "app" / "templates" / "index.html").read_text(encoding="utf-8")

    def test_it_needs_no_library_tiles_or_outside_address(self):
        self.assertNotRegex(self.code.replace('"http://www.w3.org/2000/svg"', ""), r"https?://")     # the SVG name is no request
        self.assertNotIn("innerHTML", self.code)
        code = "\n".join(line.split("//")[0] for line in self.code.splitlines() if "http" not in line).lower()   # no comments
        for word in ("leaflet", "mapbox", "tile", "openstreetmap"):
            self.assertNotIn(word, code)
        self.assertEqual(re.findall(r'from "(\./[a-z]+\.js)"', self.code).count("./api.js"), 1)
        self.assertNotRegex(self.code, r'from "[^.]')                                       # only files of the app

    def test_it_uses_the_three_routes_and_the_optional_outline(self):
        for route in ('"/api/map"', '"/api/admin/map"', '"/api/contact/map"', "/static/map/outline.json"):
            self.assertIn(route, self.code)

    def test_the_squares_can_be_used_without_a_mouse_and_are_listed_as_text(self):
        self.assertIn('tabindex: "0"', self.code)
        self.assertIn('role: "button"', self.code)
        self.assertIn("aria-label", self.code)
        self.assertIn('"map-list"', self.code)

    def test_the_words_and_the_tab(self):
        strings = __import__("json").loads(re.search(r"export const STRINGS = (\{.*\});", (JS / "strings.js").read_text(encoding="utf-8"), re.S).group(1))
        self.assertEqual((strings["tabs"]["map"], strings["titles"]["map"]), ("Map", "Sightings map"))
        for key in ("intro", "exactLabel", "emptyTitle", "error", "listTitle", "legend"):
            self.assertTrue(strings["map"][key])
        for text in strings["map"].values():
            self.assertNotIn("\u2014", text)                                                    # no em dash
        self.assertIn('id="screen-map"', self.index)


if __name__ == "__main__":
    unittest.main()
