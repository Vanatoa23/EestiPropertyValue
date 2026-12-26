# Architecture and data contract

A Python package that uses only the standard library. It has four separate paths: one over quarterly snapshots, one over
a window of twelve months for the districts of Tallinn, one over such a window for the municipalities of one county, and
one that looks up the assessed land value of one parcel, described in [land](land.md). Four programs connect to an official
source: the commands `fetch` and `fetch-area`, the separate land command and, for a land lookup that the user has
confirmed, the local app outside demo mode. Only `fetch` and `fetch-area` write files. The app also listens on 127.0.0.1 for
the browser on the same computer. Every other command reads files from disk, opens no connection and creates, changes or
deletes no file.

```text
Quarterly snapshot directory: three raw responses + manifest
      |  snapshot: manifest and SHA-256 checks
      |  source: strict adapter, refuses anything unrecognised
Canonical observations (1280 cells, held in memory)
      |  benchmark: lookup and display rules, no modelling
      |  quality: coverage report
Command line: text, JSON or one HTML page

Official source
      |  fetch: one request, checks, new directory
Window snapshot directory: one raw response + manifest
      |  window: manifest, SHA-256 and adapter checks (40 cells)
      |  screen: the user's own listings file next to the published medians
Command line: text or JSON

Official source
      |  fetch: two requests, code list and prices, checks, new directory
Municipal snapshot directory: two raw responses + manifest
      |  municipal: manifest, SHA-256, code list and adapter checks (5 cells for each municipality)
      |  municipal with screen: the user's own listings file next to the published medians
Command line: text or JSON
```

| Module | Responsibility | May depend on |
|---|---|---|
| `contracts` | Types, units, districts, bands, validation of one observation | nothing |
| `source` | The fixed queries, strict adapter with count reconciliation | `contracts` |
| `snapshot` | Manifest checks, hash verification, loading | `contracts`, `source` |
| `benchmark` | Lookup of one group, evidence tiers, illustration | `contracts` |
| `quality` | Coverage and provenance report | `contracts`, `benchmark` |
| `page` | Page: page.html, page.css, logic.js, app.js | `contracts`, `benchmark`, `source`, `snapshot` error types |
| `window` | Window snapshot: allowed months, query, manifest, loading | `contracts`, `source`, `snapshot` constants |
| `municipal` | Municipal snapshot: code list, queries, manifest, loading; its listings and comparison | `contracts`, `source`, `snapshot` constants, `benchmark`, `window`, `screen` |
| `fetch` | The one request of `fetch` and the two of `fetch-area`, storing the answers | `contracts`, `source`, `window`, `municipal` |
| `screen` | Listings file, comparison with the published median | `contracts`, `source`, `benchmark` |
| `__main__` | Commands `validate`, `benchmark`, `page`, `fetch`, `screen`, `fetch-area` and `screen-area`, text, JSON or page output, exit codes | all of the above |
| `land` | The separate land command: one request for one parcel, comparison with its assessed land value, text or JSON output, exit codes | `contracts` |
| `ui` | Local app: server on 127.0.0.1, web/ui.html, ui.css, ui_logic.js, ui.js, demo snapshot; started with `python -m eesti_property_value.ui` | `contracts`, `source`, `benchmark`, `snapshot`, `page`, `window`, `screen`, `land` |

`__main__` loads `fetch` only for the commands `fetch` and `fetch-area`, and `fetch` loads the network modules only for a
request.

Not part of this version: creating a quarterly snapshot from the official source.

## Canonical aggregate observation

One row per district, size band and calendar quarter. A window observation has the same measures for twelve months and no
quarter; it is a type of its own and never stands in for a quarter. A municipal observation is like a window observation,
with a municipality in place of the district, and is again a type of its own. Aggregate statistics, individual sales and asking prices are
different things; each would get its own schema, and none is ever converted into another.

| Group | Fields |
|---|---|
| Geography | District code and name; Tallinn has eight districts. In a municipal snapshot the code and name of a municipality |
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

## Window snapshot

A directory with exactly `manifest.json` and `response-1.json`, made by `fetch --end YYYY-MM --out DIR`. `validate`,
`benchmark` and `page` refuse it, and `screen` refuses a quarterly snapshot.

