"""PUBLIC_TESTS: contract acceptance cases for eesti_property_value.land (EPV-008)."""

import contextlib
import hashlib
import http.client
import importlib
import io
import json
import re
import runpy
import socket
import sys
import unittest
import urllib.parse
from unittest import mock

from eesti_property_value.contracts import DataError, InputError

NAME = "eesti_property_value.land"
TUNNUS = "12345:001:0001"


def props(**changes):
    base = {
        "tunnus": TUNNUS, "maks_hind": 12000, "pindala": 1500,
        "siht1": "Invented residential use", "siht2": None, "siht3": None,
        "so_prts1": 100, "so_prts2": None, "so_prts3": None,
    }
    base.update(changes)
    return base


def collection(*properties):
    features = [{"type": "Feature", "id": "x.%d" % i, "geometry": None, "properties": p}
                for i, p in enumerate(properties)]
    return json.dumps({"type": "FeatureCollection", "features": features}).encode("utf-8")


class Wire:
    """Fake TLS connection below http.client; nothing reaches the network."""

    def __init__(self, body=b"", status=200, headers=(), error=None):
        self.body, self.status, self.headers, self.error = body, status, headers, error
        self.calls = []

    @contextlib.contextmanager
    def active(self):
        wire = self

        class Sock:
            def __init__(self, record):
                self.record = record

            def sendall(self, data):
                self.record["sent"] += bytes(data)

            def makefile(self, *args, **kwargs):
                lines = ["HTTP/1.1 %d Invented" % wire.status,
                         "Content-Length: %d" % len(wire.body), "Connection: close"]
                lines += ["%s: %s" % pair for pair in wire.headers]
                return io.BytesIO(("\r\n".join(lines) + "\r\n\r\n").encode("ascii") + wire.body)

            def settimeout(self, value):
                pass

            def setsockopt(self, *args):
                pass

            def shutdown(self, *args):
                pass

            def close(self):
                pass

        def connect(conn):
            record = {"host": conn.host, "port": conn.port, "sent": bytearray()}
            wire.calls.append(record)
            if wire.error is not None:
                raise wire.error
            conn.sock = Sock(record)

        def forbidden(*args, **kwargs):
            raise AssertionError("real network access attempted")

        with mock.patch.object(http.client.HTTPSConnection, "connect", connect), \
                mock.patch.object(socket.socket, "connect", forbidden), \
                mock.patch.object(socket, "create_connection", forbidden), \
                mock.patch.object(socket, "getaddrinfo", forbidden):
            yield self


