"""PUBLIC_TESTS: EPV-011 public cases for the frozen contract with amendment A1. All names, codes and prices are invented and every answer is injected.

Only the county code 0037, the city code 0784 and the district codes already in the repository are real.
The program is imported only after the isolation has been proved, see setUpModule.
On Linux: python tests/offline.py python -m unittest tests.test_municipal_public
"""

import contextlib
import copy
import hashlib
import importlib
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

ROOT = Path(__file__).resolve().parents[1]
for _path in (str(ROOT), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from tests import offline  # noqa: E402  (standard library only)

PRICES = "https://statistika.kataster.ee/api/tehingud/hinnad"
CODES = "https://statistika.kataster.ee/api/tehingud/filter/omavalitsused"
ATTRIBUTION = "Land and Spatial Development Board (Maa- ja Ruumiamet), transaction database"
HEADERS = {"Accept": "application/json", "Accept-Encoding": "identity", "User-Agent": "statistics-snapshot/1"}
LABELS = ("10-29,99", "30-40,99", "41-54,99", "55-69,99", "70-249,99")
DISTRICT_CODES = ("0176", "0298", "0339", "0387", "0482", "0524", "0596", "0614")
VALUE_KEYS = (
    "hindHalve", "hindKeskm", "hindMaks", "hindMed", "hindMin", "pindala", "pindalaKeskm", "summa", "summaMaks",
    "summaMin", "yhikuHindHalve", "yhikuHindKeskm", "yhikuHindMaks", "yhikuHindMed", "yhikuHindMin",
)
TOTAL_PRICE = "111111.00"  # the KOKKU row; it must never be shown or used
COUNTY_NAME = "Invented maakond"
SHA_RE = re.compile(r"\b[0-9a-f]{64}\b")
HEADER = "label,municipality,area_m2,price_eur\n"


def muni(code, name, parent=None, county=COUNTY_NAME, kind="vald"):
    return {"mkNimi": county, "ovKood": code, "ovNimi": name, "ovTyyp": kind, "parentOvKood": parent}


# Deliberately unsorted. 0784 has eight districts; 9050 is a child of another municipality.
CODE_LIST = [
    muni("9007", "Alder vald"),
    muni("0784", "Metropol linn", kind="linn"),
    *(muni(code, f"Ward {letter} linnaosa", "0784", kind="linnaosa") for code, letter in zip(DISTRICT_CODES, "ABCDEFGH")),
    muni("9002", "Birch linn", kind="linn"),
    muni("9005", "Põhja Õunapuu vald"),
    muni("9009", "Twin vald"),
    muni("9001", "Quiet vald"),
    muni("9050", "Birch alevik", "9002", kind="alevik"),
    muni("9006", "Masked linn", kind="linn"),
    muni("9004", "Empty vald"),
    muni("9003", "Twin vald"),
]
ELIGIBLE = ["9001", "9002", "9003", "9004", "9005", "9006", "9007", "9009"]
NAMES = {item["ovKood"]: item["ovNimi"] for item in CODE_LIST if item["ovKood"] in ELIGIBLE}

NO_ROW = None
MASKED = "masked"
# Per municipality, in band order: NO_ROW, (count, median) or (count, MASKED).
CELLS = {
    "9001": [(0, 0)] * 5,
    "9002": [(49, 1600), (50, 1700), (33, 2100), (12, 2200), NO_ROW],
    "9003": [(21, 3000)] * 5,
    "9004": [NO_ROW] * 5,
    "9005": [(30, 2200), (30, 2200), (25, 2400), (30, 2200), (30, 2200)],
    "9006": [(3, MASKED), (4, MASKED), (12, MASKED), (27, MASKED), NO_ROW],
    "9007": [(4, MASKED), (5, 1500), (20, 2000), (19, 2500), (0, 0)],
    "9009": [(21, 1000)] * 5,
}
# 40 groups: 22 available, 5 suppressed, 6 without sales, 7 missing.


def price_row(code, label, count, median):
    hidden = median == MASKED
    row = {"arv": count, "geoKood": code, "nimi": label, "peidetud": hidden, "periood": None}
    row.update(dict.fromkeys(VALUE_KEYS, None if hidden or not count else "999999.00"))
    if count and not hidden:
        row.update(yhikuHindMed=f"{median}.00", yhikuHindKeskm=f"{median + 137}.45", yhikuHindHalve="150.25")
    return row


def price_rows(cells=None):
    rows = []
    for code, bands in (CELLS if cells is None else cells).items():
        present = [(label, cell) for label, cell in zip(LABELS, bands) if cell is not NO_ROW]
        rows += [price_row(code, label, *cell) for label, cell in present]
        if present:
            total = price_row(code, "KOKKU", sum(cell[0] for _, cell in present), 1)
            if total["arv"]:
                total.update(yhikuHindMed=TOTAL_PRICE, yhikuHindKeskm=TOTAL_PRICE)
            rows.append(total)
    return rows


def encode(value):
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


def price_params(county="0037", codes=ELIGIBLE, start=("2025", "12"), end=("2026", "11")):
    return {
        "statistikaLiik": "korteriomand", "aastast": start[0], "kuust": start[1], "aastani": end[0], "kuuni": end[1],
        "perioodid": "", "mkKood": county, "ovKood": ",".join(codes), "asumKood": "", "piirkondId": "0",
        "tehinguLiik": "", "loikeAlt": "0", "loikeYlevalt": "0", "grupeeri": "false",
    }


class Wire:
    """An injected transport. A reply is bytes, a (status, headers, body) triple, an exception or a function."""

    def __init__(self, codes=None, prices=None):
        self.codes = encode(CODE_LIST) if codes is None else codes
        self.prices = encode(price_rows()) if prices is None else prices
        self.calls = []

    def __call__(self, url, headers, timeout, max_bytes):
        self.calls.append((url, dict(headers), timeout, max_bytes))
        reply = self.codes if url.startswith(CODES) else self.prices
        if callable(reply):
            reply = reply()
        if isinstance(reply, BaseException):
            raise reply
        return (200, {}, reply) if isinstance(reply, bytes) else reply

    def clock(self):
        """A time that depends only on the number of requests made: 00:00:00, 00:00:05, 00:00:10."""
        return datetime(2026, 12, 2, tzinfo=UTC) + timedelta(seconds=5 * len(self.calls))


def cli(*argv):
    out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
        code = entry.main([str(item) for item in argv])
    return (code, out.buffer.getvalue().decode().replace("\r\n", "\n"),
            err.buffer.getvalue().decode().replace("\r\n", "\n"))


WATCH = {"on": False, "seen": []}
NETWORK = {"on": False, "seen": []}


def _network(event, args):
    """Note every attempt to resolve a name or to connect, whatever library makes it."""
    if NETWORK["on"] and event == "socket.getaddrinfo":
        NETWORK["seen"].append(("resolve", args[0], args[1]))
    elif NETWORK["on"] and event == "socket.connect":
        NETWORK["seen"].append(("connect", args[1]))


sys.addaudithook(_network)  # at import, so that it notes an attempt before the offline guard refuses it


def _audit(event, args):
    if not WATCH["on"]:
        return
    if event == "open":
        mode, flags = args[1], args[2]
        if (mode and set(mode) & set("wax+")) or (isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR)):
            WATCH["seen"].append(event)
    elif event.startswith(("socket.", "subprocess.")) or event in ("os.mkdir", "os.rename", "os.remove", "os.rmdir"):
        WATCH["seen"].append(event)


