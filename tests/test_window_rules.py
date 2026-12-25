"""Rules of the window snapshot, the single request and the listings file. All data is invented, no connection is live."""

import ctypes
import errno
import http.client
import io
import json
import os
import ssl
import subprocess
import sys
import unittest
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from unittest import mock

from eesti_property_value import fetch, screen, window
from eesti_property_value.__main__ import estonian
from eesti_property_value.contracts import BANDS, DISTRICTS, DataError, InputError
from eesti_property_value.source import ENDPOINT, parse_response, requests_plan
from tests import synthetic
from tests import test_window_screen as frozen
from tests.test_cli import ENV, ROOT
from tests.test_offline import watched

BODY = frozen.encode(frozen.make_rows())
LISTING = "a,Kesklinn,50,90000\n"
DECEMBER = datetime(2026, 12, 2, 10, 30, tzinfo=UTC)


def answer(body=BODY, status=200, headers=None):
    return lambda *_: (status, headers or {}, body)


class Windows(unittest.TestCase):
    def test_every_allowed_window_has_twelve_months_and_one_query(self):
        ends = [f"{year}-{month:02d}" for year in range(2018, 2027) for month in range(1, 13)]
        ends = [end for end in ends if "2018-12" <= end <= "2026-12"]
        self.assertEqual(len(ends), 97)
        for end in ends:
            params = window.request_params(end)
            months = [int(params[year]) * 12 + int(params[month])
                      for year, month in (("aastast", "kuust"), ("aastani", "kuuni"))]
            self.assertEqual(months[1] - months[0], 11, end)
            self.assertEqual(f"{params['aastani']}-{int(params['kuuni']):02d}", end)
            self.assertEqual(f"{params['aastast']}-{int(params['kuust']):02d}", window.first_month(end))
            self.assertEqual(list(params), list(requests_plan()[0]))
            self.assertFalse(params["kuust"].startswith("0") or params["kuuni"].startswith("0"))
            self.assertEqual(window.check_end(end), end)
        self.assertEqual((window.first_month("2018-12"), window.first_month("2019-01")), ("2018-01", "2018-02"))

    def test_refused_ends(self):
        for end, code in (("2026-11\n", "END_FORMAT"), ("\u0662026-11", "END_FORMAT"), ("2026-00", "END_FORMAT"),
                          ("2026-13", "END_FORMAT"), (" 2026-11", "END_FORMAT"), ("", "END_FORMAT"),
                          ("0000-01", "END_RANGE"), ("2018-11", "END_RANGE"), ("2027-01", "END_RESERVED"),
                          ("2027-12", "END_RESERVED"), ("9999-12", "END_RESERVED")):
            with self.subTest(end), self.assertRaisesRegex(InputError, f"^{code}: "):
                window.check_end(end)

    def test_the_same_rows_mean_the_same_as_in_a_quarter(self):
        params = {**requests_plan()[0], "perioodid": "201801-201803"}
        rows = frozen.make_rows()
        in_quarter = parse_response(frozen.encode([{**row, "periood": "201801-201803"} for row in rows]), params)
        in_window = window.parse(frozen.encode(rows))
        fields = ("district", "band", "status", "count", "median", "mean", "sd")
        self.assertEqual(len(in_window), 40)
        self.assertEqual([[getattr(item, name) for name in fields] for item in in_window],
                         [[getattr(item, name) for name in fields] for item in in_quarter])
        self.assertFalse(hasattr(in_window[0], "quarter"))

    def test_an_observation_never_carries_a_price_it_must_not_show(self):
        price = Decimal("2000.00")
        for status, count in (("available", 4), ("available", None), ("suppressed", 9), ("missing", None), ("other", 9)):
            with self.subTest(status), self.assertRaises(DataError):
                window.WindowObservation("0298", BANDS[0], status, count, price, price, price)


class Case(frozen.Base):
    def snapshot(self, change=None, raw=BODY):
        """Write a valid snapshot, change its manifest and return the directory."""
        self.number = getattr(self, "number", 0) + 1
        directory = frozen.write_snapshot(self.root / f"snapshot{self.number}", raw)
        if change:
            path = directory / "manifest.json"
            manifest = json.loads(path.read_bytes())
            change(manifest)
            path.write_bytes(json.dumps(manifest).encode())
        return directory

    def invalid(self, directory):
        with self.assertRaisesRegex(DataError, "^SNAPSHOT_INVALID: ") as caught:
            window.load(directory)
        return str(caught.exception)


