"""Compile ndl's Python bindings (native/ndl_python.cpp) into native/build/, when the sources have changed.

Needs a C++17 compiler and Python's headers. Run it with the Python that will import the module."""

import hashlib
import importlib.util
import os
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "native" / "ndl_python.cpp"
# ndl's video codecs, which must each be compiled on their own
CODECS = [ROOT / "imageIO" / "mp4" / name for name in ("minimp4_impl.cpp", "minih264e_impl.cpp")]
OUT = ROOT / "native" / "build"
MODULE = OUT / ("ndl_native" + sysconfig.get_config_var("EXT_SUFFIX"))
STAMP = OUT / "built-from"
# TBB off: ndl's headers include <execution>, which would otherwise need TBB's library where it's installed
FLAGS = ["-O2", "-std=c++17", "-shared", "-fPIC", "-fvisibility=hidden", "-D_GLIBCXX_USE_TBB_PAR_BACKEND=0"]


def compiler():
    return shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")


def missing():
    """What this computer lacks to build the bindings, in words; None if nothing."""
    if not compiler():
        return "there's no C++ compiler"
    if not (Path(sysconfig.get_paths()["include"]) / "Python.h").is_file():
        return "Python's development headers aren't installed"
    if not importlib.util.find_spec("pybind11"):
        return "pybind11 isn't installed"
    return None


def digest():
    headers = [ROOT / "image.h", ROOT / "imageIO.h", ROOT / "mathHelpers.h", ROOT / "utility.h",
               *(f for folder in ("image", "imageIO", "processing") for f in (ROOT / folder).rglob("*.h"))]
    h = hashlib.sha256(" ".join([sys.version, *FLAGS]).encode())
    for f in [SOURCE, *CODECS, *sorted(headers)]:
        h.update(f.relative_to(ROOT).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def build():
    """Build if needed. Returns None when the module is ready, or what's missing to build it.
    A compile error raises subprocess.CalledProcessError."""
    why = missing()
    if why:
        return why
    wanted = digest()
    if MODULE.is_file() and STAMP.is_file() and STAMP.read_text() == wanted:
        return None
    import pybind11

    OUT.mkdir(parents=True, exist_ok=True)
    # built beside and then moved: a running app may have the old one loaded
    fresh = OUT / f"new-{os.getpid()}.so"
    subprocess.run([compiler(), *FLAGS, "-I", pybind11.get_include(), "-I", sysconfig.get_paths()["include"],
                    str(SOURCE), *map(str, CODECS), "-o", str(fresh)], check=True)
    os.replace(fresh, MODULE)
    STAMP.write_text(wanted)
    return None


if __name__ == "__main__":
    # run before the app starts (and by the check): the app works without the bindings, so only the check
    # (--strict) treats a compile error as a failure
    try:
        reason = build()
    except (OSError, subprocess.CalledProcessError) as e:
        if "--strict" in sys.argv:
            raise
        reason = f"it failed to compile ({e})"
    if reason:
        print(f"ndl's bindings weren't built: {reason}.")
