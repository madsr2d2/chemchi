"""The shipped skill, the README and the repository guards: examples,
the help blocks, glossary and docs, the licence pages, and the built
distribution."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    CHECKOUT,
    FAILURES,
    check,
    child_environment,
    run_script,
    suite_tmpdir,
)
from support.fixtures import (
    skill_body,
    _Tree,
    _displace_job,
    _fake_program,
    _skill_home,
    _skill_version_line,
    _one_molecule_route_prepared,
    _route_env,
    _water_job,
    _write_installed_skill,
    bench_arm_standins,
    route_xtb,
    run_chemchi,
)
import os
import re
import subprocess
import sys

_SKILL_PLACEHOLDERS = {
    "JOB": "opt_done", "REGEX": "FINAL", "COND": "done", "N": "3",
    "DIR": "draft_out", "SRC": "source_job", "FILE": "structure.xyz",
    "PARTNER": "partner", "PARTNER_A": "partner_a", "PARTNER_B": "partner_b",
    "SMILES": "O", "SMILES_A": "O", "SMILES_B": "C",
    "C": "0", "M": "1", "JOB_END": "other_job", "SET": "set.json",
    "TS": "ts_job", "RC": "rc_job", "PC": "pc_job",
    "I": "0", "J": "1", "DEG": "60", "END": "2.1", "SPEC": "0:1", "D": "0.5",
    "ATOM_I": "0", "ATOM_J": "1", "FOLDER": "folder", "NAME": "water",
    "TEXT": "B97-3c", "HOST": "cluster", "GUEST": "guest_job",
    "PRODUCT_SMILES": "CCO", "REACTION": "[C:1][O:2]>>[C:1][O:2]",
    "HOLD": "0:2", "A": "first_job", "B": "second_job",
}


_SHELL_OPERATORS = {">", ">>", "|", "&&", ";", "&", "2>&1"}


_SKILL_EXCLUDED = {
    **{name: "a command-name mention, not an invocation" for name in (
        "barrier", "build", "campaign", "check", "clean", "compare", "connectivity",
        "derive", "dock", "edit", "energies", "errors", "explore", "files", "focus",
        "freqs", "geom", "input", "ls", "measure", "new", "notes", "pot", "run",
        "select", "show", "snapshot", "stop", "view", "wait")},
    "tui": "it draws over the pane it runs in and blocks",
    "derive --note": "an option reference, not an invocation",
    "derive --scan-distance": "an option reference, not an invocation",
    "freqs --mode": "an option reference, not an invocation",
    "dock --no-topology-check": "an option reference, not an invocation",
    "edit --draft": "an option reference, not an invocation",
    "CMD --help": "metasyntax after substitution: CMD",
    "build JOB --at I [J] --fragment SMILES":
        "metasyntax after substitution: [J]",
    "derive SCAN --step N --keywords ! … Opt --draft DIR":
        "metasyntax after substitution: …",
    "derive SRC --crest RUNTYPE --method M --draft DIR":
        "metasyntax after substitution: RUNTYPE",
    "derive SRC --keywords ! … Opt --draft DIR":
        "metasyntax after substitution: …",
    "derive SRC --step S --cycle C --like TEMPLATE --qm-atoms SPEC "
    "--keywords ! … --draft DIR": "metasyntax after substitution: …",
    "explore FOLDER --plan [--ceiling KJ] [--starts N] "
    "[--pool DIR|PARTNER=DIR] [--crest-ok A|B|all] "
    "[--crest-floor N] [--refresh-crest A|B|all]":
        "metasyntax after substitution: [...]",
    "explore FOLDER --ts [--no-irc]":
        "metasyntax after substitution: [--no-irc]",
    "measure JOB I J [K [L]]": "metasyntax after substitution: [K [L]]",
    "propose partners/A --enumerate --atoms ...":
        "metasyntax after substitution: ...",
    "propose partners/PARTNER_A partners/PARTNER_B --enumerate --atoms ...":
        "metasyntax after substitution: ...",
}


def _skill_mentions(text):
    """Every `chemchi <word>` the body uses as a command: inline in
    backticks, or at the start of a line inside a fenced block."""
    import re
    inline = re.findall(r"`chemchi ([a-z][a-z-]*)", text)
    fenced = []
    in_block = False
    for line in text.splitlines():
        if line.startswith("```"):
            in_block = not in_block
            continue
        m = re.match(r"\s*chemchi ([a-z][a-z-]*)", line) if in_block else None
        if m:
            fenced.append(m.group(1))
    return set(inline) | set(fenced)


def _skill_examples(text, placeholders=None):
    """(argv, expected exit) for every `chemchi ...` line in a fenced block
    except a `sh sequence` block, which `_play_sequence` runs in order. A
    trailing `# exit N` states a non-zero exit; any other comment, and
    anything after a shell operator, is not part of the command."""
    import re
    import shlex
    placeholders = _SKILL_PLACEHOLDERS if placeholders is None else placeholders
    found, in_block, in_sequence = [], False, False
    for line in text.splitlines():
        if line.startswith("```"):
            in_block = not in_block
            in_sequence = in_block and line[3:].strip() == _SEQUENCE_INFO
            continue
        if not in_block or in_sequence or not line.strip().startswith("chemchi "):
            continue
        command, _, comment = line.partition("#")
        m = re.search(r"exit (\d+)", comment)
        words = shlex.split(command)
        cut = next((i for i, w in enumerate(words) if w in _SHELL_OPERATORS), len(words))
        argv = [placeholders.get(w, w) for w in words[1:cut]]
        found.append((line.strip(), argv, int(m.group(1)) if m else 0))
    return found


_SEQUENCE_INFO = "sh sequence"


def _sequence_comment(line):
    """(command, comment) of a sequence line, as a shell splits them: the
    comment starts at a `#` that begins a word outside quotes, so the `#` of
    `'C#N'` or `'try # 2'` is part of the command."""
    quote = None
    for at, char in enumerate(line):
        if quote:
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "#" and (at == 0 or line[at - 1].isspace()):
            return line[:at], line[at:]
    return line, ""


def _skill_sequences(text):
    """The lines of every fenced block whose info string is `sh sequence`, one
    list per block, in the text's order."""
    blocks, in_block, current = [], False, None
    for line in text.splitlines():
        if line.startswith("```"):
            in_block = not in_block
            if in_block and line[3:].strip() == _SEQUENCE_INFO:
                current = []
            elif not in_block and current is not None:
                blocks.append(current)
                current = None
        elif current is not None:
            current.append(line)
    return blocks


def _skill_prose(text):
    """The lines outside a fenced block: the fenced examples have their own
    test, and their ``` would otherwise read as inline backticks."""
    lines, in_block = [], False
    for line in text.splitlines():
        if line.startswith("```"):
            in_block = not in_block
            continue
        if not in_block:
            lines.append(line)
    return "\n".join(lines)


def _skill_inline_commands(text):  # noqa: C901
    """Every `chemchi` command the prose writes inside backticks, as the words
    after `chemchi`. A span may be one whole shell line, so it is split into
    segments at `&&` and `;`, and each segment's command is taken; a
    redirection ends the command, so its target is not an argument. A span
    that names `chemchi` in a comment or as a single word is not a command.
    The lines of a `sh sequence` block are read the same way, one span each."""
    import re
    import shlex

    found = []
    spans = re.findall(r"`([^`]+)`", _skill_prose(text), re.S)
    spans += [_sequence_comment(line)[0] for block in _skill_sequences(text)
              for line in block]
    for span in spans:
        if "chemchi" not in span:
            continue
        lexer = shlex.shlex(" ".join(span.split()), posix=True, punctuation_chars=";")
        lexer.whitespace_split = True
        lexer.commenters = ""
        segments, segment = [], []
        for word in lexer:
            if word in ("&&", ";", "|", "&"):
                if segment:
                    segments.append(segment)
                segment = []
            else:
                segment.append(word)
        if segment:
            segments.append(segment)
        for segment in segments:
            if "chemchi" not in segment:
                continue
            at = segment.index("chemchi")
            if any(word.startswith("#") for word in segment[:at]):
                continue
            rest = segment[at + 1:]
            cut = next((i for i, word in enumerate(rest)
                        if word in (">", ">>", "<", "2>&1") or word.startswith("#")),
                       len(rest))
            if rest[:cut]:
                found.append(" ".join(rest[:cut]))
    return found


def _skill_fill(words, placeholders=None):
    """The words with every placeholder replaced, in one pass, including one
    inside a path (`partners/PARTNER_A`). A name is matched whole, so
    `PARTNER` does not eat `PARTNER_A`, and a value is never read again as a
    placeholder: `SMILES_B` is `C`, not the key `C`, and the mapped reaction
    keeps its `C` atoms."""
    import re

    placeholders = _SKILL_PLACEHOLDERS if placeholders is None else placeholders
    names = sorted(placeholders, key=len, reverse=True)
    pattern = re.compile("|".join(
        rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])"
        for name in names))
    return [pattern.sub(lambda match: placeholders[match.group(0)], word)
            for word in words]


def _skill_unfilled_placeholders(words, placeholders=None):
    """The placeholder-shaped words in a command that the table does not
    map: an uppercase name with no value would reach the command as it is."""
    import re

    placeholders = _SKILL_PLACEHOLDERS if placeholders is None else placeholders
    missing = set()
    for word in words:
        for match in re.finditer(r"(?<![A-Za-z0-9_])([A-Z][A-Z0-9_]*)(?![A-Za-z0-9_])",
                                 word):
            if match.group(1) not in placeholders:
                missing.add(match.group(1))
    return missing


def _skill_usage_failure(code, text):
    """Whether a command's answer is a usage error: exit 2 with argparse's own
    words, or a handler's own missing-argument refusal. A missing job, no TUI
    and the other semantic refusals are not usage errors."""
    import re

    lowered = text.lower()
    if code != 2:
        return False
    if ("usage:" in lowered or "unrecognized arguments" in lowered
            or "the following arguments are required" in lowered
            or "expected one argument" in lowered
            or re.search(r"expected \d+ arguments", lowered) is not None):
        return True
    return "chemchi:" in lowered and "is required" in lowered


def _skill_edited_line(path):
    from chemchi import __version__
    return (f"chemchi: warning: the skill at {path} differs from what chemchi "
            f"{__version__} prints (edited). Run `chemchi skill install` to "
            "replace it.")


_SKILL_UNSHIPPED_FILES = {
    "TREE.md": "a project's own layout file at its root, which the skill asks for",
}


def _skill_flat(text):
    """The text as the ownership registry searches it: case folded, with every
    run of whitespace one space."""
    return " ".join(text.split()).casefold()


def _skill_owned_facts():
    """The skill's ownership registry: an owner file -> the literals it owns.
    Each literal is built from the code that states it, so a code change moves
    the text the test looks for, and the skill must move with it."""
    import re

    from chemchi.cli import build_parser, subcommands
    from chemchi.cli.commands import derive
    from chemchi.core.chain import XTB_DOCK_BUILD
    from chemchi.core.draft import HOLD_FORCE_DEFAULT

    dock = subcommands(build_parser())["dock"]
    nfinal = next(action.default for action in dock._actions
                  if "--poses" in action.option_strings)
    build = re.fullmatch(r"xtb (\S+) or a build containing PR #(\d+)", XTB_DOCK_BUILD)
    return {
        "docking.md": (f"xtb {build.group(1)}", f"PR #{build.group(2)}",
                       f"default {nfinal}"),
        "crest.md": (f"default {HOLD_FORCE_DEFAULT} Eh/bohr²",
                     f"default {derive.MD_TEMP_DEFAULT}"),
    }


_SKILL_OWNED_FACTS = _skill_owned_facts()


def _skill_md_mentions(text):
    """(line number, line, name) for every `.md` name the text mentions. The
    name is matched whole, so `ts-multilevel.md` does not also yield
    `multilevel.md`, and a path yields its file name."""
    import re

    found = []
    for number, line in enumerate(text.splitlines(), 1):
        for match in re.finditer(r"(?<![\w./-])((?:[\w.-]+/)*[\w.-]+\.md)(?![\w-])", line):
            found.append((number, line.strip(), match.group(1).rsplit("/", 1)[-1]))
    return found


# An ADR citation, case-sensitive: the word, an optional `s`, a hyphen or at
# most one whitespace run that may hold one line break (a Markdown wrap), and
# four digits with no fifth; a list continues it, each further number after a
# comma, `and` or `, and`. A citation wrapped inside a `#` comment is not read.
# The tests that plant citations build them from split strings, so no file is
# skipped.
_LIST_GAP = r"(?:[ \t]+|[ \t]*\n[ \t]*)"
ADR_CITE = re.compile(
    r"\bADRs?(?:-|[ \t]*\n?[ \t]*)([0-9]{4})(?![0-9])"
    r"((?:(?:,|[ \t]+and|,[ \t]+and)" + _LIST_GAP + r"[0-9]{4}(?![0-9]))*)")

# Where a citation is held to one ADR: everything under these folders but
# `docs/plans/`, build folders and egg-info, and these top-level files.
ADR_SCOPE_FOLDERS = ("src", "tests", "tools", "docs")
ADR_SCOPE_FILES = ("README.md", "CONTRIBUTING.md", "CLAUDE.md", "GLOSSARY.md")


def adr_numbers(text):
    """The ADR numbers `text` cites, in order of appearance, a list read whole."""
    found = []
    for match in ADR_CITE.finditer(text):
        found.extend(int(number) for number in
                     (match.group(1), *re.findall(r"[0-9]{4}", match.group(2))))
    return found


def _adr_cite(number):
    """An ADR citation of `number`, assembled so this file's own examples are
    never read as citations: the check scans the test tier, and a literal
    example here would be flagged as dangling."""
    return "AD" "R-%04d" % int(number)


def _adr_scope_files(root):
    """The files under `root` whose ADR citations are checked."""
    found = [path for folder in ADR_SCOPE_FOLDERS
             for path in (root / folder).rglob("*") if path.is_file()]
    found.extend(root / name for name in ADR_SCOPE_FILES if (root / name).is_file())
    plans = root / "docs" / "plans"
    return sorted(path for path in found
                  if plans not in path.parents and path.suffix not in {".pyc", ".pyo"}
                  and not any(part == "__pycache__" or part.endswith(".egg-info")
                              for part in path.parts))


def adr_problems(root):
    """The ADR problems under `root`, each a string naming what is wrong: a
    `docs/adr/` numeric prefix shared by more than one file, and a citation, in
    any file `_adr_scope_files` lists, of a number that matches no ADR file or
    more than one, named by its path. An ADR number is the leading digits of a
    `docs/adr/*.md` file name, so `INDEX.md` is not an ADR. `root` is a
    checkout, so the check runs as well on a synthetic tree."""
    from pathlib import Path

    root = Path(root)
    by_number = {}
    for path in sorted((root / "docs" / "adr").glob("*.md")):
        match = re.match(r"(\d+)", path.name)
        if match:
            by_number.setdefault(int(match.group(1)), []).append(path.name)
    problems = [f"ADR number {_adr_cite(number)} is shared by {', '.join(names)}"
                for number, names in sorted(by_number.items()) if len(names) > 1]
    for path in _adr_scope_files(root):
        text = path.read_text(encoding="utf-8", errors="ignore")
        for number in sorted(set(adr_numbers(text))):
            matches = len(by_number.get(number, []))
            if matches != 1:
                problems.append(
                    f"{path.relative_to(root)}: {_adr_cite(number)} matches "
                    + ("no ADR" if matches == 0 else f"{matches} ADRs"))
    return problems


def _newly_public_files(root):
    """The newly public set under `root`: `CLAUDE.md`, `GLOSSARY.md` and every
    file under `docs/adr/` and `docs/agents/`."""
    found = [root / name for name in ("CLAUDE.md", "GLOSSARY.md")]
    for folder in ("adr", "agents"):
        found.extend((root / "docs" / folder).rglob("*"))
    return sorted(path for path in found if path.is_file())


def _public_tier_files(root):
    """The files the public tier holds under `root`: every `*.py` and `*.md`
    under `src/`, `tests/` and `tools/` (the skill's `.md` files included),
    everything under `docs/skill-evals/`, `README.md`, `CONTRIBUTING.md`, the
    top-level `docs/*.md` and the newly public set. Build and cache folders are
    left out."""
    found = []
    for tier in ("src", "tests", "tools"):
        for pattern in ("*.py", "*.md"):
            found.extend((root / tier).rglob(pattern))
    found.extend(path for path in (root / "docs" / "skill-evals").rglob("*")
                 if path.is_file())
    found.extend(root / name for name in ("README.md", "CONTRIBUTING.md"))
    found.extend((root / "docs").glob("*.md"))
    found.extend(_newly_public_files(root))
    return sorted(path for path in set(found) if path.is_file()
                  and not any(part == "__pycache__" or part.endswith(".egg-info")
                              for part in path.parts))


_INDEX_ROW = re.compile(r"^\| `([^`]+)` \| `([^`]+)` \| (.+) \|$")
_INDEX_LINK = re.compile(r"\[[0-9]{4}\]\(([^)\s]+)\)")


def defined_symbols(source):
    """The dotted path of every class and function `source` defines, nested and
    async definitions included: `func`, `Class`, `Class.method`,
    `Class.method.inner`."""
    import ast

    found = set()

    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                found.add(".".join([*prefix, child.name]))
                walk(child, [*prefix, child.name])
            else:
                walk(child, prefix)

    walk(ast.parse(source), [])
    return found


def _index_row_problems(root, index, name, where, links):
    """The problems of one index row: its file, its symbol and its ADR links."""
    where_row = f"INDEX.md (`{name}` `{where}`)"
    path = root / name
    problems = []
    if not path.is_file():
        problems.append(f"{where_row}: the file does not exist")
    elif where != "module":
        try:
            symbols = defined_symbols(path.read_text(encoding="utf-8")) \
                if path.suffix == ".py" else set()
        except SyntaxError:
            problems.append(f"{where_row}: the file does not parse")
        else:
            if where not in symbols:
                problems.append(f"{where_row}: the file defines no {where}")
    targets = _INDEX_LINK.findall(links)
    if not targets:
        problems.append(f"{where_row}: the row links no ADR")
    problems.extend(f"{where_row}: {target} is not an ADR file"
                    for target in targets if not (index.parent / target).is_file())
    return problems


def adr_index_problems(root):
    """The problems with `docs/adr/INDEX.md` under `root`, each naming its row: a
    file that does not exist, a symbol the file does not define at that dotted
    path (a `module` row names no symbol), an ADR link that reaches no file, and
    a row that does not read as `` | `file` | `where` | links | ``."""
    from pathlib import Path

    root = Path(root)
    index = root / "docs" / "adr" / "INDEX.md"
    if not index.is_file():
        return ["docs/adr/INDEX.md does not exist"]
    problems = []
    for number, line in enumerate(index.read_text(encoding="utf-8").splitlines(), 1):
        if not line.startswith("| `"):
            continue
        row = _INDEX_ROW.match(line)
        if row is None:
            problems.append(f"INDEX.md line {number}: the row is malformed")
        else:
            problems.extend(_index_row_problems(root, index, *row.groups()))
    return problems


