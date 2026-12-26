"""Write data.json: the invented window and the tool definitions of the local pilot for the Sites adapter.

From the repository root, with the packages of pilot/requirements.txt:
PYTHONPATH=src python -m pilot.sites.make_data
"""

import asyncio
import json
from pathlib import Path

from mcp import types

from eesti_property_value import assist, window
from pilot import server

TARGET = Path(__file__).with_name("data.json")


def _text(number):
    return None if number is None else str(number)


def build() -> bytes:
    """Return the exact content of data.json. The tools are those that the local server lists."""
    snapshot = window.load(Path(window.__file__).parent / "demo")
    listed = asyncio.run(server.make_server(snapshot).request_handlers[types.ListToolsRequest](None))
    data = {
        "status": assist.pilot_status(snapshot),
        "rows": [
            {"district": item.district, "band": item.band.label, "status": item.status, "count": item.count,
             "median": _text(item.median), "sd": _text(item.sd)}
            for item in snapshot.observations
        ],
        "tools": [tool.model_dump(mode="json", by_alias=True, exclude_none=True) for tool in listed.root.tools],
    }
    return (json.dumps(data, indent=1) + "\n").encode("ascii")


def main(target=TARGET):
    target.write_bytes(build())


if __name__ == "__main__":
    main()
