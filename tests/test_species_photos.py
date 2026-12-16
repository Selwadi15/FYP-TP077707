"""Tests for the species display photos: app/static/species, db/species_photo_credits.csv and the guide's photo field."""

import csv
import io
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from app import species  # noqa: E402
from tests.test_guide import ENTRY_KEYS, PHOTO_KEYS, SEED_NAMES, make  # noqa: E402

PHOTOS = ROOT / "app" / "static" / "species"
CREDITS = ROOT / "db" / "species_photo_credits.csv"
LICENCES = {"CC0", "CC-BY", "CC-BY-SA", "CC-BY-NC"}
OBS = re.compile(r"^https://www\.inaturalist\.org/observations/\d+$")
MAIN_PX, MAIN_BYTES, THUMB_PX, THUMB_BYTES, FOLDER_BYTES = 800, 250 * 1024, 240, 20 * 1024, 8 * 1024 * 1024


def credit_rows():
    with open(CREDITS, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def files():
    return sorted(PHOTOS.glob("*.jpg"))


class FilesAndCreditsTest(unittest.TestCase):
    def test_every_credit_row_has_both_files_and_every_file_has_one_row(self):
        rows = credit_rows()
        names = [r["scientific_name"] for r in rows]
        self.assertEqual(len(names), len(set(names)), "a species has two credit rows")
        self.assertTrue(set(names) <= set(SEED_NAMES))
        expected = {f"{species.photo_slug(n)}{s}.jpg" for n in names for s in ("", "_thumb")}
        self.assertEqual({p.name for p in files()}, expected)

    def test_the_credit_fields(self):
        for r in credit_rows():
            self.assertEqual(list(r), ["scientific_name", "observer", "license", "observation_url"])
            self.assertIn(r["license"], LICENCES, r["scientific_name"])
            self.assertRegex(r["observation_url"], OBS)
            self.assertTrue(r["observer"].strip(), r["scientific_name"])

    def test_sizes_are_within_the_stated_limits(self):
        for p in files():
            thumb = p.stem.endswith("_thumb")
            with Image.open(p) as im:
                self.assertLessEqual(max(im.size), THUMB_PX if thumb else MAIN_PX, p.name)
            self.assertLessEqual(p.stat().st_size, THUMB_BYTES if thumb else MAIN_BYTES, p.name)
        self.assertLessEqual(sum(p.stat().st_size for p in files()), FOLDER_BYTES)

    def test_no_exif_or_other_metadata_in_any_jpeg(self):
        for p in files():
            data = p.read_bytes()
            self.assertEqual(data[:2], b"\xff\xd8", p.name)
            i = 2
            while i < len(data) - 4:                            # walk the marker segments until the image data starts
                self.assertEqual(data[i], 0xFF, p.name)
                marker = data[i + 1]
                if marker == 0xDA:
                    break
                self.assertFalse(0xE1 <= marker <= 0xEF or marker == 0xFE, f"{p.name} has metadata segment {marker:#x}")
                i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
            with Image.open(p) as im:
                self.assertFalse(im.getexif(), p.name)


class LoadPhotosTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.csv = self.dir / "credits.csv"

    def tearDown(self):
        self.tmp.cleanup()

    def jpeg(self, name, colour="green"):
        buf = io.BytesIO()
        Image.new("RGB", (40, 30), colour).save(buf, "JPEG")
        (self.dir / name).write_bytes(buf.getvalue())

    def write(self, rows):
        with open(self.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["scientific_name", "observer", "license", "observation_url"])
            w.writerows(rows)

    ROW = ["Bos gaurus", "iNaturalist user 7", "CC-BY-NC", "https://www.inaturalist.org/observations/123"]

    def test_a_species_with_both_files_gets_a_photo(self):
        self.jpeg("bos_gaurus.jpg"); self.jpeg("bos_gaurus_thumb.jpg")
        self.write([self.ROW])
        p = species.load_photos(self.dir, self.csv)["Bos gaurus"]
        self.assertEqual(set(p), PHOTO_KEYS)
        self.assertEqual(p["credit"], "Photo: iNaturalist user 7, CC BY-NC")
        self.assertEqual(p["credit_url"], self.ROW[3])
        self.assertRegex(p["image"], r"^/static/species/bos_gaurus\.jpg\?v=[0-9a-f]{8}$")
        self.assertRegex(p["thumb"], r"^/static/species/bos_gaurus_thumb\.jpg\?v=[0-9a-f]{8}$")

    def test_the_version_follows_the_file_contents(self):
        self.jpeg("bos_gaurus.jpg"); self.jpeg("bos_gaurus_thumb.jpg")
        self.write([self.ROW])
        a = species.load_photos(self.dir, self.csv)["Bos gaurus"]["image"]
        self.jpeg("bos_gaurus.jpg", "red")
        self.assertNotEqual(a, species.load_photos(self.dir, self.csv)["Bos gaurus"]["image"])

    def test_a_missing_file_gives_no_photo(self):
        self.jpeg("bos_gaurus.jpg")                              # the thumbnail is missing
        self.write([self.ROW])
        self.assertEqual(species.load_photos(self.dir, self.csv), {})

    def test_a_bad_licence_or_url_gives_no_photo(self):
        self.jpeg("bos_gaurus.jpg"); self.jpeg("bos_gaurus_thumb.jpg")
        self.write([self.ROW[:2] + ["CC-BY-ND", self.ROW[3]]])
        self.assertEqual(species.load_photos(self.dir, self.csv), {})
        self.write([self.ROW[:3] + ["http://example.com/x"]])
        self.assertEqual(species.load_photos(self.dir, self.csv), {})

    def test_no_credits_file_gives_no_photos(self):
        self.assertEqual(species.load_photos(self.dir, self.dir / "none.csv"), {})


class GuidePhotoTest(unittest.TestCase):
    def test_the_photo_field_is_whitelisted_and_null_without_a_photo(self):
        app, c = make()
        have = set(app.extensions["wildlife"]["photos"])
        self.assertEqual(have, {r["scientific_name"] for r in credit_rows()})
        for s in c.get("/api/species/guide").get_json()["species"]:
            self.assertEqual(set(s), ENTRY_KEYS)
            if s["scientific_name"] in have:
                self.assertEqual(set(s["photo"]), PHOTO_KEYS)
                self.assertTrue(s["photo"]["credit"].startswith("Photo: "))
            else:
                self.assertIsNone(s["photo"])

    def test_no_photo_in_the_answer_when_the_files_are_missing(self):
        app, c = make()
        app.extensions["wildlife"]["photos"] = {}
        self.assertTrue(all(s["photo"] is None for s in c.get("/api/species/guide").get_json()["species"]))

    def test_width_and_height_are_those_of_the_main_file(self):
        app, c = make()
        for s in c.get("/api/species/guide").get_json()["species"]:
            if s["photo"]:
                with Image.open(PHOTOS / f"{species.photo_slug(s['scientific_name'])}.jpg") as im:
                    self.assertEqual((s["photo"]["width"], s["photo"]["height"]), im.size, s["scientific_name"])

    def test_the_photo_urls_are_served(self):
        _, c = make()
        s = next(x for x in c.get("/api/species/guide").get_json()["species"] if x["photo"])
        for key in ("image", "thumb"):
            r = c.get(s["photo"][key])
            r.close()
            self.assertEqual((r.status_code, r.mimetype), (200, "image/jpeg"))


if __name__ == "__main__":
    unittest.main()
