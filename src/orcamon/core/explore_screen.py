"""The exploration's product screen: every distinct product molecule is
optimised with GFN2 in a temporary folder (no job is written), and each
Candidate records whether it held its bond graph, its reaction energy and
whether it has unpaired electrons.

The molecules are embedded by `build/screen.py` (RDKit); this module is
standard library at module level.
"""
from __future__ import annotations

import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import explore_planning as explanning
from .explore_records import read_reference, write_candidates
from .explore_route import Arm, step_environment
from .explore_session import (
    ExploreRequest, cores, environment, latest_atoms, load_job, solvent, xtb_binary,
)
from .explore_shared import ExploreError
from .explore_summary import render_summary
from .geometry import read_xyz
from .orca_input import read_input
from .units import EH_TO_KJ_PER_MOL


# How long one xtb optimisation may take before the species counts as
# unscreened. The screen is analysis, not a job: nothing survives the call.
SCREEN_TIMEOUT_S = 900.0

# At most this many writes of `candidates.json` while the screen records its
# results, plus the final one. A 70 MB file rewritten per Candidate is
# quadratic; ten checkpoints bound what a kill loses without paying that.
SCREEN_WRITE_CHUNKS = 10

def _key(product: dict) -> str:
    return f"{product['smiles']}|{product['charge']}|{product['unpaired']}"


def _xyz_text(species, key: str) -> str:
    return (f"{len(species.atoms)}\n{key}\n"
            + "".join(f"{element} {x:.8f} {y:.8f} {z:.8f}\n"
                      for element, x, y, z in species.atoms))


def _optimise(binary, species, solvent: str | None, env: dict) -> dict:
    """One species' GFN2 optimisation in a throwaway folder: its final energy,
    whether the optimisation converged, and the bond graph it ended with."""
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
            done = subprocess.run(command, cwd=scratch, stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True,
                                  timeout=SCREEN_TIMEOUT_S, env=run_env)
        except (OSError, subprocess.TimeoutExpired):
            return {"energy": None, "converged": False, "bonds": None}
        optimised = Path(scratch) / "xtbopt.xyz"
        observed = None
        if optimised.is_file():
            try:
                observed = chemistry.geometry_bonds(read_xyz(optimised))
            except (OSError, ValueError):
                observed = None
        converged = (len(species.atoms) == 1
                     or "GEOMETRY OPTIMIZATION CONVERGED" in done.stdout)
        return {"energy": explanning.text_energy(done.stdout), "converged": converged,
                "bonds": observed}


def _molecule_form(options: ExploreRequest, item: dict, chemistry, folder: Path):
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
    if document.multilayer and "total" in document.layers:
        charge, mult = document.layers["total"]
    else:
        charge, mult = document.charge, document.mult
    if charge is None:
        raise ExploreError(f"explore --screen: {item['job']}: its input states "
                         "no charge: the screen needs the molecule's own "
                         "charge")
    atoms = latest_atoms(job)
    return chemistry.Species(smiles="", charge=int(charge),
                             unpaired=max(0, int(mult or 1) - 1),
                             atoms=atoms,
                             bonds=chemistry.geometry_bonds(atoms))


def _partner_forms(item: dict, chemistry) -> list:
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
    forms = (chemistry.species_forms(smiles, *state, budget=None)
             if state is not None else [])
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

def _screen(options: ExploreRequest, document: dict, path: Path) -> None:  # noqa: C901, PLR0912
    """The product screen: optimise every distinct product species of the
    Candidates not yet screened, then record each one's result."""
    from ..build import screen as chemistry

    solvent_name = solvent(options, document)
    if document.open_shell is None:
        document.open_shell = bool(options.open_shell)
    elif options.open_shell:
        document.open_shell = True
    document.solvent = solvent_name
    pending = [candidate for candidate in document.candidates
               if candidate["screen"] is None]
    if not pending:
        write_candidates(path, document)
        return

    binary = xtb_binary(options)
    _env_path, env = environment(options)
    if len(document.partners) == 1:
        # One molecule's base is its own geometry: there is no partner SMILES
        # to embed, and before `reference.json` exists this optimisation is
        # what every reaction energy is measured from.
        partners = [[_molecule_form(options, document.partners[0],
                                    chemistry, path.parent)]]
    else:
        partners = [_partner_forms(item, chemistry) for item in document.partners]
    built: dict[str, list] = {}
    wanted: dict[str, list] = {}
    for candidate in pending:
        for product in candidate["products"]:
            key = _key(product)
            if key in wanted or key in built:
                continue
            wanted[key] = chemistry.species_forms(product["smiles"],
                                                  product["charge"],
                                                  product["unpaired"])
    with ThreadPoolExecutor(max_workers=cores(options)) as pool:
        futures = {}
        for key, forms in wanted.items():
            for index, found in enumerate(forms):
                futures[(key, index)] = pool.submit(_optimise, binary, found,
                                                    solvent_name, env)
        partner_futures = [pool.submit(_optimise, binary, found, solvent_name, env)
                           for forms in partners for found in forms]
        for key, forms in wanted.items():
            built[key] = [(found, futures[(key, index)].result())
                          for index, found in enumerate(forms)]
        partner_screens = []
        position = 0
        for forms in partners:
            results = []
            for found in forms:
                results.append((found, partner_futures[position].result()))
                position += 1
            partner_screens.append(results)
    partner_energies = [_lowest_converged(results)
                        for results in partner_screens]
    if any(energy is None for energy in partner_energies):
        raise ExploreError("explore --screen: a partner could not be optimised, so "
                         "no reaction energy can be computed")
    # The screen saves the partner energies and every Candidate's product
    # energy sum, in kJ/mol; a reaction energy and the ceiling are taken from
    # them at read time.
    for partner, energy in zip(document.partners, partner_energies):
        partner["energy_kj"] = energy * EH_TO_KJ_PER_MOL

    step = max(1, len(pending) // SCREEN_WRITE_CHUNKS)
    for number, candidate in enumerate(pending, 1):
        settled = [_settled(built[_key(product)])
                   for product in candidate["products"]]
        stable = all(held for held, _energy in settled)
        energies = [energy for _held, energy in settled]
        candidate["screen"] = {
            "stable": bool(stable),
            "product_energy_kj": (None if any(value is None for value in energies)
                                  else sum(energies) * EH_TO_KJ_PER_MOL),
            "above_ceiling": None,
            "open_shell": any(product["unpaired"] > 0
                              for product in candidate["products"]),
        }
        if number % step == 0:
            write_candidates(path, document)
    write_candidates(path, document)


def run_screen(options: ExploreRequest, document: dict, path: Path) -> dict | None:
    """The screen tier: optimise what is not screened yet, then write
    `explore.md` from what the folder holds and return `reference.json`."""
    _screen(options, document, path)
    reference = read_reference(path.parent)
    render_summary(Arm(None, step_environment()), path.parent, document, 1,
                   reference=reference)
    return reference
