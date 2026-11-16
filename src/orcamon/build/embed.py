"""The embed-and-relax steps `orcamon new --smiles` and `orcamon build` share.

One helper does the same two steps for both: ETKDGv3 embeds conformers with a
fixed seed, and a force field cleans them up. The caller chooses the conformer
count, the seed, the iteration limit and whether UFF may stand in for MMFF94,
so `orcamon build` keeps its own measured settings (300 conformers, seed 11,
500 iterations, never UFF) and `orcamon new --smiles` embeds one.

RDKit is imported at module level: only `orcamon.build` imports this module,
which keeps RDKit out of the CLI's startup (ADR 0058).
"""
from __future__ import annotations

from rdkit import Chem
from rdkit.Chem import AllChem

from . import BuildError

# The force fields this helper runs, as the Provenance line and the text name
# them.
MMFF = "MMFF94"
UFF = "UFF"


def embed_and_relax(mol: Chem.Mol, *, conformers: int, seed: int, max_iters: int,
                    allow_uff: bool) -> tuple[Chem.Mol, str | None, list[str]]:
    """Embed `conformers` conformers of `mol` and relax them in place.

    `mol` carries every hydrogen it is to be drawn with. ETKDGv3 embeds with
    `seed`; MMFF94 then relaxes each conformer for at most `max_iters`
    iterations. When MMFF94 has no parameters: with `allow_uff` set, UFF
    relaxes instead, with a warning, and the call is refused, naming the
    structure-file route, when UFF has none either. A clean-up that does not
    converge is a warning.

    Returns the molecule, the force field that ran (`MMFF` or `UFF`; None when
    MMFF94 has no parameters and UFF is not allowed, which leaves the caller's
    own force-field step to refuse) and the warnings. A failed embedding
    raises `BuildError`.
    """
    params = AllChem.ETKDGv3()
    params.randomSeed = seed
    if not AllChem.EmbedMultipleConfs(mol, conformers, params):
        raise BuildError("the molecule could not be given 3D coordinates")
    warnings: list[str] = []
    field: str | None = None
    if AllChem.MMFFHasAllMoleculeParams(mol):
        field = MMFF
        results = AllChem.MMFFOptimizeMoleculeConfs(mol, maxIters=max_iters)
    elif allow_uff:
        if not AllChem.UFFHasAllMoleculeParams(mol):
            raise BuildError("neither MMFF94 nor UFF has parameters for this molecule: "
                             "give its geometry instead with "
                             "orcamon new FILE --charge C --mult M --draft DIR")
        field = UFF
        warnings.append(f"{MMFF} has no parameters for this molecule: its geometry "
                        "was cleaned up with UFF")
        results = AllChem.UFFOptimizeMoleculeConfs(mol, maxIters=max_iters)
    else:
        # `build` never falls back to UFF: it runs the MMFF94 clean-up it
        # always did, and its own force-field step refuses a molecule MMFF94
        # cannot describe.
        results = AllChem.MMFFOptimizeMoleculeConfs(mol, maxIters=max_iters)
    if field is not None and any(status != 0 for status, _energy in results):
        warnings.append(f"the {field} clean-up did not converge in {max_iters} iterations")
    return mol, field, warnings
