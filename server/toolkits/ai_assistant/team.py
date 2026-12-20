"""The assistant's team, defined by files in the context (the layout Claude Code uses), so it works with any model:

  CLAUDE.md, .claude/rules/*.md     standing rules
  .claude/agents/<name>.md          helpers it can hand a job to: a header (name, description, tools), then instructions
  .claude/skills/<name>/SKILL.md    know-how it reads when a job calls for it: a header, then instructions

With a Claude login the Agent SDK reads these itself; for other models the engine does (tools "Agent" and "Skill").
Also: how they connect, and what looks wrong with them, with no AI call.
"""

import json
import re
from pathlib import Path

LIMIT = 30_000  # characters of one file given to a model
# The header fields of a helper file that Claude Code itself reads; any other does nothing (Health says so).
AGENT_FIELDS = {"formerly", "name", "description", "tools", "disallowedTools", "model", "permissionMode", "mcpServers", "hooks", "maxTurns",
                "autoCompactWindow", "skills", "initialPrompt", "memory", "effort", "background", "color", "isolation", "omitClaudeMd"}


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


IMPORT = re.compile(r"(?<![\w@/])@((?:\.{1,2}/)?[\w][\w./-]*\.(?:md|txt))")  # Claude Code's `@path/to/file.md`
IMPORT_DEPTH, IMPORT_TOTAL = 4, 60_000


def _with_imports(text, base, root, depth=0, seen=(), budget=None):
    """`text` with each `@file.md` it names (a file inside the context, relative to the file naming it) written out in place, as
    Claude Code does, to a few levels. A name that isn't such a file, a cycle, and what is past the size cap stay as written."""
    budget = [IMPORT_TOTAL] if budget is None else budget

    def fetch(m):
        path = (base / m.group(1)).resolve()
        if depth >= IMPORT_DEPTH or path in seen or not path.is_file() or budget[0] <= 0:
            return m.group(0)
        body = _read(path, root).strip()
        if not body:
            return m.group(0)
        budget[0] -= len(body)
        inner = _with_imports(body, path.parent, root, depth + 1, (*seen, path), budget)
        return f"{m.group(0)}\n--- imported from {path.relative_to(Path(root).resolve()).as_posix()} ---\n{inner}\n---"

    return IMPORT.sub(fetch, text)


def rules(root):
    """The standing rules, as one text ("" when there are none), with the files they import (`@file.md`) written out."""
    root = Path(root)
    files = [root / "CLAUDE.md", *sorted((root / ".claude/rules").glob("*.md"))]
    budget = [IMPORT_TOTAL]
    return "\n\n".join(f"--- {f.relative_to(root)} ---\n{_with_imports(t, f.parent, root, 0, (f.resolve(),), budget)}"
                        for f in files if (t := _read(f, root).strip()))


def load(root, shipped=None):
    """{"agents": [...], "skills": [...]}, each {"name", "description", "file", "instructions", "tools", "skills", "model"}.
    `shipped` is the app's own team (its folder, read only): what a new project starts with. The context's own file of the same name wins."""
    mine = _load(Path(root))
    if not shipped or not Path(shipped).is_dir():
        return mine
    theirs = _load(Path(shipped))
    out = {}
    for kind in ("agents", "skills"):
        have = {x["name"] for x in mine[kind]}
        out[kind] = mine[kind] + [{**x, "shipped": True} for x in theirs[kind] if x["name"] not in have]
    return out


