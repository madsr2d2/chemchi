"""The package's layers: every import under `src/orcamon` goes down a layer,
and no import cycle closes, lazy imports counted.

    python tests/test_layers.py

The layers, bottom up (ADR 0054): the root package `orcamon` (its `__init__`
imports nothing of the package); the core (`orcamon.core`) and the build tier
(`orcamon.build`), which may import each other; the shared front-end package
(`orcamon.shared`); the command tier (`orcamon.cli`) and the TUI
(`orcamon.tui`), side by side, neither importing the other; and
`orcamon.__main__` with `orcamon.validate` on top. The one edge between the two
front ends is the command that starts the TUI: `orcamon.cli.commands.tui`
imports `orcamon.tui.app`.

This tests a private invariant. The import structure of the source is not
something a command's output, an exit code or a file on disk can show, so there
is no seam above it (CLAUDE.md's "Tests assert at the seam" allows a test that
pins such an invariant and says why). It reads the package's source files with
`ast` and imports no package module, so it is not a black-box test (no argv in,
no output out): `BLACK_BOX_TESTS` is empty.
"""
import ast
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import CHECKOUT, FAILURES, check, run_script

# What each layer's modules may import, by layer. A layer is named by the
# first segment under the package: `core` and `build` are one layer.
ALLOWED = {
    "root": set(),
    "lower": {"root", "lower"},
    "shared": {"root", "lower", "shared"},
    "cli": {"root", "lower", "shared", "cli"},
    "tui": {"root", "lower", "shared", "tui"},
    "top": {"root", "lower", "shared", "cli", "tui", "top"},
}
LAYER_OF = {"core": "lower", "build": "lower", "shared": "shared", "cli": "cli", "tui": "tui"}

# The command that starts the TUI may import the TUI's application, and only
# that module of it.
LAUNCHER = ("cli.commands.tui", "tui.app")


def _layer(module, package):
    if module == package:
        return "root"
    return LAYER_OF.get(module.split(".")[1], "top")


def source_modules(root):
    """Module name -> (file, whether it is a package `__init__`), for every
    `.py` file under the package directory `root`."""
    found = {}
    for path in sorted(Path(root).rglob("*.py")):
        parts = list(path.relative_to(root.parent).with_suffix("").parts)
        is_package = parts[-1] == "__init__"
        if is_package:
            parts = parts[:-1]
        found[".".join(parts)] = (path, is_package)
    return found


