"""`orcamon skill`: print the agent skill, or install it. Everything about
this command lives here. The skill's own text module stays `orcamon.cli.skill`
and is imported, not moved."""
from __future__ import annotations

from pathlib import Path

from ... import __version__
from .. import skill
from ..constants import EXIT_USAGE
from ._shared import Command, Result, Kind

NAME = "skill"
HELP = "print the agent skill, or install it for Claude Code"
EXAMPLE = "orcamon skill install --project ."


def add_arguments(p) -> None:
    p.add_argument("action", nargs="?", choices=("install",), metavar="install",
                   help="write the skill to .claude/skills/orcamon/, dropping a topic this "
                        "orcamon no longer ships")
    p.add_argument("--check", action="store_true",
                   help="exit 0 if the installed skill is current, 1 if stale or edited, 2 if absent")
    p.add_argument("--file", metavar="NAME",
                   help="print one of the skill's other files (reference.md, …)")
    where = p.add_mutually_exclusive_group()
    where.add_argument("--user", action="store_true", help="under ~/.claude (the default)")
    where.add_argument("--project", metavar="DIR", help="under DIR/.claude instead")
    p.add_argument("--force", action="store_true", help="replace a SKILL.md orcamon did not write")


def _front(text: str) -> str:
    m = skill.FRONTMATTER_RE.match(text)
    return m.group(1) if m else ""


def _stale(directory: Path, known: set[str]) -> list[Path]:
    """The topics in the skill's folder that this orcamon no longer ships.
    The folder is the skill's own, so a `.md` the package does not write is a
    file an older install left: install removes it and `--check` reports it,
    so an agent cannot read a removed topic."""
    return sorted(path for path in directory.glob("*.md") if path.name not in known)


def _install(path: Path, force: bool, parser) -> Result:
    if path.exists() and not force:
        try:
            current = path.read_text(encoding="utf-8")
        except OSError as exc:
            return Result(code=EXIT_USAGE, error=f"cannot read {path}: {exc}")
        if not skill.VERSION_RE.search(_front(current)):
            return Result(code=EXIT_USAGE,
                          error=f"{path} exists and was not written by orcamon skill install; "
                                "--force to replace it")
    path.parent.mkdir(parents=True, exist_ok=True)
    shipped = skill.all_files(parser)
    for name, text in shipped.items():
        (path.parent / name).write_text(skill.stamped(text) if name == "SKILL.md" else text,
                                        encoding="utf-8")
    removed = _stale(path.parent, set(shipped))
    for stale in removed:
        stale.unlink()
    return Result(lines=[str(path)]
                        + [f"removed {stale.name}: this orcamon does not ship it"
                           for stale in removed])


def _check(path: Path, parser) -> Result:
    try:
        installed = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return Result(lines=[f"no orcamon skill installed at {path}: run `orcamon skill install`"],
                      code=EXIT_USAGE)
    except OSError as exc:
        return Result(lines=[f"cannot read {path}: {exc}"], code=EXIT_USAGE)
    m = skill.VERSION_RE.search(_front(installed))
    if not m:
        return Result(lines=[f"{path} was not written by orcamon skill install"], code=1)
    if m.group(1) != __version__:
        return Result(lines=[f"installed skill is {m.group(1)}, orcamon is {__version__}: "
                             "run `orcamon skill install`"], code=1)
    shipped = skill.all_files(parser)
    for name, text in shipped.items():
        file_path = path.parent / name
        expected = skill.stamped(text) if name == "SKILL.md" else text
        try:
            current = file_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return Result(lines=[f"{file_path} is missing: run `orcamon skill install`"], code=1)
        except OSError as exc:
            return Result(lines=[f"cannot read {file_path}: {exc}"], code=1)
        if current != expected:
            return Result(lines=[f"{file_path} differs from what orcamon {__version__} prints "
                                 "(edited, or a stale build): run `orcamon skill install`"], code=1)
    stale = _stale(path.parent, set(shipped))
    if stale:
        return Result(lines=["not shipped by orcamon " + __version__ + ": "
                             + ", ".join(item.name for item in stale)
                             + ": run `orcamon skill install`"], code=1)
    return Result(lines=[f"{path} is current (orcamon {__version__})"])


def handler(args) -> Result:
    from .. import build_parser

    file, check, action, force = args.file, args.check, args.action, args.force
    path = skill.target(args.project)

    parser = build_parser()
    if file is not None:
        names = skill.all_files(parser)
        if file not in names:
            return Result(kind=Kind.UNPREFIXED_ERROR, code=EXIT_USAGE,
                          error=f"no skill file {file!r}: {', '.join(names)}")
        return Result(kind=Kind.TEXT, text=names[file])
    if check:
        return _check(path, parser)
    if action is None:
        return Result(kind=Kind.TEXT, text=skill.skill_md())
    if action == "install":
        return _install(path, force, parser)
    return Result(code=EXIT_USAGE, error=f"unknown skill action {action!r}")


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler)
