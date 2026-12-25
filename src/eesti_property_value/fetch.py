"""Fetch one twelve-month window from the official source with a single request and store it as a snapshot."""

import os
import shutil
import tempfile
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from . import window
from .contracts import DataError, InputError
from .source import ENDPOINT

TIMEOUT = 30
HEADERS = {
    "Accept": "application/json",
    "Accept-Encoding": "identity",
    "User-Agent": "statistics-snapshot/1",
}
_CHUNK = 64 * 1024


@contextmanager
def _network_problems():
    """Turn every failure of a connection into a coded refusal that repeats nothing from the source."""
    from http.client import HTTPException  # network modules are loaded only when a request is made

    try:
        yield
    except TimeoutError as error:
        raise DataError(f"TIMEOUT: the source did not answer completely within {TIMEOUT} seconds.") from error
    except (OSError, HTTPException) as error:
        raise DataError("NETWORK: the connection to the source failed.") from error


def https_get(url, headers, timeout, max_bytes):
    """Send one GET request to the official address and return (status, headers, body).

    Header names are lowercase. The body stops at max_bytes and stays empty unless the status is 200. There is no
    redirect, retry, proxy, cookie or credential. The timeout limits each socket operation; the total time is
    checked against it after the headers and after every part of the body.
    """
    import http.client
    import ssl

    if not url.startswith(f"{ENDPOINT}?"):
        raise DataError("NETWORK: only the official address may be requested.")
    parts = urlsplit(url)
    with _network_problems():
        started = time.monotonic()

        def check_time():
            if time.monotonic() - started > timeout:
                raise TimeoutError

        connection = http.client.HTTPSConnection(parts.hostname, 443, timeout=timeout, context=ssl.create_default_context())
        try:
            connection.request("GET", f"{parts.path}?{parts.query}", headers=headers)
            response = connection.getresponse()
            check_time()
            received = {}
            for name, value in response.getheaders():
                name = name.lower()
                received[name] = f"{received[name]}, {value}" if name in received else value
            body = b""
            while response.status == 200 and len(body) < max_bytes:
                # read1 returns after one socket operation, so a slow source cannot avoid the check of the total time.
                part = response.read1(min(_CHUNK, max_bytes - len(body)))
                check_time()
                if not part:
                    # http.client does not report a body that is shorter than announced.
                    if response.length:
                        raise ConnectionError("the body is incomplete")
                    break
                body += part
            return response.status, received, body[:max_bytes]
        finally:
            connection.close()


def _clock():
    return datetime.now(UTC)


def _check_target(target: Path) -> None:
    if os.path.lexists(target):
        raise InputError("OUT_EXISTS: the output directory must not exist yet.")
    if not os.path.isdir(target.parent):
        raise InputError("OUT_PARENT: the directory above the output directory does not exist.")


def _request(end, transport) -> bytes:
    """Return the accepted body of the one request for this window."""
    url = f"{ENDPOINT}?{urlencode(window.request_params(end))}"
    with _network_problems():
        status, headers, body = transport(url, dict(HEADERS), TIMEOUT, window.RESPONSE_LIMIT + 1)
    if status != 200:
        raise DataError("HTTP_STATUS: the source did not answer with status 200.")
    if headers.get("content-encoding", "").strip().lower() not in ("", "identity"):
        raise DataError("ENCODING: the source sent a compressed answer that was not requested.")
    if len(body) > window.RESPONSE_LIMIT:
        raise DataError(f"TOO_LARGE: the answer is larger than {window.RESPONSE_LIMIT} bytes.")
    return body


def _store(target: Path, files) -> window.Window:
    """Write the files next to the target, validate them there and rename the directory into place."""
    staging = None
    try:
        staging = Path(tempfile.mkdtemp(prefix=".epv-fetch-", dir=target.parent))
        for name, raw in files.items():
            (staging / name).write_bytes(raw)
        snapshot = window.load(staging)
        _check_target(target)  # again, because the request took time
        os.rename(staging, target)
        staging = None
        return snapshot
    except OSError as error:
        raise DataError("WRITE_FAILED: the snapshot could not be stored.") from error
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)


def fetch(end, out, *, transport=None, now=None) -> window.Window:
    """Fetch the twelve months that end with this month into a new directory and return the stored snapshot."""
    transport = https_get if transport is None else transport
    now = _clock if now is None else now
    window.check_end(end)
    if now().astimezone(UTC).date() <= window.last_day(end):
        raise InputError("END_UNFINISHED: the last month is not over yet in UTC.")
    target = Path(out)
    _check_target(target)
    started = _stamp(now())
    body = _request(end, transport)
    finished = _stamp(now())
    try:
        window.parse(body)
    except DataError as error:
        raise DataError(f"RESPONSE_INVALID: {error}") from error
    return _store(target, {
        window.MANIFEST_FILE: window.build_manifest(end, body, started, finished),
        window.RESPONSE_FILE: body,
    })


def _stamp(moment) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