class Loader(Case):
    def test_changed_manifests(self):
        window.load(self.snapshot())

        def entry(**new):
            return lambda m: m["responses"][0].update(new)

        def params(**new):
            return lambda m: m["responses"][0]["params"].update(new)

        changes = [
            *(lambda m, key=key: m.pop(key) for key in window._WINDOW_KEYS),
            *(lambda m, new=new: m.update(new) for new in (
                {"extra": 1}, {"schema": 1}, {"schema": "2"}, {"schema": 2.0}, {"schema": True}, {"synthetic": 1},
                {"source": "https://example.invalid"}, {"attribution": ""}, {"adapter_version": 2}, {"adapter_version": "1"},
                {"window_from": "2025-11"}, {"window_from": None}, {"window_to": "2026-12"}, {"window_to": "2026-10"},
                {"window_to": 202611}, {"window_to": "2018-11", "window_from": "2017-12"},
                {"extracted_from_utc": "2026-12-02T00:00:02Z"}, {"extracted_from_utc": "2026-02-30T00:00:00Z"},
                {"extracted_to_utc": "2026-12-02"}, {"extracted_to_utc": None}, {"responses": []}, {"responses": {}},
                {"responses": [None]})),
            lambda m: m["responses"].append(m["responses"][0]),
            entry(file="../response-1.json"), entry(file="response-2.json"), entry(extra=1), entry(params=[]),
            entry(sha256="A" * 64), entry(sha256=None),
            params(kuust="11"), params(kuust=12), params(perioodid=None), params(loikeAlt="5"), params(extra=""),
            lambda m: m["responses"][0]["params"].pop("asumKood"),
        ]
        for number, change in enumerate(changes):
            with self.subTest(number):
                self.invalid(self.snapshot(change))

    def test_official_data_is_extracted_after_the_window(self):
        def official(moment):
            return self.snapshot(lambda m: m.update(synthetic=False, extracted_from_utc=moment))

        self.invalid(official("2026-11-30T23:59:59Z"))
        self.assertFalse(window.load(official("2026-12-01T00:00:00Z")).manifest["synthetic"])
        self.assertTrue(window.load(self.snapshot(lambda m: m.update(extracted_from_utc="2000-01-01T00:00:00Z"))))

    def test_the_last_window_before_the_reserve(self):
        def until(end, moment, synthetic=False):
            def change(manifest):
                manifest.update(synthetic=synthetic, window_from=window.first_month(end), window_to=end,
                                extracted_from_utc=moment, extracted_to_utc="2027-03-01T00:00:00Z")
                manifest["responses"][0]["params"] = window.request_params(end)

            return self.snapshot(change)

        for moment in ("2026-12-02T00:00:00Z", "2026-12-31T00:00:00Z", "2026-12-31T23:59:59Z"):
            with self.subTest(moment):
                self.invalid(until("2026-12", moment))
        for moment in ("2027-01-01T00:00:00Z", "2027-02-28T00:00:00Z"):
            with self.subTest(moment):
                manifest = window.load(until("2026-12", moment)).manifest
                self.assertEqual((manifest["window_from"], manifest["window_to"]), ("2026-01", "2026-12"))
        for synthetic in (False, True):  # every other value fits, so only the month itself is refused
            with self.subTest(synthetic=synthetic):
                self.invalid(until("2027-01", "2027-02-01T00:00:00Z", synthetic))

    def test_files(self):
        self.invalid(self.root / "absent")
        self.invalid("nul\0byte")
        for name in ("manifest.json", "response-1.json"):
            directory = self.snapshot()
            (directory / name).unlink()
            self.assertNotIn(str(self.root), self.invalid(directory))
        directory = self.snapshot()
        path = directory / "manifest.json"
        raw = path.read_bytes()
        for changed in (b"\xef\xbb\xbf" + raw, b"\xff", b"[" * 60000, b"[]", raw + b" " * (65537 - len(raw)),
                        raw.replace(b'"schema": 2,', b'"schema": 2, "schema": 2,')):
            path.write_bytes(changed)
            self.invalid(directory)
        path.write_bytes(raw + b" " * (65536 - len(raw)))
        window.load(directory)

    def test_response_limits_and_contents(self):
        window.load(self.snapshot(raw=BODY + b" " * (1048576 - len(BODY))))
        self.assertIn("larger than", self.invalid(self.snapshot(raw=BODY + b" " * (1048577 - len(BODY)))))
        changes = (
            {"geoKood": None}, {"geoKood": []}, {"geoKood": "9999"}, {"nimi": 1}, {"nimi": "98765"}, {"periood": ""},
            {"arv": True}, {"arv": 4.0}, {"peidetud": False}, {"yhikuHindMed": "98765.43"}, {"yhikuHindMax": None},
            {"nimi": BANDS[1].label},
        )
        for change in changes:  # row 6 is the first row of Kesklinn: 4 masked sales
            rows = frozen.make_rows()
            rows[6].update(change)
            with self.subTest(change):
                self.assertNotIn("98765", self.invalid(self.snapshot(raw=frozen.encode(rows))))
        for label in (BANDS[2].label, "KOKKU"):  # the counts still add up to the total
            rows = frozen.make_rows()
            rows.append(dict(next(row for row in rows if row["nimi"] == label)))
            with self.subTest(duplicate=label):
                self.assertIn("same segment", self.invalid(self.snapshot(raw=frozen.encode(rows))))
        rows = frozen.make_rows()
        rows[0]["yhikuHindMin"] = "1000000.00"
        self.invalid(self.snapshot(raw=frozen.encode(rows)))
        masked = {(district, band.label): (3, 0) for district in DISTRICTS for band in BANDS}
        self.assertIn("no published price", self.invalid(self.snapshot(raw=frozen.encode(frozen.make_rows(masked)))))
        self.invalid(self.snapshot(raw=b"[]"))
        self.invalid(self.snapshot(raw=frozen.encode([row for row in rows if row["nimi"] != "KOKKU"])))

    def test_an_older_snapshot_is_refused_by_screen(self):
        listings = self.root / "listings.csv"
        listings.write_text(frozen.HEADER + LISTING, encoding="utf-8")
        example = ROOT / "examples" / "synthetic"
        self.refused(frozen.cli("screen", "--snapshot", example, "--listings", listings), 3, "SNAPSHOT_INVALID")


