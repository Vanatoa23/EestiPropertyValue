"""Author tests of the local app, beyond the frozen acceptance tests in test_ui.py. All data is invented."""

import contextlib
import http.client
import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from eesti_property_value import land, page, screen, snapshot, ui, window
from eesti_property_value.benchmark import tier
from eesti_property_value.contracts import InputError
from tests import demo_window, offline, test_ui, ui_harness

ROOT = Path(__file__).resolve().parents[1]
WEB = Path(ui.__file__).parent / "web"
STATIC = ("ui.html", "ui.css", "ui.js", "ui_logic.js")
EXAMPLE = ROOT / "examples" / "synthetic"
START = re.compile(r"Open http://127\.0\.0\.1:([0-9]+)/ - press Ctrl\+C to stop\.\r?\n")
GUARD = None
RECORD = None


def setUpModule():
    global GUARD, RECORD
    offline.require_isolation()
    handle, name = tempfile.mkstemp(prefix="epv-offline-")
    os.close(handle)
    RECORD = Path(name)
    os.environ[offline.RECORD] = name
    GUARD = offline.guard()


def tearDownModule():
    if GUARD is not None:
        GUARD.active = False
        os.environ.pop(offline.RECORD)
        RECORD.unlink()


class Case(unittest.TestCase):
    def setUp(self):
        self.addCleanup(self.assert_nothing_blocked)  # registered first, so it runs last

    def assert_nothing_blocked(self):
        self.assertEqual((GUARD.blocked, RECORD.read_text(encoding="ascii")), ([], ""))

    def serve(self, **options):
        server = ui.make_server(**options)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)
        return server

    def raw(self, server, data, finish=False):
        """Send exact bytes and return status, headers and body."""
        with socket.create_connection(server.server_address, 5) as connection:
            connection.sendall(data)
            if finish:
                connection.shutdown(socket.SHUT_WR)
            response = http.client.HTTPResponse(connection)
            response.begin()
            return response.status, response.getheaders(), response.read()

    def request(self, server, method, path, *lines, body=b"", finish=False):
        head = [f"{method} {path} HTTP/1.1", f"Host: {server.origin[7:]}", *lines]
        return self.raw(server, "\r\n".join(head).encode("latin-1") + b"\r\n\r\n" + body, finish)

    def post(self, server, path, body, *lines, kind="application/json", length=None, finish=False):
        length = len(body) if length is None else length
        return self.request(server, "POST", path, f"Origin: {server.origin}", f"X-Session-Token: {server.token}",
                            f"Content-Type: {kind}", f"Content-Length: {length}", *lines, body=body, finish=finish)

    def assert_error(self, answer, status, code):
        error = json.loads(answer[2])["error"]
        self.assertEqual((answer[0], error["code"], set(error)), (status, code, {"code", "row", "text"}))
        return error


class OfflineGuard(Case):
    def test_both_forms_refuse_and_record_a_way_out(self):
        with self.assertRaises(RuntimeError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))
        with contextlib.suppress(RuntimeError):  # a caught exception cannot hide the attempt
            socket.getaddrinfo("name.invalid", 80)
        with self.assertRaises(RuntimeError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.sendto(b"", ("192.0.2.1", 9))
        with self.assertRaises(RuntimeError), socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("0.0.0.0", 0))
        result = subprocess.run(offline.child("--violate"), capture_output=True, timeout=30)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (offline.VIOLATION, b"", b""))
        here = ["socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.bind"]
        self.assertEqual(GUARD.blocked, here)
        self.assertEqual(RECORD.read_text(encoding="ascii").splitlines(), [*here, "socket.connect"])
        GUARD.blocked.clear()
        RECORD.write_text("", encoding="ascii")

    def test_every_test_here_ends_with_an_empty_record(self):
        def failures(action):
            class Probe(Case):
                def runTest(self):
                    action()

            result = unittest.TestResult()
            try:
                Probe().run(result)
            finally:
                GUARD.blocked.clear()
                RECORD.write_text("", encoding="ascii")
            return len(result.failures), len(result.errors)

        self.assertEqual(failures(lambda: None), (0, 0))
        self.assertEqual(failures(lambda: RECORD.write_text("socket.connect\n", encoding="ascii")), (1, 0))
        self.assertEqual(failures(lambda: GUARD.blocked.append("socket.connect")), (1, 0))

    @unittest.skipUnless(sys.platform == "linux", "only Linux has the namespace")
    def test_without_isolation_nothing_starts(self):
        reachable = mock.patch.object(offline, "_unreachable", return_value=False)
        with reachable, self.assertRaises(offline.NotIsolated):
            offline.protect()
        with reachable, mock.patch.object(ui, "make_server") as make_server, self.assertRaises(offline.NotIsolated):
            ui_harness.main()
        make_server.assert_not_called()
        with reachable, self.assertRaises(offline.NotIsolated):
            test_ui.setUpModule()


