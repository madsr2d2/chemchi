"""How a normal mode's printed vector becomes a displacement of the geometry
a pane is showing -- every mode of a final Hessian, imaginary or real.

The animation (`offsets`/`snapshot`) draws the raw printed pattern unchanged,
and no mass factor is applied: `orca_pltvib` writes 2.0 * the printed vector,
for carbon and hydrogen alike (measured against its own trajectory), so the
picture matches `orca_pltvib`. ORCA's printed vector carries the mass weighting
`1/sqrt(m_i)`, so `displacement()`, which writes a geometry, un-weights each row
(`D/sqrt(m)`) first; the written structure is the physical Cartesian
displacement, and the two are expected to differ. A mode is indexed against the
Hessian's atoms, which may be the whole structure (the direct map) or just the
QM layer the Hessian was computed for (the map through `qm_atom_indices`),
while the pane may be showing either -- and a multilayer `.out` can print only
its QM block (a measured 22 atoms for a 140-atom Hessian). A mode that fits
neither the pane nor its QM subset is drawn on the job's own structure, and one
that fits none of them is refused rather than drawn against the wrong atoms.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from .parser import NormalMode

if TYPE_CHECKING:
    from .job import Job
    from .parser import JobState

import math
from dataclasses import dataclass

from .geometry import ATOMIC_MASSES, read_xyz

MODE_AMPLITUDE_ANGSTROM = 0.20   # how far the largest-moving atom travels
MODE_PERIOD_S = 2.5              # one full oscillation, seconds


def imaginary_modes(state: JobState) -> list:
    """The imaginary modes, most negative first; [] until a FINAL block."""
    if state.modes is None or not state.freqs_final:
        return []
    return sorted(state.modes, key=lambda mode: mode.cm1)


def real_modes(state: JobState) -> list:
    """The real modes of the FINAL Hessian, lowest frequency first; [] until one."""
    if state.normal_modes is None or not state.freqs_final:
        return []
    return sorted((m for m in state.normal_modes if m.cm1 > 0), key=lambda m: (m.cm1, m.index))


def find_mode(state: JobState, index: int):
    """ORCA's mode `index`, imaginary or real, or None."""
    return next((m for m in imaginary_modes(state) + real_modes(state) if m.index == index), None)


def hessian_label(state: JobState) -> str | None:
    """What the last frequency block is when it is not the job's result: the
    starting Hessian's, or one computed at a later cycle of an optimisation.
    None when the block is the result, or there is none."""
    if state.frequencies is None or state.freqs_final or state.freq_cycle is None:
        return None
    if state.freq_cycle == 1:
        return "the starting Hessian's (cycle 1)"
    return f"the Hessian's at cycle {state.freq_cycle}"


def available_text(state: JobState) -> str:
    """What a 'no such mode' message offers instead."""
    label = hessian_label(state)
    if label is not None:
        return f"available: none: the frequency block is {label}, not the result"
    imaginary = [m.index for m in imaginary_modes(state)]
    real = sorted(m.index for m in real_modes(state))
    text = f"available: {imaginary or 'none'} imaginary"
    if real:
        text += f"; real: {len(real)} modes, {real[0]}-{real[-1]}"
    return text


def no_such_mode_message(state: JobState, index: int) -> str:
    """The refusal for a mode number the job does not have."""
    return f"no mode {index} in this job; {available_text(state)}"


def target_indices(n_atoms: int, n_mode_atoms: int, qm_atom_indices: set) -> list | None:
    """Which displayed atom each mode row belongs to, or None."""
    if n_mode_atoms == n_atoms:
        return list(range(n_atoms))
    # ORCA's QM indices are into the FULL system, so only a full-system list fits.
    if (qm_atom_indices and len(qm_atom_indices) == n_mode_atoms
            and max(qm_atom_indices) < n_atoms):
        return sorted(qm_atom_indices)
    return None


def alternate_geometries(job: Job) -> list:
    """Structures to try when the pane's own does not hold the mode.

    A multilayer `.out` can print only the QM block while the Hessian covers
    the whole model, so the mode's own structure is read from the file the
    input names. `job.file_geometry` is set when the log printed nothing or
    only a subsystem, so it is tried first but may be None here."""
    candidates = []
    fallback = getattr(job, "file_geometry", None)
    if fallback is not None:
        candidates.append(fallback.atoms)
    coords_file = getattr(getattr(job, "input", None), "coords_file", None)
    if coords_file:
        atoms = read_xyz(job.state.path / coords_file)
        if atoms:
            candidates.append(atoms)
    return candidates


