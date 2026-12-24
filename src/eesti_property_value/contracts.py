"""Data contracts for Estonian property value statistics."""

import calendar
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal


class DataError(ValueError):
    """Source data breaks the contract."""


class InputError(ValueError):
    """User input is not usable."""


DISTRICTS = {
    "0176": "Haabersti",
    "0298": "Kesklinn",
    "0339": "Kristiine",
    "0387": "Lasnamäe",
    "0482": "Mustamäe",
    "0524": "Nõmme",
    "0596": "Pirita",
    "0614": "Põhja-Tallinn",
}


@dataclass(frozen=True)
class Band:
    """Area band with its source label."""

    label: str
    lower: Decimal
    upper: Decimal


BANDS = (
    Band("10-29,99", Decimal("10.00"), Decimal("29.99")),
    Band("30-40,99", Decimal("30.00"), Decimal("40.99")),
    Band("41-54,99", Decimal("41.00"), Decimal("54.99")),
    Band("55-69,99", Decimal("55.00"), Decimal("69.99")),
    Band("70-249,99", Decimal("70.00"), Decimal("249.99")),
)


@dataclass(frozen=True, order=True)
class Quarter:
    """Calendar quarter."""

    year: int
    number: int

    def __post_init__(self):
        if type(self.year) is not int or type(self.number) is not int:
            raise DataError("year and quarter number must be whole numbers")
        if not (1000 <= self.year <= 9999 and 1 <= self.number <= 4):
            raise DataError("year must be 1000 to 9999 and quarter number 1 to 4")

    @classmethod
    def parse(cls, text: str) -> "Quarter":
        """Parse text like "2025Q4", "2025 Q4" or "2025q4"."""
        match = re.fullmatch(r"([0-9]{4})\s*[Qq]([1-4])", text.strip())
        if match is None:
            raise InputError(f"{text!r} is not a quarter. Use a form like 2025Q4.")
        if match.group(1).startswith("0"):
            raise InputError("The year must be 1000 or later. Use a form like 2025Q4.")
        return cls(int(match.group(1)), int(match.group(2)))

    def __str__(self) -> str:
        return f"{self.year}Q{self.number}"

    @property
    def source_period(self) -> str:
        """Month range of the quarter as in the source, e.g. "202510-202512"."""
        start = (self.number - 1) * 3 + 1
        return f"{self.year}{start:02d}-{self.year}{start + 2:02d}"

    @property
    def first_day(self) -> date:
        """First calendar day of the quarter."""
        return date(self.year, (self.number - 1) * 3 + 1, 1)

    @property
    def last_day(self) -> date:
        """Last calendar day of the quarter."""
        end_month = self.number * 3
        return date(self.year, end_month, calendar.monthrange(self.year, end_month)[1])


QUARTERS = tuple(Quarter(year, number) for year in range(2018, 2026) for number in range(1, 5))

MINIMUM_PUBLISHED_COUNT = 5
STATUSES = ("available", "suppressed", "no_transactions", "missing")


@dataclass(frozen=True)
class Observation:
    """One district-band-quarter statistics row."""

    district: str
    band: Band
    quarter: Quarter
    status: str
    count: int | None
    median: Decimal | None
    mean: Decimal | None
    sd: Decimal | None

    def __post_init__(self):
        if self.district not in DISTRICTS:
            raise DataError(f"unknown district code: {self.district!r}")
        if self.band not in BANDS:
            raise DataError(f"unknown band: {self.band!r}")
        if not isinstance(self.quarter, Quarter):
            raise DataError(f"not a Quarter: {self.quarter!r}")
        if self.status not in STATUSES:
            raise DataError(f"unknown status: {self.status!r}")
        if self.status == "missing":
            if self.count is not None:
                raise DataError("a missing observation must have count None")
        elif not isinstance(self.count, int) or isinstance(self.count, bool):
            raise DataError("count must be an int unless the status is missing")
        if self.status == "suppressed" and self.count < 1 or self.status == "no_transactions" and self.count != 0:
            raise DataError("count does not fit the status")
        if self.status == "available":
            for name in ("median", "mean", "sd"):
                if not isinstance(getattr(self, name), Decimal):
                    raise DataError(f"{name} must be a Decimal for an available observation")
                if not getattr(self, name).is_finite():
                    raise DataError(f"{name} must be a finite number")
            if self.count < MINIMUM_PUBLISHED_COUNT:
                raise DataError("a price may only be shown for five or more transactions")
            if self.median <= 0 or self.mean <= 0 or self.sd < 0:
                raise DataError("median and mean must be positive and sd must not be negative")
        elif any(getattr(self, name) is not None for name in ("median", "mean", "sd")):
            raise DataError("median, mean and sd are present only for available observations")


def band_for_area(area: Decimal) -> Band:
    """Return the band that contains the given area."""
    if area.is_finite() and area.as_tuple().exponent >= -2:
        for band in BANDS:
            if band.lower <= area <= band.upper:
                return band
    raise InputError(f"No size band contains an area of {area} m².")


_AREA_RE = re.compile(r"[0-9]+(?:[.,][0-9]{1,2})?")


def parse_area(text: str) -> Decimal:
    """Parse an area in square metres, accepting "48.5", "48,5" and padding."""
    cleaned = text.strip()
    if _AREA_RE.fullmatch(cleaned) is None:
        raise InputError(f"{text!r} is not a usable area. Use square metres with at most two decimals, for example 48,5.")
    value = Decimal(cleaned.replace(",", "."))
    if not Decimal("10.00") <= value <= Decimal("249.99"):
        raise InputError(f"The statistics cover areas from 10 to 249,99 m². {value} is outside that range.")
    return value
