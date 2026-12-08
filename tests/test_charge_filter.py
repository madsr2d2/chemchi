"""Charge-separation filter, stabilised heteroatom zwitterions and gas-phase
gating (`core.candidates`, `build.enumeration`, `core.pot_drivers`,
`core.pot_priority`)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import FAILURES, check, run_script

from chemchi.build import enumeration
from chemchi.core import pot_drivers as exdrivers
from chemchi.core.candidates import (
    as_candidates,
    candidate_needs_solvent,
    charge_separation,
    is_stabilised_zwitterion,
)


def _cf_partner(label: str, smiles: str) -> dict:
    from rdkit import Chem

    mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
    elements = [atom.GetSymbol() for atom in mol.GetAtoms()]
    bonds = sorted([min(b.GetBeginAtomIdx(), b.GetEndAtomIdx()),
                    max(b.GetBeginAtomIdx(), b.GetEndAtomIdx())]
                   for b in mol.GetBonds())
    return {"label": label, "elements": elements, "bonds": bonds,
            "smiles": smiles}


def test_charge_separation_whitelists_dative_and_prunes_ylides():
    print("\n#573: charge_separation keeps standard dative motifs and flags ylides")
    dative = [
        "[C-]#[O+]",
        "[C-]#[N+]C",
        "C[N+](=O)[O-]",
        "C[N+](C)(C)[O-]",
        "c1cc[n+]([O-])cc1",
        "C=[N+]=[N-]",
        "[BH3-][NH3+]",
        "[BH2-]=[NH2+]",
        "C[S+](C)[O-]",
        "C[P+](C)(C)[O-]",
    ]
    ylides = [
        "[H]O[O+]([H])[O-]",
        "[C-]=[O+]",
        "C[CH-][OH2+]",
        "C[CH+][CH2-]",
        "C[C+]([O-])C",
        "C=[O+]-[O-]",
    ]
    bad_dative = [(smi, charge_separation(smi)) for smi in dative
                  if charge_separation(smi) != 0]
    bad_ylides = [(smi, charge_separation(smi)) for smi in ylides
                  if charge_separation(smi) == 0]
    check("whitelisted closed-shell dative/hypervalent motifs score 0",
          bad_dative == [], f"{bad_dative}")
    check("water oxide and carbon/oxygen ylides score > 0",
          bad_ylides == [], f"{bad_ylides}")
    check("a stabilised heteroatom zwitterion matches the closed-shell rule",
          is_stabilised_zwitterion([{"smiles": "COC([O-])[NH3+]",
                                     "charge": 0, "unpaired": 0}]),
          "expected the heteroatom zwitterion to match")
    check("from neutral partners a two-fragment ion pair does not match",
          not is_stabilised_zwitterion([
              {"smiles": "CC(=O)[O-]", "charge": -1, "unpaired": 0},
              {"smiles": "[NH4+]", "charge": 1, "unpaired": 0},
          ]) and not is_stabilised_zwitterion([
              {"smiles": "O=C([O-])c1ccccc1", "charge": -1, "unpaired": 0},
              {"smiles": "O[OH+]Cc1ccccc1", "charge": 1, "unpaired": 0},
          ]),
          "expected acetate + ammonium and benzoate + oxonium to be refused")
    check("hydrocarbon zwitterions and ylides do not match stabilised rule",
          not is_stabilised_zwitterion([{"smiles": "[CH2+]CC[CH2-]",
                                         "charge": 0, "unpaired": 0}])
          and not is_stabilised_zwitterion([{"smiles": "[H]O[O+]([H])[O-]",
                                             "charge": 0, "unpaired": 0}])
          and not is_stabilised_zwitterion(
              [{"smiles": "[H]C([H])([H])[C-]([O-])O[O+]1OC([H])([H])C1([H])[H]",
                "charge": -1, "unpaired": 0}], baseline=1),
          "expected carbenium/carbanion and water oxide to be rejected")


def test_enumeration_prunes_ylides_and_admits_stabilised_zwitterions():
    print("\nenumeration prunes ylides and ion pairs and admits single-step stabilised zwitterions")
    bridge = _cf_partner("A", "CC(=O)OCC(=O)COC(=O)C")
    # Ester carbonyl O -> ketone C ring closure (1 formed, 0 broken) produces
    # the 1,3-dioxolan-2-ylium alkoxide zwitterion.
    ring_cands = enumeration.enumerate_sets(
        [bridge], max_form=1, max_break=0, max_changes=1)
    ring_smiles = [p["smiles"] for c in ring_cands for p in c["products"]]
    check("bridge 1-bond enumeration keeps dioxolan-2-ylium alkoxide",
          any("=[O+]" in smi and "[O-]" in smi for smi in ring_smiles),
          f"{ring_smiles[:5]}")

    # Formaldehyde + water: single-step oxonium alkoxide admitted, water oxide
    # and carbonyl ylide pruned.
    h2o_ch2o = enumeration.enumerate_sets(
        [_cf_partner("A", "O"), _cf_partner("B", "C=O")],
        max_form=2, max_break=2, max_changes=4)
    all_prods = [p["smiles"] for c in h2o_ch2o for p in c["products"]]
    check("H2O + CH2O admits [OH2+]CH2[O-] single-step adduct",
          any("[O+]" in smi and "[O-]" in smi and "[C-]" not in smi
              for smi in all_prods),
          f"{all_prods}")
    check("H2O + CH2O prunes all carbonyl ylides [C-]",
          not any("[C-]" in smi for smi in all_prods),
          f"{[s for s in all_prods if '[C-]' in s]}")

    # Neutral partners propose no ion pair: acetic acid + ammonia gives no
    # acetate + ammonium, and a peracid + an alcohol no benzoate + oxonium.
    for first, second in (("CC(=O)O", "N"), ("O=C(OO)c1ccccc1", "OCc1ccccc1")):
        found = enumeration.enumerate_sets(
            [_cf_partner("A", first), _cf_partner("B", second)],
            max_form=1, max_break=1, max_changes=2)
        ion_pairs = [c["products"] for c in found
                     if sorted(p["charge"] for p in c["products"]) == [-1, 1]]
        check(f"{first} + {second} proposes no two-fragment ion pair",
              found and not ion_pairs, f"{len(found)} {ion_pairs}")


def test_gas_phase_skips_zwitterions_and_solvent_keeps_and_ranks_them():
    print("\n#573: gas phase skips solvent-only zwitterions; solvent keeps them ranked below neutral")
    doc_dict = {
        "schema": 5,
        "partners": [
            {"label": "A", "elements": ["C", "O", "C"],
             "bonds": [[0, 1], [0, 2]], "smiles": "CC=O"},
            {"label": "B", "elements": ["N", "H"],
             "bonds": [[0, 1]], "smiles": "N"},
        ],
        "source": {"kind": "enumerated"},
        "solvent": None,
        "candidates": [
            {"rank": 1,
             "changes": [{"atoms": [["A", 0], ["B", 0]], "kind": "formed"}],
             "products": [{"smiles": "CC([O-])[NH3+]", "charge": 0, "unpaired": 0}]},
            {"rank": 2,
             "changes": [{"atoms": [["A", 0], ["B", 0]], "kind": "formed"},
                         {"atoms": [["A", 1], ["B", 1]], "kind": "formed"},
                         {"atoms": [["B", 0], ["B", 1]], "kind": "broken"}],
             "products": [{"smiles": "CC(O)N", "charge": 0, "unpaired": 0}]},
        ],
    }
    gas_doc = as_candidates(doc_dict)
    check("intramolecular heteroatom zwitterion needs solvent",
          candidate_needs_solvent(gas_doc, gas_doc.candidates[0])
          and not candidate_needs_solvent(gas_doc, gas_doc.candidates[1]),
          "unexpected needs_solvent flags")
    eligible_gas, skipped_gas = exdrivers.eligible_candidates(gas_doc)
    kept_gas, _shared_gas = exdrivers.gridded(gas_doc, {})
    check("gas phase skips zwitterionic c1 and grids neutral c2 only",
          skipped_gas == 1
          and [c["rank"] for c in eligible_gas] == [2]
          and [c["rank"] for c in kept_gas] == [2],
          f"skipped={skipped_gas} eligible={eligible_gas} kept={kept_gas}")

    mapped_doc = as_candidates({**doc_dict, "source": {"kind": "mapped", "value": "x"}})
    check("explicit --mapped reaction is never skipped in gas phase",
          not candidate_needs_solvent(mapped_doc, mapped_doc.candidates[0]),
          "mapped reaction should not be gated")

    water_doc = as_candidates({**doc_dict, "solvent": "water"})
    eligible_solv, skipped_solv = exdrivers.eligible_candidates(water_doc)
    kept_solv, _shared_solv = exdrivers.gridded(water_doc, {})
    check("solvated plan keeps both zwitterionic c1 and neutral c2",
          skipped_solv == 0
          and [c["rank"] for c in eligible_solv] == [1, 2]
          and [c["rank"] for c in kept_solv] == [1, 2],
          f"skipped={skipped_solv} kept={[c['rank'] for c in kept_solv]}")


def test_lewis_filter_prunes_polyradicals_and_multistep_ylides():
    print("\nenumeration prunes polyradicals and multi-step N-ylides while keeping clean homolysis and 1-step imine ylides")
    # Multifunctional N-containing system: no polyradicals and no multi-step
    # [N+]-[C-] / [N+]=[C-] ylides survive enumeration.
    from chemchi.build.barrier import has_nitrogen_ylide

    cands = enumeration.enumerate_sets(
        [_cf_partner("A", "CN=CC=C(C)N")],
        max_form=2, max_break=2, max_changes=4)
    check("multifunctional imine enumerates clean Candidates", len(cands) > 0)
    bad_rad = [c for c in cands
               if sum(p["unpaired"] for p in c["products"]) > 0
               and not (sum(1 for ch in c["changes"] if ch["kind"] == "formed") == 0
                        and sum(1 for ch in c["changes"] if ch["kind"] == "broken") == 1
                        and len(c["products"]) == 2
                        and all(p["unpaired"] == 1 for p in c["products"]))]
    check("no polyradicals or carbenes survive", bad_rad == [], f"{bad_rad[:2]}")
    bad_ylide = [c for c in cands
                 if (sum(1 for ch in c["changes"] if ch["kind"] == "formed") > 1
                     or sum(1 for ch in c["changes"] if ch["kind"] == "broken") > 1)
                 and any(has_nitrogen_ylide(p["smiles"]) for p in c["products"])]
    check("no multi-step [N+][C-]/[N+][N-] ylides survive", bad_ylide == [],
          f"{bad_ylide[:2]}")

    # Single-step (1f/1b) imine 1,2-H shift to azomethine ylide is kept.
    imine = enumeration.enumerate_sets(
        [_cf_partner("A", "C/C=N/C")],
        max_form=1, max_break=1, max_changes=2)
    check("1-step imine azomethine ylide is kept",
          any(has_nitrogen_ylide(p["smiles"])
              for c in imine for p in c["products"]),
          f"{[c['products'] for c in imine[:5]]}")


def test_gridded_ranks_by_barrier_and_deduplicates_products():
    print("\npot_drivers.gridded ranks by predicted barrier and deduplicates identical products")
    doc_dict = {
        "schema": 5,
        "partners": [
            {"label": "A",
             "elements": ["C", "C", "C", "O", "H", "H", "H", "H", "H", "H"],
             "bonds": [[0, 1], [1, 2], [2, 3], [0, 4], [0, 5], [0, 6],
                       [1, 7], [2, 8], [3, 9]],
             "smiles": "CC=CO"},
        ],
        "source": {"kind": "enumerated"},
        "solvent": None,
        "candidates": [
            # Rank 1: high-strain cyclopropanol via 1f/1b (higher barrier than keto)
            {"rank": 1,
             "changes": [{"atoms": [["A", 0], ["A", 2]], "kind": "formed"},
                         {"atoms": [["A", 0], ["A", 4]], "kind": "broken"}],
             "products": [{"smiles": "OC1CC1", "charge": 0, "unpaired": 0}]},
            # Rank 2: favorable keto tautomer (different Driver set, lower barrier)
            {"rank": 2,
             "changes": [{"atoms": [["A", 1], ["A", 9]], "kind": "formed"},
                         {"atoms": [["A", 3], ["A", 9]], "kind": "broken"}],
             "products": [{"smiles": "CCC=O", "charge": 0, "unpaired": 0}]},
            # Rank 3: duplicate-product Driver set (breaks extra C-C bond to same CCC=O)
            {"rank": 3,
             "changes": [{"atoms": [["A", 0], ["A", 9]], "kind": "formed"},
                         {"atoms": [["A", 3], ["A", 9]], "kind": "broken"},
                         {"atoms": [["A", 0], ["A", 1]], "kind": "broken"}],
             "products": [{"smiles": "CCC=O", "charge": 0, "unpaired": 0}]},
        ],
    }
    kept, _shared = exdrivers.gridded(as_candidates(doc_dict), {})
    ranks = [c["rank"] for c in kept]
    check("favorable keto tautomer ranks ahead of strained cyclopropanol and duplicate product is dropped",
          ranks == [2, 1], f"ranks={ranks}")

    mapped_kept, _ = exdrivers.gridded(
        as_candidates({**doc_dict, "source": {"kind": "mapped", "value": "x"}}), {})
    check("mapped document is neither reordered nor product-deduplicated",
          [c["rank"] for c in mapped_kept] == [1, 2, 3],
          f"mapped={[c['rank'] for c in mapped_kept]}")


TESTS = [
    "test_charge_separation_whitelists_dative_and_prunes_ylides",
    "test_enumeration_prunes_ylides_and_admits_stabilised_zwitterions",
    "test_gas_phase_skips_zwitterions_and_solvent_keeps_and_ranks_them",
    "test_lewis_filter_prunes_polyradicals_and_multistep_ylides",
    "test_gridded_ranks_by_barrier_and_deduplicates_products",
]
SLOW_TESTS = []
BLACK_BOX_TESTS = []


if __name__ == "__main__":
    run_script(TESTS, SLOW_TESTS, globals(), FAILURES)
    sys.exit(1 if FAILURES else 0)
