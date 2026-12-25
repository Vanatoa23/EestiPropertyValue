"""The page command prints one complete ASCII HTML document."""

import base64
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from eesti_property_value import page
from eesti_property_value.benchmark import LIMITS, MESSAGES, NOTE, POPULATION, benchmark
from eesti_property_value.contracts import BANDS, DISTRICTS, QUARTERS, DataError
from eesti_property_value.snapshot import load
from eesti_property_value.source import ENDPOINT
from tests import synthetic
from tests.test_cli import ENV, ROOT, cli
from tests.test_offline import watched

BANNER = ('<p id="synthetic" class="synthetic"><strong>Invented data.</strong> '
          'These numbers were made up for testing. They are not real prices.</p>')
DATA_TAG = '<script type="application/json" id="data">'


def run(*arguments):
    """Run the program and return the finished process with raw output bytes."""
    return subprocess.run([sys.executable, "-m", "eesti_property_value", *arguments],
                          capture_output=True, env=ENV, cwd=ROOT)


def data_block(document):
    """Return the raw text and the parsed JSON of the embedded data block."""
    raw = re.search(re.escape(DATA_TAG) + r"(.*?)</script>", document, re.DOTALL).group(1)
    return raw, json.loads(raw)


class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._temporary = tempfile.TemporaryDirectory()
        cls.snapshot = synthetic.save(Path(cls._temporary.name) / "snapshot")
        cls.panel = load(cls.snapshot)
        cls.document = page.render(cls.panel)
        result = run("page", "--snapshot", str(cls.snapshot))
        cls.returncode = result.returncode
        cls.output = result.stdout

    @classmethod
    def tearDownClass(cls):
        cls._temporary.cleanup()

    def test_the_command_succeeds(self):
        self.assertEqual((self.returncode, self.output != b""), (0, True))

    def test_origin_line_directly_before_the_header(self):
        origin = '<p id="origin" class="origin">Declared in the manifest, not checked: invented data.</p>'
        self.assertIn("\n" + origin + "\n<header>", self.document)
        _, data = data_block(self.document)
        self.assertEqual(data["population"], POPULATION)
        real = replace(self.panel, manifest={**self.panel.manifest, "synthetic": False})
        document = page.render(real)
        origin = '<p id="origin" class="origin">Declared in the manifest, not checked: official data.</p>'
        self.assertIn("\n" + origin + "\n<header>", document)

    def test_output_is_ascii_lf_bytes_with_one_final_newline(self):
        self.assertEqual(self.output, self.document.encode("ascii"))
        self.assertTrue(self.output.isascii())
        self.assertNotIn(b"\r", self.output)
        self.assertTrue(self.output.endswith(b"\n"))
        self.assertFalse(self.output.endswith(b"\n\n"))
        self.assertNotIn("\r", self.document)
        self.assertTrue(self.document.endswith("\n"))
        self.assertFalse(self.document.endswith("\n\n"))

    def test_all_markers_are_filled(self):
        for name in page.MARKERS:
            self.assertNotIn(f"%%{name}%%", self.document)

    def test_every_cell_equals_the_benchmark(self):
        _, data = data_block(self.document)
        self.assertEqual(data["schema"], 1)
        self.assertEqual(len(data["cells"]), len(DISTRICTS))
        cells = 0
        for d, code in enumerate(DISTRICTS):
            self.assertEqual(len(data["cells"][d]), len(BANDS))
            for b, band in enumerate(BANDS):
                self.assertEqual(len(data["cells"][d][b]), len(QUARTERS))
                for q, quarter in enumerate(QUARTERS):
                    cells += 1
                    expected = benchmark(self.panel, code, band.lower, quarter)
                    self.assertEqual(
                        data["cells"][d][b][q],
                        {key: expected[key] for key in ("status", "tier", "count", "median", "mean", "sd")},
                    )
        self.assertEqual(cells, 1280)

    def test_data_fields(self):
        _, data = data_block(self.document)
        self.assertIs(data["synthetic"], True)
        self.assertEqual(data["attribution"], self.panel.manifest["attribution"])
        self.assertEqual(data["endpoint"], ENDPOINT)
        self.assertEqual(data["extracted_from_utc"], self.panel.manifest["extracted_from_utc"])
        self.assertEqual(data["extracted_to_utc"], self.panel.manifest["extracted_to_utc"])
        self.assertEqual(data["snapshot_sha256"], self.panel.sha256)
        self.assertEqual(data["note"], NOTE)
        self.assertEqual(data["population"], POPULATION)
        self.assertEqual(data["limits"], LIMITS)
        self.assertEqual(data["messages"], MESSAGES)
        self.assertEqual(data["districts"], [{"code": code, "name": name} for code, name in DISTRICTS.items()])
        self.assertEqual(data["bands"], [{"lower": f"{band.lower:.2f}", "upper": f"{band.upper:.2f}"} for band in BANDS])
        self.assertEqual(data["quarters"], [str(quarter) for quarter in QUARTERS])

    def test_data_block_escapes_html_characters(self):
        raw, _ = data_block(self.document)
        for character in ("<", ">", "&"):
            self.assertNotIn(character, raw)

    def test_withheld_cells_carry_no_price(self):
        _, data = data_block(self.document)
        withheld = 0
        for district in data["cells"]:
            for band in district:
                for cell in band:
                    if cell["status"] == "available":
                        self.assertIsInstance(cell["count"], int)
                        for key in ("median", "mean", "sd"):
                            self.assertRegex(cell[key], r"^[0-9]+\.[0-9]{2}$")
                    else:
                        withheld += 1
                        self.assertIsNone(cell["median"])
                        self.assertIsNone(cell["mean"])
                        self.assertIsNone(cell["sd"])
                        if cell["status"] == "missing":
                            self.assertIsNone(cell["count"])
                        else:
                            self.assertIsInstance(cell["count"], int)
        self.assertGreater(withheld, 0)

    def test_policy_hashes_are_recomputed_from_the_document(self):
        meta = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)">', self.document)
        self.assertIsNotNone(meta)
        style = re.search(r"<style>(.*?)</style>", self.document, re.DOTALL).group(1)
        script = re.search(r"<script>(.*?)</script>", self.document, re.DOTALL).group(1)

        def sha256(text):
            return base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")

        self.assertEqual(
            meta.group(1),
            f"default-src 'none'; style-src 'sha256-{sha256(style)}'; "
            f"script-src 'sha256-{sha256(script)}'; base-uri 'none'; form-action 'none'",
        )

    def test_hostile_attribution_stays_inside_the_data_block(self):
        hostile = "</script><script>alert(1)</script>&<b>"
        changed = replace(self.panel, manifest={**self.panel.manifest, "attribution": hostile})
        document = page.render(changed)
        self.assertTrue(document.isascii())
        self.assertNotIn(hostile, document)
        self.assertIn("\\u003c/script\\u003e", document)
        _, data = data_block(document)
        self.assertEqual(data["attribution"], hostile)

    def test_banner_and_title_only_for_a_synthetic_panel(self):
        self.assertIn(BANNER, self.document)
        self.assertIn("<title>Invented data: Tallinn apartment sale prices</title>", self.document)
        real = replace(self.panel, manifest={**self.panel.manifest, "synthetic": False})
        document = page.render(real)
        self.assertNotIn('id="synthetic"', document)
        self.assertNotIn("Invented data", document)
        self.assertIn("<title>Tallinn apartment sale prices</title>", document)
        _, data = data_block(document)
        self.assertIs(data["synthetic"], False)

    def test_template_marker_problems_are_data_errors(self):
        values = {name: name for name in page.MARKERS}
        with self.assertRaises(DataError):
            page._fill("no marker at all", values)
        template = "".join(f"%%{name}%%" for name in page.MARKERS) + "%%UNKNOWN%%"
        with self.assertRaises(DataError):
            page._fill(template, values)

    def test_errors_print_nothing_to_standard_output(self):
        missing = str(Path(self._temporary.name) / "missing")
        cases = [
            (("page",), 2),
            (("page", "--snapshot"), 2),
            (("page", "--snapshot", str(self.snapshot), "--json"), 2),
            (("page", "--snapshot", str(self.snapshot), "--snapshot", "again"), 2),
            (("page", "--snapshot", missing), 3),
        ]
        for arguments, code in cases:
            with self.subTest(arguments):
                result = run(*arguments)
                self.assertEqual(result.returncode, code)
                self.assertEqual(result.stdout, b"")
                self.assertEqual(len(result.stderr.splitlines()), 1)

    def test_the_command_opens_no_file_for_writing(self):
        self.assertEqual(watched("program", "page", "--snapshot", str(self.snapshot)), (0, []))

    def test_page_help_offers_only_the_snapshot_option(self):
        result = cli("page", "--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("--snapshot DIR", result.stdout)
        self.assertNotIn("--json", result.stdout)
        self.assertIn("print a results page as one HTML document", cli("--help").stdout)

    @unittest.skipUnless(sys.platform == "win32", "Windows PowerShell 5.1 only")
    def test_powershell_redirection_gives_the_same_document(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "page.html"
            command = f'& "{sys.executable}" -m eesti_property_value page --snapshot "{self.snapshot}" > "{target}"'
            subprocess.run(["powershell", "-NoProfile", "-Command", command],
                           check=True, capture_output=True, env=ENV, cwd=ROOT)
            redirected = target.read_bytes().decode("utf-16").replace("\r\n", "\n").replace("\r", "\n")
        self.assertEqual(redirected, self.output.decode("ascii"))


if __name__ == "__main__":
    unittest.main()
