"""A Markdown change shown as the reader sees it (headings, emphasis, lists and links rendered; anchors, image paths and
escapes hidden), for `FilesPolicy(show=rendered_diff_html)`. From WritingBuddy's assistant. Standard library only."""

import difflib
import html
import re

TOKEN = re.compile(r"\s+|\w+|[^\w\s]")

# The same change rendered the way the reader sees it (WYSIWYG), for Markdown files: headings,
# emphasis, lists and links rendered; anchors, image paths and the Docs export's escapes hidden.
DEL0, DEL1, INS0, INS1 = "", "", "", ""
MD_SYNTAX = {"*", "_", "\x01", "\x02"}  # emphasis marks, and link start/end
MD_BLOCK = re.compile(r"^(#{1,6}\s+|\s*[-*+]\s+|\s*\d+\.\s+|>\s*)?(.*)$")


def _md_prep(line):
    """A Markdown line as (kind of block, its inline text) with what the reader never sees removed."""
    line = re.sub(r"\s*\{#[^}]*\}\s*$", "", line)
    line = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"🖼 \1", line)
    line = re.sub(r"\[([^\]]+)\]\([^)]*\)", "\x01\\1\x02", line)
    line = re.sub(r"\\([\\`*_{}\[\]()#+\-.!|>~])", r"\1", line)
    m = MD_BLOCK.match(line)
    p = (m.group(1) or "").strip()
    kind = ("h" if p.startswith("#") else "li" if p[:1] in ("-", "*", "+") or p[:1].isdigit()
            else "quote" if p.startswith(">") else "p")
    return kind, m.group(2)


def _md_mark(tokens, start, end):
    """Changed words between markers; emphasis marks stay outside them (dropped if deleted), so the
    formatting still renders and the tags nest."""
    out, run = [], []
    for t in tokens + [None]:
        if t is not None and t not in MD_SYNTAX:
            run.append(t)
            continue
        if run:
            out.append(start + "".join(run) + end)
            run = []
        if t is not None and start == INS0:
            out.append(t)
    return "".join(out)


def _md_inline(s):
    s = html.escape(s, quote=False)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", s)
    s = re.sub(r"(?<!\w)_(?!\s)(.+?)(?<!\s)_(?!\w)", r"<em>\1</em>", s)
    for a, b in (("\x01", "<u>"), ("\x02", "</u>"), (DEL0, "<del>"), (DEL1, "</del>"), (INS0, "<ins>"), (INS1, "</ins>")):
        s = s.replace(a, b)
    return s


def _md_line(old, new):
    kind, a = _md_prep(old) if old else (None, "")
    if new:
        kind, b = _md_prep(new)
    else:
        b = ""
    ta, tb = TOKEN.findall(a), TOKEN.findall(b)
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ta, tb, autojunk=False).get_opcodes():
        if tag == "equal":
            out.append("".join(ta[i1:i2]))
            continue
        if tag in ("delete", "replace"):
            out.append(_md_mark(ta[i1:i2], DEL0, DEL1))
        if tag in ("insert", "replace"):
            out.append(_md_mark(tb[j1:j2], INS0, INS1))
    return f'<div class="md-{kind}">{_md_inline("".join(out))}</div>'


def rendered_diff_html(old, new):
    """Changed lines rendered as the reader sees them, with unchanged lines in between elided."""
    a, b = old.split("\n"), new.split("\n")
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            if any(l.strip() for l in a[i1:i2]):
                out.append('<div class="gap">…</div>')
            continue
        olds, news = [l for l in a[i1:i2] if l.strip()], [l for l in b[j1:j2] if l.strip()]
        for k in range(max(len(olds), len(news))):
            out.append(_md_line(olds[k] if k < len(olds) else None, news[k] if k < len(news) else None))
    return "".join(out) or "<em>(only spacing changed)</em>"
