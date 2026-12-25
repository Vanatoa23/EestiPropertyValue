"""PUBLIC_TESTS: EPV-010 follow-up, F2. All data is invented. No network and no child process."""

import sys

_ARMED = [True]
_BLOCKED = []
_PROCESS_EVENTS = frozenset({
    "subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.fork", "os.forkpty",
    "os.startfile", "os.startfile/2", "_winapi.CreateProcess", "pty.spawn",
})
_HARMLESS_SOCKET_EVENTS = frozenset({"socket.__new__", "socket.gethostname"})


class _Blocked(RuntimeError):
    """Not an OSError, so the code under test cannot turn it into an ordinary network refusal."""


def _guard(event, args):
    if not _ARMED[0]:
        return
    network = event.startswith("socket.") and event not in _HARMLESS_SOCKET_EVENTS
    if network or event == "http.client.connect" or event in _PROCESS_EVENTS:
        _BLOCKED.append(event)
        raise _Blocked(event)


sys.addaudithook(_guard)

import contextlib  # noqa: E402
import hashlib  # noqa: E402
import http.client  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402
from datetime import UTC, datetime  # noqa: E402
from decimal import Decimal  # noqa: E402
from pathlib import Path  # noqa: E402
from unittest import mock  # noqa: E402

from eesti_property_value import fetch, land, screen, window  # noqa: E402
from eesti_property_value.__main__ import main  # noqa: E402
from eesti_property_value.contracts import BANDS, DISTRICTS, DataError  # noqa: E402
from eesti_property_value.snapshot import ATTRIBUTION  # noqa: E402
from eesti_property_value.source import ENDPOINT, requests_plan  # noqa: E402

_ARMED[0] = False  # armed again for the run of this module only


def setUpModule():
    _ARMED[0] = True


def tearDownModule():
    _ARMED[0] = False


VALUE_KEYS = (
    "hindHalve", "hindKeskm", "hindMaks", "hindMed", "hindMin", "pindala", "pindalaKeskm", "summa", "summaMaks",
    "summaMin", "yhikuHindHalve", "yhikuHindKeskm", "yhikuHindMaks", "yhikuHindMed", "yhikuHindMin",
)
SMALL, B30, B41, B55, B70 = (band.label for band in BANDS)
CENTRE, PIRITA = "0298", "0596"
# (count, median, mean): every median differs from its mean.
CELLS = {
    (CENTRE, B30): (5, 1470, 1990),
    (CENTRE, B41): (20, 2130, 2840),
    (PIRITA, B41): (40, 3000, 2000),
}
HEADER = "label,district,area_m2,price_eur\n"
ONE = "a,Kesklinn,50,95850\n"  # 1917 EUR/m2: 0.900 of the median 2130, 0.675 of the mean 2840
FETCH_LIMIT, LAND_LIMIT = 1048576, 65536
TUNNUS = "12345:001:0001"


def make_row(district, label, count, median, mean):
    row = {"arv": count, "geoKood": district, "nimi": label, "peidetud": False, "periood": None}
    row.update(dict.fromkeys(VALUE_KEYS, "999999.00"))
    row.update(yhikuHindMed=f"{median}.00", yhikuHindKeskm=f"{mean}.00", yhikuHindHalve="317.00")
    return row


def make_response():
    rows = []
    for district in DISTRICTS:
        total = 0
        for band in BANDS:
            cell = CELLS.get((district, band.label), (30, 2200, 2700))
            rows.append(make_row(district, band.label, *cell))
            total += cell[0]
        rows.append(make_row(district, "KOKKU", total, 1111, 1222))
    return json.dumps(rows, ensure_ascii=False).encode("utf-8")


def padded(body, size):
    assert len(body) < size
    return body + b" " * (size - len(body))


def write_snapshot(directory):
    raw = make_response()
    params = dict(requests_plan()[0])
    params.update(perioodid="", aastast="2025", kuust="12", aastani="2026", kuuni="11")
    manifest = {
        "schema": 2, "synthetic": True, "source": ENDPOINT, "attribution": ATTRIBUTION, "adapter_version": "2",
        "window_from": "2025-12", "window_to": "2026-11",
        "extracted_from_utc": "2026-12-02T00:00:00Z", "extracted_to_utc": "2026-12-02T00:00:01Z",
        "responses": [{"file": "response-1.json", "sha256": hashlib.sha256(raw).hexdigest(), "params": params}],
    }
    directory.mkdir()
    (directory / "manifest.json").write_bytes((json.dumps(manifest, indent=2) + "\n").encode("utf-8"))
    (directory / "response-1.json").write_bytes(raw)
    return directory


class FakeResponse:
    status = 200
    length = None

    def __init__(self, body):
        self.stream = io.BytesIO(body)

    def getheaders(self):
        return []

    def read1(self, size=-1):
        return self.stream.read(size)

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_connection(body):
    connection = mock.Mock()
    connection.getresponse.return_value = FakeResponse(body)
    return mock.patch.object(http.client, "HTTPSConnection", return_value=connection)