def run_cli(argv, wire):
    out_raw, err_raw = io.BytesIO(), io.BytesIO()
    out = io.TextIOWrapper(out_raw, encoding="utf-8", newline="\n", write_through=True)
    err = io.TextIOWrapper(err_raw, encoding="utf-8", newline="\n", write_through=True)
    saved = sys.modules.pop(NAME, None)
    try:
        with wire.active(), mock.patch.object(sys, "argv", ["land"] + list(argv)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                runpy.run_module(NAME, run_name="__main__")
                code = 0
            except SystemExit as exc:
                code = 0 if exc.code is None else exc.code
        out.flush()
        err.flush()
    finally:
        sys.modules.pop(NAME, None)
        if saved is not None:
            sys.modules[NAME] = saved
    return code, out_raw.getvalue().decode("utf-8"), err_raw.getvalue().decode("utf-8")


def args(tunnus=TUNNUS, price="18000", buildings="no", as_json=True):
    result = ["--tunnus", tunnus, "--price", price, "--includes-buildings", buildings]
    return result + ["--json"] if as_json else result


class PublicLandTests(unittest.TestCase):
    def success(self, body, **kwargs):
        wire = Wire(body)
        code, out, err = run_cli(args(**kwargs), wire)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(wire.calls), 1)
        return json.loads(out)

    def refused(self, code_name, wire, argv=None, exit_code=3, calls=None):
        code, out, err = run_cli(args() if argv is None else argv, wire)
        self.assertEqual(code, exit_code, err)
        self.assertEqual(out, "")
        prefix = "Input problem" if exit_code == 2 else "Data problem"
        self.assertRegex(err, r"\A%s: %s: [^\n]+\n\Z" % (prefix, code_name))
        self.assertNotIn(TUNNUS, err)
        self.assertNotIn("gsavalik", err)
        if calls is not None:
            self.assertEqual(len(wire.calls), calls)

    def test_json_keys_values_and_types(self):
        body = collection(props())
        data = self.success(body)
        self.assertEqual(set(data), {
            "tunnus", "intended_use", "area_m2", "assessed_year", "assessed_land_value_eur",
            "assessed_eur_m2", "asking_price_eur", "asking_eur_m2", "includes_buildings", "ratio",
            "comparison", "note", "source", "attribution", "retrieved_at_utc", "response_sha256"})
        self.assertEqual(data["tunnus"], TUNNUS)
        self.assertEqual(data["area_m2"], "1500.00")
        self.assertEqual(data["assessed_land_value_eur"], "12000.00")
        self.assertEqual(data["assessed_eur_m2"], "8.0000")
        self.assertEqual(data["asking_eur_m2"], "12.0000")
        self.assertEqual(data["ratio"], "1.500")
        self.assertIs(type(data["asking_price_eur"]), int)
        self.assertEqual(data["asking_price_eur"], 18000)
        self.assertIs(type(data["assessed_year"]), int)
        self.assertEqual(data["assessed_year"], 2026)
        self.assertEqual(data["intended_use"], [{"use": "Invented residential use", "share": 100}])
        self.assertEqual(data["response_sha256"], hashlib.sha256(body).hexdigest())
        self.assertRegex(data["retrieved_at_utc"], r"\A\d{4}-\d\d-\d\dT\d\d:\d\d")

    def test_note_and_attribution(self):
        data = self.success(collection(props()))
        self.assertIn("Land and Spatial Development Board", data["attribution"])
        self.assertIn("Maa- ja Ruumiamet", data["attribution"])
        for word in ("2026", "market", "building"):
            self.assertIn(word, data["note"].lower())

    def test_buildings_included_gives_no_ratio(self):
        data = self.success(collection(props()), buildings="yes")
        self.assertIsNone(data["ratio"])
        self.assertEqual(data["asking_eur_m2"], "12.0000")
        self.assertIn("building", (str(data["comparison"]) + data["note"]).lower())

    def test_rounded_quotients(self):
        data = self.success(collection(props(maks_hind=9876, pindala=1234)), price="12345")
        self.assertEqual(data["assessed_eur_m2"], "8.0032")
        self.assertEqual(data["asking_eur_m2"], "10.0041")
        self.assertEqual(data["ratio"], "1.250")

    def test_decimal_source_numbers(self):
        data = self.success(collection(props(maks_hind=1500.5, pindala=750.25)), price="3001")
        self.assertEqual(data["area_m2"], "750.25")
        self.assertEqual(data["assessed_land_value_eur"], "1500.50")
        self.assertEqual(data["assessed_eur_m2"], "2.0000")
        self.assertEqual(data["ratio"], "2.000")

    def test_several_uses_and_absent_optional_fields(self):
        data = self.success(collection(props(siht1="Use A", so_prts1=60, siht2="Use B", so_prts2=40)))
        self.assertEqual(data["intended_use"], [{"use": "Use A", "share": 60}, {"use": "Use B", "share": 40}])
        minimal = props()
        for key in ("siht2", "siht3", "so_prts2", "so_prts3"):
            del minimal[key]
        self.assertEqual(len(self.success(collection(minimal))["intended_use"]), 1)

    def test_null_use_is_omitted(self):
        data = self.success(collection(props(siht1=None, so_prts1=None)))
        self.assertEqual(data["intended_use"], [])

    def test_text_output(self):
        code, out, err = run_cli(args(as_json=False), Wire(collection(props())))
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.strip())

    def test_exact_request(self):
        wire = Wire(collection(props()))
        self.assertEqual(run_cli(args(), wire)[0], 0)
        call = wire.calls[0]
        self.assertEqual((call["host"], call["port"]), ("gsavalik.envir.ee", 443))
        head = bytes(call["sent"]).decode("ascii")
        method, target, _ = head.split("\r\n")[0].split(" ")
        self.assertEqual(method, "GET")
        parts = urllib.parse.urlsplit(target)
        self.assertEqual(parts.path, "/geoserver/kataster/wfs")
        self.assertEqual(urllib.parse.parse_qs(parts.query, strict_parsing=True), {
            "service": ["WFS"], "version": ["2.0.0"], "request": ["GetFeature"],
            "typeNames": ["kataster:ky_kehtiv"],
            "propertyName": ["tunnus,maks_hind,pindala,siht1,siht2,siht3,so_prts1,so_prts2,so_prts3"],
            "CQL_FILTER": ["tunnus='%s'" % TUNNUS], "count": ["2"],
            "outputFormat": ["application/json"]})
        self.assertRegex(head, r"(?im)^accept: application/json\r$")
        self.assertRegex(head, r"(?im)^accept-encoding: identity\r$")

    def test_parcel_count_and_identity(self):
        self.refused("PARCEL_NOT_FOUND", Wire(collection()))
        self.refused("PARCEL_AMBIGUOUS", Wire(collection(props(), props())))
        self.refused("PARCEL_MISMATCH", Wire(collection(props(tunnus="54321:002:0002"))))

    def test_missing_or_zero_value_and_area(self):
        for value in (None, 0):
            with self.subTest(value=value):
                self.refused("NO_ASSESSED_VALUE", Wire(collection(props(maks_hind=value))))
                self.refused("NO_AREA", Wire(collection(props(pindala=value))))

    def test_bad_value_and_area(self):
        for key in ("maks_hind", "pindala"):
            for value in (-5, "100", True):
                with self.subTest(key=key, value=value):
                    self.refused("RESPONSE_INVALID", Wire(collection(props(**{key: value}))))
            absent = props()
            del absent[key]
            self.refused("RESPONSE_INVALID", Wire(collection(absent)))

    def test_changed_schema_geometry_and_xml(self):
        self.refused("RESPONSE_INVALID", Wire(collection(props(new_field=1))))
        with_geometry = json.loads(collection(props()))
        with_geometry["features"][0]["geometry"] = {"type": "Point", "coordinates": [1, 2]}
        self.refused("RESPONSE_INVALID", Wire(json.dumps(with_geometry).encode()))
        self.refused("RESPONSE_INVALID", Wire(b"<ows:ExceptionReport>invented</ows:ExceptionReport>"))

    def test_http_status_and_redirect_not_followed(self):
        self.refused("HTTP_STATUS", Wire(b"oops", status=500), calls=1)
        self.refused("HTTP_STATUS", Wire(status=302, headers=(("Location", "https://example.invalid/"),)), calls=1)

    def test_oversize(self):
        self.refused("TOO_LARGE", Wire(b" " * 65537), calls=1)

    def test_timeout_and_network_without_retry(self):
        self.refused("TIMEOUT", Wire(error=TimeoutError("invented")), calls=1)
        self.refused("NETWORK", Wire(error=ConnectionRefusedError("invented")), calls=1)

    def test_tunnus_refused_before_network(self):
        for bad in ("1234:001:0001", "12345-001-0001", " " + TUNNUS, TUNNUS + "' OR '1'='1"):
            with self.subTest(bad=bad):
                self.refused("TUNNUS_FORMAT", Wire(), args(tunnus=bad), exit_code=2, calls=0)

    def test_price_and_buildings_refused_before_network(self):
        for bad in ("0", "012", "12.5", "1000000001"):
            with self.subTest(price=bad):
                self.refused("PRICE_FORMAT", Wire(), args(price=bad), exit_code=2, calls=0)
        for bad in ("maybe", "Yes", "1"):
            with self.subTest(buildings=bad):
                self.refused("BUILDINGS_FORMAT", Wire(), args(buildings=bad), exit_code=2, calls=0)

    def test_usage_errors(self):
        for argv in (args()[2:], args() + ["--price", "5"],
                     ["--tun", TUNNUS, "--price", "5", "--includes-buildings", "no"]):
            with self.subTest(argv=argv):
                wire = Wire()
                code, out, _ = run_cli(argv, wire)
                self.assertEqual((code, out, wire.calls), (2, "", []))

    def test_help(self):
        wire = Wire()
        code, out, _ = run_cli(["--help"], wire)
        self.assertEqual(code, 0)
        self.assertIn("--includes-buildings", out)
        self.assertEqual(wire.calls, [])

    def test_injected_identifier_never_reaches_transport(self):
        land = importlib.import_module(NAME)
        transport = mock.Mock(side_effect=AssertionError("transport called"))
        with self.assertRaises(InputError):
            land.lookup(TUNNUS + "' OR 1=1 --", "18000", "no", transport=transport)
        transport.assert_not_called()


if __name__ == "__main__":
    unittest.main()
