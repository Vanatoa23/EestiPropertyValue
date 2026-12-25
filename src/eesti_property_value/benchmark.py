"""Look up one published segment statistic. Nothing here models or combines segments."""

import unicodedata
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext

from .contracts import DISTRICTS, QUARTERS, InputError, band_for_area

NOTE = (
    "This is a published statistic for a group of past sales, not a valuation of any apartment. "
    "The illustration only multiplies the median by the area."
)
ORIGIN = {
    True: "Declared in the manifest, not checked: invented data.",
    False: "Declared in the manifest, not checked: official data.",
}
POPULATION = (
    "Declared in the manifest, not checked: apartment ownerships sold as dwellings, "
    "purchase-sale transactions only, no trimming. Prices are nominal."
)
LIMITS = (
    "The source corrects past data, so these figures are as of the extraction time. "
    "The source does not state which district boundaries it applies to older sales."
)
MESSAGES = {
    "suppressed": "The source masks the price of this group to protect the people involved.",
    "no_transactions": "The source reports no sales in this group.",
    "missing": "The source has no row for this group.",
    "sparse": "Very few sales. One unusual sale can move this figure a lot.",
    "limited": "A limited number of sales. Read this figure with caution.",
    "descriptive": "This describes past sales in the group. Individual apartments differ widely.",
}


def tier(observation) -> str:
    """Return the display tier; it reflects the number of sales, not accuracy."""
    if observation.status != "available":
        return "withheld"
    if observation.count >= 50:
        return "descriptive"
    return "limited" if observation.count >= 20 else "sparse"


def _two_decimals(value: Decimal) -> str:
    """Format an exact decimal with exactly two decimals."""
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _plain(text):
    decomposed = unicodedata.normalize("NFD", text.strip())
    return "".join(char for char in decomposed if not unicodedata.category(char).startswith("M")).casefold()


def find_district(text: str) -> str:
    """Return the code for a district code or name."""
    for code, name in DISTRICTS.items():
        if text.strip() == code or _plain(text) == _plain(name):
            return code
    raise InputError(f"{text!r} is not a Tallinn district. Use one of: {', '.join(DISTRICTS.values())}.")


def require_covered(quarter):
    """Refuse a quarter outside the published range of this project."""
    if quarter not in QUARTERS:
        raise InputError(f"{quarter} is not covered. Choose a quarter from {QUARTERS[0]} to {QUARTERS[-1]}.")


def illustrate(median: Decimal, area: Decimal) -> int:
    """Multiply the median by an area, rounded half up to the nearest 1000 EUR."""
    with localcontext(Context(prec=50)):
        return int((median * area / 1000).quantize(Decimal(1), ROUND_HALF_UP)) * 1000


def benchmark(panel, district, area, quarter) -> dict:
    """Return the published statistic for one segment, or the reason why there is none."""
    require_covered(quarter)
    band = band_for_area(area)
    observation = panel.get(district, band, quarter)
    shown = tier(observation)
    available = observation.status == "available"
    return {
        "district": DISTRICTS[district],
        "band": {"label": band.label, "lower": _two_decimals(band.lower), "upper": _two_decimals(band.upper)},
        "quarter": str(quarter),
        "status": observation.status,
        "tier": shown,
        "note": NOTE,
        "origin": ORIGIN[panel.manifest["synthetic"]],
        "population": POPULATION,
        "limits": LIMITS,
        "price_unit": "EUR/m2",
        "area_unit": "m2",
        "count": observation.count,
        "median": _two_decimals(observation.median) if available else None,
        "mean": _two_decimals(observation.mean) if available else None,
        "sd": _two_decimals(observation.sd) if available else None,
        "message": MESSAGES[shown if available else observation.status],
        "area": _two_decimals(area),
        "illustration_eur": illustrate(observation.median, area) if available else None,
        "attribution": panel.manifest["attribution"],
        "extracted": {
            "extracted_from_utc": panel.manifest["extracted_from_utc"],
            "extracted_to_utc": panel.manifest["extracted_to_utc"],
        },
        "snapshot_sha256": panel.sha256,
        "synthetic": panel.manifest["synthetic"],
    }
