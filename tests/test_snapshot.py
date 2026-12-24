import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from eesti_property_value import snapshot
from eesti_property_value.contracts import BANDS, DISTRICTS, QUARTERS, DataError
from eesti_property_value.source import ENDPOINT, PAUSE_SECONDS, extract
from eesti_property_value.snapshot import SEGMENT_COUNT, load, require_empty
from eesti_property_value.synthetic import write_synthetic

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
        self.base = write_synthetic(self.tmp / "base")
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


class TestSynthetic(SnapshotCase):
    def test_two_writes_are_byte_identical(self):
        other = write_synthetic(self.tmp / "other")
        names = sorted(p.name for p in self.base.iterdir())
        self.assertEqual(names, sorted(p.name for p in other.iterdir()))
        for name in names:
            self.assertEqual((self.base / name).read_bytes(), (other / name).read_bytes(), name)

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


class TestOutputLocation(SnapshotCase):
    def test_non_empty_directory_refused_and_untouched(self):
        target = self.tmp / "full"
        target.mkdir()
        (target / "keep.txt").write_text("data", encoding="utf-8")
        with self.assertRaises(DataError):
            write_synthetic(target)
        with self.assertRaises(DataError):
            require_empty(target)
        self.assertEqual([p.name for p in target.iterdir()], ["keep.txt"])

    def test_file_refused(self):
        target = self.tmp / "afile"
        target.write_text("x", encoding="utf-8")
        with self.assertRaises(DataError):
            require_empty(target)
        self.assertTrue(target.is_file())

    def test_command_writes_into_the_current_directory(self):
        source_code = Path(__file__).resolve().parents[1] / "src"
        for name, argument in (("dot", "."), ("full", None)):
            with self.subTest(name):
                current = self.tmp / name
                current.mkdir()
                result = subprocess.run(
                    [sys.executable, "-m", "eesti_property_value", "synthetic", "--out", argument or str(current)],
                    capture_output=True, text=True, cwd=current, env={**os.environ, "PYTHONPATH": str(source_code)},
                )
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                for path in self.base.iterdir():
                    self.assertEqual((current / path.name).read_bytes(), path.read_bytes())
                self.assertEqual(len(list(current.iterdir())), 4)

    def test_failed_write_keeps_its_files_and_does_not_load(self):
        real = snapshot._create
        for number, last in enumerate(("response-1.json", "response-2.json", "response-3.json", "manifest.json"), start=1):
            target = self.tmp / f"target{number}"
            target.mkdir()

            def disk_full(path, content, created):
                if path.name != last:
                    return real(path, content, created)
                handle = mock.MagicMock(wraps=open(path, "xb", buffering=0))
                handle.__enter__.return_value = handle
                handle.__exit__.side_effect = lambda *_: handle.close()
                writes = iter([lambda data: handle._mock_wraps.write(data[:10])])

                def write(data):
                    for step in writes:
                        return step(data)  # the first write is short, the second one fails
                    raise OSError(28, "disk full")

                handle.write.side_effect = write
                with mock.patch.object(snapshot, "open", lambda *a, **k: handle, create=True):
                    real(path, content, created)

            with self.subTest(last):
                with mock.patch.object(snapshot, "_create", disk_full), self.assertRaisesRegex(OSError, "disk full.*incomplete"):
                    write_synthetic(target)
                self.assertEqual(len(list(target.iterdir())), number)
                self.assertEqual((target / last).read_bytes(), b"")
                with self.assertRaises(DataError):
                    load(target)

    def test_files_of_another_program_are_never_replaced_or_deleted(self):
        real = snapshot._create
        for name in ("response-1.json", "response-2.json", "response-3.json", "manifest.json"):
            target = self.tmp / f"conflict-{name}"

            def interfere(path, content, created):
                if path.name == name:  # it takes the next name, and also replaces the file we wrote before
                    path.write_bytes(b"not ours")
                    for earlier in created[-1:]:
                        earlier.unlink()
                        earlier.write_bytes(b"not ours either")
                real(path, content, created)

            with self.subTest(name):
                with mock.patch.object(snapshot, "_create", interfere), self.assertRaises(FileExistsError):
                    write_synthetic(target)
                self.assertEqual((target / name).read_bytes(), b"not ours")
                if name != "response-1.json":
                    self.assertIn(b"not ours either", [path.read_bytes() for path in target.iterdir()])
                with self.assertRaises(DataError):
                    load(target)

    def test_two_programs_in_one_directory(self):
        source_code = Path(__file__).resolve().parents[1] / "src"
        for number in range(3):
            target = self.tmp / f"shared{number}"
            target.mkdir()
            command = [sys.executable, "-m", "eesti_property_value", "synthetic", "--out", str(target)]
            both = [subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     env={**os.environ, "PYTHONPATH": str(source_code)}) for _ in range(2)]
            codes = sorted(process.wait(60) for process in both)
            with self.subTest(number):
                self.assertIn(codes, ([0, 3], [3, 3]))
                if codes[0] == 0:
                    self.assertEqual(len(load(target).observations), 1280)

    def test_a_file_that_appears_meanwhile_is_kept(self):
        target = self.tmp / "target"
        target.mkdir()
        (target / "response-2.json").write_text("not ours", encoding="utf-8")
        with mock.patch.object(snapshot, "require_empty"), self.assertRaises(FileExistsError):
            write_synthetic(target)
        self.assertEqual(sorted(path.name for path in target.iterdir()), ["response-1.json", "response-2.json"])
        self.assertEqual((target / "response-2.json").read_text(encoding="utf-8"), "not ours")


