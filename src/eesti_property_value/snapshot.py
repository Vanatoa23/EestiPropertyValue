"""Loader for snapshots of extracted source responses."""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .contracts import BANDS, DISTRICTS, QUARTERS, DataError, Observation
from .source import ENDPOINT, no_duplicate_keys, parse_response, require_prices, requests_plan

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


@dataclass(frozen=True)
class Panel:
    """A validated snapshot in memory."""

    manifest: dict
    observations: tuple
    sha256: str

    def __post_init__(self):
        object.__setattr__(self, "_index", {
            (obs.district, obs.band, obs.quarter): obs for obs in self.observations
        })

    def get(self, district, band, quarter) -> Observation:
        """Return the observation for one district, band and quarter."""
        return self._index[(district, band, quarter)]


def _load_manifest(directory: Path) -> tuple:
    try:
        raw = (directory / "manifest.json").read_bytes()
    except OSError as exc:
        raise DataError(f"cannot read manifest.json: {exc}") from exc
    digest = hashlib.sha256(raw).hexdigest()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise DataError("manifest.json is not valid UTF-8") from None
    try:
        manifest = json.loads(text, object_pairs_hook=no_duplicate_keys)
    except DataError:
        raise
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
    for number, entry in enumerate(responses, start=1):
        if not isinstance(entry, dict) or set(entry) != _RESPONSE_KEYS:
            raise DataError("each response entry must have exactly file, sha256 and params")
        if entry["file"] != f"response-{number}.json":
            raise DataError(f"response {number} must be stored as response-{number}.json")
        if not isinstance(entry["sha256"], str) or _SHA256_RE.fullmatch(entry["sha256"]) is None:
            raise DataError(f"sha256 must be 64 lowercase hex characters, got {entry['sha256']!r}")
        if not isinstance(entry["params"], dict):
            raise DataError("params must be an object")
    return manifest, digest


def load(directory: Path) -> Panel:
    """Validate a snapshot directory and return its panel."""
    directory = Path(directory)
    manifest, sha256 = _load_manifest(directory)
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
    require_prices(observations)
    if not manifest["synthetic"]:
        latest = max(obs.quarter for obs in observations if obs.status != "missing")
        extracted = datetime.strptime(manifest["extracted_from_utc"], "%Y-%m-%dT%H:%M:%SZ").date()
        if extracted <= latest.last_day:
            raise DataError(
                f"the manifest says official data was extracted on {extracted:%Y-%m-%d}, before the end of "
                f"{latest}, the latest quarter with data"
            )
    return Panel(manifest, tuple(observations), sha256)
