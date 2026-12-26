"""Compare the user's own asking prices with the published median of their group. Nothing here estimates a value."""

import csv
import io
import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from .benchmark import LIMITS, MESSAGES, ORIGIN, POPULATION, find_district, tier
from .contracts import DISTRICTS, InputError, band_for_area, parse_area
from .source import ENDPOINT

FILE_LIMIT = 1024 * 1024
ROW_LIMIT = 500
FIELDS = ("label", "district", "area_m2", "price_eur")
RATIO_TIERS = ("limited", "descriptive")  # 20 or more sales
NOTE = (
    "This compares asking prices with the median of completed sales; an asking price is not a completed sale. "
    "Condition, floor and building are ignored. Nothing is adjusted for market movement since the window. "
    "Recent sales may be registered late and be absent. A ratio below 1 does not prove that a listing is underpriced."
)
NO_RATIO = "No ratio is given for a group with fewer than 20 sales."

_PRICE_RE = re.compile(r"[1-9][0-9]{3,8}")
_PRICE_MAX = 100_000_000
_PADDING = " \t\u00a0"


@dataclass(frozen=True)
class Listing:
    """One accepted row of the listings file."""

    row: int
    label: str
    district: str
    area: Decimal
    price: int


def _text(raw) -> str:
    if len(raw) > FILE_LIMIT:
        raise InputError(f"LISTINGS_FILE: the listings file is larger than {FILE_LIMIT} bytes.")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise InputError("LISTINGS_FILE: the listings file is not UTF-8 text.") from None


def _printable(label) -> bool:
    """Refuse control, format, surrogate, private-use and unassigned characters and line separators."""
    return not any(category[0] == "C" or category in ("Zl", "Zp") for category in map(unicodedata.category, label))


def _listing(number, record) -> Listing:
    """Check one record. A refusal names the row and the rule, never the content."""
    def refuse(rule):
        return InputError(f"LISTINGS_ROW: row {number}: {rule}")

    if len(record) != len(FIELDS):
        raise refuse(f"a row must have {len(FIELDS)} fields; a field with the delimiter in it needs double quotes.")
    label, district, area, price = (field.strip(_PADDING) for field in record)
    if not 1 <= len(label) <= 100 or not _printable(label):
        raise refuse("label must have 1 to 100 printable characters.")
    try:
        code = find_district(district)
    except InputError:
        raise refuse("district is not a Tallinn district.") from None
    try:
        square_metres = parse_area(area)
    except InputError:
        raise refuse("area_m2 must be from 10 to 249,99 with at most two decimals.") from None
    if _PRICE_RE.fullmatch(price) is None or int(price) > _PRICE_MAX:
        raise refuse(f"price_eur must be whole euros from 1000 to {_PRICE_MAX}, digits only.")
    return Listing(number, label, code, square_metres, int(price))


def read_listings(path) -> list[Listing]:
    """Read the whole listings file, or refuse it."""
    try:
        with open(path, "rb") as file:
            raw = file.read(FILE_LIMIT + 1)
    except (OSError, ValueError) as error:  # ValueError: a path that no file can have
        raise InputError("LISTINGS_FILE: the listings file cannot be read.") from error
    return parse_listings(raw)


def parse_listings(raw: bytes) -> list[Listing]:
    """Return the rows of a listings file with this content, or refuse it. Rows are CSV records; the header is row 1."""
    text = _text(raw)
    header = next(io.StringIO(text, newline=""), "").rstrip("\r\n")
    delimiter = next((mark for mark in ",;" if header == mark.join(FIELDS)), None)
    if delimiter is None:
        raise InputError(f"LISTINGS_HEADER: the first line must be {','.join(FIELDS)} or the same with semicolons.")
    records = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    listings = []
    number = 0
    while True:
        number += 1
        try:
            record = next(records)
        except StopIteration:
            break
        except csv.Error:
            raise InputError(f"LISTINGS_ROW: row {number}: the quotes or the length of a field are not usable.") from None
        if number == 1 or not record or len(record) == 1 and record[0].isspace():
            continue
        if len(listings) == ROW_LIMIT:
            raise InputError(f"LISTINGS_COUNT: the listings file has more than {ROW_LIMIT} rows of data.")
        listings.append(_listing(number, record))
    if not listings:
        raise InputError("LISTINGS_COUNT: the listings file has no row of data.")
    return listings


def fixed(value, places) -> str:
    """Format an exact number with this many decimals, halves away from zero and without a negative zero."""
    value = Fraction(value)
    units = int(abs(value) * 10**places + Fraction(1, 2))
    sign = "-" if value < 0 and units else ""
    whole, rest = divmod(units, 10**places)
    return f"{sign}{whole}.{rest:0{places}d}"


def _compare(listing, observation) -> tuple:
    """Return the exact ratio, or None, and the result row."""
    band = observation.band
    asking = Fraction(listing.price) / Fraction(listing.area)
    shown = tier(observation)
    available = observation.status == "available"
    ratio = asking / Fraction(observation.median) if shown in RATIO_TIERS else None
    reason = MESSAGES[shown if available else observation.status]
    return ratio, {
        "row": listing.row,
        "label": listing.label,
        "district": DISTRICTS[listing.district],
        "area": fixed(listing.area, 2),
        "band": {"label": band.label, "lower": fixed(band.lower, 2), "upper": fixed(band.upper, 2)},
        "asking_price_eur": listing.price,
        "asking_eur_m2": fixed(asking, 2),
        "status": observation.status,
        "tier": shown,
        "count": observation.count,
        "median": fixed(observation.median, 2) if available else None,
        "sd": fixed(observation.sd, 2) if available else None,
        "ratio": None if ratio is None else fixed(ratio, 3),
        "diff_pct": None if ratio is None else fixed((ratio - 1) * 100, 1),
        "reason": f"{reason} {NO_RATIO}" if shown == "sparse" else reason,
    }


def screen(snapshot, listings) -> dict:
    """Return every listing next to the published statistic of its own group: with a ratio first, lowest first."""
    manifest = snapshot.manifest
    compared = [_compare(item, snapshot.get(item.district, band_for_area(item.area))) for item in listings]
    compared.sort(key=lambda pair: (pair[0] is None, pair[0] or 0))  # stable, so ties keep the order of the file
    return {
        "window": {"from": manifest["window_from"], "to": manifest["window_to"]},
        "synthetic": manifest["synthetic"],
        "origin": ORIGIN[manifest["synthetic"]],
        "population": POPULATION,
        "limits": LIMITS,
        "note": NOTE,
        "source": ENDPOINT,
        "attribution": manifest["attribution"],
        "extracted": {key: manifest[key] for key in ("extracted_from_utc", "extracted_to_utc")},
        "snapshot_sha256": snapshot.sha256,
        "price_unit": "EUR/m2",
        "area_unit": "m2",
        "rows": [row for _, row in compared],
    }
