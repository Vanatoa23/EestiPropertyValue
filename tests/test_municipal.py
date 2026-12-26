"""Author tests of EPV-011: the real request function, storing, and what the frozen public tests leave open.

All names, codes and prices are invented and no connection is live. The program is loaded only after the isolation has
been proved. The class Faults removes one safeguard at a time and shows that a test here notices it, on every system.
On Linux: python tests/offline.py python -m unittest tests.test_municipal
"""

import copy
import ctypes
import hashlib
import http.client
import importlib
import io
import json
import os
import shutil
import ssl
import subprocess
import sys
import types
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for _path in (str(ROOT), str(ROOT / "src")):  # for a direct start of this file, from any folder
    if _path not in sys.path:
        sys.path.insert(0, _path)

from tests import offline  # noqa: E402
from tests import test_municipal_public as public  # noqa: E402  (loads no part of the program before its setUpModule)

ADDRESS = f"{public.CODES}?mkKood=0999"
OK = b"HTTP/1.1 200 OK\r\n"
FILES = ["manifest.json", "response-1.json", "response-2.json"]


def setUpModule():
    offline.require_isolation()  # before anything else: on Linux this fails without the namespace
    global fetch, municipal, contracts, source, screen, rules, blocked_before
    public.setUpModule()  # proves it again, switches the guard on and only then loads the program
    blocked_before = len(public.GUARD.blocked)
    fetch, municipal, contracts, source, screen = (
        importlib.import_module(f"eesti_property_value.{name}")
        for name in ("fetch", "municipal", "contracts", "source", "screen"))
    rules = importlib.import_module("tests.test_window_rules")  # for its invented connection


def tearDownModule():
    blocked = public.GUARD.blocked[blocked_before:]
    public.tearDownModule()  # switches the guard off
    if blocked:
        raise AssertionError(f"blocked by the offline guard: {blocked}")


class CodesRequest(unittest.TestCase):
    """E1: what https_get_codes does with an invented connection. Every read takes one invented second."""

    def get(self, *pieces, maximum=1000, timeout=30):
        clock, sent, self.made = [0], [], []

        def connect(connection):
            self.made.append(connection)
            connection.sock = mock.Mock(
                sendall=sent.append, makefile=lambda *_: io.BufferedReader(rules.Pieces(pieces, clock)))

        proxies = dict.fromkeys(("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"), "http://proxy.invalid:1")
        with (mock.patch.object(http.client.HTTPSConnection, "connect", connect), mock.patch.dict(os.environ, proxies),
              mock.patch.object(fetch.time, "monotonic", lambda: clock[0])):
            try:
                return fetch.https_get_codes(ADDRESS, dict(fetch.HEADERS), timeout, maximum)
            finally:
                self.sent = b"".join(sent)

    def refused(self, code, *pieces, **options):
        with self.assertRaisesRegex(contracts.DataError, f"^{code}: "):
            self.get(*pieces, **options)

    def test_one_direct_request_with_certificate_checks(self):
        result = self.get(OK + b"X-Name: 1\r\nx-name: 2\r\nContent-Length: 2\r\n\r\n", b"[", b"]")
        self.assertEqual(result, (200, {"x-name": "1, 2", "content-length": "2"}, b"[]"))
        lines = self.sent.decode("ascii").split("\r\n")
        self.assertEqual(lines[0], "GET /api/tehingud/filter/omavalitsused?mkKood=0999 HTTP/1.1")
        self.assertEqual(sorted(lines[1:]), ["", "", "Accept-Encoding: identity", "Accept: application/json",
                                             "Host: statistika.kataster.ee", "User-Agent: statistics-snapshot/1"])
        self.assertEqual([(item.host, item.port, item.timeout, item._tunnel_host) for item in self.made],
                         [("statistika.kataster.ee", 443, 30, None)])
        context = self.made[0]._context
        self.assertEqual((context.verify_mode, context.check_hostname), (ssl.CERT_REQUIRED, True))

    def test_a_redirect_is_not_followed_and_its_body_is_not_read(self):
        head = b"HTTP/1.1 302 Found\r\nLocation: https://example.invalid/\r\nContent-Length: 9\r\n\r\n"
        self.assertEqual(self.get(head, OSError("the body was read"))[::2], (302, b""))
        self.assertEqual((len(self.made), self.sent.count(b"GET ")), (1, 1))

    def test_the_body_stops_at_the_limit(self):
        for head in (OK + b"Content-Length: 40\r\n\r\n", OK + b"\r\n"):
            for pieces in ((b"0123456789", b"01234"), (b"0123456789", b"0123456789")):
                with self.subTest(head=head, pieces=pieces):
                    body = self.get(head, *pieces, OSError("read past the limit"), maximum=15)[2]
                    self.assertEqual(body, b"012345678901234")

    def test_the_total_time_is_limited(self):
        self.assertEqual(self.get(OK + b"\r\n", *[b" "] * 28)[2], b" " * 28)  # 30 reads with the end, so 30 seconds
        self.refused("TIMEOUT", OK + b"\r\n", *[b" "] * 29)

    def test_late_headers_are_refused_before_the_body_is_read(self):
        self.refused("TIMEOUT", OK, b"\r\n", ConnectionResetError("the body was read"), timeout=1)

    def test_an_incomplete_answer_is_refused(self):
        self.refused("NETWORK", OK + b"Content-Length: 9\r\n\r\n", b"[1]")
        self.refused("NETWORK", OK + b"Transfer-Encoding: chunked\r\n\r\n9\r\n[1]")
        self.refused("NETWORK", OK + b"\r\n[", ConnectionResetError())
        self.refused("NETWORK")


