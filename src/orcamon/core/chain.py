"""The exploration's shared step machinery: the read seam, one run's plan,
the TS gate and the typed steps a chain runs.

`orcamon explore` drives this module: `Reader` reads a tree by calling each
read command's core function in this process (`core.reads`), `Plan` holds a
run's partners, the conformers to dock and the set's own paths, `gate`
decides whether a TS is one the route keeps, and `execute` runs a step. A step
that starts, waits on or stops a job is a real `orcamon` process: `Run`,
`Wait`, `Stop`, `Dock`, `DeriveCrest` and `Pick` each render to the `orcamon
...` line they print, and `execute` starts that command. This module starts no
ORCA, xtb or CREST of its own.

Plain Python, so the benchmark's arm can import this module without importing
the package it measures. The benchmark keeps the reads the replaced chain
needs beside itself (`benchmark.oldchain`, `benchmark.stages`).
"""
from __future__ import annotations

import glob
import json
import math
import os
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Protocol

from . import crestsearch, jobload, reads
from .errors import UsageError
from .geometry import read_xyz_frames
from .job import Job
from .liveness import QUIET_AFTER_S, make_probe
from .points import Address
from .resolve import ResolveError

# A loose complex's soft mode: an imaginary frequency at or below this is a
# mode the set's own atoms do not move.
SOFT_MODE = 50.0   # cm-1

def mode_moves_the_set(rows: list, pairs: list) -> bool:
    """Whether a TS mode moves the set: both atoms of one change among the
    atoms `freqs --mode` lists, or a mode led by a hydrogen a change moves.
    A hydrogen transfer's mode is the hydrogen's own: the heavy atoms it moves
    between barely move, and the listing can leave them out."""
    listed = [row.get("atom") for row in rows]
    if any(one in listed and other in listed for one, other in pairs):
        return True
    if not rows:
        return False
    lead = max(rows, key=lambda row: row.get("relative") or 0.0)
    return lead.get("element") == "H" and any(lead.get("atom") in pair for pair in pairs)

def stiff_modes(imaginary: list | None) -> list:
    """The imaginary modes a minimum may not keep: those of SOFT_MODE or more."""
    return [mode for mode in imaginary or [] if abs(mode["cm1"]) >= SOFT_MODE]


def process_command(arm: object) -> list:
    """The words that start `orcamon` as a process for an arm: the arm's own
    executable when it has one (a benchmark arm is a separate installed tree,
    run by its own code), else this interpreter's `-m orcamon`. `-P` keeps the
    tree the step runs in off `sys.path`, as an installed script's would."""
    bin_dir = getattr(arm, "bin", None)
    if bin_dir is not None:
        return [str(Path(bin_dir) / "orcamon")]
    return [sys.executable, "-P", "-m", "orcamon"]


class ArmLike(Protocol):
    """What a chain arm gives a reader: the environment a step runs in."""

    def check_env(self, tree: Path | str) -> dict[str, str]: ...


