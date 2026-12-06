"""What a job IS, read off its ORCA input rather than its output.

The summary leads with this because it is known before the job runs: a wrong
charge or multiplicity is cheapest to catch while the job is still "not run",
and nothing in the output can be trusted to have been written yet. The
reading is deliberately tolerant -- it pulls out a handful of facts by pattern
and never tries to validate the input, which ORCA itself does on startup.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

# Simple-input keywords that say what the job DOES rather than how it models
# the system. Compared case-insensitively; everything else on the `!` lines is
# shown as the method.
RUN_TYPE_KEYWORDS = {
    k.lower()
    for k in (
        "SP", "ENGRAD", "NUMGRAD",
        "OPT", "COPT", "ZOPT", "GDIIS-OPT",
        "LOOSEOPT", "NORMALOPT", "TIGHTOPT", "VERYTIGHTOPT",
        "OPTTS", "SCANTS",
        "FREQ", "NUMFREQ", "ANFREQ",
        "IRC", "NEB", "NEB-CI", "NEB-TS", "ZOOM-NEB", "ZOOM-NEB-CI", "ZOOM-NEB-TS",
        "MD", "GOAT",
    )
}

# The run types that drive ORCA's geometry optimizer: the ones a `%geom` block
# (a Scan, Calc_Hess, Recalc_Hess) acts on. A frequency, a single point or a
# gradient alone never reads `%geom`.
OPTIMIZER_RUN_TYPES = frozenset({
    "opt", "copt", "zopt", "gdiis-opt", "looseopt", "normalopt", "tightopt",
    "verytightopt", "optts", "scants",
})

MULTIPLICITY_NAMES = {
    1: "singlet", 2: "doublet", 3: "triplet", 4: "quartet", 5: "quintet",
    6: "sextet", 7: "septet",
}

COMMENT_RE = re.compile(r"#.*$", re.M)
# `* xyz 0 1`, `*xyzfile -1 2 geom.xyz`, `* int 0 1`, `* pdbfile 0 1 x.pdb` ...
# The file form names its file after the multiplicity, on the same line --
# `[ \t]`, not `\s`, so an inline block's first atom is not read as one.
COORDS_RE = re.compile(
    r"^\s*\*\s*(xyzfile|xyz|internal|int|gzmtfile|gzmt|pdbfile)\s+(-?\d+)\s+(\d+)(?:[ \t]+(\S+))?",
    re.I | re.M,
)
# The %coords block form: `Charge 0` / `Mult 1` on lines of their own.
_COORDS_BLOCK_RE = re.compile(r"%coords\b", re.I)
_BLOCK_CHARGE_RE = re.compile(r"^\s*charge\s+(-?\d+)\s*$", re.I | re.M)
_BLOCK_MULT_RE = re.compile(r"^\s*mult\s+(\d+)\s*$", re.I | re.M)
# Multilayer (%qmmm: QM/MM, QM/QM2, ONIOM) layer settings: Charge_Total,
# Mult_Total, Charge_Medium, ...
_LAYER_CHARGE_RE = re.compile(r"\bcharge_(\w+)\s+(-?\d+)", re.I)
_LAYER_MULT_RE = re.compile(r"\bmult_(\w+)\s+(\d+)", re.I)
_QMMM_RE = re.compile(r"%qmmm\b", re.I)
_SCAN_RE = re.compile(r"%geom\b.*?^\s*scan\b", re.I | re.M | re.S)
_NPROCS_RE = re.compile(r"\bnprocs\s+(\d+)", re.I)
PAL_RE = re.compile(r"^pal(\d+)$", re.I)
_MAXCORE_RE = re.compile(r"%maxcore\s+(\d+)", re.I)

# Every atom-number syntax an ORCA input uses: a `{...}` group (QMAtoms,
# ActiveAtoms, Hybrid_Hess, TS_Active_Atoms, Constraints, TS_Mode) and a
# `%geom Scan` coordinate line (`B 130 129 = 2.4, 1.5, 10`). `check` reads
# both so a number past the geometry's end is found before the job runs.
_BRACE_RE = re.compile(r"\{([^{}]*)\}")
_SCAN_COORD_RE = re.compile(r"^\s*([BAD])\s+(\d+(?:\s+\d+)*)\s*=", re.M)
_RANGE_RE = re.compile(r"(-?\d+):(-?\d+)")
QMATOMS_RE = re.compile(r"qmatoms\s*\{([^}]*)\}", re.I)
# The implicit-solvation models ORCA names as a `!` token, with the solvent
# in parentheses (`ddCOSMO(Water)`) or absent (`CPCM-X`).
_SOLVATION_MODELS = {"ddcosmo", "cpcmx", "cpcm-x", "alpb", "cpcm", "smd", "cosmo"}
_KEYWORD_PAREN_RE = re.compile(r"^([^(]+)(?:\(([^)]*)\))?$")
# The QM/active region groups. ORCA lets a later group of the same name
# override an earlier one, so the caller keeps the last of each.
_REGION_GROUP_RE = re.compile(
    r"\b(qmatoms|activeatoms|hybrid_hess|ts_active_atoms)\s*\{([^}]*)\}", re.I)
_REGION_NAMES = {
    "qmatoms": "QMAtoms", "activeatoms": "ActiveAtoms",
    "hybrid_hess": "Hybrid_Hess", "ts_active_atoms": "TS_Active_Atoms",
}
# The seed Hessian: `inhess Read` with its `InHessName "job.hess"`, or a
# `Calc_Hess true` line. `inhess` needs whitespace after it, so its pattern
# does not match an `InHessName` line.
_INHESS_RE = re.compile(r"^\s*inhess\s+(\S+)", re.I | re.M)
_INHESS_NAME_RE = re.compile(r'^\s*InHessName\s+"([^"]+)"', re.I | re.M)
_CALC_HESS_RE = re.compile(r"^\s*Calc_Hess\s+(true|false)\s*$", re.I | re.M)
# A constraint group: one atom (`{ C 5 C }`) or an inclusive range
# (`{ C 128:136 C }`).
_CONSTRAINT_RE = re.compile(r"\{\s*C\s+([^{}]*?)\s+C\s*\}", re.I)
# B, A, C and D name a bond, an angle, a constraint and a dihedral; the number
# after the letter is how many atoms it takes (`C 0:60 C` is one atom plus a
# value, `TS_Mode {B 135 128}` is two).
_GROUP_ARITY = {"B": 2, "A": 3, "D": 4, "C": 1}


@dataclass
class JobInput:
    keywords: list[str] = field(default_factory=list)
    run_types: list[str] = field(default_factory=list)
    # The `*` line's (or %coords') charge and multiplicity. On a multilayer
    # job this is the HIGH-LEVEL region's, and the whole system's is in
    # `layers["total"]`.
    charge: int | None = None
    mult: int | None = None
    multilayer: bool = False
    # layer name (lowercase, e.g. "total", "medium") -> (charge, mult); either
    # half may be None when only one of the pair is set.
    layers: dict[str, tuple[int | None, int | None]] = field(default_factory=dict)
    nprocs: int | None = None
    maxcore_mb: int | None = None
    # Where the coordinates come from: the `*` line's form (`xyz`, `xyzfile`,
    # `int`, ...) or `%coords`, and the file a `*...file` form names.
    coords_kind: str | None = None
    coords_file: str | None = None
    # The atoms of an inline `* xyz` block, as (element, x, y, z): the job's
    # starting geometry, which a job that prints none can still be shown by.
    coords_atoms: list = field(default_factory=list)
    # The implicit-solvation model and solvent on the `!` line, if any.
    solvation: dict | None = field(default=None)
    # Every QM/active region group, (canonical name, atoms) in file order.
    region_groups: list[tuple[str, list[int]]] | None = field(default=None)
    # Every `{ C atoms C }` constraint group's frozen atoms.
    constraints: list[list[int]] | None = field(default=None)
    # The seed Hessian: `inhess Read` + file, or `Calc_Hess true/false`.
    initial_hessian: dict | None = field(default=None)

    @property
    def method(self) -> str:
        return " ".join(k for k in self.keywords if k.lower() not in RUN_TYPE_KEYWORDS
                        and not PAL_RE.match(k))


def read_input(path: Path) -> JobInput | None:
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return None
    return parse_input(text)


def folder_inp(folder: Path) -> Path | None:
    """A job folder's ORCA input: `job.inp`, else its first `*.inp`."""
    direct = folder / "job.inp"
    if direct.is_file():
        return direct
    if not folder.is_dir():
        return None
    found = sorted(folder.glob("*.inp"))
    return found[0] if found else None


