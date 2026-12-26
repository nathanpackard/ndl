"""What an assistant may do, decided per tool call: allowed, refused, or asked of the person first.

A policy answers three kinds of request:
  - reading (Read, Grep, Glob, LS): only inside the context (never another context, the app's code,
    or the rest of the machine);
  - running a shell command: read-only git and exactly the commands the app declares (shell.py);
  - editing (Edit, MultiEdit, Write): only inside the editable places, and each edit falls in a category
    the app defines ("small fix", "rewrite", …) whose setting says what happens to it: applied ("do"),
    shown for the person to approve first ("ask"), or refused ("never"). When nobody is there to ask
    (unattended work), an "ask" edit is held for the person's review instead.

Everything else is refused unless the app lists it as allowed. An app can add its own check before an
edit (for example, "consult the router agent first"); it returns a reason to refuse, or None.
"""

import difflib
import html
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable, Optional

from .shell import command_hint, command_refusal

READ_TOOLS = ("Read", "Grep", "Glob", "LS", "NotebookRead")
EDIT_TOOLS = ("Edit", "MultiEdit", "Write")


@dataclass
class Allow:
    event: Optional[dict] = None  # shown (and recorded) though nobody was asked, e.g. an edit applied by setting


@dataclass
class Deny:
    message: str                  # what the assistant is told
    event: Optional[dict] = None  # what the person sees (None: nothing)


@dataclass
class Ask:
    preview: dict  # what the person sees on the approval card: file, place, where, diff, category


@dataclass
class Hold:
    preview: dict  # unattended: kept for the person's review, not applied
    message: str


Decision = Allow | Deny | Ask | Hold


def _inside(path, root):
    try:
        return Path(path).expanduser().resolve().relative_to(Path(root).resolve()).as_posix()
    except (ValueError, OSError):
        return None


TOKEN = re.compile(r"\s+|\w+|[^\w\s]")


def word_diff_html(old, new, context=14):
    """A word-level diff as HTML (<del>/<ins>), with long unchanged runs elided."""
    a, b = TOKEN.findall(old), TOKEN.findall(new)
    out = []
    ops = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    for n, (tag, i1, i2, j1, j2) in enumerate(ops):
        if tag == "equal":
            seg = a[i1:i2]
            head = seg[:context] if n > 0 else []
            tail = seg[-context:] if n < len(ops) - 1 else []
            if len(seg) > len(head) + len(tail) + 4:
                out.append(html.escape("".join(head)) + '<span class="gap">…</span>' + html.escape("".join(tail)))
            else:
                out.append(html.escape("".join(seg)))
            continue
        if tag in ("delete", "replace"):
            out.append(f"<del>{html.escape(''.join(a[i1:i2]))}</del>")
        if tag in ("insert", "replace"):
            out.append(f"<ins>{html.escape(''.join(b[j1:j2]))}</ins>")
    return "".join(out)


def diff_html_to_text(diff):
    """The same diff in git's plain word-diff notation ([-old-]{+new+}), for logs."""
    s = re.sub(r"<del>(.*?)</del>", r"[-\1-]", diff.replace("</div>", "</div>\n"), flags=re.S)
    s = re.sub(r"<ins>(.*?)</ins>", r"{+\1+}", s, flags=re.S).replace("<hr>", "\n---\n")
    return html.unescape(re.sub(r"<[^>]+>", "", s))


def edit_preview(root, tool, rel, inp, show=word_diff_html):
    """{diff, where} for an edit: the whole paragraph(s) around each change, as they'd read after it."""
    path = Path(root) / rel
    current = path.read_text(encoding="utf-8") if path.is_file() else ""
    if tool == "Write":
        return {"diff": show(current, inp.get("content", "")), "where": "new file" if not path.exists() else "whole file"}
    parts, where = [], ""
    for e in (inp.get("edits") if tool == "MultiEdit" else [inp]) or []:
        old, new = e.get("old_string", ""), e.get("new_string", "")
        pos = current.find(old) if old else -1
        if pos < 0:
            parts.append(show(old, new))
            continue
        if not where:
            where = f"line {current.count(chr(10), 0, pos) + 1}"
        start = current.rfind("\n", 0, pos) + 1
        end = current.find("\n", pos + len(old))
        end = len(current) if end < 0 else end
        before = current[start:end]
        parts.append(show(before, before.replace(old, new, 1)))
    return {"diff": "<hr>".join(parts), "where": where}


def keep_line_breaks(root, tool, rel, inp):
    """The input to hand Claude Code's edit tool so a deletion removes only what was asked. Given an empty new_string, the
    tool also takes the line break after old_string: removing a paragraph's last sentence would eat into the blank line and
    merge it with the next paragraph. Naming that line break in old_string and putting it back in new_string prevents it.
    Whole lines being removed are left to the tool, so they don't leave an empty line behind. (From WritingBuddy.)"""
    if tool not in ("Edit", "MultiEdit"):
        return inp
    path = Path(root) / rel
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    edits = []
    for e in (inp.get("edits") if tool == "MultiEdit" else [inp]) or []:
        old, new = e.get("old_string", ""), e.get("new_string", "")
        found = [m.start() for m in re.finditer(re.escape(old), text)] if old else []
        usable = found and (len(found) == 1 or e.get("replace_all"))  # (several matches without replace_all is the tool's error)
        part_of_line = old.startswith("\n") or any(p and text[p - 1] != "\n" for p in found)
        if usable and not new and not old.endswith("\n") and part_of_line and old + "\n" in text:
            if text.count(old + "\n") == len(found):  # with replace_all, every match must end its line
                e = {**e, "old_string": old + "\n", "new_string": "\n"}
                old, new = e["old_string"], e["new_string"]
        edits.append(e)
        text = text.replace(old, new) if e.get("replace_all") else text.replace(old, new, 1)
    return {**inp, "edits": edits} if tool == "MultiEdit" else edits[0]


