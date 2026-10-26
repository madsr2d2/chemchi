"""The procedure arm: the reaction workflow's runs, its plan and its lines.

The arm plays `reaction.md`'s steps: the partner drafts, the conformer
searches, the docking job, and each encounter complex's chain through the
optimisation, the coarse and fine scans, the TS and its gate, the NEB-TS
fallback, duplicates, the IRC and the endpoints. This module holds the plan
and the step machine; the dry mode prints the lines it decides from the set
and from a tree's finished jobs.

Standard library only, like the rest of the runner. The drafts are written
and read with the arm's own `orcamon` (which needs RDKit for `new --smiles`
and `sites`); no ORCA, xtb or CREST binary is started.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import threading
from pathlib import Path

from . import cgr, listing

# orcamon's own rule and table (`orcamon.core.geometry`): a bond is under 1.2
# times the sum of the two covalent radii (Cordero 2008), 1.0 A between two
# hydrogens. `test_the_benchmark_reads_bonds_like_connectivity` holds this
# reading equal to `connectivity --list --json`'s `current`.
COVALENT_RADII = {
    "H": 0.31, "He": 0.28, "Li": 1.28, "Be": 0.96, "B": 0.84, "C": 0.76, "N": 0.71,
    "O": 0.66, "F": 0.57, "Ne": 0.58, "Na": 1.66, "Mg": 1.41, "Al": 1.21, "Si": 1.11,
    "P": 1.07, "S": 1.05, "Cl": 1.02, "Ar": 1.06, "K": 2.03, "Ca": 1.76, "Sc": 1.70,
    "Ti": 1.60, "V": 1.53, "Cr": 1.39, "Mn": 1.39, "Fe": 1.32, "Co": 1.26, "Ni": 1.24,
    "Cu": 1.32, "Zn": 1.22, "Ga": 1.22, "Ge": 1.20, "As": 1.19, "Se": 1.20, "Br": 1.20,
    "Kr": 1.16, "Rb": 2.20, "Sr": 1.95, "Y": 1.90, "Zr": 1.75, "Nb": 1.64, "Mo": 1.54,
    "Tc": 1.47, "Ru": 1.46, "Rh": 1.42, "Pd": 1.39, "Ag": 1.45, "Cd": 1.44, "In": 1.42,
    "Sn": 1.39, "Sb": 1.39, "Te": 1.38, "I": 1.39, "Xe": 1.40, "Cs": 2.44, "Ba": 2.15,
    "La": 2.07, "Ce": 2.04, "Pr": 2.03, "Nd": 2.01, "Pm": 1.99, "Sm": 1.98, "Eu": 1.98,
    "Gd": 1.96, "Tb": 1.94, "Dy": 1.92, "Ho": 1.92, "Er": 1.89, "Tm": 1.90, "Yb": 1.87,
    "Lu": 1.87, "Hf": 1.75, "Ta": 1.70, "W": 1.62, "Re": 1.51, "Os": 1.44, "Ir": 1.41,
    "Pt": 1.36, "Au": 1.36, "Hg": 1.32, "Tl": 1.45, "Pb": 1.46, "Bi": 1.48, "Po": 1.40,
    "At": 1.50, "Rn": 1.50,
}
BOND_TOLERANCE = 1.2
H_H_BOND = 1.0

REACTED_WITHIN = 0.3
COARSE_STEPS = 16
FINE_STEPS = 11
FRAMES = 50
MAX_ITER = 400       # the optimised EC's %geom MaxIter, which every later draft keeps
ONE_ENERGY = 0.4      # kJ/mol, the duplicate's energy
ONE_FREQUENCY = 5.0   # cm-1, the duplicate's imaginary frequency
ONE_DISTANCE = 0.02   # A, the duplicate's pair distance
LOWEST_GUEST_POINTS = 3

HARTREE_KJ = 2625.5


class ArmError(Exception):
    """The arm cannot plan a run: a draft it refused, or a tree it cannot
    read."""


# --------------------------------------------------------------------------
# Atoms and bonds
# --------------------------------------------------------------------------

def bond_pairs(atoms) -> list:
    """Every bond of a geometry by orcamon's rule, as (i, j) with i < j."""
    found = []
    for i in range(len(atoms)):
        e1, x1, y1, z1 = atoms[i]
        if e1 not in COVALENT_RADII:
            continue
        for j in range(i + 1, len(atoms)):
            e2, x2, y2, z2 = atoms[j]
            if e2 not in COVALENT_RADII:
                continue
            limit = bond_limit(e1, e2)
            if math.dist((x1, y1, z1), (x2, y2, z2)) < limit:
                found.append((i, j))
    return found


def bond_limit(one: str, other: str) -> float:
    """The longest distance orcamon reads as a bond between these elements."""
    if one == "H" and other == "H":
        return H_H_BOND
    return BOND_TOLERANCE * (COVALENT_RADII[one] + COVALENT_RADII[other])


def parse_xyz(text: str) -> list:
    lines = text.splitlines()
    try:
        count = int(lines[0])
    except (ValueError, IndexError):
        raise ArmError("no atom count on the geometry's first line") from None
    atoms = []
    for line in lines[2:2 + count]:
        parts = line.split()
        if len(parts) < 4:
            raise ArmError(f"a geometry line is short: {line!r}")
        try:
            atoms.append((parts[0], float(parts[1]), float(parts[2]), float(parts[3])))
        except ValueError:
            raise ArmError(f"a geometry line is not numbers: {line!r}") from None
    if len(atoms) != count:
        raise ArmError(f"the geometry says {count} atoms and holds {len(atoms)}")
    return atoms


def graph_of(elements, bonds) -> "cgr.Graph":
    edges = {index: {} for index in range(len(elements))}
    for one, other in bonds:
        edges[one][other] = ""
        edges[other][one] = ""
    return cgr.Graph(elements, edges)


# --------------------------------------------------------------------------
# Cores
# --------------------------------------------------------------------------