class FrozenTests(Case):
    def test_the_wrapper_refuses_a_direct_start_and_a_changed_file(self):
        with tempfile.TemporaryDirectory() as name:
            shutil.copytree(ROOT / "tests", Path(name) / "tests", ignore=shutil.ignore_patterns("__pycache__"))
            with open(Path(name) / "tests" / "frozen" / "epv009_public.py.txt", "ab") as file:
                file.write(b"\n")
            for arguments, reason in ((["tests/test_ui.py"], b"not started."), (["-m", "unittest", "tests.test_ui"], b"is not the frozen file")):
                with self.subTest(arguments=arguments):
                    result = subprocess.run([sys.executable, "-B", *arguments], cwd=name, capture_output=True, timeout=30,
                                            env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(reason, result.stderr)

    @unittest.skipUnless(sys.platform == "linux", "only Linux has the namespace")
    def test_without_isolation_the_import_fails_and_loads_no_frozen_test(self):
        code = """if True:
            import sys
            sys.path[:0] = sys.argv[1:]
            from tests import offline
            offline._unreachable = lambda *address: False
            try:
                import tests.test_ui
            except offline.NotIsolated:
                print("refused", hasattr(sys, "_epv9_guard"), "eesti_property_value" in sys.modules)
        """
        result = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(ROOT), str(ROOT / "src")], capture_output=True, timeout=30)
        self.assertEqual((result.stdout, result.stderr), (b"refused False False\n", b""))

    def test_a_child_of_the_frozen_tests_notes_a_way_out(self):
        """The frozen guard ends the child with the same code, but only `offline.protect` writes to the record file."""
        with tempfile.TemporaryDirectory() as name:
            package = Path(name) / "eesti_property_value"
            package.mkdir()
            (package / "__init__.py").touch()
            (package / "ui.py").write_text("""import socket
def main(arguments):
    socket.socket(socket.AF_INET, socket.SOCK_DGRAM).connect(("192.0.2.1", 9))
""", encoding="ascii")
            record = Path(name) / "record"
            result = subprocess.run([sys.executable, "-I", "-B", "-c", test_ui.CHILD, name], capture_output=True, timeout=30,
                                    env={**os.environ, offline.RECORD: str(record)})
            self.assertEqual((result.returncode, result.stdout, result.stderr), (offline.VIOLATION, b"", b""))
            self.assertTrue(record.exists(), "nothing was noted")
            self.assertEqual(record.read_text(encoding="ascii"), "socket.connect\n")

    def test_the_frozen_tests_end_with_an_empty_record(self):
        # The isolation is proven already, and here the guard of this module would refuse the proof.
        with mock.patch.dict(os.environ), mock.patch.object(offline, "require_isolation"):
            test_ui.setUpModule()
            test_ui.tearDownModule()
            test_ui.setUpModule()
            Path(os.environ[offline.RECORD]).write_text("socket.connect\n", encoding="ascii")
            with self.assertRaisesRegex(AssertionError, "socket.connect"):
                test_ui.tearDownModule()