| Manifest key | Content |
|---|---|
| `schema`, `adapter_version` | The integer 2 and the text `2` |
| `window_from`, `window_to` | First and last month, `YYYY-MM`, twelve months; the last one is from 2018-12 to 2026-12 |
| `synthetic`, `source`, `attribution` | As above; `fetch` always writes `false` |
| `extracted_from_utc`, `extracted_to_utc` | Taken directly before the request and after its answer. For official data the UTC date of the first must be later than the last day of the window, so 2027-01-01 or later for the window that ends in 2026-12 |
| `responses` | One entry with `file`, `sha256` and `params`, the exact query |

The query has the same keys and fixed values as the quarterly ones, but an empty `perioodid`. The source then sends one
row per district and band with a null `periood`. All other checks of the quarterly adapter apply, including the band
counts against the published total. The manifest may have at most 64 KiB and the response at most 1 MiB. The hash is
checked before the response is read as JSON.

`fetch` refuses a month in this order: wrong form, before 2018-12, after 2026-12, not over yet in UTC. Then it checks the
output directory. Nothing is sent before all of these have passed.

`fetch` sends one GET request over HTTPS with the default certificate checks. The function that sends it accepts only
the official address, alone or followed by `?` and a query. It refuses any other scheme, host, port or path, user
information and fragments before it opens a connection. It follows no redirect, repeats nothing and
uses no proxy, cookie or credential. The limit of 30 seconds applies to each socket operation, and the total time is
checked after the headers and after each part of the body. The files are written into a temporary directory beside the
target, loaded from there with all checks and then renamed. A failure removes the temporary directory and nothing else.

The rename never replaces anything that already has the name of the target: no file, no directory, empty or not, and no
link, even one that leads nowhere. The operating system checks the name and renames in one step, so an entry that
someone creates at the last moment stays as it is and `fetch` ends with `WRITE_FAILED`. Windows does this with its
ordinary rename, Linux with `renameat2` and `RENAME_NOREPLACE`. Every other system, macOS included, is refused with
`WRITE_FAILED` before the request, as is a Linux C library without this function. No other way of renaming is tried.

If only the receipt cannot be printed, the exit code is 3 and the complete snapshot stays. Nothing is promised about a
power failure, or about someone who changes the temporary directory itself.

## Municipal snapshot

A directory with exactly `manifest.json`, `response-1.json` (the code list) and `response-2.json` (the prices), made by
`fetch-area --county CODE --end YYYY-MM --out DIR`. Any other entry, also a hidden file or a subdirectory, makes it
`SNAPSHOT_INVALID`. That includes a file added by the operating system, such as `desktop.ini`, or by the user, such as a
listings file. The other commands and the local app refuse this directory, and `screen-area` refuses the other two kinds
of snapshot.

| Manifest key | Content |
|---|---|
| `schema`, `adapter_version` | The integer 3 and the text `3` |
| `county` | The four digits of `--county` |
| `window_from`, `window_to`, `synthetic`, `attribution` | As in a window snapshot |
| `extracted_from_utc`, `extracted_to_utc` | Taken directly before the first request and after the second answer, with the rule of a window snapshot |
| `responses` | Two entries in request order with `file`, `source` (the address without the query), `sha256` and `params` |

**Requests.** `fetch-area` first checks the county (`COUNTY_FORMAT`), then the month, the output directory and the system as
`fetch` does. It then sends at most two GET requests, each at most once and with the rules and limits of `fetch`. The first
asks for the code list of the county and may bring at most 256 KiB. The second is sent only when that list is accepted. It has the keys and
values of the window query, except that `mkKood` is the county and `ovKood` holds the eligible codes in ascending order.
Each request has its own function, which accepts only its own address; both use one inner function with a fixed host.

**Code list.** A JSON list of objects with exactly `mkNimi`, `ovKood`, `ovNimi`, `ovTyyp` and `parentOvKood`. The texts are
printable, not blank and at most 100 characters; codes are four digits. No code occurs twice, all rows name the same
county, and a parent is in the list and has no parent itself. The code 0784, Tallinn, must be there without a parent for county 0037
and must be absent for every other. Anything else is `CODES_INVALID`. Eligible are the rows without a parent, except 0784.
More than 250 are `CODES_INVALID`. Fewer than two are `COUNTY_UNSUPPORTED`, because the source omits the code in a query for one area.

