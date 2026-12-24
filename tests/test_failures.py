"""Failures that must stay private, complete and clean."""

import io
import json
import pathlib
import tempfile
import unittest
from decimal import Decimal, localcontext
from unittest import mock

from eesti_property_value import snapshot, source
from eesti_property_value.__main__ import main
from eesti_property_value.benchmark import illustrate
from eesti_property_value.contracts import BANDS, QUARTERS, DataError, InputError, Observation, Quarter, band_for_area
from tests import synthetic
from tests.test_source import base_rows, make_params, make_row


class MaskedValues(unittest.TestCase):
    def test_masked_value_never_reaches_the_message(self):
        for value in ("1234.56", "1234,56", 1234.56):
            row = make_row(peidetud=True, arv=3)
            row["yhikuHindMed"] = value
            with self.subTest(value), self.assertRaises(DataError) as caught:
                source.parse_response(json.dumps([row]).encode(), make_params())
            self.assertNotIn("1234", str(caught.exception))

    def test_no_error_repeats_source_content(self):
        secret = "98765"
        broken = [
            b'[{"yhikuHindMed": {"98765.43": 1, "98765.43": 2}}]',
            b"[98765.43",
            *(json.dumps([{**make_row(), key: secret}]).encode() for key in make_row()),
            json.dumps([{**make_row(), "arv": -98765}]).encode(),
            json.dumps([{**make_row(), secret: 1}]).encode(),
        ]
        # Valid codes that were not requested, and a repeated row, are source content as well.
        for rows in ([make_row(district="0298")], [make_row(period="202510-202512")], [make_row(), make_row()]):
            with self.assertRaises(DataError) as caught:
                source.parse_response(json.dumps(rows).encode(), make_params())
            self.assertNotRegex(str(caught.exception), "[0-9]")
        for raw in broken:
            with self.subTest(raw[:60]), self.assertRaises(DataError) as caught:
                source.parse_response(raw, make_params())
            self.assertNotIn(secret, str(caught.exception))

    def test_every_spelling_of_zero_is_zero(self):
        for value, accepted in (("0.00", True), ("00.00", True), ("0.01", False), ("00.01", False)):
            rows = [{**make_row(arv=0), "yhikuHindMed": value}, make_row(label="KOKKU", arv=0)]
            raw = json.dumps(rows).encode()
            with self.subTest(value):
                if accepted:
                    first = source.parse_response(raw, make_params())[0]
                    self.assertEqual((first.status, first.count, first.median), ("no_transactions", 0, None))
                else:
                    with self.assertRaisesRegex(DataError, "null or zero"):
                        source.parse_response(raw, make_params())

    def test_oversized_numbers_are_refused(self):
        for change in ({"yhikuHindMed": "1" * 13 + ".00"}, {"yhikuHindMed": "1000000.00"}, {"yhikuHindMaks": "1000000.00"}, {"arv": 1_000_001}):
            with self.subTest(change), self.assertRaises(DataError):
                source.parse_response(json.dumps([{**make_row(), **change}]).encode(), make_params())

    def test_zero_total_without_bands_means_missing(self):
        for value in (None, "0.00", "00.00"):
            row = {**make_row(label="KOKKU", arv=0), "yhikuHindMed": value}
            with self.subTest(value):
                observations = source.parse_response(json.dumps([row]).encode(), make_params())
                self.assertEqual({item.status for item in observations}, {"missing"})

    def test_zero_total_with_a_value_is_refused(self):
        empty = make_row(label="KOKKU", arv=0)
        fields = [key for key in empty if key not in ("arv", "geoKood", "nimi", "peidetud", "periood")]
        self.assertEqual(len(fields), 15)
        for bands in ([], [make_row(arv=0)]):
            for key in fields:
                rows = [*bands, {**empty, key: "987.65"}]
                with self.subTest((len(bands), key)), self.assertRaisesRegex(DataError, "null or zero") as caught:
                    source.parse_response(json.dumps(rows).encode(), make_params())
                self.assertNotIn("987", str(caught.exception))

    def test_price_ceiling_covers_the_total_row(self):
        rows = base_rows()
        rows[-1]["yhikuHindMaks"] = "1000000.00"
        with self.assertRaisesRegex(DataError, "must be below"):
            source.parse_response(json.dumps(rows).encode(), make_params())

    def test_small_unmasked_total_is_refused(self):
        rows = [make_row(label="KOKKU", arv=3)]
        with self.assertRaisesRegex(DataError, "1 to 4"):
            source.parse_response(json.dumps(rows).encode(), make_params())

    def test_total_row_needs_only_its_count(self):
        rows = base_rows()
        rows[-1].update(dict.fromkeys(("yhikuHindMed", "yhikuHindKeskm", "yhikuHindHalve")))
        observations = source.parse_response(json.dumps(rows).encode(), make_params())
        self.assertEqual([item.count for item in observations], [10] * 5)


