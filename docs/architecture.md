# Architecture and data contract

A Python package that uses only the standard library. It reads one existing snapshot from disk and shows published
statistics from it. It opens no network connection and creates, changes or deletes no file.

```text
Snapshot directory: three raw responses + manifest
      |  snapshot: manifest and SHA-256 checks
      |  source: strict adapter, refuses anything unrecognised
Canonical observations (1280 cells, held in memory)
      |  benchmark: lookup and display rules, no modelling
      |  quality: coverage report
Command line: text, JSON or one HTML page
```

| Module | Responsibility | May depend on |
|---|---|---|
| `contracts` | Types, units, districts, bands, validation of one observation | nothing |
| `source` | The fixed queries, strict adapter with count reconciliation | `contracts` |
| `snapshot` | Manifest checks, hash verification, loading | `contracts`, `source` |
| `benchmark` | Lookup of one group, evidence tiers, illustration | `contracts` |
| `quality` | Coverage and provenance report | `contracts`, `benchmark` |
| `page` | Page: page.html, page.css, logic.js, app.js | `contracts`, `benchmark`, `source`, `snapshot` error types |
| `__main__` | Commands `validate`, `benchmark` and `page`, text, JSON or page output, exit codes | all of the above |

Not part of this version: creating a snapshot from the official source.

## Canonical aggregate observation

One row per district, size band and calendar quarter. Aggregate statistics, individual sales and asking prices are
different things; each would get its own schema, and none is ever converted into another.

| Group | Fields |
|---|---|
| Geography | District code and name. Tallinn has eight districts |
| Time | Quarter, first day, last day |
| Property | Apartment ownership sold as a dwelling; size band as published, lower and upper bound in m² |
| Population | Purchase-sale transactions; trimming 0 % at both ends |
| Measures | Transaction count; median, mean and standard deviation in nominal EUR/m² |
| Availability | `available`, `suppressed`, `no_transactions`, `missing` |
| Provenance | SHA-256 of the snapshot manifest, extraction time in UTC, attribution |

Rules:

1. Values are parsed and stored as exact decimals.
2. `suppressed` keeps the published count and has no price. `no_transactions` is a published count of zero.
   `missing` means the source returned no row for an expected cell. These are never merged or replaced by zero.
3. The published total row is used once, to check that band counts add up. It is then discarded. A total of zero sales
   that carries a price contradicts itself and is refused, like any other row of zero sales with a price.
4. An unknown field, band, district, period or a changed type stops the import. Nothing is guessed.

## Snapshot

A directory with `manifest.json`, `response-1.json`, `response-2.json` and `response-3.json`. Other files are ignored.

| Manifest key | Content |
|---|---|
| `schema`, `adapter_version` | The integer 1 and the text `1` |
| `synthetic` | `true` for invented data, `false` for official data; the origin is declared here, not checked |
| `source`, `attribution` | Fixed texts naming the official source and its publisher |
| `extracted_from_utc`, `extracted_to_utc` | When the data was taken, `YYYY-MM-DDTHH:MM:SSZ`. For official data the UTC calendar date of `extracted_from_utc` must be later than the last day of the latest quarter with data, otherwise the snapshot is refused |
| `responses` | Three entries with `file`, `sha256` and `params`, the exact query: districts, quarters, no trimming |

The three queries cover 2018 to 2020, 2021 to 2023, and 2024 to 2025. Each file is read once; its SHA-256 is checked
before anything in it is used. A snapshot loads completely or not at all.

Every result states `snapshot_sha256`, the SHA-256 of `manifest.json`. As the manifest holds the hashes of the
responses, this one value identifies the whole snapshot. To check which snapshot a figure came from, compare its
`snapshot_sha256` with the value noted earlier. To repeat a figure, keep the four snapshot files (`manifest.json`
and the three responses), the version (commit) of this program and the command that was run; for official data
these files are kept privately, because this repository does not redistribute them. The limits of the hash are
described in [limitations](limitations.md).

`examples/synthetic` is a snapshot with invented numbers made by the formula in `tests/synthetic.py`.

## Results page

`python -m eesti_property_value page --snapshot DIR` prints one complete HTML document to standard output. The
document is ASCII only, so a shell that re-encodes text cannot damage it. Styles, script and data are inside the
one document. A content policy with hashes forbids every network request. The page checks its data completely and
shows either everything or one error message. Directly before the heading, a static origin line states invented or
official data as declared in the manifest. In the browser the script only looks up, formats and multiplies for
the illustration.

## Coordinates

E1 uses district codes only. Later spatial work will compute in L-EST97 (EPSG:3301) after axis-order, round-trip and
known-distance tests exist.