def attempts(function, url):
    """Call a real request function. Return what it tried to reach and what it raised. Nothing can leave."""
    before = len(GUARD.blocked)
    NETWORK.update(on=True, seen=[])
    error = None
    try:
        function(url, dict(HEADERS), 30, 1000)
    except Exception as caught:
        error = caught
    finally:
        NETWORK["on"] = False
        del GUARD.blocked[before:]  # provoked on purpose; other tests require an empty record
    return NETWORK["seen"], error


def setUpModule():
    offline.require_isolation()  # before anything else: on Linux this fails without the namespace
    global GUARD, contracts, fetch, entry, municipal
    GUARD = offline.guard()
    contracts = importlib.import_module("eesti_property_value.contracts")
    fetch = importlib.import_module("eesti_property_value.fetch")
    entry = importlib.import_module("eesti_property_value.__main__")
    with contextlib.suppress(ModuleNotFoundError):  # each test that needs it then fails by itself
        municipal = importlib.import_module("eesti_property_value.municipal")
    sys.addaudithook(_audit)


def tearDownModule():
    GUARD.active = False


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = self.root / "store"
        self.store.mkdir()
        self.out = self.store / "snap"
        # No test may reach a real transport by accident.
        for name in ("https_get", "https_get_codes"):
            if hasattr(fetch, name):
                patcher = mock.patch.object(fetch, name, side_effect=AssertionError("real transport used"))
                patcher.start()
                self.addCleanup(patcher.stop)

    def get(self, wire=None, county="0037", end="2026-11", out=None):
        wire = Wire() if wire is None else wire
        return fetch.fetch_area(county, end, str(out or self.out), transport=wire, now=wire.clock)

    def refused(self, result, exit_code, code):
        status, out, err = result
        self.assertEqual(status, exit_code, err)
        self.assertEqual(out, "")
        self.assertEqual(err.count("\n"), 1, err)
        kind = "Input" if exit_code == 2 else "Data"
        self.assertTrue(err.startswith(f"{kind} problem: {code}: "), err)
        return err

    def assert_no_residue(self):
        self.assertEqual(sorted(path.name for path in self.store.iterdir()), [])

    def cli_fetch(self, wire, county="0037", end="2025-12", out=None):
        with mock.patch.object(fetch, "https_get_codes", wire), mock.patch.object(fetch, "https_get", wire):
            return cli("fetch-area", "--county", county, "--end", end, "--out", out or self.out)

    def screen(self, lines, snapshot=None, *extra, header=HEADER):
        if snapshot is None:
            snapshot = self.out
            if not snapshot.exists():
                self.get()
        listings = self.root / "listings.csv"
        listings.write_bytes((header + lines).encode("utf-8"))
        return cli("screen-area", "--snapshot", snapshot, "--listings", listings, *extra)

    def rows(self, lines, snapshot=None):
        status, out, err = self.screen(lines, snapshot, "--json")
        self.assertEqual((status, err), (0, ""))
        return json.loads(out)


