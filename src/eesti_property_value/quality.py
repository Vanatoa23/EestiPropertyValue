"""Coverage and provenance report for a verified snapshot."""

from collections import Counter

from .benchmark import ORIGIN, POPULATION, tier
from .contracts import BANDS, DISTRICTS, QUARTERS, STATUSES

TIERS = ("descriptive", "limited", "sparse", "withheld")


def quality_report(panel) -> dict:
    """Count every expected segment once, by status, tier, district, band and year."""
    observations = panel.observations
    statuses = Counter(item.status for item in observations)
    tiers = Counter(tier(item) for item in observations)

    def coverage(groups, key):
        available = Counter(key(item) for item in observations if item.status == "available")
        expected = Counter(key(item) for item in observations)
        return {str(group): {"available": available[group], "expected": expected[group]} for group in groups}

    supported = {item.district for item in observations if tier(item) in ("limited", "descriptive")}
    return {
        "expected_segments": len(DISTRICTS) * len(BANDS) * len(QUARTERS),
        "segments": len(observations),
        "by_status": {name: statuses[name] for name in STATUSES},
        "by_tier": {name: tiers[name] for name in TIERS},
        "by_district": coverage(DISTRICTS.values(), lambda item: DISTRICTS[item.district]),
        "by_band": coverage([band.label for band in BANDS], lambda item: item.band.label),
        "by_year": coverage(sorted({quarter.year for quarter in QUARTERS}), lambda item: item.quarter.year),
        "districts_without_support": [name for code, name in DISTRICTS.items() if code not in supported],
        "synthetic": panel.manifest["synthetic"],
        "origin": ORIGIN[panel.manifest["synthetic"]],
        "population": POPULATION,
        "attribution": panel.manifest["attribution"],
        "extracted_from_utc": panel.manifest["extracted_from_utc"],
        "extracted_to_utc": panel.manifest["extracted_to_utc"],
        "snapshot_sha256": panel.sha256,
        "response_sha256": {response["file"]: response["sha256"] for response in panel.manifest["responses"]},
    }
