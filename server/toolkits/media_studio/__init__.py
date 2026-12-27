"""media-studio (Bugalug toolkit): making pictures, video and sound on the host computer, from an app.

    from .toolkits.media_studio import router
    from .toolkits.media_studio.gateway_media import GatewayMedia

    app.include_router(router(engine=GatewayMedia()))         # the host's media service, through the gateway the app was started with

The models run on the host, outside the app. The app asks for a job (words, numbers and the ids of files), watches it, and reads what it
made a piece at a time, so a film never has to fit in the app. The creator's answers narrow what is offered (`kinds`, `user_can`): the
server refuses what they fixed, and the overview tells the panel what to leave out.
An engine is `GatewayMedia`, or any object with its methods (tests use a pretend one).
"""

from typing import Any, Optional, Union

from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ..app_server import Reply, limits
from .gateway_media import Refused, Unavailable

VERSION = "1.4.1"
MOST_UPLOAD = 8 * 1024 * 1024        # what the host takes in one upload (it checks again)
KINDS = {                            # the creator's words → the kinds of job the host knows
    "pictures": ("image",), "changes to a picture": ("image-edit",), "video": ("video", "animate", "continue"),
    "putting clips together": ("assemble",), "depth and 3D from a picture": ("image-depth", "image-volume"), "a real 3D model from a picture": ("image-3d",), "sound": ("music", "speech", "foley"), "words from speech": ("transcribe",),
}
USER_CAN = {"bring in their own pictures and sound": "upload", "stop a job": "stop", "delete what has been made": "delete"}


class Model(Reply):
    model: str
    kinds: list[str]
    prompt_needed: bool = True
    prompt_max: int = 4000
    limits: dict[str, list[Union[float, str]]] = Field(default_factory=dict, description="each setting's lowest and highest, or its choices")
    lists: list[str] = Field(default_factory=list, description="settings that take one number for each input")
    ranges: list[str] = Field(default_factory=list, description="settings that are lists of their own length (the start and end of each stretch)")
    inputs: dict[str, Union[int, list[int]]] = Field(default_factory=dict, description="the kinds of file it takes, and how many (or fewest and most)")
    terms: str = ""


class Overview(Reply):
    models: list[Model] = Field(default_factory=list)
    can: list[str] = Field(default_factory=list, description="what people may do here: upload, stop, delete")
    used: int = 0
    most: int = 0


class Job(Reply):
    id: str
    state: str
    progress: float = 0
    message: str = ""
    kind: str
    model: str
    made: float = 0
    seconds: float = 0
    has_result: bool = False
    parts: int = Field(0, description="pieces of the result finished so far (a spoken sentence each), to play while the rest is made")
    outputs: list[str] = Field(default_factory=list, description="a job that makes several files (`frames`): their ids in order, each a file of its own, the job's own first")
    info: dict[str, Any] = Field(default_factory=dict, description="facts about the result to show: a volume's `shape` (depth, height, width, 3) and the `bytes` it takes")


class Jobs(Reply):
    jobs: list[Job] = Field(default_factory=list)


class File(Reply):
    id: str
    kind: str
    bytes: int
    source: str
    made: float


class Files(Reply):
    files: list[File] = Field(default_factory=list)
    used: int = 0
    most: int = 0


class Voice(Reply):
    id: str
    name: str
    seconds: float
    made: float


class Voices(Reply):
    voices: list[Voice] = Field(default_factory=list)
    most: int = 0


