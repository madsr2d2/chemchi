"""A two-partner exploration's starts: each Candidate's Aligned ECs.

An Aligned EC is partner B placed rigidly against partner A so that each bond
the Candidate's set forms between them sits at its covalent sum +
`ALIGNED_EXTRA` with no other contact closer than its clash limit (the fit,
`build/aligned.py`), then relaxed once in xtb with those distances held. The
start is a per-Candidate record: its folder `aligned/<name>/` and its
the step's plan entry carry the set's signature, and its name carries that
signature, its conformer pair and a hash of its inputs, so a changed input
builds a new start and never reuses an old one.

The conformer pairs a Candidate's starts are built from are chosen here, as
are the symmetry images of its set the fit tries.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import itertools
import json
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path

from . import chain, pot_pools as expools
from .candidates import Candidates
from . import graph as graphs
from .pot_shared import (atomic_write_text, child_env, set_signature,
                         stage_resources)
from .geometry import read_xyz

# The fit's held relaxation: xtb's `$constrain` force constant.
FORCE_CONSTANT = 1.0

# The symmetry images of a set the fit tries are at most this many, the set
# itself first, and at most this many choices of images are asked of a
# partner's graph. A set of a few atoms has far fewer than either.
MAX_IMAGES = 24
CHOICE_LIMIT = 4000

START_FOLDER = "starts"
RECORD = "start.json"
RECORD_SCHEMA = 1

# A start's files, beside its record.
FIT_INPUT = "fit-input.xyz"
RELAX_INPUT = "relax.xyz"
HOLD_INPUT = "hold.inp"
RELAX_OUTPUT = "job.out"
RELAXED = "xtbopt.xyz"


@dataclass(frozen=True)
class Conformer:
    """One conformer of a partner: its number in the pool it came from, its
    atoms in the partner's own order and its energy in Eh."""
    number: int
    atoms: tuple
    energy_eh: float


def _text(atoms) -> str:
    return "".join(f"{element} {x:.6f} {y:.6f} {z:.6f}\n"
                   for element, x, y, z in atoms)


def _xyz(atoms, comment: str) -> str:
    return f"{len(atoms)}\n{comment}\n" + _text(atoms)


def _digest(text: str, size: int = 8) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:size]


# --------------------------------------------------------------------------
# The conformers and their pairs
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Xtb:
    """The xtb binary a build runs, the plan's solvent and the environment."""
    path: Path
    solvent: str | None
    env: dict


def rigid_conformer(name: str, draft: chain.Draft, folder: Path,
                    xtb: Xtb) -> tuple[Conformer, str | None]:
    """A rigid partner's one geometry: its own draft optimised at GFN2 in the
    plan's solvent, in the draft's atom order, in `aligned/rigid-<name>/`. A
    finished optimisation of the same atoms, charge, spin and solvent is
    reused. An optimisation that leaves no geometry gives the draft's own
    geometry and a note saying so."""
    charge = int(str(draft.charge or 0))
    unpaired = max(0, int(str(draft.mult or 1)) - 1)
    atoms = tuple(tuple(atom) for atom in draft.atoms)
    identity = _digest(json.dumps(
        [_text(atoms), charge, unpaired, xtb.solvent]))
    directory = folder / START_FOLDER / f"rigid-{name}"
    marker = directory / "identity"
    final = directory / "job.xtbopt.xyz"
    if not (marker.is_file() and marker.read_text().strip() == identity
            and final.is_file() and _normal(directory / RELAX_OUTPUT)):
        directory.mkdir(parents=True, exist_ok=True)
        marker.unlink(missing_ok=True)
        final.unlink(missing_ok=True)
        (directory / "job.xyz").write_text(_xyz(atoms, f"partner {name}"))
        command = [str(xtb.path), "job.xyz", "--gfn", "2", "--opt",
                   "--namespace", "job", "--chrg", str(charge),
                   "--uhf", str(unpaired)]
        if xtb.solvent:
            command += ["--alpb", xtb.solvent]
        (directory / "job.xtb").write_text(" ".join(command) + "\n")
        try:
            done = subprocess.run(
                command, cwd=directory, stdin=subprocess.DEVNULL,
                capture_output=True, text=True, env=_thread_env(xtb.env),
                timeout=900.0)
            (directory / RELAX_OUTPUT).write_text(done.stdout + done.stderr)
        except (OSError, subprocess.TimeoutExpired) as exc:
            (directory / RELAX_OUTPUT).write_text(f"{exc}\n")
        if final.is_file() and _normal(directory / RELAX_OUTPUT):
            marker.write_text(identity + "\n")
    relaxed = (read_xyz(final)
               if final.is_file() and _normal(directory / RELAX_OUTPUT)
               else None)
    if relaxed is None or len(relaxed) != len(atoms):
        return Conformer(1, atoms, 0.0), (
            f"partner {name} could not be optimised for its Aligned ECs: "
            "its own geometry is used")
    energy = _relaxed_energy(directory / RELAX_OUTPUT, final)
    return Conformer(1, tuple(tuple(atom) for atom in relaxed),
                     0.0 if energy is None else energy), None


