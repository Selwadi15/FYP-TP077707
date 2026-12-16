"""Tests for the routes and privacy rules with a stub classifier, plus one test that loads the default 40 species bundle."""

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app, images, privacy  # noqa: E402

SPECIES = "Pongo pygmaeus"            # in db/seed_species.csv, status empty there, so tests set it themselves


class StubClassifier:
    version = "stub"
    classes = [SPECIES, "Bos gaurus"]
    calibration = {"arch": "resnet50", "source_run": "stub", "splits_file": "data/splits.csv",
                   "temperature": 1.0, "threshold": 0.7}
    threshold = 0.7
    probability = 0.9

    def predict(self, img, top_k=3):
        p = self.probability
        top = [{"species": SPECIES, "probability": p}, {"species": "Bos gaurus", "probability": 1 - p}]
        return {"status": "confirmed" if p >= self.threshold else "unconfirmed", "top_k": top[:top_k],
                "threshold": self.threshold, "model_version": self.version, "ood_score": None}


def jpeg_bytes(size=(64, 48), exif=False):
    buf = io.BytesIO()
    im = Image.new("RGB", size, (120, 160, 90))
    if exif:
        ex = Image.Exif()
        ex[0x0112] = 6                           # orientation
        ex[0x010F] = "TestCamera"
        im.save(buf, "JPEG", exif=ex)
    else:
        im.save(buf, "JPEG")
    return buf.getvalue()


class AppTest(unittest.TestCase):
    def make(self, **overrides):
        clf = StubClassifier()
        app = create_app({"DATABASE_URL": None, **overrides}, classifier=clf)
        app.extensions["wildlife"]["seed"][SPECIES] = {"common_name": "Bornean orangutan", "iucn_status": "CR"}
        return app, app.test_client(), clf

    def post(self, client, data=None, photo=None, name="p.jpg", **form):
        fields = dict(form)
        fields["image"] = (io.BytesIO(photo if photo is not None else jpeg_bytes()), name)
        return client.post("/api/predict", data=fields, content_type="multipart/form-data")

    # routes
    def test_health_and_species_without_database(self):
        _, c, _ = self.make()
        h = c.get("/api/health").get_json()
        self.assertEqual((h["database"], h["num_classes"], h["model_version"]), ("disabled", 2, "stub"))
        s = c.get("/api/species").get_json()
        self.assertEqual(s["source"], "model classes")
        self.assertEqual(len(s["species"]), 2)

    def test_index_and_static_shell(self):
        _, c, _ = self.make()
        self.assertEqual(c.get("/").status_code, 200)
        sw = c.get("/sw.js")
        self.assertEqual((sw.status_code, sw.headers["Service-Worker-Allowed"]), (200, "/"))
        with c.get("/static/manifest.webmanifest") as manifest:
            self.assertIn("manifest", manifest.headers["Content-Type"])

    # upload validation
    def test_bad_uploads_give_400(self):
        _, c, _ = self.make()
        self.assertEqual(c.post("/api/predict", data={}, content_type="multipart/form-data").status_code, 400)
        self.assertEqual(self.post(c, photo=b"not an image").status_code, 400)
        self.assertEqual(self.post(c, photo=b"").status_code, 400)
        buf = io.BytesIO()
        Image.new("RGB", (8, 8)).save(buf, "GIF")
        self.assertEqual(self.post(c, photo=buf.getvalue(), name="a.jpg").status_code, 400)    # GIF is not allowed
        self.assertEqual(self.post(c, photo=jpeg_bytes()[:-200]).status_code, 400)             # truncated JPEG

    def test_png_and_webp_are_accepted(self):
        _, c, _ = self.make()
        for fmt in ("PNG", "WEBP"):
            buf = io.BytesIO()
            Image.new("RGBA" if fmt == "PNG" else "RGB", (32, 32)).save(buf, fmt)
            self.assertEqual(self.post(c, photo=buf.getvalue()).status_code, 200, fmt)

    def test_too_large_gives_413(self):
        _, c, _ = self.make(MAX_UPLOAD_BYTES=500)
        self.assertEqual(self.post(c, photo=jpeg_bytes((300, 300))).status_code, 413)

    def test_too_many_pixels_give_400(self):
        _, c, _ = self.make(MAX_IMAGE_PIXELS=100)
        self.assertEqual(self.post(c).status_code, 400)

    # alert rule
    def test_alert_needs_confirmed_and_threatened(self):
        _, c, clf = self.make()
        body = self.post(c).get_json()
        self.assertEqual((body["status"], body["iucn_status"], body["alert_triggered"]), ("confirmed", "CR", True))
        self.assertEqual(body["common_name"], "Bornean orangutan")
        clf.probability = 0.5                                                  # below the threshold
        body = self.post(c).get_json()
        self.assertEqual((body["status"], body["alert_triggered"], body["reason"]),
                         ("unconfirmed", False, "confidence_below_threshold"))

    def test_alert_statuses_come_from_config(self):
        app, c, _ = self.make()
        app.extensions["wildlife"]["seed"][SPECIES]["iucn_status"] = "NT"
        self.assertFalse(self.post(c).get_json()["alert_triggered"])           # NT is not in the default set
        app2, c2, _ = self.make(ALERT_STATUSES=("NT", "VU", "EN", "CR"))
        app2.extensions["wildlife"]["seed"][SPECIES]["iucn_status"] = "NT"
        self.assertTrue(self.post(c2).get_json()["alert_triggered"])

    def test_empty_status_never_alerts(self):
        app, c, _ = self.make()
        app.extensions["wildlife"]["seed"][SPECIES]["iucn_status"] = None
        self.assertFalse(self.post(c).get_json()["alert_triggered"])

    # location
    def test_location_ignored_unless_approved(self):
        _, c, _ = self.make()
        body = self.post(c, lat="3.139", lon="101.687").get_json()
        self.assertFalse(body["location_used"])
        body = self.post(c, lat="garbage", lon="x", gps_approved="false").get_json()      # not even parsed
        self.assertFalse(body["location_used"])
        body = self.post(c, lat="3.139", lon="101.687", gps_approved="true").get_json()
        self.assertTrue(body["location_used"])

    def test_bad_coordinates_when_approved_give_400(self):
        _, c, _ = self.make()
        for lat, lon in (("95", "10"), ("x", "10"), ("10", "200"), ("nan", "1"), ("10", "")):
            self.assertEqual(self.post(c, lat=lat, lon=lon, gps_approved="true").status_code, 400, (lat, lon))

    def test_response_never_contains_coordinates(self):
        _, c, _ = self.make()
        raw = self.post(c, lat="3.13912", lon="101.68734", gps_approved="true").get_data(as_text=True)
        for needle in ("3.13912", "101.68734", "exact", "lat", "lon"):
            if needle in ("lat", "lon"):
                self.assertNotIn(f'"{needle}"', raw)
            else:
                self.assertNotIn(needle, raw)

    # saved uploads
    def test_uploads_are_not_saved_by_default(self):
        with tempfile.TemporaryDirectory() as d:
            _, c, _ = self.make(UPLOAD_DIR=Path(d))
            self.post(c, photo=jpeg_bytes(exif=True))
            self.assertEqual(list(Path(d).iterdir()), [])

    def test_saved_upload_has_no_exif(self):
        with tempfile.TemporaryDirectory() as d:
            _, c, _ = self.make(UPLOAD_DIR=Path(d), SAVE_UPLOADS=True)
            self.post(c, photo=jpeg_bytes(exif=True))
            files = list(Path(d).iterdir())
            self.assertEqual(len(files), 1)
            with Image.open(files[0]) as im:
                self.assertEqual(len(im.getexif()), 0)
            self.assertNotIn(b"TestCamera", files[0].read_bytes())


