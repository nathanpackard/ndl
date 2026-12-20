"""Build the web page and run the web app's tests: python check.py

A fresh copy of the app (the one tested before publishing) has no packages installed. If this Python
lacks any, they're installed from requirements.txt into the copy's own .venv first."""

import importlib.util
import subprocess
import sys
import venv
from pathlib import Path

import webbuild

ROOT = Path(__file__).resolve().parent
NEEDED = ("fastapi", "httpx2", "uvicorn", "claude_agent_sdk", "numpy", "pybind11")
TESTS = ["-m", "unittest", "discover", "-s", "tests", "-t", "."]


def python_with_packages():
    if all(importlib.util.find_spec(name) for name in NEEDED):
        return sys.executable
    env = ROOT / ".venv"
    python = env / "bin" / "python"
    if not python.exists():
        venv.create(env, with_pip=True)
    subprocess.run([python, "-m", "pip", "install", "--quiet", "-r", ROOT / "requirements.txt"], check=True)
    return python


if __name__ == "__main__":
    if webbuild.build(strict=True):
        webbuild.test()  # a failing page test fails the check
    else:
        print("npm isn't installed: the web page wasn't built or checked.")
    python = python_with_packages()
    subprocess.run([python, ROOT / "enginebuild.py", "--strict"], cwd=ROOT, check=True)  # a compile error fails the check
    sys.exit(subprocess.run([python, *TESTS], cwd=ROOT).returncode)
