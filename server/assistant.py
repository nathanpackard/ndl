"""The in-app assistant (ai-assistant toolkit): what it's told, and what it may touch.

It works on the folder the person has open in the app: it reads it, and proposes edits they approve.
With no folder open it has an empty scratch folder and can edit nothing. It never sees the app's code."""

import tempfile
from pathlib import Path

from server.toolkits.ai_assistant import Assistant, FilesPolicy, Records

PROMPT = """You help a person explore ndl, a header-only C++17 library for N-dimensional image processing
(views and slicing without copies, convolution, Gaussian blur, morphology, median and percentile filters,
thresholding, FFT of any size, CT reconstruction, image and DICOM/NRRD files).
The app shows volumes in ndl's viewer. For now it shows one sample volume made in the browser: you can
explain what's on screen and how to do things with ndl in C++, but you can't yet run ndl, load files into
the viewer or make new volumes. Say so plainly when asked for one of those."""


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
