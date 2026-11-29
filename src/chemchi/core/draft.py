"""A draft: a NEW job directory made from an edited geometry.

`write_draft` writes a fresh directory from a source input and geometry;
`write_replace` keeps backups and writes over the source job.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import commandjob, legacy, steer
from .cresttoml import FLAGS_PREFIX, MTD_RUNTYPES, ORCA_TEMPLATE
from .inputcheck import InputCheck, check_input
from .job import Job
from .liveness import Liveness
from .orca_input import COORDS_RE, PAL_RE, QMATOMS_RE, initial_hessian
from .selection import format_ranges

# The names an input quote: `%moinp "guess.gbw"`, a Hessian, an XTB parameter
# file. Only the ones beside the source input are worth reporting.
_QUOTED_RE = re.compile(r'"([^"\n]+)"')

# The lines an `inhess Read` seed writes: anchored at the line start, so
# `Recalc_Hess` does not match `Calc_Hess`.
_INHESS_LINES_RE = re.compile(r"^[ \t]*(?:inhess|InHessName|Calc_Hess)\b.*\n?",
                              re.IGNORECASE | re.MULTILINE)
_GEOM_LINE_RE = re.compile(r"^[ \t]*%geom\b.*$", re.IGNORECASE | re.MULTILINE)

# A `%geom` Scan block: the `Scan` line through its `end`; the `%geom Scan`
# opener ORCA's manual writes, through its `end`; and the two
# optimisation-only Hessian lines a relaxed scan must not keep.
_SCAN_BLOCK_RE = re.compile(r"^[ \t]*Scan\b.*?^[ \t]*end\b[^\n]*\n",
                            re.IGNORECASE | re.MULTILINE | re.DOTALL)
_GEOM_SCAN_OPENER_RE = re.compile(r"^([ \t]*%geom)[ \t]+Scan\b[^\n]*\n.*?^[ \t]*end\b[^\n]*\n",
                                  re.IGNORECASE | re.MULTILINE | re.DOTALL)
_OPT_HESS_RE = re.compile(r"^[ \t]*(?:Calc_Hess|Recalc_Hess)\b[^\n]*\n?",
                          re.IGNORECASE | re.MULTILINE)

# A `%geom` Constraints group: the own-line `Constraints ... end`, one-line or
# multi-line, and the `%geom Constraints ... end` opener ORCA also
# reads, one-line or multi-line (of). A one-line group's match
# stops at its own `end`; what follows on the line (the `%geom` block's
# `end`, say) is kept as a line of its own.
_CONSTRAINTS_ONE_LINE_RE = re.compile(
    r"^[ \t]*Constraints\b[^\n]*?\bend\b([^\n]*)\n", re.IGNORECASE | re.MULTILINE)
_CONSTRAINTS_BLOCK_RE = re.compile(
    r"^[ \t]*Constraints\b[^\n]*\n.*?^[ \t]*end\b[^\n]*\n",
    re.IGNORECASE | re.MULTILINE | re.DOTALL)
_GEOM_CONSTRAINTS_OPENER_ONE_LINE_RE = re.compile(
    r"^([ \t]*%geom)[ \t]+Constraints\b[^\n]*?\bend\b([^\n]*)\n",
    re.IGNORECASE | re.MULTILINE)
_GEOM_CONSTRAINTS_OPENER_RE = re.compile(
    r"^([ \t]*%geom)[ \t]+Constraints\b[^\n]*\n.*?^[ \t]*end\b[^\n]*\n",
    re.IGNORECASE | re.MULTILINE | re.DOTALL)


def _rest_of_line(rest: str) -> str:
    """What followed a one-line group on its line, as a line of its own."""
    return f"{rest.strip()}\n" if rest.strip() else ""

# The leading line chemchi itself writes when it makes a draft or a new job --
# `# chemchi draft:`, `# chemchi new:`, `# chemchi replace:` -- which is all a
# draft keeps of its source's header.
_PROVENANCE_RE = re.compile(rf"^#\s*{legacy.ANY_NAME}\b", re.IGNORECASE)

# A block a draft can leave behind while its keywords no longer run it.
_NEB_RE = re.compile(r"^\s*%neb\b", re.IGNORECASE | re.MULTILINE)
_IRC_RE = re.compile(r"^\s*%irc\b", re.IGNORECASE | re.MULTILINE)

# The name an NEB-TS TS guess is written under beside the draft, which the
# `%neb` block's `TS` line names.
TS_GUESS_NAME = "tsguess.xyz"

# A `%block ... end` block, removed whole whatever it nests. The opener
# is the `%name` line; a one-line `%name ... end` ends with that line unless a
# lone `end` follows it, when that `end` closed a list. A
# multi-line block runs to its own `end` -- the last `end` before the next
# line that opens a block, a `!` line or the `*` geometry line -- so a
# `%geom` that nests `Scan ... end` keeps its `MaxIter` and closes on its own
# `end`, not the nested one.
_BLOCK_BODY_STOP_RE = re.compile(r"^[ \t]*(?:%[A-Za-z_]|!|\*)")
_END_LINE_RE = re.compile(r"^[ \t]*end\b", re.IGNORECASE)


def _block_opener_re(name: str):
    return re.compile(rf"^[ \t]*%{name}\b[^\n]*", re.IGNORECASE | re.MULTILINE)


def _block_span(text: str, opener: re.Match | None) -> tuple[int, int] | None:
    """The span of the block `opener` opens: its own line through its `end`
    line, or None when no `end` closes it before the block's body ends."""
    if opener is None:
        return None
    start = text.rfind("\n", 0, opener.start()) + 1
    line_end = text.find("\n", opener.end())
    line_end = len(text) if line_end < 0 else line_end + 1
    one_line = re.search(r"\bend\b", opener.group(0), re.IGNORECASE)
    end = None
    pos = line_end
    while pos < len(text):
        nxt = text.find("\n", pos)
        nxt = len(text) if nxt < 0 else nxt + 1
        line = text[pos:nxt]
        if _BLOCK_BODY_STOP_RE.match(line):
            break
        if _END_LINE_RE.match(line):
            end = nxt
        pos = nxt
    if end is None:
        # A `%name ... end` line with no lone `end` after it is the whole
        # block; one with a lone `end` after it closed a list inside the
        # block (`%geom Constraints {..} end`), which runs to its own `end`.
        return (start, line_end) if one_line else None
    return start, end


def _remove_block(text: str, name: str) -> str:
    """`text` without its `%name` block, whole; unchanged when it has
    none or the input never closes it."""
    opener = _block_opener_re(name)
    span = _block_span(text, opener.search(text))
    while span is not None:
        text = text[:span[0]] + text[span[1]:]
        span = _block_span(text, opener.search(text))
    return text


class DraftError(ValueError):
    """A draft that cannot be made: the target, the input or the geometry."""


@dataclass
class Draft:
    directory: Path
    input: Path
    geometry: Path
    warnings: list


