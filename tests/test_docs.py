"""The shipped skill, the README and the repository guards: examples,
the help blocks, glossary and docs, the licence pages, and the built
distribution."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    check,
    child_environment,
    run_script,
    suite_tmpdir,
)
from support.fixtures import (
    skill_body,
    ReadHelperArm,
    _READ_HELPER_ATOMS,
    _Tree,
    _age_into_the_future,
    _displace_job,
    _fake_program,
    _read_helper_pair,
    _read_helper_report,
    _read_helper_tree,
    _same_reply,
    _skill_home,
    _skill_version_line,
    _smiles_run,
    _stdlib_probe,
    _water_job,
    _write_installed_skill,
    bench_opt,
    run_orcamon,
)
import os
import subprocess
import sys
from orcamon.core import explore_route as exroute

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
        "barrier", "build", "check", "clean", "compare", "connectivity",
        "derive", "dock", "edit", "energies", "errors", "files", "focus", "freqs",
        "geom", "input", "ls", "measure", "new", "notes", "run", "select",
        "show", "sites", "snapshot", "stop", "view", "wait")},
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
    "explore FOLDER --plan [--ceiling KJ] [--starts N] [--poses N] "
    "[--conformers N] [--crest-ok A|B|all] [--crest-floor N] "
    "[--refresh-crest A|B|all]": "metasyntax after substitution: [...]",
    "explore FOLDER --ts [--no-irc]":
        "metasyntax after substitution: [--no-irc]",
    "measure JOB I J [K [L]]": "metasyntax after substitution: [K [L]]",
    "propose partners/A --enumerate --atoms ...":
        "metasyntax after substitution: ...",
    "propose partners/PARTNER_A partners/PARTNER_B --enumerate --atoms ...":
        "metasyntax after substitution: ...",
}


def _skill_mentions(text):
    """Every `orcamon <word>` the body uses as a command: inline in
    backticks, or at the start of a line inside a fenced block."""
    import re
    inline = re.findall(r"`orcamon ([a-z][a-z-]*)", text)
    fenced = []
    in_block = False
    for line in text.splitlines():
        if line.startswith("```"):
            in_block = not in_block
            continue
        m = re.match(r"\s*orcamon ([a-z][a-z-]*)", line) if in_block else None
        if m:
            fenced.append(m.group(1))
    return set(inline) | set(fenced)


def _skill_examples(text, placeholders=None):
    """(argv, expected exit) for every `orcamon ...` line in a fenced block.
    A trailing `# exit N` states a non-zero exit; any other comment, and
    anything after a shell operator, is not part of the command."""
    import re
    import shlex
    placeholders = _SKILL_PLACEHOLDERS if placeholders is None else placeholders
    found, in_block = [], False
    for line in text.splitlines():
        if line.startswith("```"):
            in_block = not in_block
            continue
        if not in_block or not line.strip().startswith("orcamon "):
            continue
        command, _, comment = line.partition("#")
        m = re.search(r"exit (\d+)", comment)
        words = shlex.split(command)
        cut = next((i for i, w in enumerate(words) if w in _SHELL_OPERATORS), len(words))
        argv = [placeholders.get(w, w) for w in words[1:cut]]
        found.append((line.strip(), argv, int(m.group(1)) if m else 0))
    return found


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
    """Every `orcamon` command the prose writes inside backticks, as the words
    after `orcamon`. A span may be one whole shell line, so it is split into
    segments at `&&` and `;`, and each segment's command is taken; a
    redirection ends the command, so its target is not an argument. A span
    that names `orcamon` in a comment or as a single word is not a command."""
    import re
    import shlex

    found = []
    for span in re.findall(r"`([^`]+)`", _skill_prose(text), re.S):
        if "orcamon" not in span:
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
            if "orcamon" not in segment:
                continue
            at = segment.index("orcamon")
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
    return "orcamon:" in lowered and "is required" in lowered


def _skill_edited_line(path):
    from orcamon import __version__
    return (f"orcamon: warning: the skill at {path} differs from what orcamon "
            f"{__version__} prints (edited). Run `orcamon skill install` to "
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
    import inspect
    import re

    from orcamon.cli import build_parser, subcommands
    from orcamon.cli.commands import derive
    from orcamon.core.chain import XTB_DOCK_BUILD
    from orcamon.core.cresttoml import write_crest_job

    dock = subcommands(build_parser())["dock"]
    nfinal = next(action.default for action in dock._actions
                  if "--poses" in action.option_strings)
    build = re.fullmatch(r"xtb (\S+) or a build containing PR #(\d+)", XTB_DOCK_BUILD)
    force = inspect.signature(write_crest_job).parameters["force"].default
    return {
        "docking.md": (f"xtb {build.group(1)}", f"PR #{build.group(2)}",
                       f"default {nfinal}"),
        "crest.md": (f"default {force} Eh/bohr²",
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


def _adr_cite(number):
    """An `ADR-NNNN` citation, assembled so this file's own examples are never
    read as citations: the check scans the test tier, and a literal example
    here would be flagged as dangling."""
    return "ADR-%04d" % int(number)


def adr_problems(root):  # noqa: C901
    """The ADR hygiene problems under `root`, each a string naming what is
    wrong: a `docs/adr/` numeric prefix shared by more than one file, or an
    `ADR-NNNN` citation in the source tier (`src/`) or the test tier (`tests/`)
    that does not resolve to exactly one ADR file, named by its path. `root` is
    a checkout, so the check runs as well on a synthetic tree. The docs tier is
    skipped on purpose: `docs/agents/domain.md` teaches ADR usage with a
    made-up citation, and scanning it would flag a teaching example."""
    import re
    from pathlib import Path

    root = Path(root)
    adr_dir = root / "docs" / "adr"
    by_number = {}
    for path in sorted(adr_dir.glob("*.md")) if adr_dir.is_dir() else []:
        match = re.match(r"(\d+)", path.name)
        if match:
            by_number.setdefault(int(match.group(1)), []).append(path.name)

    problems = []
    for number, names in sorted(by_number.items()):
        if len(names) > 1:
            problems.append(
                f"ADR number {_adr_cite(number)} is shared by {', '.join(names)}")

    citation = re.compile(r"ADR-(\d{4})(?!\d)")
    for tier in ("src", "tests"):
        base = root / tier
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix in {".pyc", ".pyo"}:
                continue
            if any(part == "__pycache__" or part.endswith(".egg-info")
                   for part in path.parts):
                continue
            rel = path.relative_to(root)
            text = path.read_text(encoding="utf-8", errors="ignore")
            for number in citation.findall(text):
                names = by_number.get(int(number), [])
                if len(names) == 0:
                    problems.append(f"{rel}: {_adr_cite(number)} matches no ADR")
                elif len(names) > 1:
                    problems.append(
                        f"{rel}: {_adr_cite(number)} matches {len(names)} ADRs")
    return problems


def _pasted_help_blocks(readme):
    """The README's pasted `--help` blocks: `{"global": text}` for the one
    under `Pasted from --help.` plus one per `### `orcamon NAME`` command.
    Each text carries the block's final newline, so it compares to the
    parser's rendering byte for byte."""
    import re
    m = re.search(r"Pasted from `--help`\.\n\n```\n(.*?)\n```", readme, re.S)
    blocks = {} if m is None else {"global": m.group(1) + "\n"}
    for m in re.finditer(r"### `orcamon ([^`]+)`\n\n```\n(.*?)\n```", readme, re.S):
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


_LICENCE_TABLE = "## The clauses that bind orcamon"


