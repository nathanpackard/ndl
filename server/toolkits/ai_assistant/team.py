"""The assistant's team, defined by files in the context (the layout Claude Code uses), so it works with any model:

  CLAUDE.md, .claude/rules/*.md     standing rules
  .claude/agents/<name>.md          helpers it can hand a job to: a header (name, description, tools), then instructions
  .claude/skills/<name>/SKILL.md    know-how it reads when a job calls for it: a header, then instructions

With a Claude login the Agent SDK reads these itself; for other models the engine does (tools "Agent" and "Skill").
Also: how they connect, and what looks wrong with them, with no AI call.
"""

import re
from pathlib import Path

LIMIT = 30_000  # characters of one file given to a model


def _read(path, root):
    """A definition file's text, if it really is inside the context."""
    try:
        if not path.resolve().is_relative_to(Path(root).resolve()):
            return ""
        return path.read_text(encoding="utf-8", errors="replace")[:LIMIT]
    except OSError:
        return ""


def _header(text):
    """({key: value}, the rest) from a file that starts with a "---" header of "key: value" lines."""
    m = re.match(r"---\s*\n(.*?)\n---\s*\n?(.*)\Z", text, re.S)
    if not m:
        return {}, text.strip()
    pairs = (line.split(":", 1) for line in m.group(1).splitlines() if ":" in line and not line.startswith((" ", "#")))
    return {k.strip(): v.strip().strip("\"'") for k, v in pairs}, m.group(2).strip()


def _words(value):
    return [w.strip() for w in (value or "").strip("[]").split(",") if w.strip()]


def rules(root):
    """The standing rules, as one text ("" when there are none)."""
    root = Path(root)
    files = [root / "CLAUDE.md", *sorted((root / ".claude/rules").glob("*.md"))]
    return "\n\n".join(f"--- {f.relative_to(root)} ---\n{t}" for f in files if (t := _read(f, root).strip()))


def load(root):
    """{"agents": [...], "skills": [...]}, each {"name", "description", "file", "instructions", "tools", "skills"}."""
    root = Path(root)

    def one(path, fallback):
        head, body = _header(_read(path, root))
        return {"name": head.get("name") or fallback, "description": head.get("description", ""),
                "file": path.relative_to(root).as_posix(), "instructions": body,
                "tools": _words(head.get("tools")), "skills": _words(head.get("skills"))}

    agents = [one(f, f.stem) for f in sorted((root / ".claude/agents").glob("*.md"))]
    skills = [one(f, f.parent.name) for f in sorted((root / ".claude/skills").glob("*/SKILL.md"))]
    names = [s["name"] for s in skills]
    for a in agents:  # a skill named in an agent's instructions counts as one it uses
        a["skills"] += [n for n in names if n not in a["skills"] and re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", a["instructions"])]
    return {"agents": agents, "skills": skills}


# ---------------------------------------------------------------- the files a person can read and change

KINDS = ("rules", "agent", "skill")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,60}")


def _path(root, kind, name):
    """Where a piece of guidance lives. ValueError for a name that isn't one, or a place outside the context."""
    root = Path(root).resolve()
    if kind not in KINDS or not NAME.fullmatch(name or ""):
        raise ValueError("A name is letters, numbers, - and _.")
    if kind == "rules":
        path = root / "CLAUDE.md" if name == "CLAUDE" else root / ".claude/rules" / f"{name}.md"
    elif kind == "agent":
        path = root / ".claude/agents" / f"{name}.md"
    else:
        path = root / ".claude/skills" / name / "SKILL.md"
    if not path.resolve().is_relative_to(root):  # (a link pointing elsewhere)
        raise ValueError("That file isn't inside this folder.")
    return path


def guidance(root):
    """Every rules, helper and skill file of the context: [{"kind", "name", "file", "text"}]."""
    root = Path(root)
    found = [("rules", "CLAUDE", root / "CLAUDE.md"),
             *[("rules", f.stem, f) for f in sorted((root / ".claude/rules").glob("*.md"))],
             *[("agent", f.stem, f) for f in sorted((root / ".claude/agents").glob("*.md"))],
             *[("skill", f.parent.name, f) for f in sorted((root / ".claude/skills").glob("*/SKILL.md"))]]
    return [{"kind": kind, "name": name, "file": f.relative_to(root).as_posix(), "text": t}
            for kind, name, f in found if NAME.fullmatch(name) and (t := _read(f, root))]


def save(root, kind, name, text):
    """Write one of them (empty text removes it)."""
    path = _path(root, kind, name)
    if len(text) > LIMIT:
        raise ValueError(f"That's longer than the {LIMIT:,} characters a model is given.")
    if not text.strip():
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + "\n", encoding="utf-8")


