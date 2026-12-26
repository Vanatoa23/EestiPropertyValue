# Local app

One command opens an app in your own browser, served by a small program on your own computer. It shows existing results
and computes no statistic of its own. It is **not a valuation**, neither of an apartment nor of land.

- **Apartments:** your own Tallinn asking prices next to the published median of their group, as in
  [`screen`](methodology.md#asking-prices-next-to-the-median).
- **Land:** the assessed land value of one parcel anywhere in Estonia, as in the [land command](land.md).
- **Quarterly statistics:** the existing results page, when a quarterly snapshot is given.

## Start

Needs Python 3.13 and a current browser. From the repository root:

```bash
export PYTHONPATH=src        # PowerShell: $env:PYTHONPATH = "src"
python -m eesti_property_value.ui --demo
```

The program prints one line with an address such as `http://127.0.0.1:50123/`. Open it in a browser. Ctrl+C stops the app.

| Option | Meaning |
|---|---|
| `--demo` | Invented apartments and an invented parcel for every identifier. No request leaves the computer |
| `--snapshot DIR` | Your own window snapshot, made by [`fetch`](../README.md#your-own-asking-prices). Not together with `--demo` |
| `--quarterly DIR` | Adds the quarterly results page for this quarterly snapshot |
| `--port N` | A fixed port from 1024 to 65535. Without it the system picks a free one, new at every start |

Without `--demo` and `--snapshot` only the land view works, and the apartment view shows how to get a snapshot. Each
option is given once and is not shortened. `--help` is given alone. The app never runs `fetch` itself.

## Look around with invented data

With `--demo`, these entries show the three kinds of answer:

| Label | District | Area | Asking price | Shows |
|---|---|---|---|---|
| Two rooms by the park | Kesklinn | 50 | 90000 | A ratio: 10,0 % below the group median |
| Attic studio | Kesklinn | 25 | 60000 | Very few sales: median and warning, no ratio |
| Quiet street | Mustamäe | 48,5 | 99000 | A price masked by the source |

The invented numbers come from the short formula in `tests/demo_window.py`. They are not fitted to real prices. A banner
says so on every view, and each result carries the label "Invented".

## What leaves your computer

| Action | Goes out |
|---|---|
| Open the app, compare apartments, check a land input | Nothing |
| "Send identifier" in the land view, outside the demo | One request with the cadastral identifier to the public land cadastre service of the Land and Spatial Development Board. That service also sees your internet address. The price and your answer about buildings are not sent |

One click sends at most one request, and nothing is repeated. The app stores and logs nothing: your entries are gone when
the page is closed or reloaded.

## When it refuses

A wrong entry is marked where it was made, in the words of the command line. The rules for a listings file are in
[architecture](architecture.md#listings-file), those for land in the [land command](land.md#when-there-is-no-result).

If the app does not start, standard error holds one line, `Input problem: CODE: text` with exit code 2 or
`Data problem: CODE: text` with exit code 3:

| Exit code | Code | Reason |
|---|---|---|
| 2 | `USAGE` | An option is unknown, shortened, repeated, without a value or not allowed together with another |
| 2 | `PORT_FORMAT` | The port is not a number from 1024 to 65535 |
| 3 | `SNAPSHOT_INVALID` | The window snapshot is missing, damaged or not in the expected form |
| 3 | `QUARTERLY_INVALID` | The same for the quarterly snapshot |
| 3 | `PORT_UNAVAILABLE` | The port cannot be opened, for example because another program uses it |
| 3 | `OUTPUT` | The start line could not be written |

## How it is protected

The server listens on `127.0.0.1` only, so other computers cannot reach it. Every request must name exactly this address,
and every request that does something must also come from the page of this start. The page may load nothing from
anywhere else. The browser never chooses a path on the computer.

**Limit:** another program on the same computer can reach the app while it runs. These checks protect against other
websites, not against local software.

| Address | Purpose |
|---|---|
| GET `/`, `/ui.css`, `/ui.js`, `/ui_logic.js` | The page |
| GET `/api/state` | Mode, districts, window and coverage of the snapshot |
| GET `/quarterly` | The quarterly page, only when it was given at start |
| POST `/api/screen/file`, `/api/screen/rows` | Compare a file or typed rows. Typed rows are written as a listings file first, so the same rules apply |
| POST `/api/land/check`, `/api/land/lookup` | Check the input; send the one request after the confirmation |

An answer is `{"result": ...}` or `{"error": {"code", "row", "text"}}`. Besides the codes of `screen` and `land` there are:

| Status | Codes |
|---|---|
| 400 and other statuses for a request that cannot be read | `BODY_INCOMPLETE`, `BAD_REQUEST` |
| 403, 404, 405 | `FORBIDDEN_HOST`, `FORBIDDEN_ORIGIN`, `FORBIDDEN_TOKEN`, `NOT_FOUND`, `METHOD_NOT_ALLOWED` |
| 409 | `NO_SNAPSHOT`, `LAND_BUSY` |
| 411, 413, 415 | `LENGTH_REQUIRED`, `BODY_TOO_LARGE`, `CONTENT_TYPE` |
| 422 | `REQUEST_FORMAT`, `LAND_NOT_CONFIRMED`, and every refused input |
| 500 | `INTERNAL` |
| 502 | A lookup that failed or whose answer was refused |

## What has been tested, and what has not

Checked with invented data in Chromium on Linux at 360, 768 and 1280 pixels, light and dark: use with the keyboard alone,
contrast, overflow, size of the targets, names and roles in the accessibility tree.

- **Screen reader: not tested, pending.** No person has used the app with Narrator or another screen reader.
- A physical phone and other browsers are untested.
- Ending the app with Ctrl+C is tested on Linux only. On Windows it was not tested automatically.
- No test contacts an official service, so the tests do not show that the live services still answer in this form.

## Run the tests

The tests of the app must not be able to leave the computer. On Linux they run in a network namespace that has only the
loopback interface; without it they fail before anything starts:

```bash
python tests/offline.py python -m unittest discover -s tests -t . -v
```

`tests/offline.py` creates the namespace. Where a normal user may not do that, use `sudo unshare --net` as in
`.github/workflows/ci.yml`. The acceptance tests are in `tests/frozen/epv009_public.py.txt` and run only through
`tests/test_ui.py`, which first checks the namespace and that the file is unchanged.

For work in a browser, `tests/ui_harness.py` serves each mode with invented data and an invented land answer:

```bash
python tests/offline.py python tests/ui_harness.py demo
```

The browser must run in the same namespace.

**Windows has no such namespace.** There a guard inside each Python process and an invented land answer are the only
protection, and the computer itself keeps its internet access. The guard does not cover Node or native code.