def licence_page_problems(root):
    """The problems with the ORCA licence reading page under `root`, each a
    string naming what is wrong. It checks the page's structure: its reading
    date, the EULA revision and the issue the open questions point at, and
    that every row of the clause table begins with its `§` reference. It does
    not pin the wording of a claim, so rewording the page keeps it green."""
    import re
    from pathlib import Path

    page = Path(root) / "docs" / "orca-licence.md"
    if not page.is_file():
        return ["docs/orca-licence.md is missing"]
    text = page.read_text(encoding="utf-8")
    # Reflowing a paragraph must not fail the guard: match the words with
    # every run of whitespace collapsed, not only as they were wrapped.
    flat = " ".join(text.split())
    problems = []
    for needle, what in (
            ("2026-10-24", "the reading date 2026-10-24"),
            ("June 2025", "the June 2025 EULA revision"),
            ("ORCA 6.1.1", "the ORCA release the EULA shipped with"),
            ("#248", "the issue that tracks the open questions"),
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
    code; `orcamon` is not the word ORCA, so a line that merely names the tool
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
    with tempfile.TemporaryDirectory(prefix="orcamon_dist_") as tmp:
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


def _read_helper_commands(tree):
    """Every read command, in JSON and plain, as `(label, argv)`."""
    against = str(tree / "set.json")
    return [
        ("show plain", ("show", "opt")),
        ("show json", ("show", "opt", "--json")),
        ("input plain", ("input", "opt")),
        ("input json", ("input", "opt", "--json")),
        ("connectivity plain", ("connectivity", "opt", "--list")),
        ("connectivity json", ("connectivity", "opt", "--list", "--json")),
        ("geom plain", ("geom", "opt")),
        ("geom json", ("geom", "opt", "--json")),
        ("freqs plain", ("freqs", "opt")),
        ("freqs json", ("freqs", "opt", "--json")),
        ("freqs mode plain", ("freqs", "opt", "--mode", "6")),
        ("freqs mode json", ("freqs", "opt", "--mode", "6", "--json")),
        ("energies plain", ("energies", "scan/coarse")),
        ("energies json", ("energies", "scan/coarse", "--json")),
        ("measure plain", ("measure", "opt", "1", "2")),
        ("measure json", ("measure", "opt", "1", "2", "--json")),
        ("measure point plain", ("measure", "opt", "1", "2", "--point", "-1")),
        ("measure point json",
         ("measure", "opt", "1", "2", "--point", "-1", "--json")),
        ("changes plain", ("changes", "opt", "target")),
        ("changes json", ("changes", "opt", "target", "--json")),
        ("changes against plain",
         ("changes", "opt", "target", "--against", against)),
        ("changes against json",
         ("changes", "opt", "target", "--against", against, "--json")),
        ("sites plain", ("sites", "opt", "--no-fukui")),
        ("sites json", ("sites", "opt", "--no-fukui", "--json")),
        ("barrier plain", ("barrier", "ts", "rc", "pc")),
        ("barrier json", ("barrier", "ts", "rc", "pc", "--json")),
    ]


def _read_helper_missing_commands(tree):
    """Each read command's failure path: a job that does not exist."""
    against = str(tree / "set.json")
    return [
        ("show", ("show", "missing", "--json")),
        ("input", ("input", "missing", "--json")),
        ("connectivity", ("connectivity", "missing", "--list", "--json")),
        ("geom", ("geom", "missing", "--json")),
        ("freqs", ("freqs", "missing", "--json")),
        ("freqs mode", ("freqs", "missing", "--mode", "6", "--json")),
        ("energies", ("energies", "missing", "--json")),
        ("measure", ("measure", "missing", "1", "2", "--json")),
        ("measure point",
         ("measure", "missing", "1", "2", "--point", "-1", "--json")),
        ("changes", ("changes", "missing", "target", "--json")),
        ("changes against",
         ("changes", "opt", "missing", "--against", against, "--json")),
        ("sites", ("sites", "missing", "--no-fukui", "--json")),
        ("barrier", ("barrier", "missing", "rc", "pc", "--json")),
    ]


def _read_helper_settings(root, tree, env):
    """Two (folder, environment) settings that must not change an answer: the
    tree itself, and a parent folder with the root named in the environment
    and a different cache and width."""
    second = dict(env)
    second["ORCAMON_ROOT"] = str(tree)
    second["XDG_CACHE_HOME"] = str(root / "cache-second")
    second["COLUMNS"] = "44"
    return [(tree, env), (root, second)]


def _read_helper_sandbox(root, with_helper=True):
    """A copy of this checkout's source for an arm to import: optionally
    without the helper module, and always saying which copy it is."""
    import shutil
    from pathlib import Path

    source = Path(__file__).resolve().parents[1] / "src"
    sandbox = Path(root) / "sandbox"
    shutil.copytree(source, sandbox / "src",
                    ignore=shutil.ignore_patterns("__pycache__"))
    if not with_helper:
        (sandbox / "src" / "orcamon" / "core" / "readhelper.py").unlink()
    cli = sandbox / "src" / "orcamon" / "cli" / "__init__.py"
    cli.write_text(cli.read_text()
                   + "\n_real_main = main\n"
                   "def main(argv=None):\n"
                   "    import sys\n"
                   "    print('ORCAMON_READ_CODE:', __file__, file=sys.stderr)\n"
                   "    return _real_main(argv)\n")
    return sandbox / "src"


def _read_helper_shim(root, src):
    """An `orcamon` that runs the sandbox's own source."""
    import sys
    from pathlib import Path

    bin_dir = Path(root) / "bin"
    bin_dir.mkdir()
    shim = bin_dir / "orcamon"
    shim.write_text(f"#!{sys.executable}\n"
                    "import sys\n"
                    f"sys.path.insert(0, {str(src)!r})\n"
                    "from orcamon.cli import main\n"
                    "raise SystemExit(main(sys.argv[1:]))\n")
    shim.chmod(0o755)
    return bin_dir


def _read_helper_fake_source(root):
    """A package whose `orcamon` names itself and whose CLI sleeps: the
    first process to reach it, the helper's forked child, writes its pid and
    never answers. A retry as a process leaves that pid in place."""
    import shutil
    from pathlib import Path

    real = Path(__file__).resolve().parents[1] / "src" / "orcamon"
    fake = Path(root) / "fake" / "orcamon"
    (fake / "core").mkdir(parents=True)
    (fake / "cli").mkdir()
    (fake / "__init__.py").write_text("")
    (fake / "core" / "__init__.py").write_text("")
    shutil.copy2(real / "core" / "readhelper.py", fake / "core" / "readhelper.py")
    (fake / "cli" / "__init__.py").write_text(
        "import os\nimport time\n\n"
        "def main(argv=None):\n"
        "    path = os.environ.get('ORCAMON_SLOW_PID')\n"
        "    if path and not os.path.exists(path):\n"
        "        with open(path, 'w') as handle:\n"
        "            handle.write(str(os.getpid()) + '\\n')\n"
        "    time.sleep(30)\n"
        "    return 0\n")
    return Path(root) / "fake"


def _read_helper_script(root):
    from pathlib import Path

    script = Path(root) / "drive.py"
    script.write_text(
        "import os, sys\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, os.environ['READ_HELPER_SRC'])\n"
        "from orcamon.core import chain\n\n"
        "class Arm:\n"
        "    def __init__(self):\n"
        "        self.bin = Path(os.environ.get('READ_HELPER_BIN', '.'))\n"
        "    def check_env(self, tree):\n"
        "        env = dict(os.environ)\n"
        "        env['PWD'] = str(tree)\n"
        "        return env\n\n"
        "reader = chain.Reader(Arm(), Path(os.environ['READ_HELPER_TREE']),\n"
        "                      timeout=60)\n"
        "reader.command('show', 'opt', '--json')\n"
        "if os.environ.get('READ_HELPER_HOLD'):\n"
        "    reader.command('show', 'opt', '--json')\n")
    return script


def _wait_for_no_process(*pids, timeout=5):
    """Whether every pid file's process has left `/proc` within `timeout`."""
    import time
    from pathlib import Path

    deadline = time.monotonic() + timeout
    while True:
        alive = [path for path in pids
                 if path.is_file() and Path(f"/proc/{path.read_text().strip()}").exists()]
        if not alive:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.02)


def test_the_tui_shows_the_stale_skill_line_at_start():
    print("\n#136: the TUI shows the stale-skill line on its status line at start")
    import asyncio
    import tempfile
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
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
        _write_installed_skill(home / ".claude" / "skills" / "orcamon", version="0.0.1")
        with _skill_home(home, base / "state_stale"):
            shown, severity, resting = asyncio.run(drive(root))
        line = _skill_version_line("~/.claude/skills/orcamon", "0.0.1")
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
        _write_installed_skill(current / ".claude" / "skills" / "orcamon")
        with _skill_home(current, base / "state_current"):
            shown, severity, resting = asyncio.run(drive(current_root))
        check("with a current copy the status line at start is the root alone",
              shown == str(current_root.resolve()) and severity == "", shown)


def test_the_skill_names_every_command():
    print("\nthe skill names every command, and only commands that exist")
    from orcamon.cli import build_parser, subcommands
    body = skill_body()
    registered = set(subcommands(build_parser()))
    mentioned = _skill_mentions(body)
    check("every registered command appears in the hand-written body",
          registered <= mentioned, f"missing {sorted(registered - mentioned)}")
    check("every `orcamon <word>` in it is a registered command",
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
                    code, out, err = run_orcamon(["--root", str(clean), "--liveness", "process", *argv])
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
    print("\nevery inline `orcamon` command in the shipped skill runs past argument checking")
    import re

    from orcamon.cli import skill

    # The classifier is pinned directly: no command-level observable sees why
    # an answer counts as a usage error, only whether it does.
    cases = [
        (2, "usage: orcamon wait ...\norcamon wait: error: --until is required", True),
        (2, "orcamon: error: unrecognized arguments: --nope", True),
        (2, "orcamon: error: the following arguments are required: JOB", True),
        (2, "orcamon: error: argument --scan-distance: expected 4 arguments", True),
        (2, "orcamon: error: argument --draft: expected one argument", True),
        (2, "orcamon: --until COND is required without --report", True),
        (2, "orcamon: no such job 'opt_done'", False),
        (2, "orcamon: no orcamon TUI is running for this user", False),
        (1, "usage: orcamon ...", False),
    ]
    wrong = [(code, text) for code, text, expected in cases
             if _skill_usage_failure(code, text) is not expected]
    check("the usage classifier tells a usage error from a semantic refusal",
          not wrong, f"{wrong}")

    # The extractor is pinned directly too: no command's answer shows how its
    # span was split, and the turn-1 line is the one span that carries five.
    turn_one = next(span for span in re.findall(r"`([^`]+)`", skill.files()["explore.md"])
                    if "mkdir -p PARTNER_A-PARTNER_B" in span)
    turn_one_commands = _skill_inline_commands(f"`{turn_one}`")
    check("the extractor splits explore.md's turn-1 line into its five commands",
          [command.split()[0] for command in turn_one_commands]
          == ["new", "new", "sites", "sites", "focus"],
          f"{turn_one_commands}")
    redirected = _skill_inline_commands(
        "`mkdir -p out && orcamon show JOB > geometry.xyz; orcamon tail JOB --grep REGEX`")
    check("the extractor keeps neither a shell operator nor a redirect in an argument",
          redirected == ["show JOB", "tail JOB --grep REGEX"],
          f"{redirected}")

    files = skill.files()
    check("the inline commands come from all twelve hand-written files",
          len(files) == 12, f"{sorted(files)}")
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
                 for key in ("PATH", "ORCAMON_SSH", "HOME")}
        os.environ["PATH"] = str(binaries) + os.pathsep + os.environ.get("PATH", "")
        # `connect` opens ssh; a failing stand-in keeps the test off the network.
        os.environ["ORCAMON_SSH"] = "/bin/false"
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
                        code, out, err = run_orcamon([*t.args, *argv])
                    except Exception as exc:  # a raise is the failure being tested
                        check(f"`orcamon {signature}` runs", False, repr(exc))
                        continue
                finally:
                    os.chdir(previous)
                check(f"`orcamon {signature}` is not refused by argument checking",
                      not _skill_usage_failure(code, out + err),
                      f"exit {code}: {(out + err)[:300]}")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def test_the_skill_describes_like_and_levels():
    print("\nthe skill describes --like, ls --levels and the view group line")
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    new_jobs = (root / "src" / "orcamon" / "skill" / "new-jobs.md").read_text(encoding="utf-8")
    terms = ["--like", "ls --levels", "same system"]
    check("new-jobs.md names --like, ls --levels and the same-system rule",
          all(term in new_jobs for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in new_jobs))
    skill_md = (root / "src" / "orcamon" / "skill" / "SKILL.md").read_text(encoding="utf-8")
    check("SKILL.md explains the group line and --help",
          "`group` line" in skill_md and "orcamon CMD --help" in skill_md,
          "the group line or the --help row is missing")
    scenario = json.loads((root / "docs" / "skill-evals" / "derive_like.json").read_text(encoding="utf-8"))
    keys = ["skills", "query", "setup", "files", "expected_behavior"]
    check("the derive_like scenario parses",
          all(key in scenario for key in keys),
          "missing: " + ", ".join(key for key in keys if key not in scenario))


