"""Rules a user relies on, with expected values worked out by hand."""

import hashlib
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from eesti_property_value.benchmark import illustrate
from eesti_property_value.contracts import DataError
from eesti_property_value.snapshot import load
from tests import synthetic
from tests.test_cli import ROOT, cli
from tests.test_source import make_row

EXAMPLE = str(ROOT / "examples" / "synthetic")
LOOKUP_KEYS = {
    "district", "band", "quarter", "status", "tier", "note", "population", "limits", "price_unit", "area_unit", "count",
    "median", "mean", "sd", "message", "area", "illustration_eur", "attribution", "extracted", "snapshot_sha256", "synthetic",
}
REPORT_KEYS = {
    "expected_segments", "segments", "by_status", "by_tier", "by_district", "by_band", "by_year",
    "districts_without_support", "synthetic", "attribution", "extracted_from_utc", "extracted_to_utc", "snapshot_sha256",
    "response_sha256",
}


def lookup(district, area, quarter, *extra):
    return cli("benchmark", "--snapshot", EXAMPLE, "--district", district, "--area", area, "--quarter", quarter, *extra)


class Results(unittest.TestCase):
    def test_a_known_cell(self):
        # Kesklinn is district 1, 30-40,99 is band 1, 2025Q4 is quarter 31: 1000 + 100 + 10 + 31 = 1141,
        # and count number (3 + 5 + 31) % 11 = 6 is 35. 1141 x 40.99 = 46 769.59.
        answer = json.loads(lookup("Kesklinn", "40,99", "2025Q4", "--json").stdout)
        self.assertEqual(set(answer), LOOKUP_KEYS)
        self.assertEqual([answer[key] for key in ("median", "mean", "sd", "count", "tier", "area", "illustration_eur")],
                         ["1141.00", "1152.50", "100.25", 35, "limited", "40.99", 47000])
        self.assertEqual(answer["band"], {"label": "30-40,99", "lower": "30.00", "upper": "40.99"})
        self.assertEqual(answer["snapshot_sha256"], hashlib.sha256(Path(EXAMPLE, "manifest.json").read_bytes()).hexdigest())

    def test_half_is_rounded_up(self):
        for median, expected in (("2450.00", 25000), ("2449.99", 24000), ("2350.00", 24000)):
            self.assertEqual(illustrate(Decimal(median), Decimal("10")), expected)

    def test_reasons_for_no_price(self):
        # Haabersti, first band: count number q % 11, so 0 sales in 2018Q1 and 3 masked sales in 2018Q2.
        for query, status, count, message in (
            (("Haabersti", "10", "2018Q1"), "no_transactions", 0, "The source reports no sales in this group."),
            (("Haabersti", "10", "2018Q2"), "suppressed", 3,
             "The source masks the price of this group to protect the people involved."),
            (("Pirita", "45", "2018Q1"), "missing", None, "The source has no row for this group."),
        ):
            with self.subTest(status):
                answer = json.loads(lookup(*query, "--json").stdout)
                self.assertEqual((answer["status"], answer["count"], answer["message"]), (status, count, message))
                self.assertEqual([answer[key] for key in ("median", "mean", "sd", "illustration_eur")], [None] * 4)

    def test_text_names_where_the_figures_come_from(self):
        text = lookup("Kesklinn", "40,99", "2025Q4").stdout
        for part in ("SYNTHETIC DATA", "https://statistika.kataster.ee/", "Maa- ja Ruumiamet", "2000-01-01T00:00:00Z",
                     hashlib.sha256(Path(EXAMPLE, "manifest.json").read_bytes()).hexdigest(), "1\u00a0141,00 EUR/m²",
                     "47\u00a0000 EUR", "nominal", "corrects past data", "district boundaries"):
            self.assertIn(part, text)

    def test_text_gives_a_count_or_says_that_there_is_none(self):
        self.assertIn("Published number of sales: 3\n", lookup("Haabersti", "10", "2018Q2").stdout)
        self.assertIn("Published number of sales: none, because", lookup("Pirita", "45", "2018Q1").stdout)

    def test_masked_sales_do_not_support_a_district(self):
        rows = [make_row(arv=80, peidetud=True), make_row(label="30-40,99", arv=19), make_row(label="KOKKU", arv=99),
                make_row(district="0298", arv=20), make_row(district="0298", label="KOKKU", arv=20)]
        with tempfile.TemporaryDirectory() as directory:
            path = synthetic.save(Path(directory) / "snapshot", synthetic.pack([json.dumps(rows).encode(), b"[]", b"[]"]))
            text = cli("validate", "--snapshot", str(path)).stdout
        line = next(line for line in text.splitlines() if line.startswith("Districts without"))
        self.assertTrue(line.startswith("Districts without a price based on 20 or more sales: Haabersti, Kristiine"), line)
        self.assertIn("Snapshot is valid: 1\u00a0280 of 1\u00a0280", text)

    def test_report_keys(self):
        report = json.loads(cli("validate", "--snapshot", EXAMPLE, "--json").stdout)
        self.assertEqual(set(report), REPORT_KEYS)
        self.assertEqual(list(report["response_sha256"]), ["response-1.json", "response-2.json", "response-3.json"])


class Refusals(unittest.TestCase):
    def test_an_option_given_twice(self):
        for extra in (("--district", "Pirita"), ("--area", "30"), ("--quarter", "2025Q4"), ("--snapshot", EXAMPLE), ("--json", "--json")):
            with self.subTest(extra):
                result = lookup("Pirita", "30", "2025Q4", *extra)
                self.assertEqual((result.returncode, result.stdout, len(result.stderr.splitlines())), (2, "", 1))

    def test_help_stands_alone(self):
        for arguments in (["--help"], ["validate", "--help"], ["benchmark", "--help"]):
            self.assertEqual((cli(*arguments).returncode, cli(*arguments).stderr), (0, ""))
        for arguments in (["-h"], ["--help", "x"], ["validate", "--help", "--help"], ["validate", "--bad", "--help"],
                          ["validate", "--snap", EXAMPLE]):
            with self.subTest(arguments):
                result = cli(*arguments)
                self.assertEqual((result.returncode, result.stdout, len(result.stderr.splitlines())), (2, "", 1))

    def refused(self, content):
        with tempfile.TemporaryDirectory() as directory, self.assertRaises(DataError):
            load(synthetic.save(Path(directory) / "snapshot", content))

    def test_byte_order_mark(self):
        content = synthetic.files()
        self.refused({**content, "manifest.json": b"\xef\xbb\xbf" + content["manifest.json"]})
        first, *others = [content[f"response-{number}.json"] for number in (1, 2, 3)]
        self.refused(synthetic.pack([b"\xef\xbb\xbf" + first, *others]))

    def test_a_price_in_a_total_row_is_not_enough(self):
        rows = [make_row(arv=60, peidetud=True), make_row(label="KOKKU", arv=60)]
        self.refused(synthetic.pack([json.dumps(rows).encode(), b"[]", b"[]"]))


if __name__ == "__main__":
    unittest.main()