def _plan_code_grammar():
    """`tools/issue_references.py`, loaded by path: the one grammar both gates
    read."""
    import importlib.util
    from pathlib import Path

    path = Path(CHECKOUT) / "tools" / "issue_references.py"
    spec = importlib.util.spec_from_file_location("issue_references_grammar", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def plan_code_citations(root):
    """`path:line: text` for every plan-code citation in the public tier under
    `root`. Each file is read whole, so a group wrapped over two lines is one
    group."""
    grammar = _plan_code_grammar()
    found = []
    for path in _public_tier_files(root):
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8", errors="ignore")
        lines = text.split("\n")
        for start in grammar.plan_code_lines(text):
            number = text.count("\n", 0, start) + 1
            found.append(f"{rel}:{number}: {lines[number - 1].strip()[:100]}")
    return found


def _doc(*names):
    """The text of public pages, joined: each name is a path from the repository
    root, `README.md`, `CONTRIBUTING.md` or a page under `docs/`."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    return "\n".join((root / name).read_text(encoding="utf-8") for name in names)


def _manual_pages(root):
    """`README.md`, `CONTRIBUTING.md` and the top-level `docs/*.md`: the pages an
    absence guard over what the documentation says today reads together. A
    decision record is left out, since it describes the state it replaced."""
    return [root / "README.md", root / "CONTRIBUTING.md",
            *sorted((root / "docs").glob("*.md"))]


def _public_pages(root):
    """The pages under `root` the link and pointer guards read: the manual pages
    and the Markdown files of the newly public set. A page the tree lacks is
    left out, so a planted tree holds only the pages it plants."""
    pages = [*_manual_pages(root),
             *(path for path in _newly_public_files(root) if path.suffix == ".md")]
    return [page for page in pages if page.is_file()]


# The private set: what part B moves out of the public tree. A link into it,
# or a pointer to it in prose, is a defect of the public pages.
PRIVATE_SET = ("docs/plans", "LANDSCAPE.md", "research_notes", "reports",
               "prototypes", "transcripts")

# An absolute energy in hartree, which only a real job prints.
ABSOLUTE_ENERGY = re.compile(r"-[0-9]+\.[0-9]{5,} *(?:Eh|E_h|hartree)")

# What a pointer into the private set looks like in prose.
PRIVATE_POINTER = re.compile(
    r"docs/plans(?![\w-])|LANDSCAPE\.md|transcripts/|research_notes|prototypes/"
    r"|reports/")

# What a skill page must not point at besides the private set: the skill installs
# outside the repository, where a link into `docs/` or an ADR dangles.
_SKILL_POINTER = re.compile(
    r"docs/(?:adr|agents)(?![\w-])|GLOSSARY\.md|CLAUDE\.md")


def private_pointer_lines(root):
    """`path:line: text` for every line of the public pages under `root` that
    points into the private set, and of the skill's files that point into it,
    cite an ADR or name `docs/adr`, `docs/agents`, `CLAUDE.md` or `GLOSSARY.md`."""
    skill = sorted((root / "src" / "chemchi" / "skill").glob("*.md"))
    found = []
    for page in (*_public_pages(root), *skill):
        for number, line in enumerate(page.read_text(encoding="utf-8").splitlines(), 1):
            if PRIVATE_POINTER.search(line) or (
                    page in skill and (_SKILL_POINTER.search(line)
                                       or ADR_CITE.search(line))):
                found.append(f"{page.relative_to(root)}:{number}: {line.strip()[:80]}")
    return found


_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,}).*?^ {0,3}\1[ \t]*$", re.M | re.S)
_CODE_SPAN = re.compile(r"(`+)(?:(?!\1).)+?\1", re.S)
_INLINE_LINK = re.compile(r"!?\[(?:[^\[\]]|\[[^\[\]]*\])*\]\(\s*(?:<([^>\n]*)>|([^\s)]*))[^)\n]*\)")
_LINK_DEFINITION = re.compile(r"^ {0,3}\[[^\]\n]+\]:[ \t]*(?:<([^>\n]*)>|(\S+))", re.M)


def link_targets(text):
    """The link targets of a Markdown text that name a file: inline links,
    images and reference definitions, with code spans and fenced blocks
    left out, bare fragments, `http:`, `https:` and `mailto:` ignored and a
    `#fragment` cut off."""
    text = _FENCE.sub("", text)
    text = _CODE_SPAN.sub("", text)
    found = []
    for match in (*_INLINE_LINK.finditer(text), *_LINK_DEFINITION.finditer(text)):
        target = (match.group(1) if match.group(1) is not None else match.group(2)) or ""
        if not target or target.startswith("#") \
                or re.match(r"(?:https?|mailto):", target, re.I):
            continue
        found.append(target.split("#", 1)[0])
    return found


def link_problems(root, pages):
    """The problems with the relative links of `pages` under `root`: a target
    that does not exist, and a target in the private set."""
    from pathlib import Path

    root = Path(root).resolve()
    problems = []
    for page in pages:
        page = Path(page)
        for target in link_targets(page.read_text(encoding="utf-8")):
            where = (page.parent / target).resolve()
            try:
                inside = where.relative_to(root).as_posix()
            except ValueError:
                problems.append(f"{page.relative_to(root)}: {target} leaves the repository")
                continue
            if any(inside == name or inside.startswith(name + "/") for name in PRIVATE_SET):
                problems.append(f"{page.relative_to(root)}: {target} is in the private set")
            elif not where.exists():
                problems.append(f"{page.relative_to(root)}: {target} does not exist")
    return problems


# Every `##` heading of the README before it became a front door, and the file
# that holds it now.
README_HEADINGS = {
    "Install": "README.md",
    "ORCA, xtb and CREST are not included": "docs/licence-and-scope.md",
    "For agents: the shipped skill": "docs/agents-guide.md",
    "Status and attention flags": "docs/json-contract.md",
    "Exit codes": "docs/json-contract.md",
    "The JSON contract": "docs/json-contract.md",
    "Liveness: is the job running?": "docs/tui.md",
    "The TUI over ssh": "docs/tui.md",
    "Jobs on another machine": "docs/remote-jobs.md",
    "Working beside an agent": "docs/tui.md",
    "Saving a structure": "docs/workflows.md",
    "Reaction paths": "docs/workflows.md",
    "xtb and CREST": "docs/workflows.md",
    "A new job from an existing one": "docs/workflows.md",
    "Docking two jobs": "docs/workflows.md",
    "Changing a geometry": "docs/workflows.md",
    "Selecting groups of atoms": "docs/workflows.md",
    "Building a molecule": "docs/workflows.md",
    "Running and stopping": "docs/workflows.md",
    "Running CREST": "docs/workflows.md",
    "State cache": "docs/workflows.md",
    "Development": "CONTRIBUTING.md",
    "Command reference": "docs/commands.md",
}

MANUAL_PAGES = ("docs/commands.md", "docs/json-contract.md", "docs/tui.md",
                "docs/remote-jobs.md", "docs/workflows.md", "docs/agents-guide.md",
                "docs/licence-and-scope.md")


def heading_problems(texts):
    """The headings of `README_HEADINGS` missing from the file that holds
    them, given each file's text by path."""
    return [f"## {heading} is not a heading of {where}"
            for heading, where in README_HEADINGS.items()
            if f"\n## {heading}\n" not in "\n" + texts.get(where, "")]


_FRONT_DOOR_NEEDLES = (
    ("kem-chee", "the pronunciation"),
    ("uv tool install '.[tui]'", "the install command"),
    ("chemchi tui", "a path into the TUI"),
    ("chemchi show", "the agent path's `chemchi show --json`"),
    ("--json", "the agent path's `--json`"),
    ("exit 0", "the agent path's exit code"),
    ("chemchi skill install", "the shipped skill"),
    ("(docs/licence-and-scope.md)", "the licence link"),
    ("](docs/adr/)", "the link to the design decisions"),
    ("YARP", "the YARP paragraph"), ("Chemoton", "the Chemoton paragraph"))

# Patterns the front door must not hold: a star count, an image.
_FRONT_DOOR_FORBIDDEN = (
    (re.compile(r"\u2605|\bstars?\b", re.I), "a star count"),
    (re.compile(r"!\[[^\]]*\]\(|<img"), "an image"))


def front_door_problems(readme):
    """What the README, as the front door, lacks or holds that it must not."""
    lines = readme.splitlines()
    first = next((line for line in lines if line.strip() and not line.startswith("#")), "")
    problems = [f"the README is {len(lines)} lines, at most 100 are allowed"] \
        if len(lines) > 100 else []
    if "chemchi \u2014 computational chemistry from the terminal." not in first:
        problems.append("the first non-heading line is not the one-line description")
    problems += [f"the README lacks {what}" for needle, what in _FRONT_DOOR_NEEDLES
                 if needle not in readme]
    section = readme.partition("\n## ORCA, xtb and CREST are not included\n")[2] \
        .split("\n## ", 1)[0]
    if len([line for line in section.splitlines() if line.strip()]) != 2 \
            or "(docs/licence-and-scope.md)" not in section:
        problems.append("the licence is not two lines linking docs/licence-and-scope.md")
    problems += [f"the README does not link {page}" for page in (*MANUAL_PAGES, "CONTRIBUTING.md")
                 if f"]({page})" not in readme]
    problems += [f"the README holds {what}" for pattern, what in _FRONT_DOOR_FORBIDDEN
                 if pattern.search(readme)]
    return problems


def contributing_problems(text, gates):
    """What CONTRIBUTING.md lacks: the harness and each gate command, each
    label, the agent loop sentence and the standing rule for public issues."""
    problems = []
    if len(text.splitlines()) > 80:
        problems.append(f"CONTRIBUTING.md is {len(text.splitlines())} lines, at most 80")
    for command in ("tests/run_all.py --harness", *gates):
        if command not in text:
            problems.append(f"CONTRIBUTING.md lacks the command {command}")
    for link in ("](CLAUDE.md)", "](docs/agents/)"):
        if link not in text:
            problems.append(f"CONTRIBUTING.md lacks the link {link[1:]}")
    for label in ("ready-for-agent", "ready-for-human", "needs-triage", "needs-info",
                  "wayfinder:"):
        if label not in text:
            problems.append(f"CONTRIBUTING.md lacks the label {label}")
    if "agent loop" not in text:
        problems.append("CONTRIBUTING.md lacks the agent loop sentence")
    flat = " ".join(text.split())
    if not all(word in flat for word in ("thesis numbers", "unpublished systems",
                                          "home paths", "host names")):
        problems.append("CONTRIBUTING.md lacks the rule on thesis numbers, unpublished "
                        "systems, home paths and host names")
    return problems


def _ci_gates(root):
    """The gate commands of `.github/workflows/tests.yml` a contributor runs
    by hand: every `run` step but the installs and the extras validation."""
    workflow = (root / ".github" / "workflows" / "tests.yml").read_text()
    return [step["run"].strip() for step in _workflow_steps(workflow)
            if step.get("run") and not any(skip in step["run"] for skip in
                                            ("pip install", "check_extras"))]


def _pasted_help_blocks(readme):
    """The README's pasted `--help` blocks: `{"global": text}` for the one
    under `Pasted from --help.` plus one per `### `chemchi NAME`` command.
    Each text carries the block's final newline, so it compares to the
    parser's rendering byte for byte."""
    import re
    m = re.search(r"Pasted from `--help`\.\n\n```\n(.*?)\n```", readme, re.S)
    blocks = {} if m is None else {"global": m.group(1) + "\n"}
    for m in re.finditer(r"### `chemchi ([^`]+)`\n\n```\n(.*?)\n```", readme, re.S):
        blocks[m.group(1)] = m.group(2) + "\n"
    return blocks


def _first_help_difference(pasted, rendered):
    """A message naming the first line where a pasted block and the parser's
    rendering differ, so a failure can be fixed at once."""
    mine, theirs = pasted.split("\n"), rendered.split("\n")
    for number, (readme_line, parser_line) in enumerate(zip(mine, theirs), 1):
        if readme_line != parser_line:
            return f"line {number}: README {readme_line!r}, parser {parser_line!r}"
    return (f"the README's block has {len(mine)} lines, the parser's help "
            f"{len(theirs)}")


_LICENCE_TABLE = "## The clauses that bind chemchi"


def licence_page_problems(root):
    """The problems with the licence page under `root`, each a string naming
    what is wrong. It checks the ORCA licence reading's structure: its reading
    date and the EULA revision, and that every row of the clause table begins
    with its `§` reference. It does not pin the wording of a claim, so
    rewording the page keeps it green."""
    import re
    from pathlib import Path

    page = Path(root) / "docs" / "licence-and-scope.md"
    if not page.is_file():
        return ["docs/licence-and-scope.md is missing"]
    text = page.read_text(encoding="utf-8")
    # Reflowing a paragraph must not fail the guard: match the words with
    # every run of whitespace collapsed, not only as they were wrapped.
    flat = " ".join(text.split())
    problems = []
    for needle, what in (
            ("2026-10-24", "the reading date 2026-10-24"),
            ("June 2025", "the June 2025 EULA revision"),
            ("ORCA 6.1.1", "the ORCA release the EULA shipped with"),
            ("not legal advice", "that this is a reading, not legal advice")):
        if needle not in flat:
            problems.append(f"the page does not name {what}")

    section = text.partition(_LICENCE_TABLE)[2].split("\n## ", 1)[0]
    if not section:
        problems.append(f"the page has no '{_LICENCE_TABLE[3:]}' section")
    else:
        rows = [line.strip() for line in section.splitlines()
                if line.strip().startswith("|")]
        # The first two rows are the header and its separator; every row after
        # them is a clause.
        clause_rows = rows[2:]
        if len(clause_rows) < 10:
            problems.append(
                f"the clause table has {len(clause_rows)} clause rows, not the "
                "clauses the reading records")
        for row in clause_rows:
            first = row.lstrip("|").split("|", 1)[0].strip()
            if not first.startswith("§"):
                problems.append(
                    f"a clause-table row begins without a § reference: {row}")

    questions = text.partition("## Open questions")[2].split("\n## ", 1)[0]
    numbered = [line for line in questions.splitlines()
                if re.match(r"\d+\.\s", line.strip())]
    if len(numbered) != 6:
        problems.append(
            f"the open questions are {len(numbered)}, not the six a person must settle")
    return problems


_ORCA_DOWNLOAD_HOSTS = ("orcaforum.kofo.mpg.de", "faccts.de", "mpi-kofo.mpg.de")


_ORCA_INSTALL_COMMAND = (
    r"\b(?:apt(?:-get)?|dnf|yum|brew|conda|pip3?|wget|curl|git\s+clone|tar|"
    r"install|bash|sh|zsh|fish|pwsh|powershell|python3?)\b")


_ORCA_WORD = (r"(?<![A-Za-z0-9])orca(?![A-Za-z0-9_])"
              r"|(?<![A-Za-z0-9])orca(?=[-_](?:[0-9]|\{))"
              r"|(?<=\$)\{?orca(?!MON|_ENV)\}?")


_PROSE_SUFFIXES = {".md", ".rst", ".txt"}


_PYTHON_SUFFIXES = {".py", ".pyi"}


_ORCA_STARTERS = (
    r"(?:pip3?\s+(?:install|download|wheel|uninstall)\b"
    r"|conda\s+(?:(?:install|create|update)\b"
    r"|env\s+(?:create|update|remove|list|export)\b|env\s+-"
    r"|run\s+(?:\S+\s+)*(?:pip3?|python3?|bash|sh)\b)"
    r"|(?:apt(?:-get)?|dnf|yum|brew)\s+"
    r"(?:install|localinstall|reinstall|upgrade|create|update|remove)\b"
    r"|(?:wget|curl)\s+(?:-\S|--\S|\w+://|\S*/\S*|"
    r"\S*(?:orca[_0-9.-]|\.tar|\.tgz|\.txz)|['\"]?\$\S*)"
    r"|git\s+clone\b"
    r"|(?:bash|sh|zsh|fish|pwsh|powershell)\s+(?:-c\b|-|--|<\(|\S+\.sh\b)"
    r"|python3?\s+(?:-c\b|-m\b|-|--|\S+\.py\b))")


_ORCA_RUNNER = (
    r"(?:^|_)(?:run|exec|spawn|system|popen|shell|call|check|subprocess)(?:$|_)")


_ORCA_FSTRING = (
    r"\b[rRbBuUfF]*f[rRbBuUfF]*(?:['\"])\s*\{\s*"
    r"(?:[A-Za-z_]\w*\s*\.\s*)*"
    r"(?:pip3?|python3?|executable|conda|apt(?:-get)?|dnf|yum|brew|wget|curl|"
    r"tar|bash|sh|zsh|fish|pwsh|powershell)(?:_\w+)?\s*\}\s*"
    r"(?:-m\s+pip3?\s+(?:install|download)\b|(?:install|download)\b)")


def _python_code_rows(text):  # noqa: C901, PLR0915
    """The text of each 1-based line of Python `text` that belongs to a
    command, or `None` when the text is not Python this tokenizer can read.

    A logical line is a command when a string in it starts with a command
    word or a shell interpreter, or when it calls something that runs a
    process; a command split over a backslash or brackets is still one line.
    A docstring, a comment, a help text or an error message is prose. Every
    line of a command carries the whole command, so a command and its ORCA
    argument on different lines still read as one."""
    import ast
    import io
    import re
    import tokenize

    skip = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT,
            tokenize.DEDENT, tokenize.ENCODING, tokenize.ENDMARKER}
    strings = {tokenize.STRING}
    for name in ("FSTRING_START", "FSTRING_MIDDLE", "FSTRING_END"):
        if hasattr(tokenize, name):
            strings.add(getattr(tokenize, name))
    starter = re.compile(r"^\s*(?:\$\s*)?" + _ORCA_STARTERS, re.IGNORECASE)
    runner = re.compile(_ORCA_RUNNER, re.IGNORECASE)
    command = re.compile(_ORCA_INSTALL_COMMAND, re.IGNORECASE)
    orca = re.compile(_ORCA_WORD, re.IGNORECASE)
    fstring_command = re.compile(_ORCA_FSTRING, re.IGNORECASE)

    def lines_of(token):
        value = token.string
        if token.type == tokenize.STRING:
            try:
                value = ast.literal_eval(value)
            except (SyntaxError, ValueError):
                value = re.sub(r"^[rRbBuUfF]{0,3}(?:'''|\"\"\"|'|\")", "", value)
                value = re.sub(r"(?:'''|\"\"\"|'|\")$", "", value)
        else:
            # An f-string's middle carries escapes, not the line breaks the
            # finished string will have.
            value = value.replace("\\n", "\n")
        if isinstance(value, bytes):
            value = value.decode("utf-8", "replace")
        return str(value).splitlines() or [""]

    tar_prose = {"the", "that", "data", "file", "failed", "format", "folder",
                 "filed", "tar", "to", "and", "at", "has", "was", "all", "job",
                 "jobs", "output", "outputs", "up", "it", "or", "for", "after",
                 "of", "on", "in", "as", "is", "by", "we", "you"}

    def is_tar_command(segment, pipeline=False):
        """A short tar flag word with an operation letter anywhere, and either
        an archive or compression letter, two letters or fewer, a later
        `-f`/`--file`, or a pipe feeding it. A word that reads as English is
        not a flag word."""
        match = re.match(
            r"^tar\s+(--?[A-Za-z][\w-]*|[A-Za-z]{1,6})(?:\s|$)(.*)$",
            segment, re.IGNORECASE)
        if not match:
            return False
        flag, rest = match.group(1), match.group(2)
        if flag.startswith("-"):
            return True
        if flag.lower() in tar_prose:
            return False
        if not re.search(r"[cxtrudA]", flag):
            return False
        return bool(pipeline
                    or "f" in flag.lower()
                    or re.search(r"[zjJ]", flag)
                    or len(flag) <= 2
                    or re.search(r"(?:^|\s)(?:-f\b|--file\b)", rest))

    def starts_command(line):  # noqa: C901, PLR0915
        """The line, trimmed of a prompt, `sudo`, `VAR=…` prefixes, a path to
        the command and a shell prefix, starts with an install command."""
        line = line.replace("<(", "$(")
        # A shell command is lowercase; a help text that starts "Cat" or "SSH"
        # is prose.
        data = re.compile(
            r"^(?:cat|xz|xzcat|unxz|gunzip|gzip|zcat|gzcat|bzcat|bzip2|"
            r"bunzip2|pbzip2|pigz|lzma|unlzma|lz4|lz4cat|unlz4|zstd|unzstd|"
            r"zstdcat|7z|pv|openssl|dd|tee|curl|wget|ssh)\b")

        def feeds_tar(piece):  # noqa: C901, PLR0912, PLR0915
            # A producer may be called by a path (`/usr/bin/cat`), in the line
            # or inside an ssh remote command.
            piece = re.sub(r"^(?:\.{0,2}/)?(?:[^\s/]+/)+", "", piece)
            if starter.match(piece):
                return True
            match = data.match(piece)
            if not match:
                return False
            ssh = re.match(r"^ssh\s+(.+)$", piece)
            if ssh:
                # Skip ssh's options (and the value of those that take one),
                # then test its remote command as the producer. Options come
                # before and after the host, so the host is the first word
                # left after the first run of options, and the command starts
                # at the first word left after the second run.
                # A shell reads the remote command with its quotes, so split
                # it the way a shell does: a quoted word keeps its spaces, and
                # each word says whether a quote opened it, so `FOO="a b"` and
                # `"a b"` are told apart.
                def shell_words(text):  # noqa: C901
                    words = []
                    word = []
                    opened = False
                    quoted = False
                    quote = ""
                    escaped = False
                    for character in text:
                        if escaped:
                            word.append(character)
                            escaped = False
                        elif quote:
                            if character == quote:
                                quote = ""
                            elif character == "\\" and quote == '"':
                                escaped = True
                            else:
                                word.append(character)
                        elif character in "'\"":
                            quoted = quoted or not opened
                            opened = True
                            quote = character
                        elif character == "\\":
                            opened = True
                            escaped = True
                        elif character.isspace():
                            if opened:
                                words.append(("".join(word), quoted))
                                word, opened, quoted = [], False, False
                        else:
                            word.append(character)
                            opened = True
                    if opened:
                        words.append(("".join(word), quoted))
                    return words

                spelled = shell_words(ssh.group(1))
                tokens = [word for word, quoted in spelled]
                # The short options that take a value, as OpenSSH documents
                # them. A value may be attached to its letter (`-p2222`,
                # `-oStrictHostKeyChecking=no`) or be the next word (`-p 2222`).
                takes_value = set("bcDEeFIiJLlOoPpQRSWwB")

                def after_options(index):
                    while index < len(tokens):
                        flag = tokens[index]
                        if flag == "--":
                            return index + 1
                        if not flag.startswith("-") or flag == "-":
                            return index
                        index += 1
                        if flag.startswith("--"):
                            continue
                        for position, letter in enumerate(flag[1:]):
                            if letter not in takes_value:
                                continue
                            if position + 1 == len(flag) - 1:
                                index += 1  # the next word is the value
                            break  # otherwise the rest is the attached value
                    return index

                index = after_options(0)
                if index < len(tokens):
                    index = after_options(index + 1)  # skip the host
                    words = [(word, quoted)
                             for word, quoted in spelled[index:] if word]
                    # `sudo`, `env`, `command`, `exec` and `VAR=…` prefixes
                    # are not part of the command the producer sees. Each
                    # wrapper has short options that take a value, and long
                    # ones either attached (`--user=root`) or apart
                    # (`--user root`); `env -S`'s value is the command itself.
                    prefix_options = {
                        "sudo": (set("augpCrtUTRD"),
                                 {"--user", "--group", "--prompt",
                                  "--close-from", "--host", "--role", "--type",
                                  "--other-user", "--command-timeout",
                                  "--chroot", "--chdir"}),
                        "env": (set("uC"), {"--unset", "--chdir", "--argv0"}),
                        "command": (set(), set()),
                        "exec": (set("a"), set()),
                    }

                    def is_wrapper(word):
                        return re.match(r"^[A-Za-z_]\w*=", word) or (
                            word in prefix_options)

                    while words:
                        word, quoted = words[0]
                        head = word.split()
                        if quoted and " " in word and head and is_wrapper(
                                head[0]):
                            # A wholly quoted remote command is one word; read
                            # the words it holds.
                            words = shell_words(word) + words[1:]
                            continue
                        if re.match(r"^[A-Za-z_]\w*=", word):
                            # A whole assignment, whose value may have spaces.
                            words = words[1:]
                            continue
                        if word not in prefix_options:
                            break
                        letters, longs = prefix_options[word]
                        words = words[1:]
                        while words and words[0][0].startswith("-"):
                            flag = words[0][0]
                            if flag == "--":
                                words = words[1:]
                                break
                            words = words[1:]
                            if flag.startswith("--"):
                                if "=" not in flag and flag in longs and words:
                                    words = words[1:]
                                continue
                            for position, letter in enumerate(flag[1:]):
                                if letter not in letters:
                                    continue
                                if position + 1 == len(flag) - 1 and words:
                                    words = words[1:]
                                break
                    command = " ".join(word for word, quoted in words)
                    if command and not command.startswith("-"):
                        return feeds_tar(command)
                # No remote command, or one that starts with a flag: let the
                # shell checks below see the flags.
            if re.match(r"^\S+\s+orca\s*$", piece, re.IGNORECASE):
                return True
            if re.match(r"^\S+\s+(?:\S*/\S*orca|\.\S*orca)\b", piece,
                        re.IGNORECASE):
                return True
            rest = piece[match.end():]
            # A lowercase orca.<anything> names the archive; an uppercase
            # ORCA.<word> in a help text is a sentence, not a file.
            if re.search(r"(?<![A-Za-z0-9])orca\.\w+", rest):
                return True
            # A capitalised ORCA.<word> is a file when it is the producer's
            # first argument and nothing prose follows it; with a word after
            # it ("ORCA.out files") it is prose.
            words = rest.strip().split(None, 1)
            first = words[0] if words else ""
            after = words[1] if len(words) > 1 else ""
            name = r"(?:[Oo][Rr][Cc][Aa]|orca)\.\w+"
            if re.match(r"^[\w-]+=" + name + r"$", first):
                return True
            if re.match(r"^" + name + r"$", first) and (
                    not after or re.match(r"^(?:-|2>|\||<)", after)
                    or re.match(r"^" + name + r"\b", after)):
                return True
            # The path must be the producer's first argument; a path later in
            # the text (a help string's "see ./runs") does not feed tar.
            first = rest.strip().split(None, 1)[0] if rest.strip() else ""
            if re.match(r"^(?:\.{1,2}/|~/|/)\S", first):
                return True
            archives = (r"(?:tar|tgz|txz|gz|xz|bz2|zst|zip|7z|lz4|lzma|tzst|"
                        r"tbz2?|tlz)")
            return bool(re.search(
                r"(?:\s-\S|\w+://|\$\S|"
                r"\." + archives + r"\b|"
                r"orca(?:[_0-9-]|\." + archives + r"|\d))", rest,
                re.IGNORECASE))

        after_pipe = False
        previous = ""
        for piece in re.split(r"(\|\||&&|;|\||\$\()", line):
            if piece in ("|", "||", "&&", ";", "$("):
                # A pipe feeds tar only when the piece before it produces data;
                # `ORCA outputs | Tar each job` is prose, and so is
                # `Cat the ORCA output | Tar them` without a flag or path.
                after_pipe = (piece == "|" and bool(previous)
                              and feeds_tar(previous))
                continue
            segment = piece.strip()
            # sudo and VAR=… prefixes may sit on any piece, not only the line.
            segment = re.sub(r"^(?:\$\s*)?(?:sudo\s+)+", "", segment)
            segment = re.sub(r"^(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)+", "",
                             segment)
            segment = re.sub(r"^(?:\.{0,2}/)?(?:[^\s/]+/)+", "", segment)
            if is_tar_command(segment, after_pipe) or starter.match(segment):
                return True
            previous = segment
            after_pipe = False
        return False

    def calls_runner():
        for index, token in enumerate(group):
            if (token.type == tokenize.NAME and runner.search(token.string)
                    and index + 1 < len(group)
                    and group[index + 1].type == tokenize.OP
                    and group[index + 1].string == "("):
                return True
        return False

    parts = {}
    group = []
    rows = set()

    def token_lines(token):
        # Number a command by the raw source line that holds it, not by its
        # position in the decoded value: an escaped \n adds a decoded line
        # without adding a file line, and a backslash continuation removes one.
        rows = []
        for index, raw in enumerate(token.string.splitlines() or [token.string]):
            for line in raw.replace("\\n", "\n").splitlines():
                line = line.strip().strip("'\"")
                if starts_command(line) or orca.search(line):
                    rows.append((token.start[0] + index, line))
                    break
        return rows

    def finish():  # noqa: C901
        if not group:
            return
        if all(token.type in strings for token in group):
            group.clear()
            rows.clear()
            return
        text = " ".join(token.string for token in group)
        literals = [line for token in group if token.type in strings
                    for line in lines_of(token)]
        commandish = any(starts_command(line) for line in literals)
        if not commandish:
            # A command split over adjacent literals (`['pip', 'install',
            # 'orca']`) starts with its command when the literals are joined.
            commandish = starts_command(" ".join(literals))
        if not commandish:
            commandish = bool(fstring_command.search(text))
        if not commandish:
            # A call that runs a process is a command even when a prefix
            # keeps the command word away from the start of its string.
            commandish = (calls_runner()
                          and bool(command.search(text) and orca.search(text)))
        if commandish:
            joined = text
            # Name the string lines that hold the command or the ORCA
            # argument, not the parentheses that wrap them.
            report = set()
            for token in group:
                if token.type not in strings:
                    continue
                for row, line in token_lines(token):
                    if starts_command(line) or orca.search(line):
                        report.add(row)
            for row in report or rows:
                parts.setdefault(row, []).append(joined)
        group.clear()
        rows.clear()

    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type in skip:
                if token.type in (tokenize.NEWLINE, tokenize.INDENT,
                                  tokenize.DEDENT, tokenize.ENDMARKER):
                    finish()
                continue
            group.append(token)
            rows.update(range(token.start[0], token.end[0] + 1))
        finish()
        return {row: " ".join(pieces) for row, pieces in parts.items()}
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return None