class Case(public.Base):
    def empty(self):
        self.assertEqual(list(self.store.iterdir()), [])

    def fails(self, kind, code, wire=None, **options):
        with self.assertRaisesRegex(kind, f"^{code}: ") as caught:
            self.area(wire, **options)
        return str(caught.exception)

    def area(self, wire=None, now=None, out=None):
        """Run fetch_area of the module under test, which Faults replaces."""
        self.wire = public.Wire() if wire is None else wire
        return fetch.fetch_area("0037", "2026-11", str(out or self.out), transport=self.wire, now=now or self.wire.clock)


class DirectStart(Case):
    def test_this_file_starts_from_another_folder(self):
        environment = {name: value for name, value in os.environ.items() if name.upper() != "PYTHONPATH"}
        ran = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "-h"], cwd=self.root, env=environment,
                             capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(ran.returncode, 0, ran.stderr)  # -h ends after the imports and before setUpModule


class Systems(Case):
    """E2: a system without a rename that never replaces."""

    def test_an_unsupported_system_is_refused_before_the_first_request(self):
        systems = [(name, {}) for name in ("darwin", "freebsd14", "cygwin")]
        systems += [("linux", {"return_value": mock.Mock(spec=[])}), ("linux", {"side_effect": OSError("PRIVATE")})]
        for name, library in systems:
            wire = public.Wire()
            with (self.subTest(name, **library), mock.patch.object(sys, "platform", name),
                  mock.patch.object(ctypes, "CDLL", **library),
                  mock.patch.object(fetch, "https_get_codes", wire), mock.patch.object(fetch, "https_get", wire)):
                arguments = ("fetch-area", "--county", "0037", "--end", "2025-12", "--out")
                self.refused(public.cli(*arguments, self.out), 3, "WRITE_FAILED")
                self.assertEqual(wire.calls, [])
                self.empty()
                self.refused(public.cli(*arguments, self.store), 2, "OUT_EXISTS")  # the directory is checked first