@dataclass
class Dock:
    """A docking job's draft: the draft's own files and the guest ensemble
    written beside them."""
    directory: Path
    input: Path
    geometry: Path
    guest_file: Path
    warnings: list


@dataclass
class Replace:
    """An in-place replace: the seed files that were written and the
    `.bak` files that hold what they were before."""
    input: Path
    geometry: Path | None
    backups: list[Path]
    warnings: list[str]


def xyz_text(atoms: list, comment: str) -> str:
    """One XYZ frame: the count, the comment line, then one atom line each in
    the format `chemchi edit` writes its `-o` files in."""
    lines = [str(len(atoms)), comment]
    lines += [f"{el:<2} {x:15.8f} {y:15.8f} {z:15.8f}" for el, x, y, z in atoms]
    return "\n".join(lines) + "\n"


def keyword_line(text: str) -> str:
    """The source input's `!` lines as the one keywords line a draft gets:
    each line's text after `!`, a `#` comment cut, the tokens joined by
    one space. Empty when the input has no `!` line."""
    tokens = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("!"):
            tokens += stripped[1:].split("#", 1)[0].split()
    return "! " + " ".join(tokens) if tokens else ""


def _with_keywords(text: str, keywords: str) -> str:
    """`text` with every `!` line replaced by one `keywords` line,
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


def _before_geometry(text: str, block: str) -> str:
    """`text` with `block` (a string ending in a newline) inserted on its own
    lines just before its `*` geometry line; `text` unchanged when it has
    none, so the caller raises its own no-geometry error on the final text."""
    m = COORDS_RE.search(text)
    if m is None:
        return text
    line_start = text.rfind("\n", 0, m.start()) + 1
    return text[:line_start] + block + text[line_start:]


def with_inhess(text: str, hess: str) -> str:
    """`text` with its initial Hessian switched to `inhess Read` of `hess`:
    every `inhess`, `InHessName` and `Calc_Hess` line is removed, and
    the two lines go into the input's `%geom` block, which is made just before
    the `*` geometry line when there is none. `Recalc_Hess` and every other
    line stay. A one-line `%geom ... end` is refused rather than guessed at."""
    text = _INHESS_LINES_RE.sub("", text)
    lines = f'  inhess Read\n  InHessName "{hess}"\n'
    m = _GEOM_LINE_RE.search(text)
    if m is not None:
        if re.search(r"\bend\b", m.group(0), re.IGNORECASE):
            raise DraftError("the input's %geom block is on one line: write inhess Read by hand")
        line_end = text.find("\n", m.end())
        if line_end < 0:
            return f"{text}\n{lines}"
        return text[:line_end + 1] + lines + text[line_end + 1:]
    # Let the caller raise its own `%coords`/no-geometry error on the final
    # text; this only writes the Hessian lines.
    return _before_geometry(text, "%geom\n" + lines + "end\n")


@dataclass(frozen=True)
class Resources:
    """What a draft's `--cores`, `--maxcore` and `--stability` set: the
    process count, the memory per process in MB, and whether the SCF runs
    ORCA's wavefunction stability analysis, restarting UHF/UKS on an
    instability. None and False leave the input's own settings alone."""
    cores: int | None = None
    maxcore: int | None = None
    stability: bool = False

    def lines(self) -> list[str]:
        """The text line naming what was set, or none when nothing was."""
        said = []
        if self.cores is not None:
            said.append(f"{self.cores} cores")
        if self.maxcore is not None:
            said.append(f"{self.maxcore} MB/core")
        if self.stability:
            said.append("SCF stability analysis (UHF restart if unstable)")
        return [f"resources  {', '.join(said)}"] if said else []

    def document(self) -> dict:
        return {"cores": self.cores, "maxcore_mb": self.maxcore,
                "stability": self.stability}


_MAXCORE_LINE_RE = re.compile(r"^[ \t]*%maxcore\b[^\n]*\n?", re.IGNORECASE | re.MULTILINE)
_STAB_LINE_RE = re.compile(r"^[ \t]*(?:STABPerform|STABRestartUHFifUnstable)\b[^\n]*\n?",
                           re.IGNORECASE | re.MULTILINE)
_SCF_LINE_RE = re.compile(r"^[ \t]*%scf\b.*$", re.IGNORECASE | re.MULTILINE)
_STAB_LINES = "  STABPerform true\n  STABRestartUHFifUnstable true\n"


def _without_pal_keywords(text: str) -> str:
    """`text` with every `PALn` keyword taken off its `!` lines; a `!` line
    left with no keyword goes."""
    lines = []
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        tokens = stripped[1:].split() if stripped.startswith("!") else []
        if any(PAL_RE.match(token) for token in tokens):
            kept = [token for token in tokens if not PAL_RE.match(token)]
            if not kept:
                continue
            line = "! " + " ".join(kept) + "\n"
        lines.append(line)
    return "".join(lines)


def with_resources(text: str, resources: Resources) -> str:
    """`text` with the cores, memory and stability check `resources` asks
    for. Cores replace every `PALn` keyword and `%pal` block with one
    `%pal nprocs N end`, which takes any count; memory replaces every
    `%maxcore` line; the stability check sets `STABPerform` and
    `STABRestartUHFifUnstable` true in the input's `%scf` block, made when
    there is none. New lines go just before the `*` geometry line. A one-line
    `%scf ... end` is refused rather than guessed at."""
    block = ""
    if resources.cores is not None:
        text = _remove_block(_without_pal_keywords(text), "pal")
        block += f"%pal nprocs {resources.cores} end\n"
    if resources.maxcore is not None:
        text = _MAXCORE_LINE_RE.sub("", text)
        block += f"%maxcore {resources.maxcore}\n"
    if resources.stability:
        text = _STAB_LINE_RE.sub("", text)
        m = _SCF_LINE_RE.search(text)
        if m is None:
            block += "%scf\n" + _STAB_LINES + "end\n"
        elif re.search(r"\bend\b", m.group(0), re.IGNORECASE):
            raise DraftError("the input's %scf block is on one line: write the stability "
                             "lines by hand")
        else:
            line_end = text.find("\n", m.end())
            text = (f"{text}\n{_STAB_LINES}" if line_end < 0
                    else text[:line_end + 1] + _STAB_LINES + text[line_end + 1:])
    return _before_geometry(text, block) if block else text


def _scan_number(value: float) -> str:
    """A scan value as ORCA's inputs write it: at most four decimals, no
    trailing zeros (`3.047`, `1.45`, `62`)."""
    return f"{value:.4f}".rstrip("0").rstrip(".")


def opt_hessian_lines(text: str) -> list[str]:
    """The `Calc_Hess`/`Recalc_Hess` lines `with_scan` removes, stripped, in
    file order -- what `derive` says it removed."""
    return [m.group(0).strip() for m in _OPT_HESS_RE.finditer(text)]


