"""Build the web page (web/ into web/dist/) with npm, when its sources have changed."""

import hashlib
import shutil
import subprocess
from pathlib import Path

WEB = Path(__file__).resolve().parent / "web"
STAMP = WEB / "dist" / ".built"  # which sources web/dist/ was built from


def digest():
    files = [WEB / "index.html", WEB / "package.json", WEB / "vite.config.ts",
             *(f for f in (WEB / "src").rglob("*") if f.is_file())]
    h = hashlib.sha256()
    for f in sorted(files):
        h.update(f.relative_to(WEB).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def build(strict=False):
    """True if web/dist/ now matches the sources; False if there's no npm to build with, or (unless strict)
    if the build failed: starting the app mustn't depend on it, since the plain page works without it.
    A package that can't be fetched doesn't stop a build with the ones already installed."""
    npm = shutil.which("npm")
    if not npm:
        return False
    wanted = digest()
    if STAMP.is_file() and STAMP.read_text() == wanted and (WEB / "dist" / "index.html").is_file():
        return True
    try:
        if subprocess.run([npm, "install", "--no-audit", "--no-fund"], cwd=WEB).returncode:
            if not (WEB / "node_modules" / ".bin" / "vite").exists():
                raise OSError("the web page's packages couldn't be installed")
            print("Some of the web page's packages couldn't be installed; building with those already here.", flush=True)
        subprocess.run([npm, "run", "build"], cwd=WEB, check=True)
    except (OSError, subprocess.CalledProcessError) as e:
        if strict:
            raise
        print(f"The web page couldn't be built: {e}", flush=True)
        return False
    STAMP.write_text(wanted)
    return True


def test():
    """Run the page's own tests (web/src/*.test.ts). Call after build() returned True."""
    subprocess.run([shutil.which("npm"), "test"], cwd=WEB, check=True)
