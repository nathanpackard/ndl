"""The in-app assistant (ai-assistant toolkit): what it's told, and what it may touch.

It works on the folder the person has open in the app: it reads it, and proposes edits they approve.
With no folder open it has a scratch folder holding a copy of ndl's headers, to read, and can edit nothing.
It never sees the app's code."""

import json
import re
import shutil
import tempfile
from pathlib import Path

from server import codecheck, engine, sandbox
from server.toolkits.ai_assistant import Assistant, FilesPolicy, Records, Settings, on_folder
from server.toolkits.ai_assistant.engine import FEATURES
from server.toolkits.ai_assistant.hooks import Verdict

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
yourself; ask them to use "Open a file".
To make a flat picture 3D, propose make-3d (method model: a real 3D object from the picture, it guesses the hidden
sides; method relief: the depth map as a volume, one side only). depth-image: a grey picture of distance. Colour
channels are not depth: a picture of shape (h, w, 3) is flat. A colour picture is fine for make-3d: never
refuse it or change method because it is colour. To make a colour picture grey, run Python:
result = a.mean(axis=-1) (the last axis is colour; the grey picture has one axis fewer)."""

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
- reference: the second image, named in the action's "second" value (another open image), or None.
- ndl: ndl's C++ image processing and visualization through pybind11, listed below. ndl is None if it couldn't
  be built. Use these rather than writing your own in NumPy. There are no file functions and no matplotlib:
  a picture is shown by assigning it to `result`.
Assign the new volume to `result`: 2D, 3D or 4D, at most 256 MB. It keeps its type (bool becomes 0 and 255). The viewer's axis 0 is NumPy's LAST index, so index
a 4D array [w, z, y, x]. print() anything you want to read back. Write the whole program in the action's
"code" value, as one JSON string with \\n between lines. Don't only describe code the person asked you to run.
For color, make the LAST axis 3 (red, green, blue): (height, width, 3) or (depth, height, width, 3)."""

# a program that needs the second image, as the assistant should propose it (tests run it with NumPy alone)
EXAMPLE_TWO = """\
if reference is None:
    print("No second image: name one in the action's second value.")
    result = volume
else:
    a = volume.astype(np.float64)
    k = reference.astype(np.float64)
    colour = a.ndim >= 3 and a.shape[-1] == 3
    if colour and k.ndim == a.ndim and k.shape[-1] == 3:
        k = k.mean(axis=-1)
    space = a.shape[:-1] if colour else a.shape
    if k.ndim != len(space):
        raise ValueError(f"The second image has {k.ndim} axes; this one has {len(space)} (not counting colour).")
    k = k / (k.sum() or 1.0)
    axes = tuple(range(len(space)))
    spectrum = np.fft.rfftn(k, s=space, axes=axes)
    blurred = np.stack([np.fft.irfftn(np.fft.rfftn(a[..., c], axes=axes) * spectrum, s=space, axes=axes)
                        for c in range(3)], axis=-1) if colour else np.fft.irfftn(np.fft.rfftn(a, axes=axes) * spectrum, s=space, axes=axes)
    result = np.clip(blurred, 0, 255).astype(np.uint8)
print("convolved with the second image, as a normalised kernel (circular edges)")
"""

# 'make that into a new image', after the first: only the result changes
EXAMPLE_NEW = """\
result = np.clip(volume.astype(np.float64) / (volume.max() or 1) * 255, 0, 255).astype(np.uint8)
"""


def block(title, code, second=None):
    """The action block as it is written in a reply (the code is one JSON string, lines joined by \\n)."""
    action = {"do": "python", "title": title, "code": code}
    if second:
        action["second"] = second
    return "```action\n" + json.dumps(action) + "\n```"


RULES = f"""

Rules for code, with no exceptions:
- Code the person should run is ALWAYS proposed as an action block (below), never put in the prose of your reply
  and never in a ```python block: a ```python block in prose has no Apply button, so nothing happens and the person is
  left with nothing. Code in prose is only for explaining C++.
- The only images in code are `volume` (the image on screen) and `reference` (the second image, named in "second").
  There is no ndl.load, no file access, no image names or paths in code: the sandbox has no files and `ndl` has only
  the functions listed below, nothing else. If you aren't sure a function exists, write the same in NumPy.
- A request about two images ("convolve the two images", "subtract one from the other", "blend") needs `reference`.
  Name the second image in the action's "second" value: its name exactly as the side panel's Images list shows it
  (the open images are in what you are told about the screen). If you can't tell which one is meant, leave "second"
  out: Apply then shows a small picker of the other open images. Never invent a name. Start the code with a check
  that `reference` is not None, as in the example. If the two images can't be combined as asked (a 3D volume with a
  2D picture), say so instead of forcing it; a mismatch of axes is a plain error.
- `np` (NumPy) and `ndl` are ALREADY defined: do not write `import numpy` or `import ndl`. Use only the real ndl
  functions listed below, with their real arguments (border is "clamp", "wrap" or "reflect"), define every name you use,
  and assign the new image to `result`. A program with an undefined name, an ndl function that doesn't exist or no
  `result` is checked before the person sees it and sent back to you to correct.
- Don't say in your words which image `reference` is: it is whatever "second" names, or the person picks.
- What Apply does for a python action: it runs the program AT ONCE in the sandbox (the person has read the code on
  the card first; no editor opens). The `result` then REPLACES the image on screen (Undo brings the old one back),
  and what the program prints, or its error, comes back to you. For a new image that keeps the original, they first
  use Image ▸ "Duplicate this image" (the copy becomes the one you work on), or you tell them to Undo afterwards.
  Say which when it matters. Say "press Apply to run it", not that an editor opens.

A program that needs the second image (here a convolution; "second" names the other open image and fills `reference`):
{block("convolve with the second image", EXAMPLE_TWO, "kernel.png")}

"Make that into a new image" (or any further change of the same result) is another action block with the whole
program, not a description:
{block("scale to 0-255 as a new picture", EXAMPLE_NEW)}"""


