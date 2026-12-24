"""Adapter for the official apartment transaction statistics of the Land and Spatial Development Board."""

import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal

from .contracts import BANDS, DISTRICTS, QUARTERS, DataError, Observation

ENDPOINT = "https://statistika.kataster.ee/api/tehingud/hinnad"
PAUSE_SECONDS = 2
TIMEOUT_SECONDS = 60

_ROW_KEYS = frozenset({
    "arv", "geoKood", "hindHalve", "hindKeskm", "hindMaks", "hindMed", "hindMin",
    "nimi", "peidetud", "periood", "pindala", "pindalaKeskm", "summa", "summaMaks",
    "summaMin", "yhikuHindHalve", "yhikuHindKeskm", "yhikuHindMaks",
    "yhikuHindMed", "yhikuHindMin",
})

_VALUE_KEYS = _ROW_KEYS - {"arv", "geoKood", "nimi", "peidetud", "periood"}

# Price per square metre in EUR. The similarly named hind* fields are whole-apartment prices.
_MEDIAN, _MEAN, _SD = "yhikuHindMed", "yhikuHindKeskm", "yhikuHindHalve"

# Source content is never repeated in an error message, because it could be a masked price.
_MONEY_RE = re.compile(r"[0-9]{1,12}\.[0-9]{2}")
_CHUNK_SIZE_RE = re.compile(rb"([0-9A-Fa-f]{1,8})\r\n")
_MAX_COUNT = 1_000_000
_PRICE_LIMIT = 1_000_000


def requests_plan() -> list[dict]:
    """Three request parameter dicts covering all 32 quarters and 8 districts."""
    plan = []
    for chunk in (QUARTERS[:12], QUARTERS[12:24], QUARTERS[24:]):
        first, last = chunk[0], chunk[-1]
        plan.append({
            "statistikaLiik": "korteriomand",
            "aastast": str(first.year),
            "kuust": str((first.number - 1) * 3 + 1),
            "aastani": str(last.year),
            "kuuni": str(last.number * 3),
            "perioodid": ",".join(quarter.source_period for quarter in chunk),
            "mkKood": "0037",
            "ovKood": ",".join(DISTRICTS),
            "asumKood": "",
            "piirkondId": "0",
            "tehinguLiik": "",
            "loikeAlt": "0",
            "loikeYlevalt": "0",
            "grupeeri": "false",
        })
    return plan


def no_duplicate_keys(pairs):
    """Refuse JSON objects that name a key twice."""
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise DataError("a JSON object names the same key twice")
        obj[key] = value
    return obj


def _parse_rows(raw: bytes) -> list:
    try:
        data = json.loads(raw, object_pairs_hook=no_duplicate_keys)
    except DataError:
        raise
    except (ValueError, RecursionError):
        raise DataError("response is not valid JSON") from None
    if not isinstance(data, list):
        raise DataError("response is not a JSON list")
    return data


def _check_row(row) -> None:
    if not isinstance(row, dict) or set(row) != _ROW_KEYS:
        raise DataError("a row must be an object with exactly the contract keys")
    arv = row["arv"]
    if not isinstance(arv, int) or isinstance(arv, bool) or not 0 <= arv <= _MAX_COUNT:
        raise DataError(f"arv must be a JSON integer from 0 to {_MAX_COUNT}")
    if not isinstance(row["peidetud"], bool):
        raise DataError("peidetud must be a JSON boolean")
    if row["peidetud"] and any(row[key] is not None for key in _VALUE_KEYS):
        raise DataError("a masked row must not carry any value")
    for key in sorted(_VALUE_KEYS):
        value = row[key]
        if value is not None and (not isinstance(value, str) or _MONEY_RE.fullmatch(value) is None):
            raise DataError(f"{key} must be null or a two-decimal number string")