class Storing(Case):
    """E3: a failure while storing leaves nothing, and nothing of others is changed."""

    def test_no_temporary_directory(self):
        with mock.patch.object(fetch.tempfile, "mkdtemp", side_effect=OSError(28, "PRIVATE")):
            self.assertNotIn("PRIVATE", self.fails(contracts.DataError, "WRITE_FAILED"))
        self.empty()

    def test_any_of_the_three_files_cannot_be_written(self):
        write = Path.write_bytes
        for name in FILES:
            seen = []

            def broken(path, raw, name=name, seen=seen):
                seen.append(path.name)
                if path.name == name:
                    write(path, raw[:10])
                    raise OSError(28, "PRIVATE")
                return write(path, raw)

            with self.subTest(name), mock.patch.object(Path, "write_bytes", broken):
                self.assertNotIn("PRIVATE", self.fails(contracts.DataError, "WRITE_FAILED"))
            self.assertIn(name, seen)
            self.empty()

    def test_the_stored_files_are_refused_or_cannot_be_read(self):
        backwards = iter([datetime(2026, 12, 2, tzinfo=UTC) - timedelta(seconds=step) for step in range(3)])
        self.fails(contracts.DataError, "SNAPSHOT_INVALID", now=lambda: next(backwards))
        self.empty()
        with (mock.patch.object(Path, "write_bytes", lambda path, raw: path.touch()),  # write_bytes itself needs open
              mock.patch.object(Path, "open", side_effect=OSError(5, "PRIVATE"))):
            self.assertNotIn("PRIVATE", self.fails(contracts.DataError, "SNAPSHOT_INVALID"))
        self.empty()

    def test_a_failing_rename(self):
        stop = mock.Mock(side_effect=OSError(18, "PRIVATE"))
        with mock.patch.object(fetch, "_exclusive_rename", return_value=stop):
            self.assertNotIn("PRIVATE", self.fails(contracts.DataError, "WRITE_FAILED"))
        stop.assert_called_once()
        self.empty()

    def test_an_interrupt_at_the_rename(self):
        stop = mock.Mock(side_effect=KeyboardInterrupt)
        with mock.patch.object(fetch, "_exclusive_rename", return_value=stop), self.assertRaises(KeyboardInterrupt):
            self.area()
        stop.assert_called_once()
        self.empty()

    def last_moment(self, make):
        """Take the name directly after the last look at it. Then the real operation of this system decides."""
        look, looks, before = fetch._check_target, [], []

        def looked(target):
            look(target)
            looks.append(target)
            if len(looks) == 2:
                self.assertEqual(len(self.wire.calls), 2)
                make(self.out)
                before.append(self.tree())

        with mock.patch.object(fetch, "_check_target", looked):
            self.fails(contracts.DataError, "WRITE_FAILED")
        self.assertEqual([self.tree()], before)
        self.assertEqual([path.name for path in self.store.iterdir()], ["snap"])

    def tree(self):
        """Describe the target and all it holds."""
        entries = {}
        for path in (self.out, *sorted(self.out.rglob("*"))):
            state = path.lstat()
            entries[str(path)] = (state.st_mode, state.st_dev, state.st_ino, state.st_mtime_ns,
                                  path.read_bytes() if path.is_file() else None)
        return entries

    def test_a_file_that_appears_at_the_last_moment_is_not_changed(self):
        self.last_moment(lambda out: out.write_bytes(b"theirs"))

    def test_an_empty_directory_that_appears_at_the_last_moment_is_not_changed(self):
        self.last_moment(Path.mkdir)

    def test_a_filled_directory_that_appears_at_the_last_moment_is_not_changed(self):
        def make(out):
            out.mkdir()
            (out / "manifest.json").write_bytes(b"theirs")

        self.last_moment(make)


