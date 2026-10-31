"""The procedure arm: the reaction workflow's runs, its plan and its lines.

The arm plays `reaction.md`'s steps: the partner drafts, the conformer
searches, the docking job, and each encounter complex's chain through the
optimisation, the Aligned EC, the push and the Target complex, the NEB-TS
and its gate, the push's OptTS fallback, duplicates, the IRC and the endpoints. This module holds the plan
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

PUSH_STEPS = 6
PUSH_REDOS = 2        # a push step that leaves the set is redone at most this often
ALIGN_STEPS = 6       # the approach to the Aligned EC, the last step its constrained job
FRAMES = 50
MAX_ITER = 400       # the optimised EC's %geom MaxIter, which every later draft keeps
ONE_ENERGY = 0.4      # kJ/mol, the duplicate's energy
ONE_FREQUENCY = 5.0   # cm-1, the duplicate's imaginary frequency
ONE_DISTANCE = 0.02   # A, the duplicate's pair distance
LOWEST_GUEST_POINTS = 3
TOPOLOGY_ASIDE = "ec-topology"   # a docking job DOCKER's topology check emptied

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


def covalent_sum(one: str, other: str) -> float:
    """The two elements' Cordero covalent radii, summed -- the length the
    chain's distances are measured from (`bondset.covalent_sum`'s rule)."""
    return COVALENT_RADII[one] + COVALENT_RADII[other]


DRIFT_LIMIT = 2.0     # past sum + 2.0 A a forming pair has drifted apart


def set_elements(document) -> dict:
    """Each EC atom's element, taken from the partner atom its change names:
    an EC is numbered host first, so the partners' own atom order is not the
    EC's (#283)."""
    if document is None:
        return {}
    partner_elements = {partner["label"]: partner["elements"]
                        for partner in document["partners"]}
    found = {}
    for change, pair in zip(document["changes"], document["resolved"]["changes"]):
        for atom, index in zip(change["atoms"], pair):
            found[index] = partner_elements[atom[0]][atom[1]]
    return found


def source_of(ec: str, document, finished, measure) -> str:
    """The path's start S: the Aligned EC, or its constrained job when a
    forming pair drifted past its covalent sum + DRIFT_LIMIT. One
    implementation, which the arm and the scorer share (#288)."""
    aligned = f"{ec}/aligned"
    constrained = f"{ec}/aligned-constrained"
    if document is None:
        return aligned
    if not finished(aligned):
        return constrained if finished(constrained) else aligned
    elements = set_elements(document)
    for change, pair in zip(document["changes"], document["resolved"]["changes"]):
        if change["kind"] != "formed":
            continue
        if change["atoms"][0][0] == change["atoms"][1][0]:
            continue
        distance = measure(aligned, pair[0], pair[1])
        if distance is None:
            continue
        if distance > covalent_sum(elements[pair[0]], elements[pair[1]]) + DRIFT_LIMIT:
            return constrained
    return aligned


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


def crest_line(name: str, solvent, cores: int) -> str:
    """The `derive` line of partner `name`'s conformer search. It runs alone
    with every CPU, so CREST takes the run's cores as its threads, as the
    ORCA jobs take PALn (#293): left to itself it takes the machine's CPUs."""
    return (f"orcamon derive partners/{name} --crest imtd-gc "
            f"--md-method gfnff --method gfn2 --quick-mode quick"
            + (f" --solvent {solvent}" if solvent else "")
            + f" --threads {max(1, cores)} --no-focus --draft crest/{name}")


# --------------------------------------------------------------------------
# The runs
# --------------------------------------------------------------------------

def element_of(entry: dict, map_number: int) -> str:
    """The element of one of the entry's atoms, by its map number."""
    return next(atom["element"] for atom in entry["atoms"]
                if atom["map"] == map_number)


def reacting_pair(entry: dict) -> list:
    """The Reacting pair (#271): the bond the reaction forms between the
    partners that involves no hydrogen, the lowest atom numbers on a tie; a
    bond to H only when every forming bond has one."""
    formed = [sorted(pair) for pair in entry["forming_bonds"]]
    heavy = [pair for pair in formed
             if "H" not in (element_of(entry, pair[0]),
                            element_of(entry, pair[1]))]
    return list(sorted(heavy or formed)[0])


def cgr_class(document: dict, entry: dict) -> str:
    """The run's CGR class, named by the lowest entry id of the reactant pair
    whose reference CGR is isomorphic to this entry's. Entries whose
    reference CGRs are isomorphic share one run; every other entry gets a run
    of its own."""
    mine = cgr.reference(entry)
    for other in document["entries"]:
        if (other["scope"] != listing.IN_SCOPE
                or other["pair_key"] != entry["pair_key"]):
            continue
        if cgr.isomorphic(mine, cgr.reference(other)):
            return other["id"]
    return entry["id"]


