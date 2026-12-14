"""The in-app assistant (ai-assistant toolkit): what it's told, and what it may touch.

It works on the folder the person has open in the app: it reads it, and proposes edits they approve.
With no folder open it has an empty scratch folder and can edit nothing. It never sees the app's code."""

import tempfile
from pathlib import Path

from server import sandbox
from server.toolkits.ai_assistant import Assistant, FilesPolicy, Records

PROMPT = """You help a person explore ndl, a header-only C++17 library for N-dimensional image processing
(views and slicing without copies, convolution, Gaussian blur, morphology, median and percentile filters,
thresholding, FFT of any size, CT reconstruction, image and DICOM/NRRD files).
The app shows one volume in ndl's viewer: every pair of its axes as a picture (and in 3D, a rendering too).
You can propose the operations listed for you. Each runs only when the person presses Apply, after reading it,
in the order they press. You see the result's size, value range, printed output and any error with their next
message, not the picture itself. You can also explain how to do things with ndl in C++. You can't load files
into the viewer; say so plainly when asked."""

PYTHON = """

To make or change anything the fixed operations can't, write Python and propose it as the "python" operation.
It runs in a sandbox with no files and no network, for at most 30 seconds. Already defined:
- np: NumPy.
- volume: the volume on screen, a uint8 array.
- ndl: ndl's C++ filters through pybind11: ndl.gaussian_blur(a, sigma), ndl.median_filter(a, radius),
  ndl.threshold(a, value). Each takes a 2D, 3D or 4D uint8 or float32 array (C-contiguous) and returns a new
  one. ndl is None if it couldn't be built. These three are all that is bound: do the rest with NumPy.
Assign the new volume to `result`: 2D, 3D or 4D, at most 16 million values (48x48x48x48 is fine). bool shows
as black and white; numbers outside 0 to 255 are scaled. The viewer's axis 0 is NumPy's LAST index, so index
a 4D array [w, z, y, x]. print() anything you want to read back. Write the whole program in the action's
"code" value, as one JSON string with \\n between lines. Don't only describe code the person asked you to run."""


def editable(rel):
    """Hidden files and folders (the assistant's records and settings, .git) are never edited."""
    return not any(part.startswith(".") for part in Path(rel).parts)


def make_assistant(context):
    folder = Path(context) if context else Path(tempfile.mkdtemp(prefix="ndl-assistant-"))
    return Assistant(
        "ndl",
        name="Assistant",
        workdir=lambda: folder,
        records=Records(lambda: folder / ".assistant" / "conversations"),
        policy=FilesPolicy(
            root=lambda: folder,
            editable=lambda rel, mode: bool(context) and editable(rel),
            # no web search or fetch: image files can be private (medical scans)
            allowed_tools=("TodoWrite", "Agent", "Task", "Skill"),
            noun="folder",
        ),
        prompt=lambda conv: PROMPT + (PYTHON if sandbox.missing() is None else
                                       f"\nYou can't run other code here: {sandbox.missing()}. Say so when asked."),
        providers=("ollama", "claude", "anthropic", "google", "openai"),
        preferred=("claude:", "anthropic:", "google:", "openai:", "ollama:"),
    )
