"""tests/test_ui.py: EPV-009 public acceptance tests. All data is invented; only literal 127.0.0.1 is used."""

import sys

GUARD = r'''
import os, socket, sys

def install(child):
    state = getattr(sys, "_epv9_guard", None)
    if state is not None:
        return state
    state = {"on": child, "spawn": False, "bad": [], "binds": [], "writes": None}

    def refuse(event, detail):
        state["bad"].append((event, detail))
        if child:
            os._exit(97)
        raise RuntimeError("blocked by the offline guard: " + event)

    def hook(event, args):
        if not state["on"]:
            return
        if event == "socket.__new__":
            if args[1] not in (-1, socket.AF_INET):
                refuse(event, repr(args[1]))
        elif event in ("socket.bind", "socket.connect", "socket.sendto", "socket.sendmsg"):
            address = args[1]
            if address is None and event == "socket.sendmsg":
                return
            if not (isinstance(address, tuple) and address[0] == "127.0.0.1"):
                refuse(event, repr(address))
            if event == "socket.bind":
                state["binds"].append(address)
        elif event == "socket.getaddrinfo":
            if args[0] != "127.0.0.1":
                refuse(event, repr(args[0]))
        elif event in ("socket.gethostbyname", "socket.gethostbyaddr", "socket.getnameinfo"):
            refuse(event, "name lookup")
        elif event == "http.client.connect":
            if args[1] != "127.0.0.1":
                refuse(event, repr(args[1]))
        elif event in ("subprocess.Popen", "os.system", "os.startfile", "os.startfile/2", "webbrowser.open"):
            if child or not state["spawn"]:
                refuse(event, "process or browser")
        elif child and event in ("os.exec", "os.spawn", "os.posix_spawn", "os.fork"):
            refuse(event, "process")
        elif state["writes"] is not None:
            if event == "open":
                path, mode, flags = args[0], args[1], args[2]
                writing = bool(mode and set(mode) & set("wax+")) or bool(
                    isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR))
                if writing and path != os.devnull:
                    state["writes"].append((event, repr(path)))
            elif event in ("os.mkdir", "os.rename", "os.remove", "os.rmdir"):
                state["writes"].append((event, repr(args[0])))

    sys.addaudithook(hook)
    return state
'''
exec(GUARD)
STATE = install(False)
STATE["on"] = True
sys.dont_write_bytecode = True

import contextlib
import copy
import hashlib
import io
import json
import os
import queue
import re
import socket
import subprocess
import tempfile
import threading
import unittest
from datetime import UTC, datetime
from pathlib import Path

import eesti_property_value
from eesti_property_value import land, screen, ui, window
from eesti_property_value.contracts import BANDS, DISTRICTS
from eesti_property_value.snapshot import ATTRIBUTION
from eesti_property_value.source import ENDPOINT, requests_plan

STATE["on"] = False


def setUpModule():
    STATE["on"] = True


def tearDownModule():
    bad = list(STATE["bad"])
    STATE["on"] = False
    if bad:
        raise AssertionError(f"offline guard violations: {bad}")


SRC = os.path.dirname(os.path.dirname(os.path.abspath(eesti_property_value.__file__)))
CHILD = GUARD + r'''
install(True)
import signal
signal.signal(signal.SIGINT, signal.default_int_handler)
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
from eesti_property_value import ui
sys.exit(ui.main(sys.argv[2:]))
'''

VALUE_KEYS = (
    "hindHalve", "hindKeskm", "hindMaks", "hindMed", "hindMin", "pindala", "pindalaKeskm", "summa", "summaMaks",
    "summaMin", "yhikuHindHalve", "yhikuHindKeskm", "yhikuHindMaks", "yhikuHindMed", "yhikuHindMin",
)
HEADER = "label,district,area_m2,price_eur\n"
FIELDS = ("label", "district", "area_m2", "price_eur")
CSP = {"default-src 'none'", "script-src 'self'", "style-src 'self'", "connect-src 'self'", "img-src data:",
       "base-uri 'none'", "form-action 'none'", "frame-ancestors 'none'"}
