"""What in an ORCA input would fail or mislead before the job runs.

`check` exists because an input is cheapest to fix while the job is still
"not run": an atom number past the end of the geometry, an electron count
the multiplicity cannot have, a geometry file that is not there, a `PALn`
ORCA has no keyword for, more processes than this machine's physical cores
or more memory than it has, or an output a re-run would overwrite.
Everything here is read-only.

The electron count checked is the WHOLE system's: on a multilayer job
the QM region's count depends on the link atoms ORCA inserts, so
`Charge_Total`/`Mult_Total` are what is compared. A multilayer job that sets
neither is a warning, not an error. The QM region's own `qm_parity` warning
is separate and reads one link hydrogen per bond crossing the boundary: that
count is chemchi's reading of the input geometry, not ORCA's.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from .errors import UsageError

if TYPE_CHECKING:
    from .jobface import JobLike

import math
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import selection
from .geometry import ATOMIC_NUMBERS, bonds, read_xyz
from .orca_input import (
    OPTIMIZER_RUN_TYPES, COMMENT_RE, PAL_RE, atom_references, initial_hessian, qm_atoms,
)

# The NEB end file a `%neb` block names: `NEB_End_XYZFile
# "product.xyz"`, in the letter case the input writes it.
_NEB_END_RE = re.compile(r'^\s*NEB_End_XYZFile\s+"([^"\n]+)"', re.IGNORECASE | re.MULTILINE)

# The TS guess a `%neb` block names: `TS "tsguess.xyz"`, on its own line or
# beside the block's other settings. Read only from a `%neb` block, so a
# `%geom` setting such as `TS_Mode {B ...}` is not mistaken for it.
_NEB_TS_RE = re.compile(r'(?<![\w-])TS\s+"([^"\n]+)"', re.IGNORECASE)

# The guest ensemble a `%DOCKER` block docks: `GUEST "guest.xyz"`, on its own
# line or beside the block's other settings. Only the first is read.
_DOCKER_GUEST_RE = re.compile(r'\bGUEST\s+"([^"\n]+)"', re.IGNORECASE)
# A bond bias: `BIAS {B i j}`. `i` is the guest's atom and `j` the host's,
# each 0-based in its own molecule, so `check` reads these here rather than
# through `atom_references`, which knows only the input's own geometry.
_DOCKER_BIAS_RE = re.compile(r"\{\s*B\s+([^{}]*)\}", re.IGNORECASE)

# The `%` names that open a multi-line block ORCA reads with its own `end`.
# A name the checker cannot place is never the reason for a finding: a
# false error would make `run` refuse a valid job, so only these are examined.
_BLOCK_NAMES = frozenset({"geom", "irc", "neb", "qmmm", "coords", "basis"})
# ORCA's one-line settings: complete on their own line, so a later `end` is
# not theirs. A `%name ... end` line is complete whatever the name.
_ONE_LINE_SETTINGS = frozenset({"maxcore", "moinp", "base", "nprocs"})
_OPENING_RE = re.compile(r"^[ \t]*%([A-Za-z_]\w*)\b[^\n]*")
_BODY_STOP_RE = re.compile(r"^[ \t]*(?:%[A-Za-z_]|!|\*)")
_END_RE = re.compile(r"^[ \t]*end\b", re.IGNORECASE)


@dataclass
class Finding:
    code: str
    message: str


@dataclass
class InputCheck:
    atoms: int | None
    electrons: int | None
    charge: int | None
    mult: int | None
    errors: list
    warnings: list
    # The displaced gradients ORCA computes for a numerical Hessian:
    # the seed (`Calc_Hess`) and the final frequencies, separately, or None
    # where that Hessian is analytic or read from a file.
    seed_hessian_displacements: int | None = None
    final_hessian_displacements: int | None = None

    def document(self) -> dict:
        """The check as every command's JSON emits it: `errors` then
        `warnings`, each a list of `code` and `message`. One producer, so a
        new finding field reaches `check` and every draft command at once."""
        return {
            "errors": [{"code": f.code, "message": f.message} for f in self.errors],
            "warnings": [{"code": f.code, "message": f.message} for f in self.warnings],
        }

    def lines(self) -> list[str]:
        """The check as text: one `error: …`/`warning: …` line per finding,
        then the `N error(s), M warning(s) · …` summary -- including the
        `atoms not read` line and the numerical-Hessian displacement counts.
        One producer, so `check` and the draft commands cannot drift."""
        lines = [f"error: {finding.message}" for finding in self.errors]
        lines += [f"warning: {finding.message}" for finding in self.warnings]
        if self.atoms is not None and self.electrons is not None:
            detail = (f"{self.atoms} atoms, {self.electrons} electrons, "
                      f"charge {self.charge}, multiplicity {self.mult}")
        else:
            detail = "atoms not read"
        parts = []
        if self.seed_hessian_displacements is not None:
            parts.append(f"seed about {self.seed_hessian_displacements}")
        if self.final_hessian_displacements is not None:
            parts.append(f"final about {self.final_hessian_displacements}")
        if parts:
            detail += " · numerical Hessian " + ", ".join(parts) + " displaced gradients"
        lines.append(f"{len(self.errors)} error(s), {len(self.warnings)} warning(s) · {detail}")
        return lines


def _block_end(lines: list, i: int) -> tuple[int | None, int]:
    """`(the line that is the block's own `end`, where its body stops)` for
    the `%name` opener on line `i`: the last `end` before the next line that
    opens a block, a `!` line or the `*` geometry line, so a nested
    `Scan ... end` inside `%geom` is not read as its `end`."""
    end_index, stop = None, len(lines)
    for j in range(i + 1, len(lines)):
        if _BODY_STOP_RE.match(lines[j]):
            stop = j
            break
        if _END_RE.match(lines[j]):
            end_index = j
    return end_index, stop


def _unbalanced_blocks(text: str) -> list:  # noqa: C901
    """The two certain block errors: an `end` line that closes no
    block, and a block ORCA reads with an `end` still open at the geometry
    line or the end of the file. A `%compound` script, and everything after
    its opener, is not examined."""
    lines = COMMENT_RE.sub("", text).splitlines(keepends=True)
    covered = [False] * len(lines)
    findings: list[Finding] = []
    for i, line in enumerate(lines):
        m = _OPENING_RE.match(line)
        if m is None:
            continue
        name = m.group(1).lower()
        if name == "compound":
            # A compound script's steps hold their own `!`, `*` and `end`
            # lines, so nothing from here on is examined.
            for k in range(i, len(lines)):
                covered[k] = True
            break
        if name in _ONE_LINE_SETTINGS:
            covered[i] = True
            continue
        end_index, stop = _block_end(lines, i)
        if re.search(r"\bend\b", line, re.IGNORECASE):
            # `%name ... end` is complete on its line unless a lone `end`
            # follows before the next opener: then that `end` on the opener
            # line closed a list inside the block (`%qmmm QMAtoms {..} end`,
            # `%geom Constraints {..} end`) and the block runs to its own.
            for k in range(i, (i if end_index is None else end_index) + 1):
                covered[k] = True
            continue
        if end_index is None:
            if name in _BLOCK_NAMES:
                findings.append(Finding(
                    "unbalanced_block",
                    f"the %{name} block that starts on line {i + 1} is still open: "
                    "it has no `end` before the geometry line or the end of the file"))
            continue
        for k in range(i, end_index + 1):
            covered[k] = True
    for i, line in enumerate(lines):
        if not covered[i] and _END_RE.match(line):
            findings.append(Finding(
                "unbalanced_block",
                f"line {i + 1}: `end` closes no block: a block's own `end` went with it"))
    return findings


def _block_lines(text: str, name: str) -> list:
    """Every `%name` block in the input: its lines from the opener to where
    its body stops (exclusive), the opener's line index, and that stop. A
    `%compound` script ends the walk, as it does for the block check."""
    lines = COMMENT_RE.sub("", text).splitlines()
    found = []
    i = 0
    while i < len(lines):
        m = _OPENING_RE.match(lines[i])
        if m is not None:
            block = m.group(1).lower()
            if block == "compound":
                break
            if block == name:
                _, stop = _block_end(lines, i)
                found.append((lines[i:stop], i, stop))
                i = stop
                continue
        i += 1
    return found


def _neb_block_lines(text: str) -> list:
    """Every line inside a `%neb` block, from the opener to where its body
    stops, so a `TS "FILE"` setting is read there and not when the same words
    appear in another block. A `%compound` script ends the walk, as it does
    for the block check."""
    return [line for body, _start, _stop in _block_lines(text, "neb") for line in body]


def _blank_blocks(text: str, blocks: list) -> str:
    """`text` with each of `blocks`' lines blanked: those atom numbers belong
    to the block's own molecule and are checked there, so the input-wide atom
    check does not read them against this input's geometry."""
    lines = text.splitlines()
    if not blocks:
        return text
    for _body, start, stop in blocks:
        for i in range(start, min(stop, len(lines))):
            lines[i] = ""
    return "\n".join(lines)


