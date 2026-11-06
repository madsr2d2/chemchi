"""`orcamon skill`: the agent skill that ships inside the package.

The skill describes commands, flags, exit codes and JSON keys. Kept anywhere
else it goes stale the first time a command changes, so it lives in the
package (`skill/`, package data) and is released with the commands. Only
the judgement calls are written by hand -- SKILL.md and its topic files --
and the command reference (`reference.md`) is generated from the argparse
parsers every time it is printed, so a flag cannot be documented that does
not exist, or exist undocumented.

    orcamon skill                          print SKILL.md
    orcamon skill --file NAME              print another of the skill's files
    orcamon skill install [--user | --project DIR] [--force]
    orcamon skill --check [--user | --project DIR]
"""
from __future__ import annotations

import argparse
import re
from importlib import resources
from pathlib import Path

from .. import __version__

SKILL_NAME = "orcamon"
VERSION_KEY = "orcamon_version"
FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n", re.S)
VERSION_RE = re.compile(rf"^\s*{VERSION_KEY}:\s*(\S+)\s*$", re.M)


def files() -> dict[str, str]:
    """The hand-written skill files: SKILL.md first, the rest by name."""
    directory = resources.files("orcamon").joinpath("skill")
    names = sorted(entry.name for entry in directory.iterdir() if entry.name.endswith(".md"))
    names.sort(key=lambda name: name != "SKILL.md")
    return {name: directory.joinpath(name).read_text(encoding="utf-8") for name in names}


def body() -> str:
    """Every hand-written file's text, joined, in `files()` order."""
    return "\n".join(files().values())


def skill_md() -> str:
    """SKILL.md's text."""
    return files()["SKILL.md"]


def _usage(action: argparse.Action) -> str:
    if not action.option_strings:
        return action.metavar or action.dest.upper()
    flag = ", ".join(action.option_strings)
    if action.nargs == 0:
        return flag
    if action.choices and not action.metavar:
        return f"{flag} {'|'.join(str(c) for c in action.choices)}"
    return f"{flag} {action.metavar or action.dest.upper()}"


def _help(action: argparse.Action) -> str:
    return (action.help or "").replace("%(default)s", str(action.default))


def reference(parser: argparse.ArgumentParser) -> str:
    """The command reference, from the parser: every subcommand, its purpose,
    its arguments and flags, then the exit codes. Compact on purpose -- one
    line per flag -- because it is read by a model with a context budget."""
    from . import subcommands
    from .constants import EXIT_CODES

    commands = subcommands(parser)
    lines = ["# orcamon command reference", "", "## Contents", ""]
    lines += [f"- orcamon {name}" for name in commands]
    lines += ["", "## Commands", "",
              "Generated from the installed orcamon's own parser; the flags below are the ones that exist.",
              "", "Global options (before or after the command):", ""]
    for action in parser._actions:
        if action.option_strings and action.dest not in ("help", "version") \
                and action.help != argparse.SUPPRESS:
            lines.append(f"- `{_usage(action)}`: {_help(action)}")
    for name, sub in commands.items():
        lines += ["", f"### orcamon {name}", "", (sub.description or "").split("\n")[0], ""]
        for action in sub._actions:
            if action.dest in ("help", "root", "liveness", "quiet_after", "no_cache"):
                continue
            if action.help == argparse.SUPPRESS:
                # A flag kept only to refuse it in the command's own words
                # (`explore --push`): it is not an option the skill offers.
                continue
            if isinstance(action, argparse._SubParsersAction):
                for sub_name, subsub in action.choices.items():
                    lines.append(f"- `{name} {sub_name}`: {(subsub.description or '').splitlines()[0]}")
                continue
            lines.append(f"- `{_usage(action)}`: {_help(action)}")
    lines += ["", "### Exit codes", ""]
    lines += [f"- `{code}`: {meaning}" for code, meaning in EXIT_CODES]
    return "\n".join(lines) + "\n"


def all_files(parser: argparse.ArgumentParser) -> dict[str, str]:
    """The skill as printed and installed: the hand-written files plus the
    generated `reference.md`."""
    return {**files(), "reference.md": reference(parser)}


def full_text(parser: argparse.ArgumentParser) -> str:
    """Every file of `all_files`, joined."""
    return "\n".join(all_files(parser).values())


def stamped(text: str) -> str:
    """The text with `metadata: {orcamon_version: X}` in its frontmatter --
    what `install` writes and `--check` compares against."""
    m = FRONTMATTER_RE.match(text)
    if not m:
        raise ValueError("SKILL.md has no frontmatter")
    front = m.group(1).rstrip("\n") + f"\nmetadata:\n  {VERSION_KEY}: {__version__}"
    return f"---\n{front}\n---\n" + text[m.end():]


def target(project: str | None) -> Path:
    """Where `skill install` writes: under `project`, or the home directory."""
    base = Path(project).expanduser() if project else Path.home()
    return base / ".claude" / "skills" / SKILL_NAME / "SKILL.md"
