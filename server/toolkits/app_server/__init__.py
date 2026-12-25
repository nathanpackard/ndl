"""app-server (Bugalug toolkit): the server basics every app needs.

    from server.toolkits.app_server import create, serve

    def make_app(context):
        app = create("Recipe Box", context, web_dist=ROOT / "web" / "dist")
        ...                        # the app's own API: routes under /api/
        return app

    if __name__ == "__main__":
        serve(make_app, port=8800)

What it decides for the app, so no app has to learn it the hard way:
  - The page (index.html and anything not under assets/) is always sent in full with
    Cache-Control: no-cache, never "304 not modified": a page put back by an undone change can be
    older than the one a browser holds, and must still replace it.
  - Built assets (web/dist/assets/, names carry a content hash) are cached for good: a new build has
    new names.
  - Any other path that isn't /api/... gets the page, so the web app can have its own routes.
  - GET /api/health says the app is up, and which context it's working on.
  - The context (the user's data the app works on) comes only from Bugalug: --context, or the
    BUGALUG_CONTEXT environment variable. The app never goes looking for one.
  - The app answers only to this computer: a request addressed to another name (someone on the network,
    or a website pointing its own name here) is refused, and so is a change asked for by another site's
    page. Name other hosts with create(hosts=...) or the APP_HOSTS environment variable.
  - A request's body is limited (create(max_body=...), 100 MB unless said otherwise).
  - inside(folder, path) is how a path from a request becomes a file: never outside the folder.
  - An app that declares its "reach" in bugalug.json is held to it (limits.py), and toolkits hold to the
    creator's answers.
"""

import argparse
import inspect
import os
import warnings
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import access, caller, limits  # noqa: F401
from .caller import caller_headers  # noqa: F401  (what an app and its toolkits import)

VERSION = "1.2.1"
HERE = ("127.0.0.1", "localhost", "::1")  # the names this computer answers to
HOSTS_ENV = "APP_HOSTS"
MAX_BODY = 100 * 1024 * 1024


class Reply(BaseModel):
    """Base for every reply model: a field with a default is still always in a reply, and the API
    description says so, so the web page's generated types don't treat it as maybe-missing."""
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
CONTEXT_ENV = "BUGALUG_CONTEXT"
NOT_BUILT = ("<!doctype html><meta charset=utf-8><title>Not built yet</title>"
             "<p style='font:16px system-ui;margin:2em'>The web page isn't built yet. "
             "Run <code>./setup.sh</code> (or <code>npm run build</code> in <code>web/</code>).</p>")


class Health(Reply):
    ok: bool = True
    app: str
    context: Optional[str] = None


def context_from(value=None):
    """The context folder from an argument or the environment, or None (the app runs without one).
    DEPRECATED (2.0): an app under Bugalug is started with no data and opens its own through the contexts toolkit (`contexts_backend`); this is only
    for an app whose bugalug.json still has Bugalug hand it a folder (`{context}`), until it moves."""
    value = value or os.environ.get(CONTEXT_ENV)
    if value:
        warnings.warn("app-server 2.0: being handed a context folder at start is deprecated; ask `contexts/list` and `contexts/open` "
                      "(the contexts toolkit 2.0) instead.", DeprecationWarning, stacklevel=2)
    return Path(value).expanduser().resolve() if value else None


class Outside(ValueError):
    """A path that would leave the folder it was meant to stay in."""


def inside(folder, relative):
    """The file `relative` (a path from a request, or from data someone else wrote) inside `folder`.
    Raises Outside if it would leave the folder, by "..", an absolute path or a link."""
    folder = Path(folder).resolve()
    path = (folder / relative).resolve()
    if path != folder and folder not in path.parents:
        raise Outside(f"{relative!r} is outside the folder")
    return path


class _TooBig(HTTPException):
    def __init__(self):
        super().__init__(413, "That's more than this app accepts at once.")