def _named_xyz_findings(job, name: str, atoms, code: str, missing: str,  # noqa: PLR0913
                        noun: str) -> list:
    """The findings for a file the input names as its own system: it has to
    exist and be XYZ, and -- where the input's geometry is read -- hold the
    same atom count in the same element order. `missing` and `noun` word the
    message for the setting that named it."""
    path = Path(name)
    if not path.is_absolute():
        path = job.state.path / path
    found = read_xyz(path)
    if found is None:
        return [Finding(code, f"{name}: {missing} does not exist or is not an XYZ file")]
    if not atoms:
        return []
    if len(found) != len(atoms):
        return [Finding(code, f"{name}: {noun} has {len(found)} atoms and "
                               f"the input's geometry {len(atoms)}")]
    for i, (there, here) in enumerate(zip(found, atoms)):
        if there[0] != here[0]:
            return [Finding(code, f"{name}: atom {i} is {there[0]} there and "
                                   f"{here[0]} in the input's geometry")]
    return []


def _names_a_gfn_method(keywords: list) -> bool:
    """Whether a `!` token names a GFN method. A `DOCK(...)` token names
    DOCKER's swarm surface rather than the method, so it does not count."""
    for token in keywords:
        upper = token.upper()
        if upper.startswith("DOCK("):
            continue
        if "XTB" in upper or "GFN" in upper:
            return True
    return False


