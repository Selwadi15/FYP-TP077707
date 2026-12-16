"""Tests for the reasons of an unconfirmed result (app/reasons.py, FR-09)."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import reasons  # noqa: E402

THRESHOLD = 0.66
LOOKUPS = {
    "Species a": {"common_name": "Alpha", "look_alike": "Species b", "look_alike_note": "Alpha has a white throat."},
    "Species b": {"common_name": "Beta", "look_alike": None, "look_alike_note": None},
    "Species c": {"common_name": "Gamma", "look_alike": None, "look_alike_note": None},
}


def top(p1, p2=None, p3=None, order=("Species a", "Species b", "Species c")):
    ps = [p for p in (p1, p2, p3) if p is not None]
    return [{"species": s, "probability": p} for s, p in zip(order, ps)]


def codes(result):
    return [r["code"] for r in result]


class ReasonRulesTest(unittest.TestCase):
    def test_a_confirmed_result_has_no_reasons(self):
        self.assertEqual(reasons.explain(top(0.80, 0.10), THRESHOLD, 0.2, LOOKUPS), [])
        self.assertEqual(reasons.explain(top(THRESHOLD, 0.2), THRESHOLD, 0.2, LOOKUPS), [])     # at the threshold: confirmed
        self.assertEqual(reasons.explain([], THRESHOLD), [])

    def test_low_confidence_only(self):
        result = reasons.explain(top(0.50, 0.05, 0.03), THRESHOLD, 0.2, LOOKUPS)
        self.assertEqual(codes(result), ["low_confidence"])
        self.assertIn("50%", result[0]["text"])
        self.assertIn("66%", result[0]["text"])

    def test_close_call(self):
        result =reasons.explain(top(0.45, 0.40, order=("Species a", "Species c", "Species b")), THRESHOLD, 0.2, LOOKUPS)
        self.assertEqual(codes(result), ["low_confidence", "close_call"])
        self.assertIn("Alpha", result[1]["text"])
        self.assertIn("Gamma", result[1]["text"])
        self.assertIn("45%", result[1]["text"])

    def test_close_call_margin_is_strict_and_needs_a_real_second_guess(self):
        self.assertIn("close_call", codes(reasons.explain(top(0.45, 0.31, order=("Species a", "Species c")), THRESHOLD, 0.2, LOOKUPS)))
        self.assertNotIn("close_call", codes(reasons.explain(top(0.45, 0.30, order=("Species a", "Species c")), THRESHOLD, 0.2, LOOKUPS)))
        self.assertNotIn("close_call", codes(reasons.explain(top(0.12, 0.05, order=("Species a", "Species c")), THRESHOLD, 0.2, LOOKUPS)))

    def test_look_alike_pair_in_either_order(self):
        forward = reasons.explain(top(0.45, 0.30), THRESHOLD, 0.2, LOOKUPS)                      # a first, a names b
        self.assertIn("look_alike_pair", codes(forward))
        backward = reasons.explain(top(0.45, 0.30, order=("Species b", "Species a")), THRESHOLD, 0.2, LOOKUPS)
        self.assertIn("look_alike_pair", codes(backward))                                         # b first, a names b
        pair = [r for r in backward if r["code"] == "look_alike_pair"][0]
        self.assertIn("Beta and Alpha look alike.", pair["text"])
        self.assertIn("Alpha has a white throat.", pair["text"])                                 # the note of either species

    def test_look_alike_pair_without_a_note_and_for_other_species(self):
        lookups = {**LOOKUPS, "Species a": {"common_name": "Alpha", "look_alike": "Species b", "look_alike_note": None}}
        pair = [r for r in reasons.explain(top(0.45, 0.30), THRESHOLD, 0.2, lookups) if r["code"] == "look_alike_pair"][0]
        self.assertEqual(pair["text"], "Alpha and Beta look alike.")
        self.assertNotIn("look_alike_pair", codes(reasons.explain(top(0.45, 0.30, order=("Species a", "Species c")), THRESHOLD, 0.2, LOOKUPS)))
        self.assertNotIn("look_alike_pair", codes(reasons.explain(top(0.45, 0.05), THRESHOLD, 0.2, LOOKUPS)))   # second guess too weak

    def test_spread_out(self):
        self.assertIn("spread_out", codes(reasons.explain(top(0.20, 0.10, 0.08), THRESHOLD, 0.70, LOOKUPS)))
        self.assertNotIn("spread_out", codes(reasons.explain(top(0.20, 0.10, 0.08), THRESHOLD, 0.10, LOOKUPS)))   # peaked
        self.assertNotIn("spread_out", codes(reasons.explain(top(0.20, 0.10, 0.08), THRESHOLD, None, LOOKUPS)))   # no entropy
        self.assertNotIn("spread_out", codes(reasons.explain(top(0.45, 0.10, 0.08), THRESHOLD, 0.90, LOOKUPS)))   # top above 0.40

    def test_all_cases_together_keep_their_order(self):
        result = reasons.explain(top(0.38, 0.36), THRESHOLD, 0.80, LOOKUPS)
        self.assertEqual(codes(result), ["low_confidence", "look_alike_pair", "close_call", "spread_out"])

    def test_settings_can_change_the_thresholds(self):
        loose = reasons.explain(top(0.45, 0.20, order=("Species a", "Species c")), THRESHOLD, 0.2, LOOKUPS, margin=0.30)
        self.assertIn("close_call", codes(loose))
        strict = reasons.explain(top(0.45, 0.40, order=("Species a", "Species c")), THRESHOLD, 0.2, LOOKUPS, margin=0.01)
        self.assertNotIn("close_call", codes(strict))

    def test_names_fall_back_to_the_scientific_name(self):
        result = reasons.explain(top(0.45, 0.40, order=("Unknown one", "Unknown two")), THRESHOLD, 0.2, {})
        self.assertIn("Unknown one", result[1]["text"])
        self.assertIn("Unknown two", result[1]["text"])

    def test_one_guess_only(self):
        self.assertEqual(codes(reasons.explain(top(0.5), THRESHOLD, 0.2, LOOKUPS)), ["low_confidence"])


class TipTest(unittest.TestCase):
    def test_the_most_specific_reason_picks_the_tip(self):
        self.assertEqual(reasons.tip_for([{"code": "low_confidence"}, {"code": "close_call"}]), reasons.TIPS["close_call"])
        everything = [{"code": c} for c in ("low_confidence", "look_alike_pair", "close_call", "spread_out")]
        self.assertEqual(reasons.tip_for(everything), reasons.TIPS["look_alike_pair"])
        self.assertEqual(reasons.tip_for([{"code": "spread_out"}, {"code": "low_confidence"}]), reasons.TIPS["spread_out"])

    def test_the_general_tip_is_the_fallback(self):
        self.assertEqual(reasons.tip_for([{"code": "low_confidence"}]), reasons.TIPS["low_confidence"])
        self.assertEqual(reasons.tip_for([]), reasons.TIPS["low_confidence"])

    def test_the_tips_cover_the_practical_advice(self):
        text = " ".join(reasons.TIPS.values()).lower()
        for word in ("closer", "whole animal", "side", "light"):
            self.assertIn(word, text)


class TextSafetyTest(unittest.TestCase):
    def test_no_text_mentions_places_alerts_or_uses_a_long_dash(self):
        result = reasons.explain(top(0.38, 0.36), THRESHOLD, 0.80, LOOKUPS)
        texts = [r["text"] for r in result] + list(reasons.TIPS.values())
        for t in texts:
            for banned in ("\u2014", "\u2013", "exact", "alert", "location", "gps", "lat", "lon"):
                self.assertNotIn(banned, t.lower() if banned.isalpha() else t, (banned, t))


if __name__ == "__main__":
    unittest.main()