class ObservationRules(unittest.TestCase):
    def test_disclosure_rule_holds_without_the_adapter(self):
        good = dict(count=5, median=Decimal("2000.00"), mean=Decimal("2000.00"), sd=Decimal("0.00"))
        Observation("0482", BANDS[0], QUARTERS[0], "available", **good)
        for change in ({"count": 4}, {"count": 0}, {"count": -1}, {"median": Decimal(0)}, {"mean": Decimal(-1)},
                       {"sd": Decimal(-1)}, {"median": Decimal("NaN")}, {"mean": Decimal("Infinity")}):
            with self.subTest(change), self.assertRaises(DataError):
                Observation("0482", BANDS[0], QUARTERS[0], "available", **{**good, **change})
        for status, count in (("no_transactions", 3), ("suppressed", -1), ("suppressed", 0)):
            with self.subTest(status), self.assertRaises(DataError):
                Observation("0482", BANDS[0], QUARTERS[0], status, count, None, None, None)

    def test_illustration_ignores_the_callers_precision(self):
        with localcontext(prec=5):
            self.assertEqual(illustrate(Decimal("1249.99"), Decimal("50")), 62000)  # 62 499.50

    def test_impossible_quarters_are_refused(self):
        for year, number in ((0, 1), (999, 1), (2025, 0), (2025, 5), (2025, 1.0), ("2025", 1)):
            with self.subTest((year, number)), self.assertRaises(DataError):
                Quarter(year, number)

    def test_area_with_three_decimals_is_refused_everywhere(self):
        for text in ("10.001", "29.995", "48.500"):
            with self.subTest(text), self.assertRaises(InputError):
                band_for_area(Decimal(text))


class ManifestKeys(unittest.TestCase):
    def test_only_the_expected_file_names_are_accepted(self):
        with tempfile.TemporaryDirectory() as name:
            directory = synthetic.save(pathlib.Path(name) / "snapshot")
            path = directory / "manifest.json"
            manifest = json.loads(path.read_text(encoding="utf-8"))
            for bad in ("response\0.json", "response-2.json", "../response-1.json", "", None, 1):
                manifest["responses"][0]["file"] = bad
                path.write_text(json.dumps(manifest), encoding="utf-8")
                with self.subTest(bad), self.assertRaises(DataError):
                    snapshot.load(directory)

    def test_repeated_key_cannot_hide_synthetic_data(self):
        with tempfile.TemporaryDirectory() as name:
            directory = synthetic.save(pathlib.Path(name) / "snapshot")
            manifest = directory / "manifest.json"
            text = manifest.read_text(encoding="utf-8")
            manifest.write_text(text.replace('"synthetic": true', '"synthetic": true, "synthetic": false'), encoding="utf-8")
            with self.assertRaisesRegex(DataError, "same key twice"):
                snapshot.load(directory)


class NoConsole(unittest.TestCase):
    def test_missing_output_stream_gives_one_line(self):
        errors = io.TextIOWrapper(io.BytesIO())
        with mock.patch("sys.stdout", None), mock.patch("sys.stderr", errors):
            self.assertEqual(main(["--help"]), 3)
        errors.flush()
        self.assertEqual(len(errors.buffer.getvalue().splitlines()), 1)

    def test_missing_streams_do_not_crash(self):
        with mock.patch("sys.stdout", None), mock.patch("sys.stderr", None):
            self.assertEqual(main(["--help"]), 3)

    def test_closed_streams_do_not_crash(self):
        closed = io.TextIOWrapper(io.BytesIO())
        closed.close()
        errors = io.TextIOWrapper(io.BytesIO())
        with mock.patch("sys.stdout", closed), mock.patch("sys.stderr", errors):
            self.assertEqual(main(["--help"]), 3)
        self.assertEqual(len(errors.buffer.getvalue().splitlines()), 1)
        output = io.TextIOWrapper(io.BytesIO())
        with mock.patch("sys.stdout", output), mock.patch("sys.stderr", closed):
            self.assertEqual((main(["--help"]), main(["unknown"])), (0, 2))
        self.assertIn(b"COMMAND", output.buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
