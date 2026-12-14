# TODO

## Backlog

### You can load your own image files into the viewer
<!-- id:t-a01d3d5e -->
- **Status:** todo

Playing with your own data shows more of ndl than a made-up sphere.

- **Where:** `server/workspace.py` (`Workspace`, `volume_router`), `native/ndl_python.cpp`, `web/src/App.tsx`
- **Steps:**
  1. Pick the first file types (NRRD, DICOM, PNG) and bind ndl's readers for them in `native/ndl_python.cpp`.
  2. Add an upload route under `/api/volume` with a size limit.
  3. Add an "Open file" button in `web/src/App.tsx`.
- **Done when:** a chosen file appears in the viewer, and a test in `tests/test_volume.py` loads a sample from `unitTests/data/`.

## Roadmap

## Done

### The assistant can run ndl's filters on a volume
<!-- id:t-aeafb609 -->

So ndl can be played with by asking.

- **Where:** `native/ndl_python.cpp`, `server/workspace.py`, `web/src/operations.ts`
- **To try:** press "Median filter" then "Threshold", or ask the assistant to clean up the noise and press Apply.
