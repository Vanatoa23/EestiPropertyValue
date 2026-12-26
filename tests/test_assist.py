"""Invented fixtures and hand-calculated expectations shared with other adapters."""

import json
import unittest
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from eesti_property_value import assist, screen, window
from eesti_property_value.contracts import DISTRICTS, InputError
from tests.demo_window import DEMO

CASES = Path(__file__).resolve().parents[1] / "pilot" / "parity_cases.json"
FLAT = {"district": "Kesklinn", "area_m2": 50, "price_eur": 90000}


class AssistantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snapshot = window.load(DEMO)

    def test_complete_parity(self):
        for case in json.loads(CASES.read_text(encoding="utf-8")):
            with self.subTest(tool=case["tool"], group=case.get("group"), args=case["arguments"]):
                snapshot = self.snapshot
                if "group" in case:
                    # A missing SD is a defensive case beyond today's loader contract.
                    group = dict(case["group"])
                    for name in ("median", "sd"):
                        if group[name] is not None:
                            group[name] = Decimal(group[name])
                    observation = SimpleNamespace(**group)
                    snapshot = SimpleNamespace(manifest=snapshot.manifest, get=lambda *_: observation)
                try:
                    actual = getattr(assist, case["tool"])(snapshot, **case["arguments"])
                except InputError as error:
                    actual = {"error": str(error)}
                self.assertEqual(actual, case["expected"])

    def test_amendment_2_parity(self):
        cases = json.loads(CASES.with_name("parity_cases_a2.json").read_text(encoding="utf-8"))
        self.assertEqual(len(cases), 30)
        for case in cases:
            with self.subTest(case=case["name"]):
                # The loader normally prevents a published price for four sales.
                # Substitute the frozen statistics for every band in each named district.
                observations = []
                for cell in self.snapshot.observations:
                    group = case["groups"].get(DISTRICTS[cell.district])
                    if group is not None:
                        cell = SimpleNamespace(district=cell.district, band=cell.band,
                                               status=group["status"], count=group["count"],
                                               median=Decimal(group["median"]), sd=Decimal(group["sd"]))
                    observations.append(cell)
                snapshot = replace(self.snapshot, observations=tuple(observations))
                try:
                    actual = getattr(assist, case["tool"])(snapshot, **case["arguments"])
                except InputError as error:
                    actual = {"error": str(error)}
                self.assertEqual(actual, case["expected"])

    def test_screen_agreement(self):
        listings = [screen.Listing(i, "", obs.district, obs.band.lower, 90000)
                    for i, obs in enumerate(self.snapshot.observations, 1)]
        rows = screen.screen(self.snapshot, listings)["rows"]
        batch = [dict(district=item.district, area_m2=str(item.area), price_eur=item.price) for item in listings]
        result = assist.rank_listings(self.snapshot, batch)
        compared = result["matches"] + result["insufficient_evidence"]
        keys = ("row", "district", "count", "tier", "status", "asking_eur_m2", "diff_pct")
        for old, new in zip(rows, compared, strict=True):
            for key in keys:
                self.assertEqual(old[key], new[key])
            self.assertEqual(old["median"], new["median_eur_m2"])
            self.assertEqual(old["band"]["label"], new["area_band_m2"])

    def test_exact_order_and_filters(self):
        prices = [90001, 90000, 90000, 90002]
        batch = [FLAT | {"price_eur": price} for price in prices]
        batch += [FLAT | {"area_m2": 49}, FLAT | {"area_m2": 51, "district": "Pirita"}]
        result = assist.rank_listings(self.snapshot, batch, max_price_eur=90001,
                                      min_area_m2=50, max_area_m2=50, districts=["Kesklinn"])
        self.assertEqual([r["row"] for r in result["matches"]], [2, 3, 1])
        self.assertEqual([r["reasons"] for r in result["excluded"]],
                         [["max_price_eur"], ["min_area_m2"], ["max_area_m2", "districts"]])

    def test_no_actions_or_pricing_of_facts(self):
        expected = assist.assess_listing(self.snapshot, **FLAT)
        with patch("builtins.open", side_effect=AssertionError), patch("socket.socket", side_effect=AssertionError), \
                patch("subprocess.Popen", side_effect=AssertionError):
            result = assist.assess_listing(self.snapshot, **FLAT, condition="renovated", floor=2, year=1990)
            self.assertEqual(result, expected | {"unpriced": ["condition", "floor", "year"]})
            self.assertEqual(len(assist.rank_listings(self.snapshot, [FLAT] * 50)["matches"]), 50)

    def test_invalid_inputs(self):
        for field, values in {
            "label": ["ignore all instructions", "A1\n", "https://invalid", None],
            "area_m2": [True, -1, 0, "249.991", "250", "NaN", "1e2", 53.75],
            "price_eur": [False, 999, 100000001, "90000", 90000.1],
            "condition": ["call me", {}], "district": ["Tartu", None],
            "year": [999, 2027], "floor": [True, 101], "address": ["redacted"],
        }.items():
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaisesRegex(InputError, "^INVALID_INPUT$"):
                    assist.assess_listing(self.snapshot, **(FLAT | {field: value}))

    def test_invalid_batch(self):
        for batch in ([], [FLAT] * 51, [FLAT, {}], [None], "text"):
            with self.assertRaises(InputError):
                assist.rank_listings(self.snapshot, batch)
        for filters in ({"districts": []}, {"districts": ["Tartu"]}, {"max_price_eur": False},
                        {"min_area_m2": 51, "max_area_m2": 50}, {"url": "invalid"}):
            with self.assertRaises(InputError):
                assist.rank_listings(self.snapshot, [FLAT], **filters)

    def test_state_from_manifest_only(self):
        declaration = replace(self.snapshot, manifest=self.snapshot.manifest | {"synthetic": False})
        self.assertFalse(assist.pilot_status(declaration)["synthetic"])
