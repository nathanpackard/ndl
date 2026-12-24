# TODO

## Backlog

## Roadmap

## Done

### You can load your own image files into the viewer
<!-- id:t-a01d3d5e -->

Playing with your own data shows more of ndl than a made-up sphere.

- **Where:** `server/workspace.py` (`Workspace.load`, `/api/volume/load`), `native/ndl_python.cpp`, `web/src/App.tsx` ("Open a file")
- **To try:** File > Open, or the "Open a file" button above the viewer (PNG, JPEG, BMP, NRRD, DICOM, NumPy, raw, video); tested in `tests/test_volume.py`.

### The assistant can run ndl's filters on a volume
<!-- id:t-aeafb609 -->

So ndl can be played with by asking.

- **Where:** `native/ndl_python.cpp`, `server/workspace.py`, `web/src/operations.ts`
- **To try:** press "Median filter" then "Threshold", or ask the assistant to clean up the noise and press Apply.
