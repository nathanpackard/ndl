"""Run the app: python -m server --port 8801 [--context PATH]"""

import subprocess

import enginebuild
import webbuild


def current_engine():
    """ndl's bindings, rebuilt if the C++ changed (after an undo, say). The app runs without them."""
    try:
        reason = enginebuild.build()
        if reason:
            print(f"ndl's filters are off: {reason}.", flush=True)
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"ndl's filters couldn't be built: {e}", flush=True)


current_engine()  # before server.app, which loads them

from server.app import BUILT_PAGE, PLAIN_PAGE, make_app  # noqa: E402
from server.toolkits.app_server import serve  # noqa: E402


def current_page():
    """The full page, rebuilt if its sources changed; else the plain one."""
    try:
        if webbuild.build():
            return BUILT_PAGE
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"The web page couldn't be built, so the plain page is shown: {e}", flush=True)
    return PLAIN_PAGE


page = current_page()
serve(lambda context: make_app(context, page), port=8801)
