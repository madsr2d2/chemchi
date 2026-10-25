"""`orcamon sites`: a job's candidate reacting atoms, by role and Fukui index.
Everything about this command lives here.

The job may be a draft that never ran. The bonds come from the SMILES on the
job's or an ancestor's `new:` Provenance line when that SMILES agrees with the
geometry's own bonds; otherwise RDKit perceives them from the geometry at the
job's charge. Each atom gets a role from `build/sites.py`'s one pattern table,
and each role's GFN2 condensed Fukui index from `xtb GEOMETRY --gfn 2 --vfukui`
in a fresh temporary folder that is deleted afterwards. That calculation is
analysis, not a job: nothing is written into the root.

RDKit is imported from `build/` only when the handler runs, so the CLI stays
standard-library-only at module level.
"""
from __future__ import annotations

import glob
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from ...core import draft, runner
from ...core.geometry import bonds
from ...core.resolve import ResolveError
from ...core.report import describe_point
from ..constants import EXIT_OK
from ._shared import (
    Address, Command, Result, UsageError, _load, _requested_point, _root_environment,
    geometry_address, job_argument, output, read_address, read_common,
)
from .dock import _charge_of

NAME = "sites"
HELP = "the candidate reacting atoms of a job, by role and Fukui index"
EXAMPLE = "orcamon sites partners/benzyl-alcohol"

# The one limit on the xtb calculation, as a module constant so a test can
# lower it in-process and reach the timeout it promises.
FUKUI_TIMEOUT_S = 30.0

# The rows of xtb's Fukui block: the 1-based atom index joined to its element,
# then f(+), f(-) and f(0). The header row and the closing dashed line do not
# match.
_FUKUI_ROW_RE = re.compile(
    r"^\s*(\d+)\s*([A-Za-z]{1,2})\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s*$")

# A `new: smiles …` Provenance line, which `new --smiles` writes and a draft
# copies. SMILES carry no spaces.
_NEW_SMILES_RE = re.compile(r"^#\s*orcamon new:\s*smiles\s+(\S+)", re.IGNORECASE)

# A CREST job's first line, or a draft's newest, naming the job it was
# derived from: the label ends at the ` · ` that starts the point's description.
_PARENT_RE = re.compile(r"^#\s*orcamon (?:crest job|draft):\s*(.+?)\s*(?:·|$)",
                        re.IGNORECASE)

# Any `new:` Provenance line, from a file or a SMILES: the start of a lineage.
_NEW_RE = re.compile(r"^#\s*orcamon new:", re.IGNORECASE)

# How many candidates of one role the text prints; --json lists them all.
TEXT_PER_ROLE = 5


def add_arguments(p) -> None:
    job_argument(p)
    address = p.add_mutually_exclusive_group()
    geometry_address(address, order=("point", "step"),
                     help_map={"step": "scan step (its last cycle)"})
    p.add_argument("--no-fukui", action="store_true",
                   help="skip the xtb Fukui calculation: list the roles, ordered by atom number")
    p.add_argument("--xtb", metavar="PATH",
                   help="the xtb binary (default: $ORCAMON_XTB, or the env file, "
                        "else xtb on PATH)")
    output(p, lines=False)


@dataclass(frozen=True)
class _Flags:
    """What `sites`' command line asks for, as plain values."""
    opts: object
    where: Address
    no_fukui: bool
    xtb: str | None


def _read(args) -> _Flags:
    return _Flags(opts=read_common(args), where=read_address(args),
                  no_fukui=args.no_fukui, xtb=args.xtb)


def _provenance_lines(job) -> list[str]:
    """The leading `#` lines of the text `job` keeps its provenance in: a
    draft's copy of its ancestors' lines, or a CREST job's `job.toml`, whose
    first line names the job it was derived from."""
    path = job.inp_path if job.state.program == "orca" else job.file
    if path is None:
        return []
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        return []
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("#"):
            break
        lines.append(stripped)
    return lines