def with_scan(text: str, letter: str, atoms: list[int],  # noqa: PLR0913
              start: float, end: float, steps: int) -> str:
    """`text` with a `%geom` Scan block: any existing Scan block is
    replaced -- an own-line `Scan ... end` or a `%geom Scan ... end` opener --
    `Calc_Hess` and `Recalc_Hess` go (a relaxed scan is driven by the model
    Hessian), and the block is written inside the input's `%geom`, made just
    before the `*` geometry line when there is none. A one-line
    `%geom ... end` is refused rather than guessed at."""
    text = _GEOM_SCAN_OPENER_RE.sub(lambda m: m.group(1) + "\n", text)
    text = _SCAN_BLOCK_RE.sub("", text)
    text = _OPT_HESS_RE.sub("", text)
    block = (f"  Scan\n"
             f"    {letter} {' '.join(str(i) for i in atoms)}"
             f" = {_scan_number(start)}, {_scan_number(end)}, {steps}\n"
             f"  end\n")
    m = _GEOM_LINE_RE.search(text)
    if m is not None:
        if re.search(r"\bend\b", m.group(0), re.IGNORECASE):
            raise DraftError("the input's %geom block is on one line: "
                             "derive cannot place a Scan in it")
        line_end = text.find("\n", m.end())
        if line_end < 0:
            return f"{text}\n{block}"
        return text[:line_end + 1] + block + text[line_end + 1:]
    return _before_geometry(text, f"%geom\n{block}end\n")


def with_constraints(text: str, constraints: list) -> str:
    """`text` with its `%geom` Constraints group replaced by `constraints` --
    `(i, j, value)` triples, the distance in angstrom. Any group the source
    carried is replaced, not added to, whether it opened as an own-line
    `Constraints ... end` or as `%geom Constraints ... end`; the rest of the
    `%geom` block stays, and one is made just before the `*` geometry line
    when there is none. A one-line `%geom ... end` is refused rather than
    guessed at."""
    text = _GEOM_CONSTRAINTS_OPENER_ONE_LINE_RE.sub(
        lambda m: m.group(1) + "\n" + _rest_of_line(m.group(2)), text)
    text = _GEOM_CONSTRAINTS_OPENER_RE.sub(lambda m: m.group(1) + "\n", text)
    text = _CONSTRAINTS_ONE_LINE_RE.sub(lambda m: _rest_of_line(m.group(1)), text)
    text = _CONSTRAINTS_BLOCK_RE.sub("", text)
    block = ("  Constraints\n"
             + "".join(f"    {{ B {first} {second} {value:.3f} C }}\n"
                       for first, second, value in constraints)
             + "  end\n")
    m = _GEOM_LINE_RE.search(text)
    if m is not None:
        if re.search(r"\bend\b", m.group(0), re.IGNORECASE):
            raise DraftError("the input's %geom block is on one line: "
                             "derive cannot place Constraints in it")
        line_end = text.find("\n", m.end())
        if line_end < 0:
            return f"{text}\n{block}"
        return text[:line_end + 1] + block + text[line_end + 1:]
    return _before_geometry(text, f"%geom\n{block}end\n")


def with_irc(text: str, hess: str, steps: int, step_size: float,
             tolerances: dict[str, float] | None = None) -> str:
    """`text` with an `%irc` block: `MaxIter steps`, `Direction Both`,
    an `InitHess Read` of `hess`, the initial displacement
    `DE_Init_Displ step_size`, and one line per `tolerances` entry (ORCA's
    `%irc` key and its value, `TolMaxG 1e-4`). The optimizer's own
    `Calc_Hess`/`Recalc_Hess` and `inhess`/`InHessName` lines go -- the IRC
    reads its Hessian itself -- and so does the `%geom` block's `MaxIter`,
    which caps the optimizer's cycles, not the IRC's. An existing `%irc` block
    is replaced, and the block is written just before the `*` geometry line."""
    text = _OPT_HESS_RE.sub("", text)
    text = _INHESS_LINES_RE.sub("", text)
    text = _without_geom_max_iter(text)
    text = _remove_block(text, "irc")
    text = _remove_empty_geom(text)
    settings = "".join(f"  {key} {exponent_text(value)}\n"
                       for key, value in (tolerances or {}).items())
    block = (f"%irc\n"
             f"  MaxIter {steps}\n"
             f"  Direction Both\n"
             f"  InitHess Read\n"
             f'  Hess_Filename "{hess}"\n'
             f"  DE_Init_Displ {step_size:g}\n"
             f"{settings}"
             f"end\n")
    return _before_geometry(text, block)


def exponent_text(value: float) -> str:
    """`value` in the short exponent form a threshold is written in:
    `1e-4`, `3e-5`, `2.5e-3`."""
    mantissa, exponent = f"{value:.6e}".split("e")
    mantissa = mantissa.rstrip("0").rstrip(".")
    return f"{mantissa}e{int(exponent)}"


def _without_geom_max_iter(text: str) -> str:
    """`text` with the `MaxIter` setting of its `%geom` block removed: an
    own line goes whole, and on a one-line `%geom ... end` the setting alone.
    Another block's `MaxIter` (`%scf`) stays."""
    span = _block_span(text, _block_opener_re("geom").search(text))
    if span is None:
        return text
    body = text[span[0]:span[1]]
    body = re.sub(r"^[ \t]*MaxIter\b[^\n]*\n?", "", body,
                  flags=re.IGNORECASE | re.MULTILINE)
    body = re.sub(r"[ \t]+MaxIter[ \t]+\S+", "", body, flags=re.IGNORECASE)
    return text[:span[0]] + body + text[span[1]:]


def with_neb_end(text: str, end_file: str, images: int | None = None,
                 guess_file: str | None = None) -> str:
    """`text` with a `%neb` block naming `end_file` as its `NEB_End_XYZFile`:
    an existing `%neb` block is replaced, and the new one is written just
    before the `*` geometry line. `images` writes `NImages N`, and
    `guess_file` the `TS "guess_file"` line; None leaves each out."""
    text = _remove_block(text, "neb")
    settings = [f'  NEB_End_XYZFile "{end_file}"']
    if images is not None:
        settings.append(f"  NImages {images}")
    if guess_file is not None:
        settings.append(f'  TS "{guess_file}"')
    block = "%neb\n" + "\n".join(settings) + "\nend\n"
    return _before_geometry(text, block)


def with_single_point(text: str) -> str:
    """`text` with the run-type blocks removed: the `%geom`, `%irc` and
    `%neb` blocks a run type reads, so what is left is a single point on the
    input's geometry. The multilayer layer (`%qmmm`), the charge and the
    multiplicity are the input's own and stay. A block goes whole, whatever
    it nests."""
    for name in ("geom", "irc", "neb"):
        text = _remove_block(text, name)
    return text