def test_the_skill_reference_matches_the_parser():  # noqa: C901
    print("\nthe generated reference lists every command and every flag")
    import argparse
    from orcamon.cli import build_parser, skill, subcommands
    parser = build_parser()
    reference = skill.reference(parser)
    missing = []
    hidden = []
    for name, sub in subcommands(parser).items():
        if f"### orcamon {name}" not in reference:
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
    from orcamon import __version__
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        where = ["--project", str(project)]
        path = project / ".claude" / "skills" / "orcamon" / "SKILL.md"
        code, out, err = run_orcamon(["skill", "--check", *where])
        check("absent: --check exits 2", code == 2, out + err)
        code, out, err = run_orcamon(["skill", "install", *where])
        check("install writes it and prints the path", code == 0 and out.strip() == str(path) and path.exists(),
              out + err)
        text = path.read_text()
        check("with the version in its frontmatter",
              text.startswith("---\nname: orcamon\n") and f"orcamon_version: {__version__}" in text.split("---")[1])
        code, out, err = run_orcamon(["skill"])
        check("and otherwise exactly what `orcamon skill` prints",
              text.replace(f"metadata:\n  orcamon_version: {__version__}\n", "") == out, "")
        code, out, err = run_orcamon(["skill", "--check", *where])
        check("current: --check exits 0", code == 0, out + err)
        leftover = path.parent / "reaction.md"
        leftover.write_text("# a topic this orcamon no longer ships\n")
        code, out, err = run_orcamon(["skill", "--check", *where])
        check("a leftover topic: --check exits 1 and names it",
              code == 1 and "reaction.md" in out, out + err)
        code, out, err = run_orcamon(["skill", "install", *where])
        check("install removes it (#333)", code == 0 and not leftover.exists()
              and "removed reaction.md" in out, out + err)
        code, out, err = run_orcamon(["skill", "--check", *where])
        check("and the folder is current again", code == 0, out + err)
        reference = path.parent / "reference.md"
        check("install writes reference.md beside SKILL.md",
              reference.exists() and reference.read_text().startswith("# orcamon command reference"),
              out + err)
        code, out, err = run_orcamon(["skill", "--file", "reference.md"])
        unknown_code, unknown_out, unknown_err = run_orcamon(["skill", "--file", "nope.md"])
        check("`skill --file NAME` prints one file, and an unknown name exits 2",
              code == 0 and out.startswith("# orcamon command reference") and unknown_code == 2,
              out + err + unknown_out + unknown_err)
        check("the unknown name is refused in the message's own words, with no prefix",
              unknown_out == "" and unknown_err.startswith("no skill file 'nope.md': SKILL.md"),
              unknown_err)
        reference.unlink()
        code, out, err = run_orcamon(["skill", "--check", *where])
        check("a missing file: --check exits 1 and says so",
              code == 1 and "is missing" in out, out + err)
        path.write_text(text.replace("## Waiting", "## Waiting (edited)"))
        code, out, err = run_orcamon(["skill", "--check", *where])
        check("edited: --check exits 1", code == 1 and "differs" in out, out)
        path.write_text(text.replace(f"orcamon_version: {__version__}", "orcamon_version: 0.0.1"))
        code, out, err = run_orcamon(["skill", "--check", *where])
        check("stale: --check exits 1 naming both versions",
              code == 1 and f"installed skill is 0.0.1, orcamon is {__version__}" in out, out)
        path.write_text("---\nname: my-own\n---\nmine\n")
        code, out, err = run_orcamon(["skill", "install", *where])
        check("someone else's SKILL.md is not overwritten", code == 2 and path.read_text().endswith("mine\n"), err)
        code, out, err = run_orcamon(["skill", "install", "--force", *where])
        check("unless --force", code == 0 and "orcamon_version" in path.read_text())


def test_the_stale_skill_line_goes_to_stderr_and_changes_nothing_else():
    print("\n#136: a stale installed skill warns on stderr and changes nothing else")
    import json
    import tempfile
    from pathlib import Path

    from orcamon import __version__

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        home = base / "home"
        home.mkdir()
        root = home / "tree"
        root.mkdir()
        _write_installed_skill(home / ".claude" / "skills" / "orcamon", version="0.0.1")
        line = _skill_version_line("~/.claude/skills/orcamon", "0.0.1")
        with _skill_home(home, base / "state_warned_text"):
            code, out, err = run_orcamon(["--root", str(root), "ls"])
        with _skill_home(home, base / "state_warned_json"):
            json_code, json_out, json_err = run_orcamon(
                ["--root", str(root), "ls", "--json"])
        with _skill_home(home, base / "state_silent"):
            os.environ["ORCAMON_NO_SKILL_CHECK"] = "1"
            plain_code, plain_out, plain_err = run_orcamon(["--root", str(root), "ls"])
            silent_code, silent_out, silent_err = run_orcamon(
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
        check("ORCAMON_NO_SKILL_CHECK=1 prints neither line",
              plain_err == "" and silent_err == "", f"{plain_err!r} {silent_err!r}")
        check("the version line names the install directory, not a file",
              "the skill at ~/.claude/skills/orcamon is 0.0.1" in line
              and __version__ in line, line)
        check("the --json document is the same document without the line",
              json.loads(json_out) == json.loads(silent_out), json_out)


def test_a_same_version_edited_skill_is_called_edited():
    print("\n#136: a same-version copy whose shipped text differs is called edited")
    import tempfile
    from pathlib import Path

    from orcamon.cli import build_parser, skill

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        home = base / "home"
        home.mkdir()
        root = home / "tree"
        root.mkdir()
        directory = _write_installed_skill(home / ".claude" / "skills" / "orcamon")
        with _skill_home(home, base / "state_current"):
            code, out, err = run_orcamon(["--root", str(root), "ls"])
        check("a current copy prints neither line", "orcamon: warning: the skill"
              not in err, err)

        edited = skill.all_files(build_parser())["monitoring.md"] + "\n# edited\n"
        _write_installed_skill(directory, edit=("monitoring.md", edited))
        with _skill_home(home, base / "state_edited"):
            code, out, err = run_orcamon(["--root", str(root), "ls"])
        line = _skill_edited_line("~/.claude/skills/orcamon/monitoring.md")
        check("the same version with a changed shipped file prints the edited line",
              line in err, err)
        check("the edited line names the first differing file and calls it edited",
              "SKILL.md" not in line and "monitoring.md" in line and "(edited)" in line,
              line)

        (directory / "reaction.md").write_text("# a topic this orcamon does not ship\n")
        _write_installed_skill(directory)
        with _skill_home(home, base / "state_leftover"):
            code, out, err = run_orcamon(["--root", str(root), "ls"])
        check("a leftover topic this orcamon no longer ships raises no warning",
              "orcamon: warning: the skill" not in err, err)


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
        _write_installed_skill(home / ".claude" / "skills" / "orcamon")
        with _skill_home(home, base / "state"):
            code, out, err = run_orcamon(["--root", str(root), "ls"])
        check("a current skill prints neither line", code == 0 and err == "",
              f"{code} {out!r} {err!r}")


def test_a_foreign_skill_md_raises_no_warning():
    print("\n#136: a SKILL.md with no orcamon version stamp is not ours")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        home = base / "home"
        home.mkdir()
        root = home / "tree"
        root.mkdir()
        _write_installed_skill(home / ".claude" / "skills" / "orcamon", stamp=False)
        with _skill_home(home, base / "state"):
            code, out, err = run_orcamon(["--root", str(root), "ls"])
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
        directory = _write_installed_skill(home / ".claude" / "skills" / "orcamon",
                                           version="0.0.1")
        with _skill_home(home, base / "state"):
            code, out, err = run_orcamon(["--root", str(root), "skill", "install"])
            check("skill install repairs the copy without telling the person to "
                  "run itself",
                  code == 0 and err == "" and "orcamon_version: " in
                  (directory / "SKILL.md").read_text(), f"{code} {err!r}")

            _write_installed_skill(directory, version="0.0.1")
            code, out, err = run_orcamon(["--root", str(root), "skill", "--check"])
            check("skill --check reports the gap itself and does not also warn",
                  code == 1 and err == "" and "0.0.1" in out,
                  f"{code} {out!r} {err!r}")

            _write_installed_skill(directory, version="0.0.1")
            code, out, err = run_orcamon(["--root", str(root), "skill"])
            check("printing the skill still warns about a stale copy",
                  code == 0 and _skill_version_line(
                      "~/.claude/skills/orcamon", "0.0.1") in err, err)

        # The exemption is the copy acted on, not every copy: checking the
        # current user copy still names a stale project copy under --root.
        _write_installed_skill(directory)
        project = base / "project"
        project_copy = _write_installed_skill(
            project / ".claude" / "skills" / "orcamon", version="0.0.1")
        with _skill_home(home, base / "state_check_other"):
            code, out, err = run_orcamon(["--root", str(project), "skill", "--check"])
        check("skill --check on the user copy still warns about another stale copy",
              code == 0 and _skill_version_line(
                  str(project_copy.resolve()), "0.0.1") in err,
              f"{code} {out!r} {err!r}")

        # ... and installing a project copy still names a stale user copy.
        other_home = base / "other_home"
        other_home.mkdir()
        _write_installed_skill(other_home / ".claude" / "skills" / "orcamon",
                               version="0.0.1")
        other = base / "other"
        other.mkdir()
        with _skill_home(other_home, base / "state_install_other"):
            code, out, err = run_orcamon(["--root", str(other), "skill", "install",
                                       "--project", str(other)])
        check("skill install --project still warns about a stale user copy",
              code == 0 and _skill_version_line(
                  "~/.claude/skills/orcamon", "0.0.1") in err,
              f"{code} {out!r} {err!r}")

        # `--file` wins over `--check` in the handler, so it must not exempt.
        file_home = base / "file_home"
        file_home.mkdir()
        _write_installed_skill(file_home / ".claude" / "skills" / "orcamon",
                               version="0.0.1")
        with _skill_home(file_home, base / "state_file_check"):
            code, out, err = run_orcamon(["--root", str(root), "skill", "--file",
                                       "reference.md", "--check"])
        check("skill --file --check still warns, because --file wins",
              code == 0 and out and _skill_version_line(
                  "~/.claude/skills/orcamon", "0.0.1") in err,
              f"{code} {out[:40]!r} {err!r}")


def test_the_skill_is_general():
    print("\nthe shipped skill says nothing about this repository")
    from orcamon.cli import build_parser, skill
    text = ("\n".join(skill.all_files(build_parser()).values()))
    deny = ("masterThesis", "computational/C", "C8_", "orca_io", "homelab")
    found = [word for word in deny if word in text]
    check("none of this repository's names or paths", not found, f"{found}")


def test_the_skill_names_only_markdown_files_it_ships():
    print("\nevery `.md` name a skill file mentions is a file the skill ships")
    from orcamon.cli import build_parser, skill

    files = skill.files()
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


def test_the_skill_follows_the_authoring_guide():
    print("\nthe skill is split into a short SKILL.md and topic files")
    import re
    from orcamon.cli import build_parser, skill

    files = skill.files()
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
    check("the description is at most 1024 characters, in the third person",
          bool(text) and len(text) <= 1024 and text.split()[0].endswith("s"),
          f"{len(text)} characters")
    expected = {"SKILL.md", "monitoring.md", "new-jobs.md", "docking.md",
                "editing.md", "building.md", "crest.md", "barrier.md",
                "ts-multilevel.md", "host-relax.md", "explore.md",
                "canonical-layout.md"}
    check("the hand-written files are exactly the ones the split names",
          set(files) == expected, f"{sorted(files)}")


def test_a_skill_fact_has_one_owner():
    print("\na fact the skill states stands in its elemental file and nowhere else")
    from orcamon.cli import skill

    files = skill.files()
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
                       if "orcamon dock" in text and name != "docking.md"
                       and "docking.md" not in text)
    check("every file that names `orcamon dock` also names docking.md",
          not unpointed, f"{unpointed}")


