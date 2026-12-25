"""PUBLIC_TESTS: EPV-007 public contract acceptance cases. All data is invented and all network is mocked."""

import contextlib
import hashlib
import io
import json
import os
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

from eesti_property_value import fetch
from eesti_property_value.__main__ import main
from eesti_property_value.contracts import BANDS, DISTRICTS
from eesti_property_value.snapshot import ATTRIBUTION
from eesti_property_value.source import ENDPOINT, requests_plan

VALUE_KEYS = (
    "hindHalve", "hindKeskm", "hindMaks", "hindMed", "hindMin", "pindala", "pindalaKeskm", "summa", "summaMaks",
    "summaMin", "yhikuHindHalve", "yhikuHindKeskm", "yhikuHindMaks", "yhikuHindMed", "yhikuHindMin",
)
SMALL, B30, B41, B55, B70 = (band.label for band in BANDS)
CENTRE, PIRITA = "0298", "0596"
CELLS = {
    (CENTRE, SMALL): (4, 1400), (CENTRE, B30): (5, 1500), (CENTRE, B41): (20, 2000),
    (CENTRE, B55): (19, 2500), (CENTRE, B70): (0, 0), (PIRITA, B41): None,
}
HEADER = "label,district,area_m2,price_eur\n"


def make_row(district, label, count, median):
    hidden = 0 < count < 5
    row = {"arv": count, "geoKood": district, "nimi": label, "peidetud": hidden, "periood": None}
    row.update(dict.fromkeys(VALUE_KEYS, None if hidden or not count else "999999.00"))
    if count and not hidden:
        row.update(yhikuHindMed=f"{median}.00", yhikuHindKeskm=f"{median}.00", yhikuHindHalve="300.00")
    return row


def make_rows(cells=CELLS):
    rows = []
    for district in DISTRICTS:
        total = 0
        for band in BANDS:
            cell = cells.get((district, band.label), (30, 2200))
            if cell is not None:
                rows.append(make_row(district, band.label, *cell))
                total += cell[0]
        rows.append(make_row(district, "KOKKU", total, 1111))
    return rows


def encode(rows):
    return json.dumps(rows, ensure_ascii=False).encode("utf-8")


def window_params():
    params = dict(requests_plan()[0])
    params.update(perioodid="", aastast="2025", kuust="12", aastani="2026", kuuni="11")
    return params


def write_snapshot(directory, raw=None, sha=None):
    raw = encode(make_rows()) if raw is None else raw
    manifest = {
        "schema": 2, "synthetic": True, "source": ENDPOINT, "attribution": ATTRIBUTION, "adapter_version": "2",
        "window_from": "2025-12", "window_to": "2026-11",
        "extracted_from_utc": "2026-12-02T00:00:00Z", "extracted_to_utc": "2026-12-02T00:00:01Z",
        "responses": [{"file": "response-1.json", "sha256": sha or hashlib.sha256(raw).hexdigest(),
                       "params": window_params()}],
    }
    directory.mkdir()
    (directory / "manifest.json").write_bytes((json.dumps(manifest, indent=2) + "\n").encode())
    (directory / "response-1.json").write_bytes(raw)
    return directory


def cli(*argv):
    out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
        code = main([str(item) for item in argv])
    return (code, out.buffer.getvalue().decode().replace("\r\n", "\n"),
            err.buffer.getvalue().decode().replace("\r\n", "\n"))


WATCH = {"on": False, "seen": []}


def _audit(event, args):
    if not WATCH["on"]:
        return
    if event == "open":
        mode, flags = args[1], args[2]
        if (mode and set(mode) & set("wax+")) or (isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR)):
            WATCH["seen"].append(event)
    elif event.startswith("socket.") or event in ("os.mkdir", "os.rename", "os.remove", "os.rmdir"):
        WATCH["seen"].append(event)


sys.addaudithook(_audit)


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for target, name in ((socket, "create_connection"), (socket, "getaddrinfo"), (socket.socket, "connect")):
            patcher = mock.patch.object(target, name, side_effect=AssertionError("live network"))
            patcher.start()
            self.addCleanup(patcher.stop)

    def refused(self, result, exit_code, code):
        status, out, err = result
        self.assertEqual(status, exit_code, err)
        self.assertEqual(out, "")
        self.assertEqual(err.count("\n"), 1, err)
        kind = "Input" if exit_code == 2 else "Data"
        self.assertTrue(err.startswith(f"{kind} problem: {code}: "), err)


