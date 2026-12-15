"""The volume being played with: made here, filtered by ndl, and read by the page. Also its API.

The operations have limits on every value: they keep bad sizes away from the C++ code (and keep each step
reasonably quick). Anything else is Python the person reads and applies, run in a sandbox (server/sandbox.py)."""

import struct
import threading
from typing import Annotated, Literal, Union

import numpy as np
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from server import engine, sandbox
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


class Threshold(BaseModel):
    op: Literal["threshold"]
    value: int = Field(128, ge=0, le=255)


class Python(BaseModel):
    op: Literal["python"]
    title: str = Field("code", max_length=100)
    code: str = Field(min_length=1, max_length=20_000)


Step = Annotated[Union[Sphere, Blur, Median, Threshold, Python], Field(discriminator="op")]


class VolumeInfo(Reply):
    shape: list[int]
    min: int
    max: int
    mean: float
    history: list[str]
    engine: bool = Field(description="whether ndl's filters can run")
    python: bool = Field(description="whether Python can be run, sandboxed")
    output: str = Field("", description="what the last Python run printed")
    color: bool = Field(False, description="whether the last axis is red, green and blue")


class Group(Reply):
    title: str
    example: str
    functions: list[str]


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


class Workspace:
    def __init__(self):
        self.lock = threading.Lock()
        self.running = threading.Lock()  # one change at a time; looking goes on while code runs
        self.output = ""
        self.run(Sphere(op="sphere"))

    def run(self, step):
        with self.running:
            if step.op == "python":
                return self._python(step)
            self._filter(step)

    def _python(self, step):
        data, printed = sandbox.run(step.code, self.data)
        with self.lock:
            self.output = printed
            if data is not None:
                self.data = data
                self.history.append(f"Python: {step.title}")

    def _filter(self, step):
        with self.lock:
            self.output = ""
            if step.op == "sphere":
                self.data = noisy_sphere(step.size, step.noise)
                self.history = [f"noisy sphere (size {step.size}, noise {step.noise:g})"]
                return
            if engine.ndl is None:
                raise RuntimeError("ndl's filters aren't available: they couldn't be built on this computer.")
            if step.op == "gaussian_blur":
                self.data = by_channel(self.data, lambda a: engine.ndl.gaussian_blur(a, step.sigma))
                self.history.append(f"Gaussian blur (sigma {step.sigma:g})")
            elif step.op == "median_filter":
                self.data = by_channel(self.data, lambda a: engine.ndl.median_filter(a, step.radius))
                self.history.append(f"median filter (radius {step.radius})")
            else:
                self.data = engine.ndl.threshold(self.data, step.value)
                self.history.append(f"threshold (above {step.value})")

    def info(self):
        with self.lock:
            return VolumeInfo(shape=list(self.data.shape), min=int(self.data.min()), max=int(self.data.max()),
                              mean=round(float(self.data.mean()), 2), history=list(self.history),
                              engine=engine.ndl is not None, python=sandbox.missing() is None, output=self.output, color=is_color(self.data))

    def ndlv(self):
        """The volume in the viewer's binary format (see web/ndlviewer.js): axis 0 is the fastest-moving."""
        with self.lock:
            shape = self.data.shape[::-1]
            header = b"NDLV" + bytes([1, 0, len(shape)]) + struct.pack(f"<{len(shape)}I", *shape)
            return header + self.data.tobytes()


def volume_router(workspace):
    r = APIRouter(prefix="/api/volume", tags=["volume"])

    @r.get("/options", response_model=Options)
    def options() -> Options:
        return Options(groups=engine.options(), viewer=engine.VIEWER)

    @r.get("", response_model=VolumeInfo)
    def info() -> VolumeInfo:
        return workspace.info()

    @r.get("/data", response_class=Response)
    def data():
        return Response(workspace.ndlv(), media_type="application/octet-stream", headers={"Cache-Control": "no-store"})

    @r.post("/step", response_model=VolumeInfo)
    def step(step: Step) -> VolumeInfo:
        try:
            workspace.run(step)
        except RuntimeError as e:
            raise HTTPException(503, str(e))
        except ValueError as e:  # the Python code's own trouble, or what a filter can't do with this shape
            raise HTTPException(400, str(e))
        return workspace.info()

    return r