def _relaxed_energy(output: Path, geometry: Path) -> float | None:
    """The energy of an xtb run: the last `TOTAL ENERGY` line of its output,
    else the energy its geometry's comment states."""
    try:
        found = expools.text_energy(output.read_text(errors="replace"))
    except OSError:
        found = None
    if found is not None:
        return found
    return expools.comment_energy(geometry)


def partner_conformers(name: str, draft: chain.Draft, folder: Path,
                       xtb: Xtb) -> tuple[list[Conformer], list]:
    """The conformers a partner's Aligned ECs are built from, and the notes
    their reading made: a rigid partner's one optimised geometry, else its
    pool's members under `pools/<name>/`, whatever the pool's source, each in
    the partner's own atom order and numbered from 1 in the energy order its
    pool lists them."""
    if draft.rigid:
        conformer, note = rigid_conformer(name, draft, folder, xtb)
        return [conformer], ([note] if note else [])
    poses = expools.pool_poses(folder, name)
    elements = [atom[0] for atom in draft.atoms]
    found = [Conformer(pose.index, tuple(pose.atoms), pose.energy_eh)
             for pose in poses
             if [atom[0] for atom in pose.atoms] == elements]
    if not found:
        # A finished search that wrote no conformer file leaves nothing to
        # choose from: the partner's own geometry stands for it.
        atoms = tuple(tuple(atom) for atom in draft.atoms)
        return [Conformer(1, atoms, 0.0)], [
            f"partner {name}: its pool holds no conformer, so its own "
            "geometry is used for its Aligned ECs"]
    return found, []


def choose_pairs(first: list[Conformer], second: list[Conformer],
                 count: int) -> list[tuple[Conformer, Conformer]]:
    """The (A, B) conformer pairs a Candidate's starts are built from. The
    first is the pair with the lowest summed energy. Each next is the lowest-
    energy pair whose conformers no earlier start has used: a partner with
    every conformer already used (a rigid partner has one) is no constraint.
    Fewer than `count` come back when no such pair is left."""
    limit = max(0, count)
    top_a = sorted(first, key=lambda item: (item.energy_eh, item.number))[:limit]
    top_b = sorted(second, key=lambda item: (item.energy_eh, item.number))[:limit]
    ordered = sorted(
        ((a.energy_eh + b.energy_eh, a.number, b.number, a, b)
         for a in top_a for b in top_b),
        key=lambda row: row[:3])
    chosen: list = []
    used_a: set = set()
    used_b: set = set()
    while len(chosen) < limit:
        open_a = len(used_a) < len(top_a)
        open_b = len(used_b) < len(top_b)
        if not (open_a or open_b):
            break
        pick = next(((a, b) for _sum, _na, _nb, a, b in ordered
                     if (not open_a or a.number not in used_a)
                     and (not open_b or b.number not in used_b)), None)
        if pick is None:
            break
        chosen.append(pick)
        used_a.add(pick[0].number)
        used_b.add(pick[1].number)
    return chosen