class Fetch(Case):
    def fetch(self, transport=None, end="2026-11", out=None, now=lambda: DECEMBER):
        return fetch.fetch(end, out or self.root / "out", transport=transport or answer(), now=now)

    def fails(self, kind, code, *arguments, **options):
        with self.assertRaisesRegex(kind, f"^{code}: "):
            self.fetch(*arguments, **options)

    def empty(self):
        self.assertEqual(list(self.root.iterdir()), [])

    def test_the_stored_snapshot_is_the_returned_one(self):
        moments = iter([DECEMBER, DECEMBER, DECEMBER + timedelta(seconds=3)])
        stored = self.fetch(now=lambda: next(moments))
        self.assertEqual(stored, window.load(self.root / "out"))
        self.assertEqual([path.name for path in self.root.iterdir()], ["out"])
        self.assertEqual((stored.manifest["extracted_from_utc"], stored.manifest["extracted_to_utc"]),
                         ("2026-12-02T10:30:00Z", "2026-12-02T10:30:03Z"))

    def test_the_month_must_be_over_in_utc(self):
        tallinn = timezone(timedelta(hours=2))
        never = mock.Mock(side_effect=AssertionError("a request was made"))
        for moment in (datetime(2026, 11, 30, 23, 59, 59, tzinfo=UTC), datetime(2026, 12, 1, 1, 59, tzinfo=tallinn)):
            self.fails(InputError, "END_UNFINISHED", never, now=lambda moment=moment: moment)
        self.empty()
        self.fetch(now=lambda: datetime(2026, 12, 1, tzinfo=UTC))

    def test_december_2026_must_be_over_in_utc(self):
        tallinn = timezone(timedelta(hours=2))
        get = mock.Mock(side_effect=AssertionError("a request was made"))
        for moment in (DECEMBER, datetime(2026, 12, 31, tzinfo=UTC), datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC),
                       datetime(2027, 1, 1, 1, 59, 59, tzinfo=tallinn)):
            with (self.subTest(moment), mock.patch.object(fetch, "https_get", get),
                  mock.patch.object(fetch, "_clock", return_value=moment)):
                self.refused(frozen.cli("fetch", "--end", "2026-12", "--out", self.root / "out"), 2, "END_UNFINISHED")
                self.empty()
        get.assert_not_called()

    def test_december_2026_is_one_request_as_soon_as_it_is_over(self):
        tallinn = timezone(timedelta(hours=2))
        for number, moment in enumerate((datetime(2027, 1, 1, tzinfo=UTC), datetime(2027, 1, 1, 2, tzinfo=tallinn),
                                         datetime(2027, 6, 1, tzinfo=UTC))):
            get, out = mock.Mock(side_effect=answer()), self.root / f"out{number}"
            with (self.subTest(moment), mock.patch.object(fetch, "https_get", get),
                  mock.patch.object(fetch, "_clock", return_value=moment)):
                status, text, problem = frozen.cli("fetch", "--end", "2026-12", "--out", out)
                self.assertEqual((status, problem), (0, ""))
                self.assertIn("2026-01 to 2026-12", text)
                (url, *_), = (call.args for call in get.call_args_list)
                self.assertEqual(url, f"{ENDPOINT}?statistikaLiik=korteriomand&aastast=2026&kuust=1&aastani=2026&kuuni=12"
                                 "&perioodid=&mkKood=0037&ovKood=" + "%2C".join(DISTRICTS) + "&asumKood=&piirkondId=0"
                                 "&tehinguLiik=&loikeAlt=0&loikeYlevalt=0&grupeeri=false")
                manifest = window.load(out).manifest
                self.assertEqual((manifest["window_from"], manifest["window_to"]), ("2026-01", "2026-12"))
                self.assertEqual(manifest["responses"][0]["params"],
                                 {**requests_plan()[0], "aastast": "2026", "kuust": "1", "aastani": "2026", "kuuni": "12",
                                  "perioodid": ""})

    def test_the_reserve_is_refused_at_any_time(self):
        get = mock.Mock(side_effect=AssertionError("a request was made"))
        for moment in (DECEMBER, datetime(2027, 1, 1, tzinfo=UTC), datetime(2027, 2, 1, tzinfo=UTC),
                       datetime(2100, 1, 1, tzinfo=UTC)):
            for end in ("2027-01", "2027-03", "2028-01"):
                with (self.subTest(end, moment=moment), mock.patch.object(fetch, "https_get", get),
                      mock.patch.object(fetch, "_clock", return_value=moment)):
                    for out in (self.root / "out", self.root):  # an unusable directory does not come first
                        self.refused(frozen.cli("fetch", "--end", end, "--out", out), 2, "END_RESERVED")
                    self.empty()
        get.assert_not_called()

    def test_order_of_refusals(self):
        never = mock.Mock(side_effect=AssertionError("a request was made"))

        def early():
            return datetime(2026, 11, 1, tzinfo=UTC)

        self.fails(InputError, "END_FORMAT", never, end="x", out=self.root, now=early)
        self.fails(InputError, "END_RANGE", never, end="2018-11", out=self.root, now=early)
        self.fails(InputError, "END_UNFINISHED", never, out=self.root, now=early)
        self.fails(InputError, "END_UNFINISHED", never, end="2026-12", out=self.root)
        self.fails(InputError, "OUT_EXISTS", never, out=self.root)
        file = self.root / "file"
        file.touch()
        self.fails(InputError, "OUT_EXISTS", never, out=file)
        self.fails(InputError, "OUT_PARENT", never, out=file / "out")

    def test_a_dangling_link_exists(self):
        link = self.root / "link"
        try:
            link.symlink_to(self.root / "nowhere", target_is_directory=True)
        except OSError:
            self.skipTest("this account cannot make links")
        self.fails(InputError, "OUT_EXISTS", out=link)
        self.assertTrue(link.is_symlink())

    def test_a_failing_connection_leaves_nothing(self):
        for error, code in ((TimeoutError("98765"), "TIMEOUT"), (ConnectionResetError("98765"), "NETWORK"),
                            (ssl.SSLError("98765"), "NETWORK"), (http.client.IncompleteRead(b"98765"), "NETWORK"),
                            (http.client.BadStatusLine("98765"), "NETWORK")):
            with self.subTest(code), mock.patch.object(fetch, "https_get", side_effect=error) as get:
                result = frozen.cli("fetch", "--end", "2026-11", "--out", self.root / "out")
                self.refused(result, 3, code)
                self.assertNotIn("98765", result[2])
                self.assertEqual(get.call_count, 1)
                self.empty()

    def test_refused_answers(self):
        for transport, code in ((answer(status=204), "HTTP_STATUS"), (answer(status=302, body=b""), "HTTP_STATUS"),
                                (answer(headers={"content-encoding": "identity, br"}), "ENCODING"),
                                (answer(body=b"[]"), "RESPONSE_INVALID"), (answer(body=BODY[:-1]), "RESPONSE_INVALID")):
            self.fails(DataError, code, transport)
            self.empty()
        self.fetch(answer(headers={"content-encoding": " Identity "}, body=BODY + b" " * (1048576 - len(BODY))))

    def test_a_directory_made_by_someone_else_survives(self):
        out = self.root / "out"

        def slow(*_):
            out.mkdir()
            (out / "theirs").touch()
            return 200, {}, BODY

        self.fails(InputError, "OUT_EXISTS", slow)
        self.assertEqual([path.name for path in self.root.rglob("*")], ["out", "theirs"])

    def test_a_directory_made_at_the_last_moment_survives(self):
        out, rename = self.root / "out", fetch._exclusive_rename()

        def late(source, target):
            out.mkdir()
            (out / "theirs").touch()
            rename(source, target)

        with mock.patch.object(fetch, "_exclusive_rename", return_value=late):
            self.fails(DataError, "WRITE_FAILED")
        self.assertEqual([path.name for path in self.root.rglob("*")], ["out", "theirs"])

    def test_every_failure_while_storing_leaves_nothing(self):
        full = OSError(28, "98765")
        for target, name, failure in (
                (fetch.tempfile, "mkdtemp", {"side_effect": full}), (Path, "write_bytes", {"side_effect": full}),
                (fetch, "_exclusive_rename", {"return_value": mock.Mock(side_effect=full)})):
            with self.subTest(name), mock.patch.object(target, name, **failure):
                self.fails(DataError, "WRITE_FAILED")
                self.empty()
        stopped = mock.Mock(side_effect=KeyboardInterrupt)
        with (mock.patch.object(fetch, "_exclusive_rename", return_value=stopped),
              self.assertRaises(KeyboardInterrupt)):
            self.fetch()
        self.empty()
        backwards = iter([DECEMBER, DECEMBER, DECEMBER - timedelta(seconds=1)])
        self.fails(DataError, "SNAPSHOT_INVALID", now=lambda: next(backwards))
        self.empty()

    # The last step gives the snapshot its name and never replaces what has that name already.

    def tree(self):
        """Describe every entry below the root, except the directory that fetch is still filling."""
        entries = {}
        for path in sorted(self.root.rglob("*")):
            name = path.relative_to(self.root)
            if not name.parts[0].startswith(".epv-fetch-"):
                state = path.lstat()
                entries[str(name)] = (state.st_mode, state.st_dev, state.st_ino, state.st_mtime_ns,
                                      os.readlink(path) if path.is_symlink() else None,
                                      path.read_bytes() if path.is_file() else None)
        return entries

    def links_work(self):
        link = self.root / "probe"
        try:
            link.symlink_to(self.root / "nowhere", target_is_directory=True)
        except OSError as error:
            if getattr(error, "winerror", None) != 1314:  # Windows: the account has no right to make links
                raise
            return False
        link.unlink()
        return True

    def survives(self, make):
        """Run the real operation of this system directly after someone else has taken the name."""
        out, rename, before = self.root / "out", fetch._exclusive_rename(), []

        def late(source, target):
            self.assertEqual(sorted(path.name for path in source.iterdir()), ["manifest.json", "response-1.json"])
            make(out)
            before.append(self.tree())
            rename(source, target)

        with mock.patch.object(fetch, "_exclusive_rename", return_value=late):
            self.fails(DataError, "WRITE_FAILED")
        self.assertEqual([self.tree()], before)
        self.assertIn("out", before[0])
        self.assertEqual([path.name for path in self.root.iterdir() if path.name.startswith(".epv-fetch-")], [])

    def test_a_file_survives(self):
        self.survives(lambda out: out.write_bytes(b"theirs"))

    def test_an_empty_file_survives(self):
        self.survives(Path.touch)

    def test_an_empty_directory_survives(self):
        self.survives(Path.mkdir)

    def test_a_filled_directory_survives(self):
        def make(out):
            out.mkdir()
            (out / "manifest.json").write_bytes(b"theirs")

        self.survives(make)

    def link_survives(self, name):
        if not self.links_work():
            self.skipTest("this account cannot make links")
        (self.root / "empty").mkdir()
        (self.root / "filled").mkdir()
        (self.root / "filled" / "theirs").write_bytes(b"theirs")
        self.survives(lambda out: out.symlink_to(self.root / name, target_is_directory=True))
        self.assertEqual(os.path.exists(self.root / "out"), name != "nowhere")

    def test_a_link_to_an_empty_directory_survives(self):
        self.link_survives("empty")

    def test_a_link_to_a_filled_directory_survives(self):
        self.link_survives("filled")

    def test_a_link_to_nowhere_survives(self):
        self.link_survives("nowhere")

    def library(self, answer):
        """Stand in for the C library of Linux. Its one function gives this answer."""
        return mock.patch.object(ctypes, "CDLL", return_value=mock.Mock(spec=["renameat2"], renameat2=answer))

    def no_other_rename(self):
        other = mock.Mock(side_effect=AssertionError("another way of renaming was tried"))
        return mock.patch.multiple(os, rename=other, replace=other, renames=other, link=other)

    def test_a_failure_on_linux_is_final(self):
        for number in (errno.EEXIST, errno.EINVAL, errno.ENOSYS, errno.EPERM, errno.EXDEV, 0):
            def answer(*_, number=number):
                ctypes.set_errno(number)
                return -1

            renameat2 = mock.Mock(side_effect=answer)
            with (self.subTest(number), mock.patch.object(sys, "platform", "linux"), self.library(renameat2) as library,
                  self.no_other_rename()):
                with self.assertRaisesRegex(DataError, "^WRITE_FAILED: ") as caught:
                    self.fetch()
                self.assertEqual(caught.exception.__cause__.errno, number)
                self.empty()
                library.assert_called_once_with(None, use_errno=True)
                (at, source, to, target, flags), = (call.args for call in renameat2.call_args_list)
                self.assertEqual((at, to, target, flags), (-100, -100, os.fsencode(self.root / "out"), 1))
                self.assertTrue(source.startswith(os.fsencode(self.root / ".epv-fetch-")))
                self.assertEqual((renameat2.argtypes, renameat2.restype), (
                    (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint), ctypes.c_int))

    def test_a_failure_on_windows_is_final(self):
        for number in (errno.EEXIST, errno.EINVAL, errno.ENOSYS, errno.EPERM):
            rename = mock.Mock(side_effect=OSError(number, "98765"))
            with (self.subTest(number), mock.patch.object(sys, "platform", "win32"), self.no_other_rename(),
                  mock.patch.object(os, "rename", rename)):
                self.fails(DataError, "WRITE_FAILED")
                self.assertEqual(rename.call_count, 1)
                self.empty()

    def test_an_unsupported_system_is_refused_before_the_request(self):
        never = mock.Mock(side_effect=AssertionError("a request was made"))
        systems = [(name, {}) for name in ("darwin", "freebsd14", "cygwin", "android")]
        systems += [("linux", {"return_value": mock.Mock(spec=[])}), ("linux", {"side_effect": OSError("98765")})]
        for name, library in systems:
            with (self.subTest(name, **library), mock.patch.object(sys, "platform", name),
                  mock.patch.object(ctypes, "CDLL", **library), self.no_other_rename(),
                  mock.patch.object(fetch, "https_get", never)):
                self.refused(frozen.cli("fetch", "--end", "2025-12", "--out", self.root / "out"), 3, "WRITE_FAILED")
                self.empty()
                self.fails(InputError, "OUT_EXISTS", never, out=self.root)
        never.assert_not_called()

    @unittest.skipUnless(sys.platform == "linux", "C strings are used on Linux only")
    def test_a_name_is_never_cut_at_a_null_byte(self):
        self.fails(DataError, "WRITE_FAILED", out=f"{self.root / 'out'}\0more")
        self.empty()