# Name of the fault, exact old text in fetch.py, new text, test that must fail. The names become the names of the tests.
_SEND = '    return _get(f"{parts.path}?{parts.query}", headers, timeout, max_bytes)\n'
_READ = """            while response.status == 200 and len(body) < max_bytes:
                # read1 returns after one socket operation, so a slow source cannot avoid the check of the total time.
                part = response.read1(min(_CHUNK, max_bytes - len(body)))
"""
_DIRECT = "CodesRequest.test_one_direct_request_with_certificate_checks"
_REDIRECT = "CodesRequest.test_a_redirect_is_not_followed_and_its_body_is_not_read"
_SYSTEM = "Systems.test_an_unsupported_system_is_refused_before_the_first_request"
_CLEAN = "            shutil.rmtree(staging, ignore_errors=True)\n"
_RENAME = "        rename(staging, target)  # decides alone whether the name is still free\n"
_LATE = "Storing.test_an_empty_directory_that_appears_at_the_last_moment_is_not_changed"
_LOAD = """        snapshot = load(staging)
        _check_target(target)  # again, because the request took time; gives the clearer refusal
""" + _RENAME + """        staging = None
        return snapshot
"""
FAULTS = (
    ("e1_no_certificate_check", "context=ssl.create_default_context()", "context=ssl._create_unverified_context()", _DIRECT),
    ("e1_no_host_name_check", '            connection.request("GET"',
     '            connection._context.check_hostname = False\n            connection.request("GET"', _DIRECT),
    ("e1_other_port", "(_HOST, 443,", "(_HOST, 8443,", _DIRECT),
    ("e1_through_a_proxy", "(_HOST, 443,", '(os.environ["HTTPS_PROXY"][7:-2], 1,', _DIRECT),
    ("e1_second_request", _SEND, _SEND.replace("return ", "") + _SEND, _DIRECT),
    ("e1_redirect_followed", _SEND, _SEND.replace("return", "answer =")
     + '    return answer if answer[0] == 200 else _get("/", headers, timeout, max_bytes)\n', _REDIRECT),
    ("e1_body_of_a_redirect_read", "response.status == 200 and len(body)", "len(body)", _REDIRECT),
    ("e1_no_limit_while_reading", _READ,
     "            while response.status == 200:\n                part = response.read1(_CHUNK)\n",
     "CodesRequest.test_the_body_stops_at_the_limit"),
    ("e1_no_total_time_for_the_body", _READ + "                check_time()\n", _READ,
     "CodesRequest.test_the_total_time_is_limited"),
    ("e1_no_total_time_for_the_headers", "getresponse()\n            check_time()\n", "getresponse()\n",
     "CodesRequest.test_late_headers_are_refused_before_the_body_is_read"),
    ("e1_incomplete_answer_accepted", "if response.length:", "if False:", "CodesRequest.test_an_incomplete_answer_is_refused"),
    ("e2_system_checked_after_the_requests", "return target, _exclusive_rename()",
     "return target, lambda *names: _exclusive_rename()(*names)", _SYSTEM),
    ("e2_system_not_checked", "return target, _exclusive_rename()", "return target, os.rename", _SYSTEM),
    ("e3_directory_failure_not_handled", '    except OSError as error:\n        raise DataError("WRITE_FAILED: the snapshot',
     '    except LookupError as error:\n        raise DataError("WRITE_FAILED: the snapshot', "Storing.test_no_temporary_directory"),
    *((f"e3_nothing_removed_after_{name}", _CLEAN, "            pass\n", f"Storing.{test}") for name, test in (
        ("a_failed_write", "test_any_of_the_three_files_cannot_be_written"),
        ("a_failed_check", "test_the_stored_files_are_refused_or_cannot_be_read"),
        ("a_failed_rename", "test_a_failing_rename"))),
    ("e3_interrupt_leaves_files", "        if staging is not None:\n",
     "        if staging is not None and not isinstance(sys.exception(), KeyboardInterrupt):\n",
     "Storing.test_an_interrupt_at_the_rename"),
    ("e3_checked_after_the_rename", _LOAD, _RENAME + "        staging = None\n        return load(target)\n",
     "Storing.test_the_stored_files_are_refused_or_cannot_be_read"),
    ("e3_empty_directory_replaced", _RENAME, "        shutil.rmtree(target, ignore_errors=True)\n" + _RENAME, _LATE),
    ("e3_filled_directory_replaced", _RENAME, "        shutil.rmtree(target, ignore_errors=True)\n" + _RENAME,
     "Storing.test_a_filled_directory_that_appears_at_the_last_moment_is_not_changed"),
    ("e3_file_replaced", _RENAME, "        target.is_file() and target.unlink()\n" + _RENAME,
     "Storing.test_a_file_that_appears_at_the_last_moment_is_not_changed"),
    ("e3_linux_rename_may_replace", "_RENAME_NOREPLACE = -100, 1", "_RENAME_NOREPLACE = -100, 0", _LATE),
)


