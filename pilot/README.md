# Tallinn resale pilot

A local stdio MCP server compares invented flats with the project's bundled invented twelve-month window. No real listings or prices. No snapshot selector, URL input, live lookup, storage of calls, training, billing, web listener or deployment. The client controls its own chat history and logs. Use synthetic inputs only. The skill is guidance for an assistant, not a server-side confirmation mechanism.

## Run locally

From the repository root on Linux with Python 3.13, install the pinned official Python SDK (mcp 1.30.0) and its Linux dependencies in a dedicated environment. Only installation needs registry access.

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r pilot/requirements.txt
PYTHONPATH=src .venv/bin/python -B -m pilot.server
```

A local MCP client launches the last command with the repository root as its working directory and PYTHONPATH set to src. Use [the skill](skill/SKILL.md) with that client. Never send screenshot bytes, links, personal details or listing prose. Have the assistant transcribe invented screenshots and wait for explicit confirmation of district, area and asking price before calling any tool.

* `pilot_status` takes no arguments. It reports the manifest declaration, source attribution, window months (inclusive), extraction timestamps and limits. Data age at extraction is measured from the window's final day. The server refuses non-synthetic manifests.
* `assess_listing` accepts e.g. `{"district":"Kesklinn","area_m2":"50.00","price_eur":90000,"label":"A1"}`. Use a Tallinn district name or code, 10–249.99 m² (integer or decimal string with up to two places), and 1,000–100,000,000 whole euros. An optional anonymous label has one capital ASCII letter and 1–3 digits. Optional condition (unknown, needs_work, standard, renovated), floor (−5 to 100) and year (1000–2026) are recorded only as unpriced field names.
* `rank_listings` takes 1–50 such objects in `listings`. Optional inclusive filters are max_price_eur, min_area_m2, max_area_m2 and districts (1–8 names or codes). Invalid rows refuse the whole call with INVALID_INPUT. Row numbers start at 1. Filter exclusions and reasons come separately from insufficient evidence. Matches use “asking price against the group”, lowest exact asking/reference first, preserving input order for ties.

## Interpretation

Always return a null individual estimate with reason INSUFFICIENT_EVIDENCE. Comparison groups include new builds. No changes for condition, floor, year or market movement. Late registrations and revisions can change the data. Use only the exact district and size band. A published median with at least five sales gives area_reference in euros (median EUR/m² times area). At 5–19 sales show only sparse evidence without a gap or ranking. From 20 sales show the percentage gap and permit ranking (limited until 50, then descriptive). Positive published SD permits a signed distance in SDs and, if the lower amount rounds to at least 1 euro, the two amounts below. Otherwise show band_reason. Missing SD does not affect a valid median comparison.

For the bundled Kesklinn example the invented median is €2,000/m², SD €222/m² and count 35. The €1,800/m² ask is −10.0% or −0.90 SD from the median. Reference €100,000. **€88,900–€111,100 group dispersion band (median ± one published standard deviation; unknown coverage), not individual value**. A low ratio does not establish a bargain.

Compute with exact fractions from decimal inputs, rounding once, halves away from zero. Whole euro amounts and counts are integers. Decimal outputs are strings with two places for area, unit prices and SD distance and one for percent. Unavailable numbers are null.

## Verify

On Linux with user network namespaces enabled, after installation, from the repository root run

```sh
export PATH="$PWD/.venv/bin:$PATH"
python tests/offline.py python -m unittest discover -s tests -t . -v
python tests/offline.py python -m unittest pilot.test_server -v
```

The first suite includes the dependency-free comparisons in tests/test_assist.py. The separate SDK test launches a guarded stdio child and checks a simulated confirmed screenshot and six supplied rows. [Parity cases](parity_cases.json) use the demo manifest. Each optional group replaces the exact matching cell for the case only. The first assessment uses invented SD €300/m², producing **€85,000–€115,000 group dispersion band (median ± one published standard deviation; unknown coverage), not individual value** and −0.67 SD. Refusals encode the fixed MCP error text under error. The [amendment 2 cases](parity_cases_a2.json) replace every size band in each named district for that case. Keep these full expected results unchanged when testing another adapter.

## Sites adapter

[pilot/sites](sites) answers the same three tools with the same results over HTTP, in the form that a Cloudflare-type Worker runs: `POST /mcp`, MCP 2026-07-28 only, stateless, one JSON answer per request. It holds only the invented window, copied into `data.json`, and does not start with data that is not declared synthetic. It is code only. Nothing here configures or deploys it.

**The adapter has no protection of its own: no sign-in, no access list, no rate limit.** Sites checks access before it passes a request on. Do not run the adapter anywhere else. It never reads the identity headers that Sites adds.

It accepts slightly different input than the local server. `90000.0` counts as `90000`, a district name that matches only through rare letters such as ſ is refused, and a field named `__proto__` may be dropped.

With Node 22, install once in pilot/sites (only this needs registry access), then build and test on Linux:

```sh
npm ci --ignore-scripts
python3 ../../tests/offline.py npm test
```

`npm run build` writes the two files of a later private Site to `dist/`, which stays out of Git, and fails if one differs from the expected bytes. [HANDOFF.md](sites/HANDOFF.md) says what is tested, what is not known and what must happen before and after a deployment. Nothing is deployed.

`pilot.test_server` above also checks that `data.json` is exactly what `PYTHONPATH=src python -m pilot.sites.make_data` writes. Change the demo window or the tool list only together with that file.