def _remove_empty_geom(text: str) -> str:
    """`text` without a `%geom` block that has no line of its own: a
    rewrite that just took the block's Scan out leaves the opener and its
    `end` with nothing between, and those go too."""
    m = _GEOM_LINE_RE.search(text)
    if m is None:
        return text
    start = text.rfind("\n", 0, m.start()) + 1
    line_end = text.find("\n", m.end())
    line_end = len(text) if line_end < 0 else line_end + 1
    if re.search(r"\bend\b", m.group(0), re.IGNORECASE):
        inner = re.sub(r"^[ \t]*%geom\b", "", m.group(0), flags=re.IGNORECASE)
        inner = re.sub(r"\bend\b.*", "", inner, flags=re.IGNORECASE | re.DOTALL)
        return text if inner.strip() else text[:start] + text[line_end:]
    pos = line_end
    while pos < len(text):
        nxt = text.find("\n", pos)
        nxt = len(text) if nxt < 0 else nxt + 1
        line = text[pos:nxt]
        if line.strip():
            return text[:start] + text[nxt:] if _END_LINE_RE.match(line) else text
        pos = nxt
    return text


def _drop_scan(text: str) -> tuple[str, bool]:
    """`text` without the source's Scan block, and whether one was there.
    A draft scans only when a `--scan-*` asks: the own-line
    `Scan ... end` form and the `%geom Scan ... end` opener form both go, and
    a `%geom` left with no other line goes with them."""
    dropped = False
    m = _GEOM_SCAN_OPENER_RE.search(text)
    if m is not None:
        # The `%geom Scan ... end` opener is the whole `%geom` block; only
        # the opener line is left for `_remove_empty_geom` to take away.
        text = text[:m.start()] + m.group(1) + "\n" + text[m.end():]
        dropped = True
    m = _SCAN_BLOCK_RE.search(text)
    if m is not None:
        text = text[:m.start()] + text[m.end():]
        dropped = True
    return _remove_empty_geom(text), dropped


def _drop_docker(text: str) -> tuple[str, bool, list[str]]:
    """`text` without the source's `%DOCKER` block, whether there was one, and
    the files the block quoted. A draft of a geometry from the job's
    DOCKER result does not dock again: the block goes whole, and the guest
    file it named is not reported as missing, since the written input no
    longer names it."""
    return _drop_block(text, "docker")


def _drop_block(text: str, name: str) -> tuple[str, bool, list[str]]:
    """`text` without its `%name` block, whole, whether there was one, and the
    files the block quoted, which the written input no longer names."""
    names: list[str] = []
    dropped = False
    while True:
        span = _block_span(text, _block_opener_re(name).search(text))
        if span is None:
            return text, dropped, names
        names += [m.group(1) for m in _QUOTED_RE.finditer(text[span[0]:span[1]])]
        text = text[:span[0]] + text[span[1]:]
        dropped = True


def with_qm_atoms(text: str, atoms: set | frozenset | list) -> str:
    """`text` with the atoms of its first uncommented `QMAtoms { }` list
    replaced by `atoms`, written back as ORCA ranges.

    A commented-out list is not the input's list and is skipped. An input
    without one is refused -- take a multilayer job's input with
    `derive --like JOB` -- and an empty `atoms` would leave the QM region
    empty. Everything else, including the `QMAtoms` spelling, whitespace and
    `end`, is kept."""
    for m in QMATOMS_RE.finditer(text):
        line_start = text.rfind("\n", 0, m.start()) + 1
        if "#" not in text[line_start:m.start()]:
            break
    else:
        raise DraftError("the input has no QMAtoms { } list to change: "
                         "take a multilayer job's input with derive --like JOB")
    if not atoms:
        raise DraftError("the QM region would be empty")
    return text[:m.start(1)] + format_ranges(atoms) + text[m.end(1):]


def _header_lines(text: str) -> int:
    """How many lines from the top are the input's header: every line, from
    the top, that is blank or whose `lstrip()` starts with `#`, up to the
    first line that is neither."""
    lines = text.splitlines(keepends=True)
    i = 0
    while i < len(lines) and (not lines[i].strip() or lines[i].lstrip().startswith("#")):
        i += 1
    return i


def _without_header(text: str) -> str:
    """`text` without its leading lines. What is left is the input
    without the comments that describe the source's job."""
    lines = text.splitlines(keepends=True)
    return "".join(lines[_header_lines(text):])


def _with_provenance(text: str) -> str:
    """`text` with its header reduced to its Provenance lines: the
    leading lines chemchi itself wrote when a draft or a new job was made, in
    order. Every other leading comment line of the source -- its Note -- is
    dropped, so four generations down a draft is not still told what a
    grandparent's job was for; a draft's lineage has to survive a deleted
    parent, so the Provenance lines stay."""
    lines = text.splitlines(keepends=True)
    i = _header_lines(text)
    kept = [legacy.modernise(line) for line in lines[:i]
            if _PROVENANCE_RE.match(line.lstrip())]
    return "".join(kept) + "".join(lines[i:])


def _with_note(text: str, own_note: str | None) -> str:
    """`text` with the new job's own Note written as leading comment lines,
    after its Provenance lines and before its first setting: one comment
    line per line of TEXT. None writes nothing."""
    if own_note is None:
        return text
    lines = text.splitlines(keepends=True)
    i = 0
    while i < len(lines) and _PROVENANCE_RE.match(lines[i].lstrip()):
        i += 1
    block = "".join(f"# {line}".rstrip() + "\n" for line in own_note.splitlines())
    return "".join(lines[:i]) + block + "".join(lines[i:])


def asks_for(line: str, keyword: str) -> bool:
    """Whether a keywords line asks for `keyword`: any token of it,
    ignoring the `!` itself, has the keyword as one of its hyphen-separated
    parts. `NEB`, `NEB-TS`, `ZOOM-NEB-TS` and `FAST-NEB-TS` all ask for NEB;
    a token that merely starts with the letters (`NEBULIZE`) does not."""
    return any(keyword.upper() in part.lstrip("!").upper().split("-")
               for part in line.split())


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


def _geometry_span(text: str, m: re.Match) -> tuple[int, int]:
    """The whole `*` line of the match (not only the matched part), and for
    `* xyz` together with the atom block up to and including its closing `*`
    line."""
    star = text.index("*", m.start())
    start = text.rfind("\n", 0, star) + 1
    line_end = text.find("\n", star)
    end = len(text) if line_end < 0 else line_end + 1
    if m.group(1).lower() == "xyz":
        end = _closing_star_end(text, end)
    return start, end


def _keyword_warnings(text: str, written_keywords: str) -> list[str]:
    """A `%neb`/`%irc` block the written `!` line no longer runs is kept,
    but said aloud, by `write_replace`: a replace edits the job's own input,
    whose files are beside it. `write_draft` drops such a block instead."""
    warnings = []
    if _NEB_RE.search(text) and not asks_for(written_keywords, "NEB"):
        warnings.append("the input keeps a %neb block, but its keywords run no NEB")
    if _IRC_RE.search(text) and not asks_for(written_keywords, "IRC"):
        warnings.append("the input keeps a %irc block, but its keywords run no IRC")
    return warnings