def folder_charge_mult(folder: Path) -> tuple[int | None, int | None]:
    """Read `(charge, mult)` from a folder's ORCA input (`job.inp` or first `*.inp`)."""
    inp = folder_inp(folder)
    return whole_system_charge(read_input(inp)) if inp is not None else (None, None)


def whole_system_charge(document: JobInput | None) -> tuple[int | None, int | None]:
    """A parsed input document's whole-system `(charge, mult)`.

    A multilayer document states its high-level region on the `*` line and the
    whole system in `%qmmm`, so a `total` layer wins when it is there; a
    multilayer document with no total falls back to the document's own values,
    not to no answer. `(None, None)` means there is no document. A supplied
    pool is a different question, whose answer is in `Job.charge_and_mult`."""
    if document is None:
        return None, None
    if document.multilayer and "total" in document.layers:
        return document.layers["total"]
    return document.charge, document.mult


def parse_input(text: str) -> JobInput:  # noqa: C901, PLR0912
    text = COMMENT_RE.sub("", text)
    job = JobInput()

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("!"):
            job.keywords.extend(stripped[1:].split())
    for k in job.keywords:
        if k.lower() in RUN_TYPE_KEYWORDS:
            job.run_types.append(k)
        m = PAL_RE.match(k)
        if m:
            job.nprocs = int(m.group(1))
    if _SCAN_RE.search(text):
        job.run_types.append("Scan")

    m = COORDS_RE.search(text)
    if m:
        job.charge, job.mult = int(m.group(2)), int(m.group(3))
        job.coords_kind = m.group(1).lower()
        if job.coords_kind.endswith("file"):
            job.coords_file = m.group(4)
        elif job.coords_kind == "xyz":
            job.coords_atoms = _inline_atoms(text[m.end():])
    elif _COORDS_BLOCK_RE.search(text):
        job.coords_kind = "%coords"
        c, mu = _BLOCK_CHARGE_RE.search(text), _BLOCK_MULT_RE.search(text)
        job.charge = int(c.group(1)) if c else None
        job.mult = int(mu.group(1)) if mu else None

    job.multilayer = bool(_QMMM_RE.search(text))
    if job.multilayer:
        for m in _LAYER_CHARGE_RE.finditer(text):
            name = m.group(1).lower()
            job.layers[name] = (int(m.group(2)), job.layers.get(name, (None, None))[1])
        for m in _LAYER_MULT_RE.finditer(text):
            name = m.group(1).lower()
            job.layers[name] = (job.layers.get(name, (None, None))[0], int(m.group(2)))

    m = _NPROCS_RE.search(text)
    if m:
        job.nprocs = int(m.group(1))
    m = _MAXCORE_RE.search(text)
    if m:
        job.maxcore_mb = int(m.group(1))
    job.solvation = solvation(job.keywords)
    job.region_groups = named_atom_groups(text)
    job.constraints = constraints(text)
    job.initial_hessian = initial_hessian(text)
    return job


