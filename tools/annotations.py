"""Every public parameter under `src/orcamon/core` and `src/orcamon/cli` is
annotated.

    python tools/annotations.py

It prints one `path:line: function parameter` line per missing annotation,
then a total `N unannotated public parameters in M modules under
src/orcamon/core and src/orcamon/cli`, and exits 1 when N is above 0. `M`
counts the modules scanned, as `tools/reachability.py` does. A root that is
not a directory, or a scan that finds no module, exits 1 too, so a wrong root
cannot read as clean.

What it scans:

- a module-level function whose name does not start with `_`, including one
  under a module-level `if`/`try`/`else`/`except`/`finally`;
- a non-underscore method or property of a public class, and a public class's
  explicit special method (`__init__`, `__eq__`, ...), including one under a
  class-level `if`/`try`;
- a private function or method that another module imports by name: #502 left
  none in core, but a caller that reaches one makes it public in practice.

Every parameter shape counts: positional-only, ordinary, keyword-only, `*args`
and `**kwargs`. The only exempt parameter is a method's implicit receiver --
the first parameter of a method that is not a `@staticmethod` (so a
`@staticmethod`'s `self` is checked). A nested function, a lambda, a private
function or method, and everything inside a private class are not scanned.
A return annotation is not required.

Standard library only, and it is a development tool: nothing imports it.
"""
from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

ROOTS = ("src/orcamon/core", "src/orcamon/cli")
PACKAGE_PARENT = Path("src")


def _parse(path: Path) -> ast.Module | None:
    try:
        return ast.parse(path.read_text(encoding="utf-8"), str(path))
    except (OSError, SyntaxError):
        return None


def _target(node: ast.ImportFrom, package: list[str]) -> str:
    """The dotted module an `ImportFrom` names, relative imports resolved."""
    if not node.level:
        return node.module or ""
    base = package[:len(package) - (node.level - 1)]
    return ".".join([*base, *(node.module or "").split(".")])


def _module(name: str, root: Path, path: Path) -> str:
    """The dotted name of one file under `root`, without a package `__init__`."""
    parts = list(path.relative_to(root).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def private_exports(roots: list[Path]) -> set[str]:
    """The underscore names another module imports from a module under one of
    `roots`: a name reached that way is part of the package's public surface."""
    sources = [(root, path) for root in roots
               for path in sorted(root.rglob("*.py"))]
    modules = {_module("", root, path) for root, path in sources}
    found: set[str] = set()
    for root, path in sources:
        tree = _parse(path)
        if tree is None:
            continue
        package = _module("", root, path).split(".")[:-1]
        for node in (node for node in ast.walk(tree)
                     if isinstance(node, ast.ImportFrom)):
            target = _target(node, package)
            found.update(alias.name for alias in node.names
                         if alias.name.startswith("_")
                         and f"{target}.{alias.name}".strip(".") in modules)
    return found


def _static(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for decorator in node.decorator_list:
        found = decorator
        if isinstance(found, ast.Call):
            found = found.func
        if isinstance(found, ast.Name) and found.id == "staticmethod":
            return True
        if isinstance(found, ast.Attribute) and found.attr == "staticmethod":
            return True
    return False


def _parameters(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.arg]:
    args = node.args
    found = [*args.posonlyargs, *args.args, *args.kwonlyargs]
    if args.vararg is not None:
        found.append(args.vararg)
    if args.kwarg is not None:
        found.append(args.kwarg)
    return found


def _missing(node: ast.FunctionDef | ast.AsyncFunctionDef, receiver: bool,
             label: str) -> list[tuple[int, str, str]]:
    """The `(line, function, parameter)` of each unannotated parameter."""
    found = []
    for position, parameter in enumerate(_parameters(node)):
        if receiver and position == 0:
            continue
        if parameter.annotation is None:
            found.append((parameter.lineno, label, parameter.arg))
    return found


def _public(name: str) -> bool:
    return not name.startswith("_")


def _scanned_functions(body: list[ast.stmt]):
    """Every `def` directly in a module or class body, stepping into the
    module- or class-level `if`/`try`/`else`/`except`/`finally` blocks but not
    into another function's body."""
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node
        elif isinstance(node, ast.If):
            yield from _scanned_functions(node.body)
            yield from _scanned_functions(node.orelse)
        elif isinstance(node, ast.Try):
            yield from _scanned_functions(node.body)
            for handler in node.handlers:
                yield from _scanned_functions(handler.body)
            yield from _scanned_functions(node.orelse)
            yield from _scanned_functions(node.finalbody)
        elif isinstance(node, (ast.For, ast.While, ast.With)):
            yield from _scanned_functions(node.body)
            yield from _scanned_functions(getattr(node, "orelse", []))


def scan_source(path: Path, source: str, exported: set[str]) -> list[tuple[int, str, str]]:
    """Every unannotated public parameter in one module's `source`."""
    tree = ast.parse(source, str(path))
    found: list[tuple[int, str, str]] = []
    for node in _scanned_functions(tree.body):
        if _public(node.name) or node.name in exported:
            found += _missing(node, False, node.name)
    for node in _classes(tree.body):
        if not _public(node.name):
            continue
        for method in _scanned_functions(node.body):
            if not (_public(method.name) or _special(method.name)):
                continue
            label = f"{node.name}.{method.name}"
            found += _missing(method, not _static(method), label)
    return sorted(found)


def _special(name: str) -> bool:
    """An explicit special method: `__init__`, `__eq__`, `__len__`, ..."""
    return name.startswith("__") and name.endswith("__") and len(name) > 4


def _classes(body: list[ast.stmt]):
    for node in body:
        if isinstance(node, ast.ClassDef):
            yield node
        elif isinstance(node, ast.If):
            yield from _classes(node.body)
            yield from _classes(node.orelse)
        elif isinstance(node, ast.Try):
            yield from _classes(node.body)
            for handler in node.handlers:
                yield from _classes(handler.body)
            yield from _classes(node.orelse)
            yield from _classes(node.finalbody)


def module_paths(roots, base: Path) -> list[Path]:
    found = []
    for root in roots:
        directory = base / root
        if directory.is_dir():
            found.extend(sorted(directory.rglob("*.py")))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default=".", help="the checkout's root (default: .)")
    parser.add_argument("--roots", nargs="+", default=list(ROOTS),
                        help="the roots to scan, from the base")
    args = parser.parse_args(argv)
    base = Path(args.base)
    absent = [root for root in args.roots if not (base / root).is_dir()]
    if absent:
        print(f"no such root: {', '.join(absent)}")
        return 1
    roots = [base / root for root in args.roots if (base / root).is_dir()]
    exported = private_exports(roots)
    missing: list[tuple[str, int, str, str]] = []
    paths = list(module_paths(args.roots, base))
    for path in paths:
        source = path.read_text(encoding="utf-8")
        for line, function, parameter in scan_source(path, source, exported):
            missing.append((path.relative_to(base).as_posix(), line, function, parameter))
    for path, line, function, parameter in missing:
        print(f"{path}:{line}: {function} {parameter}")
    print(f"{len(missing)} unannotated public parameters in {len(paths)} modules "
          f"under {' and '.join(args.roots)}")
    return 1 if missing or not paths else 0


if __name__ == "__main__":
    sys.exit(main())
