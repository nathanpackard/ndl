"""ai-assistant (Bugalug toolkit): an AI assistant that works on the user's context, with the person in
charge of every change.

    from .toolkits.ai_assistant import Assistant, FilesPolicy, Records, router

    assistant = Assistant(
        "recipe-box",
        workdir=lambda: opened_folder(),
        records=Records(lambda: opened_folder() / ".bugalug/state/conversations"),
        policy=FilesPolicy(root=lambda: opened_folder(), editable=lambda rel, mode: rel.startswith("recipes/")),
        prompt=lambda conv: "You help the person keep their recipes. …",
        name="Chef",
    )
    app.include_router(router(assistant))         # the API under /api/assistant

The web side (`<AssistantPanel />` from "@toolkits/ai-assistant") talks to this API: send (or queue)
a message, follow the reply as it streams, approve or decline each proposed edit, undo one, stop.
"""

import asyncio
import json
import os
from urllib.parse import urlsplit
from typing import Any, Callable, Literal, Optional, Union
from urllib.parse import unquote, urlsplit

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from ..app_server import Reply
from . import documents, jobs, models, proposals, team
from .allowance import Allowance
from .changes import Watch
from .engine import AVAILABLE, Assistant, Conversation, Limit, Records, describe_tool, plan_steps
from .hooks import ExtraTool, Memory, Verdict
from .markdown_diff import rendered_diff_html
from .settings import Settings
from .place import on_folder
from .policy import EDIT_TOOLS, READ_TOOLS, Allow, Ask, Deny, FilesPolicy, Hold, diff_html_to_text, edit_preview, word_diff_html
from .shell import command_refusal

VERSION = "2.39.0"
HERE = ("127.0.0.1", "localhost", "::1")
CONTEXT_HEADER = "x-assistant-context"
HEARTBEAT = 5    # seconds between a followed turn's signs of life


class LimitView(Reply):
    state: str = Field(description="ok, warning, limited, or auth (not signed in)")
    message: str = ""
    resets_at: Optional[float] = None
    kind: Optional[str] = None
    utilization: Optional[float] = None


class ConversationSummary(Reply):
    id: str
    title: str = ""
    created: Optional[float] = None
    updated: Optional[float] = None
    mode: str = ""
    log: Optional[str] = None
    turns: int = 0


class Model(Reply):
    about: str = Field("", description="what it's good for, in a line")
    id: str
    label: str
    provider: str
    sends_to: str = Field(description="who receives what is said; empty for a model on this computer")


class Member(Reply):
    name: str
    description: str = ""
    file: str = ""
    tools: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    mcp: list[str] = Field(default_factory=list, description="the outside connections (MCP servers) a helper has")
    extra: list[str] = Field(default_factory=list, description="header fields of a helper nothing reads")
    consulted: int = Field(0, description="how many times it was asked, in the saved conversations")
    last: Optional[float] = Field(None, description="when it was last asked")


class Connection(Reply):
    name: str
    kind: str = Field("", description="stdio, http or sse; or 'not set up' for a name a helper uses that the context doesn't set up")
    configured: bool = True
    used_by: list[str] = Field(default_factory=list)


class Finding(Reply):
    subject: str
    level: str
    message: str
    advice: str = Field("", description="what to do about it")
    fix: str = Field("", description="a request the person can hand to the assistant to put it right")


class Guidance(Reply):
    kind: str = Field(description="rules, agent (a helper) or skill")
    name: str
    file: str
    text: str


class Piece(Reply):
    kind: str = Field(description="heading, item (a rule), para (a paragraph) or fixed (kept exactly as it is)")
    text: str
    level: Optional[int] = None
    marker: Optional[str] = None


class Document(Reply):
    name: str
    label: str
    file: str
    text: str
    exists: bool
    pieces: Optional[list[Piece]] = Field(None, description="the rules and paragraphs, when the app has the person change them one at a time")


class PieceChange(BaseModel):
    op: Literal["change", "remove", "add"]
    index: int = Field(description="which piece (for add: the one it goes after; -1 for the top)")
    old: Optional[str] = Field(None, description="the piece's text as the person saw it, so a change made meanwhile isn't overwritten")
    new: str = ""
    kind: Optional[Literal["item", "para"]] = None