def mode_geometry(candidates: list, qm_atom_indices: set | None,
                  mode: NormalMode) -> tuple | None:
    """The `(atoms, qm_atom_indices)` to draw `mode` on, from the candidates
    in order, or None when none of them holds the mode."""
    n_mode_atoms = len(mode.vector) // 3
    for atoms in candidates:
        if atoms and target_indices(len(atoms), n_mode_atoms,
                                    qm_atom_indices or set()) is not None:
            return list(atoms), qm_atom_indices
    return None


def whole_system_point(job: Job):
    """The whole-system geometry of `job`: the latest point the log printed,
    or the file the input names when the log printed only a subsystem
    (`geometry_is_partial`) or nothing at all. None when there is neither."""
    fallback = job.file_geometry
    if fallback is not None and job.geometry_is_partial():
        return fallback
    for point in reversed(job.state.points):
        if point.atoms:
            return point
    return fallback


@dataclass(frozen=True)
class ModeOnGeometry:
    """Mode `mode`, the atoms it is drawn on, and the QM atom indices that map
    its rows onto them -- what `resolve_mode` returns when a structure holds
    it."""
    mode: object
    atoms: list
    qm_atom_indices: object


@dataclass(frozen=True)
class ModeRefusal:
    """Why `resolve_mode` cannot draw the mode: `kind` is `"no-such-mode"` or
    `"no-geometry"`, and `message` is the wording every caller prints."""
    kind: str
    message: str


def resolve_mode(job: Job, index: int, atoms: list | None=None):
    """The geometry ORCA's mode `index` is drawn on, or why it is not.

    The structure the caller has in hand (`atoms` -- the pane's, the point's,
    or nothing, meaning `whole_system_point(job)`) is tried first, then the
    job's alternate structures. A structure that holds the mode comes back as
    a `ModeOnGeometry` carrying the mode, the atoms and the QM indices to draw
    it with; a number the job does not have, or one no structure holds, comes
    back as a `ModeRefusal` -- a value, never raised, so the CLI can make it a
    usage error and the TUI a quiet unchanged draw."""
    state = job.state
    mode = find_mode(state, index)
    if mode is None:
        return ModeRefusal("no-such-mode", no_such_mode_message(state, index))
    if atoms is None:
        point = whole_system_point(job)
        candidates = [point.atoms] if point is not None else []
    else:
        candidates = [atoms]
    chosen = mode_geometry(candidates + alternate_geometries(job),
                           state.orca.qm_atom_indices, mode)
    if chosen is None:
        return ModeRefusal("no-geometry",
                           f"no geometry in this job holds mode {index} "
                           f"({len(mode.vector) // 3} atoms)")
    drawn, qm_atom_indices = chosen
    return ModeOnGeometry(mode=mode, atoms=drawn, qm_atom_indices=qm_atom_indices)


def _mode_rows(n_atoms: int, qm_atom_indices, mode) -> tuple | None:
    """`(indices, rows)` for `mode` mapped onto `n_atoms`, or None.

    `indices[j]` is the displayed atom row `j` belongs to; `rows[j]` is that
    row's raw printed `(x, y, z)`. None when the mode fits neither the
    structure nor its QM subset -- the gate `offsets`, `participation` and
    `displacement` all share."""
    n_mode_atoms = len(mode.vector) // 3
    indices = target_indices(n_atoms, n_mode_atoms, qm_atom_indices)
    if indices is None:
        return None
    rows = [(mode.vector[3 * j], mode.vector[3 * j + 1], mode.vector[3 * j + 2])
            for j in range(n_mode_atoms)]
    return indices, rows


def _largest_norm(rows: list) -> float:
    """The length of the longest `(x, y, z)` row, 0.0 when there are none."""
    return max((math.sqrt(x * x + y * y + z * z) for x, y, z in rows), default=0.0)


def offsets(atoms: list, qm_atom_indices: set,
            mode: NormalMode,
            amplitude: float = MODE_AMPLITUDE_ANGSTROM) -> list | None:
    """Per-atom (dx, dy, dz): `mode` scaled so its largest atom moves `amplitude`."""
    mapped = _mode_rows(len(atoms), qm_atom_indices, mode)
    if mapped is None:
        return None
    indices, raw = mapped
    biggest = _largest_norm(raw)
    if biggest == 0.0:
        return None
    scale = amplitude / biggest
    result = [(0.0, 0.0, 0.0)] * len(atoms)
    for j, atom_index in enumerate(indices):
        x, y, z = raw[j]
        result[atom_index] = (x * scale, y * scale, z * scale)
    return result