def source_licence_problems(root):  # noqa: C901, PLR0912
    """The §3a problems in the text files under `root`, each naming the file,
    the line and the clause: an ORCA download host anywhere, or an install
    command and the word ORCA on one line of code. A Python comment or a
    docstring, prose in a Markdown file, and a shell comment are prose, not
    code; `chemchi` is not the word ORCA, so a line that merely names the tool
    is not a match either."""
    import re
    from pathlib import Path

    host = re.compile("|".join(re.escape(h) for h in _ORCA_DOWNLOAD_HOSTS),
                      re.IGNORECASE)
    command = re.compile(_ORCA_INSTALL_COMMAND, re.IGNORECASE)
    orca = re.compile(_ORCA_WORD, re.IGNORECASE)
    fence = re.compile(r"^(?:```|~~~)")
    problems = []
    for path in sorted(Path(root).rglob("*")):
        if not path.is_file() or path.suffix in {".pyc", ".pyo"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        rel = path.relative_to(root)
        suffix = path.suffix.lower()
        python_rows = (_python_code_rows(text)
                       if suffix in _PYTHON_SUFFIXES else None)
        in_fence = False
        for number, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if suffix in _PROSE_SUFFIXES:
                if fence.match(stripped):
                    in_fence = not in_fence
                    continue
                if in_fence or line.startswith(("    ", "\t")):
                    code_texts = [] if stripped.startswith("#") else [line]
                else:
                    # A backtick span is code even in prose: a skill file
                    # tells the agent to run what it quotes.
                    code_texts = re.findall(r"`([^`]+)`", line)
            elif suffix in _PYTHON_SUFFIXES:
                if python_rows is None:
                    code_texts = [line]
                else:
                    code_texts = ([python_rows[number]]
                                  if number in python_rows else [])
            else:
                code_texts = [] if stripped.startswith("#") else [line]
            found = host.search(line)
            if found:
                problems.append(
                    f"{rel}:{number}: §3a: {found.group(0)} is an ORCA download host")
                continue
            for code_text in code_texts:
                if command.search(code_text) and orca.search(code_text):
                    problems.append(
                        f"{rel}:{number}: §3a: an install command names ORCA")
                    break
    return problems


_ELF_OR_MACHO = (b"\x7fELF", b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe",
                 b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe",
                 b"\xbe\xba\xfe\xca")


def distribution_problems(members, licence):
    """The problems with the built distribution's `members`, a mapping of kind
    (sdist, wheel) to a mapping of member name to its bytes: a missing licence
    text, a job output, a transcript, a member named after ORCA, xtb or CREST,
    or an executable binary."""
    problems = []
    for kind, files in sorted(members.items()):
        if not any(payload == licence for payload in files.values()):
            problems.append(f"the {kind} does not carry the LICENSE text")
        for name, payload in sorted(files.items()):
            rel = name.replace("\\", "/")
            lower = rel.lower()
            if lower.endswith((".out", ".log", ".hess", ".gbw")):
                problems.append(
                    f"the {kind} carries {name}, a job output the EULA calls DATA")
            if "transcripts" in rel.split("/"):
                problems.append(f"the {kind} carries {name}, a session transcript")
            base = rel.rsplit("/", 1)[-1].lower()
            if base in {"orca", "xtb", "crest",
                        "orca.exe", "xtb.exe", "crest.exe"}:
                problems.append(
                    f"the {kind} carries {name}, named after a program it must not ship")
            if payload.startswith(_ELF_OR_MACHO):
                problems.append(f"the {kind} carries {name}, an executable binary")
    return problems


def _distribution_members(root):
    """Build the sdist and wheel from a temporary copy of every tracked file in
    `root` and return (members by kind, LICENSE bytes, build output). Copying
    the tracked tree, not a hand-picked few inputs, keeps a `MANIFEST.in` and
    the packaging config's own defaults in the build the guard inspects.
    Building the copy leaves the checkout and its tree hash untouched."""
    import shutil
    import tarfile
    import tempfile
    import zipfile
    from pathlib import Path

    root = Path(root)
    licence = (root / "LICENSE").read_bytes()
    with tempfile.TemporaryDirectory(prefix="chemchi_dist_") as tmp:
        copy = Path(tmp)
        listing = subprocess.run(
            ["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True, env=child_environment())
        for name in listing.stdout.decode("utf-8", "surrogateescape").split("\0"):
            source = root / name
            if not name or not source.is_file():
                # A tracked file deleted but not yet committed is absent from
                # the tree a build would see, so it is absent from this copy
                # too; a deleted file is not a reason for a traceback.
                continue
            target = copy / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        done = subprocess.run(
            [sys.executable, "-m", "build", "--no-isolation", "--sdist", "--wheel"],
            cwd=copy, capture_output=True, text=True, timeout=600, env=child_environment())
        output = (done.stdout + done.stderr).strip()
        if done.returncode != 0:
            return None, licence, output
        sdists = sorted((copy / "dist").glob("*.tar.gz"))
        wheels = sorted((copy / "dist").glob("*.whl"))
        if len(sdists) != 1 or len(wheels) != 1:
            return None, licence, f"build left {len(sdists)} sdist(s) and {len(wheels)} wheel(s)"
        with tarfile.open(sdists[0]) as archive:
            source = {member.name: archive.extractfile(member).read()
                      for member in archive.getmembers() if member.isfile()}
        with zipfile.ZipFile(wheels[0]) as archive:
            wheel = {name: archive.read(name) for name in archive.namelist()
                     if not name.endswith("/")}
        return {"sdist": source, "wheel": wheel}, licence, output


def test_the_tui_shows_the_stale_skill_line_at_start():
    print("\n#136: the TUI shows the stale-skill line on its status line at start")
    import asyncio
    import tempfile
    from pathlib import Path

    from chemchi.cli import build_parser
    from chemchi.cli.commands import tui as tui_command
    from chemchi.tui.app import MonitorApp

    async def drive(root):
        # The app is built the way `chemchi tui` builds it: with the files the
        # command hands it.
        files = tui_command.skill_files(build_parser().parse_args(["tui"]))
        app = MonitorApp(root, liveness="mtime", notify_mode="off", skill_files=files)
        async with app.run_test(size=(180, 50)) as pilot:
            await pilot.pause(0.15)
            shown = app.query_one("#job_table").border_subtitle or ""
            severity = (app._status_message or ("", ""))[1]
            resting = app.sub_title
        return shown, severity, resting

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        home = base / "home"
        home.mkdir()
        root = home / "tree"
        root.mkdir()
        _water_job(root, "water")
        _write_installed_skill(home / ".claude" / "skills" / "chemchi", version="0.0.1")
        with _skill_home(home, base / "state_stale"):
            shown, severity, resting = asyncio.run(drive(root))
        line = _skill_version_line("~/.claude/skills/chemchi", "0.0.1")
        check("with a stale copy the version-gap line is on the status line at start",
              line in shown, shown)
        check("the notice uses the warning severity", severity == "warning", severity)
        check("the resting status line still names the root",
              resting == str(root.resolve()), resting)

        current = base / "current_home"
        current.mkdir()
        current_root = current / "tree"
        current_root.mkdir()
        _water_job(current_root, "water")
        _write_installed_skill(current / ".claude" / "skills" / "chemchi")
        with _skill_home(current, base / "state_current"):
            shown, severity, resting = asyncio.run(drive(current_root))
        check("with a current copy the status line at start is the root alone",
              shown == str(current_root.resolve()) and severity == "", shown)


def test_chemchi_tui_hands_the_app_the_skill_files_and_an_app_without_them_shows_no_line():
    print("\nthe command starts the TUI with the shipped skill files; without them there is no line")
    import asyncio
    import tempfile
    from pathlib import Path

    from chemchi.cli import build_parser, skill
    from chemchi.cli.commands import tui as tui_command
    from chemchi.tui import app as tui_app

    async def shown_without_files(root):
        app = tui_app.MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await pilot.pause(0.15)
            return app.query_one("#job_table").border_subtitle or ""

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        home = base / "home"
        home.mkdir()
        root = home / "tree"
        root.mkdir()
        _water_job(root, "water")
        _write_installed_skill(home / ".claude" / "skills" / "chemchi", version="0.0.1")
        handed = []
        real_run = tui_app.run
        tui_app.run = lambda root, args=None, skill_files=None: handed.append(skill_files)
        try:
            with _skill_home(home, base / "state"):
                args = build_parser().parse_args(["--root", str(root), "tui"])
                answer = tui_command.start_tui(tui_command.TuiRequest(
                    opts=tui_command.read_common(args), tui_root=None, terminal=True, args=args))
                shown = asyncio.run(shown_without_files(root))
        finally:
            tui_app.run = real_run
        check("the command starts the application", answer.code == 0 and len(handed) == 1,
              f"{answer} {len(handed)}")
        check("it hands over every file this chemchi ships, the reference included",
              handed and handed[0] == skill.all_files(build_parser()), f"{sorted(handed[0] or {})}")
        check("an app built without them shows no stale-skill line",
              "0.0.1" not in shown, shown)
        with _skill_home(home, base / "state_off"):
            os.environ["CHEMCHI_NO_SKILL_CHECK"] = "1"
            check("with the check turned off the command hands over nothing",
                  tui_command.skill_files(args) is None, "")


def test_the_skill_names_every_command():
    print("\nthe skill names every command, and only commands that exist")
    from chemchi.cli import build_parser, subcommands
    body = skill_body()
    registered = set(subcommands(build_parser()))
    mentioned = _skill_mentions(body)
    check("every registered command appears in the hand-written body",
          registered <= mentioned, f"missing {sorted(registered - mentioned)}")
    check("every `chemchi <word>` in it is a registered command",
          mentioned <= registered, f"unknown {sorted(mentioned - registered)}")


def test_the_skill_examples_run():
    print("\nevery example in the skill runs, with the exit code it states")
    check("the skill has runnable examples", len(_skill_examples(skill_body())) >= 5,
          f"{len(_skill_examples(skill_body()))}")
    with _Tree() as t:
        # Only jobs with nothing wrong, so an example's exit states the
        # command's behaviour rather than the tree's contents. The displace
        # recipe needs a job whose final Hessian has a normal mode and a
        # `<stem>.hess`, so the harness supplies `modes_all` for JOB.
        clean = t.root.parent / "clean"
        clean.mkdir()
        for name in ("opt_done", "scan_profile", "ts"):
            os.rename(t.root / name, clean / name)
        _displace_job(clean)
        (clean / "modes_all" / "job.hess").write_text("hessian\n")
        examples = _skill_examples(
            skill_body(), {**_SKILL_PLACEHOLDERS, "JOB": "modes_all",
                           "DIR": str(clean / "escape_draft")})
        saved_state = os.environ.get("XDG_STATE_HOME")
        os.environ["XDG_STATE_HOME"] = str(clean.parent / "state")
        try:
            for line, argv, expected in examples:
                try:
                    code, out, err = run_chemchi(["--root", str(clean), "--liveness", "process", *argv])
                except Exception as exc:  # a raise is the failure being tested
                    check(f"`{line}` runs", False, repr(exc))
                    continue
                check(f"`{line}` exits {expected}", code == expected, f"exit {code}: {(out + err)[:300]}")
        finally:
            if saved_state is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved_state


def test_every_inline_skill_command_passes_argument_checking():  # noqa: PLR0915
    print("\nevery inline `chemchi` command in the shipped skill runs past argument checking")
    import re

    from chemchi.shared import skillcheck

    # The classifier is pinned directly: no command-level observable sees why
    # an answer counts as a usage error, only whether it does.
    cases = [
        (2, "usage: chemchi wait ...\nchemchi wait: error: --until is required", True),
        (2, "chemchi: error: unrecognized arguments: --nope", True),
        (2, "chemchi: error: the following arguments are required: JOB", True),
        (2, "chemchi: error: argument --scan-distance: expected 4 arguments", True),
        (2, "chemchi: error: argument --draft: expected one argument", True),
        (2, "chemchi: --until COND is required without --report", True),
        (2, "chemchi: no such job 'opt_done'", False),
        (2, "chemchi: no chemchi TUI is running for this user", False),
        (1, "usage: chemchi ...", False),
    ]
    wrong = [(code, text) for code, text, expected in cases
             if _skill_usage_failure(code, text) is not expected]
    check("the usage classifier tells a usage error from a semantic refusal",
          not wrong, f"{wrong}")

    # The extractor is pinned directly too: no command's answer shows how its
    # span was split, and the turn-1 line carries three chained commands.
    turn_one = next(span for span in re.findall(r"`([^`]+)`", _skill_prose(skillcheck.files()["explore.md"]))
                    if "mkdir -p PARTNER_A-PARTNER_B" in span)
    turn_one_commands = _skill_inline_commands(f"`{turn_one}`")
    check("the extractor splits explore.md's turn-1 line into its three commands",
          [command.split()[0] for command in turn_one_commands]
          == ["new", "new", "focus"],
          f"{turn_one_commands}")
    redirected = _skill_inline_commands(
        "`mkdir -p out && chemchi show JOB > geometry.xyz; chemchi tail JOB --grep REGEX`")
    check("the extractor keeps neither a shell operator nor a redirect in an argument",
          redirected == ["show JOB", "tail JOB --grep REGEX"],
          f"{redirected}")

    files = skillcheck.files()
    check("the inline commands come from all fifteen hand-written files",
          len(files) == 15, f"{sorted(files)}")
    extracted = set()
    for text in files.values():
        extracted.update(_skill_inline_commands(text))
    runs = extracted - set(_SKILL_EXCLUDED)
    check("every extracted command is either run or named in the exclusion table",
          extracted == runs | set(_SKILL_EXCLUDED), f"{sorted(extracted - runs - set(_SKILL_EXCLUDED))}")
    check("the exclusion table names nothing the skill does not write",
          set(_SKILL_EXCLUDED) <= extracted,
          f"{sorted(set(_SKILL_EXCLUDED) - extracted)}")
    uncovered = {signature: sorted(_skill_unfilled_placeholders(signature.split()))
                 for signature in runs}
    uncovered = {signature: names for signature, names in uncovered.items() if names}
    check("the placeholder table covers every placeholder a run command uses",
          not uncovered, f"{uncovered}")
    # A value is not a placeholder: `SMILES_B` is `C`, which is also a key, and
    # the mapped reaction holds `C` atoms. Both must reach the command whole.
    values = {name: _skill_fill([name]) for name in ("SMILES_B", "REACTION")}
    check("a placeholder's value is not substituted again",
          all(values[name] == [_SKILL_PLACEHOLDERS[name]] for name in values),
          f"{values}")

    with _Tree() as t:
        base = t.root.parent
        binaries = base / "bin"
        _fake_program(binaries, "xtb")
        saved = {key: os.environ.get(key)
                 for key in ("PATH", "CHEMCHI_SSH", "HOME")}
        os.environ["PATH"] = str(binaries) + os.pathsep + os.environ.get("PATH", "")
        # `connect` opens ssh; a failing stand-in keeps the test off the network.
        os.environ["CHEMCHI_SSH"] = "/bin/false"
        # `skill install` writes under `~/.claude` and prunes what it finds;
        # the loop's own HOME keeps the person's installed skill out of reach.
        home = base / "home"
        home.mkdir()
        os.environ["HOME"] = str(home)
        try:
            for number, signature in enumerate(sorted(runs)):
                work = t.root / "_skill_work" / f"{number:03d}"
                work.mkdir(parents=True)
                (work / "partners").mkdir()
                (work / "structure.xyz").write_text(
                    "3\nskill structure\n"
                    "O 0.000 0.000 0.000\nH 0.000 0.000 0.960\nH 0.000 0.900 -0.300\n")
                argv = _skill_fill(signature.split())
                previous = os.getcwd()
                os.chdir(work)
                try:
                    try:
                        code, out, err = run_chemchi([*t.args, *argv])
                    except Exception as exc:  # a raise is the failure being tested
                        check(f"`chemchi {signature}` runs", False, repr(exc))
                        continue
                finally:
                    os.chdir(previous)
                check(f"`chemchi {signature}` is not refused by argument checking",
                      not _skill_usage_failure(code, out + err),
                      f"exit {code}: {(out + err)[:300]}")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


_SEQUENCE_PLACEHOLDERS = {
    **_SKILL_PLACEHOLDERS, "A": "A", "B": "B", "REACTION": "reaction",
    "FOLDER": ".", "SMILES": "CCO", "SMILES_A": "CCO", "SMILES_B": "C=O",
    "NAME": "water",
}


# The metasyntax `--atoms ...` has no placeholder name; a sequence line that
# writes it is replaced whole by the same line with atom labels of the
# molecules the table above builds (ethanol, and formaldehyde as partner B).
_SEQUENCE_ATOMS = {
    "chemchi propose partners/A --enumerate --atoms ...":
        "chemchi propose partners/A --enumerate --atoms a1 a2",
    "chemchi propose partners/PARTNER_A partners/PARTNER_B --enumerate --atoms ...":
        "chemchi propose partners/PARTNER_A partners/PARTNER_B --enumerate "
        "--atoms a2 b0 b1",
}


def _sequence_command(line):
    """(shell text, expected exit, unbound words) of a sequence line: its
    placeholders filled from `_SEQUENCE_PLACEHOLDERS`, the expected exit from
    an `exit N` in its comment (0 without one), as `_skill_examples` reads it,
    and whatever stays unbound. A comment starts at a `#` after whitespace, so
    the `#` of a quoted `'C#N'` is not one. A quoted word, in single or double
    quotes, is filled only when it is a placeholder whole (`'SMILES'`); any
    other quoted text is a literal the author wrote (`'C=O'`) and reaches the
    command unchanged. An unquoted word is read for placeholders, so an
    unquoted literal SMILES is not a sequence's way to write one."""
    import re

    text, comment = _sequence_comment(line)
    exit_code = re.search(r"exit (\d+)", comment)
    expected = int(exit_code.group(1)) if exit_code else 0
    text = _SEQUENCE_ATOMS.get(text.strip(), text)
    parts = re.split(r"""('[^']*'|"[^"]*")""", text)
    unbound, filled = [], []
    for part in parts:
        quoted = len(part) > 1 and part[0] in "'\"" and part[-1] == part[0]
        if quoted and part[1:-1] not in _SEQUENCE_PLACEHOLDERS:
            filled.append(part)
            continue
        unbound += _skill_unfilled_placeholders(part.split(), _SEQUENCE_PLACEHOLDERS)
        filled.append(_skill_fill([part], _SEQUENCE_PLACEHOLDERS)[0])
    filled = "".join(filled)
    if "..." in filled:
        unbound.append("...")
    return filled, expected, sorted(set(unbound))


def _play_sequence(lines, outputs=None, before=None):
    """Play a `sh sequence` block's lines one at a time, in a shell that
    keeps its folder from line to line, starting in an empty temporary folder
    with the stand-in xtb (the Fukui one and the screen's, behind one `xtb`),
    the stand-in CREST, and an `chemchi` that runs this checkout, with
    scratch XDG folders and HOME. Returns None when every line exits as it
    states, else `(line number, line, exit code, expected, output)` of the
    first that does not; an unbound placeholder is exit None.

    `outputs`, a list, receives `(line, standard output)` for each line that
    ran. `before` maps a text that a line contains to a function called as
    `hook(folder, scratch, environment)` just before that line runs: it
    stands in the ORCA and xtb a block's later lines would start, and
    changes the environment those lines run in."""
    import subprocess
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        binaries = base / "bin"
        _fake_program(binaries / "fukui", "xtb")
        _fake_program(binaries, "crest")
        route = route_xtb(base)
        dispatch = binaries / "xtb"
        dispatch.write_text(
            f"#!{sys.executable}\n"
            "import os, sys\n"
            "here = os.path.dirname(os.path.abspath(__file__))\n"
            f"kind = os.path.join(here, 'fukui', 'xtb') if '--vfukui' in sys.argv[1:] else {str(route)!r}\n"
            "os.execv(kind, [sys.argv[0], *sys.argv[1:]])\n")
        dispatch.chmod(0o755)
        shim = binaries / "chemchi"
        shim.write_text(
            f"#!{sys.executable}\n"
            "import sys\n"
            f"sys.path.insert(0, {os.path.join(CHECKOUT, 'src')!r})\n"
            "from chemchi.cli import main\n"
            "raise SystemExit(main(sys.argv[1:]))\n")
        shim.chmod(0o755)
        work = base / "work"
        work.mkdir()
        here = base / "here"
        env = child_environment()
        for key in ("CHEMCHI_XTB", "CHEMCHI_CREST", "CHEMCHI_FAKE_FUKUI",
                    "CHEMCHI_FAKE_XTB_FAIL", "CHEMCHI_FAKE_XTB_HANG", "CHEMCHI_ROOT"):
            env.pop(key, None)
        env.update({"PATH": str(binaries) + os.pathsep + env.get("PATH", ""),
                    "HOME": str(base / "home"),
                    "XDG_CACHE_HOME": str(base / "cache"),
                    "XDG_STATE_HOME": str(base / "state"),
                    "XDG_CONFIG_HOME": str(base / "config")})
        (base / "home").mkdir()
        shell = 'trap \'pwd > "$3"\' EXIT; cd "$1" || exit 98; eval "$2"'
        for number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            command, expected, unbound = _sequence_command(line)
            if unbound:
                return number, line, None, expected, f"unbound: {unbound}"
            for marker, hook in (before or {}).items():
                if marker in line:
                    hook(work, base, env)
            run = subprocess.run(["bash", "-e", "-c", shell, "bash", str(work),
                                  command, str(here)],
                                 env=env, capture_output=True, text=True)
            if outputs is not None:
                outputs.append((line, run.stdout))
            if run.returncode != expected:
                return number, line, run.returncode, expected, run.stdout + run.stderr
            work = Path(here.read_text().strip())
    return None


def _route_standins_for_plan(work, scratch, env):
    """The route's xtb stand-in, for the plan's conformer optimisations."""
    env["CHEMCHI_XTB"] = str(route_xtb(scratch))


def _route_standins_for_ts(work, scratch, env):
    """The stand-in ORCA and xtb a `--ts` line starts, prepared from the
    plan the folder now holds: both OptTS stages, the gate's mode, an IRC and
    both minimised ends for the plan's first scan, which peaks inside its
    profile."""
    import json

    plan = json.loads((work / "plan.json").read_text())
    stage = scratch / "route"
    stage.mkdir()
    prepared, name = _one_molecule_route_prepared(stage, work, plan)
    keys = ("ROUTE_SCAN_PEAKS", "ROUTE_PREPARED", "ROUTE_TREE",
            "ROUTE_XTB_CALLS", "CHEMCHI_TEST_TREE", "CHEMCHI_TEST_PREPARED",
            "CHEMCHI_TEST_CALLS")
    with _route_env(stage, work, prepared, {name: "interior"}):
        env.update({key: os.environ[key] for key in keys})
    env["CHEMCHI_ORCA"] = str(bench_arm_standins(stage)["orca"])
    env["CHEMCHI_XTB"] = str(route_xtb(scratch))


def _sequence_report(failure):
    """One line naming a failed sequence line, its exit codes and its output."""
    number, line, code, expected, output = failure
    return f"line {number} `{line}` exited {code}, stated {expected}: {output[-300:]}"


def _check_the_unattended_run(name, outputs):
    """What the Unattended block's own lines print: the plan's consent line,
    and a status funnel that reaches a verified saddle."""
    import re

    plan = next((text for line, text in outputs if "--plan" in line), "")
    status = next((text for line, text in outputs if "--status" in line), "")
    # The block plays the one-molecule path on the placeholder molecule, which
    # `describe` calls ethanol rigid (no rotatable bond): its plan runs no
    # conformer search, so none is accepted. A flexible molecule would end the
    # line `accepted for A`.
    line = ("consent: supplied region, solvent; defaults bounds, starts, "
            "ceiling; unknown none; conformer search accepted for none")
    check(f"{name}: the Unattended plan step prints the exact consent line "
          "with its worst-case point count",
          any(found.startswith(line + "; worst-case points ")
              for found in plan.splitlines()), plan[-400:])
    funnel = re.search(r"→ verified (\d+)\b", status)
    check(f"{name}: the Unattended status step shows a verified saddle",
          funnel is not None and int(funnel.group(1)) >= 1, status[-400:])


def test_the_skill_sequences_play_in_order():
    print("\nevery `sh sequence` block in the skill plays in order from an empty folder")
    from chemchi.shared import skillcheck

    sequences = [(name, block) for name, text in skillcheck.files().items()
                 for block in _skill_sequences(text)]
    check("the skill marks at least two sequences", len(sequences) >= 2,
          f"{len(sequences)}")
    check("explore.md marks its two short paths",
          len([1 for name, _ in sequences if name == "explore.md"]) >= 2,
          f"{[name for name, _ in sequences]}")
    check("explore.md marks the Unattended path as a sequence",
          any(name == "explore.md"
              and any("--crest-ok all" in line for line in block)
              for name, block in sequences),
          f"{[block[:1] for _, block in sequences]}")
    for name, block in sequences:
        unattended = any("--crest-ok all" in line for line in block)
        outputs: list = []
        failure = _play_sequence(
            block, outputs,
            {"--plan": _route_standins_for_plan,
             "--ts": _route_standins_for_ts} if unattended else None)
        first = next((line for line in block if line.strip()), "")
        check(f"{name}: the sequence from `{first}` plays through",
              failure is None, _sequence_report(failure) if failure else "")
        if unattended:
            _check_the_unattended_run(name, outputs)


def test_a_sequence_missing_its_setup_line_fails():
    print("\na sequence without its mkdir line fails at the chemchi new line, "
          "and argument checking still accepts it")
    from chemchi.shared import skillcheck

    text = skillcheck.files()["explore.md"]
    one = next((block for block in _skill_sequences(text)
                if any("--draft partners/A" in line for line in block)), None)
    check("explore.md has the one-molecule sequence", one is not None)
    if one is None:
        return
    setup = [line for line in one if line.startswith("mkdir")]
    check("it opens with one mkdir line", len(setup) == 1 and one[0] == setup[0],
          f"{one[:2]}")
    mutated = [line for line in one if not line.startswith("mkdir")]
    failure = _play_sequence(mutated)
    check("the player reports the chemchi new line with its exit code 2",
          failure is not None and failure[1].startswith("chemchi new")
          and failure[2] == 2 and failure[3] == 0,
          _sequence_report(failure) if failure else "the player passed")
    check("the player's output names the missing partners folder",
          failure is not None and "partners does not exist" in failure[4],
          failure[4][-200:] if failure else "")
    fenced = "```sh sequence\n" + "\n".join(mutated) + "\n```"
    accepted = set(_skill_inline_commands(fenced))
    known = set()
    for body in skillcheck.files().values():
        known.update(_skill_inline_commands(body))
    check("argument checking takes the same lines: every command is one it already runs",
          accepted and accepted <= known, f"{sorted(accepted - known)}")


def test_a_sequence_line_states_its_exit_code():
    print("\na sequence line marked `# exit 2` passes on exit 2 and fails on exit 0")
    refused = _play_sequence(["chemchi frobnicate nowhere # exit 2"])
    check("a line that exits 2 passes when it states exit 2", refused is None,
          _sequence_report(refused) if refused else "")
    unmarked = _play_sequence(["chemchi frobnicate nowhere"])
    check("the same line without the mark fails with exit 2",
          unmarked is not None and unmarked[2] == 2 and unmarked[3] == 0,
          _sequence_report(unmarked) if unmarked else "the player passed")
    wrong = _play_sequence(["chemchi --version # exit 2"])
    check("a line that exits 0 fails when it states exit 2",
          wrong is not None and wrong[2] == 0 and wrong[3] == 2,
          _sequence_report(wrong) if wrong else "the player passed")
    leftover = _play_sequence(["chemchi frobnicate JOB_NAMED_NOWHERE"])
    check("a placeholder with no value fails before the line runs",
          leftover is not None and leftover[2] is None, f"{leftover}")


def test_a_sequence_line_keeps_its_literals():
    print("\na sequence line keeps a literal value and a quoted # as written")
    line = "chemchi new --smiles 'C#N' --no-focus --draft partners/A"
    check("argument checking reads a quoted # in a sequence as in a prose span",
          _skill_inline_commands(f"```{_SEQUENCE_INFO}\n{line}\n```")
          == _skill_inline_commands(f"`{line}`"),
          f"{_skill_inline_commands(f'`{line}`')}")
    for smiles in ("C=O", "C#C", "CCO"):
        filled, _, unbound = _sequence_command(
            f"chemchi new --smiles '{smiles}' --no-focus --draft partners/A")
        check(f"the literal SMILES {smiles!r} reaches the command unchanged",
              f"'{smiles}'" in filled and not unbound, f"{filled} unbound={unbound}")
    filled, _, unbound = _sequence_command(
        "chemchi new --smiles 'SMILES' --no-focus --draft partners/A")
    check("a quoted placeholder is still filled", "'CCO'" in filled and not unbound,
          f"{filled} unbound={unbound}")
    filled, _, unbound = _sequence_command('chemchi new --smiles "C#C" --draft partners/A')
    check("a double-quoted literal reaches the command unchanged",
          '"C#C"' in filled and not unbound, f"{filled} unbound={unbound}")
    reason = "chemchi frobnicate nowhere # exit 2 (it doesn't exist)"
    check("argument checking reads a line whose comment holds a quote",
          _skill_inline_commands(f"```{_SEQUENCE_INFO}\n{reason}\n```")
          == ["frobnicate nowhere"], "")
    filled, _, _ = _sequence_command("chemchi notes partners/A --add 'try # 2 later'")
    check("a # inside quotes stays in the command", filled.endswith("'try # 2 later'"),
          filled)
    refused = _play_sequence(["chemchi frobnicate nowhere  # exit 2 (no such job)"])
    check("an `# exit 2` followed by a reason states exit 2", refused is None,
          _sequence_report(refused) if refused else "")


def test_the_skill_describes_like_and_levels():
    print("\nthe skill describes --like, ls --levels and the view group line")
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    new_jobs = (root / "src" / "chemchi" / "skill" / "new-jobs.md").read_text(encoding="utf-8")
    terms = ["--like", "ls --levels", "same system"]
    check("new-jobs.md names --like, ls --levels and the same-system rule",
          all(term in new_jobs for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in new_jobs))
    skill_md = (root / "src" / "chemchi" / "skill" / "SKILL.md").read_text(encoding="utf-8")
    check("SKILL.md explains the group line and --help",
          "`group` line" in skill_md and "chemchi CMD --help" in skill_md,
          "the group line or the --help row is missing")
    scenario = json.loads((root / "docs" / "skill-evals" / "derive_like.json").read_text(encoding="utf-8"))
    keys = ["skills", "query", "setup", "files", "expected_behavior"]
    check("the derive_like scenario parses",
          all(key in scenario for key in keys),
          "missing: " + ", ".join(key for key in keys if key not in scenario))


def test_the_skill_reference_matches_the_parser():  # noqa: C901
    print("\nthe generated reference lists every command and every flag")
    import argparse
    from chemchi.cli import build_parser, skill, subcommands
    parser = build_parser()
    reference = skill.reference(parser)
    missing = []
    hidden = []
    for name, sub in subcommands(parser).items():
        if f"### chemchi {name}" not in reference:
            missing.append(name)
        for action in sub._actions:
            if isinstance(action, argparse._HelpAction):
                continue
            if action.help == argparse.SUPPRESS:
                hidden.extend(f"{name} {flag}" for flag in action.option_strings)
                continue
            for flag in action.option_strings:
                if flag not in reference:
                    missing.append(f"{name} {flag}")
    for action in parser._actions:
        for flag in action.option_strings:
            if flag not in ("-h", "--help", "--version") and flag not in reference:
                missing.append(flag)
    check("nothing registered is missing from it", not missing, f"{missing}")
    check("a suppressed flag is not offered by it",
          bool(hidden) and not [flag for flag in hidden if flag in reference],
          f"hidden {hidden}")
    check("and it ends with the exit codes", "### Exit codes" in reference and "`4`: wait timed out" in reference)


def test_skill_install_and_check():
    print("\nskill install writes a stamped copy; --check says current, stale or absent")
    import tempfile
    from pathlib import Path
    from chemchi import __version__
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        where = ["--project", str(project)]
        path = project / ".claude" / "skills" / "chemchi" / "SKILL.md"
        code, out, err = run_chemchi(["skill", "--check", *where])
        check("absent: --check exits 2", code == 2, out + err)
        code, out, err = run_chemchi(["skill", "install", *where])
        check("install writes it and prints the path", code == 0 and out.strip() == str(path) and path.exists(),
              out + err)
        text = path.read_text()
        check("with the version in its frontmatter",
              text.startswith("---\nname: chemchi\n") and f"chemchi_version: {__version__}" in text.split("---")[1])
        code, out, err = run_chemchi(["skill"])
        check("and otherwise exactly what `chemchi skill` prints",
              text.replace(f"metadata:\n  chemchi_version: {__version__}\n", "") == out, "")
        code, out, err = run_chemchi(["skill", "--check", *where])
        check("current: --check exits 0", code == 0, out + err)
        leftover = path.parent / "reaction.md"
        leftover.write_text("# a topic this chemchi no longer ships\n")
        code, out, err = run_chemchi(["skill", "--check", *where])
        check("a leftover topic: --check exits 1 and names it",
              code == 1 and "reaction.md" in out, out + err)
        code, out, err = run_chemchi(["skill", "install", *where])
        check("install removes it (#333)", code == 0 and not leftover.exists()
              and "removed reaction.md" in out, out + err)
        code, out, err = run_chemchi(["skill", "--check", *where])
        check("and the folder is current again", code == 0, out + err)
        reference = path.parent / "reference.md"
        check("install writes reference.md beside SKILL.md",
              reference.exists() and reference.read_text().startswith("# chemchi command reference"),
              out + err)
        code, out, err = run_chemchi(["skill", "--file", "reference.md"])
        unknown_code, unknown_out, unknown_err = run_chemchi(["skill", "--file", "nope.md"])
        check("`skill --file NAME` prints one file, and an unknown name exits 2",
              code == 0 and out.startswith("# chemchi command reference") and unknown_code == 2,
              out + err + unknown_out + unknown_err)
        check("the unknown name is refused in the message's own words, with no prefix",
              unknown_out == "" and unknown_err.startswith("no skill file 'nope.md': SKILL.md"),
              unknown_err)
        reference.unlink()
        code, out, err = run_chemchi(["skill", "--check", *where])
        check("a missing file: --check exits 1 and says so",
              code == 1 and "is missing" in out, out + err)
        path.write_text(text.replace("## Waiting", "## Waiting (edited)"))
        code, out, err = run_chemchi(["skill", "--check", *where])
        check("edited: --check exits 1", code == 1 and "differs" in out, out)
        path.write_text(text.replace(f"chemchi_version: {__version__}", "chemchi_version: 0.0.1"))
        code, out, err = run_chemchi(["skill", "--check", *where])
        check("stale: --check exits 1 naming both versions",
              code == 1 and f"installed skill is 0.0.1, chemchi is {__version__}" in out, out)
        path.write_text("---\nname: my-own\n---\nmine\n")
        code, out, err = run_chemchi(["skill", "install", *where])
        check("someone else's SKILL.md is not overwritten", code == 2 and path.read_text().endswith("mine\n"), err)
        code, out, err = run_chemchi(["skill", "install", "--force", *where])
        check("unless --force", code == 0 and "chemchi_version" in path.read_text())


def test_the_stale_skill_line_goes_to_stderr_and_changes_nothing_else():
    print("\n#136: a stale installed skill warns on stderr and changes nothing else")
    import json
    import tempfile
    from pathlib import Path

    from chemchi import __version__

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        home = base / "home"
        home.mkdir()
        root = home / "tree"
        root.mkdir()
        _write_installed_skill(home / ".claude" / "skills" / "chemchi", version="0.0.1")
        line = _skill_version_line("~/.claude/skills/chemchi", "0.0.1")
        with _skill_home(home, base / "state_warned_text"):
            code, out, err = run_chemchi(["--root", str(root), "ls"])
        with _skill_home(home, base / "state_warned_json"):
            json_code, json_out, json_err = run_chemchi(
                ["--root", str(root), "ls", "--json"])
        with _skill_home(home, base / "state_silent"):
            os.environ["CHEMCHI_NO_SKILL_CHECK"] = "1"
            plain_code, plain_out, plain_err = run_chemchi(["--root", str(root), "ls"])
            silent_code, silent_out, silent_err = run_chemchi(
                ["--root", str(root), "ls", "--json"])

        check("with a stale copy an ordinary command prints the version-gap line "
              "on stderr",
              line in err and line in json_err, f"{err!r} {json_err!r}")
        check("stdout, the --json document and the exit code are identical in "
              "both runs",
              (code, out, json_code, json_out)
              == (plain_code, plain_out, silent_code, silent_out),
              f"{code} {plain_code} {json_code} {silent_code} "
              f"{out!r} {plain_out!r} {json_out!r} {silent_out!r}")
        check("CHEMCHI_NO_SKILL_CHECK=1 prints neither line",
              plain_err == "" and silent_err == "", f"{plain_err!r} {silent_err!r}")
        check("the version line names the install directory, not a file",
              "the skill at ~/.claude/skills/chemchi is 0.0.1" in line
              and __version__ in line, line)
        check("the --json document is the same document without the line",
              json.loads(json_out) == json.loads(silent_out), json_out)


def test_a_same_version_edited_skill_is_called_edited():
    print("\n#136: a same-version copy whose shipped text differs is called edited")
    import tempfile
    from pathlib import Path

    from chemchi.cli import build_parser, skill

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        home = base / "home"
        home.mkdir()
        root = home / "tree"
        root.mkdir()
        directory = _write_installed_skill(home / ".claude" / "skills" / "chemchi")
        with _skill_home(home, base / "state_current"):
            code, out, err = run_chemchi(["--root", str(root), "ls"])
        check("a current copy prints neither line", "chemchi: warning: the skill"
              not in err, err)

        edited = skill.all_files(build_parser())["monitoring.md"] + "\n# edited\n"
        _write_installed_skill(directory, edit=("monitoring.md", edited))
        with _skill_home(home, base / "state_edited"):
            code, out, err = run_chemchi(["--root", str(root), "ls"])
        line = _skill_edited_line("~/.claude/skills/chemchi/monitoring.md")
        check("the same version with a changed shipped file prints the edited line",
              line in err, err)
        check("the edited line names the first differing file and calls it edited",
              "SKILL.md" not in line and "monitoring.md" in line and "(edited)" in line,
              line)

        (directory / "reaction.md").write_text("# a topic this chemchi does not ship\n")
        _write_installed_skill(directory)
        with _skill_home(home, base / "state_leftover"):
            code, out, err = run_chemchi(["--root", str(root), "ls"])
        check("a leftover topic this chemchi no longer ships raises no warning",
              "chemchi: warning: the skill" not in err, err)


def test_a_current_skill_prints_neither_line():
    print("\n#136: a current installed copy is silent")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        home = base / "home"
        home.mkdir()
        root = home / "tree"
        root.mkdir()
        _write_installed_skill(home / ".claude" / "skills" / "chemchi")
        with _skill_home(home, base / "state"):
            code, out, err = run_chemchi(["--root", str(root), "ls"])
        check("a current skill prints neither line", code == 0 and err == "",
              f"{code} {out!r} {err!r}")


def test_a_foreign_skill_md_raises_no_warning():
    print("\n#136: a SKILL.md with no chemchi version stamp is not ours")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        home = base / "home"
        home.mkdir()
        root = home / "tree"
        root.mkdir()
        _write_installed_skill(home / ".claude" / "skills" / "chemchi", stamp=False)
        with _skill_home(home, base / "state"):
            code, out, err = run_chemchi(["--root", str(root), "ls"])
        check("a copy without the stamp prints nothing", err == "", err)


def test_skill_install_and_check_do_not_warn_about_the_copy_they_act_on():
    print("\n#136: `skill install` and `skill --check` do not warn about the "
          "copy they act on")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        home = base / "home"
        home.mkdir()
        root = home / "tree"
        root.mkdir()
        directory = _write_installed_skill(home / ".claude" / "skills" / "chemchi",
                                           version="0.0.1")
        with _skill_home(home, base / "state"):
            code, out, err = run_chemchi(["--root", str(root), "skill", "install"])
            check("skill install repairs the copy without telling the person to "
                  "run itself",
                  code == 0 and err == "" and "chemchi_version: " in
                  (directory / "SKILL.md").read_text(), f"{code} {err!r}")

            _write_installed_skill(directory, version="0.0.1")
            code, out, err = run_chemchi(["--root", str(root), "skill", "--check"])
            check("skill --check reports the gap itself and does not also warn",
                  code == 1 and err == "" and "0.0.1" in out,
                  f"{code} {out!r} {err!r}")

            _write_installed_skill(directory, version="0.0.1")
            code, out, err = run_chemchi(["--root", str(root), "skill"])
            check("printing the skill still warns about a stale copy",
                  code == 0 and _skill_version_line(
                      "~/.claude/skills/chemchi", "0.0.1") in err, err)

        # The exemption is the copy acted on, not every copy: checking the
        # current user copy still names a stale project copy under --root.
        _write_installed_skill(directory)
        project = base / "project"
        project_copy = _write_installed_skill(
            project / ".claude" / "skills" / "chemchi", version="0.0.1")
        with _skill_home(home, base / "state_check_other"):
            code, out, err = run_chemchi(["--root", str(project), "skill", "--check"])
        check("skill --check on the user copy still warns about another stale copy",
              code == 0 and _skill_version_line(
                  str(project_copy.resolve()), "0.0.1") in err,
              f"{code} {out!r} {err!r}")

        # ... and installing a project copy still names a stale user copy.
        other_home = base / "other_home"
        other_home.mkdir()
        _write_installed_skill(other_home / ".claude" / "skills" / "chemchi",
                               version="0.0.1")
        other = base / "other"
        other.mkdir()
        with _skill_home(other_home, base / "state_install_other"):
            code, out, err = run_chemchi(["--root", str(other), "skill", "install",
                                       "--project", str(other)])
        check("skill install --project still warns about a stale user copy",
              code == 0 and _skill_version_line(
                  "~/.claude/skills/chemchi", "0.0.1") in err,
              f"{code} {out!r} {err!r}")

        # `--file` wins over `--check` in the handler, so it must not exempt.
        file_home = base / "file_home"
        file_home.mkdir()
        _write_installed_skill(file_home / ".claude" / "skills" / "chemchi",
                               version="0.0.1")
        with _skill_home(file_home, base / "state_file_check"):
            code, out, err = run_chemchi(["--root", str(root), "skill", "--file",
                                       "reference.md", "--check"])
        check("skill --file --check still warns, because --file wins",
              code == 0 and out and _skill_version_line(
                  "~/.claude/skills/chemchi", "0.0.1") in err,
              f"{code} {out[:40]!r} {err!r}")


def test_the_skill_is_general():
    print("\nthe shipped skill says nothing about this repository")
    from chemchi.cli import build_parser, skill
    text = ("\n".join(skill.all_files(build_parser()).values()))
    deny = ("masterThesis", "computational/C", "C8_", "orca_io", "homelab")
    found = [word for word in deny if word in text]
    check("none of this repository's names or paths", not found, f"{found}")


def test_the_skill_names_only_markdown_files_it_ships():
    print("\nevery `.md` name a skill file mentions is a file the skill ships")
    from chemchi.cli import build_parser, skill
    from chemchi.shared import skillcheck

    files = skillcheck.files()
    shipped = set(skill.all_files(build_parser()))
    mentions = {source: _skill_md_mentions(text) for source, text in files.items()}
    stray = [f"{source}:{number}: `{name}`: {line}"
             for source, found in mentions.items()
             for number, line, name in found
             if name not in shipped and name not in _SKILL_UNSHIPPED_FILES]
    check("every `.md` a skill file names is shipped or in the unshipped table",
          not stray, "\n  " + "\n  ".join(stray))
    stale = sorted(name for name in _SKILL_UNSHIPPED_FILES if name in shipped)
    check("the unshipped table names no file the skill ships", not stale, f"{stale}")
    named = {name for found in mentions.values() for _, _, name in found}
    orphans = sorted(set(files) - {"SKILL.md"} - named)
    check("every hand-written file is named somewhere in the skill", not orphans, f"{orphans}")


def test_the_skill_teaches_describe_and_its_verdicts():
    print("\ndescribe.md says how to read its sites, its flags and its verdicts")
    from chemchi.shared import skillcheck

    files = skillcheck.files()
    topic = files.get("describe.md", "")
    points = (
        "Run it first on any new molecule or product",
        "Propose from the site classes",
        "Skip a flagged site unless you say why",
        'Use `chemchi describe JOB --ref JOB` for every "what changed" question',
        "same species",
        "stereo change",
        "protomer",
        "tautomer",
        "resonance form",
        "constitution change",
        "partial map",
        "A group name is a pattern match",
        "Never read a SMILES",
        "`describe` says what a structure is; `energies` says how much",
    )
    missing = [point for point in points if point not in topic]
    check("describe.md states every point the topic is for", not missing,
          f"{missing}")
    check("SKILL.md links the describe topic",
          "(describe.md)" in files.get("SKILL.md", ""), "no link")
    check("describe.md is within the 500-line cap",
          len(topic.splitlines()) <= 500, f"{len(topic.splitlines())} lines")


def test_the_skill_follows_the_authoring_guide():
    print("\nthe skill is split into a short SKILL.md and topic files")
    import re
    from chemchi.cli import build_parser, skill
    from chemchi.shared import skillcheck

    files = skillcheck.files()
    all_files = skill.all_files(build_parser())
    skill_md = files["SKILL.md"]
    counts = {name: len(text.splitlines()) for name, text in files.items()}
    check("SKILL.md is at most 300 lines", counts["SKILL.md"] <= 300, f"{counts['SKILL.md']}")
    check("SKILL.md leaves room for a new row: at most 285 lines",
          counts["SKILL.md"] <= 285, f"{counts['SKILL.md']}")
    longest = max(counts, key=counts.get)
    check("every file is at most 500 lines", counts[longest] <= 500,
          f"{longest}: {counts[longest]}")
    missing = [name for name, text in files.items()
               if counts[name] > 100 and "## Contents" not in text.splitlines()[:20]]
    check("every file over 100 lines opens with `## Contents`", not missing, f"{missing}")
    unlinked = [name for name in all_files
                if name != "SKILL.md" and f"({name})" not in skill_md]
    check("SKILL.md links every other file", not unlinked, f"{unlinked}")
    linked = [name for name, text in files.items()
              if name != "SKILL.md" and re.search(r"\]\([^)]*\.md\)", text)]
    check("no topic file links another markdown file", not linked, f"{linked}")
    front = skill_md.split("---")[1]
    name = re.search(r"^name:\s*(\S+)\s*$", front, re.M)
    check("the frontmatter name is lowercase, digits and hyphens",
          name is not None and re.fullmatch(r"[a-z0-9-]{1,64}", name.group(1)) is not None,
          f"{name.group(1) if name else None}")
    description = re.search(r"^description:\s*(.+)$", front, re.M)
    text = description.group(1) if description else ""
    opening = "Computational chemistry work from a terminal: "
    check("the description is at most 1024 characters, opens as the front door "
          "does and goes on in the third person",
          bool(text) and len(text) <= 1024 and text.startswith(opening)
          and text[len(opening):].split()[0].endswith("s"),
          f"{len(text)} characters: {text[:80]}")
    check("it keeps the instruction to use the skill first when the person "
          "refers to what is on their screen, with `focus`",
          "Use it FIRST whenever the person refers to what is on their screen" in text
          and "`chemchi view`" in text and "`chemchi focus`" in text, text[-300:])
    expected = {"SKILL.md", "monitoring.md", "new-jobs.md", "docking.md",
                "editing.md", "building.md", "crest.md", "barrier.md",
                "ts-multilevel.md", "host-relax.md", "explore.md",
                "campaign.md", "pot.md", "canonical-layout.md", "describe.md"}
    check("the hand-written files are exactly the ones the split names",
          set(files) == expected, f"{sorted(files)}")


def test_a_skill_fact_has_one_owner():
    print("\na fact the skill states stands in its elemental file and nowhere else")
    from chemchi.shared import skillcheck

    files = skillcheck.files()
    flat = {name: _skill_flat(text) for name, text in files.items()}
    problems = []
    for owner, literals in _SKILL_OWNED_FACTS.items():
        if owner not in files:
            problems.append(f"{owner}: the owner file is not shipped")
            continue
        for literal in literals:
            needle = _skill_flat(literal)
            if needle not in flat[owner]:
                problems.append(f"{owner}: does not state {literal!r}")
            holders = sorted(name for name in files
                             if name != owner and needle in flat[name])
            if holders:
                problems.append(f"{literal!r} is also stated by "
                                f"{', '.join(holders)}, beside {owner}")
    check("every owned literal stands in its owner and in no other hand-written file",
          not problems, "\n  " + "\n  ".join(problems))
    unpointed = sorted(name for name, text in flat.items()
                       if "chemchi dock" in text and name != "docking.md"
                       and "docking.md" not in text)
    check("every file that names `chemchi dock` also names docking.md",
          not unpointed, f"{unpointed}")


def test_the_skill_explores_two_partners():
    print("\nthe skill has an exploration topic: two partners to a table of reactions")
    import re
    from chemchi.shared import skillcheck

    files = skillcheck.files()
    skill_md = files["SKILL.md"]
    text = files.get("explore.md", "")
    check("explore.md is a hand-written skill file", bool(text), f"{sorted(files)}")
    check("SKILL.md links explore.md from its Read next table",
          "[explore.md](explore.md)" in skill_md,
          skill_md[skill_md.find("## Read next"):][:600])
    check("SKILL.md routes two partners to explore.md",
          "two partners" in skill_md and "[explore.md](explore.md)" in skill_md,
          "the routing row is missing")
    lines = text.splitlines()
    check("it is at most 500 lines", len(lines) <= 500, f"{len(lines)}")
    check("it opens with `## Contents` when over 100 lines",
          len(lines) <= 100 or "## Contents" in lines[:20], f"{len(lines)}")
    check("it names propose --enumerate and explore",
          "propose" in text and "--enumerate" in text
          and "chemchi explore" in text, "missing")
    consent = " ".join(text.split("## The consent points", 1)[-1]
                       .split("\n## ", 1)[0].split()).lower()
    check("it names the three consent points in order: the bounds, region and "
          "solvent; the conformer search; and the plan's counts",
          "bounds" in consent and "region" in consent and "solvent" in consent
          and "conformer search" in consent and "--crest-ok" in consent
          and "--crest-floor" in consent and "--refresh-crest" in consent
          and "plan's counts" in consent and "--plan" in consent
          and consent.index("bounds") < consent.index("conformer search")
          < consent.index("plan's counts"),
          consent[-300:])
    fenced = []
    in_block = in_sequence = False
    for line in lines:
        if line.startswith("```"):
            in_block = not in_block
            in_sequence = in_block and line[3:].strip() == _SEQUENCE_INFO
            continue
        if in_block and not in_sequence and re.match(r"\s*chemchi\b", line):
            fenced.append(line)
    check("no fenced `chemchi` line outside a `sh sequence` block: the other "
          "commands are inline", not fenced, f"{fenced}")
    check("it says the agent proposes and the person confirms",
          "agent proposes" in text and "person confirms" in text,
          text[:400])
    check("it contains no ddCOSMO solvation", "ddcosmo" not in text.lower(),
          "ddCOSMO is named")


def test_the_skill_explore_short_path_names_every_tier():
    print("\n#408: explore.md's short path names each tier and consent, and "
          "the CLI still owns them")
    from pathlib import Path

    from chemchi.cli import build_parser, subcommands

    root = Path(__file__).resolve().parents[1]
    text = (root / "src" / "chemchi" / "skill" / "explore.md").read_text(
        encoding="utf-8")
    lines = text.splitlines()
    opening = next((i for i, line in enumerate(lines)
                    if line.strip() == "## The short path"), None)
    check("explore.md has one `## The short path`",
          opening is not None and text.count("## The short path") == 1, f"{opening}")
    if opening is None:
        return
    contents = next(i for i, line in enumerate(lines)
                    if line.strip() == "## Contents")
    first_section = next(i for i, line in enumerate(lines)
                         if line.strip() == "## What this tool is")
    check("the short path is the contents' first entry",
          lines[contents + 2].strip() == "- The short path",
          f"{lines[contents:contents + 4]}")
    check("it sits after the contents and before every reference section",
          contents < opening < first_section, f"{contents} {opening} {first_section}")
    end = next((i for i in range(opening + 1, len(lines))
                if lines[i].startswith("## ")), len(lines))
    block = "\n".join(lines[opening:end])
    check("the short path fits one screen (about 25 lines)", end - opening <= 40,
          f"{end - opening} lines")
    explore = subcommands(build_parser())["explore"]
    flags = {flag for action in explore._actions for flag in action.option_strings}
    tiers = [flag for flag in ("--plan", "--ts", "--status")
             if flag in flags]
    check("the CLI still has all three explore tiers", len(tiers) == 3, f"{tiers}")
    missing = [flag for flag in tiers
               if f"chemchi explore FOLDER {flag}" not in block]
    check("every tier the CLI still has has its command in the short path",
          not missing, f"{missing}")
    words = " ".join(block.split()).lower()
    missing = [phrase for phrase in ("bounds", "search region", "solvent",
                                     "conformer search", "plan's counts")
               if phrase not in words]
    check("the short path names all three consents", not missing, f"{missing}")
    check("it gives each path's first command",
          "--draft partners/a" in words and "--draft partners/partner_a" in words,
          words[:300])
    check("it points at the section that owns the consents",
          "The consent points" in block, block[-200:])
    skill_md = (root / "src" / "chemchi" / "skill" / "SKILL.md").read_text(
        encoding="utf-8")
    check("SKILL.md's Read next row tells the agent to read the short path first",
          "read its short path first" in skill_md, "the routing row does not")


def test_the_skill_describes_the_product_table():
    print("\n#341: the skill's explore.md describes the product table, its "
          "scale, the connection states, the ceiling and --max-break")
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    text = (root / "src" / "chemchi" / "skill" / "explore.md").read_text(
        encoding="utf-8")
    words = " ".join(text.split())
    check("it names the separated partners as the scale",
          "separated partners" in words, words[:300])
    check("it names the route's funnel and marks",
          "Candidates → coordinates → grids → guesses under the ceiling → "
          "OptTS → IRC saddles → verified" in words
          and "first step" in words and "same graph" in words
          and "verified" in words, words[:300])
    check("it gives the height wording",
          "E(TS) − E(separated partners)" in words, words[:300])
    check("it says the default --max-break 3 already covers a concerted "
          "insertion, and no longer tells the agent to raise it to 3",
          "The default 3 already covers a one-step insertion" in words
          and "dioxirane breaks 3 bonds" in words
          and "--max-break` (default 3)" in words
          and not re.search(r"raise .?--max-break.? to 3", words, re.I),
          words[:300])


def test_the_docs_carry_the_reaction_vocabulary():
    print("\nbarrier.md carries the reaction workflow's terms")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    barrier = (root / "src" / "chemchi" / "skill" / "barrier.md").read_text(encoding="utf-8")
    choose = barrier.split("## Choose the path", 1)[1].split("## Build the endpoints", 1)[0]
    check("barrier.md's Choose the path says a Seed-set TS from explore.md asks only "
          "the single-point level",
          "explore.md" in choose and "Seed set" in choose
          and "single-point level" in choose, choose)


def _workflow_steps(text: str) -> list[dict[str, str]]:
    """The workflow's steps as `{"name": ..., "run": ...}`, comment lines
    dropped: a commented-out `# run:` is not a step's command."""
    steps: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    block: list[str] | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if stripped.startswith(("- name:", "- uses:")):
            if current is not None and block is not None:
                current["run"] = "\n".join(block)
            block = None
            key, _, value = stripped[2:].partition(":")
            current = {key.strip(): value.strip()}
            steps.append(current)
        elif current is None:
            continue
        elif stripped.startswith("run: |"):
            block = []
        elif stripped.startswith("run:"):
            current["run"] = stripped[len("run:"):].strip()
            block = None
        elif block is not None and stripped:
            block.append(stripped)
    if current is not None and block is not None:
        current["run"] = "\n".join(block)
    return steps


def test_ci_extras_are_declared():
    print("\nthe CI extras value is declared, validated before pip, and rejected when wrong")
    import tempfile
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    tool = root / "tools" / "check_extras.py"

    def run(value, *arguments):
        return subprocess.run([sys.executable, str(tool), value, *arguments],
                              cwd=root, capture_output=True, text=True)

    accepted = ["tui,procs,dev", "TUI,Procs,dev", "tui, procs, dev"]
    rejected = {
        "devv": "devv", "images": "images", "build": "build",
        "tui;rm -rf x": "tui;rm -rf x", "tui,procs,dev]": "dev]",
        "dev>=1": "dev>=1", "$EXTRAS": "$EXTRAS",
    }
    for value in accepted:
        done = run(value)
        check(f"{value!r} is accepted", done.returncode == 0,
              f"exit={done.returncode} {done.stderr}")
    for value, named in rejected.items():
        done = run(value)
        check(f"{value!r} is rejected, naming {named}",
              done.returncode != 0 and named in done.stderr,
              f"exit={done.returncode} {done.stderr!r}")
    done = run("tui,,dev")
    check("an empty component is rejected", done.returncode != 0
          and "empty" in done.stderr, f"exit={done.returncode} {done.stderr!r}")

    with tempfile.TemporaryDirectory(prefix="chemchi-extras-") as tmp:
        synthetic = Path(tmp) / "pyproject.toml"
        synthetic.write_text(
            '[project]\nname = "synthetic"\nversion = "0"\n'
            '[project.optional-dependencies]\nmy_extra = []\nfoo-bar = []\n')
        for value in ("My.Extra", "foo__bar"):
            done = run(value, "--pyproject", str(synthetic))
            check(f"{value!r} normalises to a declared name",
                  done.returncode == 0, f"exit={done.returncode} {done.stderr!r}")
        for value, named in (("my extra", "my extra"), ("foo-baz", "foo-baz")):
            done = run(value, "--pyproject", str(synthetic))
            check(f"{value!r} is rejected against the synthetic project",
                  done.returncode != 0 and named in done.stderr,
                  f"exit={done.returncode} {done.stderr!r}")

    workflow = (root / ".github" / "workflows" / "tests.yml").read_text()
    steps = _workflow_steps(workflow)
    declared = [line.strip() for line in workflow.splitlines()
                if line.strip().startswith("EXTRAS:")]
    check("the workflow sets one job-level EXTRAS",
          len(declared) == 1 and declared[0] == "EXTRAS: tui,procs,dev",
          f"{declared}")
    validation = next((index for index, step in enumerate(steps)
                       if "tools/check_extras.py" in step.get("run", "")), None)
    install = next((index for index, step in enumerate(steps)
                    if "pip install -e" in step.get("run", "")), None)
    check("the validation step runs before the install", validation is not None
          and install is not None and validation < install,
          f"validation={validation} install={install}")
    check("the validated value and the installed value are the same $EXTRAS",
          validation is not None and '"$EXTRAS"' in steps[validation]["run"]
          and install is not None and ".[$EXTRAS]" in steps[install]["run"],
          f"{steps[validation]['run'] if validation is not None else None} "
          f"{steps[install]['run'] if install is not None else None}")

    command = steps[validation]["run"]
    environment = {**os.environ, "EXTRAS": "tui,procs,devv"}
    done = subprocess.run(["bash", "-c", command], cwd=root, capture_output=True,
                          text=True, env=environment)
    check("the workflow's own validation step fails on a misspelling",
          done.returncode != 0 and "devv" in done.stderr,
          f"exit={done.returncode} {done.stderr!r}")
    environment["EXTRAS"] = "tui,procs,dev"
    done = subprocess.run(["bash", "-c", command], cwd=root, capture_output=True,
                          text=True, env=environment)
    check("the workflow's own validation step accepts the declared value",
          done.returncode == 0, f"exit={done.returncode} {done.stderr!r}")
    check("the validation step is not softened",
          "|| true" not in command and "continue-on-error" not in command, command)
    gate_steps = [step for step in steps
                  if any(part in step.get("run", "") for part in
                         (".venv/bin/ruff", ".venv/bin/mypy", "tools/annotations.py",
                          "tools/reachability.py", "tools/issue_references.py",
                          "tests/run_all.py"))]
    check("no gate step is allowed to fail",
          bool(gate_steps)
          and all("continue-on-error" not in step.get("run", "")
                  for step in gate_steps), f"{[step['name'] for step in gate_steps]}")


def test_ci_covers_supported_python_endpoints():
    print("\nthe CI matrix runs the floor and the newest Python, and every gate on both")
    import re
    import tomllib
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    workflow = (root / ".github" / "workflows" / "tests.yml").read_text()
    matrix = re.search(r"python-version:\s*\[([^\]]*)\]", workflow)
    versions = ([piece.strip().strip('\"\'') for piece in matrix.group(1).split(",")]
                if matrix else [])
    check("the matrix is 3.11 and 3.15", versions == ["3.11", "3.15"], f"{versions}")
    with open(root / "pyproject.toml", "rb") as handle:
        requires = tomllib.load(handle)["project"]["requires-python"]
    floor = re.search(r"(\d+\.\d+)", requires)
    check("the first version is requires-python's floor",
          bool(floor) and versions[:1] == [floor.group(1)],
          f"{versions} {requires}")
    check("fail-fast is false", re.search(r"fail-fast:\s*false", workflow) is not None,
          "no `fail-fast: false`")
    check("nothing is allowed to fail", "continue-on-error" not in workflow,
          "`continue-on-error` appears")
    steps = _workflow_steps(workflow)
    commands = [step.get("run", "") for step in steps]
    required = (".venv/bin/ruff check .", ".venv/bin/mypy",
                "tools/annotations.py", "tools/reachability.py",
                "tools/issue_references.py", "tests/run_all.py --harness")
    missing = [command for command in required
               if not any(command in run for run in commands)]
    check("ruff, mypy, annotations, reachability, issue references and the suite run",
          not missing, f"{missing}")


def test_scratch_is_ignored_at_the_root():
    print("\nscratch is ignored at the repository root, and only there")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    ignored = subprocess.run(["git", "check-ignore", "-q", "scratch/x"], cwd=root)
    not_ignored = subprocess.run(["git", "check-ignore", "-q", "src/scratch/x"], cwd=root)
    check("scratch/x is ignored", ignored.returncode == 0,
          f"exit={ignored.returncode}")
    check("src/scratch/x is not ignored, so the pattern is anchored",
          not_ignored.returncode != 0, f"exit={not_ignored.returncode}")
    lines = (root / ".gitignore").read_text().splitlines()
    check(".gitignore holds the anchored line", "/scratch/" in lines, f"{lines}")


def test_the_cache_decision_is_recorded():
    print("\nthe docs follow the cache's JSON entry")
    manual = _doc("docs/workflows.md")
    state = manual.split("## State cache", 1)
    section = state[1].split("\n## ", 1)[0] if len(state) == 2 else ""
    check("the manual's State cache no longer says `source changes`",
          section and "source changes" not in section, f"{section[:200]}")


def test_the_gate_commands_agree():
    print("\nthe hook and CI run the same gates")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    hooks = [line.strip()[len("entry:"):].strip()
             for line in (root / ".pre-commit-config.yaml").read_text().splitlines()
             if line.strip().startswith("entry:")]
    workflow = (root / ".github" / "workflows" / "tests.yml").read_text()
    static = []
    for step in _workflow_steps(workflow):
        command = step.get("run", "")
        if not command:
            continue
        # The extras validation reads the CI job's own value before the
        # install, not the tree: it has no hook because a commit carries no
        # such value. The rest are the gates a commit runs.
        if any(skip in command for skip in ("skill-evals", "pip install",
                                             "run_all.py", "check_extras")):
            continue
        static.append(command.strip())
    check("the hooks run the workflow's static gates",
          set(hooks) == set(static), f"hooks={hooks} static={static}")


def test_rdkit_is_a_dependency_and_the_extras_are_the_declared_three():
    print("\nthe metadata: RDKit in dependencies, exactly tui, procs and dev as extras")
    import re
    import tomllib
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    with open(root / "pyproject.toml", "rb") as handle:
        project = tomllib.load(handle)["project"]
    dependencies = project.get("dependencies", [])
    check("rdkit is a dependency, not an extra",
          any(re.match(r"rdkit\b", item) for item in dependencies)
          and not any(re.match(r"rdkit\b", item)
                      for group in project.get("optional-dependencies", {}).values()
                      for item in group),
          f"{dependencies} {project.get('optional-dependencies')}")
    check("the extras are exactly tui, procs and dev",
          set(project.get("optional-dependencies", {})) == {"tui", "procs", "dev"},
          f"{sorted(project.get('optional-dependencies', {}))}")

    claim = re.compile(r"\[build\]|build.{0,20}extra|optional extra|starts without it",
                       re.IGNORECASE)
    live = [*_manual_pages(root), root / "pyproject.toml",
            *sorted((root / "src").rglob("*.py")), *sorted((root / "src").rglob("*.md"))]
    found = [(path.name, line.strip()) for path in live
             for line in path.read_text(encoding="utf-8").splitlines() if claim.search(line)]
    check("no live file calls RDKit optional or names a build extra",
          not found, f"{found}")
    check("the empty RDKit guard is gone",
          not any("_require" "_rdkit" in path.read_text(encoding="utf-8")
                  for path in sorted((root / "src").rglob("*.py"))), "")


def test_the_package_metadata_names_chemchi():
    print("\nthe metadata: name, entry point, description, project URLs, classifiers")
    import tomllib
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    with open(root / "pyproject.toml", "rb") as handle:
        project = tomllib.load(handle)["project"]
    check("the project is named chemchi, with the chemchi entry point",
          project["name"] == "chemchi"
          and project["scripts"] == {"chemchi": "chemchi.cli:main"},
          f"{project['name']} {project['scripts']}")
    check("its description is the front door's, verbatim",
          project["description"] == "Computational chemistry from the terminal: run, "
          "watch and explore ORCA, xtb and CREST \u2014 a TUI for people, short "
          "commands for agents.", project["description"])
    check("it carries Homepage, Repository and Issues URLs on the chemchi repository",
          sorted(project["urls"]) == ["Homepage", "Issues", "Repository"]
          and all(url.startswith("https://github.com/madsr2d2/chemchi")
                  for url in project["urls"].values()), f"{project['urls']}")
    for classifier in ("Programming Language :: Python :: 3.11",
                       "License :: OSI Approved :: MIT License",
                       "Operating System :: POSIX :: Linux",
                       "Environment :: Console",
                       "Topic :: Scientific/Engineering :: Chemistry"):
        check(f"it lists the classifier {classifier}",
              classifier in project.get("classifiers", []),
              f"{project.get('classifiers')}")
    gitignore = (root / ".gitignore").read_text().splitlines()
    check(".gitignore holds the project environment file", ".chemchi.env" in gitignore,
          f"{gitignore}")


def test_the_type_checker_config_is_one_route():
    print("\nthe type checker: one config over core and cli, one command everywhere")
    import tomllib
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    with open(root / "pyproject.toml", "rb") as handle:
        project = tomllib.load(handle)
    tool = project.get("tool", {})
    mypy = tool.get("mypy", {})
    check("files names the two roots",
          [str(item) for item in mypy.get("files") or []]
          == ["src/chemchi/core", "src/chemchi/cli"], f"{mypy.get('files')}")
    check("the floor and the body check are set",
          mypy.get("python_version") == "3.11"
          and mypy.get("check_untyped_defs") is True
          and mypy.get("show_error_codes") is True
          and mypy.get("warn_unused_ignores") is True
          and mypy.get("follow_imports") == "silent", f"{mypy}")
    dev = project.get("project", {}).get("optional-dependencies", {}).get("dev", [])
    check("mypy is pinned in the dev extra", "mypy==2.4.1" in dev, f"{dev}")
    text = (root / "pyproject.toml").read_text()
    tables = [text[text.index(header):] for header in ("[tool.mypy]", "[[tool.mypy.overrides]]")
              if header in text]
    check("no exclude, ignore_errors or disable_error_code anywhere in mypy's tables",
          not any(word in "".join(tables)
                  for word in ("exclude", "ignore_errors", "disable_error_code")),
          f"{tables}")
    overrides = mypy.get("overrides") or []
    check("every override holds only module and ignore_missing_imports",
          bool(overrides)
          and all(set(item) == {"module", "ignore_missing_imports"} for item in overrides),
          f"{overrides}")
    hook = (root / ".pre-commit-config.yaml").read_text()
    workflow = (root / ".github" / "workflows" / "tests.yml").read_text()
    check("the hook runs the command",
          any(line.strip() == "entry: .venv/bin/mypy" for line in hook.splitlines()),
          "no `.venv/bin/mypy` hook entry")
    check("CI runs the same command",
          any(line.strip() == "run: .venv/bin/mypy" for line in workflow.splitlines()),
          "no `.venv/bin/mypy` workflow step")


def test_the_type_checker_rejects_planted_errors():
    print("\nthe type checker rejects a planted error in core, in cli and in an untyped body")
    import tempfile
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]

    def shadowed(source: Path, planted: str) -> tuple[int, str]:
        with tempfile.TemporaryDirectory(prefix="chemchi-mypy-") as tmp:
            shadow = Path(tmp) / source.name
            shadow.write_text(source.read_text() + planted)
            done = subprocess.run(
                [sys.executable, "-m", "mypy", "--shadow-file", str(source), str(shadow)],
                cwd=root, capture_output=True, text=True, env=child_environment(root))
            return done.returncode, done.stdout + done.stderr

    planted = (
        ("a core module", root / "src" / "chemchi" / "core" / "rings.py",
         '\n\ndef _planted_check() -> None:\n    x: int = "s"\n'),
        ("a cli command module", root / "src" / "chemchi" / "cli" / "commands" / "ls.py",
         '\n\ndef _planted_check() -> None:\n    x: int = "s"\n'),
        ("an untyped private body", root / "src" / "chemchi" / "core" / "rings.py",
         '\n\ndef _planted_check(a):\n    n: int = 0\n    n = "s"\n'),
    )
    for label, source, body in planted:
        code, output = shadowed(source, body)
        named = str(source.relative_to(root))
        check(f"{label}: the planted error fails the check",
              code != 0 and named in output and "[assignment]" in output,
              f"exit={code} {output[-400:]}")
    done = subprocess.run([sys.executable, "-m", "mypy"], cwd=root,
                          capture_output=True, text=True, env=child_environment(root))
    check("the tree with no shadow passes",
          done.returncode == 0 and "Success: no issues found" in done.stdout,
          f"exit={done.returncode} {done.stdout[-400:]} {done.stderr[-400:]}")


def test_the_docs_name_xtb_and_crest():
    print("\nthe manual points at the skill, which tells xtb and CREST runs apart")

    from chemchi.cli import build_parser, skill

    manual = _doc("docs/workflows.md")
    section = manual.partition("## xtb and CREST")[2].split("\n## ", 1)[0]
    check("the manual keeps the section and points at crest.md",
          "## xtb and CREST" in manual and "crest.md" in section,
          "the section or its pointer is missing")
    text = ("\n".join(skill.all_files(build_parser()).values()))
    check("the shipped skill names CREST and the no_log flag",
          "CREST" in text and "no_log" in text, "CREST or no_log is missing")


def test_the_json_contract_states_both_schemas():
    print("\nthe manual gives the outer document's and the report's schemas")

    from chemchi.cli.constants import SCHEMA
    from chemchi.core.report import REPORT_SCHEMA

    manual = _doc("docs/json-contract.md")
    flat = " ".join(manual.split())
    check("the manual gives the outer document's schema",
          f'{{"schema": {SCHEMA}, ...}}' in flat,
          "the outer document's schema is missing or stale")
    check("the manual gives the report's own schema",
          f"The report has its own `schema`, currently {REPORT_SCHEMA}" in flat,
          "the report's schema is missing or stale")
    from chemchi.core import bondset, candidates
    check("the manual gives the set's schema, 2",
          f"`set.json` carries its own `schema`, currently {bondset.SCHEMA}"
          in flat and bondset.SCHEMA == 2,
          "the set's schema is missing or stale")
    check("the manual gives the Candidates' schema, 5, and its history",
          f"`candidates.json` carries its own `schema`, currently "
          f"{candidates.SCHEMA}" in flat and candidates.SCHEMA == 5
          and "schema 3 added `consent`" in flat
          and "schema 4 dropped the product screen" in flat
          and "schema 5 dropped `poses` and `conformers`" in flat,
          "the Candidates' schema or its schema-5 history is missing or stale")


def test_the_aligned_ec_text_states_the_codes_constants():
    print("\nGLOSSARY.md and ADR 0065 state the Aligned EC's target, clash limits, "
          "strain threshold and conformer-pair rule as the code holds them")
    import re

    from chemchi.build import aligned
    from chemchi.core import bondset
    from chemchi.core import explore_aligned as explaligned

    glossary = " ".join(_doc("GLOSSARY.md").split())
    adr = " ".join(_doc("docs/adr/0065-a-grid-starts-from-its-candidates-"
                        "aligned-ec.md").split())
    for name, text in (("GLOSSARY.md", glossary), ("ADR 0065", adr)):
        extra = re.search(r"covalent sum \+ (\d+\.\d+) \u00c5", text)
        check(f"{name} gives the target as covalent sum + ALIGNED_EXTRA",
              extra is not None
              and float(extra.group(1)) == bondset.ALIGNED_EXTRA,
              f"{extra and extra.group(0)} {bondset.ALIGNED_EXTRA}")
        clash = re.search(r"(\d+\.\d+) \u00c5 between heavy atoms,? "
                          r"(?:or )?(\d+\.\d+) \u00c5 with a hydrogen", text)
        check(f"{name} gives the clash limits as the code holds them",
              clash is not None
              and (float(clash.group(1)), float(clash.group(2)))
              == (aligned.CLASH_HEAVY, aligned.CLASH_H),
              f"{clash and clash.groups()} "
              f"{(aligned.CLASH_HEAVY, aligned.CLASH_H)}")
        strain = re.search(r"cost is above (\d+\.\d+)", text)
        check(f"{name} gives the strain threshold as the code holds it",
              strain is not None and float(strain.group(1)) == aligned.STRAIN_COST,
              f"{strain and strain.group(0)} {aligned.STRAIN_COST}")
        check(f"{name} states the conformer-pair rule",
              "lowest summed-energy" in text
              and "no earlier start has used" in text, text[:200])
    one = [explaligned.Conformer(1, (), -1.0), explaligned.Conformer(2, (), -0.9)]
    other = [explaligned.Conformer(1, (), -2.0), explaligned.Conformer(2, (), -1.95)]
    pairs = [(a.number, b.number)
             for a, b in explaligned.choose_pairs(one, other, 2)]
    check("the code takes the lowest pair, then the lowest pair whose "
          "conformers no earlier start has used (not the cheaper (1, 2))",
          pairs == [(1, 1), (2, 2)], f"{pairs}")


def test_the_command_reference_help_matches_the_parser():
    print("\nthe manual's pasted --help blocks equal the parser's, byte for byte, "
          "at COLUMNS=90")

    from chemchi.cli import build_parser, subcommands

    manual = _doc("docs/commands.md")
    pasted = _pasted_help_blocks(manual)
    parser = build_parser()
    commands = subcommands(parser)
    saved = os.environ.get("COLUMNS")
    os.environ["COLUMNS"] = "90"
    try:
        rendered = {"global": parser.format_help(),
                    **{name: sub.format_help() for name, sub in commands.items()}}
    finally:
        if saved is None:
            os.environ.pop("COLUMNS", None)
        else:
            os.environ["COLUMNS"] = saved

    names = ("global", *commands)
    missing = [name for name in names if name not in pasted]
    check("the manual pastes a block for the global help and every registered command",
          not missing, f"no pasted block for: {', '.join(missing)}")
    stray = [name for name in pasted if name not in names]
    check("the manual pastes no block for a command the parser does not register",
          not stray, f"a pasted block for: {', '.join(stray)}")
    # The blocks are pasted from the supported floor's argparse. From 3.13
    # argparse writes `-o, --output FILE` for `-o FILE, --output FILE` and
    # wraps a usage line's groups at other points, so the CI's newest Python
    # compares what every version renders alike: each shown option
    # string the parser has appears in its pasted block.
    import argparse
    import re

    byte_for_byte = sys.version_info < (3, 13)
    parsers = {"global": parser, **commands}
    for name in names:
        if name not in pasted:
            continue
        label = "global" if name == "global" else f"chemchi {name}"
        if byte_for_byte:
            check(f"the manual's {label} block matches the parser",
                  pasted[name] == rendered[name],
                  _first_help_difference(pasted[name], rendered[name]))
            continue
        options = [option for action in parsers[name]._actions
                   if action.help != argparse.SUPPRESS
                   for option in action.option_strings]
        absent = [option for option in options
                  if not re.search(rf"(?<![\w-]){re.escape(option)}(?![\w-])", pasted[name])]
        check(f"the manual's {label} block names every option the parser has",
              not absent, f"not in the pasted block: {', '.join(absent)}")


def test_the_docs_name_group_selection():
    print("\nthe manual points at editing.md, which says how to select groups of atoms")

    from chemchi.shared import skillcheck

    manual = _doc("docs/workflows.md")
    section = manual.partition("## Selecting groups of atoms")[2].split("\n## ", 1)[0]
    check("the manual keeps the section and points at editing.md",
          "## Selecting groups of atoms" in manual and "editing.md" in section,
          "the section or its pointer is missing")
    editing = skillcheck.files()["editing.md"]
    check("the skill's editing topic names the command, ctrl+click, --clean-cuts "
          "and focus --group",
          "chemchi select" in editing and "--clean-cuts" in editing
          and "ctrl+click" in editing.lower() and "focus JOB --group" in editing,
          "the topic or one of the terms is missing")
    body = skill_body()
    check("the shipped skill says when and how to select atoms",
          "## Selecting atoms" in body and "as select" in body
          and "--molecule" in body and "--clean-cuts" in body,
          "the section or one of the terms is missing")


def test_the_docs_name_group_moves():
    print("\nthe manual points at the skill, which describes moving a group and QMAtoms")

    from chemchi.shared import skillcheck

    manual = _doc("docs/workflows.md")
    section = manual.partition("## Selecting groups of atoms")[2].split("\n## ", 1)[0]
    check("the manual keeps the section and points at editing.md",
          "## Selecting groups of atoms" in manual and "editing.md" in section,
          "the section or its pointer is missing")
    editing = skillcheck.files()["editing.md"]
    terms = ["--move-group", "--until-clear", "partial"]
    check("the skill's editing topic names moving a group and the bond-order warning",
          all(term in editing for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in editing))
    new_jobs = skillcheck.files()["new-jobs.md"]
    terms = ["--remove-qm", "qm_parity"]
    check("the skill's new-jobs topic names the QMAtoms rewrite",
          all(term in new_jobs for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in new_jobs))
    body = skill_body()
    terms = ["--move-group", "--remove-qm", "partial", "qm_boundary_cut"]
    check("the shipped skill names the move and QMAtoms flags and the bond-order warning",
          all(term in body for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in body))


def test_the_docs_name_compares_file_side():
    print("\nthe manual points at the skill, which names a structure file as a compare side")
    import re

    from chemchi.shared import skillcheck

    manual = _doc("docs/workflows.md")
    section = manual.partition("## Saving a structure")[2].split("\n## ", 1)[0]
    check("the manual keeps the saving section and points at monitoring.md",
          "## Saving a structure" in manual and "monitoring.md" in section,
          "the section or its pointer is missing")
    check("the manual no longer says every compare side must be a job",
          not re.search(r"each side is a job", manual, re.I),
          "the manual still says each side is a job")

    terms = ["structure file", ".xyz", "V2000", ".mol", ".sdf",
             "takes no geometry selection", "names the file"]
    monitoring = skillcheck.files()["monitoring.md"]
    passage = monitoring.partition("`chemchi compare A B`")[2].split("\n\n", 1)[0]
    check("the skill's monitoring topic names the file case, the no-selection rule "
          "and the mismatch refusal",
          all(term in passage for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in passage))
    check("the skill no longer says every compare side must be a job",
          not re.search(r"each side is a job", monitoring, re.I),
          "monitoring.md still says each side is a job")

    crest = skillcheck.files()["crest.md"]
    check("the skill's crest topic compares a copied crest_best.xyz with the job, "
          "not the job's own file",
          "compare DIR path/to/crest_best.xyz" in crest
          and "copied from elsewhere" in crest
          and "rather than needing a diff" in crest
          and "geom DIR --point 1" in crest
          and "compare DIR crest_best.xyz" not in crest,
          "the crest_best.xyz note does not name the comparison for a copy")


def test_the_docs_name_the_job_workflow():
    print("\nthe manual points at the skill, which describes the new job workflow")

    from chemchi.shared import skillcheck

    manual = _doc("docs/workflows.md", "docs/json-contract.md", "docs/tui.md")
    section = manual.partition("## A new job from an existing one")[2].split("\n## ", 1)[0]
    check("the manual keeps the section and points at new-jobs.md",
          "## A new job from an existing one" in manual and "new-jobs.md" in section,
          "the section or its pointer is missing")
    terms = ["hessian_incomplete", "schema 4", "liveness: pidfile"]
    check("the manual still names the hessian flag, schema 4 and pidfile liveness",
          all(term in manual for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in manual))
    new_jobs = skillcheck.files()["new-jobs.md"]
    terms = ["chemchi derive", "--inhess", "--replace", "chemchi clean", "chemchi files"]
    check("the skill's new-jobs topic names deriving, replacing, cleaning and files",
          all(term in new_jobs for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in new_jobs))
    body = skill_body()
    check("the shipped skill has the derivation section and the pidfile note",
          "## Deriving a job" in body and "liveness: pidfile" in body,
          "the section or the pidfile note is missing")


def test_the_docs_name_the_polish():
    print("\nthe manual names the theme file, Shift+arrows and SIGHUP")

    manual = _doc("docs/tui.md", "docs/workflows.md")
    check("the manual names settings.json, Shift+arrows and SIGHUP",
          "settings.json" in manual and "shift+arrows" in manual.lower()
          and "SIGHUP" in manual,
          "settings.json, Shift+arrows or SIGHUP is missing")


def test_the_docs_name_g():
    print("\nthe manual names the QM layer key, the derive line and the ANSI themes")

    manual = _doc("docs/tui.md")
    terms = ["`G`", "as derive", "ANSI"]
    check("the manual names `G`, the view's `as derive` line and the ANSI themes",
          all(term in manual for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in manual))


def test_the_docs_describe_the_barrier():
    print("\nthe shipped skill describes the barrier workflow")

    from chemchi.shared import skillcheck

    files = skillcheck.files()
    text = files.get("barrier.md", "")
    check("the skill has a barrier.md", bool(text), f"{sorted(files)}")
    terms = ["chemchi barrier", "RC", "PC", "single point", "IRC", "Wigner"]
    check("it names the command, the endpoints, the IRC, the level and the Wigner rate",
          all(term in text for term in terms),
          "missing: " + ", ".join(t for t in terms if t not in text))
    check("it says the temporary one-step IRC is deleted",
          "temporary" in text.lower() and "delet" in text.lower(),
          "no deletion of the temporary IRC")
    check("it gates an endpoint on being a minimum and its connectivity",
          "minimum" in text.lower() and "connectivity" in text.lower(),
          "no endpoint gate")
    manual = _doc("docs/commands.md")
    check("the manual names the barrier command",
          "### `chemchi barrier`" in manual, "no the manual help block")


def test_the_docs_describe_building():
    print("\nthe manual points at the skill, which describes building a molecule")

    from chemchi.cli import build_parser, skill
    from chemchi.shared import skillcheck

    manual = _doc("docs/workflows.md", "docs/commands.md")
    section = manual.partition("## Building a molecule")[2].split("\n## ", 1)[0]
    terms = ["## Building a molecule", "### `chemchi build`"]
    check("the manual keeps the section, the build reference and points at building.md",
          all(term in manual for term in terms) and "building.md" in section,
          "missing: " + ", ".join(term for term in terms if term not in manual)
          + ("" if "building.md" in section else ", building.md"))
    building = skillcheck.files()["building.md"]
    check("the skill's building topic says RDKit is a dependency and names the SMILES caveats",
          "RDKit" in building and "dependency" in building
          and "ETKDGv3" in building and "MMFF94" in building,
          "RDKit's dependency line or a SMILES caveat is missing")
    text = ("\n".join(skill.all_files(build_parser()).values()))
    terms = ["chemchi build", "chemchi new", "[*:1]"]
    check("the shipped skill names new and build and the fragment's ends",
          all(term in text for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in text))
    check("the shipped skill names `kept_atoms` and so the two atom frames",
          "kept_atoms" in text,
          "the skill does not name kept_atoms")


def test_ring_warning_documentation_states_its_limits():
    print("\nthe ring warning names its heuristic and its blind spots")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    rings = " ".join((root / "src" / "chemchi" / "core" / "rings.py")
                     .read_text(encoding="utf-8").split())
    building = " ".join((root / "src" / "chemchi" / "skill" / "building.md")
                        .read_text(encoding="utf-8").split())
    skill = {path.name: " ".join(path.read_text(encoding="utf-8").split())
             for path in (root / "src" / "chemchi" / "skill").glob("*.md")}

    limits = ["binary heuristic",
              "not standard puckering classification or molecular identity",
              "chair inversion", "non-chair-to-non-chair",
              "broken ring edges are reported as bond changes",
              "not as this warning"]
    for name, text in (("core/rings.py", rings), ("skill/building.md", building)):
        missing = [phrase for phrase in limits if phrase not in text.casefold()]
        check(f"{name} states the binary heuristic and its limits",
              not missing, f"{missing}")

    additions = ["After they start the relaxation",
                 "heuristic chair reading changed (conformer warning)",
                 "`heuristic chair reading: yes`",
                 "`heuristic chair reading: no`"]
    missing = [phrase for phrase in additions if phrase not in building]
    check("building.md names the warning, its yes/no readings and that the check "
          "follows the relaxation", not missing, f"{missing}")
    banned = ["changed shape (`chair` or `not a chair`)",
              "placement moves the kept", "placement moves retained",
              "moves the kept atoms", "moves the retained atoms"]
    found = [phrase for phrase in banned if phrase in building]
    check("building.md drops the old shape claim and the placement overclaim",
          not found, f"{found}")

    leaked = [name for name, text in [("core/rings.py", rings), *skill.items()]
              if "different molecule" in text]
    check("nothing calls a changed reading a different molecule", not leaked, f"{leaked}")
    explore = " ".join((root / "src" / "chemchi" / "core" / "explore_plan.py")
                       .read_text(encoding="utf-8").split())
    check("the composition refusal keeps its different-molecules wording",
          "different molecules" in explore, "the composition refusal is missing")
    check("docking.md keeps its generic docking wording",
          "The guest is docked onto the host" in skill["docking.md"],
          "the docking description is missing")


def test_the_docs_name_displace():
    print("\nthe manual and the shipped skill describe displacing along a mode")

    from chemchi.cli import build_parser, skill

    manual = _doc("docs/commands.md")
    terms = ["chemchi displace", "displacement", "amplitude", "direction",
             "### `chemchi displace`",
             "displace            displace a geometry along one of a job's normal modes"]
    check("the manual names the displacement, amplitude and direction, pastes the "
          "--help and lists it in the global command list",
          all(term in manual for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in manual))
    text = ("\n".join(skill.all_files(build_parser()).values()))
    terms = ["chemchi displace", "--direction", "--amplitude"]
    check("the shipped skill names displace, the direction and the amplitude",
          all(term in text for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in text))


def test_the_workflow_sections_point_at_the_skill():
    print("\nthe manual's workflow sections are short pointers naming the skill file")

    manual = _doc("docs/workflows.md")
    lines = manual.split("\n")
    starts = {line: i for i, line in enumerate(lines) if line.startswith("## ")}
    owners = {
        "## Saving a structure": ["monitoring.md"],
        "## Reaction paths": ["barrier.md", "explore.md", "ts-multilevel.md"],
        "## xtb and CREST": ["crest.md"],
        "## A new job from an existing one": ["new-jobs.md"],
        "## Docking two jobs": ["docking.md"],
        "## Changing a geometry": ["editing.md"],
        "## Selecting groups of atoms": ["editing.md"],
        "## Building a molecule": ["building.md"],
        "## Running CREST": ["crest.md"],
    }
    missing = [name for name in owners if name not in starts]
    check("every mapped heading still exists", not missing, f"missing: {missing}")
    long = []
    unsigned = []
    for name, files in owners.items():
        if name not in starts:
            continue
        start = starts[name]
        end = min((i for i in starts.values() if i > start), default=len(lines))
        body = "\n".join(lines[start + 1:end])
        if end - start - 1 > 10:
            long.append(f"{name}: {end - start - 1} lines")
        unsigned.extend(f"{name}: {file}" for file in files if file not in body)
    check("every pointer's body is at most ten lines", not long, f"{long}")
    check("every pointer names the skill file that owns the workflow",
          not unsigned, f"{unsigned}")


def test_the_chemistry_package_reports_rdkit():
    print("\nthe chemistry package reports RDKit")
    import chemchi.build

    version = chemchi.build.rdkit_version()
    check("chemchi.build reports RDKit's version and refuses with a ValueError",
          version.startswith("20") and issubclass(chemchi.build.BuildError, ValueError),
          f"rdkit {version!r}")


def test_the_skill_states_the_unattended_path():
    print("\n#410: explore.md's Unattended section is the one path with no "
          "person present, and the cuts that made room for it kept their facts")
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    path = root / "src" / "chemchi" / "skill" / "explore.md"
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    opening = next((i for i, line in enumerate(lines)
                    if line.strip() == "## Unattended"), None)
    check("explore.md has one `## Unattended` heading and lists it in the "
          "contents",
          opening is not None
          and [line.strip() for line in lines].count("## Unattended") == 1
          and "- Unattended" in lines[:20], f"{opening}")
    if opening is None:
        return
    end = next((i for i in range(opening + 1, len(lines))
                if lines[i].startswith("## ")), len(lines))
    section = "\n".join(lines[opening:end])
    flat = " ".join(section.split())
    fence = re.search(r"```sh sequence\n(.*?)```", section, re.S)
    block = fence.group(1) if fence else ""
    check("its block runs the caller's region and solvent, the plan with "
          "--crest-ok all and --ts, never --no-irc",
          "--atoms" in block and "--plan --solvent NAME" in block
          and "--crest-ok all" in block and "--ts" in block
          and "--no-irc" not in block and "--status" in block, block)
    check("it says the ask-user widget rule, the two-turn rule and the "
          "approval after --plan do not apply on this path",
          "ask-user widget rule" in flat and "two-turn rule" in flat
          and "the approval after `--plan`" in flat
          and "do not apply" in flat, flat[:600])
    check("it names the fresh folder, each override and the consent line",
          "fresh folder" in flat
          and all(flag in flat for flag in (
              "--starts", "--ceiling", "--refresh-crest")) and "`consent:` line" in flat, flat[:800])
    check("it names the plan's solvent and the fresh-folder rule",
          "--solvent NAME" in flat and "fresh folder" in flat, flat[:800])
    short = text.split("## The short path", 1)[1].split("\n## ", 1)[0]
    check("the short path names the Unattended section", "## Unattended" in short,
          short[-300:])
    words = " ".join(text.split())
    for fact in ("its charge is its own job input's",
                 "a job that states no charge is refused",
                 "a run above 1,000 non-bond pairs is refused with the exact "
                 "count and `--atoms`",
                 "A failed IRC retries on the next `--ts`"):
        check(f"a cut kept the fact: {fact[:50]}", fact in words, fact)
    check("the region sentences promise no partial rerun: a wider region is "
          "a new enumeration, and the plan lists the grids it does not hold "
          "as new",
          "only the new scans run" not in words
          and "a wider region is a new `propose --enumerate`, which replaces "
              "`candidates.json`, so `--plan` runs again" in words
          and "plans the grids the folder does not hold as `new grids`" in words,
          words[:200])
    stale = []
    for base in ("src", "docs/skill-evals", *(page.relative_to(root).as_posix()
                                              for page in _manual_pages(root))):
        target = root / base
        for file in ([target] if target.is_file() else sorted(target.rglob("*"))):
            if not file.is_file() or file.suffix in (".pyc", ".json") and (
                    "skill-evals" not in str(file)):
                continue
            body = file.read_text(encoding="utf-8", errors="replace")
            if re.search(r"two broken|raise .?--max-break.? to 3", body, re.I):
                stale.append(str(file.relative_to(root)))
    check("no source, doc or README line says `two broken` or raises "
          "--max-break to 3", not stale, f"{stale}")
    cli = " ".join(file.read_text(encoding="utf-8")
                   for file in (root / "src" / "chemchi" / "cli").rglob("*.py"))
    check("no command has an unattended flag or mode", "unattended" not in cli.lower(),
          "the CLI names one")
    records = " ".join((root / "src" / "chemchi" / "core" / name).read_text(
        encoding="utf-8") for name in ("candidates.py", "explore_records.py"))
    check("the Candidates records have no `mode` key", '"mode"' not in records,
          "a record names a mode")


def test_the_skill_states_the_niche():
    print("\n#372: the skill states the tool's niche and every known limit")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    text = (root / "src" / "chemchi" / "skill" / "explore.md").read_text()
    flat = " ".join(text.split())
    check("the skill states the niche in the spec's words",
          "Fast, steerable generation of real GFN2 saddles and their reactions "
          "for one pair, as a starting point for higher-level work" in flat,
          flat[:400])
    for phrase in ("A reaction forming three bonds has no set",
                   "+150 is an xtb height for choosing what to look at, not a "
                   "chemical barrier",
                   "A clean result means not found in this search, not ruled out",
                   "Charged Candidates are planned like neutral ones",
                   "conformer search takes hours",
                   "A reused ensemble is only what that search found",
                   "10-conformer default is chosen for cost"):
        check(f"the skill states the limit: {phrase[:40]}", phrase in text,
              f"{phrase!r}")


def test_explore_is_registered_and_named_in_the_skill():
    print("\n#307: explore is a registered command, named in the skill, and "
          "its --help is pasted into the manual")
    from pathlib import Path

    from chemchi.cli import build_parser, subcommands

    repo = Path(__file__).resolve().parents[1]
    manual = _doc("docs/commands.md")
    skill = (repo / "src" / "chemchi" / "skill" / "SKILL.md").read_text(
        encoding="utf-8")
    commands = subcommands(build_parser())
    check("explore is a registered command with --plan and --status",
          "explore" in commands, f"{sorted(commands)[:30]}")
    check("the skill names explore in its prose", "chemchi explore" in skill,
          "SKILL.md does not name it")
    check("the manual holds explore --help at COLUMNS=90",
          "### `chemchi explore`" in manual
          and "with --plan: an ALPB solvent" in manual,
          "the manual block is missing")


def test_the_skill_consents_on_the_starts():
    print("\n#369, #372: explore.md's plan consent names --starts and its default, "
          "and no docking flag")
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    text = (repo / "src" / "chemchi" / "skill" / "explore.md").read_text(
        encoding="utf-8")
    flat = " ".join(text.split())
    check("the plan consent names --starts, default 2",
          "--starts N" in flat and "default 2" in flat, flat[:300])
    check("the plan consent names no docking flag",
          "--poses" not in flat and "--conformers" not in flat, flat[:600])


def test_the_skill_says_a_failed_irc_retries():
    print("\n#367, #372: explore.md says a failed IRC retries on the next --ts")
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1]
            / "src" / "chemchi" / "skill" / "explore.md").read_text()
    paragraph = next((part for part in text.split("\n\n")
                      if "cut exploration resumes" in part), "")
    words = " ".join(paragraph.split())
    check("explore.md says a failed IRC retries on the next --ts",
          "A failed IRC retries on the next `--ts`" in words, paragraph[:600])


