"""Tests for the species guide: db/species_groups.csv and GET /api/species/guide (stub classifier and database)."""

import csv
import os
import sys
import unittest
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app, species  # noqa: E402
from tests.test_contacts import FakeDb  # noqa: E402

GROUPS = ("Mammals", "Birds", "Reptiles")
BIRDS = {"Anthracoceros albirostris", "Anthracoceros malayanus", "Buceros bicornis", "Buceros rhinoceros",
         "Anorrhinus galeritus", "Berenicornis comatus", "Ciconia stormi", "Leptoptilos javanicus", "Nisaetus nanus",
         "Psittacula longicauda", "Rhabdotorrhinus corrugatus", "Rhyticeros undulatus", "Spilornis cheela"}
REPTILES = {"Naja kaouthia", "Ophiophagus hannah", "Varanus salvator"}
ENTRY_KEYS = {"scientific_name", "common_name", "group", "iucn_status", "description", "habitat", "diet", "look_alike", "links", "photo"}
PHOTO_KEYS = {"image", "thumb", "credit", "credit_url", "width", "height"}
CODES = {"EX", "EW", "CR", "EN", "VU", "NT", "LC", "DD", "NE", None}


def read_csv(name):
    with open(ROOT / "db" / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


SEED_NAMES = [r["scientific_name"] for r in read_csv("seed_species.csv")]


class StubClassifier:
    version = "stub"
    classes = sorted(SEED_NAMES)
    threshold = 0.7
    calibration = {"arch": "resnet50", "source_run": "stub", "splits_file": "x", "temperature": 1.0, "threshold": 0.7}


def make(db=None):
    app = create_app({"DATABASE_URL": None, "DATABASE_URL_CONTACT": None}, classifier=StubClassifier(),
                     db=db, contact_db=db)
    return app, app.test_client()


class GroupsFileTest(unittest.TestCase):
    rows = read_csv("species_groups.csv")

    def test_the_columns(self):
        with open(ROOT / "db" / "species_groups.csv", encoding="utf-8") as f:
            self.assertEqual(f.readline().strip(), "scientific_name,group")

    def test_all_40_species_are_present_exactly_once(self):
        names = [r["scientific_name"] for r in self.rows]
        self.assertEqual(len(names), 40)
        self.assertEqual(len(set(names)), 40)
        self.assertEqual(set(names), set(SEED_NAMES))

    def test_every_group_is_mammals_birds_or_reptiles(self):
        for r in self.rows:
            self.assertIn(r["group"], GROUPS, r)

    def test_the_grouping_is_the_one_that_was_decided(self):
        by = {r["scientific_name"]: r["group"] for r in self.rows}
        self.assertEqual({n for n, g in by.items() if g == "Birds"}, BIRDS)
        self.assertEqual({n for n, g in by.items() if g == "Reptiles"}, REPTILES)
        self.assertEqual(sum(1 for g in by.values() if g == "Mammals"), 24)

    def test_loader_and_merge(self):
        groups = species.load_groups(ROOT / "db" / "species_groups.csv")
        self.assertEqual(len(groups), 40)
        merged = species.merge_groups({"Naja kaouthia": {}, "Not listed": {}}, groups)
        self.assertEqual(merged["Naja kaouthia"]["group"], "Reptiles")
        self.assertIsNone(merged["Not listed"]["group"])
        self.assertEqual(species.load_groups(ROOT / "db" / "missing.csv"), {})

    def test_an_unknown_group_is_dropped(self):
        merged = species.merge_groups({"A b": {}}, {"A b": "Fish"})
        self.assertIsNone(merged["A b"]["group"])


class GuideRouteTest(unittest.TestCase):
    def test_the_answer_has_every_species_with_the_agreed_keys(self):
        _, c = make()
        r = c.get("/api/species/guide")
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertEqual(body["count"], 40)
        self.assertEqual(set(body), {"count", "species"})
        self.assertEqual({s["scientific_name"] for s in body["species"]}, set(SEED_NAMES))
        for s in body["species"]:
            self.assertEqual(set(s), ENTRY_KEYS, s["scientific_name"])

    def test_the_group_is_public_text_in_the_answer(self):
        _, c = make()
        by = {s["scientific_name"]: s["group"] for s in c.get("/api/species/guide").get_json()["species"]}
        self.assertEqual(by["Naja kaouthia"], "Reptiles")
        self.assertEqual(by["Buceros bicornis"], "Birds")
        self.assertEqual(by["Bos gaurus"], "Mammals")
        self.assertTrue(all(g in GROUPS for g in by.values()))

    def test_sorted_by_common_name(self):
        _, c = make()
        names = [(s["common_name"] or s["scientific_name"]).lower() for s in c.get("/api/species/guide").get_json()["species"]]
        self.assertEqual(names, sorted(names))

    def test_status_codes_text_and_look_alikes(self):
        _, c = make()
        rows = c.get("/api/species/guide").get_json()["species"]
        known = {s["scientific_name"] for s in rows}
        for s in rows:
            self.assertIn(s["iucn_status"], CODES)
            self.assertTrue(s["description"], s["scientific_name"])
            self.assertTrue(s["habitat"], s["scientific_name"])
            self.assertTrue(s["diet"], s["scientific_name"])
            self.assertTrue(s["links"]["iucn_redlist"].startswith("https://"))
            self.assertTrue(s["links"]["inaturalist"].startswith("https://"))
            if s["look_alike"]:
                self.assertIn(s["look_alike"]["scientific_name"], known)
                self.assertEqual(set(s["look_alike"]), {"scientific_name", "common_name", "note"})

    def test_nothing_private_is_in_the_answer(self):
        _, c = make()
        raw = c.get("/api/species/guide").get_data(as_text=True).lower()
        for word in ("latitude", "longitude", '"lat"', '"lon"', "exact", "token", "email", "contact_id", "scan_id", "alert"):
            self.assertNotIn(word, raw)

    def test_etag_and_not_modified(self):
        _, c = make()
        first = c.get("/api/species/guide")
        etag = first.headers["ETag"]
        self.assertTrue(etag)
        self.assertEqual(first.headers["Cache-Control"], "no-cache")          # not the blanket no-store of other JSON
        again = c.get("/api/species/guide", headers={"If-None-Match": etag})
        self.assertEqual(again.status_code, 304)
        self.assertEqual(c.get("/api/species/guide").headers["ETag"], etag)    # the same data gives the same tag

    def test_other_json_answers_stay_no_store(self):
        _, c = make()
        self.assertEqual(c.get("/api/health").headers["Cache-Control"], "no-store")
        self.assertEqual(c.get("/api/species").headers["Cache-Control"], "no-store")

    def test_with_a_database_its_status_and_text_win_but_the_group_still_comes_from_the_csv(self):
        table = {n: {"id": i, "common_name": "Db " + n, "iucn_status": "EN", "description": "From the database.",
                     "habitat": "Db habitat.", "diet": "Db diet.", "look_alike": None, "look_alike_note": None, "look_alike_common_name": None}
                 for i, n in enumerate(SEED_NAMES, 1)}
        _, c = make(FakeDb(species=table))
        rows = c.get("/api/species/guide").get_json()["species"]
        self.assertTrue(all(s["iucn_status"] == "EN" and s["description"] == "From the database." for s in rows))
        self.assertTrue(all(s["group"] in GROUPS for s in rows))
        self.assertIsNone(rows[0]["look_alike"])

    def test_a_database_failure_is_a_503_without_details(self):
        class Broken(FakeDb):
            def species_info(self, conn, names):
                raise RuntimeError("secret connection string")

        _, c = make(Broken(species={}))
        r = c.get("/api/species/guide")
        self.assertEqual(r.status_code, 503)
        self.assertNotIn("secret", r.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
