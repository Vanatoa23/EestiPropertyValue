"""Snapshots of one twelve-month window: what may be asked for, how it is stored and how it is checked."""

import calendar
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from .contracts import MINIMUM_PUBLISHED_COUNT, STATUSES, Band, DataError, InputError
from .snapshot import _ISO_RE, _MANIFEST_KEYS, _RESPONSE_KEYS, _SHA256_RE, ATTRIBUTION
from .source import ENDPOINT, no_duplicate_keys, parse_window_response, require_prices, requests_plan

SCHEMA = 2
ADAPTER_VERSION = "2"
EARLIEST_END, LATEST_END = "2018-12", "2026-12"
MANIFEST_FILE, RESPONSE_FILE = "manifest.json", "response-1.json"
MANIFEST_LIMIT = 64 * 1024
RESPONSE_LIMIT = 1024 * 1024

_MONTH_RE = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")
_WINDOW_KEYS = _MANIFEST_KEYS | {"window_from", "window_to"}


@dataclass(frozen=True)
class WindowObservation:
    """The statistics of one district and size band over the whole window. It belongs to no quarter."""

    district: str
    band: Band
    status: str
    count: int | None
    median: Decimal | None
    mean: Decimal | None
    sd: Decimal | None

    def __post_init__(self):
        if self.status not in STATUSES:
            raise DataError("unknown status")
        prices = (self.median, self.mean, self.sd)
        if self.status != "available":
            if any(price is not None for price in prices):
                raise DataError("median, mean and sd are present only for available observations")
        elif None in prices or self.count is None or self.count < MINIMUM_PUBLISHED_COUNT:
            raise DataError("a price may only be shown for five or more transactions")


@dataclass(frozen=True)
class Window:
    """A validated window snapshot in memory."""

    manifest: dict
    observations: tuple
    sha256: str

    def get(self, district, band) -> WindowObservation:
        """Return the observation for one district and band."""
        return next(item for item in self.observations if (item.district, item.band) == (district, band))


def check_end(text: str) -> str:
    """Return the last month of a window, or refuse it."""
    if _MONTH_RE.fullmatch(text) is None:
        raise InputError("END_FORMAT: the last month must have the form YYYY-MM, for example 2026-11.")
    if text < EARLIEST_END:
        raise InputError(f"END_RANGE: the earliest last month is {EARLIEST_END}.")
    if text > LATEST_END:
        raise InputError(f"END_RESERVED: the latest last month is {LATEST_END}; later data is reserved for evaluation.")
    return text


def last_day(end: str) -> date:
    """Return the last calendar day of a month given as YYYY-MM."""
    year, month = int(end[:4]), int(end[5:])
    return date(year, month, calendar.monthrange(year, month)[1])


def first_month(end: str) -> str:
    """Return the first of the twelve months that end with this month."""
    year, month = int(end[:4]), int(end[5:])
    return f"{year}-01" if month == 12 else f"{year - 1}-{month + 1:02d}"


def request_params(end: str) -> dict:
    """Return the query for one window, with the keys, order and fixed values of the existing plan."""
    start = first_month(end)
    return {
        **requests_plan()[0],
        "aastast": start[:4], "kuust": str(int(start[5:])),
        "aastani": end[:4], "kuuni": str(int(end[5:])),
        "perioodid": "",
    }


def build_manifest(end: str, response: bytes, extracted_from: str, extracted_to: str) -> bytes:
    """Return the manifest file for official data from one query."""
    manifest = {
        "schema": SCHEMA,
        "synthetic": False,
        "source": ENDPOINT,
        "attribution": ATTRIBUTION,
        "adapter_version": ADAPTER_VERSION,
        "window_from": first_month(end),
        "window_to": end,
        "extracted_from_utc": extracted_from,
        "extracted_to_utc": extracted_to,
        "responses": [{"file": RESPONSE_FILE, "sha256": hashlib.sha256(response).hexdigest(),
                       "params": request_params(end)}],
    }
    return (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def parse(raw: bytes) -> tuple:
    """Return the 40 observations of one response."""
    observations = tuple(WindowObservation(*values) for values in parse_window_response(raw))
    require_prices(observations)
    return observations


def _read(path: Path, limit: int) -> bytes:
    with path.open("rb") as file:
        raw = file.read(limit + 1)
    if len(raw) > limit:
        raise DataError(f"{path.name} is larger than {limit} bytes")
    return raw


def _json_object(raw: bytes) -> dict:
    """Return the one JSON object of a manifest."""
    try:
        manifest = json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicate_keys)
    except DataError:
        raise
    except (ValueError, RecursionError):
        raise DataError(f"{MANIFEST_FILE} is not valid UTF-8 JSON") from None
    if not isinstance(manifest, dict):
        raise DataError(f"{MANIFEST_FILE} must hold one JSON object")
    return manifest