QUARTERLY = "<!doctype html>\n<title>Invented quarterly page</title>\n<p>not real</p>\n"
NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
TUNNUS = "12345:001:0001"
LIMIT = 1024 * 1024


def snapshot_dir(root):
    """Invented window: Kesklinn has counts 4, 5, 20, 19, 0; Pirita misses 41-54,99; all else has 30 sales."""
    special = {("0298", 0): 4, ("0298", 1): 5, ("0298", 2): 20, ("0298", 3): 19, ("0298", 4): 0,
               ("0596", 2): None}
    medians = {1: 1500, 2: 2000, 3: 2500}
    rows = []
    for district in DISTRICTS:
        total = 0
        for index, band in enumerate(BANDS):
            count = special.get((district, index), 30)
            if count is None:
                continue
            median = medians.get(index, 2200) if district == "0298" else 2200
            total += count
            rows.append(one_row(district, band.label, count, median))
        rows.append(one_row(district, "KOKKU", total, 1111))
    raw = json.dumps(rows).encode()
    params = dict(requests_plan()[0])
    params.update(perioodid="", aastast="2025", kuust="12", aastani="2026", kuuni="11")
    manifest = {
        "schema": 2, "synthetic": True, "source": ENDPOINT, "attribution": ATTRIBUTION, "adapter_version": "2",
        "window_from": "2025-12", "window_to": "2026-11",
        "extracted_from_utc": "2026-12-02T00:00:00Z", "extracted_to_utc": "2026-12-02T00:00:01Z",
        "responses": [{"file": "response-1.json", "sha256": hashlib.sha256(raw).hexdigest(), "params": params}],
    }
    directory = Path(root) / "snap"
    directory.mkdir()
    (directory / "manifest.json").write_bytes(json.dumps(manifest).encode())
    (directory / "response-1.json").write_bytes(raw)
    return directory


def one_row(district, label, count, median):
    hidden = 0 < count < 5
    row = {"arv": count, "geoKood": district, "nimi": label, "peidetud": hidden, "periood": None}
    row.update(dict.fromkeys(VALUE_KEYS, None if hidden or not count else "999999.00"))
    if count and not hidden:
        row.update(yhikuHindMed=f"{median}.00", yhikuHindKeskm=f"{median + 137}.00", yhikuHindHalve="300.00")
    return row


def parcel_body():
    properties = {"tunnus": TUNNUS, "maks_hind": 50000, "pindala": 1000, "siht1": "Invented use", "so_prts1": 100}
    feature = {"type": "Feature", "geometry": None, "properties": properties}
    return json.dumps({"type": "FeatureCollection", "features": [feature]}).encode()


class Transport:
    def __init__(self, status=200, body=None):
        self.calls, self.status, self.body = [], status, parcel_body() if body is None else body

    def __call__(self, url, headers, timeout, max_bytes):
        self.calls.append(url)
        return self.status, {}, self.body


def exchange(port, data):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(20)
        sock.connect(("127.0.0.1", port))
        sock.sendall(data)
        received = b""
        while b"\r\n\r\n" not in received:
            part = sock.recv(65536)
            if not part:
                raise AssertionError(f"no complete response: {received[:100]!r}")
            received += part
        head, body = received.split(b"\r\n\r\n", 1)
        lines = head.decode("latin-1").split("\r\n")
        headers = [(n.lower(), v.strip()) for n, _, v in (line.partition(":") for line in lines[1:])]
        length = dict(headers).get("content-length")
        while not data.startswith(b"HEAD ") and (length is None or len(body) < int(length)):
            part = sock.recv(65536)
            if not part:
                break
            body += part
        return int(lines[0].split()[1]), headers, body


def call(port, token, method, path, body=b"", over=None, host=None):
    headers = {"Host": host or f"127.0.0.1:{port}", "Connection": "close"}
    if method == "POST":
        headers.update({
            "Origin": f"http://127.0.0.1:{port}", "X-Session-Token": token,
            "Content-Type": "text/csv" if path == "/api/screen/file" else "application/json",
            "Content-Length": str(len(body))})
    headers.update(over or {})
    text = f"{method} {path} HTTP/1.1\r\n"
    for name, value in headers.items():
        for item in value if isinstance(value, list) else [value]:
            if item is not None:
                text += f"{name}: {item}\r\n"
    return exchange(port, text.encode("latin-1") + b"\r\n" + body)


