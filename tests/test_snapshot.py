import json
import shutil
import tempfile
import unittest
from pathlib import Path

from eesti_property_value.contracts import BANDS, DISTRICTS, QUARTERS, DataError
from eesti_property_value.snapshot import load
from tests import synthetic

SEGMENTS = len(DISTRICTS) * len(BANDS) * len(QUARTERS)
BAD_VALUES = {
    "schema": "1",
    "synthetic": 1,
    "source": "https://example.invalid",
    "attribution": "someone else",
    "adapter_version": "2",
    "extracted_from_utc": "2000-01-01",
    "extracted_to_utc": 0,
    "responses": {},
}


class SnapshotCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.base = synthetic.save(self.tmp / "base")
        self.cases = 0

    def case(self):
        self.cases += 1
        dest = self.tmp / f"case{self.cases}"
        shutil.copytree(self.base, dest)
        return dest

    def manifest(self, directory):
        return json.loads((directory / "manifest.json").read_text(encoding="utf-8"))

    def save_manifest(self, directory, manifest):
        (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


class TestLoading(SnapshotCase):
    def test_loads_with_full_panel(self):
        panel = load(self.base)
        keys = {(o.district, o.band, o.quarter) for o in panel.observations}
        self.assertEqual(SEGMENTS, 1280)
        self.assertEqual(len(panel.observations), 1280)
        self.assertEqual(len(keys), 1280)
        statuses = {o.status for o in panel.observations}
        self.assertEqual(statuses, {"available", "suppressed", "no_transactions", "missing"})
        available = [o.count for o in panel.observations if o.status == "available"]
        self.assertTrue(all(c >= 5 for c in available))
        for lo, hi in ((5, 19), (20, 49), (50, 10**9)):
            self.assertTrue(any(lo <= c <= hi for c in available), (lo, hi))
        missing = [o for o in panel.observations if o.status == "missing"]
        self.assertEqual(len(missing), len(BANDS))
        self.assertTrue(all(o.district == "0596" and o.quarter.year == 2018 and o.quarter.number == 1
                            for o in missing))


class TestCorruption(SnapshotCase):
    def test_changed_byte_in_response(self):
        case = self.case()
        path = case / "response-1.json"
        raw = bytearray(path.read_bytes())
        raw[-2] = ord("X") if raw[-2] != ord("X") else ord("Y")
        path.write_bytes(bytes(raw))
        with self.assertRaises(DataError):
            load(case)

    def test_missing_response_file(self):
        case = self.case()
        (case / "response-2.json").unlink()
        with self.assertRaises(DataError):
            load(case)

    def test_missing_manifest(self):
        case = self.case()
        (case / "manifest.json").unlink()
        with self.assertRaises(DataError):
            load(case)

    def test_invalid_manifest_json(self):
        case = self.case()
        (case / "manifest.json").write_bytes(b"{not json")
        with self.assertRaises(DataError):
            load(case)

    def test_each_key_removed(self):
        for key in BAD_VALUES:
            with self.subTest(key=key):
                case = self.case()
                manifest = self.manifest(case)
                del manifest[key]
                self.save_manifest(case, manifest)
                with self.assertRaises(DataError):
                    load(case)

    def test_each_key_wrong_value_or_type(self):
        for key, bad in BAD_VALUES.items():
            with self.subTest(key=key):
                case = self.case()
                manifest = self.manifest(case)
                manifest[key] = bad
                self.save_manifest(case, manifest)
                with self.assertRaises(DataError):
                    load(case)

    def test_extra_key(self):
        case = self.case()
        manifest = self.manifest(case)
        manifest["extra"] = 1
        self.save_manifest(case, manifest)
        with self.assertRaises(DataError):
            load(case)

    def test_reordered_responses(self):
        case = self.case()
        manifest = self.manifest(case)
        manifest["responses"][0], manifest["responses"][1] = manifest["responses"][1], manifest["responses"][0]
        self.save_manifest(case, manifest)
        with self.assertRaises(DataError):
            load(case)

    def test_missing_response_entry(self):
        case = self.case()
        manifest = self.manifest(case)
        del manifest["responses"][2]
        self.save_manifest(case, manifest)
        with self.assertRaises(DataError):
            load(case)

    def test_changed_params(self):
        case = self.case()
        manifest = self.manifest(case)
        manifest["responses"][0]["params"]["kuust"] = "99"
        self.save_manifest(case, manifest)
        with self.assertRaises(DataError):
            load(case)

    def test_file_name_with_path(self):
        case = self.case()
        manifest = self.manifest(case)
        manifest["responses"][0]["file"] = "../response-1.json"
        self.save_manifest(case, manifest)
        with self.assertRaises(DataError):
            load(case)

    def test_extraction_end_before_start(self):
        case = self.case()
        manifest = self.manifest(case)
        manifest["extracted_to_utc"] = "1999-12-31T23:59:59Z"
        self.save_manifest(case, manifest)
        with self.assertRaises(DataError):
            load(case)


if __name__ == "__main__":
    unittest.main()