class Requests(Base):
    def test_two_requests_exact(self):
        wire = Wire()
        self.get(wire)
        self.assertEqual(len(wire.calls), 2)
        self.assertEqual(wire.calls[0][0], f"{CODES}?mkKood=0037")
        url = wire.calls[1][0]
        self.assertEqual(url.split("?")[0], PRICES)
        self.assertNotIn("#", url)
        self.assertEqual(parse_qsl(urlsplit(url).query, keep_blank_values=True), list(price_params().items()))
        self.assertNotIn("valistus", url)
        for _, headers, timeout, _ in wire.calls:
            self.assertEqual(headers, HEADERS)
            self.assertEqual(timeout, 30)
        self.assertIn(wire.calls[0][3], (256 * 1024, 256 * 1024 + 1))
        self.assertIn(wire.calls[1][3], (1024 * 1024, 1024 * 1024 + 1))

    def test_other_county_is_not_fixed_to_0037(self):
        codes = encode([muni("8002", "Second vald"), muni("8001", "First vald")])
        wire = Wire(codes, encode(price_rows({"8001": [(8, 900)] * 5})))
        stored = self.get(wire, county="0999")
        self.assertEqual(wire.calls[0][0], f"{CODES}?mkKood=0999")
        query = dict(parse_qsl(urlsplit(wire.calls[1][0]).query, keep_blank_values=True))
        self.assertEqual(query, price_params("0999", ["8001", "8002"]))
        self.assertEqual(list(stored.municipalities), ["8001", "8002"])

    def test_window_dates(self):
        cases = (("2026-12", datetime(2027, 1, 1, tzinfo=UTC), ("2026", "1"), ("2026", "12")),
                 ("2018-12", datetime(2019, 1, 1, tzinfo=UTC), ("2018", "1"), ("2018", "12")))
        for end, moment, start, stop in cases:
            with self.subTest(end):
                wire = Wire()
                fetch.fetch_area("0037", end, str(self.store / end), transport=wire, now=lambda: moment)
                query = dict(parse_qsl(urlsplit(wire.calls[1][0]).query, keep_blank_values=True))
                self.assertEqual(query, price_params(start=start, end=stop))

    def test_end_refusals_make_no_request(self):
        later = datetime(2031, 1, 1, tzinfo=UTC)
        east = datetime(2026, 12, 1, 1, tzinfo=timezone(timedelta(hours=2)))  # still November in UTC
        cases = (("2026-1", later, "END_FORMAT"), ("2026-13", later, "END_FORMAT"), ("2026-11\n", later, "END_FORMAT"),
                 ("2018-11", later, "END_RANGE"), ("2027-01", later, "END_RESERVED"),
                 ("2026-11", datetime(2026, 11, 30, 23, 59, 59, tzinfo=UTC), "END_UNFINISHED"),
                 ("2026-11", east, "END_UNFINISHED"))
        for end, moment, code in cases:
            with self.subTest(end=end, moment=moment):
                wire = Wire()
                with self.assertRaisesRegex(contracts.InputError, f"^{code}: "):
                    fetch.fetch_area("0037", end, str(self.out), transport=wire, now=lambda: moment)
                self.assertEqual(wire.calls, [])
                self.assert_no_residue()

    def test_checks_and_their_order(self):
        wire = Wire()
        existing = self.root
        missing = self.root / "no" / "out"
        cases = (("37", "bad", existing, "COUNTY_FORMAT"), ("00370", "2025-12", self.out, "COUNTY_FORMAT"),
                 ("003a", "2025-12", self.out, "COUNTY_FORMAT"), ("", "2025-12", self.out, "COUNTY_FORMAT"),
                 ("\u0660\u0660\u0663\u0667", "2025-12", self.out, "COUNTY_FORMAT"),
                 ("\uff10\uff10\uff13\uff17", "2025-12", self.out, "COUNTY_FORMAT"),
                 ("0037\n", "2025-12", self.out, "COUNTY_FORMAT"), (" 0037", "2025-12", self.out, "COUNTY_FORMAT"),
                 ("0037", "2025-1", existing, "END_FORMAT"), ("0037", "2018-11", existing, "END_RANGE"),
                 ("0037", "2027-01", existing, "END_RESERVED"), ("0037", "2025-12", existing, "OUT_EXISTS"),
                 ("0037", "2025-12", missing, "OUT_PARENT"))
        for county, end, out, code in cases:
            with self.subTest(county=county, end=end, code=code):
                self.refused(self.cli_fetch(wire, county, end, out), 2, code)
        self.assertEqual(wire.calls, [])
        self.assert_no_residue()

    def test_option_rules_and_help(self):
        wire = Wire()
        full = ["--county", "0037", "--end", "2025-12", "--out", str(self.out)]
        screen = ["--snapshot", "x", "--listings", "y"]
        cases = [("fetch-area", *full[:i], *full[i + 2:]) for i in (0, 2, 4)]
        cases += [("fetch-area", *full, *full[i:i + 2]) for i in (0, 2, 4)]
        cases += [("fetch-area", "--count", *full[1:]), ("fetch-area", *full[:4], "--ou", full[5]),
                  ("fetch-area", *full, "--json"), ("screen-area", *screen[:2]), ("screen-area", *screen[2:]),
                  ("screen-area", *screen, "--listings", "y"), ("screen-area", "--snap", "x", *screen[2:]),
                  ("screen-area", *screen, "--json", "--json"), ("fetch-area", "--help", "--county", "0037")]
        with mock.patch.object(fetch, "https_get_codes", wire), mock.patch.object(fetch, "https_get", wire):
            for argv in cases:
                with self.subTest(argv=argv):
                    status, out, err = cli(*argv)
                    self.assertEqual((status, out), (2, ""), err)
                    self.assertTrue(err.startswith("Input problem: "), err)
                    self.assertEqual(err.count("\n"), 1, err)
        self.assertEqual(wire.calls, [])
        general = cli("--help")[1]
        for command, options in (("fetch-area", ("--county", "--end", "--out")),
                                 ("screen-area", ("--snapshot", "--listings", "--json"))):
            self.assertIn(command, general)
            status, out, err = cli(command, "--help")
            self.assertEqual((status, err), (0, ""))
            for option in options:
                self.assertIn(option, out)

    def test_unknown_command_lists_the_old_and_new_commands(self):
        status, out, err = cli("nonsense")
        self.assertEqual((status, out, err.count("\n")), (2, "", 1), err)
        self.assertTrue(err.startswith("Input problem: "), err)
        for command in ("validate", "benchmark", "page", "fetch", "screen", "fetch-area", "screen-area"):
            self.assertRegex(err, rf"(?<![-\w]){command}(?![-\w])")

    def test_transport_failures_of_both_requests(self):
        from http.client import HTTPException

        secret = b"SOURCESECRET"
        cases = (("HTTP_STATUS", (500, {}, secret)), ("HTTP_STATUS", (302, {"location": "https://example.invalid/"}, b"")),
                 ("HTTP_STATUS", (204, {}, b"")), ("ENCODING", (200, {"content-encoding": "gzip"}, secret)),
                 ("TIMEOUT", TimeoutError("SOURCESECRET")), ("NETWORK", ConnectionError("SOURCESECRET")),
                 ("NETWORK", HTTPException("SOURCESECRET")))
        for number, name in ((1, "codes"), (2, "prices")):
            for code, reply in cases:
                with self.subTest(request=number, code=code, reply=type(reply).__name__):
                    wire = Wire()
                    setattr(wire, name, reply)
                    err = self.refused(self.cli_fetch(wire), 3, code)
                    self.assertNotIn("SOURCESECRET", err)
                    self.assertEqual(len(wire.calls), number)  # never repeated, no second after a refused first
                    self.assert_no_residue()

    def test_size_limits(self):
        for number, name, limit, body in ((1, "codes", 256 * 1024, encode(CODE_LIST)),
                                          (2, "prices", 1024 * 1024, encode(price_rows()))):
            with self.subTest(request=number):
                wire = Wire()
                setattr(wire, name, body + b" " * (limit + 1 - len(body)))
                self.refused(self.cli_fetch(wire), 3, "TOO_LARGE")
                self.assertEqual(len(wire.calls), number)
                self.assert_no_residue()
                wire = Wire()
                setattr(wire, name, body + b" " * (limit - len(body)))
                self.get(wire, out=self.root / f"full-{number}")

    def test_interrupt_between_requests_leaves_nothing(self):
        wire = Wire(prices=KeyboardInterrupt())
        with self.assertRaises(BaseException):
            self.get(wire)
        self.assertEqual(len(wire.calls), 2)
        self.assert_no_residue()

    def test_target_that_appears_during_the_request_is_not_replaced(self):
        def appear():
            self.out.mkdir()
            return encode(price_rows())

        with self.assertRaises((contracts.InputError, contracts.DataError)):
            self.get(Wire(prices=appear))
        self.assertEqual([path.name for path in self.store.iterdir()], ["snap"])
        self.assertEqual(list(self.out.iterdir()), [])

    def test_default_transports_are_looked_up_when_called(self):
        first, second = Wire(), Wire()
        with mock.patch.object(fetch, "https_get_codes", first), mock.patch.object(fetch, "https_get", second):
            fetch.fetch_area("0037", "2025-12", str(self.out))
        self.assertEqual([call[0].split("?")[0] for call in first.calls], [CODES])
        self.assertEqual([call[0].split("?")[0] for call in second.calls], [PRICES])