def import_edges(modules):
    """Module name -> [(line, imported module)], over every import statement in
    the file: module level, inside a function, inside a `TYPE_CHECKING` block.
    Relative imports are resolved. `from pkg import name` is an edge to
    `pkg.name` when that is a module, else to `pkg` (a name its `__init__`
    holds). An import of a module that is not under the package is not an edge."""
    edges = {}
    for name, (path, is_package) in modules.items():
        base = name.split(".") if is_package else name.split(".")[:-1]
        out = []
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), str(path))):
            if isinstance(node, ast.Import):
                out += [(node.lineno, alias.name) for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    here = base[:len(base) - (node.level - 1)]
                    target = ".".join(here + ([node.module] if node.module else []))
                else:
                    target = node.module or ""
                for alias in node.names:
                    submodule = f"{target}.{alias.name}"
                    out.append((node.lineno, submodule if submodule in modules else target))
        edges[name] = [(line, target) for line, target in out
                       if target in modules and target != name]
    return edges


def wrong_way_imports(edges, package):
    """One line per import that crosses a layer the wrong way: the importing
    module, the line and the target."""
    problems = []
    for module, imports in edges.items():
        for line, target in imports:
            if _layer(target, package) in ALLOWED[_layer(module, package)]:
                continue
            if (module.removeprefix(package + "."), target.removeprefix(package + ".")) == LAUNCHER:
                continue
            problems.append(f"{module}:{line} imports {target}, which is not below it")
    return problems


def cycles(edges):
    """Every group of two or more modules that import each other round a cycle
    (the strongly connected components), each as a sorted list."""
    index, low, stack, found = {}, {}, [], []

    def visit(node):
        index[node] = low[node] = len(index)
        stack.append(node)
        for _line, target in edges[node]:
            if target not in index:
                visit(target)
                low[node] = min(low[node], low[target])
            elif target in stack:
                low[node] = min(low[node], index[target])
        if low[node] == index[node]:
            group = stack[stack.index(node):]
            del stack[stack.index(node):]
            if len(group) > 1:
                found.append(sorted(group))

    for module in edges:
        if module not in index:
            visit(module)
    return found


def import_cycles(edges):
    """One line per import cycle, naming the cycle's modules."""
    return [f"import cycle among {', '.join(group)}" for group in cycles(edges)]


def problems_in(root):
    """Every layer and cycle problem of the package at `root`."""
    modules = source_modules(Path(root))
    edges = import_edges(modules)
    return wrong_way_imports(edges, Path(root).name) + import_cycles(edges)


def _tree(base, files):
    """A package `orcamon` under `base`, built from `{relative path: text}`;
    every package directory gets an empty `__init__.py` it does not give."""
    root = Path(base) / "orcamon"
    for relative, text in {"__init__.py": "", **files}.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def test_the_package_keeps_its_layers():
    print("\nno import in the package crosses a layer the wrong way")
    root = Path(CHECKOUT) / "src" / "orcamon"
    modules = source_modules(root)
    check("the scan sees the package's modules", len(modules) > 100, f"{len(modules)}")
    problems = wrong_way_imports(import_edges(modules), "orcamon")
    check("every import goes down a layer", not problems, "\n".join(problems))


def test_the_package_has_no_import_cycle():
    print("\nno import cycle closes in the package, lazy imports counted")
    root = Path(CHECKOUT) / "src" / "orcamon"
    problems = import_cycles(import_edges(source_modules(root)))
    check("no module imports itself round a cycle", not problems, "\n".join(problems))


def test_a_wrong_way_import_is_named_with_its_module_and_line():
    print("\na planted wrong-way import fails, naming the module, the line and the target")
    with tempfile.TemporaryDirectory() as base:
        root = _tree(base, {
            "cli/__init__.py": "",
            "cli/constants.py": "",
            "tui/__init__.py": "",
            "tui/jobtree.py": "def rows():\n    from ..cli import constants\n    return constants\n",
            "core/__init__.py": "",
            "core/units.py": "",
            "shared/__init__.py": "",
            "shared/text.py": "from ..core import units\n",
        })
        problems = problems_in(root)
        check("exactly the planted import is named", len(problems) == 1, f"{problems}")
        check("it names the module, the line and the target",
              problems and problems[0].startswith("orcamon.tui.jobtree:2 imports orcamon.cli.constants"),
              f"{problems}")
        (root / "core" / "units.py").write_text(
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from ..shared import text\n",
            encoding="utf-8")
        problems = problems_in(root)
        check("an import under TYPE_CHECKING counts",
              any(p.startswith("orcamon.core.units:3 imports orcamon.shared.text") for p in problems),
              f"{problems}")
        check("the core and the build tier may import each other",
              not wrong_way_imports(import_edges(source_modules(_tree(
                  tempfile.mkdtemp(dir=base), {
                      "core/__init__.py": "", "build/__init__.py": "",
                      "core/a.py": "from ..build import b\n", "build/b.py": "from ..core import a\n",
                  }))), "orcamon"), "")


def test_only_the_launcher_may_reach_the_tui_from_the_command_tier():
    print("\nthe command that starts the TUI may import its application, nothing else may")
    with tempfile.TemporaryDirectory() as base:
        files = {
            "cli/__init__.py": "", "cli/commands/__init__.py": "",
            "cli/commands/tui.py": "def start():\n    from ...tui.app import run\n    return run\n",
            "tui/__init__.py": "", "tui/app.py": "def run():\n    pass\n", "tui/jobtree.py": "",
        }
        root = _tree(base, files)
        check("the launcher's import of the application is allowed", not problems_in(root),
              f"{problems_in(root)}")
        (root / "cli/commands/tui.py").write_text(
            "from ...tui import app, jobtree\n", encoding="utf-8")
        problems = problems_in(root)
        check("another TUI module from the launcher is named",
              len(problems) == 1 and "orcamon.tui.jobtree" in problems[0], f"{problems}")
        (root / "cli/commands/tui.py").write_text("", encoding="utf-8")
        (root / "cli/commands/other.py").write_text("from ...tui.app import run\n", encoding="utf-8")
        problems = problems_in(root)
        check("another command importing the application is named",
              len(problems) == 1 and problems[0].startswith("orcamon.cli.commands.other:1"),
              f"{problems}")


def test_a_planted_cycle_is_named_with_its_modules():
    print("\na planted cycle fails, naming its modules, whether the closing import is lazy or not")
    with tempfile.TemporaryDirectory() as base:
        root = _tree(base, {
            "core/__init__.py": "",
            "core/a.py": "def one():\n    from . import b\n    return b\n",
            "core/b.py": "from . import c\n",
            "core/c.py": "def back():\n    from .a import one\n    return one\n",
            "core/d.py": "from . import a\n",
        })
        problems = problems_in(root)
        check("the cycle through a lazy import fails",
              len(problems) == 1 and problems[0] == "import cycle among orcamon.core.a, "
              "orcamon.core.b, orcamon.core.c", f"{problems}")
        (root / "core" / "c.py").write_text("from .a import one\n", encoding="utf-8")
        (root / "core" / "a.py").write_text("def one():\n    return 1\n", encoding="utf-8")
        check("the same modules without the back-edge are no cycle", not problems_in(root),
              f"{problems_in(root)}")
        (root / "core" / "a.py").write_text(
            "from . import b\n\n\ndef one():\n    return b\n", encoding="utf-8")
        check("a module level cycle fails as well", len(problems_in(root)) == 1,
              f"{problems_in(root)}")


BLACK_BOX_TESTS = []

TESTS = [
    "test_the_package_keeps_its_layers",
    "test_the_package_has_no_import_cycle",
    "test_a_wrong_way_import_is_named_with_its_module_and_line",
    "test_only_the_launcher_may_reach_the_tui_from_the_command_tier",
    "test_a_planted_cycle_is_named_with_its_modules",
]

SLOW_TESTS = []


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS))