class DocumentChange(BaseModel):
    name: str
    text: str = Field(description="empty clears it")


class GuidanceFiles(Reply):
    files: list[Guidance]
    documents: list[Document] = Field(default_factory=list, description="the documents the app named (a philosophy, a style guide, …)")
    helpers: bool = Field(description="this app uses helpers and skills, so they can be added")


class GuidanceChange(BaseModel):
    kind: Literal["rules", "agent", "skill"]
    name: str
    text: str = Field(description="empty removes the file")


class Lesson(BaseModel):
    text: str


class Node(Reply):
    id: str
    name: str
    kind: str = Field(description="assistant, agent, skill, or missing (named by a helper, not there)")
    layer: int = Field(0, description="its column, left to right: the assistant, helpers, skills")
    used: int = Field(0, description="how many point at it")


class SkillText(BaseModel):
    text: str = Field(description="the whole SKILL.md")
    overwrite: bool = False
    dry: bool = Field(False, description="only check it")


class SkillChecked(Reply):
    ok: bool
    error: str = ""
    name: str = ""
    description: str = ""
    lines: int = 0
    exists: bool = False


class HelperChange(BaseModel):
    name: Optional[str] = Field(None, description="a new name for it (null: keep the one it has)")
    description: str
    tools: Optional[list[str]] = Field(None, description="which tools it may use (null: every tool)")
    skills: list[str] = Field(default_factory=list)


class ConnectionChange(BaseModel):
    server: str
    give: bool = Field(description="True to give the helper this connection, False to take it away")


class Team(Reply):
    agents: list[Member]
    skills: list[Member]
    nodes: list[Node]
    edges: list[list[str]]
    findings: list[Finding]
    connections: list[Connection] = Field(default_factory=list, description="the context's outside connections, with the helpers that have each")
    can_connect: bool = Field(False, description="the person may give a helper a connection or take it away")


class Meter(Reply):
    spent: float = Field(description="dollars used in the last day")
    limit: float = Field(description="dollars allowed in a day")
    resets_at: Optional[float] = Field(None, description="when the oldest use stops counting (a rolling window: room comes back bit by bit)")
    period: str = Field("in the last 24 hours", description="what the numbers count over, in plain words")
    reset: str = Field("", description="when room comes back, in plain words")
    no_reset: bool = False


class AiSettings(Reply):
    categories: dict[str, str] = Field(description="the kinds of change the person decides about, in words")
    uses: dict[str, str] = Field(description="the kinds of work a model can be chosen for, in words")
    interactive: dict[str, str] = Field(description="while talking: do (apply without a card) or ask (a card)")
    unattended: dict[str, str] = Field(description="working alone: do, ask (hold it for review) or never")
    models: dict[str, str] = Field(description="the model chosen for each kind of work; none means the app's own choice")
    suggest_models: bool
    auto_continue: bool = Field(description="after a usage limit, wait for the reset and carry on")
    ask_first: bool = Field(description="working alone, ask its questions up front")
    max_per_run: int
    budget_per_task: float = Field(description="dollars at API rates one task may use when working alone")
    told: dict[str, bool] = Field(default_factory=dict, description="what each message carries: context (what they're looking at), news (what changed since), actions (what it may suggest)")
    offered: list[Model]
    hidden: list[str] = Field(default_factory=list, description="settings that mean nothing for this assistant: not shown")


class AiSettingsChange(BaseModel):
    interactive: Optional[dict[str, str]] = None
    unattended: Optional[dict[str, str]] = None
    models: Optional[dict[str, str]] = None
    suggest_models: Optional[bool] = None
    auto_continue: Optional[bool] = None
    ask_first: Optional[bool] = None
    max_per_run: Optional[int] = None
    budget_per_task: Optional[float] = None
    told: Optional[dict[str, bool]] = None


class Told(BaseModel):
    text: str = Field(max_length=500, description="something the assistant should know at its next message (the person's answer to its suggestion)")


class Can(Reply):
    settings: bool = True
    model: bool = True
    told: bool = True
    team: bool = True
    rules: bool = True
    conversations: bool = True
    connections: bool = False