def _replaced_hessian(text: str, inhess: Path | None) -> str | None:
    """The source's `InHessName` file a new `inhess` line replaces, or
    None: a Hessian the written input no longer reads is not warned about."""
    if inhess is None:
        return None
    source_hess = initial_hessian(text)
    if source_hess is not None and source_hess.get("kind") == "inhess":
        return source_hess.get("file")
    return None


def _copy_backup(path: Path, bak: Path) -> None:
    """Copy `path` to `bak`; a failed copy is a `DraftError` raised before any
    seed file is overwritten."""
    try:
        shutil.copyfile(path, bak)
    except OSError as exc:
        raise DraftError(f"cannot back up {path.name}: {exc}") from None


def write_draft(job: Job, atoms: list, directory: Path, note: str,  # noqa: C901, PLR0912, PLR0913, PLR0915
                keywords: str | None = None, inhess: Path | None = None,
                qm_atoms: set | frozenset | None = None,
                whole_system: bool = True,
                charge: int | None = None, mult: int | None = None,
                docker: tuple | None = None,
                keep_header: bool = True,
                scan: dict | tuple | None = None,
                irc: tuple[Path, int, float, dict[str, float]] | None = None,
                single_point: bool = False, neb: tuple | None = None,
                constraints: list | None = None,
                source_text: str | None = None, own_note: str | None = None,
                resources: Resources | None = None) -> Draft:
    """Make the draft job `directory` from `job` with the geometry `atoms`.

    Every refusal comes before anything is created; the directory is made
    only after the input has been read, the geometry span found and the
    system's size checked. `keywords` replaces every `!` line of
    the source with the one line, prefixed `! ` when it does not start with
    one, so the copy does not inherit a run type the person did not ask for;
    None keeps the source's own `!` lines. `inhess` writes the seed's
    `inhess Read` line and a path relative to the draft input's directory;
    None leaves the source's Hessian lines alone. `qm_atoms` replaces
    the atoms of the input's first uncommented `QMAtoms { }` list; None
    leaves the list alone. `whole_system=False` skips the size check: a
    build's product replaces atoms and is the whole system of the new job
    even when it is smaller than the source's. `charge` writes
    this charge on the `* xyzfile` line instead of the source's -- a build's
    product can have another charge; None keeps the source's, and `mult` does
    the same for the multiplicity. `docker`, a `(charge, mult, assumed)`
    tuple, is what `derive` passes for a geometry from the source's DOCKER
    result: the source's `%DOCKER` block is dropped and said aloud, the files
    it quoted are not warned about, the `*` line gets this charge and
    multiplicity, and `assumed` warns that the multiplicity was assumed
    because the output printed no `Final charge and multiplicity` line; None
    leaves the block and the line alone.
    `own_note` is the new job's own Note -- `--note TEXT` -- written one
    comment line per line of TEXT after the header's Provenance lines and
    before the first setting; None writes none. `keep_header=False` drops
    the input's leading comments and blank lines: they describe the source's
    job, not the new one; with True the header keeps only its Provenance
    lines, so the source's Note goes and its lineage stays. `scan`, a
    `(letter, atoms, start, end, n)` tuple, writes a `%geom` Scan block and
    removes `Calc_Hess`/`Recalc_Hess`; None leaves `%geom` alone. `irc`, a
    `(hess_path, steps, step_size, tolerances)` tuple, writes an `%irc` block
    that reads `hess_path`'s Hessian (`with_irc`); None leaves the input's `%irc` alone when the
    written `!` line runs IRC, and drops it, said aloud, when it does not. `neb`,
    an `(end_atoms, end_name, end_comment, images, guess_atoms)` tuple, writes
    the path's end geometry as `end_name` beside the draft's own XYZ and a
    `%neb` block naming it as `NEB_End_XYZFile`, with `NImages` when `images`
    is given and `TS "tsguess.xyz"` when `guess_atoms` is, which is written
    beside the draft as `tsguess.xyz`; an existing `%neb` block is replaced.
    None leaves the input's `%neb` alone when the written `!` line runs
    NEB, and drops it, said aloud, when it does not. `single_point`
    drops the `%geom`, `%irc` and `%neb` blocks, leaving a single point on the
    input's geometry; the layer, charge and multiplicity stay. `constraints`,
    a list of `(i, j, value)` triples, writes a `%geom` Constraints group with
    a distance target for each, replacing any group the source carried; None
    leaves the input's `%geom` alone. `source_text` is
    the text to build from instead of reading `job`'s own input -- what `derive`
    passes for a CREST or xtb source, which has no ORCA input to copy; None
    reads the job's, as every other caller does. `resources` sets the cores,
    memory and stability check (`with_resources`); None leaves the input's
    own."""
    directory = Path(directory)
    if keywords is not None:
        keywords = keywords.strip()
        if not keywords:
            raise DraftError("the keywords line is empty")
    if own_note is not None and not own_note.strip():
        raise DraftError("the note is empty")
    if directory.exists():
        raise DraftError(f"{directory} exists: a draft never goes into an existing directory")
    if not directory.parent.is_dir():
        raise DraftError(f"{directory.parent} does not exist: a draft directory is made in an existing one")

    if source_text is None:
        try:
            text = job.inp_path.read_text(errors="replace")
        except OSError:
            raise DraftError(f"no readable input: {job.inp_path}") from None
    else:
        text = source_text
    # A kept header keeps only its Provenance lines -- the source's Note
    # describes the source's job, not the new one -- and the new job's own
    # Note is what `--note` gives.
    text = _with_provenance(text) if keep_header else _without_header(text)
    text = _with_note(text, own_note)

    written_text = text if keywords is None else _with_keywords(text, keywords)
    if single_point:
        written_text = with_single_point(written_text)
    if resources is not None:
        written_text = with_resources(written_text, resources)
    dropped_scan = False
    dropped_docker = False
    if inhess is not None:
        written_text = with_inhess(written_text, os.path.relpath(inhess, directory.resolve()))
    if qm_atoms is not None:
        written_text = with_qm_atoms(written_text, qm_atoms)
    if constraints is not None:
        written_text = with_constraints(written_text, constraints)
    if scan is not None:
        written_text = with_scan(written_text, *scan)
    elif not single_point:
        # A draft scans only when a `--scan-*` asks. A `--single-point`
        # draft has already dropped its `%geom` and says so in its own line.
        written_text, dropped_scan = _drop_scan(written_text)
    dropped_names: list[str] = []
    if docker is not None:
        written_text, dropped_docker, dropped_names = _drop_docker(written_text)
    # A `%neb` or `%irc` block the written `!` line does not run goes whole: an
    # IRC from an NEB-TS would otherwise name the NEB's end files, which are
    # not in the draft, and an optimisation from an IRC the IRC's Hessian.
    written_keywords = keywords if keywords is not None else keyword_line(text)
    dropped_runs: list[str] = []
    for block, keyword in (("neb", "NEB"), ("irc", "IRC")):
        if asks_for(written_keywords, keyword):
            continue
        written_text, dropped, names = _drop_block(written_text, block)
        if dropped:
            dropped_runs.append(f"the source's %{block} block was dropped: "
                                f"its keywords run no {keyword}")
            dropped_names += names
    if irc is not None:
        hess, steps, step_size, tolerances = irc
        written_text = with_irc(written_text, os.path.relpath(hess, directory.resolve()),
                                steps, step_size, tolerances)
    if neb is not None:
        written_text = with_neb_end(
            written_text, neb[1], images=neb[3],
            guess_file=None if neb[4] is None else TS_GUESS_NAME)
    m = COORDS_RE.search(written_text)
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
    if whole_system and n is not None and len(atoms) < n:
        raise DraftError(f"the geometry has {len(atoms)} atoms but the system has {n}: "
                         "a draft needs the whole system's geometry")

    start, end = _geometry_span(written_text, m)

    warnings = []
    named: set[str] = set()
    # An `InHessName` the source quoted is not copied -- the written
    # input names the new job's Hessian -- so it is not warned about either.
    replaced_hess = _replaced_hessian(text, inhess)
    for quoted in _QUOTED_RE.finditer(text):
        name = quoted.group(1)
        if name == replaced_hess or name in named or name in dropped_names:
            continue
        named.add(name)
        if Path(name).is_absolute() or not (job.state.path / name).is_file():
            continue
        warnings.append(f"the input names {name}, which is beside the source input "
                        "and not in the draft")

    # A Scan block the draft dropped is said aloud, naming the remedy.
    if dropped_scan:
        warnings.append("the source's Scan block was dropped: pass a --scan-* to scan")

    # A geometry from the job's DOCKER result makes a job that does not dock
    # again: its `%DOCKER` block goes, and the `*` line carries the complex's
    # own charge and multiplicity.
    if dropped_docker:
        warnings.append("the source's %DOCKER block was dropped: a job seeded from "
                        "a docked complex does not dock again")
    if docker is not None and docker[2]:
        warnings.append("the source's DOCKER output printed no Final charge and "
                        "multiplicity line: the charge is the host's plus the guest "
                        "file's for that structure, and the multiplicity is the "
                        "host's and was assumed")

    # A `%neb` or `%irc` block the written `!` line does not run was dropped,
    # and is said aloud.
    warnings += dropped_runs

    stem = job.inp_path.stem
    line_charge = m.group(2) if charge is None else charge
    line_mult = m.group(3) if mult is None else mult
    content = (f"# chemchi draft: {note}\n" + written_text[:start]
               + f"* xyzfile {line_charge} {line_mult} {stem}.xyz\n" + written_text[end:])
    directory.mkdir()
    geometry = directory / f"{stem}.xyz"
    geometry.write_text(xyz_text(atoms, note))
    if neb is not None:
        (directory / neb[1]).write_text(xyz_text(neb[0], neb[2]))
        if neb[4] is not None:
            (directory / TS_GUESS_NAME).write_text(xyz_text(neb[4], f"{note} · TS guess"))
    input_path = directory / f"{stem}.inp"
    input_path.write_text(content)
    return Draft(directory, input_path, geometry, warnings)


