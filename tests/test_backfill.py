"""Tests for the backfill rule (app/backfill.py). The SQL that fetches the candidates is not tested here."""

import os
import sys
import unittest
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import backfill  # noqa: E402

STATUSES = ("VU", "EN", "CR")


def row(**over):
    base = {"scan_id": 1, "age_hours": 2.0, "status": "confirmed", "iucn_status": "CR", "alerted": True,
            "duplicate_of": None, "already": False, "in_region": True}
    return {**base, **over}


class BackfillRuleTest(unittest.TestCase):
    def test_a_good_scan_is_included_and_each_condition_can_exclude_it(self):
        self.assertEqual(backfill.eligible([row()], 24, STATUSES), [1])
        for change in ({"status": "unconfirmed"}, {"iucn_status": "LC"}, {"iucn_status": "NT"}, {"iucn_status": None},
                       {"alerted": False}, {"duplicate_of": 5}, {"already": True}, {"in_region": False},
                       {"age_hours": 24.5}):
            self.assertEqual(backfill.eligible([row(**change)], 24, STATUSES), [], change)

    def test_the_window_edge_counts_and_zero_turns_it_off(self):
        self.assertEqual(backfill.eligible([row(age_hours=24.0)], 24, STATUSES), [1])
        self.assertEqual(backfill.eligible([row()], 0, STATUSES), [])
        self.assertEqual(backfill.eligible([row()], -1, STATUSES), [])

    def test_the_statuses_are_the_alert_rule(self):
        self.assertEqual(backfill.eligible([row(iucn_status="NT")], 24, STATUSES + ("NT",)), [1])

    def test_several_scans_keep_their_order(self):
        rows = [row(scan_id=3), row(scan_id=1, status="unconfirmed"), row(scan_id=2)]
        self.assertEqual(backfill.eligible(rows, 24, STATUSES), [3, 2])


if __name__ == "__main__":
    unittest.main()