def _provenance_smiles(job, opts, warnings) -> str | None:
    """The SMILES on the job's or an ancestor's leading `new: smiles …`
    Provenance line, or None. A draft copies its ancestors' lines, so a header
    holding any `new:` line holds its whole lineage. A header without one
    names its parent on its newest `crest job:` or `draft:` line -- a CREST
    job, an ORCA job derived from a CREST job, a `--like` draft -- and that
    parent is followed, by its exact label. When a named parent cannot be
    read, a warning says why the bonds come from the geometry."""
    seen: set[str] = set()
    while True:
        lines = _provenance_lines(job)
        for line in lines:
            match = _NEW_SMILES_RE.match(line)
            if match is not None:
                return match.group(1)
        if any(_NEW_RE.match(line) for line in lines):
            return None
        parents = (_PARENT_RE.match(line) for line in lines)
        parent = next((match.group(1) for match in parents if match is not None), None)
        if parent is None:
            return None
        if parent in seen:
            warnings.append(f"the job's lineage names {parent} again: "
                            "the bonds come from the geometry")
            return None
        seen.add(parent)
        try:
            found = _load(opts, parent, exclude=(glob.escape(job.label),))
        except ResolveError as exc:
            found, why = None, str(exc)
        else:
            # The label a writer recorded is exact; `resolve`'s substring match
            # would take a sibling whose label merely contains it.
            why = f"the job found is {found.label}, not {parent}"
        if found is None or found.label != parent:
            warnings.append(f"the job was derived from {parent}, whose Provenance "
                            f"line cannot be read ({why}): the bonds come from the "
                            "geometry")
            return None
        job = found