class CodeListRules(Base):
    def assert_refused(self, raw, exit_code, code, county="0037"):
        wire = Wire(codes=raw)
        err = self.refused(self.cli_fetch(wire, county), exit_code, code)
        self.assertNotIn("SOURCESECRET", err)
        self.assertEqual(len(wire.calls), 1)  # the price request is never sent after a refused list
        self.assert_no_residue()

    def test_codes_invalid(self):
        def changed(index, **values):
            data = copy.deepcopy(CODE_LIST)
            data[index].update(values)
            return encode(data)

        def without(key):
            data = copy.deepcopy(CODE_LIST)
            del data[0][key]
            return encode(data)

        first = encode(CODE_LIST[0]).decode()
        twice = "[" + first[:-1] + ',"ovKood":"9008"},' + encode(CODE_LIST[1:]).decode()[1:]
        cases = {
            "not json": b"SOURCESECRET", "not utf-8": b"\xff[]", "object": encode({"SOURCESECRET": 1}),
            "row not object": encode([*CODE_LIST, "SOURCESECRET"]), "too deep": b"[" * 100000 + b"]" * 100000,
            "unknown key": changed(0, extra="SOURCESECRET"), "key twice": twice.encode(),
            "code twice": encode([*CODE_LIST, muni("9007", "Other vald")]),
            "other county name": changed(0, mkNimi="SOURCESECRET"),
            "orphan child": encode([*CODE_LIST, muni("9060", "Lost alevik", "9999")]),
            "child of a child": encode([*CODE_LIST, muni("9060", "Deep alevik", "9050")]),
            "own parent": encode([*CODE_LIST, muni("9060", "Loop alevik", "9060")]),
            "empty list for 0037": b"[]",
            "city absent": encode([item for item in CODE_LIST if "0784" not in (item["ovKood"], item["parentOvKood"])]),
            "city with parent": encode([muni("0784", "Metropol linn", "9002"), *(
                item for item in CODE_LIST if "0784" not in (item["ovKood"], item["parentOvKood"]))]),
        }
        for key in ("mkNimi", "ovKood", "ovNimi", "ovTyyp", "parentOvKood"):
            cases[f"no {key}"] = without(key)
        for key in ("mkNimi", "ovNimi", "ovTyyp"):
            for label, value in (("number", 5), ("null", None), ("blank", "  "), ("long", "x" * 101),
                                 ("control", "a\tb"), ("format", "a\u200bb"), ("separator", "a\u2028b")):
                data = copy.deepcopy(CODE_LIST)
                for item in data if key == "mkNimi" else data[:1]:
                    item[key] = value
                cases[f"{key} {label}"] = encode(data)
        for label, value in (("short", "900"), ("long", "90070"), ("letter", "90a7"), ("number", 9007),
                             ("newline", "9007\n"), ("wide", "\uff19\uff10\uff10\uff17")):
            cases[f"code {label}"] = changed(0, ovKood=value)
        for label, value in (("empty", ""), ("short", "78"), ("number", 784), ("false", False)):
            cases[f"parent {label}"] = changed(2, parentOvKood=value)
        for label, raw in cases.items():
            with self.subTest(label):
                self.assert_refused(raw, 3, "CODES_INVALID")

    def test_city_code_in_another_county(self):
        raw = encode([muni("0784", "Metropol linn"), muni("8001", "First vald"), muni("8002", "Second vald")])
        self.assert_refused(raw, 3, "CODES_INVALID", county="0999")

    def test_name_of_100_characters_is_accepted(self):
        data = copy.deepcopy(CODE_LIST)
        data[0]["ovNimi"] = "y" * 100
        self.assertEqual(self.get(Wire(codes=encode(data))).municipalities["9007"], "y" * 100)

    def test_county_unsupported(self):
        city = [item for item in CODE_LIST if "0784" in (item["ovKood"], item["parentOvKood"])]
        cases = (("0037", city), ("0037", [*city, muni("9001", "Only vald")]),
                 ("0999", []), ("0999", [muni("8001", "Only vald"), muni("8051", "Only alevik", "8001")]))
        for county, data in cases:
            with self.subTest(county=county, rows=len(data)):
                self.assert_refused(encode(data), 2, "COUNTY_UNSUPPORTED", county)

    def test_limit_of_250_eligible(self):
        def listed(count):
            return encode([muni(str(8000 + i), f"N{i} vald") for i in range(count)])

        self.assert_refused(listed(251), 3, "CODES_INVALID", county="0999")
        stored = self.get(Wire(listed(250), encode(price_rows({"8000": [(8, 900)] * 5}))), county="0999")
        self.assertEqual((len(stored.municipalities), len(stored.observations)), (250, 1250))


class PriceRules(Base):
    def test_refused_answers(self):
        def edit(change):
            rows = price_rows()
            change(rows)
            return encode(rows)

        def find(rows, code, label):
            return next(row for row in rows if (row["geoKood"], row["nimi"]) == (code, label))

        def add(code):
            def change(rows):
                rows += price_rows({code: [(8, 900), NO_ROW, NO_ROW, NO_ROW, NO_ROW]})

            return change

        def setter(code, label, **values):
            return lambda rows: find(rows, code, label).update(values)

        b41 = LABELS[2]
        duplicate_key = encode(price_rows()).replace(b'"arv": ', b'"arv": 20, "arv": ', 1)
        cases = {
            "not json": b"87654.00 SOURCESECRET", "object": encode({}), "empty list": b"[]",
            "no sale anywhere": encode(price_rows({code: [(0, 0)] * 5 for code in ELIGIBLE})),
            "key twice": duplicate_key,
            "foreign code": edit(add("9999")), "city code": edit(add("0784")), "district code": edit(add("0298")),
            "child code": edit(add("9050")), "null code": edit(add(None)),
            "repeated row": edit(lambda rows: rows.append(dict(find(rows, "9007", b41)))),
            "unknown key": edit(setter("9007", b41, extra=None)),
            "period": edit(setter("9007", b41, periood="202512-202611")),
            "band": edit(setter("9007", b41, nimi="41-55,99")),
            "count text": edit(setter("9007", b41, arv="20")),
            "count differs from total": edit(setter("9007", b41, arv=21)),
            "no total": edit(lambda rows: rows.remove(find(rows, "9007", "KOKKU"))),
            "total without groups": edit(lambda rows: rows.append(price_row("9004", "KOKKU", 9, 900))),
            "unmasked four": encode(price_rows({"9007": [(4, 900)] * 5})),
            "masked with price": edit(setter("9006", b41, yhikuHindMed="87654.00")),
            "price without sale": edit(setter("9001", b41, yhikuHindMed="87654.00")),
            "no median": edit(setter("9007", b41, yhikuHindMed=None)),
            "no sd": edit(setter("9007", b41, yhikuHindHalve=None)),
            "median form": edit(setter("9007", b41, yhikuHindMed="87654")),
        }
        for label, raw in cases.items():
            with self.subTest(label):
                wire = Wire(prices=raw)
                err = self.refused(self.cli_fetch(wire), 3, "RESPONSE_INVALID")
                self.assertNotIn("SOURCESECRET", err)
                self.assertNotIn("87654", err)
                self.assertEqual(len(wire.calls), 2)
                self.assert_no_residue()

    def test_every_price_masked_is_accepted(self):
        stored = self.get(Wire(prices=encode(price_rows({"9001": [(3, MASKED)] * 5, "9002": [(30, MASKED)] * 5}))))
        statuses = [item.status for item in stored.observations]
        self.assertEqual((statuses.count("suppressed"), statuses.count("missing")), (10, 30))