class Requests(Case):
    def test_each_header_must_be_given_exactly_once(self):
        server = self.serve()
        host, origin, token = f"Host: {server.origin[7:]}", f"Origin: {server.origin}", f"X-Session-Token: {server.token}"
        self.assert_error(self.request(server, "GET", "/", host), 403, "FORBIDDEN_HOST")
        self.assert_error(self.post(server, "/api/land/check", b"{}", origin), 403, "FORBIDDEN_ORIGIN")
        self.assert_error(self.post(server, "/api/land/check", b"{}", token), 403, "FORBIDDEN_TOKEN")
        self.assert_error(self.post(server, "/api/land/check", b"{}", "Content-Type: application/json"), 415, "CONTENT_TYPE")
        for line in ("Content-Length: 2", "Transfer-Encoding: chunked"):
            self.assert_error(self.post(server, "/api/land/check", b"{}", line), 411, "LENGTH_REQUIRED")
        for length in ("+2", "0x2", "2, 2", "-1", ""):
            self.assert_error(self.post(server, "/api/land/check", b"{}", length=length), 411, "LENGTH_REQUIRED")
        self.assert_error(self.post(server, "/api/land/check", b"", length="9" * 5000), 413, "BODY_TOO_LARGE")

    def test_the_first_failing_check_answers(self):
        server = self.serve()
        lines = ["POST /nope HTTP/1.1", "Host: localhost", "Origin: null", "Content-Type: x"]
        expected = [(403, "FORBIDDEN_HOST"), (404, "NOT_FOUND"), (405, "METHOD_NOT_ALLOWED"), (403, "FORBIDDEN_ORIGIN"),
                    (403, "FORBIDDEN_TOKEN"), (415, "CONTENT_TYPE"), (411, "LENGTH_REQUIRED"), (422, "REQUEST_FORMAT")]
        repairs = [(1, f"Host: {server.origin[7:]}"), (0, "PUT /api/land/check HTTP/1.1"), (0, "POST /api/land/check HTTP/1.1"),
                   (2, f"Origin: {server.origin}"), (4, f"X-Session-Token: {server.token}"),
                   (3, "Content-Type: application/json"), (5, "Content-Length: 0")]
        for number, (status, code) in enumerate(expected):
            with self.subTest(code=code):
                self.assert_error(self.raw(server, "\r\n".join(lines).encode() + b"\r\n\r\n"), status, code)
            if number < len(repairs):
                place, line = repairs[number]
                lines[place:place + 1] = [line]

    def test_paths_are_compared_as_sent(self):
        server = self.serve(quarterly="page")
        for path in ("//", "//ui.js", "/quarterly/", "/UI.JS", "/ui.html", "/ui.js#x", f"{server.origin}/", "*"):
            with self.subTest(path=path):
                self.assert_error(self.request(server, "GET", path), 404, "NOT_FOUND")

    def test_other_methods(self):
        server = self.serve()
        for method, path, allowed in (("OPTIONS", "/api/land/lookup", "POST"), ("DELETE", "/", "GET"), ("get", "/", "GET")):
            answer = self.request(server, method, path)
            self.assert_error(answer, 405, "METHOD_NOT_ALLOWED")
            self.assertEqual(dict(answer[1])["Allow"], allowed)
        status, headers, _ = test_ui.exchange(server.server_address[1], f"HEAD / HTTP/1.1\r\nHost: {server.origin[7:]}\r\n\r\n".encode())
        self.assertEqual((status, dict(headers)["cache-control"]), (405, "no-store"))

    def test_unusable_requests_get_a_fixed_answer(self):
        server = self.serve()
        for data in (b"\r\n\r\n", b" \n", b"PRIVATE\r\n\r\n", b"GET / HTTP/2.0\r\n\r\n", b"GET / PRIVATE\r\n\r\n", b"GET / HTTP/9.9\r\n\r\n", b"GET /" + b"P" * 70000,
                     b"GET / HTTP/1.1\r\n" + b"P: P\r\n" * 200 + b"\r\n"):
            with self.subTest(data=data[:20]):
                status, headers, body = self.raw(server, data)
                self.assertIn(status, (400, 414, 431))
                self.assertEqual(json.loads(body)["error"]["text"], "the request is not usable.")
                self.assertEqual(dict(headers)["Content-Security-Policy"], ui.POLICY)
                self.assertEqual(dict(headers)["Cache-Control"], "no-store")

    def test_a_request_without_a_usable_host_is_refused(self):
        server = self.serve(demo=True)
        output = io.StringIO()
        with contextlib.redirect_stderr(output), contextlib.redirect_stdout(output):
            for line in ("GET /", "GET /api/state", "GET /PRIVATE", "GET //PRIVATE", "GET  /PRIVATE ", "GET /PRIVATE HTTP/0.9"):
                for end in ("\r\n", "\n", "\r\n\r\n", f"\r\nHost: {server.origin[7:]}\r\nX-Private: PRIVATE\r\n\r\n"):
                    with self.subTest(line=line, end=end):
                        if line.endswith("0.9") and end in ("\r\n", "\n"):
                            end += "\r\n"  # with a version the base class waits for the end of the headers
                        status, headers, body = self.raw(server, (line + end).encode())
                        self.assertEqual((status, json.loads(body)), (403, {"error": {
                            "code": "FORBIDDEN_HOST", "row": None, "text": "the request does not name the address of this app."}}))
                        self.assertEqual(dict(headers), {"Content-Type": ui.JSON, "Content-Length": str(len(body)), **ui.HEADERS,
                                                         "Content-Security-Policy": ui.POLICY})
            for version in ("1.0", "1.1"):
                for lines in ("", "Host:\r\n", "Host: PRIVATE\r\n", "Host : 127.0.0.1\r\n", f"Host: {server.origin[7:]}\r\n" * 2):
                    with self.subTest(version=version, lines=lines):
                        self.assert_error(self.raw(server, f"GET / HTTP/{version}\r\n{lines}\r\n".encode()), 403, "FORBIDDEN_HOST")
            self.assertEqual(self.raw(server, b"POST /PRIVATE\r\n")[0], 400)
        self.assertEqual(output.getvalue(), "")

    def test_incomplete_body(self):
        server = self.serve()
        self.assert_error(self.post(server, "/api/land/check", b"{", length=5, finish=True), 400, "BODY_INCOMPLETE")
        with mock.patch.object(ui._Handler, "timeout", 0.1):
            self.assert_error(self.post(server, "/api/land/check", b"{", length=5), 400, "BODY_INCOMPLETE")

    def test_the_limit_of_every_route(self):
        server = self.serve(demo=True)
        self.assertEqual({path: route[1] for path, route in server.app.posts.items()},
                         {"/api/screen/file": 1048576, "/api/screen/rows": 1048576, "/api/land/check": 1024, "/api/land/lookup": 1024})
        body = json.dumps({"tunnus": "12345:001:0001", "price": "1", "includes_buildings": "no"}).encode()
        self.assertEqual(self.post(server, "/api/land/check", body.ljust(1024))[0], 200)
        self.assert_error(self.post(server, "/api/land/check", body.ljust(1025)), 413, "BODY_TOO_LARGE")

    def test_a_large_refused_body_still_gets_its_answer(self):
        answer = self.post(self.serve(demo=True), "/api/screen/file", b"x" * (8 * 1024 * 1024), kind="text/csv")
        self.assert_error(answer, 413, "BODY_TOO_LARGE")

    def test_an_unexpected_error_is_silent_and_fixed(self):
        server = self.serve(demo=True)
        output = io.StringIO()
        with mock.patch.object(screen, "screen", side_effect=OSError("PRIVATE")), contextlib.redirect_stderr(output):
            answer = self.post(server, "/api/screen/file", b"label,district,area_m2,price_eur\na,Kesklinn,50,90000\n", kind="text/csv")
            server.handle_error(None, None)
        self.assertNotIn("PRIVATE", self.assert_error(answer, 500, "INTERNAL")["text"])
        self.assertEqual((dict(answer[1])["Content-Security-Policy"], output.getvalue()), (ui.POLICY, ""))


