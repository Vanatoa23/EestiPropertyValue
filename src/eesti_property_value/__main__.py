"""Command line entry point."""

import argparse
import contextlib
import json
import os
import sys
from collections import Counter

from . import municipal, page, screen, snapshot, window
from .benchmark import benchmark, find_district, require_covered
from .contracts import DataError, InputError, Quarter, parse_area
from .quality import quality_report
from .source import ENDPOINT

SYNTHETIC_NOTE = "SYNTHETIC DATA - not real prices"
NBSP = "\u00a0"


def estonian(value) -> str:
    """Format an exact number with a no-break space for thousands and a decimal comma."""
    text = str(value)
    sign = "-" if text.startswith("-") else ""
    units, _, decimals = text.removeprefix("-").partition(".")
    grouped = sign + f"{int(units):,}".replace(",", NBSP)
    return f"{grouped},{decimals}" if decimals else grouped


def _benchmark_text(result) -> str:
    band = result["band"]
    lines = [
        f"{result['district']}, {estonian(band['lower'])} to {estonian(band['upper'])} m², {result['quarter']}",
        f"Status: {result['status']}, tier: {result['tier']}",
    ]
    if result["median"] is None:
        lines.append(f"No price shown. {result['message']}")
        count = "none, because the source has no row" if result["count"] is None else estonian(result["count"])
        lines.append(f"Published number of sales: {count}")
    else:
        lines += [
            f"Published median: {estonian(result['median'])} EUR/m²",
            f"Mean: {estonian(result['mean'])} EUR/m²; standard deviation: {estonian(result['sd'])} EUR/m²",
            f"Sales in the group: {estonian(result['count'])} ({result['tier']})",
            result["message"],
            f"Illustrative calculation: median x {estonian(result['area'])} m² is about "
            f"{estonian(result['illustration_eur'])} EUR",
        ]
    lines += [
        result["population"],
        result["limits"],
        result["note"],
        f"Source: {result['attribution']}, {ENDPOINT}",
        f"Extracted from {result['extracted']['extracted_from_utc']} to {result['extracted']['extracted_to_utc']}",
        f"SHA-256 of the snapshot: {result['snapshot_sha256']}",
    ]
    return "\n".join(lines)


def _quality_text(report) -> str:
    status = report["by_status"]
    lines = [
        "Snapshot accepted: the stored files match the manifest and the expected format.",
        f"Cells: {estonian(report['expected_segments'])} expected; {estonian(status['available'])} with a price, "
        f"{estonian(status['suppressed'])} masked, {estonian(status['no_transactions'])} without sales, "
        f"{estonian(status['missing'])} missing.",
        "A missing cell has no row in the stored responses. The program cannot tell why.",
        report["population"],
        "Evidence: " + ", ".join(f"{name} {estonian(count)}" for name, count in report["by_tier"].items()),
    ]
    for title, key in (("district", "by_district"), ("size band", "by_band"), ("year", "by_year")):
        lines.append(f"Segments with a price, by {title}:")
        lines += [f"  {name}: {estonian(item['available'])} of {estonian(item['expected'])}" for name, item in report[key].items()]
    lines.append("Districts without a price based on 20 or more sales: " + (", ".join(report["districts_without_support"]) or "none"))
    lines.append(f"Source: {report['attribution']}, {ENDPOINT}")
    lines.append(f"Extracted from {report['extracted_from_utc']} to {report['extracted_to_utc']}")
    lines.append(f"SHA-256 of the snapshot: {report['snapshot_sha256']}")
    lines += [f"SHA-256 of {name}: {value}" for name, value in report["response_sha256"].items()]
    return "\n".join(lines)


def _place(place) -> str:
    """Return the name of a district, or the name of a municipality or county with its code."""
    return place if isinstance(place, str) else f"{place['name']} ({place['code']})"


def _screen_row(row) -> list[str]:
    band = row["band"]
    count = "none, because the source has no row" if row["count"] is None else estonian(row["count"])
    lines = [
        "",
        f"Row {row['row']}: {row['label']}",
        f"  {_place(row.get('district') or row['municipality'])}, {estonian(row['area'])} m², "
        f"size band {estonian(band['lower'])} to {estonian(band['upper'])} m²",
        f"  Asking price: {estonian(row['asking_price_eur'])} EUR, {estonian(row['asking_eur_m2'])} EUR/m²",
        f"  Status: {row['status']}, tier: {row['tier']}. Published number of sales: {count}",
    ]
    if row["median"] is not None:
        lines.append(f"  Published median: {estonian(row['median'])} EUR/m²; standard deviation: {estonian(row['sd'])} EUR/m²")
    if row["ratio"] is not None:
        lines.append(f"  Asking price per m² / median: {estonian(row['ratio'])}; difference: {estonian(row['diff_pct'])} %")
    return [*lines, f"  {row['reason']}"]


