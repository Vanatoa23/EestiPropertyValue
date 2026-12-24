"""Build the static results explorer from a verified snapshot."""

import hashlib
import json
import pathlib
import shutil

from .benchmark import benchmark, tier
from .contracts import BANDS, DISTRICTS, QUARTERS
from .snapshot import new_directory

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
    text = json.dumps(page_data(panel), separators=(",", ":"), allow_nan=False)
    with new_directory(out_dir) as tmp:
        for name in PAGE_FILES:
            shutil.copyfile(WEB / name, tmp / name)
        (tmp / "data.js").write_text(f"window.EPV_DATA = {text};\n", encoding="ascii", newline="\n")
    return pathlib.Path(out_dir) / "index.html"