def write_new(atoms: list, directory: Path, source: str, keywords: str, charge: int, mult: int,  # noqa: PLR0913
              stem: str = "job", own_note: str | None = None) -> Draft:
    """Write a NEW job from a structure file, with no source job.

    `<stem>.xyz` holds `atoms` and `<stem>.inp` names it, with the one
    keywords line, the charge and the multiplicity given. Every refusal
    comes before anything is created, as in `write_draft`: the directory
    must not exist and its parent must, and an empty keywords line or an
    empty note is refused. `own_note` is the new job's own Note, one
    comment line per line of TEXT, written after its Provenance line; None
    writes none. The files are named `<stem>`, not after a source input."""
    directory = Path(directory)
    keywords = keywords.strip()
    if not keywords:
        raise DraftError("the keywords line is empty")
    if own_note is not None and not own_note.strip():
        raise DraftError("the note is empty")
    if directory.exists():
        raise DraftError(f"{directory} exists: a draft never goes into an existing directory")
    if not directory.parent.is_dir():
        raise DraftError(f"{directory.parent} does not exist: a draft directory is made in an existing one")
    line = keywords if keywords.startswith("!") else f"! {keywords}"
    note = f"chemchi new: {source}"
    header = _with_note(f"# {note}\n", own_note)
    directory.mkdir()
    geometry = directory / f"{stem}.xyz"
    geometry.write_text(xyz_text(atoms, note))
    input_path = directory / f"{stem}.inp"
    input_path.write_text(f"{header}{line}\n* xyzfile {charge} {mult} {stem}.xyz\n")
    return Draft(directory, input_path, geometry, [])


def write_dock(host_atoms: list, host_comment: str, guest_frames: list,  # noqa: PLR0913
               guest_comment: str, keywords: str, charge: int, mult: int,
               host_atom: int | None, guest_atom: int | None, ec_atoms: list,
               provenance: str, note: str,
               directory: Path, own_note: str | None = None,
               topology_check: bool = True) -> "Dock":
    """Write an ORCA-DOCKER job from two jobs' geometries.

    The input names the host's geometry (`* xyzfile C M host.xyz`, with
    `host.xyz` written beside it) and a `%DOCKER` block whose `GUEST
    "guest.xyz"` names the multi-XYZ written from `guest_frames`, one record
    per chosen guest point. With `host_atom` and `guest_atom` given,
    `BIAS {B GUEST_ATOM HOST_ATOM} end` is written, guest atom first, each
    0-based in its own molecule; with neither the block carries no `BIAS`,
    and DOCKER docks unbiased. `keywords` is the whole `!` line
    (`! XTB` or `! GFN-FF`, with `ALPB(NAME)` when asked); the draft carries no
    `%pal` block. `provenance` is the `# chemchi dock:` line naming HOST and
    GUEST, `note` the Note that says what the job is, and `ec_atoms` the pair
    written into that Note as the complex's atom numbers (empty for no bias).
    `own_note` is the person's `--note TEXT`, one comment line per line, as the
    other writers write it. Without `topology_check` the block carries `TOPOCHECK
    FALSE`, so DOCKER keeps a pose whose bonds changed as it optimised.
    Every refusal -- an empty note, a directory that exists, a parent that does
    not -- comes before anything is created."""
    directory = Path(directory)
    keywords = keywords.strip()
    if not keywords:
        raise DraftError("the keywords line is empty")
    if (host_atom is None) != (guest_atom is None):
        raise DraftError("a bias names both a host atom and a guest atom, or neither")
    if own_note is not None and not own_note.strip():
        raise DraftError("the note is empty")
    if directory.exists():
        raise DraftError(f"{directory} exists: a draft never goes into an existing directory")
    if not directory.parent.is_dir():
        raise DraftError(f"{directory.parent} does not exist: a draft directory is made in an existing one")
    header = _with_note(f"# chemchi dock: {provenance}\n", own_note)
    header += f"# {note}\n"
    if len(ec_atoms) >= 2:
        header += f"# EC atoms: {ec_atoms[0]} {ec_atoms[1]}\n"
    line = keywords if keywords.startswith("!") else f"! {keywords}"
    bias = "" if host_atom is None else f"  BIAS {{B {guest_atom} {host_atom}}} end\n"
    content = (header
               + f"{line}\n"
               + "%DOCKER\n"
               + '  GUEST "guest.xyz"\n'
               + bias
               + ("" if topology_check else "  TOPOCHECK FALSE\n")
               + "END\n"
               + f"* xyzfile {charge} {mult} host.xyz\n")
    directory.mkdir()
    geometry = directory / "host.xyz"
    geometry.write_text(xyz_text(host_atoms, host_comment))
    guest_file = directory / "guest.xyz"
    guest_file.write_text("".join(xyz_text(atoms, guest_comment) for atoms in guest_frames))
    input_path = directory / "job.inp"
    input_path.write_text(content)
    return Dock(directory, input_path, geometry, guest_file, [])