def test_the_docs_record_the_orca_licence_reading():
    print("\ndocs/licence-and-scope.md is dated, names the June 2025 EULA, and gives "
          "every clause its § row")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    problems = licence_page_problems(root)
    check("the page is dated 2026-10-24, names the June 2025 EULA shipped with "
          "ORCA 6.1.1, leaves six questions open, and every "
          "clause-table row begins with its § reference",
          not problems, "; ".join(problems))


def test_the_package_source_can_fetch_no_orca():
    print("\nsrc/chemchi holds no ORCA download host and no install command "
          "that names ORCA (§3a)")
    import tempfile
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    problems = source_licence_problems(root / "src" / "chemchi")
    check("the package source is clean, so it cannot download or install ORCA",
          not problems, "; ".join(problems))

    with tempfile.TemporaryDirectory(prefix="chemchi_licence_") as tmp:
        tree = Path(tmp)
        (tree / "downloader.py").write_text(
            "import asyncio\n"
            "import subprocess\n"
            "CMD = ['pip', 'install', 'orca']\n"
            "subprocess.run(\n"
            "    ['pip', 'install', 'orca'],\n"
            ")\n"
            "from subprocess import run\n"
            "run(['pip', 'install', 'orca'])\n"
            "CMD2: str = 'pip install orca'\n"
            "CMD3 = f'curl -LO {MIRROR}/orca_6_1_1.tar.xz'\n"
            "def f():\n"
            "    return 'pip install orca'\n"
            "async def g():\n"
            "    await asyncio.create_subprocess_exec('pip', 'install', 'orca')\n"
            "subprocess.run(['wget', '--no-check-certificate', "
            "'https://mirror.example/orca_6_1_1.tar.xz'])\n"
            "subprocess.run(['pip', 'install', '--no-deps', 'orca'])\n"
            "url = 'https://orcaforum.kofo.mpg.de/download'\n"
            "text = 'chemchi never fetches orca'\n"
            "other = 'the pipelines start with chemchi'\n"
            "# An ORCA job is apt to stall when the disk fills.\n"
            "# chemchi never runs pip or curl to fetch ORCA; the person "
            "installs it.\n"
            "# Do not run `pip install orca`.\n"
            "def h():\n"
            "    \"\"\"Never run pip install orca.\"\"\"\n"
            "p.add_argument('--x', help='chemchi never runs pip install orca')\n"
            "raise SystemExit('chemchi never runs pip install orca; "
            "install ORCA yourself')\n"
            "CMD4 = \\\n"
            "    'pip install orca'\n"
            "CMD5 = 'pip install ' \\\n"
            "    'orca'\n"
            "CMD6 = 'cd /opt && pip install orca'\n"
            "CMD7 = '/usr/bin/pip install orca'\n"
            "CMD8 = 'PIP_NO_INPUT=1 pip install orca'\n"
            "CMD9 = f'{PIP} install orca'\n"
            "CMD10 = ['/usr/bin/pip', 'install', 'orca']\n"
            "Path('get.sh').write_text('#!/bin/sh\\ncurl -LO "
            "https://mirror.example/orca_6_1_1.tar.xz\\n')\n"
            "submit_job('cd /opt && pip install orca')\n"
            "p.add_argument('--py', help='Python to use; chemchi never runs "
            "pip install orca')\n"
            "raise SystemExit('Python 3.11 or newer is needed; chemchi never "
            "installs ORCA with pip')\n"
            "RUN_HINT = 'chemchi never runs pip install orca'\n"
            "print(f'{run_dir}: chemchi never runs pip install orca')\n"
            "CMD11 = 'bash <(curl -fsSL https://mirror.example/orca.sh)'\n"
            "SCRIPT2 = b'curl -LO https://mirror.example/orca_6_1_1.tar.xz'\n"
            "p.add_argument('--orca', help='Path to ORCA; pip cannot install orca')\n"
            "raise SystemExit('ORCA not found | curl and pip never fetch ORCA here')\n"
            "p.add_argument('--orca', help=f'{NOTE} install ORCA yourself')\n"
            "p.add_argument('--env', help='Conda environment that holds ORCA')\n"
            "CMD12 = 'curl mirror.example/orca_6_1_1.tar.xz -o orca.tar.xz'\n"
            "CMD13 = 'conda create -n orca -c conda-forge orca'\n"
            "CMD14 = 'pip download orca'\n"
            "CMD15 = 'yum localinstall orca.rpm'\n"
            "CMD16 = 'brew reinstall orca'\n"
            "CMD17 = f'{self.pip} install orca'\n"
            "CMD18 = rf'{PIP} install orca'\n"
            "CMD19 = f'{sys.executable} -m pip install orca'\n"
            "p.add_argument('--archive', help='Tar file of ORCA outputs to unpack')\n"
            "CMD20 = 'tar xpf orca_6_1_1.tar.xz'\n"
            "CMD21 = 'tar xaf orca_6_1_1.tar.xz'\n"
            "CMD22 = 'tar xvpf orca_6_1_1.tar.xz'\n"
            "SCRIPT3 = \"\"\"#!/bin/bash\\ntar xpf orca_6_1_1.tar.xz\\n\"\"\"\n"
            "CMD23 = f'{PIP} download orca'\n"
            "p.add_argument('--env', help='Conda env that holds ORCA')\n"
            "p.add_argument('--env', help='Conda run prefix used for ORCA jobs')\n"
            "p.add_argument('--x', help='Curl e.g. the ORCA forum yourself')\n"
            "CMD24 = 'xz -dc orca_6_1_1.tar.xz | tar x'\n"
            "CMD25 = 'tar xJ -f orca_6_1_1.tar.xz'\n"
            "CMD26 = 'conda env create -n orca -f env.yml'\n"
            "CMD27 = 'conda run pip install orca'\n"
            "CMD28 = 'wget orca_6_1_1.tar.xz'\n"
            "raise SystemExit('Tar failed to unpack the ORCA outputs')\n"
            "p.add_argument('--fmt', help='Tar format for ORCA output bundles')\n"
            "SCRIPT4 = \"\"\"#!/bin/bash\n"
            "tar xJf orca_6_1_1.tar.xz\n"
            "\"\"\"\n"
            "SCRIPT5 = \"\"\"#!/bin/bash\\nset -e\\ncd /opt\n"
            "tar xJf orca_6_1_1.tar.xz\n"
            "\"\"\"\n"
            "CMD29 = 'tar xpf $TARBALL -C /opt/orca'\n"
            "CMD30 = 'tar xJ -C /opt/orca -f orca_6_1_1.tar.xz'\n"
            "CMD31 = 'conda run -p /opt/conda/envs/x pip install orca'\n"
            "p.add_argument('--out', help='ORCA outputs | Tar archive of the "
            "job folder')\n"
            "p.add_argument('--x', help='Tar extracts orca_6 archives the "
            "user downloaded')\n"
            "CMD32 = '/usr/bin/tar xJf orca_6_1_1.tar.xz'\n"
            "CMD33 = 'tar xvzpsf orca_6_1_1.tar.gz'\n"
            "p.add_argument('--out', help='ORCA outputs | Tar file of the job')\n"
            "p.add_argument('--x', help='Tar the job folder before sending it "
            "to ORCA users')\n"
            "CMD34 = 'tar zxvf orca_6_1_1.tar.gz'\n"
            "CMD35 = 'tar xof orca_6_1_1.tar.xz'\n"
            "CMD36 = 'cd /opt && sudo tar xJf orca_6_1_1.tar.xz'\n"
            "p.add_argument('--x', help='Tar that ORCA folder first')\n"
            "p.add_argument('--x', help='Tar data of ORCA jobs')\n"
            "CMD37 = 'cat orca_6_1_1.tar | tar xvp -C /opt'\n"
            "p.add_argument('--x', help='Tar up the ORCA folder first')\n"
            "p.add_argument('--x', help='Tar it for ORCA users')\n"
            "p.add_argument('--x', help='Tar or zip the ORCA outputs')\n"
            "p.add_argument('--x', help='Tar for ORCA users to read')\n"
            "p.add_argument('--x', help='Tar after ORCA finishes')\n"
            "p.add_argument('--out', help='ORCA outputs | Tar each job folder')\n"
            "p.add_argument('--out', help='ORCA outputs | Tar them first')\n"
            "p.add_argument('--out', help='ORCA outputs | Tar bundle of the job')\n"
            "p.add_argument('--out', help='ORCA outputs | Tar this folder')\n"
            "raise SystemExit('ORCA failed | Tar not found')\n"
            "CMD39 = 'xzcat orca_6_1_1.tar.xz | tar xvp -C /opt'\n"
            "CMD40 = 'zstd -dc orca_6_1_1.tar.zst | tar xvp -C /opt'\n"
            "CMD41 = 'pigz -dc orca_6_1_1.tar.gz | tar xvp -C /opt'\n"
            "p.add_argument('--out', help='SSH host for ORCA | Tar each job')\n"
            "p.add_argument('--out', help='Cat the ORCA output | Tar them first')\n"
            "p.add_argument('--out', help='Curl ORCA yourself | Tar this folder')\n"
            "CMD42 = 'wget $ORCA'\n"
            "CMD43 = 'curl $ORCA -o orca.tar.xz'\n"
            "CMD44 = 'cat orca_6_1_1 | tar xvp -C /opt'\n"
            "CMD45 = 'zcat orca | tar xvp -C /opt'\n"
            "p.add_argument('--out', help='SSH host, e.g. the ORCA node | Tar each job')\n"
            "p.add_argument('--out', help='Cat the ORCA outputs (.out) | Tar them first')\n"
            "p.add_argument('--out', help='SSH host/cluster for ORCA | Tar each job')\n"
            "CMD46 = 'lz4cat orca.lz4 | tar xvp -C /opt'\n"
            "CMD47 = 'zstdcat orca.tzst | tar xvp -C /opt'\n"
            "CMD48 = 'cat orca.tbz2 | tar xvp -C /opt'\n"
            "CMD49 = 'cat ./orca | tar xvp -C /opt'\n"
            "CMD50 = 'cat ~/orca.run | tar xvp -C /opt'\n"
            "CMD51 = 'tar czf \"$CHEMCHI_ROOT/archive.tgz\" jobs'\n"
            "subprocess.run(['bash', '-c', 'echo $CHEMCHI_ROOT'])\n"
            "p.add_argument('--out', help='SSH into the node that runs ORCA. | "
            "Tar each job')\n"
            "p.add_argument('--out', help='Cat the ORCA .out files | Tar each job')\n"
            "p.add_argument('--out', help='Cat the outputs of ORCA. | Tar them first')\n"
            "p.add_argument('--out', help='Tee ORCA output ... | Tar each job')\n"
            "CMD52 = 'cat ../orca | tar xvp -C /opt'\n"
            "CMD53 = 'cat ../dist/orca | tar xvp -C /opt'\n"
            "CMD54 = 'cat .orca | tar xvp -C /opt'\n"
            "CMD55 = 'cat dist/orca | tar xvp -C /opt'\n"
            "CMD56 = 'cat orca.run | tar xvp -C /opt'\n"
            "p.add_argument('--out', help='Cat ORCA.out files | Tar each job')\n"
            "p.add_argument('--out', help='SSH to ORCA nodes (e.g. ./runs) | "
            "Tar each job')\n"
            "p.add_argument('--out', help='Cat ORCA / xtb outputs | Tar each job')\n"
            "CMD57 = 'cat /tmp/pkg | tar xvp -C /opt/orca'\n"
            "CMD58 = 'zcat /tmp/pkg | tar xvp -C /opt/orca'\n"
            "CMD59 = 'cat ~/Downloads/pkg | tar xvp -C ~/orca'\n"
            "CMD60 = 'cat ./download | tar xvp -C orca'\n"
            "p.add_argument('--out', help='cat ORCA.out files | tar each job')\n"
            "p.add_argument('--out', help='ssh to ORCA nodes (see ./runs) | "
            "tar each job')\n"
            "p.add_argument('--out', help='cat ORCA / xtb outputs | tar each job')\n"
            "p.add_argument('--out', help='cat the ORCA .out files | tar each job')\n"
            "CMD61 = 'cat ORCA.run | tar xvp -C /opt'\n"
            "CMD62 = 'cat Orca.pkg | tar xvp -C /opt'\n"
            "CMD63 = 'zcat ORCA.bundle | tar xvp -C /opt'\n"
            "CMD64 = 'ssh host cat /tmp/pkg | tar xvp -C /opt/orca'\n"
            "CMD65 = 'ssh -p 2222 host cat /tmp/pkg | tar xvp -C /opt/orca'\n"
            "CMD66 = 'ssh -i key host cat /tmp/pkg | tar xvp -C /opt/orca'\n"
            "CMD67 = 'ssh -i ~/.ssh/id host cat orca.tar | tar xvp -C /opt'\n"
            "CMD68 = 'cat ORCA.run 2>/dev/null | tar xvp -C /opt'\n"
            "p.add_argument('--out', help='ssh -X to ORCA nodes | tar each job')\n"
            "p.add_argument('--out', help='cat the ORCA.out | tar each job')\n"
            "CMD69 = 'ssh host -p 2222 cat /tmp/pkg | tar xvp -C /opt/orca'\n"
            "CMD70 = 'ssh -tp 2222 host cat /tmp/pkg | tar xvp -C /opt/orca'\n"
            "CMD71 = \"ssh -t host 'cat /tmp/pkg' | tar xvp -C /opt/orca\"\n"
            "CMD72 = 'dd if=ORCA.run | tar xvp -C /opt'\n"
            "CMD73 = 'cat ORCA.part1 ORCA.part2 | tar xvp -C /opt'\n"
            "CMD74 = 'ssh -oStrictHostKeyChecking=no host cat /tmp/pkg | "
            "tar xvp -C /opt/orca'\n"
            "CMD75 = 'ssh -t host sudo cat /tmp/pkg | tar xvp -C /opt/orca'\n"
            "p.add_argument('--out', help='ssh -o BatchMode=yes to ORCA nodes "
            "| tar each job')\n"
            "p.add_argument('--out', help='ssh -l orca to ORCA nodes | "
            "tar each job')\n"
            "CMD76 = \"ssh -t host 'sudo cat /tmp/pkg' | tar xvp -C "
            "/opt/orca\"\n"
            "CMD77 = \"ssh -t host 'sudo -u root cat /tmp/pkg' | "
            "tar xvp -C /opt/orca\"\n"
            "CMD78 = 'ssh host /usr/bin/cat /tmp/pkg | tar xvp -C "
            "/opt/orca'\n"
            "CMD79 = \"ssh host '/bin/cat /tmp/pkg' | tar xvp -C "
            "/opt/orca\"\n"
            "CMD80 = 'ssh -t host env -S cat /tmp/pkg | tar xvp -C /opt/orca'\n"
            "CMD81 = 'ssh -t host sudo -p \"Password: \" cat /tmp/pkg | "
            "tar xvp -C /opt/orca'\n"
            "CMD82 = 'ssh -t host sudo -D \"/opt/my dir\" cat /tmp/pkg | "
            "tar xvp -C /opt/orca'\n"
            "CMD83 = 'ssh -t host env -u \"MY VAR\" cat /tmp/pkg | "
            "tar xvp -C /opt/orca'\n"
            "CMD84 = 'ssh -t host sudo -a pam cat /tmp/pkg | "
            "tar xvp -C /opt/orca'\n"
            "CMD85 = \"ssh host 'FOO=1 cat /tmp/pkg' | tar xvp -C "
            "/opt/orca\"\n"
            "CMD86 = 'ssh host \"cat /tmp/pkg | tar xvp -C /opt/orca\"'\n"
            "CMD87 = \"ssh host 'FOO=1 sudo cat /tmp/pkg' | tar xvp -C "
            "/opt/orca\"\n"
            "CMD88 = 'ssh host FOO=\"a b\" cat /tmp/pkg | tar xvp -C "
            "/opt/orca'\n"
            "CMD89 = 'ssh host sudo FOO=\"a b\" cat /tmp/pkg | tar xvp -C "
            "/opt/orca'\n"
            "CMD90 = 'ssh host env LANG=\"en US\" cat /tmp/pkg | "
            "tar xvp -C /opt/orca'\n")
        (tree / "skill.md").write_text(
            "# Installing\n"
            "Never run pip install ORCA.\n"
            "To get ORCA, run `pip install orca` first.\n"
            "\n"
            "    wget https://mirror.example/orca_6_1_1.tar.xz\n"
            "\n"
            "```bash\n"
            "pip install orca\n"
            "wget https://mirror.example/orca_6_1_1.tar.xz\n"
            "```\n")
        found = source_licence_problems(tree)
        check("every ordinary Python shape of the install command (a list, a "
              "split call, an imported run, an annotated or f-string "
              "assignment, a return, create_subprocess_exec) and the host are "
              "named with their file, line and §3a",
              all(any(f"downloader.py:{n}:" in p and "§3a" in p for p in found)
                  for n in (3, 5, 8, 9, 10, 12, 14, 15, 16, 17, 28, 29, 30,
                            31, 32, 33, 34, 35, 36, 37, 42, 43, 48, 49, 50,
                            51, 52, 53, 54, 55, 57, 58, 59, 60, 61, 65, 66, 67,
                            68, 69, 73, 76, 78, 79, 80, 83, 84, 87, 88, 89,
                            92, 103, 104, 105, 109, 110, 111, 112, 116, 117,
                            118, 119, 120, 127, 128, 129, 130, 131, 135, 136,
                            137, 138, 143, 144, 145, 146, 147, 148, 149, 150,
                            153, 154, 155, 156, 157, 158, 159, 162,
                            163, 164, 165, 166, 167, 168, 169, 170,
                            171, 172, 173, 174, 175, 176)), f"{found}")
        check("a comment, a docstring, a help or error message that says "
              "chemchi does not install ORCA (even when it starts with Python, "
              "Conda or Tar, or a command after a semicolon or pipe, or sits "
              "beside a RUN_ name), or a line that merely names chemchi is not "
              "a match",
              not any(f"downloader.py:{n}:" in p for p in found
                      for n in (18, 19, 20, 21, 22, 24, 25, 26, 38, 39, 40,
                                41, 44, 45, 46, 47, 56, 62, 63, 64, 70, 71,
                                81, 82, 85, 86, 90, 91, 93, 94, 95, 96, 97,
                                98, 99, 100, 101, 102, 106, 107, 108, 113, 114,
                                115, 121, 122, 123, 124, 125, 126, 132, 133,
                                134, 139, 140, 141, 142, 151, 152, 160,
                                161)),
              f"{found}")
        check("a fenced block, an indented block and an inline backtick span "
              "in a shipped skill file are matches, and prose beside them is not",
              all(any(f"skill.md:{n}:" in p and "§3a" in p for p in found)
                  for n in (3, 5, 8, 9))
              and not any("skill.md:2:" in p for p in found), f"{found}")


