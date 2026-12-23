"""Adapter for the official Estonian property statistics query."""

import json
import re
from decimal import Decimal

from .contracts import BANDS, DISTRICTS, QUARTERS, DataError, Observation

ENDPOINT = "https://andmed.stat.ee/api/v1/et/statistika/Kinnisvara/Korteriomandid"

_ROW_KEYS = frozenset({
    "arv", "geoKood", "hindHalve", "hindKeskm", "hindMaks", "hindMed", "hindMin",
    "nimi", "peidetud", "periood", "pindala", "pindalaKeskm", "summa", "summaMaks",
    "summaMin", "yhikuHindHalve", "yhikuHindKeskm", "yhikuHindMaks",
    "yhikuHindMed", "yhikuHindMin",
})

_MONEY_KEYS = (
    "hindHalve", "hindKeskm", "hindMaks", "hindMed", "hindMin",
    "summa", "summaMaks", "summaMin",
    "yhikuHindHalve", "yhikuHindKeskm", "yhikuHindMaks", "yhikuHindMed", "yhikuHindMin",
)

_VALUE_KEYS = _MONEY_KEYS + ("pindala", "pindalaKeskm")

_MONEY_RE = re.compile(r"[0-9]+\.[0-9]{2}")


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


def _no_duplicate_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise DataError(f"duplicate key {key!r} in source JSON")
        obj[key] = value
    return obj


def _parse_rows(raw: bytes) -> list:
    try:
        data = json.loads(raw, object_pairs_hook=_no_duplicate_keys)
    except DataError:
        raise
    except (ValueError, TypeError, UnicodeDecodeError) as exc:
        raise DataError(f"response is not valid JSON: {exc}") from exc
    if not isinstance(data, list):
        raise DataError("response is not a JSON list")
    return data


def _check_row(row) -> None:
    if not isinstance(row, dict) or set(row) != _ROW_KEYS:
        raise DataError("a row must be an object with exactly the contract keys")
    arv = row["arv"]
    if not isinstance(arv, int) or isinstance(arv, bool) or arv < 0:
        raise DataError(f"arv must be a JSON integer >= 0, got {arv!r}")
    if not isinstance(row["peidetud"], bool):
        raise DataError("peidetud must be a JSON boolean")
    for key in _MONEY_KEYS:
        value = row[key]
        if value is not None and (not isinstance(value, str) or _MONEY_RE.fullmatch(value) is None):
            raise DataError(f"{key} must be null or a two-decimal number string, got {value!r}")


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
        if district not in DISTRICTS:
            raise DataError(f"unknown district code: {district!r}")
        if label != "KOKKU" and label not in band_by_label:
            raise DataError(f"unknown band label: {label!r}")
        if period not in quarter_by_period:
            raise DataError(f"unknown period: {period!r}")
        if district not in districts:
            raise DataError(f"district {district!r} is not in the request")
        if period not in periods:
            raise DataError(f"period {period!r} is not in the request")
        key = (district, label, period)
        if key in segments:
            raise DataError(f"duplicate segment for {key}")
        segments[key] = row
        arv = row["arv"]
        if row["peidetud"]:
            if any(row[key2] is not None for key2 in _VALUE_KEYS):
                raise DataError("a masked row must not carry any value")
        if arv == 0:
            for key2 in _MONEY_KEYS:
                value = row[key2]
                if value is not None and value != "0.00":
                    raise DataError("an arv=0 row must have null or zero price values")
        elif not row["peidetud"]:
            if arv <= 4:
                raise DataError(f"an unmasked row must not show 1-4 transactions, got {arv}")
            if any(row[key2] is None for key2 in ("hindMed", "hindKeskm", "hindHalve")):
                raise DataError("an unmasked row with transactions must carry median, mean and sd")
            if Decimal(row["hindMed"]) <= 0 or Decimal(row["hindKeskm"]) <= 0:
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
            if kokku is not None and not band_rows:
                raise DataError(f"district {district} period {period} has a KOKKU row but no band rows")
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
                        Decimal(row["hindMed"]), Decimal(row["hindKeskm"]), Decimal(row["hindHalve"]),
                    ))
    return observations