def _load(root):

    def one(path, fallback):
        head, body = _header(_read(path, root))
        return {"name": head.get("name") or fallback, "description": head.get("description", ""),
                "file": path.relative_to(root).as_posix(), "instructions": body,
                "tools": _words(head.get("tools")), "skills": _words(head.get("skills")), "model": head.get("model", ""),
                "extra": sorted(k for k in head if k not in AGENT_FIELDS) if path.parent.name == "agents" else []}

    agents = [one(f, f.stem) for f in sorted((root / ".claude/agents").glob("*.md"))]
    for a in agents:  # the outside connections (MCP servers) it has: named under mcpServers, or by its mcp__<server>__ tools
        text = _read(root / a["file"], root)
        a["mcp"] = sorted({*mcp_named(text), *(m.group(1) for t in a["tools"] if (m := re.match(r"mcp__([\w.-]+?)__", t)))})
    skills = [one(f, f.parent.name) for f in sorted((root / ".claude/skills").glob("*/SKILL.md"))]
    names = [s["name"] for s in skills]
    for a in agents:  # a skill named in an agent's instructions counts as one it uses
        a["skills"] += [n for n in names if n not in a["skills"] and re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", a["instructions"])]
    return {"agents": agents, "skills": skills}


def _list_words(value):
    """"a, b", "[a, b]" or a "- a - b" list as ["a", "b"]."""
    return [t.strip(" []") for t in re.split(r",|(?:^|\s)-\s", value or "") if t.strip(" []")]


def mcp_named(text):
    """The connection (MCP server) names a helper's header lists under `mcpServers:` (a list of names, or a map of
    name: definition). Names only."""
    lines = text.replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return []
    end = next((i for i, l in enumerate(lines[1:], 1) if l.strip() == "---"), len(lines))
    head = lines[1:end]
    for i, line in enumerate(head):
        if line.startswith("mcpServers:"):
            same = line.split(":", 1)[1].strip()
            if same:
                return _list_words(same)
            block = []
            for l in head[i + 1:]:
                if l.strip() and not (l[:1] in (" ", "\t") or l.startswith("- ")):
                    break
                if l.strip():
                    block.append(l)
            if not block:
                return []
            indent = min(len(l) - len(l.lstrip()) for l in block)
            names = []
            for l in block:
                if len(l) - len(l.lstrip()) == indent:
                    item = l.strip().removeprefix("- ").strip()
                    names.append(item.split(":", 1)[0].strip() if ":" in item else item)
            return [n for n in names if n]
    return []


def servers(root):
    """The context's connections (MCP servers), from its standard `.mcp.json`: [{"name", "kind"}]. Names and the kind
    (stdio, http, sse) only: commands, addresses, headers and keys are never read out."""
    try:
        found = json.loads((Path(root) / ".mcp.json").read_text(encoding="utf-8")).get("mcpServers", {})
    except (OSError, ValueError, AttributeError):
        return []
    return [{"name": n, "kind": (d.get("type") or ("http" if "url" in d else "stdio")) if isinstance(d, dict) else "stdio"}
            for n, d in sorted(found.items())]


def connections(team, root):
    """Every connection, with the helpers that have it: [{"name", "kind", "configured", "used_by"}]. A helper may name one
    the context doesn't set up (`configured` False); that is shown, and Health says so."""
    configured = {s["name"]: s["kind"] for s in servers(root)}
    named = sorted(set(configured) | {n for a in team["agents"] for n in a["mcp"]})
    return [{"name": n, "kind": configured.get(n, "not set up"), "configured": n in configured,
             "used_by": [a["name"] for a in team["agents"] if n in a["mcp"]]} for n in named]


def usage(records):
    """{helper: (times asked, when last)} from the conversation records: a helper is asked when a turn says "asking <name>: …"."""
    out = {}
    for rec in records:
        for turn in rec.get("turns", []):
            for e in turn.get("events", []):
                if e.get("type") == "tool" and str(e.get("text", "")).startswith("asking "):
                    name = e["text"][7:].split(":")[0].strip()
                    n, last = out.get(name, (0, 0))
                    out[name] = (n + 1, max(last, turn.get("time") or 0))
    return out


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


WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit", "Bash"}


def health(team, configured=None):
    """What looks wrong: [{"subject", "level": "problem" | "tip", "message", "advice", "fix"}]. `advice` says what to do;
    `fix` is a request the person can hand to the assistant to do it. `configured`: the names of the context's connections
    (when given, a helper that names another is reported)."""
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
        if a["extra"]:
            note(subject, "problem", f"Its header has {'a field' if len(a['extra']) == 1 else 'fields'} nothing reads: {', '.join(a['extra'])}.",
                 "Take them out, or say it in the instructions.",
                 f"Remove {', '.join(a['extra'])} from the header of {who} (its file is {a['file']}); nothing reads them. "
                 "If they carry something that matters, say it in the instructions instead.")
        writes = sorted(WRITE_TOOLS & set(a["tools"]))
        if writes and re.search(r"read[- ]only", a["description"], re.I):
            note(subject, "problem", f"It is described as read-only but can change things ({', '.join(writes)}).",
                 "Take those tools off, or change the description.",
                 f"{who} says it is read-only but lists {', '.join(writes)} among its tools (its file is {a['file']}). "
                 "Take those tools off unless it really needs them, and make the description say what is true.")
        if a["description"] and len(a["description"]) < 20:
            note(subject, "tip", "Its description is very short.", "Say what it is for and when to use it: the assistant picks helpers by this.",
                 f"Write a fuller description for {who} (its file is {a['file']}).")
        if len(a["instructions"]) > 12_000:
            note(subject, "tip", "Its instructions are very long.", "Long instructions are followed less closely; move detail into a skill.",
                 f"Shorten the instructions of {who} (its file is {a['file']}): keep what matters and move detail into a skill.")
        if configured is not None:
            for server in a.get("mcp", []):
                if server not in configured:
                    note(subject, "problem", f"It uses the connection “{server}”, which this context doesn't set up.",
                         "Take it off this helper, or set the connection up.",
                         f"{who} names the connection {server}, but there is none in this context's .mcp.json. Take it off the helper "
                         "unless it should be set up.")
    used = {s for a in team["agents"] for s in a["skills"]}
    for sk in team["skills"]:
        subject, who = f"skill:{sk['name']}", f"the skill {sk['name']}"
        folder = Path(sk["file"]).parent.name
        if folder != sk["name"]:
            note(subject, "problem", f"It is in the folder “{folder}” but named “{sk['name']}”.", "Make the two the same.",
                 f"The skill in the folder {folder} is named {sk['name']}; make the folder name and the skill's name the same.")
        if sk["name"] not in used:
            note(subject, "tip", "No helper uses it.", "Name it in a helper's header, or remove it if it isn't needed.",
                 f"No helper uses {who}: add it to the helper it belongs with, or remove it if it isn't needed.")
        if sk["description"] and len(sk["description"]) < 20:
            note(subject, "tip", "Its description is very short.", "Say what the skill does and when to use it.",
                 f"Write a fuller description for {who} (its file is {sk['file']}).")
        if len(sk["instructions"]) > 12_000:
            note(subject, "tip", "It is very long.", "Split it into smaller skills.",
                 f"Split {who} (its file is {sk['file']}) into smaller skills that each do one thing.")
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


def formerly(root, name):
    """The names a helper had before (kept in its header, so what it was asked under them still counts)."""
    path = _path(root, "agent", name)
    head = path.read_text(encoding="utf-8").split("\n---", 1)[0] if path.is_file() else ""
    line = next((l for l in head.split("\n") if l.startswith("formerly:")), "")
    return [n.strip() for n in line.split(":", 1)[-1].split(",") if n.strip()]


def rename_helper(root, old, new):
    """Give a helper another name: its file and its header's `name:`, everything else kept."""
    source, target = _path(root, "agent", old), _path(root, "agent", new)
    if not source.is_file():
        raise ValueError("That helper isn't there any more.")
    if target.exists() and not target.samefile(source):
        raise ValueError(f"There's already a helper called {new}.")
    lines = source.read_text(encoding="utf-8").split("\n")
    end = next((i for i, l in enumerate(lines[1:], 1) if l.strip() == "---"), None) if lines[0].strip() == "---" else None
    if end is None:
        raise ValueError("This helper's settings couldn't be read: its file has no header.")
    was = [n for n in [*formerly(root, old), old] if n != new]
    head = [l for l in lines[1:end] if not l.startswith(("name:", "formerly:"))]
    source.write_text("\n".join([lines[0], f"name: {new}", *head, f"formerly: {', '.join(was)}", *lines[end:]]), encoding="utf-8")
    source.rename(target)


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


def _header_lines(path):
    lines = path.read_text(encoding="utf-8").split("\n")
    end = next((i for i, l in enumerate(lines[1:], 1) if l.strip() == "---"), None) if lines[0].strip() == "---" else None
    if end is None:
        raise ValueError("This helper's settings couldn't be read: its file has no header.")
    return lines, end


def set_connection(root, name, server, give):
    """Give a helper a connection (a server the context sets up) or take it away, the standard way: the server's name in the
    helper's `mcpServers` list and, if the helper lists its tools, `mcp__<server>__*` there too (taking it away removes both).
    Everything else in the file is left as it is."""
    if not re.fullmatch(r"[\w.-]+", server or ""):
        raise ValueError("Unknown connection.")
    path = _path(root, "agent", name)
    if not path.is_file():
        raise ValueError("That helper isn't there any more.")
    if give and server not in {s["name"] for s in servers(root)}:
        raise ValueError(f"The {server} connection isn't set up here, so it can't be given to a helper.")
    lines, end = _header_lines(path)
    head, rest = lines[1:end], lines[end:]
    names = mcp_named(path.read_text(encoding="utf-8"))
    span = _field(head, "mcpServers")
    if span and any(":" in l for l in head[span[0] + 1:span[1]]):
        raise ValueError("This helper sets up its own connections inside its file. Ask the assistant to change them.")
    prefix = f"mcp__{server}__"
    tspan = _field(head, "tools")
    if tspan:
        same = head[tspan[0]].split(":", 1)[1].strip()
        raw = [t.strip() for t in re.split(r",(?![^(]*\))", same)] if same else _list_words(" ".join(head[tspan[0] + 1:tspan[1]]))
        tools = [t for t in raw if t]
    else:
        tools = []
    if give:
        names = names if server in names else names + [server]
        if tools and not any(t.startswith(prefix) for t in tools):
            tools.append(prefix + "*")
    else:
        names = [n for n in names if n != server]
        kept = [t for t in tools if not t.startswith(prefix)]
        if tools and not kept:  # an empty list would mean every tool: never widen a helper by taking something away
            raise ValueError("This connection gives the helper its only tools: taking it away would leave it able to use every "
                             "tool. Give it the tools it needs first.")
        tools = kept
    out = list(head)
    if tools:  # (no tools listed: left so, the helper has every tool, its connections included)
        sp = _field(out, "tools")
        out[sp[0]:sp[1]] = [f"tools: {', '.join(tools)}"]
    sp = _field(out, "mcpServers")
    new = ["mcpServers:"] + [f"  - {n}" for n in names] if names else []
    if sp:
        out[sp[0]:sp[1]] = new
    else:
        out += new
    path.write_text("\n".join([lines[0], *out, *rest]), encoding="utf-8")
