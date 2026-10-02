"""A draft: a NEW job directory made from an edited geometry (D4).

`write_draft` copies nothing. It takes the source input's text, adds
`# orcamon draft: <note>` as a new first line and replaces the `*` geometry
with a `* xyzfile` line naming the XYZ written beside it. Only `* xyz` and
`* xyzfile` inputs are drafted, and only with the whole system's geometry;
anything else is refused before a directory exists. A quoted file beside the
source input (a `%moinp` guess, a Hessian) is not copied, only reported as a
warning: a draft never guesses at what else a job needs.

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


def write_draft(job: Job, atoms: list, directory, note: str) -> Draft:
    """Make the draft job `directory` from `job` with the geometry `atoms`.

    Every refusal comes before anything is created; the directory is made
    only after the input has been read, the geometry span found and the
    system's size checked (D4)."""
    directory = Path(directory)
    if directory.exists():
        raise DraftError(f"{directory} exists: a draft never goes into an existing directory")
    if not directory.parent.is_dir():
        raise DraftError(f"{directory.parent} does not exist: a draft directory is made in an existing one")

    try:
        text = job.inp_path.read_text(errors="replace")
    except OSError:
        raise DraftError(f"no readable input: {job.inp_path}") from None

    m = _COORDS_RE.search(text)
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
    star = text.index("*", m.start())
    start = text.rfind("\n", 0, star) + 1
    line_end = text.find("\n", star)
    end = len(text) if line_end < 0 else line_end + 1
    if kind == "xyz":
        end = _closing_star_end(text, end)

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

    stem = job.inp_path.stem
    content = (f"# orcamon draft: {note}\n" + text[:start]
               + f"* xyzfile {m.group(2)} {m.group(3)} {stem}.xyz\n" + text[end:])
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
