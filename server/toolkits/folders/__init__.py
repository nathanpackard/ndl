"""folders (Bugalug toolkit): a folder the owner granted this app, reached through Bugalug from the app's sandbox, shaped like `pathlib.Path`.

    from .toolkits.folders import Folder, granted

    films = Folder("films")                  # the name the owner gave (`bugalug folder grant APP films PATH`)
    (films / "mr-grimes" / "notes.md").write_text("…")

It was part of the contexts toolkit until 3.0.0 (an app with only a folder grant, and no workspaces of its own, need not carry contexts). Standard library only.
"""
from .folder_client import SCRATCH_MB, Folder, FolderError, Stat, granted

VERSION = "1.0.0"

__all__ = ["Folder", "FolderError", "Stat", "granted", "SCRATCH_MB", "VERSION"]
