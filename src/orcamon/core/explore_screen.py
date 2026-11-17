"""The exploration's product screen: every distinct product molecule is
optimised with GFN2 in a temporary folder (no job is written), and each
Candidate records whether it held its bond graph, its reaction energy and
whether it has unpaired electrons.

The molecules are embedded by `build/screen.py` (RDKit); this module is
standard library at module level.
"""
from __future__ import annotations

import signal
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from . import candidates, consent
from . import explore_pools as expools
from .explore_records import Reference, read_reference, write_candidates
from .explore_route import Arm, step_environment
from .explore_session import (
    ExploreRequest, cores, environment, latest_atoms, load_job, solvent, xtb_binary,
)
from .explore_shared import ExploreError
from .explore_summary import render_summary
from .geometry import read_xyz
from .orca_input import read_input, whole_system_charge
from .units import EH_TO_KJ_PER_MOL


# How long one xtb optimisation may take before the species counts as
# unscreened. The screen is analysis, not a job: nothing survives the call.
SCREEN_TIMEOUT_S = 900.0

# At most this many writes of `candidates.json` while the screen records its
# results, plus the final one. A 70 MB file rewritten per Candidate is
# quadratic; ten checkpoints bound what a kill loses without paying that.
SCREEN_WRITE_CHUNKS = 10

# How long the screen waits for one of its species before it looks for an
# interrupt. A wait with no bound does not see Ctrl-C until a species ends,
# and a species may have the whole embedding budget and its own optimisation
# to run.
SCREEN_POLL_S = 0.5


