"""Snapshot writer and loader for extracted source responses."""

import contextlib
import hashlib
import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .contracts import BANDS, DISTRICTS, QUARTERS, DataError, Observation
from .source import ENDPOINT, no_duplicate_keys, parse_response, requests_plan

ATTRIBUTION = "Land and Spatial Development Board (Maa- ja Ruumiamet), transaction database"
SCHEMA = 1
ADAPTER_VERSION = "1"
SEGMENT_COUNT = len(DISTRICTS) * len(BANDS) * len(QUARTERS)

_MANIFEST_KEYS = frozenset({
    "schema", "synthetic", "source", "attribution", "adapter_version",
    "extracted_from_utc", "extracted_to_utc", "responses",
})
_RESPONSE_KEYS = frozenset({"file", "sha256", "params"})
_ISO_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def require_empty(out_dir):
    """Refuse a location that already holds anything."""
    out_dir = Path(out_dir)
    if out_dir.exists() and (not out_dir.is_dir() or any(out_dir.iterdir())):
        raise DataError(f"The output location {out_dir} already exists and is not an empty directory.")


def write(out_dir, responses, extracted_from, extracted_to, synthetic) -> Path:
    """Write responses and manifest to a temporary sibling directory, then rename."""
    out_dir = Path(out_dir)
    require_empty(out_dir)
    new_parents = [parent for parent in out_dir.parents if not parent.exists()]
    tmp = None
    try:
        out_dir.parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix=out_dir.name + ".", dir=out_dir.parent))
        entries = []
        for index, (params, raw) in enumerate(responses, start=1):
            name = f"response-{index}.json"
            (tmp / name).write_bytes(raw)
            entries.append({
                "file": name,
                "sha256": hashlib.sha256(raw).hexdigest(),
                "params": params,
            })
        manifest = {
            "schema": SCHEMA,
            "synthetic": bool(synthetic),
            "source": ENDPOINT,
            "attribution": ATTRIBUTION,
            "adapter_version": ADAPTER_VERSION,
            "extracted_from_utc": _iso(extracted_from),
            "extracted_to_utc": _iso(extracted_to),
            "responses": entries,
        }
        text = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
        (tmp / "manifest.json").write_text(text, encoding="utf-8", newline="\n")
        if out_dir.exists():
            out_dir.rmdir()
        os.rename(tmp, out_dir)
    except BaseException:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
        for parent in new_parents:
            with contextlib.suppress(OSError):
                parent.rmdir()
        raise
    return out_dir


@dataclass(frozen=True)
class Panel:
    """A validated snapshot in memory."""

    manifest: dict
    observations: tuple

    def __post_init__(self):
        object.__setattr__(self, "_index", {
            (obs.district, obs.band, obs.quarter): obs for obs in self.observations
        })

    def get(self, district, band, quarter) -> Observation:
        """Return the observation for one district, band and quarter."""
        return self._index[(district, band, quarter)]


def _load_manifest(directory: Path) -> dict:
    try:
        raw = (directory / "manifest.json").read_bytes()
    except OSError as exc:
        raise DataError(f"cannot read manifest.json: {exc}") from exc
    try:
        manifest = json.loads(raw, object_pairs_hook=no_duplicate_keys)
    except DataError as exc:
        raise DataError(f"manifest.json: {exc}") from exc
    except (ValueError, RecursionError) as exc:
        raise DataError(f"manifest.json is not valid JSON: {exc}") from exc
    if not isinstance(manifest, dict) or set(manifest) != _MANIFEST_KEYS:
        raise DataError("manifest must be an object with exactly the contract keys")
    schema = manifest["schema"]
    if not isinstance(schema, int) or isinstance(schema, bool) or schema != SCHEMA:
        raise DataError(f"schema must be the integer {SCHEMA}, got {schema!r}")
    if not isinstance(manifest["synthetic"], bool):
        raise DataError("synthetic must be a JSON boolean")
    if manifest["source"] != ENDPOINT:
        raise DataError(f"source must be {ENDPOINT!r}")
    if manifest["attribution"] != ATTRIBUTION:
        raise DataError(f"attribution must be {ATTRIBUTION!r}")
    if manifest["adapter_version"] != ADAPTER_VERSION:
        raise DataError(f"adapter_version must be {ADAPTER_VERSION!r}")
    for key in ("extracted_from_utc", "extracted_to_utc"):
        value = manifest[key]
        if not isinstance(value, str) or _ISO_RE.fullmatch(value) is None:
            raise DataError(f"{key} must be an ISO timestamp ending in Z, got {value!r}")
        try:
            datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
        except ValueError as exc:
            raise DataError(f"{key} is not a real timestamp: {value!r}") from exc
    if manifest["extracted_from_utc"] > manifest["extracted_to_utc"]:
        raise DataError("the extraction ends before it starts")
    responses = manifest["responses"]
    if not isinstance(responses, list) or not responses:
        raise DataError("responses must be a non-empty list")
    for entry in responses:
        if not isinstance(entry, dict) or set(entry) != _RESPONSE_KEYS:
            raise DataError("each response entry must have exactly file, sha256 and params")
        name = entry["file"]
        if (not isinstance(name, str) or not name or "/" in name or "\\" in name
                or name in (".", "..") or Path(name).name != name):
            raise DataError(f"response file name must be a plain name inside the directory, got {name!r}")
        if not isinstance(entry["sha256"], str) or _SHA256_RE.fullmatch(entry["sha256"]) is None:
            raise DataError(f"sha256 must be 64 lowercase hex characters, got {entry['sha256']!r}")
        if not isinstance(entry["params"], dict):
            raise DataError("params must be an object")
    return manifest


def load(directory: Path) -> Panel:
    """Validate a snapshot directory and return its panel."""
    directory = Path(directory)
    manifest = _load_manifest(directory)
    plan = requests_plan()
    responses = manifest["responses"]
    if len(responses) != len(plan):
        raise DataError(f"manifest must list exactly {len(plan)} responses, got {len(responses)}")
    observations = []
    for index, entry in enumerate(responses):
        if entry["params"] != plan[index]:
            raise DataError(f"response {index + 1} params do not match the request plan")
        path = directory / entry["file"]
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise DataError(f"cannot read {entry['file']}: {exc}") from exc
        digest = hashlib.sha256(raw).hexdigest()
        if digest != entry["sha256"]:
            raise DataError(f"sha256 mismatch for {entry['file']}")
        observations.extend(parse_response(raw, entry["params"]))
    segments = {(obs.district, obs.band, obs.quarter) for obs in observations}
    if len(segments) != SEGMENT_COUNT or len(observations) != SEGMENT_COUNT:
        raise DataError(f"snapshot must contain exactly {SEGMENT_COUNT} unique segments, got {len(segments)}")
    return Panel(manifest, tuple(observations))
