"""Look up one parcel in the public land cadastre and compare an asking price with its assessed land value.

Unlike the other commands of this package, this one sends a request: the cadastral identifier goes to the
public service of the Land and Spatial Development Board. Nothing is stored.
"""

import argparse
import contextlib
import hashlib
import http.client
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
from datetime import UTC, datetime
from decimal import Decimal
from fractions import Fraction

from .contracts import DataError, InputError

ENDPOINT = "https://gsavalik.envir.ee/geoserver/kataster/wfs"
LAYER = "kataster:ky_kehtiv"
ATTRIBUTION = "Land and Spatial Development Board (Maa- ja Ruumiamet), land cadastre"
ASSESSED_YEAR = 2026
TIMEOUT = 30
MAX_BYTES = 65536

NOTE = (
    "The assessed value is the 2026 mass assessment of the land only. It is not a market value. "
    "Buildings and trees are not valued. Planning and other constraints on the land are not evaluated."
)
COMPARED = (
    "The ratio is the asking price divided by the assessed land value. It does not show whether the price is "
    "high or low, because the assessed value is not a market value."
)
NOT_COMPARED = "No ratio: the asking price includes buildings, and the assessed value covers the land only."

_HEADERS = {"Accept": "application/json", "Accept-Encoding": "identity", "User-Agent": "land-lookup/1"}
_USES = (("siht1", "so_prts1"), ("siht2", "so_prts2"), ("siht3", "so_prts3"))
_FIELDS = ("tunnus", "maks_hind", "pindala", *(use for use, _ in _USES), *(share for _, share in _USES))
_REQUIRED = frozenset({"tunnus", "maks_hind", "pindala", "siht1", "so_prts1"})

_TUNNUS_RE = re.compile(r"[0-9]{5}:[0-9]{3}:[0-9]{4}")
_PRICE_RE = re.compile(r"[1-9][0-9]{0,9}")
_MAX_PRICE = 1_000_000_000
_SMALLEST, _LARGEST = Decimal("0.01"), Decimal("1e12")
# Control, format and surrogate characters and line separators could disturb the output.
_UNPRINTABLE = {"Cc", "Cf", "Cs", "Zl", "Zp"}


@contextlib.contextmanager
def _network_problems():
    """Turn connection failures into data errors that repeat nothing from the connection."""
    try:
        yield
    except TimeoutError:
        raise DataError("TIMEOUT: the land cadastre service did not answer in time.") from None
    except (OSError, http.client.HTTPException):
        raise DataError("NETWORK: the connection to the land cadastre service failed.") from None


def https_get(url, headers, timeout, max_bytes):
    """Send one GET request and return (status, headers with lowercase names, body).

    The timeout limits each network operation, and also the total time, which is checked after the headers and
    after each part of the body. Redirects, proxies, cookies and credentials are not used and nothing is retried.
    The body is read only for status 200.
    """
    started = time.monotonic()

    def check_time():
        if time.monotonic() - started > timeout:
            raise TimeoutError

    parts = urllib.parse.urlsplit(url)
    target = f"{parts.path}?{parts.query}" if parts.query else parts.path
    with (
        _network_problems(),
        contextlib.closing(http.client.HTTPSConnection(parts.hostname, parts.port, timeout=timeout)) as connection,
    ):
        connection.request("GET", target, headers=headers)
        with connection.getresponse() as response:
            check_time()
            received = {}
            for name, value in response.getheaders():
                name = name.lower()
                received[name] = f"{received[name]}, {value}" if name in received else value
            body = bytearray()
            if response.status == 200:
                while len(body) <= max_bytes:
                    part = response.read1(max_bytes + 1 - len(body))
                    check_time()
                    if not part:
                        break
                    body += part
                if len(body) > max_bytes:
                    raise _too_large()
                if response.length:  # fewer bytes arrived than the service announced
                    raise http.client.IncompleteRead(b"")
            return response.status, received, bytes(body)


def _too_large():
    return DataError("TOO_LARGE: the answer of the land cadastre service is larger than expected.")


def _invalid(problem):
    return DataError(f"RESPONSE_INVALID: {problem}")


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def _refuse_constant(name):
    raise ValueError("not a JSON number")


