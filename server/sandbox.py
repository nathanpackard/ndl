"""Run Python the person has read and applied, fenced off from the rest of the computer (bubblewrap).

It gets the volume on screen, NumPy and ndl's bindings. It has no network, can't see the home folder, can
write nowhere that lasts, and is stopped after a time limit. Without bubblewrap nothing is run at all."""

import functools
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
SECONDS = 30
MOST = 16 * 1024 ** 2  # values in a volume it may hand back
SIDE = 1024


def _command(*python):
    """bwrap, with just enough of the system to run the app's Python and ndl's compiled module."""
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
    if not shutil.which("bwrap"):
        return "bubblewrap isn't installed (sudo apt install bubblewrap)"
    try:
        r = subprocess.run(_command("-c", "import numpy"), capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"the sandbox didn't start: {e}"
    return f"this computer wouldn't make a sandbox: {r.stderr.decode(errors='replace')[-300:].strip()}" if r.returncode else None


def run(code, volume, seconds=SECONDS):
    """(the new volume or None, what the code printed). ValueError says what went wrong."""
    why = missing()
    if why:
        raise RuntimeError(f"Python can't be run safely here: {why}.")
    ask = json.dumps({"code": code, "shape": volume.shape, "native": str(enginebuild.MODULE.parent)}).encode()
    child = subprocess.Popen(_command("/runner.py"), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL)
    late = threading.Event()

    def stop():
        late.set()
        child.kill()

    timer = threading.Timer(seconds, stop)
    timer.start()

    def feed():
        try:
            child.stdin.write(ask + b"\n" + volume.tobytes())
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
    return _read(reply)


def _read(reply):
    """The runner's reply, believed only as far as it can be checked: the code could have written it."""
    line, _, data = reply.partition(b"\n")
    try:
        head = json.loads(line)
        printed, error, shape = str(head["printed"]), str(head["error"]), head["shape"]
    except (ValueError, KeyError, TypeError):
        raise ValueError("The code stopped without an answer (out of memory, or it crashed).") from None
    if error:
        raise ValueError(f"{error}\n{printed}".strip()[-2000:])
    if shape is None:
        return None, printed
    if not (isinstance(shape, list) and 2 <= len(shape) <= 4 and all(type(n) is int and 1 <= n <= SIDE for n in shape)):
        raise ValueError("result must be a 2D, 3D or 4D array, with sides up to 1024.")
    if math.prod(shape) > MOST:
        raise ValueError(f"result is too big: at most {MOST:,} values.")
    if len(data) != math.prod(shape):
        raise ValueError("The code's answer was cut short.")
    return np.frombuffer(data, np.uint8).reshape(shape).copy(), printed
