"""`orcamon skill`: print the agent skill, or install it. Everything about
this command lives here. The skill's reference text, rendered from argparse, is
`orcamon.cli.skill`; the skill's files and the stale-skill check are
`orcamon.shared.skillcheck`."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from ... import __version__
from ...shared import skillcheck
from .. import skill
from ..constants import EXIT_USAGE
from ._shared import Answer, Command, Result, Kind

NAME = "skill"
HELP = "print the agent skill, or install it for Claude Code"
EXAMPLE = "orcamon skill install --project ."


def add_arguments(p: argparse.ArgumentParser) -> None:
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


@dataclass(frozen=True)
class SkillRequest:
    """`skill`: where the skill is installed, the parser its reference is
    generated from, and the one action the flags ask for."""
    path: Path
    parser: argparse.ArgumentParser
    file: str | None
    check: bool
    action: str | None
    force: bool


@dataclass(frozen=True)
class SkillAnswer(Answer):
    """`skill`'s answer: a file's text verbatim, or the lines and exit code
    of a check or an install, or a refusal printed without its prefix."""
    text: str | None = None
    unprefixed: bool = False


def _front(text: str) -> str:
    m = skillcheck.FRONTMATTER_RE.match(text)
    return m.group(1) if m else ""


def _stale(directory: Path, known: set[str]) -> list[Path]:
    """The topics in the skill's folder that this orcamon no longer ships.
    The folder is the skill's own, so a `.md` the package does not write is a
    file an older install left: install removes it and `--check` reports it,
    so an agent cannot read a removed topic."""
    return sorted(path for path in directory.glob("*.md") if path.name not in known)


def _install(path: Path, force: bool, parser) -> SkillAnswer:
    if path.exists() and not force:
        try:
            current = path.read_text(encoding="utf-8")
        except OSError as exc:
            return SkillAnswer(code=EXIT_USAGE, error=f"cannot read {path}: {exc}")
        if not skillcheck.VERSION_RE.search(_front(current)):
            return SkillAnswer(code=EXIT_USAGE,
                          error=f"{path} exists and was not written by orcamon skill install; "
                                "--force to replace it")
    path.parent.mkdir(parents=True, exist_ok=True)
    shipped = skill.all_files(parser)
    for name, text in shipped.items():
        (path.parent / name).write_text(skillcheck.stamped(text) if name == "SKILL.md" else text,
                                        encoding="utf-8")
    removed = _stale(path.parent, set(shipped))
    for stale in removed:
        stale.unlink()
    return SkillAnswer(lines=[str(path)]
                        + [f"removed {stale.name}: this orcamon does not ship it"
                           for stale in removed])


def _check(path: Path, parser) -> SkillAnswer:
    try:
        installed = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return SkillAnswer(lines=[f"no orcamon skill installed at {path}: run `orcamon skill install`"],
                      code=EXIT_USAGE)
    except OSError as exc:
        return SkillAnswer(lines=[f"cannot read {path}: {exc}"], code=EXIT_USAGE)
    m = skillcheck.VERSION_RE.search(_front(installed))
    if not m:
        return SkillAnswer(lines=[f"{path} was not written by orcamon skill install"], code=1)
    if m.group(1) != __version__:
        return SkillAnswer(lines=[f"installed skill is {m.group(1)}, orcamon is {__version__}: "
                             "run `orcamon skill install`"], code=1)
    shipped = skill.all_files(parser)
    for name, text in shipped.items():
        file_path = path.parent / name
        expected = skillcheck.stamped(text) if name == "SKILL.md" else text
        try:
            current = file_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return SkillAnswer(lines=[f"{file_path} is missing: run `orcamon skill install`"], code=1)
        except OSError as exc:
            return SkillAnswer(lines=[f"cannot read {file_path}: {exc}"], code=1)
        if current != expected:
            return SkillAnswer(lines=[f"{file_path} differs from what orcamon {__version__} prints "
                                 "(edited, or a stale build): run `orcamon skill install`"], code=1)
    stale = _stale(path.parent, set(shipped))
    if stale:
        return SkillAnswer(lines=["not shipped by orcamon " + __version__ + ": "
                             + ", ".join(item.name for item in stale)
                             + ": run `orcamon skill install`"], code=1)
    return SkillAnswer(lines=[f"{path} is current (orcamon {__version__})"])


def _read(args) -> SkillRequest:
    return SkillRequest(path=skillcheck.target(args.project), parser=args.parser,
                        file=args.file, check=args.check, action=args.action,
                        force=args.force)


def _render(answer: SkillAnswer) -> Result:
    if answer.text is not None:
        return Result(kind=Kind.TEXT, text=answer.text)
    return Result(kind=Kind.UNPREFIXED_ERROR if answer.unprefixed else Kind.CAPPED,
                  lines=answer.lines, code=answer.code, error=answer.error)


def run_skill(request: SkillRequest) -> SkillAnswer:
    """Print a skill file, check the installed skill or install it."""
    file, check, action, force = request.file, request.check, request.action, request.force
    path, parser = request.path, request.parser
    if file is not None:
        names = skill.all_files(parser)
        if file not in names:
            return SkillAnswer(unprefixed=True, code=EXIT_USAGE,
                               error=f"no skill file {file!r}: {', '.join(names)}")
        return SkillAnswer(text=names[file])
    if check:
        return _check(path, parser)
    if action is None:
        return SkillAnswer(text=skill.skill_md())
    if action == "install":
        return _install(path, force, parser)
    return SkillAnswer(code=EXIT_USAGE, error=f"unknown skill action {action!r}")


def handler(args: argparse.Namespace) -> Result:
    """Print a skill file, check the installed skill or install it."""
    return _render(run_skill(_read(args)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler)
