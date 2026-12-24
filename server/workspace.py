"""The volume being played with: made here, filtered by ndl, and read by the page. Also its API.

The operations have limits on every value: they keep bad sizes away from the C++ code (and keep each step
reasonably quick). Anything else is Python the person reads and applies, run in a sandbox (server/sandbox.py)."""

import os
import re
import struct
import threading
from pathlib import Path
from typing import Annotated, Literal, Union

import numpy as np
from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

from server import engine, operations, sandbox
from server.toolkits.app_server import Reply


class Sphere(BaseModel):
    op: Literal["sphere"]
    size: int = Field(64, ge=16, le=96, description="voxels along each side")
    noise: float = Field(40, ge=0, le=100, description="standard deviation of the added noise")


class Blur(BaseModel):
    op: Literal["gaussian_blur"]
    sigma: float = Field(1.0, ge=0.3, le=4)


class Median(BaseModel):
    op: Literal["median_filter"]
    radius: int = Field(1, ge=1, le=2)


class SaveTarget(BaseModel):
    available: bool = Field(description="whether the owner gave this app a folder to save results into")


class FolderFiles(BaseModel):
    names: list[str] = Field(description="the files in the folder the owner gave this app, newest names last")


class Saved(BaseModel):
    name: str = Field(description="the file's name in that folder")


class Threshold(BaseModel):
    op: Literal["threshold"]
    value: float = 128


class Python(BaseModel):
    op: Literal["python"]
    title: str = Field("code", max_length=100)
    code: str = Field(min_length=1, max_length=20_000)
    second: str | None = Field(None, description="the id of an image to give the code as `reference`")


class Run(BaseModel):
    op: Literal["run"]
    name: str = Field(max_length=60, description="one of ndl's functions")
    values: dict[str, str] = Field(default_factory=dict, description="its settings, as typed")
    second: str | None = Field(None, description="the id of the other image, for a function that compares two")


Step = Annotated[Union[Sphere, Blur, Median, Threshold, Python, Run], Field(discriminator="op")]

# the viewer's codes for the types a volume can be (web/ndlviewer.js)
CODES = {"uint8": 0, "int16": 3, "uint16": 2, "int32": 5, "float32": 6, "float64": 7}
UNDO = 1024 ** 3  # bytes of earlier volumes kept, for each image
MOST_IMAGES = 12  # open at once
MOST_BYTES = 2 * 1024 ** 3  # all the open images together
NAME_MAX = 100
RAW_TYPES = ("uint8", "int8", "uint16", "int16", "uint32", "int32", "float32", "float64")


class VolumeInfo(Reply):
    shape: list[int]
    dtype: str
    min: float
    max: float
    mean: float
    id: str = Field("", description="which open image this is")
    name: str = ""
    revision: int = Field(1, description="changes whenever the image's pixels do")
    current: bool = Field(False, description="whether it is the image the menus act on")
    undo: bool = Field(False, description="whether there's an earlier volume to go back to")
    history: list[str]
    engine: bool = Field(description="whether ndl's filters can run")
    python: bool = Field(description="whether Python can be run, sandboxed")
    output: str = Field("", description="what the last Python run printed")
    color: bool = Field(False, description="whether the last axis is red, green and blue")


class ImageEntry(Reply):
    id: str
    name: str
    shape: list[int]
    dtype: str
    bytes: int
    color: bool
    current: bool
    revision: int
    undo: bool


class Images(Reply):
    current: str
    images: list[ImageEntry]


class NewName(BaseModel):
    name: str = Field(max_length=200)


class Group(Reply):
    title: str
    example: str
    functions: list[str]


class Setting(Reply):
    name: str
    default: str
    choices: list[str]


class OperationInfo(Reply):
    name: str
    doc: str
    note: str
    reference: bool
    settings: list[Setting]


class OperationGroup(Reply):
    title: str
    operations: list[OperationInfo]


class Options(Reply):
    groups: list[Group]
    viewer: list[str]


def is_color(data):
    return data.ndim >= 3 and data.shape[-1] == 3


