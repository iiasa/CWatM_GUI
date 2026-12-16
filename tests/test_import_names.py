"""Every ``from src.gui.<module> import name`` in the source - including the ones inside
functions, which ``tools/import_all.py`` never executes - names something that exists. A
function-level import of a name that a revert had removed broke the small map's background
(the exception was only logged at DEBUG)."""
import ast
import importlib
import importlib.util
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _imports():
    for base, _dirs, files in os.walk(os.path.join(ROOT, "src")):
        for name in files:
            if not name.endswith(".py"):
                continue
            path = os.path.join(base, name)
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), path)
            for node in ast.walk(tree):
                if (isinstance(node, ast.ImportFrom) and node.level == 0 and node.module
                        and node.module.startswith("src.gui")):
                    for alias in node.names:
                        if alias.name != "*":
                            yield os.path.relpath(path, ROOT), node.lineno, node.module, alias.name


def _defined_names(module):
    """Every name a module's source defines at any depth (a def inside ``try:`` counts: it is
    missing at import time only where an optional package is not installed)."""
    spec = importlib.util.find_spec(module)
    if spec is None or not spec.origin or not spec.origin.endswith(".py"):
        return set()
    with open(spec.origin, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update((a.asname or a.name).split(".")[0] for a in node.names)
    return names


def test_every_imported_name_exists():
    import importlib.util
    missing = []
    defined = {}
    for path, line, module, name in _imports():
        if module not in defined:
            defined[module] = _defined_names(module)
        if name in defined[module]:
            continue
        if importlib.util.find_spec(f"{module}.{name}") is not None:   # a submodule
            continue
        missing.append(f"{path}:{line}: {module}.{name}")
    assert not missing, "names that do not exist:\n" + "\n".join(missing)


def test_the_check_catches_a_missing_name(tmp_path, monkeypatch):
    """The guard itself: ``geographic_extent`` was once removed by a revert."""
    names = _defined_names("src.gui.widgets.basin_viewer")
    assert "geographic_extent" in names and "no_such_function_here" not in names