# --------------------------------------------------------------------------
# The symmetry images of a set
# --------------------------------------------------------------------------
class Symmetry:
    """The symmetry images of a set under the partners' own automorphisms. An
    atom's image can only be an atom its graph refinement cannot tell from it,
    and a choice of images for every atom of the set is an image when some
    automorphism of the partner carries each atom onto its choice: the search
    asks the graph for that automorphism, never for the whole group."""

    def __init__(self, document: Candidates):
        self.partners = {item["label"]: item for item in document.partners}
        self._graphs: dict = {}
        self._images: dict = {}

    def _graph(self, label: str, marks: dict):
        item = self.partners[label]
        labels = [f"{element}#{marks[index]}" if index in marks else element
                  for index, element in enumerate(item["elements"])]
        return graphs.graph(labels, [(first, second, "")
                                     for first, second in item["bonds"]])

    def _classes(self, label: str) -> dict:
        if label not in self._graphs:
            item = self.partners[label]
            colours = graphs.colours(
                list(item["elements"]),
                [(first, second, "") for first, second in item["bonds"]])
            classes: dict = {}
            for index, colour in enumerate(colours):
                classes.setdefault(colour, []).append(index)
            self._graphs[label] = (colours, classes)
        return self._graphs[label]

    def partner_images(self, label: str, used: tuple) -> list:
        """The images of a partner's `used` atoms, as tuples in the order of
        `used`, the atoms themselves first."""
        key = (label, used)
        if key in self._images:
            return self._images[key]
        colours, classes = self._classes(label)
        one = self._graph(label, {atom: place for place, atom
                                  in enumerate(used)})
        found = [used]
        options = [classes[colours[atom]] for atom in used]
        tried = 0
        for choice in itertools.product(*options):
            tried += 1
            if tried > CHOICE_LIMIT or len(found) >= MAX_IMAGES:
                break
            if choice == used or len(set(choice)) != len(choice):
                continue
            other = self._graph(label, {atom: place for place, atom
                                        in enumerate(choice)})
            if graphs.mapping(one, other) is not None:
                found.append(choice)
        self._images[key] = found
        return found

    def images(self, changes: list) -> list[list]:
        """The distinct images of `changes`, the changes themselves first:
        each is the list of changes with every atom replaced by its image, in
        the same order. Two images that name the same bonds count once."""
        atoms: dict = {}
        for change in changes:
            for label, index in change["atoms"]:
                atoms.setdefault(label, set()).add(index)
        per_partner = []
        for label in sorted(atoms):
            used = tuple(sorted(atoms[label]))
            per_partner.append((label, used,
                                self.partner_images(label, used)))
        found_images: list = []
        signatures: set = set()
        for combination in itertools.product(
                *(images for _label, _used, images in per_partner)):
            by_label = {label: dict(zip(used, image, strict=True))
                        for (label, used, _images), image
                        in zip(per_partner, combination, strict=True)}
            image_changes = [
                {**change, "atoms": [[label, by_label[label][index]]
                                     for label, index in change["atoms"]]}
                for change in changes]
            signature = set_signature(image_changes)
            if signature in signatures:
                continue
            signatures.add(signature)
            found_images.append(image_changes)
            if len(found_images) >= MAX_IMAGES:
                break
        return found_images


def forming_pairs(changes: list) -> list:
    """The bonds a set forms between the partners as `(A index, B index)`,
    each atom's own index in its partner, in the set's order."""
    pairs = []
    for change in changes:
        if change["kind"] != graphs.FORMED:
            continue
        (first_label, first), (second_label, second) = change["atoms"]
        if first_label == second_label:
            continue
        pairs.append((first, second) if first_label == "A"
                     else (second, first))
    return pairs


_HBOND_ELEMENTS = frozenset({"O", "N", "S"})