class Json(Case):
    def test_only_the_exact_form(self):
        server = self.serve(demo=True)
        row = {"label": "a", "district": "Kesklinn", "area_m2": "50", "price_eur": "90000"}
        good = {"tunnus": "12345:001:0001", "price": "1", "includes_buildings": "no"}
        cases = [("/api/screen/rows", value) for value in (
            [], None, {}, {"rows": {}}, {"rows": [[]]}, {"rows": [{**row, "area_m2": 50}]}, {"rows": [{**row, "x": ""}]},
            {"rows": [{"label": "a"}]}, {"rows": [row], "x": 1}, {"rows": [{**row, "price_eur": "\udfff"}]})]
        cases += [("/api/land/check", value) for value in ({**good, "confirmed": True}, {**good, "price": 1}, {**good, "price": "\ud800"})]
        cases += [("/api/land/lookup", {**good, "confirmed": True, "x": ""}), ("/api/land/lookup", {"confirmed": True})]
        for path, value in cases:
            with self.subTest(path=path, value=value):
                self.assert_error(self.post(server, path, json.dumps(value).encode()), 422, "REQUEST_FORMAT")
        for body in (b"", b"\xff", b'{"rows": [], "rows": []}', b"[" * 100000, b'{"rows": ' + b"9" * 5000 + b"}", b"\xef\xbb\xbf{}"):
            with self.subTest(body=body[:20]):
                self.assert_error(self.post(server, "/api/screen/rows", body), 422, "REQUEST_FORMAT")

    def test_confirmed_must_be_true_itself(self):
        transport = mock.Mock()
        server = self.serve(land_transport=transport)
        for value in (1, "true", None, [True]):
            body = {"tunnus": "12345:001:0001", "price": "1", "includes_buildings": "no", "confirmed": value}
            self.assert_error(self.post(server, "/api/land/lookup", json.dumps(body).encode()), 422, "LAND_NOT_CONFIRMED")
        transport.assert_not_called()

    def test_land_refusals_keep_code_and_text(self):
        server = self.serve(demo=True)
        for change, code in (({"tunnus": "1"}, "TUNNUS_FORMAT"), ({"price": "0"}, "PRICE_FORMAT"), ({"includes_buildings": ""}, "BUILDINGS_FORMAT")):
            values = {"tunnus": "12345:001:0001", "price": "1", "includes_buildings": "no", **change}
            with self.assertRaises(InputError) as caught:
                land.check_input(**values)
            for path, more in (("/api/land/check", {}), ("/api/land/lookup", {"confirmed": True})):
                error = self.assert_error(self.post(server, path, json.dumps({**values, **more}).encode()), 422, code)
                self.assertEqual(f"{code}: {error['text']}", str(caught.exception))

    def test_blank_and_awkward_typed_rows_are_never_skipped(self):
        server = self.serve(demo=True)
        good = {"label": "a", "district": "Kesklinn", "area_m2": "50", "price_eur": "90000"}
        for bad in (dict.fromkeys(good, ""), {**good, "label": "a\r\nb"}, {**good, "label": "\0"}, {**good, "label": "x" * 200000}):
            error = self.assert_error(self.post(server, "/api/screen/rows", json.dumps({"rows": [good, bad, good]}).encode()), 422, "LISTINGS_ROW")
            self.assertEqual(error["row"], 3)

    def test_the_lock_is_free_again_after_a_refused_answer(self):
        server = self.serve(land_transport=ui_harness.refused_answer)
        body = json.dumps({"tunnus": "12345:001:0001", "price": "1", "includes_buildings": "no", "confirmed": True}).encode()
        for _ in range(2):
            self.assert_error(self.post(server, "/api/land/lookup", body), 502, "HTTP_STATUS")

    def test_check_names_the_destination_except_in_the_demo(self):
        body = json.dumps({"tunnus": "12345:001:0001", "price": "1", "includes_buildings": "no"}).encode()
        for options, destination in (({}, land.ENDPOINT), ({"demo": True}, None)):
            result = json.loads(self.post(self.serve(**options), "/api/land/check", body)[2])["result"]
            self.assertEqual(result["destination"], destination)


