"""Build the static results explorer from a verified snapshot."""

import hashlib
import json
import pathlib
import shutil

from .benchmark import benchmark, tier
from .contracts import BANDS, DISTRICTS, QUARTERS, DataError

WEB = pathlib.Path(__file__).with_name("web")
PAGE_FILES = ("index.html", "style.css", "logic.js", "app.js")


def page_data(panel):
    """Return everything the page shows, with exact decimals kept as strings."""
    manifest = panel.manifest
    hashes = "\n".join(response["sha256"] for response in manifest["responses"])

    def cell(district, band, quarter):
        observation = panel.get(district, band, quarter)
        result = benchmark(panel, district, band.lower, quarter)
        return {
            "tier": tier(observation),
            "message": result["message"],
            "count": observation.count,
            **{key: result[key] for key in ("median", "mean", "sd")},
        }

    return {
        "schema": 1,
        "synthetic": manifest["synthetic"],
        "attribution": manifest["attribution"],
        "extracted": manifest["extracted_to_utc"],
        "fingerprint": hashlib.sha256(hashes.encode("ascii")).hexdigest(),
        "districts": [{"code": code, "name": name} for code, name in DISTRICTS.items()],
        "bands": [{"lower": str(band.lower), "upper": str(band.upper)} for band in BANDS],
        "quarters": [str(quarter) for quarter in QUARTERS],
        "cells": [
            [[cell(district, band, quarter) for quarter in QUARTERS] for band in BANDS] for district in DISTRICTS
        ],
    }


def build(panel, out_dir):
    """Write the page and its data to a new or empty directory and return the page path."""
    out_dir = pathlib.Path(out_dir)
    if out_dir.exists() and (not out_dir.is_dir() or any(out_dir.iterdir())):
        raise DataError(f"The output location {out_dir} already exists and is not an empty directory.")
    text = json.dumps(page_data(panel), separators=(",", ":"), allow_nan=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in PAGE_FILES:
        shutil.copyfile(WEB / name, out_dir / name)
    (out_dir / "data.js").write_text(f"window.EPV_DATA = {text};\n", encoding="ascii", newline="\n")
    return out_dir / "index.html"