@dataclass
class FilesPolicy:
    """The usual policy: a context's files, some of them editable, edits handled by category."""
    root: Callable[[], Path]                                   # the context (asked each time: it can change)
    editable: Callable[[str, str], bool] = lambda rel, mode: True   # may this file be edited in this mode?
    classify: Callable[[str, str, dict], str] = lambda tool, rel, inp: "edit"   # an edit's category
    setting: Callable[[str, str], str] = lambda category, mode: "ask"   # "do" | "ask" | "never"
    category_label: Callable[[str], str] = lambda category: category
    place: Callable[[str], str] = lambda rel: rel             # a file named the way the person thinks of it
    commands: Callable[[], list] = lambda: []                 # declared commands, as argument lists
    allowed_tools: tuple = ("TodoWrite", "WebSearch", "WebFetch", "Agent", "Task", "Skill")
    before_edit: Optional[Callable[..., Awaitable[Optional[str]]]] = None  # (conv, tool, rel, inp, ctx) -> reason
    show: Callable[[str, str], str] = word_diff_html
    show_markdown: Optional[Callable[[str, str], str]] = None  # how a change to a .md file is shown (rendered_diff_html)
    noun: str = "context"
    readable: Callable[[], list] = lambda: []                 # other folders it may read (never change)
    hints: tuple = ()                                         # [(command names, hint)] for refused commands (shell.py)
    keep_line_breaks: bool = False                            # a deletion removes only what was asked, not the line break after it
    read_only: bool = False                                   # never an edit (a runtime assistant with no folder): the write tools are not even offered
    fixed: tuple = ()                                         # [(file or folder/, why)]: only the person changes these, never the assistant

    async def decide(self, conv, name, inp, ctx) -> "Decision":
        inp = inp or {}
        root = Path(self.root())
        if name in READ_TOOLS:
            target = inp.get("file_path") or inp.get("notebook_path") or inp.get("path") or str(root)
            if _inside(target, root) is not None or any(_inside(target, r) is not None for r in self.readable()):
                return Allow()
            return Deny(f"Only this {self.noun}'s own files are available here.",
                        {"type": "refused", "text": f"Kept out of {Path(target).name}: it isn't part of this {self.noun}"})
        if name == "Bash":
            why = command_refusal(inp.get("command", ""), self.commands())
            if not why:
                return Allow()
            shown = re.sub(r"\s+", " ", inp.get("command", "")).strip()
            return Deny(f"Refused: {why}. {command_hint(inp.get('command', ''), why, self.hints)}Commands that run here: "
                        "read-only git (status, diff, log, show, grep, ls-files, blame), and the app's declared "
                        "commands. To search or read files, use Grep, Glob and Read. Don't try variants of a refused "
                        "command.",
                        {"type": "refused", "text": f"Refused `{shown[:160]}`: {why}"})
        if name in EDIT_TOOLS:
            rel = _inside(inp.get("file_path", ""), root)
            if self.read_only:   # (second line of defence: the tools are not offered, but a model may still try)
                return Deny("That file can't be edited here (this assistant only reads).",
                            {"type": "refused", "text": f"Kept from changing {Path(inp.get('file_path', '')).name}"})
            for where, why in self.fixed:  # the person's own rules: told to say what it would change instead
                if rel is not None and (rel == where or (where.endswith("/") and rel.startswith(where))):
                    return Deny(f"{self.place(rel)} is fixed: only the person changes it, by hand. {why} Don't try "
                                "again; tell them what you'd change there and why.",
                                {"type": "refused", "text": f"Kept out of {self.place(rel)}: only you change that"})
            if rel is None or not self.editable(rel, conv.mode):
                return Deny(f"That file can't be edited here (only this {self.noun}'s editable files, in this mode).",
                            {"type": "refused", "text": f"Kept from changing {Path(inp.get('file_path', '')).name}"})
            category = self.classify(name, rel, inp)
            if self.before_edit:
                problem = await self.before_edit(conv, name, rel, inp, ctx)
                if problem:
                    return Deny(problem, {"type": "refused", "text": f"Held back a change to {self.place(rel)}"})
            preview = {"file": rel, "place": self.place(rel), "category": category,
                       **edit_preview(root, name, rel, inp, self.show_markdown if self.show_markdown and rel.endswith(".md") else self.show)}
            choice = self.setting(category, conv.mode)
            if choice == "never":
                label = self.category_label(category)
                return Deny(f"Not allowed: the setting for “{label}” is “never”.",
                            {"type": "refused", "text": f"Not allowed: {label} ({self.place(rel)})"})
            if choice == "do":
                return Allow({"type": "permission", "tool": name, **preview, "verdict": "auto"})
            if conv.unattended:
                label = self.category_label(category)
                return Hold(preview, f"Held for the person's review: their setting for “{label}” is “ask me first”. "
                                     "It isn't applied. Don't retry it or split it into smaller edits; mention it in "
                                     "your summary and carry on with whatever doesn't depend on it.")
            return Ask(preview)
        if name in self.allowed_tools:
            return Allow()
        return Deny(f"{name} isn't available here.")
