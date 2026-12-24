"""Failures that must stay private, complete and clean."""

import http.server
import json
import pathlib
import tempfile
import threading
import unittest
from unittest import mock

from eesti_property_value import snapshot, source, synthetic
from eesti_property_value.contracts import DataError
from tests.test_source import base_rows, make_params, make_row


class MaskedValues(unittest.TestCase):
    def test_masked_value_never_reaches_the_message(self):
        for value in ("1234.56", "1234,56", 1234.56):
            row = make_row(peidetud=True, arv=3)
            row["yhikuHindMed"] = value
            with self.subTest(value), self.assertRaises(DataError) as caught:
                source.parse_response(json.dumps([row]).encode(), make_params())
            self.assertNotIn("1234", str(caught.exception))

    def test_total_row_needs_only_its_count(self):
        rows = base_rows()
        rows[-1].update(dict.fromkeys(("yhikuHindMed", "yhikuHindKeskm", "yhikuHindHalve")))
        observations = source.parse_response(json.dumps(rows).encode(), make_params())
        self.assertEqual([item.count for item in observations], [10] * 5)


class ManifestKeys(unittest.TestCase):
    def test_repeated_key_cannot_hide_synthetic_data(self):
        with tempfile.TemporaryDirectory() as name:
            directory = synthetic.write_synthetic(pathlib.Path(name) / "snapshot")
            manifest = directory / "manifest.json"
            text = manifest.read_text(encoding="utf-8")
            manifest.write_text(text.replace('"synthetic": true', '"synthetic": true, "synthetic": false'), encoding="utf-8")
            with self.assertRaisesRegex(DataError, "duplicate key"):
                snapshot.load(directory)


class Handler(http.server.BaseHTTPRequestHandler):
    seen = []

    def do_GET(self):
        self.seen.append(self.path)
        if self.path.startswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.end_headers()
        else:
            self.send_response(200)
            self.send_header("Content-Length", "500" if self.path.startswith("/short") else "2")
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

    def failed_extract(self, path):
        address = f"http://127.0.0.1:{self.server.server_port}{path}"
        with mock.patch.object(source, "ENDPOINT", address), self.assertRaises(DataError):
            source.extract(self.root / "new" / "deep" / "snapshot", sleep=lambda seconds: None)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(len(Handler.seen), 1)

    def test_redirect_is_not_followed(self):
        self.failed_extract("/redirect")

    def test_truncated_answer_is_a_data_error(self):
        self.failed_extract("/short")


class FailedWrite(unittest.TestCase):
    def test_new_parent_directories_are_removed(self):
        with tempfile.TemporaryDirectory() as name:
            root = pathlib.Path(name)
            with mock.patch.object(snapshot.tempfile, "mkdtemp", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    synthetic.write_synthetic(root / "a" / "b" / "snapshot")
            self.assertEqual(list(root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
