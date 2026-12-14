"""The volume being played with: made here, filtered by ndl, and read by the page. Also its API.

The operations are a fixed list with limits on every value: they're what the person and the assistant can
ask for, and the limits keep bad sizes away from the C++ code (and keep each step reasonably quick)."""

import struct
import threading
from typing import Annotated, Literal, Union

import numpy as np
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from server import engine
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


Step = Annotated[Union[Sphere, Blur, Median, Threshold], Field(discriminator="op")]


class VolumeInfo(Reply):
    shape: list[int]
    min: int
    max: int
    mean: float
    history: list[str]
    engine: bool = Field(description="whether ndl's filters can run")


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
        self.run(Sphere(op="sphere"))

    def run(self, step):
        with self.lock:
            if step.op == "sphere":
                self.data = noisy_sphere(step.size, step.noise)
                self.history = [f"noisy sphere (size {step.size}, noise {step.noise:g})"]
                return
            if engine.ndl is None:
                raise RuntimeError("ndl's filters aren't available: they couldn't be built on this computer.")
            if step.op == "gaussian_blur":
                self.data = engine.ndl.gaussian_blur(self.data, step.sigma)
                self.history.append(f"Gaussian blur (sigma {step.sigma:g})")
            elif step.op == "median_filter":
                self.data = engine.ndl.median_filter(self.data, step.radius)
                self.history.append(f"median filter (radius {step.radius})")
            else:
                self.data = engine.ndl.threshold(self.data, step.value)
                self.history.append(f"threshold (above {step.value})")

    def info(self):
        with self.lock:
            return VolumeInfo(shape=list(self.data.shape), min=int(self.data.min()), max=int(self.data.max()),
                              mean=round(float(self.data.mean()), 2), history=list(self.history),
                              engine=engine.ndl is not None)

    def ndlv(self):
        """The volume in the viewer's binary format (see web/ndlviewer.js): axis 0 is the fastest-moving."""
        with self.lock:
            shape = self.data.shape[::-1]
            header = b"NDLV" + bytes([1, 0, len(shape)]) + struct.pack(f"<{len(shape)}I", *shape)
            return header + self.data.tobytes()


def volume_router(workspace):
    r = APIRouter(prefix="/api/volume", tags=["volume"])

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
        return workspace.info()

    return r