def test_the_skill_explores_two_partners():
    print("\nthe skill has an exploration topic: two partners to a table of reactions")
    import re
    from orcamon.cli import skill

    files = skill.files()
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
          and "orcamon explore" in text, "missing")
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
    in_block = False
    for line in lines:
        if line.startswith("```"):
            in_block = not in_block
            continue
        if in_block and re.match(r"\s*orcamon\b", line):
            fenced.append(line)
    check("no fenced `orcamon` line: its commands are inline", not fenced, f"{fenced}")
    check("it says the agent proposes and the person confirms",
          "agent proposes" in text and "person confirms" in text,
          text[:400])
    check("it contains no ddCOSMO solvation", "ddcosmo" not in text.lower(),
          "ddCOSMO is named")


def test_the_skill_explore_short_path_names_every_tier():
    print("\n#408: explore.md's short path names each tier and consent, and "
          "the CLI still owns them")
    import re
    from pathlib import Path

    from orcamon.cli import build_parser, subcommands

    root = Path(__file__).resolve().parents[1]
    text = (root / "src" / "orcamon" / "skill" / "explore.md").read_text(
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
    check("the short path fits one screen (about 25 lines)", end - opening <= 30,
          f"{end - opening} lines")
    explore = subcommands(build_parser())["explore"]
    flags = {flag for action in explore._actions for flag in action.option_strings}
    tiers = [flag for flag in ("--screen", "--plan", "--ts", "--status")
             if flag in flags]
    check("the CLI still has all four explore tiers", len(tiers) == 4, f"{tiers}")
    missing = [flag for flag in tiers
               if f"`orcamon explore FOLDER {flag}" not in block]
    check("every tier the CLI still has has its command in the short path",
          not missing, f"{missing}")
    lines_of_block = block.splitlines()
    first_setup = next((i for i, line in enumerate(lines_of_block)
                        if "mkdir -p" in line), None)
    first_new = next((i for i, line in enumerate(lines_of_block)
                      if "`orcamon new" in line), None)
    setup = ("\n".join(lines_of_block[first_setup:first_new])
             if first_setup is not None and first_new is not None else "")
    check("the short path makes partners/ before the first draft",
          first_setup is not None and first_new is not None
          and first_setup < first_new
          and re.search(r"mkdir\s+-p\s+\S*/partners\b", setup) is not None,
          f"{first_setup} {first_new} {setup!r}")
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
    skill_md = (root / "src" / "orcamon" / "skill" / "SKILL.md").read_text(
        encoding="utf-8")
    check("SKILL.md's Read next row tells the agent to read the short path first",
          "read its short path first" in skill_md, "the routing row does not")


def test_the_skill_describes_the_product_table():
    print("\n#341: the skill's explore.md describes the product table, its "
          "scale, the connection states, the ceiling and --max-break")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    text = (root / "src" / "orcamon" / "skill" / "explore.md").read_text(
        encoding="utf-8")
    words = " ".join(text.split())
    check("it names the separated partners as the scale",
          "separated partners" in words, words[:300])
    check("it names the route's funnel and marks",
          "Candidates → stable → under the ceiling → poses → scans → TS guesses "
          "→ gate passed → distinct saddles → verified" in words
          and "first step" in words and "same graph" in words
          and "verified" in words, words[:300])
    check("it gives the height wording",
          "E(TS) − E(separated partners)" in words, words[:300])
    check("it says to raise --max-break when a concerted insertion is plausible",
          "--max-break" in words and "concerted insertion" in words
          and "dioxirane" in words, words[:300])


def test_the_docs_name_the_connection_states():
    print("\n#341: GLOSSARY defines first, later and not connected, and its "
          "Energy ceiling is in kJ/mol")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    glossary = (root / "GLOSSARY.md").read_text(encoding="utf-8")
    for term in ("First step", "Later step"):
        check(f"GLOSSARY defines {term}",
              f"**{term}**:" in glossary, f"{term} is missing")
    start = glossary.find("**Energy ceiling**:")
    block = glossary[start:].split("\n**", 1)[0] if start >= 0 else ""
    check("its Energy ceiling entry says kJ/mol",
          "kJ/mol" in block, block[:300])


def test_the_docs_carry_the_reaction_vocabulary():
    print("\nthe glossary, barrier.md and ADR 0013 carry the reaction workflow's terms")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    glossary = (root / "GLOSSARY.md").read_text(encoding="utf-8")
    section = glossary.split("## Reactions and barriers", 1)[1].split("\n## ", 1)[0]
    for term, avoid in (("One-bond scan", "single-bond scan, relaxed scan"),
                        ("Concerted scan", "all-bond scan, simultaneous scan"),
                        ("TS guess", "transition-state candidate, peak geometry"),
                        ("TS-active OptTS", "constrained OptTS, first OptTS"),
                        ("full OptTS", "free OptTS, second OptTS"),
                        ("Verified", "confirmed, validated"),
                        ("Hit", "match, success"),
                        ("no peak", "barrierless, no barrier"),
                        ("Candidate", "trial, guess, option"),
                        ("Search region", "reactive atoms, reacting pair, active site"),
                        ("Energy ceiling", "cutoff, threshold, filter"),
                        ("Reaction folder", "project folder, run folder")):
        start = section.find(f"**{term}**:")
        block = section[start:].split("\n**", 1)[0] if start >= 0 else ""
        check(f"the glossary defines {term} with its Avoid list",
              bool(block) and f"_Avoid_: {avoid}" in block, f"{block!r}")

    barrier = (root / "src" / "orcamon" / "skill" / "barrier.md").read_text(encoding="utf-8")
    choose = barrier.split("## Choose the path", 1)[1].split("## Build the endpoints", 1)[0]
    check("barrier.md's Choose the path says a Seed-set TS from explore.md asks only "
          "the single-point level",
          "explore.md" in choose and "Seed set" in choose
          and "single-point level" in choose, choose)

    adr = (root / "docs" / "adr" /
           "0013-the-encounter-complex-is-docked-at-gfn.md")
    adr_text = adr.read_text(encoding="utf-8") if adr.is_file() else ""
    check("ADR 0013 records why the EC is docked at GFN, and that the IRC minimum is "
          "the barrier's reference",
          all(word in adr_text for word in ("GFN-xTB", "GFN-FF", "ALPB",
                                            "biased starting structure", "IRC")),
          f"{adr.name}: {adr_text[:200]!r}")


def test_adr_citations_and_numbers_are_sound():
    print("\nADR numbers are unique and every ADR citation resolves")
    import tempfile
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    problems = adr_problems(root)
    check("the real checkout has no ADR collision or dangling citation",
          not problems, "; ".join(problems))

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        (tree / "docs" / "adr").mkdir(parents=True)
        (tree / "docs" / "adr" / "0001-first.md").write_text("# first\n")
        (tree / "docs" / "adr" / "0002-second.md").write_text("# second\n")
        (tree / "docs" / "adr" / "0002-collision.md").write_text("# collision\n")
        (tree / "docs" / "agents").mkdir(parents=True)
        (tree / "docs" / "agents" / "domain.md").write_text(
            f"a teaching example, {_adr_cite(7)}\n")
        (tree / "src").mkdir()
        (tree / "src" / "mod.py").write_text(
            f"see {_adr_cite(1)}, {_adr_cite(2)} and {_adr_cite(9)}\n")
        (tree / "tests").mkdir()
        (tree / "tests" / "test_mod.py").write_text(f"checks {_adr_cite(8)}\n")

        problems = adr_problems(tree)
        check("a shared numeric prefix is named, with its files",
              any("0002" in p and "collision" in p and "second" in p for p in problems),
              f"{problems}")
        check("a citation to a shared prefix is ambiguous, named by path",
              any("mod.py" in p and _adr_cite(2) in p for p in problems), f"{problems}")
        check("a dangling citation in the source tier is named by path",
              any("mod.py" in p and _adr_cite(9) in p for p in problems), f"{problems}")
        check("a dangling citation in the test tier is named by path",
              any("test_mod.py" in p and _adr_cite(8) in p for p in problems),
              f"{problems}")
        check("a resolvable citation is not flagged",
              not any(_adr_cite(1) in p for p in problems), f"{problems}")
        check("a docs-tier teaching example is not scanned",
              not any(_adr_cite(7) in p for p in problems), f"{problems}")

        (tree / "docs" / "adr" / "0002-collision.md").unlink()
        (tree / "docs" / "adr" / "0004-gap.md").write_text("# fourth\n")
        (tree / "src" / "mod.py").write_text(f"see {_adr_cite(1)} and {_adr_cite(2)}\n")
        (tree / "tests" / "test_mod.py").unlink()
        check("a corrected tree with a numbering gap is green",
              not adr_problems(tree), f"{adr_problems(tree)}")


def test_the_docs_name_xtb_and_crest():
    print("\nthe README points at the skill, which tells xtb and CREST runs apart")
    from pathlib import Path

    from orcamon.cli import build_parser, skill

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    section = readme.partition("## xtb and CREST")[2].split("\n## ", 1)[0]
    check("the README keeps the section and points at crest.md",
          "## xtb and CREST" in readme and "crest.md" in section,
          "the section or its pointer is missing")
    text = ("\n".join(skill.all_files(build_parser()).values()))
    check("the shipped skill names CREST and the no_log flag",
          "CREST" in text and "no_log" in text, "CREST or no_log is missing")


def test_the_readme_states_both_schemas():
    print("\nthe README gives the outer document's and the report's schemas")
    from pathlib import Path

    from orcamon.cli.constants import SCHEMA
    from orcamon.core.report import REPORT_SCHEMA

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    flat = " ".join(readme.split())
    check("the README gives the outer document's schema",
          f'{{"schema": {SCHEMA}, ...}}' in flat,
          "the outer document's schema is missing or stale")
    check("the README gives the report's own schema",
          f"The report has its own `schema`, currently {REPORT_SCHEMA}" in flat,
          "the report's schema is missing or stale")
    from orcamon.core import bondset, candidates
    check("the README gives the set's and the Candidates' schemas",
          f"`set.json` and `candidates.json` each carry their own `schema`, "
          f"currently {bondset.SCHEMA}" in flat
          and bondset.SCHEMA == candidates.SCHEMA == 2,
          "the set's or the Candidates' schema is missing or stale")


def test_the_readme_help_matches_the_parser():
    print("\nthe README's pasted --help blocks equal the parser's, byte for byte, "
          "at COLUMNS=90")
    from pathlib import Path

    from orcamon.cli import build_parser, subcommands

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    pasted = _pasted_help_blocks(readme)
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
    check("the README pastes a block for the global help and every registered command",
          not missing, f"no pasted block for: {', '.join(missing)}")
    stray = [name for name in pasted if name not in names]
    check("the README pastes no block for a command the parser does not register",
          not stray, f"a pasted block for: {', '.join(stray)}")
    for name in names:
        if name in pasted:
            label = "global" if name == "global" else f"orcamon {name}"
            check(f"the README's {label} block matches the parser",
                  pasted[name] == rendered[name],
                  _first_help_difference(pasted[name], rendered[name]))


def test_the_docs_name_group_selection():
    print("\nthe README points at editing.md, which says how to select groups of atoms")
    from pathlib import Path

    from orcamon.cli import skill

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    section = readme.partition("## Selecting groups of atoms")[2].split("\n## ", 1)[0]
    check("the README keeps the section and points at editing.md",
          "## Selecting groups of atoms" in readme and "editing.md" in section,
          "the section or its pointer is missing")
    editing = skill.files()["editing.md"]
    check("the skill's editing topic names the command, ctrl+click, --clean-cuts "
          "and focus --group",
          "orcamon select" in editing and "--clean-cuts" in editing
          and "ctrl+click" in editing.lower() and "focus JOB --group" in editing,
          "the topic or one of the terms is missing")
    body = skill_body()
    check("the shipped skill says when and how to select atoms",
          "## Selecting atoms" in body and "as select" in body
          and "--molecule" in body and "--clean-cuts" in body,
          "the section or one of the terms is missing")


def test_the_docs_name_group_moves():
    print("\nthe README points at the skill, which describes moving a group and QMAtoms")
    from pathlib import Path

    from orcamon.cli import skill

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    section = readme.partition("## Selecting groups of atoms")[2].split("\n## ", 1)[0]
    check("the README keeps the section and points at editing.md",
          "## Selecting groups of atoms" in readme and "editing.md" in section,
          "the section or its pointer is missing")
    editing = skill.files()["editing.md"]
    terms = ["--move-group", "--until-clear", "partial"]
    check("the skill's editing topic names moving a group and the bond-order warning",
          all(term in editing for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in editing))
    new_jobs = skill.files()["new-jobs.md"]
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
    print("\nthe README points at the skill, which names a structure file as a compare side")
    import re
    from pathlib import Path

    from orcamon.cli import skill

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    section = readme.partition("## Saving a structure")[2].split("\n## ", 1)[0]
    check("the README keeps the saving section and points at monitoring.md",
          "## Saving a structure" in readme and "monitoring.md" in section,
          "the section or its pointer is missing")
    check("the README no longer says every compare side must be a job",
          not re.search(r"each side is a job", readme, re.I),
          "the README still says each side is a job")

    terms = ["structure file", ".xyz", "V2000", ".mol", ".sdf",
             "takes no geometry selection", "names the file"]
    monitoring = skill.files()["monitoring.md"]
    passage = monitoring.partition("`orcamon compare A B`")[2].split("\n\n", 1)[0]
    check("the skill's monitoring topic names the file case, the no-selection rule "
          "and the mismatch refusal",
          all(term in passage for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in passage))
    check("the skill no longer says every compare side must be a job",
          not re.search(r"each side is a job", monitoring, re.I),
          "monitoring.md still says each side is a job")

    crest = skill.files()["crest.md"]
    check("the skill's crest topic compares a copied crest_best.xyz with the job, "
          "not the job's own file",
          "compare DIR path/to/crest_best.xyz" in crest
          and "copied from elsewhere" in crest
          and "rather than needing a diff" in crest
          and "geom DIR --point 1" in crest
          and "compare DIR crest_best.xyz" not in crest,
          "the crest_best.xyz note does not name the comparison for a copy")


def test_the_docs_name_the_job_workflow():
    print("\nthe README points at the skill, which describes the new job workflow")
    from pathlib import Path

    from orcamon.cli import skill

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    section = readme.partition("## A new job from an existing one")[2].split("\n## ", 1)[0]
    check("the README keeps the section and points at new-jobs.md",
          "## A new job from an existing one" in readme and "new-jobs.md" in section,
          "the section or its pointer is missing")
    terms = ["hessian_incomplete", "schema 4", "liveness: pidfile"]
    check("the README still names the hessian flag, schema 4 and pidfile liveness",
          all(term in readme for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in readme))
    new_jobs = skill.files()["new-jobs.md"]
    terms = ["orcamon derive", "--inhess", "--replace", "orcamon clean", "orcamon files"]
    check("the skill's new-jobs topic names deriving, replacing, cleaning and files",
          all(term in new_jobs for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in new_jobs))
    body = skill_body()
    check("the shipped skill has the derivation section and the pidfile note",
          "## Deriving a job" in body and "liveness: pidfile" in body,
          "the section or the pidfile note is missing")


def test_the_docs_name_the_polish():
    print("\nthe README names the theme file, Shift+arrows and SIGHUP")
    from pathlib import Path

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    check("the README names settings.json, Shift+arrows and SIGHUP",
          "settings.json" in readme and "shift+arrows" in readme.lower()
          and "SIGHUP" in readme,
          "settings.json, Shift+arrows or SIGHUP is missing")


def test_the_docs_name_g():
    print("\nthe README names the QM layer key, the derive line and the ANSI themes")
    from pathlib import Path

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    terms = ["`G`", "as derive", "ANSI"]
    check("the README names `G`, the view's `as derive` line and the ANSI themes",
          all(term in readme for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in readme))


def test_the_docs_describe_the_barrier():
    print("\nthe shipped skill describes the barrier workflow")
    from pathlib import Path

    from orcamon.cli import skill

    files = skill.files()
    text = files.get("barrier.md", "")
    check("the skill has a barrier.md", bool(text), f"{sorted(files)}")
    terms = ["orcamon barrier", "RC", "PC", "single point", "IRC", "Wigner"]
    check("it names the command, the endpoints, the IRC, the level and the Wigner rate",
          all(term in text for term in terms),
          "missing: " + ", ".join(t for t in terms if t not in text))
    check("it says the temporary one-step IRC is deleted",
          "temporary" in text.lower() and "delet" in text.lower(),
          "no deletion of the temporary IRC")
    check("it gates an endpoint on being a minimum and its connectivity",
          "minimum" in text.lower() and "connectivity" in text.lower(),
          "no endpoint gate")
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    check("the README names the barrier command",
          "### `orcamon barrier`" in readme, "no README help block")


def test_the_docs_describe_building():
    print("\nthe README points at the skill, which describes building a molecule")
    from pathlib import Path

    from orcamon.cli import build_parser, skill

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    section = readme.partition("## Building a molecule")[2].split("\n## ", 1)[0]
    terms = ["## Building a molecule", "### `orcamon build`"]
    check("the README keeps the section, the build reference and points at building.md",
          all(term in readme for term in terms) and "building.md" in section,
          "missing: " + ", ".join(term for term in terms if term not in readme)
          + ("" if "building.md" in section else ", building.md"))
    building = skill.files()["building.md"]
    check("the skill's building topic names the extra and the SMILES caveats",
          "orcamon[build]" in building and "ETKDGv3" in building
          and "MMFF94" in building,
          "the extra or a SMILES caveat is missing")
    text = ("\n".join(skill.all_files(build_parser()).values()))
    terms = ["orcamon build", "orcamon new", "[*:1]"]
    check("the shipped skill names new and build and the fragment's ends",
          all(term in text for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in text))
    check("the shipped skill names `kept_atoms` and so the two atom frames",
          "kept_atoms" in text,
          "the skill does not name kept_atoms")


def test_the_docs_name_displace():
    print("\nthe README and the shipped skill describe displacing along a mode")
    from pathlib import Path

    from orcamon.cli import build_parser, skill

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    terms = ["orcamon displace", "displacement", "amplitude", "direction",
             "### `orcamon displace`",
             "displace            displace a geometry along one of a job's normal modes"]
    check("the README names the displacement, amplitude and direction, pastes the "
          "--help and lists it in the global command list",
          all(term in readme for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in readme))
    text = ("\n".join(skill.all_files(build_parser()).values()))
    terms = ["orcamon displace", "--direction", "--amplitude"]
    check("the shipped skill names displace, the direction and the amplitude",
          all(term in text for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in text))


def test_the_readme_workflows_point_at_the_skill():
    print("\nthe README's workflow sections are short pointers naming the skill file")
    from pathlib import Path

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    lines = readme.split("\n")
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


def test_the_build_extra_is_its_own_package():
    print("\nthe build extra is its own package")
    import orcamon.build

    version = orcamon.build.rdkit_version()
    check("orcamon.build reports RDKit's version and refuses with a ValueError",
          version.startswith("20") and issubclass(orcamon.build.BuildError, ValueError),
          f"rdkit {version!r}")


def test_new_smiles_needs_the_build_extra():
    print("\nnew --smiles without RDKit exits 2 naming the extra, and new FILE still writes")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "w.xyz").write_text("1\n\nO 0 0 0\n")
        run = _smiles_run(root)
        smiles_draft, file_draft = root / "s", root / "f"
        code, output = _stdlib_probe([
            [*run, "--smiles", "CCO", "--draft", str(smiles_draft), "--no-focus"],
            [*run, str(root / "w.xyz"), "--charge", "0", "--mult", "1",
             "--draft", str(file_draft), "--no-focus"],
        ])
        check("the probe exits 0 with --smiles at exit 2 naming the extra and FILE at 0",
              code == 0 and "-> 2" in output and "-> 0" in output
              and "orcamon new --smiles needs RDKit: pip install 'orcamon[build]'"
              in output,
              output.strip()[-600:])
        check("the SMILES draft was not made and the FILE draft was",
              not smiles_draft.exists() and (file_draft / "job.inp").is_file(),
              f"smiles={smiles_draft.exists()} file={(file_draft / 'job.inp').is_file()}")