def _docker_findings(job, blocks: list, atoms) -> list:
    """The bond-bias atoms a `%DOCKER` input gets wrong: each `{B i j}` is
    checked guest first, `i` against the first record of the guest file and
    `j` against the input's geometry. An atom ORCA cannot place silently
    applies no bias at all. A guest file that cannot be read leaves its side
    unchecked; the host side is still read."""
    findings: list[Finding] = []
    for body, _start, _stop in blocks:
        block = "\n".join(body)
        guest = _DOCKER_GUEST_RE.search(block)
        guest_atoms = None
        if guest is not None:
            path = Path(guest.group(1))
            if not path.is_absolute():
                path = job.state.path / path
            guest_atoms = read_xyz(path)
        for m in _DOCKER_BIAS_RE.finditer(block):
            tokens = m.group(1).replace(",", " ").split()
            if len(tokens) < 2:
                continue
            try:
                guest_atom, host_atom = int(tokens[0]), int(tokens[1])
            except ValueError:
                continue
            if (guest is not None and guest_atoms is not None
                    and not 0 <= guest_atom < len(guest_atoms)):
                findings.append(Finding(
                    "docker_bias",
                    f"{m.group(0)}: guest atom {guest_atom} is out of range: "
                    f"{guest.group(1)} has {len(guest_atoms)} atoms "
                    f"(0-{len(guest_atoms) - 1})"))
            if atoms and not 0 <= host_atom < len(atoms):
                findings.append(Finding(
                    "docker_bias",
                    f"{m.group(0)}: host atom {host_atom} is out of range: "
                    f"the geometry has {len(atoms)} atoms (0-{len(atoms) - 1})"))
    return findings


