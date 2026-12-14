"""The ndl web app: serves the page in web/page/ and ndl's own viewer (web/ndlviewer.js).

The app's own routes go under /api/. The server basics (this computer only, no caching of the page,
health check) come from the app-server toolkit."""

from pathlib import Path

from fastapi.responses import FileResponse

from server.toolkits.app_server import create

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "web" / "page"  # plain files, no build step
VIEWER = ROOT / "web" / "ndlviewer.js"  # shared with the tutorials and apps/, so served from where it is


def make_app(context):
    app = create("ndl", context, web_dist=PAGE)

    @app.get("/api/ndlviewer.js", include_in_schema=False)
    def viewer():
        return FileResponse(VIEWER, media_type="text/javascript", headers={"Cache-Control": "no-cache"})

    return app