# The hold force a CREST job writes when none is given, in Eh/bohr²; derive's
# --hold-force help and crest.md state this one value.
HOLD_FORCE_DEFAULT = 0.5


def orca_template_text(line: str) -> str:
    """The ORCA template `derive --method orca --orca-input` writes: the
    one `!` line CREST passes to ORCA, to which CREST adds EnGrad and the
    coordinates itself."""
    return line.strip() + "\n"


def write_crest_job(atoms: list, directory: Path, runtype: str, method: str, note: str,  # noqa: C901, PLR0912, PLR0913
                    charge: int, mult: int, threads: int, solvent: str | None = None,
                    hold: set | frozenset | None = None,
                    force: float = HOLD_FORCE_DEFAULT,
                    md_length_ps: float | None = None,
                    md_temp_k: float | None = None, orca_cmd: str | None = None,
                    orca_template: str | None = None, md_method: str | None = None,
                    quick_mode: str | None = None) -> Draft:
    """Write a NEW CREST job from `atoms`.

    The job is CREST's own TOML input file: `job.toml` names the coordinate
    file, the runtype, the threads, the method, charge, multiplicity and
    solvent, and, for `dynamics`, its length and temperature. `hold` (ORCA's
    0-based atoms, parsed by the caller) writes `job.xcontrol`: a `$constrain`
    block holding the group's shape with `force`, plus, for the runtypes that
    search conformers, `$metadyn` over every other atom. With `method="orca"`
    the level also names `orca_cmd` and `orca_template`, and the template's
    text is written to `job.orcatemplate` beside it. `md_method` writes a
    second level (same charge, multiplicity and solvent) and
    `[dynamics] active = [2]`, so CREST samples at that level and optimises
    the ensemble at the first; `quick_mode` writes CREST's bounded-search flag
    as the one `# chemchi crest flags:` comment line the job file carries.
    Every refusal comes before anything is created, as in `write_draft`."""
    directory = Path(directory)
    if directory.exists():
        raise DraftError(f"{directory} exists: a draft never goes into an existing directory")
    if not directory.parent.is_dir():
        raise DraftError(f"{directory.parent} does not exist: a draft directory is made in an existing one")
    if hold is not None and runtype in MTD_RUNTYPES and len(hold) == len(atoms):
        raise DraftError("--hold covers every atom: nothing is left for CREST to search")
    if method == "orca" and (orca_cmd is None or orca_template is None):
        raise DraftError("an ORCA level needs orca_cmd and the template text")

    lines = [
        f"# chemchi crest job: {note}",
    ]
    if quick_mode is not None:
        lines.append(f"{FLAGS_PREFIX} --{quick_mode}")
    lines += [
        'input = "job.xyz"',
        f'runtype = "{runtype}"',
        f"threads = {threads}",
    ]
    if hold is not None:
        lines.append('constraints = "job.xcontrol"')
    lines += ["", "[calculation]", "", "[[calculation.level]]",
              f'method = "{method}"', f"chrg = {charge}", f"uhf = {mult - 1}"]
    if method == "orca":
        lines.append(f"orca_cmd = {json.dumps(orca_cmd)}")
        lines.append(f"orca_template = {json.dumps(ORCA_TEMPLATE)}")
    if solvent is not None:
        lines.append(f"alpb = {json.dumps(solvent)}")
    if md_method is not None:
        lines += ["", "[[calculation.level]]",
                  f'method = "{md_method}"', f"chrg = {charge}", f"uhf = {mult - 1}"]
        if solvent is not None:
            lines.append(f"alpb = {json.dumps(solvent)}")
        lines += ["", "[dynamics]", "active = [2]"]
    if runtype == "dynamics":
        if md_length_ps is None or md_temp_k is None:  # the caller read the flags
            raise DraftError("a dynamics run needs its length and temperature")
        lines += ["", "[dynamics]",
                  f"length_ps = {repr(float(md_length_ps))}",
                  "tstep = 2.0", "dump = 100.0",
                  f"temp = {repr(float(md_temp_k))}", "shake = 2"]

    directory.mkdir()
    geometry = directory / "job.xyz"
    geometry.write_text(xyz_text(atoms, note))
    job_path = directory / "job.toml"
    job_path.write_text("\n".join(lines) + "\n")
    if method == "orca":
        if orca_template is None:  # the check above refused it
            raise DraftError("an ORCA level needs orca_cmd and the template text")
        (directory / ORCA_TEMPLATE).write_text(orca_template)
    if hold is not None:
        held = commandjob.xtb_ranges(i + 1 for i in hold)
        free = commandjob.xtb_ranges(i + 1 for i in range(len(atoms)) if i not in hold)
        block = ["$constrain", f"   atoms: {held}",
                 f"   force constant={force:g}", "   reference=job.xyz"]
        if runtype in MTD_RUNTYPES:
            block += ["$metadyn", f"   atoms: {free}"]
        block.append("$end")
        (directory / "job.xcontrol").write_text("\n".join(block) + "\n")
    return Draft(directory, job_path, geometry, [])


