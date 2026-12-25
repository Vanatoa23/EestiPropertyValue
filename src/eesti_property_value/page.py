"""Render the results page as one HTML document."""

import base64
import hashlib
import json
import re
from pathlib import Path

from .benchmark import LIMITS, MESSAGES, NOTE, ORIGIN, POPULATION, _two_decimals, tier
from .contracts import BANDS, DISTRICTS, QUARTERS, DataError
from .source import ENDPOINT

TITLE = "Tallinn apartment sale prices"
BANNER = ('<p id="synthetic" class="synthetic"><strong>Invented data.</strong> '
          'These numbers were made up for testing. They are not real prices.</p>')
MARKERS = ("POLICY", "BANNER", "TITLE", "STYLE", "DATA", "SCRIPT")


def _read(name):
    """Read one web file next to this module as ASCII text with universal newlines."""
    try:
        return (Path(__file__).parent / "web" / name).read_text(encoding="ascii")
    except UnicodeDecodeError as error:
        raise DataError(f"web/{name} is not ASCII text.") from error


def _digest(text):
    """Return the base64 SHA-256 of the exact text between the tags."""
    return base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")


def _cell(observation):
    available = observation.status == "available"
    return {
        "status": observation.status,
        "tier": tier(observation),
        "count": observation.count,
        "median": _two_decimals(observation.median) if available else None,
        "mean": _two_decimals(observation.mean) if available else None,
        "sd": _two_decimals(observation.sd) if available else None,
    }


def _data(panel):
    """Return the embedded data of the page in the fixed order of the contract."""
    manifest = panel.manifest
    return {
        "schema": 1,
        "synthetic": manifest["synthetic"],
        "attribution": manifest["attribution"],
        "endpoint": ENDPOINT,
        "extracted_from_utc": manifest["extracted_from_utc"],
        "extracted_to_utc": manifest["extracted_to_utc"],
        "snapshot_sha256": panel.sha256,
        "note": NOTE,
        "population": POPULATION,
        "limits": LIMITS,
        "messages": MESSAGES,
        "districts": [{"code": code, "name": name} for code, name in DISTRICTS.items()],
        "bands": [{"lower": _two_decimals(band.lower), "upper": _two_decimals(band.upper)} for band in BANDS],
        "quarters": [str(quarter) for quarter in QUARTERS],
        "cells": [
            [[_cell(panel.get(code, band, quarter)) for quarter in QUARTERS] for band in BANDS]
            for code in DISTRICTS
        ],
    }


def _json(panel):
    """Return the data as compact ASCII JSON with <, > and & written as escapes."""
    text = json.dumps(_data(panel), ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _fill(template, values):
    """Replace every marker in one pass, so inserted text is never searched again."""
    for name in MARKERS:
        if template.count(f"%%{name}%%") != 1:
            raise DataError(f"the page template must hold %%%%{name}%%%% exactly once.")

    def substitute(match):
        name = match.group(1)
        if name not in values:
            raise DataError(f"unknown page template marker {match.group(0)}.")
        return values[name]

    return re.sub(r"%%([^%]+)%%", substitute, template)


def render(panel) -> str:
    """Return the whole page as one ASCII document with LF line ends and one final newline."""
    style = _read("page.css")
    script = _read("logic.js") + "\n" + _read("app.js")
    synthetic = panel.manifest["synthetic"]
    origin = f'<p id="origin" class="origin">{ORIGIN[synthetic]}</p>'
    banner = "\n".join(part for part in (BANNER if synthetic else "", origin) if part)
    values = {
        "POLICY": (f"default-src 'none'; style-src 'sha256-{_digest(style)}'; "
                   f"script-src 'sha256-{_digest(script)}'; base-uri 'none'; form-action 'none'"),
        "BANNER": banner,
        "TITLE": ("Invented data: " if synthetic else "") + TITLE,
        "STYLE": style,
        "DATA": _json(panel),
        "SCRIPT": script,
    }
    document = _fill(_read("page.html"), values)
    if not document.isascii():
        raise DataError("the page is not ASCII.")
    return document.rstrip("\n") + "\n"
