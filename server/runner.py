"""Runs inside the sandbox (server/sandbox.py): the code the person applied, over the volume on screen.

In: one line of JSON ({"code", "shape", "native"}), then the volume's bytes. Out: one line of JSON
({"printed", "error", "shape"}), then the new volume's bytes if the code made one. Whatever it prints or
breaks stays in here."""

import io
import json
import os
import resource
import sys
import traceback

import numpy as np

MEMORY = 4 * 1024 ** 3
PRINTED = 4000


def as_bytes(value, say):
    """The code's `result` as 8-bit, which is what the viewer is given."""
    a = np.asarray(value)
    if a.dtype == np.uint8:
        return np.ascontiguousarray(a)
    if a.dtype == bool:
        return np.ascontiguousarray(a).astype(np.uint8) * 255
    a = a.astype(np.float64)  # raises for what isn't numbers
    if not np.isfinite(a).all():
        raise ValueError("result holds NaN or infinite values.")
    if a.size and (a.min() < 0 or a.max() > 255):
        low, high = a.min(), a.max()
        say(f"(shown scaled: {low:g} to {high:g} became 0 to 255)")
        a = (a - low) * (255 / ((high - low) or 1))
    return np.ascontiguousarray(np.rint(a).astype(np.uint8))


def main():
    reply, _ = os.fdopen(os.dup(1), "wb"), os.dup2(2, 1)  # nothing printed may get into the reply
    ask = json.loads(sys.stdin.buffer.readline())
    volume = np.frombuffer(sys.stdin.buffer.read(), np.uint8).reshape(ask["shape"]).copy()
    printed = io.StringIO()
    sys.stdout = sys.stderr = printed
    sys.path.insert(0, ask["native"])
    try:
        import ndl_native as ndl
    except ImportError:
        ndl = None
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))

    out, error = None, ""
    scope = {"np": np, "ndl": ndl, "volume": volume}
    try:
        exec(compile(ask["code"], "your code", "exec"), scope)
        if scope.get("result") is not None:
            out = as_bytes(scope["result"], print)
    except BaseException as e:  # SystemExit too: it's reported like any other stop
        lines = [f"line {f.lineno}" for f in traceback.extract_tb(e.__traceback__) if f.filename == "your code"]
        error = f"{type(e).__name__}: {e}"[:1000] + (f" ({lines[-1]})" if lines else "")
    head = {"printed": printed.getvalue()[-PRINTED:], "error": error, "shape": None if out is None else list(out.shape)}
    reply.write(json.dumps(head).encode() + b"\n")
    if out is not None:
        reply.write(out.tobytes())
    reply.flush()


if __name__ == "__main__":
    main()
