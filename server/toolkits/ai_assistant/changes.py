"""Changes made outside the assistant: told to it with its next message. Standard library only.

    Assistant(..., watch=Watch(lambda: folder))

The first message of a conversation takes a snapshot of the folder (names, sizes, modified times); after every turn
the snapshot is taken again, so the assistant's own edits are never reported back to it. Anything that differs at
the next message (a file the person changed, added or removed) is told once, in plain words.
"""

import os
from pathlib import Path
from typing import Callable

SKIP = (".git", ".assistant", "node_modules", "__pycache__", ".venv")
MOST = 20  # files named in one message; the rest are counted


class Watch:
    def __init__(self, root: Callable[[], Path], skip=SKIP):
        self.root, self.skip, self.seen = root, tuple(skip), {}

    def snapshot(self):
        base, found = Path(self.root()), {}
        for at, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d not in self.skip]
            for name in files:
                path = Path(at) / name
                try:
                    stat = path.stat()
                except OSError:
                    continue
                found[path.relative_to(base).as_posix()] = (stat.st_size, stat.st_mtime_ns)
        return found

    def news(self, conv):
        """What changed since this conversation last looked (nothing the first time: it has nothing to compare with)."""
        before = self.seen.get(conv.id)
        if before is None:
            self.seen[conv.id] = self.snapshot()
            return []
        now = self.snapshot()
        added = sorted(set(now) - set(before))
        removed = sorted(set(before) - set(now))
        changed = sorted(f for f in set(now) & set(before) if now[f] != before[f])
        lines = [f"- {verb}: {name}" for verb, names in (("changed", changed), ("added", added), ("removed", removed))
                 for name in names]
        if not lines:
            return []
        more = len(lines) - MOST
        lines = lines[:MOST] + ([f"- … and {more} more"] if more > 0 else [])
        return ["[Changed outside you since your last message (the person, or something else):\n" + "\n".join(lines) + "]"]

    def settle(self, conv):
        """Take the snapshot again once a turn is over, so the assistant's own changes aren't told back to it."""
        self.seen[conv.id] = self.snapshot()
