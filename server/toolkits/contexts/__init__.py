"""contexts (Bugalug toolkit): each user's own workspaces in the app, and Save & History for each.

    from .toolkits.contexts import Library, History, library_router, history_router

    lib = Library("recipe-box", folder=".bugalug", starter=ROOT / "starter", noun="cookbook")
    app.include_router(library_router(lib, current=lambda: app.state.context))      # /api/contexts
    app.include_router(history_router(lambda: History(app.state.context) if app.state.context else None))
    app.include_router(sharing_router(lambda id: Sharing(app.state.context) if app.state.context else None))

Opening another context: under Bugalug, the platform restarts the app on it (the reply says where to
go: {"redirect": ...}); on its own, the app passes `switch(path)` to library_router and handles it.
"""

import os
from pathlib import Path
from typing import Callable, Literal, Optional
from urllib.parse import quote

from fastapi import APIRouter, FastAPI, HTTPException
from pydantic import BaseModel, Field

from ..app_server import Reply
from . import github
from .branches import Branches, slug
from .collab import collab_router
from .history import History
from .library import Library, bugalug_home
from .share import Sharing, clone, folders

VERSION = "1.13.0"


class ContextItem(Reply):
    path: str
    title: str
    subtitle: str = ""
    author: str = ""
    archived: bool = False
    exists: bool = True
    current: bool = False
    opened: Optional[float] = None
    added: Optional[float] = None
    branch: Optional[str] = None
    version_of: Optional[str] = Field(None, description="the context this is a version of")
    ahead: int = Field(0, description="saves in this version not in the original")
    behind: int = Field(0, description="saves in the original not in this version")


class ContextList(Reply):
    items: list[ContextItem]
    noun: str
    parent: str = Field(description="where a new one goes unless the person says")
    current: Optional[str] = None


class NewContext(BaseModel):
    title: str
    subtitle: str = ""
    author: str = ""
    parent: Optional[str] = None


class ImportRequest(BaseModel):
    address: str = Field(min_length=1, max_length=400)
    parent: Optional[str] = None


class PathRequest(BaseModel):
    path: str


class AddRequest(BaseModel):
    path: str
    setup: bool = False
    title: Optional[str] = None


class Added(Reply):
    path: str
    added: bool
    needs_setup: bool
    title: str


class RenameRequest(BaseModel):
    path: str
    title: str


class ArchiveRequest(BaseModel):
    path: str
    archived: bool = True


class VersionRequest(BaseModel):
    path: str
    name: str


class DuplicateRequest(BaseModel):
    path: str
    title: Optional[str] = None


class Made(Reply):
    path: str


class Opened(Reply):
    redirect: Optional[str] = Field(None, description="go here (Bugalug restarts the app on the context)")
    switched: bool = False


class Done(Reply):
    ok: bool = True
    message: str = ""


def _guard(fn):
    try:
        return fn()
    except LookupError as e:
        raise HTTPException(404, str(e))
    except (ValueError, PermissionError) as e:
        raise HTTPException(400, str(e))