def test_the_built_distribution_carries_the_licence_and_no_job_output():
    print("\nthe built sdist and wheel carry the MIT licence and no ORCA "
          "binary, job output or session transcript (§3a, §3c)")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    members, licence, output = _distribution_members(root)
    check("the sdist and the wheel build from a temporary copy",
          members is not None, output[-1000:])
    if members is None:
        return
    problems = distribution_problems(members, licence)
    check("both artifacts carry the LICENSE text and no forbidden member",
          not problems, "; ".join(problems))

    synthetic = {
        "sdist": {"chemchi-0.1.0/PKG-INFO": b"metadata"},
        "wheel": {"chemchi-0.1.0.dist-info/licenses/LICENSE": licence,
                  "chemchi/job.out": b"a real output\n",
                  "transcripts/2026-10-12-run.md": b"a transcript\n",
                  "orca": b"\x7fELF rest of a binary"},
    }
    found = distribution_problems(synthetic, licence)
    check("the inspector names a missing licence, a job output, a transcript "
          "and an executable named after ORCA",
          any("sdist" in p and "LICENSE" in p for p in found)
          and any("job.out" in p for p in found)
          and any("transcripts" in p for p in found)
          and any("executable" in p and "orca" in p for p in found),
          f"{found}")


def test_the_charge_mismatch_flag_is_in_order_and_documented():
    print("\ncrest_charge_mismatch sits between docker_topology and no_log, and is documented")
    from chemchi.core.report import RED_FLAGS
    from chemchi.core.status import FLAG_CODES
    from chemchi.shared import skillcheck

    index = FLAG_CODES.index("crest_charge_mismatch") if "crest_charge_mismatch" in FLAG_CODES else -1
    check("FLAG_CODES holds it directly after docker_topology and directly before no_log",
          index > 0 and FLAG_CODES[index - 1] == "docker_topology"
          and FLAG_CODES[index + 1] == "no_log",
          f"{FLAG_CODES}")
    check("it is a yellow flag, not a red one", "crest_charge_mismatch" not in RED_FLAGS,
          f"{RED_FLAGS}")
    contract = _doc("docs/json-contract.md")
    code_list = contract.partition("Flag codes are part of the JSON contract:")[2].split("\n\n", 1)[0]
    check("docs/json-contract.md's code list names it between docker_topology and no_log",
          "`docker_topology`, `crest_charge_mismatch`, `no_log`" in " ".join(code_list.split()),
          f"{code_list!r}")
    skill_flags = skillcheck.files()["SKILL.md"].partition("## Attention flags")[2].split("\n## ", 1)[0]
    rows = [line for line in skill_flags.splitlines() if line.startswith("| `crest_charge_mismatch`")]
    check("the SKILL.md flag table has its row, between docker_topology and no_log",
          len(rows) == 1
          and skill_flags.index("| `docker_topology`") < skill_flags.index(rows[0])
          < skill_flags.index("| `no_log`"),
          f"{rows}")


