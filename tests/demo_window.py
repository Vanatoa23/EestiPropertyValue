"""The invented window snapshot of the demo mode.

Every number comes from the short formula below. None is taken from or fitted to real statistics.
`src/eesti_property_value/demo` holds exactly the bytes that `files` returns. To write them again, from the repository root:
PYTHONPATH=src python -m tests.demo_window
"""

import json
from pathlib import Path

from eesti_property_value import window
from eesti_property_value.contracts import BANDS, DISTRICTS
from tests.synthetic import VALUE_KEYS

DEMO = Path(window.__file__).parent / "demo"
END = "2026-11"
EXTRACTED = "2026-12-02T09:00:00Z", "2026-12-02T09:00:01Z"
COUNTS = (3, 80, 35, 12, 0, 140, 20, 49, 50, 19, 5)
ABSENT = 6, 4  # district and band without a row


def _row(district, label, count, median):
    hidden = 0 < count < 5
    row = {"arv": count, "geoKood": district, "nimi": label, "peidetud": hidden, "periood": None}
    # Fields the program must ignore get an unmistakable filler value.
    row.update(dict.fromkeys(VALUE_KEYS, None if hidden or not count else "999999.00"))
    if count and not hidden:
        row.update(yhikuHindMed=f"{median}.00", yhikuHindKeskm=f"{median + 111}.00", yhikuHindHalve="222.00")
    return row


def _rows():
    for d, district in enumerate(DISTRICTS):
        counts = [COUNTS[(3 * d + 5 * b) % len(COUNTS)] for b in range(len(BANDS)) if (d, b) != ABSENT]
        for b, count in enumerate(counts):
            yield _row(district, BANDS[b].label, count, 1700 + 100 * d + 100 * b)
        yield _row(district, "KOKKU", sum(counts), 1111)


def files() -> dict[str, bytes]:
    """Return the two files of the invented snapshot."""
    response = (json.dumps(list(_rows()), separators=(",", ":")) + "\n").encode()
    manifest = json.loads(window.build_manifest(END, response, *EXTRACTED)) | {"synthetic": True}
    text = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    return {window.MANIFEST_FILE: text.encode("utf-8"), window.RESPONSE_FILE: response}


if __name__ == "__main__":
    DEMO.mkdir(exist_ok=True)
    for name, raw in files().items():
        (DEMO / name).write_bytes(raw)
