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
import math
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from ...core import draft, graph, runner
from ...core.edit import bonded_pairs
from ...core.geometry import bonds
from ...core.resolve import ResolveError
from ...core.report import describe_point
from ..constants import EXIT_OK
from ...core.parser import Program
from ._shared import (
    Kind,
    Address, Command, Result, UsageError, load_job, requested_point, root_environment,
    geometry_address, job_argument, output, read_address, read_common,
)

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

# The display cutoff for candidate forming pairs: long enough to cover a
# forming bond in this geometry, short enough to leave the background out. It
# is not a reaction rule.
PAIR_CUTOFF_A = 4.5
# The most pairs one group lists, so a large molecule cannot flood the context
# and one group's close contacts cannot hide the other group.
PAIR_CAP = 12


def add_arguments(p) -> None:
    job_argument(p)
    address = p.add_mutually_exclusive_group()
    geometry_address(address, order=("point", "step"),
                     help_map={"step": "scan step (its last cycle)"})
    p.add_argument("--no-fukui", action="store_true",
                   help="skip the xtb Fukui calculation: list the roles, ordered by atom number")
    p.add_argument("--pairs", action="store_true",
                   help=f"also list candidate forming pairs within {PAIR_CUTOFF_A:g} Å "
                        f"(at most {PAIR_CAP} per group), with each pair's distance and "
                        "the ring a formed bond would close")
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
    pairs: bool
    xtb: str | None


def _read(args) -> _Flags:
    return _Flags(opts=read_common(args), where=read_address(args),
                  no_fukui=args.no_fukui, pairs=args.pairs, xtb=args.xtb)


def _provenance_lines(job) -> list[str]:
    """The leading `#` lines of the text `job` keeps its provenance in: a
    draft's copy of its ancestors' lines, or a CREST job's `job.toml`, whose
    first line names the job it was derived from."""
    path = job.inp_path if job.state.program == Program.ORCA else job.file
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


def provenance_smiles(job, opts, warnings) -> str | None:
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
            found = load_job(opts, parent, exclude=(glob.escape(job.label),))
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
    env_path, env = root_environment(flags.opts)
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


def _ranked(roles: dict, atoms: list, fukui: dict | None,
            classes: dict, charges: dict) -> list[dict]:
    """The candidate rows, grouped by role in ROLE_ORDER and, within a role,
    ordered by the index that fits it with ties by atom number. An index at or
    below zero is no site: it sorts last in its role and carries no rank.
    Without indices the order is by atom number and `index`/`rank` are null.

    `classes` gives each atom's symmetry class and `charges` its formal
    charge; both come from the same molecule the roles do."""
    from ...build.sites import ROLE_INDEX, ROLE_ORDER

    rows = []
    for role in ROLE_ORDER:
        members = [(atom, environment) for (atom, found), environment in roles.items()
                   if found == role]
        if fukui is None:
            members.sort(key=lambda item: item[0])
            for atom, environment in members:
                rows.append({"atom": atom, "element": atoms[atom][0], "role": role,
                             "environment": environment, "class": classes.get(atom),
                             "charge": charges.get(atom), "index": None, "rank": None})
            continue
        values = fukui[ROLE_INDEX[role]]
        real = sorted((item for item in members if values[item[0]] > 0),
                      key=lambda item: (-values[item[0]], item[0]))
        absent = sorted((item for item in members if values[item[0]] <= 0),
                        key=lambda item: item[0])
        for rank, (atom, environment) in enumerate(real, 1):
            rows.append({"atom": atom, "element": atoms[atom][0], "role": role,
                         "environment": environment, "class": classes.get(atom),
                         "charge": charges.get(atom), "index": values[atom],
                         "rank": rank})
        for atom, environment in absent:
            rows.append({"atom": atom, "element": atoms[atom][0], "role": role,
                         "environment": environment, "class": classes.get(atom),
                         "charge": charges.get(atom), "index": values[atom],
                         "rank": None})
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


def _provenance_line(bonds_from: str | None, fukui: dict | None) -> str:
    """The one line saying which method, phase and geometry the indices
    belong to, and where the bonds came from. `--no-fukui`, or a calculation
    that failed, says they were not computed."""
    method = ("GFN2 gas phase, this geometry" if fukui is not None
              else "not computed")
    return f"fukui: {method} · bonds: {bonds_from or 'none'}"


