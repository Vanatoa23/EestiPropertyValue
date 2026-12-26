"""Synthetic Tallinn pilot. One bundled window, stdio only."""

import asyncio
import logging
from pathlib import Path

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from eesti_property_value import assist, window
from eesti_property_value.contracts import DISTRICTS, InputError

DISTRICT = {"type": "string", "maxLength": 32, "description": ", ".join(DISTRICTS.values())}
AREA = {"oneOf": [
    {"type": "integer", "minimum": 10, "maximum": 249},
    {"type": "string", "maxLength": 6, "pattern": r"^[0-9]{2,3}([.,][0-9]{1,2})?$"},
], "description": "10–249.99 m². Use a string for fractional areas."}
PRICE = {"type": "integer", "minimum": 1000, "maximum": 100_000_000}
LISTING = {
    "type": "object", "additionalProperties": False, "required": list(assist.REQUIRED),
    "properties": {
        "district": DISTRICT, "area_m2": AREA, "price_eur": PRICE,
        "label": {"type": "string", "pattern": "^[A-Z][0-9]{1,3}$"},
        "condition": {"type": "string", "enum": list(assist.CONDITIONS)},
        "floor": {"type": "integer", "minimum": -5, "maximum": 100},
        "year": {"type": "integer", "minimum": 1000, "maximum": 2026},
    },
}
BATCH = {
    "type": "object", "additionalProperties": False, "required": ["listings"],
    "properties": {
        "listings": {"type": "array", "items": LISTING, "minItems": 1, "maxItems": 50},
        "max_price_eur": PRICE, "min_area_m2": AREA, "max_area_m2": AREA,
        "districts": {"type": "array", "items": DISTRICT, "minItems": 1, "maxItems": len(DISTRICTS)},
    },
}
TOOLS = {
    "pilot_status": (assist.pilot_status, {"type": "object", "properties": {}, "additionalProperties": False},
                     "Show synthetic source, dates and limits."),
    "assess_listing": (assist.assess_listing, LISTING, "Compare one confirmed asking price with its synthetic group."),
    "rank_listings": (assist.rank_listings, BATCH, "Order confirmed synthetic rows by asking price against the group."),
}


def make_server(snapshot):
    if snapshot.manifest["synthetic"] is not True:
        raise ValueError("Synthetic window required")
    server = Server("tallinn-synthetic")

    @server.list_tools()
    async def list_tools():
        return [
            types.Tool(name=name, description=description, inputSchema=schema,
                       annotations=types.ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                                         idempotentHint=True, openWorldHint=False))
            for name, (_, schema, description) in TOOLS.items()
        ]

    # The SDK's default schema errors quote submitted values. Use the core's
    # stricter checks and return only fixed error codes at the tool boundary.
    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        try:
            function, schema, _ = TOOLS[name]
            if not arguments.keys() <= schema["properties"].keys():
                raise InputError
            return function(snapshot, **arguments)
        except (InputError, TypeError, KeyError):
            code = "INVALID_INPUT"
        except Exception:
            code = "UNAVAILABLE"
        return types.CallToolResult(isError=True, content=[types.TextContent(type="text", text=code)])

    return server


async def main():
    logging.disable(logging.CRITICAL)  # SDK diagnostics can contain untrusted text.
    server = make_server(window.load(Path(window.__file__).parent / "demo"))
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