def learn(root, lesson):
    """Add what the person chose to keep from a conversation to the standing rules (.claude/rules/learned.md)."""
    if not lesson.strip():
        raise ValueError("There's nothing to keep.")
    path = _path(root, "rules", "learned")
    before = _read(path, root).rstrip() or "# Learned from conversations"
    save(root, "rules", "learned", f"{before}\n\n{lesson.strip()}")


def introduce(team):
    """What a model is told about its team ("" when there is none)."""
    out = []
    for key, title, how in (("agents", "Helpers you can hand a job to", "with the Agent tool"),
                            ("skills", "Know-how to read before a job it covers", "with the Skill tool")):
        if team[key]:
            out.append(f"{title} ({how}):\n" + "\n".join(f"- {x['name']}: {x['description']}" for x in team[key]))
    return "\n\n".join(out)


def tools(team):
    """The tool definitions for a model: Agent and Skill, when there is something to call."""
    out = []
    if team["agents"]:
        out.append({"name": "Agent", "description": "Hand a job to one of your helpers; it answers with what it found or did.",
                    "input_schema": {"type": "object", "properties": {
                        "subagent_type": {"type": "string", "enum": [a["name"] for a in team["agents"]]},
                        "description": {"type": "string"}, "prompt": {"type": "string"}},
                        "required": ["subagent_type", "prompt"]}})
    if team["skills"]:
        out.append({"name": "Skill", "description": "Read one of your skills' instructions.",
                    "input_schema": {"type": "object", "properties": {
                        "skill": {"type": "string", "enum": [s["name"] for s in team["skills"]]}},
                        "required": ["skill"]}})
    return out


def graph(team, assistant="Assistant"):
    """{"nodes": [{"id", "name", "kind", "layer", "used"}], "edges": [[from, to]]}: the assistant, its helpers and their
    skills, in columns (`layer`: the assistant, helpers, then skills). A skill a helper names that doesn't exist gets a node
    of kind "missing" so the broken link can be seen. `used` is how many point at it."""
    nodes = {"assistant": {"id": "assistant", "name": assistant, "kind": "assistant", "layer": 0, "used": 0}}
    for kind, key, layer in (("agent", "agents", 1), ("skill", "skills", 2)):
        for x in team[key]:
            nodes[f"{kind}:{x['name']}"] = {"id": f"{kind}:{x['name']}", "name": x["name"], "kind": kind, "layer": layer, "used": 0}
    edges = []

    def link(src, tid, name=None):
        if tid not in nodes:
            nodes[tid] = {"id": tid, "name": name or tid.split(":", 1)[1], "kind": "missing", "layer": 2, "used": 0}
        nodes[tid]["used"] += 1
        edges.append([src, tid])

    for a in team["agents"]:
        link("assistant", f"agent:{a['name']}")
    used = {s for a in team["agents"] for s in a["skills"]}
    for a in team["agents"]:
        for s in a["skills"]:
            link(f"agent:{a['name']}", f"skill:{s}")
    for s in team["skills"]:
        if s["name"] not in used:
            link("assistant", f"skill:{s['name']}")
    return {"nodes": list(nodes.values()), "edges": edges}


def health(team):
    """What looks wrong: [{"subject", "level": "problem" | "tip", "message", "advice", "fix"}]. `advice` says what to do;
    `fix` is a request the person can hand to the assistant to do it."""
    out = []
    skills = {s["name"] for s in team["skills"]}

    def note(subject, level, message, advice="", fix=""):
        out.append({"subject": subject, "level": level, "message": message, "advice": advice, "fix": fix})

    for kind, key in (("agent", "agents"), ("skill", "skills")):
        names = [x["name"] for x in team[key]]
        for x in team[key]:
            subject, who = f"{kind}:{x['name']}", f"the {kind} {x['name']}"
            if not x["description"]:
                note(subject, "problem", "It has no description, so nothing says when to use it.",
                     "Say in a sentence what it is for and when to use it.",
                     f"Write a description for {who} (its file is {x['file']}): one sentence on what it is for and when to use it.")
            if not x["instructions"]:
                note(subject, "problem", "It has no instructions.", "Write what it should do, step by step.",
                     f"Write the instructions for {who} (its file is {x['file']}); ask me what it should do if you need to.")
            if names.count(x["name"]) > 1:
                note(subject, "problem", "Two files use this name.", "Give one of them another name.",
                     f"Two {kind} files are called {x['name']}; rename one of them so each name is used once.")
    for a in team["agents"]:
        subject, who = f"agent:{a['name']}", f"the helper {a['name']}"
        for s in a["skills"]:
            if s not in skills:
                note(subject, "problem", f"It uses a skill that doesn't exist: {s}.",
                     f"Write the {s} skill, or take it off this helper.",
                     f"{who} uses a skill called {s}, but there is none. Either write that skill or take it off the helper, "
                     "whichever fits what the helper is for.")
        if not a["tools"]:
            note(subject, "tip", "No tools are listed, so it can use every tool.", "List only the tools it needs.",
                 f"List the tools {who} needs in its header (its file is {a['file']}), and no more.")
    return out