def _screen_text(result) -> str:
    county = f", {_place(result['county'])}" if "county" in result else ""
    sources = result["sources"] if "sources" in result else [result["source"]]
    lines = [
        f"Asking prices next to published medians, {result['window']['from']} to {result['window']['to']}{county}",
        result["note"],
    ]
    for row in result["rows"]:
        lines += _screen_row(row)
    lines += [
        "",
        result["population"],
        result["limits"],
        f"Source: {result['attribution']}, {' and '.join(sources)}",
        f"Extracted from {result['extracted']['extracted_from_utc']} to {result['extracted']['extracted_to_utc']}",
        f"SHA-256 of the snapshot: {result['snapshot_sha256']}",
    ]
    return "\n".join(lines)


def _fetch_text(stored) -> str:
    manifest = stored.manifest
    status = Counter(item.status for item in stored.observations)
    return "\n".join([
        f"Snapshot stored for the window {manifest['window_from']} to {manifest['window_to']}. No price is shown here.",
        f"Cells: {len(stored.observations)} expected; {status['available']} with a price, {status['suppressed']} masked, "
        f"{status['no_transactions']} without sales, {status['missing']} missing.",
        f"Source: {manifest['attribution']}, {manifest['source']}",
        f"Extracted from {manifest['extracted_from_utc']} to {manifest['extracted_to_utc']}",
        f"SHA-256 of the snapshot: {stored.sha256}",
    ])


def _fetch_area_text(stored) -> str:
    manifest = stored.manifest
    status = Counter(item.status for item in stored.observations)
    places = {code: _place({"code": code, "name": name}) for code, name in stored.municipalities.items()}
    county = _place({"code": manifest["county"], "name": stored.codes.county})
    return "\n".join([
        f"Snapshot stored for the window {manifest['window_from']} to {manifest['window_to']}, {county}.",
        "No price and no number of sales is shown here.",
        "Municipalities, each with its code:",
        *(f"  {place}" for place in places.values()),
        f"Groups: {len(stored.observations)} expected; {status['available']} with a price, {status['suppressed']} masked, "
        f"{status['no_transactions']} without sales, {status['missing']} missing.",
        "Municipalities without a row in any size band: "
        + (", ".join(places[code] for code in municipal.without_rows(stored)) or "none"),
        *(["Tallinn is not included. Use fetch and screen for its districts."] if stored.codes.tallinn else []),
        f"Source: {manifest['attribution']}, {' and '.join(entry['source'] for entry in manifest['responses'])}",
        f"Extracted from {manifest['extracted_from_utc']} to {manifest['extracted_to_utc']}",
        f"SHA-256 of the snapshot: {stored.sha256}",
        *(f"SHA-256 of {entry['file']}: {entry['sha256']}" for entry in manifest["responses"]),
    ])


def _result(result, as_json, render) -> str:
    if as_json:
        return json.dumps(result, ensure_ascii=False, indent=2)
    head = f"{SYNTHETIC_NOTE}\n{result['origin']}" if result["synthetic"] else result["origin"]
    return f"{head}\n{render(result)}"


class _GivenOnce(argparse.Action):
    """Store the value as usual, but refuse the option when it is given twice."""

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, self.default) != self.default:
            parser.error(f"argument {option_string}: given twice")
        setattr(namespace, self.dest, self.const if self.nargs == 0 else values)


class _Parser(argparse.ArgumentParser):
    """Report bad arguments as one line, like every other input problem."""

    def error(self, message):
        raise InputError(f"{message}. Run with --help to see the options.")


def _one_line(error) -> str:
    return " ".join(str(error).split())


