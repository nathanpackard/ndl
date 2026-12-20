"""A log that grows without end is a leak: past a size, a log is packed into a compressed archive beside it and a fresh one begins.

Nothing is dropped: an archive holds the whole of what the log held, in order. (Bugalug's own copy of this is bugalug/logs.py; a
toolkit stands alone in a sandbox, so it carries its own.)
"""
import gzip
import os
import shutil
import time
from pathlib import Path

MAX_BYTES = 10 * 1024 * 1024


def rotate(path, max_bytes=MAX_BYTES):
    """Pack `path` into `<name>-<time>.<ext>.gz` beside it when it is over `max_bytes`. Returns the archive, or None."""
    path = Path(path)
    try:
        if path.stat().st_size <= max_bytes:
            return None
    except OSError:
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    n = 1
    archive = path.with_name(f"{path.stem}-{stamp}-{n:03d}{path.suffix}.gz")      # (the counter keeps archives made in one second in order)
    while archive.exists():
        n += 1
        archive = path.with_name(f"{path.stem}-{stamp}-{n:03d}{path.suffix}.gz")
    moved = path.with_name(path.name + ".rotating")
    try:
        os.replace(path, moved)
        with moved.open("rb") as src, gzip.open(archive, "wb") as out:
            shutil.copyfileobj(src, out)
        os.chmod(archive, 0o600)
        moved.unlink()
    except OSError:
        return None
    return archive
