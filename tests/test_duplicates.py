"""Tests for the duplicate filter (FR-08): the rule in app/duplicates.py and how /api/predict uses it (FakeDb)."""

import os
import sys
import unittest
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app, duplicates  # noqa: E402
from tests.test_app import SPECIES, StubClassifier  # noqa: E402
from tests.test_contacts import EXACT_LAT, EXACT_LON, REGISTRATION, FakeDb, post_photo  # noqa: E402

OTHER = "Elephas maximus"
SPECIES_TABLE = {SPECIES: {"id": 1, "common_name": "Bornean orangutan", "iucn_status": "CR"},
                 OTHER: {"id": 2, "common_name": "Asian elephant", "iucn_status": "EN"}}


def cand(id_, age_minutes, lat=3.15, lon=101.65):
    return {"id": id_, "age_seconds": age_minutes * 60.0, "lat": lat, "lon": lon}


class DuplicateRuleTest(unittest.TestCase):
    """The pure rule: same place (by masked position) and inside the window."""

    def test_same_place_inside_window_is_a_duplicate(self):
        self.assertEqual(duplicates.find_duplicate([cand(7, 10)], (3.15, 101.65), 60, 1.0), 7)

    def test_outside_the_window_is_not(self):
        self.assertIsNone(duplicates.find_duplicate([cand(7, 61)], (3.15, 101.65), 60, 1.0))
        self.assertEqual(duplicates.find_duplicate([cand(7, 60)], (3.15, 101.65), 60, 1.0), 7)     # exactly 60 counts

    def test_outside_the_radius_is_not(self):
        neighbour = cand(7, 10, lat=3.25)                                                           # next cell, about 11 km
        self.assertIsNone(duplicates.find_duplicate([neighbour], (3.15, 101.65), 60, 1.0))
        self.assertEqual(duplicates.find_duplicate([neighbour], (3.15, 101.65), 60, 15.0), 7)      # a wide radius joins cells

    def test_without_a_location_only_other_unlocated_scans_match(self):
        unlocated = cand(7, 10, lat=None, lon=None)
        self.assertEqual(duplicates.find_duplicate([unlocated], None, 60, 1.0), 7)                  # none, none: duplicate
        self.assertIsNone(duplicates.find_duplicate([cand(7, 10)], None, 60, 1.0))                  # none after a located one
        self.assertIsNone(duplicates.find_duplicate([unlocated], (3.15, 101.65), 60, 1.0))          # located after none

    def test_unlocated_scans_follow_the_window(self):
        self.assertEqual(duplicates.find_duplicate([cand(7, 60, lat=None, lon=None)], None, 60, 1.0), 7)
        self.assertIsNone(duplicates.find_duplicate([cand(7, 61, lat=None, lon=None)], None, 60, 1.0))
        self.assertIsNone(duplicates.find_duplicate([cand(7, 1, lat=None, lon=None)], None, 0, 1.0))   # filter off

    def test_the_oldest_match_is_returned(self):
        found = duplicates.find_duplicate([cand(9, 5), cand(4, 50), cand(6, 20)], (3.15, 101.65), 60, 1.0)
        self.assertEqual(found, 4)

    def test_window_zero_turns_the_filter_off(self):
        self.assertIsNone(duplicates.find_duplicate([cand(7, 1)], (3.15, 101.65), 0, 1.0))

    def test_distance(self):
        self.assertAlmostEqual(duplicates.haversine_km(3.15, 101.65, 3.15, 101.65), 0.0, places=6)
        self.assertAlmostEqual(duplicates.haversine_km(3.15, 101.65, 3.25, 101.65), 11.12, delta=0.1)


class SpeciesStub(StubClassifier):
    """Predicts a species that the test can change."""
    species = SPECIES

    def predict(self, img, top_k=3):
        out = super().predict(img, top_k)
        out["top_k"][0]["species"] = self.species
        return out


def make_app(db, **overrides):
    clf = SpeciesStub()
    app = create_app({"DATABASE_URL": None, "DATABASE_URL_CONTACT": None, **overrides}, classifier=clf, db=db,
                     contact_db=db)
    return app, app.test_client(), clf


def verified_db():
    """A database with one verified contact, so that an alert creates a row."""
    db = FakeDb(species=SPECIES_TABLE)
    db.register_contact(None, **{k: REGISTRATION[k].lower() if k == "email" else REGISTRATION[k]
                                 for k in ("name", "organisation", "role", "email")})
    db.verify(1)
    return db


def scan(client, lat=EXACT_LAT, lon=EXACT_LON, gps=True):
    if gps:
        return post_photo(client, gps_approved="true", lat=str(lat), lon=str(lon))
    return post_photo(client)


