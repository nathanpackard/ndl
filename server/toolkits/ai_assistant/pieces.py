"""A Markdown document as pieces a person can change one at a time, without touching Markdown.

The pieces, in order: headings (shown as group titles), list items and paragraphs (each editable as
plain text), and parts that must stay exactly as they are ("fixed": a header between `---` lines,
code, tables, rules, HTML comments). A change to one piece rewrites only that piece's lines, so the
rest of the file stays byte for byte the same; the Markdown around it (the list marker, the
indentation) is written here, so a person's text can't turn into a heading, end a list early or
break a header.

Nothing here knows about any particular app: give it text, get text back. Standard library only.
"""

import re

BULLET = re.compile(r"^( {0,3})([-*+]|\d+[.)])\s+(.*)$")
HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)(?:\s+#+)?\s*$")
FENCE = re.compile(r"^ {0,3}(```|~~~)")
THEMATIC = re.compile(r"^ {0,3}(-{3,}|\*{3,}|_{3,})\s*$")
# A line Markdown would read as something other than plain text if it began a line.
STRUCTURE = re.compile(r"^\s*(#{1,6}(\s|$)|[-*+]\s|\d+[.)]\s|>|```|~~~|\||(-{3,}|\*{3,}|_{3,}|={3,})\s*$|<!--)")


def _starts_block(line):
    return bool(FENCE.match(line) or HEADING.match(line) or THEMATIC.match(line)
                or line.lstrip().startswith(("<!--", "|")))


def parse(text):
    """The document's pieces: [{kind, text, start, end, ...}], `start`/`end` being its lines (end
    exclusive). kind: heading (with level), item (with marker and indent), para, or fixed."""
    lines = text.split("\n")
    out, i, n = [], 0, len(lines)
    if lines and lines[0].strip() == "---":  # a header (front matter): kept exactly
        for j in range(1, n):
            if lines[j].strip() == "---":
                out.append({"kind": "fixed", "text": "\n".join(lines[:j + 1]), "start": 0, "end": j + 1})
                i = j + 1
                break
    while i < n:
        line, start = lines[i], i
        if not line.strip():
            i += 1
            continue
        if FENCE.match(line):
            fence = FENCE.match(line).group(1)
            i += 1
            while i < n and not lines[i].lstrip().startswith(fence):
                i += 1
            i = min(i + 1, n)
            out.append({"kind": "fixed", "text": "\n".join(lines[start:i]), "start": start, "end": i})
            continue
        if line.lstrip().startswith("<!--"):
            while i < n and "-->" not in lines[i]:
                i += 1
            i = min(i + 1, n)
            out.append({"kind": "fixed", "text": "\n".join(lines[start:i]), "start": start, "end": i})
            continue
        m = HEADING.match(line)
        if m:
            out.append({"kind": "heading", "level": len(m.group(1)), "text": m.group(2), "start": i, "end": i + 1})
            i += 1
            continue
        if THEMATIC.match(line) or line.lstrip().startswith("|"):
            i += 1
            while i < n and lines[i].lstrip().startswith("|"):
                i += 1
            out.append({"kind": "fixed", "text": "\n".join(lines[start:i]), "start": start, "end": i})
            continue
        m = BULLET.match(line)
        if m:
            indent, body = m.group(1), [m.group(3)]
            i += 1
            while i < n and lines[i].strip() and not _starts_block(lines[i]):
                nb = BULLET.match(lines[i])
                if nb and len(nb.group(1)) <= len(indent):
                    break  # the next item of this list
                body.append(_dedent(lines[i], len(indent) + len(m.group(2)) + 1))
                i += 1
            out.append({"kind": "item", "marker": m.group(2), "indent": indent, "text": "\n".join(body),
                        "start": start, "end": i})
            continue
        i += 1
        while i < n and lines[i].strip() and not _starts_block(lines[i]) and not BULLET.match(lines[i]):
            i += 1
        out.append({"kind": "para", "text": "\n".join(lines[start:i]), "start": start, "end": i})
    return out


def _dedent(line, by):
    k = len(line) - len(line.lstrip(" "))
    return line[min(k, by):]


def _clean(text):
    """A person's text as lines: no blank lines (they'd end the piece), no trailing spaces."""
    return [l.rstrip() for l in (text or "").replace("\r", "").split("\n") if l.strip()]


def _plain(line, allow_list=False):
    """Keep a line plain text: a leading `#`, `-`, `>`, `|`… is escaped so it shows as typed.
    (allow_list: inside an item, an indented `- ` may start a list under it.)"""
    if allow_list and BULLET.match(line):  # (indented under the item, so it stays inside it)
        return line
    s = line.lstrip()
    return line[:len(line) - len(s)] + "\\" + s if STRUCTURE.match(line) else line


def _render(kind, text, marker="-", indent=""):
    lines = _clean(text)
    if kind == "item":
        pad = indent + " " * (len(marker) + 1)
        return [f"{indent}{marker} {_plain(lines[0].lstrip())}"] + [pad + _plain(l, allow_list=True) for l in lines[1:]]
    return [_plain(l.lstrip()) for l in lines]


def _next_marker(marker):
    m = re.match(r"(\d+)([.)])", marker)
    return f"{int(m.group(1)) + 1}{m.group(2)}" if m else marker


def change(text, op, index, old=None, new="", kind=None):
    """One change to the document. op: "change" piece `index` to `new`; "remove" it; "add" a new
    piece after piece `index` (-1: at the top, after any header), of `kind` item or para (by default
    like the piece before it). `old` is the piece's current text (for add, the piece it goes after;
    optional there), so a change made meanwhile is never overwritten. Returns (new text, None) or
    (the same text, a message for the person)."""
    pieces, lines = parse(text), text.split("\n")
    if op in ("change", "remove"):
        if not isinstance(index, int) or not 0 <= index < len(pieces):
            return text, "That part isn't there any more. Reopen the document."
        p = pieces[index]
        if p["kind"] not in ("item", "para"):
            return text, "That part is kept exactly as it is."
        if (old or "").strip() != p["text"].strip():
            return text, "It changed while you were editing (maybe the assistant changed it). Reopen it and try again."
        if op == "remove":
            rest = lines[:p["start"]] + lines[p["end"]:]
            s = p["start"]
            if s < len(rest) and not rest[s].strip() and (s == 0 or not rest[s - 1].strip()):
                del rest[s]  # don't leave two blank lines (or one at the top) behind
            return _join(rest, text), None
        if not _clean(new):
            return text, "Write something, or use Remove."
        body = _render(p["kind"], new, p.get("marker", "-"), p.get("indent", ""))
        return _join(lines[:p["start"]] + body + lines[p["end"]:], text), None
    if op != "add":
        return text, "Unknown change."
    if not _clean(new):
        return text, "Write something first."
    if not isinstance(index, int) or not -1 <= index < len(pieces):
        return text, "That part isn't there any more. Reopen the document."
    after = pieces[index] if index >= 0 else None
    if after and old is not None and old.strip() != after["text"].strip():  # (the piece it goes after)
        return text, "The document changed while you were editing (maybe the assistant changed it). Reopen it and try again."
    if after is None and pieces and pieces[0]["kind"] == "fixed" and pieces[0]["start"] == 0 and lines[0].strip() == "---":
        after, index = pieces[0], 0  # at the top means under the header
    nxt = pieces[index + 1] if index + 1 < len(pieces) else None
    kind = kind or ("item" if (after and after["kind"] == "item") or (nxt and nxt["kind"] == "item" and
                                                                       (not after or after["kind"] == "heading")) else "para")
    if kind not in ("item", "para"):
        return text, "Unknown kind of piece."
    if kind == "item" and after and after["kind"] == "item":  # the next item of the same list
        body = _render("item", new, _next_marker(after["marker"]), after["indent"])
        return _join(lines[:after["end"]] + body + lines[after["end"]:], text), None
    if kind == "item" and nxt and nxt["kind"] == "item":  # first item of the list that follows
        body = _render("item", new, nxt["marker"], nxt["indent"])
        return _join(lines[:nxt["start"]] + body + lines[nxt["start"]:], text), None
    body = _render(kind, new)
    at = after["end"] if after else 0
    block = ([""] if at > 0 else []) + body + ([""] if at < len(lines) and lines[at].strip() else [])
    if not text.strip():
        return "\n".join(body) + "\n", None
    return _join(lines[:at] + block + lines[at:], text), None


def _join(lines, original):
    out = "\n".join(lines)
    return out + "\n" if original.endswith("\n") and not out.endswith("\n") else out


def public(text):
    """The pieces as the page shows them."""
    return [{k: v for k, v in p.items() if k not in ("start", "end", "indent")} for p in parse(text)]
