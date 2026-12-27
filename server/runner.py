"""Runs inside the sandbox (server/sandbox.py): code the person applied or ran, over the volume on screen.

In: one line of JSON ({"code", "arrays", "native", "upload", "export"}), then each array's bytes, then the
uploaded file's. Out: one line of JSON ({"printed", "error", "shape", "dtype", "size"}), then the bytes of the new
volume (or of the file written for download). Whatever it prints or breaks stays in here."""

import io
import json
import os
import resource
import sys
import traceback

import numpy as np

MEMORY = 4 * 1024 ** 3
PRINTED = 4000
ndl = None


def as_array(value):
    """The code's `result` in a type the app keeps and the viewer can read."""
    a = np.asarray(value)
    if a.ndim and 0 in a.shape:
        raise ValueError(f"result is empty (shape {tuple(a.shape)}: an axis has no length), so there is no picture to show. "
                         "Check the slicing and the axes the program used.")
    if a.dtype.kind == "c":
        raise ValueError("result is complex: show np.abs(result) or np.angle(result).")
    if a.dtype == bool:
        a = a.astype(np.uint8) * 255
    elif a.dtype == np.int8:
        a = a.astype(np.int16)
    elif a.dtype.kind in "iu" and a.dtype.itemsize >= 4 and a.dtype != np.int32:
        small = not a.size or (a.min() >= -2 ** 31 and a.max() < 2 ** 31)
        a = a.astype(np.int32 if small else np.float64)
    elif a.dtype == np.float16:
        a = a.astype(np.float32)
    elif a.dtype.kind not in "iu" and a.dtype not in (np.float32, np.float64):
        a = a.astype(np.float64)  # raises for what isn't numbers
    if a.dtype.kind == "f" and not np.isfinite(a).all():
        raise ValueError("result holds NaN or infinite values.")
    return np.ascontiguousarray(a)


VIDEO = ("mp4", "mov", "mkv", "webm", "avi", "gif")


def load_file(path, shape=None, dtype="uint8", offset=0, width=0):
    """A picture, video, NRRD, DICOM, NumPy or raw file, by its extension."""
    kind = path.rsplit(".", 1)[-1].lower()
    if kind == "npy":
        return np.load(path, allow_pickle=False)
    if kind == "raw":
        data = np.fromfile(path, dtype=dtype, offset=offset)
        if data.size < np.prod(shape):
            raise ValueError(f"The file holds {data.size} values; that shape needs {np.prod(shape)}.")
        return data[:int(np.prod(shape))].reshape(shape)
    if ndl is None:
        raise ValueError("ndl's file readers couldn't be built on this computer.")
    if kind in VIDEO:
        return ndl._load_video(path, width)
    if kind in ("png", "bmp", "jpg", "jpeg"):
        a = ndl._load_image(path)
        if a.shape[-1] == 1:
            return a[..., 0]
        if a.shape[-1] == 4 and (a[..., 3] == 255).all():
            a = a[..., :3]
        if a.shape[-1] >= 3 and (a[..., 0:1] == a[..., :3]).all():
            return a[..., 0]
        return a[..., :3]
    if kind == "nrrd":
        return ndl._load_nrrd(path)
    if kind == "dcm":
        a, slope, intercept = ndl._load_dicom(path)
        if (slope, intercept) != (1, 0) and slope:
            print(f"Applied the DICOM rescale: value x {slope:g} + {intercept:g}.")
            a = a * np.float32(slope) + np.float32(intercept)
        return a[0] if a.shape[0] == 1 else a
    raise ValueError("Open a .png, .jpg, .bmp, .nrrd, .dcm, .npy, .raw or video file.")


def save_file(a, path):
    kind = path.rsplit(".", 1)[-1]
    if kind == "npy":
        np.save(path, a, allow_pickle=False)
    elif kind == "raw":
        a.tofile(path)
    elif kind == "mp4":
        if ndl is None or a.dtype != np.uint8 or a.ndim not in (3, 4):
            raise ValueError("A video takes uint8 frames: (frames, height, width) or (frames, height, width, 3).")
        if a.ndim == 3:
            a = np.repeat(a[..., None], 3, axis=3)
        # H.264 wants sides that are multiples of 16
        pad = [(0, 0), (0, -a.shape[1] % 16), (0, -a.shape[2] % 16), (0, 0)]
        ndl._save_video(np.ascontiguousarray(np.pad(a, pad)), path, 25)
    else:
        if ndl is None:
            raise ValueError("ndl's file writers couldn't be built on this computer.")
        ndl._save(a, path)


def main():
    global ndl
    reply, _ = os.fdopen(os.dup(1), "wb"), os.dup2(2, 1)  # nothing printed may get into the reply
    ask = json.loads(sys.stdin.buffer.readline())
    scope = {"np": np, "volume": None, "reference": None, "load_file": load_file, "save_file": save_file}
    for name, spec in ask["arrays"].items():
        size = int(np.prod(spec["shape"])) * np.dtype(spec["dtype"]).itemsize
        scope[name] = np.frombuffer(bytearray(sys.stdin.buffer.read(size)), spec["dtype"]).reshape(spec["shape"])
    if ask["upload"]:
        with open(ask["upload"], "wb") as f:
            f.write(sys.stdin.buffer.read())
    printed = io.StringIO()
    sys.stdout = sys.stderr = printed
    sys.path.insert(0, ask["native"])
    try:
        import ndl_native
        ndl = ndl_native
    except ImportError:
        ndl = None
    scope["ndl"] = ndl
    if ndl is not None:
        sys.modules["ndl"] = ndl  # `import ndl` and `from ndl import convolve` get the module that is already defined
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))

    out, error = None, ""
    try:
        exec(compile(ask["code"], "your code", "exec"), scope)
        if ask["export"]:
            with open(ask["export"], "rb") as f:
                out = np.frombuffer(f.read(), np.uint8)
        elif scope.get("result") is not None:
            out = as_array(scope["result"])
    except BaseException as e:  # SystemExit too: it's reported like any other stop
        lines = [f"line {f.lineno}" for f in traceback.extract_tb(e.__traceback__) if f.filename == "your code"]
        error = f"{type(e).__name__}: {e}"[:1000] + (f" ({lines[-1]})" if lines else "")
        if isinstance(e, ModuleNotFoundError):
            error = f"ModuleNotFoundError: `{e.name}` isn't available here (only numpy, ndl where it could be built, and Python's standard library)." + (f" ({lines[-1]})" if lines else "")
    head = {"printed": printed.getvalue()[-PRINTED:], "error": error,
            "shape": None if out is None else list(out.shape), "dtype": None if out is None else out.dtype.name}
    reply.write(json.dumps(head).encode() + b"\n")
    if out is not None:
        reply.write(out.tobytes())
    reply.flush()


if __name__ == "__main__":
    main()