def test_the_skill_states_the_niche():
    print("\n#372: the skill states the tool's niche and every known limit")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    text = (root / "src" / "orcamon" / "skill" / "explore.md").read_text()
    flat = " ".join(text.split())
    check("the skill states the niche in the spec's words",
          "Fast, steerable generation of real GFN2 saddles and their reactions "
          "for one pair, as a starting point for higher-level work" in flat,
          flat[:400])
    for phrase in ("A reaction forming three bonds has no set",
                   "+150 is an xtb height for choosing what to look at, not a "
                   "chemical barrier",
                   "A clean result means not found in this search, not ruled out",
                   "Charged pairs have never been run on this route",
                   "conformer search takes hours",
                   "A reused ensemble is only what that search found",
                   "10-conformer default is chosen for cost"):
        check(f"the skill states the limit: {phrase[:40]}", phrase in text,
              f"{phrase!r}")


def test_explore_is_registered_and_named_in_the_skill():
    print("\n#307: explore is a registered command, named in the skill, and "
          "its --help is pasted into the README")
    from pathlib import Path

    from orcamon.cli import build_parser, subcommands

    repo = Path(__file__).resolve().parents[1]
    readme = (repo / "README.md").read_text(encoding="utf-8")
    skill = (repo / "src" / "orcamon" / "skill" / "SKILL.md").read_text(
        encoding="utf-8")
    commands = subcommands(build_parser())
    check("explore is a registered command with --screen and --status",
          "explore" in commands, f"{sorted(commands)[:30]}")
    check("the skill names explore in its prose", "orcamon explore" in skill,
          "SKILL.md does not name it")
    check("the README holds explore --help at COLUMNS=90",
          "### `orcamon explore`" in readme and "with --screen: let Candidates"
          in readme, "the README block is missing")