def by_channel(data, fn):
    """A spatial filter, on each of a color volume's channels alone so they don't bleed into each other."""
    return np.stack([fn(np.ascontiguousarray(data[..., c])) for c in range(3)], axis=-1) if is_color(data) else fn(data)


def noisy_sphere(size, noise):
    axis = np.arange(size) - (size - 1) / 2
    z, y, x = np.meshgrid(axis, axis, axis, indexing="ij")
    inside = np.sqrt(x * x + y * y + z * z) <= size * 0.3
    clean = np.where(inside, 180.0, 50.0)
    noisy = clean + np.random.default_rng(1).normal(0, noise, clean.shape)  # the same noise every time
    return np.clip(np.round(noisy), 0, 255).astype(np.uint8)


class NoImage(Exception):
    pass


class Image:
    """One open image: its pixels, how it came to be, and the earlier ones it can go back to."""

    def __init__(self, id, name, data, history):
        self.id, self.name, self.data, self.history = id, name, data, history
        self.earlier = []  # (data, history)
        self.output = ""
        self.revision = 1  # changes whenever the pixels do, so the page knows to fetch them again

    def replace(self, data, history):
        """New pixels (with the workspace's lock held), keeping the old to undo to."""
        self.earlier = [*self.earlier, (self.data, self.history)][-10:]
        while self.earlier and sum(d.nbytes for d, _ in self.earlier) > UNDO:
            self.earlier.pop(0)
        self.data, self.history = data, history
        self.revision += 1


