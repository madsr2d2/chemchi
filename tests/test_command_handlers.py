"""Every command's handler is three steps: it reads the flags into the
command's request, calls the command's work function and renders the answer.

The test parses each command module's handler. A handler fails it when it has
more than four top-level statements, contains a loop, or calls anything but
its module's flag reader (`_read`), its renderer (`_render`), the shared
emitter's helpers and one work function. The work function is whatever the
one remaining call names, so a second call is domain logic that has crept
back into the handler.
"""
import ast
import inspect
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    check,
    run_script,
)
from orcamon.cli.commands import COMMANDS

# What a handler may call besides its work function: its module's flag reader
# and renderer, and the shared helpers a flag reader or a renderer builds on.
ALLOWED_CALLS = {"_read", "_render", "read_common", "Result"}
MAX_STATEMENTS = 4


def handler_problems(source: str, handler_name: str) -> list:
    """What is wrong with the handler `handler_name` in `source`, or an empty
    list when it is a request, a work function and a rendering."""
    tree = ast.parse(source)
    handler = next((node for node in tree.body
                    if isinstance(node, ast.FunctionDef) and node.name == handler_name),
                   None)
    if handler is None:
        return [f"no module-level function {handler_name}"]
    defined = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    body = handler.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]
    problems = []
    if len(body) > MAX_STATEMENTS:
        problems.append(f"{len(body)} top-level statements, at most {MAX_STATEMENTS}")
    loops = [node for node in ast.walk(handler)
             if isinstance(node, (ast.For, ast.AsyncFor, ast.While, ast.comprehension))]
    if loops:
        problems.append("a loop (for, while or comprehension)")
    calls = sorted({ast.unparse(node.func) for node in ast.walk(handler)
                    if isinstance(node, ast.Call)})
    work = [name for name in calls if name not in ALLOWED_CALLS]
    if len(work) != 1:
        problems.append(f"calls {work} besides its flag reader and renderer: "
                        "exactly one work function")
    for name in ("_read", "_render"):
        if name not in defined:
            problems.append(f"the module defines no {name}")
        elif name not in calls:
            problems.append(f"the handler never calls {name}")
    return problems


def test_every_handler_reads_works_and_renders():
    print("\nevery command's handler is a request, a work function and a rendering")
    names = [command.name for command in COMMANDS]
    check("the registry holds commands", len(names) > 30 and len(set(names)) == len(names),
          f"{names}")
    for command in COMMANDS:
        module = sys.modules[command.handler.__module__]
        source = inspect.getsource(module)
        problems = handler_problems(source, command.handler.__name__)
        check(f"{command.name}'s handler is three steps", not problems,
              f"{command.name} ({module.__name__}): {problems}")


def test_a_loop_moved_into_a_handler_fails_naming_it():
    print("\nthe handler test fails a handler that grew a loop, a call or a statement")
    clean = ("def _read(args):\n    return args\n\n\ndef _render(answer):\n    return answer\n\n\n"
             "def work(request):\n    return request\n\n\n"
             "def handler(args):\n    return _render(work(_read(args)))\n")
    check("a three-step handler passes", handler_problems(clean, "handler") == [],
          f"{handler_problems(clean, 'handler')}")
    looped = clean.replace("    return _render(work(_read(args)))\n",
                           "    request = _read(args)\n    out = []\n"
                           "    for item in request:\n        out.append(item)\n"
                           "    return _render(work(out))\n")
    problems = handler_problems(looped, "handler")
    check("a loop is named", any("a loop" in problem for problem in problems), f"{problems}")
    second = clean.replace("    return _render(work(_read(args)))\n",
                           "    return _render(work(sorted(_read(args))))\n")
    problems = handler_problems(second, "handler")
    check("a second call is named",
          any("exactly one work function" in problem for problem in problems), f"{problems}")
    long = clean.replace("    return _render(work(_read(args)))\n",
                         "    request = _read(args)\n    a = 1\n    b = 2\n    c = 3\n"
                         "    return _render(work(request))\n")
    problems = handler_problems(long, "handler")
    check("a fifth statement is named",
          any("top-level statements" in problem for problem in problems), f"{problems}")


BLACK_BOX_TESTS = []

SLOW_TESTS = []

TESTS = [
    "test_every_handler_reads_works_and_renders",
    "test_a_loop_moved_into_a_handler_fails_naming_it",
]


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS))