def encode(value):
    return json.dumps(value).encode()


def typed(*rows):
    return encode({"rows": [dict(zip(FIELDS, row)) for row in rows]})


def land_body(confirmed=None, **changes):
    value = {"tunnus": TUNNUS, "price": "75000", "includes_buildings": "no", **changes}
    if confirmed is not None:
        value["confirmed"] = confirmed
    return encode(value)


class Base(unittest.TestCase):
    def setUp(self):
        STATE["bad"].clear()
        self.addCleanup(lambda: self.assertEqual(STATE["bad"], []))  # registered first, so it runs last
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.directory = snapshot_dir(self.root)
        self.window = window.load(self.directory)

    def start(self, **options):
        server = ui.make_server(**options)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)
        server.port = int(server.origin.rsplit(":", 1)[1])
        return server

    def get(self, server, path, **extra):
        return call(server.port, server.token, "GET", path, **extra)

    def post(self, server, path, body, **extra):
        return call(server.port, server.token, "POST", path, body, **extra)

    def result(self, response):
        status, _, body = response
        self.assertEqual(status, 200, body)
        value = json.loads(body)
        self.assertEqual(set(value), {"result"})
        return value["result"]

    def error(self, response, status, code, row=None):
        self.assertEqual(response[0], status, response[2])
        value = json.loads(response[2])
        self.assertEqual(set(value), {"error"})
        self.assertEqual(set(value["error"]), {"code", "row", "text"})
        self.assertEqual((value["error"]["code"], value["error"]["row"]), (code, row))
        return value["error"]["text"]

    def secure(self, response, policy=CSP):
        headers = response[1]
        for name, expected in (("cache-control", "no-store"), ("x-content-type-options", "nosniff"),
                               ("referrer-policy", "same-origin"),
                               ("cross-origin-resource-policy", "same-origin")):
            self.assertEqual([v for n, v in headers if n == name], [expected], name)
        found = [v for n, v in headers if n == "content-security-policy"]
        self.assertEqual(len(found), 1)
        self.assertEqual({part.strip() for part in found[0].split(";") if part.strip()}, policy)
        for name, _ in headers:
            self.assertNotEqual(name, "set-cookie")
            self.assertFalse(name.startswith("access-control-"), name)


