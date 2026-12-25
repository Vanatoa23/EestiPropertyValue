"""Fetch one twelve-month window from the official source with a single request and store it as a snapshot."""

import errno
import os
import shutil
import sys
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
_AT_FDCWD, _RENAME_NOREPLACE = -100, 1  # Linux: relative to the current directory; never replace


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

    The URL is exactly ENDPOINT, alone or followed by a question mark and a query. Everything else is refused before a
    connection is made. That includes a fragment, even an empty one, which would otherwise be dropped without notice.
    Header names are lowercase. The body stops at max_bytes and stays empty unless the status is 200. There is no
    redirect, retry, proxy, cookie or credential. The timeout limits each socket operation; the total time is
    checked against it after the headers and after every part of the body.
    """
    import http.client
    import ssl

    if (url != ENDPOINT and not url.startswith(f"{ENDPOINT}?")) or "#" in url:
        raise DataError("NETWORK: only the official address may be requested.")
    parts = urlsplit(url)
    target = parts.path if url == ENDPOINT else f"{parts.path}?{parts.query}"
    with _network_problems():
        started = time.monotonic()

        def check_time():
            if time.monotonic() - started > timeout:
                raise TimeoutError

        connection = http.client.HTTPSConnection(parts.hostname, 443, timeout=timeout, context=ssl.create_default_context())
        try:
            connection.request("GET", target, headers=headers)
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


def _exclusive_rename():
    """Return the function that renames a directory in one step and fails if anything already has the new name.

    A plain rename is no substitute outside Windows: POSIX lets it replace an empty directory, and a check before it
    leaves a gap. A system without a suitable operation is refused, so this is called before the request.
    """
    if sys.platform == "win32":
        return os.rename  # Windows refuses every existing name, links included
    if sys.platform == "linux":
        import ctypes

        try:
            renameat2 = ctypes.CDLL(None, use_errno=True).renameat2
        except (OSError, AttributeError):
            pass  # the C library is too old
        else:
            renameat2.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
            renameat2.restype = ctypes.c_int

            def rename(source, target):
                names = os.fsencode(source), os.fsencode(target)
                if any(b"\0" in name for name in names):
                    raise OSError(errno.EINVAL, "null byte in a name")  # C would silently use the part before it
                if renameat2(_AT_FDCWD, names[0], _AT_FDCWD, names[1], _RENAME_NOREPLACE) != 0:
                    raise OSError(ctypes.get_errno(), "renameat2 failed")

            return rename
    raise DataError("WRITE_FAILED: this system cannot store a snapshot without the risk of replacing something.")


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


def _store(target: Path, files, rename) -> window.Window:
    """Write the files next to the target, validate them there and give the directory its final name."""
    staging = None
    try:
        staging = Path(tempfile.mkdtemp(prefix=".epv-fetch-", dir=target.parent))
        for name, raw in files.items():
            (staging / name).write_bytes(raw)
        snapshot = window.load(staging)
        _check_target(target)  # again, because the request took time; gives the clearer refusal
        rename(staging, target)  # decides alone whether the name is still free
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
    rename = _exclusive_rename()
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
    }, rename)


def _stamp(moment) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