class Guard:
    """What every request passes: the right name, not another site's page, not too big. Adds the headers that keep
    browsers careful. (Plain ASGI, so it covers every route, file and stream.)"""

    def __init__(self, app, hosts=(), max_body=MAX_BODY):
        self.app, self.max_body = app, max_body
        self.hosts = {h.strip().strip("[]").lower() for h in (*HERE, *hosts) if h.strip()}
        # only a page on this computer (Bugalug's preview) may show the app in a frame
        frames = " ".join(f"http://{h}:*" for h in sorted(self.hosts) if ":" not in h)
        self.headers = [(b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"no-referrer"),
                        (b"content-security-policy", f"frame-ancestors 'self' {frames}".encode())]

    def refusal(self, scope, headers):
        """Why this request isn't answered, or None."""
        pretend = (scope.get("client") or ("",))[0] == "testclient"  # FastAPI's TestClient, never the network
        allowed = self.hosts | ({"testserver"} if pretend else set())
        if urlsplit("//" + headers.get("host", "")).hostname not in allowed:
            return "This app isn't served under that name."
        origin = headers.get("origin")  # a website elsewhere must not change (or send away) anything
        if scope.get("method", "") not in ("GET", "HEAD", "OPTIONS") and origin and urlsplit(origin).hostname not in allowed:
            return "Only this app's own page can do that."
        return None

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        why = self.refusal(scope, headers)
        if scope["type"] == "websocket":
            if why:
                return await send({"type": "websocket.close", "code": 1008})
            token = caller.set_ticket(headers.get(caller.HEADER.lower(), ""))
            try:
                return await self.app(scope, receive, send)
            finally:
                caller.reset_ticket(token)
        if why:
            return await JSONResponse({"detail": why}, 403)(scope, receive, send)
        length = headers.get("content-length", "")
        if length.isdigit() and int(length) > self.max_body:
            return await JSONResponse({"detail": _TooBig().detail}, 413)(scope, receive, send)
        got = 0

        async def limited():
            nonlocal got
            message = await receive()
            got += len(message.get("body", b""))
            if got > self.max_body:
                raise _TooBig()
            return message

        async def careful(message):
            if message["type"] == "http.response.start":
                there = {k.lower() for k, _ in message.get("headers", [])}
                message = {**message, "headers": [*message.get("headers", []),
                                                  *[h for h in self.headers if h[0] not in there]]}
            await send(message)

        token = caller.set_ticket(headers.get(caller.HEADER.lower(), ""))   # (kept for this request: see caller.py)
        try:
            await self.app(scope, limited, careful)
        finally:
            caller.reset_ticket(token)


def create(name, context=None, web_dist=None, hosts=(), max_body=MAX_BODY, **fastapi_args):
    """A FastAPI app with the health check, and (if web_dist is given) the built web page.
    Add the app's own routes under /api/, in any order: the page answers only what they don't."""
    app = FastAPI(title=name, **fastapi_args)
    app.state.context = context      # (deprecated, 2.0: None for an app that opens its own data; the contexts toolkit says which is open)
    app.add_middleware(Guard, hosts=(*hosts, *os.environ.get(HOSTS_ENV, "").split(",")), max_body=max_body)

    @app.get("/api/health", tags=["app-server"], response_model=Health)
    def health() -> Health:
        """The app is up, and which context it's working on."""
        return Health(app=name, context=str(context) if context else None)

    if web_dist is not None:
        mount_web(app, Path(web_dist))
    return app


def mount_web(app, dist):
    """Serve the built web page (see the module's notes on caching) for any GET that no route
    answers, outside /api/. It's a fallback, so the app's routes can be added before or after."""
    dist = Path(dist).resolve()

    def page(path):
        f = (dist / path).resolve()
        if path and f.is_file() and dist in f.parents:
            if path.startswith("assets/"):
                return FileResponse(f, headers={"Cache-Control": "public, max-age=31536000, immutable"})
            return _always_full(f)
        index = dist / "index.html"
        if not index.is_file():
            return HTMLResponse(NOT_BUILT, 503, headers={"Cache-Control": "no-cache"})
        return _always_full(index)

    async def fallback(request: Request, exc: StarletteHTTPException):
        path = request.scope.get("path", "/").lstrip("/")
        if exc.status_code == 404 and request.method in ("GET", "HEAD") and not (path == "api" or path.startswith("api/")):
            return page(path)
        return await http_exception_handler(request, exc)

    app.add_exception_handler(StarletteHTTPException, fallback)
    return page


class _FullFile(FileResponse):
    """A file with no ETag or Last-Modified: with neither, a browser can't ask "modified since?",
    so it always gets the file itself (no-cache makes it ask every time)."""

    def set_stat_headers(self, stat_result):
        super().set_stat_headers(stat_result)
        for h in ("etag", "last-modified"):
            if h in self.headers:
                del self.headers[h]


def _always_full(f):
    return _FullFile(f, headers={"Cache-Control": "no-cache"})


def serve(make_app, port, host="127.0.0.1", argv=None):
    """Run the app: `python -m server --port 8800 [--context PATH] [--host 0.0.0.0]`."""
    import uvicorn

    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=port)
    ap.add_argument("--host", default=host)
    ap.add_argument("--context", help="DEPRECATED (2.0): the user's data this app works on (or $BUGALUG_CONTEXT); the app opens its own through Bugalug now")
    ap.add_argument("--no-browser", action="store_true", help="accepted for compatibility; never opens one")
    args = ap.parse_args(argv)
    limits.start(Path(__file__).resolve().parents[3])  # the app's folder: server/toolkits/app_server/ is inside it
    context = context_from(args.context)
    takes = [p for p in inspect.signature(make_app).parameters.values() if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.VAR_POSITIONAL)]
    app = make_app(context) if takes else make_app()      # (2.0: `make_app()` takes no context; the old `make_app(context)` still works)
    print(f"{app.title} → http://{args.host}:{args.port}/", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
