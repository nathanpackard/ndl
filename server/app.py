"""The ndl web app: serves the web page and ndl's own viewer, and the assistant's API.

The app's own routes go under /api/. The server basics (this computer only, no caching of the page,
health check) come from the app-server toolkit."""

from pathlib import Path

from fastapi.responses import FileResponse
from pydantic import BaseModel

from server import assistant
from server.assistant import make_assistant
from server.toolkits.ai_assistant import router
from server.toolkits.app_server import access, create
from server.toolkits.media_studio import router as media_router
from server.toolkits.media_studio.gateway_media import GatewayMedia
from server.workspace import Workspace, images_router, volume_router

ROOT = Path(__file__).resolve().parent.parent
PLAIN_PAGE = ROOT / "web" / "page"  # needs no build step: shown when the full page couldn't be built
BUILT_PAGE = ROOT / "web" / "dist"
# served from where they are: the viewer is shared with the tutorials and apps/, the sample with both pages
SCRIPTS = {"ndlviewer.js": ROOT / "web" / "ndlviewer.js", "sample.js": PLAIN_PAGE / "sample.js"}


def script_route(path):
    def send():
        return FileResponse(path, media_type="text/javascript", headers={"Cache-Control": "no-cache"})

    return send


class CodeToCheck(BaseModel):
    code: str


class CodeCheck(BaseModel):
    problems: list[str]


class MediaAccess(BaseModel):
    allowed: bool
    why: str


def make_app(page=PLAIN_PAGE, media=None):
    app = create("ndl", web_dist=page)
    for name, path in SCRIPTS.items():
        app.get(f"/api/{name}", include_in_schema=False)(script_route(path))
    app.include_router(router(make_assistant(None)))
    workspace = Workspace()
    app.include_router(volume_router(workspace))
    app.include_router(images_router(workspace))
    app.include_router(media_router(engine=media or GatewayMedia()))  # making images from words (`media` is a pretend host in tests), on this computer's own models (the creator's answers narrow it)

    @app.post("/api/check-code", response_model=CodeCheck)
    def check_code(body: CodeToCheck) -> CodeCheck:
        """The mistakes in a program that are certain, before it is run (the same check the assistant's reply gets)."""
        return CodeCheck(problems=assistant.problems_in(body.code))

    @app.get("/api/media-access", response_model=MediaAccess)
    def media_access() -> MediaAccess:
        """Whether the person using the app may make pictures from words now (a visitor of an opened app may not, unless the owner set something aside)."""
        entry = access.may("media")
        allowed = entry.get("allowed") is True
        why = entry.get("why") if isinstance(entry.get("why"), str) else ""
        return MediaAccess(allowed=allowed, why="" if allowed else why or "Making pictures isn't available to you here.")

    return app