def _inline_atoms(rest: str) -> list:
    """The atom lines after a `* xyz c m` line, up to the closing `*`. A line
    that is not `element x y z` (a point charge `Q`, a ghost `H:`'s extras)
    is skipped rather than guessed at; the element keeps only its letters."""
    atoms = []
    for line in rest.splitlines()[1:]:
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "*":
            break
        element = "".join(ch for ch in parts[0] if ch.isalpha())
        try:
            x, y, z = (float(v) for v in parts[1:4])
        except (ValueError, TypeError):
            continue
        if element and element.upper() not in ("Q", "DA"):
            atoms.append((element.capitalize(), x, y, z))
    return atoms


def atom_token(token: str) -> list[int] | None:
    """One word of an atom list: an integer, an inclusive range `a:b` (read
    backwards when written that way), or None when it is neither."""
    m = _RANGE_RE.fullmatch(token)
    if m:
        start, stop = int(m.group(1)), int(m.group(2))
        step = 1 if start <= stop else -1
        return list(range(start, stop + step, step))
    try:
        return [int(token)]
    except ValueError:
        return None


def atoms_of(tokens: list[str]) -> list[int] | None:
    """Every token expanded, or None when one is neither an integer nor a
    range: a group that holds a value is not an atom list."""
    atoms = []
    for token in tokens:
        expanded = atom_token(token)
        if expanded is None:
            return None
        atoms.extend(expanded)
    return atoms