class PrivacyTest(unittest.TestCase):
    def test_mask_is_cell_centre(self):
        lat, lon = privacy.mask_point(3.139, 101.6869, 0.1)
        self.assertAlmostEqual(lat, 3.15, places=6)
        self.assertAlmostEqual(lon, 101.65, places=6)
        # every point of the same cell gives the same masked point
        self.assertEqual(privacy.mask_point(3.101, 101.601, 0.1), privacy.mask_point(3.199, 101.699, 0.1))
        # never further than half a cell from the real point
        self.assertLessEqual(abs(lat - 3.139), 0.05 + 1e-9)
        self.assertLessEqual(abs(lon - 101.6869), 0.05 + 1e-9)

    def test_mask_handles_negative_and_edges(self):
        self.assertEqual(privacy.mask_point(-33.87, -70.52, 0.1), (-33.85, -70.55))
        lat, lon = privacy.mask_point(90.0, 180.0, 0.1)
        self.assertTrue(-90 <= lat <= 90 and -180 <= lon <= 180)

    def test_flags(self):
        self.assertTrue(all(privacy.parse_flag(v) for v in ("true", "TRUE", "1", "on", "yes")))
        self.assertFalse(any(privacy.parse_flag(v) for v in (None, "", "false", "0", "no", "maybe")))

    def test_decode_rejects_text_named_jpg(self):
        with self.assertRaises(images.ImageError):
            images.decode_upload(b"hello", 10 ** 6)


class DefaultBundleTest(unittest.TestCase):
    """The app as configured by default: the 40 species bundle, with a name and an IUCN status for every class."""

    @classmethod
    def setUpClass(cls):
        weights = ROOT / "app" / "model" / "r50_ft40_s42" / "weights.pt"
        if not weights.exists():
            raise unittest.SkipTest(f"model weights not found: {weights} (see README, Model weights)")
        cls.app = create_app({"DATABASE_URL": None})
        cls.client = cls.app.test_client()

    def test_default_bundle_is_the_40_species_model(self):
        health = self.client.get("/api/health").get_json()
        self.assertEqual((health["model_version"], health["num_classes"], health["database"]),
                         ("r50_ft40_s42", 40, "disabled"))
        clf = self.app.extensions["wildlife"]["classifier"]
        self.assertEqual(clf.calibration["splits_file"], "data/splits_40.csv")
        classes_file = ROOT / "results" / "classes_splits_40.json"
        self.assertEqual(clf.classes, json.loads(classes_file.read_text(encoding="utf-8")))

    def test_every_class_has_a_common_name_and_status(self):
        rows = self.client.get("/api/species").get_json()["species"]
        self.assertEqual(len(rows), 40)
        missing = [r["scientific_name"] for r in rows if not r["common_name"] or not r["iucn_status"]]
        self.assertEqual(missing, [])
        self.assertEqual({r["scientific_name"] for r in rows},
                         set(self.app.extensions["wildlife"]["classifier"].classes))

    def test_seed_statuses_drive_the_alert_set(self):
        status = {r["scientific_name"]: r["iucn_status"] for r in
                  self.client.get("/api/species").get_json()["species"]}
        threatened = {s for s, v in status.items() if v in ("VU", "EN", "CR")}
        self.assertEqual(status["Pongo pygmaeus"], "CR")
        self.assertEqual(status["Ratufa bicolor"], "NT")
        self.assertIn("Pongo pygmaeus", threatened)
        self.assertNotIn("Ratufa bicolor", threatened)


if __name__ == "__main__":
    unittest.main()
