"""Local app: a server on this computer that shows the results of `screen` and `land` in a browser.

It computes nothing of its own. Its only outgoing connection is `land.lookup`, after the user has confirmed it.
"""

import argparse
import contextlib
import csv
import hmac
import io
import json
import os
import re
import secrets
import socket
import socketserver
import sys
import threading
import time
from collections import Counter
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from . import land, page, screen, snapshot
from . import window as window_snapshot
from .benchmark import tier
from .contracts import DISTRICTS, DataError, InputError
from .source import no_duplicate_keys

HOST = "127.0.0.1"
TIMEOUT = 10  # seconds for one socket operation
DRAIN_SECONDS = 10
ROWS_LIMIT = 1024 * 1024
LAND_LIMIT = 1024
LAND_KEYS = ("tunnus", "price", "includes_buildings")
COVERAGE = ("with_ratio", "median_only", "masked", "no_sales", "missing")
WITHHELD = {"suppressed": "masked", "no_transactions": "no_sales", "missing": "missing"}

HTML, CSS, SCRIPT, JSON, CSV = (
    "text/html; charset=utf-8", "text/css; charset=utf-8", "text/javascript; charset=utf-8", "application/json", "text/csv",
)
FILES = {"/": ("ui.html", HTML), "/ui.css": ("ui.css", CSS), "/ui.js": ("ui.js", SCRIPT), "/ui_logic.js": ("ui_logic.js", SCRIPT)}
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src data:; "
          "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
# The quarterly page carries its own policy with hashes; a second full policy would block its script.
QUARTERLY_POLICY = "frame-ancestors 'none'"
HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Connection": "close",
}

_PACKAGE = Path(__file__).parent
_LENGTH_RE = re.compile(r"[0-9]+")
_PORT_RE = re.compile(r"[1-9][0-9]{3,4}")
_ROW_RE = re.compile(r"row ([0-9]+): (.*)", re.DOTALL)


class _Refusal(Exception):
    """An answer other than success. The text repeats nothing from the request."""

    def __init__(self, status, code, text, row=None):
        super().__init__(code)
        self.status, self.code, self.text, self.row = status, code, text, row


def _refusal(status, error):
    """Return the refusal for an existing message of the form CODE: text."""
    code, _, text = str(error).partition(": ")
    row = None
    if code == "LISTINGS_ROW" and (match := _ROW_RE.fullmatch(text)):
        row, text = int(match[1]), match[2]
    return _Refusal(status, code, text, row)


def _request_format():
    return _Refusal(422, "REQUEST_FORMAT", "the request does not have the expected form.")


def _forbidden_host():
    return _Refusal(403, "FORBIDDEN_HOST", "the request does not name the address of this app.")


def _coverage(window):
    """Count the 40 groups by what the app can show for them."""
    def kind(item):
        if item.status != "available":
            return WITHHELD[item.status]
        return "with_ratio" if tier(item) in screen.RATIO_TIERS else "median_only"

    counts = Counter(map(kind, window.observations))
    return {name: counts[name] for name in COVERAGE}


def _demo_answer(tunnus):
    """Return a transport that answers every lookup with an invented parcel, from memory."""
    properties = {
        "tunnus": tunnus, "maks_hind": 45000, "pindala": 1500,
        "siht1": "Invented residential use", "so_prts1": 70, "siht2": "Invented garden use", "so_prts2": 30,
    }
    feature = {"type": "Feature", "geometry": None, "properties": properties}
    body = json.dumps({"type": "FeatureCollection", "features": [feature]}).encode()
    return lambda url, headers, timeout, max_bytes: (200, {}, body)