def _class_notes(rows: list[dict]) -> list[str]:
    """One line per class with more than one atom among the rows the text
    prints: the class's atoms in descending number, so its name (the smallest atom) comes last."""
    from ...build.sites import ROLE_ORDER

    printed: set[int] = set()
    for role in ROLE_ORDER:
        group = [row for row in rows if row["role"] == role]
        printed.update(row["atom"] for row in group[:TEXT_PER_ROLE])
    shared: dict = {}
    for row in rows:
        if row["atom"] in printed:
            shared.setdefault(row["class"], set()).add(row["atom"])
    return [
        f"class {name}: "
        + ", ".join(str(atom) for atom in sorted(atoms, reverse=True))
        + " — one site; the indices differ only in this geometry; the pool "
          "decides reachability"
        for name, atoms in sorted(shared.items()) if len(atoms) > 1]


def _ring_size(adjacency: dict, first: int, second: int) -> int | None:
    """The number of atoms on the shortest path between `first` and `second`
    in the bond graph -- the ring a formed bond would close -- or None when
    the two are in different fragments."""
    previous = {first: None}
    queue = [first]
    while queue:
        node = queue.pop(0)
        if node == second:
            break
        for neighbour in adjacency.get(node, ()):
            if neighbour not in previous:
                previous[neighbour] = node
                queue.append(neighbour)
    if second not in previous:
        return None
    size, node = 0, second
    while node is not None:
        size += 1
        node = previous[node]
    return size


def _pairs(roles: dict, atoms: list, bond_list: list[tuple[int, int]]) -> list[dict]:
    """The candidate forming pairs within PAIR_CUTOFF_A, excluding bonded
    pairs, sorted by distance and then atom number, capped at PAIR_CAP per
    group. A nucleophile (strong or weak) forming a bond to an electrophile,
    and an H donor forming one to an H acceptor, are the two groups."""
    role_atoms: dict = {}
    for (atom, role), _environment in roles.items():
        role_atoms.setdefault(atom, set()).add(role)
    bonded = {tuple(sorted(pair)) for pair in bond_list}
    adjacency: dict = {}
    for first, second in bond_list:
        adjacency.setdefault(first, []).append(second)
        adjacency.setdefault(second, []).append(first)
    groups = (
        ("nucleophile -> electrophile",
         {"strong nucleophile", "weak nucleophile"}, {"electrophile"}),
        ("H donor -> H acceptor", {"H donor"}, {"H acceptor"}),
    )
    candidates = []
    for group, first_roles, second_roles in groups:
        first_atoms = sorted(atom for atom, found in role_atoms.items()
                             if found & first_roles)
        second_atoms = sorted(atom for atom, found in role_atoms.items()
                              if found & second_roles)
        for first in first_atoms:
            for second in second_atoms:
                if first == second or tuple(sorted((first, second))) in bonded:
                    continue
                distance = math.dist(atoms[first][1:], atoms[second][1:])
                if distance > PAIR_CUTOFF_A:
                    continue
                candidates.append((distance, first, second, group))
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    # The cap is each group's, so a group of close contacts cannot push the
    # other group out of the block; the kept pairs stay in the one order.
    kept = [item for group, _first_roles, _second_roles in groups
            for item in [entry for entry in candidates if entry[3] == group][:PAIR_CAP]]
    kept.sort(key=lambda item: (item[0], item[1], item[2]))
    return [
        {"group": group,
         "first": [first, atoms[first][0]],
         "second": [second, atoms[second][0]],
         "distance_a": distance,
         "ring": _ring_size(adjacency, first, second)}
        for distance, first, second, group in kept
    ]