def parcel_body():
    properties = {"tunnus": TUNNUS, "maks_hind": 12000, "pindala": 600, "siht1": "Invented use", "so_prts1": 100}
    return json.dumps({"type": "FeatureCollection",
                       "features": [{"type": "Feature", "geometry": None, "properties": properties}]}).encode("utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        _BLOCKED.clear()
        self.addCleanup(lambda: self.assertEqual(_BLOCKED, [], "a real connection or process was attempted"))
        patcher = mock.patch.object(http.client, "HTTPSConnection", side_effect=AssertionError("live network"))
        patcher.start()
        self.addCleanup(patcher.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def listings(self, lines):
        path = self.root / "listings.csv"
        path.write_bytes((HEADER + lines).encode("utf-8"))
        return path

    def cli(self, *argv):
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([str(item) for item in argv])
            out.flush()
            err.flush()
        return code, out.buffer.getvalue().decode("utf-8"), err.buffer.getvalue().decode("utf-8")


class MedianNotMean(Base):
    def setUp(self):
        super().setUp()
        self.snapshot = write_snapshot(self.root / "snap")

    def result(self, lines):
        return screen.screen(window.load(self.snapshot), screen.read_listings(self.listings(lines)))

    def output(self, *extra):
        code, out, err = self.cli("screen", "--snapshot", self.snapshot, "--listings", self.listings(ONE), *extra)
        self.assertEqual((code, err), (0, ""))
        return out

    def test_parse_keeps_median_and_mean_apart(self):
        item = next(o for o in window.parse(make_response()) if (o.district, o.band.label) == (CENTRE, B41))
        self.assertEqual((item.median, item.mean, item.sd), (Decimal("2130"), Decimal("2840"), Decimal("317")))

    def test_loaded_snapshot_keeps_median_and_mean_apart(self):
        item = window.load(self.snapshot).get(PIRITA, BANDS[2])
        self.assertEqual((item.median, item.mean), (Decimal("3000"), Decimal("2000")))

    def test_displayed_median_is_the_median(self):
        self.assertEqual(self.result(ONE)["rows"][0]["median"], "2130.00")

    def test_ratio_and_difference_use_the_median(self):
        row = self.result(ONE)["rows"][0]
        self.assertEqual((row["ratio"], row["diff_pct"]), ("0.900", "-10.0"))

    def test_json_output(self):
        row = json.loads(self.output("--json"))["rows"][0]
        self.assertEqual((row["asking_eur_m2"], row["median"], row["ratio"], row["diff_pct"]),
                         ("1917.00", "2130.00", "0.900", "-10.0"))

    def test_text_output(self):
        out = self.output()
        for shown in ("1\u00a0917,00", "2\u00a0130,00", "0,900", "-10,0"):
            self.assertIn(shown, out)
        for absent in ("2\u00a0840,00", "0,675", "-32,5"):
            self.assertNotIn(absent, out)

    def test_sparse_group_shows_median_without_ratio(self):
        row = self.result("a,Kesklinn,35,70000\n")["rows"][0]
        self.assertEqual((row["median"], row["ratio"], row["diff_pct"]), ("1470.00", None, None))

    def test_order_follows_the_median_ratio(self):
        rows = self.result("centre,Kesklinn,50,95850\npirita,Pirita,50,120000\n")["rows"]
        self.assertEqual([(r["label"], r["ratio"]) for r in rows], [("pirita", "0.800"), ("centre", "0.900")])


class FetchLimit(Base):
    NOW = staticmethod(lambda: datetime(2026, 12, 2, tzinfo=UTC))

    def test_limit_is_one_mebibyte(self):
        self.assertEqual(window.RESPONSE_LIMIT, FETCH_LIMIT)

    def test_answer_at_the_limit_is_stored(self):
        body = padded(make_response(), FETCH_LIMIT)
        with fake_connection(body):
            fetch.fetch("2026-11", self.root / "out", now=self.NOW)
        self.assertEqual((self.root / "out" / "response-1.json").read_bytes(), body)

    def test_answer_one_byte_too_long_is_refused(self):
        with fake_connection(padded(make_response(), FETCH_LIMIT + 1)):
            with self.assertRaises(DataError) as caught:
                fetch.fetch("2026-11", self.root / "out", now=self.NOW)
        self.assertTrue(str(caught.exception).startswith("TOO_LARGE: "), str(caught.exception))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_command_refuses_one_byte_too_long(self):
        with fake_connection(padded(make_response(), FETCH_LIMIT + 1)):
            code, out, err = self.cli("fetch", "--end", "2026-11", "--out", self.root / "out")
        self.assertEqual((code, out), (3, ""))
        self.assertTrue(err.startswith("Data problem: TOO_LARGE: "), err)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_transport_that_cuts_at_its_limit_cannot_hide_the_excess(self):
        body = padded(make_response(), FETCH_LIMIT + 1)

        def transport(url, headers, timeout, max_bytes):
            return 200, {}, body[:max_bytes]

        with self.assertRaises(DataError) as caught:
            fetch.fetch("2026-11", self.root / "out", transport=transport, now=self.NOW)
        self.assertTrue(str(caught.exception).startswith("TOO_LARGE: "), str(caught.exception))


class LandLimit(Base):
    def look(self, body):
        self.calls = []

        def transport(url, headers, timeout, max_bytes):
            self.calls.append(max_bytes)
            return 200, {}, body

        return land.lookup(TUNNUS, "30000", "no", transport=transport,
                           now=datetime(2026, 12, 2, tzinfo=UTC))

    def test_answer_at_the_limit_is_accepted(self):
        body = padded(parcel_body(), LAND_LIMIT)
        result = self.look(body)
        self.assertEqual((result["assessed_eur_m2"], result["asking_eur_m2"], result["ratio"]),
                         ("20.0000", "50.0000", "2.500"))
        self.assertEqual(result["response_sha256"], hashlib.sha256(body).hexdigest())
        self.assertEqual(self.calls, [LAND_LIMIT])

    def test_answer_one_byte_too_long_is_refused(self):
        with self.assertRaises(DataError) as caught:
            self.look(padded(parcel_body(), LAND_LIMIT + 1))
        self.assertTrue(str(caught.exception).startswith("TOO_LARGE: "), str(caught.exception))
        self.assertEqual(self.calls, [LAND_LIMIT])


if __name__ == "__main__":
    unittest.main()