class GuardSelf(Base):
    def test_guard_refuses_reserved_address_and_name_and_records(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            with self.assertRaises(RuntimeError):
                sock.connect(("192.0.2.1", 9))
        with self.assertRaises(RuntimeError):
            socket.getaddrinfo("name.invalid", 80)
        self.assertEqual([event for event, _ in STATE["bad"]], ["socket.connect", "socket.getaddrinfo"])
        STATE["bad"].clear()


class ServerPublic(Base):
    def test_binds_literal_loopback_with_new_tokens(self):
        STATE["binds"].clear()
        first, second = self.start(), self.start()
        self.assertEqual([address[0] for address in STATE["binds"]], ["127.0.0.1", "127.0.0.1"])
        self.assertEqual(first.origin, f"http://127.0.0.1:{first.port}")
        self.assertNotEqual(first.token, second.token)
        self.assertGreaterEqual(len(first.token), 43)

    def test_demo_excludes_window_and_transport(self):
        with self.assertRaises(ValueError):
            ui.make_server(demo=True, window=self.window)
        with self.assertRaises(ValueError):
            ui.make_server(demo=True, land_transport=Transport())

    def test_host_origin_and_token_are_required(self):
        transport = Transport()
        server = self.start(window=self.window, land_transport=transport)
        for host in (f"localhost:{server.port}", "127.0.0.1", "example.invalid"):
            with self.subTest(host=host):
                self.error(self.get(server, "/api/state", host=host), 403, "FORBIDDEN_HOST")
        self.error(self.get(server, "/", over={"Host": None}), 403, "FORBIDDEN_HOST")
        body = land_body(True)
        for header, value, code in (
                ("Origin", None, "FORBIDDEN_ORIGIN"), ("Origin", "null", "FORBIDDEN_ORIGIN"),
                ("Origin", "http://example.invalid", "FORBIDDEN_ORIGIN"),
                ("X-Session-Token", None, "FORBIDDEN_TOKEN"), ("X-Session-Token", "wrong", "FORBIDDEN_TOKEN")):
            with self.subTest(header=header, value=value):
                response = self.post(server, "/api/land/lookup", body, over={header: value})
                self.error(response, 403, code)
                self.secure(response)
        self.assertEqual(transport.calls, [])

    def test_pages_and_security_headers(self):
        server = self.start(window=self.window, quarterly=QUARTERLY)
        for path, kind in (("/", "text/html"), ("/ui.css", "text/css"), ("/ui.js", "javascript"),
                           ("/ui_logic.js", "javascript"), ("/api/state", "application/json")):
            with self.subTest(path=path):
                response = self.get(server, path)
                self.assertEqual(response[0], 200)
                self.assertIn(kind, dict(response[1])["content-type"])
                self.secure(response)
        self.assertIn(b"Estonian property prices", self.get(server, "/")[2])
        page = self.get(server, "/quarterly")
        self.assertEqual((page[0], page[2]), (200, QUARTERLY.encode()))
        self.secure(page, {"frame-ancestors 'none'"})

    def test_unknown_paths_and_query_strings_are_not_found(self):
        server = self.start()
        for path in ("/quarterly", "/nope", "/ui.js?x=1", "/?a", "/../pyproject.toml", "/%2e%2e/ui.py",
                     "/web/ui.js", "/ui.py", "/api/state/"):
            with self.subTest(path=path):
                response = self.get(server, path)
                self.error(response, 404, "NOT_FOUND")
                self.secure(response)

    def test_method_type_and_length(self):
        server = self.start(window=self.window)
        self.error(self.get(server, "/api/screen/file"), 405, "METHOD_NOT_ALLOWED")
        self.error(self.post(server, "/api/state", b""), 405, "METHOD_NOT_ALLOWED")
        self.error(call(server.port, server.token, "PUT", "/"), 405, "METHOD_NOT_ALLOWED")
        self.error(self.post(server, "/api/screen/file", b"x", over={"Content-Type": "text/plain"}),
                   415, "CONTENT_TYPE")
        self.error(self.post(server, "/api/screen/file", b"", over={"Content-Length": None}),
                   411, "LENGTH_REQUIRED")

    def test_exact_limit_is_read_and_one_more_is_refused(self):
        server = self.start(window=self.window)
        raw = (HEADER + "a,Kesklinn,50,90000\n").encode()
        raw += b"\n" * (LIMIT - len(raw))
        self.assertEqual(len(self.result(self.post(server, "/api/screen/file", raw))["rows"]), 1)
        response = self.post(server, "/api/screen/file", b"", over={"Content-Length": str(LIMIT + 1)})
        self.error(response, 413, "BODY_TOO_LARGE")
        self.secure(response)


class ScreenPublic(Base):
    def test_file_result_values_and_order(self):
        server = self.start(window=self.window)
        raw = (HEADER + "none,Kesklinn,80,90000\nhigh,Kesklinn,50,120000\nfew,Kesklinn,35,90000\n"
               "low,Kesklinn,50,80000\n").encode()
        result = self.result(self.post(server, "/api/screen/file", raw))
        self.assertEqual([(r["label"], r["asking_eur_m2"], r["median"], r["ratio"], r["diff_pct"])
                          for r in result["rows"]], [
            ("low", "1600.00", "2000.00", "0.800", "-20.0"), ("high", "2400.00", "2000.00", "1.200", "20.0"),
            ("none", "1125.00", None, None, None), ("few", "2571.43", "1500.00", None, None)])
        self.assertEqual(result, screen.screen(self.window, screen.parse_listings(raw)))

    def test_typed_rows_equal_file_with_quotes_delimiters_and_markup(self):
        server = self.start(window=self.window)
        labels = ['Flat "A", top; left', "<img src=x onerror=alert(1)>"]
        rows = [(label, "Kesklinn", "50", "90000") for label in labels]
        expected = self.result(self.post(server, "/api/screen/rows", typed(*rows)))
        self.assertEqual([r["label"] for r in expected["rows"]], labels)
        for mark in ",;":
            quoted = ['"' + label.replace('"', '""') + '"' for label in labels]
            text = mark.join(FIELDS) + "\n" + "".join(
                mark.join([label, "Kesklinn", "50", "90000"]) + "\n" for label in quoted)
            with self.subTest(mark=mark):
                self.assertEqual(self.result(self.post(server, "/api/screen/file", text.encode())), expected)

    def test_refused_row_keeps_record_number_and_hides_input(self):
        server = self.start(window=self.window)
        good = ("ok", "Kesklinn", "50", "90000")
        for bad in (("PRIVATE-LABEL", "PRIVATE-PLACE", "50", "90000"),
                    ("PRIVATE\nLABEL", "Kesklinn", "50", "90000")):
            with self.subTest(bad=bad):
                text = self.error(self.post(server, "/api/screen/rows", typed(good, bad)), 422, "LISTINGS_ROW", 3)
                self.assertNotIn("PRIVATE", text)
                self.assertNotRegex(text.lower(), r"row\s*3")

    def test_row_count_and_unencodable_label(self):
        server = self.start(window=self.window)
        row = ("a", "Kesklinn", "50", "90000")
        self.assertEqual(len(self.result(self.post(server, "/api/screen/rows", typed(*[row] * 500)))["rows"]), 500)
        self.error(self.post(server, "/api/screen/rows", typed(*[row] * 501)), 422, "LISTINGS_COUNT")
        self.error(self.post(server, "/api/screen/rows", typed(("\ud800", "Kesklinn", "50", "90000"))),
                   422, "REQUEST_FORMAT")

    def test_state_in_three_modes(self):
        keys = {"token", "mode", "quarterly", "districts", "snapshot"}
        for mode, options in (("snapshot", {"window": self.window}), ("demo", {"demo": True}), ("none", {})):
            with self.subTest(mode=mode):
                server = self.start(**options)
                status, _, body = self.get(server, "/api/state")
                state = json.loads(body)
                self.assertEqual((status, set(state)), (200, keys))
                self.assertEqual((state["mode"], state["token"], state["quarterly"]), (mode, server.token, False))
                self.assertEqual(state["districts"], list(DISTRICTS.values()))
                if mode == "none":
                    self.assertIsNone(state["snapshot"])
                    self.error(self.post(server, "/api/screen/rows", typed()), 409, "NO_SNAPSHOT")
                    continue
                coverage = state["snapshot"].pop("coverage")
                self.assertEqual(set(coverage), {"with_ratio", "median_only", "masked", "no_sales", "missing"})
                self.assertEqual(sum(coverage.values()), 40)
                self.assertIs(state["snapshot"]["synthetic"], True)
                if mode == "snapshot":
                    self.assertEqual(coverage, {"with_ratio": 35, "median_only": 2, "masked": 1,
                                                "no_sales": 1, "missing": 1})
                    expected = screen.screen(self.window, [])
                    del expected["rows"]
                    self.assertEqual(state["snapshot"], expected)
                else:
                    self.assertTrue(all(coverage.values()), coverage)
                    self.assertEqual(state["snapshot"]["window"], {"from": "2025-12", "to": "2026-11"})


class LandPublic(Base):
    def test_check_and_unconfirmed_lookup_send_nothing(self):
        transport = Transport()
        server = self.start(land_transport=transport, now=NOW)
        checked = self.result(self.post(server, "/api/land/check", land_body()))
        self.assertEqual(set(checked), {"tunnus", "destination", "demo"})
        self.assertEqual((checked["tunnus"], checked["demo"]), (TUNNUS, False))
        for body in (land_body(), land_body(False)):
            self.error(self.post(server, "/api/land/lookup", body), 422, "LAND_NOT_CONFIRMED")
        self.assertEqual(transport.calls, [])

    def test_confirmed_lookup_is_land_lookup_unchanged(self):
        transport = Transport()
        server = self.start(land_transport=transport, now=NOW)
        result = self.result(self.post(server, "/api/land/lookup", land_body(True)))
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(result, {"demo": False, "land": land.lookup(TUNNUS, "75000", "no",
                                                                     transport=Transport(), now=NOW)})
        found = result["land"]
        self.assertEqual((found["ratio"], found["assessed_eur_m2"], found["asking_eur_m2"]),
                         ("1.500", "50.0000", "75.0000"))
        buildings = self.result(self.post(server, "/api/land/lookup", land_body(True, includes_buildings="yes")))
        self.assertIsNone(buildings["land"]["ratio"])

    def test_refused_answer_is_502(self):
        server = self.start(land_transport=Transport(status=500), now=NOW)
        self.error(self.post(server, "/api/land/lookup", land_body(True)), 502, "HTTP_STATUS")

    def test_demo_lookup_stays_offline(self):
        server = self.start(demo=True)
        result = self.result(self.post(server, "/api/land/lookup", land_body(True, tunnus="99999:999:9999")))
        self.assertEqual((result["demo"], result["land"]["tunnus"]), (True, "99999:999:9999"))

    def test_second_lookup_is_busy(self):
        entered, release = threading.Event(), threading.Event()
        inner = Transport()

        def slow(*args):
            entered.set()
            release.wait(10)
            return inner(*args)

        server = self.start(land_transport=slow, now=NOW)
        answers = []
        first = threading.Thread(target=lambda: answers.append(
            self.post(server, "/api/land/lookup", land_body(True))))
        first.start()
        try:
            self.assertTrue(entered.wait(5))
            self.error(self.post(server, "/api/land/lookup", land_body(True)), 409, "LAND_BUSY")
        finally:
            release.set()
            first.join(20)
        self.assertEqual((answers[0][0], len(inner.calls)), (200, 1))


class ProcessPublic(Base):
    def spawn(self, *argv):
        STATE["spawn"] = True
        try:
            process = subprocess.Popen([sys.executable, "-I", "-B", "-u", "-c", CHILD, SRC, *argv],
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=self.root)
        finally:
            STATE["spawn"] = False

        def stop():
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=10)

        self.addCleanup(stop)
        return process

    def test_guarded_child_prints_only_the_start_line(self):
        process = self.spawn("--demo")
        lines = queue.Queue()
        threading.Thread(target=lambda: lines.put(process.stdout.readline()), daemon=True).start()
        line = lines.get(timeout=20).decode().rstrip("\r\n")
        match = re.fullmatch(r"Open http://127\.0\.0\.1:([0-9]+)/ - press Ctrl\+C to stop\.", line)
        self.assertIsNotNone(match, line)
        port = int(match.group(1))
        token = json.loads(call(port, "", "GET", "/api/state")[2])["token"]
        self.assertEqual(call(port, token, "POST", "/api/land/lookup", land_body(True))[0], 200)
        self.assertEqual(call(port, token, "GET", "/nope?PRIVATE")[0], 404)
        self.assertEqual(call(port, "bad", "POST", "/api/land/lookup", land_body(True))[0], 403)
        self.assertEqual(call(port, token, "POST", "/api/screen/rows", b"{PRIVATE")[0], 422)
        self.assertIsNone(process.poll())
        process.kill()
        out, err = process.communicate(timeout=10)
        self.assertEqual((out, err), (b"", b""))

    def test_startup_refusals(self):
        missing = str(self.root / "missing")
        for argv, status, code in (
                (("--port", "1023"), 2, "PORT_FORMAT"), (("--port", "65536"), 2, "PORT_FORMAT"),
                (("--demo", "--demo"), 2, "USAGE"), (("--dem",), 2, "USAGE"),
                (("--demo", "--snapshot", missing), 2, "USAGE"),
                (("--snapshot", missing), 3, "SNAPSHOT_INVALID"),
                (("--demo", "--quarterly", missing), 3, "QUARTERLY_INVALID")):
            with self.subTest(argv=argv):
                process = self.spawn(*argv)
                out, err = process.communicate(timeout=20)
                kind = "Input" if status == 2 else "Data"
                self.assertEqual((process.returncode, out), (status, b""), err)
                self.assertEqual(len(err.decode().splitlines()), 1)
                self.assertTrue(err.decode().startswith(f"{kind} problem: {code}: "), err)


if __name__ == "__main__":
    unittest.main()
