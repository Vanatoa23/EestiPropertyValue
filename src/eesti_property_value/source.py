"""Adapter for stored responses of the official apartment transaction statistics of the Land and Spatial Development Board."""

import json
import re
from decimal import Decimal

from .contracts import BANDS, DISTRICTS, QUARTERS, DataError, Observation

ENDPOINT = "https://statistika.kataster.ee/api/tehingud/hinnad"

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
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise DataError("response is not valid UTF-8") from None
    try:
        data = json.loads(text, object_pairs_hook=no_duplicate_keys)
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


def _check_values(row) -> None:
    """Check the numbers of one row whose types and names are already accepted."""
    if any(Decimal(row[key] or 0) >= _PRICE_LIMIT for key in _VALUE_KEYS if key.startswith("yhikuHind")):
        raise DataError(f"a price per square metre must be below {_PRICE_LIMIT} EUR")
    if not row["peidetud"] and 1 <= row["arv"] <= 4:
        raise DataError("an unmasked row must not show 1 to 4 transactions")
    if row["arv"] == 0:
        for key in _VALUE_KEYS:
            value = row[key]
            if value is not None and Decimal(value) != 0:
                raise DataError("an arv=0 row must have null or zero price values")
    elif row["nimi"] != "KOKKU" and not row["peidetud"]:  # otherwise the total serves only the count check below
        if any(row[key] is None for key in (_MEDIAN, _MEAN, _SD)):
            raise DataError("an unmasked row with transactions must carry median, mean and sd")
        if Decimal(row[_MEDIAN]) <= 0 or Decimal(row[_MEAN]) <= 0:
            raise DataError("median and mean must be positive")


def _check_totals(segments, districts, periods, unnamed=None) -> None:
    """Check that the band counts of every district and period add up to the published total.

    A refusal names the district and period, or says only `unnamed` where the codes themselves come from the source.
    """
    for district in districts:
        for period in periods:
            band_rows = [
                row for (d, label, p), row in segments.items()
                if d == district and p == period and label != "KOKKU"
            ]
            kokku = segments.get((district, "KOKKU", period))
            if band_rows and kokku is None:
                raise DataError(f"{unnamed or f'district {district} period {period}'} has band rows but no KOKKU row")
            if kokku is not None and sum(row["arv"] for row in band_rows) != kokku["arv"]:
                raise DataError(f"band counts do not add up to the KOKKU count for {unnamed or f'{district} {period}'}")


def _statistics(row) -> tuple:
    """Return status, count, median, mean and sd of one checked row, or of a row that is absent."""
    if row is None:
        return "missing", None, None, None, None
    if row["arv"] == 0:
        return "no_transactions", 0, None, None, None
    if row["peidetud"]:
        return "suppressed", row["arv"], None, None, None
    return "available", row["arv"], Decimal(row[_MEDIAN]), Decimal(row[_MEAN]), Decimal(row[_SD])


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
        _check_values(row)

    _check_totals(segments, districts, periods)
    return [
        Observation(district, band, quarter_by_period[period], *_statistics(segments.get((district, band.label, period))))
        for district in districts for band in BANDS for period in periods
    ]


def parse_window_response(raw: bytes, codes=DISTRICTS, area=None) -> list[tuple]:
    """Adapt the response to one query without periods into (code, band, status, count, median, mean, sd).

    Only the requested codes are accepted: the districts, or others together with the word for such an area.
    """
    band_labels = {band.label for band in BANDS}
    period = "window"  # stands for the one period in keys and messages; the source sends null
    segments = {}
    for row in _parse_rows(raw):
        _check_row(row)
        district, label = row["geoKood"], row["nimi"]
        if row["periood"] is not None:
            raise DataError("periood must be null in the response to a query without periods")
        if not isinstance(district, str) or not isinstance(label, str):
            raise DataError("geoKood and nimi must be strings")
        if district not in codes:
            raise DataError(f"a row has an unknown {area or 'district'} code")
        if label != "KOKKU" and label not in band_labels:
            raise DataError("a row has an unknown size band")
        if (district, label, period) in segments:
            raise DataError("two rows describe the same segment")
        segments[district, label, period] = row
        _check_values(row)
    _check_totals(segments, codes, (period,), area and f"a {area}")
    return [
        (district, band, *_statistics(segments.get((district, band.label, period))))
        for district in codes for band in BANDS
    ]


def require_prices(observations):
    """Refuse data without a single published price; it can only come from a failed query."""
    if not any(item.status == "available" for item in observations):
        raise DataError("the data contains no published price at all")