**Prices.** The checks of the window adapter apply, with the eligible codes as the only accepted `geoKood`. There is one
observation for each eligible municipality and size band. An answer in which no size band reports a sale is refused; one in
which every price is masked is accepted.

Loading repeats all of this from the stored files. Both hashes are compared before either response is decoded, and the
stored price query must be the one that follows from the stored code list.

## Listings file

UTF-8 text of at most 1 MiB, with or without a byte order mark. The first line is exactly
`label,district,area_m2,price_eur`, or the same with semicolons, and sets the delimiter. One to 500 rows of data follow.
Row numbers count CSV records, the header is row 1, and blank lines count but are skipped. One bad row refuses the file.

| Field | Accepted |
|---|---|
| `label` | 1 to 100 characters after trimming, without control, format, surrogate, private-use or unassigned characters and without line or paragraph separators; may repeat |
| `district` | Name or code, as in `benchmark` |
| `area_m2` | 10 to 249,99 with at most two decimals. A decimal comma needs double quotes in a file with commas |
| `price_eur` | Whole euros from 1000 to 100000000, digits only |

For `screen-area` the second column is `municipality` and everything else is the same. It takes the code or the complete name of
an eligible municipality. Outer blanks, case and diacritics do not matter; everything else does. What counts is the number
of different municipalities that an entry fits, by code or by name; the code has no precedence. An entry that fits several is
refused as ambiguous, also when it is the code of one and the name of another. A name without its "vald" or "linn" fits none. Tallinn, its districts, their codes and their
names in the stored list are looked for first and refused with `TALLINN_USE_DISTRICTS`. `screen-area` checks the snapshot
before the listings, `screen` the listings before the snapshot.

## Refusals of `fetch`, `screen`, `fetch-area` and `screen-area`

One line on standard error, nothing on standard output: `Input problem: CODE: text` with exit code 2 or
`Data problem: CODE: text` with exit code 3. The codes are part of the contract and the text is not. No text repeats
content of the source or of the listings file. Missing or unknown options have no code.

| Exit code | Codes |
|---|---|
| 2 | `END_FORMAT`, `END_RANGE`, `END_RESERVED`, `END_UNFINISHED`, `OUT_EXISTS`, `OUT_PARENT`, `LISTINGS_FILE`, `LISTINGS_HEADER`, `LISTINGS_COUNT`, `LISTINGS_ROW`; only `fetch-area`: `COUNTY_FORMAT`, `COUNTY_UNSUPPORTED`; only `screen-area`: `TALLINN_USE_DISTRICTS` |
| 3 | `NETWORK`, `TIMEOUT`, `HTTP_STATUS`, `ENCODING`, `TOO_LARGE`, `RESPONSE_INVALID`, `WRITE_FAILED`, `SNAPSHOT_INVALID`; only `fetch-area`: `CODES_INVALID` |

## Results page

`python -m eesti_property_value page --snapshot DIR` prints one complete HTML document to standard output. The
document is ASCII only, so a shell that re-encodes text cannot damage it. Styles, script and data are inside the
one document. A content policy with hashes forbids every network request. The page checks its data completely and
shows either everything or one error message. Directly before the heading, a static origin line states invented or
official data as declared in the manifest. In the browser the script only looks up, formats and multiplies for
the illustration.

## Local app

`python -m eesti_property_value.ui` is a program of its own beside the commands above. It shows what `window.load`,
`screen.screen`, `page.render` and `land.lookup` return and adds no figure except a count of the 40 cells by what can be
shown. Typed rows are written as a listings file in memory and read by `screen.parse_listings`, so a file and typed rows
follow one set of rules. The browser formats and groups the answers but does not sort, round or calculate a published
figure; it computes only the width of two bars. The one outgoing connection is `land.lookup`, after a confirmation and
never in demo mode. The server stores and logs nothing. Its addresses and checks are in the [app guide](ui.md).

The demo snapshot in `src/eesti_property_value/demo` holds invented numbers made by the formula in `tests/demo_window.py`.

## Coordinates

E1 uses district codes only, and a municipal snapshot uses municipality codes only. Later spatial work will compute in L-EST97 (EPSG:3301) after axis-order, round-trip and
known-distance tests exist.
