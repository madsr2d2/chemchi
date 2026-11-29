"""Charge-separation filter, stabilised heteroatom zwitterions and gas-phase
gating (`core.candidates`, `build.enumeration`, `core.explore_drivers`,
`core.explore_priority`)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import FAILURES, check, run_script

from chemchi.build import enumeration
from chemchi.core import explore_drivers as exdrivers
from chemchi.core import explore_priority as expriority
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

    # Priority ordering treats neutral c2 as neutral and intramolecular
    # zwitterion c1 (fragment charge 0, charge_separation 2) as non-neutral.
    equal_prep = as_candidates({
        **doc_dict,
        "solvent": "water",
        "candidates": [
            {"rank": 1,
             "changes": [{"atoms": [["A", 0], ["B", 0]], "kind": "formed"},
                         {"atoms": [["B", 0], ["B", 1]], "kind": "broken"}],
             "products": [{"smiles": "CC([O-])[NH3+]", "charge": 0, "unpaired": 0}]},
            {"rank": 2,
             "changes": [{"atoms": [["A", 0], ["B", 0]], "kind": "formed"},
                         {"atoms": [["A", 1], ["B", 1]], "kind": "formed"},
                         {"atoms": [["B", 0], ["B", 1]], "kind": "broken"}],
             "products": [{"smiles": "CC(O)N", "charge": 0, "unpaired": 0}]},
        ],
    })
    scores = expriority.priority_scores(
        equal_prep, [1, 2], expriority.PriorityContext(orders={}, shared={}, sites={}))
    check("neutral c2 outranks intramolecular zwitterion c1 at equal prep cost",
          scores[2] > scores[1], f"{scores}")


TESTS = [
    "test_charge_separation_whitelists_dative_and_prunes_ylides",
    "test_enumeration_prunes_ylides_and_admits_stabilised_zwitterions",
    "test_gas_phase_skips_zwitterions_and_solvent_keeps_and_ranks_them",
]
SLOW_TESTS = []
BLACK_BOX_TESTS = []


if __name__ == "__main__":
    run_script(TESTS, SLOW_TESTS, globals(), FAILURES)
    sys.exit(1 if FAILURES else 0)