class Reader:
    """One tree, read in this process.

    A read builds the command's typed request from the tree and the arm's
    environment and calls its core function (`core.reads`): the jobs are
    loaded under the tree, never the process's working folder, and the
    environment an env-file `XTBEXE` is resolved in is the request's field, so
    the threads that share a reader share no process state. A read that finds
    no job, or one it cannot read, answers None; a document is the one the
    command's `--json` prints, lists for tuples and string keys."""

    def __init__(self, arm: ArmLike, tree: Path | str, no_cache: bool = False):
        self.arm = arm
        self.tree = Path(tree)
        self.no_cache = no_cache
        self.env = arm.check_env(self.tree)
        # Where the tree is from here, joined and not collapsed: `link/..`
        # names the folder the link points past, as a working-folder change
        # would read it. A later change of the process's folder moves nothing.
        self._where = Path(os.path.join(os.getcwd(), self.tree))

    def _loading(self) -> jobload.Loading:
        return jobload.Loading(self._where, QUIET_AFTER_S, self.no_cache)

    def _probe(self):
        return make_probe("auto", quiet_after=QUIET_AFTER_S)

    def _job(self, ref: str, exclude=()):
        return jobload.load_job(str(ref), self._loading(), self._probe(),
                                exclude=exclude, cwd=self._where)

    def _read(self, ref: str, build, work):
        """The document `work` answers for the job `ref` names, or None."""
        try:
            return json.loads(json.dumps(work(build(self._job(ref))).document))
        except (ResolveError, UsageError, OSError):
            return None

    def show(self, job: str):
        return self._read(job, lambda found: reads.ShowRequest(
            root=self._where, environment=dict(self.env), job=found), reads.read_show)

    def input(self, job: str):
        return self._read(job, lambda found: reads.InputRequest(job=found),
                          reads.read_input)

    def geom(self, job: str, point: int | None = None):
        return self._read(job, lambda found: reads.GeomRequest(
            job=found, where=Address(point=point)), reads.read_geom)

    def freqs(self, job: str, mode: int | None = None):
        return self._read(job, lambda found: reads.FreqsRequest(job=found, mode=mode),
                          reads.read_freqs)

    def energies(self, job: str):
        return self._read(job, lambda found: reads.EnergiesRequest(job=found),
                          reads.read_energies)

    def sites(self, job: str):
        """`sites --no-fukui`: the flexibility, which needs no xtb."""
        def load(ref: str, exclude: tuple) -> Job:
            return self._job(ref, tuple(glob.escape(name) for name in exclude))

        return self._read(job, lambda found: reads.SitesRequest(
            job=found, root=self._where, environment=dict(self.env), load=load,
            no_fukui=True), reads.read_sites)

    def exists(self, job: str) -> bool:
        return (self.tree / job / "job.inp").is_file()

    def imaginary(self, job: str):
        """The imaginary modes of a job, or None when it has no frequency
        block (a missing job reads the same way, as `freq_missing` does)."""
        document = self.freqs(job)
        if document is None or document.get("imaginary") is None:
            return None
        return document["imaginary"]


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


DEFAULT_CONFORMERS = 10   # the conformers docked per flexible partner

# The xtb build an xtb docking needs, from the ticket that measured it: no
# version is parsed, so `dock` writes it in each job's header and the plan's
# note, and `run` names it for a docking killed by a signal.
XTB_DOCK_BUILD = "xtb 6.7.0 or a build containing PR #1089"


def bond_pairs(atoms: list) -> list:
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


def physical_cores() -> int:
    """The machine's physical core count, as `explore.md` reads it from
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
    them, rounded down to a value ORCA has a keyword for (2 to 8, 16, 32, 64); below 2, none."""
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


@dataclass(frozen=True)
class Step:
    """One step of a chain. A step renders to the line the plan prints and
    runs as the `orcamon` command that line names. A step about a job has a
    `job` field or property, which a failure's message names."""

    def words(self) -> list:
        """The command's words after `orcamon`."""
        raise NotImplementedError

    def line(self) -> str:
        return " ".join(["orcamon", *self.words()])


@dataclass(frozen=True)
class Mkdir(Step):
    """A folder of the tree the plan's later steps write into."""
    path: str

    def line(self) -> str:
        return f"mkdir -p {self.path}"


@dataclass(frozen=True)
class Move(Step):
    """A finished search the tree keeps under another name."""
    source: str
    target: str

    def line(self) -> str:
        return f"mv {self.source} {self.target}"


@dataclass(frozen=True)
class Run(Step):
    """`orcamon run`: start a job. `settle` is the seconds a program that
    dies at once is watched for, and `rerun` keeps the old output."""
    job: str
    settle: int | None = None
    rerun: bool = False

    def words(self) -> list:
        return ["run", str(self.job), "--no-focus",
                *(["--settle", str(self.settle)] if self.settle is not None else []),
                *(["--rerun"] if self.rerun else [])]


@dataclass(frozen=True)
class Wait(Step):
    """`orcamon wait`: block until a job is done."""
    job: str
    timeout: str
    interval: int | None = None

    def words(self) -> list:
        return ["wait", str(self.job), "--until", "done",
                *(["--interval", str(self.interval)] if self.interval is not None else []),
                "--timeout", str(self.timeout)]


@dataclass(frozen=True)
class Stop(Step):
    """`orcamon stop`: end a job a step started."""
    job: str
    grace: float = 1

    def words(self) -> list:
        return ["stop", str(self.job), "--grace", f"{self.grace:g}"]