class _App:
    """The data of one start and the answers to accepted requests."""

    def __init__(self, window, demo, quarterly, land_transport, now):
        self.token = secrets.token_urlsafe(32)
        self.demo = demo
        self.window = window_snapshot.load(_PACKAGE / "demo") if demo else window
        self.transport, self.now = land_transport, now
        self.land_free = threading.Lock()
        self.files = {path: (kind, (_PACKAGE / "web" / name).read_bytes(), POLICY) for path, (name, kind) in FILES.items()}
        if quarterly is not None:
            self.files["/quarterly"] = HTML, quarterly.encode(), QUARTERLY_POLICY
        self.files["/api/state"] = JSON, _json(self._state(quarterly is not None)), POLICY
        self.posts = {  # path: content type, limit in bytes, action
            "/api/screen/file": (CSV, screen.FILE_LIMIT, self.screen_file),
            "/api/screen/rows": (JSON, ROWS_LIMIT, self.screen_rows),
            "/api/land/check": (JSON, LAND_LIMIT, self.land_check),
            "/api/land/lookup": (JSON, LAND_LIMIT, self.land_lookup),
        }

    def _state(self, quarterly):
        summary = None
        if self.window is not None:
            summary = screen.screen(self.window, [])
            del summary["rows"]
            summary["coverage"] = _coverage(self.window)
        return {
            "token": self.token,
            "mode": "demo" if self.demo else "none" if self.window is None else "snapshot",
            "quarterly": quarterly,
            "districts": list(DISTRICTS.values()),
            "snapshot": summary,
        }

    def screen_file(self, raw):
        if self.window is None:
            raise _Refusal(409, "NO_SNAPSHOT", "the app was started without a snapshot.")
        return screen.screen(self.window, screen.parse_listings(raw))

    def screen_rows(self, raw):
        """Write the typed rows as a listings file, so that one set of rules applies to both."""
        rows = _object(raw, ("rows",))["rows"]
        if not isinstance(rows, list):
            raise _request_format()
        text = io.StringIO()
        text.write(",".join(screen.FIELDS) + "\n")
        writer = csv.writer(text, quoting=csv.QUOTE_ALL, lineterminator="\n")
        for row in rows:
            _check_texts(row, screen.FIELDS)
            writer.writerow([row[name] for name in screen.FIELDS])
        return self.screen_file(text.getvalue().encode())

    def land_check(self, raw):
        values = _object(raw, LAND_KEYS)
        _check_texts(values, LAND_KEYS)
        land.check_input(*(values[name] for name in LAND_KEYS))
        return {"tunnus": values["tunnus"], "destination": None if self.demo else land.ENDPOINT, "demo": self.demo}

    def land_lookup(self, raw):
        values = _object(raw, LAND_KEYS, optional="confirmed")
        confirmed = values.pop("confirmed", None)
        _check_texts(values, LAND_KEYS)
        if confirmed is not True:
            raise _Refusal(422, "LAND_NOT_CONFIRMED", "the identifier is sent only after a confirmation.")
        arguments = [values[name] for name in LAND_KEYS]
        land.check_input(*arguments)
        if not self.land_free.acquire(blocking=False):
            raise _Refusal(409, "LAND_BUSY", "another lookup is still running. Wait for its answer.")
        try:
            transport = _demo_answer(values["tunnus"]) if self.demo else self.transport
            return {"land": land.lookup(*arguments, transport=transport, now=self.now), "demo": self.demo}
        finally:
            self.land_free.release()


def _json(value):
    return json.dumps(value, ensure_ascii=False).encode()


def _object(raw, keys, optional=None):
    """Return a JSON object with exactly these keys, or with the optional one as well."""
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicate_keys)
    except (ValueError, RecursionError):
        raise _request_format() from None
    if not isinstance(value, dict) or set(value) - {optional} != set(keys):
        raise _request_format()
    return value


def _check_texts(value, keys):
    """Require an object with exactly these keys and texts that can be written as UTF-8."""
    if not isinstance(value, dict) or set(value) != set(keys):
        raise _request_format()
    for text in value.values():
        if not isinstance(text, str):
            raise _request_format()
        try:
            text.encode("utf-8")
        except UnicodeEncodeError:
            raise _request_format() from None


