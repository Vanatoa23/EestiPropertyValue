# EestiPropertyValue

Research on residential property prices in Estonia, starting with one narrow question: **what did apartments
in each Tallinn district actually sell for, per square metre, in a given quarter?**

> **This is not a valuation tool.** It shows published statistics about groups of past sales. It does not estimate
> what an individual apartment is worth, and no accuracy figure is claimed.

## What the evidence allows

| Level | Deliverable | What may be claimed | Status |
|---|---|---|---|
| E0 | Invented data and tests | The software behaves as specified | This repository |
| E1 | Official statistics by district, size band and quarter | An observed market benchmark | Reader exists; not released. Official data is not supplied here |
| E2 | Forecasts of future aggregate statistics | An estimated segment benchmark | Not started |
| E3 | Property-level model on lawful individual sales | An estimated sale-price range | Blocked: no lawful individual sales data |

Finding underpriced listings needs E3 **and** documented permission to access listings. Neither exists today.

## Try it

Needs Python 3.13 and nothing else. The program works offline and only reads: it never downloads, writes or deletes
anything. From the repository root:

```bash
export PYTHONPATH=src        # PowerShell: $env:PYTHONPATH = "src"
python -m eesti_property_value validate --snapshot examples/synthetic
python -m eesti_property_value benchmark --snapshot examples/synthetic --district Mustamäe --area 48,5 --quarter 2025Q4
python -m eesti_property_value page --snapshot examples/synthetic > tallinn.html
```

`examples/synthetic` holds **invented numbers**, and every text result names the origin on its own line: line two,
after the synthetic-data warning, for invented data, line one for official data. On the page the origin line stands
above the heading, after the banner when there is one. Add `--json` for machine-readable output; it belongs to
`validate` and `benchmark` only. The program reads any snapshot in the
[documented format](docs/architecture.md#snapshot), but this version cannot create one from the official source.

Open `tallinn.html` in a browser. Use a new file name, because the shell empties an existing file even when the
command fails. The exit code is the one in the table below. The page made from the example shows invented numbers
only.

| Exit code | Meaning |
|---|---|
| 0 | Result shown, also when the result is that no price can be shown |
| 2 | The district, area, quarter or command is not usable |
| 3 | The snapshot is missing, damaged or not in the expected form, official data was extracted before the end of its latest quarter with data, or the output could not be written |

## Documents

- [Sources and usage rights](docs/sources.md)
- [Architecture and data contract](docs/architecture.md)
- [Methodology](docs/methodology.md)
- [Evaluation protocol](docs/evaluation.md)
- [Limitations](docs/limitations.md)

## Attribution

Transaction statistics: Land and Spatial Development Board (Maa- ja Ruumiamet), transaction database.
No source data is stored in this repository. No licence has been chosen for the code yet.
