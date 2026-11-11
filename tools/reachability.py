"""Find top-level definitions nothing reaches from the package's entry points.

    python tools/reachability.py [PACKAGE]

Exit 0 when every module-level function and class under `PACKAGE`
(`src/orcamon` by default) is reachable from an entry point, 1 otherwise,
naming each definition that is not.

Reachability follows callers, not names: it starts at the entry points below
and walks every reference their code makes, so a cluster of definitions that
only call each other is unreachable too. An import reaches the imported
module, because importing runs its module-level code. A function's body is
reached only when something reaches the function.

The entry points are the package's own:
`__main__.py`, `validate.py`, the command registration list, the TUI's entry,
the read helper and the remote helper the package ships as source.

The one blind spot is a name this cannot see reached: a Textual handler, an
argparse action, a name looked up by string. Those names go in
`tools/reachability-allow.txt`, one per line with the reason it is unseen;
this fails on an entry that is no longer needed, so the list only shrinks.
Standard library only, and it is a development tool: nothing imports it.
"""
from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

# Files under the package that are entry points: the package's `python -m`
# entries, the two children it starts (`readhelper`) or ships and runs on
# another machine (`remote_helper`), the command registration list and the
# TUI's entry.
ENTRY_FILES = (
    "__main__.py",
    "validate.py",
    "cli/commands/__init__.py",
    "tui/app.py",
    "core/readhelper.py",
    "core/remote_helper.py",
)

ALLOW_FILE = Path(__file__).with_name("reachability-allow.txt")