# ---------------------------------------------------------------- a skill from outside, and a helper's settings

SKILL_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
TOOLS = ("Read", "Glob", "Grep", "Edit", "Write", "WebSearch", "WebFetch")  # what a helper may be limited to


def import_skill(root, text, overwrite=False, dry=False):
    """Check a pasted SKILL.md and, unless `dry`, save it as .claude/skills/<name>/SKILL.md. The standard rules: a header
    with a `name` (lowercase letters, digits and hyphens, up to 64) and a `description` (up to 1024 characters), then the
    instructions. Returns {"ok", "error", "name", "description", "lines", "exists"}."""
    text = (text or "").replace("\r\n", "\n").strip()
    result = {"ok": False, "error": "", "name": "", "description": "", "lines": 0, "exists": False}
    if not text or len(text) > LIMIT:
        return {**result, "error": "Paste the skill's SKILL.md (it's empty or too long)."}
    if not text.startswith("---"):
        return {**result, "error": "A skill starts with a header between two --- lines, holding its name and description."}
    head, body = _header(text + "\n")
    name, description = head.get("name", ""), head.get("description", "")
    result.update(name=name, description=description[:1024], lines=body.count("\n") + 1 if body else 0)
    if not SKILL_NAME.fullmatch(name):
        return {**result, "error": "The header needs a name in lowercase letters, digits and hyphens (up to 64), like check-terms."}
    if not description:
        return {**result, "error": "The header needs a description: what the skill does and when to use it."}
    if len(description) > 1024:
        return {**result, "error": "The description is longer than 1024 characters; shorten it."}
    if not body:
        return {**result, "error": "The skill has no instructions after its header."}
    path = _path(root, "skill", name)
    result["exists"] = path.exists()
    if path.exists() and not overwrite:
        return {**result, "error": f"A skill called {name} already exists."}
    if not dry:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")
    return {**result, "ok": True}


def _field(head, key):
    """Where `key:` and its continued lines are among a header's lines: (first, end), or None."""
    for i, line in enumerate(head):
        if line.startswith(key + ":"):
            j = i + 1
            while j < len(head) and head[j].strip() and (head[j][:1] in (" ", "\t") or head[j].startswith("- ")):
                j += 1
            return i, j
    return None


def set_helper(root, name, description, tools, skills):
    """A helper's settings from a form, never its raw header: `description` (a sentence), `tools` (which of TOOLS it may
    use; None for every tool) and `skills` (which of the context's it uses). Every other line of the file is kept."""
    path = _path(root, "agent", name)
    if not path.is_file():
        raise ValueError("That helper isn't there any more.")
    description = " ".join((description or "").split())
    if len(description) < 10:
        raise ValueError("Say in a sentence what this helper is for and when to use it: the assistant picks helpers by this.")
    if tools is not None:
        if bad := [t for t in tools if t not in TOOLS]:
            raise ValueError(f"Unknown tool: {', '.join(bad)}.")
        if not tools:
            raise ValueError("Choose at least one tool (a helper with none listed could use every tool).")
    known = {x["name"] for x in load(root)["skills"]}
    if bad := [s for s in skills if s not in known]:
        raise ValueError(f"There is no skill called {', '.join(bad)}.")
    lines = path.read_text(encoding="utf-8").split("\n")
    end = next((i for i, l in enumerate(lines[1:], 1) if l.strip() == "---"), None) if lines[0].strip() == "---" else None
    if end is None:
        raise ValueError("This helper's settings couldn't be read: its file has no header.")
    out = lines[1:end]
    span = _field(out, "tools")
    same = out[span[0]].split(":", 1)[1].strip() if span else ""
    keep = [t.strip() for t in re.split(r",(?![^(]*\))", same) if t.strip() and t.strip() not in TOOLS]  # connections and the like
    if tools is None and keep:
        raise ValueError(f"This helper lists {', '.join(keep)} with its tools; giving it every tool would lose that.")
    for key, value in (("description", description), ("tools", ", ".join([t for t in TOOLS if t in (tools or [])] + keep)),
                       ("skills", ", ".join(skills))):
        span = _field(out, key)
        new = [f"{key}: {value}"] if value else []
        if span:
            out[span[0]:span[1]] = new
        elif new:  # after the fields before it (name, description, tools)
            before = [sp[1] for k in ("name", "description", "tools") if (sp := _field(out, k))]
            at = max(before) if before else len(out)
            out[at:at] = new
    path.write_text("\n".join([lines[0], *out, *lines[end:]]), encoding="utf-8")
