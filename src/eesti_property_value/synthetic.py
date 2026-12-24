"""Invented data in the source's raw format, for tests and demonstrations.

Every number comes from the simple formulas below. None is taken from or fitted to real statistics.
"""

import json
from datetime import datetime, timezone

from .contracts import BANDS, DISTRICTS, QUARTERS
from .snapshot import write
from .source import requests_plan

EXTRACTED = datetime(2000, 1, 1, tzinfo=timezone.utc)
COUNTS = (0, 3, 5, 12, 19, 20, 35, 49, 50, 80, 140)
VALUE_KEYS = (
    "hindHalve", "hindKeskm", "hindMaks", "hindMed", "hindMin", "pindala", "pindalaKeskm", "summa", "summaMaks",
    "summaMin", "yhikuHindHalve", "yhikuHindKeskm", "yhikuHindMaks", "yhikuHindMed", "yhikuHindMin",
)


def _row(district, label, quarter, count, price):
    hidden = 0 < count < 5
    row = {"arv": count, "geoKood": district, "nimi": label, "peidetud": hidden, "periood": quarter.source_period}
    # Fields the product must ignore get an unmistakable filler value.
    row.update(dict.fromkeys(VALUE_KEYS, None if hidden or not count else "999999.00"))
    if count and not hidden:
        row.update(yhikuHindMed=f"{price}.00", yhikuHindKeskm=f"{price + 11}.50", yhikuHindHalve="100.25")
    return row


def _rows(params):
    districts = params["ovKood"].split(",")
    periods = params["perioodid"].split(",")
    for d, district in enumerate(DISTRICTS):
        for q, quarter in enumerate(QUARTERS):
            if district not in districts or quarter.source_period not in periods:
                continue
            if d == 6 and q == 0:
                continue  # one district-quarter that the source does not list at all
            counts = [COUNTS[(3 * d + 5 * b + q) % len(COUNTS)] for b in range(len(BANDS))]
            for b, band in enumerate(BANDS):
                yield _row(district, band.label, quarter, counts[b], 1000 + 100 * d + 10 * b + q)
            yield _row(district, "KOKKU", quarter, sum(counts), 1111)


def write_synthetic(out_dir):
    """Write a complete synthetic snapshot."""
    responses = [(params, json.dumps(list(_rows(params))).encode("utf-8")) for params in requests_plan()]
    return write(out_dir, responses, EXTRACTED, EXTRACTED, synthetic=True)