def _reference_atoms(content: str) -> list[int] | None:
    """The atoms a `{...}` group names, or None when the group is not one.

    A group beginning B, A, D or C is a constraint or a TS mode: the next 2,
    3, 4 or 1 words are its atoms and the rest are values (`{B 1 2 1.5 C}`, `{D
    0 1 2 3 180 C}`). Any other group is an atom list all through and is
    skipped when a word is not an atom or a range (`{55 ... 129}`)."""
    tokens = content.replace(",", " ").split()
    if not tokens:
        return None
    arity = _GROUP_ARITY.get(tokens[0].upper())
    if arity is not None:
        return atoms_of(tokens[1:1 + arity]) if len(tokens) > arity else None
    return atoms_of(tokens)


def atom_references(text: str) -> list[tuple[str, list[int]]]:
    """Every atom number a `{...}` group or a `%geom Scan` line names, in the
    order the input writes them, as `(name, atoms)`.

    ORCA hides atom numbers in QMAtoms, ActiveAtoms, Hybrid_Hess,
    TS_Active_Atoms, Constraints (`{ C 0:60 C}`), TS_Mode (`{B 135 128}`) and
    the Scan coordinate lines (`B 130 129 = ...`). `check` needs every one:
    a number past the geometry's end is a job that dies on startup or, worse,
    optimises something else. A range `a:b` is inclusive; the name is the
    group as written so a finding can quote it."""
    text = COMMENT_RE.sub("", text)
    found: list[tuple[int, tuple[str, list[int]]]] = []
    for m in _BRACE_RE.finditer(text):
        atoms = _reference_atoms(m.group(1))
        if atoms is not None:
            found.append((m.start(), (f"{{{m.group(1).strip()}}}", atoms)))
    for m in _SCAN_COORD_RE.finditer(text):
        numbers = " ".join(m.group(2).split())
        found.append((m.start(),
                      (f"Scan {m.group(1)} {numbers}", [int(t) for t in numbers.split()])))
    found.sort(key=lambda item: item[0])
    return [reference for _start, reference in found]


def qm_atoms(text: str) -> set | None:
    """The atoms of the input's first `QMAtoms { ... }`, or None.

    The QM region the INPUT asks for, which is a different set from the one
    the output prints -- ORCA adds link atoms of its own -- so `check` reads
    the QM boundary off this one, not off the parsed output."""
    m = QMATOMS_RE.search(COMMENT_RE.sub("", text))
    if m is None:
        return None
    atoms = atoms_of(m.group(1).replace(",", " ").split())
    return None if atoms is None else set(atoms)


def uses_external_xtb(inp: JobInput) -> bool:
    """Whether an ORCA input runs a low level with an external xtb -- a
    `QM/XTB` keyword or a bare `! XTB` -- so ORCA's `XTBEXE` names the binary
    it calls. A job with neither keyword is not one."""
    return any(k.lower() == "xtb" or k.lower().startswith("qm/xtb")
               for k in inp.keywords)