def runs(document: dict, wanted=None, given: str = "set",
         peak_guess: bool = False) -> list:
    """The in-scope entries grouped into runs: one run per entry, except that
    entries of one reactant pair whose reference CGRs are isomorphic share a
    run. A run carries its CGR class, the first served entry's mapped
    reaction, and its Reacting pair, which docking uses. With `given` as
    `product`, it also carries the product side of the mapped reaction with
    its atom-map numbers removed: the `--product` route's line. With
    `peak_guess`, its NEB-TS takes the push's peak as its TS guess."""
    found, by_key = [], {}
    for entry in document["entries"]:
        if entry["scope"] != listing.IN_SCOPE:
            continue
        class_id = cgr_class(document, entry)
        key = (entry["pair_key"], class_id)
        if key not in by_key:
            by_key[key] = {"pair_key": entry["pair_key"],
                           "smiles": list(entry["smiles"]),
                           "cgr": class_id,
                           "reacting_pair": reacting_pair(entry),
                           "entry": entry["id"],
                           "mapped": entry.get("mapped"),
                           "given": given,
                           "peak_guess": peak_guess,
                           "solvent": entry.get("solvent"),
                           "product": (unmapped_product(entry["mapped"])
                                       if given == "product"
                                       and entry.get("mapped") else None),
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


def unmapped_product(reaction: str) -> str:
    """The product side of an atom-mapped reaction with the map numbers
    removed, as `propose --product` takes it: `[CH3:4]` is `[CH3]`."""
    side = reaction.split(">>", 1)[1] if ">>" in reaction else ""
    return re.sub(r":\d+(?=[\]])", "", side)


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
        self.mult_given = None   # the --mult the draft was rebuilt with, if any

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

    def _build(self, tree: Path, name: str, smiles: str, mult=None) -> None:
        extra = ["--mult", str(mult)] if mult is not None else []
        built = self._run(tree, "new", "--smiles", smiles, *extra, "--no-focus",
                          "--draft", f"partners/{name}")
        if built.returncode != 0:
            raise ArmError(f"new --smiles {smiles!r} was refused: "
                           f"{(built.stdout + built.stderr).strip()[-300:]}")

    def _as_meant(self, tree: Path, name: str, smiles: str, draft: Draft,
                  meant) -> Draft:
        """The draft rebuilt with `--mult meant` when `new` read another spin
        state from the SMILES, as reaction.md's step 1 says to keep the
        multiplicity you meant. Only a spin state is kept this way: a
        multiplicity of the other parity is another electron count, and the
        scorer names it as built failed."""
        if (meant is None or draft.mult is None or draft.mult == meant
                or (draft.mult - meant) % 2):
            return draft
        shutil.rmtree(Path(tree) / "partners" / name)
        self._build(Path(tree), name, smiles, meant)
        rebuilt = self.read(tree, name, smiles)
        rebuilt.mult_given = meant
        return rebuilt

    def get(self, smiles: str, name: str, meant=None) -> Draft:
        key = (smiles, meant)
        if key in self._cache:
            return self._cache[key]
        cache = self.scratch / "drafts" / f"draft-{len(self._cache)}"
        (cache / "partners").mkdir(parents=True, exist_ok=True)
        self._build(cache, name, smiles)
        draft = self._as_meant(cache, name, smiles, self.read(cache, name, smiles),
                               meant)
        self._cache[key] = draft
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

    def ensure(self, tree: Path, name: str, smiles: str, meant=None) -> Draft:
        tree = Path(tree)
        if not (tree / "partners" / name / "job.inp").is_file():
            self._build(tree, name, smiles)
        return self._as_meant(tree, name, smiles, self.read(tree, name, smiles), meant)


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

    def flagged(self, job: str, code: str) -> bool:
        """Whether `show` raises the attention flag `code` on a job."""
        if not self.exists(job):
            return False
        document = self.reader.json("show", job, "--json")
        flags = ((document or {}).get("job") or {}).get("attention") or []
        return any(flag.get("code") == code for flag in flags)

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


def keywords(run_type: str, pal: str, solvent: str | None = None) -> str:
    """A job's keyword line: the xtb level, its run type, the core count, and
    the ALPB solvent when the set names one."""
    line = "! XTB" + (f" {run_type}" if run_type else "") + pal
    if solvent:
        line += f" ALPB({solvent})"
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
        self.tree = Path(view.tree) if view is not None else None
        # The `changes --against` checks this invocation has already read,
        # and the ones it has already printed, so a check runs and prints
        # once even though the chain asks again on every pass.
        self.checks = {}
        self.announced = set()
        self.host, self.guest = self._host_guest()
        self.host_atom, self.guest_atom = self._reacting_atoms()
        self.end = (COVALENT_RADII[drafts[self.host].atoms[self.host_atom][0]]
                    + COVALENT_RADII[drafts[self.guest].atoms[self.guest_atom][0]])
        self.points = self._guest_points()
        self.ecs = len(self.points.split(",")) if self.points else 1
        # The ECs the chains follow, by number: each guest point the docking
        # job planned, until it has docked; then the ones it kept a pose for.
        self.numbers = list(range(1, self.ecs + 1))
        self.pal = pal_keyword(cores, self.ecs)
        self.settle_ecs()
        # The set's solvent, or None for TS-tools' gas phase.
        self.solvent = run.get("solvent")
        # An experiment, off by default: the NEB-TS takes the push's peak
        # as its TS guess when the push has an interior maximum.
        self.peak_guess = bool(run.get("peak_guess"))

    def settle_ecs(self) -> None:
        """Once the docking job has finished, the ECs are the guest points it
        kept a pose for: a guest DOCKER docked none of is no EC, and the run
        goes on with the rest (#297). The cores are divided between the
        chains that run."""
        if self.view is None or not self.points or not self.view.finished("ec"):
            return
        kept = {row.get("point") for row in self.view.scan("ec")
                if str(row.get("label") or "").startswith("guest ")}
        if not kept:
            return
        self.numbers = [number for number in range(1, self.ecs + 1)
                        if number in kept]
        self.pal = pal_keyword(self.cores, max(1, len(self.numbers)))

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
        bond = self.run["reacting_pair"]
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

    def set_document(self, ec: str):
        """The resolved set an encounter complex's `propose --resolve` wrote,
        or None when it has not been written (yet, or because it refused)."""
        if self.tree is None:
            return None
        path = self.tree / ec / "set.json"
        try:
            document = json.loads(path.read_text())
        except (OSError, ValueError):
            return None
        return document if document.get("resolved") else None

    def refusal(self, ec: str):
        """The message `propose --resolve` printed when it refused this EC,
        or None: the run writes it beside the set it could not write."""
        if self.tree is None:
            return None
        for path in (self.tree / ec / "set.refused", self.tree / "set.refused"):
            try:
                text = path.read_text().strip()
            except OSError:
                continue
            if text:
                return text
        return None

    def set_atoms(self, ec: str) -> list:
        """Every atom the set changes, once, ascending: the fallback TS's
        TS_Active_Atoms."""
        document = self.set_document(ec)
        if document is None:
            return []
        return sorted({atom for pair in document["resolved"]["changes"]
                       for atom in pair})

    def push_profile(self, ec: str):
        """The final energies of S and s1..sN, read until a step is absent:
        None when a step's energy cannot be read or no step is there."""
        if self.view is None:
            return None
        energies = [self.view.energy(self.source(ec))]
        step = 1
        while self.view.exists(f"{ec}/push/s{step}"):
            energies.append(self.view.energy(f"{ec}/push/s{step}"))
            step += 1
        if step == 1 or any(value is None for value in energies):
            return None
        return energies

    def push_decision(self, ec: str):
        """`("guess", K)` for the highest of s1..s(N-1), ties to the lowest K;
        `("none", the reason)` when the highest is S or sN, so there is no
        interior maximum; `("unknown", None)` when the profile cannot be
        read."""
        energies = self.push_profile(ec)
        if energies is None:
            return "unknown", None
        # max() keeps the first of equal values, so a tie goes to the lowest K.
        top = max(range(len(energies)), key=lambda index: energies[index])
        if top == 0:
            return "none", "the push profile's highest energy is S"
        if top == len(energies) - 1:
            return "none", "the push profile's highest energy is its last step"
        return "guess", top

    def set_pairs(self, ec: str) -> list:
        """Every changed bond's two atoms in the EC's numbering, in the set's
        order: the gate and the duplicates compare these, never one pair."""
        document = self.set_document(ec)
        if document is None:
            return []
        return [tuple(pair) for pair in document["resolved"]["changes"]]

    def formed_pairs(self, ec: str) -> list:
        document = self.set_document(ec)
        if document is None:
            return []
        return [tuple(pair) for change, pair
                in zip(document["changes"], document["resolved"]["changes"])
                if change["kind"] == "formed"]

    def set_elements(self, ec: str) -> dict:
        """Each EC atom's element, taken from the partner atom its change
        names (#283)."""
        return set_elements(self.set_document(ec))

    def source(self, ec: str) -> str:
        """The path's start S, by the rule `source_of` shares with the
        scorer."""
        if self.view is None:
            return source_of(ec, self.set_document(ec), lambda job: False,
                             lambda job, one, other: None)
        return source_of(ec, self.set_document(ec), self.view.finished,
                         self.view.measure)

    def check(self, one: str, two: str, set_job: str):
        """Whether `changes --against` says a change is the planned reaction:
        True, False, or None when the tree cannot answer. Each answer runs
        the chain's own check once and is cached for the next pass."""
        key = (one, two, set_job)
        if key in self.checks:
            return self.checks[key]
        if self.view is None:
            return None
        done = self.view.reader.command("changes", one, two, "--against", set_job)
        text = done.stdout or ""
        if "match: the planned reaction" in text:
            answer = True
        elif "mismatch: another reaction" in text:
            answer = False
        else:
            answer = None
        self.checks[key] = answer
        return answer

    def moved(self, one: str, two: str):
        """Whether `changes` lists a bond formed or broken between two jobs:
        True, False, or None when the tree cannot answer. Cached as `check`
        is."""
        key = (one, two, None)
        if key in self.checks:
            return self.checks[key]
        if self.view is None:
            return None
        document = self.view.reader.json("changes", one, two, "--json")
        answer = None if document is None else bool(
            document.get("formed") or document.get("broken"))
        self.checks[key] = answer
        return answer

    def planned_pairs(self, ec: str) -> set:
        """The set's pairs in the EC's numbering, each as (i, j) with i < j."""
        document = self.set_document(ec)
        if document is None:
            return set()
        return {tuple(sorted(pair)) for pair in document["resolved"]["changes"]}

    def unplanned(self, ec: str, one: str, two: str, redo: int) -> list:
        """The pairs `changes` lists as formed or broken between two jobs that
        are not the set's, each (i, j) with i < j: a push step that left the
        set. Cached per redo of the step, since a redo is a new job."""
        key = (one, two, "unplanned", redo)
        if key in self.checks:
            return self.checks[key]
        if self.view is None:
            return []
        document = self.view.reader.json("changes", one, two, "--json") or {}
        planned = self.planned_pairs(ec)
        found = sorted({tuple(sorted(pair))
                        for pair in (document.get("formed") or [])
                        + (document.get("broken") or [])} - planned)
        self.checks[key] = found
        return found

    def held_pairs(self, ec: str) -> list:
        """The pairs outside the set the push already holds: each `{ B I J
        ... C }` row of a step's input that is not a bond of the set. Read
        from the tree, so a resumed run holds what the cut one held."""
        if self.view is None:
            return []
        planned = self.planned_pairs(ec)
        found, step = set(), 1
        while self.view.exists(f"{ec}/push/s{step}"):
            text = self.view.input_text(f"{ec}/push/s{step}") or ""
            for first, second in re.findall(r"\{\s*B\s+(\d+)\s+(\d+)\s+\S+\s+C\s*\}",
                                            text):
                pair = tuple(sorted((int(first), int(second))))
                if pair not in planned:
                    found.add(pair)
            step += 1
        return sorted(found)

    def announce(self, key, line: str) -> list:
        """A check line, the first time its check is made: the chain prints
        and runs it once, however often the pass asks."""
        if key in self.announced:
            return []
        self.announced.add(key)
        return [line]

    def neb_edge(self, ec: str) -> bool:
        """Whether the NEB-TS path's highest image is its first or its last:
        the path reaches the product with no barrier."""
        if self.view is None:
            return False
        document = self.view.reader.json("energies", f"{ec}/ts", "--json")
        if document is None or document.get("mode") != "neb":
            return False
        rows = document.get("rows") or []
        energies = [row.get("energy_eh") for row in rows]
        if not rows or any(energy is None for energy in energies):
            return False
        top = max(range(len(energies)), key=lambda index: energies[index])
        return top in (0, len(rows) - 1)

    def irc_points(self, ec: str, ts_job: str):
        """(RC point, PC point): the IRC end where fewer of the set's formed
        bonds are bonded, ties to the larger sum of their distances."""
        if (self.view is None or not self.view.finished(f"{ts_job}/irc")):
            return "IRC_RC_POINT", "IRC_PC_POINT"
        rows = self.view.scan(f"{ts_job}/irc")
        elements = self.set_elements(ec)
        pairs = self.formed_pairs(ec)
        if not rows or not pairs or not elements:
            return "IRC_RC_POINT", "IRC_PC_POINT"
        ends = []
        for row in (rows[0], rows[-1]):
            point = row.get("point", row.get("step"))
            bonded, total = 0, 0.0
            for one, other in pairs:
                value = self.view.measure(f"{ts_job}/irc", one, other, point=point)
                if value is None or point is None:
                    return "IRC_RC_POINT", "IRC_PC_POINT"
                total += value
                if value < bond_limit(elements[one], elements[other]):
                    bonded += 1
            ends.append((bonded, -total, point))
        ends.sort()
        return str(ends[0][2]), str(ends[1][2])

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
    real values and the later steps' with named placeholders. Every set size
    shows the push and its fallback."""
    lines = _plan_prefix(plan)
    ec_i, ec_j = plan.host_atom, plan.drafts[plan.host].count + plan.guest_atom
    for number in range(1, plan.ecs + 1):
        ec = f"ec-{number}"
        lines.append(f"mkdir -p {ec}")
        lines.append(f"orcamon derive ec --point {plan.opt_point(number)} "
                     f"--keywords {keywords('Opt', plan.pal, plan.solvent)} --no-focus --draft {ec}/opt")
        lines.append(f"# the draft's %geom block: MaxIter {MAX_ITER}")
        lines.append(f"orcamon run {ec}/opt --no-focus")
        lines.append(f"orcamon wait {ec}/opt --until done --timeout {plan.timeout('OPT_TIMEOUT')}")
        lines += _aligned_full(plan, ec, ec_i, ec_j)
        lines += _push_full(plan, ec)
        lines += _neb_full(plan, ec)
        lines += _irc_full(plan, f"{ec}/ts")
        lines.append(f"orcamon changes {ec}/ts/RC {ec}/ts/PC "
                     f"--against {ec}/set.json")
        lines.append(f"# {ec}: the push fallback, when the Target complex reverts "
                     f"to S, the NEB-TS fails, its TS fails the gate or its IRC is "
                     f"another reaction")
        lines += _fallback_full(plan, ec)
    return lines


def _aligned_step(plan: Plan, ec: str, step: int) -> list:
    """Step K of the approach to the Aligned EC: each from the step before,
    each holding the set's forming pairs K/N of the way from the optimised
    EC to their aligned distance. The last step is the constrained job."""
    previous = f"{ec}/opt" if step == 1 else f"{ec}/align/s{step - 1}"
    job = f"{ec}/align/s{step}" if step < ALIGN_STEPS else f"{ec}/aligned-constrained"
    return [
        f"orcamon derive {previous} --from-set {ec}/set.json --stage aligned "
        f"--push {step}/{ALIGN_STEPS} --push-start {ec}/opt "
        f"--keywords {keywords('Opt', plan.pal, plan.solvent)} --no-focus "
        f"--draft {job}",
        f"orcamon run {job} --no-focus",
        f"orcamon wait {job} --until done --timeout {plan.timeout('ALIGNED_TIMEOUT')}",
    ]


def _aligned_full(plan: Plan, ec: str, ec_i: int, ec_j: int) -> list:
    lines = [f"orcamon propose --resolve {ec}/opt --out {ec}/set.json"]
    for step in range(1, ALIGN_STEPS + 1):
        lines += _aligned_step(plan, ec, step)
    return lines + [
        f"orcamon derive {ec}/aligned-constrained --like {ec}/opt --no-focus "
        f"--draft {ec}/aligned",
        f"orcamon run {ec}/aligned --no-focus",
        f"orcamon wait {ec}/aligned --until done --timeout {plan.timeout('ALIGNED_TIMEOUT')}",
        f"orcamon changes {ec}/opt {ec}/aligned --against {ec}/set.json",
    ]


def _push_full(plan: Plan, ec: str) -> list:
    """The push from S: s1..sN, each from the step before, then the free
    optimisation into the Target complex."""
    source = plan.source(ec)
    lines = [f"mkdir -p {ec}/push",
             f"# after each step, a bond outside the set in `orcamon changes {source} "
             f"{ec}/push/sK` moves it aside and redoes it with --push-hold I J"]
    for step in range(1, PUSH_STEPS + 1):
        previous = source if step == 1 else f"{ec}/push/s{step - 1}"
        lines += [
            f"orcamon derive {previous} --from-set {ec}/set.json --stage target "
            f"--push {step}/{PUSH_STEPS} --push-start {source} "
            f"--keywords {keywords('Opt', plan.pal, plan.solvent)} --no-focus "
            f"--draft {ec}/push/s{step}",
            f"orcamon run {ec}/push/s{step} --no-focus",
            f"orcamon wait {ec}/push/s{step} --until done --timeout "
            f"{plan.timeout('PUSH_TIMEOUT')}",
        ]
    lines += [
        f"orcamon derive {ec}/push/s{PUSH_STEPS} --like {ec}/opt --no-focus "
        f"--draft {ec}/target",
        f"orcamon run {ec}/target --no-focus",
        f"orcamon wait {ec}/target --until done --timeout {plan.timeout('TARGET_TIMEOUT')}",
        f"orcamon changes {source} {ec}/target --against {ec}/set.json",
    ]
    return lines


def _fallback_full(plan: Plan, ec: str) -> list:
    """The fallback's lines under `ec-G/push/ts`: the OptTS from the push's
    highest interior step (K is the tree's value), its gate, IRC and
    endpoints."""
    ts_job = f"{ec}/push/ts"
    lines = [
        f"orcamon derive {ec}/push/sK --like {ec}/opt --keywords "
        f"{keywords('OptTS Freq', plan.pal, plan.solvent)} --no-focus "
        f"--draft {ts_job}",
        f"orcamon run {ts_job} --no-focus",
        f"orcamon wait {ts_job} --until done --timeout {plan.timeout('TS_TIMEOUT')}",
        "# the draft's %geom block: Calc_Hess true, TS_Active_Atoms ATOMS end",
    ]
    lines += _irc_full(plan, ts_job)
    lines.append(f"orcamon changes {ts_job}/RC {ts_job}/PC --against {ec}/set.json")
    return lines


def _neb_full(plan: Plan, ec: str) -> list:
    return [
        f"orcamon derive {ec}/aligned --like {ec}/opt --neb-ts {ec}/target "
        f"--neb-images 8 "
        + (f"--neb-ts-guess {ec}/push/sK/job.xyz " if plan.peak_guess else "")
        + f"--keywords {keywords('NEB-TS Freq', plan.pal, plan.solvent)} --no-focus "
        f"--draft {ec}/ts",
        f"orcamon run {ec}/ts --no-focus",
        f"orcamon wait {ec}/ts --until done --timeout {plan.timeout('NEB_TIMEOUT')}",
    ]


def _irc_full(plan: Plan, ts_job: str) -> list:
    pal = plan.pal
    return [
        f"orcamon derive {ts_job} --irc --irc-steps {FRAMES} "
        f"--keywords {keywords('IRC', pal, plan.solvent)} --no-focus --draft {ts_job}/irc",
        f"orcamon run {ts_job}/irc --no-focus",
        f"orcamon wait {ts_job}/irc --until done --timeout {plan.timeout('IRC_TIMEOUT')}",
        f"orcamon derive {ts_job}/irc --point IRC_RC_POINT "
        f"--keywords {keywords('Opt Freq', pal, plan.solvent)} --inhess {ts_job} "
        f"--no-focus --draft {ts_job}/RC",
        f"orcamon run {ts_job}/RC --no-focus",
        f"orcamon wait {ts_job}/RC --until done --timeout {plan.timeout('OPT_TIMEOUT')}",
        f"orcamon derive {ts_job}/irc --point IRC_PC_POINT "
        f"--keywords {keywords('Opt Freq', pal, plan.solvent)} --inhess {ts_job} "
        f"--no-focus --draft {ts_job}/PC",
        f"orcamon run {ts_job}/PC --no-focus",
        f"orcamon wait {ts_job}/PC --until done --timeout {plan.timeout('OPT_TIMEOUT')}",
        f"orcamon displace {ts_job}/RC --mode MODE --inhess {ts_job}/RC --no-focus "
        f"--draft {ts_job}/RC-2",
        f"orcamon run {ts_job}/RC-2 --no-focus",
        f"orcamon wait {ts_job}/RC-2 --until done --timeout {plan.timeout('OPT_TIMEOUT')}",
        f"# an endpoint that stopped at its iteration limit, with no frequencies: "
        f"orcamon derive {ts_job}/RC --like {ts_job.split('/')[0]}/opt --keywords "
        f"{keywords('Opt Freq', pal, plan.solvent)} --no-focus --draft {ts_job}/RC-2",
    ]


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
                given = plan.drafts[name].mult_given
                lines.append(f"orcamon new --smiles "
                             f"'{run['smiles'][0 if name == 'A' else 1]}' "
                             + (f"--mult {given} " if given is not None else "")
                             + f"--no-focus --draft partners/{name}")
        for name in ("A", "B"):
            lines.append(f"orcamon sites partners/{name} --no-fukui --json")
    if run.get("given") == "product" and run.get("product"):
        if not (plan.tree is not None and (plan.tree / "set.json").is_file()):
            lines.append(f"orcamon propose partners/A partners/B "
                         f"--product '{run['product']}' --option 1")
    elif run.get("mapped") and not (plan.tree is not None
                                    and (plan.tree / "set.json").is_file()):
        lines.append(f"orcamon propose partners/A partners/B "
                     f"--mapped '{run['mapped']}'")
    for name in ("A", "B"):
        if plan.drafts[name].rigid or (view is not None
                                       and view.finished(f"crest/{name}")):
            continue
        lines.append("mkdir -p crest")
        if not exists(f"crest/{name}"):
            lines.append(crest_line(name, plan.solvent, plan.cores))
        lines.append(f"orcamon run crest/{name} --no-focus")
        lines.append(f"orcamon wait crest/{name} --until done --timeout {plan.timeout('CREST_TIMEOUT')}")
    if view is None or not view.finished("ec"):
        # A docking job that kept no pose because DOCKER's topology check
        # rejected them, as when the pair reacts as it docks, is moved aside
        # and docked once more without the check: the optimised EC then holds
        # whatever formed, and `propose --resolve` names it (#297).
        retry = (view is not None and not exists(TOPOLOGY_ASIDE)
                 and view.flagged("ec", "docker_topology"))
        if retry:
            lines.append("# ec: DOCKER kept no pose, its topology check rejecting "
                         "every optimisation: docked again without the check")
            lines.append(f"mv ec {TOPOLOGY_ASIDE}")
        if retry or not exists("ec"):
            lines.append(f"orcamon dock {plan.dock_job(plan.host)} "
                         f"{plan.dock_job(plan.guest)} "
                         f"--host-atom {plan.host_atom} --guest-atom {plan.guest_atom}"
                         + (f" --guest-points {plan.points}" if plan.points else "")
                         + (f" --solvent {plan.solvent}" if plan.solvent else "")
                         + (" --no-topology-check"
                            if retry or exists(TOPOLOGY_ASIDE) else "")
                         + " --no-focus --draft ec")
        lines.append("orcamon run ec --no-focus")
        lines.append(f"orcamon wait ec --until done --timeout {plan.timeout('DOCK_TIMEOUT')}")
    return lines


def _chain_from_tree(plan: Plan) -> list:
    ec_i, ec_j = plan.docked() or (plan.host_atom,
                                   plan.drafts[plan.host].count + plan.guest_atom)
    lines = []
    for number in plan.numbers:
        lines += _chain(plan, f"ec-{number}", number, ec_i, ec_j)
    return lines


def _chain(plan: Plan, ec: str, number: int, ec_i: int, ec_j: int,
           failed_ts=(), failed_jobs=(), attempted=()) -> list:
    """The next step of one encounter complex's chain, from the set and the
    tree: the optimised EC, the resolved set, the Aligned EC, the push and
    the Target complex, the NEB-TS, the gate, the IRC and endpoints, and the
    push's fallback TS."""
    view = plan.view
    lines = []

    def done(job):
        return view is not None and view.finished(job)

    def stop(marker):
        lines.append(f"# {ec}: {marker}")
        return True

    def announce(key, line):
        lines.extend(plan.announce((ec, *key), line))

    # 1. the optimised EC
    if not done(f"{ec}/opt"):
        point = plan.opt_point(number)
        lines.append(f"orcamon derive ec --point {point} "
                     f"--keywords {keywords('Opt', plan.pal, plan.solvent)} --no-focus "
                     f"--draft {ec}/opt")
        lines.append(f"# the draft's %geom block: MaxIter {MAX_ITER}")
        lines.append(f"orcamon run {ec}/opt --no-focus")
        lines.append(f"orcamon wait {ec}/opt --until done --timeout {plan.timeout('OPT_TIMEOUT')}")
        return lines

    # 2. the set resolved to this EC
    refusal = plan.refusal(ec)
    if refusal:
        from . import scorer
        stage = ("barrierless, product reached" if scorer.PRODUCT_REACHED in refusal
                 else "another reaction" if scorer.REACTED in refusal
                 else "built failed")
        stop(f"{stage}: {refusal}")
        return lines
    set_job = f"{ec}/set.json"
    if plan.set_document(ec) is None:
        lines.append(f"orcamon propose --resolve {ec}/opt --out {set_job}")
        return lines
    pairs = plan.set_pairs(ec)

    # 3. the Aligned EC, approached in steps so no forming pair jumps in one
    if not done(f"{ec}/aligned-constrained"):
        step = next(step for step in range(1, ALIGN_STEPS + 1)
                    if step == ALIGN_STEPS or not done(f"{ec}/align/s{step}"))
        lines += _aligned_step(plan, ec, step)
        return lines
    if not done(f"{ec}/aligned"):
        lines.append(f"orcamon derive {ec}/aligned-constrained --like {ec}/opt "
                     f"--no-focus --draft {ec}/aligned")
        lines.append(f"orcamon run {ec}/aligned --no-focus")
        lines.append(f"orcamon wait {ec}/aligned --until done --timeout "
                     f"{plan.timeout('ALIGNED_TIMEOUT')}")
        return lines
    aligned = plan.check(f"{ec}/opt", f"{ec}/aligned", set_job)
    announce(("aligned-check",), f"orcamon changes {ec}/opt {ec}/aligned "
             f"--against {set_job}")
    if aligned is True:
        stop("barrierless, product reached: the Aligned EC is the set's product")
        return lines

    # 4. the push from S, and the free optimisation into the Target complex
    source = plan.source(ec)
    pending, target = _push_chain(plan, ec, source, set_job)
    lines += pending
    reverted = target is False
    if reverted and plan.moved(source, f"{ec}/target") is not True:
        # A Target complex back at S gives NEB-TS no product end, but the
        # push profile still has its peak: the fallback looks for the TS there.
        lines.extend(plan.announce((ec, "reverted"), f"# {ec}: the Target complex "
                                   f"reverted to S: the push fallback looks for the TS"))
        return lines + _push_fallback(plan, ec, number, failed_jobs, reverted=True)
    if reverted:
        # A Target complex that reverted to another minimum is a product end:
        # NEB-TS looks for the TS to it, and the IRC says what it connects.
        lines.extend(plan.announce((ec, "reverted"), f"# {ec}: the Target complex "
                                   f"reverted to another minimum: NEB-TS looks for "
                                   f"the TS to it"))
    elif pending and target is not True:
        return lines

    # 5. the NEB-TS and its gate
    ts_job = f"{ec}/ts"
    if not done(ts_job):
        if ec in failed_ts or ec in attempted:
            return _push_fallback(plan, ec, number, failed_jobs, reverted=reverted)
        # `--like` takes the optimised EC's constraint-free input: a constrained
        # S's Constraints group is one ORCA refuses in an NEB.
        guess = ""
        if plan.peak_guess:
            decision, value = plan.push_decision(ec)
            if decision == "guess":
                guess = f"--neb-ts-guess {ec}/push/s{value}/job.xyz "
        lines.append(f"orcamon derive {source} --like {ec}/opt --neb-ts {ec}/target "
                     f"--neb-images 8 {guess}"
                     f"--keywords {keywords('NEB-TS Freq', plan.pal, plan.solvent)} --no-focus "
                     f"--draft {ts_job}")
        lines.append(f"orcamon run {ts_job} --no-focus")
        lines.append(f"orcamon wait {ts_job} --until done --timeout {plan.timeout('NEB_TIMEOUT')}")
        return lines
    passed = gate(view, ts_job, pairs) if view is not None else None
    if plan.neb_edge(ec):
        if reverted:
            # No barrier to the minimum it reverted to: the push's peak may
            # still hold the TS beyond it.
            return _push_fallback(plan, ec, number, failed_jobs, reverted=True)
        stop("barrierless, product reached: the NEB-TS path's highest image is an end")
        return lines
    if passed is not True:
        return _push_fallback(plan, ec, number, failed_jobs, reverted=reverted)

    earlier = duplicate(plan, ts_job, number, ec) if view is not None else None
    if earlier:
        stop(f"duplicate of {earlier}'s TS; the chain stops here")
        return lines

    # 7. the IRC and the endpoints
    notes, pending = _irc_chain(plan, ec, ts_job)
    lines += notes + pending
    if pending:
        return lines
    announce(("irc-check",), f"orcamon changes {ts_job}/RC {ts_job}/PC "
             f"--against {set_job}")
    # The endpoints the scorer reads: a displaced retry's, when there is one.
    rc, pc = (f"{ts_job}/{side}-2" if view.exists(f"{ts_job}/{side}-2")
              else f"{ts_job}/{side}" for side in ("RC", "PC"))
    if plan.check(rc, pc, set_job) is False and plan.push_decision(ec)[0] == "guess":
        # A saddle whose IRC is another reaction lies off the path between
        # S and the Target complex: the push's peak may hold the planned one.
        lines.extend(plan.announce((ec, "irc-another"), f"# {ec}: the NEB-TS's IRC "
                                   f"is another reaction: the push fallback looks "
                                   f"for the planned TS"))
        return lines + _push_fallback(plan, ec, number, failed_jobs, reverted=reverted)
    lines.append(f"# {ec}: the chain is finished (RC and PC are minima)")
    return lines


def _irc_chain(plan: Plan, ec: str, ts_job: str) -> tuple:
    """The IRC and the two endpoints under a passing TS: (the notes on soft
    modes taken as minima, the next unfinished step or the stop). The second
    is empty when both endpoints are clean, so the chain goes on to the IRC's
    set check even on a pass whose only line is a note."""
    view = plan.view
    lines = []
    notes = []

    def done(job):
        return view is not None and view.finished(job)

    def stop(marker):
        lines.append(f"# {ec}: {marker}")
        return notes, lines

    if not done(f"{ts_job}/irc"):
        lines.append(f"orcamon derive {ts_job} --irc --irc-steps {FRAMES} "
                     f"--keywords {keywords('IRC', plan.pal, plan.solvent)} --no-focus "
                     f"--draft {ts_job}/irc")
        lines.append(f"orcamon run {ts_job}/irc --no-focus")
        lines.append(f"orcamon wait {ts_job}/irc --until done --timeout {plan.timeout('IRC_TIMEOUT')}")
        return notes, lines
    from . import scorer

    def kept(retry):
        """Whether the retry keeps a mode a minimum may not keep; a soft one
        is named once and the endpoint passes."""
        modes = view.imaginary(retry) if view is not None else None
        if scorer.stiff_modes(modes):
            return True
        if modes:
            cm1 = ", ".join(f"{mode['cm1']:.0f}" for mode in modes)
            notes.extend(plan.announce(
                (ec, retry, "soft"),
                f"# {ec}: {retry} keeps a soft mode ({cm1} cm-1, under "
                f"{scorer.SOFT_MODE:.0f}): taken as a minimum"))
        return False

    rc_point, pc_point = plan.irc_points(ec, ts_job)
    for side, point in (("RC", rc_point), ("PC", pc_point)):
        job = f"{ts_job}/{side}"
        retry = f"{job}-2"
        if not done(job):
            if not done(retry):
                lines.append(f"orcamon derive {ts_job}/irc --point {point} "
                             f"--keywords {keywords('Opt Freq', plan.pal, plan.solvent)} "
                             f"--inhess {ts_job} --no-focus --draft {job}")
                lines.append(f"orcamon run {job} --no-focus")
                lines.append(f"orcamon wait {job} --until done --timeout {plan.timeout('OPT_TIMEOUT')}")
                return notes, lines
            if kept(retry):
                return stop(f"endpoints failed: {retry} keeps an imaginary mode")
            continue
        if view is not None and view.imaginary(job) is None:
            # An optimisation that stopped at its iteration limit has no
            # frequencies. It started from the TS's Hessian; the retry starts
            # from its last geometry with the optimised EC's input, so its own.
            if not done(retry):
                lines.append(f"orcamon derive {job} --like {ec}/opt "
                             f"--keywords {keywords('Opt Freq', plan.pal, plan.solvent)} "
                             f"--no-focus --draft {retry}")
                lines.append(f"orcamon run {retry} --no-focus")
                lines.append(f"orcamon wait {retry} --until done --timeout {plan.timeout('OPT_TIMEOUT')}")
                return notes, lines
            if view.imaginary(retry) is None:
                return stop(f"endpoints failed: {retry} has no frequencies")
            if kept(retry):
                return stop(f"endpoints failed: {retry} keeps an imaginary mode")
            continue
        if view is not None and view.imaginary(job):
            if not done(retry):
                # The endpoint's own Hessian, from its frequencies, where the
                # TS's would carry the saddle's curvature into the retry (#297).
                lines.append(f"orcamon displace {job} --mode {plan.mode_of(job)} "
                             f"--inhess {job} --no-focus --draft {retry}")
                lines.append(f"orcamon run {retry} --no-focus")
                lines.append(f"orcamon wait {retry} --until done --timeout {plan.timeout('OPT_TIMEOUT')}")
                return notes, lines
            if kept(retry):
                return stop(f"endpoints failed: {retry} keeps an imaginary mode")
    return notes, lines


def _push_chain(plan: Plan, ec: str, source: str, set_job: str):
    """The push's next step: s1..sN, each from the step before and each
    holding the set's bonds at its fraction of the way from S, then the free
    optimisation into the Target complex and the set's change check. Returns
    (the lines to print, whether the Target complex matched): the caller
    goes on to the NEB-TS when it matched or reverted to another minimum,
    stops on a pending step, and goes to the push fallback on a revert to S."""
    view = plan.view

    def finished(job):
        return view is not None and view.finished(job)

    lines = []
    for step in range(1, PUSH_STEPS + 1):
        job = f"{ec}/push/s{step}"
        previous = source if step == 1 else f"{ec}/push/s{step - 1}"
        held = plan.held_pairs(ec)
        if finished(job):
            # A step that formed or broke a bond outside the set is moved
            # aside and redone from the step before, with those pairs held
            # where that step has them.
            redo = next(number for number in range(1, PUSH_REDOS + 2)
                        if not view.exists(f"{job}-unheld-{number}"))
            strayed = [pair for pair in plan.unplanned(ec, source, job, redo)
                       if pair not in held]
            if not strayed or redo > PUSH_REDOS or view.exists(f"{job}-refused"):
                continue
            pairs = " ".join(f"{i}-{j}" for i, j in strayed)
            lines.append(f"# {ec}: push step {step} changed {pairs} outside the set: "
                         f"redone with them held")
            lines.append(f"mv {job} {job}-unheld-{redo}")
            held = sorted(set(held) | set(strayed))
        holds = "".join(f" --push-hold {i} {j}" for i, j in held)
        lines.append(f"orcamon derive {previous} --from-set {set_job} --stage target "
                     f"--push {step}/{PUSH_STEPS} --push-start {source}{holds} "
                     f"--keywords {keywords('Opt', plan.pal, plan.solvent)} --no-focus "
                     f"--draft {job}")
        lines.append(f"orcamon run {job} --no-focus")
        lines.append(f"orcamon wait {job} --until done --timeout "
                     f"{plan.timeout('PUSH_TIMEOUT')}")
        return lines, None
    if not finished(f"{ec}/target"):
        lines.append(f"orcamon derive {ec}/push/s{PUSH_STEPS} --like {ec}/opt "
                     f"--no-focus --draft {ec}/target")
        lines.append(f"orcamon run {ec}/target --no-focus")
        lines.append(f"orcamon wait {ec}/target --until done --timeout "
                     f"{plan.timeout('TARGET_TIMEOUT')}")
        return lines, None
    target = plan.check(source, f"{ec}/target", set_job)
    lines.extend(plan.announce((ec, "target-check"),
                               f"orcamon changes {source} {ec}/target "
                               f"--against {set_job}"))
    return lines, target


def _push_fallback(plan: Plan, ec: str, number: int, failed_jobs,
                   reverted: bool = False) -> list:
    """The fallback under `ec-G/push/ts`: the guess from the push profile,
    the OptTS with the set's atoms active, its gate, duplicates, IRC and
    endpoints. `reverted` is a Target complex that reverted, whose profile
    with no interior maximum is no stable product, not no barrier."""
    view = plan.view
    ts_job = f"{ec}/push/ts"
    lines = []

    def done(job):
        return view is not None and view.finished(job)

    def stop(marker):
        lines.append(f"# {ec}: {marker}")
        return lines

    if not done(ts_job):
        if ts_job in failed_jobs:
            return stop("gate failed: no TS passed")
        decision, value = plan.push_decision(ec)
        if decision == "none":
            if reverted:
                return stop(f"no stable product: the Target complex reverted, "
                            f"and {value}")
            return stop(f"no barrier: {value}")
        if decision == "unknown":
            return stop("gate failed: no TS passed")
        atoms = " ".join(str(atom) for atom in plan.set_atoms(ec))
        lines.append(f"orcamon derive {ec}/push/s{value} --like {ec}/opt "
                     f"--keywords {keywords('OptTS Freq', plan.pal, plan.solvent)} "
                     f"--no-focus --draft {ts_job}")
        lines.append(f"orcamon run {ts_job} --no-focus")
        lines.append(f"orcamon wait {ts_job} --until done --timeout "
                     f"{plan.timeout('TS_TIMEOUT')}")
        lines.append(f"# the draft's %geom block: Calc_Hess true, "
                     f"TS_Active_Atoms {{{atoms}}} end")
        return lines
    pairs = plan.set_pairs(ec)
    passed = gate(view, ts_job, pairs) if view is not None else None
    if passed is not True:
        return stop("gate failed: no TS passed")
    earlier = duplicate(plan, ts_job, number, ec) if view is not None else None
    if earlier:
        return stop(f"duplicate of {earlier}'s TS; the chain stops here")
    notes, pending = _irc_chain(plan, ec, ts_job)
    lines += notes + pending
    if pending:
        return lines
    lines.extend(plan.announce((ec, "push-irc-check"),
                               f"orcamon changes {ts_job}/RC {ts_job}/PC "
                               f"--against {ec}/set.json"))
    lines.append(f"# {ec}: the chain is finished (RC and PC are minima)")
    return lines


def gate(view: View, job: str, pairs) -> bool:
    """Exactly one imaginary mode of `scorer.SOFT_MODE` or more, with any
    softer ones beside it, and it moves the set: the scorer's rule,
    `scorer.mode_moves_the_set`, over the 8 atoms `freqs --mode` lists."""
    from . import scorer

    if view is None or not view.exists(job) or not pairs:
        return False
    imaginary = view.imaginary(job)
    stiff = scorer.stiff_modes(imaginary)
    if imaginary is None or len(stiff) != 1:
        return False
    document = view.reader.json("freqs", job, "--mode", str(stiff[0]["mode"]), "--json")
    rows = ((document or {}).get("mode") or {}).get("atoms") or []
    return scorer.mode_moves_the_set(rows, pairs)


def passing_ts(view: View, ec: str, pairs):
    """The TS of one encounter complex that passed the gate: its NEB-TS
    `ec/ts` or its fallback `ec/push/ts`."""
    for job in (f"{ec}/ts", f"{ec}/push/ts"):
        if view.exists(job) and gate(view, job, pairs):
            return job
    return None


def duplicate(plan: Plan, job: str, number: int, ec: str):
    """The lower-numbered EC whose passing TS this one repeats, or None: the
    energy within 0.4 kJ/mol, the imaginary frequency within 5 cm-1 and every
    changed bond in the set within 0.02 A. Each EC's pairs are measured on its
    own TS (#283), so two ECs that resolved the set to different
    symmetry-equivalent atoms still merge. Only a lower EC's TS that passed
    the gate is compared; an EC the docking job kept no pose for is none."""
    if number <= 1:
        return None
    view = plan.view
    from . import scorer

    energy = view.energy(job)
    imaginary = scorer.stiff_modes(view.imaginary(job))
    pairs = plan.set_pairs(ec)
    if energy is None or not imaginary or not pairs:
        return None
    distances = [view.measure(job, one, other) for one, other in pairs]
    if any(distance is None for distance in distances):
        return None
    for lower in range(1, number):
        lower_ec = f"ec-{lower}"
        lower_pairs = plan.set_pairs(lower_ec) or pairs
        earlier = passing_ts(view, lower_ec, lower_pairs)
        if earlier is None:
            continue
        other_energy = view.energy(earlier)
        other_imaginary = scorer.stiff_modes(view.imaginary(earlier))
        if other_energy is None or not other_imaginary:
            continue
        if abs(energy - other_energy) * HARTREE_KJ > ONE_ENERGY:
            continue
        if abs(imaginary[0]["cm1"] - other_imaginary[0]["cm1"]) > ONE_FREQUENCY:
            continue
        if len(lower_pairs) != len(pairs):
            continue
        agrees = True
        for (one, other), distance, (lower_one, lower_other) in zip(
                pairs, distances, lower_pairs):
            other_distance = view.measure(earlier, lower_one, lower_other)
            if other_distance is None or abs(distance - other_distance) > ONE_DISTANCE:
                agrees = False
                break
        if agrees:
            return lower_ec
    return None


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
    if line.startswith("mv "):
        source, target = shlex.split(line)[1:3]
        (tree / source).rename(tree / target)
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


def restore_unheld(tree, job: str) -> bool:
    """A held redo of a push step that ORCA refused, such as one whose holds
    it could not impose together: the redo is moved aside as `-refused` and
    the step's latest unheld run moved back, so the guard never ends a chain
    the push without it would have gone on with. False for any other job."""
    if not re.fullmatch(r"ec-\d+/push/s\d+", job):
        return False
    tree = Path(tree)
    runs = [number for number in range(1, PUSH_REDOS + 1)
            if (tree / f"{job}-unheld-{number}").is_dir()]
    if not runs or (tree / f"{job}-refused").exists():
        return False
    (tree / job).rename(tree / f"{job}-refused")
    (tree / f"{job}-unheld-{runs[-1]}").rename(tree / job)
    return True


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


# How often a conformer search's `wait` is run again when it exited non-zero
# and `show` then said the job still runs: enough to ride out a transient
# misread, few enough that a lasting one cannot spin until the deadline.
SEARCH_REWAITS = 3


def _line_failure(line: str, done, shown: str) -> dict:
    """What a line that exited non-zero printed, and the status `show` gave
    right after: a failure that names its cause (#302)."""
    return {"line": line, "exit": done.returncode,
            "output": (done.stdout + done.stderr).strip()[-300:], "show": shown}


def _failure_text(failure: dict) -> str:
    return (f"`{failure['line']}` exited {failure['exit']}, then `show` says "
            f"{failure['show']}: {failure['output']!r}")


def _search_waited(job: str, line: str, done, wait, shown, over, log) -> tuple:
    """What a conformer search's `wait` that exited non-zero means, as
    (`finished`, `failed` or `limit`, the failure it records).

    `show`, asked right after, has the word, not the exit code, as in the
    chains: one `wait` poll can meet a job `stopped` that a later read calls
    finished (#302). A job `show` calls finished goes on; one it calls
    failed or stopped failed; one it calls still running is waited for
    again, up to SEARCH_REWAITS times, before the deadline; anything else
    failed, or reached the limit past the deadline. Each non-zero exit is
    logged with what it printed and what `show` said. `wait()` runs the
    line again and returns it with its result."""
    for attempt in range(SEARCH_REWAITS + 1):
        failure = _line_failure(line, done, shown())
        log(f"#   {job}: {_failure_text(failure)}")
        if failure["show"] == "finished":
            return "finished", None
        if failure["show"] in ("failed", "stopped"):
            return "failed", failure
        if failure["show"] not in ("running", "quiet", "queued") \
                or attempt == SEARCH_REWAITS:
            return ("limit" if over() else "failed"), failure
        if over():
            return "limit", failure
        line, done = wait()
        if done is None:
            return "limit", failure
        if done.returncode == 0:
            return "finished", None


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


def ts_geom(path, atoms) -> None:
    """The `%geom` lines `reaction.md` adds to a TS draft: an exact Hessian
    and every atom the set changes."""
    geom_lines(path, ["Calc_Hess true",
                      f"TS_Active_Atoms {{{' '.join(str(atom) for atom in atoms)}}} end"])


def run_key(run: dict) -> tuple:
    """A run's own key: its reactant pair, its CGR class and the route it is
    given its set by. The run's position in the list is not part of it, so a
    benchmark narrowed by --entries and a full one find the same runs."""
    return (run["pair_key"], run["cgr"], run.get("given") or "set")


def finished_runs(lines: list, run: dict) -> bool:
    """Whether the store already holds a finished run for this run's key."""
    wanted = run_key(run)
    for line in lines:
        if (line.get("arm") or "procedure") != "procedure":
            continue
        cgr_class = line.get("cgr")
        if cgr_class is not None and (line.get("pair_key"), cgr_class,
                                      line.get("given") or "set") == wanted:
            return True
    return False


def tree_key(tree) -> tuple | None:
    """The run key a tree holds, from the `run.key` file a run writes first.
    None for a tree that carries none (one a test or an older run built)."""
    try:
        document = json.loads((Path(tree) / "run.key").read_text())
        return (document["pair_key"], document["cgr"],
                document.get("given") or "set")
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
        "pair_key": run["pair_key"], "cgr": run["cgr"],
        "given": run.get("given") or "set"}) + "\n")
    return tree


