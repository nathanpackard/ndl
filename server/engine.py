"""Loads ndl's compiled bindings, if they've been built (see enginebuild.py)."""

import importlib.util

import enginebuild


def load():
    """The ndl_native module, or None."""
    if not enginebuild.MODULE.is_file():
        return None
    spec = importlib.util.spec_from_file_location("ndl_native", enginebuild.MODULE)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except ImportError as e:
        print(f"ndl's bindings couldn't be loaded: {e}", flush=True)
        return None
    return module


ndl = load()