def _spectator_anchor(symmetry: Symmetry, changes: list) -> list[tuple[int, int]]:
    """For a Spectator Candidate whose changes all lie on one partner, pick
    one H-bond docking pair `(A index, B index)` placing the untouched
    catalyst partner beside a reacting acceptor on the substrate."""
    touched = {label for change in changes for label, _idx in change["atoms"]}
    if len(touched) != 1 or len(symmetry.partners) != 2:
        return []
    sub_label = next(iter(touched))
    cat_label = next(lbl for lbl in symmetry.partners if lbl != sub_label)
    cat = symmetry.partners[cat_label]
    sub = symmetry.partners[sub_label]

    # Pick catalyst's first protic H (bonded to O/N/S), else first O/N/S, else 0.
    cat_el = cat["elements"]
    cat_adj: dict[int, list[int]] = {i: [] for i in range(len(cat_el))}
    for first, second in cat["bonds"]:
        cat_adj[first].append(second)
        cat_adj[second].append(first)
    cat_atom = next(
        (nb for i, el in enumerate(cat_el) if el in _HBOND_ELEMENTS
         for nb in cat_adj[i] if cat_el[nb] == "H"),
        next((i for i, el in enumerate(cat_el) if el in _HBOND_ELEMENTS), 0),
    )

    # Pick substrate's reacting acceptor: prefer a terminal O/N/S bonded to a
    # changed atom (e.g. carbonyl O), else a heteroatom in `changes`, else first.
    sub_el = sub["elements"]
    sub_adj: dict[int, list[int]] = {i: [] for i in range(len(sub_el))}
    for first, second in sub["bonds"]:
        sub_adj[first].append(second)
        sub_adj[second].append(first)
    changed_atoms = sorted({idx for change in changes
                            for lbl, idx in change["atoms"] if lbl == sub_label})
    sub_atom = next(
        (nb for idx in changed_atoms for nb in sub_adj[idx]
         if sub_el[nb] in _HBOND_ELEMENTS and len(sub_adj[nb]) == 1),
        next((idx for idx in changed_atoms if sub_el[idx] in _HBOND_ELEMENTS),
             changed_atoms[0]),
    )
    pair = (cat_atom, sub_atom) if cat_label == "A" else (sub_atom, cat_atom)
    return [pair]


def docking_pairs(symmetry: Symmetry, changes: list) -> list:
    """Cross-partner atom pairs `(A index, B index)` used to dock the partners:
    the forming cross-partner bonds, or a Spectator H-bond anchor when all
    changes lie on one partner."""
    pairs = forming_pairs(changes)
    return pairs if pairs else _spectator_anchor(symmetry, changes)


# --------------------------------------------------------------------------
# A start: its name, its record and its build
# --------------------------------------------------------------------------
@dataclass
class Start:
    """One built Aligned EC: the Candidate it belongs to, the conformer pair
    and the symmetry image it came from, its fit cost, the relaxed geometry
    and the set's changes as atom pairs in that geometry's numbering."""
    name: str
    answer: int
    signature: str
    a: int
    b: int
    image: int
    cost: float
    strained: bool
    forming: list
    energy_eh: float | None
    atoms: tuple
    pairs: list = field(default_factory=list)

    def entry(self) -> dict:
        """The start as the step's plan lists it."""
        return {"name": self.name, "answer": self.answer,
                "signature": self.signature,
                "conformers": {"A": self.a, "B": self.b},
                "image": self.image, "fit_cost": self.cost,
                "strained": self.strained, "forming": self.forming,
                "energy_eh": self.energy_eh, "pairs": self.pairs}


def input_hash(a: Conformer, b: Conformer, targets: list,
               system: tuple) -> str:
    """The hash of what a start is built from: the two conformer geometries,
    the target list, and the system's solvent, charge and spin."""
    return _digest(json.dumps(
        [_text(a.atoms), _text(b.atoms), targets, list(system)],
        sort_keys=True), 8)


def start_name(signature: str, a: Conformer, b: Conformer, inputs: str) -> str:
    """A start's name: the set signature's digest, its conformer pair and the
    hash of its inputs."""
    return f"s{_digest(signature)}-a{a.number}b{b.number}-{inputs}"


def start_seed(signature: str, a: Conformer, b: Conformer) -> int:
    """The fit's seed: the set's signature and the two conformers, never the
    Candidate's rank."""
    text = f"{signature}|{_text(a.atoms)}|{_text(b.atoms)}"
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8],
                          "big")


def start_folder(tree: Path | str, name: str) -> Path:
    return Path(tree) / START_FOLDER / name


def _thread_env(env: dict, threads: int = 1) -> dict:
    return child_env(env, threads)


def hold_input(pairs: list, targets: list) -> str:
    """The held relaxation's `$constrain` input, one distance per forming
    pair in A (global atom numbers, 1-based)."""
    lines = ["$constrain", f"  force constant={FORCE_CONSTANT}"]
    for (first, second), target in zip(pairs, targets, strict=True):
        lines.append(f"  distance: {first + 1}, {second + 1}, {target:.6f}")
    lines.append("$end")
    return "\n".join(lines) + "\n"