def write_replace(job: Job, atoms: list, note: str,  # noqa: C901, PLR0912, PLR0913, PLR0915
                  keywords: str | None = None, inhess: Path | None = None,
                  qm_atoms: set | frozenset | None = None,
                  scan: dict | tuple | None = None,
                  resources: Resources | None = None) -> Replace:
    """Overwrite the job's own seed in place with the geometry `atoms`.

    The input keeps its name and its `* xyzfile` line, and the file that line
    names is rewritten; an inline `* xyz` block is rewritten in place. The old
    input and geometry are kept beside them as `.bak`, and an existing `.bak`
    is never overwritten: it holds the seed as it was before chemchi first
    replaced it. Every refusal and every backup happens before a seed file is
    overwritten, so a failed backup changes nothing. `keywords` replaces
    every `!` line of the source; None keeps the source's own. `inhess`
    writes the seed's `inhess Read` line and a path relative to the input's
    directory; None leaves the source's Hessian lines alone. `qm_atoms`
    replaces the atoms of the input's first uncommented `QMAtoms { }` list;
    None leaves the list alone. `scan`, a
    `(letter, atoms, start, end, n)` tuple, writes a `%geom` Scan block and
    removes `Calc_Hess`/`Recalc_Hess`; None leaves `%geom` alone.
    `resources` sets the cores, memory and stability check
    (`with_resources`); None leaves the input's own."""
    if keywords is not None:
        keywords = keywords.strip()
        if not keywords:
            raise DraftError("the keywords line is empty")

    try:
        text = job.inp_path.read_text(errors="replace")
    except OSError:
        raise DraftError(f"no readable input: {job.inp_path}") from None

    written_text = text if keywords is None else _with_keywords(text, keywords)
    if resources is not None:
        written_text = with_resources(written_text, resources)
    if inhess is not None:
        written_text = with_inhess(written_text, os.path.relpath(inhess, job.state.path.resolve()))
    if qm_atoms is not None:
        written_text = with_qm_atoms(written_text, qm_atoms)
    if scan is not None:
        written_text = with_scan(written_text, *scan)
    m = COORDS_RE.search(written_text)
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
                         "a replace needs the whole system's geometry")

    geometry: Path | None = None
    if kind == "xyzfile":
        named = m.group(4)
        if not named:
            raise DraftError("the input's `* xyzfile` line names no geometry file")
        geometry = job.state.path / named
        if geometry.parent.resolve() != job.state.path.resolve():
            raise DraftError(f"{named}: the seed geometry is not beside the input; "
                             "a replace writes only inside the job directory")

    warnings: list[str] = []
    # The first `.bak` is kept; it holds the seed as it was before the
    # first replace.
    input_bak = job.inp_path.with_suffix(".inp.bak")
    if input_bak.exists():
        warnings.append(f"{input_bak.name} already holds an earlier version and was kept")
    else:
        _copy_backup(job.inp_path, input_bak)
    if geometry is not None and geometry.is_file():
        geometry_bak = geometry.with_name(geometry.name + ".bak")
        if geometry_bak.exists():
            warnings.append(f"{geometry_bak.name} already holds an earlier version and was kept")
        else:
            _copy_backup(geometry, geometry_bak)

    written_keywords = keywords if keywords is not None else keyword_line(text)
    warnings += _keyword_warnings(text, written_keywords)
    # A quoted file beside the input stays where it is; unlike a draft, nothing
    # copies it, so only its lack of a backup is worth saying. An `InHessName`
    # the written input no longer reads is not one of them.
    named_files: set[str] = set()
    replaced_hess = _replaced_hessian(text, inhess)
    for quoted in _QUOTED_RE.finditer(text):
        name = quoted.group(1)
        if name == replaced_hess or name in named_files:
            continue
        named_files.add(name)
        if Path(name).is_absolute() or not (job.state.path / name).is_file():
            continue
        warnings.append(f"the input names {name}, which is beside the input and not backed up")

    if geometry is not None:
        geometry.write_text(xyz_text(atoms, note))
    else:
        start, end = _geometry_span(written_text, m)
        block = (f"* xyz {m.group(2)} {m.group(3)}\n"
                 + "\n".join(f"{el:<2} {x:15.8f} {y:15.8f} {z:15.8f}" for el, x, y, z in atoms)
                 + "\n*\n")
        written_text = written_text[:start] + block + written_text[end:]

    if not text.startswith(legacy.spellings("# chemchi ")):
        written_text = f"# chemchi replace: {note}\n" + written_text
    job.inp_path.write_text(written_text)

    backups = [input_bak] if input_bak.exists() else []
    if geometry is not None:
        geometry_bak = geometry.with_name(geometry.name + ".bak")
        if geometry_bak.exists():
            backups.append(geometry_bak)
    return Replace(job.inp_path, geometry, backups, warnings)


@dataclass(frozen=True)
class FocusIntent:
    """What to ask the person's TUI to show once a draft is written: the new
    job, with these picked `atoms` ringed, or this `group` selected. The
    operation's `focus` is None to queue nothing -- `--no-focus`, a replace,
    or the TUI, which shows its own draft."""
    atoms: tuple = ()
    group: tuple | None = None


@dataclass
class DraftOutcome:
    """What finishing a written draft gives back: the loaded job, what the
    check found, and whether a focus request was queued and for which TUI."""
    job: Job
    findings: InputCheck
    queued: bool
    tui_pid: int | None


def load_written(path: Path | str, root: Path | str) -> Job:
    """The plain loader the TUI hands the operation: the written file as the
    job of its own directory, read with modification-time liveness and no
    cache. The command tier passes its own loader instead, which honours
    `--no-cache` and the liveness options."""
    path = Path(path)
    job = Job(path.parent, path.stem, Path(root))
    job.refresh(Liveness(None, "mtime"))
    return job


def _check_written(job: Job) -> InputCheck:
    """The check `chemchi check` runs for this kind of job: the input
    check for an ORCA input, the command-job check for an xtb or CREST job
    file."""
    path = commandjob.job_file(job.state.path, job.state.file_stem, job.state.program)
    if job.state.program in ("xtb", "crest") and path.is_file():
        return commandjob.check_command_job(job)
    return check_input(job)


def finish_draft(written: Draft | Replace | Dock,
                 load: Callable[..., Job],
                 focus: FocusIntent | None) -> DraftOutcome:
    """Finish a written draft or replace: load it, check it as `chemchi check`
    would, and queue it for the person's TUI when asked.

    `written` is what `write_draft`, `write_new` or `write_replace` returned;
    `load` is a callable from the written file's path to a loaded job; `focus`
    is a `FocusIntent` or None to queue nothing. A request is written only
    when `focus` is not None, a TUI is live, and the loaded job's own file,
    resolved, lies under that TUI's root. The check's own refusals stay in
    `check`; this makes the same choice `check` does, and keeps the files
    either way."""
    job = load(written.input)
    findings = _check_written(job)
    queued, pid = False, None
    if focus is not None:
        view = steer.current_view()
        if view is not None:
            file = job.file.resolve()
            if file.is_relative_to(Path(view["root"])):
                steer.write_focus(view, file, atoms=focus.atoms, group=focus.group)
                queued, pid = True, view["pid"]
    return DraftOutcome(job, findings, queued, pid)


def default_draft_dir(job_dir: Path, root: Path | str) -> Path:
    """The first free `<job_dir>_edit<N>` beside the job, or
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
