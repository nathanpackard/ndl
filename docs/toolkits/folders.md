# folders toolkit: notes for the coding assistant

A folder of this computer that the owner granted to the app (`bugalug folder grant APP NAME PATH`, or the app's `folders` in `bugalug.json` and the owner's
Folders panel), reached from the app's sandbox through Bugalug. A pinned copy: never edit it; Bugalug upgrades it.

- **Use:** `from .toolkits.folders import Folder, granted`; `films = Folder("films")` (the name the owner gave); then it is a path: `films / "x" / "a.md"`,
  `.read_text()`, `.write_text(...)`, `.iterdir()`, `.glob("*/scenes")`, `.mkdir(parents=True, exist_ok=True)`, `.unlink()` (to a trash, if the grant allows deletes),
  `.rename(...)`, `.stat()`. `granted()` says whether this app was started with a gateway that may offer folders at all.
- **Never** turn it into a real path of this computer, ask for one, or look for the folder some other way: Bugalug checks every call (nothing outside the folder, no links,
  nothing hidden, only what the grant allows, every change audited), and what it refuses comes back as `FolderError` with words to show.
- **Where it lives:** a `folders.<name>` request without `suggest` is proposed `<data root>/<app>/<name>` (`~/Documents/Bugalug` unless the admin set `data_root`); say `suggest` only for a place that should differ.
- **Big files** (finished video, long audio) are not moved through here: the media service writes them into the folder itself (media-studio's `into`).
- A project the app keeps in this folder is the person's own: it is never part of the app's repository.
- The contexts toolkit's `Sharing` and `History` work on a folder of the app's own sandbox, not on a `Folder`; for sharing from a granted folder the app asks Bugalug (contexts 2.2.0).
