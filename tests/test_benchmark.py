import unittest
from decimal import Decimal

from eesti_property_value.benchmark import benchmark, find_district, illustrate, tier
from eesti_property_value.contracts import BANDS, QUARTERS, InputError, Observation, Quarter
from eesti_property_value.snapshot import Panel

MANIFEST = {"attribution": "Test source", "extracted_from_utc": "2000-01-01T00:00:00Z",
            "extracted_to_utc": "2000-01-01T00:00:00Z", "synthetic": True}


def obs(count=50, status="available"):
    if status == "missing":
        count = None
    values = {"median": Decimal("1250.00"), "mean": Decimal("1261.50"), "sd": Decimal("100.25")} if status == "available" else {}
    return Observation("0176", BANDS[0], QUARTERS[0], status, count, values.get("median"), values.get("mean"), values.get("sd"))


class TierTests(unittest.TestCase):
    def test_count_thresholds(self):
        self.assertEqual(tier(obs(count=5)), "sparse")
        self.assertEqual(tier(obs(count=19)), "sparse")
        self.assertEqual(tier(obs(count=20)), "limited")
        self.assertEqual(tier(obs(count=49)), "limited")
        self.assertEqual(tier(obs(count=50)), "descriptive")

    def test_withheld_whatever_the_count(self):
        for status in ("suppressed", "no_transactions", "missing"):
            self.assertEqual(tier(obs(count=0 if status == "no_transactions" else 99, status=status)), "withheld")


class FindDistrictTests(unittest.TestCase):
    def test_by_code_name_case_and_diacritics(self):
        self.assertEqual(find_district("0176"), "0176")
        self.assertEqual(find_district("Haabersti"), "0176")
        self.assertEqual(find_district("HAABERSTI"), "0176")
        self.assertEqual(find_district("pohja-tallinn"), "0614")
        self.assertEqual(find_district(" No\u0303MME "), "0524")  # the tilde as a separate character
        self.assertEqual(find_district("Musta\u0c00mae"), "0482")  # a combining mark of class zero
        self.assertEqual(find_district("Musta\u0345mae"), "0482")  # a mark that case folding turns into a letter

    def test_unknown_text(self):
        for text in ("nowhere", "", "176", "\uff10\uff11\uff17\uff16", "N\u00f5m me"):  # the fourth has full-width digits
            with self.subTest(text), self.assertRaises(InputError):
                find_district(text)


class IllustrateTests(unittest.TestCase):
    def test_half_up_to_1000(self):
        self.assertEqual(illustrate(Decimal("1250.00"), Decimal("10")), 13000)
        self.assertEqual(illustrate(Decimal("1249.99"), Decimal("10")), 12000)
        self.assertEqual(illustrate(Decimal("2000.00"), Decimal("50")), 100000)


class BenchmarkTests(unittest.TestCase):
    def panel(self, observation):
        return Panel(dict(MANIFEST), (observation,), "0" * 64)

    def test_withheld_result(self):
        result = benchmark(self.panel(obs(count=3, status="suppressed")), "0176", Decimal("10"), QUARTERS[0])
        self.assertIsNone(result["median"])
        self.assertIsNone(result["mean"])
        self.assertIsNone(result["sd"])
        self.assertIsNone(result["illustration_eur"])
        self.assertTrue(result["message"])

    def test_quarter_outside_coverage(self):
        for quarter in (Quarter(2017, 4), Quarter(2026, 1)):
            with self.assertRaises(InputError):
                benchmark(self.panel(obs()), "0176", Decimal("10"), quarter)


if __name__ == "__main__":
    unittest.main()