@dataclass(frozen=True)
class Dock(Step):
    """`orcamon dock`: write the docking jobs of a host and a guest. `job` is
    the host, the first job the line names."""
    job: str
    guest: str
    draft: str
    guest_points: tuple = ()
    host_points: tuple = ()
    solvent: str | None = None
    poses: int | None = None
    add: bool = False

    def words(self) -> list:
        return ["dock", str(self.job), str(self.guest),
                *(["--guest-points", ",".join(str(p) for p in self.guest_points)]
                  if len(self.guest_points) > 1 else []),
                *(["--host-points", ",".join(str(p) for p in self.host_points)]
                  if self.host_points else []),
                *(["--solvent", str(self.solvent)] if self.solvent else []),
                *(["--poses", str(self.poses)] if self.poses is not None else []),
                *(["--add"] if self.add else []),
                "--no-focus", "--draft", str(self.draft)]


@dataclass(frozen=True)
class DeriveCrest(Step):
    """`orcamon derive --crest`: the conformer search of partner `name`, from
    its job (`partners/<name>` by default). It runs alone with every CPU, so
    CREST takes the run's cores as its threads, as the ORCA jobs take PALn:
    left to itself it takes the machine's CPUs."""
    name: str
    solvent: str | None
    cores: int
    source: str | None = None

    @property
    def job(self) -> str:
        return self.source or f"partners/{self.name}"

    @property
    def draft(self) -> str:
        return f"crest/{self.name}"

    def words(self) -> list:
        return ["derive", self.job, "--crest", crestsearch.RUNTYPE,
                "--md-method", crestsearch.DYNAMICS_METHOD,
                "--method", crestsearch.OPT_METHOD,
                "--quick-mode", crestsearch.QUICK.removeprefix("--"),
                *(["--solvent", str(self.solvent)] if self.solvent else []),
                "--threads", str(max(1, self.cores)), "--no-focus",
                "--draft", self.draft]


@dataclass(frozen=True)
class Pick(Step):
    """`orcamon propose --pick`: write Candidate `rank`'s partner set into
    its own folder."""
    rank: int

    def words(self) -> list:
        return ["propose", "--pick", str(self.rank), "--candidates",
                "candidates.json", "--out", f"c{self.rank}/set.json"]

    @property
    def out(self) -> str:
        return f"c{self.rank}/set.json"


class Draft:
    """One partner's draft: what `new --smiles` wrote, its geometry's bonds
    and what `sites --no-fukui` says of its flexibility."""

    def __init__(self, name: str, smiles: str, charge: object,  # noqa: PLR0913
                 mult: object, atoms: list, bonds: list, rigid: object):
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


class View:
    """One run's tree, read through a reader."""

    def __init__(self, reader: Reader):
        self.reader = reader
        self.tree = Path(reader.tree)

    def exists(self, job: str) -> bool:
        folder = self.tree / job
        return folder.is_dir() and any((folder / name).is_file()
                                       for name in ("job.inp", "job.toml", "job.xtb"))

    def status(self, job: str) -> str:
        if not self.exists(job):
            return "absent"
        document = self.reader.show(job)
        return ((document or {}).get("job") or {}).get("status") or "absent"

    def finished(self, job: str) -> bool:
        return self.status(job) == "finished"


    def scan(self, job: str) -> list:
        document = self.reader.energies(job)
        return (document or {}).get("rows") or []


    def final_energy(self, job: str):
        """A job's final single point energy as `show` reads it: for a
        NEB-TS the optimised saddle, not the last image of its path."""
        document = self.reader.show(job) or {}
        energy = (document.get("job") or {}).get("energy_eh")
        return float(energy) if isinstance(energy, (int, float)) else None

    def imaginary(self, job: str):
        return self.reader.imaginary(job)