def test_the_docs_describe_running_xtb_and_crest():
    print("\nthe manual points at the skill, which says how to write, hold, run and stop a job")

    from chemchi.cli import build_parser, skill
    from chemchi.shared import skillcheck

    manual = _doc("docs/workflows.md")
    section = manual.partition("## Running CREST")[2].split("\n## ", 1)[0]
    check("the manual keeps the section and points at crest.md",
          "## Running CREST" in manual and "crest.md" in section,
          "the section or its pointer is missing")
    text = ("\n".join(skill.all_files(build_parser()).values()))
    check("the shipped skill names the CREST, hold and method flags",
          "--crest" in text and "--hold" in text and "--method" in text,
          "one of the flags is missing")
    crest = skillcheck.files()["crest.md"]
    check("the skill's crest topic names job.toml and the $constrain block",
          "job.toml" in crest and "$constrain" in crest,
          "the job file or the block is missing")
    missing = [word for word in ("--method orca", "--orca-input", "job.orcatemplate",
                                 "crest_orca_cost", "first line", "closed-shell",
                                 "crest_orca_spin", "crest_charged_tautomerize")
               if word not in crest]
    stale = [word for word in ("(`check` refuses it", "--orca-memory", "--orca-threads",
                               "--orca-template", "%cpcm")
             if word in crest]
    check("the skill's crest topic describes an ORCA level, its template and its cost warning",
          not missing and not stale, f"missing: {missing}, stale: {stale}")
    missing = [word for word in ("--orca-input", "job.orcatemplate", "crest_orca_cost",
                                 "explicit yes", "first line", "closed-shell")
               if word not in text]
    stale = [word for word in ("--orca-memory", "--orca-threads", "--orca-template", "%cpcm")
             if word in text]
    check("the skill describes an ORCA level and the person's explicit yes",
          not missing and not stale, f"missing: {missing}, stale: {stale}")