class _Embedded:
    """How many product keys have finished embedding, and the progress line
    that says so (ADR 0052). A line is written whole and the count only
    rises: the keys' tasks finish on several threads."""

    def __init__(self, total: int) -> None:
        self.total = total
        self.step = max(1, total // SCREEN_WRITE_CHUNKS)
        self.done = 0
        self.stopped = False
        self.lock = threading.Lock()

    def stop(self) -> None:
        """A stopped screen says nothing more: a species that was already
        embedding when the screen stopped must not write to whatever is
        reading standard error next."""
        with self.lock:
            self.stopped = True

    def finished(self) -> None:
        with self.lock:
            if self.stopped:
                return
            self.done += 1
            if self.done % self.step == 0 or self.done == self.total:
                print(f"explore --screen: embedded {self.done} of {self.total} "
                      "products", file=sys.stderr, flush=True)


class _Species(Protocol):
    """A molecule the build tier hands the screen, as it reads it."""

    smiles: str
    charge: int
    unpaired: int
    atoms: list


class _Forms(Protocol):
    """The build tier's form search, as this module calls it (RDKit stays in
    `build/`)."""

    def species_forms(self, smiles: str, charge: int, unpaired: int,
                      budget: float | None = None) -> list: ...

    def stated_state(self, smiles: str) -> tuple | None: ...

    def geometry_bonds(self, atoms: list) -> set: ...

    def Species(self, smiles: str, charge: int, unpaired: int,
                atoms: list, bonds: set) -> _Species: ...


@dataclass
class _Task:
    """What one product key's task needs besides its own product: the
    optimiser's binary, the run's solvent and environment, the chemistry
    module, the screen's progress counter and the processes it has running."""
    binary: Path
    solvent: str | None
    env: dict
    chemistry: _Forms
    progress: _Embedded
    running: _Running


def _key(product: dict) -> str:
    return f"{product['smiles']}|{product['charge']}|{product['unpaired']}"


class _Running:
    """The GFN2 processes the screen has running now (ADR 0052). An interrupt
    ends them, so a stopped screen does not wait out an optimisation with
    minutes left on it; a run started after the stop never starts."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.processes: set = set()
        self.stopped = False

    def start(self, command, cwd, env):
        """One xtb process, registered while it runs, or None when the screen
        has been stopped."""
        with self.lock:
            if self.stopped:
                return None
            process = subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True,
                                       env=env)
            self.processes.add(process)
        return process

    def finished(self, process) -> None:
        with self.lock:
            self.processes.discard(process)

    def stop(self) -> None:
        with self.lock:
            self.stopped = True
            running = list(self.processes)
        for process in running:
            try:
                process.kill()
            except OSError:
                pass


def _xyz_text(species, key: str) -> str:
    return (f"{len(species.atoms)}\n{key}\n"
            + "".join(f"{element} {x:.8f} {y:.8f} {z:.8f}\n"
                      for element, x, y, z in species.atoms))


def _xtb(command, cwd, env, running: _Running | None):
    """One xtb call under the screen's timeout: its finished process, or None
    when it ran past `SCREEN_TIMEOUT_S`, a stop killed it, or nothing started
    it. With `running`, the process is registered while it runs, so an
    interrupted screen ends it instead of waiting it out (ADR 0052)."""
    if running is None:
        return subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True,
                              timeout=SCREEN_TIMEOUT_S, env=env)
    process = running.start(command, cwd, env)
    if process is None:
        return None
    try:
        out, _err = process.communicate(timeout=SCREEN_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        return None
    finally:
        running.finished(process)
    if process.returncode < 0:
        return None
    return subprocess.CompletedProcess(command, process.returncode, out, "")


def optimise(binary: Path, species: _Species, solvent: str | None,
              env: dict, running: _Running | None = None) -> dict:
    """One species' GFN2 optimisation in a throwaway folder: its final energy,
    whether the optimisation converged, and the bond graph it ended with. The
    process is registered on `running`, so a stopped screen ends it."""
    from ..build import screen as chemistry

    with tempfile.TemporaryDirectory(prefix="orcamon_screen_") as scratch:
        path = Path(scratch) / "species.xyz"
        path.write_text(_xyz_text(species, _key({"smiles": species.smiles,
                                                 "charge": species.charge,
                                                 "unpaired": species.unpaired})))
        command = [str(binary), path.name, "--gfn", "2", "--opt",
                   "--chrg", str(species.charge), "--uhf", str(species.unpaired)]
        if solvent:
            command += ["--alpb", solvent]
        run_env = {**env, "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
                   "OMP_STACKSIZE": "1G"}
        try:
            done = _xtb(command, scratch, run_env, running)
        except (OSError, subprocess.TimeoutExpired):
            return {"energy": None, "converged": False, "bonds": None}
        if done is None:
            return {"energy": None, "converged": False, "bonds": None}
        optimised = Path(scratch) / "xtbopt.xyz"
        observed = None
        if optimised.is_file():
            try:
                atoms = read_xyz(optimised)
                observed = (None if atoms is None
                            else chemistry.geometry_bonds(atoms))
            except (OSError, ValueError):
                observed = None
        converged = (len(species.atoms) == 1
                     or "GEOMETRY OPTIMIZATION CONVERGED" in done.stdout)
        return {"energy": expools.text_energy(done.stdout), "converged": converged,
                "bonds": observed}


def _molecule_form(options: ExploreRequest, item: dict, chemistry: _Forms,
                   folder: Path) -> _Species:
    """One molecule's own geometry, as the screen's provisional base: its job
    geometry at its job input's charge and multiplicity, never a guessed
    SMILES. The job is resolved relative to the Reaction folder being
    screened, not the current directory, so a screen started inside another
    folder measures this folder's molecule."""
    job = load_job(options, Path(folder) / item["job"])
    document = read_input(job.inp_path) if job.inp_path.is_file() else None
    if document is None:
        raise ExploreError(f"explore --screen: {item['job']}: its input states "
                         "no charge: the screen needs the molecule's own "
                         "charge")
    charge, mult = whole_system_charge(document)
    if charge is None:
        raise ExploreError(f"explore --screen: {item['job']}: its input states "
                         "no charge: the screen needs the molecule's own "
                         "charge")
    atoms = latest_atoms(job)
    return chemistry.Species("", int(charge), max(0, int(mult or 1) - 1),
                             atoms, chemistry.geometry_bonds(atoms))


def partner_forms(item: dict, chemistry: _Forms) -> list:
    """A partner's stereoisomers, embedded: its SMILES may leave a centre
    open, and the partner's energy is measured from the lowest that holds."""
    smiles = item.get("smiles")
    if not smiles:
        raise ExploreError(f"partner {item['label']} has no SMILES on its lineage: "
                         "the screen cannot optimise it")
    # A partner goes to xtb at the charge and unpaired electrons its SMILES
    # states, as a product does: an anion screened neutral shifts every
    # reaction energy of the pair.
    state = chemistry.stated_state(smiles)
    # A partner is exempt from the products' budget (ADR 0052): a partner that
    # cannot be embedded aborts the screen, and it is embedded once.
    if state is not None:
        charge, unpaired = state
        forms = chemistry.species_forms(smiles, charge, unpaired, budget=None)
    else:
        forms = []
    if not forms:
        raise ExploreError(f"partner {item['label']} ({smiles}) could not be embedded: "
                         "the screen cannot optimise it")
    return forms


def _settled(results) -> tuple[bool, float | None]:
    """Whether one of a species' forms converged and kept its bonds, and the
    lowest energy among the forms that did. `results` holds `(Species,
    optimisation result)` pairs, so a form that would not embed is absent."""
    held = [result for species, result in results
            if result is not None and result["converged"]
            and result["bonds"] == species.bonds]
    energies = [result["energy"] for result in held
                if result["energy"] is not None]
    return bool(held), (min(energies) if energies else None)


def _lowest_converged(results) -> float | None:
    """The lowest energy among a partner's forms that converged, or None when
    none did. A partner has no bond check: its energy is the run's zero."""
    energies = [result["energy"] for _species, result in results
                if result is not None and result["converged"]
                and result["energy"] is not None]
    return min(energies) if energies else None


def _screened(task: _Task, product: dict) -> list:
    """One product key's screen: embed the species, then optimise each of its
    forms at GFN2 in the order they came back. A species that raises is a
    species with no forms, so one unbuildable product fails its own key and
    not the screen (ADR 0052)."""
    try:
        forms = task.chemistry.species_forms(product["smiles"],
                                             product["charge"],
                                             product["unpaired"])
    except Exception:
        forms = []
    finally:
        task.progress.finished()
    return [(found, optimise(task.binary, found, task.solvent, task.env,
                              task.running))
            for found in forms]


def _partner_screens(partners: list, futures: list) -> list:
    """Each partner's `(Species, result)` pairs, in the order the partners and
    their forms were submitted."""
    screens = []
    position = 0
    for forms in partners:
        results = []
        for found in forms:
            results.append((found, futures[position].result()))
            position += 1
        screens.append(results)
    return screens


def _partner_energy(partners: list, screens: list) -> None:
    """Record each partner's lowest converged energy, in kJ/mol, on its
    entry. A partner with no converged form aborts the screen: no reaction
    energy can be measured from it."""
    energies = [_lowest_converged(results) for results in screens]
    if any(energy is None for energy in energies):
        raise ExploreError("explore --screen: a partner could not be optimised, so "
                         "no reaction energy can be computed")
    found = [energy for energy in energies if energy is not None]
    # The screen saves the partner energies and every Candidate's product
    # energy sum, in kJ/mol; a reaction energy and the ceiling are taken from
    # them at read time.
    for partner, energy in zip(partners, found):
        partner["energy_kj"] = energy * EH_TO_KJ_PER_MOL


def _interrupt_handler():
    """The SIGINT handler the screen keeps, or None off the main thread,
    where no handler can be set."""
    if threading.current_thread() is not threading.main_thread():
        return None
    return signal.getsignal(signal.SIGINT)


def _keep_interrupt(handler) -> None:
    """Put the person's SIGINT handler back. RDKit's embedding installs its
    own handler and leaves it in place, so after the first species a Ctrl-C
    would reach neither Python nor the screen's stop (ADR 0052)."""
    if handler is not None:
        signal.signal(signal.SIGINT, handler)


def _completed(futures, handler=None):
    """Each future as it finishes. The wait is bounded, so a Ctrl-C reaches
    the screen within `SCREEN_POLL_S` rather than at the next species, and
    each wait first restores the SIGINT handler an embedding replaced."""
    waiting = set(futures)
    while waiting:
        _keep_interrupt(handler)
        done, waiting = wait(waiting, timeout=SCREEN_POLL_S,
                             return_when=FIRST_COMPLETED)
        yield from done


def _candidate_screen(candidate: dict, built: dict) -> dict:
    """One Candidate's screen record: whether every product held its bond
    graph, the sum of their energies in kJ/mol, and whether one is
    open-shell."""
    settled = [_settled(built[_key(product)])
               for product in candidate["products"]]
    stable = all(held for held, _energy in settled)
    energies = [energy for _held, energy in settled]
    return {
        "stable": bool(stable),
        "product_energy_kj": (None if any(value is None for value in energies)
                              else sum(value for value in energies
                                       if value is not None) * EH_TO_KJ_PER_MOL),
        "above_ceiling": None,
        "open_shell": any(product["unpaired"] > 0
                          for product in candidate["products"]),
    }


def _record_screened(futures: dict, pending: list,
                     document: candidates.Candidates | dict,
                     path: Path, handler=None) -> None:
    """Record each pending Candidate the moment every one of its product keys
    has an answer, and checkpoint `candidates.json` every
    `SCREEN_WRITE_CHUNKS` of the records, so a kill keeps the work the screen
    finished (ADR 0052). A Candidate with no product keys is recorded at once:
    its products sum to nothing, as they do on a serial screen."""
    left: list[set] = []
    waiting: dict[str, list[int]] = {}
    for index, candidate in enumerate(pending):
        keys = {_key(product) for product in candidate["products"]}
        left.append(keys)
        for key in keys:
            waiting.setdefault(key, []).append(index)
    step = max(1, len(pending) // SCREEN_WRITE_CHUNKS)
    built: dict[str, list] = {}
    recorded = 0
    for index, candidate in enumerate(pending):
        if not left[index]:
            candidate["screen"] = _candidate_screen(candidate, built)
            recorded += 1
    if recorded:
        write_candidates(path, document)
    for future in _completed(futures, handler):
        key = futures[future]
        built[key] = future.result()
        for index in waiting.get(key, ()):
            left[index].discard(key)
            if left[index]:
                continue
            pending[index]["screen"] = _candidate_screen(pending[index], built)
            recorded += 1
            if recorded % step == 0:
                write_candidates(path, document)
    write_candidates(path, document)


def _partner_species(options: ExploreRequest,
                     document: candidates.Candidates | dict, path: Path,
                     chemistry, handler) -> list:
    """Each partner's forms, embedded in this thread. The person's SIGINT
    handler is put back however the embedding ends, since RDKit's would
    otherwise outlive the screen (ADR 0052)."""
    document = candidates.as_candidates(document)
    try:
        if len(document.partners) == 1:
            # One molecule's base is its own geometry: there is no partner
            # SMILES to embed, and before `reference.json` exists this
            # optimisation is what every reaction energy is measured from.
            return [[_molecule_form(options, document.partners[0],
                                    chemistry, path.parent)]]
        return [partner_forms(item, chemistry) for item in document.partners]
    finally:
        _keep_interrupt(handler)


def _record_solvent(options: ExploreRequest,
                    document: candidates.Candidates) -> None:
    """The screen's Consent record: the document leaves schema 2 here, and
    the solvent is supplied when `--solvent` named it (ADR 0059)."""
    consent.migrate(document)
    if options.solvent is not None:
        consent.note(document, "solvent", consent.SUPPLIED)


def _screen(options: ExploreRequest, document: candidates.Candidates | dict,
            path: Path) -> None:
    """The product screen (ADR 0052): as one pool, optimise every distinct
    product species of the Candidates not yet screened -- a task per species
    key, the partners first -- and record each Candidate as soon as its own
    species are done, checkpointing the file as it goes."""
    from ..build import screen as chemistry

    document = candidates.as_candidates(document)
    solvent_name = solvent(options, document)
    if document.open_shell is None:
        document.open_shell = bool(options.open_shell)
    elif options.open_shell:
        document.open_shell = True
    document.solvent = solvent_name
    _record_solvent(options, document)
    pending = [candidate for candidate in document.candidates
               if candidate["screen"] is None]
    if not pending:
        write_candidates(path, document)
        return

    binary = xtb_binary(options)
    _env_path, env = environment(options)
    handler = _interrupt_handler()
    partners = _partner_species(options, document, path, chemistry, handler)
    # The distinct product keys, in the order the Candidates name them, so
    # the tasks are submitted in that order and no result depends on which
    # species finishes first.
    asked: dict[str, dict] = {}
    for candidate in pending:
        for product in candidate["products"]:
            asked.setdefault(_key(product), product)
    running = _Running()
    task = _Task(binary, solvent_name, env, chemistry, _Embedded(len(asked)),
                 running)
    pool = ThreadPoolExecutor(max_workers=cores(options))
    try:
        partner_futures = [pool.submit(optimise, binary, found, solvent_name,
                                       env, running)
                           for forms in partners for found in forms]
        futures = {pool.submit(_screened, task, product): key
                   for key, product in asked.items()}
        for _done in _completed(partner_futures, handler):
            pass
        _partner_energy(document.partners,
                       _partner_screens(partners, partner_futures))
        _record_screened(futures, pending, document, path, handler)
    except KeyboardInterrupt:
        # A stop keeps what the screen finished: the species still running end
        # with it, the queued ones never start, and the checkpoint holds every
        # recorded Candidate.
        running.stop()
        task.progress.stop()
        write_candidates(path, document)
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    except BaseException:
        running.stop()
        task.progress.stop()
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    else:
        pool.shutdown(wait=True)
    finally:
        _keep_interrupt(handler)


def run_screen(options: ExploreRequest, document: candidates.Candidates | dict,
               path: Path) -> Reference | None:
    """The screen tier: optimise what is not screened yet, then write
    `explore.md` from what the folder holds and return `reference.json`."""
    _screen(options, document, path)
    reference = read_reference(path.parent)
    render_summary(Arm(None, step_environment()), path.parent, document, 1,
                   reference=reference)
    return reference
