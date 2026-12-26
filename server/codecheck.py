"""A look at a program before it runs (the assistant's `python` action): mistakes that are certain to fail, said in plain words.

Only what can be known from the text: it doesn't run anything. `names` are the real functions of ndl's module."""

import ast
import builtins
import difflib
import sys

PREDEFINED = {"np", "ndl", "volume", "reference", "result"}
BORDERS = ("clamp", "wrap", "reflect")
OKAY_IMPORTS = {"numpy", "ndl"} | set(sys.stdlib_module_names)


def _bound(tree):
    """Every name the program gives a value somewhere (assignments, loops, functions, imports, arguments...)."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            names.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update((a.asname or a.name).split(".")[0] for a in node.names)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            names.update(node.names)
        elif isinstance(node, ast.MatchAs) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.MatchStar) and node.name:
            names.add(node.name)
    return names


def check(code, names=(), engine=True):
    """The problems in a program, each one plain sentence (an empty list if none is certain). `names`: ndl's functions;
    `engine`: whether ndl could be built (if not, ndl calls can't be checked)."""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return [f"The code isn't valid Python: {e.msg} (line {e.lineno})."]
    problems = []

    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            modules = [node.module or ""] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names]
            for module in modules:
                top = module.split(".")[0]
                if top not in OKAY_IMPORTS:
                    problems.append(f"line {node.lineno}: `import {top}` isn't available (no other packages: only numpy and ndl, which are already defined as np and ndl, and Python's standard library).")
                elif top == "ndl" and not engine:
                    problems.append(f"line {node.lineno}: ndl couldn't be built on this computer, so it can't be used.")

    known = set(dir(builtins)) | PREDEFINED | _bound(tree) | {"__name__", "__file__"}
    seen = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id not in known and node.id not in seen:
            seen.add(node.id)
            problems.append(f"line {node.lineno}: `{node.id}` isn't defined (a value is never given to it; only np, ndl, volume and reference are already defined).")

    if names and engine:
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "ndl" and node.attr not in names \
                    and not node.attr.startswith("_") and node.attr != "groups":
                close = difflib.get_close_matches(node.attr, names, n=1, cutoff=0.6)
                hint = f": did you mean ndl.{close[0]}?" if close else f": it has only {', '.join(sorted(names))}."
                problems.append(f"line {node.lineno}: ndl.{node.attr} does not exist{hint}")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == "ndl":
                for kw in node.keywords:
                    if kw.arg == "border" and isinstance(kw.value, ast.Constant) and kw.value.value not in BORDERS:
                        problems.append(f"line {node.lineno}: border={kw.value.value!r} isn't one of the real border modes: {', '.join(BORDERS)}.")

    assigned = any(isinstance(n, ast.Name) and n.id == "result" and isinstance(n.ctx, ast.Store) for n in ast.walk(tree))
    if not assigned:
        problems.append("The program never assigns `result`, so nothing would change on screen: assign the new image to `result`.")
    return problems