def solvation(keywords: list[str]) -> dict | None:
    """The implicit-solvation model and solvent on the `!` line, or None.

    ORCA writes the model as a keyword token with the solvent in parentheses
    (`ddCOSMO(Water)`) or without (`CPCM-X`); the model is returned as
    written, not normalised."""
    for token in keywords:
        m = _KEYWORD_PAREN_RE.match(token)
        if m is None or m.group(1).lower() not in _SOLVATION_MODELS:
            continue
        return {"model": m.group(1), "solvent": m.group(2)}
    return None


def named_atom_groups(text: str) -> list[tuple[str, list[int]]]:
    """Every QM/active region group in the input, in file order.

    The name is returned in the canonical spelling (`QMAtoms`, not the input's
    `QMATOMS`) so a caller can key on it; a caller that needs one set
    of atoms keeps the last of a repeated name, as ORCA does. A group whose
    words are not atoms or ranges is skipped, not guessed at."""
    text = COMMENT_RE.sub("", text)
    groups = []
    for m in _REGION_GROUP_RE.finditer(text):
        atoms = atoms_of(m.group(2).split())
        if atoms is not None:
            groups.append((_REGION_NAMES[m.group(1).lower()], atoms))
    return groups


def input_qm_atoms(inp: JobInput | None) -> set | None:
    """The QM atoms the input names, or None.

    The last `QMAtoms` group of a multilayer input is the region ORCA will
    treat as the QM part, so the pane can draw it before the output prints
    one of its own. A non-multilayer input has no such region."""
    if inp is None or not inp.multilayer or not inp.region_groups:
        return None
    for name, atoms in reversed(inp.region_groups):
        if name == "QMAtoms":
            return set(atoms)
    return None


def initial_hessian(text: str) -> dict | None:
    """The seed Hessian the input asks for, or None.

    An `inhess Read`/`inhess Generate` line reads or writes a Hessian file,
    named by the first `InHessName "..."`; otherwise `Calc_Hess true` says
    ORCA computes one. Both are reported in the input's own shape."""
    text = COMMENT_RE.sub("", text)
    m = _INHESS_RE.search(text)
    if m:
        name = _INHESS_NAME_RE.search(text)
        return {"kind": "inhess", "mode": m.group(1),
                "file": name.group(1) if name else None}
    m = _CALC_HESS_RE.search(text)
    if m:
        return {"kind": "Calc_Hess", "value": m.group(1).lower() == "true"}
    return None


def constraints(text: str) -> list[list[int]]:
    """Every `{ C atoms C }` constraint group's frozen atoms, in file order.

    ORCA writes one atom (`{ C 5 C }`) or an inclusive range
    (`{ C 128:136 C }`); a group a value slipped into is skipped, not
    guessed at."""
    text = COMMENT_RE.sub("", text)
    found = []
    for m in _CONSTRAINT_RE.finditer(text):
        atoms = atoms_of(m.group(1).split())
        if atoms is not None:
            found.append(atoms)
    return found


def describe_spin(charge: int | None, mult: int | None) -> str:
    """`charge 0 · singlet`, tolerating either half being unknown."""
    c = "charge ?" if charge is None else f"charge {charge:+d}" if charge else "charge 0"
    if mult is None:
        return f"{c} · mult ?"
    return f"{c} · {MULTIPLICITY_NAMES.get(mult, f'mult {mult}')}"


def leading_notes(text: str) -> str:
    """The input's leading comment block: the lines from the top that are
    blank or whose `lstrip()` starts with `#`, up to the first line that is
    neither, each with its `#` and the whitespace after it stripped. Blank
    lines at either end are dropped; one between comments is kept. What the
    author wrote about the job (mechanism, atom roles, seed) before its first
    keyword."""
    out: list[str] = []
    for line in text.splitlines():
        s = line.lstrip()
        if not s:
            out.append("")
            continue
        if not s.startswith("#"):
            break
        out.append(s[1:].strip())
    while out and not out[0]:
        out.pop(0)
    while out and not out[-1]:
        out.pop()
    return "\n".join(out)
