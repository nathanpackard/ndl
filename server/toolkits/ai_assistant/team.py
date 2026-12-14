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
    """{"nodes": [{"id", "name", "kind"}], "edges": [[from, to]]}: the assistant, its helpers and their skills."""
    nodes = [{"id": "assistant", "name": assistant, "kind": "assistant"}]
    nodes += [{"id": f"{kind}:{x['name']}", "name": x["name"], "kind": kind}
              for kind, key in (("agent", "agents"), ("skill", "skills")) for x in team[key]]
    known = {n["id"] for n in nodes}
    edges = [["assistant", f"agent:{a['name']}"] for a in team["agents"]]
    used = {s for a in team["agents"] for s in a["skills"]}
    edges += [[f"agent:{a['name']}", f"skill:{s}"] for a in team["agents"] for s in a["skills"] if f"skill:{s}" in known]
    edges += [["assistant", f"skill:{s['name']}"] for s in team["skills"] if s["name"] not in used]
    return {"nodes": nodes, "edges": edges}


def health(team):
    """What looks wrong: [{"subject", "level": "problem" | "tip", "message"}]."""
    out = []
    skills = {s["name"] for s in team["skills"]}

    def note(subject, level, message):
        out.append({"subject": subject, "level": level, "message": message})

    for kind, key in (("agent", "agents"), ("skill", "skills")):
        names = [x["name"] for x in team[key]]
        for x in team[key]:
            subject = f"{kind}:{x['name']}"
            if not x["description"]:
                note(subject, "problem", "It has no description, so nothing says when to use it.")
            if not x["instructions"]:
                note(subject, "problem", "It has no instructions.")
            if names.count(x["name"]) > 1:
                note(subject, "problem", "Two files use this name.")
    for a in team["agents"]:
        for s in a["skills"]:
            if s not in skills:
                note(f"agent:{a['name']}", "problem", f"It uses a skill that doesn't exist: {s}.")
        if not a["tools"]:
            note(f"agent:{a['name']}", "tip", "No tools are listed, so it can use every tool.")
    return out
