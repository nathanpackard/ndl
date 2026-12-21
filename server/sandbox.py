"""Run Python the person has read and applied, fenced off from the rest of the computer (bubblewrap, or, when the app already runs in its
own VM, that VM: it has no network, no home folder and nothing of the person's, so a second fence adds nothing and bubblewrap isn't there).

It gets the volume on screen, NumPy and ndl's bindings. It has no network, can't see the home folder, can
write nowhere that lasts, and is stopped after a time limit. Without bubblewrap nothing is run at all."""

import functools
import os
import json
import math
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np

import enginebuild

RUNNER = Path(__file__).resolve().parent / "runner.py"
SECONDS = 60
MOST = 256 * 1024 ** 2  # bytes of a volume (or a download) it may hand back
SIDE = 4096
TYPES = ("uint8", "int16", "uint16", "int32", "float32", "float64")  # what a volume can be


def in_vm():
    """Whether the app runs in its own VM (Bugalug marks it): the VM is the fence."""
    return bool(os.environ.get("BUGALUG_SANDBOX"))


def _command(*python):
    """The runner in a clean process (in a VM), or bwrap, with just enough of the system to run the app's Python and ndl's compiled module."""
    if in_vm():
        return [sys.executable, "-I", *(str(RUNNER) if a == "/runner.py" else a for a in python)]
    args = [shutil.which("bwrap"), "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--setenv", "OPENBLAS_NUM_THREADS", "4", "--ro-bind", "/usr", "/usr"]
    for name in ("lib", "lib64", "bin"):
        args += ["--symlink", f"usr/{name}", f"/{name}"]
    args += ["--proc", "/proc", "--dev", "/dev", "--size", str(256 * 1024 ** 2), "--tmpfs", "/tmp"]
    needed = [sys.prefix, sys.base_prefix, enginebuild.MODULE.parent]  # the venv, its Python, the bindings
    for folder in dict.fromkeys(str(p) for p in needed):
        if Path(folder).is_dir() and not Path(folder).is_relative_to("/usr"):
            args += ["--ro-bind", folder, folder]
    args += ["--ro-bind", str(RUNNER), "/runner.py", "--chdir", "/tmp"]
    return [*args, sys.executable, "-I", *python]


@functools.cache
def missing():
    """Why code can't be run here, in words; None if it can."""
    if not in_vm() and not shutil.which("bwrap"):
        return "bubblewrap isn't installed (sudo apt install bubblewrap)"
    try:
        r = subprocess.run(_command("-c", "import numpy"), capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"the sandbox didn't start: {e}"
    return f"this computer wouldn't make a sandbox: {r.stderr.decode(errors='replace')[-300:].strip()}" if r.returncode else None


def run(code, volume, seconds=SECONDS, reference=None, upload=None, export=None):
    """(the new volume or None, what the code printed). ValueError says what went wrong.

    upload is (kind, bytes): a file the code finds at /tmp/in.<kind>. export is a file type: the code writes
    /tmp/out.<kind>, and its bytes are returned in place of a volume."""
    why = missing()
    if why:
        raise RuntimeError(f"Python can't be run safely here: {why}.")
    arrays = {name: a for name, a in (("volume", volume), ("reference", reference)) if a is not None}
    ask = json.dumps({"code": code, "native": str(enginebuild.MODULE.parent),
                      "arrays": {n: {"shape": a.shape, "dtype": a.dtype.name} for n, a in arrays.items()},
                      "upload": f"/tmp/in.{upload[0]}" if upload else None,
                      "export": f"/tmp/out.{export}" if export else None}).encode()
    child = subprocess.Popen(_command("/runner.py"), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             **({"env": {"OPENBLAS_NUM_THREADS": "4", "PATH": "/usr/bin:/bin", "HOME": "/tmp"}, "cwd": "/tmp"} if in_vm() else {}))
    late = threading.Event()

    def stop():
        late.set()
        child.kill()

    timer = threading.Timer(seconds, stop)
    timer.start()

    def feed():
        try:
            child.stdin.write(ask + b"\n")
            for a in arrays.values():
                child.stdin.write(a.tobytes())
            if upload:
                child.stdin.write(upload[1])
            child.stdin.close()
        except OSError:
            pass  # it ended early; its reply (or lack of one) says why

    feeding = threading.Thread(target=feed)
    feeding.start()
    try:
        reply = child.stdout.read(MOST + 65536)  # never more than a reply can be
    finally:
        timer.cancel()
        child.kill()
        child.wait()
        feeding.join()
        child.stdout.close()
    if late.is_set():
        raise ValueError(f"The code was stopped after {seconds} seconds.")
    return _read(reply, export)


def _read(reply, export=None):
    """The runner's reply, believed only as far as it can be checked: the code could have written it."""
    line, _, data = reply.partition(b"\n")
    try:
        head = json.loads(line)
        printed, error, shape, dtype = str(head["printed"]), str(head["error"]), head["shape"], head["dtype"]
    except (ValueError, KeyError, TypeError):
        raise ValueError("The code stopped without an answer (out of memory, or it crashed).") from None
    if error:
        raise ValueError(f"{error}\n{printed}".strip()[-2000:])
    if shape is None:
        return None, printed
    if export:
        return data[:MOST], printed
    if not (isinstance(shape, list) and 2 <= len(shape) <= 4 and all(type(n) is int and 1 <= n <= SIDE for n in shape)):
        raise ValueError(f"result must be a 2D, 3D or 4D array, with sides up to {SIDE}.")
    if dtype not in TYPES:
        raise ValueError("result has a type the app can't keep.")
    size = math.prod(shape) * np.dtype(dtype).itemsize
    if size > MOST:
        raise ValueError(f"result is too big: at most {MOST // 1024 ** 2} MB.")
    if len(data) != size:
        raise ValueError("The code's answer was cut short.")
    return np.frombuffer(data, dtype).reshape(shape).copy(), printed