def _parsers():
    """Return the main parser and the parser of each command."""
    parser = _Parser(prog="eesti_property_value",
                     description="Official apartment sale statistics of Tallinn and of the municipalities of a county.",
                     epilog="COMMAND --help shows the options of a command.", add_help=False, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)
    validate = commands.add_parser("validate", help="verify a snapshot and report its coverage",
                                   add_help=False, allow_abbrev=False)
    lookup = commands.add_parser("benchmark", help="show the published statistic for one group",
                                 add_help=False, allow_abbrev=False)
    for command in (validate, lookup):
        command.add_argument("--snapshot", required=True, metavar="DIR", action=_GivenOnce)
        command.add_argument("--json", action=_GivenOnce, nargs=0, const=True, default=False)
    lookup.add_argument("--district", required=True, action=_GivenOnce)
    lookup.add_argument("--area", required=True, action=_GivenOnce, help="square metres, for example 48,5")
    lookup.add_argument("--quarter", required=True, action=_GivenOnce, help="for example 2025Q4")
    results = commands.add_parser("page", help="print a results page as one HTML document",
                                 add_help=False, allow_abbrev=False)
    results.add_argument("--snapshot", required=True, metavar="DIR", action=_GivenOnce)
    download = commands.add_parser("fetch", help="store one twelve-month window from the official source",
                                   add_help=False, allow_abbrev=False)
    download.add_argument("--end", required=True, metavar="YYYY-MM", action=_GivenOnce, help="last month, for example 2026-11")
    download.add_argument("--out", required=True, metavar="DIR", action=_GivenOnce, help="new directory for the snapshot")
    compare = commands.add_parser("screen", help="show your own asking prices next to published medians",
                                  add_help=False, allow_abbrev=False)
    compare.add_argument("--snapshot", required=True, metavar="DIR", action=_GivenOnce, help="directory made by fetch")
    compare.add_argument("--listings", required=True, metavar="FILE", action=_GivenOnce,
                         help="CSV file with the header label,district,area_m2,price_eur")
    compare.add_argument("--json", action=_GivenOnce, nargs=0, const=True, default=False)
    download_area = commands.add_parser("fetch-area", help="store one window for the municipalities of one county",
                                        add_help=False, allow_abbrev=False)
    download_area.add_argument("--county", required=True, metavar="CODE", action=_GivenOnce, help="four digits, for example 0037")
    download_area.add_argument("--end", required=True, metavar="YYYY-MM", action=_GivenOnce,
                               help="last month, for example 2026-11")
    download_area.add_argument("--out", required=True, metavar="DIR", action=_GivenOnce, help="new directory for the snapshot")
    compare_area = commands.add_parser("screen-area", help="show your own asking prices next to municipal medians",
                                       add_help=False, allow_abbrev=False)
    compare_area.add_argument("--snapshot", required=True, metavar="DIR", action=_GivenOnce, help="directory made by fetch-area")
    compare_area.add_argument("--listings", required=True, metavar="FILE", action=_GivenOnce,
                              help="CSV file with the header label,municipality,area_m2,price_eur")
    compare_area.add_argument("--json", action=_GivenOnce, nargs=0, const=True, default=False)
    return parser, commands.choices


def run(argv) -> str:
    """Execute one command and return its complete output."""
    parser, commands = _parsers()
    if argv == ["--help"]:
        return parser.format_help().rstrip()
    if len(argv) == 2 and argv[0] in commands and argv[1] == "--help":
        return commands[argv[0]].format_help().rstrip()
    arguments = parser.parse_args(argv)
    if arguments.command in ("fetch", "fetch-area"):
        from . import fetch  # only these two commands use the network, so no other command loads it

        if arguments.command == "fetch":
            return _fetch_text(fetch.fetch(arguments.end, arguments.out))
        return _fetch_area_text(fetch.fetch_area(arguments.county, arguments.end, arguments.out))
    if arguments.command == "screen":
        listings = screen.read_listings(arguments.listings)
        return _result(screen.screen(window.load(arguments.snapshot), listings), arguments.json, _screen_text)
    if arguments.command == "screen-area":
        stored = municipal.load(arguments.snapshot)
        listings = municipal.read_listings(arguments.listings, stored)
        return _result(municipal.compare(stored, listings), arguments.json, _screen_text)
    if arguments.command == "page":
        return page.render(snapshot.load(arguments.snapshot))
    if arguments.command == "validate":
        return _result(quality_report(snapshot.load(arguments.snapshot)), arguments.json, _quality_text)
    quarter = Quarter.parse(arguments.quarter)
    require_covered(quarter)
    query = find_district(arguments.district), parse_area(arguments.area), quarter
    return _result(benchmark(snapshot.load(arguments.snapshot), *query), arguments.json, _benchmark_text)


def _write(stream, text, document=False):
    """Write text past Python's buffer, so that nothing is left to fail when Python exits."""
    if stream is None or stream.closed:
        raise OSError("the stream is not open")
    data = text.encode("ascii") if document else (text + "\n").replace("\n", os.linesep).encode("utf-8", "backslashreplace")
    raw = getattr(stream.buffer, "raw", stream.buffer)
    while data:
        written = raw.write(data)
        if not written:
            raise OSError("the stream accepts no data")
        data = data[written:]


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    try:
        text = run(argv)
        try:
            _write(sys.stdout, text, document=argv[:1] == ["page"] and argv[1:] != ["--help"])
        except OSError as error:
            raise DataError("The output could not be written.") from error
    except InputError as error:
        code, problem = 2, f"Input problem: {_one_line(error)}"
    except (DataError, OSError) as error:
        code, problem = 3, f"Data problem: {_one_line(error)}"
    else:
        return 0
    with contextlib.suppress(OSError):  # the exit code must survive when nobody can read the message
        _write(sys.stderr, problem)
    return code


if __name__ == "__main__":
    sys.exit(main())
