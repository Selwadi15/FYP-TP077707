"""Tests for the species information on the result card (FR-04) and the reasons in /api/predict (FR-09)."""

import csv
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app, species, species_info  # noqa: E402
from tests.test_app import SPECIES, StubClassifier  # noqa: E402
from tests.test_contacts import EXACT_LAT, EXACT_LON, FakeDb, post_photo  # noqa: E402

OTHER = "Bos gaurus"
BASE_KEYS = {"status", "top_k", "threshold", "model_version", "common_name", "iucn_status", "alert_triggered",
             "scan_id", "ood_score", "location_used", "correction_token"}
TABLE = {
    SPECIES: {"id": 1, "common_name": "Bornean orangutan", "iucn_status": "CR",
              "description": "A large red ape.", "habitat": "Lowland rainforest.", "diet": "Mostly fruit.",
              "look_alike": OTHER, "look_alike_common_name": "Gaur", "look_alike_note": "The orangutan has long arms."},
    OTHER: {"id": 2, "common_name": "Gaur", "iucn_status": "VU", "description": None, "habitat": None,
            "look_alike": None, "look_alike_common_name": None, "look_alike_note": None},
}


class EntropyStub(StubClassifier):
    """Predicts self.species first and reports an entropy, like the real classifier."""
    entropy = 0.2
    species = SPECIES

    def predict(self, img, top_k=3):
        p = self.probability
        second = OTHER if self.species == SPECIES else SPECIES
        top = [{"species": self.species, "probability": p}, {"species": second, "probability": 1 - p}]
        return {"status": "confirmed" if p >= self.threshold else "unconfirmed", "top_k": top[:top_k],
                "threshold": self.threshold, "model_version": self.version, "ood_score": None,
                "entropy": self.entropy}


def make_app(table=None, **overrides):
    db = FakeDb(species=TABLE if table is None else table)
    clf = EntropyStub()
    app = create_app({"DATABASE_URL": None, "DATABASE_URL_CONTACT": None, **overrides}, classifier=clf, db=db,
                     contact_db=db)
    return app, app.test_client(), clf


class LinksAndMeaningTest(unittest.TestCase):
    def test_links_come_from_the_scientific_name(self):
        links = species_info.external_links("Pongo pygmaeus")
        self.assertEqual(links["iucn_redlist"], "https://www.iucnredlist.org/search?query=Pongo%20pygmaeus&searchType=species")
        self.assertEqual(links["inaturalist"], "https://www.inaturalist.org/search?q=Pongo%20pygmaeus")

    def test_links_are_encoded_and_use_no_identifier(self):
        links = species_info.external_links("Odd name&x=1 #y")
        for url in links.values():
            self.assertTrue(url.startswith("https://"))
            self.assertNotIn(" ", url)
            self.assertNotIn("&x=1", url.split("?", 1)[1].replace("&searchType=species", ""))
            self.assertNotIn("/taxa/", url)

    def test_every_iucn_code_has_a_plain_meaning(self):
        self.assertEqual(species_info.IUCN_MEANINGS["VU"], "Vulnerable: faces a high risk of extinction in the wild.")
        names = {"EX": "Extinct", "EW": "Extinct in the wild", "CR": "Critically Endangered", "EN": "Endangered",
                 "VU": "Vulnerable", "NT": "Near Threatened", "LC": "Least Concern", "DD": "Data Deficient",
                 "NE": "Not Evaluated"}
        for code, name in names.items():
            self.assertTrue(species_info.IUCN_MEANINGS[code].startswith(name + ": "), code)
            self.assertNotIn("\u2014", species_info.IUCN_MEANINGS[code])