def library_router(lib: Library, current: Callable[[], Optional[Path]] = lambda: None,
                   switch: Optional[Callable[[Path], None]] = None, default_parent: Optional[Path] = None,
                   prefix="/api/contexts") -> APIRouter:
    r = APIRouter(prefix=prefix, tags=["contexts"])

    def parent():
        c = current()
        return Path(default_parent) if default_parent else (Path(c).parent if c else Path.home())

    def item(path):
        return next(i for i in lib.list(current()) if i["path"] == str(Path(path).resolve()))

    @r.get("", response_model=ContextList)
    def list_contexts() -> ContextList:
        """Every one of the person's contexts in this app (versions right after their original)."""
        c = current()
        return ContextList(items=lib.list(c), noun=lib.noun, parent=str(parent()), current=str(c) if c else None)

    @r.post("", response_model=ContextItem)
    def create(new: NewContext) -> ContextItem:
        """A new context from the app's starter."""
        return _guard(lambda: item(lib.create(new.title, new.parent or parent(), new.subtitle, new.author)))

    @r.post("/add", response_model=Added)
    def add(req: AddRequest) -> Added:
        """Add an existing folder (set it up as a context only when setup is true)."""
        return _guard(lambda: Added(**lib.add(req.path, req.setup, req.title)))

    @r.post("/import", response_model=ContextItem)
    def get_shared(req: ImportRequest) -> ContextItem:
        """A context someone shared, brought from its address into a new folder."""
        def do():
            marker = lib.marker(Path("x")).relative_to("x")
            path = clone(req.address, req.parent or parent(), str(marker))
            lib.remember(path, opened=False)
            return item(path)
        return _guard(do)

    @r.post("/rename", response_model=Done)
    def rename(req: RenameRequest) -> Done:
        _guard(lambda: lib.rename(req.path, req.title))
        return Done()

    @r.post("/archive", response_model=Done)
    def archive(req: ArchiveRequest) -> Done:
        _guard(lambda: lib.archive(req.path, req.archived))
        return Done()

    @r.post("/version", response_model=ContextItem)
    def version(req: VersionRequest) -> ContextItem:
        """A new version: a git branch of the context, in its own folder beside it."""
        return _guard(lambda: item(lib.version(req.path, req.name)))

    @r.post("/duplicate", response_model=ContextItem)
    def duplicate(req: DuplicateRequest) -> ContextItem:
        return _guard(lambda: item(lib.duplicate(req.path, req.title)))

    @r.post("/trash", response_model=Done)
    def trash(req: PathRequest) -> Done:
        """Move a context to the trash (its folder is kept in ~/.bugalug/trash)."""
        moved = _guard(lambda: lib.trash(req.path, current()))
        return Done(message=f"Moved to {moved}" if moved else "Taken out of the list.")

    @r.post("/open", response_model=Opened)
    def open_context(req: PathRequest) -> Opened:
        """Work on another context."""
        path = Path(req.path).expanduser().resolve()
        if not lib.is_context(path):
            raise HTTPException(404, f"That folder isn't a {lib.noun} any more.")
        lib.remember(path)
        coding = os.environ.get("BUGALUG_CODING_URL")
        if coding:
            return Opened(redirect=f"{coding}open?context={quote(str(path))}")
        if switch is None:
            raise HTTPException(400, "This app can't switch on its own; start it on that one.")
        switch(path)
        return Opened(switched=True)

    return r


class Change(Reply):
    file: str
    change: str = Field(description="new, changed or deleted")
    bookkeeping: bool = False


class Version(Reply):
    ref: str
    time: int
    author: str
    subject: str
    files: list[str]
    bookkeeping: bool = False


class HistoryView(Reply):
    unsaved: list[Change]
    versions: list[Version]


class SaveRequest(BaseModel):
    message: str = ""


class Saved(Reply):
    ref: Optional[str] = Field(None, description="null: there was nothing to save")
    sent: bool = Field(False, description="it was also sent to the shared copy (the person chose Send after saving)")
    message: str = Field("", description="\"Saved, not sent: <reason>\" when sending was wanted and couldn't be done")
    clash: bool = Field(False, description="not sent because two people changed the same thing: choose in Share")


class RefRequest(BaseModel):
    ref: str


class FileRequest(BaseModel):
    file: str


class DiffView(Reply):
    diff: str


def history_router(get_history: Callable[[], Optional[History]], prefix="/api/history",
                   after_save: Callable[[], Optional[Sharing]] = lambda: None) -> APIRouter:
    """after_save(): the Sharing for the same context, so a save also sends when the person chose "Send after saving"."""
    r = APIRouter(prefix=prefix, tags=["history"])

    def h() -> History:
        x = get_history()
        if x is None:
            raise HTTPException(409, "There's nothing open to keep a history of.")
        return x

    @r.get("", response_model=HistoryView)
    def view() -> HistoryView:
        """What's unsaved, and the saved versions (newest first)."""
        x = h()
        return HistoryView(unsaved=x.unsaved(), versions=x.versions())

    @r.post("/save", response_model=Saved)
    def save(req: SaveRequest) -> Saved:
        ref = _guard(lambda: h().save(req.message))
        sharing = after_save()
        done = sharing.after_save() if sharing is not None else {}
        return Saved(ref=ref, sent=done.get("sent", False), message=done.get("message", ""), clash=done.get("clash", False))

    @r.get("/diff", response_model=DiffView)
    def diff(ref: Optional[str] = None, file: Optional[str] = None) -> DiffView:
        """A word diff ([-removed-]{+added+}) of a saved version, or of what's unsaved."""
        return DiffView(diff=_guard(lambda: h().diff(ref, file)))

    @r.post("/undo", response_model=Done)
    def undo(req: RefRequest) -> Done:
        return Done(message=_guard(lambda: h().undo(req.ref)))

    @r.post("/restore", response_model=Done)
    def restore(req: RefRequest) -> Done:
        return Done(message=_guard(lambda: h().restore(req.ref)))

    @r.post("/discard", response_model=Done)
    def discard(req: FileRequest) -> Done:
        _guard(lambda: h().discard(req.file))
        return Done()

    return r