class TestExtract(SnapshotCase):
    def raws(self):
        return [(self.base / f"response-{i}.json").read_bytes() for i in (1, 2, 3)]

    def run_extract(self, fetch):
        urls, sleeps = [], []
        times = iter([datetime(2024, 1, 1, tzinfo=timezone.utc),
                      datetime(2024, 1, 1, 0, 0, 10, tzinfo=timezone.utc)])
        out = self.tmp / "out"
        result = extract(out, fetch=lambda url: (urls.append(url), fetch(url))[1],
                         now=lambda: next(times), sleep=sleeps.append)
        return result, urls, sleeps

    def test_success(self):
        raws = self.raws()
        calls = []

        def fetch(url):
            calls.append(url)
            return raws[len(calls) - 1]

        result, urls, sleeps = self.run_extract(fetch)
        self.assertEqual(len(urls), 3)
        self.assertTrue(all(u.startswith(ENDPOINT + "?") for u in urls))
        self.assertEqual(sleeps, [PAUSE_SECONDS, PAUSE_SECONDS])
        panel = load(result)
        self.assertFalse(panel.manifest["synthetic"])
        for entry in panel.manifest["responses"]:
            raw = (result / entry["file"]).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), entry["sha256"])
        for i, raw in enumerate(raws, start=1):
            self.assertEqual((result / f"response-{i}.json").read_bytes(), raw)

    def test_existing_empty_directory_gets_the_exact_bytes(self):
        out = self.tmp / "empty"
        out.mkdir()
        answers = iter(self.raws())
        extract(out, fetch=lambda url: next(answers), sleep=lambda s: None)
        self.assertEqual([(out / f"response-{i}.json").read_bytes() for i in (1, 2, 3)], self.raws())
        self.assertFalse(load(out).manifest["synthetic"])

    def test_unusable_location_is_refused_before_any_request(self):
        (self.tmp / "file").write_text("x", encoding="utf-8")
        before = sorted(self.tmp.rglob("*"))
        for out in (self.tmp / "file" / "out", self.tmp / "file" / "a" / "b", self.tmp / "new" / ("n" * 300)):
            calls = []
            with self.subTest(out.name[:5]), self.assertRaisesRegex(DataError, "cannot be written"):
                extract(out, fetch=calls.append, sleep=lambda s: None)
            self.assertEqual(calls, [])
        self.assertEqual(sorted(self.tmp.rglob("*")), before)

    def test_directory_made_by_someone_else_is_kept(self):
        shared, real = self.tmp / "shared", os.mkdir

        def race(path, *args, **kwargs):
            if Path(path) == shared and not shared.exists():
                real(path)
            real(path, *args, **kwargs)

        with mock.patch.object(os, "mkdir", race), self.assertRaises(DataError):
            extract(shared / "a" / "b", fetch=lambda url: b"", sleep=lambda s: None)
        self.assertEqual(list(shared.iterdir()), [])
        shared.rmdir()
        with mock.patch.object(os, "mkdir", race), mock.patch.object(snapshot, "_create", side_effect=OSError("locked")):
            with self.assertRaises(OSError):
                write_synthetic(shared / "a")
        self.assertEqual(list(shared.iterdir()), [])

    def test_longest_name_works_or_is_refused_early(self):
        for length in range(225, 256, 5):
            out, answers = self.tmp / ("n" * length), iter(self.raws())
            with self.subTest(length):
                try:
                    extract(out, fetch=lambda url: next(answers), sleep=lambda s: None)
                except DataError:
                    self.assertEqual(len(list(answers)), 3)  # no request was made
                else:
                    load(out)

    def test_oserror_on_second_request(self):
        raws = self.raws()
        calls = []

        def fetch(url):
            calls.append(url)
            if len(calls) == 2:
                raise OSError("boom")
            return raws[len(calls) - 1]

        out = self.tmp / "out"
        with self.assertRaises(DataError):
            extract(out, fetch=fetch, sleep=lambda s: None)
        self.assertEqual(len(calls), 2)
        self.assertFalse(out.exists())

    def test_invalid_third_response(self):
        raws = self.raws()
        calls = []

        def fetch2(url):
            calls.append(url)
            return raws[len(calls) - 1] if len(calls) < 3 else b"not json"

        out = self.tmp / "out"
        with self.assertRaises(DataError):
            extract(out, fetch=fetch2, sleep=lambda s: None)
        self.assertEqual(len(calls), 3)
        self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