class Workspace:
    """The open images, with one of them current: what the menus, Save and Export act on. Each keeps its own history and undo."""

    def __init__(self):
        self.lock = threading.Lock()
        self.running = threading.Lock()  # one change at a time; looking goes on while code runs
        self.images = {}  # id -> Image, in the order they were opened
        self.current = None
        self.count = 0
        self.run(Sphere(op="sphere"))

    # ---- the list of images

    def _one(self, id=None):
        """The image with this id (the current one when none is named); ValueError when there isn't one."""
        image = self.images.get(self.current if id is None else id)
        if image is None:
            raise NoImage("There's no such image open: it may have been closed.")
        return image

    def _add(self, data, name, history):
        """A new image, which becomes the current one (with self.lock held)."""
        if len(self.images) >= MOST_IMAGES:
            raise ValueError(f"{MOST_IMAGES} images are open: close one first.")
        if sum(i.data.nbytes for i in self.images.values()) + data.nbytes > MOST_BYTES:
            raise ValueError(f"The open images take all the memory that is set aside for them ({MOST_BYTES // 1024 ** 2} MB): close one first.")
        self.count += 1
        image = Image(f"i{self.count}", (name or "image").strip()[:NAME_MAX] or "image", data, history)
        self.images[image.id] = image
        self.current = image.id
        return image

    def listing(self):
        with self.lock:
            return Images(current=self.current, images=[
                ImageEntry(id=i.id, name=i.name, shape=list(i.data.shape), dtype=i.data.dtype.name, bytes=int(i.data.nbytes),
                           color=is_color(i.data), current=i.id == self.current, revision=i.revision, undo=bool(i.earlier))
                for i in self.images.values()])

    def make_current(self, id):
        with self.lock:
            self._one(id)
            self.current = id

    def rename(self, id, name):
        name = " ".join(name.split())[:NAME_MAX]
        if not name:
            raise ValueError("An image needs a name.")
        with self.lock:
            self._one(id).name = name

    def duplicate(self, id):
        with self.lock:
            one = self._one(id)
            self._add(one.data.copy(), f"{one.name} copy", [*one.history, "duplicated"])

    def close(self, id):
        """Close an image. When it was the current one, the one opened just before it (or after it, for the first) takes its place."""
        with self.lock:
            self._one(id)
            if len(self.images) == 1:
                raise ValueError("This is the only open image: open or make another before closing it.")
            ids = list(self.images)
            at = ids.index(id)
            del self.images[id]
            if self.current == id:
                self.current = ids[at - 1] if at else ids[1]

    # ---- changing the current image

    def run(self, step, image=None):
        """A step on the current image (or the one named). A function that compares two takes `second`, an image's id."""
        with self.running:
            if step.op == "sphere":
                with self.lock:
                    self._add(noisy_sphere(step.size, step.noise), "noisy sphere", [f"noisy sphere (size {step.size}, noise {step.noise:g})"])
                return
            with self.lock:
                target = self._one(image)
                second = None
                if step.op == "run":
                    operations.code(step.name, step.values)  # (a mistake in its settings is said before anything else)
                needs = step.op == "run" and operations.OPERATIONS[step.name].reference
                if needs or (step.op == "python" and step.second):
                    if not step.second:
                        raise ValueError("This compares two images: say which image is the second image.")
                    if step.second == target.id:
                        raise ValueError("The second image has to be a different one from this image.")
                    second = self._one(step.second).data
            if step.op == "python":
                return self._python(target, step.code, f"Python: {step.title}", second=second)
            if step.op == "run":
                code = operations.code(step.name, step.values)
                return self._python(target, code, f"ndl.{step.name}", show=code, second=second)
            self._filter(target, step)

    def _python(self, image, code, what, show="", second=None):
        data, printed = sandbox.run(code, image.data, reference=second)
        with self.lock:
            image.output = f"{show}\n\n{printed}".strip() if show else printed
            if data is not None and image.id in self.images:
                image.replace(data, [*image.history, what])

    def undo(self, id=None):
        with self.running, self.lock:
            image = self._one(id)
            if image.earlier:
                image.data, image.history = image.earlier.pop()
                image.output = ""
                image.revision += 1

    def load(self, name, body, shape=None, dtype="uint8", offset=0, width=0, append=False):
        """A file the person opened, read inside the sandbox: a new image. append stacks it on the slices of the current image instead."""
        kind = Path(name).suffix.lower().lstrip(".") or "dcm"
        if not kind.isalnum() or len(kind) > 5:
            raise ValueError("That file's name has no type the app knows.")
        arguments = f"'/tmp/in.{kind}'"
        if kind == "raw":
            if not shape or not 2 <= len(shape) <= 4 or min(shape) < 1 or dtype not in RAW_TYPES or offset < 0:
                raise ValueError("A raw file needs its shape (2 to 4 sizes), type and header size.")
            arguments += f", shape={shape!r}, dtype={dtype!r}, offset={offset!r}"
        if width:
            arguments += f", width={int(width)}"
        with self.running:
            empty = np.zeros((1, 1), np.uint8)
            data, printed = sandbox.run(f"result = load_file({arguments})", empty, seconds=120, upload=(kind, body))
            with self.lock:
                if append:
                    image = self._one()
                    stack = image.data[None] if image.data.ndim == 2 else image.data
                    one = data[None] if data.ndim == stack.ndim - 1 else data
                    if one.shape[1:] != stack.shape[1:] or one.dtype != stack.dtype:
                        raise ValueError(f"{name} doesn't match the slices already open.")
                    image.output = printed
                    image.replace(np.concatenate([stack, one]), [*image.history, f"added {name}"])
                else:
                    self._add(data, name, [f"opened {name}"]).output = printed

    def export(self, kind, id=None):
        with self.lock:
            data = self._one(id).data
        out, _ = sandbox.run(f"save_file(volume, '/tmp/out.{kind}')", data, seconds=120, export=kind)
        return out

    def _filter(self, image, step):
        with self.lock:
            image.output = ""
            if engine.ndl is None:
                raise RuntimeError("ndl's filters aren't available: they couldn't be built on this computer.")
            if step.op == "gaussian_blur":
                data = by_channel(image.data, lambda a: engine.ndl.gaussian_blur(a, step.sigma))
                what = f"Gaussian blur (sigma {step.sigma:g})"
            elif step.op == "median_filter":
                data = by_channel(image.data, lambda a: engine.ndl.median_filter(a, step.radius))
                what = f"median filter (radius {step.radius})"
            else:
                data = engine.ndl.threshold(image.data, step.value)
                what = f"threshold (above {step.value:g})"
            image.replace(data, [*image.history, what])

    # ---- looking

    def info(self, id=None):
        with self.lock:
            i = self._one(id)
            d = i.data
            return VolumeInfo(id=i.id, name=i.name, revision=i.revision, current=i.id == self.current, shape=list(d.shape), dtype=d.dtype.name,
                              min=float(d.min()), max=float(d.max()), mean=round(float(d.mean()), 4),
                              undo=bool(i.earlier), history=list(i.history),
                              engine=engine.ndl is not None, python=sandbox.missing() is None, output=i.output, color=is_color(d))

    def ndlv(self, id=None):
        """An image in the viewer's binary format (see web/ndlviewer.js): axis 0 is the fastest-moving."""
        with self.lock:
            data = self._one(id).data
            shape = data.shape[::-1]
            header = b"NDLV" + bytes([1, CODES[data.dtype.name], len(shape)]) + struct.pack(f"<{len(shape)}I", *shape)
            return header + data.tobytes()


