"""An invented snapshot in the format of the official source.

Every number comes from the simple formulas below. None is taken from or fitted to real statistics.
`examples/synthetic` holds exactly the bytes that `files` returns.
"""

import hashlib
import json
from pathlib import Path

from eesti_property_value.contracts import BANDS, DISTRICTS, QUARTERS
from eesti_property_value.snapshot import ADAPTER_VERSION, ATTRIBUTION, SCHEMA
from eesti_property_value.source import ENDPOINT, requests_plan

EXTRACTED = "2000-01-01T00:00:00Z"
COUNTS = (0, 3, 5, 12, 19, 20, 35, 49, 50, 80, 140)
VALUE_KEYS = (
    "hindHalve", "hindKeskm", "hindMaks", "hindMed", "hindMin", "pindala", "pindalaKeskm", "summa", "summaMaks",
    "summaMin", "yhikuHindHalve", "yhikuHindKeskm", "yhikuHindMaks", "yhikuHindMed", "yhikuHindMin",
)


def _row(district, label, quarter, count, price):
    hidden = 0 < count < 5
    row = {"arv": count, "geoKood": district, "nimi": label, "peidetud": hidden, "periood": quarter.source_period}
    # Fields the program must ignore get an unmistakable filler value.
    row.update(dict.fromkeys(VALUE_KEYS, None if hidden or not count else "999999.00"))
    if count and not hidden:
        row.update(yhikuHindMed=f"{price}.00", yhikuHindKeskm=f"{price + 11}.50", yhikuHindHalve="100.25")
    return row


def _rows(params):
    periods = params["perioodid"].split(",")
    for d, district in enumerate(DISTRICTS):
        for q, quarter in enumerate(QUARTERS):
            if quarter.source_period not in periods or (d == 6 and q == 0):
                continue  # the second case is a district and quarter without any row
            counts = [COUNTS[(3 * d + 5 * b + q) % len(COUNTS)] for b in range(len(BANDS))]
            for b, band in enumerate(BANDS):
                yield _row(district, band.label, quarter, counts[b], 1000 + 100 * d + 10 * b + q)
            yield _row(district, "KOKKU", quarter, sum(counts), 1111)


def pack(responses, **changes) -> dict[str, bytes]:
    """Return the files of a snapshot with these response bytes and a matching manifest."""
    named = {f"response-{number}.json": raw for number, raw in enumerate(responses, start=1)}
    manifest = {
        "schema": SCHEMA,
        "synthetic": True,
        "source": ENDPOINT,
        "attribution": ATTRIBUTION,
        "adapter_version": ADAPTER_VERSION,
        "extracted_from_utc": EXTRACTED,
        "extracted_to_utc": EXTRACTED,
        "responses": [
            {"file": name, "sha256": hashlib.sha256(raw).hexdigest(), "params": params}
            for (name, raw), params in zip(named.items(), requests_plan(), strict=True)
        ],
        **changes,
    }
    text = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    return {"manifest.json": text.encode("utf-8"), **named}


def files() -> dict[str, bytes]:
    """Return the four files of the invented snapshot."""
    return pack([(json.dumps(list(_rows(params)), separators=(",", ":")) + "\n").encode() for params in requests_plan()])


def save(directory, content=None) -> Path:
    """Write a snapshot into a new directory, for tests."""
    directory = Path(directory)
    directory.mkdir()
    for name, raw in (content or files()).items():
        (directory / name).write_bytes(raw)
    return directory