def _pair_lines(pairs: list[dict]) -> list[str]:
    """The opt-in pair block: two group headings and one line per pair, with
    the distance in this geometry and the ring a formed bond would close."""
    lines = [f"forming pairs within {PAIR_CUTOFF_A:g} Å"]
    for group in ("nucleophile -> electrophile", "H donor -> H acceptor"):
        members = [entry for entry in pairs if entry["group"] == group]
        if not members:
            continue
        lines.append(f"  {group}")
        for entry in members:
            ring = "no ring" if entry["ring"] is None else f"{entry['ring']}-membered"
            lines.append(f"    {entry['first'][0]} {entry['first'][1]} -> "
                         f"{entry['second'][0]} {entry['second'][1]}  "
                         f"{entry['distance_a']:.2f} A  {ring}")
    if len(lines) == 1:
        lines.append("  none")
    return lines


def _text(rows: list[dict], flex: dict | None, warnings: list,  # noqa: PLR0913
          provenance: str, class_notes: list[str],
          pair_lines: list[str] | None = None) -> list[str]:
    from ...build.sites import ROLE_ORDER

    lines = []
    if flex is not None:
        lines.append(_flexibility_line(flex))
    lines.append(provenance)
    if not rows:
        lines.append("no candidate reacting atoms")
    for role in ROLE_ORDER:
        group = [row for row in rows if row["role"] == role]
        if not group:
            continue
        lines.append(role)
        for row in group[:TEXT_PER_ROLE]:
            line = (f"  {row['atom']} {row['element']}  {row['environment']}  "
                    f"charge {row['charge']}  class {row['class']}")
            if row["index"] is not None:
                if row["rank"] is None:
                    line += f"  no site ({_index_label(role)} {row['index']:.3f})"
                else:
                    line += (f"  {_index_label(role)} {row['index']:.3f}"
                             f"  #{row['rank']}")
            lines.append(line)
        if len(group) > TEXT_PER_ROLE:
            lines.append(f"  ... {len(group) - TEXT_PER_ROLE} more {role}")
    lines += class_notes
    lines += pair_lines or []
    lines += [f"warning: {warning}" for warning in warnings]
    return lines


def handler(args, job) -> Result:
    """List a job's candidate reacting atoms: its roles from the one pattern
    table, each role's GFN2 Fukui index, and its flexibility. The job may be a
    draft that never ran."""
    flags = _read(args)
    point = requested_point(job, flags.where)
    atoms = point.atoms
    charge, mult = job.charge_and_mult()
    warnings: list[str] = []

    try:
        from ...build import sites as chemistry
    except ImportError:
        raise UsageError("orcamon sites needs RDKit: pip install 'orcamon[build]'")

    mol = None
    bonds_from = None
    smiles = provenance_smiles(job, flags.opts, warnings)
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
    # The class is the atom's orbit in the geometry's bond graph, named by
    # its smallest atom: the same rule the enumeration's `classes` use, over
    # the same `bonded_pairs(atoms)` the set file records. The orbit search is
    # the slowest step on a large molecule and only labels rows, so it runs
    # only when a role found a row to label.
    bond_list = bonded_pairs(atoms)
    orbits = (graph.orbits(graph.graph(
        [atom[0] for atom in atoms], [(i, j, "") for i, j in bond_list]))
        if found else [])
    classes = dict(enumerate(orbits))
    charges = ({atom.GetIdx(): atom.GetFormalCharge() for atom in mol.GetAtoms()}
               if mol is not None else {})
    rows = _ranked(found, atoms, fukui, classes, charges)
    listed: dict = {}
    for row in rows:
        listed.setdefault(row["class"], set()).add(row["atom"])
    classes_doc = {name: sorted(atoms_) for name, atoms_ in sorted(listed.items())}
    pair_doc = _pairs(found, atoms, bond_list) if flags.pairs else []

    doc = {
        "job": job.label,
        "point": describe_point(point) or None,
        "atom_count": len(atoms),
        "charge": charge,
        "mult": mult,
        "bonds_from": bonds_from,
        "fukui": fukui,
        "sites": rows,
        "classes": classes_doc,
        "pairs": pair_doc,
        "flexibility": flex,
        "warnings": warnings,
    }
    return Result(doc=doc, lines=_text(rows, flex, warnings,
                                      _provenance_line(bonds_from, fukui),
                                      _class_notes(rows),
                                      _pair_lines(pair_doc) if flags.pairs else None),
                  code=EXIT_OK, kind=Kind.UNCAPPED)


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True,
                  remote_refused=True)
