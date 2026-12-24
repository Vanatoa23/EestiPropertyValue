"""Failures that must stay private, complete and clean."""

import datetime
import http.server
import io
import json
import pathlib
import sys
import tempfile
import threading
import traceback
import unittest
from decimal import Decimal, localcontext
from unittest import mock

from eesti_property_value import snapshot, source, synthetic
from eesti_property_value.__main__ import main
from eesti_property_value.benchmark import illustrate
from eesti_property_value.contracts import BANDS, QUARTERS, DataError, InputError, Observation, Quarter, band_for_area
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
        row = make_row(label="KOKKU", arv=0)
        row["yhikuHindMed"] = "999.99"
        observations = source.parse_response(json.dumps([row]).encode(), make_params())
        self.assertEqual({item.status for item in observations}, {"missing"})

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
            directory = synthetic.write_synthetic(pathlib.Path(name) / "snapshot")
            path = directory / "manifest.json"
            manifest = json.loads(path.read_text(encoding="utf-8"))
            for bad in ("response\0.json", "response-2.json", "../response-1.json", "", None, 1):
                manifest["responses"][0]["file"] = bad
                path.write_text(json.dumps(manifest), encoding="utf-8")
                with self.subTest(bad), self.assertRaises(DataError):
                    snapshot.load(directory)

    def test_repeated_key_cannot_hide_synthetic_data(self):
        with tempfile.TemporaryDirectory() as name:
            directory = synthetic.write_synthetic(pathlib.Path(name) / "snapshot")
            manifest = directory / "manifest.json"
            text = manifest.read_text(encoding="utf-8")
            manifest.write_text(text.replace('"synthetic": true', '"synthetic": true, "synthetic": false'), encoding="utf-8")
            with self.assertRaisesRegex(DataError, "same key twice"):
                snapshot.load(directory)


class Handler(http.server.BaseHTTPRequestHandler):
    seen = []
    raw = b""  # complete reply for /raw, header included

    def do_GET(self):
        self.seen.append(self.path)
        if self.path.startswith("/raw"):
            self.wfile.write(self.raw)
        elif self.path.startswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", "http://[" if "broken" in self.path else "/elsewhere")
            self.end_headers()
        else:
            self.send_response(206 if self.path.startswith("/partial") else 200)
            self.send_header("Content-Length", {"/short": "500", "/huge": str(2**63), "/two-lengths": "2, 502", "/padded": "0002 "}.get(self.path.split("?")[0], "2"))
            self.end_headers()
            self.wfile.write(b"[]")

    def log_message(self, *args):
        pass


class Download(unittest.TestCase):
    """Uses a server on this computer only."""

    def setUp(self):
        Handler.seen.clear()
        self.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = pathlib.Path(temporary.name)

        direct = mock.patch.object(source.urllib.request, "getproxies", return_value={})
        direct.start()  # a proxy configured on this computer must not see the test
        self.addCleanup(direct.stop)

    def failed_extract(self, path):
        address = f"http://127.0.0.1:{self.server.server_port}{path}"
        with mock.patch.object(source, "ENDPOINT", address), self.assertRaises(DataError):
            source.extract(self.root / "new" / "deep" / "snapshot", sleep=lambda seconds: None)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(len(Handler.seen), 1)

    def test_redirect_is_not_followed(self):
        self.failed_extract("/redirect")

    def test_malformed_redirect_is_a_data_error(self):
        self.failed_extract("/redirect-broken")

    def test_partial_answer_is_refused(self):
        self.failed_extract("/partial")

    def test_server_text_is_not_kept_in_the_error(self):
        def fetch(url):
            raise OSError("SERVER TEXT 98765.43")
        with self.assertRaises(DataError) as caught:
            source.extract(self.root / "snapshot", fetch=fetch)
        self.assertNotIn("98765", "".join(traceback.format_exception(caught.exception)))

    def test_clock_set_back_during_extraction(self):
        example = synthetic.write_synthetic(self.root / "example")
        answers = iter([(example / f"response-{number}.json").read_bytes() for number in (1, 2, 3)])
        noon = datetime.datetime(2026, 1, 1, 12, tzinfo=datetime.timezone.utc)
        clock = iter([noon, noon - datetime.timedelta(minutes=5)])
        written = source.extract(self.root / "snapshot", lambda url: next(answers), lambda: next(clock), lambda seconds: None)
        self.assertEqual(len(snapshot.load(written).observations), 1280)

    def test_answers_without_any_price_are_refused(self):
        with self.assertRaisesRegex(DataError, "no published price"):
            source.extract(self.root / "snapshot", fetch=lambda url: b"[]", sleep=lambda seconds: None)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_absurd_length_is_a_data_error(self):
        self.failed_extract("/huge")

    def test_length_with_leading_zeros_is_accepted(self):
        self.assertEqual(source._download(f"http://127.0.0.1:{self.server.server_port}/padded"), b"[]")

    def test_conflicting_lengths_are_refused(self):
        self.failed_extract("/two-lengths")

    def test_truncated_answer_is_a_data_error(self):
        self.failed_extract("/short")

    def test_reply_must_state_its_length(self):
        # Each body lacks only final white space, so the JSON alone would look complete.
        for header in (b"no colon here\r\nContent-Length: 3\r\n", b"Content-Length : 3\r\n", b""):
            Handler.seen.clear()
            with self.subTest(header), mock.patch.object(Handler, "raw", b"HTTP/1.1 200 OK\r\n" + header + b"\r\n[]"):
                self.failed_extract("/raw")

    def test_complete_chunked_reply_is_accepted_and_a_cut_one_refused(self):
        start = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n1\r\n[\r\n"
        with mock.patch.object(Handler, "raw", start + b"1\r\n]\r\n0\r\n\r\n"):
            self.assertEqual(source._download(f"http://127.0.0.1:{self.server.server_port}/raw"), b"[]")
        # Python's own reader accepts several of these. The blank shows that content would get lost.
        for rest in (b"", b"0\r\n", b"+0\r\n\r\n", b"+0\r\n \r\n0\r\n\r\n", b"0x1\r\n \r\n0\r\n\r\n",
                     b"2\r\n \r\n0\r\n\r\n", b"1\r\n ??0\r\n\r\n", b"\r\n0\r\n\r\n"):
            Handler.seen.clear()
            with self.subTest(rest), mock.patch.object(Handler, "raw", start + b"1\r\n]\r\n" + rest):
                self.failed_extract("/raw")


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
            sys.stderr.close()


class FailedWrite(unittest.TestCase):
    def test_existing_empty_output_directory_survives(self):
        with tempfile.TemporaryDirectory() as name:
            target = pathlib.Path(name) / "snapshot"
            target.mkdir()
            with mock.patch.object(snapshot.os, "rename", side_effect=PermissionError("locked")):
                with self.assertRaises(PermissionError):
                    synthetic.write_synthetic(target)
            self.assertEqual(list(pathlib.Path(name).iterdir()), [target])
            self.assertEqual(list(target.iterdir()), [])

    def test_new_parent_directories_are_removed(self):
        with tempfile.TemporaryDirectory() as name:
            root = pathlib.Path(name)
            with mock.patch.object(snapshot, "_create", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    synthetic.write_synthetic(root / "a" / "b" / "snapshot")
            self.assertEqual(list(root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
