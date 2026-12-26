"""Statistics of whole municipalities: the code list of one county, its snapshot and the comparison with asking prices.

Nothing here opens a connection. Tallinn is never part of it; its districts have the snapshot of `window`.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from . import screen, window
from .benchmark import _plain
from .contracts import DISTRICTS, Band, DataError, InputError
from .snapshot import _MANIFEST_KEYS, _RESPONSE_KEYS, _SHA256_RE, ATTRIBUTION
from .source import ENDPOINT, _parse_rows, parse_window_response

CODES_ENDPOINT = "https://statistika.kataster.ee/api/tehingud/filter/omavalitsused"
SCHEMA = 3
ADAPTER_VERSION = "3"
CODES_FILE, PRICES_FILE = "response-1.json", "response-2.json"
CODES_LIMIT = 256 * 1024
FEWEST, MOST = 2, 250  # eligible municipalities: the source omits the code for one area and allows 250 codes
TALLINN, TALLINN_COUNTY = "0784", "0037"
FIELDS = ("label", "municipality", "area_m2", "price_eur")

LIMITS = (
    "The source corrects past data, so these figures are as of the extraction time. "
    "One group covers a whole municipality, so towns and villages with different prices are mixed. "
    "The source does not state which municipal boundaries it applies to older sales."
)
NOTE = f"This is not a valuation. {screen.NOTE}"

_CODE_RE = re.compile(r"[0-9]{4}")
_TEXT_KEYS = ("mkNimi", "ovKood", "ovNimi", "ovTyyp")
_AREA_KEYS = _MANIFEST_KEYS - {"source"} | {"county", "window_from", "window_to"}
_ENTRY_KEYS = _RESPONSE_KEYS | {"source"}


@dataclass(frozen=True)
class CodeList:
    """The accepted code list of one county."""

    county: str
    municipalities: dict  # code to name, ascending: every row without a parent, except Tallinn
    tallinn: dict  # code to name: the row of Tallinn and its districts, if the list has them


@dataclass(frozen=True)
class AreaObservation:
    """The statistics of one municipality and size band over the whole window."""

    municipality: str
    band: Band
    status: str
    count: int | None
    median: Decimal | None
    mean: Decimal | None
    sd: Decimal | None

    __post_init__ = window.WindowObservation.__post_init__  # the same rule on when a price may be shown


@dataclass(frozen=True)
class AreaSnapshot:
    """A validated municipal snapshot in memory."""

    manifest: dict
    codes: CodeList
    observations: tuple
    sha256: str

    @property
    def municipalities(self) -> dict:
        """Return the names of the eligible municipalities by code, ascending."""
        return self.codes.municipalities

    def get(self, code, band) -> AreaObservation:
        """Return the observation for one municipality and band."""
        return next(item for item in self.observations if (item.municipality, item.band) == (code, band))


def check_county(text: str) -> str:
    """Return the code of a county, or refuse it."""
    if _CODE_RE.fullmatch(text) is None:
        raise InputError("COUNTY_FORMAT: the county must be a code of four digits, for example 0037.")
    return text


def codes_params(county: str) -> dict:
    """Return the query for the code list of a county."""
    return {"mkKood": county}


def price_params(end: str, county: str, codes) -> dict:
    """Return the query for one window: that of `window`, with another county and other areas."""
    return {**window.request_params(end), "mkKood": county, "ovKood": ",".join(codes)}


def parse_codes(raw: bytes, county: str) -> CodeList:
    """Return the code list in one raw answer, or refuse it. The number of usable municipalities is checked later."""
    rows = _parse_rows(raw)
    for row in rows:
        _check_code_row(row)
    names = {row["ovKood"]: row["ovNimi"] for row in rows}
    if len(names) != len(rows):
        raise DataError("two rows have the same code")
    if len({row["mkNimi"] for row in rows}) > 1:
        raise DataError("the rows name different counties")
    top = {row["ovKood"] for row in rows if row["parentOvKood"] is None}
    if any(row["parentOvKood"] not in top for row in rows if row["parentOvKood"] is not None):
        raise DataError("a parent is not in the list or has a parent itself")
    if (TALLINN not in top) if county == TALLINN_COUNTY else (TALLINN in names):
        raise DataError(f"the code {TALLINN} must be there without a parent for county {TALLINN_COUNTY} and for no other")
    eligible = sorted(top - {TALLINN})
    if len(eligible) > MOST:
        raise DataError(f"the list has more than {MOST} municipalities")
    return CodeList(
        rows[0]["mkNimi"] if rows else "",
        {code: names[code] for code in eligible},
        {row["ovKood"]: row["ovNimi"] for row in rows if TALLINN in (row["ovKood"], row["parentOvKood"])},
    )


def _check_code_row(row) -> None:
    if not isinstance(row, dict) or set(row) != {*_TEXT_KEYS, "parentOvKood"}:
        raise DataError("a row must be an object with exactly the contract keys")
    for key in _TEXT_KEYS:
        value = row[key]
        if not isinstance(value, str) or not value.strip() or len(value) > 100 or not screen._printable(value):
            raise DataError(f"{key} must be 1 to 100 printable characters and not blank")
    parent = row["parentOvKood"]
    if _CODE_RE.fullmatch(row["ovKood"]) is None:
        raise DataError("ovKood must be four digits")
    if parent is not None and (not isinstance(parent, str) or _CODE_RE.fullmatch(parent) is None):
        raise DataError("parentOvKood must be null or four digits")


def parse_prices(raw: bytes, codes) -> tuple:
    """Return one observation for each of these municipalities and each band, from one raw answer."""
    observations = tuple(AreaObservation(*values) for values in parse_window_response(raw, codes, "municipality"))
    if not any(item.count for item in observations):
        raise DataError("no size band reports a sale")
    return observations


def build_manifest(end, county, codes, responses, extracted_from, extracted_to) -> bytes:
    """Return the manifest file for official data from the two answers, given in request order."""
    entries = zip((CODES_FILE, PRICES_FILE), (CODES_ENDPOINT, ENDPOINT), responses,
                  (codes_params(county), price_params(end, county, codes)), strict=True)
    manifest = {
        "schema": SCHEMA,
        "synthetic": False,
        "attribution": ATTRIBUTION,
        "adapter_version": ADAPTER_VERSION,
        "county": county,
        "window_from": window.first_month(end),
        "window_to": end,
        "extracted_from_utc": extracted_from,
        "extracted_to_utc": extracted_to,
        "responses": [{"file": file, "source": source, "sha256": hashlib.sha256(raw).hexdigest(), "params": params}
                      for file, source, raw, params in entries],
    }
    return (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _parse_manifest(raw: bytes) -> dict:
    """Check everything in the manifest except the price query, which depends on the stored code list."""
    manifest = window._json_object(raw)
    if type(manifest.get("schema")) is not int or manifest["schema"] != SCHEMA:
        raise DataError(f"schema must be the integer {SCHEMA}, a snapshot of municipalities")
    if set(manifest) != _AREA_KEYS:
        raise DataError(f"{window.MANIFEST_FILE} must have exactly the contract keys")
    if not isinstance(manifest["synthetic"], bool):
        raise DataError("synthetic must be a JSON boolean")
    for key, expected in (("attribution", ATTRIBUTION), ("adapter_version", ADAPTER_VERSION)):
        if manifest[key] != expected:
            raise DataError(f"{key} must be {expected!r}")
    if not isinstance(manifest["county"], str) or _CODE_RE.fullmatch(manifest["county"]) is None:
        raise DataError("county must be four digits")
    window._check_times(manifest)
    responses = manifest["responses"]
    if not isinstance(responses, list) or len(responses) != 2:
        raise DataError("responses must be a list of exactly two entries")
    for entry, file, source in zip(responses, (CODES_FILE, PRICES_FILE), (CODES_ENDPOINT, ENDPOINT)):
        if not isinstance(entry, dict) or set(entry) != _ENTRY_KEYS:
            raise DataError("each response entry must have exactly file, source, sha256 and params")
        if entry["file"] != file or entry["source"] != source:
            raise DataError(f"{file} must be the answer of {source}")
        if not isinstance(entry["sha256"], str) or _SHA256_RE.fullmatch(entry["sha256"]) is None:
            raise DataError("sha256 must be 64 lowercase hex characters")
    if responses[0]["params"] != codes_params(manifest["county"]):
        raise DataError("params do not match the query for the code list of this county")
    return manifest


def _load(directory: Path) -> AreaSnapshot:
    if {path.name for path in directory.iterdir()} != {window.MANIFEST_FILE, CODES_FILE, PRICES_FILE}:
        raise DataError(f"the directory must hold exactly {window.MANIFEST_FILE}, {CODES_FILE} and {PRICES_FILE}")
    raw = window._read(directory / window.MANIFEST_FILE, window.MANIFEST_LIMIT)
    manifest = _parse_manifest(raw)
    entries = manifest["responses"]
    answers = [window._read(directory / CODES_FILE, CODES_LIMIT),
               window._read(directory / PRICES_FILE, window.RESPONSE_LIMIT)]
    for entry, answer in zip(entries, answers, strict=True):  # both, before anything in either is decoded
        if hashlib.sha256(answer).hexdigest() != entry["sha256"]:
            raise DataError(f"sha256 mismatch for {entry['file']}")
    codes = parse_codes(answers[0], manifest["county"])
    if len(codes.municipalities) < FEWEST:
        raise DataError(f"the code list has fewer than {FEWEST} municipalities that can be requested")
    if entries[1]["params"] != price_params(manifest["window_to"], manifest["county"], codes.municipalities):
        raise DataError("params do not match the price query for this window and the stored code list")
    return AreaSnapshot(manifest, codes, parse_prices(answers[1], codes.municipalities), hashlib.sha256(raw).hexdigest())


def load(directory) -> AreaSnapshot:
    """Validate a municipal snapshot completely and return it."""
    try:
        return _load(Path(directory))
    except DataError as error:
        raise DataError(f"SNAPSHOT_INVALID: {error}") from error
    except (OSError, ValueError) as error:  # ValueError: a path that no file can have
        raise DataError("SNAPSHOT_INVALID: a file of the snapshot cannot be read.") from error


def _finder(codes: CodeList):
    """Return the function that finds the municipality a row names by its code or complete name."""
    tallinn = {_plain(text) for text in (
        TALLINN, "Tallinn", "Tallinna linn", *DISTRICTS, *DISTRICTS.values(), *codes.tallinn, *codes.tallinn.values())}
    names = [(code, {code, _plain(name)}) for code, name in codes.municipalities.items()]

    def find(number, text) -> str:
        text = _plain(text)
        if text in tallinn:  # first, also where an eligible municipality has such a name; its code still works
            raise InputError(f"TALLINN_USE_DISTRICTS: row {number}: Tallinn is not in this snapshot. "
                             "Use the commands fetch and screen for its districts.")
        found = [code for code, accepted in names if text in accepted]
        if not found:
            raise screen.row_refusal(number, "municipality is not known; use the code or full name shown by fetch-area.")
        if len(found) > 1:
            raise screen.row_refusal(number, "municipality is ambiguous; use a code or full name that fits only one.")
        return found[0]

    return find


def read_listings(path, snapshot) -> list[screen.Listing]:
    """Read the whole listings file for the municipalities of this snapshot, or refuse it."""
    return screen.read_listings(path, FIELDS, _finder(snapshot.codes))


def compare(snapshot, listings) -> dict:
    """Return every listing next to the published statistic of its own municipality and size band."""
    def named(code):
        return {"municipality": {"code": code, "name": snapshot.municipalities[code]}}

    return screen.compare(snapshot, listings, named, {
        "limits": LIMITS,
        "note": NOTE,
        "county": {"code": snapshot.manifest["county"], "name": snapshot.codes.county},
        "sources": [CODES_ENDPOINT, ENDPOINT],
    })


def without_rows(snapshot) -> list[str]:
    """Return the codes of the municipalities for which the source has no row in any size band."""
    present = {item.municipality for item in snapshot.observations if item.status != "missing"}
    return [code for code in snapshot.municipalities if code not in present]