def physical_cores() -> int:
    """The machine's physical core count, as `reaction.md` reads it from
    `lscpu`: cores per socket times sockets."""
    try:
        text = subprocess.run(["lscpu"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return max(1, (os.cpu_count() or 2) // 2)
    cores = sockets = None
    for line in text.splitlines():
        key, _, value = line.partition(":")
        if key.strip().startswith("Core(s) per socket"):
            cores = int(value.strip() or 0) or None
        elif key.strip().startswith("Socket(s)"):
            sockets = int(value.strip() or 0) or None
    if cores and sockets:
        return cores * sockets
    return max(1, (os.cpu_count() or 2) // 2)


def pal_value(cores: int, chains: int) -> int | None:
    """`PALn` for `chains` chains on `cores` cores: the cores divided between
    them, rounded down to a value ORCA has a keyword for (2 to 8, 16, 32,
    64); below 2, none."""
    per = cores // max(1, chains)
    if per < 2:
        return None
    for option in (64, 32, 16, 8):
        if per >= option:
            return option
    return int(per)


def pal_keyword(cores: int, chains: int) -> str:
    value = pal_value(cores, chains)
    return f" PAL{value}" if value is not None else ""


# --------------------------------------------------------------------------
# The runs
# --------------------------------------------------------------------------

def pair_graph(entry: dict):
    """The reactant pair's graph: both partners' atoms and every bond the
    reactant complex holds (kept or broken)."""
    atoms = sorted(entry["atoms"], key=lambda atom: atom["map"])
    index = {atom["map"]: position for position, atom in enumerate(atoms)}
    bonds = [(index[bond["atoms"][0]], index[bond["atoms"][1]])
             for bond in entry["bonds"] if bond["state"] != cgr.FORMED]
    return graph_of([atom["element"] for atom in atoms], bonds), atoms


class _Classes:
    """The symmetry classes of each reactant pair, computed once on the first
    entry of the pair and mapped onto every other entry's numbering: an entry
    of the same pair is the same molecule in another numbering."""

    def __init__(self):
        self._pairs = {}

    def classes(self, entry) -> dict:
        key = entry["pair_key"]
        if key not in self._pairs:
            graph, atoms = pair_graph(entry)
            self._pairs[key] = (graph, [atom["map"] for atom in atoms],
                                cgr.orbits(graph))
        graph, maps, classes = self._pairs[key]
        mine, mine_atoms = pair_graph(entry)
        mine_maps = [atom["map"] for atom in mine_atoms]
        if len(mine) != len(graph):
            raise ArmError(f"{entry['id']}: the pair's reactant graphs differ in size")
        found = cgr.mapping(mine, graph)
        if found is None:
            raise ArmError(f"{entry['id']}: the pair's reactant graphs differ")
        return {mine_maps[i]: classes[found[i]] for i in range(len(mine_maps))}


def runs(document: dict, wanted=None) -> list:
    """The in-scope entries grouped into runs, keyed by the reactant pair and
    the unordered pair of the forming bond's two symmetry classes."""
    grouping = _Classes()
    found, by_key = [], {}
    for entry in document["entries"]:
        if entry["scope"] != listing.IN_SCOPE:
            continue
        classes = grouping.classes(entry)
        for bond in entry["forming_bonds"]:
            pair = tuple(sorted((classes[bond[0]], classes[bond[1]])))
            key = (entry["pair_key"], pair)
            if key not in by_key:
                by_key[key] = {"pair_key": entry["pair_key"],
                               "smiles": list(entry["smiles"]),
                               "classes": list(pair),
                               "bond": list(bond),
                               "entry": entry["id"],
                               "serves": []}
                found.append(by_key[key])
            by_key[key]["serves"].append(entry["id"])
    for run in found:
        run["serves"] = list(dict.fromkeys(run["serves"]))
    if wanted:
        wanted = set(wanted)
        found = [run for run in found if wanted & set(run["serves"])]
    for number, run in enumerate(found, 1):
        run["number"] = number
    return found


# --------------------------------------------------------------------------
# Drafts
# --------------------------------------------------------------------------

class Draft:
    """One partner's draft: what `new --smiles` wrote, its geometry's bonds
    and what `sites --no-fukui` says of its flexibility."""

    def __init__(self, name, smiles, charge, mult, atoms, bonds, rigid):
        self.name = name
        self.smiles = smiles
        self.charge = charge
        self.mult = mult
        self.atoms = atoms
        self.bonds = bonds
        self.rigid = rigid

    @property
    def count(self) -> int:
        return len(self.atoms)


class Drafts:
    """The arm's drafts, written with its own `orcamon` and cached by SMILES,
    so runs that share a partner write it once."""

    def __init__(self, arm, scratch: Path):
        self.arm = arm
        self.scratch = Path(scratch)
        self._cache = {}

    def _run(self, tree: Path, *argv):
        return subprocess.run([str(self.arm.bin / "orcamon"), *argv], cwd=tree,
                              env=self.arm.check_env(tree), capture_output=True,
                              text=True, timeout=180)

    def get(self, smiles: str, name: str) -> Draft:
        if smiles in self._cache:
            return self._cache[smiles]
        cache = self.scratch / "drafts" / f"draft-{len(self._cache)}"
        (cache / "partners").mkdir(parents=True, exist_ok=True)
        built = self._run(cache, "new", "--smiles", smiles, "--no-focus",
                          "--draft", f"partners/{name}")
        if built.returncode != 0:
            raise ArmError(f"new --smiles {smiles!r} was refused: "
                           f"{(built.stdout + built.stderr).strip()[-300:]}")
        draft = self.read(cache, name, smiles)
        self._cache[smiles] = draft
        return draft

    def read(self, tree: Path, name: str, smiles: str) -> Draft:
        job = f"partners/{name}"
        try:
            atoms = parse_xyz((Path(tree) / job / "job.xyz").read_text())
        except OSError:
            raise ArmError(f"{job}: no geometry was written") from None
        shown = self._run(Path(tree), "input", job, "--json")
        try:
            data = (json.loads(shown.stdout).get("input") or {})
        except ValueError:
            raise ArmError(f"{job}: its charge and multiplicity cannot be read") from None
        sites = self._run(Path(tree), "sites", job, "--no-fukui", "--json")
        try:
            flexibility = json.loads(sites.stdout).get("flexibility") or {}
        except ValueError:
            flexibility = {}
        return Draft(name, smiles, data.get("charge"), data.get("mult"), atoms,
                     bond_pairs(atoms), bool(flexibility.get("rigid")))

    def ensure(self, tree: Path, name: str, smiles: str) -> Draft:
        tree = Path(tree)
        if not (tree / "partners" / name / "job.inp").is_file():
            built = self._run(tree, "new", "--smiles", smiles, "--no-focus",
                              "--draft", f"partners/{name}")
            if built.returncode != 0:
                raise ArmError(f"new --smiles {smiles!r} was refused: "
                               f"{(built.stdout + built.stderr).strip()[-300:]}")
        return self.read(tree, name, smiles)


# --------------------------------------------------------------------------
# Reading a tree
# --------------------------------------------------------------------------

class View:
    """One run's tree, read through the arm's `orcamon`."""

    def __init__(self, reader):
        self.reader = reader
        self.tree = Path(reader.tree)

    def exists(self, job: str) -> bool:
        folder = self.tree / job
        return folder.is_dir() and any((folder / name).is_file()
                                       for name in ("job.inp", "job.toml", "job.xtb"))

    def status(self, job: str) -> str:
        if not self.exists(job):
            return "absent"
        document = self.reader.json("show", job, "--json")
        return ((document or {}).get("job") or {}).get("status") or "absent"

    def finished(self, job: str) -> bool:
        return self.status(job) == "finished"

    def input_text(self, job: str) -> str:
        try:
            return (self.tree / job / "job.inp").read_text()
        except OSError:
            return ""

    def ec_atoms(self, job: str = "ec"):
        found = re.search(r"^#\s*EC atoms:\s*(\d+)\s+(\d+)", self.input_text(job),
                          re.MULTILINE)
        return (int(found.group(1)), int(found.group(2))) if found else None

    def scan(self, job: str) -> list:
        document = self.reader.json("energies", job, "--json")
        return (document or {}).get("rows") or []

    def measure(self, job: str, one: int, other: int, point=None):
        argv = ["measure", job, str(one), str(other)]
        if point is not None:
            argv += ["--point", str(point)]
        document = self.reader.json(*argv, "--json")
        return None if document is None else document.get("value")

    def energy(self, job: str):
        rows = self.scan(job)
        return rows[-1].get("energy_eh") if rows else None

    def imaginary(self, job: str):
        return self.reader.imaginary(job)

    def max_row(self, job: str):
        """The highest point, when it is neither the first nor the last: the
        coarse barrier's rule."""
        top = self.top_row(job)
        rows = self.scan(job)
        if top is None or top[0] in (0, len(rows) - 1):
            return None
        return top[1]

    def top_row(self, job: str):
        """(position, row) of the highest point, edge or not: `energies --json`
        marks it `max`; a job whose rows carry no mark takes the highest
        energy. None when the job has no rows."""
        rows = self.scan(job)
        for position, row in enumerate(rows):
            if row.get("max"):
                return position, row
        if not rows:
            return None
        position = max(range(len(rows)),
                       key=lambda index: rows[index].get("energy_eh") or 0.0)
        return position, rows[position]

    def coordinate(self, job: str, step: int):
        for row in self.scan(job):
            if row.get("step") == step:
                return row.get("coordinate")
        return None

    def docker_structure(self, job: str = "ec"):
        done = self.reader.command("energies", job)
        found = re.search(r"(\S+)\s+is\s+(?:structure|guest)\s+(\d+)", done.stdout or "")
        return int(found.group(2)) if found else None


# --------------------------------------------------------------------------
# The plan
# --------------------------------------------------------------------------

def clean(line: str) -> str:
    return " ".join(line.split())


def keywords(run_type: str, pal: str) -> str:
    line = "! XTB" + (f" {run_type}" if run_type else "") + pal
    return f"'{line}'"


class Plan:
    """One run's plan: the lines each step would run, decided from the set and
    the tree. A value the tree has not given yet is a named placeholder."""

    def __init__(self, run: dict, entry: dict, drafts: dict, view, cores: int,
                 timeout=None):
        self.run = run
        self.entry = entry
        self.drafts = drafts
        self.view = view
        self.cores = cores
        # A step's wait limit: its named placeholder in the dry mode, the
        # run's remaining wall-clock seconds in a real run.
        self.timeout = timeout or (lambda name: name)
        self.host, self.guest = self._host_guest()
        self.host_atom, self.guest_atom = self._reacting_atoms()
        self.end = (COVALENT_RADII[drafts[self.host].atoms[self.host_atom][0]]
                    + COVALENT_RADII[drafts[self.guest].atoms[self.guest_atom][0]])
        self.points = self._guest_points()
        self.ecs = len(self.points.split(",")) if self.points else 1
        self.pal = pal_keyword(cores, self.ecs)

    # -- who docks what ---------------------------------------------------

    def _host_guest(self):
        a, b = self.drafts["A"], self.drafts["B"]
        conformers = {"A": self._conformers("A"), "B": self._conformers("B")}
        if conformers["A"] != conformers["B"]:
            return ("B", "A") if conformers["A"] > conformers["B"] else ("A", "B")
        if a.count != b.count:
            return ("B", "A") if a.count > b.count else ("A", "B")
        return "A", "B"

    def _conformers(self, name: str) -> int:
        draft = self.drafts[name]
        if draft.rigid:
            return 1
        if self.view is not None and self.view.finished(f"crest/{name}"):
            return len(self.view.scan(f"crest/{name}")) or 1
        return LOWEST_GUEST_POINTS

    def _guest_points(self):
        if self.drafts[self.guest].rigid:
            return None
        count = self._conformers(self.guest)
        if count <= 1:
            return None
        return ",".join(str(point) for point in range(1, min(count,
                                                             LOWEST_GUEST_POINTS) + 1))

    def _reacting_atoms(self):
        """The forming bond mapped into each draft's own numbering."""
        bond = self.run["bond"]
        partner_of = {atom["map"]: atom["partner"] for atom in self.entry["atoms"]}
        on = {partner_of[bond[0]]: bond[0], partner_of[bond[1]]: bond[1]}
        atoms = {}
        for name, partner in (("A", 0), ("B", 1)):
            atoms[name] = self._mapped_atom(partner, on[partner], name)
        return atoms[self.host], atoms[self.guest]

    def _mapped_atom(self, partner: int, map_number: int, name: str) -> int:
        draft = self.drafts[name]
        atoms = [atom for atom in sorted(self.entry["atoms"], key=lambda a: a["map"])
                 if atom["partner"] == partner]
        index = {atom["map"]: position for position, atom in enumerate(atoms)}
        bonds = [(index[bond["atoms"][0]], index[bond["atoms"][1]])
                 for bond in self.entry["bonds"]
                 if bond["state"] != cgr.FORMED and bond["atoms"][0] in index
                 and bond["atoms"][1] in index]
        found = cgr.mapping(graph_of([atom["element"] for atom in atoms], bonds),
                            graph_of([atom[0] for atom in draft.atoms], draft.bonds))
        if found is None:
            raise ArmError(f"{self.entry['id']}: partner {partner} does not match its draft")
        if map_number not in index or index[map_number] >= len(found):
            raise ArmError(f"{self.entry['id']}: the forming bond's atom is not in "
                           f"partner {partner}")
        return found[index[map_number]]

    # -- the values the tree gives ---------------------------------------

    def dock_job(self, name: str) -> str:
        """The job the partner is docked from: its CREST job when it is
        flexible, its step-1 draft when it is rigid (`reaction.md`)."""
        return f"partners/{name}" if self.drafts[name].rigid else f"crest/{name}"

    def docked(self):
        if self.view is None or not self.view.finished("ec"):
            return None
        return self.view.ec_atoms("ec") or (self.host_atom,
                                            self.drafts[self.host].count + self.guest_atom)

    def opt_point(self, number: int) -> str:
        if self.points:
            return str(number)
        if self.view is not None and self.view.finished("ec"):
            found = self.view.docker_structure("ec")
            return str(found) if found is not None else "P"
        return "P"

    def fine_window(self, ec: str):
        """(K, START, END) from the coarse scan's maximum: START at
        M-1, END at M+1, K = M-1."""
        if self.view is None:
            return "K", "START", "END"
        row = self.view.max_row(f"{ec}/scan/coarse")
        if row is None:
            return "K", "START", "END"
        step = row.get("step")
        start = self.view.coordinate(f"{ec}/scan/coarse", step - 1)
        end = self.view.coordinate(f"{ec}/scan/coarse", step + 1)
        if start is None or end is None:
            return "K", "START", "END"
        return str(step - 1), f"{start:.4f}", f"{end:.4f}"

    def ts_step(self, ec: str, job: str) -> str:
        top = self.view.top_row(job) if self.view is not None else None
        return str(top[1].get("step")) if top is not None else "N"

    def irc_points(self, ec: str, ts_job: str):
        """(RC point, PC point): the IRC end where the pair is farther apart
        is the reactant side."""
        if self.view is None or not self.view.finished(f"{ts_job}/irc"):
            return "IRC_RC_POINT", "IRC_PC_POINT"
        rows = self.view.scan(f"{ts_job}/irc")
        if not rows:
            return "IRC_RC_POINT", "IRC_PC_POINT"
        ec_i, ec_j = self.docked() or (self.host_atom, 0)
        ends = []
        for row in (rows[0], rows[-1]):
            point = row.get("point", row.get("step"))
            value = self.view.measure(f"{ts_job}/irc", ec_i, ec_j, point=point)
            if value is not None and point is not None:
                ends.append((value, point))
        if len(ends) != 2:
            return "IRC_RC_POINT", "IRC_PC_POINT"
        ends.sort(reverse=True)
        return str(ends[0][1]), str(ends[1][1])

    def mode_of(self, job: str):
        imaginary = self.view.imaginary(job) if self.view is not None else None
        if imaginary:
            return str(imaginary[0]["mode"])
        return "MODE"


# --------------------------------------------------------------------------
# The lines of one chain
# --------------------------------------------------------------------------

def render_plan(plan: Plan) -> list:
    """Every line the run would still run, from a tree's finished jobs: the
    steps the tree has finished are left out, and a value the tree has not
    given is a placeholder. Each encounter complex shows its own next step,
    since the chains run together."""
    return _plan_prefix(plan) + _chain_from_tree(plan)


def render_plan_full(plan: Plan) -> list:
    """Every line the run would run, from the set alone: the first step's
    real values and the later steps' with named placeholders."""
    lines = _plan_prefix(plan)
    ec_i, ec_j = plan.host_atom, plan.drafts[plan.host].count + plan.guest_atom
    for number in range(1, plan.ecs + 1):
        ec = f"ec-{number}"
        lines.append(f"mkdir -p {ec}/scan")
        lines.append(f"orcamon derive ec --point {plan.opt_point(number)} "
                     f"--keywords {keywords('Opt', plan.pal)} --no-focus --draft {ec}/opt")
        lines.append(f"# the draft's %geom block: MaxIter {MAX_ITER}")
        lines.append(f"orcamon run {ec}/opt --no-focus")
        lines.append(f"orcamon wait {ec}/opt --until done --timeout {plan.timeout('OPT_TIMEOUT')}")
        lines.append(f"orcamon derive {ec}/opt --scan-distance {ec_i} {ec_j} "
                     f"{plan.end:.4f} {COARSE_STEPS} --keywords {keywords('Opt', plan.pal)} "
                     f"--no-focus --draft {ec}/scan/coarse")
        lines.append(f"orcamon run {ec}/scan/coarse --no-focus")
        lines.append(f"orcamon wait {ec}/scan/coarse --until done --timeout {plan.timeout('SCAN_TIMEOUT')}")
        k, start, end = plan.fine_window(ec)
        lines.append(f"orcamon derive {ec}/scan/coarse --step {k} --scan-from {start} "
                     f"--scan-distance {ec_i} {ec_j} {end} {FINE_STEPS} "
                     f"--keywords {keywords('Opt', plan.pal)} --no-focus "
                     f"--draft {ec}/scan/fine")
        lines.append(f"orcamon run {ec}/scan/fine --no-focus")
        lines.append(f"orcamon wait {ec}/scan/fine --until done --timeout {plan.timeout('SCAN_TIMEOUT')}")
        lines.append(f"orcamon derive {ec}/scan/fine --step N "
                     f"--keywords {keywords('OptTS Freq', plan.pal)} --no-focus "
                     f"--draft {ec}/ts")
        lines.append(f"orcamon run {ec}/ts --no-focus")
        lines.append(f"orcamon wait {ec}/ts --until done --timeout {plan.timeout('TS_TIMEOUT')}")
        lines.append(f"# the draft's %geom block: Calc_Hess true, "
                     f"TS_Active_Atoms {ec_i} {ec_j} end")
        lines.append(f"orcamon derive {ec}/scan/coarse --step {COARSE_STEPS} "
                     f"--keywords {keywords('Opt', plan.pal)} --no-focus "
                     f"--draft {ec}/scan/end-opt")
        lines.append(f"orcamon run {ec}/scan/end-opt --no-focus")
        lines.append(f"orcamon wait {ec}/scan/end-opt --until done --timeout {plan.timeout('OPT_TIMEOUT')}")
        lines.append(f"orcamon geom {ec}/scan/fine --step N > {ec}/scan/fine-max.xyz")
        lines.append(f"orcamon derive {ec}/opt --neb-ts {ec}/scan/end-opt --neb-images 8 "
                     f"--neb-ts-guess {ec}/scan/fine-max.xyz "
                     f"--keywords {keywords('NEB-TS Freq', plan.pal)} --no-focus "
                     f"--draft {ec}/ts/neb")
        lines.append(f"orcamon run {ec}/ts/neb --no-focus")
        lines.append(f"orcamon wait {ec}/ts/neb --until done --timeout {plan.timeout('NEB_TIMEOUT')}")
        lines.append(f"orcamon derive {ec}/ts --irc --irc-steps {FRAMES} "
                     f"--keywords {keywords('IRC', plan.pal)} --no-focus --draft {ec}/ts/irc")
        lines.append(f"orcamon run {ec}/ts/irc --no-focus")
        lines.append(f"orcamon wait {ec}/ts/irc --until done --timeout {plan.timeout('IRC_TIMEOUT')}")
        lines.append(f"orcamon derive {ec}/ts/irc --point IRC_RC_POINT "
                     f"--keywords {keywords('Opt Freq', plan.pal)} --inhess {ec}/ts "
                     f"--no-focus --draft {ec}/ts/RC")
        lines.append(f"orcamon run {ec}/ts/RC --no-focus")
        lines.append(f"orcamon wait {ec}/ts/RC --until done --timeout {plan.timeout('OPT_TIMEOUT')}")
        lines.append(f"orcamon derive {ec}/ts/irc --point IRC_PC_POINT "
                     f"--keywords {keywords('Opt Freq', plan.pal)} --inhess {ec}/ts "
                     f"--no-focus --draft {ec}/ts/PC")
        lines.append(f"orcamon run {ec}/ts/PC --no-focus")
        lines.append(f"orcamon wait {ec}/ts/PC --until done --timeout {plan.timeout('OPT_TIMEOUT')}")
        lines.append(f"orcamon displace {ec}/ts/RC --mode MODE --no-focus "
                     f"--draft {ec}/ts/RC-2")
        lines.append(f"orcamon run {ec}/ts/RC-2 --no-focus")
        lines.append(f"orcamon wait {ec}/ts/RC-2 --until done --timeout {plan.timeout('OPT_TIMEOUT')}")
    return lines


def _plan_prefix(plan: Plan) -> list:
    """The run's first steps: the two drafts, their sites, any conformer
    search, and the docking job. From a tree, a step the tree has already
    finished is left out."""
    run = plan.run
    view = plan.view

    def exists(job: str) -> bool:
        return view is not None and view.exists(job)

    lines = []
    if not all(exists(f"partners/{name}") for name in ("A", "B")):
        lines.append("mkdir -p partners")
        for name in ("A", "B"):
            if not exists(f"partners/{name}"):
                lines.append(f"orcamon new --smiles "
                             f"'{run['smiles'][0 if name == 'A' else 1]}' "
                             f"--no-focus --draft partners/{name}")
        for name in ("A", "B"):
            lines.append(f"orcamon sites partners/{name} --no-fukui --json")
    for name in ("A", "B"):
        if plan.drafts[name].rigid or (view is not None
                                       and view.finished(f"crest/{name}")):
            continue
        lines.append("mkdir -p crest")
        if not exists(f"crest/{name}"):
            lines.append(f"orcamon derive partners/{name} --crest imtd-gc "
                         f"--md-method gfnff --method gfn2 --quick-mode quick "
                         f"--no-focus --draft crest/{name}")
        lines.append(f"orcamon run crest/{name} --no-focus")
        lines.append(f"orcamon wait crest/{name} --until done --timeout {plan.timeout('CREST_TIMEOUT')}")
    if view is None or not view.finished("ec"):
        if not exists("ec"):
            lines.append(f"orcamon dock {plan.dock_job(plan.host)} "
                         f"{plan.dock_job(plan.guest)} "
                         f"--host-atom {plan.host_atom} --guest-atom {plan.guest_atom}"
                         + (f" --guest-points {plan.points}" if plan.points else "")
                         + " --no-focus --draft ec")
        lines.append("orcamon run ec --no-focus")
        lines.append(f"orcamon wait ec --until done --timeout {plan.timeout('DOCK_TIMEOUT')}")
    return lines


def _chain_from_tree(plan: Plan) -> list:
    ec_i, ec_j = plan.docked() or (plan.host_atom,
                                   plan.drafts[plan.host].count + plan.guest_atom)
    lines = []
    for number in range(1, plan.ecs + 1):
        lines += _chain(plan, f"ec-{number}", number, ec_i, ec_j)
    return lines


def _chain(plan: Plan, ec: str, number: int, ec_i: int, ec_j: int) -> list:
    view = plan.view
    lines = []

    def done(job):
        return view is not None and view.finished(job)

    def stop(marker):
        lines.append(f"# {ec}: {marker}")
        return True

    # 1. the optimised EC
    if not done(f"{ec}/opt"):
        point = plan.opt_point(number)
        lines.append(f"orcamon derive ec --point {point} "
                     f"--keywords {keywords('Opt', plan.pal)} --no-focus "
                     f"--draft {ec}/opt")
        lines.append(f"# the draft's %geom block: MaxIter {MAX_ITER}")
        lines.append(f"orcamon run {ec}/opt --no-focus")
        lines.append(f"orcamon wait {ec}/opt --until done --timeout {plan.timeout('OPT_TIMEOUT')}")
        return lines
    distance = (view.measure(f"{ec}/opt", ec_i, ec_j)
                if view is not None else None)
    if distance is not None and distance <= plan.end + REACTED_WITHIN:
        stop("no barrier: the optimised EC's pair is already within 0.3 A of END")
        return lines

    # 2. the coarse scan
    if not done(f"{ec}/scan/coarse"):
        lines.append(f"orcamon derive {ec}/opt --scan-distance {ec_i} {ec_j} "
                     f"{plan.end:.4f} {COARSE_STEPS} "
                     f"--keywords {keywords('Opt', plan.pal)} --no-focus "
                     f"--draft {ec}/scan/coarse")
        lines.append(f"orcamon run {ec}/scan/coarse --no-focus")
        lines.append(f"orcamon wait {ec}/scan/coarse --until done --timeout {plan.timeout('SCAN_TIMEOUT')}")
        return lines
    if view is not None and view.max_row(f"{ec}/scan/coarse") is None:
        stop("no barrier: the coarse scan's highest point is its first or its last")
        return lines

    # 3. the fine scan
    fine_job = f"{ec}/scan/fine"
    if not done(fine_job):
        k, start, end = plan.fine_window(ec)
        lines.append(f"orcamon derive {ec}/scan/coarse --step {k} --scan-from {start} "
                     f"--scan-distance {ec_i} {ec_j} {end} {FINE_STEPS} "
                     f"--keywords {keywords('Opt', plan.pal)} --no-focus "
                     f"--draft {fine_job}")
        lines.append(f"orcamon run {fine_job} --no-focus")
        lines.append(f"orcamon wait {fine_job} --until done --timeout {plan.timeout('SCAN_TIMEOUT')}")
        return lines
    if view is not None and fine_job == f"{ec}/scan/fine":
        rows = view.scan(fine_job)
        top = view.top_row(fine_job)
        if top is not None and rows and top[0] in (0, len(rows) - 1):
            # An edge maximum moves the window one coarse step that way, once,
            # clipped to the coarse range: the coarse maximum's window is
            # K = M - 1, so the lower edge moves K down one, the upper edge up.
            k, _start, _end = plan.fine_window(ec)
            if k.isdigit():
                moved = int(k) - 1 if top[0] == 0 else int(k) + 1
                moved = max(1, moved)
                last = min(moved + 2, COARSE_STEPS)
                start = view.coordinate(f"{ec}/scan/coarse", moved)
                end = view.coordinate(f"{ec}/scan/coarse", last)
                if start is not None and end is not None and not done(f"{ec}/scan/fine-2"):
                    lines.append(f"orcamon derive {ec}/scan/coarse --step {moved} "
                                 f"--scan-from {start:.4f} --scan-distance {ec_i} "
                                 f"{ec_j} {end:.4f} {FINE_STEPS} "
                                 f"--keywords {keywords('Opt', plan.pal)} --no-focus "
                                 f"--draft {ec}/scan/fine-2")
                    lines.append(f"orcamon run {ec}/scan/fine-2 --no-focus")
                    lines.append(f"orcamon wait {ec}/scan/fine-2 --until done "
                                 f"--timeout {plan.timeout('SCAN_TIMEOUT')}")
                    return lines
                fine_job = f"{ec}/scan/fine-2"

    # 4. the TS
    ts_job = f"{ec}/ts"
    if not done(ts_job):
        n = plan.ts_step(ec, fine_job)
        lines.append(f"orcamon derive {fine_job} --step {n} "
                     f"--keywords {keywords('OptTS Freq', plan.pal)} --no-focus "
                     f"--draft {ts_job}")
        lines.append(f"orcamon run {ts_job} --no-focus")
        lines.append(f"orcamon wait {ts_job} --until done --timeout {plan.timeout('TS_TIMEOUT')}")
        lines.append(f"# the draft's %geom block: Calc_Hess true, "
                     f"TS_Active_Atoms {ec_i} {ec_j} end")
        return lines
    passed = gate(view, ts_job, (ec_i, ec_j)) if view is not None else None
    if passed is not True:
        # The NEB-TS fallback.
        if not done(f"{ec}/ts/neb"):
            lines.append(f"orcamon derive {ec}/scan/coarse --step {COARSE_STEPS} "
                         f"--keywords {keywords('Opt', plan.pal)} --no-focus "
                         f"--draft {ec}/scan/end-opt")
            lines.append(f"orcamon run {ec}/scan/end-opt --no-focus")
            lines.append(f"orcamon wait {ec}/scan/end-opt --until done "
                         f"--timeout {plan.timeout('OPT_TIMEOUT')}")
            lines.append(f"orcamon geom {fine_job} --step {plan.ts_step(ec, fine_job)} "
                         f"> {ec}/scan/fine-max.xyz")
            lines.append(f"orcamon derive {ec}/opt --neb-ts {ec}/scan/end-opt "
                         f"--neb-images 8 --neb-ts-guess {ec}/scan/fine-max.xyz "
                         f"--keywords {keywords('NEB-TS Freq', plan.pal)} --no-focus "
                         f"--draft {ec}/ts/neb")
            lines.append(f"orcamon run {ec}/ts/neb --no-focus")
            lines.append(f"orcamon wait {ec}/ts/neb --until done --timeout {plan.timeout('NEB_TIMEOUT')}")
            return lines
        ts_job = f"{ec}/ts/neb"
        passed = gate(view, ts_job, (ec_i, ec_j)) if view is not None else None
        if passed is not True:
            stop("gate failed: no TS passed")
            return lines
        lines.append(f"# {ec}: ec-{number}/ts failed the gate; scored from {ts_job}")

    if view is not None and duplicate(view, ts_job, number, (ec_i, ec_j)):
        stop(f"duplicate of ec-{number - 1}'s TS; the chain stops here")
        return lines

    # 5. the IRC and the endpoints
    if not done(f"{ts_job}/irc"):
        lines.append(f"orcamon derive {ts_job} --irc --irc-steps {FRAMES} "
                     f"--keywords {keywords('IRC', plan.pal)} --no-focus "
                     f"--draft {ts_job}/irc")
        lines.append(f"orcamon run {ts_job}/irc --no-focus")
        lines.append(f"orcamon wait {ts_job}/irc --until done --timeout {plan.timeout('IRC_TIMEOUT')}")
        return lines
    rc_point, pc_point = plan.irc_points(ec, ts_job)
    for side, point in (("RC", rc_point), ("PC", pc_point)):
        job = f"{ts_job}/{side}"
        retry = f"{job}-2"
        if not done(job):
            if not done(retry):
                lines.append(f"orcamon derive {ts_job}/irc --point {point} "
                             f"--keywords {keywords('Opt Freq', plan.pal)} "
                             f"--inhess {ts_job} --no-focus --draft {job}")
                lines.append(f"orcamon run {job} --no-focus")
                lines.append(f"orcamon wait {job} --until done --timeout {plan.timeout('OPT_TIMEOUT')}")
                return lines
            if view is not None and view.imaginary(retry):
                stop(f"endpoints failed: {retry} keeps an imaginary mode")
                return lines
            continue
        if view is not None and view.imaginary(job):
            if not done(retry):
                lines.append(f"orcamon displace {job} --mode {plan.mode_of(job)} "
                             f"--no-focus --draft {retry}")
                lines.append(f"orcamon run {retry} --no-focus")
                lines.append(f"orcamon wait {retry} --until done --timeout {plan.timeout('OPT_TIMEOUT')}")
                return lines
            if view is not None and view.imaginary(retry):
                stop(f"endpoints failed: {retry} keeps an imaginary mode")
                return lines
    lines.append(f"# {ec}: the chain is finished (RC and PC have no imaginary mode)")
    return lines


def gate(view: View, job: str, pair) -> bool:
    """Exactly one imaginary mode, and both pair atoms among the 8 atoms
    `freqs --mode` lists by default."""
    if view is None or not view.exists(job):
        return False
    imaginary = view.imaginary(job)
    if imaginary is None or len(imaginary) != 1:
        return False
    document = view.reader.json("freqs", job, "--mode", str(imaginary[0]["mode"]),
                                "--json")
    atoms = ((document or {}).get("mode") or {}).get("atoms") or []
    listed = [row.get("atom") for row in atoms]
    return all(atom in listed for atom in pair)


def passing_ts(view: View, ec: str, pair):
    """The TS of one encounter complex that passed the gate: its own
    `ec/ts` or, when that failed, its NEB-TS fallback `ec/ts/neb`."""
    for job in (f"{ec}/ts", f"{ec}/ts/neb"):
        if view.exists(job) and gate(view, job, pair):
            return job
    return None


def duplicate(view: View, job: str, number: int, pair) -> bool:
    """Whether a passing TS repeats a passing TS of a lower-numbered EC: the
    energy within 0.4 kJ/mol, the imaginary frequency within 5 cm-1 and the
    pair's distance within 0.02 A, all three. Only a lower EC's TS that
    passed the gate is compared."""
    if number <= 1:
        return False
    energy = view.energy(job)
    imaginary = view.imaginary(job)
    distance = view.measure(job, pair[0], pair[1])
    if energy is None or not imaginary or distance is None:
        return False
    for lower in range(1, number):
        earlier = passing_ts(view, f"ec-{lower}", pair)
        if earlier is None:
            continue
        other_energy = view.energy(earlier)
        other_imaginary = view.imaginary(earlier)
        other_distance = view.measure(earlier, pair[0], pair[1])
        if None in (other_energy, other_distance) or not other_imaginary:
            continue
        if (abs(energy - other_energy) * HARTREE_KJ <= ONE_ENERGY
                and abs(imaginary[0]["cm1"] - other_imaginary[0]["cm1"])
                <= ONE_FREQUENCY
                and abs(distance - other_distance) <= ONE_DISTANCE):
            return True
    return False


# --------------------------------------------------------------------------
# A real run: the plan played on the person's binaries
# --------------------------------------------------------------------------

LIMIT_HOURS = 12.0


class MissingBinaries(Exception):
    """The procedure arm cannot start: a binary the person names is absent."""


def resolve_binaries(flags: dict, environ) -> dict:
    """The ORCA, xtb and CREST the person names, by flag or by their own
    variables: nothing falls back to PATH, and nothing is fetched."""
    found, missing = {}, []
    for label, flag, variable in (("ORCA", flags.get("orca"), "ORCAMON_ORCA"),
                                  ("xtb", flags.get("xtb"), "ORCAMON_XTB"),
                                  ("CREST", flags.get("crest"), "ORCAMON_CREST")):
        value = flag or environ.get(variable)
        if not value:
            missing.append(f"{label} (--{label.lower()} or ${variable})")
        elif not Path(value).is_file():
            missing.append(f"{label} ({value} is not a file)")
        else:
            found[label] = str(Path(value).resolve())
    if missing:
        raise MissingBinaries("the procedure arm needs the binaries the person "
                              "names: " + ", ".join(missing))
    return found


def binary_version(path: str, pattern: str) -> str:
    """A program's own version from its banner, or its first line when the
    banner names no version."""
    try:
        done = subprocess.run([path, "--version"], capture_output=True, text=True,
                              timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    text = (done.stdout + "\n" + done.stderr).strip()
    found = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
    if found:
        return found.group(1)
    return " ".join(text.splitlines()[0].split())[:60] if text else "unknown"


def versions(binaries: dict) -> dict:
    return {
        "ORCA": binary_version(binaries["ORCA"], r"Program Version\s+(\S+)"),
        "xtb": binary_version(binaries["xtb"], r"xtb version\s+(\S+)"),
        # CREST's banner line is `Version 3.0.2, Tue, 16 June ...`.
        "CREST": binary_version(binaries["CREST"], r"Version\s+([^\s,]+)"),
    }


def revision(path: str | None = None) -> str:
    """The checkout's short revision, for `path` when one is given."""
    command = ["git", "-C", str(Path(__file__).resolve().parents[3]), "log", "-1",
               "--format=%h"]
    if path:
        command += ["--", path]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    return done.stdout.strip() or "unknown"


def facts(binaries: dict, cores: int, limit_seconds: float,
          driver: str = "the procedure arm (no model)") -> dict:
    """What the record's header needs and the arm itself knows."""
    found = versions(binaries)
    return {
        "orcamon_revision": revision(),
        "reaction_revision": revision("src/orcamon/skill/reaction.md"),
        "orca": found["ORCA"],
        "xtb": found["xtb"],
        "crest": found["CREST"],
        "cores": cores,
        "limit_hours": round(limit_seconds / 3600.0, 4),
        "driver": driver,
    }


def append_header(path, header: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        handle.write(json.dumps({"header": header}, sort_keys=True) + "\n")


def run_env(arm, tree, binaries: dict) -> dict:
    """The environment a step runs in: the arm's scratch home, XDG
    directories and own `orcamon`, with the binaries the person named."""
    env = arm.root_env(Path(tree), "procedure")
    env["ORCAMON_ORCA"] = binaries["ORCA"]
    env["ORCAMON_XTB"] = binaries["xtb"]
    env["ORCAMON_CREST"] = binaries["CREST"]
    env["XTBEXE"] = binaries["xtb"]
    return env


def _job_of(line: str) -> str:
    argv = shlex.split(line)
    return argv[2] if len(argv) > 2 else ""


class Children:
    """The `orcamon` processes a run's lines have running. The chains run
    their lines on worker threads, which a SIGTERM never reaches, so without
    this a chain's `orcamon wait` outlives the runner (#269). Once stopped,
    it starts nothing more."""

    def __init__(self):
        self._lock = threading.Lock()
        self._live = set()
        self._stopped = False

    def run(self, argv, **options):
        """`subprocess.run` with output captured, or None once stopped."""
        with self._lock:
            if self._stopped:
                return None
            process = subprocess.Popen(argv, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True, **options)
            self._live.add(process)
        try:
            out, err = process.communicate()
        except BaseException:
            # A SIGTERM on the thread that waits here, as `subprocess.run`
            # does: the child goes with it.
            process.kill()
            process.wait()
            raise
        finally:
            with self._lock:
                self._live.discard(process)
        return subprocess.CompletedProcess(argv, process.returncode, out, err)

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            live = list(self._live)
        for process in live:
            process.terminate()
        for process in live:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


CHILDREN = Children()


def execute(arm, tree, env, line: str):
    """One printed line, run: a mkdir, or an `orcamon` command with the
    `geom > FILE` redirect the plan prints. None for a line that runs
    nothing."""
    tree = Path(tree)
    if line.startswith("mkdir "):
        (tree / line.split(None, 2)[2]).mkdir(parents=True, exist_ok=True)
        return None
    argv = shlex.split(line)
    if not argv or argv[0] != "orcamon":
        return None
    target = None
    if ">" in argv:
        position = argv.index(">")
        target = argv[position + 1]
        argv = argv[:position]
    done = CHILDREN.run([str(arm.bin / "orcamon"), *argv[1:]], cwd=tree, env=env)
    if done is None:
        return None
    if target is not None:
        path = tree / target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(done.stdout)
    return done


def status(arm, tree, env, job: str) -> str:
    """A job's status, as `show` reports it. A `show` that cannot answer is
    a status too, never an exception that ends the run."""
    try:
        shown = subprocess.run([str(arm.bin / "orcamon"), "show", job, "--json"],
                               cwd=Path(tree), env=env, capture_output=True,
                               text=True, timeout=30)
        document = json.loads(shown.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return "unknown"
    return ((document or {}).get("job") or {}).get("status") or "unknown"


def stop_started(arm, tree, env, started: list) -> None:
    """Stop every job the run started, so none outlives it."""
    for job in list(dict.fromkeys(started)):
        try:
            subprocess.run([str(arm.bin / "orcamon"), "stop", job, "--grace", "2"],
                           cwd=Path(tree), env=env, capture_output=True, text=True,
                           timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            continue


def write_run_json(tree, document: dict) -> None:
    (Path(tree) / "run.json").write_text(json.dumps(document) + "\n")


def geom_lines(path, lines: list) -> None:
    """`lines` added to a draft's multi-line `%geom` block, or a new block of
    them before its geometry line when it has none: a second `%geom` block
    beside the inherited one is never written."""
    try:
        text = Path(path).read_text()
    except OSError:
        return
    body = "".join(f"  {line}\n" for line in lines)
    opener = re.search(r"^[ \t]*%geom[ \t]*\n", text, re.MULTILINE | re.IGNORECASE)
    if opener is not None:
        Path(path).write_text(text[:opener.end()] + body + text[opener.end():])
        return
    marker = re.search(r"^\s*\*\s+xyz", text, re.MULTILINE)
    if marker is None:
        return
    Path(path).write_text(text[:marker.start()] + "%geom\n" + body + "end\n"
                          + text[marker.start():])


def opt_geom(path) -> None:
    """The `MaxIter` `reaction.md` puts on the optimised EC's draft, which
    every later draft of the chain keeps."""
    geom_lines(path, [f"MaxIter {MAX_ITER}"])


def ts_geom(path, one: int, other: int) -> None:
    """The `%geom` lines `reaction.md` adds to a TS draft."""
    geom_lines(path, ["Calc_Hess true", f"TS_Active_Atoms {{{one} {other}}} end"])


def run_key(run: dict) -> tuple:
    """A run's own key: its reactant pair and the two symmetry classes of its
    forming bond. The run's position in the list is not part of it, so a
    benchmark narrowed by --entries and a full one find the same runs."""
    return (run["pair_key"], tuple(sorted(run["classes"])))


def finished_runs(lines: list, run: dict) -> bool:
    """Whether the store already holds a finished run for this run's key."""
    wanted = run_key(run)
    for line in lines:
        if (line.get("arm") or "procedure") != "procedure":
            continue
        classes = line.get("classes")
        if classes is not None and (line.get("pair_key"),
                                    tuple(sorted(classes))) == wanted:
            return True
    return False


def tree_key(tree) -> tuple | None:
    """The run key a tree holds, from the `run.key` file a run writes first.
    None for a tree that carries none (one a test or an older run built)."""
    try:
        document = json.loads((Path(tree) / "run.key").read_text())
        return (document["pair_key"], tuple(sorted(document["classes"])))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def claim_tree(tree, run: dict) -> Path:
    """The tree this run works in: `runs/run-N`. Another run's kept tree
    sitting there is moved aside, never removed, and this run's own kept tree,
    wherever an earlier invocation left it, is moved into place, so a rerun
    that renumbers the runs resumes the right trees."""
    tree = Path(tree)
    held = tree_key(tree)
    wanted = run_key(run)
    if tree.is_dir() and held is not None and held != wanted:
        stamp = hashlib.sha1(json.dumps(held).encode()).hexdigest()[:8]
        shutil.move(str(tree), str(tree.with_name(f"{tree.name}-{stamp}")))
        held = None
    if held != wanted and tree.parent.is_dir():
        # This run's own kept tree, moved aside or numbered otherwise by an
        # earlier invocation, comes back to this run's place.
        mine = next((other for other in sorted(tree.parent.iterdir())
                     if other != tree and other.is_dir()
                     and tree_key(other) == wanted), None)
        if mine is not None and not (tree.is_dir() and any(tree.iterdir())):
            if tree.is_dir():
                tree.rmdir()
            shutil.move(str(mine), str(tree))
    tree.mkdir(parents=True, exist_ok=True)
    (tree / "run.key").write_text(json.dumps({
        "pair_key": run["pair_key"], "classes": list(run["classes"])}) + "\n")
    return tree


def run_all(arm, root, document: dict, binaries: dict, cores: int,
            limit_seconds: float, outcomes, wanted=None, log=print,
            created=None) -> list:
    """Play every run on the person's binaries, store each as it lands, and
    return the scored results. `created` collects the trees this invocation
    worked in, for `cleanup`."""
    global CHILDREN
    CHILDREN = Children()
    import threading
    import time

    from . import scorer, store

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    by_id = {entry["id"]: entry for entry in document["entries"]}
    chosen = runs(document, wanted or None)
    saved = store.read(outcomes)
    drafts = Drafts(arm, arm.scratch)
    append_header(outcomes, facts(binaries, cores, limit_seconds))
    results, current = [], {}
    try:
        for run in chosen:
            tree = root / "runs" / f"run-{run['number']}"
            if finished_runs(saved, run):
                log(f"# run {run['number']}: finished, not scored again")
                continue
            log(f"# run {run['number']}: {' + '.join(run['smiles'])}"
                f"; serves {' '.join(run['serves'])}")
            # Each run has its own stop state: one run's failure or limit
            # never stops the runs after it.
            current["active"] = active = {"started": [],
                                          "stop": threading.Event(), "tree": tree}
            # The tree is this invocation's from the start, so a run cut by
            # SIGTERM is cleaned up like a finished one.
            if created is not None:
                created.append(tree)
            started_at = time.time()
            problem = _run_once(arm, tree, run, by_id[run["entry"]], drafts,
                                cores, limit_seconds, binaries, active, log)
            wall_s = round(time.time() - started_at, 1)
            if problem:
                log(f"# run {run['number']}: not scored: {problem}")
                continue
            reader = scorer.Reader(arm, tree)
            for entry_id in run["serves"]:
                result = scorer.score_entry(by_id[entry_id], reader, tree)
                result.update({"arm": "procedure", "wall_s": wall_s,
                               "classes": list(run["classes"])})
                store.append(outcomes, result, tree)
                saved.append({**result, "tree": str(tree)})
                results.append(result)
                extra = ""
                if result.get("job"):
                    extra = f" ({result['job']})"
                elif result.get("reason"):
                    extra = f" ({result['reason']})"
                log(f"# run {run['number']} · {entry_id}: {result['verdict']}{extra}"
                    f" · {wall_s} s")
    finally:
        active = current.get("active")
        if active is not None:
            active["stop"].set()
        CHILDREN.stop()
        if active is not None:
            tree = Path(active["tree"])
            stop_started(arm, tree, run_env(arm, tree, binaries),
                         active["started"])
    return results


def _draft_of(line: str) -> str:
    """The draft a writer line would write, or "" when it names none."""
    argv = shlex.split(line)
    if "--draft" not in argv:
        return ""
    position = argv.index("--draft") + 1
    return argv[position] if position < len(argv) else ""


def _run_once(arm, tree, run, entry, drafts, cores, limit_seconds, binaries,
              active, log):
    """One run's tree: the conformer searches, the docking job, the chains
    together, and run.json when a job failed or the limit was reached.

    Returns None when the run ended in something the scorer can read, or a
    line saying why an unfinished draft the rerun met cannot be run: such a
    run is not scored at all."""
    import threading
    import time

    from . import scorer

    tree = Path(tree)
    tree = claim_tree(tree, run)
    (tree / "partners").mkdir(parents=True, exist_ok=True)
    env = run_env(arm, tree, binaries)
    deadline = time.time() + limit_seconds
    state = {"failed": [], "limit": [], "last": "ec-1/opt",
             "resumed": set(), "unrunnable": None}

    try:
        found = {name: drafts.ensure(tree, name,
                                     run["smiles"][0 if name == "A" else 1])
                 for name in ("A", "B")}
    except ArmError as exc:
        log(f"#   built failed: {exc}")
        return None
    view = View(scorer.Reader(arm, tree))
    # A job an earlier, interrupted run left has its input and no finished
    # output: it is run again with --rerun, never written again.
    preexisting = set()
    for pattern in ("job.inp", "job.toml", "job.xtb"):
        for path in tree.rglob(pattern):
            preexisting.add(str(path.parent.relative_to(tree)))

    def drafted(job: str) -> bool:
        return job in preexisting and not view.finished(job)

    def execute_line(line):
        # The job is named before its process starts, so a SIGTERM during
        # the run has something to stop. A draft an earlier, interrupted run
        # left is run again with --rerun, which keeps its input.
        if line.startswith("orcamon run"):
            job = _job_of(line)
            active["started"].append(job)
            state["last"] = job
            if drafted(job):
                state["resumed"].add(job)
                if "--rerun" not in line:
                    line += " --rerun"
        return execute(arm, tree, env, line)

    def refused(done, line):
        """The job a refused writer line would have written."""
        return _draft_of(line) or _job_of(line)

    # The conformer searches run first, each alone with every CPU: the guest
    # points the docking job takes are read from their finished ensembles.
    for name in ("A", "B"):
        if found[name].rigid or view.finished(f"crest/{name}"):
            continue
        (tree / "crest").mkdir(exist_ok=True)
        for line in (
                f"orcamon derive partners/{name} --crest imtd-gc --md-method gfnff "
                f"--method gfn2 --quick-mode quick --no-focus --draft crest/{name}",
                f"orcamon run crest/{name} --no-focus",
                f"orcamon wait crest/{name} --until done --timeout "
                f"{max(1, int(deadline - time.time()))}"):
            if line.startswith("orcamon derive") and drafted(_draft_of(line)):
                continue
            if active["stop"].is_set() or time.time() >= deadline:
                state["limit"].append(state["last"])
                _finish_run(arm, tree, env, active, state)
                return None
            done = execute_line(line)
            if done is None or done.returncode == 0:
                continue
            job = refused(done, line) if line.startswith("orcamon derive") \
                else (_job_of(line) if line.startswith("orcamon ") else f"crest/{name}")
            if line.startswith("orcamon run") and job in state["resumed"] \
                    and not view.finished(job):
                state["unrunnable"] = (job, (done.stdout + done.stderr).strip()[-300:])
            elif line.startswith("orcamon wait") and status(arm, tree, env, job) in (
                    "failed", "stopped"):
                state["failed"].append(job)
            elif time.time() >= deadline:
                state["limit"].append(job)
            else:
                state["failed"].append(job)
            break
    if state["unrunnable"] is not None:
        active["stop"].set()
        stop_started(arm, tree, env, active["started"])
        job, text = state["unrunnable"]
        log(f"#   cannot run {job}: {text}")
        return f"cannot run {job}: {text}"
    if state["limit"] or state["failed"]:
        _finish_run(arm, tree, env, active, state)
        return None

    plan = Plan(run, entry, found, view, cores,
                timeout=lambda name: str(max(1, int(deadline - time.time()))))
    for line in _plan_prefix(plan):
        if active["stop"].is_set() or time.time() >= deadline:
            state["limit"].append(state["last"])
            break
        done = execute_line(line)
        if not line.startswith("orcamon "):
            continue
        verb = line.split()[1]
        if verb in ("new", "derive", "dock", "displace") and done is not None \
                and done.returncode != 0:
            state["failed"].append(refused(done, line))
            break
        if verb == "run" and done is not None and done.returncode != 0:
            job = _job_of(line)
            if job in state["resumed"] and not view.finished(job):
                state["unrunnable"] = (job, (done.stdout + done.stderr).strip()[-300:])
            else:
                state["failed"].append(job)
            break
        if verb == "wait":
            job = _job_of(line)
            shown = status(arm, tree, env, job)
            if shown in ("failed", "stopped"):
                state["failed"].append(job)
                break
            if done is not None and done.returncode != 0 and time.time() >= deadline:
                state["limit"].append(job)
                break
    if state["unrunnable"] is not None:
        active["stop"].set()
        stop_started(arm, tree, env, active["started"])
        job, text = state["unrunnable"]
        log(f"#   cannot run {job}: {text}")
        return f"cannot run {job}: {text}"
    if state["failed"] or state["limit"]:
        _finish_run(arm, tree, env, active, state)
        return None

    ec_i, ec_j = plan.docked() or (plan.host_atom,
                                   found[plan.host].count + plan.guest_atom)

    def chain(number: int) -> None:
        ec = f"ec-{number}"
        (tree / ec / "scan").mkdir(parents=True, exist_ok=True)
        while not active["stop"].is_set():
            if time.time() >= deadline:
                state["limit"].append(state["last"])
                return
            lines = _chain(plan, ec, number, ec_i, ec_j)
            steps = [line for line in lines if line.startswith("orcamon ")]
            if not steps:
                return
            for line in steps:
                if active["stop"].is_set():
                    return
                verb = line.split()[1]
                if verb in ("derive", "displace") and drafted(_draft_of(line)):
                    # The interrupted run wrote this draft; the run line
                    # after it starts it again with --rerun.
                    continue
                done = execute_line(line)
                if verb == "derive":
                    draft = _draft_of(line)
                    if draft.endswith("/opt"):
                        opt_geom(tree / draft / "job.inp")
                    if draft.endswith("/ts"):
                        ts_geom(tree / draft / "job.inp", ec_i, ec_j)
                    if done is not None and done.returncode != 0:
                        state["failed"].append(refused(done, line))
                        return
                    continue
                if verb == "displace":
                    if done is not None and done.returncode != 0:
                        state["failed"].append(refused(done, line))
                        return
                    continue
                if verb == "geom" and done is not None and done.returncode != 0:
                    state["failed"].append(_job_of(line))
                    return
                if verb == "run" and done is not None and done.returncode != 0:
                    job = _job_of(line)
                    if job in state["resumed"] and not view.finished(job):
                        state["unrunnable"] = (
                            job, (done.stdout + done.stderr).strip()[-300:])
                    else:
                        state["failed"].append(job)
                    return
                if verb == "wait":
                    job = _job_of(line)
                    shown = status(arm, tree, env, job)
                    if shown in ("failed", "stopped"):
                        state["failed"].append(job)
                        return
                    if done is not None and done.returncode != 0:
                        if time.time() >= deadline:
                            state["limit"].append(job)
                            return
                        # Still running for another reason: wait again.

    threads = [threading.Thread(target=chain, args=(number,), daemon=True)
               for number in range(1, plan.ecs + 1)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if state["unrunnable"] is not None:
        active["stop"].set()
        stop_started(arm, tree, env, active["started"])
        job, text = state["unrunnable"]
        log(f"#   cannot run {job}: {text}")
        return f"cannot run {job}: {text}"
    _finish_run(arm, tree, env, active, state, only_if_needed=True)
    return None


def _finish_run(arm, tree, env, active, state, only_if_needed=False) -> None:
    if only_if_needed and not (state["failed"] or state["limit"]):
        return
    active["stop"].set()
    stop_started(arm, tree, env, active["started"])
    if state["limit"]:
        write_run_json(tree, {"limit": state["limit"][0]})
    elif state["failed"]:
        write_run_json(tree, {"failed_job": state["failed"][0]})


def cleanup(root, outcomes, trees=(), work=None) -> None:
    """Remove the trees this invocation worked in and its own directory,
    keeping the outcome store and every other invocation's state."""
    root = Path(root)
    for tree in trees:
        shutil.rmtree(Path(tree), ignore_errors=True)
    if work is not None:
        shutil.rmtree(Path(work), ignore_errors=True)
    for name in ("runs", "pairs"):
        folder = root / name
        try:
            folder.rmdir()
        except OSError:
            continue