class ScreenAcceptance(Base):
    def screen(self, lines, snapshot=None, *extra):
        listings = self.root / "listings.csv"
        listings.write_bytes((HEADER + lines).encode("utf-8"))
        return cli("screen", "--snapshot", snapshot or write_snapshot(self.root / "snap"),
                   "--listings", listings, *extra)

    def rows(self, lines):
        status, out, err = self.screen(lines, None, "--json")
        self.assertEqual((status, err), (0, ""))
        return json.loads(out)

    def test_worked_example(self):
        row = self.rows("flat,Kesklinn,50,90000\n")["rows"][0]
        self.assertEqual((row["asking_eur_m2"], row["ratio"], row["diff_pct"]), ("1800.00", "0.900", "-10.0"))
        self.assertEqual((row["median"], row["sd"], row["count"]), ("2000.00", "300.00", 20))
        self.assertEqual((row["status"], row["tier"], row["asking_price_eur"]), ("available", "limited", 90000))

    def test_json_shape(self):
        result = self.rows("flat,Kesklinn,50,90000\n")
        self.assertEqual(set(result), {
            "window", "synthetic", "origin", "population", "limits", "note", "source", "attribution", "extracted",
            "snapshot_sha256", "price_unit", "area_unit", "rows"})
        self.assertEqual(set(result["rows"][0]), {
            "row", "label", "district", "area", "band", "asking_price_eur", "asking_eur_m2", "status", "tier",
            "count", "median", "sd", "ratio", "diff_pct", "reason"})
        self.assertEqual(result["window"], {"from": "2025-12", "to": "2026-11"})
        self.assertIs(result["synthetic"], True)
        self.assertEqual((result["source"], result["attribution"]), (ENDPOINT, ATTRIBUTION))
        manifest = (self.root / "snap" / "manifest.json").read_bytes()
        self.assertEqual(result["snapshot_sha256"], hashlib.sha256(manifest).hexdigest())
        self.assertIn("asking", result["note"].lower())

    def test_masked_count_four(self):
        row = self.rows("a,Kesklinn,20,90000\n")["rows"][0]
        self.assertEqual((row["status"], row["count"], row["tier"]), ("suppressed", 4, "withheld"))
        for key in ("median", "sd", "ratio", "diff_pct"):
            self.assertIsNone(row[key], key)
        self.assertTrue(row["reason"])

    def test_counts_five_and_nineteen_have_no_ratio(self):
        rows = self.rows("a,Kesklinn,35,90000\nb,Kesklinn,60,90000\n")["rows"]
        self.assertEqual([(r["count"], r["median"], r["sd"]) for r in rows],
                         [(5, "1500.00", "300.00"), (19, "2500.00", "300.00")])
        for row in rows:
            self.assertEqual((row["status"], row["tier"], row["ratio"], row["diff_pct"]),
                             ("available", "sparse", None, None))
            self.assertTrue(row["reason"])

    def test_no_sales_and_missing(self):
        none, missing = self.rows("a,Kesklinn,80,90000\nb,Pirita,50,90000\n")["rows"]
        self.assertEqual((none["status"], none["count"], none["median"], none["ratio"]),
                         ("no_transactions", 0, None, None))
        self.assertEqual((missing["status"], missing["count"], missing["median"], missing["ratio"]),
                         ("missing", None, None, None))

    def test_ordering(self):
        lines = "none,Kesklinn,80,90000\nhigh,Kesklinn,50,120000\nfew,Kesklinn,35,90000\nlow,Kesklinn,50,80000\n"
        self.assertEqual([r["label"] for r in self.rows(lines)["rows"]], ["low", "high", "none", "few"])

    def test_text_output(self):
        status, out, err = self.screen("flat,Kesklinn,50,90000\n")
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(out.splitlines()[0], "SYNTHETIC DATA - not real prices")
        for fact in ("1\u00a0800,00", "0,900", "-10,0", ATTRIBUTION):
            self.assertIn(fact, out)

    def test_screen_neither_writes_nor_uses_network(self):
        snapshot = write_snapshot(self.root / "snap")
        listings = self.root / "in.csv"
        listings.write_text(HEADER + "a,Kesklinn,50,90000\n", encoding="utf-8")
        WATCH["seen"] = []
        with mock.patch.object(sys, "dont_write_bytecode", True):
            WATCH["on"] = True
            try:
                status = cli("screen", "--snapshot", snapshot, "--listings", listings)[0]
            finally:
                WATCH["on"] = False
        self.assertEqual((status, WATCH["seen"]), (0, []))

    def test_unreconciled_total_refused(self):
        rows = make_rows()
        next(r for r in rows if r["nimi"] == "KOKKU")["arv"] += 1
        snapshot = write_snapshot(self.root / "bad", encode(rows))
        self.refused(self.screen("a,Kesklinn,50,90000\n", snapshot), 3, "SNAPSHOT_INVALID")

    def test_changed_key_refused(self):
        rows = make_rows()
        rows[0]["extra"] = rows[0].pop("summa")
        snapshot = write_snapshot(self.root / "bad", encode(rows))
        self.refused(self.screen("a,Kesklinn,50,90000\n", snapshot), 3, "SNAPSHOT_INVALID")

    def test_non_null_period_refused(self):
        rows = make_rows()
        rows[0]["periood"] = "202512-202611"
        snapshot = write_snapshot(self.root / "bad", encode(rows))
        self.refused(self.screen("a,Kesklinn,50,90000\n", snapshot), 3, "SNAPSHOT_INVALID")

    def test_wrong_hash_refused(self):
        snapshot = write_snapshot(self.root / "bad", sha="0" * 64)
        self.refused(self.screen("a,Kesklinn,50,90000\n", snapshot), 3, "SNAPSHOT_INVALID")

    def test_old_commands_refuse_schema_two(self):
        snapshot = write_snapshot(self.root / "snap")
        for command in ("validate", "page"):
            status, out, err = cli(command, "--snapshot", snapshot)
            self.assertEqual((status, out), (3, ""), command)
            self.assertTrue(err.startswith("Data problem: "))