class _Handler(BaseHTTPRequestHandler):
    """One request per connection. Nothing about it is logged."""

    timeout = TIMEOUT

    def handle(self):
        with contextlib.suppress(OSError):  # the browser has gone or is too slow
            self.command = None
            self.raw_requestline = self.rfile.readline(65537)
            if len(self.raw_requestline) > 65536:
                self.send_error(414)
            elif self.raw_requestline and not (words := self.raw_requestline.decode("latin-1").split()):
                self.send_error(400)  # the base class would close a blank line without an answer
            elif self.raw_requestline and len(words) == 2 and words[0] == "GET":
                # Older Python versions wait for headers on a versionless GET.
                self.command, self.request_version = "GET", "HTTP/0.9"
                self._answer()
            elif self.raw_requestline and self.parse_request():  # parse_request answers through send_error itself
                self._answer()
            self._drain()

    def _answer(self):
        try:
            kind, body, policy = self._result()
            status, extra = 200, {}
        except _Refusal as refusal:
            status, kind, policy = refusal.status, JSON, POLICY
            body = _json({"error": {"code": refusal.code, "row": refusal.row, "text": refusal.text}})
            extra = {"Allow": self._allowed()} if status == 405 else {}
        self._send(status, kind, body, policy, extra)

    def _result(self):
        try:
            return self._accepted()
        except _Refusal:
            raise
        except InputError as error:
            raise _refusal(422, error) from None
        except DataError as error:
            raise _refusal(502, error) from None
        except Exception:
            raise _Refusal(500, "INTERNAL", "the app could not handle this request.") from None

    def _accepted(self):
        """Check the request in the order of the contract and return content type, body and policy."""
        app, origin = self.server.app, self.server.origin
        if self.request_version == "HTTP/0.9":  # has no headers, so it cannot name the address
            raise _forbidden_host()
        if self.headers.get_all("Host") != [origin.removeprefix("http://")]:
            raise _forbidden_host()
        path = self._target()
        if path not in app.files and path not in app.posts:
            raise _Refusal(404, "NOT_FOUND", "there is nothing at this address.")
        if self.command != self._allowed():
            raise _Refusal(405, "METHOD_NOT_ALLOWED", "this address does not support the method.")
        if path in app.files:
            return app.files[path]
        if self.headers.get_all("Origin") != [origin]:
            raise _Refusal(403, "FORBIDDEN_ORIGIN", "the request does not come from the page of this app.")
        tokens = self.headers.get_all("X-Session-Token", [])
        if len(tokens) != 1 or not hmac.compare_digest(tokens[0].encode(), app.token.encode()):
            raise _Refusal(403, "FORBIDDEN_TOKEN", "the page belongs to an earlier start of the app. Reload this page.")
        kind, limit, action = app.posts[path]
        if self.headers.get_all("Content-Type") != [kind]:
            raise _Refusal(415, "CONTENT_TYPE", f"the content type must be {kind}.")
        return JSON, _json({"result": action(self._body(limit))}), POLICY

    def _target(self):
        """Return the address as sent; the base class shortens several slashes at the start."""
        return self.requestline.split()[1]

    def _allowed(self):
        return "GET" if self._target() in self.server.app.files else "POST"

    def _body(self, limit):
        lengths = self.headers.get_all("Content-Length", [])
        if "Transfer-Encoding" in self.headers or len(lengths) != 1 or _LENGTH_RE.fullmatch(lengths[0]) is None:
            raise _Refusal(411, "LENGTH_REQUIRED", "the request must state its length once.")
        digits = lengths[0].lstrip("0") or "0"
        if len(digits) > len(str(limit)) or int(digits) > limit:
            raise _Refusal(413, "BODY_TOO_LARGE", f"the content is larger than {limit} bytes.")
        try:
            body = self.rfile.read(int(digits))
        except OSError:  # nothing arrived for the length of the timeout
            body = b""
        if len(body) < int(digits):
            raise _Refusal(400, "BODY_INCOMPLETE", "the request ended before its stated length.")
        return body

    def _send(self, status, kind, body, policy, extra=None):
        fields = {"Content-Type": kind, "Content-Length": len(body), **HEADERS, "Content-Security-Policy": policy, **(extra or {})}
        head = f"HTTP/1.1 {status} {HTTPStatus(status).phrase}\r\n"
        head += "".join(f"{name}: {value}\r\n" for name, value in fields.items()) + "\r\n"
        self.wfile.write(head.encode("ascii") + (b"" if self.command == "HEAD" else body))

    def _drain(self):
        """Discard what the browser still sends. Closing with unread data can destroy the answer on its way."""
        self.connection.shutdown(socket.SHUT_WR)
        end = time.monotonic() + DRAIN_SECONDS
        while time.monotonic() < end and self.connection.recv(65536):
            pass

    def send_error(self, code, message=None, explain=None):
        """Answer a request that the base class cannot parse. Its own message would repeat the request."""
        error = {"code": "BAD_REQUEST", "row": None, "text": "the request is not usable."}
        self._send(int(code) if code < 500 else 400, JSON, _json({"error": error}), POLICY)

    def log_message(self, *arguments):
        pass