class Snapshot(Base):
    def test_files_and_manifest(self):
        wire = Wire()
        self.get(wire)
        self.assertEqual(sorted(path.name for path in self.out.iterdir()),
                         ["manifest.json", "response-1.json", "response-2.json"])
        self.assertEqual([path.name for path in self.store.iterdir()], ["snap"])
        self.assertEqual((self.out / "response-1.json").read_bytes(), wire.codes)
        self.assertEqual((self.out / "response-2.json").read_bytes(), wire.prices)
        raw = (self.out / "manifest.json").read_bytes()
        self.assertLessEqual(len(raw), 64 * 1024)
        manifest = json.loads(raw)
        self.assertEqual(set(manifest), {
            "schema", "adapter_version", "synthetic", "attribution", "county", "window_from", "window_to",
            "extracted_from_utc", "extracted_to_utc", "responses"})
        self.assertIs(type(manifest["schema"]), int)
        self.assertEqual((manifest["schema"], manifest["adapter_version"], manifest["county"]), (3, "3", "0037"))
        self.assertIs(manifest["synthetic"], False)
        self.assertEqual((manifest["attribution"], manifest["window_from"], manifest["window_to"]),
                         (ATTRIBUTION, "2025-12", "2026-11"))
        self.assertEqual((manifest["extracted_from_utc"], manifest["extracted_to_utc"]),
                         ("2026-12-02T00:00:00Z", "2026-12-02T00:00:10Z"))
        self.assertEqual(manifest["responses"], [
            {"file": "response-1.json", "source": CODES, "sha256": hashlib.sha256(wire.codes).hexdigest(),
             "params": {"mkKood": "0037"}},
            {"file": "response-2.json", "source": PRICES, "sha256": hashlib.sha256(wire.prices).hexdigest(),
             "params": price_params()}])

    def test_loaded_object(self):
        returned = self.get()
        stored = municipal.load(str(self.out))
        for item in (returned, stored):
            self.assertEqual(item.sha256, hashlib.sha256((self.out / "manifest.json").read_bytes()).hexdigest())
            self.assertEqual(item.manifest, json.loads((self.out / "manifest.json").read_bytes()))
        self.assertEqual(list(stored.municipalities.items()), [(code, NAMES[code]) for code in ELIGIBLE])
        self.assertEqual(len(stored.observations), 40)
        self.assertEqual({(item.municipality, item.band.label) for item in stored.observations},
                         {(code, label) for code in ELIGIBLE for label in LABELS})

    def test_statuses_counts_and_values(self):
        stored = self.get()
        band = {item.label: item for item in contracts.BANDS}
        for code, cells in CELLS.items():
            for label, cell in zip(LABELS, cells):
                with self.subTest(code=code, band=label):
                    item = stored.get(code, band[label])
                    self.assertEqual((item.municipality, item.band), (code, band[label]))
                    values = (item.status, item.count, item.median, item.mean, item.sd)
                    if cell is NO_ROW:
                        self.assertEqual(values, ("missing", None, None, None, None))
                    elif cell[0] == 0:
                        self.assertEqual(values, ("no_transactions", 0, None, None, None))
                    elif cell[1] == MASKED:
                        self.assertEqual(values, ("suppressed", cell[0], None, None, None))
                    else:
                        self.assertEqual(values, ("available", cell[0], Decimal(cell[1]),
                                                  Decimal(f"{cell[1] + 137}.45"), Decimal("150.25")))

    def copy_snapshot(self):
        if not self.out.exists():
            self.get()
        target = Path(tempfile.mkdtemp(dir=self.root)) / "copy"
        shutil.copytree(self.out, target)
        return target

    def tampered(self, manifest=None, response=None, rehash=True):
        """Return a copy with a changed manifest, or a changed response (number, bytes) with or without its new hash."""
        target = self.copy_snapshot()
        data = json.loads((target / "manifest.json").read_bytes())
        if response is not None:
            number, raw = response
            (target / f"response-{number}.json").write_bytes(raw)
            if rehash:
                data["responses"][number - 1]["sha256"] = hashlib.sha256(raw).hexdigest()
        if manifest is not None:
            manifest(data)
        (target / "manifest.json").write_bytes(encode(data))
        return target

    def assert_invalid(self, target):
        with self.assertRaisesRegex(contracts.DataError, "^SNAPSHOT_INVALID: "):
            municipal.load(str(target))
        self.refused(self.screen("a,9007,50,90000\n", target), 3, "SNAPSHOT_INVALID")

    def test_unchanged_copy_and_synthetic_flag_load(self):
        municipal.load(str(self.tampered()))
        municipal.load(str(self.tampered(lambda data: data.update(synthetic=True))))

    def test_either_hash_is_checked(self):
        rows = price_rows()
        next(row for row in rows if (row["geoKood"], row["nimi"]) == ("9007", LABELS[2]))["yhikuHindMed"] = "2001.00"
        codes = copy.deepcopy(CODE_LIST)
        codes[0]["ovNimi"] = "Alter vald"
        for number, raw in ((1, encode(codes)), (2, encode(rows))):
            with self.subTest(number):
                self.assert_invalid(self.tampered(response=(number, raw), rehash=False))

    def test_manifest_faults(self):
        def put(**values):
            return lambda data: data.update(values)

        def entry_put(number, **values):
            return lambda data: data["responses"][number - 1].update(values)

        def params(number, **values):
            return lambda data: data["responses"][number - 1]["params"].update(values)

        def future(data):
            data.update(synthetic=True, window_from="2026-02", window_to="2027-01",
                        extracted_from_utc="2027-03-01T00:00:00Z", extracted_to_utc="2027-03-01T00:00:00Z")
            data["responses"][1]["params"].update(aastast="2026", kuust="2", aastani="2027", kuuni="1")

        cases = {
            "schema 1": put(schema=1), "schema 2": put(schema=2), "schema 4": put(schema=4),
            "schema text": put(schema="3"), "schema float": put(schema=3.0), "adapter": put(adapter_version="2"),
            "attribution": put(attribution="x"), "synthetic text": put(synthetic="false"),
            "extra key": put(source=PRICES), "key missing": lambda data: data.pop("county"),
            "county": put(county="0999"), "county number": put(county=37),
            "county object": put(county={"code": "0037", "name": COUNTY_NAME}), "window": put(window_from="2025-11"), "window after 2026-12": future,
            "one response": lambda data: data["responses"].pop(), "swapped": lambda data: data["responses"].reverse(),
            "file name": entry_put(2, file="response-3.json"), "source 1": entry_put(1, source=PRICES),
            "source 2": entry_put(2, source=CODES), "entry key": entry_put(1, extra=1),
            "codes county": params(1, mkKood="0999"), "one code less": params(2, ovKood=",".join(ELIGIBLE[:-1])),
            "city requested": params(2, ovKood=",".join(["0784", *ELIGIBLE])),
            "codes unsorted": params(2, ovKood=",".join(reversed(ELIGIBLE))),
            "periods": params(2, perioodid="202512-202611"), "grouped": params(2, grupeeri="true"),
            "trimmed": params(2, loikeAlt="5"), "extra parameter": params(2, valistus="1"),
        }
        for label, change in cases.items():
            with self.subTest(label):
                self.assert_invalid(self.tampered(change))

    def test_content_faults_with_matching_hashes(self):
        more = [*CODE_LIST, muni("9008", "Added vald")]
        orphan = [*CODE_LIST, muni("9060", "Lost alevik", "9999")]
        foreign = price_rows({**CELLS, "9999": [(8, 900)] * 5})
        nothing = price_rows({code: [(0, 0)] * 5 for code in ELIGIBLE})
        for label, response in (("params no longer follow the list", (1, encode(more))),
                                ("list rule", (1, encode(orphan))), ("list not json", (1, b"x")),
                                ("foreign code", (2, encode(foreign))), ("no sale", (2, encode(nothing)))):
            with self.subTest(label):
                self.assert_invalid(self.tampered(response=response))

    def test_damaged_files(self):
        def duplicate(target):
            raw = (target / "manifest.json").read_bytes()
            (target / "manifest.json").write_bytes(raw.replace(b"{", b'{"schema": 3,', 1))

        def huge(target):
            with (target / "manifest.json").open("ab") as file:
                file.write(b" " * (64 * 1024))

        for damage in (duplicate, huge, lambda target: (target / "response-1.json").unlink(),
                       lambda target: (target / "response-2.json").unlink(),
                       lambda target: (target / "manifest.json").write_bytes(b"{")):
            target = self.copy_snapshot()
            damage(target)
            self.assert_invalid(target)

    def test_old_commands_refuse_schema_three(self):
        self.get()
        listings = self.root / "old.csv"
        listings.write_text("label,district,area_m2,price_eur\na,Kesklinn,50,90000\n", encoding="utf-8")
        for argv in (("validate", "--snapshot", self.out), ("page", "--snapshot", self.out),
                     ("benchmark", "--snapshot", self.out, "--district", "Kesklinn", "--area", "50",
                      "--quarter", "2025Q4"),
                     ("screen", "--snapshot", self.out, "--listings", listings)):
            with self.subTest(argv[0]):
                status, out, err = cli(*argv)
                self.assertEqual((status, out), (3, ""), err)
                self.assertTrue(err.startswith("Data problem: "), err)
        ran = subprocess.run(offline.child("--snapshot", str(self.out)), capture_output=True, timeout=30)
        self.assertEqual((ran.returncode, ran.stdout), (3, b""))

    def test_screen_area_refuses_schema_one_and_two(self):
        two = self.root / "two"
        rows = price_rows({"0298": [(30, 2000)] * 5})
        fetch.fetch("2026-11", str(two), transport=lambda *request: (200, {}, encode(rows)),
                    now=lambda: datetime(2026, 12, 2, tzinfo=UTC))
        for snapshot in (ROOT / "examples" / "synthetic", two):
            with self.subTest(snapshot.name):
                self.refused(self.screen("a,9007,50,90000\n", snapshot), 3, "SNAPSHOT_INVALID")


