"""The app's inference must agree with the saved evaluation of the same run: 20 test photos (seed 42) from
results/runs/r50_ft40_s42/test_predictions.csv go through app/inference.py on the CPU. Labels must match exactly and
the calibrated confidence within 0.01 (the file used the GPU and a slightly different temperature)."""

import os
import random
import sys
import unittest
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"          # CPU only: a training queue may be using the GPU

import pandas as pd
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.inference import Classifier  # noqa: E402

RUN = "r50_ft40_s42"
SPLITS = ROOT / "data" / "splits_40.csv"
BUNDLE = ROOT / "app" / "model" / RUN
PREDICTIONS = ROOT / "results" / "runs" / RUN / "test_predictions.csv"
N_PHOTOS = 20
TOLERANCE = 0.01


class ParityTest(unittest.TestCase):
    def test_app_matches_saved_predictions(self):
        for needed in (BUNDLE / "weights.pt", PREDICTIONS, SPLITS):
            if not needed.exists():
                self.skipTest(f"file not found: {needed} (weights: see README, Model weights)")
        pred = pd.read_csv(PREDICTIONS, dtype={"observation_id": str}, keep_default_na=False)
        splits = pd.read_csv(SPLITS, dtype=str, keep_default_na=False)
        test_ids = set(splits.loc[splits["split"] == "test", "observation_id"])
        rows = random.Random(42).sample(range(len(pred)), N_PHOTOS)
        sample = pred.iloc[sorted(rows)]
        absent = [r["local_path"] for _, r in sample.iterrows() if not (ROOT / r["local_path"]).exists()]
        if absent:
            self.skipTest(f"{len(absent)} of {N_PHOTOS} photos not found in data/raw, for example {ROOT / absent[0]}")
        self.assertTrue(set(sample["observation_id"]) <= test_ids,
                        "a sampled photo is not in the test split of data/splits_40.csv")
        clf = Classifier(BUNDLE)
        self.assertEqual(len(clf.classes), 40)
        self.assertEqual(clf.calibration["splits_file"], "data/splits_40.csv")
        has_conf = "confidence_calibrated" in pred.columns

        label_mismatches, worst = [], 0.0
        for _, r in sample.iterrows():
            with Image.open(ROOT / r["local_path"]) as img:
                out = clf.predict(img, top_k=3)
            top = out["top_k"][0]
            if top["species"] != r["pred_species"] or clf.classes.index(top["species"]) != int(r["pred_label"]):
                label_mismatches.append((r["observation_id"], top["species"], r["pred_species"]))
            if has_conf:
                worst = max(worst, abs(top["probability"] - float(r["confidence_calibrated"])))
            self.assertAlmostEqual(sum(t["probability"] for t in out["top_k"]) <= 1.0 + 1e-6, True)

        print(f"\nparity: {N_PHOTOS} photos, label mismatches {len(label_mismatches)}, "
              f"largest confidence difference {worst:.5f} (limit {TOLERANCE}), "
              f"confidence column present: {has_conf}")
        self.assertEqual(label_mismatches, [], "predicted labels differ from the saved file")
        if has_conf:
            self.assertLessEqual(worst, TOLERANCE)


if __name__ == "__main__":
    unittest.main()
