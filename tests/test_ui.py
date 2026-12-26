"""The fail-closed way into the frozen acceptance tests of EPV-009. This file holds no test of its own.

The tests are in frozen/epv009_public.py.txt, byte for byte. They run here under the name tests.test_ui, after proof that
this process cannot leave the computer. See offline.py.
"""

import sys

if __name__ == "__main__":
    sys.exit("not started. On Linux use: python tests/offline.py python -m unittest tests.test_ui")

from tests import offline

offline.require_isolation()  # on Linux without isolation the import fails here, so nothing starts

import hashlib
import os
import tempfile
from pathlib import Path

_FROZEN = Path(__file__).parent / "frozen" / "epv009_public.py.txt"
_SHA256 = "a944d54c35dff486734657bb80186aecf3407094050b99f245f4c1bff249fa45"
_source = _FROZEN.read_bytes()
if hashlib.sha256(_source).hexdigest() != _SHA256:
    raise ImportError(f"{_FROZEN.name} is not the frozen file")
exec(compile(_source, str(_FROZEN), "exec", dont_inherit=True))

# Every child process proves its isolation and notes blocked attempts in the record file before it loads the app.
CHILD = f"""
import sys
sys.dont_write_bytecode = True
sys.path.insert(0, {str(Path(__file__).resolve().parents[1])!r})
from tests import offline
del sys.path[0]
offline.protect()
""" + CHILD

_frozen_set_up, _frozen_tear_down = setUpModule, tearDownModule
_record = None


def setUpModule():
    global _record
    offline.require_isolation()
    handle, name = tempfile.mkstemp(prefix="epv-frozen-")
    os.close(handle)
    _record = Path(name)
    os.environ[offline.RECORD] = name
    _frozen_set_up()


def tearDownModule():
    try:
        _frozen_tear_down()
    finally:
        del os.environ[offline.RECORD]
        blocked = _record.read_text(encoding="ascii")
        _record.unlink()
    if blocked:
        raise AssertionError(f"blocked in a child process: {blocked.split()}")
