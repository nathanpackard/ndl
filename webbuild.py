"""Build the web page (web/ into web/dist/) with npm, when its sources have changed."""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

WEB = Path(__file__).resolve().parent / "web"
STAMP = WEB / "dist" / ".built"  # which sources web/dist/ was built from
VITE = WEB / "node_modules" / ".bin" / "vite"
PACKAGES_STAMP = WEB / "node_modules" / ".packages-stamp"  # which package.json + lock the packages were installed from


def digest():
    files = [WEB / "index.html", WEB / "package.json", WEB / "vite.config.ts", *WEB.glob("package-lock.json"),
             *(f for f in (WEB / "src").rglob("*") if f.is_file())]
    h = hashlib.sha256()
    for f in sorted(files):
        h.update(f.relative_to(WEB).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def packages_digest():
    h = hashlib.sha256()
    for name in ("package.json", "package-lock.json"):
        f = WEB / name
        h.update(name.encode() + b"\0" + (f.read_bytes() if f.is_file() else b"") + b"\0")
    return h.hexdigest()


def declared():
    try:
        package = json.loads((WEB / "package.json").read_text())
    except (OSError, ValueError):
        return []
    return [*package.get("dependencies", {}), *package.get("devDependencies", {})]


def tools_present():
    """True if the commands the build and tests run are there (npm links them last, so a cut-off install lacks some)."""
    return VITE.exists() and ("vitest" not in declared() or (VITE.parent / "vitest").exists())


def packages_present():
    """True if the tools and every package package.json names are installed."""
    return tools_present() and all((WEB / "node_modules" / name / "package.json").is_file() for name in declared())


def packages_current():
    """True when npm install has nothing to do: the packages are there and package.json/package-lock.json are as at the
    last install (packages found with no record of one are taken as current, and recorded). Sources don't matter,
    so a check, which has no network, only runs the build."""
    if not packages_present():
        return False
    if not PACKAGES_STAMP.is_file():
        PACKAGES_STAMP.write_text(packages_digest())
        return True
    return PACKAGES_STAMP.read_text() == packages_digest()


def build(strict=False):
    """True if web/dist/ now matches the sources; False if there's no npm to build with, or (unless strict)
    if the build failed: starting the app mustn't depend on it, since the plain page works without it.
    npm install runs only when the packages are missing or package.json/package-lock.json changed; a package
    that can't be fetched doesn't stop a (non-strict) build with the ones already installed."""
    npm = shutil.which("npm")
    if not npm:
        return False
    wanted = digest()
    if STAMP.is_file() and STAMP.read_text() == wanted and (WEB / "dist" / "index.html").is_file() and packages_present():
        return True      # (a page that is up to date is not enough: the page's tests need the packages too, e.g. after the sandbox disk was reset)
    try:
        if not packages_current():
            if strict:      # (a check has no network: running npm here only fails with npm's own confusing errors)
                raise OSError("the web page's packages are not installed in this environment: "
                              "start the app once (its prepare step installs them)")
            if not tools_present():  # a cut-off install: npm can't rename what it left (ENOTEMPTY), so start afresh
                shutil.rmtree(WEB / "node_modules", ignore_errors=True)
            install = subprocess.run([npm, "install", "--prefer-offline", "--no-audit", "--no-fund"], cwd=WEB).returncode
            if install and strict:
                raise OSError("the web page's packages are not installed in this environment: "
                              "start the app once (its prepare step installs them)")
            if install and not VITE.exists():
                raise OSError("the web page's packages couldn't be installed")
            if install:
                print("Some of the web page's packages couldn't be installed; building with those already here.", flush=True)
            else:
                PACKAGES_STAMP.write_text(packages_digest())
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