def relax_command(xtb: Path, solvent: str | None, charge: int,
                  mult: int) -> list:
    """The held relaxation's command: one xtb `--opt` of the fitted complex
    with its forming pairs held, in the run's solvent, at the complex's
    charge and spin as the grid scans pass them."""
    command = [str(xtb), RELAX_INPUT, "--opt", "--input", HOLD_INPUT, "--gfn2"]
    if solvent:
        command += ["--alpb", solvent]
    return command + ["--chrg", str(charge), "--uhf", str(mult - 1)]


@dataclass
class Task:
    """One start to build: a Candidate's changes and one conformer pair."""
    rank: int
    changes: list
    a: Conformer
    b: Conformer


@dataclass
class BuildContext:
    """What every start of a plan is built with."""
    folder: Path
    xtb: Path
    env: dict
    solvent: str | None
    charge: int
    mult: int
    symmetry: Symmetry
    atoms_a: int
    threads: int = 1
    started: set = field(default_factory=set)
    active: set = field(default_factory=set)
    lock: threading.Lock = field(default_factory=threading.Lock)
    stopped: threading.Event = field(default_factory=threading.Event)


def _global(label: str, index: int, offset: int) -> int:
    return index + (0 if label == "A" else offset)


def _normal(output: Path) -> bool:
    try:
        text = output.read_text(errors="replace")
    except OSError:
        return False
    return any(line.strip() == "normal termination of xtb"
               for line in text.splitlines())


def _read_finished(directory: Path, inputs: str) -> dict | None:
    """The record of a finished start whose inputs hash to `inputs`, or
    None."""
    try:
        record = json.loads((directory / RECORD).read_text())
    except (OSError, ValueError):
        return None
    if (not isinstance(record, dict) or record.get("input_hash") != inputs
            or not (directory / RELAXED).is_file()
            or not _normal(directory / RELAX_OUTPUT)):
        return None
    return record


RELAX_TIMEOUT_S = 900.0


