"""Run the app: python -m server --port 8801 [--context PATH]"""

import subprocess

import webbuild
from server.app import BUILT_PAGE, PLAIN_PAGE, make_app
from server.toolkits.app_server import serve


def current_page():
    """The full page, rebuilt if its sources changed (after an undo, say); else the plain one."""
    try:
        if webbuild.build():
            return BUILT_PAGE
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"The web page couldn't be built, so the plain page is shown: {e}", flush=True)
    return PLAIN_PAGE


page = current_page()
serve(lambda context: make_app(context, page), port=8801)