class FetchAcceptance(Base):
    def transport(self, body, status=200, headers=None):
        calls = []

        def get(url, request_headers, timeout, max_bytes):
            calls.append((url, dict(request_headers), timeout, max_bytes))
            return status, headers or {}, body

        return get, calls

    def test_success_files_and_request(self):
        body = encode(make_rows())
        get, calls = self.transport(body)
        out = self.root / "out"
        fetch.fetch("2026-11", str(out), transport=get)
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["manifest.json", "response-1.json"])
        self.assertEqual((out / "response-1.json").read_bytes(), body)
        raw = (out / "manifest.json").read_bytes()
        manifest = json.loads(raw)
        self.assertEqual(raw, (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode())
        self.assertEqual((manifest["schema"], manifest["adapter_version"], manifest["synthetic"]), (2, "2", False))
        self.assertEqual((manifest["window_from"], manifest["window_to"]), ("2025-12", "2026-11"))
        self.assertEqual(manifest["responses"], [{
            "file": "response-1.json", "sha256": hashlib.sha256(body).hexdigest(), "params": window_params()}])
        self.assertEqual(len(calls), 1)
        url, headers, timeout, limit = calls[0]
        self.assertEqual(url.split("?")[0], ENDPOINT)
        self.assertEqual(parse_qsl(urlsplit(url).query, keep_blank_values=True), list(window_params().items()))
        lower = {k.lower(): v for k, v in headers.items()}
        self.assertEqual((lower["accept"], lower["accept-encoding"]), ("application/json", "identity"))
        self.assertNotIn("@", lower["user-agent"])
        self.assertEqual(timeout, 30)
        self.assertIn(limit, (1048576, 1048577))

    def test_cli_success_shows_no_price(self):
        cells = {(d, b.label): (30, 7777) for d in DISTRICTS for b in BANDS}
        get, _ = self.transport(encode(make_rows(cells)))
        with mock.patch.object(fetch, "https_get", get):
            status, out, err = cli("fetch", "--end", "2026-11", "--out", self.root / "out")
        self.assertEqual((status, err), (0, ""))
        digest = hashlib.sha256((self.root / "out" / "manifest.json").read_bytes()).hexdigest()
        for fact in ("2025-12", "2026-11", digest, ATTRIBUTION):
            self.assertIn(fact, out)
        rest = out.replace(digest, "")
        for price in ("7777", "7\u00a0777", "999999", "999\u00a0999"):
            self.assertNotIn(price, rest)

    def test_failures_leave_no_residue(self):
        cases = (("HTTP_STATUS", self.transport(b"", 500)[0]),
                 ("ENCODING", self.transport(b"x", headers={"content-encoding": "gzip"})[0]),
                 ("TOO_LARGE", self.transport(b" " * 1048577)[0]),
                 ("RESPONSE_INVALID", self.transport(b"not json")[0]))
        for code, get in cases:
            with self.subTest(code), mock.patch.object(fetch, "https_get", get):
                self.refused(cli("fetch", "--end", "2026-11", "--out", self.root / "out"), 3, code)
                self.assertEqual(list(self.root.iterdir()), [])

    def test_end_refusals_before_request(self):
        get, calls = self.transport(b"[]")
        for end, code in (("2026-1", "END_FORMAT"), ("2018-11", "END_RANGE"), ("2027-01", "END_RESERVED")):
            with self.subTest(end), mock.patch.object(fetch, "https_get", get):
                self.refused(cli("fetch", "--end", end, "--out", self.root / "out"), 2, code)
        self.assertEqual(calls, [])

    def test_existing_out_and_missing_parent(self):
        get, calls = self.transport(b"[]")
        with mock.patch.object(fetch, "https_get", get):
            self.refused(cli("fetch", "--end", "2025-12", "--out", self.root), 2, "OUT_EXISTS")
            self.refused(cli("fetch", "--end", "2025-12", "--out", self.root / "no" / "out"), 2, "OUT_PARENT")
        self.assertEqual(calls, [])

    def test_help_and_option_rules(self):
        for command, option in (("fetch", "--end"), ("screen", "--listings")):
            status, out, _ = cli(command, "--help")
            self.assertEqual(status, 0)
            self.assertIn(option, out)
        for argv in (("fetch", "--en", "2025-12", "--out", self.root / "o"),
                     ("fetch", "--end", "2025-12", "--end", "2025-12", "--out", self.root / "o"),
                     ("screen", "--snapshot", "x"), ("fetch", "--help", "--end", "2025-12")):
            with self.subTest(argv=argv):
                status, out, err = cli(*argv)
                self.assertEqual((status, out), (2, ""))
                self.assertTrue(err.startswith("Input problem: "))


if __name__ == "__main__":
    unittest.main()
