"""Serve the local app for browser work: invented data, an invented land answer, the guard, no way out.

    python tests/offline.py python tests/ui_harness.py MODE [--quarterly] [--land ANSWER] [--port N]

MODE is `demo`, `snapshot` or `none`. In the last two the land lookup is the real code with an invented transport.
ANSWER is `ok`, `slow` (three seconds) or `refused` (status 500). The address is printed as in the app; Ctrl+C stops it.
Start the browser in the same namespace with --host-resolver-rules="MAP * ~NOTFOUND, EXCLUDE 127.0.0.1".
"""

import argparse
import contextlib
import json
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

if __name__ == "__main__":
    ROOT = Path(__file__).resolve().parents[1]
    sys.dont_write_bytecode = True
    sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from tests import offline


def land_answer(url, headers, timeout, max_bytes):
    """Stand in for `land.https_get` with an invented parcel that has the requested identifier."""
    tunnus = parse_qs(urlsplit(url).query)["CQL_FILTER"][0].removeprefix("tunnus='").removesuffix("'")
    properties = {"tunnus": tunnus, "maks_hind": 50000, "pindala": 1000, "siht1": "Invented use", "so_prts1": 100}
    feature = {"type": "Feature", "geometry": None, "properties": properties}
    return 200, {}, json.dumps({"type": "FeatureCollection", "features": [feature]}).encode()


def slow_answer(*arguments):
    time.sleep(3)
    return land_answer(*arguments)


def refused_answer(*arguments):
    return 500, {}, b""


ANSWERS = {"ok": land_answer, "slow": slow_answer, "refused": refused_answer}


def main():
    offline.protect()  # before the app is loaded and before anything is opened
    from eesti_property_value import page, snapshot, ui, window
    from tests import demo_window

    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("mode", choices=("demo", "snapshot", "none"))
    parser.add_argument("--quarterly", action="store_true")
    parser.add_argument("--land", choices=ANSWERS, default="ok")
    parser.add_argument("--port", type=int, default=0)
    options = parser.parse_args()
    quarterly = page.render(snapshot.load(ROOT / "examples" / "synthetic")) if options.quarterly else None
    if options.mode == "demo":
        server = ui.make_server(demo=True, quarterly=quarterly, port=options.port)
    else:
        loaded = window.load(demo_window.DEMO) if options.mode == "snapshot" else None
        server = ui.make_server(window=loaded, quarterly=quarterly, land_transport=ANSWERS[options.land], port=options.port)
    with server, contextlib.suppress(KeyboardInterrupt):
        print(f"Open {server.origin}/ - press Ctrl+C to stop.", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