class DuplicateRouteTest(unittest.TestCase):
    def test_same_species_same_place_and_time_is_a_duplicate(self):
        db = verified_db()
        _, c, _ = make_app(db)
        first, second = scan(c), scan(c)
        self.assertEqual((first.status_code, second.status_code), (200, 200))
        self.assertEqual(len(db.scans), 2)                                         # the second scan is stored
        self.assertEqual(db.scans[1]["duplicate_of"], 1)
        self.assertEqual(len(db.alerts), 1)                                        # but only one alert exists
        self.assertTrue(db.scans[0]["alerted"])
        self.assertFalse(db.scans[1]["alerted"])

    def test_the_answer_for_a_duplicate_looks_like_the_first_answer(self):
        db = verified_db()
        _, c, _ = make_app(db)
        a, b = scan(c).get_json(), scan(c).get_json()
        a.pop("scan_id"), b.pop("scan_id")
        a.pop("correction_token"), b.pop("correction_token")                          # one token per scan
        self.assertEqual(a, b)                                                     # same classification, same fields
        self.assertTrue(b["alert_triggered"])
        self.assertNotIn("duplicate", str(b).lower())                              # no way to probe for nearby reports

    def test_a_different_species_is_not_a_duplicate(self):
        db = verified_db()
        _, c, clf = make_app(db)
        scan(c)
        clf.species = OTHER
        scan(c)
        self.assertEqual(len(db.alerts), 2)
        self.assertIsNone(db.scans[1]["duplicate_of"])

    def test_outside_the_radius_is_not_a_duplicate(self):
        db = verified_db()
        _, c, _ = make_app(db)
        scan(c)
        scan(c, lon=EXACT_LON + 0.3)                                               # about 33 km east
        self.assertEqual(len(db.alerts), 2)

    def test_outside_the_window_is_not_a_duplicate(self):
        db = verified_db()
        _, c, _ = make_app(db)
        scan(c)
        db.age_scans(59)
        scan(c)                                                                    # 59 minutes later: duplicate
        self.assertEqual(len(db.alerts), 1)
        db.age_scans(2)                                                            # the first scan is now 61 minutes old
        scan(c)
        self.assertEqual(len(db.alerts), 2)

    def test_duplicates_do_not_extend_the_window(self):
        db = verified_db()
        _, c, _ = make_app(db)
        scan(c)
        db.age_scans(30)
        scan(c)                                                                    # duplicate of the first
        db.age_scans(31)                                                           # first scan 61 min old, duplicate 31
        scan(c)
        self.assertEqual(len(db.alerts), 2)
        self.assertIsNone(db.scans[2]["duplicate_of"])

    def test_two_scans_without_gps_in_the_window_are_duplicates(self):
        db = verified_db()
        _, c, _ = make_app(db)
        scan(c, gps=False)
        scan(c, gps=False)
        scan(c, gps=False)
        self.assertEqual(len(db.scans), 3)                                         # every scan is stored
        self.assertEqual(len(db.alerts), 1)                                        # one alert for the contact
        self.assertEqual([s["duplicate_of"] for s in db.scans], [None, 1, 1])

    def test_no_gps_then_gps_are_not_duplicates_of_each_other(self):
        db = verified_db()
        _, c, _ = make_app(db)
        scan(c, gps=False)
        scan(c)                                                                    # with GPS after one without
        self.assertEqual(len(db.alerts), 2)
        scan(c, gps=False)                                                         # each kind still matches its own kind
        scan(c)
        self.assertEqual(len(db.alerts), 2)
        self.assertEqual([s["duplicate_of"] for s in db.scans], [None, None, 1, 2])

    def test_gps_then_no_gps_are_not_duplicates_of_each_other(self):
        db = verified_db()
        _, c, _ = make_app(db)
        scan(c)
        scan(c, gps=False)                                                         # without GPS after one with
        self.assertEqual(len(db.alerts), 2)
        self.assertIsNone(db.scans[1]["duplicate_of"])

    def test_a_different_species_without_gps_is_not_a_duplicate(self):
        db = verified_db()
        _, c, clf = make_app(db)
        scan(c, gps=False)
        clf.species = OTHER
        scan(c, gps=False)
        self.assertEqual(len(db.alerts), 2)

    def test_without_gps_outside_the_window_is_not_a_duplicate(self):
        db = verified_db()
        _, c, _ = make_app(db)
        scan(c, gps=False)
        db.age_scans(59)
        scan(c, gps=False)                                                         # 59 minutes later: duplicate
        self.assertEqual(len(db.alerts), 1)
        db.age_scans(2)                                                            # the first scan is now 61 minutes old
        scan(c, gps=False)
        self.assertEqual(len(db.alerts), 2)

    def test_a_scan_that_alerted_nobody_cannot_make_duplicates(self):
        db = FakeDb(species=SPECIES_TABLE)                                         # no verified contact yet
        _, c, _ = make_app(db)
        scan(c)
        self.assertEqual((len(db.alerts), db.scans[0]["alerted"]), (0, False))
        db.register_contact(None, name="B", organisation="Trust", role="vet", email="b@example.org")
        db.verify(1)
        scan(c)                                                                    # the new contact must hear about it
        self.assertEqual(len(db.alerts), 1)

    def test_unconfirmed_scans_neither_alert_nor_count(self):
        db = verified_db()
        _, c, clf = make_app(db)
        clf.probability = 0.5                                                      # below the threshold: unconfirmed
        scan(c)
        clf.probability = 0.9
        scan(c)
        self.assertEqual(len(db.alerts), 1)
        self.assertIsNone(db.scans[1]["duplicate_of"])

    def test_the_filter_can_be_turned_off(self):
        db = verified_db()
        _, c, _ = make_app(db, DUPLICATE_WINDOW_MINUTES=0)
        scan(c)
        scan(c)
        self.assertEqual(len(db.alerts), 2)

    def test_defaults(self):
        from app.config import load_config
        cfg = load_config()
        self.assertEqual((cfg["DUPLICATE_WINDOW_MINUTES"], cfg["DUPLICATE_RADIUS_KM"]), (60, 1.0))


if __name__ == "__main__":
    unittest.main()
