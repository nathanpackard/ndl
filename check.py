"""Run the web app's tests: python check.py

A fresh copy of the app (the one tested before publishing) has no packages installed. If this Python
lacks any, they're installed from requirements.txt into the copy's own .venv first."""

import importlib.util
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NEEDED = ("fastapi", "httpx2", "uvicorn")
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
    sys.exit(subprocess.run([python_with_packages(), *TESTS], cwd=ROOT).returncode)