def test_the_docs_name_the_pair_view():
    print("\nthe command reference's focus block carries --beside")
    manual = _doc("docs/commands.md")
    check("the manual's focus block carries both pair flags",
          "--beside JOB" in manual and "--beside-atoms J,…" in manual,
          "the focus block is stale")


def test_describe_is_registered_after_connectivity_and_named_in_the_skill():
    print("\ndescribe: registered after connectivity, named in SKILL.md within 285 lines")

    from chemchi.cli import skill
    from chemchi.cli.commands import COMMANDS

    names = [command.name for command in COMMANDS]
    check("describe is in COMMANDS directly after connectivity",
          names.index("describe") == names.index("connectivity") + 1,
          f"{names[max(0, names.index('describe') - 1):names.index('describe') + 2]}")
    body = skill.skill_md()
    check("SKILL.md names describe in its prose and is at most 285 lines",
          "chemchi describe" in body and len(body.splitlines()) <= 285,
          f"{len(body.splitlines())} lines; named={'chemchi describe' in body}")
    manual = _doc("docs/commands.md")
    check("the manual pastes the describe --help block without removed flags",
          "### `chemchi describe`" in manual and "--ref REF" in manual
          and "--point N | --step S" in manual
          and "--fukui" not in manual and "--pairs" not in manual,
          "the manual's describe block is missing or stale")


def test_the_docs_describe_the_coordinate_grid():
    print("\n#547: the skill, glossary and ADRs describe Coordinate grids")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    skill = root / "src" / "chemchi" / "skill"
    explore = (skill / "explore.md").read_text()
    check("explore.md is within its 500-line cap", len(explore.splitlines()) <= 500,
          f"{len(explore.splitlines())}")
    words = " ".join(explore.split())
    check("explore.md names the grid, its Drivers, its barrier and region_atoms",
          all(term in words for term in ("Coordinate grid", "Driver", "barrier",
                                          "region_atoms")), words[:400])
    forbidden = ("--screen", "one-bond", "proton-transfer", "nested",
                 "concerted scan", "--charged-concerted")
    found = sorted({term for path in skill.rglob("*") if path.is_file()
                    for term in forbidden if term.lower() in
                    path.read_text(errors="replace").lower()})
    check("no skill file names a removed screen or scan kind", not found, f"{found}")

    glossary = (root / "GLOSSARY.md").read_text()
    for entry in ("**Driver**", "**Consequence**", "**Transferred hydrogen**",
                  "**Coordinate grid**"):
        check(f"GLOSSARY.md has {entry}", entry in glossary)
    for entry in ("**One-bond scan**", "**Concerted scan**",
                  "**Proton-transfer scan**", "**Nested scan**"):
        start = glossary.index(entry)
        following = glossary[start:glossary.index("\n**", start + len(entry))]
        check(f"{entry} reads Retired and points at Coordinate grid",
              "Retired; see **Coordinate grid**" in following, following[:300])
    ceiling = glossary[glossary.index("**Energy ceiling**"):
                       glossary.index("**Reaction folder**")]
    check("Energy ceiling no longer judges a reaction energy",
          "reaction energy" not in ceiling and "barrier" in ceiling,
          ceiling[:300])

    adr = root / "docs" / "adr" / "0064-explore-drives-a-coordinate-grid.md"
    check("the Coordinate grid ADR exists", adr.is_file())
    for number in ("0020", "0022", "0024", "0027", "0029", "0030", "0031",
                   "0052"):
        path = next((root / "docs" / "adr").glob(f"{number}-*.md"))
        check(f"ADR {number} is superseded in part by ADR 0064",
              "Superseded in part by ADR 0064" in path.read_text(), path.name)
    index = (root / "docs" / "adr" / "INDEX.md").read_text()
    row = next(line for line in index.splitlines()
               if "`src/chemchi/skill/explore.md`" in line)
    check("the explore.md index row names ADR 0064",
          "0064-explore-drives-a-coordinate-grid.md" in row, row)


def test_the_docs_name_the_reacting_pair():
    print("\nnew-jobs.md still names new --smiles, and the eval README forgets the old first step")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    new_jobs = " ".join(
        (root / "src" / "chemchi" / "skill" / "new-jobs.md").read_text().split())
    check("new-jobs.md still names new --smiles beside new FILE",
          "new --smiles" in new_jobs and "new FILE" in new_jobs, new_jobs[:300])
    pages = {page.relative_to(root).as_posix(): page.read_text(encoding="utf-8")
             for page in (*_manual_pages(root), root / "docs" / "skill-evals" / "README.md")}
    stale = [name for name, text in pages.items() if "Agree the partners" in text]
    check("no public page, nor the eval README, says anything of the old first step",
          not stale, f"{stale}")


def test_the_docs_name_the_start_pool():
    print("\nexplore.md defines the Start pool and its start rule")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    skill = " ".join((root / "src" / "chemchi" / "skill" / "explore.md")
                     .read_text(encoding="utf-8").split())
    check("explore.md describes the pool and a Candidate's Aligned ECs",
          "Start pool" in skill and "Aligned ECs" in skill,
          skill[:400])
    check("explore.md gives --starts and its default",
          "--starts N" in skill and "default 2" in skill, skill[:400])


def _plant(tree, files):
    for name, text in files.items():
        path = tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


# The grammar: (text, the numbers it resolves).
_ADR_GRAMMAR = [
    ("(" + _adr_cite(54) + ")", [54]),
    ("(AD" "R 0054)", [54]),
    (_adr_cite(5), [5]),
    ("AD" "R0024", [24]),
    ("AD" "Rs 0024 and 0025", [24, 25]),
    ("AD" "Rs 0012, 0013 and 0014", [12, 13, 14]),
    ("AD" "Rs 0012, and 0013", [12, 13]),
    ("AD" "R 0012 and 0013", [12, 13]),
    ("ad" "r 0024", []),
    ("AD" "R 00241", []),
    ("the AD" "R says", []),
    ("AD" "R at a line end\nAD" "R\n0024", [24]),
    ("AD" "R\n\n0024", []),
    ("AD" "R 0024 and then 0025", [24]),
]


def _check_the_adr_grammar():
    for text, numbers in _ADR_GRAMMAR:
        found = adr_numbers(text)
        check(f"{text!r} resolves {numbers or 'nothing'}", found == numbers,
              f"found {found}")


# Where a dangling citation is named, by path: each scope entry of the check.
_ADR_PLACES = ("src/pkg/mod.py", "tests/test_mod.py", "tools/tool.py",
               "docs/adr/0001-first.md", "docs/agents/domain.md", "README.md",
               "CONTRIBUTING.md", "CLAUDE.md", "GLOSSARY.md")


def _check_the_adr_scope(tree):
    _plant(tree, {path: f"see {_adr_cite(9001 + index)}\n"
                  for index, path in enumerate(_ADR_PLACES)})
    problems = adr_problems(tree)
    for index, path in enumerate(_ADR_PLACES):
        check(f"a dangling citation in {path} is named by its path",
              f"{path}: {_adr_cite(9001 + index)} matches no ADR" in problems,
              f"{problems}")
    _plant(tree, {
        "docs/plans/x.md": f"see {_adr_cite(9100)}\n",
        "src/pkg/__pycache__/mod.txt": f"see {_adr_cite(9101)}\n",
        "src/x.egg-info/PKG-INFO": f"see {_adr_cite(9102)}\n",
        "docs/adr/INDEX.md": "no number here\n",
        "docs/adr/NOTES.md": "no number either\n"})
    problems = adr_problems(tree)
    named = "; ".join(problems)
    check("a dangling citation under docs/plans, in a build folder or in an "
          "egg-info folder is not reported",
          not any(_adr_cite(number) in named for number in (9100, 9101, 9102)),
          f"{problems}")
    check("INDEX.md and another file with no number share no ADR number",
          not any("shared by" in problem for problem in problems), f"{problems}")


def _check_the_adr_numbers(tree):
    _plant(tree, {"docs/adr/0001-first.md": "# first\n",
                  "docs/adr/0002-second.md": "# second\n",
                  "docs/adr/0002-collision.md": "# collision\n",
                  "src/mod.py": f"see {_adr_cite(1)} and {_adr_cite(2)}\n"})
    problems = adr_problems(tree)
    check("a shared numeric prefix is named, with both files",
          any("0002" in p and "collision" in p and "second" in p for p in problems),
          f"{problems}")
    check("a citation of a number two files share is named as ambiguous",
          f"src/mod.py: {_adr_cite(2)} matches 2 ADRs" in problems, f"{problems}")
    check("a resolvable citation is not named",
          not any("src/mod.py" in p and _adr_cite(1) in p for p in problems),
          f"{problems}")
    (tree / "docs" / "adr" / "0002-collision.md").unlink()
    (tree / "docs" / "adr" / "0004-gap.md").write_text("# fourth\n")
    check("a corrected tree with a numbering gap is green",
          not adr_problems(tree), f"{adr_problems(tree)}")


def _check_a_wrapped_citation(tree):
    wrap = "AD" "R\n"
    _plant(tree, {"docs/adr/0024-x.md": "# x\n",
                  "docs/agents/wrapped.md": f"as the {wrap}0024 says\n"})
    check("a Markdown wrap of a citation, with a number that exists, is green",
          not adr_problems(tree), f"{adr_problems(tree)}")
    _plant(tree, {"docs/agents/wrapped.md": f"as the {wrap}9999 says\n"})
    check("a Markdown wrap of a citation, with a number that does not, is named",
          adr_problems(tree) == [f"docs/agents/wrapped.md: {_adr_cite(9999)} matches no ADR"],
          f"{adr_problems(tree)}")


def test_adr_citations_and_numbers_are_sound():
    print("\nADR numbers are unique and every ADR citation resolves")
    import tempfile
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    problems = adr_problems(root)
    check("the real checkout has no ADR collision or dangling citation",
          not problems, "; ".join(problems))
    _check_the_adr_grammar()
    for planted in (_check_the_adr_scope, _check_the_adr_numbers,
                    _check_a_wrapped_citation):
        with tempfile.TemporaryDirectory() as tmp:
            planted(Path(tmp))


def test_the_public_tier_cites_no_plan_code():
    print("\nthe public tier cites no plan code, and the scan names a planted citation")
    import tempfile
    from pathlib import Path

    from support.plancodes import (
        EXCLUDED_STEMS, GATED_PREFIXES, UNKNOWN_PREFIXES, prefix_form, rows)

    root = Path(__file__).resolve().parents[1]
    found = plan_code_citations(root)
    check("the checkout's public tier holds no plan code", not found,
          f"{len(found)}: " + "; ".join(found[:5]))

    def scan(files):
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp)
            for name, text in files.items():
                path = tree / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            return sorted({line.split(":", 1)[0] for line in plan_code_citations(tree)})

    yes, no = rows(True), rows(False)
    wrong = [text for text in yes if not scan({"README.md": text + "\n"})]
    check("every row the grammar flags is named", not wrong, f"{wrong}")
    wrong = [text for text in no if scan({"README.md": text + "\n"})]
    check("no row it leaves alone is named", not wrong, f"{wrong}")

    planted = rows(True)[0]
    where = {
        "tests/test_planted.py": f"# see {planted}\n",
        "src/pkg/skill/topic.md": f"A sentence {planted}.\n",
        "tools/tool.py": f'"""A tool, {planted}."""\n',
        "docs/skill-evals/scenario.json": f'{{"why": "{planted}"}}\n',
        "README.md": f"{planted}\n",
        "CONTRIBUTING.md": f"{planted}\n",
        "docs/page.md": f"{planted}\n",
        "docs/adr/0001-private.md": f"{planted}\n",
        "docs/agents/x.md": f"{planted}\n",
        "CLAUDE.md": f"{planted}\n",
        "GLOSSARY.md": f"{planted}\n",
        "docs/sub/page.md": f"{planted}\n",
        "tests/data/records/sample.txt": f"{planted}\n",
        "tests/clean.py": "VALUE = 1\n",
    }
    named = scan(where)
    check("it names each planted citation in a test file, a skill file, a tool, "
          "a skill eval, the README, CONTRIBUTING, a top-level page and the newly "
          "public set",
          named == sorted(["tests/test_planted.py", "src/pkg/skill/topic.md",
                           "tools/tool.py", "docs/skill-evals/scenario.json",
                           "README.md", "CONTRIBUTING.md", "docs/page.md",
                           "docs/adr/0001-private.md", "docs/agents/x.md",
                           "CLAUDE.md", "GLOSSARY.md"]),
          f"{named}")
    check("it skips subfolders of docs, other test data and a clean file",
          not any(name in ("docs/sub/page.md", "tests/data/records/sample.txt",
                           "tests/clean.py") for name in named), f"{named}")
    wrapped = [text for text in yes if "\n" in text.replace("\\n", "")]
    check("the table holds a wrapped group",
          len(wrapped) == 1, f"{wrapped}")
    check("a group wrapped over two lines of a skill-eval Markdown file is "
          "named",
          scan({"docs/skill-evals/scenario.md":
                f"The scenario {wrapped[0]}.\n"})
          == ["docs/skill-evals/scenario.md"], "")
    named = scan({f"tests/test_{index}.py": f"# the reason {prefix_form(prefix)}\n"
                  for index, prefix in enumerate(GATED_PREFIXES)})
    check("each of the 36 gated prefixes is named",
          len(GATED_PREFIXES) == 36 and len(named) == 36, f"{len(named)}")
    named = scan({f"tests/test_{index}.py": f"# the reason {prefix_form(prefix)}\n"
                  for index, prefix in enumerate(EXCLUDED_STEMS + UNKNOWN_PREFIXES)})
    check("the 7 formula stems and other letters are not",
          len(EXCLUDED_STEMS) == 7 and not named, f"{named}")