def _parse(body, tunnus):
    """Return the checked properties of the one parcel in the response."""
    try:
        document = json.loads(body.decode("utf-8"), object_pairs_hook=_unique, parse_float=Decimal,
                              parse_constant=_refuse_constant)
    except (ValueError, ArithmeticError, RecursionError):  # ArithmeticError: an exponent that Decimal cannot hold
        raise _invalid("the answer is not valid JSON.") from None
    if not isinstance(document, dict) or document.get("type") != "FeatureCollection":
        raise _invalid("the answer is not a feature collection.")
    features = document.get("features")
    if not isinstance(features, list):
        raise _invalid("the answer has no list of features.")
    if not features:
        raise DataError("PARCEL_NOT_FOUND: the land cadastre has no valid parcel with this identifier.")
    if len(features) > 1:
        raise DataError("PARCEL_AMBIGUOUS: the land cadastre returned more than one parcel.")
    feature = features[0]
    if not isinstance(feature, dict) or feature.get("geometry") is not None:
        raise _invalid("the parcel is not in the expected form.")
    properties = feature.get("properties")
    if not isinstance(properties, dict) or not _REQUIRED <= set(properties) <= set(_FIELDS):
        raise _invalid("the parcel does not have the expected fields.")
    parcel = {name: properties.get(name) for name in _FIELDS}
    if not isinstance(parcel["tunnus"], str):
        raise _invalid("the parcel identifier is not text.")
    if parcel["tunnus"] != tunnus:
        raise DataError("PARCEL_MISMATCH: the land cadastre returned another parcel.")
    for name in ("maks_hind", "pindala"):
        _check_number(parcel[name])
    for use, share in _USES:
        _check_use(parcel[use], parcel[share])
    if not parcel["maks_hind"]:
        raise DataError("NO_ASSESSED_VALUE: the land cadastre has no assessed value for this parcel.")
    if not parcel["pindala"]:
        raise DataError("NO_AREA: the land cadastre has no area for this parcel.")
    return parcel


def _check_number(value):
    """Accept null, zero or a number in the plausible range. The type test excludes true and false."""
    if value is None:
        return
    if type(value) not in (int, Decimal) or value != 0 and not _SMALLEST <= value <= _LARGEST:
        raise _invalid("the assessed value or the area is not a usable number.")


def _check_use(use, share):
    if use is not None:
        if not isinstance(use, str) or not 1 <= len(use) <= 200:
            raise _invalid("an intended use is not a usable text.")
        if any(unicodedata.category(character) in _UNPRINTABLE for character in use):
            raise _invalid("an intended use is not a usable text.")
    if share is not None and (type(share) is not int or not 0 <= share <= 100):
        raise _invalid("the share of an intended use is not a whole percentage.")


def _rounded(value, places):
    """Format a positive exact number with fixed decimals, rounding halves away from zero."""
    scale = 10**places
    units, decimals = divmod((2 * value * scale + 1) // 2, scale)
    return f"{units}.{decimals:0{places}d}"


def _check_input(tunnus, price, includes_buildings):
    """Return the price as a number. Input is never repeated in a message."""
    if not isinstance(tunnus, str) or _TUNNUS_RE.fullmatch(tunnus) is None:
        raise InputError("TUNNUS_FORMAT: the cadastral identifier must be 5, 3 and 4 digits separated by colons.")
    if not isinstance(price, str) or _PRICE_RE.fullmatch(price) is None or int(price) > _MAX_PRICE:
        raise InputError("PRICE_FORMAT: the price must be whole euros from 1 to 1000000000, digits only.")
    if includes_buildings not in ("yes", "no"):
        raise InputError("BUILDINGS_FORMAT: say yes or no to whether the price includes buildings.")
    return int(price)


def lookup(tunnus, price, includes_buildings, *, transport=None, now=None):
    """Compare an asking price with the assessed land value of one parcel.

    The three inputs are texts as on the command line. `transport` replaces `https_get` and `now` replaces the
    clock; it is a function that returns an aware datetime, or such a datetime.
    """
    asking = _check_input(tunnus, price, includes_buildings)
    query = urllib.parse.urlencode({
        "service": "WFS",
        "version": "2.0.0",
        "request": "GetFeature",
        "typeNames": LAYER,
        "propertyName": ",".join(_FIELDS),
        "CQL_FILTER": f"tunnus='{tunnus}'",
        "count": "2",
        "outputFormat": "application/json",
    })
    with _network_problems():
        status, headers, body = (transport or https_get)(f"{ENDPOINT}?{query}", dict(_HEADERS), TIMEOUT, MAX_BYTES)
    if now is None:
        now = datetime.now(UTC)
    elif callable(now):
        now = now()
    if status != 200:
        raise DataError("HTTP_STATUS: the land cadastre service did not accept the request.")
    if headers.get("content-encoding", "identity").strip().lower() != "identity":
        raise DataError("ENCODING: the answer of the land cadastre service is compressed or encoded.")
    if len(body) > MAX_BYTES:
        raise _too_large()
    parcel = _parse(body, tunnus)
    value, area = Fraction(parcel["maks_hind"]), Fraction(parcel["pindala"])
    land_only = includes_buildings == "no"
    return {
        "tunnus": tunnus,
        "intended_use": [{"use": parcel[use], "share": parcel[share]} for use, share in _USES if parcel[use] is not None],
        "area_m2": _rounded(area, 2),
        "assessed_year": ASSESSED_YEAR,
        "assessed_land_value_eur": _rounded(value, 2),
        "assessed_eur_m2": _rounded(value / area, 4),
        "asking_price_eur": asking,
        "asking_eur_m2": _rounded(asking / area, 4),
        "includes_buildings": includes_buildings,
        "ratio": _rounded(asking / value, 3) if land_only else None,
        "comparison": COMPARED if land_only else NOT_COMPARED,
        "note": NOTE,
        "source": f"{ENDPOINT}, layer {LAYER}",
        "attribution": ATTRIBUTION,
        "retrieved_at_utc": now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "response_sha256": hashlib.sha256(body).hexdigest(),
    }


def _estonian(value):
    """Format an exact number with a no-break space for thousands and a decimal comma."""
    units, _, decimals = str(value).partition(".")
    grouped = f"{int(units):,}".replace(",", "\u00a0")
    return f"{grouped},{decimals}" if decimals else grouped


def _text(result):
    uses = [f"{item['use']} ({'share not given' if item['share'] is None else str(item['share']) + ' %'})"
            for item in result["intended_use"]]
    lines = [
        f"Parcel {result['tunnus']}",
        f"Intended use: {'; '.join(uses) or 'not given'}",
        f"Area: {_estonian(result['area_m2'])} m²",
        f"Assessed land value {result['assessed_year']}: {_estonian(result['assessed_land_value_eur'])} EUR",
        f"Assessed land value per m²: {_estonian(result['assessed_eur_m2'])} EUR/m²",
        f"Asking price: {_estonian(result['asking_price_eur'])} EUR",
        f"Asking price per m² of land: {_estonian(result['asking_eur_m2'])} EUR/m²",
        f"Asking price includes buildings: {result['includes_buildings']}",
    ]
    if result["ratio"] is not None:
        lines.append(f"Asking price / assessed land value: {_estonian(result['ratio'])}")
    lines += [
        result["comparison"],
        result["note"],
        f"Source: {result['attribution']}, {result['source']}",
        f"Retrieved at {result['retrieved_at_utc']}",
        f"SHA-256 of the response: {result['response_sha256']}",
    ]
    return "\n".join(lines)


class _GivenOnce(argparse.Action):
    """Store the value as usual, but refuse the option when it is given twice."""

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest) != self.default:
            parser.error("given twice")
        setattr(namespace, self.dest, self.const if self.nargs == 0 else values)