def _fukui(flags: _Flags, atoms: list, charge: int | None, mult: int | None,
           warnings: list) -> dict | None:
    """The GFN2 condensed Fukui indices, or None with a warning saying why.
    xtb runs on the geometry in a temporary folder, gas phase, and stops after
    FUKUI_TIMEOUT_S."""
    if charge is None or mult is None:
        warnings.append("the job's charge and multiplicity are not known: no Fukui indices")
        return None
    env_path, env = _root_environment(flags.opts)
    try:
        binary = runner.find_program("xtb", explicit=flags.xtb, env=env,
                                     env_file=env_path)
    except (runner.RunError, OSError) as exc:
        warnings.append(f"xtb is not available ({exc}): no Fukui indices")
        return None
    with tempfile.TemporaryDirectory(prefix="orcamon_fukui_") as scratch:
        geometry = Path(scratch) / "geometry.xyz"
        geometry.write_text(draft.xyz_text(atoms, "orcamon sites"))
        command = [str(binary), geometry.name, "--gfn", "2", "--vfukui",
                   "--chrg", str(charge), "--uhf", str(mult - 1)]
        try:
            done = subprocess.run(command, cwd=scratch, stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True,
                                  timeout=FUKUI_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            warnings.append(f"xtb did not finish within {FUKUI_TIMEOUT_S:g} s: "
                            "no Fukui indices")
            return None
        except OSError as exc:
            warnings.append(f"xtb could not be started ({exc}): no Fukui indices")
            return None
    if done.returncode != 0:
        warnings.append(f"xtb exited with status {done.returncode}: no Fukui indices")
        return None
    parsed = parse_fukui(done.stdout)
    if parsed is None:
        warnings.append("xtb printed no Fukui block: no Fukui indices")
        return None
    f_plus, f_minus, f_zero = parsed
    if len(f_plus) != len(atoms):
        warnings.append(f"xtb printed {len(f_plus)} Fukui values for {len(atoms)} atoms: "
                        "no Fukui indices")
        return None
    return {"method": "GFN2", "f_plus": f_plus, "f_minus": f_minus, "f_zero": f_zero}


def parse_fukui(text: str) -> tuple[list, list, list] | None:
    """xtb's Fukui block as three lists in atom order, or None when there is
    no block. The block starts at `Fukui functions:` and ends at its dashed
    line; the rows are 1-based, so index N is list position N-1."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines)
                  if line.strip().startswith("Fukui functions:")), None)
    if start is None:
        return None
    rows: dict[int, tuple] = {}
    for line in lines[start + 1:]:
        stripped = line.strip()
        if stripped and set(stripped) <= {"-"}:
            break
        match = _FUKUI_ROW_RE.match(line)
        if match is not None:
            rows[int(match.group(1)) - 1] = tuple(float(match.group(i))
                                                  for i in (3, 4, 5))
    if not rows:
        return None
    count = max(rows) + 1
    if set(rows) != set(range(count)):
        return None
    return (tuple(rows[i][0] for i in range(count)),
            tuple(rows[i][1] for i in range(count)),
            tuple(rows[i][2] for i in range(count)))


def _ranked(roles: dict, atoms: list, fukui: dict | None) -> list[dict]:
    """The candidate rows, grouped by role in ROLE_ORDER and, within a role,
    ordered by the index that fits it with ties by atom number. Without
    indices the order is by atom number and `index`/`rank` are null."""
    from ...build.sites import ROLE_INDEX, ROLE_ORDER

    rows = []
    for role in ROLE_ORDER:
        members = [(atom, environment) for (atom, found), environment in roles.items()
                   if found == role]
        if fukui is None:
            members.sort(key=lambda item: item[0])
            for atom, environment in members:
                rows.append({"atom": atom, "element": atoms[atom][0], "role": role,
                             "environment": environment, "index": None, "rank": None})
            continue
        values = fukui[ROLE_INDEX[role]]
        members.sort(key=lambda item: (-values[item[0]], item[0]))
        for rank, (atom, environment) in enumerate(members, 1):
            rows.append({"atom": atom, "element": atoms[atom][0], "role": role,
                         "environment": environment, "index": values[atom],
                         "rank": rank})
    return rows


def _index_label(role: str) -> str:
    from ...build.sites import ROLE_INDEX

    return {"f_minus": "f(-)", "f_plus": "f(+)", "f_zero": "f(0)"}[ROLE_INDEX[role]]


def _flexibility_line(flex: dict) -> str:
    rotatable = flex["rotatable_bonds"]
    bonds_text = f"{rotatable} rotatable bond{'s' if rotatable != 1 else ''}"
    rings = flex["flexible_rings"]
    if not rings:
        ring_text = "no flexible ring"
    else:
        sizes = ", ".join(str(len(ring)) for ring in rings)
        ring_text = f"{len(rings)} flexible ring{'s' if len(rings) != 1 else ''} ({sizes})"
    return f"rigid: {'yes' if flex['rigid'] else 'no'} · {bonds_text} · {ring_text}"


def _text(rows: list[dict], flex: dict | None, warnings: list) -> list[str]:
    from ...build.sites import ROLE_ORDER

    lines = []
    if flex is not None:
        lines.append(_flexibility_line(flex))
    if not rows:
        lines.append("no candidate reacting atoms")
    for role in ROLE_ORDER:
        group = [row for row in rows if row["role"] == role]
        if not group:
            continue
        lines.append(role)
        for row in group[:TEXT_PER_ROLE]:
            line = f"  {row['atom']} {row['element']}  {row['environment']}"
            if row["index"] is not None:
                line += (f"  {_index_label(role)} {row['index']:.3f}"
                         f"  #{row['rank']}")
            lines.append(line)
        if len(group) > TEXT_PER_ROLE:
            lines.append(f"  ... {len(group) - TEXT_PER_ROLE} more {role}")
    lines += [f"warning: {warning}" for warning in warnings]
    return lines


def handler(args, job) -> Result:
    """List a job's candidate reacting atoms: its roles from the one pattern
    table, each role's GFN2 Fukui index, and its flexibility. The job may be a
    draft that never ran."""
    flags = _read(args)
    point = _requested_point(job, flags.where)
    atoms = point.atoms
    charge, mult = _charge_of(job)
    warnings: list[str] = []

    try:
        from ...build import sites as chemistry
    except ImportError:
        raise UsageError("orcamon sites needs RDKit: pip install 'orcamon[build]'")

    mol = None
    bonds_from = None
    smiles = _provenance_smiles(job, flags.opts, warnings)
    if smiles is not None:
        try:
            candidate = chemistry.parse_smiles(smiles)
        except ValueError as exc:
            warnings.append(f"the SMILES on the new: line could not be read ({exc}): "
                            "the bonds come from the geometry")
        else:
            agrees, why = chemistry.agrees_with_geometry(candidate, atoms, bonds(atoms))
            if agrees:
                mol, bonds_from = candidate, "smiles"
            else:
                warnings.append(f"the SMILES on the new: line does not match the "
                                f"geometry ({why}): the bonds come from the geometry")
    if mol is None:
        try:
            mol = chemistry.molecule_from_atoms(atoms, 0 if charge is None else charge)
        except (ValueError, RuntimeError) as exc:
            warnings.append(f"the bonds cannot be perceived from the geometry at "
                            f"charge {charge}: {exc}")
        else:
            bonds_from = "geometry"

    found = chemistry.roles(mol) if mol is not None else {}
    flex = chemistry.flexibility(mol) if mol is not None else None
    fukui = None if flags.no_fukui else _fukui(flags, atoms, charge, mult, warnings)
    rows = _ranked(found, atoms, fukui)

    doc = {
        "job": job.label,
        "point": describe_point(point) or None,
        "atom_count": len(atoms),
        "charge": charge,
        "mult": mult,
        "bonds_from": bonds_from,
        "fukui": fukui,
        "sites": rows,
        "flexibility": flex,
        "warnings": warnings,
    }
    return Result(doc=doc, lines=_text(rows, flex, warnings), code=EXIT_OK, capped=False)


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True,
                  remote_refused=True)
