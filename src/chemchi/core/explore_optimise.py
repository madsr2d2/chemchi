"""The exploration's species energy: one molecule optimised with GFN2 in a
throwaway folder, and the partner species a reference is measured from.

The molecules are embedded by `build/species.py` (RDKit); this module is
standard library at module level.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Protocol

from . import explore_pools as expools
from .explore_shared import ExploreError
from .geometry import read_xyz


# How long one xtb optimisation may take before the species counts as
# unmeasured. This is analysis, not a job: nothing survives the call.
SPECIES_TIMEOUT_S = 900.0


class _Species(Protocol):
    """A molecule the build tier hands the optimiser, as it reads it."""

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


def _key(species: _Species) -> str:
    return f"{species.smiles}|{species.charge}|{species.unpaired}"


def _xyz_text(species: _Species) -> str:
    return (f"{len(species.atoms)}\n{_key(species)}\n"
            + "".join(f"{element} {x:.8f} {y:.8f} {z:.8f}\n"
                      for element, x, y, z in species.atoms))


def optimise(binary: Path, species: _Species, solvent: str | None,
             env: dict) -> dict:
    """One species' GFN2 optimisation in a throwaway folder: its final energy,
    whether the optimisation converged, and the bond graph it ended with."""
    from ..build import species as chemistry

    with tempfile.TemporaryDirectory(prefix="chemchi_species_") as scratch:
        path = Path(scratch) / "species.xyz"
        path.write_text(_xyz_text(species))
        command = [str(binary), path.name, "--gfn", "2", "--opt",
                   "--chrg", str(species.charge), "--uhf", str(species.unpaired)]
        if solvent:
            command += ["--alpb", solvent]
        run_env = {**env, "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
                   "OMP_STACKSIZE": "1G"}
        try:
            done = subprocess.run(command, cwd=scratch,
                                  stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True,
                                  timeout=SPECIES_TIMEOUT_S, env=run_env)
        except (OSError, subprocess.TimeoutExpired):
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


def partner_forms(item: dict, chemistry: _Forms) -> list:
    """A partner's stereoisomers, embedded: its SMILES may leave a centre
    open, and the partner's energy is measured from the lowest that holds."""
    smiles = item.get("smiles")
    if not smiles:
        raise ExploreError(f"partner {item['label']} has no SMILES on its lineage: "
                         "the partner cannot be optimised")
    # A partner goes to xtb at the charge and unpaired electrons its SMILES
    # states: an anion optimised neutral shifts every barrier of the pair.
    state = chemistry.stated_state(smiles)
    # A partner is exempt from the products' budget: a partner that
    # cannot be embedded aborts the reference, and it is embedded once.
    if state is not None:
        charge, unpaired = state
        forms = chemistry.species_forms(smiles, charge, unpaired, budget=None)
    else:
        forms = []
    if not forms:
        raise ExploreError(f"partner {item['label']} ({smiles}) could not be embedded: "
                         "the reference cannot optimise it")
    return forms
