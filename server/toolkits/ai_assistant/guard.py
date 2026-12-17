"""A guard on what an assistant writes into files: never a secret. Standard library only.

    kind = secret_in(edit_text("Edit", inp))     # "" or what it looks like ("an Anthropic key", "a private key", …)

The engine refuses an edit whose new text matches (`Assistant(guard_secrets=True)`, the default; `secret_patterns=`
adds the app's own), tells the person what kind of thing it was (never the secret itself) and tells the model.
"""

from urllib.parse import urlsplit
import ipaddress
import re

PATTERNS = [
    ("an Anthropic key", r"sk-ant-[A-Za-z0-9_-]{20,}"),
    ("an OpenAI-style key", r"sk-[A-Za-z0-9]{32,}"),
    ("a Google API key", r"AIza[0-9A-Za-z_-]{30,}"),
    ("an AWS access key", r"AKIA[0-9A-Z]{16}"),
    ("a GitHub token", r"gh[pousr]_[A-Za-z0-9]{30,}"),
    ("a private key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("a password or token written in", r"(?i)\b(?:password|passwd|secret|api[_-]?key|token)\b\s*[:=]\s*[\"'][^\"'\s]{8,}[\"']"),
]
COMPILED = [(kind, re.compile(pattern)) for kind, pattern in PATTERNS]


def edit_text(tool, inp):
    """The new text an edit would write (Write's content, Edit's new_string, each of MultiEdit's)."""
    inp = inp or {}
    if tool == "Write":
        return inp.get("content") or ""
    if tool == "MultiEdit":
        return "\n".join(e.get("new_string") or "" for e in inp.get("edits") or [])
    return inp.get("new_string") or ""


def secret_in(text, extra=()):
    """What kind of secret `text` looks like ("" if none). `extra` is [(kind, regex)] from the app."""
    for kind, pattern in [*COMPILED, *((k, re.compile(p) if isinstance(p, str) else p) for k, p in extra)]:
        if pattern.search(text or ""):
            return kind
    return ""


def public_address(url):
    """Is this a web address out on the internet, not this computer or its local network? (A name that only
    resolves to a private address isn't caught: that takes the sandbox.)"""
    parts = urlsplit(url if "://" in url else f"https://{url}")
    host = (parts.hostname or "").rstrip(".")
    if parts.scheme not in ("http", "https") or not host:
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        pass
    if re.fullmatch(r"[0-9.]+|0x[0-9a-f.x]+", host):   # other spellings of an address (127.1, 0x7f000001)
        return False
    return "." in host and not host.endswith((".local", ".localhost", ".internal", ".lan", ".home.arpa"))

SETTINGS_FILES = (".claude/settings.json", ".claude/settings.local.json", ".mcp.json")
TEAM_FILES = (".claude/agents/", ".claude/skills/", ".claude/commands/")
_POWER_LINE = r"""(?im)^\s*["']?(hooks|mcpServers|permissionMode|allowed-tools)["']?\s*:"""


def powers(text):
    """What in a helper's, skill's or command's file would let it run things or skip the checks, or ""."""
    head = text.split("\n---", 1)[0] if text.lstrip().startswith("---") else ""
    found = re.search(_POWER_LINE, head)
    return f"“{found.group(1)}”" if found else "a command that runs by itself (!`…`)" if "!`" in text else ""


def refusal(tool, inp, rel, edit_tools):
    """Why a tool call is refused whatever anyone's settings say, or "": giving itself the power to run commands,
    searching outside the folder by pattern, and reading web addresses on this computer or its local network.
    `rel` is the edited file inside the folder."""
    if tool == "WebFetch":
        return "" if public_address(str(inp.get("url", ""))) else (
            "Refused: only public web addresses can be read, not this computer or its local network.")
    if tool == "Glob":
        pattern = str(inp.get("pattern", ""))
        if pattern.startswith(("/", "~")) or ".." in pattern.split("/"):
            return "Refused: search patterns stay inside this folder."
    if tool not in edit_tools:
        return ""
    rel = rel.lower()
    if rel in SETTINGS_FILES or rel == ".git" or rel.startswith(".git/"):
        return "Refused: that file can make the computer run commands. Only a person changes it, by hand."
    if rel.startswith(TEAM_FILES):
        edits = inp.get("edits") or [inp]
        new = "\n".join(str(e.get("new_string") or e.get("content") or e.get("new_source") or "") for e in edits)
        if powers(new) or re.search(_POWER_LINE, new):
            return "Refused: helpers and skills can't be given commands, connections or their own permissions."
    return ""
