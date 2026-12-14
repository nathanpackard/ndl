"""The in-app assistant (ai-assistant toolkit): what it's told, and what it may touch.

It works on the folder the person has open in the app: it reads it, and proposes edits they approve.
With no folder open it has an empty scratch folder and can edit nothing. It never sees the app's code."""

import tempfile
from pathlib import Path

from server.toolkits.ai_assistant import Assistant, FilesPolicy, Records

PROMPT = """You help a person explore ndl, a header-only C++17 library for N-dimensional image processing
(views and slicing without copies, convolution, Gaussian blur, morphology, median and percentile filters,
thresholding, FFT of any size, CT reconstruction, image and DICOM/NRRD files).
The app shows one 3D volume in ndl's viewer. You can propose the operations listed for you: making a new
noisy sphere, and running ndl's Gaussian blur, median filter or threshold on the volume. Each runs only
when the person presses Apply, in the order they press. You see the result's size and value range with
their next message, not the picture itself. You can also explain how to do things with ndl in C++. You
can't load files into the viewer or run other code; say so plainly when asked."""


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
        prompt=lambda conv: PROMPT,
        providers=("ollama", "claude", "anthropic", "google", "openai"),
        preferred=("claude:", "anthropic:", "google:", "openai:", "ollama:"),
    )
