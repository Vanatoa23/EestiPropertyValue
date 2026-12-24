import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src")}


def cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "eesti_property_value", *args],
        capture_output=True, text=True, env=ENV, cwd=ROOT,
    )


class CliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.snap = Path(cls.tmp.name) / "snap"
        cls.synthetic = cli("synthetic", "--out", str(cls.snap))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def lookup(self, district="Haabersti", area="45", quarter="2025Q4", *extra):
        return cli("benchmark", "--snapshot", str(self.snap), "--district", district,
                   "--area", area, "--quarter", quarter, *extra)

    def test_synthetic_exit_zero(self):
        self.assertEqual(self.synthetic.returncode, 0)

    def test_validate_exit_zero_and_banner(self):
        result = cli("validate", "--snapshot", str(self.snap))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.splitlines()[0], "SYNTHETIC DATA - not real prices")

    def test_quality_counts(self):
        report = json.loads(cli("validate", "--snapshot", str(self.snap), "--json").stdout)
        self.assertEqual(sum(report["by_status"].values()), 1280)
        self.assertEqual(sum(report["by_tier"].values()), 1280)
        self.assertTrue(all(v["expected"] == 160 for v in report["by_district"].values()))
        self.assertTrue(all(v["expected"] == 256 for v in report["by_band"].values()))
        self.assertTrue(all(v["expected"] == 160 for v in report["by_year"].values()))

    def test_benchmark_text(self):
        result = self.lookup()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.splitlines()[0], "SYNTHETIC DATA - not real prices")
        self.assertIn("not a valuation", result.stdout)
        self.assertIn("Illustrative calculation", result.stdout)

    def test_benchmark_json(self):
        result = self.lookup("Haabersti", "45", "2025Q4", "--json")
        self.assertEqual(result.returncode, 0)
        answer = json.loads(result.stdout)
        self.assertEqual((answer["price_unit"], answer["area_unit"]), ("EUR/m2", "m2"))
        self.assertIn("not a valuation", answer["note"])

    def test_withheld_result(self):
        result = self.lookup("Pirita", "45", "2018Q1")
        self.assertEqual(result.returncode, 0)
        self.assertNotIn("EUR", result.stdout)

    def test_input_errors_exit_2(self):
        for district, area, quarter in (("nowhere", "45", "2025Q4"), ("Haabersti", "5", "2025Q4"),
                                         ("Haabersti", "abc", "2025Q4"), ("Haabersti", "45", "2026Q1")):
            result = self.lookup(district, area, quarter)
            self.assertEqual(result.returncode, 2, (district, area, quarter))
            self.assertNotIn("Traceback", result.stderr)
            self.assertEqual(len(result.stderr.strip().splitlines()), 1)

    def test_bad_arguments_give_one_line(self):
        for arguments in ((), ("benchmark",), ("benchmark", "--snapshot", "x", "--district", "Pirita"), ("unknown",),
                          ("validate", "--snapshot", "x", "--un\nknown"), ("--unknown-\udcff",)):
            result = cli(*arguments)
            self.assertEqual(result.returncode, 2, arguments)
            self.assertEqual(len(result.stderr.strip().splitlines()), 1, arguments)

    def test_exit_code_survives_a_closed_error_stream(self):
        for arguments, code in (["benchmark"], 2), (["validate", "--snapshot", "does-not-exist"], 3):
            reader, writer = os.pipe()
            os.close(reader)
            try:
                result = subprocess.run([sys.executable, "-m", "eesti_property_value", *arguments],
                                        stdout=subprocess.DEVNULL, stderr=writer, cwd=ROOT, env=ENV)
            finally:
                os.close(writer)
            self.assertEqual(result.returncode, code)

    def test_validate_names_the_source(self):
        text = cli("validate", "--snapshot", str(self.snap)).stdout
        report = json.loads(cli("validate", "--snapshot", str(self.snap), "--json").stdout)
        self.assertIn("Maa- ja Ruumiamet", text)
        self.assertIn("Maa- ja Ruumiamet", report["attribution"])

    def test_closed_output_gives_one_line(self):
        for arguments in (("--help",), ("validate", "--snapshot", str(self.snap))):
            reader, writer = os.pipe()
            os.close(reader)
            try:
                result = subprocess.run([sys.executable, "-m", "eesti_property_value", *arguments], stdout=writer,
                                        stderr=subprocess.PIPE, text=True, env=ENV, cwd=ROOT)
            finally:
                os.close(writer)
            self.assertEqual(result.returncode, 3, arguments)
            self.assertEqual(result.stderr.strip().splitlines(), ["Data problem: The output could not be written."])

    def test_quarter_is_checked_before_the_snapshot(self):
        result = cli("benchmark", "--snapshot", "absent", "--district", "Pirita", "--area", "50", "--quarter", "2026Q1")
        self.assertEqual(result.returncode, 2)

    def test_data_errors_exit_3(self):
        missing = cli("validate", "--snapshot", str(Path(self.tmp.name) / "nope"))
        self.assertEqual(missing.returncode, 3)
        self.assertNotIn("Traceback", missing.stderr)
        self.assertEqual(len(missing.stderr.strip().splitlines()), 1)
        tampered = Path(self.tmp.name) / "tampered"
        shutil.copytree(self.snap, tampered)
        target = tampered / "response-1.json"
        target.write_bytes(target.read_bytes() + b" ")
        result = cli("validate", "--snapshot", str(tampered))
        self.assertEqual(result.returncode, 3)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(len(result.stderr.strip().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