class _Server(socketserver.ThreadingTCPServer):
    """A server on the literal loopback address. `http.server.HTTPServer` would look up a name for it."""

    allow_reuse_address = os.name != "nt"  # on Windows this would let two programs share the port
    daemon_threads = True
    request_queue_size = 64  # the default of 5 makes a burst of connections wait

    def __init__(self, port, app):
        self.app = app
        super().__init__((HOST, port), _Handler)
        self.origin = f"http://{HOST}:{self.server_address[1]}"
        self.token = app.token

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, client_address):
        pass  # the base class prints a traceback


def make_server(*, window=None, demo=False, quarterly=None, land_transport=None, now=None, port=0):
    """Return a bound server that is not serving yet. `quarterly` is the text of the quarterly page."""
    if demo and (window is not None or land_transport is not None):
        raise ValueError("demo mode has its own snapshot and its own land answers")
    return _Server(port, _App(window, demo, quarterly, land_transport, now))


class _GivenOnce(argparse.Action):
    """Store the value as usual, but refuse the option when it is given twice."""

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest) != self.default:
            parser.error("given twice")
        setattr(namespace, self.dest, self.const if self.nargs == 0 else values)


class _Parser(argparse.ArgumentParser):
    """Report bad arguments as one line that repeats none of them."""

    def error(self, message):
        raise InputError("USAGE: give --snapshot DIR or --demo or neither, and --quarterly DIR and --port N at most once "
                         "each. Run with --help alone to see the options.")


def _parser():
    parser = _Parser(prog="python -m eesti_property_value.ui", add_help=False, allow_abbrev=False,
                     description="Open the local app: your own asking prices next to published medians, and the assessed "
                                 "land value of one parcel. It runs on this computer only, until Ctrl+C.")
    data = parser.add_mutually_exclusive_group()
    data.add_argument("--snapshot", metavar="DIR", action=_GivenOnce, help="window snapshot made by fetch")
    data.add_argument("--demo", action=_GivenOnce, nargs=0, const=True, default=False,
                      help="invented data only, without any request")
    parser.add_argument("--quarterly", metavar="DIR", action=_GivenOnce, help="quarterly snapshot, adds the quarterly page")
    parser.add_argument("--port", metavar="N", action=_GivenOnce, help="1024 to 65535; without it a free port is used")
    return parser


def _port(text):
    if text is None:
        return 0
    if _PORT_RE.fullmatch(text) is None or not 1024 <= int(text) <= 65535:
        raise InputError("PORT_FORMAT: the port must be a number from 1024 to 65535, digits only.")
    return int(text)


def _quarterly_page(directory):
    try:
        return page.render(snapshot.load(directory))
    except (OSError, ValueError):  # DataError is a ValueError; its text can repeat the path or the content
        raise DataError("QUARTERLY_INVALID: the quarterly snapshot is missing, damaged or not in the expected form. The "
                        "command validate says why.") from None


def _prepare(argv):
    """Check the options and the data and return the bound server."""
    arguments = _parser().parse_args(argv)
    port = _port(arguments.port)
    window = None if arguments.snapshot is None else window_snapshot.load(arguments.snapshot)
    quarterly = None if arguments.quarterly is None else _quarterly_page(arguments.quarterly)
    app = _App(window, arguments.demo, quarterly, None, None)
    try:
        return _Server(port, app)
    except OSError:
        raise DataError("PORT_UNAVAILABLE: the port cannot be opened. Another program may be using it.") from None


def _print(text):
    try:
        land._write(sys.stdout, text)
    except OSError:
        raise DataError("OUTPUT: the output could not be written.") from None


def _run(argv):
    if argv == ["--help"]:
        _print(_parser().format_help().rstrip())
        return
    with _prepare(argv) as server:
        _print(f"Open {server.origin}/ - press Ctrl+C to stop.")
        server.serve_forever()


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    try:
        _run(argv)
    except KeyboardInterrupt:
        return 0
    except InputError as error:
        code, problem = 2, f"Input problem: {error}"
    except DataError as error:
        code, problem = 3, f"Data problem: {error}"
    else:
        return 0
    with contextlib.suppress(OSError):  # the exit code must survive when nobody can read the message
        land._write(sys.stderr, problem)
    return code


if __name__ == "__main__":
    sys.exit(main())
