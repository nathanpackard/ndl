"""The in-app assistant (ai-assistant toolkit): what it's told, and what it may touch.

It works on the folder the person has open in the app: it reads it, and proposes edits they approve.
With no folder open it has a scratch folder holding a copy of ndl's headers, to read, and can edit nothing.
It never sees the app's code."""

import shutil
import tempfile
from pathlib import Path

from server import engine, sandbox
from server.toolkits.ai_assistant import Assistant, FilesPolicy, Records, Settings, on_folder

ROOT = Path(__file__).resolve().parent.parent
# the library it explains: what's copied for it to read
HEADERS = ("image.h", "imageIO.h", "mathHelpers.h", "utility.h", "image", "imageIO", "processing")

PROMPT = """You help a person explore ndl, a header-only C++17 library for N-dimensional image processing
(views and slicing without copies, convolution, Gaussian blur, morphology, median and percentile filters,
thresholding, FFT of any size, CT reconstruction, image, video and DICOM/NRRD files).
The app can have several images open (a list in the side panel, one of them current); it shows them in ndl's viewer: every pair of its axes as a picture (and in 3D, a rendering too).
The person opens their own files with "Open a file" above the viewer (.png, .jpg, .bmp, video, .nrrd, .dcm, .npy,
.raw); each opens as a new image, and the current one is the volume you work on. They can also run any ndl function
themselves (one that compares two images asks which open image is the second), undo, and download the result.
You can propose the operations listed for you. Each runs only when the person presses Apply, after reading it,
in the order they press. You see the result's size, value range, printed output and any error with their next
message, not the picture itself. You can also explain how to do things with ndl in C++. You can't open a file
yourself; ask them to use "Open a file"."""

API = """

ndl's headers are in the ndl/ folder of your working folder. Before you write any C++ that uses ndl, or say
what it can do, Grep the header for the name and Read the lines around it (the /// comments explain the
parameters). Don't guess a signature. Search, rather than reading a whole header. Which header holds what:
- image.h, image/core.h: Image<T,DIM> (a view of memory you own): at, view, slice, swap_axes, mirror,
  arithmetic, min, max, mean
- image/owned.h: OwnedImage, an image with its own memory
- image/packed_bit.h: PackedBitImage (1 bit a pixel), pack, unpack
- image/kernels.h: make_box_kernel, make_cross_kernel; image/border_mode.h: BorderMode
- processing/convolution.h: convolve, gaussian_blur, downsample, gradient
- processing/morphology.h: erode, dilate, open and close, median_filter, percentile_filter, threshold,
  otsu_threshold, invert
- processing/fft.h: fftn, ifftn, fftshift
- processing/distance_transform.h, summed_area_table.h (box_blur), histogram.h, interpolation.h, sampling.h,
  fit.h, matrix.h
- processing/projection.h: forward_project, back_project (CT)
- processing/optical_flow.h, feature_detection.h: motion and keypoints
- processing/channels.h, visualize.h: color channels, color maps, plots and arrows
- imageIO.h: load_dicom, load_nrrd, load_raw, save, save_raw; imageIO/video_io.h: video"""

PYTHON = """

To make or change anything the fixed operations can't, write Python and propose it as the "python" operation.
It runs in a sandbox with no files and no network, for at most 60 seconds. Already defined:
- np: NumPy.
- volume: the volume on screen, in its own type (uint8, int16, uint16, int32, float32 or float64).
- reference: the second image the person chose in a dialog (another open image), or None.
- ndl: ndl's C++ image processing and visualization through pybind11, listed below. ndl is None if it couldn't
  be built. Use these rather than writing your own in NumPy. There are no file functions and no matplotlib:
  a picture is shown by assigning it to `result`.
Assign the new volume to `result`: 2D, 3D or 4D, at most 256 MB. It keeps its type (bool becomes 0 and 255). The viewer's axis 0 is NumPy's LAST index, so index
a 4D array [w, z, y, x]. print() anything you want to read back. Write the whole program in the action's
"code" value, as one JSON string with \\n between lines. Don't only describe code the person asked you to run.
For color, make the LAST axis 3 (red, green, blue): (height, width, 3) or (depth, height, width, 3)."""

