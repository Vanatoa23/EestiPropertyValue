"""Run separately with the pinned SDK and the repository's offline guard."""

import json
import sys
import unittest
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from tests import offline
from tests.demo_window import DEMO
from eesti_property_value import screen, window
from pilot import server

ROOT = Path(__file__).resolve().parents[1]
# Invented screenshot transcribed and checked against the supplied example.
CONFIRMED = dict(label="A1", district="Kesklinn", area_m2=50, price_eur=90000)


class StartupTest(unittest.TestCase):
    def test_requires_literal_synthetic_true(self):
        snapshot = window.load(DEMO)
        for value in (False, None, 1, "true"):
            with self.subTest(synthetic=value), patch.object(server, "Server") as constructor:
                candidate = replace(snapshot, manifest=snapshot.manifest | {"synthetic": value})
                with self.assertRaises(ValueError):
                    server.make_server(candidate)
                constructor.assert_not_called()
        self.assertIs(snapshot.manifest["synthetic"], True)
        self.assertIsInstance(server.make_server(snapshot), server.Server)


class StdioTest(unittest.IsolatedAsyncioTestCase):
    async def test_stdio(self):
        offline.require_isolation()
        # Guard both processes. Run the actual entry point with no input file or URL.
        guard = offline.guard()
        self.addCleanup(setattr, guard, "active", False)
        params = StdioServerParameters(
            command=sys.executable, cwd=ROOT, env={"PYTHONPATH": str(ROOT / "src")},
            args=["-B", "-c", "import asyncio; from tests import offline; "
                  "loop = asyncio.new_event_loop(); offline.protect(); "
                  "from pilot.server import main; loop.run_until_complete(main()); loop.close()"],
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            tools = (await client.list_tools()).tools
            self.assertEqual({tool.name for tool in tools}, {"pilot_status", "assess_listing", "rank_listings"})
            self.assertTrue(all(tool.annotations.readOnlyHint and not tool.annotations.openWorldHint for tool in tools))
            status = (await client.call_tool("pilot_status", {})).structuredContent
            self.assertTrue(status["synthetic"])
            result = await client.call_tool("assess_listing", CONFIRMED)
            row = result.structuredContent
            self.assertEqual(json.loads(result.content[0].text), row)
            # Demo Kesklinn has 35 sales, median 2000, SD 222. 50 × 222 = 11100.
            self.assertEqual((row["count"], row["area_reference"], row["diff_pct"], row["distance_sd"]),
                             (35, 100000, "-10.0", "-0.90"))
            band = row["group_dispersion_band"]
            self.assertEqual((band["low_eur"], band["high_eur"]), (88900, 111100))
            cases = json.loads((ROOT / "pilot/parity_cases.json").read_text(encoding="utf-8"))
            batch = next(c for c in cases if c["tool"] == "rank_listings" and "group" not in c)
            self.assertEqual(batch["arguments"]["listings"][0], CONFIRMED)
            ranked = (await client.call_tool("rank_listings", batch["arguments"])).structuredContent
            self.assertEqual(ranked, batch["expected"])
            self.assertEqual([r["row"] for r in ranked["matches"]], [2, 1, 6])
            self.assertEqual([r["row"] for r in ranked["insufficient_evidence"]], [3, 4])
            self.assertEqual(ranked["excluded"], [{"row": 5, "label": None, "reasons": ["max_price_eur"]}])
            listing = screen.Listing(1, "A1", "0298", Decimal(50), 90000)
            original = screen.screen(window.load(DEMO), [listing])["rows"][0]
            self.assertEqual(row["diff_pct"], original["diff_pct"])
            for name, args in [("pilot_status", {"secret": 1}), ("assess_listing", CONFIRMED | {"label": "secret"}),
                               ("rank_listings", {"listings": [CONFIRMED, {"secret": True}]}),
                               ("rank_listings", {}), ("secret", {})]:
                error = await client.call_tool(name, args)
                self.assertTrue(error.isError)
                self.assertEqual(error.content[0].text, "INVALID_INPUT")
                self.assertNotIn("secret", str(error))
        self.assertFalse(guard.blocked)