def test_the_skill_consents_on_the_starts():
    print("\n#369, #372: explore.md's plan consent names --starts and --poses "
          "and their defaults")
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    text = (repo / "src" / "orcamon" / "skill" / "explore.md").read_text(
        encoding="utf-8")
    flat = " ".join(text.split())
    check("the plan consent names --starts, default 2",
          "--starts N" in flat and "default 2" in flat, flat[:300])
    check("the plan consent names --poses and points at docking.md for its default",
          "--poses N" in flat
          and "`--poses N` sets the docking's `--nfinal`, whose default and point "
              "rules are in `docking.md`" in flat, flat[:600])


def test_the_skill_says_a_failed_irc_retries():
    print("\n#367, #372: explore.md says a failed IRC retries on the next --ts")
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1]
            / "src" / "orcamon" / "skill" / "explore.md").read_text()
    paragraph = next((part for part in text.split("\n\n")
                      if "cut exploration resumes" in part), "")
    words = " ".join(paragraph.split())
    check("explore.md says a failed IRC retries on the next --ts",
          "A failed IRC retries on the next `--ts`" in words, paragraph[:600])


def test_the_docs_record_the_orca_licence_reading():
    print("\ndocs/orca-licence.md is dated, names the June 2025 EULA, and gives "
          "every clause its § row")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    problems = licence_page_problems(root)
    check("the page is dated 2026-10-24, names the June 2025 EULA shipped with "
          "ORCA 6.1.1, points at #248, leaves six questions open, and every "
          "clause-table row begins with its § reference",
          not problems, "; ".join(problems))


