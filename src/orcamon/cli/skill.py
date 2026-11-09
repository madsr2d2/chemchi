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
import json
import os
import re
import sys
import time
from importlib import resources
from pathlib import Path

from .. import __version__
from ..core import steer

SKILL_NAME = "orcamon"
VERSION_KEY = "orcamon_version"
FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n", re.S)
VERSION_RE = re.compile(rf"^\s*{VERSION_KEY}:\s*(\S+)\s*$", re.M)

# Set to exactly `1` to silence the automatic stale-skill check (#136).
NO_CHECK_ENV = "ORCAMON_NO_SKILL_CHECK"
# The per-install record of the last line printed and the day it was printed,
# under the state dir. The check never repairs a copy; this file only caps the
# same line at once a day.
CHECK_CACHE = "skill-warning.json"
CHECK_SCHEMA = 1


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


# --- the automatic stale-skill check (#136) --------------------------------


def disabled() -> bool:
    """Whether the person asked for no automatic skill check."""
    return os.environ.get(NO_CHECK_ENV) == "1"


def _front(text: str) -> str:
    m = FRONTMATTER_RE.match(text)
    return m.group(1) if m else ""


def _display(path: Path) -> str:
    """A path as the warning names it: `~` for the person's home, as they
    would type it, and the path unchanged elsewhere."""
    try:
        relative = path.relative_to(Path.home())
    except ValueError:
        return str(path)
    return "~" if not relative.parts else "~/" + relative.as_posix()


def _same_path(one: Path, other: Path) -> bool:
    try:
        return one.resolve() == other.resolve()
    except OSError:
        return one == other


def _project_install(root: Path) -> Path | None:
    """The nearest project install at or above `root`: the first
    `.claude/skills/orcamon` holding a SKILL.md walking up."""
    try:
        directory = root.expanduser().resolve()
    except OSError:
        directory = root.expanduser()
    if directory.is_file():
        directory = directory.parent
    for candidate_root in (directory, *directory.parents):
        candidate = candidate_root / ".claude" / "skills" / SKILL_NAME
        if (candidate / "SKILL.md").is_file():
            return candidate
    return None


def _finding(installed: Path, shipped: dict[str, str]) -> tuple[Path, str] | None:
    """The warning for one installed copy, as `(its path, the line)`, or None
    when it is current, not ours, or cannot be read. A copy is ours only when
    its SKILL.md carries orcamon's version stamp: both settled lines name an
    installed version or a file this orcamon prints."""
    skill_md = installed / "SKILL.md"
    try:
        text = skill_md.read_text(encoding="utf-8")
    except OSError:
        return None
    version = VERSION_RE.search(_front(text))
    if version is None:
        return None
    installed_version = version.group(1)
    if installed_version != __version__:
        return (installed, f"orcamon: warning: the skill at {_display(installed)} "
                           f"is {installed_version}; this orcamon is {__version__}. "
                           "Run `orcamon skill install`.")
    for name, text in shipped.items():
        expected = stamped(text) if name == "SKILL.md" else text
        path = installed / name
        try:
            current = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            current = None
        except OSError:
            return None
        if current != expected:
            return (path, f"orcamon: warning: the skill at {_display(path)} differs "
                          f"from what orcamon {__version__} prints (edited). "
                          "Run `orcamon skill install` to replace it.")
    return None


def findings(root: Path | str | None, parser,
             except_path: Path | None = None) -> list[tuple[Path, str]]:
    """Every differing installed copy: the user install, then the nearest
    project install walking up from `root` (None for a remote root, which
    leaves only the user install). One per path, user first. A copy this
    orcamon did not write (no version stamp) raises nothing. `except_path`,
    when given, is the copy the running command is checking or installing
    itself: it is left out, and every other differing copy still warns."""
    if disabled():
        return []
    shipped = all_files(parser)
    user = target(None).parent
    copies = [user]
    if root is not None:
        project = _project_install(Path(root))
        if project is not None and not _same_path(project, user):
            copies.append(project)
    found = []
    for copy in copies:
        if except_path is not None and _same_path(copy, except_path):
            continue
        finding = _finding(copy, shipped)
        if finding is not None:
            found.append(finding)
    return found


def warning_lines(root: Path | str | None, parser) -> list[str]:
    """The lines a surface shows for a differing installed copy, without the
    once-a-day cap: the TUI shows them on every start."""
    return [line for _path, line in findings(root, parser)]


def _today() -> str:
    return time.strftime("%Y-%m-%d")


def _read_cache(path: Path) -> dict:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    entries = document.get("entries") if isinstance(document, dict) else None
    return entries if isinstance(entries, dict) else {}


def _write_cache(path: Path, entries: dict) -> None:
    """Write the day record atomically. A state dir that cannot be written is
    not a reason to hide the warning: the caller has printed it already."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"schema": CHECK_SCHEMA, "entries": entries}),
                       encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def _key(path: Path) -> str:
    try:
        return str(path.resolve())
    except OSError:
        return str(path)


def warn_on_stderr(root: Path | str | None, parser,
                   except_path: Path | None = None) -> None:
    """Print at most one line per differing copy on stderr, at most once per
    (path, line, day). `except_path` is the copy the running command acts on
    itself, which it reports or repairs in its own output. Never writes
    stdout, changes no exit code and repairs nothing; a filesystem error
    inside the check stays silent."""
    if disabled():
        return
    found = findings(root, parser, except_path)
    if not found:
        return
    cache_path = steer.state_dir() / CHECK_CACHE
    entries = _read_cache(cache_path)
    day = _today()
    unseen = []
    for path, line in found:
        record = entries.get(_key(path))
        if (isinstance(record, dict)
                and record.get("day") == day and record.get("line") == line):
            continue
        unseen.append((_key(path), line))
    if not unseen:
        return
    for _key_, line in unseen:
        print(line, file=sys.stderr)
    for key, line in unseen:
        entries[key] = {"day": day, "line": line}
    _write_cache(cache_path, entries)
