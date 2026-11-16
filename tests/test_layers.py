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
import re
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


def _private(name):
    """Whether `name` is an underscore name: not a dunder, which is exempt."""
    return name.startswith("_") and not name.startswith("__")


def _imported_module(module, is_package, node):
    """The dotted module a `from` import reads from, relative levels resolved
    against the importing module and its package-ness."""
    if not node.level:
        return node.module or ""
    package = module if is_package else module.rsplit(".", 1)[0]
    parts = package.split(".") if package else []
    if node.level > 1:
        parts = parts[:len(parts) - (node.level - 1)]
    if node.module:
        parts += node.module.split(".")
    return ".".join(parts)


def _module_exists(dotted, root):
    """Whether `dotted` names a module file or package under `root`."""
    path = Path(root).parent.joinpath(*dotted.split("."))
    return path.with_suffix(".py").is_file() or (path / "__init__.py").is_file()


def _root_name(node):
    """The `Name` an attribute chain starts from, or None."""
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _scope_names(function):
    """A function's parameters and its own locally assigned names, not those
    of a function nested inside it."""
    args = function.args
    names = {arg.arg for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs)}
    for extra in (args.vararg, args.kwarg):
        if extra is not None:
            names.add(extra.arg)

    def collect(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.Lambda, ast.ClassDef)):
                continue
            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                names.add(child.id)
            collect(child)

    collect(function)
    return names


def _annotations(function):
    """Every annotation on a function's parameters and its return."""
    args = function.args
    found = [arg.annotation for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs)
             if arg.annotation]
    for extra in (args.vararg, args.kwarg):
        if extra is not None and extra.annotation:
            found.append(extra.annotation)
    if function.returns:
        found.append(function.returns)
    return found


# `module._name` inside a string annotation, such as `x: "exroute._route_owner"`.
_TEXT_REFERENCE = re.compile(r"\b([A-Za-z_]\w*)\.(_\w+)\b")