class Pieces(io.RawIOBase):
    """The receiving side of an invented connection: every read returns one piece."""

    def __init__(self, pieces, clock):
        self.pieces, self.clock = list(pieces), clock

    def readable(self):
        return True

    def readinto(self, buffer):
        self.clock[0] += 1
        if not self.pieces:
            return 0
        piece = self.pieces.pop(0)
        if isinstance(piece, Exception):
            raise piece
        size = min(len(buffer), len(piece))
        buffer[:size] = piece[:size]
        if piece[size:]:
            self.pieces.insert(0, piece[size:])
        return size


class HttpsGet(unittest.TestCase):
    url = f"{ENDPOINT}?a=1&b="

    def get(self, *pieces, maximum=1048577, timeout=30, url=None):
        """Run https_get against these received pieces. Every read takes one invented second."""
        clock, sent, made = [0], [], []

        def connect(connection):
            made.append((connection.host, connection.port, connection.timeout, connection._context))
            connection.sock = mock.Mock(sendall=sent.append,
                                        makefile=lambda *_: io.BufferedReader(Pieces(pieces, clock)))

        environment = {"HTTPS_PROXY": "http://proxy.invalid:1", "https_proxy": "http://proxy.invalid:1"}
        with (mock.patch.object(http.client.HTTPSConnection, "connect", connect),
              mock.patch.object(fetch.time, "monotonic", lambda: clock[0]), mock.patch.dict(os.environ, environment)):
            try:
                return fetch.https_get(url or self.url, dict(fetch.HEADERS), timeout, maximum)
            finally:
                self.sent, self.made = b"".join(sent), made

    def refused(self, code, *pieces, **options):
        with self.assertRaisesRegex(DataError, f"^{code}: "):
            self.get(*pieces, **options)

    def test_what_is_sent(self):
        result = self.get(b"HTTP/1.1 200 OK\r\nX-Name: 1\r\nx-name: 2\r\nContent-Length: 4\r\n\r\n[", b"1", b"]", b"\nmore")
        self.assertEqual(result, (200, {"x-name": "1, 2", "content-length": "4"}, b"[1]\n"))
        lines = self.sent.decode("ascii").split("\r\n")
        self.assertEqual(lines[0], "GET /api/tehingud/hinnad?a=1&b= HTTP/1.1")
        self.assertEqual(sorted(lines[1:-2]), [
            "Accept-Encoding: identity", "Accept: application/json", "Host: statistika.kataster.ee",
            "User-Agent: statistics-snapshot/1"])
        host, port, timeout, context = self.made[0]
        self.assertEqual((len(self.made), host, port, timeout), (1, "statistika.kataster.ee", 443, 30))
        self.assertEqual((context.verify_mode, context.check_hostname), (ssl.CERT_REQUIRED, True))

    def test_the_address_without_a_query_is_sent_without_a_question_mark(self):
        self.assertEqual(self.get(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n[]", url=ENDPOINT)[::2], (200, b"[]"))
        self.assertEqual(self.sent.split(b"\r\n")[0], b"GET /api/tehingud/hinnad HTTP/1.1")
        self.assertEqual([made[:2] for made in self.made], [("statistika.kataster.ee", 443)])

    def test_the_query_is_sent_as_it_is(self):
        for query in ("a=1", "a=%23&b=%2C", "a=1?b=/x//y&c=@example.invalid:1"):
            self.get(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n", url=f"{ENDPOINT}?{query}")
            self.assertEqual(self.sent.split(b"\r\n")[0].decode(), f"GET /api/tehingud/hinnad?{query} HTTP/1.1")

    def test_only_the_official_address(self):
        host, path = "statistika.kataster.ee", "/api/tehingud/hinnad"
        addresses = [
            *(f"{scheme}{host}{path}" for scheme in ("http://", "HTTPS://", "ftp://", "https:", "//", "", " https://")),
            *(f"https://{user}@{host}{path}" for user in ("", "user", "user:word", "example.invalid")),
            *(f"https://{host}{port}{path}" for port in (":", ":443", ":80", ":8443")),
            *(f"https://{other}{path}" for other in (
                "example.invalid", f"{host}.", f"{host}.example.invalid", f"example.{host}", "kataster.ee", host.upper(),
                f"{host}@example.invalid", f"example.invalid/{host}", "127.0.0.1", "")),
            *(f"https://{host}{other}" for other in (
                "", "/", "/api/tehingud", "/api/tehingud/", f"/{path}", f"/api/..{path}", "/api/tehingud/Hinnad",
                "/api/tehingud/hinnad2", "/api/tehingud/hinna%64")),
            *(ENDPOINT + suffix for suffix in (
                "/", "//", "/x", "/..", "/../hinnad", "x", ".json", ".example.invalid", ";", ";a=1", "%3F", "%23", "&a=1",
                ":443", "\\", " ", "\t", "\n")),
        ]
        addresses += [f"{address}?a=1" for address in addresses]
        addresses += [f"{ENDPOINT}{end}" for end in ("#", "#x", "#?a=1", "?#", "?a=1#", "?a=1#x", "?a=1&b=#?c=2", "?a=1##")]
        for url in addresses:
            with self.subTest(url):
                self.refused("NETWORK", url=url)
                self.assertEqual((self.made, self.sent), ([], b""))

    def test_a_redirect_is_not_followed_and_its_body_is_not_read(self):
        head = b"HTTP/1.1 302 Found\r\nLocation: https://example.invalid/\r\nContent-Length: 9\r\n\r\n"
        self.assertEqual(self.get(head, OSError())[::2], (302, b""))
        self.assertEqual(self.sent.count(b"GET"), 1)

    def test_the_body_stops_at_the_limit(self):
        for head in (b"HTTP/1.1 200 OK\r\nContent-Length: 40\r\n\r\n", b"HTTP/1.1 200 OK\r\n\r\n"):
            self.assertEqual(self.get(head, b"0123456789" * 4, maximum=11)[2], b"01234567890")
        chunked = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n", b"3\r\n[1,\r\n", b"3\r\n 2]\r\n0\r\n\r\n"
        self.assertEqual(self.get(*chunked)[2], b"[1, 2]")
        self.assertEqual(self.get(*chunked, maximum=4)[2], b"[1, ")

    def test_incomplete_and_broken_answers(self):
        self.refused("NETWORK", b"HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\n", b"[1]")
        self.refused("NETWORK", b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n9\r\n[1]")
        self.refused("NETWORK", b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\n[1]")
        self.refused("NETWORK", b"98765\r\n\r\n")
        self.refused("NETWORK")
        self.refused("NETWORK", b"HTTP/1.1 200 OK\r\n\r\n[", ConnectionResetError())
        self.refused("TIMEOUT", b"HTTP/1.1 200 OK\r\n\r\n[", TimeoutError())

    def test_the_total_time_is_limited(self):
        head = b"HTTP/1.1 200 OK\r\n\r\n"
        self.assertEqual(self.get(head, *[b" "] * 28)[2], b" " * 28)  # 30 reads with the end, so 30 seconds
        self.refused("TIMEOUT", head, *[b" "] * 29)
        self.refused("TIMEOUT", head[:-2], b"\r\n", timeout=1)

    def test_late_headers_are_refused_before_the_body_is_read(self):
        for status in (b"200 OK", b"302 Found", b"404 Not Found", b"500 Internal Server Error"):
            head = b"HTTP/1.1 " + status + b"\r\nContent-Length: 9\r\n"
            with self.subTest(status):
                self.assertEqual(self.get(head, b"\r\n", b"[1, 2, 3]", timeout=3)[0], int(status[:3]))
                self.refused("TIMEOUT", head, b"\r\n", ConnectionResetError("the body was read"), timeout=1)


class Listings(Case):
    def read(self, text):
        path = self.root / "listings.csv"
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8", "surrogatepass"))
        return screen.read_listings(path)

    def fails(self, code, text):
        with self.assertRaisesRegex(InputError, f"^{code}: ") as caught:
            self.read(text)
        self.assertNotIn("98765", str(caught.exception))
        return str(caught.exception)

    def test_accepted_forms(self):
        expected = [(2, "a, b", "0482", Decimal("48.5"), 1000), (4, "a, b", "0614", Decimal("249.99"), 100_000_000)]
        comma = '"a, b", mustamae ,"48,5",1000\n\n" a, b\t",Põhja-Tallinn,249.99,100000000'
        semicolon = 'a, b;0482;48,5;1000\n\na, b;PÕHJA-TALLINN;249,99;100000000\n  \n'
        for text in (frozen.HEADER + comma, frozen.HEADER.replace(",", ";") + semicolon):
            for changed in (text, "\ufeff" + text, text.replace("\n", "\r\n"), text.replace("\n", "\r")):
                rows = [(item.row, item.label, item.district, item.area, item.price) for item in self.read(changed)]
                self.assertEqual(rows, expected)

    def test_the_file(self):
        head = frozen.HEADER + LISTING
        self.assertEqual(len(self.read(head + "\n" * (1048576 - len(head)))), 1)
        for text in (head + "\n" * (1048577 - len(head)), head.encode("utf-16"), b"\xff", head + "\ud800"):
            self.fails("LISTINGS_FILE", text)
        for path in (self.root, self.root / "absent", "nul\0byte"):
            with self.assertRaisesRegex(InputError, "^LISTINGS_FILE: "):
                screen.read_listings(path)

    def test_the_header(self):
        for header in ("", "\n" + frozen.HEADER, "\ufeff\ufeff" + frozen.HEADER, frozen.HEADER.upper(),
                       "label;district,area_m2;price_eur\n", '"label",district,area_m2,price_eur\n',
                       "label,district,area_m2,price_eur \n", "district,label,area_m2,price_eur\n",
                       "label,district,area_m2,price_eur,98765\n"):
            with self.subTest(header):
                self.fails("LISTINGS_HEADER", header + LISTING)

    def test_the_number_of_rows(self):
        self.assertEqual(len(self.read(frozen.HEADER + LISTING * 500)), 500)
        self.fails("LISTINGS_COUNT", frozen.HEADER + LISTING * 501)
        for text in (frozen.HEADER, frozen.HEADER.strip(), frozen.HEADER + "\n\n"):
            self.fails("LISTINGS_COUNT", text)

    def test_bad_rows_name_the_record(self):
        for row in ("98765", "98765,Kesklinn,50", "98765,Kesklinn,50,90000,", "98765,Kesklinn,48,5,90000", ",,,", '""',
                    '"98765"x,Kesklinn,50,90000', '"98765,Kesklinn,50,90000',
                    " ,Kesklinn,50,90000", "x" * 101 + ",Kesklinn,50,90000", "a,98765,50,90000", "a,,50,90000",
                    "a,Kesklinn,9.99,90000", "a,Kesklinn,250,90000", "a,Kesklinn,98765,90000", "a,Kesklinn,50.123,90000",
                    "a,Kesklinn,5e1,90000", "a,Kesklinn,-50,90000", "a,Kesklinn,50,999", "a,Kesklinn,50,100000001",
                    "a,Kesklinn,50,090000", "a,Kesklinn,50,98765.00", "a,Kesklinn,50,98 765", "a,Kesklinn,50,+98765",
                    "a,Kesklinn,50,\u0669\u0660\u0660\u0660", "a,Kesklinn,50,1234567890", "a,Kesklinn,50,"):
            with self.subTest(row):
                # Record 2 spans two lines, record 3 is blank, record 4 is good, so the bad row is record 5.
                text = frozen.HEADER + '"a","Kesklinn\n",50,90000\n\n' + LISTING + row + "\n" + LISTING
                self.assertIn(": row 5: ", self.fails("LISTINGS_ROW", text))

    def test_label_characters(self):
        self.assertEqual(self.read(frozen.HEADER + "õ" * 100 + ",Kesklinn,50,90000\n")[0].label, "õ" * 100)
        for char in "\0\x1b\x1f\x7f\x85\u00ad\u200b\u202e\u2028\u2029\ufeff\ue000\u0378\U000e0001":
            for label in (f"a{char}b", f"a{char}", f"{char}a"):
                with self.subTest(ascii(label)):
                    self.fails("LISTINGS_ROW", f"{frozen.HEADER}{label},Kesklinn,50,90000\n")

    def test_the_listings_are_checked_before_the_snapshot(self):
        listings = self.root / "listings.csv"
        listings.write_text(frozen.HEADER + "a,Kesklinn,50,1\n", encoding="utf-8")
        self.refused(frozen.cli("screen", "--snapshot", self.root / "absent", "--listings", listings), 2, "LISTINGS_ROW")


class Results(Case):
    def screen(self, lines, *extra, cells=None):
        listings = self.root / "listings.csv"
        listings.write_text(frozen.HEADER + lines, encoding="utf-8", newline="")
        raw = frozen.encode(frozen.make_rows({**frozen.CELLS, **(cells or {})}))
        status, out, err = frozen.cli("screen", "--snapshot", self.snapshot(raw=raw), "--listings", listings, *extra)
        self.assertEqual((status, err), (0, ""))
        return out

    def test_halves_go_away_from_zero(self):
        for value, places, expected in (("1.005", 2, "1.01"), ("-1.005", 2, "-1.01"), ("-0.05", 1, "-0.1"),
                                        ("-0.049", 1, "0.0"), ("0", 1, "0.0"), ("0.9995", 3, "1.000"), ("1/3", 3, "0.333"),
                                        ("12345678901234567890.125", 2, "12345678901234567890.13")):
            self.assertEqual(screen.fixed(Fraction(value), places), expected)

    def test_difference_comes_from_the_unrounded_ratio(self):
        # 100 450 / 50 = 2009; 2009 / 2000 = 1.0045 -> 1.005, but the difference is 0.45 % -> 0.5 %.
        # 99 960 / 50 / 2000 = 0.9996 -> 1.000 and -0.04 % -> 0.0, without a minus sign. 99 550 gives -0.45 -> -0.5.
        rows = json.loads(self.screen("a,Kesklinn,50,100450\nb,Kesklinn,50,99960\nc,Kesklinn,50,99550\n", "--json"))["rows"]
        self.assertEqual([(row["label"], row["ratio"], row["diff_pct"]) for row in rows],
                         [("c", "0.996", "-0.5"), ("b", "1.000", "0.0"), ("a", "1.005", "0.5")])

    def test_ties_keep_the_order_of_the_file_and_rounding_does_not_make_a_tie(self):
        lines = "a,Kesklinn,50,90001\nsame,Kesklinn,50,90000\nsame,Kesklinn,51,91800\nd,Kesklinn,20,5000\ne,Pirita,50,5000\n"
        rows = json.loads(self.screen(lines, "--json"))["rows"]
        self.assertEqual([row["row"] for row in rows], [3, 4, 2, 5, 6])
        self.assertEqual({row["ratio"] for row in rows[:3]}, {"0.900"})

    def test_only_the_own_group_is_used(self):
        row = json.loads(self.screen("a,Nõmme,30.00,90000\n", "--json", cells={("0524", BANDS[1].label): (50, 3000)}))["rows"][0]
        self.assertEqual((row["median"], row["tier"], row["ratio"], row["count"]), ("3000.00", "descriptive", "1.000", 50))
        self.assertEqual(row["band"], {"label": "30-40,99", "lower": "30.00", "upper": "40.99"})

    def test_a_group_masked_for_protection_stays_masked(self):
        rows = frozen.make_rows()
        rows[0].update(dict.fromkeys(frozen.VALUE_KEYS), peidetud=True)
        observation = window.parse(frozen.encode(rows))[0]
        result = screen.screen(window.Window(window.load(self.snapshot()).manifest, (observation,), "0"),
                               [screen.Listing(2, "a", observation.district, Decimal("20"), 90000)])
        row = result["rows"][0]
        self.assertEqual((row["status"], row["count"], row["median"], row["ratio"]), ("suppressed", 30, None, None))

    def test_text_gives_the_same_facts(self):
        lines = "minus,Kesklinn,50,99550\nfew,Kesklinn,35,90000\nmasked,Kesklinn,20,90000\nabsent,Pirita,50,90000\n"
        text = self.screen(lines)
        result = json.loads(self.screen(lines, "--json"))
        self.assertEqual(text.splitlines()[:2], ["SYNTHETIC DATA - not real prices", result["origin"]])
        for key in ("population", "limits", "note", "source", "attribution"):
            self.assertIn(result[key], text)
        for row in result["rows"]:
            for key in ("label", "district", "status", "tier", "reason"):
                self.assertIn(row[key], text)
            for key in ("area", "asking_price_eur", "asking_eur_m2", "count", "median", "sd", "ratio", "diff_pct"):
                if row[key] is not None:
                    self.assertIn(estonian(row[key]), text)
        self.assertIn("difference: -0,5 %", text)
        for word in ("999999", "999\u00a0999", "Mean", "Total"):
            self.assertNotIn(word, text)

    def test_the_note_says_what_is_not_shown(self):
        for part in ("not a completed sale", "Condition, floor and building are ignored", "market movement",
                     "registered late", "does not prove"):
            self.assertIn(part, screen.NOTE)

    def test_screen_changes_nothing_and_loads_no_network_module(self):
        listings = self.root / "listings.csv"
        listings.write_text(frozen.HEADER + LISTING, encoding="utf-8")
        command = ("screen", "--snapshot", str(self.snapshot()), "--listings", str(listings))
        self.assertEqual(watched("program", *command), (0, []))
        code = ("import sys; from eesti_property_value.__main__ import main; code = main(sys.argv[1:]); "
                "print(code, sorted({'socket', 'ssl', 'http', 'urllib.request'} & set(sys.modules)), file=sys.stderr)")
        for arguments in (command, ("fetch", "--help"), ("fetch", "--end", "2027-01", "--out", "x"),
                          ("validate", "--snapshot", str(ROOT / "examples" / "synthetic"))):
            result = subprocess.run([sys.executable, "-c", code, *arguments], capture_output=True, text=True,
                                    encoding="utf-8", env=ENV, cwd=ROOT)
            self.assertRegex(result.stderr.splitlines()[-1], r"^[02] \[\]$")


class OlderCommands(Case):
    def test_window_snapshots_are_refused_with_the_message_that_older_versions_give(self):
        for command in (("validate",), ("page",), ("benchmark", "--district", "Pirita", "--area", "50", "--quarter", "2025Q4")):
            result = frozen.cli(command[0], "--snapshot", self.snapshot(), *command[1:])
            self.assertEqual(result, (3, "", "Data problem: manifest must be an object with exactly the contract keys\n"))

    def test_invented_example_still_loads(self):
        self.assertEqual(frozen.cli("validate", "--snapshot", synthetic.save(self.root / "old"))[0], 0)


if __name__ == "__main__":
    unittest.main()