class ListingsFile(unittest.TestCase):
    def test_reading_a_file_equals_parsing_its_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "listings.csv"
            for raw in (b"\xef\xbb\xbflabel;district;area_m2;price_eur\r\na;Kesklinn;48,5;90000\r\n", b"", b"\xff",
                        b"x" * (screen.FILE_LIMIT + 1)):
                path.write_bytes(raw)
                outcomes = []
                for read, argument in ((screen.read_listings, path), (screen.parse_listings, raw)):
                    try:
                        outcomes.append(read(argument))
                    except InputError as error:
                        outcomes.append(str(error))
                self.assertEqual(outcomes[0], outcomes[1])


class Demo(Case):
    def test_bytes_come_from_the_formula(self):
        self.assertEqual({path.name: path.read_bytes() for path in demo_window.DEMO.iterdir()}, demo_window.files())

    def test_every_status_and_tier_and_the_documented_entries(self):
        loaded = window.load(demo_window.DEMO)
        self.assertIs(loaded.manifest["synthetic"], True)
        self.assertEqual({item.status for item in loaded.observations}, {"available", "suppressed", "no_transactions", "missing"})
        table = re.findall(r"^\| ([^|]+) \| (\w+) \| ([0-9,]+) \| ([0-9]+) \| ([^|]+) \|$", (ROOT / "docs" / "ui.md").read_text(encoding="utf-8"), re.M)
        self.assertEqual(len(table), 3)
        raw = "label;district;area_m2;price_eur\n" + "".join(";".join(row[:4]) + "\n" for row in table)
        tiers = {row["label"]: (row["tier"], row["status"], row["ratio"]) for row in screen.screen(loaded, screen.parse_listings(raw.encode()))["rows"]}
        self.assertEqual([tiers[row[0]] for row in table],
                         [("limited", "available", "0.900"), ("sparse", "available", None), ("withheld", "suppressed", None)])
        self.assertEqual({tier(item) for item in loaded.observations}, {"withheld", "sparse", "limited", "descriptive"})