class Look(Reply):
    theme: str = Field("follow", description="follow (the app's own colours), light or dark")
    accent: str = Field("", description="a CSS colour for the main button and the active tab; empty means the app's own")
    icon: str = Field("", description="an emoji or a few letters shown by the name; empty means none")


class Overview(Reply):
    available: bool
    name: str
    guidance: bool = Field(False, description="the person can read and change what it works from")
    modes: dict[str, str]
    models: list[Model]
    model: str = Field("", description="the one used unless the person picks another")
    team: bool = Field(False, description="the app uses helpers and skills, and this context has some")
    limit: LimitView
    settings: bool = Field(False, description="the person can read and change the AI settings (⚙)")
    told: dict[str, bool] = Field(default_factory=lambda: {"context": True, "news": True, "actions": True}, description="what each message carries now: the creator's rule for a part, else the person's own choice (settings)")
    can: Can = Field(default_factory=Can, description="what the people using the app may change (the creator decides)")
    look: Look = Field(default_factory=Look, description="how the creator wants it to look")
    apply_repair_rounds: int = Field(0, description="how often a failed Apply goes back to the model for a corrected proposal (0: never)")
    told_open: dict[str, bool] = Field(default_factory=lambda: {"context": True, "news": True, "actions": True}, description="which of those the person may change (the creator can fix a part on or off)")
    suggest_models: bool = Field(False, description="the assistant may suggest a different model (shown as Switch / Stay)")
    coding_url: Optional[str] = Field(None, description="where an app-change request can be handed on, when the app runs on Bugalug")
    allowance: Optional[Meter] = Field(None, description="the usage meter, when the app sets an allowance")
    conversations: list[ConversationSummary]
    cost: bool = Field(False, description="show what each turn cost (the creator decides)")
    account_url: Optional[str] = Field(None, description="where the person adds their AI keys, when the app runs on Bugalug")
    account_here: bool = Field(False, description="keys, plan and usage are managed on this page (Bugalug's own pages only)")


class QueueItem(Reply):
    id: str
    text: str
    time: float
    editing: bool = False


class Turn(Reply):
    model_config = ConfigDict(extra="allow", json_schema_serialization_defaults_required=True)
    time: float
    text: str = ""
    events: list[dict[str, Any]] = Field(default_factory=list, description="text, tool, permission, refused, edited, undo, limit, error, …")
    cost: float = 0.0


class ConversationView(Reply):
    model_config = ConfigDict(extra="allow", json_schema_serialization_defaults_required=True)
    id: str
    title: str = ""
    mode: str = ""
    busy: bool = False
    run: dict[str, Any] = Field(default_factory=dict, description="what a running turn is doing: state (idle, model, tool, check), since, last_activity, quiet")
    turns: list[Turn] = Field(default_factory=list)
    queue: list[QueueItem] = Field(default_factory=list)


class NewConversation(BaseModel):
    mode: Optional[str] = None


class Created(Reply):
    id: str


class Message(BaseModel):
    text: str
    mode: Optional[str] = None
    model: Optional[str] = None
    context: str = Field("", max_length=200_000, description="what the person is looking at, and what can be proposed")
    apply_failed: Optional[str] = Field(None, max_length=4000, description="run-time repair: the plain error text of an Apply that failed (text only, no data); `text` is then ignored and the toolkit writes the follow-up")
    action: str = Field("", max_length=200, description="with apply_failed: the name of the action that failed")


class Sent(Reply):
    state: str = Field(description="started, or queued (a turn is running: it goes when that one ends)")
    queue: list[QueueItem] = Field(default_factory=list)


class QueueChange(BaseModel):
    text: Optional[str] = None
    editing: Optional[bool] = Field(None, description="true while the person edits it: the queue waits")


class Order(BaseModel):
    ids: list[str]


class Decision(BaseModel):
    allow: bool
    note: str = ""


class HeldDecision(BaseModel):
    conversation: str
    event: str
    allow: bool
    note: str = ""


class AccountKey(BaseModel):
    id: str
    label: str
    hint: str = ""
    link: str = Field("", description="where to get such a key")
    saved: str = Field("", description="the saved key's last characters, or empty: a key is never sent back")


