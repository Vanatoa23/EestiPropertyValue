"""Read-only comparisons against a validated in-memory twelve-month window."""

import re
from datetime import date
from decimal import Decimal
from fractions import Fraction

from .benchmark import LIMITS, ORIGIN, find_district, tier
from .contracts import DISTRICTS, MINIMUM_PUBLISHED_COUNT, InputError, band_for_area, parse_area
from .screen import RATIO_TIERS, Listing, fixed
from .window import last_day

BAND_LABEL = (
    "group dispersion band (median ± one published standard deviation; unknown coverage), "
    "not individual value"
)
ORDER = "asking price against the group"
CONDITIONS = ("unknown", "needs_work", "standard", "renovated")
FACTS = ("condition", "floor", "year")
REQUIRED = ("district", "area_m2", "price_eur")
FIELDS = REQUIRED + ("label",) + FACTS
FILTERS = ("max_price_eur", "min_area_m2", "max_area_m2", "districts")
REFUSAL = {"individual_estimate": None, "reason": "INSUFFICIENT_EVIDENCE"}


def pilot_status(snapshot):
    manifest = snapshot.manifest
    end = manifest["window_to"]
    extracted = manifest["extracted_to_utc"]
    return {
        **REFUSAL,
        "synthetic": manifest["synthetic"],
        "origin": ORIGIN[manifest["synthetic"]],
        "source": manifest["attribution"],
        "window_from": manifest["window_from"],
        "window_to": end,
        "extracted_from_utc": manifest["extracted_from_utc"],
        "extracted_to_utc": extracted,
        "days_from_window_end_to_extraction": (date.fromisoformat(extracted[:10]) - last_day(end)).days,
        "limits": (
            "Tallinn dwelling sales include new builds. No time or property adjustments. "
            "Late registrations may be missing. Reference from 5 published sales, comparison from 20. "
            + LIMITS
        ),
    }


def _require(ok):
    if not ok:
        raise InputError("INVALID_INPUT")


def _number(value, low, high):
    _require(type(value) is int and low <= value <= high)
    return value


def _district(value):
    _require(isinstance(value, str) and 1 <= len(value) <= 32 and value.isprintable())
    try:
        return find_district(value)
    except InputError:
        raise InputError("INVALID_INPUT") from None


def _area(value):
    if type(value) is int:
        return Decimal(_number(value, 10, 249))
    _require(isinstance(value, str) and len(value) <= 6 and re.fullmatch(r"[0-9]{2,3}([.,][0-9]{1,2})?", value))
    try:
        return parse_area(value)
    except InputError:
        raise InputError("INVALID_INPUT") from None


def _listing(index, data):
    _require(isinstance(data, dict) and data.keys() <= set(FIELDS) and data.keys() >= set(REQUIRED))
    label = data.get("label")
    if "label" in data:
        _require(isinstance(label, str) and re.fullmatch(r"[A-Z][0-9]{1,3}", label))
    if "condition" in data:
        _require(data["condition"] in CONDITIONS)
    if "floor" in data:
        _number(data["floor"], -5, 100)
    if "year" in data:
        _number(data["year"], 1000, 2026)
    return Listing(index, label or "", _district(data["district"]), _area(data["area_m2"]),
                   _number(data["price_eur"], 1000, 100_000_000))


def _euros(amount):
    # All displayed amounts are positive. Round only the final exact product.
    return int(amount + Fraction(1, 2))


def _positive(value):
    return isinstance(value, Decimal) and value.is_finite() and value > 0


def _compare(snapshot, item, data):
    band = band_for_area(item.area)
    group = snapshot.get(item.district, band)
    available = (group.status == "available" and (group.count or 0) >= MINIMUM_PUBLISHED_COUNT
                 and _positive(group.median))
    level = tier(group) if available else "withheld"
    area = Fraction(item.area)
    asking = item.price / area
    median = Fraction(group.median) if available else None
    ratio = asking / median if level in RATIO_TIERS else None
    dispersion = distance = None
    reason = group.status if group.status != "available" else "unpublished"
    if available:
        reason = "below_20_sales"
    if ratio is not None:
        reason = "sd_unavailable_or_nonpositive"
        if _positive(group.sd):
            sd = Fraction(group.sd)
            distance = fixed((asking - median) / sd, 2)
            low = (median - sd) * area
            reason = "nonpositive_lower_end"
            if low > 0 and _euros(low) > 0:
                dispersion = {"low_eur": _euros(low), "high_eur": _euros((median + sd) * area),
                              "label": BAND_LABEL}
                reason = None
    return ratio, {
        **REFUSAL,
        "row": item.row,
        "label": item.label or None,
        "district": DISTRICTS[item.district],
        "area_m2": fixed(area, 2),
        "area_band_m2": band.label,
        "price_eur": item.price,
        "asking_eur_m2": fixed(asking, 2),
        "median_eur_m2": fixed(median, 2) if available else None,
        "diff_pct": fixed((ratio - 1) * 100, 1) if ratio is not None else None,
        "distance_sd": distance,
        "count": group.count,
        "status": group.status,
        "tier": level,
        "unpriced": [key for key in FACTS if key in data],
        "area_reference": _euros(median * area) if available else None,
        "group_dispersion_band": dispersion,
        "band_reason": reason,
    }


def assess_listing(snapshot, **data):
    _, row = _compare(snapshot, _listing(1, data), data)
    return {**pilot_status(snapshot), **row}


def rank_listings(snapshot, listings, **filters):
    _require(isinstance(listings, list) and 1 <= len(listings) <= 50 and filters.keys() <= set(FILTERS))
    maximum = _number(filters.get("max_price_eur", 100_000_000), 1000, 100_000_000)
    low = _area(filters.get("min_area_m2", 10))
    high = _area(filters.get("max_area_m2", "249.99"))
    _require(low <= high)
    districts = filters.get("districts", list(DISTRICTS))
    _require(isinstance(districts, list) and 1 <= len(districts) <= len(DISTRICTS))
    allowed = {_district(value) for value in districts}
    matched, excluded, insufficient = [], [], []
    for index, data in enumerate(listings, 1):
        item = _listing(index, data)
        reasons = [key for key, fails in (
            ("max_price_eur", item.price > maximum), ("min_area_m2", item.area < low),
            ("max_area_m2", item.area > high), ("districts", item.district not in allowed),
        ) if fails]
        if reasons:
            excluded.append({"row": index, "label": item.label or None, "reasons": reasons})
            continue
        ratio, row = _compare(snapshot, item, data)
        if ratio is None:
            insufficient.append(row)
        else:
            matched.append((ratio, row))
    matched.sort(key=lambda pair: pair[0])
    return {**pilot_status(snapshot), "order": ORDER, "matches": [row for _, row in matched],
            "excluded": excluded, "insufficient_evidence": insufficient}