OPTIONS = """

When the person asks what you can do or what the options are, or their request is vague, tell them: the kinds
of thing below in plain words, each with an example they could say, and the viewer's controls if they ask about
looking around. Offer a few as choices. Don't list function names unless they want them."""


NO_FOLDER = """

You have no tool that creates or changes a file: there is none to call, so don't try (no Write, no Edit, no
"task" or "script" file). A request to make a picture from words (a robot, a dog, a photograph) is answered by
proposing the "make-picture" operation yourself, in your reply, as a block exactly like this (and nothing else
to do first):
```action
{"do": "make-picture", "words": "a robot, photograph"}
```
Don't write code for it (Python here can't use picture models), and don't hand it to a helper: the helpers only
look things up in the headers and know nothing of the operations you can propose. To change the open picture
with words, propose "edit-picture" the same way. Say in a sentence what you propose; never say it is done."""


def reference():
    """The functions and viewer controls the assistant can tell about, made from what's really there."""
    groups = engine.options()
    if not groups:
        return ""
    lines = ["\n\nndl's functions (arrays are 2D to 4D unless said; 'same type' takes uint8, bool, float32, float64):"]
    for group in groups:
        lines.append(f"{group['title']} (for example: \"{group['example']}\")")
        lines += [f"- ndl.{f}" for f in group["functions"]]
    lines.append("The viewer's controls:")
    lines += [f"- {line}" for line in engine.VIEWER]
    return "\n".join(lines)


def editable(rel):
    """Hidden files and folders (the assistant's records and settings, .git) are never edited."""
    return not any(part.startswith(".") for part in Path(rel).parts)


def copy_headers(folder):
    """ndl's headers into folder/ndl/, laid out as in the library so their #includes still make sense."""
    for name in HEADERS:
        source, target = ROOT / name, folder / "ndl" / name
        if source.is_dir():
            shutil.copytree(source, target, ignore=lambda at, names: [
                n for n in names if not (n.endswith(".h") or (Path(at) / n).is_dir())])
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(source, target)


# kinds of work for the helpers in team/, best first (they see headers and code, never the person's images)
TIERS = {
    "strong": ("claude:sonnet", "anthropic:", "google:", "openai:", "ollama:qwen4", "ollama:qwen3.8", "ollama:gpt-oss", "claude:", "ollama:"),
    "fast": ("claude:haiku", "ollama:qwen3.5", "ollama:gemma4", "claude:", "google:", "openai:", "ollama:"),
}


class NdlAssistant(Assistant):
    """The assistant without the tools that write files: ndl's assistant proposes operations, it never changes a file
    (the toolkit offers Edit and Write to a model it runs itself whenever it can read files, so they're taken out here)."""

    def offered_tools(self):
        return [t for t in super().offered_tools() if t["name"] not in WRITING]


WRITING = ("Edit", "Write", "MultiEdit", "NotebookEdit")


def make_assistant(context):
    folder = Path(context) if context else Path(tempfile.mkdtemp(prefix="ndl-assistant-"))
    if not context:  # nothing is ever added to a folder of the person's
        copy_headers(folder)
    return NdlAssistant(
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
        prompt=lambda conv: PROMPT + ("" if context else API + NO_FOLDER) + (PYTHON + reference() + OPTIONS if sandbox.missing() is None else
                                       f"\nYou can't run other code here: {sandbox.missing()}. Say so when asked."),
        providers=("ollama", "claude", "anthropic", "google", "openai"),
        disallowed=WRITING,
        tiers=TIERS, shipped_team=ROOT / "team",
        preferred=("claude:", "anthropic:", "google:", "openai:", "ollama:"),
        # the shared ways of every app's assistant (toolkit 2.8)
        suggest_models=True, app_requests=True, carry_on=True, name_note=True, feedback=True,
        # the person's AI settings (the panel's ⚙)
        settings=Settings(on_folder(folder, "ndl", app="ndl").settings, categories={"edit": "Changes to your files"},
                          uses={"chat": "Conversations"}),
    )
