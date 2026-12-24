"""Every ndl function, as something the page can run: its settings, and the Python that does it.

The Python runs in the sandbox like any other (server/sandbox.py), and is shown to the person, so the page
also teaches the library. `volume` is the current image; `reference` is the second image the person chose from the open ones, for those that compare."""

import json
from dataclasses import dataclass, field


@dataclass
class Field:
    name: str
    default: str = ""
    choices: tuple = ()
    kind: str = "number"  # number, whole, choice or list (JSON)


@dataclass
class Operation:
    code: str  # Python, with {name} for each field's value
    fields: list = field(default_factory=list)
    reference: bool = False
    note: str = ""


def num(name, default):
    return Field(name, str(default))


def whole(name, default):
    return Field(name, str(default), kind="whole")


def choice(name, *choices):
    return Field(name, choices[0], choices, "choice")


def listed(name, default):
    return Field(name, default, kind="list")


BORDER = choice("border", "clamp", "reflect", "wrap")
METHOD = choice("method", "linear", "nearest", "quadratic", "cubic")
ELEMENT = [whole("radius", 1), choice("shape", "box", "cross"), BORDER]
MORPH = "result = ndl.{f}(volume, radius={{radius}}, shape={{shape}}, border={{border}})"
KEYS = [whole("scales", 5), num("sigma0", 1.6), num("contrast", 5)]
FLOW_VIEW = choice("show", "color", "arrows", "speed", "values")
SHOW_FLOW = """
show = {show}
if show == "values" or volume.ndim != 2:
    result = flow if show == "values" else ndl.flow_magnitude(flow)
elif show == "color":
    result = ndl.flow_to_color(flow)
elif show == "arrows":
    under = np.repeat(ndl.to_displayable(volume)[..., None], 3, axis=2)
    result = ndl.flow_to_arrows(flow, under, color=(255, 255, 0))
else:
    result = ndl.flow_magnitude(flow)"""
# parallel-beam views all around the middle of the last two axes (of a 2D or 3D volume)
GEOMETRY = """
def geometry(sizes, views):
    sizes = sizes[::-1]  # x, y, (z)
    d = len(sizes)
    detector = [int(np.ceil(np.hypot(sizes[0], sizes[1])))] + list(sizes[2:])
    matrices = []
    for angle in np.arange(views) * np.pi / views:
        turn = np.eye(d)
        across = [-np.sin(angle), np.cos(angle)]
        turn[0, :2] = across
        if d == 2:
            turn[1, :2] = [np.cos(angle), np.sin(angle)]
        else:
            turn[1] = [0, 0, 1]
            turn[2, :] = [np.cos(angle), np.sin(angle), 0]
        middle = (np.array(sizes) - 1) / 2
        shift = [(detector[i] - 1) / 2 - turn[i] @ middle for i in range(d - 1)]
        matrices.append(ndl.make_parallel_projection_matrix(turn, shift))
    return np.stack(matrices), detector[::-1]
"""