class Start(Case):
    def spawn(self, *arguments):
        process = subprocess.Popen(offline.child(*arguments), stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        def stop():
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=10)

        self.addCleanup(stop)
        return process

    def refused(self, *arguments):
        out, err = (process := self.spawn(*arguments)).communicate(timeout=30)
        self.assertEqual((out, err.count(b"\n")), (b"", 1), err)
        return process.returncode, err.decode().split(": ")[1], err.decode()

    @unittest.skipIf(sys.platform == "win32", "Windows cannot send Ctrl+C to one child process")
    def test_ctrl_c_ends_with_zero_and_the_start_line_only(self):
        with tempfile.TemporaryDirectory() as directory:
            shutil.copytree(demo_window.DEMO, Path(directory) / "copy")
            process = self.spawn("--snapshot", str(Path(directory) / "copy"), "--quarterly", str(EXAMPLE))
            line = process.stdout.readline().decode()
            port = int(START.fullmatch(line)[1])
            with contextlib.closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as connection:
                connection.request("GET", "/quarterly")
                self.assertEqual(connection.getresponse().read(), page.render(snapshot.load(EXAMPLE)).encode())
            process.send_signal(signal.SIGINT)
            out, err = process.communicate(timeout=10)
            self.assertEqual((process.returncode, out, err), (0, b"", b""))

    def test_a_port_in_use(self):
        with socket.create_server(("127.0.0.1", 0)) as other:
            self.assertEqual(self.refused("--demo", "--port", str(other.getsockname()[1]))[:2], (3, "PORT_UNAVAILABLE"))

    def test_refusals_repeat_nothing(self):
        for arguments, expected in (
                (("--port", "PRIVATE"), (2, "PORT_FORMAT")), (("--port", "\u0661\u0662\u0663\u0664"), (2, "PORT_FORMAT")),
                (("--demo", "--port", "-8080"), (2, "PORT_FORMAT")), (("PRIVATE",), (2, "USAGE")), (("--help", "--demo"), (2, "USAGE")),
                (("--port", "1", "--port", "2"), (2, "USAGE")), (("--port",), (2, "USAGE")),
                (("--quarterly", "PRIVATE"), (3, "QUARTERLY_INVALID")), (("--snapshot", str(EXAMPLE)), (3, "SNAPSHOT_INVALID")),
                (("--quarterly", str(demo_window.DEMO)), (3, "QUARTERLY_INVALID"))):
            with self.subTest(arguments=arguments):
                code, name, text = self.refused(*arguments)
                self.assertEqual((code, name), expected)
                self.assertNotIn("PRIVATE", text)

    def test_data_is_checked_before_the_port_is_opened(self):
        with mock.patch.object(ui, "_Server") as server, mock.patch.object(land, "_write"):
            self.assertEqual(ui.main(["--quarterly", str(ROOT / "docs")]), 3)
        server.assert_not_called()

    def test_help(self):
        result = subprocess.run(offline.child("--help"), capture_output=True, timeout=30)
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        self.assertIn(b"--quarterly DIR", result.stdout)


