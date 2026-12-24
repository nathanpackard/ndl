"""Which shell commands an assistant may run: read-only git, and exactly the commands the app declares.

A command line is parsed (quotes, ; && || and |), not matched as a whole: each command in it must be
read-only git (status, diff, log, show, grep, ls-files, blame; never an option that writes a file,
reads outside the repository or runs a program) or exactly one of the declared commands, and a pipe
may only feed a filter (head, tail, wc, sort, uniq, grep). Expansion ($, backticks), redirection
(apart from 2>/dev/null and 2>&1), backgrounding, subshells and line breaks are refused.
"""

import os
import re

GIT_READS = {"status", "diff", "log", "show", "grep", "ls-files", "blame"}
GIT_NEVER = ("--output", "--no-index", "--open-files-in-pager", "--ext-diff")  # write, read outside, run
FILTERS = {"head", "tail", "wc", "sort", "uniq", "grep"}


def shell_words(cmd):
    """A command line as [pipeline [command [word]]] split on ; && || and |, honoring quotes; or a
    reason it can't be run here (anything that expands, redirects, backgrounds or runs a subshell).
    Only stderr may be redirected, and only to 2>/dev/null or 2>&1."""
    pipelines, pipe, words, word, quoted = [], [], [], "", False
    i, n = 0, len(cmd)

    def end_word():
        nonlocal word, quoted
        if word or quoted:
            words.append(word)
        word, quoted = "", False

    def end_command():
        end_word()
        if not words:
            return False
        pipe.append(words[:])
        words.clear()
        return True

    while i < n:
        c = cmd[i]
        if c == "'":
            j = cmd.find("'", i + 1)
            if j < 0:
                return "an unclosed quote"
            word, quoted, i = word + cmd[i + 1:j], True, j + 1
            continue
        if c == '"':
            i, quoted = i + 1, True
            while i < n and cmd[i] != '"':
                if cmd[i] in "$`":
                    return "it expands $ or ` (use single quotes)"
                if cmd[i] == "\\" and i + 1 < n:
                    i += 1
                word, i = word + cmd[i], i + 1
            if i >= n:
                return "an unclosed quote"
            i += 1
            continue
        if c == "\\":
            if i + 1 >= n or cmd[i + 1] == "\n":
                return "a line break"
            word, i = word + cmd[i + 1], i + 2
            continue
        if c in " \t":
            end_word()
            i += 1
            continue
        if c == ">" and word == "2" and not quoted:
            m = re.match(r">(/dev/null|&1)(?=[\s;&|]|$)", cmd[i:])
            if not m:
                return "it redirects output"
            word, i = "", i + len(m.group(0))
            continue
        if c in ";&|":
            op = cmd[i:i + 2] if cmd[i:i + 2] in ("&&", "||") else c
            if op == "&":
                return "it runs something in the background"
            if not end_command():
                return "an empty command"
            if op != "|":
                pipelines.append(pipe[:])
                pipe.clear()
            i += len(op)
            continue
        if c in "\n\r":
            return "a line break (one line only; join commands with ; or &&)"
        if c in "$`()<>":
            return f"it uses {c!r} (expansion, redirection or a subshell)"
        word, i = word + c, i + 1
    if not end_command():
        return "an empty command" if pipe or pipelines else "no command"
    pipelines.append(pipe)
    return pipelines


def git_never(word):
    """A git option that writes a file, reads outside the repository or runs a program (git takes
    any unambiguous start of a long option, and -O in a cluster of short ones)."""
    name = word.split("=", 1)[0]
    if name.startswith("--"):
        return len(name) > 2 and any(full.startswith(name) for full in GIT_NEVER)
    return name.startswith("-") and "O" in name


# A refused command, and the way that works instead, so a lighter model stops guessing variants (one tried curl, ls,
# rm, git commit, a heredoc and a scratch script in turn). An app can add or replace entries (`extra`, first match wins).
COMMAND_HINTS = [
    (("cd", "pushd", "popd"), "Every command already runs in the app's folder, your working directory: leave out cd and "
                              "use paths relative to it."),
    (("ls", "find", "tree", "du"), "To list files, use the Glob tool."),
    (("cat", "head", "tail", "less", "more", "sed", "awk", "nl"), "To read a file, use the Read tool (offset and "
                                                                    "limit read a part)."),
    (("grep", "rg", "ag"), "To search the files, use the Grep tool."),
    (("rm", "mv", "cp", "mkdir", "touch", "chmod", "ln"), "You can't delete, move or copy files: change them with Edit "
                                                          "or Write, and tell the person if a file should go."),
    (("curl", "wget", "nc", "ssh", "http"), "There's no network from here: tell the person what to look at instead."),
    (("python", "node", "bash", "sh", "npx", "npm", "pytest", "uv", "pip"),
     "Scripts don't run here, only the commands the app declares."),
]
GIT_WRITES = ("add", "commit", "push", "stash", "reset", "checkout")


def command_hint(cmd, why="", extra=(), saves="the app saves changes itself."):
    """The allowed way to do what a refused command was for, as a sentence with a trailing space ("" when there's no
    better way to name). `extra` is [(names, hint)] from the app, tried before the standard ones; `saves` says who
    saves a change (git writes are never the assistant's)."""
    if "expands" in why or "'<'" in why or "redirect" in why:
        return "Write it without $, backticks, redirections or heredocs. "
    words = cmd.strip().split()
    refused = re.match(r"(\S+) isn't one of the commands", why or "")  # the one refused, not the line's first
    if refused:
        words = [refused.group(1)]
    elif re.match(rf"git ({'|'.join(GIT_WRITES)})\b", why or "") or (
            len(words) > 1 and words[0] == "git" and words[1] in GIT_WRITES):
        return f"Don't commit or move branches: {saves} "
    first = os.path.basename(words[0]) if words else ""
    for names, hint in [*extra, *COMMAND_HINTS]:
        if any(first == n or (first.startswith(n) and first[len(n):].replace(".", "").isdigit()) for n in names):
            return hint + " "
    return ""


def command_refusal(cmd, allowed):
    """None if this command line may run, else why not. Each command in it must be read-only git, or
    exactly one of the app's own declared commands (allowed, as argument lists); a pipe may only feed a filter."""
    parsed = shell_words(cmd)
    if isinstance(parsed, str):
        return parsed
    allowed = {tuple(a) for a in allowed}
    for pipe in parsed:
        first, *rest = pipe
        if tuple(first) in allowed:
            pass
        elif first[0] == "git" and len(first) > 1 and first[1] in GIT_READS:
            bad = next((w for w in first[2:] if git_never(w)), None)
            if bad:
                return f"git {bad} isn't read-only here"
        elif first[0] == "git":
            return f"git {first[1] if len(first) > 1 else ''} isn't read-only".replace("  ", " ")
        else:
            return f"{first[0]} isn't one of the commands that run here"
        for f in rest:
            args = [w for w in f[1:] if not w.startswith("-") and not w.isdigit()]
            if f[0] not in FILTERS or len(args) > (1 if f[0] == "grep" else 0):
                return f"| {' '.join(f)} isn't a filter (head, tail, wc, sort, uniq, grep on what's piped in)"
    return None