class NewVoice(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    source: str = Field(max_length=64, description="the id of a recording of the voice (a WAV of 6 to 60 seconds)")
    agreed: bool = Field(description="the person the voice belongs to agreed to it being copied")


class Request_(BaseModel):
    kind: str = Field(max_length=40)
    model: str = Field(max_length=80)
    prompt: str = Field(default="", max_length=4000)
    settings: dict[str, Union[float, str, list[float]]] = Field(default_factory=dict)
    inputs: list[str] = Field(default_factory=list, max_length=20)


class Deleted(Reply):
    deleted: str


def router(engine=None, prefix="/api/media") -> APIRouter:
    r = APIRouter(prefix=prefix, tags=["media-studio"])

    def chosen():
        """(kinds allowed, what people may do), from the creator's answers; nothing answered: everything, except copying voices."""
        a = limits.answers("media-studio")
        kinds = {k for label, ks in KINDS.items() if not isinstance(a.get("kinds"), list) or label in a["kinds"] for k in ks}
        can = {key for label, key in USER_CAN.items() if not isinstance(a.get("user_can"), list) or label in a["user_can"]}
        if a.get("voices") is True:
            can.add("voices")                      # (off unless the creator turned it on: copying a voice is for them to allow)
        return kinds, can

    def copies(m):
        """A model that speaks in a voice copied from a recording."""
        return "speech" in m["kinds"] and any(t.split("|")[0] == "audio" for t in m.get("inputs", {}))

    def host():
        if engine is None:
            raise HTTPException(503, "There is no media service here.")
        return engine

    def said(e):
        raise HTTPException(503 if isinstance(e, Unavailable) else 400, str(e))

    def allowed(kind):
        if kind not in chosen()[0]:
            raise HTTPException(403, "That kind of thing isn't offered here.")

    def need(what, words):
        if what not in chosen()[1]:
            raise HTTPException(403, f"People aren't allowed to {words} here.")

    @r.get("", response_model=Overview)
    def overview() -> Overview:
        """What can be made here, and what people may do."""
        kinds, can = chosen()
        models = []
        for m in (engine.models() if engine else []):
            mine = [k for k in m["kinds"] if k in kinds]
            if mine and (not copies(m) or "voices" in can):
                models.append(Model(**{**m, "kinds": mine, "limits": m.get("limits", {}), "lists": list(m.get("lists", [])),
                                       "ranges": list(m.get("ranges", [])), "inputs": m.get("inputs", {})}))
        try:
            files = engine.files() if models and engine else {}
        except (Refused, Unavailable):
            files = {}
        return Overview(models=models, can=sorted(can) if models else [], used=files.get("used", 0), most=files.get("most", 0))

    @r.post("/jobs", response_model=Job)
    def submit(what: Request_) -> Job:
        """Ask for something to be made."""
        allowed(what.kind)
        if any(copies(m) for m in host().models() if m["model"] == what.model):
            need("voices", "copy a voice")
        if what.inputs:
            try:
                have = {f["id"]: f for f in host().files().get("artifacts", [])}
            except (Refused, Unavailable) as e:
                said(e)
            if any(i in have and have[i]["source"] == "upload" for i in what.inputs):
                need("upload", "use files they brought in")
        try:
            return Job(**host().submit(what.model_dump()))
        except (Refused, Unavailable) as e:
            said(e)

    @r.get("/jobs", response_model=Jobs)
    def jobs() -> Jobs:
        try:
            return Jobs(jobs=[Job(**j) for j in host().jobs()])
        except (Refused, Unavailable) as e:
            said(e)

    @r.get("/jobs/{job_id}", response_model=Job)
    def job(job_id: str) -> Job:
        try:
            return Job(**host().job(job_id))
        except (Refused, Unavailable) as e:
            said(e)

    @r.get("/jobs/{job_id}/parts/{n}", response_class=Response, responses={200: {"content": {"application/octet-stream": {}}}})
    def part(job_id: str, n: int, request: Request) -> Response:
        """One finished piece of a job's result, counting from 1 (while a long piece of speech is being made, each sentence)."""
        try:
            status, headers, chunks = host().open_file(job_id, request.headers.get("range", ""), part=n)
        except (Refused, Unavailable) as e:
            said(e)
        return StreamingResponse(chunks, status_code=status, headers=headers, media_type=headers.get("content-type"))

    @r.post("/jobs/{job_id}/cancel", response_model=Job)
    def cancel(job_id: str) -> Job:
        need("stop", "stop a job")
        try:
            return Job(**host().cancel(job_id))
        except (Refused, Unavailable) as e:
            said(e)

    @r.get("/voices", response_model=Voices)
    def voices() -> Voices:
        """The voices saved here (copied from recordings)."""
        need("voices", "copy a voice")
        try:
            got = host().voices()
        except (Refused, Unavailable) as e:
            said(e)
        return Voices(voices=[Voice(**v) for v in got.get("voices", [])], most=got.get("most", 0))

    @r.post("/voices", response_model=Voice)
    def make_voice(what: NewVoice) -> Voice:
        """Save a recording as a named voice. The person it belongs to must have agreed: the host refuses without it and keeps a record."""
        need("voices", "copy a voice")
        try:
            return Voice(**host().make_voice(what.name, what.source, what.agreed))
        except (Refused, Unavailable) as e:
            said(e)

    @r.post("/voices/{voice_id}/delete", response_model=Deleted)
    def delete_voice(voice_id: str) -> Deleted:
        need("voices", "copy a voice")
        try:
            return Deleted(**host().delete_voice(voice_id))
        except (Refused, Unavailable) as e:
            said(e)

    @r.get("/files", response_model=Files)
    def files() -> Files:
        """What has been made and brought in, newest first."""
        try:
            got = host().files()
        except (Refused, Unavailable) as e:
            said(e)
        return Files(files=[File(**f) for f in got.get("artifacts", [])], used=got.get("used", 0), most=got.get("most", 0))

    @r.post("/files", response_model=File)
    async def upload(request: Request) -> File:
        """A picture or sound to work with: the file itself as the body (PNG, JPEG or WAV)."""
        need("upload", "bring in files")
        data = await request.body()
        if len(data) > MOST_UPLOAD:
            raise HTTPException(413, f"That is too large: at most {MOST_UPLOAD // (1024 * 1024)} MB.")
        try:
            made = host().upload(data, request.headers.get("content-type", ""))
        except (Refused, Unavailable) as e:
            said(e)
        return File(id=made["id"], kind=made["type"], bytes=made["bytes"], source="upload", made=0)

    @r.get("/files/{file_id}", response_class=Response, responses={200: {"content": {"application/octet-stream": {}}}})
    def read(file_id: str, request: Request) -> Response:
        """A file as it is, in pieces, with ranges (so a page can play or seek in a film without all of it)."""
        try:
            status, headers, chunks = host().open_file(file_id, request.headers.get("range", ""))
        except (Refused, Unavailable) as e:
            said(e)
        return StreamingResponse(chunks, status_code=status, headers=headers, media_type=headers.get("content-type"))

    @r.post("/files/{file_id}/delete", response_model=Deleted)
    def delete(file_id: str) -> Deleted:
        need("delete", "delete what has been made")
        try:
            return Deleted(**host().delete(file_id))
        except (Refused, Unavailable) as e:
            said(e)

    return r


def schema_app() -> FastAPI:
    """Just this toolkit's API, for generating its web types (web/schema.d.ts)."""
    app = FastAPI(title="media-studio")
    app.include_router(router())
    return app
