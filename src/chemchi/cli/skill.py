"""`chemchi skill`: the agent skill that ships inside the package.

The skill describes commands, flags, exit codes and JSON keys. Kept anywhere
else it goes stale the first time a command changes, so it lives in the
package (`skill/`, package data) and is released with the commands. Only
the judgement calls are written by hand -- SKILL.md and its topic files --
and the command reference (`reference.md`) is generated from the argparse
parsers every time it is printed, so a flag cannot be documented that does
not exist, or exist undocumented.

    chemchi skill                          print SKILL.md
    chemchi skill --file NAME              print another of the skill's files
    chemchi skill install [--user | --project DIR] [--force]
    chemchi skill --check [--user | --project DIR]
"""
from __future__ import annotations

import argparse

from ..shared.skillcheck import files
from .commands._shared import subcommands
from .constants import EXIT_CODES


def skill_md() -> str:
    """SKILL.md's text."""
    return files()["SKILL.md"]


def _usage(action: argparse.Action) -> str:
    if not action.option_strings:
        return action.metavar if isinstance(action.metavar, str) else action.dest.upper()
    flag = ", ".join(action.option_strings)
    if action.nargs == 0:
        return flag
    if action.choices and not action.metavar:
        return f"{flag} {'|'.join(str(c) for c in action.choices)}"
    return f"{flag} {action.metavar or action.dest.upper()}"


def _help(action: argparse.Action) -> str:
    return (action.help or "").replace("%(default)s", str(action.default))


def _offered(parser: argparse.ArgumentParser, nested: bool = False) -> list[argparse.Action]:
    """The arguments a parser offers the skill: not the help, the shared
    options or a suppressed flag; an action of a command (`nested`) leaves out
    the output flags its command already lists."""
    skipped = {"help", "root", "liveness", "quiet_after", "no_cache"}
    if nested:
        skipped |= {"json", "max_lines"}
    return [action for action in parser._actions
            if action.dest not in skipped and action.help != argparse.SUPPRESS]


def reference(parser: argparse.ArgumentParser) -> str:
    """The command reference, from the parser: every subcommand, its purpose,
    its arguments and flags, then the exit codes. Compact on purpose -- one
    line per flag -- because it is read by a model with a context budget."""
    commands = subcommands(parser)
    lines = ["# chemchi command reference", "", "## Contents", ""]
    lines += [f"- chemchi {name}" for name in commands]
    lines += ["", "## Commands", "",
              "Generated from the installed chemchi's own parser; the flags below are the ones that exist.",
              "", "Global options (before or after the command):", ""]
    for action in parser._actions:
        if action.option_strings and action.dest not in ("help", "version") \
                and action.help != argparse.SUPPRESS:
            lines.append(f"- `{_usage(action)}`: {_help(action)}")
    for name, sub in commands.items():
        lines += ["", f"### chemchi {name}", "", (sub.description or "").split("\n")[0], ""]
        for action in _offered(sub):
            if isinstance(action, argparse._SubParsersAction):
                # An action's own arguments are listed under it, so a step's
                # flags are read here rather than through one --help each.
                for sub_name, subsub in action.choices.items():
                    lines.append(f"- `{name} {sub_name}`: {(subsub.description or '').splitlines()[0]}")
                    lines += [f"  - `{_usage(inner)}`: {_help(inner)}"
                              for inner in _offered(subsub, nested=True)]
                continue
            lines.append(f"- `{_usage(action)}`: {_help(action)}")
    lines += ["", "### Exit codes", ""]
    lines += [f"- `{code}`: {meaning}" for code, meaning in EXIT_CODES]
    return "\n".join(lines) + "\n"


def all_files(parser: argparse.ArgumentParser) -> dict[str, str]:
    """The skill as printed and installed: the hand-written files plus the
    generated `reference.md`."""
    return {**files(), "reference.md": reference(parser)}