def test_the_readme_is_a_front_door():
    print("\nthe README is at most 100 lines and opens as the front door does")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    readme = (root / "README.md").read_text(encoding="utf-8")
    check("the README is at most 100 lines", len(readme.splitlines()) <= 100,
          f"{len(readme.splitlines())} lines")
    problems = front_door_problems(readme)
    check("it opens with the description and the pronunciation, installs with one "
          "command, shows a TUI path and an agent path with its exit code and the "
          "skill, says the licence in two lines, holds one YARP and Chemoton "
          "paragraph with no star count, links every manual page, and has no "
          "link to docs/adr/ and no image", not problems, "; ".join(problems))
    flat = " ".join(readme.split())
    paragraph = flat.split("## How this differs from YARP and Chemoton", 1)[-1] \
        .split("## ", 1)[0]
    check("the YARP and Chemoton paragraph names both and says what chemchi does "
          "instead", "YARP" in paragraph and "Chemoton" in paragraph
          and "explore" in paragraph, paragraph[:300])

    plants = {
        "a 101st line": readme + "\n" * 2,
        "no pronunciation": readme.replace("kem-chee", "kem chee"),
        "no install command": readme.replace("uv tool install '.[tui]'", "pip install ."),
        "no exit code": readme.replace("exit 0", "exits"),
        "no licence link": readme.replace("(docs/licence-and-scope.md)", "(licence)"),
        "no page link": readme.replace("(docs/remote-jobs.md)", "(remote)"),
        "no docs/adr link": readme.replace("](docs/adr/)", "](docs/)"),
        "a star": readme + "\n12 ★\n",
        "an image": readme + "\n![demo](docs/demo.gif)\n",
    }
    missed = [name for name, text in plants.items()
              if name != "a 101st line" and not front_door_problems(text)]
    long = front_door_problems("\n".join(["line"] * 101))
    check("each missing or forbidden item fails the check",
          not missed and any("101 lines" in problem for problem in long),
          f"missed: {missed}")


def test_the_manual_pages_exist_and_the_old_licence_page_does_not():
    print("\nthe seven manual pages and CONTRIBUTING.md exist; docs/orca-licence.md is merged")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    absent = [name for name in (*MANUAL_PAGES, "CONTRIBUTING.md")
              if not (root / name).is_file()]
    check("every manual page exists", not absent, f"missing: {absent}")
    check("docs/orca-licence.md is gone", not (root / "docs" / "orca-licence.md").exists(),
          "it still exists")
    stale = [str(page.relative_to(root)) for page in _manual_pages(root)
             if "orca-licence" in page.read_text(encoding="utf-8")]
    check("no public page links the removed licence page", not stale, f"{stale}")


def test_every_readme_section_has_a_home():
    print("\neach `##` heading of the old README is still there or on the page that holds it")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    texts = {name: (root / name).read_text(encoding="utf-8")
             for name in {*README_HEADINGS.values()}}
    check("the list holds the 23 headings of the old README",
          len(README_HEADINGS) == 23, f"{len(README_HEADINGS)}")
    problems = heading_problems(texts)
    check("every heading is on its page", not problems, "; ".join(problems))
    for heading, where in README_HEADINGS.items():
        removed = {**texts, where: texts[where].replace(f"\n## {heading}\n", "\n## other\n")}
        check(f"removing `## {heading}` from {where} fails the check",
              len(heading_problems(removed)) == 1, f"{heading_problems(removed)}")


def _planted_links(tree, text, page="README.md"):
    (tree / page).parent.mkdir(parents=True, exist_ok=True)
    (tree / page).write_text(text)
    return link_problems(tree, _public_pages(tree))


def _check_missing_targets_fail(tree):
    for form, text in {
            "inline": "[x](docs/missing.md)",
            "inline with a fragment": "[x](docs/missing.md#part)",
            "angle brackets": "[x](<docs/missing page.md>)",
            "image": "![x](docs/missing.png)",
            "reference definition": "[x]: docs/missing.md",
            "link text wrapped onto the next line": "[the command\nreference](docs/missing.md)",
            "link text holding a bracket pair": "See [the [1] page](docs/missing.md).",
    }.items():
        found = _planted_links(tree, text)
        check(f"{form}: a missing target fails",
              len(found) == 1 and "missing" in found[0], f"{found}")


def _check_existing_targets_pass(tree):
    for form, text in {
            "inline": "[x](docs/good.md)",
            "inline with a fragment": "[x](docs/good.md#part)",
            "angle brackets": "[x](<docs/with space.md>)",
            "reference definition": "[x]: docs/good.md",
            "a bare fragment": "[x](#part)",
            "http": "[x](http://example.com/missing)",
            "https": "[x](https://example.com/missing)",
            "mailto": "[x](mailto:a@example.com)",
            "a code span": "`[x](docs/missing.md)`",
            "a fenced block": "```\n[x](docs/missing.md)\n```\n",
            "a link to the newly public set": "[a](docs/adr/0001.md) [b](docs/agents/domain.md) "
                                              "[c](GLOSSARY.md) [d](CLAUDE.md)"}.items():
        found = _planted_links(tree, text)
        check(f"{form}: an existing or ignored target passes", found == [], f"{found}")


def _check_the_private_set_fails(tree):
    for name in PRIVATE_SET_LINKS:
        found = _planted_links(tree, f"[x]({name})")
        check(f"a link to {name} fails as private",
              len(found) == 1 and "private set" in found[0], f"{found}")
    for name in ("docs/adr/9999.md", "docs/agents/9999.md", "GLOSSARY-MAP.md"):
        found = _planted_links(tree, f"[x]({name})")
        check(f"a link to the missing {name} fails as missing",
              len(found) == 1 and "does not exist" in found[0], f"{found}")


def _check_the_link_scope(tree):
    _planted_links(tree, "fine\n")
    for page, text, want in (
            ("docs/adr/0001-x.md", "[x](../missing.md)", "does not exist"),
            ("docs/agents/sub/x.md", "[x](../../missing.md)", "does not exist"),
            ("CLAUDE.md", "[x](research_notes/a.md)", "private set"),
            ("GLOSSARY.md", "[x](reports/a.md)", "private set")):
        found = _planted_links(tree, text, page)
        check(f"a bad link in {page} is named: {want}",
              any(want in problem and problem.startswith(page) for problem in found),
              f"{found}")
        (tree / page).unlink()


# A link to each of these fails, whether the target exists or not.
PRIVATE_SET_LINKS = ("docs/plans/archive/x.md", "LANDSCAPE.md", "research_notes/x.md",
                     "reports/x.md", "prototypes/x.md", "transcripts/x.md")


def test_the_public_pages_have_no_broken_link_and_none_into_the_private_set():
    print("\nevery relative link of README, CONTRIBUTING, the top-level docs pages and "
          "the newly public set reaches a file outside the private set")
    import tempfile
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    problems = link_problems(root, _public_pages(root))
    check("the public pages' links all resolve", not problems, "; ".join(problems[:5]))
    check("the private set is the six paths part B removes",
          sorted(PRIVATE_SET) == sorted(("docs/plans", "LANDSCAPE.md", "research_notes",
                                         "reports", "prototypes", "transcripts")), "")
    check("the page list holds the README, CONTRIBUTING.md, CLAUDE.md, GLOSSARY.md, "
          "an ADR and an agents page",
          {"README.md", "CONTRIBUTING.md", "CLAUDE.md", "GLOSSARY.md",
           "docs/adr/0054-the-packages-layers.md", "docs/agents/domain.md"}
          <= {page.relative_to(root).as_posix() for page in _public_pages(root)}, "")

    for planted in (_check_missing_targets_fail, _check_existing_targets_pass,
                    _check_the_private_set_fails, _check_the_link_scope):
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp)
            for name in ("docs/adr/0001.md", "docs/agents/domain.md", "GLOSSARY.md",
                         "CLAUDE.md", "docs/good.md", "docs/with space.md"):
                (tree / name).parent.mkdir(parents=True, exist_ok=True)
                (tree / name).write_text("good\n")
            for name in PRIVATE_SET_LINKS:
                (tree / name).parent.mkdir(parents=True, exist_ok=True)
                (tree / name).write_text("private\n")
            planted(tree)


def _plant_pointers(tree, files):
    _plant(tree, files)
    return sorted({line.split(":", 1)[0] for line in private_pointer_lines(tree)})


def _check_the_pointer_regex():
    check("the pattern flags each private path",
          all(PRIVATE_POINTER.search(text) for text in (
              "docs/plans/archive/x.md", "LANDSCAPE.md", "transcripts/a.md",
              "research_notes/x", "prototypes/x", "reports/x")), "")
    check("the pattern flags none of the newly public set and not the agents guide",
          not any(PRIVATE_POINTER.search(text) for text in (
              "docs/adr/0001.md", "docs/agents/domain.md", "see GLOSSARY.md",
              "CLAUDE.md", "(AD" "R 0054)", "[guide](docs/agents-guide.md)")), "")


def _check_the_pointer_scope(tree):
    pointer = "docs/plans/x.md"
    named = _plant_pointers(tree, {
        "docs/agents/x.md": f"see {pointer}\n", "docs/adr/0001-x.md": f"see {pointer}\n",
        "CLAUDE.md": f"see {pointer}\n", "GLOSSARY.md": f"see {pointer}\n",
        "README.md": f"see {pointer}\n", "CONTRIBUTING.md": f"see {pointer}\n",
        "docs/page.md": f"see {pointer}\n", "docs/sub/page.md": f"see {pointer}\n",
        "docs/adr/0002-clean.md": "see docs/agents/x.md and GLOSSARY.md\n"})
    check("a pointer into the private set is named in each public page, "
          "the newly public set included",
          named == sorted(["docs/agents/x.md", "docs/adr/0001-x.md", "CLAUDE.md",
                           "GLOSSARY.md", "README.md", "CONTRIBUTING.md", "docs/page.md"]),
          f"{named}")


def _check_the_skill_stays_barred(tree):
    forms = ("(AD" "R 0054)", "docs/adr/x.md", "docs/agents/x.md", "CLAUDE.md",
             "GLOSSARY.md", "docs/plans/x.md", "research_notes/x", "reports/x.md",
             "prototypes/x", "transcripts/x.md", "LANDSCAPE.md")
    for form in forms:
        named = _plant_pointers(tree, {"src/chemchi/skill/topic.md": f"see {form}\n",
                                       "README.md": "fine\n"})
        check(f"a skill page holding {form} is refused",
              named == ["src/chemchi/skill/topic.md"], f"{named}")
    for form in forms[:5]:
        named = _plant_pointers(tree, {"src/chemchi/skill/topic.md": "fine\n",
                                       "README.md": f"see {form}\n"})
        check(f"a README line holding {form} passes", named == [], f"{named}")


def test_the_public_pages_point_at_nothing_private():
    print("\nthe public pages, the newly public set and the skill's files name no private "
          "file, and the skill's files name no project document either")
    import tempfile
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    found = private_pointer_lines(root)
    check("no line points into the private set", not found, "; ".join(found[:5]))
    _check_the_pointer_regex()
    for planted in (_check_the_pointer_scope, _check_the_skill_stays_barred):
        with tempfile.TemporaryDirectory() as tmp:
            planted(Path(tmp))


def test_the_public_pages_quote_no_real_energy():
    print("\nREADME, CONTRIBUTING and the top-level docs pages quote no absolute energy "
          "in Eh")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    pattern = ABSOLUTE_ENERGY
    found = [f"{page.relative_to(root)}:{number}: {line.strip()[:80]}"
             for page in _manual_pages(root)
             for number, line in enumerate(page.read_text(encoding="utf-8").splitlines(), 1)
             if pattern.search(line)]
    check("no line quotes an absolute energy", not found, "; ".join(found[:5]))
    check("the pattern finds one", pattern.search("E = -76.12345678 Eh") is not None, "")


def test_contributing_holds_the_development_notes():
    print("\nCONTRIBUTING.md names the tests and gates, the labels, the agent loop and "
          "the rules for public issues")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    text = (root / "CONTRIBUTING.md").read_text(encoding="utf-8")
    gates = _ci_gates(root)
    check("the workflow has the gates this check reads", len(gates) >= 7, f"{gates}")
    problems = contributing_problems(text, gates)
    check("CONTRIBUTING.md is at most 80 lines and holds each command, label, the "
          "agent loop sentence and the rule", not problems, "; ".join(problems))
    removals = [("tests/run_all.py --harness", "tests/run_all.py"),
                *[(gate, "gate") for gate in gates],
                *[(label, "label") for label in ("ready-for-agent", "ready-for-human",
                                                 "needs-triage", "needs-info", "wayfinder:")],
                ("agent loop", "agent  loop"), ("thesis numbers", "numbers"),
                ("unpublished systems", "systems"), ("home paths", "paths"),
                ("host names", "names"), ("](CLAUDE.md)", "(CLAUDE.md)"),
                ("](docs/agents/)", "](docs/agents)")]
    missed = [what for what, replacement in removals
              if what not in text
              or not contributing_problems(text.replace(what, replacement), gates)]
    check("removing any one of them fails the check", not missed, f"missed: {missed}")


_INDEX_SOURCE = """\
def func():
    def inner_of_func():
        class InFunction:
            def method(self): ...


class Outer:
    def method(self):
        def flush(): ...
    async def run(self): ...


async def fetch(): ...
"""


def _index_tree(tree, rows, source=_INDEX_SOURCE):
    table = "".join(f"| `{name}` | `{where}` | {links} |\n"
                    for name, where, links in rows)
    _plant(tree, {"docs/adr/INDEX.md": "# Index\n\n| File | Where | ADR |\n|---|---|---|\n" + table,
                  "docs/adr/0005-x.md": "# x\n", "src/pkg/mod.py": source,
                  "src/pkg/skill/topic.md": "text\n"})
    return adr_index_problems(tree)


def test_the_adr_index_points_at_code_that_exists():
    print("\nevery row of docs/adr/INDEX.md names an existing file, a symbol it defines "
          "and ADR files that exist")
    import tempfile
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    problems = adr_index_problems(root)
    check("the checkout's index holds only rows that point at code that exists",
          not problems, f"{len(problems)}: " + "; ".join(problems[:5]))
    index = root / "docs" / "adr" / "INDEX.md"
    rows = [line for line in (index.read_text().splitlines() if index.is_file() else [])
            if line.startswith("| `")]
    check("the index holds rows", bool(rows), f"{len(rows)}")

    link = "[0005](0005-x.md)"
    passing = {"a module row on an existing file": ("src/pkg/mod.py", "module"),
               "a module row on a Markdown file": ("src/pkg/skill/topic.md", "module"),
               "a top-level function": ("src/pkg/mod.py", "func"),
               "a class": ("src/pkg/mod.py", "Outer"),
               "a nested Class.method": ("src/pkg/mod.py", "Outer.method"),
               "a function nested in a method": ("src/pkg/mod.py", "Outer.method.flush"),
               "a class nested in a function": ("src/pkg/mod.py", "func.inner_of_func.InFunction"),
               "a method of a class nested in a function":
                   ("src/pkg/mod.py", "func.inner_of_func.InFunction.method"),
               "an async method": ("src/pkg/mod.py", "Outer.run"),
               "an async function": ("src/pkg/mod.py", "fetch")}
    failing = {"a row naming a missing file": ("src/pkg/gone.py", "module"),
               "a symbol the file does not define": ("src/pkg/mod.py", "missing"),
               "a method the class lacks": ("src/pkg/mod.py", "Outer.absent"),
               "a method named on the wrong class": ("src/pkg/mod.py", "func.method"),
               "a symbol named in a Markdown file": ("src/pkg/skill/topic.md", "Outer")}
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        for form, (name, where) in passing.items():
            found = _index_tree(tree, [(name, where, link)])
            check(f"{form} passes", found == [], f"{found}")
        for form, (name, where) in failing.items():
            found = _index_tree(tree, [(name, where, link)])
            check(f"{form} fails, named by its row",
                  len(found) == 1 and f"(`{name}` `{where}`)" in found[0], f"{found}")
        found = _index_tree(tree, [("src/pkg/mod.py", "func", "[0099](0099-gone.md)")])
        check("a link to a missing ADR file fails, named by its row",
              len(found) == 1 and "0099-gone.md" in found[0], f"{found}")
        found = _index_tree(tree, [("src/pkg/mod.py", "func", link)],
                            source="def func(:\n")
        check("a source that does not parse fails, named by its row",
              len(found) == 1 and "does not parse" in found[0], f"{found}")
        (tree / "docs" / "adr" / "INDEX.md").unlink()
        check("an absent INDEX.md fails and says so",
              adr_index_problems(tree) == ["docs/adr/INDEX.md does not exist"],
              f"{adr_index_problems(tree)}")


# What the newly public set must not hold, case-insensitive: a home or install
# path, the old name, the research system's host and the thesis. The words are
# assembled so this file spells none of them.
_REDACTED = re.compile(r"/home/|/opt/|orca" "mon|cyclo" "dextrin|\\bthe" "sis\\b", re.I)


def redaction_problems(root):
    """`path: what` for every file of the newly public set under `root` whose
    name or text holds a refused form, one per line."""
    found = []
    for path in _newly_public_files(root):
        rel = path.relative_to(root).as_posix()
        if _REDACTED.search(rel):
            found.append(f"{rel}: the file name")
        text = path.read_text(encoding="utf-8", errors="ignore")
        for number, line in enumerate(text.splitlines(), 1):
            if _REDACTED.search(line) or ABSOLUTE_ENERGY.search(line):
                found.append(f"{rel}:{number}: {line.strip()[:80]}")
    return found


def test_the_newly_public_documents_are_redacted():
    print("\nthe newly public set holds no home path, install path, old name, research "
          "system or absolute energy")
    import tempfile
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    found = redaction_problems(root)
    check("the checkout's newly public set is redacted", not found,
          f"{len(found)}: " + "; ".join(found[:5]))

    old, system = "orca" "mon", "cyclo" "dextrin"
    refused = {"a home path": "/home/x", "an install path": "/opt/orca",
               "the old name": old, "the old name capitalised": old.capitalize(),
               "the old prefix": f"{old.upper()}_X", "the research host": system,
               "the thesis": "The" "sis", "an absolute energy": "E = -76.12345678 Eh"}
    allowed = {"hypothesis": "a hypo" "thesis", "a relative energy": "-12.5 kJ/mol",
               "a positive energy": "0.12345678 Eh barrier"}
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        for form, text in refused.items():
            _plant(tree, {"docs/adr/0001-x.md": f"see {text} here\n"})
            check(f"{form} fails in the set", redaction_problems(tree)
                  == [f"docs/adr/0001-x.md:1: see {text} here"], f"{redaction_problems(tree)}")
        for place in ("CLAUDE.md", "GLOSSARY.md", "docs/agents/x.md"):
            _plant(tree, {"docs/adr/0001-x.md": "clean\n", place: f"{old}\n"})
            check(f"the old name fails in {place}", len(redaction_problems(tree)) == 1,
                  f"{redaction_problems(tree)}")
            (tree / place).unlink()
        _plant(tree, {f"docs/adr/0099-{old}-x.md": "clean\n"})
        check("a file named for the old name fails by its name",
              redaction_problems(tree) == [f"docs/adr/0099-{old}-x.md: the file name"],
              f"{redaction_problems(tree)}")
        (tree / f"docs/adr/0099-{old}-x.md").unlink()
        for form, text in allowed.items():
            _plant(tree, {"docs/adr/0001-x.md": f"see {text} here\n"})
            check(f"{form} passes", redaction_problems(tree) == [],
                  f"{redaction_problems(tree)}")
        _plant(tree, {"docs/page.md": f"{old}\n", "README.md": f"/home/{old}\n",
                      "src/mod.py": f"# {old}\n"})
        check("a file outside the set passes", redaction_problems(tree) == [],
              f"{redaction_problems(tree)}")


BLACK_BOX_TESTS = [
]

SLOW_TESTS = [
    "test_the_skill_consents_on_the_starts",
    "test_the_type_checker_rejects_planted_errors",
    "test_the_built_distribution_carries_the_licence_and_no_job_output",
]

TESTS = [
    "test_adr_citations_and_numbers_are_sound",
    "test_the_newly_public_documents_are_redacted",
    "test_the_adr_index_points_at_code_that_exists",
    "test_the_public_tier_cites_no_plan_code",
    "test_the_readme_is_a_front_door",
    "test_the_manual_pages_exist_and_the_old_licence_page_does_not",
    "test_every_readme_section_has_a_home",
    "test_the_public_pages_have_no_broken_link_and_none_into_the_private_set",
    "test_the_public_pages_point_at_nothing_private",
    "test_the_public_pages_quote_no_real_energy",
    "test_contributing_holds_the_development_notes",
    "test_the_package_metadata_names_chemchi",
    "test_rdkit_is_a_dependency_and_the_extras_are_the_declared_three",
    "test_the_tui_shows_the_stale_skill_line_at_start",
    "test_chemchi_tui_hands_the_app_the_skill_files_and_an_app_without_them_shows_no_line",
    "test_the_skill_names_every_command",
    "test_the_skill_examples_run",
    "test_every_inline_skill_command_passes_argument_checking",
    "test_the_skill_sequences_play_in_order",
    "test_a_sequence_missing_its_setup_line_fails",
    "test_a_sequence_line_states_its_exit_code",
    "test_a_sequence_line_keeps_its_literals",
    "test_the_skill_describes_like_and_levels",
    "test_the_skill_reference_matches_the_parser",
    "test_the_skill_names_only_markdown_files_it_ships",
    "test_skill_install_and_check",
    "test_the_stale_skill_line_goes_to_stderr_and_changes_nothing_else",
    "test_a_same_version_edited_skill_is_called_edited",
    "test_a_current_skill_prints_neither_line",
    "test_a_foreign_skill_md_raises_no_warning",
    "test_skill_install_and_check_do_not_warn_about_the_copy_they_act_on",
    "test_the_skill_is_general",
    "test_the_skill_follows_the_authoring_guide",
    "test_the_skill_teaches_describe_and_its_verdicts",
    "test_a_skill_fact_has_one_owner",
    "test_the_skill_explores_two_partners",
    "test_the_skill_explore_short_path_names_every_tier",
    "test_the_skill_states_the_unattended_path",
    "test_the_skill_describes_the_product_table",
    "test_the_docs_carry_the_reaction_vocabulary",
    "test_the_type_checker_config_is_one_route",
    "test_ci_extras_are_declared",
    "test_ci_covers_supported_python_endpoints",
    "test_scratch_is_ignored_at_the_root",
    "test_the_cache_decision_is_recorded",
    "test_the_gate_commands_agree",
    "test_the_type_checker_rejects_planted_errors",
    "test_the_docs_name_xtb_and_crest",
    "test_the_json_contract_states_both_schemas",
    "test_the_command_reference_help_matches_the_parser",
    "test_the_docs_name_group_selection",
    "test_the_docs_name_group_moves",
    "test_the_docs_name_compares_file_side",
    "test_the_docs_name_the_job_workflow",
    "test_the_docs_name_the_polish",
    "test_the_docs_name_g",
    "test_the_chemistry_package_reports_rdkit",
    "test_the_skill_states_the_niche",
    "test_the_skill_says_a_failed_irc_retries",
    "test_the_skill_consents_on_the_starts",
    "test_explore_is_registered_and_named_in_the_skill",
    "test_the_docs_describe_the_barrier",
    "test_the_docs_describe_building",
    "test_ring_warning_documentation_states_its_limits",
    "test_the_docs_name_displace",
    "test_the_workflow_sections_point_at_the_skill",
    "test_the_docs_describe_running_xtb_and_crest",
    "test_the_charge_mismatch_flag_is_in_order_and_documented",
    "test_the_docs_record_the_orca_licence_reading",
    "test_the_package_source_can_fetch_no_orca",
    "test_the_built_distribution_carries_the_licence_and_no_job_output",
    "test_the_docs_name_the_pair_view",
    "test_describe_is_registered_after_connectivity_and_named_in_the_skill",
    "test_the_docs_describe_the_coordinate_grid",
    "test_the_aligned_ec_text_states_the_codes_constants",
    "test_the_docs_name_the_reacting_pair",
    "test_the_docs_name_the_start_pool",
]


if __name__ == "__main__":
    # A worker keeps the suite's shared temporary folder it was handed:
    # a second private one here would hide every fixture another worker
    # built.
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
