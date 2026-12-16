"""Documents an app's assistant works from, named by the app (a philosophy, a style guide, a story bible, …).

    Assistant(..., documents={"philosophy": ("Philosophy notes", "docs/philosophy-notes.md"), "style": "docs/style-guide.md"})

Each is one file inside the context. The person reads and changes them in the panel; the assistant is told they exist and
where, and reads them when a job calls for it. What is in them stays the app's. Standard library only.
"""

from pathlib import Path

from . import pieces

LIMIT = 100_000  # characters kept in one


def normalized(documents):
    """{name: (label, relative path)} from {name: path} or {name: (label, path)}."""
    out = {}
    for name, value in (documents or {}).items():
        label, rel = value if isinstance(value, (tuple, list)) else (str(name).replace("-", " ").replace("_", " ").capitalize(), value)
        out[str(name)] = (str(label), str(rel))
    return out


def _file(root, rel):
    root = Path(root).resolve()
    path = (root / rel).resolve()
    if not path.is_relative_to(root):
        raise ValueError("A document has to be inside this context.")
    return path


def listing(root, documents, by_piece=False):
    """[{"name", "label", "file", "text", "exists"}] for each document the app named (missing ones are empty). `by_piece`: each
    also has its "pieces" (pieces.public): the rules and paragraphs a person changes one at a time."""
    out = []
    for name, (label, rel) in normalized(documents).items():
        try:
            path = _file(root, rel)
            text = path.read_text(encoding="utf-8", errors="replace")[:LIMIT] if path.is_file() else ""
            out.append({"name": name, "label": label, "file": rel, "text": text, "exists": path.is_file(),
                        "pieces": pieces.public(text) if by_piece else None})
        except (ValueError, OSError):
            continue
    return out


def save(root, documents, name, text):
    docs = normalized(documents)
    if name not in docs:
        raise ValueError(f"There's no document called {name}.")
    if len(text) > LIMIT:
        raise ValueError(f"That's longer than the {LIMIT:,} characters kept in a document.")
    path = _file(root, docs[name][1])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + "\n" if text.strip() else "", encoding="utf-8")


def change_piece(root, documents, name, op, index, old=None, new="", kind=None):
    """One change to one rule or paragraph of a document (pieces.py): the app writes the Markdown, so what a person types
    can't break a heading, a list or a file's header. ValueError carries what to tell the person."""
    docs = normalized(documents)
    if name not in docs:
        raise ValueError(f"There's no document called {name}.")
    path = _file(root, docs[name][1])
    before = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    after, error = pieces.change(before, op, index, old, new, kind)
    if error:
        raise ValueError(error)
    if len(after) > LIMIT:
        raise ValueError(f"That's longer than the {LIMIT:,} characters kept in a document.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(after, encoding="utf-8")


def excerpts(root, documents, each=3000):
    """The start of each document, for a model that doesn't read files by itself unprompted: [text] (empty when none exists)."""
    out = []
    for d in listing(root, documents):
        if d["exists"] and d["text"].strip():
            cut = d["text"].strip()
            more = len(cut) > each
            out.append(f"--- {d['label']} ({d['file']}){': the first %d characters; read the file for the rest' % each if more else ''} ---\n"
                       + cut[:each])
    return "\n\n".join(out)


def told(root, documents):
    """What the assistant is told about them ("" when none exists yet)."""
    found = [f"{d['label']} ({d['file']})" for d in listing(root, documents) if d["exists"] and d["text"].strip()]
    return ("The person keeps documents you work from; read the one a job calls for before you start: "
            + "; ".join(found) + ".") if found else ""