@dataclass(frozen=True)
class JobEnd:
    """How a chain job stands, from its folder: the one answer every reader of
    the chain's failure, rerun and status decisions takes.

    `kind` is `finished`; `failed` (its output shows an ORCA error, or the
    iteration-limit box of an optimisation that did not finish); `running`
    (running, queued or quiet); `killed` (stopped, with no ORCA error); `never
    run` (an input and no output); or `absent` (no input). `status` is
    `show`'s word, and `reason` the job's own diagnostic -- the iteration
    limit, the failed flag's message, the stopped flag's -- or empty."""
    kind: str
    status: str = ""
    reason: str = ""


def job_end(view: View | None, job: str) -> JobEnd:
    """Classify a chain job. One `show` answers it."""
    if view is None or not view.exists(job):
        return JobEnd("absent")
    document = view.reader.show(job) or {}
    info = document.get("job") or {}
    status = info.get("status") or "absent"
    flags = {flag.get("code"): flag.get("message") or ""
             for flag in info.get("attention") or []}
    if status == "finished":
        return JobEnd("finished", status)
    maxiter = flags.get("opt_not_converged")
    if status == "failed" or maxiter:
        # The iteration-limit box is an error even where no `run.cpp` marker
        # follows it.
        message = flags.get("failed") or ""
        prefix = "ORCA error: "
        if message.startswith(prefix):
            message = message[len(prefix):]
        return JobEnd("failed", status, maxiter or message)
    if status in ("running", "quiet", "queued"):
        return JobEnd("running", status)
    if status == "stopped":
        return JobEnd("killed", status, flags.get("stopped") or "")
    if status == "not run":
        return JobEnd("never run", status)
    return JobEnd("absent", status)


def _frame_energy(comment) -> float | None:
    """The energy a conformer frame's comment states first, or None when it
    states none -- as `explore`'s pools number the frames they keep."""
    try:
        return float(str(comment).split()[0])
    except (ValueError, IndexError):
        return None


class Plan:
    """One run's plan: its partners, the conformers to dock, the docking job
    and the set's own paths. The lines a tier runs are built from it by the
    command."""

    def __init__(self, run: dict, entry: dict, drafts: dict,  # noqa: PLR0913
                 view: View | None, cores: int,
                 timeout: Callable[[str], str] | None = None,
                 dock: str = "ec", set_path: str = "set.json",
                 jobs: dict | None = None,
                 conformers: int = DEFAULT_CONFORMERS,
                 supplied: Iterable = ()):
        self.run = run
        self.entry = entry
        self.drafts = drafts
        self.view = view
        self.cores = cores
        # Each partner's job: the benchmark arm's own drafts by default, and
        # the jobs `candidates.json` names for an exploration.
        self.jobs = {"A": "partners/A", "B": "partners/B"}
        if jobs:
            self.jobs.update(jobs)
        # The partners whose Start pool is a finished search copied in under
        # `pool/<name>` rather than one this plan's search found (ADR 0028).
        self.supplied = set(supplied or ())
        # The one docking job's name, and the partner set `propose --resolve`
        # reads. Every Candidate starts from the same Start pool.
        self.dock = dock
        self.set_path = set_path
        # A step's wait limit: its named placeholder in the dry mode, the
        # run's remaining wall-clock seconds in a real run.
        self.timeout: Callable[[str], str] = timeout or (lambda name: str(name))
        self.tree = Path(view.tree) if view is not None else None
        self.conformers = max(1, conformers)
        self.host, self.guest = self._host_guest()
        # The Start pool poses a Candidate's scans start from, set by the
        # tier that reads the pool (`set_numbers`).
        self.numbers: list = []
        self.pal = pal_keyword(cores, 1)
        # The set's solvent, or None for TS-tools' gas phase.
        self.solvent = run.get("solvent")

    def set_numbers(self, numbers: list) -> None:
        """The pose numbers a Candidate's scans start from, as the tier that
        reads the Start pool sets them."""
        self.numbers = list(numbers)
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
        """How many conformers the partner has, from a finished CREST run or
        the finished search copied in as its supplied pool; one before the
        search or for a rigid partner."""
        draft = self.drafts[name]
        if draft.rigid:
            return 1
        if name in self.supplied:
            return self._pool_conformers(name)
        if self.view is not None and self.view.finished(f"crest/{name}"):
            return len(self.view.scan(f"crest/{name}")) or 1
        return 1

    def _pool_conformers(self, name: str) -> int:
        """The frames a supplied partner's `pool/<name>/conformers.xyz` holds
        that state an energy, as the pool's own poses are numbered."""
        if self.tree is None:
            return 1
        frames = read_xyz_frames(self.tree / "pool" / name / "conformers.xyz")
        stated = sum(1 for comment, _atoms in frames
                     if _frame_energy(comment) is not None)
        return stated or 1

    def refresh_roles(self):
        """Choose the guest again once CREST has run: the guest is the
        partner with more conformers, as `_host_guest` decides."""
        self.host, self.guest = self._host_guest()

    def chosen_points(self, name: str) -> list:
        """The conformer numbers to dock for a partner: all of them when it
        has `--conformers` or fewer, else an even spread through the
        energy-sorted list from the first to the last."""
        if self.drafts[name].rigid:
            return []
        count = self._conformers(name)
        if count <= 1:
            return []
        if count <= self.conformers:
            return list(range(1, count + 1))
        if self.conformers == 1:
            return [1]
        return sorted({1 + round(index * (count - 1) / (self.conformers - 1))
                       for index in range(self.conformers)})

    def guest_points(self) -> list:
        """The guest's conformers, docked against the host's lowest."""
        return self.chosen_points(self.guest)

    def host_points(self) -> list:
        """The host's conformers above the lowest, docked against the guest's
        lowest; the two-lowest pair runs once, as the first guest job."""
        return [point for point in self.chosen_points(self.host) if point != 1]

    # -- the values the tree gives ---------------------------------------

    def job(self, name: str) -> str:
        """The job the partner was built as: `partners/A` and `partners/B` for
        the benchmark arm, the jobs `candidates.json` names for an
        exploration."""
        return self.jobs[name]

    def dock_job(self, name: str) -> str:
        """The job the partner is docked from: its supplied pool when it is
        supplied, its CREST job when it is flexible, its own draft when it is
        rigid (`explore.md`)."""
        if self.drafts[name].rigid:
            return self.job(name)
        return f"pool/{name}" if name in self.supplied else f"crest/{name}"


