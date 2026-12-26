# EestiPropertyValue

Research on residential property prices in Estonia, starting with one narrow question: **what did apartments
in each Tallinn district actually sell for, per square metre, in a given quarter?** Two commands apply the same published
statistic to whole municipalities of one county over twelve months.

> **This is not a valuation tool.** It shows published statistics about groups of past sales. It does not estimate
> what an individual apartment is worth, and no accuracy figure is claimed.

## What the evidence allows

| Level | Deliverable | What may be claimed | Status |
|---|---|---|---|
| E0 | Invented data and tests | The software behaves as specified | This repository |
| E1 | Official statistics by district, size band and quarter | An observed market benchmark | Reader exists; not released. Official data is not supplied here |
| E2 | Forecasts of future aggregate statistics | An estimated segment benchmark | Not started |
| E3 | Property-level model on lawful individual sales | An estimated sale-price range | Blocked: no lawful individual sales data |

Finding underpriced listings needs E3 **and** documented permission to access listings. Neither exists today. The
commands `screen` and `screen-area` do not fill that gap: they put asking prices that you typed in yourself next to a
published group median. They do not say what an apartment is worth or whether it is underpriced.

## Try it

Needs Python 3.13 and nothing else. `validate`, `benchmark`, `page`, `screen` and `screen-area` work offline and only
read: they download, write and delete nothing. `fetch` and `fetch-area` use the network and write, see
[below](#your-own-asking-prices). Two other programs use the network and write no file: the separate [land command](docs/land.md) and the
[local app](docs/ui.md), which sends a cadastral identifier only after you confirm it, and never with `--demo`. From the
repository root:

```bash
export PYTHONPATH=src        # PowerShell: $env:PYTHONPATH = "src"
python -m eesti_property_value validate --snapshot examples/synthetic
python -m eesti_property_value benchmark --snapshot examples/synthetic --district Mustamäe --area 48,5 --quarter 2025Q4
python -m eesti_property_value page --snapshot examples/synthetic > tallinn.html
```

`examples/synthetic` holds **invented numbers**, and every text result names the origin on its own line: line two,
after the synthetic-data warning, for invented data, line one for official data. `fetch` and `fetch-area` are the exceptions: they
store official data only and print a receipt without prices. On the page the origin line stands
above the heading, after the banner when there is one. Add `--json` for machine-readable output; it belongs to
`validate`, `benchmark`, `screen` and `screen-area` only. The program reads any quarterly snapshot in the
[documented format](docs/architecture.md#snapshot), but this version cannot create one from the official source.

Open `tallinn.html` in a browser. Use a new file name, because the shell empties an existing file even when the
command fails. The exit code is the one in the table below. The page made from the example shows invented numbers
only.

### Your own asking prices

```bash
python -m eesti_property_value fetch --end 2026-11 --out data/2026-11
python -m eesti_property_value screen --snapshot data/2026-11 --listings data/listings.csv
```

`fetch` sends one request to the official source for the twelve months that end with `--end` and stores the answer in a
new directory. The parent directory, here `data`, must exist, and the directory itself must not. Git ignores `data/`, so
neither the official data nor your listings are committed by accident. The last month can be 2018-12 to 2026-12 and must
be over in UTC, so 2026-12 is accepted from 1 January 2027. Later months are reserved and always refused.

`screen` reads that directory and your own file, offline:

```text
label,district,area_m2,price_eur
Two rooms by the park,Kesklinn,50,90000
"Label, with a comma",Mustamäe,"48,5",80000
```

Semicolons work as well, when the header uses them. If the published median were 2000 EUR/m², an invented figure, the
first row would give 1 800,00 EUR/m², ratio 0,900 and difference -10,0 %. A ratio appears only for groups with 20 or more
sales. What it means and what it leaves out is in the [methodology](docs/methodology.md#asking-prices-next-to-the-median).

### Municipalities of one county

```bash
python -m eesti_property_value fetch-area --county 0037 --end 2026-11 --out data/0037-2026-11
python -m eesti_property_value screen-area --snapshot data/0037-2026-11 --listings data/municipal.csv
```

`fetch-area` sends two requests to the official source: one for the list of the county's municipalities, one for their
statistics over the twelve months. The rules for `--end` and `--out` are those of `fetch`. It stores both answers in a new
directory and prints each municipality with its code and the number of groups by status, but no price and no number of
sales. `--county` takes the four digits of a county; counties other than 0037 are accepted but were not tried against the
source. Tallinn is left out, because `fetch` and `screen` cover it by district.

`screen-area` reads that directory and your own file, offline:

```text
label,municipality,area_m2,price_eur
Two rooms by the river,Alder vald,50,90000
"Label, with a comma",9002,"48,5",80000
```

These names and codes are invented. Use the code or the complete name as `fetch-area` shows it, with its "vald" or "linn".
If the published median were 2000 EUR/m², an invented figure, the first row would give 1 800,00 EUR/m², ratio 0,900 and
difference -10,0 %. One group covers a whole municipality, so its towns and villages are mixed. This is not a valuation.
Add `--json` for machine-readable output.

| Exit code | Meaning |
|---|---|
| 0 | Result shown, also when the result is that no price can be shown |
| 2 | The district, municipality, county, area, quarter, month, output directory, listings file or command is not usable |
| 3 | The snapshot is missing, damaged or not in the expected form, official data was extracted before the end of its latest quarter with data or of its window, a request failed or its answer was refused, or the snapshot or the output could not be written |

### Local app

```bash
python -m eesti_property_value.ui --demo
```

This opens nothing by itself: it prints an address on your own computer to open in a browser. `--demo` shows invented data
only. With `--snapshot data/2026-11` instead, the app shows the comparison of `screen` for prices that you type in or load
from a file. It also looks up the assessed land value of one parcel, which sends the identifier to the public land
cadastre service, and only after you confirm it. Options, privacy and limits are in the [app guide](docs/ui.md).

## Documents

- [Sources and usage rights](docs/sources.md)
- [Architecture and data contract](docs/architecture.md)
- [Methodology](docs/methodology.md)
- [Evaluation protocol](docs/evaluation.md)
- [Limitations](docs/limitations.md)
- [Assessed land value of one parcel](docs/land.md)
- [Local app](docs/ui.md)

## Attribution

Transaction statistics: Land and Spatial Development Board (Maa- ja Ruumiamet), transaction database.
No source data is stored in this repository. No licence has been chosen for the code yet.
