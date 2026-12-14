"""What the running app may reach, and the creator's answers the toolkits hold to.

serve() calls start(app folder) before the app is made; it reads bugalug.json once.

**Reach.** An app with a "reach" entry is held to it:
    "reach": {"network": ["api.example.com", "*.example.org"], "programs": ["ffmpeg"], "folders": [], "ai": []}
together with what its toolkits need (each records its own "reach" under "toolkits"). A network address or a
program that isn't listed is refused with PermissionError. This computer is always reachable, and the app's own
Python can always be run. "any" allows everything of that kind. "folders" and "ai" are shown to people, not
enforced here. An app without "reach" isn't held to anything.

This catches mistakes and surprises (a new library that phones home, a command nobody mentioned). It is not a
sandbox: code written to get round it can, and a program the app runs has its own access.

**Answers.** answers("data-vault") is what the creator chose for a toolkit; toolkits use it to narrow what the
app's code asked for, never to widen it.
"""

import json
import os
import socket
import sys
from pathlib import Path

LOCAL = {"", "localhost", "ip6-localhost", "0.0.0.0", "::", "::1"}

_state = None            # None until start(): nothing is enforced
_resolved = set()        # addresses that allowed names turned into
_told = set()            # refusals already reported
_installed = False


def _local(host):
    host = str(host or "").strip("[]").lower()
    return host in LOCAL or host.startswith("127.") or host.startswith("::ffff:127.") or host == socket.gethostname().lower()


def _listed(host, allowed):
    host = str(host).lower().rstrip(".")
    return any(a == "any" or host == a or (a.startswith("*.") and host.endswith(a[1:])) for a in allowed)


def combined(manifest):
    """The app's own reach plus its toolkits', or None if the app declares none."""
    own = manifest.get("reach")
    if not isinstance(own, dict):
        return None
    out = {k: set() for k in ("network", "programs", "folders", "ai")}
    for part in [own, *[r.get("reach") or {} for r in (manifest.get("toolkits") or {}).values()]]:
        for kind, values in out.items():
            values.update(str(v).lower() if kind == "network" else str(v) for v in part.get(kind) or [])
    return out


def _refuse(kind, what):
    message = (f"This app doesn't say it may reach the {kind} {what!r}. If it should, add it under "
               f"\"reach\" → \"{'network' if kind == 'address' else 'programs'}\" in bugalug.json and restart the app.")
    if (kind, what) not in _told:
        _told.add((kind, what))
        print(f"[app] refused: {message}", file=sys.stderr, flush=True)
    raise PermissionError(message)


def _program(path):
    if not _state or _state["reach"] is None or "any" in _state["reach"]["programs"]:
        return
    path = os.fsdecode(path)
    if path == sys.executable or os.path.basename(path) in _state["reach"]["programs"]:
        return
    _refuse("program", os.path.basename(path))


def _address(host):
    if not _state or _state["reach"] is None or _local(host) or host in _resolved:
        return
    if not _listed(host, _state["reach"]["network"]):
        _refuse("address", str(host))


def _audit(event, args):
    if _state is None:
        return
    if event == "subprocess.Popen":
        executable, argv = args[0], args[1]
        _program(executable or (argv if isinstance(argv, (str, bytes)) else argv[0]))
    elif event in ("os.posix_spawn", "os.exec"):
        _program(args[0])
    elif event == "os.system":
        _program("sh")
    elif event in ("socket.connect", "socket.sendto"):
        sock, address = args[0], args[-1]
        if sock.family in (socket.AF_INET, socket.AF_INET6) and isinstance(address, tuple):
            _address(address[0])


def _install():
    global _installed
    if _installed:
        return
    _installed = True
    real = socket.getaddrinfo

    def getaddrinfo(host, *args, **kwargs):
        name = host.decode("ascii", "replace") if isinstance(host, bytes) else host
        if name is not None:
            _address(name)
        found = real(host, *args, **kwargs)
        if _state is not None and name is not None:
            _resolved.update(item[4][0] for item in found)
        return found

    socket.getaddrinfo = getaddrinfo
    sys.addaudithook(_audit)  # (can't be removed: stop() leaves it with nothing to do)


def start(root):
    """Read the app's bugalug.json and hold the app to it from now on. No file, nothing to hold it to."""
    global _state
    try:
        manifest = json.loads((Path(root) / "bugalug.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        _state = None
        return
    _resolved.clear()
    _told.clear()
    _state = {"reach": combined(manifest),
              "answers": {n: r.get("answers") or {} for n, r in (manifest.get("toolkits") or {}).items()}}
    if _state["reach"] is not None:
        _install()


def stop():
    global _state
    _state = None


def answers(toolkit):
    """What the creator chose for a toolkit in this app ({} before start())."""
    return dict(_state["answers"].get(toolkit, {})) if _state else {}
