---
name: ndl-volumes
description: The rules for a volume in ndl's viewer and its Python sandbox: axis order, types, color, size and time limits.
---

- The volume on screen is 2D, 3D or 4D. The viewer's axis 0 is NumPy's LAST index, so a 4D array is indexed [w, z, y, x].
- Types: uint8, int16, uint16, int32, float32 or float64. The result keeps its type; a bool result becomes 0 and 255.
- Color: make the last axis 3 (red, green, blue): (height, width, 3) or (depth, height, width, 3).
- The new volume is assigned to `result`: at most 256 MB. The sandbox has no files and no network, runs at most 60 seconds, and has no matplotlib: a picture is shown by assigning it to `result`.
- `print()` is how a result is read back; the assistant sees the size, value range, printed output and any error, not the picture.
- Use ndl's own functions (`ndl.…`) before writing the same thing in NumPy; `ndl` can be None if it could not be built.