def operation_list():
    if engine.ndl is None:
        return []
    out = []
    for title, names in engine.ndl.groups.items():
        out.append(OperationGroup(title=title, operations=[
            OperationInfo(name=name, doc=getattr(engine.ndl, name).__doc__.strip(), note=op.note, reference=op.reference,
                          settings=[Setting(name=f.name, default=f.default, choices=list(f.choices)) for f in op.fields])
            for name, op in ((n, operations.OPERATIONS[n]) for n in names)]))
    return out


OPENABLE = re.compile(r"^[\w][\w.-]{0,120}$")      # a plain name: no folders, nothing hidden


def results_folder():
    """The folder the owner gave this app for what it makes (`results`), reached through Bugalug, or None when there isn't one (a download is
    all there is then)."""
    if "results" not in os.environ.get("BUGALUG_FOLDERS", "").split(","):
        return None
    from server.toolkits.contexts.folder_client import Folder
    return Folder("results")


def free_name(folder, stem, kind):
    """A file name for a saved result that is not taken: `stem.kind`, then `stem-2.kind`, … (nothing is ever replaced)."""
    stem = re.sub(r"[^\w.-]+", "_", stem).strip("._")[:80] or "volume"
    name, n = f"{stem}.{kind}", 2
    while (folder / name).exists():
        name, n = f"{stem}-{n}.{kind}", n + 1
    return name


def _answer(do):
    try:
        return do()
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    except ValueError as e:  # the Python code's own trouble, or what a filter can't do with this shape
        raise HTTPException(400, str(e))
    except NoImage as e:
        raise HTTPException(404, str(e))