def _parse_manifest(raw: bytes) -> dict:
    manifest = _json_object(raw)
    if type(manifest.get("schema")) is not int or manifest["schema"] != SCHEMA:
        raise DataError(f"schema must be the integer {SCHEMA}, a snapshot of one window")
    if set(manifest) != _WINDOW_KEYS:
        raise DataError(f"{MANIFEST_FILE} must have exactly the contract keys")
    if not isinstance(manifest["synthetic"], bool):
        raise DataError("synthetic must be a JSON boolean")
    for key, expected in (("source", ENDPOINT), ("attribution", ATTRIBUTION), ("adapter_version", ADAPTER_VERSION)):
        if manifest[key] != expected:
            raise DataError(f"{key} must be {expected!r}")
    _check_times(manifest)
    responses = manifest["responses"]
    if not isinstance(responses, list) or len(responses) != 1:
        raise DataError("responses must be a list of exactly one entry")
    entry = responses[0]
    if not isinstance(entry, dict) or set(entry) != _RESPONSE_KEYS:
        raise DataError("the response entry must have exactly file, sha256 and params")
    if entry["file"] != RESPONSE_FILE:
        raise DataError(f"the response must be stored as {RESPONSE_FILE}")
    if not isinstance(entry["sha256"], str) or _SHA256_RE.fullmatch(entry["sha256"]) is None:
        raise DataError("sha256 must be 64 lowercase hex characters")
    if entry["params"] != request_params(manifest["window_to"]):
        raise DataError("params do not match the query for this window")
    return manifest


def _check_times(manifest) -> None:
    """Check the window, the extraction times and, for official data, that the window was over."""
    end = manifest["window_to"]
    if not isinstance(end, str) or _MONTH_RE.fullmatch(end) is None or not EARLIEST_END <= end <= LATEST_END:
        raise DataError(f"window_to must be a month from {EARLIEST_END} to {LATEST_END}")
    if manifest["window_from"] != first_month(end):
        raise DataError("window_from must be the first of the twelve months that end with window_to")
    moments = []
    for key in ("extracted_from_utc", "extracted_to_utc"):
        value = manifest[key]
        if not isinstance(value, str) or _ISO_RE.fullmatch(value) is None:
            raise DataError(f"{key} must be an ISO timestamp ending in Z")
        try:
            moments.append(datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ"))
        except ValueError:
            raise DataError(f"{key} is not a real timestamp") from None
    if moments[0] > moments[1]:
        raise DataError("the extraction ends before it starts")
    if not manifest["synthetic"] and moments[0].date() <= last_day(end):
        raise DataError("the manifest says official data was extracted before the window was over")


def _load(directory: Path) -> Window:
    raw = _read(directory / MANIFEST_FILE, MANIFEST_LIMIT)
    manifest = _parse_manifest(raw)
    response = _read(directory / RESPONSE_FILE, RESPONSE_LIMIT)
    if hashlib.sha256(response).hexdigest() != manifest["responses"][0]["sha256"]:
        raise DataError(f"sha256 mismatch for {RESPONSE_FILE}")
    return Window(manifest, parse(response), hashlib.sha256(raw).hexdigest())


def load(directory) -> Window:
    """Validate a window snapshot completely and return it."""
    try:
        return _load(Path(directory))
    except DataError as error:
        raise DataError(f"SNAPSHOT_INVALID: {error}") from error
    except (OSError, ValueError) as error:  # ValueError: a path that no file can have
        raise DataError("SNAPSHOT_INVALID: a file of the snapshot cannot be read.") from error