class _PrivateNameScan(ast.NodeVisitor):
    """The (line, name) of every cross-module private name a module uses.

    A name is a hit when it is imported from another orcamon module, when it
    is reached as an attribute through a module an import binds at module
    scope, or when a string annotation names it. A module's own private names,
    dunder names and public imports are not hits; nor is an attribute reached
    through a name a function rebinds as a parameter or a local."""

    def __init__(self, module, is_package, root):
        self.module = module
        self.is_package = is_package
        self.root = root
        self.bindings = {}
        self.hits = []
        self.shadowed = [set()]

    def scan(self, tree):
        self._bindings(tree.body)
        self.visit(tree)
        return self.hits

    def _bindings(self, body):
        """Name -> orcamon module for every module-scope import binding, an
        `if`/`try` body included."""
        for node in body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("orcamon") and _module_exists(alias.name, self.root):
                        self.bindings[alias.asname or alias.name.split(".")[0]] = (
                            alias.name if alias.asname else alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                target = _imported_module(self.module, self.is_package, node)
                for alias in node.names:
                    candidate = f"{target}.{alias.name}"
                    if not _private(alias.name) and _module_exists(candidate, self.root):
                        self.bindings[alias.asname or alias.name] = candidate
            elif isinstance(node, (ast.If, ast.Try)):
                self._bindings(node.body)
                self._bindings(node.orelse)
                for handler in getattr(node, "handlers", ()):
                    self._bindings(handler.body)
                self._bindings(getattr(node, "finalbody", ()))

    def _hit(self, name, line):
        self.hits.append((line, name))

    def _in_shadow(self, name):
        return any(name in scope for scope in self.shadowed)

    def visit_ImportFrom(self, node):
        target = _imported_module(self.module, self.is_package, node)
        if target.startswith("orcamon"):
            for alias in node.names:
                if _private(alias.name):
                    self._hit(alias.name, node.lineno)

    def visit_Attribute(self, node):
        root = _root_name(node)
        if (_private(node.attr) and root is not None and root in self.bindings
                and not self._in_shadow(root)):
            self._hit(node.attr, node.lineno)
        self.generic_visit(node)

    def _outer_parts(self, node):
        """Defaults and decorators run in the enclosing scope, before the
        function's own names shadow anything."""
        for expression in (*getattr(node, "decorator_list", ()),
                           *node.args.defaults,
                           *(d for d in node.args.kw_defaults if d is not None)):
            self.visit(expression)

    def _visit_function(self, node):
        names = _scope_names(node)
        self._outer_parts(node)
        for annotation in _annotations(node):
            self._string_references(annotation)
            self.visit(annotation)
        self.shadowed.append(names)
        for child in node.body:
            self.visit(child)
        self.shadowed.pop()

    visit_FunctionDef = _visit_function
    visit_AsyncFunctionDef = _visit_function

    def visit_Lambda(self, node):
        self._outer_parts(node)
        self.shadowed.append(_scope_names(node))
        self.visit(node.body)
        self.shadowed.pop()

    def visit_AnnAssign(self, node):
        self._string_references(node.annotation)
        self.generic_visit(node)

    def _string_references(self, annotation):
        for node in ast.walk(annotation):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                for first, second in _TEXT_REFERENCE.findall(node.value):
                    if (_private(second) and first in self.bindings
                            and not self._in_shadow(first)):
                        self._hit(second, node.lineno)


def private_name_hits(module, source, is_package, root):
    """(line, name) for every cross-module private name `source` uses."""
    return _PrivateNameScan(module, is_package, Path(root)).scan(ast.parse(source))


def core_private_imports(root):
    """One line per cross-module private name a core module uses, naming the
    file, the line and the name."""
    found = []
    for module, (path, is_package) in source_modules(Path(root)).items():
        if module != "orcamon.core" and not module.startswith("orcamon.core."):
            continue
        for line, name in private_name_hits(
                module, path.read_text(encoding="utf-8"), is_package, root):
            found.append(f"{path}:{line}: {name}")
    return found


def test_core_imports_no_private_name_across_modules():
    print("\ncore imports no private name from another module, however it reaches it")
    with tempfile.TemporaryDirectory() as base:
        root = _tree(base, {
            "core/__init__.py": "",
            "core/geometry.py": "def _normalize(v):\n    return v\n\n"
                                "def bonds(atoms):\n    return []\n",
            "core/explore_route.py": "def _route_owner(tree):\n    return 'running'\n",
        })
        rows = [
            ("a top-level import", "from .geometry import _normalize\n", ["_normalize"]),
            ("a lazy import", "def f():\n    from .geometry import _normalize\n"
                              "    return _normalize\n", ["_normalize"]),
            ("a TYPE_CHECKING import",
             "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n"
             "    from .geometry import _normalize\n", ["_normalize"]),
            ("an import under try",
             "try:\n    from .geometry import _normalize\nexcept ImportError:\n"
             "    _normalize = None\n", ["_normalize"]),
            ("an import under if",
             "if True:\n    from .geometry import _normalize\n", ["_normalize"]),
            ("a parent-relative import", "from ..geometry import _normalize\n", ["_normalize"]),
            ("an absolute import",
             "from orcamon.core.geometry import _normalize\n", ["_normalize"]),
            ("an attribute through `from . import`",
             "from . import explore_route as exroute\n\n"
             "def f(tree):\n    return exroute._route_owner(tree)\n", ["_route_owner"]),
            ("an attribute through `import`",
             "import orcamon.core.geometry as geo\n\n"
             "def f(v):\n    return geo._normalize(v)\n", ["_normalize"]),
            ("a string annotation",
             "from . import explore_route as exroute\n\n"
             "def f(x: \"exroute._route_owner\"):\n    return x\n", ["_route_owner"]),
            ("a default value through an imported module",
             "from . import geometry as geo\n\n"
             "def f(v=geo._normalize):\n    return v\n", ["_normalize"]),
            ("a keyword-only default",
             "from . import geometry as geo\n\n"
             "def f(*, v=geo._normalize):\n    return v\n", ["_normalize"]),
            ("a decorator through an imported module",
             "from . import geometry as geo\n\n"
             "@geo._normalize\ndef f():\n    return 1\n", ["_normalize"]),
            ("a lambda default",
             "from . import geometry as geo\n\n"
             "f = lambda v=geo._normalize: v\n", ["_normalize"]),
            ("a default where a parameter takes the module's name",
             "from . import geometry as geo\n\n"
             "def f(geo=geo._normalize):\n    return geo\n", ["_normalize"]),
            ("a module's own private use",
             "def _helper():\n    return 1\n\ndef f():\n    return _helper()\n", []),
            ("a dunder import", "from .geometry import __name__\n", []),
            ("a public import", "from .geometry import bonds\n\n"
                                "def f(atoms):\n    return bonds(atoms)\n", []),
            ("a parameter shadowing an imported module",
             "from . import explore_route as exroute\n\n"
             "def f(exroute):\n    return exroute._route_owner()\n", []),
            ("a local shadowing an imported module",
             "from . import explore_route as exroute\n\n"
             "def f():\n    exroute = object()\n    return exroute._route_owner\n", []),
        ]
        subject = root / "core" / "subject.py"
        for name, source, expected in rows:
            subject.write_text(source, encoding="utf-8")
            hits = private_name_hits("orcamon.core.subject", source, False, root)
            check(f"{name}: {expected or 'no hit'}",
                  sorted(found for _line, found in hits) == sorted(expected),
                  f"{hits}")
    real = Path(CHECKOUT) / "src" / "orcamon"
    modules = source_modules(real)
    check("the scan sees core's modules",
          sum(1 for name in modules if name.startswith("orcamon.core")) > 50,
          f"{sum(1 for name in modules if name.startswith('orcamon.core'))}")
    problems = core_private_imports(real)
    check("no core module imports another's private name", not problems,
          "\n".join(problems))


def _function_names(text):
    """The top-level function names a module's source defines."""
    return {node.name for node in ast.parse(text).body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def shared_function_names(one, others):
    """The top-level function names `one`'s source and any of `others` share."""
    names = _function_names(one)
    return sorted(names & set().union(*(_function_names(text) for text in others)))


def test_chain_and_exploration_share_no_function_name():
    print("\nno top-level function name is shared between the chain and exploration")
    core = Path(CHECKOUT) / "src" / "orcamon" / "core"
    chain = (core / "chain.py").read_text(encoding="utf-8")
    exploration = [path.read_text(encoding="utf-8")
                   for path in sorted(core.glob("explore_*.py"))]
    check("the scan sees exploration's modules", len(exploration) > 5, f"{len(exploration)}")
    shared = shared_function_names(chain, exploration)
    check("no top-level function name is in both", not shared, f"{shared}")
    planted = "def shared_name():\n    pass\n"
    check("a planted shared name is found",
          shared_function_names(planted, [planted]) == ["shared_name"], "")


BLACK_BOX_TESTS = []

TESTS = [
    "test_the_package_keeps_its_layers",
    "test_the_package_has_no_import_cycle",
    "test_a_wrong_way_import_is_named_with_its_module_and_line",
    "test_only_the_launcher_may_reach_the_tui_from_the_command_tier",
    "test_a_planted_cycle_is_named_with_its_modules",
    "test_core_imports_no_private_name_across_modules",
    "test_chain_and_exploration_share_no_function_name",
]

SLOW_TESTS = []


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS))