def module_name(root: Path, path: Path) -> str:
    """The dotted module name of one file, from its place under `root`."""
    parts = list(path.relative_to(root).with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join([root.name, *parts])


def dotted(node) -> str | None:
    """`a.b.c` for a Name/Attribute chain, else None."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = dotted(node.value)
        if base is not None:
            return base + "." + node.attr
    return None


def scope_names(fn) -> set[str]:  # noqa: C901
    """The names a function binds: its arguments, assignments, nested
    definitions and imports. A read of one of these is not a module-level
    name."""
    names: set[str] = set()
    args = fn.args
    for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs):
        names.add(arg.arg)
    if args.vararg:
        names.add(args.vararg.arg)
    if args.kwarg:
        names.add(args.kwarg.arg)
    declared_global: set[str] = set()

    def walk(node) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(child.name)
                continue
            if isinstance(child, ast.Lambda):
                continue
            if isinstance(child, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                continue
            if isinstance(child, (ast.Global, ast.Nonlocal)):
                declared_global.update(child.names)
            if isinstance(child, ast.Name) and isinstance(child.ctx, (ast.Store, ast.Del)):
                names.add(child.id)
            if isinstance(child, (ast.Import, ast.ImportFrom)):
                for alias in child.names:
                    names.add(alias.asname or alias.name.split(".")[0])
            walk(child)

    walk(fn)
    return names - declared_global


class Scanner(ast.NodeVisitor):
    """One unit's references: every module, function and class its code names.

    A unit is a module's top-level code or one top-level definition. The
    scanner carries a stack of scopes so a local name does not count as a
    module-level one; a module passed in as an argument is bound to the
    parameter it arrives in, which is how `explore` hands `build.screen`
    around.
    """

    def __init__(self, analyzer, module, prebound=None):
        self.analyzer = analyzer
        self.module = module
        self.out: set[tuple] = set()
        self.scopes: list[tuple[set[str], dict[str, tuple]]] = []
        self.prebound = prebound or {}
        self.unit = None

    # -- imports ------------------------------------------------------------

    def _bind_import(self, node) -> None:
        for name in self.analyzer.imported_modules(self.module, node):
            self.out.add(("module", name))
        if self.scopes:
            self.scopes[-1][1].update(
                self.analyzer.bindings_for(self.module, node))

    def visit_Import(self, node):
        self._bind_import(node)

    def visit_ImportFrom(self, node):
        self._bind_import(node)

    # -- names --------------------------------------------------------------

    def _lookup(self, name):
        for names, bindings in reversed(self.scopes):
            if name in bindings:
                return bindings[name]
            if name in names:
                return None
        if name in self.analyzer.module_defs[self.module]:
            return ("unit", (self.module, name))
        return self.analyzer.bindings[self.module].get(name)

    def _add(self, target) -> None:
        if target is None:
            return
        if target[0] in ("module", "unit"):
            self.out.add(target)
        elif target[0] == "symbol":
            resolved = self.analyzer.symbol_target(target[1], target[2])
            if resolved is not None:
                self.out.add(resolved)

    def visit_Name(self, node):
        self._add(self._lookup(node.id))

    def visit_Attribute(self, node):
        text = dotted(node)
        if text is None:
            self.generic_visit(node)
            return
        parts = text.split(".")
        target = self._lookup(parts[0])
        if target is not None and target[0] == "module":
            current = target[1]
            for part in parts[1:]:
                candidate = current + "." + part
                if candidate in self.analyzer.modules:
                    current = candidate
                    continue
                self.out.add(("unit", (current, part)))
                return
            self.out.add(("module", current))
        elif target is not None and target[0] == "symbol":
            self._add(target)
        if dotted(node.value) is None:
            self.generic_visit(node)

    def visit_Call(self, node):
        """Record a module handed to a function, so its parameter resolves."""
        target = self.analyzer.call_unit(self, node.func)
        if target is not None and not isinstance(node.func, ast.Attribute):
            params = self.analyzer.function_params.get(target, ())
            args = [arg for arg in node.args if not isinstance(arg, ast.Starred)]
            for index, arg in enumerate(args):
                if index >= len(params):
                    break
                found = self._module_of(arg)
                if found is not None:
                    self.analyzer.found_params[(target, params[index])] = found
        self.generic_visit(node)

    def _module_of(self, node) -> str | None:
        text = dotted(node)
        if text is None:
            return None
        target = self._lookup(text.split(".")[0])
        if target is None or target[0] != "module":
            return None
        current = target[1]
        for part in text.split(".")[1:]:
            candidate = current + "." + part
            if candidate not in self.analyzer.modules:
                return None
            current = candidate
        return current

    # -- scopes -------------------------------------------------------------

    def visit_FunctionDef(self, node):  # noqa: C901
        for decorator in node.decorator_list:
            self.visit(decorator)
        args = node.args
        for default in (*args.defaults, *args.kw_defaults):
            if default is not None:
                self.visit(default)
        for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs,
                    args.vararg, args.kwarg):
            if arg is not None and arg.annotation is not None:
                self.visit(arg.annotation)
        if node.returns is not None:
            self.visit(node.returns)
        names = scope_names(node)
        bindings: dict[str, tuple] = {}
        if self.unit is not None and not self.scopes:
            for param, target in self.prebound.items():
                if param in names:
                    bindings[param] = target
        self.scopes.append((names, bindings))
        for stmt in node.body:
            self.visit(stmt)
        self.scopes.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node):
        names: set[str] = set()
        args = node.args
        for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs):
            names.add(arg.arg)
        if args.vararg:
            names.add(args.vararg.arg)
        if args.kwarg:
            names.add(args.kwarg.arg)
        self.scopes.append((names, {}))
        self.visit(node.body)
        self.scopes.pop()

    def visit_ClassDef(self, node):
        for decorator in node.decorator_list:
            self.visit(decorator)
        for base in node.bases:
            self.visit(base)
        for keyword in node.keywords:
            self.visit(keyword.value)
        names: set[str] = set()
        for stmt in node.body:
            if isinstance(stmt, ast.Assign):
                names.update(target.id for target in stmt.targets
                             if isinstance(target, ast.Name))
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                names.add(stmt.target.id)
        self.scopes.append((names, {}))
        for stmt in node.body:
            self.visit(stmt)
        self.scopes.pop()

    def _visit_comprehension(self, node) -> None:
        """A comprehension binds its own targets, so its target names are not
        module-level names; its first iterable is evaluated outside."""
        generators = node.generators
        self.visit(generators[0].iter)
        names: set[str] = set()
        for generator in generators:
            for item in ast.walk(generator.target):
                if isinstance(item, ast.Name):
                    names.add(item.id)
        self.scopes.append((names, {}))
        for index, generator in enumerate(generators):
            if index:
                self.visit(generator.iter)
            for condition in generator.ifs:
                self.visit(condition)
        for item in ("elt", "key", "value"):
            if hasattr(node, item):
                self.visit(getattr(node, item))
        self.scopes.pop()

    visit_ListComp = _visit_comprehension
    visit_SetComp = _visit_comprehension
    visit_DictComp = _visit_comprehension
    visit_GeneratorExp = _visit_comprehension

    def visit_AnnAssign(self, node):
        if node.value is not None:
            self.generic_visit(node)
        else:
            self.visit(node.target)


class Analyzer:
    """The package's definitions, the references between them and the
    reachability closure over them."""

    def __init__(self, root: Path):
        self.root = root
        self.modules: dict[str, Path] = {
            module_name(root, path): path for path in sorted(root.rglob("*.py"))}
        self.trees: dict[str, ast.Module] = {}
        self.module_defs: dict[str, dict[str, ast.AST]] = {}
        self.units: dict[tuple[str, str], ast.AST] = {}
        for module, path in self.modules.items():
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            self.trees[module] = tree
            defs = {}
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    defs[node.name] = node
                    self.units[(module, node.name)] = node
            self.module_defs[module] = defs
        self.bindings = {module: self._module_bindings(module)
                         for module in self.modules}
        self.edges: dict[tuple, set[tuple]] = {}
        self.module_edges: dict[str, set[tuple]] = {}
        self.function_params: dict[tuple, tuple] = {
            key: tuple(arg.arg for arg in (
                *node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs))
            for key, node in self.units.items()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
        self.found_params: dict[tuple, str] = {}
        self.param_modules: dict[tuple, dict[str, tuple]] = {}

    def package_of(self, module: str) -> str:
        if self.modules[module].name == "__init__.py":
            return module
        return module.rsplit(".", 1)[0] if "." in module else module

    def import_source(self, module: str, node) -> str:
        if not node.level:
            return node.module or ""
        base = self.package_of(module)
        for _ in range(node.level - 1):
            base = base.rsplit(".", 1)[0] if "." in base else base
        return base + ("." + node.module if node.module else "")

    def imported_modules(self, module: str, node) -> list[str]:
        """The modules an import statement loads."""
        if isinstance(node, ast.Import):
            return [alias.name for alias in node.names]
        source = self.import_source(module, node)
        found = [source] if source else []
        for alias in node.names:
            candidate = f"{source}.{alias.name}" if source else alias.name
            if candidate in self.modules:
                found.append(candidate)
        return found

    def bindings_for(self, module: str, node) -> dict[str, tuple]:
        """The names one import statement binds and what each names."""
        found: dict[str, tuple] = {}
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    found[alias.asname] = ("module", alias.name)
                else:
                    top = alias.name.split(".")[0]
                    found[top] = ("module", alias.name if alias.name in self.modules else top)
            return found
        source = self.import_source(module, node)
        for alias in node.names:
            if alias.name == "*":
                continue
            local = alias.asname or alias.name
            if source and f"{source}.{alias.name}" in self.modules:
                found[local] = ("module", f"{source}.{alias.name}")
            elif source in self.modules:
                found[local] = ("symbol", source, alias.name)
            else:
                found[local] = ("external", source, alias.name)
        return found

    def _module_bindings(self, module: str) -> dict[str, tuple]:
        bindings: dict[str, tuple] = {}

        def walk(node) -> None:
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                if isinstance(child, (ast.Import, ast.ImportFrom)):
                    bindings.update(self.bindings_for(module, child))
                walk(child)

        walk(self.trees[module])
        return bindings

    def symbol_target(self, module: str, name: str) -> tuple | None:
        """Where an imported name really lives: a re-exported name resolves
        through the module's own imports."""
        seen: set[tuple[str, str]] = set()
        while (module, name) not in seen:
            seen.add((module, name))
            if (module, name) in self.units:
                return ("unit", (module, name))
            if module not in self.modules:
                return None
            following = self.bindings[module].get(name)
            if following is None or following[0] != "symbol":
                return None
            _, module, name = following
        return None

    def call_unit(self, scanner: Scanner, func) -> tuple | None:
        """The unit a call names directly, if any."""
        text = dotted(func)
        if text is None:
            return None
        target = scanner._lookup(text.split(".")[0])
        if target is None:
            return None
        if target[0] == "unit":
            return target[1]
        if target[0] == "symbol":
            resolved = self.symbol_target(target[1], target[2])
            if resolved is not None and resolved[0] == "unit":
                return resolved[1]
        return None

    def _scan(self, module: str, nodes, unit=None) -> set[tuple]:
        scanner = Scanner(self, module, self.param_modules.get(unit, {}))
        scanner.unit = unit
        for node in nodes:
            scanner.visit(node)
        return scanner.out

    def build(self) -> None:
        for module, tree in self.trees.items():
            self.module_edges[module] = self._scan(module, self._module_body(tree))
        # A function handed a module fixes what its parameter names; the
        # scan repeats until no new parameter is fixed.
        for _ in range(5):
            before = dict(self.found_params)
            for unit, node in self.units.items():
                self.edges[unit] = self._scan(unit[0], [node], unit)
            if self.found_params == before:
                break
            for (callee, param), module in self.found_params.items():
                if callee in self.units:
                    self.param_modules.setdefault(callee, {})[param] = ("module", module)

    @staticmethod
    def _module_body(tree: ast.Module) -> list[ast.AST]:
        """The statements that run when the module is imported: a definition's
        decorators, defaults and annotations, but not its body."""
        body: list[ast.AST] = []
        for stmt in tree.body:
            if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                body.append(stmt)
                continue
            head = ast.Module(body=[ast.Expr(value=decorator)
                                    for decorator in stmt.decorator_list],
                              type_ignores=[])
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for default in (*stmt.args.defaults, *stmt.args.kw_defaults):
                    if default is not None:
                        head.body.append(ast.Expr(value=default))
            body.append(head)
        return body

    def reachable(self) -> tuple[set[tuple], set[str]]:
        entries = [module_name(self.root, self.root / name) for name in ENTRY_FILES
                   if (self.root / name).exists()]
        seen_units: set[tuple] = set()
        seen_modules: set[str] = set()
        pending: list[tuple] = [("module", entry) for entry in entries]
        while pending:
            kind, item = pending.pop()
            if kind == "module":
                if item in seen_modules or item not in self.modules:
                    continue
                seen_modules.add(item)
                pending.extend(self.module_edges.get(item, ()))
            else:
                if item in seen_units or item not in self.units:
                    continue
                seen_units.add(item)
                pending.extend(self.edges.get(item, ()))
        return seen_units, seen_modules

    def unreachable(self) -> list[tuple[str, str, int]]:
        seen_units, _ = self.reachable()
        found = []
        for (module, name), node in sorted(self.units.items()):
            if (module, name) not in seen_units:
                found.append((str(self.modules[module]), name, node.lineno))
        return found


def read_allow(path: Path) -> dict[str, str]:
    """The allow-list: `path:name  # reason`, one per line."""
    allowed: dict[str, str] = {}
    if not path.is_file():
        return allowed
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        entry, _, reason = stripped.partition("#")
        entry = entry.strip()
        if not entry or not reason.strip():
            raise SystemExit(f"{path}:{number}: an entry needs a reason after '#'")
        allowed[entry] = reason.strip()
    return allowed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("package", nargs="?", default="src/orcamon",
                        help="the package to check (default: src/orcamon)")
    parser.add_argument("--allow", default=str(ALLOW_FILE),
                        help="the allow-list file (default: tools/reachability-allow.txt)")
    args = parser.parse_args(argv)
    root = Path(args.package)
    if not root.is_dir():
        print(f"reachability: {root} is not a directory", file=sys.stderr)
        return 2
    analyzer = Analyzer(root)
    analyzer.build()
    unreachable = analyzer.unreachable()
    allowed = read_allow(Path(args.allow))
    remaining = []
    for path, name, line in unreachable:
        relative = Path(path).relative_to(root.parent)
        key = f"{relative}:{name}"
        if key in allowed:
            continue
        remaining.append(f"{relative}:{line}: {name}")
    stale = sorted(set(allowed) - {f"{Path(path).relative_to(root.parent)}:{name}"
                                   for path, name, _ in unreachable})
    for line in remaining:
        print(f"unreachable: {line}")
    for entry in stale:
        print(f"stale allow-list entry: {entry}", file=sys.stderr)
    if remaining or stale:
        print(f"{len(remaining)} unreachable definition(s) and "
              f"{len(stale)} stale allow-list entry(s) under {root}", file=sys.stderr)
        return 1
    print(f"0 unreachable definitions in {len(analyzer.modules)} modules under {root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
