import unittest
from datetime import date
from decimal import Decimal

from eesti_property_value.contracts import (
    BANDS,
    DISTRICTS,
    QUARTERS,
    DataError,
    InputError,
    Observation,
    Quarter,
    band_for_area,
    parse_area,
)


class BandTests(unittest.TestCase):
    def test_both_ends_of_every_band(self):
        ends = [
            ("10", BANDS[0]), ("29.99", BANDS[0]),
            ("30", BANDS[1]), ("40.99", BANDS[1]),
            ("41", BANDS[2]), ("54.99", BANDS[2]),
            ("55", BANDS[3]), ("69.99", BANDS[3]),
            ("70", BANDS[4]), ("249.99", BANDS[4]),
        ]
        for text, band in ends:
            with self.subTest(text=text):
                self.assertIs(band_for_area(Decimal(text)), band)

    def test_source_labels(self):
        self.assertEqual(
            [band.label for band in BANDS],
            ["10-29,99", "30-40,99", "41-54,99", "55-69,99", "70-249,99"],
        )

    def test_area_outside_all_bands(self):
        for text in ("9.99", "250", "0", "1000"):
            with self.subTest(text=text):
                with self.assertRaises(InputError):
                    band_for_area(Decimal(text))


class ParseAreaTests(unittest.TestCase):
    def test_accepted_forms(self):
        self.assertEqual(parse_area("48.5"), Decimal("48.5"))
        self.assertEqual(parse_area("48,5"), Decimal("48.5"))
        self.assertEqual(parse_area(" 48,50 "), Decimal("48.50"))
        self.assertEqual(parse_area("10"), Decimal("10"))
        self.assertEqual(parse_area("249.99"), Decimal("249.99"))

    def test_every_refused_kind(self):
        refused = [
            "+48.5", "-48,5", "1e2", "1E2", "NaN", "nan", "inf", "-inf",
            "1.234,5", "1,234.5", "48.5.6", "48,5,6", "abc", "", "   ",
            "48.505", "48,505", "9.99", "250", "250.00", "48 m2", "48,5 m²",
            "٤٨.٥",
        ]
        for text in refused:
            with self.subTest(text=text):
                with self.assertRaises(InputError):
                    parse_area(text)


class QuarterTests(unittest.TestCase):
    def test_parse_forms(self):
        expected = Quarter(2025, 4)
        for text in ("2025Q4", "2025 Q4", "2025q4", "2025 q4"):
            with self.subTest(text=text):
                self.assertEqual(Quarter.parse(text), expected)

    def test_parse_refused(self):
        for text in ("2025Q5", "2025Q0", "2025Q", "Q4", "20251Q", "2025-Q4", "abcd", ""):
            with self.subTest(text=text):
                with self.assertRaises(InputError):
                    Quarter.parse(text)

    def test_str(self):
        self.assertEqual(str(Quarter(2025, 4)), "2025Q4")

    def test_ordering(self):
        self.assertLess(Quarter(2024, 4), Quarter(2025, 1))
        self.assertLess(Quarter(2025, 1), Quarter(2025, 2))
        shuffled = [Quarter(2025, 2), Quarter(2024, 4), Quarter(2025, 1)]
        self.assertEqual(
            sorted(shuffled),
            [Quarter(2024, 4), Quarter(2025, 1), Quarter(2025, 2)],
        )

    def test_source_period_and_dates(self):
        q4 = Quarter(2025, 4)
        self.assertEqual(q4.source_period, "202510-202512")
        self.assertEqual(q4.first_day, date(2025, 10, 1))
        self.assertEqual(q4.last_day, date(2025, 12, 31))
        q1 = Quarter(2024, 1)
        self.assertEqual(q1.source_period, "202401-202403")
        self.assertEqual(q1.first_day, date(2024, 1, 1))
        self.assertEqual(q1.last_day, date(2024, 3, 31))
        self.assertEqual(Quarter(2024, 2).last_day, date(2024, 6, 30))
        self.assertEqual(Quarter(2023, 3).last_day, date(2023, 9, 30))


class RegistryTests(unittest.TestCase):
    def test_districts(self):
        self.assertEqual(
            list(DISTRICTS.items()),
            [
                ("0176", "Haabersti"),
                ("0298", "Kesklinn"),
                ("0339", "Kristiine"),
                ("0387", "Lasnamäe"),
                ("0482", "Mustamäe"),
                ("0524", "Nõmme"),
                ("0596", "Pirita"),
                ("0614", "Põhja-Tallinn"),
            ],
        )
        self.assertEqual(len(DISTRICTS), 8)

    def test_quarters(self):
        self.assertEqual(len(QUARTERS), 32)
        self.assertEqual(QUARTERS[0], Quarter(2018, 1))
        self.assertEqual(QUARTERS[-1], Quarter(2025, 4))
        self.assertEqual(str(QUARTERS[0]), "2018Q1")
        self.assertEqual(str(QUARTERS[-1]), "2025Q4")


class ObservationTests(unittest.TestCase):
    def _available(self, **overrides):
        fields = {
            "district": "0298",
            "band": BANDS[0],
            "quarter": Quarter(2025, 4),
            "status": "available",
            "count": 12,
            "median": Decimal("20.10"),
            "mean": Decimal("20.50"),
            "sd": Decimal("3.20"),
        }
        fields.update(overrides)
        return Observation(**fields)

    def test_valid_rows(self):
        self.assertEqual(self._available().count, 12)
        suppressed = self._available(status="suppressed", median=None, mean=None, sd=None)
        self.assertEqual(suppressed.status, "suppressed")
        missing = self._available(status="missing", count=None, median=None, mean=None, sd=None)
        self.assertIsNone(missing.count)

    def test_contract_violations(self):
        with self.assertRaises(DataError):
            self._available(status="bogus")
        with self.assertRaises(DataError):
            self._available(district="9999")
        with self.assertRaises(DataError):
            self._available(status="missing", count=5)
        with self.assertRaises(DataError):
            self._available(status="available", mean=None)
        with self.assertRaises(DataError):
            self._available(status="suppressed", median=Decimal("1"))
        with self.assertRaises(DataError):
            self._available(status="no_transactions", count=None)


if __name__ == "__main__":
    unittest.main()
