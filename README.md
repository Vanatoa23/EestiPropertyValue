# EestiPropertyValue

Research on residential property prices in Estonia, starting with one narrow question: **what did apartments
in each Tallinn district actually sell for, per square metre, in a given quarter?**

> **This is not a valuation tool.** The first release (evidence level E1) shows official statistics about
> groups of past sales. It does not estimate what an individual apartment is worth, and no accuracy figure is claimed.

## What the evidence allows

| Level | Deliverable | What may be claimed | Status |
|---|---|---|---|
| E0 | Synthetic fixtures and tests | The software behaves as specified | Next |
| E1 | Official statistics by district, size band and quarter | An observed market benchmark | Next, first release target |
| E2 | Forecasts of future aggregate statistics | An estimated segment benchmark | Not started |
| E3 | Property-level model on lawful individual sales | An estimated sale-price range | Blocked: no lawful individual sales data |

Finding underpriced listings needs E3 **and** documented permission to access listings. Neither exists today.

## Documents

- [Sources and usage rights](docs/sources.md)
- [Architecture and data contract](docs/architecture.md)
- [Methodology](docs/methodology.md)
- [Evaluation protocol](docs/evaluation.md)
- [Limitations](docs/limitations.md)

## Use it

Needs Python 3.13 and nothing else. From the repository root:

```bash
export PYTHONPATH=src        # PowerShell: $env:PYTHONPATH = "src"
python -m eesti_property_value synthetic --out out/demo             # invented data, offline
python -m eesti_property_value extract --out data/snapshot          # official data, three requests
python -m eesti_property_value validate --snapshot data/snapshot    # verify hashes, report coverage
python -m eesti_property_value benchmark --snapshot data/snapshot --district Mustamäe --area 48,5 --quarter 2025Q4
python -m eesti_property_value explore --snapshot data/snapshot --out out/explorer
```

The last command builds a page that works offline. Open `out/explorer/index.html` in a browser. Use `out/demo` as the
snapshot to try it with invented data; the page then says so.

The source corrects past data, so two extractions can differ. Keep the snapshot directory to reproduce a result.
`data/` and `out/` are ignored by Git.

## Attribution

Transaction statistics: Land and Spatial Development Board (Maa- ja Ruumiamet), transaction database.
No source data is stored in this repository. No licence has been chosen for the code yet.