class _Parser(argparse.ArgumentParser):
    """Report bad arguments as one line that repeats none of them."""

    def error(self, message):
        raise InputError("USAGE: give --tunnus, --price and --includes-buildings once each with a value, and --json at "
                         "most once. Run with --help alone to see the options.")


def _parser():
    parser = _Parser(prog="python -m eesti_property_value.land", add_help=False, allow_abbrev=False,
                     description="Compare an asking price with the 2026 assessed land value of one parcel. "
                                 "The identifier is sent to the public land cadastre service.",
                     epilog=NOTE)
    parser.add_argument("--tunnus", required=True, metavar="ID", action=_GivenOnce,
                        help="cadastral identifier, for example 12345:001:0001")
    parser.add_argument("--price", required=True, metavar="EUR", action=_GivenOnce, help="asking price in whole euros")
    parser.add_argument("--includes-buildings", required=True, metavar="yes|no", action=_GivenOnce,
                        help="whether the asking price includes buildings")
    parser.add_argument("--json", action=_GivenOnce, nargs=0, const=True, default=False, help="machine-readable output")
    return parser


def _run(argv):
    parser = _parser()
    if argv == ["--help"]:
        return parser.format_help().rstrip()
    arguments = parser.parse_args(argv)
    result = lookup(arguments.tunnus, arguments.price, arguments.includes_buildings)
    return json.dumps(result, ensure_ascii=False, indent=2) if arguments.json else _text(result)


def _write(stream, text):
    """Write text past Python's buffer, so that nothing is left to fail when Python exits."""
    if stream is None or stream.closed:
        raise OSError("the stream is not open")
    data = (text + "\n").replace("\n", os.linesep).encode("utf-8")
    raw = getattr(stream.buffer, "raw", stream.buffer)
    while data:
        written = raw.write(data)
        if not written:
            raise OSError("the stream accepts no data")
        data = data[written:]


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    try:
        text = _run(argv)
        try:
            _write(sys.stdout, text)
        except OSError:
            raise DataError("OUTPUT: the output could not be written.") from None
    except InputError as error:
        code, problem = 2, f"Input problem: {error}"
    except DataError as error:
        code, problem = 3, f"Data problem: {error}"
    else:
        return 0
    with contextlib.suppress(OSError):  # the exit code must survive when nobody can read the message
        _write(sys.stderr, problem)
    return code


if __name__ == "__main__":
    sys.exit(main())
