"""The reaction chain: a Bond-change set's plan, its step machine, and the
rules that decide each step.

This is the workflow `explore.md` describes, and the one `orcamon explore`
will run: the optimised encounter complex, the set resolved onto it, the
Aligned EC, the push and the Target complex, NEB-TS and its gate, the
duplicate rule, the IRC with its endpoints, `changes --against`, and the
push-peak OptTS fallback. It plans lines and runs them through the person's
`orcamon`; it starts no ORCA, xtb or CREST of its own.

Standard library only, so the package keeps the command tier installable with
nothing else. A read goes through a forking helper that has imported the CLI
once (`core.readhelper`) and a step runs as a real `orcamon` process; the
`Reader` seam and its reply are the same either way (#326). The benchmark's
arm imports this module and keeps only what the benchmark itself needs: the
entry lists, scoring, records, the agent arm and the stand-in binaries.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import os
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from . import bondset

# The package's own graph module, under the name the chain's lines were
# written with: a Bond-change set's CGR compares to a geometry's by
# isomorphism, labels and all.
from . import graph as cgr
from . import parser

# The chain's own rules, shared with the benchmark's scorer so there is one
# implementation: a loose complex's soft mode, a refusal that says the EC
# already holds the product, and one that says it has reacted elsewhere.
SOFT_MODE = 50.0   # cm-1
PRODUCT_REACHED = "already holds the set's product"
REACTED = "the complex has reacted"

# The miss stages the chain itself ends a Candidate at.
STAGE_BUILT_FAILED = "built failed"
STAGE_NO_STABLE_PRODUCT = "no stable product"
STAGE_PRODUCT_REACHED = "barrierless, product reached"
STAGE_ANOTHER_REACTION = "another reaction"

_EC_DIR = re.compile(r"^ec-(\d+)$")





def mode_moves_the_set(rows, pairs) -> bool:
    """Whether a TS mode moves the set: both atoms of one change among the
    atoms `freqs --mode` lists, or a mode led by a hydrogen a change moves.
    A hydrogen transfer's mode is the hydrogen's own: the heavy atoms it moves
    between barely move, and the listing can leave them out (#284)."""
    listed = [row.get("atom") for row in rows]
    if any(one in listed and other in listed for one, other in pairs):
        return True
    if not rows:
        return False
    lead = max(rows, key=lambda row: row.get("relative") or 0.0)
    return lead.get("element") == "H" and any(lead.get("atom") in pair for pair in pairs)

def stiff_modes(imaginary) -> list:
    """The imaginary modes a minimum may not keep: those of SOFT_MODE or more."""
    return [mode for mode in imaginary or [] if abs(mode["cm1"]) >= SOFT_MODE]


# The commands a chain sends through `Reader` to read the tree. They go to
# the read helper (`core.readhelper`), which forks a fresh child per request
# (#326). A name outside both sets is refused, so a new read cannot skip the
# helper's identity test by being neither declared nor routed.
READ_COMMANDS = frozenset({
    "show", "input", "connectivity", "geom", "freqs", "energies", "measure",
    "changes", "sites", "barrier",
})
# The commands that change or wait on a job. They keep a real process: a
# stopped job must see the signal it always did, and a wait has a job to
# follow, not a tree to read.
PROCESS_COMMANDS = frozenset({"run", "wait", "stop", "derive"})


def _arm_python(arm) -> list:
    """The interpreter the arm's own `orcamon` starts with, from its shebang,
    so the helper imports the arm's code under the arm's interpreter;
    `sys.executable` when the launcher is not a script."""
    try:
        with open(Path(arm.bin) / "orcamon", encoding="utf-8",
                  errors="replace") as script:
            first = script.readline().strip()
    except OSError:
        return [sys.executable]
    if first.startswith("#!"):
        # As the kernel splits it: a quote is an ordinary character in a path.
        parts = first[2:].split()
        words = parts[1:] if parts and Path(parts[0]).name == "env" else parts
        if words and "python" in Path(words[0]).name.lower():
            return parts
    return [sys.executable]


def _decoded(encoded: str) -> str:
    """A reply's stream as `subprocess.run(text=True)` reads a process's: the
    locale's encoding, strict, with universal newlines."""
    return io.TextIOWrapper(io.BytesIO(base64.b64decode(encoded))).read()


class _Unserved(Exception):
    """The helper is fine, but this read is the real process's to answer."""


# What a process takes from its environment at start: a helper started once
# cannot apply them to one request, so a request that changes them is a process.
_START_VARIABLES = ("LC_ALL", "LC_CTYPE", "LANG")


def _start_values(env) -> dict:
    return {key: value for key, value in env.items()
            if key in _START_VARIABLES or key.startswith("PYTHON")}


class Reader:
    """One tree, read through one arm's `orcamon`.

    Reads go to a single-threaded helper started from the arm's own code
    (`core.readhelper`): it imports the CLI once and forks for each request,
    which costs about a fifth of a fresh process. A helper that cannot start,
    dies or stops answering within the timeout is dropped and the read runs as
    a real process, so the tree is read either way. The requests are
    serialised: the chain reads a tree from several threads, and a helper forks
    one child at a time.
    """

    def __init__(self, arm, tree, timeout: int = 300):
        self.arm = arm
        self.tree = Path(tree)
        self.timeout = timeout
        self.env = arm.check_env(self.tree)
        self._lock = threading.Lock()
        self._helper = None
        self._helper_buffer = b""
        self._broken = False
        self._closed = False

    # -- the one way the tree is read -------------------------------------

    def command(self, *argv, cwd=None, env=None) -> subprocess.CompletedProcess:
        """Read the tree with the command `argv`. A read goes to the helper;
        a step (`run`, `wait`, `stop`, `derive`) keeps a real process. `cwd`
        and `env` default to this reader's tree and environment, and take
        effect for this request alone."""
        name = str(argv[0]) if argv else ""
        if name in PROCESS_COMMANDS:
            return self._process(argv, cwd, env)
        if name not in READ_COMMANDS:
            raise ValueError(f"Reader: {name!r} is neither a read nor a step")
        if env is not None and _start_values(env) != _start_values(self.env):
            return self._process(argv, cwd, env)
        with self._lock:
            if self._helper is None and not self._broken and not self._closed:
                self._start_helper()
            if self._helper is not None:
                try:
                    return self._ask(argv, cwd, env)
                except _Unserved:
                    pass
                except Exception:  # noqa: BLE001 -- whatever the exchange did
                    # The helper died or did not answer in time, which from
                    # here a slow read also looks like: this read, and every
                    # later one, runs as a real process, whose timeout is the
                    # caller's answer to a read that is really slow.
                    self._stop_helper(kill=True)
                    self._broken = True
                except BaseException:
                    # A reply may still be on its way, and the next read must
                    # not take it for its own.
                    self._stop_helper(kill=True)
                    self._broken = True
                    raise
        return self._process(argv, cwd, env)

    def _process(self, argv, cwd=None, env=None) -> subprocess.CompletedProcess:
        return subprocess.run([str(self.arm.bin / "orcamon"), *argv],
                              cwd=Path(cwd) if cwd is not None else self.tree,
                              env=dict(env) if env is not None else self.env,
                              capture_output=True, text=True, timeout=self.timeout)

    def _start_helper(self) -> None:
        """Start the helper from the arm's own interpreter and code. A helper
        that cannot start is no error: the read falls back to a process."""
        # -P: `-m` would otherwise put the tree first on `sys.path`, and a real
        # read imports nothing from the folder it reads.
        argv = [*_arm_python(self.arm), "-P", "-m", "orcamon.core.readhelper"]
        try:
            self._helper = subprocess.Popen(
                argv, cwd=self.tree, env=dict(self.env),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, bufsize=0, start_new_session=True)
            os.set_blocking(self._helper.stdin.fileno(), False)
        except (OSError, ValueError):
            self._helper = None
            self._broken = True

    def _ask(self, argv, cwd=None, env=None) -> subprocess.CompletedProcess:
        # Absolute here, where a real process's relative folder would be read
        # from: the helper is already inside the tree. Joined, not `abspath`:
        # collapsing `link/..` as text would read another folder than chdir does.
        request = json.dumps({
            "argv": [str(word) for word in argv],
            "cwd": os.path.join(os.getcwd(), cwd if cwd is not None else self.tree),
            "env": {str(key): str(value) for key, value
                    in (env if env is not None else self.env).items()},
        }).encode("utf-8") + b"\n"
        deadline = time.monotonic() + self.timeout
        stdin = self._helper.stdin.fileno()
        written = 0
        while written < len(request):
            self._wait_for([], [stdin], deadline, argv)
            written += os.write(stdin, request[written:])
        fd = self._helper.stdout.fileno()
        while b"\n" not in self._helper_buffer:
            self._wait_for([fd], [], deadline, argv)
            chunk = os.read(fd, 65536)
            if not chunk:
                raise EOFError("the read helper ended")
            self._helper_buffer += chunk
        line, _, self._helper_buffer = self._helper_buffer.partition(b"\n")
        reply = json.loads(line.decode("ascii"))
        if reply.get("unserved"):
            raise _Unserved
        return subprocess.CompletedProcess(list(argv), reply["returncode"],
                                           _decoded(reply["stdout"]),
                                           _decoded(reply["stderr"]))

    def _wait_for(self, read, write, deadline, argv) -> None:
        """Until the helper's pipe is ready, or `TimeoutExpired` at the deadline."""
        remaining = deadline - time.monotonic()
        if remaining > 0 and any(select.select(read, write, [], remaining)):
            return
        raise subprocess.TimeoutExpired(
            [str(self.arm.bin / "orcamon"), *argv], self.timeout)

    def _stop_helper(self, kill: bool = False) -> None:
        helper, self._helper = self._helper, None
        self._helper_buffer = b""
        if helper is None:
            return
        for stream in (helper.stdin, helper.stdout):
            try:
                stream.close()
            except (OSError, ValueError):
                pass
        if helper.poll() is None:
            self._signal(helper, signal.SIGKILL if kill else signal.SIGTERM)
        try:
            helper.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._signal(helper, signal.SIGKILL)
            try:
                helper.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass

    @staticmethod
    def _signal(helper, number) -> None:
        """Signal the helper's whole process group: the forked child is in it,
        so no read is left running."""
        try:
            os.killpg(helper.pid, number)
        except OSError:
            try:
                helper.send_signal(number)
            except OSError:
                pass

    def close(self) -> None:
        """Stop the helper, if one is running. Idempotent; a reader used after
        it reads through real processes."""
        with self._lock:
            self._closed = True
            self._stop_helper()

    def __del__(self):
        try:
            self.close()
        except Exception:  # noqa: BLE001 -- interpreter shutdown
            pass

    def json(self, *argv):
        """A command's JSON document, or None when the command answers
        nothing readable (a missing job, or one with no geometry yet)."""
        done = self.command(*argv)
        try:
            return json.loads(done.stdout)
        except ValueError:
            return None

    def exists(self, job: str) -> bool:
        return (self.tree / job / "job.inp").is_file()

    # -- the set, which the arm wrote -------------------------------------

    def set_document(self, ec: str):
        """The EC's resolved set, or None when it has none (not written yet,
        refused, or a schema this orcamon does not read). Read directly: its
        `resolved.changes` are the gate's atoms. A schema-1 file is refused
        like every other reader's, by name, so it is never misread."""
        try:
            document = json.loads((self.tree / ec / "set.json").read_text())
        except (OSError, ValueError):
            return None
        if not isinstance(document, dict) or document.get("schema") != bondset.SCHEMA:
            return None
        return document if document.get("resolved") else None

    def set_refusal(self, ec: str):
        """The refusal `propose --resolve` printed for this EC, or the one
        the partner set's `propose --mapped` printed before any EC."""
        for path in (self.tree / ec / "set.refused", self.tree / "set.refused"):
            try:
                text = path.read_text().strip()
            except OSError:
                continue
            if text:
                return text
        return None

    def match(self, one: str, two: str, setpath: str):
        """`changes --against` on two jobs: True for a match, False for
        another reaction, None when the tree cannot answer."""
        if not self.exists(one) or not self.exists(two):
            return None
        done = self.command("changes", one, two, "--against", setpath)
        text = done.stdout or ""
        if "match: the planned reaction" in text:
            return True
        if "mismatch: another reaction" in text:
            return False
        return None

    def moved(self, one: str, two: str):
        """`changes` on two jobs: True when it lists a bond formed or broken,
        False when it lists none, None when the tree cannot answer."""
        if not self.exists(one) or not self.exists(two):
            return None
        document = self.json("changes", one, two, "--json")
        if document is None:
            return None
        return bool(document.get("formed") or document.get("broken"))

    # -- the facts a decision is made from --------------------------------

    def partner_drafts(self) -> list:
        folder = self.tree / "partners"
        if not folder.is_dir():
            return []
        return [f"partners/{child.name}" for child in sorted(folder.iterdir())
                if child.is_dir() and (child / "job.inp").is_file()]

    def charge_and_mult(self, job: str):
        """A job's charge and multiplicity: the input's own, or its total
        layer's for a multilayer input."""
        document = self.json("input", job, "--json")
        if document is None:
            return None, None
        data = document.get("input") or {}
        if data.get("multilayer"):
            total = (data.get("layers") or {}).get("total")
            if total:
                return total.get("charge"), total.get("mult")
        return data.get("charge"), data.get("mult")

    def bonds(self, job: str):
        document = self.json("connectivity", job, "--list", "--json")
        if document is None or not isinstance(document.get("current"), list):
            return None
        return [tuple(sorted(bond["atoms"])) for bond in document["current"]]

    def elements(self, job: str):
        document = self.json("geom", job, "--json")
        if document is None or not isinstance(document.get("atoms"), list):
            return None
        return [atom[0] for atom in document["atoms"]]

    def imaginary(self, job: str):
        """The imaginary modes of a job, or None when it has no frequency
        block (a missing job reads the same way, as `freq_missing` does)."""
        document = self.json("freqs", job, "--json")
        if document is None or document.get("imaginary") is None:
            return None
        return document["imaginary"]

    def mode_rows(self, job: str, mode: int):
        """The atoms `freqs --mode` lists for a mode, each with its element
        and relative displacement, or None when it cannot answer."""
        document = self.json("freqs", job, "--mode", str(mode), "--json")
        if document is None:
            return None
        atoms = (document.get("mode") or {}).get("atoms")
        if not isinstance(atoms, list):
            return None
        return atoms

    def scan_rows(self, job: str):
        document = self.json("energies", job, "--json")
        if document is None or not isinstance(document.get("rows"), list):
            return None
        return document["rows"]

    def measure(self, job: str, one: int, other: int):
        """A distance in a job's geometry: the drift rule's one reading."""
        document = self.json("measure", job, str(one), str(other), "--json")
        return None if document is None else document.get("value")

    def ecs(self) -> list:
        found = []
        for child in self.tree.iterdir():
            match = _EC_DIR.match(child.name)
            if match and child.is_dir():
                found.append((int(match.group(1)), child.name))
        return [name for _number, name in sorted(found)]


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


def crest_line(name: str, solvent, cores: int, job: str | None = None) -> str:
    """The `derive` line of partner `name`'s conformer search, from its job
    (`partners/<name>` by default). It runs alone with every CPU, so CREST
    takes the run's cores as its threads, as the ORCA jobs take PALn (#293):
    left to itself it takes the machine's CPUs."""
    source = job or f"partners/{name}"
    return (f"orcamon derive {source} --crest imtd-gc "
            f"--md-method gfnff --method gfn2 --quick-mode quick"
            + (f" --solvent {solvent}" if solvent else "")
            + f" --threads {max(1, cores)} --no-focus --draft crest/{name}")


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
        state from the SMILES, as explore.md's step 1 says to keep the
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


class View:
    """One run's tree, read through the arm's `orcamon`."""

    def __init__(self, reader):
        self.reader = reader
        self.tree = Path(reader.tree)

    def close(self) -> None:
        """Stop the reader's helper, if one is running."""
        self.reader.close()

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
        """The pose number `energies` names as the one `job.docker.xyz` holds:
        the path's energy-order point, which is what `--point` takes."""
        done = self.reader.command("energies", job)
        found = re.search(r"(\S+)\s+is\s+pose\s+(\d+)", done.stdout or "")
        return int(found.group(2)) if found else None

    def docker_guest_point(self, job: str, guest: int):
        """The pose number of `guest`'s lowest-energy pose: the first row of
        the path whose label names that guest. None when no row does."""
        for row in self.scan(job):
            if str(row.get("label") or "").startswith(f"guest {guest} ·"):
                return row.get("point")
        return None


def clean(line: str) -> str:
    return " ".join(line.split())


def keywords(run_type: str, pal: str, solvent: str | None = None) -> str:
    """A job's keyword line: the xtb level, its run type, the core count, and
    the ALPB solvent when the set names one."""
    line = "! XTB" + (f" {run_type}" if run_type else "") + pal
    if solvent:
        line += f" ALPB({solvent})"
    return f"'{line}'"


@dataclass(frozen=True)
class JobEnd:
    """How a chain job stands, from its folder: the one answer every reader of
    the chain's failure, rerun and status decisions takes (#323).

    `kind` is `finished`; `failed` (its output shows an ORCA error, or the
    iteration-limit box of an optimisation that did not finish); `running`
    (running, queued or quiet); `killed` (stopped, with no ORCA error); `never
    run` (an input and no output); or `absent` (no input). `status` is
    `show`'s word, and `reason` the job's own diagnostic -- the iteration
    limit, the failed flag's message, the stopped flag's -- or empty."""
    kind: str
    status: str = ""
    reason: str = ""


ENDED_KINDS = ("finished", "failed")


def job_end(view, job: str) -> JobEnd:
    """Classify a chain job. One `show` answers it."""
    if view is None or not view.exists(job):
        return JobEnd("absent")
    document = view.reader.json("show", job, "--json") or {}
    info = document.get("job") or {}
    status = info.get("status") or "absent"
    flags = {flag.get("code"): flag.get("message") or ""
             for flag in info.get("attention") or []}
    if status == "finished":
        return JobEnd("finished", status)
    maxiter = flags.get("opt_not_converged")
    if status == "failed" or maxiter:
        # The iteration-limit box is an error even where no `run.cpp` marker
        # follows it (#322).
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


def job_failed(view, job: str) -> bool:
    """Whether a job's output shows an ORCA error, so its chain has failed.
    A job that only stopped shows no error and is not failed."""
    return job_end(view, job).kind == "failed"


def gstep_abort(view, job: str) -> bool:
    """Whether `job` ended on ORCA's GSTEP abort. The constraints cannot be
    imposed at all, so the same input ends the same way; the chain ends its
    EC instead of retrying it (#334)."""
    if view is None or not view.exists(job):
        return False
    document = view.reader.json("show", job, "--json") or {}
    lines = (document.get("job") or {}).get("crash_lines") or []
    return any(parser.GSTEP_ABORT in line for line in lines)


class Plan:
    """One run's plan: the lines each step would run, decided from the set and
    the tree. A value the tree has not given yet is a named placeholder."""

    def __init__(self, run: dict, entry: dict, drafts: dict, view, cores: int,
                 timeout=None, dock: str = "ec", set_path: str = "set.json",
                 stage: str = "full", jobs: dict | None = None):
        self.run = run
        self.entry = entry
        self.drafts = drafts
        self.view = view
        self.cores = cores
        # Each partner's job: the benchmark arm's own drafts by default, and
        # the jobs `candidates.json` names for an exploration (#313).
        self.jobs = {"A": "partners/A", "B": "partners/B"}
        if jobs:
            self.jobs.update(jobs)
        # The docking job's name, and the partner set `propose --resolve`
        # reads. The benchmark's runs keep the names `explore.md` uses; an
        # exploration names one docking per Reacting pair and keeps each
        # Candidate's partner set in its own folder (#285).
        self.dock = dock
        self.aside = f"{dock}-topology"
        self.set_path = set_path
        # An exploration docks one unbias pool and starts each Candidate from
        # a shortlist of its poses, so its ECs are pose numbers set from
        # outside this plan (#350).
        self.pool = bool(run.get("pool"))
        # How far the chain goes: `full` for the benchmark's runs, `push` to
        # stop after the Target complex's check, and `ts` to start at the
        # TS tier an earlier push left (#285).
        self.stage = stage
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
        # A plan that renders or runs its ECs together divides the cores
        # between the chains that run. An exploration's tier sets its own PAL
        # after this, and `settle_ecs` never touches it again (#316).
        self.pal = pal_keyword(cores, max(1, len(self.numbers)))
        # The set's solvent, or None for TS-tools' gas phase.
        self.solvent = run.get("solvent")
        # An experiment, off by default: the NEB-TS takes the push's peak
        # as its TS guess when the push has an interior maximum.
        self.peak_guess = bool(run.get("peak_guess"))

    def set_numbers(self, numbers) -> None:
        """The EC numbers this plan's chains follow: an exploration sets its
        Candidate's shortlisted pose numbers here (#350)."""
        self.numbers = list(numbers)
        self.pal = pal_keyword(self.cores, max(1, len(self.numbers)))

    def settle_ecs(self) -> None:
        """Once the docking job has finished, the ECs are the guest points it
        kept a pose for: a guest DOCKER docked none of is no EC, and the run
        goes on with the rest (#297). A tier owns its PAL, so this settles the
        numbers only (#316). A Start pool's ECs are its Candidate's shortlist,
        set by `set_numbers` (#350)."""
        if self.pool:
            return
        if self.view is None or not self.points or not self.view.finished(self.dock):
            return
        kept = set()
        for row in self.view.scan(self.dock):
            m = re.match(r"guest (\d+) · ", str(row.get("label") or ""))
            if m:
                kept.add(int(m.group(1)))
        if not kept:
            return
        self.numbers = [number for number in range(1, self.ecs + 1)
                        if number in kept]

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

    def job(self, name: str) -> str:
        """The job the partner was built as: `partners/A` and `partners/B` for
        the benchmark arm, the jobs `candidates.json` names for an
        exploration."""
        return self.jobs[name]

    def dock_job(self, name: str) -> str:
        """The job the partner is docked from: its CREST job when it is
        flexible, its own draft when it is rigid (`explore.md`)."""
        return self.job(name) if self.drafts[name].rigid else f"crest/{name}"

    def docked(self):
        if self.view is None or not self.view.finished(self.dock):
            return None
        return self.view.ec_atoms(self.dock) or (self.host_atom,
                                            self.drafts[self.host].count + self.guest_atom)

    def opt_point(self, number: int) -> str:
        if self.pool:
            # A Start pool's EC number is the pose number `--point` takes (#350).
            return str(number)
        if self.points:
            # A flexible guest is a guest number; the path numbers its poses by
            # energy, so the point is that guest's lowest pose (#347).
            if self.view is not None and self.view.finished(self.dock):
                found = self.view.docker_guest_point(self.dock, number)
                return str(found) if found is not None else str(number)
            return str(number)
        if self.view is not None and self.view.finished(self.dock):
            found = self.view.docker_structure(self.dock)
            return str(found) if found is not None else "P"
        return "P"

    def set_document(self, ec: str):
        """The resolved set an encounter complex's `propose --resolve` wrote,
        or None when it has not been written (yet, because it refused, or
        because it holds a schema this orcamon does not read)."""
        if self.tree is None:
            return None
        path = self.tree / ec / "set.json"
        try:
            document = json.loads(path.read_text())
        except (OSError, ValueError):
            return None
        if not isinstance(document, dict) or document.get("schema") != bondset.SCHEMA:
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

    def failure(self, ec: str) -> dict | None:
        """The failed job this EC's chain ended on, or None."""
        return read_failure(self.tree, ec)

    def neb_failed(self, ec: str) -> bool:
        """Whether this EC's NEB-TS failed and is still there, so the chain
        goes to the push fallback rather than drafting the NEB again. The
        record only names the job; `job_end` says whether it failed (#323)."""
        found = read_neb_failure(self.tree, ec)
        if found is None or self.view is None:
            return False
        return job_failed(self.view, found["job"])

    def neb_ended(self, ec: str) -> bool:
        """Whether this EC's NEB-TS failed -- its output shows an ORCA error --
        so it is not rerun and the chain goes to its push fallback. A NEB-TS
        that was killed from outside (a reboot, `orcamon stop`) shows no
        error and is run again: the tier resumes where it stopped (#323)."""
        return job_failed(self.view, f"{ec}/ts")

    def neb_running(self, ec: str) -> bool:
        """Whether this EC's NEB-TS has started and has not ended: the chain
        waits for it rather than starting it or the fallback again (#321)."""
        return job_end(self.view, f"{ec}/ts").kind == "running"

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
    jobs = {name: plan.job(name) for name in ("A", "B")}
    if not all(exists(jobs[name]) for name in ("A", "B")):
        # Each draft's folder is its job's: an exploration's partners need not
        # be the benchmark arm's `partners/A` and `partners/B` (#313).
        for folder in sorted({str(Path(job).parent) for job in jobs.values()}):
            if folder not in ("", "."):
                lines.append(f"mkdir -p {folder}")
        for name in ("A", "B"):
            if not exists(jobs[name]):
                given = plan.drafts[name].mult_given
                lines.append(f"orcamon new --smiles "
                             f"'{run['smiles'][0 if name == 'A' else 1]}' "
                             + (f"--mult {given} " if given is not None else "")
                             + f"--no-focus --draft {jobs[name]}")
        for name in ("A", "B"):
            lines.append(f"orcamon sites {jobs[name]} --no-fukui --json")
    if run.get("given") == "product" and run.get("product"):
        if not (plan.tree is not None and (plan.tree / "set.json").is_file()):
            lines.append(f"orcamon propose partners/A partners/B "
                         f"--product '{run['product']}'")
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
            lines.append(crest_line(name, plan.solvent, plan.cores,
                                    job=jobs[name]))
        lines.append(f"orcamon run crest/{name} --no-focus")
        lines.append(f"orcamon wait crest/{name} --until done --timeout {plan.timeout('CREST_TIMEOUT')}")
    if view is None or not view.finished(plan.dock):
        # A docking job that kept no pose because DOCKER's topology check
        # rejected them, as when the pair reacts as it docks, is moved aside
        # and docked once more without the check: the optimised EC then holds
        # whatever formed, and `propose --resolve` names it (#297).
        retry = (view is not None and not exists(plan.aside)
                 and view.flagged(plan.dock, "docker_topology"))
        if retry:
            lines.append(f"# {plan.dock}: DOCKER kept no pose, its topology check "
                         "rejecting every optimisation: docked again without the check")
            lines.append(f"mv {plan.dock} {plan.aside}")
        if retry or not exists(plan.dock):
            if plan.pool:
                # One unbiased docking per Reaction folder: DOCKER's own
                # poses and energies are the pool (#350).
                lines.append(f"orcamon dock {plan.dock_job(plan.host)} "
                             f"{plan.dock_job(plan.guest)}"
                             + (f" --guest-points {plan.points}" if plan.points else "")
                             + (f" --solvent {plan.solvent}" if plan.solvent else "")
                             + (" --no-topology-check"
                                if retry or exists(plan.aside) else "")
                             + f" --no-focus --draft {plan.dock}")
            else:
                lines.append(f"orcamon dock {plan.dock_job(plan.host)} "
                             f"{plan.dock_job(plan.guest)} "
                             f"--host-atom {plan.host_atom} --guest-atom {plan.guest_atom}"
                             + (f" --guest-points {plan.points}" if plan.points else "")
                             + (f" --solvent {plan.solvent}" if plan.solvent else "")
                             + (" --no-topology-check"
                                if retry or exists(plan.aside) else "")
                             + f" --no-focus --draft {plan.dock}")
        lines.append(f"orcamon run {plan.dock} --no-focus")
        lines.append(f"orcamon wait {plan.dock} --until done --timeout {plan.timeout('DOCK_TIMEOUT')}")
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

    # A recorded failure never stops a later call from retrying the job, as on
    # master; the one exception is a NEB-TS whose output already ended without
    # success, handled at step 5 (#321).

    # 1. the optimised EC
    if not done(f"{ec}/opt"):
        point = plan.opt_point(number)
        lines.append(f"orcamon derive {plan.dock} --point {point} "
                     f"--keywords {keywords('Opt', plan.pal, plan.solvent)} --no-focus "
                     f"--draft {ec}/opt")
        lines.append(f"# the draft's %geom block: MaxIter {MAX_ITER}")
        lines.append(f"orcamon run {ec}/opt --no-focus")
        lines.append(f"orcamon wait {ec}/opt --until done --timeout {plan.timeout('OPT_TIMEOUT')}")
        return lines

    # 2. the set resolved to this EC
    refusal = plan.refusal(ec)
    if refusal:
        stage = (STAGE_PRODUCT_REACHED if PRODUCT_REACHED in refusal
                 else STAGE_ANOTHER_REACTION if REACTED in refusal
                 else STAGE_BUILT_FAILED)
        stop(f"{stage}: {refusal}")
        return lines
    set_job = f"{ec}/set.json"
    if plan.set_document(ec) is None:
        source = f" --set {plan.set_path}" if plan.set_path != "set.json" else ""
        lines.append(f"orcamon propose --resolve {ec}/opt{source} --out {set_job}")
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
    if plan.stage == "push":
        # The exploration's push tier stops after the Target complex's check;
        # the TS tier starts from what the jobs hold (#285).
        return lines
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
        if ec in failed_ts or ec in attempted or plan.neb_failed(ec):
            return _push_fallback(plan, ec, number, failed_jobs, reverted=reverted)
        if plan.neb_ended(ec):
            # A NEB-TS whose output ended without success is not rerun: move
            # its folder aside to retry it (#321).
            return _push_fallback(plan, ec, number, failed_jobs, reverted=reverted)
        if plan.neb_running(ec):
            # It has started and has not ended: wait rather than start it or
            # its fallback again.
            lines.append(f"orcamon wait {ts_job} --until done "
                         f"--timeout {plan.timeout('NEB_TIMEOUT')}")
            return lines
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
    def kept(retry):
        """Whether the retry keeps a mode a minimum may not keep; a soft one
        is named once and the endpoint passes."""
        modes = view.imaginary(retry) if view is not None else None
        if stiff_modes(modes):
            return True
        if modes:
            cm1 = ", ".join(f"{mode['cm1']:.0f}" for mode in modes)
            notes.extend(plan.announce(
                (ec, retry, "soft"),
                f"# {ec}: {retry} keeps a soft mode ({cm1} cm-1, under "
                f"{SOFT_MODE:.0f}): taken as a minimum"))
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
            reason = failed_jobs.get(ts_job) if hasattr(failed_jobs, "get") else ""
            return stop(f"job failed: {ts_job} ({reason or 'failed'})")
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
    """Exactly one imaginary mode of `SOFT_MODE` or more, with any
    softer ones beside it, and it moves the set: the scorer's rule,
    `mode_moves_the_set`, over the 8 atoms `freqs --mode` lists."""
    if view is None or not view.exists(job) or not pairs:
        return False
    imaginary = view.imaginary(job)
    stiff = stiff_modes(imaginary)
    if imaginary is None or len(stiff) != 1:
        return False
    document = view.reader.json("freqs", job, "--mode", str(stiff[0]["mode"]), "--json")
    rows = ((document or {}).get("mode") or {}).get("atoms") or []
    return mode_moves_the_set(rows, pairs)


def passing_ts(view: View, ec: str, pairs):
    """The TS of one encounter complex that passed the gate: its NEB-TS
    `ec/ts` or its fallback `ec/push/ts`."""
    for job in (f"{ec}/ts", f"{ec}/push/ts"):
        if view.exists(job) and gate(view, job, pairs):
            return job
    return None


def duplicate(plan: Plan, job: str, number: int, ec: str):
    """The EC whose passing TS this one repeats, or None: the energy within
    0.4 kJ/mol, the imaginary frequency within 5 cm-1 and every changed bond
    in the set within 0.02 A. Each EC's pairs are measured on its own TS
    (#283), so two ECs that resolved the set to different symmetry-equivalent
    atoms still merge. Only a TS that passed the gate is compared; an EC the
    pool did not shortlist is none. The comparison is over the plan's actual
    EC numbers -- a Start pool's poses are 7 and 33, not 1 and 2 (#350)."""
    view = plan.view
    energy = view.energy(job)
    imaginary = stiff_modes(view.imaginary(job))
    pairs = plan.set_pairs(ec)
    if energy is None or not imaginary or not pairs:
        return None
    distances = [view.measure(job, one, other) for one, other in pairs]
    if any(distance is None for distance in distances):
        return None
    numbers = list(getattr(plan, "numbers", None) or range(1, number + 1))
    if not getattr(plan, "pool", False):
        # The per-pair route runs its ECs together; only an earlier EC can
        # have written the TS this one is compared with.
        numbers = [other for other in numbers if other < number]
    prefix = ec.rsplit("/", 1)[0] + "/" if "/" in ec else ""
    for lower in sorted(n for n in numbers if n != number):
        lower_ec = f"{prefix}ec-{lower}"
        lower_pairs = plan.set_pairs(lower_ec) or pairs
        earlier = passing_ts(view, lower_ec, lower_pairs)
        if earlier is None:
            continue
        other_energy = view.energy(earlier)
        other_imaginary = stiff_modes(view.imaginary(earlier))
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
            return f"ec-{lower}"
    return None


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


def reset_children() -> None:
    """A new run's child table, so a table stopped by an earlier run starts
    nothing."""
    global CHILDREN
    CHILDREN = Children()


def stop_children() -> None:
    """Stop every child the run's lines started."""
    CHILDREN.stop()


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


# A chain that ended on a failed job: the job and the reason the table names.
JOB_FAILED_FILE = "job.failed"
# An EC whose NEB-TS failed: its next pass goes to the push fallback.
NEB_FAILED_FILE = "neb.failed"


def _record(tree, ec: str, name: str, job: str, reason: str) -> None:
    path = Path(tree) / ec / name
    path.parent.mkdir(parents=True, exist_ok=True)
    # One line, so a table row that carries the reason stays one row (#321).
    single = " ".join(str(reason).split())
    path.write_text(json.dumps({"job": job, "reason": single}) + "\n")


def _recorded(tree, ec: str, name: str) -> dict | None:
    try:
        document = json.loads((Path(tree) / ec / name).read_text())
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(document, dict) or not document.get("job"):
        return None
    return {"job": str(document["job"]), "reason": str(document.get("reason") or "")}


def write_failure(tree, ec: str, job: str, reason: str,
                  keep_first: bool = False) -> None:
    """Record that this EC's chain ended on `job` (#316). The stage names it
    only while that job is still there and unfinished. `keep_first` keeps a
    failure already recorded, so a NEB-TS's reason survives the fallback that
    was tried because of it."""
    if keep_first and read_failure(tree, ec) is not None:
        return
    _record(tree, ec, JOB_FAILED_FILE, job, reason)


def read_failure(tree, ec: str) -> dict | None:
    """The failed job an EC's chain ended on: `{"job", "reason"}`, or None."""
    return _recorded(tree, ec, JOB_FAILED_FILE)


def write_neb_failure(tree, ec: str, job: str, reason: str) -> None:
    """Record that this EC's NEB-TS failed, so the next pass goes to the push
    fallback instead of drafting it again (#316)."""
    _record(tree, ec, NEB_FAILED_FILE, job, reason)


def read_neb_failure(tree, ec: str) -> dict | None:
    return _recorded(tree, ec, NEB_FAILED_FILE)


def clear_finished_failure(view, tree, ec: str) -> None:
    """Drop a recorded failure whose job no longer shows an ORCA error -- it
    finished, was killed, is running again, or is gone -- so a stale record
    never hides what the job says now (#323)."""
    found = read_failure(tree, ec)
    if found is None or view is None:
        return
    if job_end(view, found["job"]).kind == "failed":
        return
    try:
        (Path(tree) / ec / JOB_FAILED_FILE).unlink()
    except OSError:
        pass


def geom_lines(path, lines: list) -> None:
    """`lines` added to a draft's multi-line `%geom` block, or a new block of
    them before its geometry line when it has none: a second `%geom` block
    beside the inherited one is never written, and a line the draft already
    carries is not repeated."""
    try:
        text = Path(path).read_text()
    except OSError:
        return
    present = {line.strip().lower() for line in text.splitlines()}
    body = "".join(f"  {line}\n" for line in lines
                   if line.strip().lower() not in present)
    if not body:
        return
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
    """The `MaxIter` `explore.md` puts on the optimised EC's draft, which
    every later optimising draft of the chain keeps (#316)."""
    geom_lines(path, [f"MaxIter {MAX_ITER}"])


def ts_geom(path, atoms) -> None:
    """The `%geom` lines `explore.md` adds to a TS draft: the chain's
    `MaxIter`, an exact Hessian and every atom the set changes, in one block."""
    geom_lines(path, [f"MaxIter {MAX_ITER}", "Calc_Hess true",
                      f"TS_Active_Atoms {{{' '.join(str(atom) for atom in atoms)}}} end"])


# Every draft the chain optimises, by its path: the optimised EC, the align
# steps and the Aligned EC, the push steps and the Target complex, the NEB-TS
# (whose TS optimisation it governs), the push fallback's OptTS, and the RC and
# PC endpoints and their retries. The IRC is not one: it keeps --irc-steps.
OPTIMISING_DRAFT_RE = re.compile(
    r"/(?:opt|align/s\d+|aligned-constrained|aligned|target|push/s\d+|ts"
    r"|RC|PC|RC-\d+|PC-\d+)$")


def draft_geom(plan: Plan, tree, draft: str) -> None:
    """Give the draft `draft` the `%geom` block its job calls for, once it has
    been written. The push fallback's OptTS gets the TS lines; every other
    optimising draft gets `MaxIter 400` (#316). A TS-tier draft kept from an
    earlier run is given the tier's PAL too, before it starts (#321)."""
    if not draft or not OPTIMISING_DRAFT_RE.search(draft):
        return
    path = Path(tree) / draft / "job.inp"
    if draft.endswith("/push/ts"):
        plan_ec = draft.rsplit("/push/ts", 1)[0]
        ts_geom(path, plan.set_atoms(plan_ec))
        draft_pal(path, plan.pal)
    elif draft.endswith("/ts"):
        opt_geom(path)
        draft_pal(path, plan.pal)
    else:
        opt_geom(path)


PAL_LINE_RE = re.compile(r"\bPAL\d+\b")


def draft_pal(path, pal: str) -> None:
    """Set the PAL keyword on a draft's `!` line, for a TS-tier draft an
    earlier run wrote with another tier's cores (#321). A draft without a PAL
    gets one before its solvent; nothing else on the line changes."""
    if not pal:
        return
    try:
        text = Path(path).read_text()
    except OSError:
        return
    lines = text.splitlines(keepends=True)
    for number, line in enumerate(lines):
        if not line.lstrip().startswith("!"):
            continue
        if PAL_LINE_RE.search(line):
            changed = PAL_LINE_RE.sub(pal.strip(), line, count=1)
        else:
            ending = "\n" if line.endswith("\n") else ""
            body = line[:-1] if ending else line
            solvent = body.find(" ALPB(")
            if solvent >= 0:
                changed = body[:solvent] + pal + body[solvent:] + ending
            else:
                changed = body.rstrip() + pal + ending
        if changed != line:
            lines[number] = changed
            Path(path).write_text("".join(lines))
        return


def run_key(run: dict) -> tuple:
    """A run's own key: its reactant pair, its CGR class and the route it is
    given its set by. The run's position in the list is not part of it, so a
    benchmark narrowed by --entries and a full one find the same runs."""
    return (run["pair_key"], run["cgr"], run.get("given") or "set")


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

    tree = Path(tree)
    tree = claim_tree(tree, run)
    (tree / "partners").mkdir(parents=True, exist_ok=True)
    env = run_env(arm, tree, binaries)
    deadline = time.time() + limit_seconds
    state = {"failed": [], "limit": [], "last": "ec-1/opt",
             "resumed": set(), "unrunnable": None, "neb_failed": set(),
             "ts_failed": {}, "attempted": set(), "failure": None}

    try:
        found = {name: drafts.ensure(tree, name,
                                     run["smiles"][0 if name == "A" else 1],
                                     entry.get("multiplicity"))
                 for name in ("A", "B")}
    except ArmError as exc:
        log(f"#   built failed: {exc}")
        return None
    view = View(Reader(arm, tree))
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
    # The benchmark arm runs its ECs side by side, so its PAL divides the
    # cores between the chains that run; the exploration's tiers set their
    # own (#316).
    plan.pal = pal_keyword(cores, max(1, len(plan.numbers)))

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
                    draft_geom(plan, tree, draft)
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
                        state["ts_failed"][job] = ""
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
                            state["ts_failed"][job] = ""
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
