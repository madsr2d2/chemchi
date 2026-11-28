"""Default reactive-site Search region for `propose --enumerate` (`#535`, ADR 0076):
`describe`'s `role_atoms` plus their immediate 1-bond neighbours, `--all-atoms`
opt-out, and safe fallback to all atoms on perception failure or empty roles.
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.fixtures import new_smiles_job, run_chemchi, run_json
from support.runner import FAILURES, check, run_script, suite_tmpdir


def _rr_embed(smiles: str, seed: int = 7) -> list[tuple[str, float, float, float]]:
    from rdkit import Chem, rdBase
    from rdkit.Chem import AllChem

    with rdBase.BlockLogs():
        mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
        assert AllChem.EmbedMolecule(mol, randomSeed=seed) == 0, f"embed failed: {smiles}"
        AllChem.MMFFOptimizeMolecule(mol)
    conf = mol.GetConformer()
    return [
        (atom.GetSymbol(), conf.GetAtomPosition(i).x,
         conf.GetAtomPosition(i).y, conf.GetAtomPosition(i).z)
        for i, atom in enumerate(mol.GetAtoms())
    ]


def test_reactive_region_prunes_spectator_chains_and_falls_back_safely():
    print("\nreactive_region: prunes distant alkyl/aryl chains, keeps 1-hop neighbours, falls back on failure")
    from chemchi.build import structure

    # Benzyl alcohol: 16 atoms total; OH + benzylic C = 5 atoms (phenyl ring dropped).
    ba = _rr_embed("OCc1ccccc1")
    ba_reg = structure.reactive_region(ba, 0)
    check("benzyl alcohol prunes the unactivated phenyl ring",
          ba_reg is not None and len(ba_reg) < len(ba) and len(ba_reg) == 5,
          f"{ba_reg} of {len(ba)}")

    # Butyl acetate: 20 atoms total; ester + 1-hop neighbours = 7 atoms (propyl tail dropped).
    buac = _rr_embed("CCCCOC(=O)C")
    buac_reg = structure.reactive_region(buac, 0)
    check("butyl acetate prunes the distant alkyl tail",
          buac_reg is not None and len(buac_reg) == 7,
          f"{buac_reg} of {len(buac)}")

    # Small molecule where every atom is within 1 bond of a role atom -> None (nothing pruned).
    water = _rr_embed("O")
    check("water has nothing pruned and returns None",
          structure.reactive_region(water, 0) is None,
          f"{structure.reactive_region(water, 0)}")

    # Unfunctionalised alkane (no roles) -> None (safe fallback to all atoms).
    ethane = _rr_embed("CC")
    check("ethane has no reactive roles and falls back to None",
          structure.reactive_region(ethane, 0) is None,
          f"{structure.reactive_region(ethane, 0)}")

    # Failed perception (impossible charge) -> None (safe fallback).
    methane = _rr_embed("C")
    check("failed perception falls back to None",
          structure.reactive_region(methane, 3) is None,
          f"{structure.reactive_region(methane, 3)}")


def test_propose_enumerate_defaults_to_reactive_region_with_all_atoms_override():
    print("\npropose --enumerate: scopes to reactive sites by default and honours --all-atoms")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "partners").mkdir()
        new_smiles_job(root, "CCCCOC(=O)C", "partners/A")
        new_smiles_job(root, "N", "partners/B")

        # Default --enumerate scopes to reactive sites and prints the region line.
        out_scoped = root / "scoped.json"
        code_s, doc_s, err_s = run_json([
            "--root", str(root), "pot", "propose", "partners/A", "partners/B",
            "--enumerate", "--max-break", "2", "--out", str(out_scoped),
        ])
        code_st, txt_s, _ = run_chemchi([
            "--root", str(root), "pot", "propose", "partners/A", "partners/B",
            "--enumerate", "--max-break", "2", "--out", str(root / "scoped2.json"),
        ])
        n_scoped = len((doc_s or {}).get("candidates", {}).get("candidates", []))
        reg_s = (doc_s or {}).get("candidates", {}).get("region")
        check("default --enumerate scopes to reactive sites and prints region line",
              code_s == 0 and code_st == 0 and reg_s is not None
              and len(reg_s) == 11 and n_scoped > 0
              and "region: reactive sites (11/24 atoms; pass --all-atoms for full space)" in txt_s,
              f"{code_s} n={n_scoped} reg={len(reg_s or [])} txt={txt_s!r} err={err_s!r}")

        # --all-atoms widens back to the full space.
        out_all = root / "all.json"
        code_a, doc_a, err_a = run_json([
            "--root", str(root), "pot", "propose", "partners/A", "partners/B",
            "--enumerate", "--max-break", "2", "--all-atoms", "--out", str(out_all),
        ])
        n_all = len((doc_a or {}).get("candidates", {}).get("candidates", []))
        reg_a = (doc_a or {}).get("candidates", {}).get("region")
        check("--all-atoms enumerates the full space with region=None and more Candidates",
              code_a == 0 and reg_a is None and n_all > n_scoped,
              f"{code_a} n_all={n_all} n_scoped={n_scoped} reg={reg_a} err={err_a!r}")

        # --all-atoms cannot be combined with --atoms.
        code_bad, _, err_bad = run_chemchi([
            "--root", str(root), "pot", "propose", "partners/A", "partners/B",
            "--enumerate", "--all-atoms", "--atoms", "a0", "b0",
        ])
        check("--all-atoms with --atoms exits 2",
              code_bad == 2 and "cannot be combined" in err_bad,
              f"{code_bad} {err_bad!r}")


BLACK_BOX_TESTS = [
    "test_propose_enumerate_defaults_to_reactive_region_with_all_atoms_override",
]

SLOW_TESTS = []

TESTS = [
    "test_reactive_region_prunes_spectator_chains_and_falls_back_safely",
    "test_propose_enumerate_defaults_to_reactive_region_with_all_atoms_override",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    raise SystemExit(code)
