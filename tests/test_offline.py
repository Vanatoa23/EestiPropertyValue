"""The program only reads, stays offline, and the public example is what it says."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from eesti_property_value.benchmark import tier
from eesti_property_value.snapshot import load
from tests import synthetic
from tests.test_cli import ENV, ROOT, cli

EXAMPLE = ROOT / "examples" / "synthetic"
LOOKUP = ("benchmark", "--snapshot", str(EXAMPLE), "--district", "Kesklinn", "--area", "30", "--quarter", "2025Q4")

# Runs the program and then lists every event that would change something or leave this computer.
WATCHED = """
import json, os, runpy, sys
found = []
CHANGES = {"os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.link", "os.symlink", "os.truncate", "os.chmod",
           "os.utime", "os.system", "os.exec", "os.posix_spawn", "os.startfile"}
def watch(event, details):
    if event == "open":
        path, mode, flags = details
        writes = set(mode or "") & set("wax+") or (flags or 0) & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)
        if writes and path != os.devnull:
            found.append([event, str(path)])
    elif event in CHANGES or event.startswith(("socket.", "subprocess.")):
        found.append([event, ""])
sys.addaudithook(watch)
target = sys.argv[1]
del sys.argv[1]
try:
    if target == "control":
        open(sys.argv[1], "w").close()
        os.remove(sys.argv[1])
    else:
        runpy.run_module("eesti_property_value", run_name="__main__")
finally:
    print(json.dumps(found), file=sys.stderr)
"""


def watched(target, *arguments):
    result = subprocess.run([sys.executable, "-B", "-c", WATCHED, target, *arguments],
                            capture_output=True, text=True, encoding="utf-8", env=ENV, cwd=ROOT)
    return result.returncode, json.loads(result.stderr.splitlines()[-1])


class ReadOnly(unittest.TestCase):
    def test_commands_change_nothing_and_stay_offline(self):
        for arguments in (("validate", "--snapshot", str(EXAMPLE)), LOOKUP, (*LOOKUP, "--json")):
            with self.subTest(arguments):
                self.assertEqual(watched("program", *arguments), (0, []))

    def test_the_watcher_notices_a_change(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "file")
            self.assertEqual(watched("control", path), (0, [["open", path], ["os.remove", ""]]))

    def test_there_is_no_command_that_downloads_or_writes(self):
        for name in ("extract", "synthetic"):
            result = cli(name, "--out", "somewhere")
            self.assertEqual((result.returncode, result.stdout, len(result.stderr.splitlines())), (2, "", 1))

    def test_output_does_not_depend_on_the_surroundings(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            for arguments in (LOOKUP, ("validate", "--snapshot", str(EXAMPLE), "--json")):
                outputs = {
                    subprocess.run([sys.executable, "-m", "eesti_property_value", *arguments], capture_output=True, check=True,
                                   cwd=directory, env={**os.environ, "PYTHONPATH": str(ROOT / "src"), **settings}).stdout
                    for directory, settings in ((ROOT, {"PYTHONHASHSEED": "1", "TZ": "UTC"}),
                                                (elsewhere, {"PYTHONHASHSEED": "2", "TZ": "EST5EDT", "LC_ALL": "C"}))
                }
                self.assertEqual(len(outputs), 1)


class PublicExample(unittest.TestCase):
    def test_bytes_come_from_the_formula(self):
        self.assertEqual({path.name: path.read_bytes() for path in EXAMPLE.iterdir()}, synthetic.files())

    def test_every_case_occurs(self):
        panel = load(EXAMPLE)
        self.assertIs(panel.manifest["synthetic"], True)
        self.assertEqual({item.status for item in panel.observations}, {"available", "suppressed", "no_transactions", "missing"})
        self.assertEqual({tier(item) for item in panel.observations}, {"withheld", "sparse", "limited", "descriptive"})
        self.assertLessEqual({5, 19, 20, 49, 50}, {item.count for item in panel.observations if item.status == "available"})


if __name__ == "__main__":
    unittest.main()
