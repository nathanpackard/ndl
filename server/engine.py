"""Loads ndl's compiled bindings, if they've been built (see enginebuild.py)."""

import importlib.util

import enginebuild


def load():
    """The ndl_native module, or None."""
    if not enginebuild.MODULE.is_file():
        return None
    spec = importlib.util.spec_from_file_location("ndl_native", enginebuild.MODULE)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except ImportError as e:
        print(f"ndl's bindings couldn't be loaded: {e}", flush=True)
        return None
    return module


ndl = load()

# what a person might ask for, for each group of functions (native/ndl_python.cpp's `groups`)
EXAMPLES = {
    "Visualize": "Show the edges of this volume as a color image",
    "Filter": "Smooth the noise but keep the edges",
    "Shapes and segmentation": "Separate the sphere from the background and clean up the mask",
    "Frequency": "Show the frequency spectrum of this volume",
    "CT projection": "Make a CT sinogram of a slice and reconstruct it",
    "Motion and keypoints": "Make two shifted frames and draw the motion between them as arrows",
    "Resample and transform": "Rotate the volume by 30 degrees",
    "Measure": "Plot a histogram of the values",
}

VIEWER = [
    "Click or drag in a slice to move the crosshair; the other slices follow.",
    "Scroll over a slice to step through it. Double-click a panel to enlarge it (Esc to go back).",
    "Level and Window set brightness and contrast. Fullscreen and the reset buttons are beside them.",
    "3D view: drag to rotate, right-drag to move the crosshair, scroll to move in depth, Alpha for opacity.",
    "4D: pick which three axes the 3D view shows. A last axis of 3 is shown as red, green and blue.",
]


def options():
    """[{title, example, functions: [signature and what it does]}], from the bindings' own docstrings."""
    if ndl is None:
        return []
    return [{"title": title, "example": EXAMPLES.get(title, ""),
             "functions": [getattr(ndl, name).__doc__.strip() for name in names]}
            for title, names in ndl.groups.items()]