class Receipt(Base):
    def test_names_everything(self):
        status, out, err = self.cli_fetch(Wire(), end="2026-11")
        self.assertEqual((status, err), (0, ""))
        for fact in ("2025-12", "2026-11", ATTRIBUTION,
                     hashlib.sha256((self.out / "manifest.json").read_bytes()).hexdigest()):
            self.assertIn(fact, out)
        self.assertTrue("0037" in out or COUNTY_NAME in out)
        for code in ELIGIBLE:
            self.assertIn(code, out)
            self.assertIn(NAMES[code], out)
        manifest = json.loads((self.out / "manifest.json").read_bytes())
        self.assertIn(manifest["extracted_from_utc"], out)
        self.assertIn(manifest["extracted_to_utc"], out)
        plain = SHA_RE.sub("", out)
        for number in (22, 5, 6, 7):  # groups by status
            self.assertRegex(plain, rf"(?<![0-9-]){number}(?![0-9-])")
        for price in ("1500", "1600", "2400", "3000", "1637", "150,25", "150.25", "111111", "999999"):
            self.assertNotIn(price, re.sub(r"(?<=\d)[ \u00a0\u202f](?=\d)", "", plain))

    def test_shows_no_price_and_no_number_of_sales(self):
        cells = {"9001": [(7351, 87654), (6173, 76543), (8419, 65432), (9137, MASKED), NO_ROW],
                 "9002": [(5231, 54321)] * 5}
        status, out, err = self.cli_fetch(Wire(prices=encode(price_rows(cells))))
        self.assertEqual((status, err), (0, ""))
        plain = re.sub(r"20\d\d-\d\d-\d\dT\d\d:\d\d:\d\dZ", "", SHA_RE.sub("", out))
        plain = re.sub(r"(?<=\d)[ \u00a0\u202f,](?=\d{3}(?!\d))", "", plain)
        county_total = 7351 + 6173 + 8419 + 9137 + 5 * 5231
        for secret in (7351, 6173, 8419, 9137, 5231, 7351 + 6173 + 8419 + 9137, 5 * 5231, county_total,
                       87654, 76543, 65432, 54321, 87791, 54458, 111111, 999999):
            self.assertNotIn(str(secret), plain)

    def test_marks_municipalities_without_any_row(self):
        def receipt(cells):
            status, out, err = self.cli_fetch(Wire(prices=encode(price_rows(cells))))  # the same path both times
            self.assertEqual((status, err), (0, ""))
            shutil.rmtree(self.out)
            hidden = re.sub(r"[0-9]+", lambda found: found[0] if found[0] in ELIGIBLE else "#", SHA_RE.sub("", out))
            return Counter(hidden.splitlines())

        without, with_rows = receipt(CELLS), receipt({**CELLS, "9004": [(8, 900)] * 5})
        changed = "\n".join((without - with_rows) + (with_rows - without))
        self.assertRegex(changed, r"\b9004\b|Empty vald")