def volume_router(workspace):
    r = APIRouter(prefix="/api/volume", tags=["volume"])

    @r.get("/options", response_model=Options)
    def options() -> Options:
        return Options(groups=engine.options(), viewer=engine.VIEWER)

    @r.get("", response_model=VolumeInfo)
    def info() -> VolumeInfo:
        """The current image."""
        return _answer(workspace.info)

    @r.get("/data", response_class=Response)
    def data():
        return Response(_answer(workspace.ndlv), media_type="application/octet-stream", headers={"Cache-Control": "no-store"})

    @r.get("/operations", response_model=list[OperationGroup])
    def list_operations() -> list[OperationGroup]:
        return operation_list()

    @r.post("/step", response_model=VolumeInfo)
    def step(step: Step) -> VolumeInfo:
        _answer(lambda: workspace.run(step))
        return workspace.info()

    @r.post("/undo", response_model=VolumeInfo)
    def undo() -> VolumeInfo:
        workspace.undo()
        return workspace.info()

    @r.post("/load", response_model=VolumeInfo)
    async def load(request: Request, name: str, shape: str = "", dtype: str = "uint8", offset: int = 0, width: int = 0,
                   append: bool = False) -> VolumeInfo:
        body = await request.body()  # the file itself; its size is limited by the server's guard

        def do():
            sizes = [int(n) for n in shape.replace("x", ",").split(",") if n.strip()]
            workspace.load(name[:200], body, sizes, dtype, offset, width, append)

        await run_in_threadpool(_answer, do)
        return workspace.info()

    @r.get("/export", response_class=Response)
    def export(format: Literal["npy", "raw", "nrrd", "png", "bmp", "mp4"] = "npy"):
        data = _answer(lambda: workspace.export(format))
        return Response(data, media_type="application/octet-stream",
                        headers={"Content-Disposition": f'attachment; filename="volume.{format}"'})

    @r.get("/folder", response_model=SaveTarget)
    def folder() -> SaveTarget:
        """Whether there is a folder to save into (the owner grants one on the coding page)."""
        return SaveTarget(available=results_folder() is not None)

    @r.get("/folder/files", response_model=FolderFiles)
    def folder_files() -> FolderFiles:
        """The files saved in that folder that ndl can open (hidden and odd names left out)."""
        target = results_folder()
        if target is None:
            return FolderFiles(names=[])
        try:
            names = [p.name for p in target.iterdir() if OPENABLE.match(p.name) and p.is_file()]
        except OSError:
            names = []
        return FolderFiles(names=sorted(names)[-200:])

    @r.post("/folder/open", response_model=VolumeInfo)
    async def folder_open(name: str) -> VolumeInfo:
        """Open one of those files, as if it had been uploaded."""
        target = results_folder()
        if target is None or not OPENABLE.match(name):
            raise HTTPException(404, "There's no such file in your folder.")

        def do():
            try:
                body = (target / name).read_bytes()
            except OSError as e:
                raise HTTPException(404, str(e))
            if len(body) > sandbox.MOST:
                raise HTTPException(413, "That file is too big to open.")
            workspace.load(name, body)

        await run_in_threadpool(_answer, do)
        return workspace.info()

    @r.post("/save", response_model=Saved)
    def save(format: Literal["npy", "raw", "nrrd", "png", "bmp", "mp4"] = "npy", name: str = "volume") -> Saved:
        """Save the result into the folder the owner gave this app, as a new file."""
        target = results_folder()
        if target is None:
            raise HTTPException(409, "There's no folder to save into yet: grant one for this app on its coding page.")
        data = _answer(lambda: workspace.export(format))
        file = free_name(target, name, format)
        try:
            (target / file).write_bytes(data)
        except OSError as e:
            raise HTTPException(507, str(e))
        return Saved(name=file)

    return r


def images_router(workspace):
    """The open images: a list with one current, each readable by its id."""
    r = APIRouter(prefix="/api/images", tags=["images"])

    @r.get("", response_model=Images)
    def listing() -> Images:
        return workspace.listing()

    @r.get("/{id}", response_model=VolumeInfo)
    def info(id: str) -> VolumeInfo:
        return _answer(lambda: workspace.info(id))

    @r.get("/{id}/data", response_class=Response)
    def data(id: str):
        return Response(_answer(lambda: workspace.ndlv(id)), media_type="application/octet-stream", headers={"Cache-Control": "no-store"})

    @r.post("/{id}/current", response_model=Images)
    def make_current(id: str) -> Images:
        _answer(lambda: workspace.make_current(id))
        return workspace.listing()

    @r.post("/{id}/rename", response_model=Images)
    def rename(id: str, to: NewName) -> Images:
        _answer(lambda: workspace.rename(id, to.name))
        return workspace.listing()

    @r.post("/{id}/duplicate", response_model=Images)
    def duplicate(id: str) -> Images:
        """A copy, which becomes the current image."""
        _answer(lambda: workspace.duplicate(id))
        return workspace.listing()

    @r.post("/{id}/close", response_model=Images)
    def close(id: str) -> Images:
        _answer(lambda: workspace.close(id))
        return workspace.listing()

    @r.post("/{id}/undo", response_model=Images)
    def undo(id: str) -> Images:
        _answer(lambda: workspace.undo(id))
        return workspace.listing()

    return r