class AccountMeter(BaseModel):
    label: str
    percent: int
    note: str = Field("", description="the period and when it resets together, in plain words")
    period: str = Field("", description="what the percentage counts over: this week, in this 5-hour window")
    resets_at: Optional[float] = Field(None, description="epoch seconds the window resets (None before first use)")
    reset: str = Field("", description="when it resets, in plain words: resets Monday, resets in 3 hours")
    no_reset: bool = False


class AccountOption(BaseModel):
    value: str
    label: str


class AccountSetting(BaseModel):
    id: str
    label: str
    help: str = ""
    value: str = ""
    options: list[AccountOption] = Field(default_factory=list, description="none: a tick box, value \"on\" or \"\"")


class AccountLocal(BaseModel):
    state: Literal["ready", "no_models", "stopped", "missing"]
    message: str
    models: list[str] = Field(default_factory=list)
    link: str = ""


class AccountUsed(BaseModel):
    label: str
    text: str


class Account(BaseModel):
    used_today: list[AccountUsed] = Field(default_factory=list, description="what was USED today, one row per source (not a limit)")
    used_today_heading: str = ""
    local: Optional[AccountLocal] = Field(None, description="the models on this computer")
    summary: str = ""
    keys: list[AccountKey] = Field(default_factory=list)
    meters: list[AccountMeter] = Field(default_factory=list)
    settings: list[AccountSetting] = Field(default_factory=list)


class AccountChange(BaseModel):
    action: Literal["save", "test", "forget", "set"]
    id: str
    value: str = ""


class AccountResult(BaseModel):
    ok: bool
    message: str
    account: Account


class Done(Reply):
    ok: bool = True
    message: str = ""


class WorkItem(BaseModel):
    """One piece of the person's own work in this app, as the scheduler tells it (never anyone else's)."""
    id: str
    kind: str = ""
    what: str = ""
    parent: Optional[str] = None
    state: Literal["waiting", "running", "done", "failed", "cancelled"]
    seconds: float = 0
    progress: Optional[float] = None
    status: str = ""


class Work(Reply):
    jobs: list[WorkItem] = []
    busy: bool = False       # the computer is busy with someone else's work (they are never named)


def only_this_computer(request: Request):
    """The assistant spends the owner's login, keys and computer: it answers only a page on this computer, addressed
    to it by name (not someone on the network, another site's page, or a site pointing its name here)."""
    pretend = bool(request.client) and request.client.host == "testclient"  # FastAPI's TestClient, never the network
    here = (*HERE, "testclient", "testserver") if pretend else HERE
    host = urlsplit("//" + request.headers.get("host", "")).hostname
    origin = request.headers.get("origin")
    if (not request.client or request.client.host not in here or host not in here
            or (origin and urlsplit(origin).hostname not in here)):
        raise HTTPException(403, "The assistant is only for a page on this computer.")