class SpeciesCardTest(unittest.TestCase):
    def test_a_species_with_empty_info_shows_only_what_exists(self):
        card = species_info.species_card("Bos gaurus", {"iucn_status": "VU", "description": None, "habitat": "  ", "diet": " ",
                                                         "look_alike": None, "look_alike_note": ""})
        self.assertEqual(set(card), {"scientific_name", "links", "iucn"})
        self.assertEqual(card["iucn"]["code"], "VU")

    def test_a_species_with_nothing_still_gets_its_links(self):
        card = species_info.species_card("Bos gaurus", None)
        self.assertEqual(set(card), {"scientific_name", "links"})
        self.assertEqual(set(species_info.species_card("Bos gaurus", {"iucn_status": "XX"})), {"scientific_name", "links"})

    def test_all_the_text_is_included_when_it_exists(self):
        card = species_info.species_card(SPECIES, TABLE[SPECIES])
        self.assertEqual((card["description"], card["habitat"]), ("A large red ape.", "Lowland rainforest."))
        self.assertEqual(card["diet"], "Mostly fruit.")
        self.assertEqual(card["look_alike"], {"scientific_name": OTHER, "common_name": "Gaur",
                                              "note": "The orangutan has long arms."})

    def test_a_note_without_a_named_look_alike_is_kept(self):
        card = species_info.species_card("X y", {"look_alike_note": "Tell it by its tail."})
        self.assertEqual(card["look_alike"], {"scientific_name": None, "common_name": None, "note": "Tell it by its tail."})