def gate(view: View, job: str, pairs: list) -> bool:
    """Exactly one imaginary mode of `SOFT_MODE` or more, with any
    softer ones beside it, and it moves the set: the scorer's rule,
    `mode_moves_the_set`, over the 8 atoms `freqs --mode` lists."""
    if view is None or not view.exists(job) or not pairs:
        return False
    imaginary = view.imaginary(job)
    stiff = stiff_modes(imaginary)
    if imaginary is None or len(stiff) != 1:
        return False
    document = view.reader.freqs(job, mode=stiff[0]["mode"])
    rows = ((document or {}).get("mode") or {}).get("atoms") or []
    return mode_moves_the_set(rows, pairs)


class Children:
    """The `orcamon` processes a run's lines have running. The chains run
    their lines on worker threads, which a SIGTERM never reaches, so without
    this a chain's `orcamon wait` outlives the runner. Once stopped,
    it starts nothing more."""

    def __init__(self):
        self._lock = threading.Lock()
        self._live = set()
        self._stopped = False

    def run(self, argv: list, *, cwd: Path | str | None = None,
            env: dict | None = None):
        """`subprocess.run` with output captured, or None once stopped."""
        with self._lock:
            if self._stopped:
                return None
            process = subprocess.Popen(argv, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True,
                                       cwd=cwd, env=env)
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


def reset_children() -> None:
    """A new run's child table, so a table stopped by an earlier run starts
    nothing."""
    global CHILDREN
    CHILDREN = Children()


def stop_children() -> None:
    """Stop every child the run's lines started."""
    CHILDREN.stop()


def execute(arm: object, tree: Path | str, env: dict, step: Step):
    """One step, run: a mkdir or a move in the tree, or the `orcamon` command
    the step names as a process. None for a step that runs nothing, or once
    the run was stopped."""
    tree = Path(tree)
    if isinstance(step, Mkdir):
        (tree / step.path).mkdir(parents=True, exist_ok=True)
        return None
    if isinstance(step, Move):
        (tree / step.source).rename(tree / step.target)
        return None
    return CHILDREN.run([*process_command(arm), *step.words()], cwd=tree, env=env)