def _run_xtb(context: BuildContext, command: list, directory: Path) -> str:
    """One xtb run in `directory`, its output returned. The process is one
    the plan can end: a stop ends every one in flight."""
    with context.lock:
        if context.stopped.is_set():
            return ""
        process = subprocess.Popen(
            command, cwd=directory, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            env=_thread_env(context.env, context.threads))
        context.active.add(process)
    try:
        try:
            out, _err = process.communicate(timeout=RELAX_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            process.kill()
            out, _err = process.communicate()
            out = (out or "") + f"\nheld relaxation stopped after {RELAX_TIMEOUT_S:.0f} s\n"
    finally:
        with context.lock:
            context.active.discard(process)
    return out or ""


def stop(context: BuildContext) -> None:
    """End every xtb run the build has in flight and start no more."""
    with context.lock:
        context.stopped.set()
        live = list(context.active)
    for process in live:
        process.terminate()


def fit_set(symmetry: Symmetry, a: Conformer, b: Conformer, changes: list,
            seed: int) -> tuple:
    """The best fit of a set over its symmetry images: the lowest cost wins
    and a tie goes to the earlier image, the set itself first. Returns the
    fit, its forming pairs, the image's position and the image's changes."""
    from ..build import aligned

    best = None
    for position, image in enumerate(symmetry.images(changes)):
        pairs = docking_pairs(symmetry, image)
        found = aligned.fit(a.atoms, b.atoms, pairs, seed)
        if best is None or found.cost < best[0].cost:
            best = (found, pairs, position, image)
    assert best is not None
    return best


def build_start(context: BuildContext, task: Task) -> tuple:
    """Build one start. Returns `(Start, None)`, or `(None, why)` when the
    held relaxation left no geometry. A finished start of the same name is
    read back and not built again."""
    from ..build import aligned

    signature = set_signature(task.changes)
    targets = sorted(
        (first, second, aligned.forming_target(
            task.a.atoms[first][0], task.b.atoms[second][0]))
        for first, second in docking_pairs(context.symmetry, task.changes))
    inputs = input_hash(task.a, task.b, targets,
                        (context.solvent, context.charge, context.mult))
    name = start_name(signature, task.a, task.b, inputs)
    directory = start_folder(context.folder, name)
    record = _read_finished(directory, inputs)
    if record is not None:
        atoms = read_start_atoms(context.folder, name) or ()
        return Start(name, task.rank, signature, task.a.number, task.b.number,
                     record["image"], record["fit_cost"], record["strained"],
                     record["forming"], record.get("energy_eh"), atoms,
                     record["pairs"]), None
    directory.mkdir(parents=True, exist_ok=True)
    with context.lock:
        context.started.add(str(directory.relative_to(context.folder)))
    (directory / FIT_INPUT).write_text(_xyz(
        (*task.a.atoms, *task.b.atoms),
        f"fit input: A conformer {task.a.number}, B conformer {task.b.number}"))
    fit, chosen_pairs, chosen_image, chosen_changes = fit_set(
        context.symmetry, task.a, task.b, task.changes,
        start_seed(signature, task.a, task.b))
    global_pairs = [(first, second + context.atoms_a)
                    for first, second in chosen_pairs]
    (directory / RELAX_INPUT).write_text(_xyz(fit.atoms, f"{name} fit"))
    (directory / HOLD_INPUT).write_text(hold_input(global_pairs,
                                                   list(fit.targets)))
    command = relax_command(context.xtb, context.solvent, context.charge,
                            context.mult)
    (directory / "job.xtb").write_text(" ".join(command) + "\n")
    (directory / RECORD).unlink(missing_ok=True)
    (directory / RELAXED).unlink(missing_ok=True)
    (directory / RELAX_OUTPUT).write_text(_run_xtb(context, command, directory))
    if context.stopped.is_set():
        return None, "stopped"
    if not (directory / RELAXED).is_file() or not _normal(directory / RELAX_OUTPUT):
        return None, f"{name}: the held relaxation left no geometry"
    atoms = read_start_atoms(context.folder, name) or ()
    if len(atoms) != len(fit.atoms):
        return None, f"{name}: the held relaxation left no geometry"
    energy = _relaxed_energy(directory / RELAX_OUTPUT, directory / RELAXED)
    forming = [{"atoms": [first, second], "target": target,
                "distance": _distance(atoms, first, second)}
               for (first, second), target in zip(global_pairs, fit.targets,
                                                  strict=True)]
    pairs_all = [[_global(label, index, context.atoms_a)
                  for label, index in change["atoms"]]
                 for change in chosen_changes]
    strained = fit.cost > aligned.STRAIN_COST
    atomic_write_text(directory / RECORD, json.dumps({
        "schema": RECORD_SCHEMA, "name": name, "signature": signature, "input_hash": inputs,
        "conformers": {"A": task.a.number, "B": task.b.number},
        "image": chosen_image, "fit_cost": fit.cost, "strained": strained,
        "forming": forming, "energy_eh": energy, "pairs": pairs_all,
    }, indent=1) + "\n")
    return Start(name, task.rank, signature, task.a.number, task.b.number,
                 chosen_image, fit.cost, strained, forming, energy, atoms,
                 pairs_all), None


def _distance(atoms, first: int, second: int) -> float:
    import math

    return math.dist(atoms[first][1:], atoms[second][1:])


def build_starts(context: BuildContext, tasks: list, cores: int) -> tuple:
    """Build every start under `cores`: one thread per job when the batch
    fills the budget, and spare cores split up to `MAX_STAGE_THREADS` per
    job. Returns the built starts in the tasks' order, and one note for each
    task that built none. A stop, or an interrupt of the caller, ends the
    xtb runs in flight."""
    if not tasks:
        return [], []
    workers, threads = stage_resources(len(tasks), cores)
    context.threads = threads
    built: list = [None] * len(tasks)
    notes: list = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(build_start, context, task): position
                   for position, task in enumerate(tasks)}
        try:
            for future in concurrent.futures.as_completed(futures):
                start, why = future.result()
                position = futures[future]
                if start is not None:
                    built[position] = start
                elif why and why != "stopped":
                    notes.append(f"c{tasks[position].rank}: {why}")
        except BaseException:
            stop(context)
            for future in futures:
                future.cancel()
            raise
    return [start for start in built if start is not None], sorted(notes)


def read_start_atoms(tree: Path | str, name: str) -> tuple | None:
    """A built start's relaxed geometry, or None when its folder holds none."""
    try:
        atoms = read_xyz(start_folder(tree, name) / RELAXED)
    except (OSError, ValueError):
        return None
    return tuple(tuple(atom) for atom in atoms) if atoms else None