def parse_response(raw: bytes, params: dict) -> list[Observation]:
    """Adapt one raw response into one Observation per district x band x quarter."""
    rows = _parse_rows(raw)
    districts = params["ovKood"].split(",")
    periods = params["perioodid"].split(",")
    quarter_by_period = {quarter.source_period: quarter for quarter in QUARTERS}
    band_by_label = {band.label: band for band in BANDS}

    segments = {}
    for row in rows:
        _check_row(row)
        district = row["geoKood"]
        label = row["nimi"]
        period = row["periood"]
        if not all(isinstance(value, str) for value in (district, label, period)):
            raise DataError("geoKood, nimi and periood must be strings")
        if district not in DISTRICTS:
            raise DataError("a row has an unknown district code")
        if label != "KOKKU" and label not in band_by_label:
            raise DataError("a row has an unknown size band")
        if period not in quarter_by_period:
            raise DataError("a row has an unknown period")
        if district not in districts:
            raise DataError("a row has a district that was not requested")
        if period not in periods:
            raise DataError("a row has a period that was not requested")
        key = (district, label, period)
        if key in segments:
            raise DataError("two rows describe the same segment")
        segments[key] = row
        if any(Decimal(row[key2] or 0) >= _PRICE_LIMIT for key2 in _VALUE_KEYS if key2.startswith("yhikuHind")):
            raise DataError(f"a price per square metre must be below {_PRICE_LIMIT} EUR")
        if not row["peidetud"] and 1 <= row["arv"] <= 4:
            raise DataError("an unmasked row must not show 1 to 4 transactions")
        if label == "KOKKU":
            continue  # the total row serves only the count check below
        arv = row["arv"]
        if arv == 0:
            for key2 in _VALUE_KEYS:
                value = row[key2]
                if value is not None and Decimal(value) != 0:
                    raise DataError("an arv=0 row must have null or zero price values")
        elif not row["peidetud"]:
            if any(row[key2] is None for key2 in (_MEDIAN, _MEAN, _SD)):
                raise DataError("an unmasked row with transactions must carry median, mean and sd")
            if Decimal(row[_MEDIAN]) <= 0 or Decimal(row[_MEAN]) <= 0:
                raise DataError("median and mean must be positive")

    for district in districts:
        for period in periods:
            band_rows = [
                row for (d, label, p), row in segments.items()
                if d == district and p == period and label != "KOKKU"
            ]
            kokku = segments.get((district, "KOKKU", period))
            if band_rows and kokku is None:
                raise DataError(f"district {district} period {period} has band rows but no KOKKU row")
            if kokku is not None and sum(row["arv"] for row in band_rows) != kokku["arv"]:
                raise DataError(f"band counts do not add up to the KOKKU count for {district} {period}")

    observations = []
    for district in districts:
        for band in BANDS:
            for period in periods:
                quarter = quarter_by_period[period]
                row = segments.get((district, band.label, period))
                if row is None:
                    observations.append(Observation(district, band, quarter, "missing", None, None, None, None))
                elif row["arv"] == 0:
                    observations.append(Observation(district, band, quarter, "no_transactions", 0, None, None, None))
                elif row["peidetud"]:
                    observations.append(Observation(district, band, quarter, "suppressed", row["arv"], None, None, None))
                else:
                    observations.append(Observation(
                        district, band, quarter, "available", row["arv"],
                        Decimal(row[_MEDIAN]), Decimal(row[_MEAN]), Decimal(row[_SD]),
                    ))
    return observations


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Turn every redirect into an error, so that only planned requests are sent."""

    def redirect_request(self, *args, **kwargs):
        return None


def require_prices(observations):
    """Refuse data without a single published price; it can only come from a failed query."""
    if not any(item.status == "available" for item in observations):
        raise DataError("the data contains no published price at all")


def _join_chunks(raw: bytes) -> bytes:
    """Decode a chunked body and refuse anything but complete, plainly written chunks."""
    chunks, position = [], 0
    while raw[position:position + 5] != b"0\r\n\r\n":
        size = _CHUNK_SIZE_RE.match(raw, position)
        length = int(size[1], 16) if size else 0
        if not length or raw[size.end() + length:size.end() + length + 2] != b"\r\n":
            raise DataError("The answer is not a complete series of chunks.")
        chunks.append(raw[size.end():size.end() + length])
        position = size.end() + length + 2
    return b"".join(chunks)


def _download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "EestiPropertyValue/0.1", "Accept": "application/json"})
    with urllib.request.build_opener(_NoRedirect).open(request, timeout=TIMEOUT_SECONDS) as response:
        if response.status != 200:
            raise DataError(f"The source answered with HTTP status {response.status} instead of 200.")
        if response.chunked:
            response.chunked = False  # read the chunks as sent, because the library tolerates malformed ones
            return _join_chunks(response.read())
        body = response.read()
        lengths = response.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not re.fullmatch(r"\s*0*%d\s*" % len(body), lengths[0]):
            raise DataError("The answer does not have the one length that the source announced.")
        return body


def extract(out_dir, fetch=_download, now=lambda: datetime.now(timezone.utc), sleep=time.sleep):
    """Run the request plan once, in order, and store a snapshot only if every response is valid."""
    from .snapshot import require_writable, write

    require_writable(out_dir)
    started = now()
    responses, observations = [], []
    for params in requests_plan():
        if responses:
            sleep(PAUSE_SECONDS)
        try:
            raw = fetch(f"{ENDPOINT}?{urllib.parse.urlencode(params, safe=',')}")
        except DataError:
            raise
        except Exception as exc:  # whatever goes wrong while downloading, there is no usable data
            raise DataError(f"The source could not be read ({type(exc).__name__}).") from None
        observations += parse_response(raw, params)
        responses.append((params, raw))
    require_prices(observations)
    finished = max(started, now())  # the system clock may be set back meanwhile
    return write(out_dir, responses, started, finished, synthetic=False)
