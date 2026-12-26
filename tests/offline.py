"""Keep the tests of the local app on this computer. Two layers:

1. On Linux the operating system: a network namespace that has only the loopback interface. Run a command inside one with
       python tests/offline.py COMMAND ...
   `require_isolation` proves it from inside and must pass before a server, child process or browser starts.
2. On every system an audit hook in each Python process. It refuses and records whatever is not 127.0.0.1. It does not
   see Node, a browser or native code. On Windows it is the only layer.

A process that runs the app starts through `child`, never directly, because a mock or hook in the test process does not
exist in a child process.
"""

import contextlib
import errno
import os
import signal
import socket
import struct
import sys

LOOPBACK = "127.0.0.1"
RECORD = "EPV_OFFLINE_RECORD"  # names the file in which every process notes its blocked attempts
VIOLATION = 97
RESERVED = (socket.AF_INET, ("192.0.2.1", 9)), (socket.AF_INET6, ("2001:db8::1", 9))
SOURCE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")

_guard = None


class NotIsolated(RuntimeError):
    """This process could reach something beyond this computer, so nothing may start."""


def require_isolation():
    """On Linux, prove that there is no way out and that loopback works. Connecting a UDP socket sends no packet."""
    if sys.platform != "linux":
        return
    for family, address in RESERVED:
        if not _unreachable(family, address):
            raise NotIsolated("no isolation, no execution: use python tests/offline.py COMMAND ... on Linux")
    try:
        with socket.create_server((LOOPBACK, 0)) as server, socket.create_connection(server.getsockname(), 5):
            pass
    except OSError as error:
        raise NotIsolated("loopback does not work in this namespace") from error


def _unreachable(family, address):
    try:
        probe = socket.socket(family, socket.SOCK_DGRAM)
    except OSError as error:
        # A kernel without IPv6 cannot create the socket at all, so no process has a way out over IPv6.
        return family == socket.AF_INET6 and error.errno == errno.EAFNOSUPPORT
    with probe:
        try:
            probe.connect(address)
        except OSError as error:
            return error.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH)
    return False


class Guard:
    """An audit hook. It cannot be removed, only switched off, so there is one for each process."""

    def __init__(self, in_child):
        self.in_child = in_child
        self.active = False
        self.blocked = []
        sys.addaudithook(self._hook)

    def _hook(self, event, arguments):
        if self.active and not self._allowed(event, arguments):
            self.blocked.append(event)
            if path := os.environ.get(RECORD):
                with open(path, "a", encoding="ascii") as file:
                    file.write(event + "\n")
            if self.in_child:
                os._exit(VIOLATION)
            raise RuntimeError(f"blocked by the offline guard: {event}")

    def _allowed(self, event, arguments):
        if event == "socket.__new__":
            return arguments[1] in (-1, socket.AF_INET)  # -1: made from an accepted connection
        if event in ("socket.bind", "socket.connect", "socket.sendto", "socket.sendmsg"):
            address = arguments[1]
            connected = address is None and event == "socket.sendmsg"
            return connected or isinstance(address, tuple) and address[0] == LOOPBACK
        if event == "socket.getaddrinfo":
            return arguments[0] == LOOPBACK
        if event in ("socket.gethostbyname", "socket.gethostbyaddr", "socket.getnameinfo", "webbrowser.open", "os.startfile"):
            return False
        if event in ("subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.fork", "os.forkpty", "os.spawn"):
            return not self.in_child  # the app starts no other program
        return True


def guard(in_child=False) -> Guard:
    """Return the one guard of this process, switched on."""
    global _guard
    if _guard is None:
        _guard = Guard(in_child)
    _guard.active = True
    return _guard


def child(*arguments) -> list[str]:
    """Return the command that starts the app with these arguments behind the guard."""
    return [sys.executable, "-I", "-B", os.path.abspath(__file__), "--app", *arguments]


def protect(in_child=True) -> Guard:
    """Check the isolation, then install the guard. For a process that serves the app."""
    require_isolation()
    return guard(in_child)


def _app(arguments):
    protect()
    signal.signal(signal.SIGINT, signal.default_int_handler)  # a shell can start background programs with it ignored
    sys.path.insert(0, SOURCE)
    if arguments[:1] == ["--violate"]:  # for the test of the guard itself
        with contextlib.suppress(Exception):
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM).connect(RESERVED[0][1])
        return 0
    from eesti_property_value import ui

    return ui.main(arguments)


def _enter():
    """Move this process into a new network namespace and switch its loopback interface on."""
    import fcntl

    user, group = os.getuid(), os.getgid()
    os.unshare(os.CLONE_NEWNET | (os.CLONE_NEWUSER if user else 0))
    if user:  # keep the same user inside
        for name, text in (("setgroups", "deny"), ("uid_map", f"{user} {user} 1"), ("gid_map", f"{group} {group} 1")):
            with open(f"/proc/self/{name}", "w", encoding="ascii") as file:
                file.write(text)
    up = struct.pack("16sh", b"lo", 0x41).ljust(40, b"\0")  # struct ifreq with IFF_UP and IFF_RUNNING
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as control:
        fcntl.ioctl(control, 0x8914, up)  # SIOCSIFFLAGS


if __name__ == "__main__":
    if sys.argv[1:2] == ["--app"]:
        sys.exit(_app(sys.argv[2:]))
    if sys.platform != "linux" or len(sys.argv) < 2:
        sys.exit("usage, on Linux only: python tests/offline.py COMMAND ...")
    _enter()
    require_isolation()
    os.execvp(sys.argv[1], sys.argv[1:])