class ShareStatus(Reply):
    address: str = ""
    unsaved: int = 0
    unsent: int = 0
    incoming: int = 0
    who: list[str] = []
    reachable: bool = True
    send_after_saving: bool = Field(False, description="a save also sends (this person's choice, kept on this computer)")


class SettingsRequest(BaseModel):
    send_after_saving: bool


class Clash(Reply):
    file: str
    mine: Optional[str] = None
    theirs: Optional[str] = None
    binary: bool = False
    mine_deleted: bool = False
    theirs_deleted: bool = False


class ShareResult(Reply):
    status: ShareStatus
    changed: bool = False
    sent: bool = False
    clashes: list[Clash] = []
    theirs: str = ""


class SendRequest(BaseModel):
    address: str = Field("", max_length=400, description="where to share it, the first time (or a new place)")


class Choice(BaseModel):
    keep: Literal["mine", "theirs", "both", "text"]
    text: Optional[str] = Field(None, max_length=2_000_000)


class ResolveRequest(BaseModel):
    theirs: str
    choices: dict[str, Choice]
    send: bool = Field(False, description="send it once the choices are in")


class GitHubState(Reply):
    available: bool = Field(description="sign-in is set up on this computer")
    signed_in: bool
    login: str = ""


class GitHubCode(Reply):
    code: str
    address: str
    interval: int


def sharing_router(get_sharing: Callable[[str], Optional[Sharing]], prefix="/api/sharing",
                   busy: Callable[[str], Optional[str]] = lambda id: None) -> APIRouter:
    """get_sharing(id): the Sharing for what the page has open ("" when the app has one context), or None.
    busy(id): why it can't be changed just now, or None."""
    r = APIRouter(prefix=prefix, tags=["sharing"])

    def one(id, change=True) -> Sharing:
        x = _guard(lambda: get_sharing(id))
        if x is None:
            raise HTTPException(409, "There's nothing open to share.")
        if change and busy(id):
            raise HTTPException(409, busy(id))
        return x

    def result(x, done) -> ShareResult:
        return ShareResult(status=ShareStatus(**x.status()), **done)

    @r.get("/github", response_model=GitHubState)
    def github_state() -> GitHubState:
        return GitHubState(**github.status())

    @r.post("/github/start", response_model=GitHubCode)
    def github_start() -> GitHubCode:
        """Begin signing in: a code to type at github.com."""
        return GitHubCode(**_guard(github.start))

    @r.post("/github/poll", response_model=GitHubState)
    def github_poll() -> GitHubState:
        _guard(github.poll)
        return github_state()

    @r.post("/github/signout", response_model=GitHubState)
    def github_signout() -> GitHubState:
        github.sign_out()
        return github_state()

    @r.get("", response_model=ShareStatus)
    def status(id: str = "", look: bool = False) -> ShareStatus:
        """Where things stand; look=true asks the shared copy what's new first (changes nothing here)."""
        return ShareStatus(**_guard(lambda: one(id, False).status(look)))

    @r.post("/send", response_model=ShareResult)
    def send(req: SendRequest, id: str = "") -> ShareResult:
        """Get what others sent, then send mine (with an address: share it there)."""
        x = one(id)

        def do():
            if req.address.strip():
                x.connect(req.address)
            return result(x, x.send())
        return _guard(do)

    @r.post("/settings", response_model=ShareStatus)
    def settings(req: SettingsRequest, id: str = "") -> ShareStatus:
        """Turn "Send after saving" on or off. Only this choice: the shared copy's address is only ever set by /send."""
        x = one(id, False)
        _guard(lambda: x.set_send_after_saving(req.send_after_saving))
        return ShareStatus(**_guard(x.status))

    @r.post("/get", response_model=ShareResult)
    def get(id: str = "") -> ShareResult:
        x = one(id)
        return _guard(lambda: result(x, x.get()))

    @r.post("/resolve", response_model=ShareResult)
    def resolve(req: ResolveRequest, id: str = "") -> ShareResult:
        x = one(id)

        def do():
            done = x.resolve(req.theirs, {f: c.model_dump() for f, c in req.choices.items()})
            if req.send and not done["clashes"]:
                done = x.send()
            return result(x, done)
        return _guard(do)

    return r


def schema_app() -> FastAPI:
    """Just this toolkit's API, for generating its web types (web/schema.d.ts)."""
    app = FastAPI(title="contexts")
    app.include_router(library_router(Library("schema")))
    app.include_router(history_router(lambda: None))
    app.include_router(sharing_router(lambda id: None))
    app.include_router(collab_router(lambda: None, lambda: "me"))
    return app


__all__ = ["Library", "History", "Sharing", "clone", "folders", "library_router", "history_router", "sharing_router",
           "schema_app", "bugalug_home", "Branches", "slug", "collab_router"]