class StaticFiles(unittest.TestCase):
    def test_nothing_forbidden(self):
        words = ("undervalued", "underpriced", "overpriced", "bargain", "good deal", "fair value", "market value")
        calls = ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "localStorage",
                 "sessionStorage", "indexedDB", "cookie", "serviceWorker", "http://", "https://", "@import", "toFixed", "Math.round", ".sort(")
        for name in STATIC:
            text = (WEB / name).read_text(encoding="utf-8")
            for part in (*words, *calls):
                with self.subTest(name=name, part=part):
                    self.assertNotIn(part.lower(), text.lower())

    def test_page_has_no_inline_code_and_loads_only_the_fixed_files(self):
        text = (WEB / "ui.html").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"<style|\sstyle=|\son[a-z]+=|<script(?! src=)|javascript:", text))
        loaded = re.findall(r'(?:src|href)="([^"#]+)"', text)
        self.assertEqual({item.partition(",")[0] for item in loaded}, {"data:image/png;base64", "/ui.css", "/ui_logic.js", "/ui.js", "/quarterly"})

    def test_the_browser_restores_no_input(self):
        """After Back a browser puts old answers into a new page, where they do not fit what is shown."""
        fields = re.findall(r"<(?:input|select|textarea)[^>]*>", (WEB / "ui.html").read_text(encoding="utf-8"))
        self.assertEqual((len(fields), [field for field in fields if 'autocomplete="off"' not in field]), (7, []))

    def test_no_focus_is_hidden(self):
        text = (WEB / "ui.css").read_text(encoding="utf-8")
        self.assertIn(":focus-visible { outline: 3px solid var(--accent); outline-offset: 2px; }", text)
        hidden = re.findall(r"^(.+?) \{[^}]*outline(?:-style|-width|-color)?: *(?:none|0|transparent)", text, re.M)
        self.assertEqual(hidden, [".options input"])  # its label shows the ring instead
        self.assertIn(".options label:has(:focus-visible) { outline: 3px solid var(--accent);", text)

    def test_colours_are_those_of_the_quarterly_page(self):
        def variables(name):
            return re.findall(r"--[a-z-]+: #[0-9a-f]{6};", (WEB / name).read_text(encoding="utf-8"))

        self.assertEqual(variables("ui.css"), variables("page.css"))

    def test_page_logic_in_node(self):
        node = shutil.which("node")
        if node is None and not os.environ.get("CI"):
            self.skipTest("Node is not installed")
        self.assertIsNotNone(node, "CI needs Node")
        result = subprocess.run([node, "--test", str(ROOT / "tests" / "ui.test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
