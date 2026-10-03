"""A draft: a NEW job directory made from an edited geometry (D4).

`write_draft` copies nothing. It takes the source input's text, adds
`# orcamon draft: <note>` as a new first line and replaces the `*` geometry
with a `* xyzfile` line naming the XYZ written beside it. Only `* xyz` and
`* xyzfile` inputs are drafted, and only with the whole system's geometry;
anything else is refused before a directory exists. A quoted file beside the
source input (a `%moinp` guess, a Hessian) is not copied, only reported as a
warning: a draft never guesses at what else a job needs.

A draft does not have to inherit its source's run type (D7): `keywords`
replaces every `!` line with the one given, and a `%neb`/`%irc` block the new
keywords no longer run is warned about rather than copied silently.

Nothing existing is ever written into: the draft directory must not exist and
its parent must, and the source job's files are read, never written.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .inputcheck import InputCheck, check_input
from .job import Job
from .liveness import Liveness
from .orca_input import _COORDS_RE

# The names an input quote: `%moinp "guess.gbw"`, a Hessian, an XTB parameter
# file. Only the ones beside the source input are worth reporting (D4).
_QUOTED_RE = re.compile(r'"([^"\n]+)"')

# A block a draft can leave behind while its keywords no longer run it (D7).
_NEB_RE = re.compile(r"^\s*%neb\b", re.IGNORECASE | re.MULTILINE)
_IRC_RE = re.compile(r"^\s*%irc\b", re.IGNORECASE | re.MULTILINE)


class DraftError(ValueError):
    """A draft that cannot be made: the target, the input or the geometry."""


@dataclass
class Draft:
    directory: Path
    input: Path
    geometry: Path
    warnings: list


def xyz_text(atoms, comment: str) -> str:
    """One XYZ frame: the count, the comment line, then one atom line each in
    the format `orcamon edit` writes its `-o` files in."""
    lines = [str(len(atoms)), comment]
    lines += [f"{el:<2} {x:15.8f} {y:15.8f} {z:15.8f}" for el, x, y, z in atoms]
    return "\n".join(lines) + "\n"


def keyword_line(text: str) -> str:
    """The source input's `!` lines as the one keywords line a draft gets
    (D7): each line's text after `!`, a `#` comment cut, the tokens joined by
    one space. Empty when the input has no `!` line."""
    tokens = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("!"):
            tokens += stripped[1:].split("#", 1)[0].split()
    return "! " + " ".join(tokens) if tokens else ""


def _with_keywords(text: str, keywords: str) -> str:
    """`text` with every `!` line replaced by one `keywords` line (D7),
    which takes the first `!` line's place; a source without one gets it
    first."""
    new_line = keywords if keywords.startswith("!") else f"! {keywords}"
    lines = []
    placed = False
    for line in text.splitlines(keepends=True):
        if line.strip().startswith("!"):
            if not placed:
                lines.append(new_line + "\n")
                placed = True
            continue
        lines.append(line)
    if not placed:
        lines.insert(0, new_line + "\n")
    return "".join(lines)


def _asks_for(line: str, keyword: str) -> bool:
    """Whether a keywords line asks for `keyword` (D7): any token of it,
    ignoring the `!` itself, starts with the keyword."""
    return any(part.lstrip("!").upper().startswith(keyword) for part in line.split())


def _closing_star_end(text: str, end: int) -> int:
    """Just past the line whose `.strip()` is `*`, searching from `end`;
    `DraftError` at the end of the text when there is none."""
    while end < len(text):
        line_end = text.find("\n", end)
        line_end = len(text) if line_end < 0 else line_end + 1
        if text[end:line_end].strip() == "*":
            return line_end
        end = line_end
    raise DraftError("the input's `* xyz` block has no closing `*` line")


def write_draft(job: Job, atoms: list, directory, note: str,
                keywords: str | None = None) -> Draft:
    """Make the draft job `directory` from `job` with the geometry `atoms`.

    Every refusal comes before anything is created; the directory is made
    only after the input has been read, the geometry span found and the
    system's size checked (D4). `keywords` (D7) replaces every `!` line of
    the source with the one line, prefixed `! ` when it does not start with
    one, so the copy does not inherit a run type the person did not ask for;
    None keeps the source's own `!` lines."""
    directory = Path(directory)
    if keywords is not None:
        keywords = keywords.strip()
        if not keywords:
            raise DraftError("the keywords line is empty")
    if directory.exists():
        raise DraftError(f"{directory} exists: a draft never goes into an existing directory")
    if not directory.parent.is_dir():
        raise DraftError(f"{directory.parent} does not exist: a draft directory is made in an existing one")

    try:
        text = job.inp_path.read_text(errors="replace")
    except OSError:
        raise DraftError(f"no readable input: {job.inp_path}") from None

    written_text = text if keywords is None else _with_keywords(text, keywords)
    m = _COORDS_RE.search(written_text)
    if m is None:
        if job.input is not None and job.input.coords_kind == "%coords":
            raise DraftError("the input's geometry is `%coords`: a draft replaces only "
                             "`* xyz` and `* xyzfile`")
        raise DraftError("the input has no `*` geometry line to replace")
    kind = m.group(1).lower()
    if kind not in ("xyz", "xyzfile"):
        raise DraftError(f"the input's geometry is `* {kind}`: a draft replaces only "
                         "`* xyz` and `* xyzfile`")

    n = job.system_atoms()
    if n is not None and len(atoms) < n:
        raise DraftError(f"the geometry has {len(atoms)} atoms but the system has {n}: "
                         "a draft needs the whole system's geometry")

    # The whole `*` line (not only the matched part), and for `* xyz` together
    # with the atom block up to and including its closing `*` line.
    star = written_text.index("*", m.start())
    start = written_text.rfind("\n", 0, star) + 1
    line_end = written_text.find("\n", star)
    end = len(written_text) if line_end < 0 else line_end + 1
    if kind == "xyz":
        end = _closing_star_end(written_text, end)

    warnings = []
    named: set[str] = set()
    for quoted in _QUOTED_RE.finditer(text):
        name = quoted.group(1)
        if name in named:
            continue
        named.add(name)
        if Path(name).is_absolute() or not (job.state.path / name).is_file():
            continue
        warnings.append(f"the input names {name}, which is beside the source input "
                        "and not in the draft")

    # D7: a block the written `!` line no longer runs is kept, but said aloud.
    written_keywords = keywords if keywords is not None else keyword_line(text)
    if _NEB_RE.search(text) and not _asks_for(written_keywords, "NEB"):
        warnings.append("the input keeps a %neb block, but its keywords run no NEB")
    if _IRC_RE.search(text) and not _asks_for(written_keywords, "IRC"):
        warnings.append("the input keeps a %irc block, but its keywords run no IRC")

    stem = job.inp_path.stem
    content = (f"# orcamon draft: {note}\n" + written_text[:start]
               + f"* xyzfile {m.group(2)} {m.group(3)} {stem}.xyz\n" + written_text[end:])
    directory.mkdir()
    geometry = directory / f"{stem}.xyz"
    geometry.write_text(xyz_text(atoms, note))
    input_path = directory / f"{stem}.inp"
    input_path.write_text(content)
    return Draft(directory, input_path, geometry, warnings)


def check_draft(draft: Draft, root) -> tuple[Job, InputCheck]:
    """The draft as a loaded job and what `check` finds in it: the same check
    a job in the tree gets, so a draft is shown with its findings before
    anyone runs it (D4)."""
    job = Job(draft.directory, draft.input.stem, Path(root))
    job.refresh(Liveness(None, "mtime"))
    return job, check_input(job)


def default_draft_dir(job_dir, root) -> Path:
    """The first free `<job_dir>_edit<N>` beside the job (D10), or
    `<root>/edit<N>` when the job is the root itself."""
    job_dir, root = Path(job_dir), Path(root)
    if job_dir.resolve() == root.resolve():
        base = root / "edit"
    else:
        base = job_dir.parent / f"{job_dir.name}_edit"
    n = 1
    while True:
        candidate = Path(f"{base}{n}")
        if not candidate.exists():
            return candidate
        n += 1