class LoaderTest(unittest.TestCase):
    def test_load_info_reads_text_and_turns_empty_cells_into_none(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "info.csv"
            path.write_text("scientific_name,description,habitat,diet,look_alike,look_alike_note\n"
                            "Species a,A text,,Some fruit,Species b,A note\nSpecies b,,,,,\n", encoding="utf-8")
            info = species.load_info(path)
        self.assertEqual(info["Species a"], {"description": "A text", "habitat": None, "diet": "Some fruit", "look_alike": "Species b",
                                             "look_alike_note": "A note"})
        self.assertEqual(info["Species b"], {"description": None, "habitat": None, "diet": None, "look_alike": None,
                                             "look_alike_note": None})
        self.assertEqual(species.load_info(Path("missing.csv")), {})

    def test_merge_adds_the_look_alike_common_name(self):
        seed = {"A a": {"common_name": "Alpha", "iucn_status": "LC"}, "B b": {"common_name": "Beta", "iucn_status": "VU"}}
        merged = species.merge_info(seed, {"A a": {"description": "d", "habitat": None, "look_alike": "B b",
                                                  "look_alike_note": "n"}})
        self.assertEqual(merged["A a"]["look_alike_common_name"], "Beta")
        self.assertIsNone(merged["B b"]["description"])
        self.assertIsNone(merged["B b"]["look_alike_common_name"])

    def test_the_species_info_file_matches_the_seed_species(self):
        with open(ROOT / "db" / "species_info.csv", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            self.assertEqual(reader.fieldnames, ["scientific_name", "description", "habitat", "diet", "look_alike",
                                               "look_alike_note"])
            rows = list(reader)
        with open(ROOT / "db" / "seed_species.csv", newline="", encoding="utf-8") as f:
            seed_names = [r["scientific_name"] for r in csv.DictReader(f)]
        names = [r["scientific_name"] for r in rows]
        self.assertEqual(sorted(names), sorted(seed_names))         # the file can be in any order
        self.assertEqual(len(set(names)), 40)
        for r in rows:                                                  # every species has diet text, with no '?' left in it
            self.assertTrue(r["diet"].strip(), r["scientific_name"])
            self.assertNotIn("?", r["diet"], r["scientific_name"])
            if r["look_alike"].strip():
                self.assertIn(r["look_alike"].strip(), names, r["scientific_name"])
                self.assertNotEqual(r["look_alike"].strip(), r["scientific_name"])


class ResponseShapeTest(unittest.TestCase):
    def test_a_confirmed_result_carries_the_species_info(self):
        _, c, _ = make_app()
        body = post_photo(c).get_json()
        self.assertEqual(body["status"], "confirmed")
        self.assertEqual(set(body), BASE_KEYS | {"species_info"})
        card = body["species_info"]
        self.assertEqual(card["iucn"]["meaning"], "Critically Endangered: faces an extremely high risk of extinction in the wild.")
        self.assertEqual((card["description"], card["habitat"]), ("A large red ape.", "Lowland rainforest."))
        self.assertEqual(card["diet"], "Mostly fruit.")
        self.assertEqual(card["look_alike"]["common_name"], "Gaur")
        self.assertIn("Pongo%20pygmaeus", card["links"]["iucn_redlist"])
        self.assertNotIn("reasons", body)
        self.assertNotIn("tip", body)

    def test_a_confirmed_species_with_empty_info_still_works(self):
        _, c, clf = make_app()
        clf.species = OTHER                                                        # its text columns are all empty
        body = post_photo(c).get_json()
        self.assertEqual(body["status"], "confirmed")
        self.assertEqual(set(body["species_info"]), {"scientific_name", "links", "iucn"})
        self.assertEqual(body["species_info"]["iucn"]["code"], "VU")

    def test_a_species_missing_from_the_table_falls_back_to_the_seed_file(self):
        # the table has no rows at all, and the species text of the real CSV is not read, so the test does not depend on it
        _, c, _ = make_app(table={}, SPECIES_INFO_CSV=Path("no_such_species_info.csv"))
        body = post_photo(c).get_json()
        self.assertEqual(body["status"], "confirmed")
        self.assertEqual(set(body["species_info"]), {"scientific_name", "links", "iucn"})   # status from db/seed_species.csv

    def test_an_unconfirmed_result_carries_reasons_and_a_tip(self):
        _, c, clf = make_app()
        clf.probability = 0.5                                                      # top two are 0.5 and 0.5, a look-alike pair
        body = post_photo(c).get_json()
        self.assertEqual(body["status"], "unconfirmed")
        self.assertEqual(set(body), BASE_KEYS | {"reason", "reasons", "tip"})
        self.assertEqual(body["reason"], "confidence_below_threshold")
        codes = [r["code"] for r in body["reasons"]]
        self.assertEqual(codes[0], "low_confidence")
        self.assertIn("look_alike_pair", codes)
        self.assertIn("close_call", codes)
        self.assertTrue(all(isinstance(r["text"], str) and r["text"] for r in body["reasons"]))
        self.assertIn("The orangutan has long arms.", " ".join(r["text"] for r in body["reasons"]))
        self.assertIn("side view", body["tip"])
        self.assertNotIn("species_info", body)

    def test_unconfirmed_without_look_alike_data_gives_the_plain_reason(self):
        _, c, clf = make_app(table={SPECIES: {"id": 1, "common_name": "Bornean orangutan", "iucn_status": "CR"},
                                    OTHER: {"id": 2, "common_name": "Gaur", "iucn_status": "VU"}})
        clf.probability = 0.66                                                     # below the 0.7 threshold of the stub
        body = post_photo(c).get_json()
        self.assertEqual([r["code"] for r in body["reasons"]], ["low_confidence"])
        self.assertTrue(body["tip"])

    def test_the_thresholds_are_settings(self):
        _, c, clf = make_app(REASON_MARGIN=0.0)
        clf.probability = 0.5
        body = post_photo(c).get_json()
        self.assertNotIn("close_call", [r["code"] for r in body["reasons"]])

    def test_without_a_database_the_text_comes_from_the_csv(self):
        clf = EntropyStub()
        app = create_app({"DATABASE_URL": None, "DATABASE_URL_CONTACT": None}, classifier=clf)
        app.extensions["wildlife"]["seed"][SPECIES] = {"common_name": "Bornean orangutan", "iucn_status": "CR",
                                                       "description": "From the CSV.", "habitat": None,
                                                       "look_alike": None, "look_alike_note": None}
        body = post_photo(app.test_client()).get_json()
        self.assertEqual(body["species_info"]["description"], "From the CSV.")
        self.assertNotIn("habitat", body["species_info"])


class PublicResponsesStayPrivateTest(unittest.TestCase):
    def test_the_new_fields_add_no_location_or_alert_information(self):
        _, c, clf = make_app()
        with_gps = post_photo(c, gps_approved="true", lat=str(EXACT_LAT), lon=str(EXACT_LON))
        clf.probability = 0.5
        unconfirmed = post_photo(c, gps_approved="true", lat=str(EXACT_LAT), lon=str(EXACT_LON))
        for r in (with_gps, unconfirmed):
            raw = r.get_data(as_text=True)
            for needle in (str(EXACT_LAT), str(EXACT_LON), "3.13", "101.68", "exact", '"lat"', '"lon"'):
                self.assertNotIn(needle, raw, needle)
        # the same fields appear whether or not a location was shared
        clf.probability = 0.9
        without_gps = post_photo(c).get_json()
        self.assertEqual(set(with_gps.get_json()), set(without_gps))
        self.assertEqual(with_gps.get_json()["species_info"], without_gps["species_info"])

    def test_a_confirmed_response_has_no_alert_wording_beyond_the_existing_field(self):
        _, c, _ = make_app()
        raw = json.dumps(post_photo(c).get_json())
        self.assertNotIn("alert", raw.replace("alert_triggered", ""))


if __name__ == "__main__":
    unittest.main()