def _declared_machine(env: str) -> int | None:
    """The machine a test declares through `env`, or None when the variable
    is unset or is not a whole number, so detection runs as it does without
    a declaration."""
    text = os.environ.get(env)
    if text is None:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _machine_memory_mb() -> int | None:
    """This machine's physical memory in MB, or None where `sysconf` cannot
    say (a platform without it, or a quantity it does not support).
    `CHEMCHI_MACHINE_MEMORY_MB` replaces the detection."""
    declared = _declared_machine("CHEMCHI_MACHINE_MEMORY_MB")
    if declared is not None:
        return declared
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 2 ** 20
    except (ValueError, OSError):
        return None


def _cpuinfo_text() -> str | None:
    """`/proc/cpuinfo` where this machine has it, else None."""
    try:
        return Path("/proc/cpuinfo").read_text(errors="replace")
    except OSError:
        return None


def _lscpu_text() -> str | None:
    """`lscpu`'s text where this machine has it, else None."""
    try:
        return subprocess.run(["lscpu"], capture_output=True, text=True,
                              timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None


def _physical_cores_from_cpuinfo(text: str) -> int | None:
    """The unique `(physical id, core id)` pairs in `/proc/cpuinfo` text, or
    None when it does not name both fields (as some platforms' file does not).
    One pair is a physical core however many hardware threads share it."""
    pairs = set()
    physical = core = None
    for line in text.splitlines() + [""]:
        key, sep, value = line.partition(":")
        if not sep:
            if physical is not None and core is not None:
                pairs.add((physical, core))
            physical = core = None
        elif key.strip() == "physical id":
            physical = value.strip()
        elif key.strip() == "core id":
            core = value.strip()
    return len(pairs) or None


def _physical_cores_from_lscpu(text: str) -> int | None:
    """Cores per socket times sockets in `lscpu` text, or None when either
    line is absent or not a positive number."""
    cores = sockets = None
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if not sep:
            continue
        key = key.strip()
        try:
            number = int(value.strip()) if value.strip() else None
        except ValueError:
            number = None
        if key == "Core(s) per socket":
            cores = number
        elif key == "Socket(s)":
            sockets = number
    if cores and sockets:
        return cores * sockets
    return None


def physical_cores() -> int | None:
    """This machine's physical core count, or None where no source can say:
    positive `CHEMCHI_MACHINE_CPUS` first, then `/proc/cpuinfo`'s unique
    (physical id, core id) pairs, then `lscpu`'s cores per socket times
    sockets, then `os.cpu_count` on a platform without either. Non-positive
    or malformed overrides fall through to detection."""
    declared = _declared_machine("CHEMCHI_MACHINE_CPUS")
    if declared is not None and declared > 0:
        return declared
    text = _cpuinfo_text()
    if text is not None:
        cores = _physical_cores_from_cpuinfo(text)
        if cores is not None:
            return cores
    text = _lscpu_text()
    if text is not None:
        cores = _physical_cores_from_lscpu(text)
        if cores is not None:
            return cores
    count = os.cpu_count()
    return count if count and count > 0 else None


# ORCA's `PALn` keywords (2-8, 16, 32, 64). A count it has no keyword for is
# refused at the input line; `%pal nprocs n end` takes any process count.
_PAL_KEYWORDS = frozenset({2, 3, 4, 5, 6, 7, 8, 16, 32, 64})


def _pal_keyword_errors(keywords: list) -> list[Finding]:
    """A `PALn` on a `!` line whose count ORCA has no keyword for, named with
    the `%pal nprocs n end` form that takes the same count."""
    errors = []
    for keyword in keywords:
        m = PAL_RE.match(keyword)
        if m is None:
            continue
        n = int(m.group(1))
        if n in _PAL_KEYWORDS:
            continue
        errors.append(Finding(
            "pal_keyword",
            f"PAL{n} is not an ORCA keyword: PAL takes (2-8, 16, 32, 64) "
            f"processes; `%pal nprocs {n} end` takes any process count"))
    return errors


def check_input(job: JobLike) -> InputCheck:  # noqa: C901, PLR0912, PLR0915
    """Every finding `check` reads off a loaded job's input and machine.

    The geometry is the inline `* xyz` block or the file a `* xyzfile`
    names; any other form is skipped with a warning rather than guessed at.
    With a geometry, the elements are counted against the whole system's
    charge and multiplicity and every atom number the input names is checked
    against its size. A `%DOCKER` input must also name a GFN method on a `!`
    line, and its `BIAS` atoms are read in their own molecule -- guest first,
    host second -- not against the input's geometry. Independently of the
    geometry, a `PALn` ORCA has no keyword for is an error, the process
    request is compared with this machine's physical cores and the memory
    request with its memory, and an existing output is reported: a re-run
    would overwrite it."""
    inp = job.input
    if inp is None:  # `check` and `run` refuse a job with no readable input
        raise UsageError(f"no readable input: {job.inp_path}")
    text = job.inp_path.read_text(errors="replace")
    errors: list[Finding] = []
    warnings: list[Finding] = []

    # An input whose blocks do not balance would not run; the two
    # certain cases are an error, so `check` exits 1 and `run` refuses.
    errors += _unbalanced_blocks(text)
    # A `PALn` ORCA has no keyword for would stop the job at its input line.
    errors += _pal_keyword_errors(inp.keywords)

    atoms = None
    if inp.coords_kind == "xyz":
        atoms = list(inp.coords_atoms) or None
    elif inp.coords_kind == "xyzfile":
        if inp.coords_file:
            atoms = read_xyz(job.state.path / inp.coords_file)
        if atoms is None:
            errors.append(Finding("geometry_file",
                                  f"{inp.coords_file}: missing or not an XYZ file"))
    elif inp.coords_kind is None:
        errors.append(Finding("no_geometry", "the input has no * xyz or * xyzfile line"))
    else:
        warnings.append(Finding("geometry_not_read",
                                f"a {inp.coords_kind} geometry is not read: "
                                "the atom checks are skipped"))

    hess = initial_hessian(text)
    if hess and hess.get("kind") == "inhess" and hess.get("file"):
        path = Path(hess["file"])
        if not path.is_absolute():
            path = job.state.path / path
        if not path.is_file():
            errors.append(Finding("hessian_file",
                                  f"{hess['file']}: the Hessian this input reads does not exist"))

    # The path's other end, which ORCA reads as this input's own system.
    # The file has to exist; its atoms are compared with the input's geometry
    # only where that geometry is read at all (`%coords` is not). The NEB-TS
    # TS guess is read the same way, from a `TS` line inside `%neb`.
    end = _NEB_END_RE.search(COMMENT_RE.sub("", text))
    if end is not None:
        errors += _named_xyz_findings(
            job, end.group(1), atoms, "neb_end_file",
            "the NEB end file this input names", "the NEB end")
    guess = _NEB_TS_RE.search("\n".join(_neb_block_lines(text)))
    if guess is not None:
        errors += _named_xyz_findings(
            job, guess.group(1), atoms, "neb_ts_guess",
            "the NEB TS guess this input names", "the NEB TS guess")

    # A `%DOCKER` input: ORCA runs the docking only at a GFN level, and each
    # bond-bias atom is read in its own molecule's numbering, so the
    # input-wide atom check below reads everything outside the block.
    docker = _block_lines(text, "docker")
    if docker:
        if not _names_a_gfn_method(inp.keywords):
            errors.append(Finding(
                "docker_method",
                "no `!` line names a GFN method (an XTB or GFN keyword): "
                "DOCKER is currently only working with XTB or SURFF"))
        errors += _docker_findings(job, docker, atoms)
    seed_hessian_displacements = final_hessian_displacements = None

    charge = mult = electrons = None
    numbers: list[int] | None = None
    if atoms:
        numbers = []
        for i, atom in enumerate(atoms):
            z = ATOMIC_NUMBERS.get(atom[0])
            if z is None:
                errors.append(Finding("unknown_element", f"atom {i}: unknown element {atom[0]!r}"))
            else:
                numbers.append(z)
        if len(numbers) != len(atoms):
            numbers = None  # a partial sum would be a wrong electron count

    if numbers is not None:
        if inp.multilayer:
            charge, mult = inp.layers.get("total", (None, None))
            if charge is None or mult is None:
                warnings.append(Finding("total_unset",
                                        "Charge_Total and Mult_Total are not both set: "
                                        "the whole system's electrons are not checked"))
        else:
            charge, mult = inp.charge, inp.mult
        if charge is not None and mult is not None:
            electrons = sum(numbers) - charge
            if mult < 1 or mult - 1 > electrons:
                errors.append(Finding("parity", f"multiplicity {mult} is impossible "
                                                f"with {electrons} electrons"))
            elif (electrons - (mult - 1)) % 2 != 0:
                errors.append(Finding(
                    "parity", f"{electrons} electrons cannot have multiplicity {mult}: "
                              f"it needs an {'odd' if mult % 2 == 0 else 'even'} number"))

    if atoms:
        n = len(atoms)
        # A numerical Hessian costs one displaced gradient per degree of
        # freedom: the seed forward (3 × atoms), the frequencies central
        # (6 × atoms). The estimate is "about": ORCA prints 3N − 2 / 6N − 6.
        numhess = re.search(r"^\s*NumHess\s+true\b",
                            COMMENT_RE.sub("", text), re.I | re.M) is not None
        runs = {r.lower() for r in inp.run_types}
        # `Calc_Hess` is read by the optimizer only; a frequency-only job
        # computes its one Hessian whatever `%geom` says.
        if hess == {"kind": "Calc_Hess", "value": True} and (inp.multilayer or numhess) \
                and runs & OPTIMIZER_RUN_TYPES:
            seed_hessian_displacements = 3 * n
        if "numfreq" in runs or ("freq" in runs and inp.multilayer):
            final_hessian_displacements = 6 * n
        for name, indices in atom_references(_blank_blocks(text, docker)):
            first = next((i for i in indices if i >= n), None)
            if first is not None:
                errors.append(Finding(
                    "index_range", f"atom {first} in `{name}` is out of range: "
                                   f"the geometry has {n} atoms (0-{n - 1})"))

    qm = qm_atoms(text) if inp.multilayer and atoms else None
    if qm and atoms is not None:
        boundary_h: list[tuple[int, int, float]] = []
        for a, b in bonds(atoms):
            if (a in qm) == (b in qm):
                continue
            q, e = (a, b) if a in qm else (b, a)
            if atoms[q][0] == "H" or atoms[e][0] == "H":
                d = math.dist(atoms[q][1:], atoms[e][1:])
                boundary_h.append((q, e, d))
        # One bond keeps the exact finding; several become one warning,
        # so a QM region around the heavy atoms is not 19 near-identical lines.
        if len(boundary_h) == 1:
            q, e, d = boundary_h[0]
            warnings.append(Finding(
                "qm_boundary_h", f"QM atom {q} {atoms[q][0]} is {d:.2f} Å from "
                                 f"environment atom {e} {atoms[e][0]}: "
                                 "a bond to hydrogen crosses the QM boundary"))
        elif boundary_h:
            listed = ", ".join(f"{q} {atoms[q][0]}-{e} {atoms[e][0]} ({d:.2f} Å)"
                               for q, e, d in boundary_h[:6])
            more = f" and {len(boundary_h) - 6} more" if len(boundary_h) > 6 else ""
            warnings.append(Finding(
                "qm_boundary_h", f"{len(boundary_h)} bonds to hydrogen cross the "
                                 f"QM boundary: {listed}{more}"))
        # A cut bond that is not a plain C-C one gets a link atom where
        # it fits least. An out-of-range QM index is already an `index_range`
        # error; `cuts` cannot walk past the geometry's end.
        if all(0 <= i < len(atoms) for i in qm):
            found = selection.cuts(atoms, selection.adjacency(len(atoms), bonds(atoms)), qm)
            for c in found:
                reason_text = ", ".join(selection.REASON_TEXT[r] for r in c.reasons
                                        if r != "hydrogen")
                if reason_text:
                    warnings.append(Finding(
                        "qm_boundary_cut",
                        f"the QM boundary cuts {c.inside} {atoms[c.inside][0]}-"
                        f"{c.outside} {atoms[c.outside][0]} ({c.distance:.2f} Å): "
                        f"{reason_text}; a link atom fits a single C-C bond best"))
            # The QM region's electrons, one hydrogen cap per cut bond
            # (chemchi's reading), against the `*` line's multiplicity.
            if inp.charge is not None and inp.mult is not None:
                z = selection.electrons(atoms, qm, 0)
                if z is not None:
                    caps = len(found)
                    e = z + caps - inp.charge
                    if (e - (inp.mult - 1)) % 2 != 0:
                        warnings.append(Finding(
                            "qm_parity",
                            f"the QM region has {e} electrons ({z} from its {len(qm)} atoms, "
                            f"{caps} from link atoms, charge {inp.charge}): multiplicity "
                            f"{inp.mult} needs an "
                            f"{'odd' if inp.mult % 2 == 0 else 'even'} number"))

    run_set = {r.lower() for r in inp.run_types}
    calc_hess = hess == {"kind": "Calc_Hess", "value": True}
    recalc = re.search(r"^\s*Recalc_Hess\b", COMMENT_RE.sub("", text), re.I | re.M) is not None
    if "scan" in run_set and (calc_hess or recalc):
        warnings.append(Finding("scan_hessian",
                                "a relaxed scan keeps Calc_Hess or Recalc_Hess: a scan is "
                                "driven by the model Hessian, so remove them"))
    cpus = physical_cores()
    if inp.nprocs is not None and cpus is not None and inp.nprocs > cpus:
        warnings.append(Finding("nprocs", f"nprocs {inp.nprocs} is more than "
                                          f"this machine's {cpus} physical cores"))
    if inp.maxcore_mb is not None:
        p = inp.nprocs or 1
        memory = _machine_memory_mb()
        if memory is not None and p * inp.maxcore_mb > memory:
            warnings.append(Finding(
                "memory", f"{p} process{'es' if p != 1 else ''} x {inp.maxcore_mb} MB maxcore = "
                          f"{p * inp.maxcore_mb} MB is more than this machine's {memory} MB"))
    if job.out_path is not None and job.out_path.exists():
        warnings.append(Finding("output_exists", f"{job.state.stem}.out exists: "
                                                  "running this job again overwrites it"))

    return InputCheck(atoms=len(atoms) if atoms else None, electrons=electrons,
                      charge=charge, mult=mult, errors=errors, warnings=warnings,
                      seed_hessian_displacements=seed_hessian_displacements,
                      final_hessian_displacements=final_hessian_displacements)