class Faults(unittest.TestCase):
    """Each test runs another test of this file against a copy of fetch.py without one safeguard, and expects it to fail."""

    def check(self, old, new, test):
        text = Path(fetch.__file__).read_text(encoding="utf-8")
        self.assertEqual(text.count(old), 1, "the safeguard must be in the module exactly once")
        broken = types.ModuleType(fetch.__name__)
        broken.__package__ = fetch.__package__
        exec(compile(text.replace(old, new), "fetch.py with a fault", "exec"), broken.__dict__)
        name, method = test.split(".")
        result = unittest.TestResult()
        with (mock.patch.dict(sys.modules, {fetch.__name__: broken}), mock.patch.dict(globals(), fetch=broken),
              mock.patch.object(sys.modules[fetch.__package__], "fetch", broken)):
            globals()[name](method).run(result)
        self.assertEqual((result.testsRun, result.skipped), (1, []))
        found = [trace for _, trace in (*result.failures, *result.errors)]
        self.assertTrue(found, f"{test} does not notice this fault")
        for trace in found:  # the fault itself must fail the test, not a mistake in how it was written
            self.assertNotRegex(trace, r"(?m)^(NameError|AttributeError|TypeError|SyntaxError|ImportError)\b")


def _fault_test(name, old, new, test):
    def run(self):
        self.check(old, new, test)

    run.__name__, run.__doc__ = f"test_{name}", f"caught by {test}"
    return unittest.skipUnless(sys.platform == "linux", "Linux only")(run) if "linux" in name else run


for _fault in FAULTS:
    setattr(Faults, f"test_{_fault[0]}", _fault_test(*_fault))