def test_the_package_source_can_fetch_no_orca():
    print("\nsrc/orcamon holds no ORCA download host and no install command "
          "that names ORCA (§3a)")
    import tempfile
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    problems = source_licence_problems(root / "src" / "orcamon")
    check("the package source is clean, so it cannot download or install ORCA",
          not problems, "; ".join(problems))

    with tempfile.TemporaryDirectory(prefix="orcamon_licence_") as tmp:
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
            "text = 'orcamon never fetches orca'\n"
            "other = 'the pipelines start with orcamon'\n"
            "# An ORCA job is apt to stall when the disk fills.\n"
            "# orcamon never runs pip or curl to fetch ORCA; the person "
            "installs it.\n"
            "# Do not run `pip install orca`.\n"
            "def h():\n"
            "    \"\"\"Never run pip install orca.\"\"\"\n"
            "p.add_argument('--x', help='orcamon never runs pip install orca')\n"
            "raise SystemExit('orcamon never runs pip install orca; "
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
            "p.add_argument('--py', help='Python to use; orcamon never runs "
            "pip install orca')\n"
            "raise SystemExit('Python 3.11 or newer is needed; orcamon never "
            "installs ORCA with pip')\n"
            "RUN_HINT = 'orcamon never runs pip install orca'\n"
            "print(f'{run_dir}: orcamon never runs pip install orca')\n"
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
            "CMD51 = 'tar czf \"$ORCAMON_ROOT/archive.tgz\" jobs'\n"
            "subprocess.run(['bash', '-c', 'echo $ORCAMON_ROOT'])\n"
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
              "orcamon does not install ORCA (even when it starts with Python, "
              "Conda or Tar, or a command after a semicolon or pipe, or sits "
              "beside a RUN_ name), or a line that merely names orcamon is not "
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
        "sdist": {"orcamon-0.1.0/PKG-INFO": b"metadata"},
        "wheel": {"orcamon-0.1.0.dist-info/licenses/LICENSE": licence,
                  "orcamon/job.out": b"a real output\n",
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


def test_the_docs_describe_running_xtb_and_crest():
    print("\nthe README points at the skill, which says how to write, hold, run and stop a job")
    from pathlib import Path

    from orcamon.cli import build_parser, skill

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    section = readme.partition("## Running CREST")[2].split("\n## ", 1)[0]
    check("the README keeps the section and points at crest.md",
          "## Running CREST" in readme and "crest.md" in section,
          "the section or its pointer is missing")
    text = ("\n".join(skill.all_files(build_parser()).values()))
    check("the shipped skill names the CREST, hold and method flags",
          "--crest" in text and "--hold" in text and "--method" in text,
          "one of the flags is missing")
    crest = skill.files()["crest.md"]
    check("the skill's crest topic names job.toml and the $constrain block",
          "job.toml" in crest and "$constrain" in crest,
          "the job file or the block is missing")
    missing = [word for word in ("--method orca", "--orca-input", "job.orcatemplate",
                                 "crest_orca_cost", "first line", "closed-shell",
                                 "crest_orca_spin")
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
    print("\n#243: the glossary defines the pair view, CLAUDE.md names its "
          "layout module and state, and the README focus block carries --beside")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    glossary = (root / "GLOSSARY.md").read_text()
    claude = (root / "CLAUDE.md").read_text()
    readme = (root / "README.md").read_text()
    words = " ".join(glossary.split())
    check("GLOSSARY.md defines the pair view as two jobs in one pane, each in "
          "its own numbering, read-only apart from the picks",
          "**Pair view**:" in glossary
          and "Two jobs drawn in the one geometry pane for picking, each in its "
              "own numbering; read-only apart from the picks." in words,
          "the entry or its words are missing")
    check("CLAUDE.md's TUI ownership line names tui/pairview.py and the pair state",
          "tui/pairview.py" in claude and "the pair state" in claude,
          "the ownership line is missing them")
    check("the README's focus block carries both pair flags",
          "--beside JOB" in readme and "--beside-atoms J,…" in readme,
          "the focus block is stale")


def test_sites_is_registered_after_connectivity_and_named_in_the_skill():
    print("\nsites: registered after connectivity, named in SKILL.md within 300 lines")
    from pathlib import Path

    from orcamon.cli import skill
    from orcamon.cli.commands import COMMANDS

    names = [command.name for command in COMMANDS]
    check("sites is in COMMANDS directly after connectivity",
          names.index("sites") == names.index("connectivity") + 1,
          f"{names[max(0, names.index('sites') - 1):names.index('sites') + 2]}")
    body = skill.skill_md()
    check("SKILL.md names sites in its prose and is at most 300 lines",
          "orcamon sites" in body and len(body.splitlines()) <= 300,
          f"{len(body.splitlines())} lines; named={'orcamon sites' in body}")
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text()
    check("the README pastes the sites --help block with its own flags",
          "### `orcamon sites`" in readme and "--no-fukui" in readme
          and "--point N | --step S" in readme,
          "the README's sites block is missing")


def test_the_glossary_defines_a_candidate_site():
    print("\nthe glossary defines a candidate site under Reactions and barriers")
    from pathlib import Path

    glossary = (Path(__file__).resolve().parents[1] / "GLOSSARY.md").read_text()
    section = glossary.split("## Reactions and barriers", 1)[1].split("\n## ", 1)[0]
    words = " ".join(section.split())
    expected = ("**Candidate site**: an atom `sites` lists with a role "
                "(strong nucleophile, weak nucleophile, electrophile, H donor, "
                "H acceptor, radical), that role's Fukui index, its symmetry "
                "class (the atom's orbit in the bond graph, named by its "
                "smallest atom — the enumeration's own class) and its formal "
                "charge. A strong "
                "nucleophile can act in the protomer as drawn; a weak one (a "
                "neutral alcohol or ether O) needs deprotonation or activation "
                "first, which a workflow that never changes the protomer cannot "
                "do. _Avoid_: reactive centre, hot spot")
    check("the glossary's candidate site entry has the spec's words and Avoid list",
          expected in words, words[:400])


def test_the_docs_name_the_reacting_pair():
    print("\nthe glossary retires the reacting pair and points at the Start pool")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    glossary = (root / "GLOSSARY.md").read_text()
    section = glossary.split("## Reactions and barriers", 1)[1].split("\n## ", 1)[0]
    words = " ".join(section.split())
    expected = ("**Reacting pair**: Retired; a Candidate's start is a pose of the "
                "**Start pool**.")
    check("the glossary's Reacting pair is a one-line pointer to Start pool",
          expected in words, words[:400])

    adrs = sorted((root / "docs" / "adr").glob("0016-*.md"))
    check("ADR 0016 is there", len(adrs) == 1, f"{adrs}")
    adr = " ".join(adrs[0].read_text().split()) if adrs else ""
    check("ADR 0016 is superseded by ADR 0023",
          "ADR 0023" in adr and "Superseded" in adr, adr[:300])
    new_jobs = " ".join(
        (root / "src" / "orcamon" / "skill" / "new-jobs.md").read_text().split())
    check("new-jobs.md still names new --smiles beside new FILE",
          "new --smiles" in new_jobs and "new FILE" in new_jobs, new_jobs[:300])
    readme = (root / "docs" / "skill-evals" / "README.md").read_text()
    check("the eval README says nothing of the old first step",
          "Agree the partners" not in readme, readme[:200])


def test_the_docs_name_the_start_pool():
    print("\nthe glossary and explore.md define the Start pool and its start rule")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    glossary = (root / "GLOSSARY.md").read_text()
    section = glossary.split("## Reactions and barriers", 1)[1].split("\n## ", 1)[0]
    words = " ".join(section.split())
    check("the glossary defines Start pool from the xtb docking",
          "**Start pool**:" in words and "xtb docking" in words,
          words[:400])
    skill = " ".join((root / "src" / "orcamon" / "skill" / "explore.md")
                     .read_text(encoding="utf-8").split())
    check("explore.md describes the pool and a Candidate's poses",
          "Start pool" in skill and "closest distinct poses" in skill,
          skill[:400])
    check("explore.md gives --starts and its default",
          "--starts N" in skill and "default 2" in skill, skill[:400])


def test_the_glossary_defines_the_condensed_graph_and_miss_stage():
    print("\n#261: GLOSSARY.md defines the condensed graph of reaction and a miss stage")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    text = (root / "GLOSSARY.md").read_text()
    graph = [line for line in text.splitlines()
             if line.startswith("**Condensed graph of reaction")]
    stage = [line for line in text.splitlines() if line.startswith("**Miss stage")]
    check("exactly one Condensed graph of reaction entry", len(graph) == 1, f"{graph}")
    check("exactly one Miss stage entry", len(stage) == 1, f"{stage}")
    def block(header):
        rest = text.split(header, 1)[1]
        return rest.split("\n**", 1)[0]

    check("both carry an _Avoid_ line",
          "_Avoid_:" in block("**Condensed graph of reaction")
          and "_Avoid_:" in block("**Miss stage"), f"{graph} {stage}")


def test_the_read_helper_answers_every_read_like_a_process():
    print("\n#326: the helper's reply is the command's own, for every read, "
          "in two environments and two working folders")
    import subprocess
    import tempfile
    from pathlib import Path

    from orcamon.core import chain

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree = _read_helper_tree(root)
        with exroute.launcher() as (bin_dir, env):
            pidfile = root / "helper.pid"
            arm = exroute.Arm(bin_dir, dict(env,
                                           ORCAMON_READ_HELPER_PID=str(pidfile)))
            reader = chain.Reader(arm, tree)
            covered = set()
            for label, argv in _read_helper_commands(tree):
                covered.add(argv[0])
                problems = []
                for where, run_env in _read_helper_settings(root, tree, env):
                    helper = reader.command(*argv, cwd=where, env=run_env)
                    real = subprocess.run(
                        [str(bin_dir / "orcamon"), *argv], cwd=where,
                        env=run_env, capture_output=True, text=True)
                    if (helper.returncode, helper.stdout, helper.stderr) != (
                            real.returncode, real.stdout, real.stderr):
                        problems.append(_read_helper_report(
                            f"{label} in {where}", helper, real))
                check(f"{label} reads as the command does", not problems,
                      "\n".join(problems))
            for label, argv in _read_helper_missing_commands(tree):
                helper = reader.command(*argv, cwd=tree, env=env)
                real = subprocess.run(
                    [str(bin_dir / "orcamon"), *argv], cwd=tree, env=env,
                    capture_output=True, text=True)
                check(f"a missing job fails the same way for {label}",
                      (helper.returncode, helper.stdout, helper.stderr)
                      == (real.returncode, real.stdout, real.stderr),
                      _read_helper_report(label, helper, real))
            check("the test covers every command the chain sends through Reader",
                  covered == chain.READ_COMMANDS,
                  f"covered {sorted(covered)} declared {sorted(chain.READ_COMMANDS)}")
            check("and the helper served them itself",
                  pidfile.is_file() and Path(
                      f"/proc/{pidfile.read_text().strip()}").is_dir(),
                  pidfile.read_text() if pidfile.is_file() else "no pid file")
            reader.close()


def test_a_read_helper_request_takes_its_own_environment_and_folder():
    print("\n#326: two requests in different folders and environments, one "
          "after the other and from two threads at once, get their own answer")
    import json
    import tempfile
    import threading
    from pathlib import Path

    from orcamon.core import chain

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def tree(name, energy):
            folder = root / name
            folder.mkdir()
            bench_opt(folder, "opt", _READ_HELPER_ATOMS, energy=energy)
            _age_into_the_future(folder)
            return folder

        first, second = tree("first", -75.25), tree("second", -76.25)
        with exroute.launcher() as (bin_dir, env):
            reader = chain.Reader(exroute.Arm(bin_dir, env), first)

            def energy(folder, run_env):
                found = reader.command("show", "opt", "--json", cwd=folder,
                                       env=run_env)
                return json.loads(found.stdout)["job"]["energy_eh"]

            def rooted(folder):
                return dict(env, ORCAMON_ROOT=str(folder))

            check("one after the other, each environment names its own tree",
                  energy(root, rooted(first)) == -75.248
                  and energy(root, rooted(second)) == -76.248,
                  f"{energy(root, rooted(first))} {energy(root, rooted(second))}")
            check("one after the other, each folder answers for itself",
                  energy(first, env) == -75.248
                  and energy(second, env) == -76.248,
                  f"{energy(first, env)} {energy(second, env)}")

            answers = {}

            def ask(key, folder, run_env):
                answers[key] = energy(folder, run_env)

            threads = [
                threading.Thread(target=ask, args=("first", root, rooted(first))),
                threading.Thread(target=ask, args=("second", root, rooted(second))),
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            check("two threads at once each get their own answer",
                  answers.get("first") == -75.248
                  and answers.get("second") == -76.248, f"{answers}")
            reader.close()


def test_a_helper_that_cannot_start_reads_as_a_real_process():
    print("\n#326: a revision without the helper module still reads, through "
          "a real process and with the same reply")
    import subprocess
    import tempfile
    from pathlib import Path

    from orcamon.core import chain

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = _read_helper_sandbox(root, with_helper=False)
        bin_dir = _read_helper_shim(root, src)
        tree = root / "tree"
        tree.mkdir()
        bench_opt(tree, "opt", _READ_HELPER_ATOMS, energy=-75.25)
        _age_into_the_future(tree)
        env = child_environment(pythonpath=[src],
                                ORCAMON_READ_HELPER_PID=str(root / "pid"))
        reader = chain.Reader(ReadHelperArm(bin_dir, env), tree)
        helper = reader.command("show", "opt", "--json")
        real = subprocess.run([str(bin_dir / "orcamon"), "show", "opt", "--json"],
                              cwd=tree, env=env, capture_output=True, text=True)
        check("the reply is the real process's",
              (helper.returncode, helper.stdout, helper.stderr)
              == (real.returncode, real.stdout, real.stderr),
              _read_helper_report("fallback", helper, real))
        check("and it ran the arm's own code",
              f"ORCAMON_READ_CODE: {src}/orcamon/cli/__init__.py"
              in helper.stderr, helper.stderr[-300:])
        check("no helper was left behind", not (root / "pid").exists(),
              (root / "pid").read_text() if (root / "pid").exists() else "")
        reader.close()


def test_a_helper_killed_mid_run_falls_back_and_the_reads_finish():
    print("\n#326: a helper killed mid-run is replaced by real processes, and "
          "the reads still give the command's answers")
    import os
    import signal
    import subprocess
    import tempfile
    import time
    from pathlib import Path

    from orcamon.core import chain

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree = _read_helper_tree(root)
        with exroute.launcher() as (bin_dir, env):
            pidfile = root / "helper.pid"
            arm = exroute.Arm(bin_dir, dict(env,
                                           ORCAMON_READ_HELPER_PID=str(pidfile)))
            reader = chain.Reader(arm, tree)
            before = reader.command("show", "opt", "--json")
            pid = int(pidfile.read_text())
            os.kill(pid, signal.SIGKILL)
            deadline = time.monotonic() + 5
            while Path(f"/proc/{pid}").exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            after = reader.command("show", "opt", "--json")
            real = subprocess.run([str(bin_dir / "orcamon"), "show", "opt",
                                   "--json"], cwd=tree, env=env,
                                  capture_output=True, text=True)
            check("the first read was the helper's",
                  before.returncode == 0 and pidfile.read_text().strip() == str(pid),
                  f"exit {before.returncode}")
            check("the helper is gone", not Path(f"/proc/{pid}").exists(),
                  f"/proc/{pid} still exists")
            check("the next read is the real process's",
                  (after.returncode, after.stdout, after.stderr)
                  == (real.returncode, real.stdout, real.stderr),
                  _read_helper_report("after the kill", after, real))
            check("the reads after it finish too",
                  reader.command("geom", "opt", "--json").returncode == 0,
                  "geom failed")
            reader.close()


def test_a_timed_out_read_leaves_no_helper_and_no_child():
    print("\n#326: a read slower than Reader's timeout raises the same failure "
          "a process does, and leaves nothing running")
    import subprocess
    import sys
    import tempfile
    from pathlib import Path

    from orcamon.core import chain

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        fake = _read_helper_fake_source(root)
        real = Path(__file__).resolve().parents[1] / "src"
        tree = root / "tree"
        tree.mkdir()
        (tree / "opt").mkdir()
        helper_pid = root / "helper.pid"
        child_pid = root / "child.pid"
        env = child_environment(pythonpath=[fake, real],
                                ORCAMON_READ_HELPER_PID=str(helper_pid))
        # An `orcamon` as slow as the helper's child: from the parent a slow read
        # and a stopped helper look the same, so the read is retried as a process
        # and the process's timeout is the one the caller sees.
        bin_dir = root / "bin"
        bin_dir.mkdir()
        (bin_dir / "orcamon").write_text(
            f"#!{sys.executable}\nfrom orcamon.cli import main\nmain()\n")
        (bin_dir / "orcamon").chmod(0o755)
        reader = chain.Reader(ReadHelperArm(bin_dir, env), tree, timeout=1)
        try:
            reader.command("show", "opt", "--json",
                           env={**env, "ORCAMON_SLOW_PID": str(child_pid)})
        except subprocess.TimeoutExpired:
            raised = True
        else:
            raised = False
        check("the caller gets subprocess.TimeoutExpired", raised, "no timeout")
        check("the helper forked a child to time out on",
              helper_pid.is_file() and child_pid.is_file(),
              f"{helper_pid.is_file()} {child_pid.is_file()}")
        check("the helper and its child are both gone",
              _wait_for_no_process(helper_pid, child_pid),
              f"{helper_pid.read_text() if helper_pid.exists() else 'no helper'} "
              f"{child_pid.read_text() if child_pid.exists() else 'no child'}")
        reader.close()


def test_no_helper_is_left_after_a_normal_end_a_stop_or_a_kill():
    print("\n#326: the helper goes when its parent ends, is stopped or is "
          "killed with SIGKILL")
    import signal
    import subprocess
    import sys
    import tempfile
    import time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = Path(__file__).resolve().parents[1] / "src"
        script = _read_helper_script(root)

        def start(where, environment):
            return subprocess.Popen([sys.executable, str(script)],
                                    env=environment, cwd=str(where),
                                    stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)

        tree = root / "tree"
        tree.mkdir()
        (tree / "opt").mkdir()

        # A normal end: the parent returns after its read.
        case = root / "normal"
        case.mkdir()
        pidfile = case / "helper.pid"
        environment = child_environment(
            pythonpath=[src], READ_HELPER_SRC=str(src),
            READ_HELPER_TREE=str(tree), READ_HELPER_BIN=str(src),
            ORCAMON_READ_HELPER_PID=str(pidfile))
        done = start(case, environment)
        done.wait(timeout=30)
        check("a normal end leaves no helper", _wait_for_no_process(pidfile),
              pidfile.read_text() if pidfile.exists() else "no pid file")

        fake = _read_helper_fake_source(root)
        for number, number_of_signal in (("stop", signal.SIGTERM),
                                         ("kill", signal.SIGKILL)):
            case = root / number
            case.mkdir()
            helper = case / "helper.pid"
            child = case / "child.pid"
            environment = child_environment(
                pythonpath=[fake, src], READ_HELPER_SRC=str(src),
                READ_HELPER_TREE=str(tree), READ_HELPER_HOLD="1",
                ORCAMON_READ_HELPER_PID=str(helper),
                ORCAMON_SLOW_PID=str(child))
            running = start(case, environment)
            until = time.monotonic() + 15
            while not (helper.is_file() and child.is_file()) \
                    and time.monotonic() < until:
                time.sleep(0.02)
            check(f"the {number} case started a helper and its child",
                  helper.is_file() and child.is_file(),
                  f"{helper.is_file()} {child.is_file()}")
            running.send_signal(number_of_signal)
            running.wait(timeout=30)
            check(f"a {number} leaves no helper or child",
                  _wait_for_no_process(helper, child),
                  f"{helper.read_text() if helper.exists() else 'no helper'} "
                  f"{child.read_text() if child.exists() else 'no child'}")


def test_a_helper_that_stops_answering_falls_back_on_that_read():
    print("\n#326 review: a stopped helper costs one timeout, and that read is "
          "the real process's, even for a request larger than a pipe holds")
    import os
    import signal
    import tempfile
    import threading
    from pathlib import Path

    from orcamon.core import chain

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree = _read_helper_tree(root)
        with exroute.launcher() as (bin_dir, env):
            for label, extra in (("a small request", {}),
                                 ("a request larger than a pipe", {"BIG": "x" * 100000})):
                pidfile = root / "helper.pid"
                pidfile.unlink(missing_ok=True)
                arm = exroute.Arm(bin_dir, dict(env, **extra,
                                                ORCAMON_READ_HELPER_PID=str(pidfile)))
                reader = chain.Reader(arm, tree, timeout=5)
                reader.command("geom", "opt", "--json")
                pid = int(pidfile.read_text())
                os.kill(pid, signal.SIGSTOP)
                answer = {}

                def read():
                    answer["pair"] = _read_helper_pair(
                        reader, bin_dir, arm.check_env(tree), tree,
                        "input", "opt", "--json")
                worker = threading.Thread(target=read, daemon=True)
                worker.start()
                worker.join(30)
                check(f"{label}: the read returns", not worker.is_alive(),
                      "still blocked after 30 s")
                if worker.is_alive():
                    os.kill(pid, signal.SIGKILL)
                    continue
                helper, real = answer["pair"]
                check(f"{label}: with the real process's reply",
                      helper.returncode == 0 and _same_reply(helper, real),
                      _read_helper_report(label, helper, real))
                check(f"{label}: and the stopped helper is gone",
                      _wait_for_no_process(pidfile), pidfile.read_text())
                reader.close()


def test_the_helper_imports_nothing_from_the_folder_it_reads():
    print("\n#326 review: a script in the explored folder runs in neither a real "
          "read nor a helper's")
    import tempfile
    from pathlib import Path

    from orcamon.core import chain

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree = _read_helper_tree(root)
        marker = root / "ran"
        (tree / "tempfile.py").write_text(f"open({str(marker)!r}, 'w').close()\n"
                                          "raise ImportError('shadowed')\n")
        with exroute.launcher() as (bin_dir, env):
            pidfile = root / "helper.pid"
            arm = exroute.Arm(bin_dir, dict(env, ORCAMON_READ_HELPER_PID=str(pidfile)))
            reader = chain.Reader(arm, tree)
            done = reader.command("input", "opt", "--json")
            check("the read answers", done.returncode == 0, done.stderr[-300:])
            check("from the helper", pidfile.is_file(), "the helper did not start")
            check("and the folder's script did not run", not marker.exists(),
                  "the tree's tempfile.py ran")
            reader.close()


def test_a_shebang_only_the_kernel_reads_still_starts_the_helper():
    print("\n#326 review: an interpreter whose path holds an apostrophe runs the "
          "shim, so it runs the helper too")
    import os
    import sys
    import tempfile
    from pathlib import Path

    from orcamon.core import chain

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree = _read_helper_tree(root)
        folder = root / "o'neil"
        folder.mkdir()
        python = folder / "python"
        os.symlink(sys.executable, python)
        shim = folder / "orcamon"
        shim.write_text(f"#!{python}\nimport sys\nfrom orcamon.cli import main\n"
                        "raise SystemExit(main(sys.argv[1:]))\n")
        shim.chmod(0o755)
        with exroute.launcher() as (_, env):
            pidfile = root / "helper.pid"
            arm = exroute.Arm(folder, dict(env, ORCAMON_READ_HELPER_PID=str(pidfile)))
            reader = chain.Reader(arm, tree)
            helper, real = _read_helper_pair(reader, folder, arm.check_env(tree), tree,
                                             "input", "opt", "--json")
            check("the reply is the real process's",
                  helper.returncode == 0 and _same_reply(helper, real),
                  _read_helper_report("apostrophe", helper, real))
            check("and the helper answered it", pidfile.is_file(), "no helper")
            reader.close()

BLACK_BOX_TESTS = [
]

SLOW_TESTS = [
    "test_the_skill_consents_on_the_starts",
    "test_the_built_distribution_carries_the_licence_and_no_job_output",
]

TESTS = [
    "test_the_read_helper_answers_every_read_like_a_process",
    "test_a_read_helper_request_takes_its_own_environment_and_folder",
    "test_a_helper_that_cannot_start_reads_as_a_real_process",
    "test_a_helper_killed_mid_run_falls_back_and_the_reads_finish",
    "test_a_timed_out_read_leaves_no_helper_and_no_child",
    "test_no_helper_is_left_after_a_normal_end_a_stop_or_a_kill",
    "test_a_helper_that_stops_answering_falls_back_on_that_read",
    "test_the_helper_imports_nothing_from_the_folder_it_reads",
    "test_a_shebang_only_the_kernel_reads_still_starts_the_helper",
    "test_the_tui_shows_the_stale_skill_line_at_start",
    "test_the_skill_names_every_command",
    "test_the_skill_examples_run",
    "test_every_inline_skill_command_passes_argument_checking",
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
    "test_a_skill_fact_has_one_owner",
    "test_the_skill_explores_two_partners",
    "test_the_skill_explore_short_path_names_every_tier",
    "test_the_skill_describes_the_product_table",
    "test_the_docs_name_the_connection_states",
    "test_the_docs_carry_the_reaction_vocabulary",
    "test_adr_citations_and_numbers_are_sound",
    "test_the_docs_name_xtb_and_crest",
    "test_the_readme_states_both_schemas",
    "test_the_readme_help_matches_the_parser",
    "test_the_docs_name_group_selection",
    "test_the_docs_name_group_moves",
    "test_the_docs_name_compares_file_side",
    "test_the_docs_name_the_job_workflow",
    "test_the_docs_name_the_polish",
    "test_the_docs_name_g",
    "test_the_build_extra_is_its_own_package",
    "test_new_smiles_needs_the_build_extra",
    "test_the_skill_states_the_niche",
    "test_the_skill_says_a_failed_irc_retries",
    "test_the_skill_consents_on_the_starts",
    "test_explore_is_registered_and_named_in_the_skill",
    "test_the_docs_describe_the_barrier",
    "test_the_docs_describe_building",
    "test_the_docs_name_displace",
    "test_the_readme_workflows_point_at_the_skill",
    "test_the_docs_describe_running_xtb_and_crest",
    "test_the_docs_record_the_orca_licence_reading",
    "test_the_package_source_can_fetch_no_orca",
    "test_the_built_distribution_carries_the_licence_and_no_job_output",
    "test_the_docs_name_the_pair_view",
    "test_sites_is_registered_after_connectivity_and_named_in_the_skill",
    "test_the_glossary_defines_a_candidate_site",
    "test_the_docs_name_the_reacting_pair",
    "test_the_docs_name_the_start_pool",
    "test_the_glossary_defines_the_condensed_graph_and_miss_stage",
]


if __name__ == "__main__":
    # A worker keeps the suite's shared temporary folder it was handed:
    # a second private one here would hide every fixture another worker
    # built.
    if os.environ.get("ORCAMON_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
