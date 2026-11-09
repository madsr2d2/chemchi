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

from . import bondset, crestsearch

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

    def __init__(self, arm, tree, timeout: int = 300, no_cache: bool = False):
        self.arm = arm
        self.tree = Path(tree)
        self.timeout = timeout
        self.no_cache = no_cache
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
        effect for this request alone. A reader built with `no_cache` never
        uses the helper, so every read parses from zero."""
        name = str(argv[0]) if argv else ""
        if self.no_cache:
            return self._process(argv, cwd, env)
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
        prefix = ["--no-cache"] if self.no_cache else []
        return subprocess.run([str(self.arm.bin / "orcamon"), *prefix, *argv],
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


DEFAULT_CONFORMERS = 10   # the conformers docked per flexible partner (#377)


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
    return (f"orcamon derive {source} --crest {crestsearch.RUNTYPE} "
            f"--md-method {crestsearch.DYNAMICS_METHOD} "
            f"--method {crestsearch.OPT_METHOD} "
            f"--quick-mode {crestsearch.QUICK.removeprefix('--')}"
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

    def final_energy(self, job: str):
        """A job's final single point energy as `show` reads it: for a
        NEB-TS the optimised saddle, not the last image of its path."""
        document = self.reader.json("show", job, "--json") or {}
        energy = (document.get("job") or {}).get("energy_eh")
        return float(energy) if isinstance(energy, (int, float)) else None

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
                 stage: str = "full", jobs: dict | None = None,
                 conformers: int = DEFAULT_CONFORMERS):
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
        # The one docking job's name, and the partner set `propose --resolve`
        # reads. Every Candidate starts from the same Start pool (#350).
        self.dock = dock
        self.aside = f"{dock}-topology"
        self.set_path = set_path
        # How far the chain goes: `full` for the benchmark's dry plan, `push`
        # to stop after the Target complex's check, and `ts` to start at the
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
        self.conformers = max(1, conformers)
        self.host, self.guest = self._host_guest()
        # The ECs the chains follow: a Candidate's shortlisted Start pool
        # poses, set by the tier that reads the pool (`set_numbers`).
        self.numbers = []
        self.pal = pal_keyword(cores, 1)
        # The set's solvent, or None for TS-tools' gas phase.
        self.solvent = run.get("solvent")

    def set_numbers(self, numbers) -> None:
        """The EC numbers this plan's chains follow: an exploration sets its
        Candidate's shortlisted pose numbers here (#350)."""
        self.numbers = list(numbers)
        self.pal = pal_keyword(self.cores, max(1, len(self.numbers)))

    def ec_label(self, number) -> str:
        """The encounter complex's folder: a Candidate's `c<rank>/ec-G`, G a
        Start pool pose number, or `ec-G` for a plan that carries no rank."""
        rank = self.run.get("rank")
        prefix = f"c{rank}/" if rank is not None else ""
        return f"{prefix}ec-{number}"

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
        """How many conformers the partner has, from a finished CREST run;
        one before the search or for a rigid partner."""
        draft = self.drafts[name]
        if draft.rigid:
            return 1
        if self.view is not None and self.view.finished(f"crest/{name}"):
            return len(self.view.scan(f"crest/{name}")) or 1
        return 1

    def refresh_roles(self):
        """Choose the guest again once CREST has run: the guest is the
        partner with more conformers, as `_host_guest` decides."""
        self.host, self.guest = self._host_guest()

    def chosen_points(self, name: str) -> list:
        """The conformer numbers to dock for a partner: all of them when it
        has `--conformers` or fewer, else an even spread through the
        energy-sorted list from the first to the last (#377)."""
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
        """The job the partner is docked from: its CREST job when it is
        flexible, its own draft when it is rigid (`explore.md`)."""
        return self.job(name) if self.drafts[name].rigid else f"crest/{name}"

    def opt_point(self, number) -> str:
        """The DOCKER point the EC starts from: its pose number in the Start
        pool, or the `G` placeholder of a plan with no pool yet (#350)."""
        return str(number)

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
    """The EC whose passing TS this one repeats, or None: the optimised TS
    energies within 0.4 kJ/mol, the imaginary frequency within 5 cm-1 and
    every changed bond in the set within 0.02 A. Each EC's pairs are measured
    on its own TS (#283), so two ECs that resolved the set to different
    symmetry-equivalent atoms still merge. Only a TS that passed the gate is compared; an EC the
    pool did not shortlist is none. The comparison is over the plan's actual
    EC numbers -- a Start pool's poses are 7 and 33, not 1 and 2 (#350)."""
    view = plan.view
    energy = view.final_energy(job)
    imaginary = stiff_modes(view.imaginary(job))
    pairs = plan.set_pairs(ec)
    if energy is None or not imaginary or not pairs:
        return None
    distances = [view.measure(job, one, other) for one, other in pairs]
    if any(distance is None for distance in distances):
        return None
    numbers = list(getattr(plan, "numbers", None) or range(1, number + 1))
    prefix = ec.rsplit("/", 1)[0] + "/" if "/" in ec else ""
    for lower in sorted(n for n in numbers if n != number):
        lower_ec = f"{prefix}ec-{lower}"
        lower_pairs = plan.set_pairs(lower_ec) or pairs
        earlier = passing_ts(view, lower_ec, lower_pairs)
        if earlier is None:
            continue
        other_energy = view.final_energy(earlier)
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
    if not re.fullmatch(r"(?:c\d+/)?ec-\d+/push/s\d+", job):
        return False
    tree = Path(tree)
    runs = [number for number in range(1, PUSH_REDOS + 1)
            if (tree / f"{job}-unheld-{number}").is_dir()]
    if not runs or (tree / f"{job}-refused").exists():
        return False
    (tree / job).rename(tree / f"{job}-refused")
    (tree / f"{job}-unheld-{runs[-1]}").rename(tree / job)
    return True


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


def _draft_of(line: str) -> str:
    """The draft a writer line would write, or "" when it names none."""
    argv = shlex.split(line)
    if "--draft" not in argv:
        return ""
    position = argv.index("--draft") + 1
    return argv[position] if position < len(argv) else ""