class Snapshots(Case):
    def changed(self, **raw):
        """Store a snapshot, replace raw answers together with their hashes and return the directory."""
        self.area()
        path = self.out / "manifest.json"
        manifest = json.loads(path.read_bytes())
        for name, body in raw.items():
            number = {"codes": 1, "prices": 2}[name]
            (self.out / f"response-{number}.json").write_bytes(body)
            manifest["responses"][number - 1]["sha256"] = hashlib.sha256(body).hexdigest()
        path.write_bytes(public.encode(manifest))
        return self.out

    def invalid(self, directory):
        with self.assertRaisesRegex(contracts.DataError, "^SNAPSHOT_INVALID: ") as caught:
            municipal.load(directory)
        return str(caught.exception)

    def test_a_stored_list_with_one_usable_municipality_is_a_damaged_snapshot(self):
        city = [item for item in public.CODE_LIST if "0784" in (item["ovKood"], item["parentOvKood"])]
        self.assertIn("fewer than 2", self.invalid(self.changed(codes=public.encode([*city, public.muni("9001", "Only vald")]))))

    def test_the_stored_code_list_has_at_most_256_kib(self):
        raw = public.encode(public.CODE_LIST)
        municipal.load(self.changed(codes=raw + b" " * (256 * 1024 - len(raw))))
        shutil.rmtree(self.out)
        self.assertIn("larger than", self.invalid(self.changed(codes=raw + b" " * (256 * 1024 + 1 - len(raw)))))

    def test_tallinn_is_refused_in_another_county_also_as_a_child(self):
        wire = public.Wire(codes=public.encode([
            public.muni("8001", "First vald"), public.muni("8002", "Second vald"), public.muni("0784", "Metropol linn", "8001")]))
        self.refused(self.cli_fetch(wire, county="0999"), 3, "CODES_INVALID")
        self.assertEqual(len(wire.calls), 1)
        self.empty()

    def test_the_directory_holds_exactly_three_files(self):
        self.area()
        for name in ("response-3.json", "desktop.ini", ".hidden", "listings.csv", "folder"):
            extra = self.out / name
            extra.mkdir() if name == "folder" else extra.touch()
            with self.subTest(name):
                problem = self.invalid(self.out)
                for expected in FILES:
                    self.assertIn(expected, problem)
                self.assertNotIn(name, problem)
            extra.rmdir() if name == "folder" else extra.unlink()
        municipal.load(self.out)

    def test_both_hashes_are_compared_before_anything_is_decoded(self):
        self.area()
        (self.out / "response-2.json").write_bytes(b"[]")
        with (mock.patch.object(municipal, "parse_codes", side_effect=AssertionError("decoded")),
              mock.patch.object(municipal, "parse_prices", side_effect=AssertionError("decoded"))):
            self.assertIn("sha256 mismatch for response-2.json", self.invalid(self.out))

    def test_official_data_is_extracted_after_the_window(self):
        self.area()
        path = self.out / "manifest.json"
        for moment in ("2026-11-30T23:59:59Z", "2026-02-30T00:00:00Z"):
            path.write_bytes(public.encode({**json.loads(path.read_bytes()), "extracted_from_utc": moment}))
            self.invalid(self.out)

    def test_paths_that_no_snapshot_has(self):
        for path in (self.root / "absent", "nul\0byte"):
            self.assertNotIn(str(self.root), self.invalid(path))

    def test_a_refusal_names_no_code_or_name_of_the_source(self):
        rows = public.price_rows()
        next(row for row in rows if (row["geoKood"], row["nimi"]) == ("9007", public.LABELS[2]))["arv"] = 21
        no_total = [row for row in public.price_rows() if (row["geoKood"], row["nimi"]) != ("9007", "KOKKU")]
        for answer in (rows, no_total, public.price_rows({"9998": [(8, 900)] * 5})):
            problem = self.fails(contracts.DataError, "RESPONSE_INVALID", public.Wire(prices=public.encode(answer)))
            self.assertNotRegex(problem, "9007|9998|Alder|district")
            self.assertIn("municipality", problem)

    def test_the_districts_keep_their_messages(self):
        rows = public.price_rows({"0298": [(8, 900)] * 5})
        rows[0]["arv"] = 9
        for answer, problem in (
                (rows, "band counts do not add up to the KOKKU count for 0298 window"),
                (rows[:-1], "district 0298 period window has band rows but no KOKKU row"),
                (public.price_rows({"9001": [(8, 900)] * 5}), "a row has an unknown district code")):
            with self.assertRaises(contracts.DataError) as caught:
                source.parse_window_response(public.encode(answer))
            self.assertEqual(str(caught.exception), problem)

    def test_a_municipality_with_only_a_total_of_zero_has_no_group(self):
        rows = public.price_rows()
        rows.append(public.price_row("9004", "KOKKU", 0, 0))
        stored = self.area(public.Wire(prices=public.encode(rows)))
        self.assertEqual({item.status for item in stored.observations if item.municipality == "9004"}, {"missing"})
        self.assertEqual(municipal.without_rows(stored), ["9004"])