def function_names():
    """The functions of the Python `ndl` module the assistant may use: the bindings' own groups, or [] if not built."""
    return [n for names in engine.ndl.groups.values() for n in names] if engine.ndl is not None else []


def problems_in(code):
    """What is certain to go wrong in a program before it runs: undefined names, ndl functions that don't exist, bad borders, no `result`."""
    return codecheck.check(code, function_names(), engine.ndl is not None)


def actions_in(text):
    """The programs the reply proposes: (title, code) for each python action block that parses."""
    found = []
    for m in re.finditer(r"```action\s*(\{[\s\S]*?\})\s*```", text):
        try:
            a = json.loads(m.group(1))
        except ValueError:
            continue
        code = a.get("code")
        code = "\n".join(code) if isinstance(code, list) else code
        if a.get("do") == "python" and isinstance(code, str):
            found.append((str(a.get("title") or "code"), code))
    return found


def code_in_prose(conv, turn):
    """After a turn: a ```python block with no action block means the person was left with nothing to Apply:
    ask for one more round, in which the program is proposed as the action it should have been."""
    text = "".join(e.get("text", "") for e in turn.get("events", []) if e.get("type") == "text")
    if re.search(r"```(?:python|py)\b", text) and not re.search(r"```action\b", text):
        return Verdict(again="You put Python in your reply as a ```python block, so there was nothing to Apply. Propose "
                             "that same program now as one ```action block with \"do\": \"python\" and the whole program in "
                             "its \"code\" value (only `volume`, `reference` and the real ndl functions), and say in a "
                             "sentence what it does and what to press.",
                       shown="The code wasn't proposed as an action: proposing it now.")
    bad = [f"In the program \"{title}\":\n" + "\n".join(f"- {p}" for p in found)
           for title, code in actions_in(text) if (found := problems_in(code))]
    if bad:
        return Verdict(again="The program you proposed would fail, so it was not offered to the person. Correct it and propose the "
                             "whole program again as one ```action block (np and ndl are already defined: don't import them; use "
                             "only the real ndl functions, and `reference` is whatever image the person or \"second\" names):\n\n"
                             + "\n\n".join(bad),
                       shown="The program had a mistake it would have failed on: correcting it.")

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
    lines.append("These are all of ndl's Python functions; ndl has no others (no load, no save, no file functions).")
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


# (the toolkit offers Edit and Write to a model it runs itself whenever it can read files: `disallowed` takes them out, from 2.61)
WRITING = ("Edit", "Write", "MultiEdit", "NotebookEdit")


def make_assistant(context):
    folder = Path(context) if context else Path(tempfile.mkdtemp(prefix="ndl-assistant-"))
    if not context:  # nothing is ever added to a folder of the person's
        copy_headers(folder)
    return Assistant(
        "ndl",
        name="Assistant",
        workdir=lambda: folder,
        records=Records(lambda: folder / ".assistant" / "conversations"),
        policy=FilesPolicy(
            root=lambda: folder,
            editable=lambda rel, mode: bool(context) and editable(rel),
            # no web search or fetch: image files can be private (medical scans)
            # (no helpers or skills: the one helper only looked up headers, which the assistant can do itself; it caused stalls)
            allowed_tools=("TodoWrite",),
            noun="folder",
        ),
        prompt=lambda conv: PROMPT + ("" if context else API + NO_FOLDER) + (PYTHON + RULES + reference() + OPTIONS if sandbox.missing() is None else
                                       f"\nYou can't run other code here: {sandbox.missing()}. Say so when asked."),
        providers=("ollama", "claude", "anthropic", "google", "openai"),
        disallowed=WRITING,
        features=tuple(f for f in FEATURES if f != "team"), after_turn=code_in_prose,
        tiers=TIERS, shipped_team=ROOT / "team",
        preferred=("claude:", "anthropic:", "google:", "openai:", "ollama:"),
        # the shared ways of every app's assistant (toolkit 2.8)
        suggest_models=True, app_requests=True, carry_on=True, name_note=True, feedback=True,
        # the person's AI settings (the panel's ⚙)
        settings=Settings(on_folder(folder, "ndl", app="ndl").settings, categories={"edit": "Changes to your files"},
                          uses={"chat": "Conversations"}),
    )