def router(assistant: Union[Assistant, Callable[[str], Assistant]], prefix="/api/assistant") -> APIRouter:
    """The API for one assistant, or for one per thing the person has open (a film, a book): then give a function
    from its id (the page's `contextId`) to an Assistant, which raises LookupError for an id that isn't one."""
    r = APIRouter(prefix=prefix, tags=["ai-assistant"], dependencies=[Depends(only_this_computer)])
    made = {}

    def pick(request: Request) -> Assistant:
        if isinstance(assistant, Assistant):
            return assistant
        key = unquote(request.headers.get(CONTEXT_HEADER, ""))
        if key not in made:
            try:
                made[key] = assistant(key)
            except (LookupError, ValueError) as e:
                raise HTTPException(404, str(e))
        return made[key]

    def conv(a, cid, mode=None) -> Conversation:
        try:
            return a.conversation(cid, mode or (a.conversations[cid].mode if cid in a.conversations
                                                else (a.records.load(cid) or {}).get("mode")))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @r.get("", response_model=Overview)
    def overview(a: Assistant = Depends(pick)) -> Overview:
        """Whether the assistant can run, its modes and models, its usage limit, and past conversations."""
        offered, crew = a.choices(), a.team()
        return Overview(guidance="guidance" in a.features, team=bool(crew["agents"] or crew["skills"]), available=bool(offered), name=a.name, modes=a.modes, models=offered, model=a.model(),
                        limit=a.limit.view(), conversations=a.records.list(), suggest_models=a.suggests_models(), settings=bool(a.settings), apply_repair_rounds=a.apply_repair_rounds, told=a.told(), told_open=a.told_open(), can=Can(**{k: a.may(k) for k in Can.model_fields}), look=Look(**a.look()),
                        cost=a.chosen.get("show_cost") is True,
                        coding_url=os.environ.get("BUGALUG_CODING_URL") if a.app_requests else None,
                        account_url=account_url(),
                        allowance=a.allowance.view(a.allowance.who(None)) if a.allowance else None)

    def account_url() -> Optional[str]:
        # Keys are typed on Bugalug's own page, never on the app's.
        host = urlsplit(os.environ.get("BUGALUG_CODING_URL") or "")
        return f"{host.scheme}://{host.netloc}/me#ai" if host.netloc else None

    def settings_view(a: Assistant) -> AiSettings:
        if not a.settings:
            raise HTTPException(404, "This app has no AI settings to change.")
        s, k = a.settings, a.settings.load()
        k["told"] = a.told()
        return AiSettings(categories=s.categories, uses=s.uses, offered=a.choices(), **k)

    # Keys are typed only on Bugalug's own pages, which answer these themselves: an app's page is its own code, and
    # could read whatever is typed into it.
    @r.get("/account", response_model=Account)
    def read_account() -> Account:
        """AI keys, plan and usage (Bugalug's pages)."""
        raise HTTPException(404, "Keys, plan and usage are in Bugalug, not in an app.")

    @r.post("/account", response_model=AccountResult)
    def change_account(change: AccountChange) -> AccountResult:
        """Save, test or forget a key, or change who pays (Bugalug's pages)."""
        raise HTTPException(404, "Keys, plan and usage are in Bugalug, not in an app.")

    @r.get("/settings", response_model=AiSettings)
    def read_settings(a: Assistant = Depends(pick)) -> AiSettings:
        """What the person has decided: which changes apply without asking, which model does what, and the rest."""
        return settings_view(a)

    @r.put("/settings", response_model=AiSettings)
    def write_settings(change: AiSettingsChange, a: Assistant = Depends(pick)) -> AiSettings:
        """Change some of them (what's left out stays). Takes effect from the assistant's next message."""
        if not a.settings:
            raise HTTPException(404, "This app has no AI settings to change.")
        asked = change.model_dump(exclude_none=True)
        if set(asked) - {"told"}:
            fixed(a, "settings")
        if "told" in asked:
            fixed(a, "told")  # a part the creator fixed can't be changed from here
            asked["told"] = {k: v for k, v in asked["told"].items() if a.told_open().get(k)}
        a.settings.save(asked, {m["id"] for m in a.choices()})
        return settings_view(a)

    @r.get("/team", response_model=Team)
    def crew(a: Assistant = Depends(pick)) -> Team:
        """The helpers and skills defined in the context, how they connect, and what looks wrong with them."""
        found = a.team()
        root = a.workdir()
        seen = team.usage(a.records.load(r["id"]) or {} for r in a.records.list()) if found["agents"] else {}
        for h in found["agents"]:
            past = [seen[n] for n in [h["name"], *team.formerly(root, h["name"])] if n in seen]
            h["consulted"], h["last"] = sum(c for c, _ in past), max((t for _, t in past), default=None)
        connections = team.connections(found, root) if "connections" in a.features else []
        return Team(agents=found["agents"], skills=found["skills"], connections=connections, can_connect=a.may("connections"),
                    findings=team.health(found, {c["name"] for c in connections if c["configured"]} if "connections" in a.features else None),
                    **team.graph(found, a.name))

    def must_team(a: Assistant) -> Assistant:
        if "team" not in a.features:
            raise HTTPException(404, "This app's assistant doesn't use helpers or skills.")
        return a

    @r.post("/skills/check", response_model=SkillChecked)
    def check_skill(skill: SkillText, a: Assistant = Depends(pick)) -> SkillChecked:
        """Check a pasted SKILL.md and, unless `dry`, save it (a skill that exists is replaced only with `overwrite`)."""
        must_team(a)
        fixed(a, "team")
        try:
            return SkillChecked(**team.import_skill(a.workdir(), skill.text, skill.overwrite, skill.dry))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @r.put("/helpers/{name}", response_model=Team)
    def change_helper(name: str, change: HelperChange, a: Assistant = Depends(pick)) -> Team:
        """A helper's description, tools and skills, from a form (the rest of its file is left as it is)."""
        must_team(a)
        fixed(a, "team")
        try:
            new = (change.name or "").strip()
            if new and new != name:
                team.rename_helper(a.workdir(), name, new)
            team.set_helper(a.workdir(), new or name, change.description, change.tools, change.skills)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return crew(a)

    def fixed(a: Assistant, what: str) -> None:
        if not a.may(what):
            raise HTTPException(403, "This is fixed by the app's creator.")

    @r.put("/helpers/{name}/connections", response_model=Team)
    def change_connection(name: str, change: ConnectionChange, a: Assistant = Depends(pick)) -> Team:
        """Give a helper one of the context's connections, or take it away."""
        must_team(a)
        fixed(a, "team")
        fixed(a, "connections")
        try:
            team.set_connection(a.workdir(), name, change.server, change.give)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return crew(a)

    def shaped(a: Assistant) -> Assistant:
        if "guidance" not in a.features:
            raise HTTPException(404, "This app's assistant doesn't have guidance files.")
        return a

    def listed(a: Assistant) -> GuidanceFiles:
        helpers = "team" in a.features
        return GuidanceFiles(files=[g for g in team.guidance(a.workdir()) if helpers or g["kind"] == "rules"], helpers=helpers,
                             documents=documents.listing(a.workdir(), a.documents, "pieces" in a.features))

    def keeping(act, a: Assistant) -> GuidanceFiles:
        try:
            act(a.workdir())
        except ValueError as e:
            raise HTTPException(400, str(e))
        return listed(a)

    @r.get("/guidance", response_model=GuidanceFiles)
    def read_guidance(a: Assistant = Depends(pick)) -> GuidanceFiles:
        """The standing rules, helpers and skills the assistant works from here."""
        return listed(shaped(a))

    @r.put("/guidance", response_model=GuidanceFiles)
    def write_guidance(change: GuidanceChange, a: Assistant = Depends(pick)) -> GuidanceFiles:
        """The person's own change to one of them."""
        shaped(a)
        fixed(a, "rules" if change.kind == "rules" else "team")
        if change.kind != "rules" and "team" not in a.features:
            raise HTTPException(400, "This app's assistant doesn't use helpers or skills.")
        return keeping(lambda root: team.save(root, change.kind, change.name, change.text), a)

    @r.put("/documents", response_model=GuidanceFiles)
    def write_document(change: DocumentChange, a: Assistant = Depends(pick)) -> GuidanceFiles:
        """The person's own change to one of the documents the app named."""
        shaped(a)
        fixed(a, "rules")
        return keeping(lambda root: documents.save(root, a.documents, change.name, change.text), a)

    @r.put("/documents/{name}/piece", response_model=GuidanceFiles)
    def write_piece(name: str, change: PieceChange, a: Assistant = Depends(pick)) -> GuidanceFiles:
        """The person changes, adds or removes one rule or paragraph of a document (never raw Markdown)."""
        shaped(a)
        fixed(a, "rules")
        if "pieces" not in a.features:
            raise HTTPException(404, "This app's documents are changed as a whole.")
        return keeping(lambda root: documents.change_piece(root, a.documents, name, change.op, change.index, change.old, change.new, change.kind), a)

    @r.post("/learned", response_model=GuidanceFiles)
    def keep_lesson(lesson: Lesson, a: Assistant = Depends(pick)) -> GuidanceFiles:
        """Keep something from a conversation, as the person worded it, for next time."""
        fixed(a, "rules")
        return keeping(lambda root: team.learn(root, lesson.text), shaped(a))

    @r.post("/conversations", response_model=Created)
    async def new_conversation(req: NewConversation, a: Assistant = Depends(pick)) -> Created:
        try:
            return Created(id=a.conversation(None, req.mode).id)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @r.get("/conversations/{cid}", response_model=ConversationView)
    def view(cid: str, a: Assistant = Depends(pick)) -> ConversationView:
        v = a.view(cid)
        if v is None:
            raise HTTPException(404, "There's no such conversation.")
        return v

    @r.post("/conversations/{cid}/send", response_model=Sent)
    async def send(cid: str, msg: Message, a: Assistant = Depends(pick)) -> Sent:
        """Send a message: it starts a turn, or is queued if one is running (all queued messages go
        together when it ends)."""
        c = conv(a, cid, msg.mode)
        if msg.apply_failed is None and not msg.text.strip():
            raise HTTPException(400, "Nothing to send.")
        c.context = msg.context
        if msg.model and a.may("model"):
            c.record["model"] = msg.model
        if msg.apply_failed is not None:   # run-time repair: bounded here, never by the page
            if c.apply_repairs >= a.apply_repair_rounds:
                return Sent(state="refused", queue=c.record["queue"])
            c.apply_repairs += 1
            a.audit("assistant.repair", conversation=cid, action=msg.action, kind="apply", round=c.apply_repairs)
            text = proposals.apply_repair_message(msg.apply_failed)
            state = c.send(text, {"shown": f"Applying that failed; asking for a corrected version (round {c.apply_repairs})."})
            return Sent(state=state, queue=c.record["queue"])
        c.apply_repairs = 0   # (a message from the person starts the count again)
        state = c.send(msg.text)
        return Sent(state=state, queue=c.record["queue"])

    @r.get("/conversations/{cid}/stream", response_class=StreamingResponse,
           responses={200: {"content": {"text/event-stream": {}}, "description": "the turn's events, as they happen"}})
    async def stream(cid: str, since: int = 0, a: Assistant = Depends(pick)):
        """The current turn's events as Server-Sent Events: those already recorded (from `since`), then
        live ones, ending with `done` (or `idle` if nothing is running). Reconnecting is safe."""
        c = a.conversations.get(cid)

        async def events():
            if not c or not c.busy:
                yield f"data: {json.dumps({'type': 'idle'})}\n\n"
                return
            yield f"data: {json.dumps({'type': 'heartbeat', **c.run_view()})}\n\n"
            q = c.subscribe()
            try:
                past = c.record["turns"][-1]["events"][since:] if c.record["turns"] else []
                for ev in past:
                    yield f"data: {json.dumps(ev)}\n\n"
                handing_off = False    # a turn ended with messages queued: the next begins in a moment, in this stream
                while True:
                    try:
                        ev = await asyncio.wait_for(q.get(), 10 if handing_off else HEARTBEAT)
                    except asyncio.TimeoutError:
                        if handing_off:
                            yield f"data: {json.dumps({'type': 'idle'})}\n\n"
                            return
                        yield f"data: {json.dumps({'type': 'heartbeat', **c.run_view()})}\n\n"   # a sign of life, and what it is doing
                        continue
                    yield f"data: {json.dumps(ev)}\n\n"
                    handing_off = ev["type"] == "done" and (ev.get("queued") or 0) > 0
                    if ev["type"] == "done" and not handing_off:
                        return
            finally:
                c.unsubscribe(q)

        return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @r.delete("/conversations/{cid}", response_model=Done)
    async def forget_conversation(cid: str, a: Assistant = Depends(pick)) -> Done:
        """Delete a conversation and its readable log."""
        fixed(a, "forget")
        if not await a.forget(cid):
            raise HTTPException(404, "There's no such conversation.")
        return Done(message="Deleted.")

    @r.post("/conversations/clear", response_model=Done)
    async def forget_all(a: Assistant = Depends(pick)) -> Done:
        """Delete every conversation and its readable log."""
        fixed(a, "forget")
        return Done(message=f"Deleted {await a.forget()}.")

    @r.post("/conversations/{cid}/interrupt", response_model=Done)
    async def interrupt(cid: str, a: Assistant = Depends(pick)) -> Done:
        """Stop the current turn (any edit waiting for approval is declined)."""
        return Done(ok=await a.interrupt(cid))

    @r.get("/work", response_model=Work)
    async def work() -> Work:
        """The person's own running or waiting work in this app, from the host's scheduler: turns, helpers and the app's own jobs."""
        out = await jobs.mine()
        mine = [WorkItem(**{k: j.get(k) for k in WorkItem.model_fields if j.get(k) is not None}) for j in out.get("jobs", []) if j.get("state") in ("waiting", "running")]
        return Work(jobs=mine, busy=bool(out.get("busy")))

    @r.post("/work/{job}/cancel", response_model=Done)
    async def cancel_work(job: str) -> Done:
        """Cancel one of the person's own jobs (and its helpers); the host decides whether they may."""
        done = await jobs.cancel(job)
        return Done(ok=bool(done), message="" if done else "That isn't running any more, or it isn't yours to cancel.")

    @r.post("/conversations/{cid}/note", response_model=Done)
    def tell(cid: str, told: Told, a: Assistant = Depends(pick)) -> Done:
        """Tell the assistant something at its next message (e.g. the person declined its suggested model)."""
        c = conv(a, cid)
        c.notes.append(f"[{told.text.strip()}]")
        c.save()
        return Done()

    @r.post("/conversations/{cid}/end", response_model=Done)
    async def end(cid: str, a: Assistant = Depends(pick)) -> Done:
        await a.end(cid)
        return Done()

    @r.get("/conversations/{cid}/queue", response_model=list[QueueItem])
    def queue(cid: str, a: Assistant = Depends(pick)) -> list[QueueItem]:
        return conv(a, cid).record["queue"]

    @r.patch("/conversations/{cid}/queue/{qid}", response_model=QueueItem)
    def queue_change(cid: str, qid: str, change: QueueChange, a: Assistant = Depends(pick)) -> QueueItem:
        """Edit a queued message (while `editing` is true, nothing is sent)."""
        try:
            return conv(a, cid).queue_update(qid, change.text, change.editing)
        except LookupError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @r.delete("/conversations/{cid}/queue/{qid}", response_model=Done)
    def queue_cancel(cid: str, qid: str, a: Assistant = Depends(pick)) -> Done:
        try:
            conv(a, cid).queue_delete(qid)
        except LookupError as e:
            raise HTTPException(404, str(e))
        return Done()

    @r.post("/conversations/{cid}/queue/reorder", response_model=Done)
    def queue_reorder(cid: str, order: Order, a: Assistant = Depends(pick)) -> Done:
        conv(a, cid).queue_reorder(order.ids)
        return Done()

    @r.post("/approvals/{rid}", response_model=Done)
    def approve(rid: str, d: Decision, a: Assistant = Depends(pick)) -> Done:
        """The person's answer to a proposed edit."""
        if not a.answer(rid, d.allow, d.note):
            raise HTTPException(404, "That edit isn't waiting for an answer any more.")
        return Done()

    @r.post("/edits/{rid}/undo", response_model=Done)
    def undo(rid: str, a: Assistant = Depends(pick)) -> Done:
        problem = a.undo(rid)
        if problem:
            raise HTTPException(409, problem)
        return Done(message="Undone.")

    @r.post("/held", response_model=Done)
    def held(d: HeldDecision, a: Assistant = Depends(pick)) -> Done:
        """Apply (or decline) an edit that was held for review during unattended work."""
        problem = a.apply_held(d.conversation, d.event, d.allow, d.note)
        if problem:
            raise HTTPException(409, problem)
        return Done(message="Applied." if d.allow else "Declined.")

    return r


def schema_app() -> FastAPI:
    """Just this toolkit's API, for generating its web types (web/schema.d.ts)."""
    from pathlib import Path
    app = FastAPI(title="ai-assistant")
    a = Assistant("schema", workdir=lambda: Path("."), records=Records(lambda: Path(".")),
                  policy=FilesPolicy(root=lambda: Path(".")), prompt=lambda c: "")
    app.include_router(router(a))
    return app


__all__ = ["on_folder", "Assistant", "Conversation", "Records", "Limit", "FilesPolicy", "Allow", "Deny", "Ask", "Hold", "router",
           "schema_app", "describe_tool", "word_diff_html", "diff_html_to_text", "edit_preview", "command_refusal",
           "EDIT_TOOLS", "READ_TOOLS", "models", "AVAILABLE", "Verdict", "ExtraTool", "Memory"]