class Meaning(Case):
    STATEMENTS = ("This is not a valuation", "A ratio below 1 does not prove that a listing is underpriced",
                  "One group covers a whole municipality, so towns and villages with different prices are mixed",
                  "The source does not state which municipal boundaries it applies to older sales")

    def test_the_statements_are_in_text_and_json(self):
        text = self.screen("flat,9007,50,90000\n")[1]
        result = self.rows("flat,9007,50,90000\n")
        for statement in self.STATEMENTS:
            self.assertIn(statement, text)
            self.assertIn(statement, f"{result['note']} {result['limits']}")
        self.assertNotIn("district boundaries", text)

    def test_text_gives_the_same_facts_as_json(self):
        lines = "ratio,9007,50,90000\nfew,9007,35,90000\nmasked,9006,60,90000\nzero,9001,50,90000\nabsent,9004,50,90000\n"
        text, result = self.screen(lines)[1], self.rows(lines)
        self.assertIn(f"{public.COUNTY_NAME} (0037)", text.splitlines()[1])
        blocks = text.split("\n\n")[1:]
        for row, block in zip(result["rows"], blocks, strict=False):
            place = row["municipality"]
            self.assertIn(f"  {place['name']} ({place['code']}), ", block)
            for key in ("label", "status", "tier", "reason"):
                self.assertIn(row[key], block)
            self.assertEqual("Published median" in block, row["median"] is not None)
            self.assertEqual("/ median:" in block, row["ratio"] is not None)
        self.assertEqual([row["label"] for row in result["rows"]], ["ratio", "few", "masked", "zero", "absent"])
        self.assertIn("Published number of sales: 27", blocks[2])
        self.assertIn("Published number of sales: none, because the source has no row", blocks[4])

    def test_the_receipt_lists_each_municipality_and_those_without_rows(self):
        lines = self.cli_fetch(public.Wire(), end="2026-11")[1].splitlines()
        first = lines.index("Municipalities, each with its code:") + 1
        self.assertEqual(lines[first:first + 8], [f"  {public.NAMES[code]} ({code})" for code in public.ELIGIBLE])
        self.assertIn("Municipalities without a row in any size band: Empty vald (9004)", lines)
        for number in (1, 2):
            digest = hashlib.sha256((self.out / f"response-{number}.json").read_bytes()).hexdigest()
            self.assertIn(f"SHA-256 of response-{number}.json: {digest}", lines)

    def test_a_name_that_is_the_code_of_another_municipality_is_ambiguous(self):
        self.renamed("9001")
        problem = self.refused(self.screen("a,9001,50,90000\n"), 2, "LISTINGS_ROW")
        self.assertIn("row 2: municipality is ambiguous; use a code or full name that fits only one.", problem)
        for entry, code in (("9007", "9007"), ("Quiet vald", "9001")):  # each still has an entry that fits it alone
            self.assertEqual(self.rows(f"a,{entry},50,90000\n")["rows"][0]["municipality"]["code"], code)

    def test_a_municipality_that_fits_by_code_and_name_is_one_match(self):
        self.renamed("9007")
        self.assertEqual(self.rows("a,9007,50,90000\n")["rows"][0]["median"], "2000.00")

    def test_tallinn_comes_before_every_other_match(self):
        for name in ("0784", "0298", "Kesklinn"):
            with self.subTest(name):
                self.renamed(name)
                self.refused(self.screen(f"a,{name},50,90000\n"), 2, "TALLINN_USE_DISTRICTS")
                self.assertEqual(self.rows("a,9007,50,90000\n")["rows"][0]["municipality"]["name"], name)
                shutil.rmtree(self.out)

    def renamed(self, name):
        """Store a snapshot in which municipality 9007 has this name."""
        codes = copy.deepcopy(public.CODE_LIST)
        codes[0]["ovNimi"] = name
        self.area(public.Wire(codes=public.encode(codes)))

    def test_an_unknown_command_adds_only_the_two_names(self):
        problem = public.cli("nonsense")[2]
        self.assertIn("(choose from validate, benchmark, page, fetch, screen, fetch-area, screen-area)",
                      problem.replace("'", ""))  # Python versions differ in the quotes


if __name__ == "__main__":
    unittest.main()
