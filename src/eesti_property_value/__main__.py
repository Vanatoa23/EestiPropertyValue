"""Command line entry point."""

import argparse
import json
import os
import sys

from . import snapshot
from .benchmark import benchmark, find_district, require_covered
from .contracts import DataError, InputError, Quarter, parse_area
from .quality import quality_report
from .source import ENDPOINT

SYNTHETIC_NOTE = "SYNTHETIC DATA - not real prices"
NBSP = "\u00a0"


def estonian(value) -> str:
    """Format an exact number with a no-break space for thousands and a decimal comma."""
    units, _, decimals = str(value).partition(".")
    grouped = f"{int(units):,}".replace(",", NBSP)
    return f"{grouped},{decimals}" if decimals else grouped


def _benchmark_text(result) -> str:
    band = result["band"]
    lines = [
        f"{result['district']}, {estonian(band['lower'])} to {estonian(band['upper'])} m², {result['quarter']}",
        f"Status: {result['status']}, tier: {result['tier']}",
    ]
    if result["median"] is None:
        lines.append(f"No price shown. {result['message']}")
        if result["count"] is not None:
            lines.append(f"Published number of sales: {estonian(result['count'])}")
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
    lines = [f"Snapshot is valid: {report['segments']} of {report['expected_segments']} expected segments accounted for."]
    for title, key in (("Status", "by_status"), ("Evidence", "by_tier")):
        lines.append(f"{title}: " + ", ".join(f"{name} {count}" for name, count in report[key].items()))
    for title, key in (("district", "by_district"), ("size band", "by_band"), ("year", "by_year")):
        lines.append(f"Segments with a price, by {title}:")
        lines += [f"  {name}: {item['available']} of {item['expected']}" for name, item in report[key].items()]
    lines.append("Districts without a segment of 20 or more sales: " + (", ".join(report["districts_without_support"]) or "none"))
    lines.append(f"Source: {report['attribution']}, {ENDPOINT}")
    lines.append(f"Extracted from {report['extracted_from_utc']} to {report['extracted_to_utc']}")
    lines.append(f"SHA-256 of the snapshot: {report['snapshot_sha256']}")
    lines += [f"SHA-256 of {name}: {value}" for name, value in report["response_sha256"].items()]
    return "\n".join(lines)


def _show(result, as_json, render):
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if result["synthetic"]:
        print(SYNTHETIC_NOTE)
    print(render(result))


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


def _parser():
    parser = _Parser(prog="eesti_property_value", description="Official Tallinn apartment sale statistics.")
    commands = parser.add_subparsers(dest="command", required=True)
    validate = commands.add_parser("validate", help="verify a snapshot and report its coverage")
    lookup = commands.add_parser("benchmark", help="show the published statistic for one group")
    for command in (validate, lookup):
        command.add_argument("--snapshot", required=True, metavar="DIR", action=_GivenOnce)
        command.add_argument("--json", action=_GivenOnce, nargs=0, const=True, default=False)
    lookup.add_argument("--district", required=True, action=_GivenOnce)
    lookup.add_argument("--area", required=True, action=_GivenOnce, help="square metres, for example 48,5")
    lookup.add_argument("--quarter", required=True, action=_GivenOnce, help="for example 2025Q4")
    return parser


def run(arguments):
    """Execute one parsed command."""
    if arguments.command == "validate":
        _show(quality_report(snapshot.load(arguments.snapshot)), arguments.json, _quality_text)
    else:
        quarter = Quarter.parse(arguments.quarter)
        require_covered(quarter)
        query = find_district(arguments.district), parse_area(arguments.area), quarter
        _show(benchmark(snapshot.load(arguments.snapshot), *query), arguments.json, _benchmark_text)


def _flush_output():
    try:
        sys.stdout.flush()
    except OSError as error:
        # The reader is gone. Discard the rest, or Python reports the same problem again at exit.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        raise DataError("The output could not be written.") from error


def _complain(text):
    """Report a problem in one line; the exit code must survive when nobody can read it."""
    try:
        print(text, file=sys.stderr, flush=True)
    except OSError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stderr.fileno())


def main(argv=None) -> int:
    if sys.stderr is None:  # started without a console
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        _complain("Data problem: There is nowhere to write the output.")
        return 3
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        try:
            run(_parser().parse_args(argv))
        finally:
            _flush_output()
    except InputError as error:
        _complain(f"Input problem: {_one_line(error)}")
        return 2
    except (DataError, OSError) as error:
        _complain(f"Data problem: {_one_line(error)}")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
