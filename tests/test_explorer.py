import json
import pathlib
import shutil
import tempfile
import unittest
from unittest import mock

from eesti_property_value import explorer, snapshot, synthetic
from eesti_property_value.contracts import BANDS, DISTRICTS, QUARTERS, DataError


class ExplorerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.root = pathlib.Path(cls.temporary.name)
        synthetic.write_synthetic(cls.root / "snapshot")
        cls.panel = snapshot.load(cls.root / "snapshot")

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def built(self, name):
        page = explorer.build(self.panel, self.root / name)
        script = (page.parent / "data.js").read_text(encoding="ascii")
        prefix = "window.EPV_DATA = "
        self.assertTrue(script.startswith(prefix) and script.endswith(";\n"))
        return page, json.loads(script[len(prefix):-2])

    def test_every_segment_matches_the_panel(self):
        _, data = self.built("page")
        for d, district in enumerate(DISTRICTS):
            for b, band in enumerate(BANDS):
                for q, quarter in enumerate(QUARTERS):
                    cell = data["cells"][d][b][q]
                    observation = self.panel.get(district, band, quarter)
                    self.assertEqual(cell["count"], observation.count)
                    for key in ("median", "mean", "sd"):
                        value = getattr(observation, key)
                        self.assertEqual(cell[key], None if value is None else str(value))
                    self.assertEqual(cell["median"] is None, cell["tier"] == "withheld")
                    self.assertTrue(cell["message"])

    def test_no_totals_or_extremes_are_published(self):
        _, data = self.built("fields")
        self.assertEqual(
            set(data["cells"][0][0][0]), {"tier", "message", "count", "median", "mean", "sd"}
        )
        self.assertNotIn("KOKKU", json.dumps(data))
        self.assertTrue(data["synthetic"])

    def test_same_snapshot_gives_identical_files(self):
        first, _ = self.built("first")
        second, _ = self.built("second")
        for path in first.parent.iterdir():
            self.assertEqual(path.read_bytes(), (second.parent / path.name).read_bytes())

    def test_page_loads_nothing_from_the_network(self):
        page, _ = self.built("offline")
        for name in ("index.html", "style.css", "app.js", "logic.js"):
            text = (page.parent / name).read_text(encoding="utf-8")
            for marker in ("src=\"http", "url(http", "@import", "fetch(", "XMLHttpRequest", "innerHTML"):
                self.assertNotIn(marker, text)

    def test_failed_write_leaves_nothing_and_can_be_repeated(self):
        target = self.root / "deep" / "page"
        copy = shutil.copyfile

        def disk_full(source, destination):
            if source.name == "app.js":
                raise OSError("disk full")
            return copy(source, destination)

        with mock.patch.object(explorer.shutil, "copyfile", disk_full), self.assertRaises(OSError):
            explorer.build(self.panel, target)
        self.assertFalse((self.root / "deep").exists())
        self.assertTrue(explorer.build(self.panel, target).is_file())

    def test_existing_files_are_never_overwritten(self):
        target = self.root / "occupied"
        target.mkdir()
        (target / "note.txt").write_text("keep", encoding="utf-8")
        with self.assertRaises(DataError):
            explorer.build(self.panel, target)
        self.assertEqual([path.name for path in target.iterdir()], ["note.txt"])


if __name__ == "__main__":
    unittest.main()