def participation(atoms: list, qm_atom_indices: set, mode: NormalMode,
                  top: int | None = None) -> list | None:
    """Which atoms `mode` moves, largest first: `(ORCA atom, element, relative)`.

    It ranks the printed displacement pattern -- the vector `offsets` scales
    to draw the animation -- so `relative` is that atom's displacement over
    the largest one's, and the atom number is ORCA's index in the drawn
    structure. `None` when the mode fits neither `atoms` nor its QM subset,
    or when it moves nothing; `top`, when given, keeps the largest few."""
    mapped = _mode_rows(len(atoms), qm_atom_indices, mode)
    if mapped is None:
        return None
    indices, raw = mapped
    norms = [math.sqrt(x * x + y * y + z * z) for x, y, z in raw]
    biggest = max(norms, default=0.0)
    if biggest == 0.0:
        return None
    rows = []
    for j, norm in enumerate(norms):
        if norm == 0.0:
            continue
        atom = indices[j]
        rows.append((atom, atoms[atom][0], norm / biggest))
    rows.sort(key=lambda row: (-row[2], row[0]))
    return rows[:top] if top is not None else rows


@dataclass(frozen=True)
class Share:
    """Each region's part of a mode's total squared displacement."""
    qm_region: float
    host: float


def share(job: Job, mode: NormalMode, n_atoms: int) -> tuple:
    """The mode's squared-displacement split between the QM region and the host.

    Returns `(Share, None)` when the split is known, `(None, reason)` when the
    job is multilayer but the split cannot be taken -- its QM atoms are not
    known, or the printed mode covers only the QM region -- and `(None, None)`
    when the job is not multilayer at all, where no share is reported.

    The sum is over the printed vector's rows, `x² + y² + z²` per atom, and
    it counts every atom the mode covers, not a `--top` selection."""
    qm = job.qm_region()
    if not qm:
        if job.input is not None and job.input.multilayer:
            return None, "the job's QM atoms are not known"
        return None, None
    n_mode_atoms = len(mode.vector) // 3
    # The structure the mode is drawn on may be the printed QM block itself
    # (no whole-system xyz to read), so the test is against the system's own
    # size, not the drawn structure's.
    n_atoms = max(n_atoms, job.system_atoms() or 0)
    # A mode as large as the QM region is the whole system only when the
    # input says the system is that large: with the QM region first in the
    # atom list and no xyz to count, every other count is the QM block's own.
    if len(qm) == n_mode_atoms and (n_mode_atoms != n_atoms
                                    or job.declared_atoms() is None):
        return None, "the mode is printed on the QM region only"
    if n_mode_atoms != n_atoms:
        return None, (f"the mode covers {n_mode_atoms} of the system's {n_atoms} "
                      "atoms")
    total = 0.0
    qm_total = 0.0
    for atom in range(n_mode_atoms):
        x, y, z = mode.vector[3 * atom], mode.vector[3 * atom + 1], mode.vector[3 * atom + 2]
        squared = x * x + y * y + z * z
        total += squared
        if atom in qm:
            qm_total += squared
    if total == 0.0:
        return None, "the mode moves nothing"
    qm_fraction = qm_total / total
    return Share(qm_fraction, 1.0 - qm_fraction), None


def displaced(atoms: list, mode_offsets: list, sine: float) -> list:
    """`atoms` moved `sine` of the way along the offsets."""
    return [(el, x + sine * dx, y + sine * dy, z + sine * dz)
            for (el, x, y, z), (dx, dy, dz) in zip(atoms, mode_offsets)]


def displacement(atoms: list, qm_atom_indices: set, mode: NormalMode,
                 amplitude: float,
                 direction: float = 1.0) -> list | None:
    """Per-atom (dx, dy, dz) of the physical displacement along `mode`.

    ORCA's printed vector carries the mass weighting `1/sqrt(m_i)`, so each
    row is un-weighted (`dx_i = D_i / sqrt(m_i)`) before it is scaled so the
    largest-moving atom travels `amplitude` angstroms and signed by
    `direction` (`+1` or `-1`). Atoms the mode does not cover stay fixed.
    `None` when the mode fits neither `atoms` nor its QM subset, or moves
    nothing -- the same gate as `mode_geometry`."""
    mapped = _mode_rows(len(atoms), qm_atom_indices, mode)
    if mapped is None:
        return None
    indices, printed = mapped
    raw = []
    for j, (x, y, z) in enumerate(printed):
        mass = ATOMIC_MASSES.get(atoms[indices[j]][0].capitalize(), 1.0)
        factor = math.sqrt(mass) if mass > 0.0 else 1.0
        raw.append((x / factor, y / factor, z / factor))
    biggest = _largest_norm(raw)
    if biggest == 0.0:
        return None
    scale = direction * amplitude / biggest
    result = [(0.0, 0.0, 0.0)] * len(atoms)
    for j, atom_index in enumerate(indices):
        x, y, z = raw[j]
        result[atom_index] = (x * scale, y * scale, z * scale)
    return result


def phase_sine(elapsed_s: float, period_s: float = MODE_PERIOD_S) -> float:
    return math.sin(2.0 * math.pi * elapsed_s / period_s)
