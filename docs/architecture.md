# Architecture and data contract

A local-first Python package that uses only the standard library. After one extraction everything runs offline.
Tests and hosted checks never contact the source.

```text
Official query page
      |  extract: a few sequential requests
Raw snapshot + manifest (local only, never committed)
      |  source adapter: strict, rejects anything unrecognised
Canonical observations + quality report
      |  benchmark: display rules, no modelling
Results explorer (local static page) and command line
```

The explorer is planned; the other modules exist.

| Module | Responsibility | May depend on |
|---|---|---|
| `contracts` | Types, units, districts, bands, validation of one observation | nothing |
| `source` | Request plan, extraction, strict adapter with count reconciliation | `contracts` |
| `snapshot` | Writing, hash verification and loading of a snapshot | `contracts`, `source` |
| `benchmark` | Segment lookup, evidence tiers, illustration | `contracts` |
| `quality` | Coverage and provenance report | `contracts`, `benchmark` |
| `synthetic` | Invented data for tests and demonstrations | `contracts`, `source`, `snapshot` |
| Explorer (planned) | Local static results page | `contracts`, `benchmark` |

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
| Provenance | Snapshot hash, extraction time in UTC, adapter version |

Rules:

1. Values are parsed and stored as exact decimals.
2. `suppressed` keeps the published count and has no price. `no_transactions` is a published count of zero.
   `missing` means the source returned no row for an expected cell. These are never merged or replaced by zero.
3. The published total row is used once, to check that band counts add up. It is then discarded. A total of zero sales
   that carries a price contradicts itself and stops the import, like any other row of zero sales with a price.
4. An unknown field, band, district, period or a changed type stops the import. Nothing is guessed.

## Snapshot manifest

Records the source, the exact requests, extraction times in UTC, the SHA-256 of every raw response, trimming,
periods, districts and the attribution text. Imports verify the hashes before reading anything.

A snapshot is written into a new or empty directory. Each file is created only if its name is still free, the manifest
last, and no snapshot file is ever replaced or deleted. If writing fails, the files made so far stay. They do not load
as a snapshot, and the directory is refused for the next attempt. Tested on Windows and Linux; macOS is untested.

## Download

One HTTP 200 answer per request, without redirects. An answer is used only if it is complete by its own framing
(RFC 9112): one `Content-Length`, or chunks up to the end mark. Anything malformed or cut short stops the extraction
before a snapshot is written.

## Coordinates

E1 uses district codes only. Later spatial work will compute in L-EST97 (EPSG:3301) after axis-order, round-trip and
known-distance tests exist.