def run_all(arm, root, document: dict, binaries: dict, cores: int,
            limit_seconds: float, outcomes, wanted=None, log=print,
            created=None, given: str = "set", peak_guess: bool = False,
            development: bool = False) -> list:
    """Play every run on the person's binaries, store each as it lands, and
    return the scored results. `created` collects the trees this invocation
    worked in, for `cleanup`; `development` labels the record a development
    line."""
    global CHILDREN
    CHILDREN = Children()
    import threading
    import time

    from . import record, scorer, store

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    by_id = {entry["id"]: entry for entry in document["entries"]}
    chosen = runs(document, wanted or None, given, peak_guess)
    saved = store.read(outcomes)
    drafts = Drafts(arm, arm.scratch)
    driver = "the procedure arm (no model)" + (
        ", the NEB-TS guessed from the push's peak" if peak_guess else "")
    header = facts(binaries, cores, limit_seconds, driver=driver)
    if development:
        header["line"] = record.DEVELOPMENT
    append_header(outcomes, header)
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
            siblings = [other for other in document["entries"]
                        if other["scope"] == listing.IN_SCOPE
                        and other["pair_key"] == run["pair_key"]
                        and other["id"] not in run["serves"]]
            for entry_id in run["serves"]:
                result = scorer.score_entry(by_id[entry_id], reader, tree, siblings)
                result.update({"arm": "procedure", "wall_s": wall_s,
                               "cgr": run["cgr"],
                               "given": run.get("given") or "set",
                               "option": 1 if run.get("given") == "product" else None})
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


