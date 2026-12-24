"""Snapshot writer and loader for extracted source responses."""

import contextlib
import hashlib
import json
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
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


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def require_empty(out_dir):
    """Refuse a location that already holds anything."""
    out_dir = Path(out_dir)
    if out_dir.exists() and (not out_dir.is_dir() or any(out_dir.iterdir())):
        raise DataError(f"The output location {out_dir} already exists and is not an empty directory.")


def _make_directories(directory, made):
    """Create a directory and its parents, noting in made only those that did not exist before."""
    for path in reversed((directory, *directory.parents)):
        try:
            path.mkdir()
        except OSError:
            if not path.is_dir():
                raise
        else:
            made.append(path)


def _remove_empty(directories):
    """Remove directories created here, newest first; the system refuses this for any that is not empty."""
    for path in reversed(directories):
        with contextlib.suppress(OSError):
            path.rmdir()


def require_writable(out_dir):
    """Refuse a location that cannot hold a snapshot, so that nothing is downloaded in vain.

    This creates and removes the same directory as write does, and a file with a longer name.
    The random part makes sure that the removed file is not someone else's.
    """
    out_dir = Path(out_dir)
    require_empty(out_dir)
    made = []
    try:
        _make_directories(out_dir, made)
        probe = out_dir / f"check-{secrets.token_hex(8)}"
        open(probe, "xb").close()
        probe.unlink()
    except OSError as error:
        raise DataError(f"The output location {out_dir} cannot be written.") from error
    finally:
        _remove_empty(made)


def _create(path, content, created):
    """Write a new file and note it in created; a file that already exists is an error.

    After a failure the file stays, but empty: only the open file is certain to be ours, the name is not.
    """
    with open(path, "xb", buffering=0) as file:
        created.append(path)
        try:
            rest = memoryview(content)
            while rest:
                rest = rest[file.write(rest):]
        except BaseException:
            with contextlib.suppress(OSError):
                file.truncate(0)
            raise


def write(out_dir, responses, extracted_from, extracted_to, synthetic) -> Path:
    """Write responses and manifest into a new or empty directory.

    Another program may use the directory at the same time. Therefore every file is created only if
    its name is free, and no file is ever replaced or deleted, not even after a failure. The manifest
    comes last, and without a complete one nothing loads, so what is left never looks like a snapshot.
    """
    out_dir = Path(out_dir)
    require_empty(out_dir)
    created, made = [], []
    try:
        _make_directories(out_dir, made)
        entries = []
        for index, (params, raw) in enumerate(responses, start=1):
            name = f"response-{index}.json"
            _create(out_dir / name, raw, created)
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
        _create(out_dir / "manifest.json", text.encode("utf-8"), created)
    except BaseException as error:
        _remove_empty(made)
        if created and isinstance(error, OSError):
            reason = f"{error.strerror or error}. The snapshot in {out_dir} is incomplete; use another directory."
            raise type(error)(error.errno, reason) from error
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
    require_prices(observations)
    return Panel(manifest, tuple(observations))