class Comparison(Base):
    def test_worked_example_and_json_shape(self):
        result = self.rows("flat,9007,50,90000\n")
        self.assertEqual(set(result), {
            "window", "synthetic", "origin", "population", "limits", "note", "sources", "attribution", "extracted",
            "snapshot_sha256", "price_unit", "area_unit", "rows", "county"})
        self.assertEqual(result["county"], {"code": "0037", "name": COUNTY_NAME})
        self.assertEqual(result["sources"], [CODES, PRICES])
        self.assertEqual(result["window"], {"from": "2025-12", "to": "2026-11"})
        self.assertIs(result["synthetic"], False)
        self.assertEqual(result["attribution"], ATTRIBUTION)
        self.assertEqual(result["extracted"], {"extracted_from_utc": "2026-12-02T00:00:00Z",
                                               "extracted_to_utc": "2026-12-02T00:00:10Z"})
        self.assertEqual(result["snapshot_sha256"],
                         hashlib.sha256((self.out / "manifest.json").read_bytes()).hexdigest())
        self.assertEqual((result["price_unit"], result["area_unit"]), ("EUR/m2", "m2"))
        row = result["rows"][0]
        reason = row.pop("reason")
        self.assertTrue(reason)
        self.assertEqual(row, {
            "row": 2, "label": "flat", "municipality": {"code": "9007", "name": "Alder vald"}, "area": "50.00",
            "band": {"label": "41-54,99", "lower": "41.00", "upper": "54.99"}, "asking_price_eur": 90000,
            "asking_eur_m2": "1800.00", "status": "available", "tier": "limited", "count": 20, "median": "2000.00",
            "sd": "150.25", "ratio": "0.900", "diff_pct": "-10.0"})

    def test_thresholds_and_statuses(self):
        cases = (("9007,20,90000", "suppressed", "withheld", 4, None, None),
                 ("9007,35,90000", "available", "sparse", 5, "1500.00", None),
                 ("9007,60,90000", "available", "sparse", 19, "2500.00", None),
                 ("9007,50,90000", "available", "limited", 20, "2000.00", "0.900"),
                 ("9002,20,40000", "available", "limited", 49, "1600.00", "1.250"),
                 ("9002,35,59500", "available", "descriptive", 50, "1700.00", "1.000"),
                 ("9007,80,90000", "no_transactions", "withheld", 0, None, None),
                 ("9002,80,90000", "missing", "withheld", None, None, None),
                 ("9004,50,90000", "missing", "withheld", None, None, None),
                 ("9006,60,90000", "suppressed", "withheld", 27, None, None))
        for line, status, tier, count, median, ratio in cases:
            with self.subTest(line):
                row = self.rows(f"a,{line}\n")["rows"][0]
                self.assertEqual((row["status"], row["tier"], row["count"], row["median"], row["ratio"]),
                                 (status, tier, count, median, ratio))
                self.assertEqual(row["sd"], None if median is None else "150.25")
                self.assertEqual(row["diff_pct"] is None, ratio is None)
                self.assertTrue(row["reason"])

    def test_exact_rounding(self):
        # Median 1600: 32016/20 is a ratio of exactly 1.0005 and 31984/20 of exactly 0.9995. 1001/40 is 25.025.
        rows = self.rows("up,9002,20,32016\ndown,9002,20,31984\nsmall,9002,40,1001\n")["rows"]
        found = {row["label"]: (row["asking_eur_m2"], row["ratio"], row["diff_pct"]) for row in rows}
        self.assertEqual(found["up"], ("1600.80", "1.001", "0.1"))
        self.assertEqual(found["down"], ("1599.20", "1.000", "-0.1"))
        self.assertEqual(found["small"][0], "25.03")

    def test_band_boundaries(self):
        areas = ("10", "29.99", "30", "40,99", "41", "54.99", "55", "69.99", "70", "249.99")
        rows = self.rows("".join(f'r{i},9005,"{area}",90000\n' for i, area in enumerate(areas)))["rows"]
        found = {row["label"]: row["band"]["label"] for row in rows}
        self.assertEqual([found[f"r{i}"] for i in range(10)], [label for label in LABELS for _ in "ab"])

    def test_order_with_ratio_first_and_ties_in_file_order(self):
        lines = ("none,9007,80,90000\nhigh,9007,50,120000\nfew,9007,35,90000\ntie1,9007,50,90000\n"
                 "low,9007,50,80000\ntie2,9002,20,28800\ngone,9004,50,90000\n")
        self.assertEqual([row["label"] for row in self.rows(lines)["rows"]],
                         ["low", "tie1", "tie2", "high", "none", "few", "gone"])

    def test_names_that_are_accepted(self):
        entries = ("9005", "Põhja Õunapuu vald", "pohja ounapuu vald", "PÕHJA ÕUNAPUU VALD", "  9005\t",
                   "\t Po\u0303hja O\u0303unapuu Vald ")
        rows = self.rows("".join(f'r{i},"{entry}",50,90000\n' for i, entry in enumerate(entries)))["rows"]
        self.assertEqual({row["municipality"]["code"] for row in rows}, {"9005"})
        self.assertEqual({row["municipality"]["name"] for row in rows}, {"Põhja Õunapuu vald"})
        self.assertEqual({row["median"] for row in rows}, {"2400.00"})

    def test_equal_names_by_code(self):
        rows = self.rows("a,9003,50,90000\nb,9009,50,90000\n")["rows"]
        found = {row["label"]: (row["municipality"]["code"], row["median"]) for row in rows}
        self.assertEqual(found, {"a": ("9003", "3000.00"), "b": ("9009", "1000.00")})

    def assert_entries_refused(self, values, start, hidden=True):
        """Refuse each value in the third record. The line names the row and never the label or, if hidden, the entry."""
        for value in values:
            with self.subTest(value):
                result = self.screen(f"ok,9007,50,90000\nSECRETLABEL,{value},50,90000\n")
                err = self.refused(result, 2, start.split(":")[0])
                self.assertTrue(err.startswith(f"Input problem: {start}"), err)
                self.assertRegex(err, r"\brow 3\b")
                self.assertNotIn("SECRETLABEL", err)
                if hidden:
                    self.assertNotRegex(err.casefold(), rf"(?<!\w){re.escape(value.strip().casefold())}(?!\w)")
                if start.startswith("TALLINN"):
                    self.assertRegex(err, r"\bfetch\b(?!-)")
                    self.assertRegex(err, r"\bscreen\b(?!-)")

    def test_tallinn_is_refused_for_every_entry(self):
        self.get()
        values = ["0784", "Tallinn", "tallinn", "TALLINNA LINN", "pohja-tallinn"]
        for code, name in contracts.DISTRICTS.items():
            values += [code, name]
        self.assert_entries_refused(values, "TALLINN_USE_DISTRICTS: ", hidden=False)  # a fixed text may name Tallinn
        stored = ["Metropol linn", " metropol LINN ", *(f"Ward {letter} linnaosa" for letter in "ABCDEFGH")]
        self.assert_entries_refused(stored, "TALLINN_USE_DISTRICTS: ")

    def test_tallinn_is_checked_first_in_every_county(self):
        codes = encode([muni("8001", "Pirita"), muni("8002", "Second vald")])
        self.get(Wire(codes, encode(price_rows({"8001": [(8, 900)] * 5}))), county="0999")
        for value in ("Pirita", "Tallinn", "0784", "0596"):
            with self.subTest(value):
                self.refused(self.screen(f"a,{value},50,90000\n"), 2, "TALLINN_USE_DISTRICTS")
        self.assertEqual(self.rows("a,8001,50,90000\n")["rows"][0]["municipality"]["name"], "Pirita")

    def test_ambiguous_and_unknown_names(self):
        self.get()
        for values in (("Twin vald", "TWIN VALD", " twin vald "),
                       ("Alder", "Alder linn", "Alder  vald", "Aldervald", "Quiet", "Zzqx vald", "9999", "9050",
                        "Birch alevik", "784", "90071", "Ward C")):
            self.assert_entries_refused(values, "LISTINGS_ROW: row 3: ")

    def test_listing_file_rules(self):
        self.get()
        for header in ("label,district,area_m2,price_eur\n", "label,ovKood,area_m2,price_eur\n", ""):
            with self.subTest(header=header):
                self.refused(self.screen("a,9007,50,90000\n", header=header), 2, "LISTINGS_HEADER")
        for line in ("a,9007,9.99,90000", "a,9007,250,90000", "a,9007,50.555,90000", "a,9007,50,999",
                     "a,9007,50,100000001", "a,9007,50,90000.00", ",9007,50,90000", "a\u200b,9007,50,90000",
                     "a,9007,50", f"{'x' * 101},9007,50,90000"):
            with self.subTest(line=line):
                self.refused(self.screen(f"ok,9007,50,90000\n{line}\n"), 2, "LISTINGS_ROW")
        self.refused(self.screen(""), 2, "LISTINGS_COUNT")
        self.refused(self.screen("a,9007,50,90000\n" * 501), 2, "LISTINGS_COUNT")
        self.assertEqual(len(self.rows("a,9007,50,90000\n" * 500)["rows"]), 500)
        self.refused(cli("screen-area", "--snapshot", self.out, "--listings", self.root / "none.csv"),
                     2, "LISTINGS_FILE")

    def test_semicolons_bom_and_decimal_comma(self):
        rows = self.rows_with_header('a;9007;48,5;90000\n', "\ufefflabel;municipality;area_m2;price_eur\n")
        self.assertEqual((rows[0]["area"], rows[0]["asking_eur_m2"]), ("48.50", "1855.67"))

    def rows_with_header(self, lines, header):
        status, out, err = self.screen(lines, None, "--json", header=header)
        self.assertEqual((status, err), (0, ""))
        return json.loads(out)["rows"]

    def test_snapshot_is_checked_before_listings(self):
        self.refused(self.screen("a,Nowhere,50,1\n", self.root / "absent", header="bad\n"), 3, "SNAPSHOT_INVALID")

    def test_text_and_statements(self):
        status, out, err = self.screen("flat,Alder vald,50,90000\n")
        self.assertEqual((status, err), (0, ""))
        digest = hashlib.sha256((self.out / "manifest.json").read_bytes()).hexdigest()
        for fact in ("0,900", "-10,0", "1\u00a0800,00", "2025-12", "2026-11", ATTRIBUTION, CODES, PRICES, digest,
                     "2026-12-02T00:00:00Z", "2026-12-02T00:00:10Z"):
            self.assertIn(fact, out)
        self.assertTrue(any("Alder vald" in line and "9007" in line for line in out.splitlines()), out)
        self.assertFalse(out.startswith("SYNTHETIC"))
        result = self.rows("flat,Alder vald,50,90000\n")
        for key in ("note", "population", "limits"):
            self.assertIsInstance(result[key], str)
            self.assertTrue(result[key].strip(), key)
        for text in (out, json.dumps(result, ensure_ascii=False)):
            self.assertNotIn("111111", SHA_RE.sub("", text))  # the published total is never shown

    def test_synthetic_snapshot_is_labelled(self):
        self.get()
        data = json.loads((self.out / "manifest.json").read_bytes())
        data["synthetic"] = True
        (self.out / "manifest.json").write_bytes(encode(data))
        out = self.screen("flat,9007,50,90000\n")[1]
        self.assertEqual(out.splitlines()[0], "SYNTHETIC DATA - not real prices")

    def test_screen_area_writes_nothing_and_opens_no_connection(self):
        self.get()
        listings = self.root / "in.csv"
        listings.write_text(HEADER + "a,9007,50,90000\n", encoding="utf-8")
        WATCH["seen"] = []
        with mock.patch.object(sys, "dont_write_bytecode", True):
            WATCH["on"] = True
            try:
                status = cli("screen-area", "--snapshot", self.out, "--listings", listings)[0]
            finally:
                WATCH["on"] = False
        self.assertEqual((status, WATCH["seen"]), (0, []))

    def test_screen_area_loads_no_network_module(self):
        self.get()
        listings = self.root / "in.csv"
        listings.write_text(HEADER + "a,9007,50,90000\n", encoding="utf-8")
        program = f"""
import sys
sys.dont_write_bytecode = True
sys.path.insert(0, {str(ROOT)!r})
from tests import offline
offline.protect()
sys.path.insert(0, offline.SOURCE)
from eesti_property_value.__main__ import main
code = main(sys.argv[1:])
loaded = [name for name in ("http.client", "ssl", "urllib.request") if name in sys.modules]
print(code, loaded, file=sys.stderr)
"""
        ran = subprocess.run([sys.executable, "-I", "-B", "-c", program, "screen-area", "--snapshot", str(self.out),
                              "--listings", str(listings)], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual((ran.returncode, ran.stderr.strip()), (0, "0 []"))


class Addresses(Base):
    """What the real request functions try to reach. The offline guard stops every attempt at name resolution."""

    HOST = [("resolve", "statistika.kataster.ee", 443)]

    def setUp(self):
        self.real = {name: getattr(fetch, name, None) for name in ("https_get", "https_get_codes")}
        super().setUp()

    def function(self, name):
        self.assertIsNotNone(self.real[name], f"fetch.{name} is missing")
        return self.real[name]

    def assert_refused_unsent(self, name, urls):
        function = self.function(name)
        for url in urls:
            with self.subTest(url=url):
                seen, error = attempts(function, url)
                self.assertEqual(seen, [])
                self.assertIsInstance(error, ValueError)

    def test_codes_function_tries_its_host_without_a_proxy(self):
        proxies = dict.fromkeys(("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"), "http://127.0.0.1:9")
        proxies.update(NO_PROXY="", no_proxy="")
        for environment in ({}, proxies):
            with self.subTest(proxy=bool(environment)), mock.patch.dict(os.environ, environment):
                seen, error = attempts(self.function("https_get_codes"), f"{CODES}?mkKood=0999")
                self.assertEqual(seen, self.HOST)
                self.assertIsNotNone(error)

    def test_codes_function_refuses_every_other_address(self):
        good = f"{CODES}?mkKood=0037"
        self.assert_refused_unsent("https_get_codes", (
            CODES, f"{CODES}?", f"{CODES}?mkKood=37", f"{CODES}?mkKood=00370", f"{CODES}?mkKood=003a",
            f"{CODES}?mkKood=\u0660\u0660\u0663\u0667", f"{good}\n", f"{good}&x=1", f"{CODES}?x=1&mkKood=0037",
            f"{CODES}?mkkood=0037", f"{good}#", f"{good}#x", f"{CODES}?mkKood=%30%30%33%37", f"{CODES}/?mkKood=0037",
            good.replace("https://", "http://"), good.replace("kataster.ee", "kataster.ee.example.invalid"),
            good.replace("https://", "https://user@"), good.replace("kataster.ee", "kataster.ee:443"),
            good.replace("statistika", "other"), f" {good}", PRICES, f"{PRICES}?mkKood=0037"))

    def test_price_function_accepts_what_it_accepted(self):
        for url in (PRICES, f"{PRICES}?a=1"):
            with self.subTest(url=url):
                self.assertEqual(attempts(self.function("https_get"), url)[0], self.HOST)
        self.assert_refused_unsent("https_get", (
            f"{CODES}?mkKood=0037", f"{PRICES}#", f"{PRICES}/", PRICES.replace("https", "http")))


if __name__ == "__main__":
    unittest.main()