def _topology_retry(plan: Plan, tree, state: dict) -> bool:
    """Whether the prefix stopped at a docking job DOCKER's topology check
    emptied that has not been docked again without it."""
    return (state["failed"] == ["ec"] and not state["limit"]
            and not (Path(tree) / TOPOLOGY_ASIDE).exists()
            and plan.view.flagged("ec", "docker_topology"))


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
             "resumed": set(), "unrunnable": None, "neb_failed": set(),
             "ts_failed": set(), "attempted": set(), "failure": None}

    try:
        found = {name: drafts.ensure(tree, name,
                                     run["smiles"][0 if name == "A" else 1],
                                     entry.get("multiplicity"))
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

    def refused_set(tree, line, done):
        """`propose` refused the set it was asked to write: its message goes
        beside the set's path, where the scorer reads it as built failed."""
        import shlex

        argv = shlex.split(line)
        out = argv[argv.index("--out") + 1] if "--out" in argv else "set.json"
        path = Path(tree) / out
        refusal = path.parent / "set.refused"
        refusal.parent.mkdir(parents=True, exist_ok=True)
        refusal.write_text((done.stdout + done.stderr).strip()[-300:] + "\n")

    # The conformer searches run first, each alone with every CPU: the guest
    # points the docking job takes are read from their finished ensembles.
    for name in ("A", "B"):
        if found[name].rigid or view.finished(f"crest/{name}"):
            continue
        (tree / "crest").mkdir(exist_ok=True)
        for line in (
                crest_line(name, run.get("solvent"), cores),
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
            if line.startswith("orcamon wait"):
                def rewait(job=job):
                    again = (f"orcamon wait {job} --until done --timeout "
                             f"{max(1, int(deadline - time.time()))}")
                    return again, execute_line(again)

                outcome, failure = _search_waited(
                    job, line, done, wait=rewait,
                    shown=lambda: status(arm, tree, env, job),
                    over=lambda: active["stop"].is_set() or time.time() >= deadline,
                    log=log)
                if outcome == "finished":
                    continue
                state[outcome].append(job)
                state["failure"] = failure
                break
            state["failure"] = _line_failure(line, done, status(arm, tree, env, job))
            log(f"#   {job}: {_failure_text(state['failure'])}")
            if line.startswith("orcamon run") and job in state["resumed"] \
                    and not view.finished(job):
                state["unrunnable"] = (job, (done.stdout + done.stderr).strip()[-300:])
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
    for attempt in (1, 2):
        for line in _plan_prefix(plan):
            if active["stop"].is_set() or time.time() >= deadline:
                state["limit"].append(state["last"])
                break
            if line.startswith("mv "):
                # The moved job is no longer the interrupted draft it may have been.
                preexisting.discard(shlex.split(line)[1])
            done = execute_line(line)
            if not line.startswith("orcamon "):
                continue
            verb = line.split()[1]
            if verb in ("new", "derive", "dock", "displace") and done is not None \
                    and done.returncode != 0:
                state["failed"].append(refused(done, line))
                break
            if verb == "propose" and done is not None and done.returncode != 0:
                refused_set(tree, line, done)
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
        # A docking job that failed with DOCKER's topology flag gets one more
        # pass: its lines now move it aside and dock without the check.
        if attempt == 1 and _topology_retry(plan, tree, state):
            state["failed"].clear()
            continue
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
    plan.settle_ecs()

    def chain(number: int) -> None:
        ec = f"ec-{number}"
        (tree / ec).mkdir(parents=True, exist_ok=True)
        while not active["stop"].is_set():
            if time.time() >= deadline:
                state["limit"].append(state["last"])
                return
            lines = _chain(plan, ec, number, ec_i, ec_j,
                           failed_ts=state["neb_failed"],
                           failed_jobs=state["ts_failed"],
                           attempted=state["attempted"])
            steps = [line for line in lines if line.startswith(("orcamon ", "mv "))]
            if not steps:
                return
            for line in steps:
                if active["stop"].is_set():
                    return
                if line.startswith("mv "):
                    # The push guard moves a step aside before redoing it.
                    execute_line(line)
                    continue
                verb = line.split()[1]
                if verb in ("derive", "displace"):
                    draft = _draft_of(line)
                    if draft:
                        (tree / Path(draft).parent).mkdir(parents=True,
                                                          exist_ok=True)
                if verb in ("derive", "displace") and drafted(_draft_of(line)):
                    # The interrupted run wrote this draft; the run line
                    # after it starts it again with --rerun.
                    continue
                done = execute_line(line)
                if verb == "run" and _job_of(line) == f"{ec}/ts":
                    state["attempted"].add(ec)
                if verb == "changes" and done is not None:
                    log(f"{line} -> {' '.join((done.stdout or '').split())}")
                if verb == "derive":
                    draft = _draft_of(line)
                    if draft.endswith("/opt"):
                        opt_geom(tree / draft / "job.inp")
                    if draft.endswith("/push/ts"):
                        ts_geom(tree / draft / "job.inp", plan.set_atoms(ec))
                    if done is not None and done.returncode != 0:
                        state["failed"].append(refused(done, line))
                        return
                    continue
                if verb == "propose":
                    if done is not None and done.returncode != 0:
                        refused_set(tree, line, done)
                        return
                    continue
                if verb == "displace":
                    if done is not None and done.returncode != 0:
                        state["failed"].append(refused(done, line))
                        return
                    continue
                if verb == "run" and done is not None and done.returncode != 0:
                    job = _job_of(line)
                    if job == f"{ec}/ts":
                        # The NEB-TS failed: the next pass falls back to the
                        # push's TS, never recording the NEB job as failed.
                        state["neb_failed"].add(ec)
                        break
                    if job == f"{ec}/push/ts":
                        state["ts_failed"].add(job)
                        return
                    if restore_unheld(tree, job):
                        break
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
                        if job == f"{ec}/ts":
                            # The NEB-TS failed: the next pass falls back to
                            # the push, and the NEB job is never the run's
                            # failed job.
                            state["neb_failed"].add(ec)
                            continue
                        if job == f"{ec}/push/ts":
                            # The fallback's OptTS failed after `run`'s
                            # settle window: the stage is the gate's, as
                            # when `run` itself reports it.
                            state["ts_failed"].add(job)
                            return
                        if restore_unheld(tree, job):
                            break
                        state["failed"].append(job)
                        return
                    if done is not None and done.returncode != 0:
                        if time.time() >= deadline:
                            state["limit"].append(job)
                            return
                        # Still running for another reason: wait again.

    threads = [threading.Thread(target=chain, args=(number,), daemon=True)
               for number in plan.numbers]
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
        document = {"failed_job": state["failed"][0]}
        if state.get("failure"):
            document["failure"] = state["failure"]
        write_run_json(tree, document)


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