OPERATIONS = {
    # visualize
    "heatmap": Operation("a = volume if volume.ndim == 2 else volume[volume.shape[0] // 2]\n"
                         "result = ndl.heatmap(a, {low}, {high})", [num("low", 1), num("high", 99)],
                         note="The middle slice of a 3D volume."),
    "flow_to_color": Operation("result = ndl.flow_to_color(volume)", note="Needs a flow field (height, width, 2)."),
    "flow_to_arrows": Operation("result = ndl.flow_to_arrows(volume, spacing={spacing})", [whole("spacing", 12)],
                                note="Needs a flow field (height, width, 2)."),
    "flow_magnitude": Operation("result = ndl.flow_magnitude(volume)", note="Needs a flow field."),
    "bar_chart": Operation("counts, low, high = ndl.histogram(volume, {bins})\nprint('values', low, 'to', high)\n"
                           "result = ndl.bar_chart(counts, {width}, {height})",
                           [whole("bins", 128), whole("width", 512), whole("height", 256)], note="A histogram, drawn."),
    "reduce_channels": Operation("if volume.ndim < 3:\n    raise ValueError('This needs channels on the last axis, "
                                 "such as a color picture.')\nresult = ndl.reduce_channels(volume, {mode})",
                                 [choice("mode", "mean", "sum", "max", "magnitude", "phase", "rgb")],
                                 note="Reduces the last axis."),
    "to_displayable": Operation("result = ndl.to_displayable(volume, {bias})", [num("bias", 0)]),
    # filter
    "gaussian_blur": Operation("result = ndl.gaussian_blur(volume, {sigma}, {border})", [num("sigma", 1), BORDER]),
    "box_blur": Operation("result = ndl.box_blur(volume, {radius}, {border})", [whole("radius", 2), BORDER]),
    "median_filter": Operation(MORPH.format(f="median_filter"), ELEMENT),
    "percentile_filter": Operation("result = ndl.percentile_filter(volume, {percentile}, radius={radius}, shape={shape}, "
                                   "border={border})", [num("percentile", 75), *ELEMENT]),
    "convolve": Operation("""n = volume.ndim
kernel = np.zeros((3,) * n)
middle = (1,) * n
if {kind} == "box":
    kernel[...] = 1 / kernel.size
else:
    for axis in range(n):
        for side in (0, 2):
            index = list(middle)
            index[axis] = side
            kernel[tuple(index)] = -1
    kernel[middle] = 2 * n + (1 if {kind} == "sharpen" else 0)
result = ndl.convolve(volume, kernel, {border})""", [choice("kind", "sharpen", "edges", "box"), BORDER]),
    "gradient": Operation("g = ndl.gradient(volume)\nresult = np.sqrt((g ** 2).sum(axis=-1))",
                          note="Shows the gradient's strength."),
    "histogram_equalize": Operation("result = ndl.histogram_equalize(volume, {bins})", [whole("bins", 256)]),
    "downsample": Operation("result = ndl.downsample(volume, {factor}, channel_axis=-1 if volume.ndim > 2 and "
                            "volume.shape[-1] == 3 else None)", [whole("factor", 2)]),
    # shapes
    "threshold": Operation("result = ndl.threshold(volume, {value})", [num("value", 128)]),
    "otsu_threshold": Operation("t = ndl.otsu_threshold(volume, {bins})\nprint('threshold', t)\n"
                                "result = ndl.threshold(volume, t)", [whole("bins", 256)]),
    "two_means_threshold": Operation("t = ndl.two_means_threshold(volume, {bins})\nprint('threshold', t)\n"
                                     "result = ndl.threshold(volume, t)", [whole("bins", 256)]),
    "invert": Operation("result = ndl.invert(volume)", note="Logical not: for masks."),
    "erode": Operation(MORPH.format(f="erode"), ELEMENT),
    "dilate": Operation(MORPH.format(f="dilate"), ELEMENT),
    "morphological_open": Operation(MORPH.format(f="morphological_open"), ELEMENT),
    "morphological_close": Operation(MORPH.format(f="morphological_close"), ELEMENT),
    "distance_transform": Operation("result = ndl.distance_transform(volume, to={to})",
                                    [choice("to", "background", "foreground")]),
    "distance_transform_signed": Operation("result = ndl.distance_transform_signed(volume)"),
    # frequency
    "fftn": Operation("spectrum = ndl.fftshift(ndl.fftn(volume))\n"
                      "result = np.log1p(np.abs(spectrum)) if {show} == 'strength' else np.angle(spectrum)",
                      [choice("show", "strength", "phase")]),
    "ifftn": Operation("""spectrum = ndl.fftn(volume)
grids = np.meshgrid(*[np.fft.fftfreq(n) for n in volume.shape], indexing="ij")
radius = np.sqrt(sum(g ** 2 for g in grids))
spectrum[radius > {cutoff} if {keep} == "low" else radius < {cutoff}] = 0
result = ndl.ifftn(spectrum).real""", [choice("keep", "low", "high"), num("cutoff", 0.15)],
                       note="A frequency filter: there, cut, and back."),
    "fftshift": Operation("result = ndl.fftshift(volume)"),
    # CT
    "make_parallel_projection_matrix": Operation("turn = np.eye(2)\nm = ndl.make_parallel_projection_matrix(turn, [{shift}])\n"
                                                 "print(m)", [num("shift", 0)], note="Prints the matrix."),
    "make_cone_beam_projection_matrix": Operation("m = ndl.make_cone_beam_projection_matrix([0, -{distance}], np.eye(2), "
                                                  "{focal})\nprint(m)", [num("distance", 100), num("focal", 100)],
                                                  note="Prints the matrix."),
    "forward_project": Operation(GEOMETRY + "matrices, detector = geometry(volume.shape, {views})\n"
                                 "result = ndl.forward_project(volume, matrices, detector)", [whole("views", 90)],
                                 note="A sinogram of a 2D or 3D volume (parallel beam)."),
    "back_project": Operation(GEOMETRY + """views = volume.shape[-1]
side = int(volume.shape[-2] / np.sqrt(2))
shape = tuple(volume.shape[:-2]) + (side, side)
matrices, _ = geometry(shape, views)
sinogram = volume.astype(float)
if {filtered}:  # the ramp filter, along the detector
    f = np.abs(np.fft.fftfreq(sinogram.shape[-2]))
    f = f.reshape([-1 if i == sinogram.ndim - 2 else 1 for i in range(sinogram.ndim)])
    sinogram = np.fft.ifft(np.fft.fft(sinogram, axis=-2) * f, axis=-2).real
result = ndl.back_project(sinogram, matrices, shape, antialias=False) * np.pi / views""",
                              [whole("filtered", 1)], note="Rebuilds from a sinogram made by forward_project."),
    "max_density_bound": Operation(GEOMETRY + """views = volume.shape[-1]
side = int(volume.shape[-2] / np.sqrt(2))
shape = tuple(volume.shape[:-2]) + (side, side)
matrices, _ = geometry(shape, views)
result = ndl.max_density_bound(volume, matrices, shape)""", note="Needs a sinogram."),
    # motion
    "lucas_kanade_flow": Operation("flow = ndl.lucas_kanade_flow(volume, reference, {window})" + SHOW_FLOW,
                                   [whole("window", 5), FLOW_VIEW], reference=True),
    "sift_flow": Operation("flow, matches = ndl.sift_flow(volume, reference, {scales}, {sigma0}, {contrast})\n"
                           "print(matches, 'matches')" + SHOW_FLOW, [*KEYS, FLOW_VIEW], reference=True),
    "detect_keypoints": Operation("""found = ndl.detect_keypoints(volume, {scales}, {sigma0}, {contrast})
print(len(found), "keypoints")
for k in found[:20]:
    print(k)
result = np.array(ndl.to_displayable(volume))
for k in found:
    index = tuple(slice(max(p - 1, 0), p + 2) for p in k["position"])
    result[index] = 255""", KEYS),
    "compute_descriptors": Operation("found = ndl.detect_keypoints(volume, {scales}, {sigma0}, {contrast})\n"
                                     "d = ndl.compute_descriptors(volume, found)\nprint(d.shape, 'descriptors')\n"
                                     "result = d * 255 / max(d.max(), 1e-9) if len(d) > 1 else None", KEYS),
    "match_descriptors": Operation("""a = ndl.detect_keypoints(volume, {scales}, {sigma0}, {contrast})
b = ndl.detect_keypoints(reference, {scales}, {sigma0}, {contrast})
matches = ndl.match_descriptors(ndl.compute_descriptors(volume, a), ndl.compute_descriptors(reference, b))
print(len(matches), "matches")
for i, j, distance in matches[:30]:
    print(a[i]["position"], "->", b[j]["position"], round(distance, 3))""", KEYS, reference=True),
    # resample
    "sample": Operation("print(ndl.sample(volume, {positions}, {method}))",
                        [listed("positions", "[[10.5, 10.5]]"), METHOD], note="One index per axis for each position."),
    "scatter_add": Operation("result = ndl.scatter_add(volume, {positions}, {values}, {method})",
                             [listed("positions", "[[10.5, 10.5]]"), listed("values", "[200]"), METHOD]),
    "sample_image": Operation("""n = volume.ndim - (volume.ndim > 2 and volume.shape[-1] == 3)
def on(a):
    angle, zoom = np.radians({angle}), {zoom}
    turn = np.eye(n + 1)
    c, s = np.cos(angle) / zoom, np.sin(angle) / zoom
    turn[n - 2:n, n - 2:n] = [[c, -s], [s, c]]
    middle = (np.array(a.shape) - 1) / 2
    turn[:n, n] = middle - turn[:n, :n] @ middle
    return ndl.sample_image(a, turn, method={method})
result = on(volume) if n == volume.ndim else np.stack([on(volume[..., c]) for c in range(3)], axis=-1)
result = result.astype(volume.dtype)""", [num("angle", 30), num("zoom", 1), METHOD], note="Rotate and zoom."),
    # measure
    "histogram": Operation("counts, low, high = ndl.histogram(volume, {bins})\nprint('from', low, 'to', high)\n"
                           "print(counts.tolist())", [whole("bins", 32)]),
    "joint_histogram": Operation("h = ndl.joint_histogram(volume, reference, {bins}, {bins})\n"
                                 "result = np.log1p(h.astype(float))", [whole("bins", 64)], reference=True),
    "percentile": Operation("print(ndl.percentile(volume, {p}))", [num("p", 50)]),
    "polynomial_fit": Operation("c, spread = ndl.polynomial_fit({x}, {y}, {degree})\n"
                                "print('coefficients', c, 'residual', spread)",
                                [listed("x", "[0, 1, 2, 3]"), listed("y", "[1, 3, 5, 7]"), whole("degree", 1)]),
    "summed_area_table": Operation("result = ndl.summed_area_table(volume)"),
    "rectangle_sum": Operation("print(ndl.rectangle_sum(ndl.summed_area_table(volume), {low}, {high}))",
                               [listed("low", "[0, 0]"), listed("high", "[9, 9]")]),
}


def code(name, values):
    """The Python for one operation with these settings (text, as typed). ValueError says what's wrong."""
    operation = OPERATIONS.get(name)
    if operation is None:
        raise ValueError(f"There's no operation called {name!r}.")
    filled = {}
    for f in operation.fields:
        text = str(values.get(f.name, "")).strip() or f.default
        try:
            if f.kind == "choice":
                if text not in f.choices:
                    raise ValueError
                filled[f.name] = repr(text)
            elif f.kind == "list":
                filled[f.name] = repr(json.loads(text))
            else:
                filled[f.name] = repr(int(text) if f.kind == "whole" else float(text))
        except (ValueError, TypeError):
            raise ValueError(f"{f.name}: {text!r} isn't something it takes.") from None
    return operation.code.format(**filled) if operation.fields or "{{" in operation.code else operation.code
