#!/usr/bin/env python3
"""Convert TS-tools' `data/reactions_am.txt` into the benchmark's set file.

    <venv>/bin/python docs/skill-evals/benchmark/convert.py data/reactions_am.txt
    ... --out docs/skill-evals/benchmark/reactions.json

With `--solution` it converts orcamon's own solution-phase file instead:

    <venv>/bin/python docs/skill-evals/benchmark/convert.py --solution \
        docs/skill-evals/benchmark/solution.txt

Run once by hand; the file it reads is the person's download, never fetched
here. This module needs RDKit, so neither the runner nor the suites imports
it: they read the set it writes with the standard library alone.

The conversion follows the spec's "The benchmark set" (#257): the partners
with their atom-map numbers removed and their hydrogens implicit, the charge
and multiplicity by TS-tools' own rule, a reactant-pair key, the reference
reaction as a condensed graph (every bond kept, formed or broken), the
intermolecular forming bonds, and the entry's scope. Each entry also keeps
its mapped reaction, as given, for the arm's `propose --mapped` line (#276).
A reaction whose atom maps differ between the two sides is refused, naming
the reaction.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# TS-tools' licence, in full: the set is a derived data file, so its notice
# travels with it.
NOTICE = """MIT License

Copyright (c) 2023 chimie-paristech-CTM

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

SOURCE = {
    "repository": "https://github.com/chimie-paristech-CTM/TS-tools",
    "file": "data/reactions_am.txt",
    "commit": "c1ba9cdd124f1fc4bbef4fee8cdd410e5703cfdc",
    "citations": [
        {
            "text": "Stuyver, J. Comput. Chem. 2024, 45, 2308",
            "doi": "10.1002/jcc.27374",
        },
        {
            "text": "Young et al., Angew. Chem. Int. Ed. 2021, 60, 4266",
            "doi": "10.1002/anie.202011941",
        },
    ],
}

REASON_NO_FORMING_BOND = "no intermolecular forming bond"

# The solution-phase set is orcamon's own data (#282): no TS-tools notice, no
# TS-tools commit, and its entries carry their solvent and barrierless flag.
SOLUTION_NOTICE = ("orcamon's own data: the solution-phase set of bimolecular "
                   "steps that form one bond between the partners (#282). It is "
                   "not TS-tools' file and carries no TS-tools data.")
SOLUTION_SOURCE = {
    "repository": "orcamon",
    "file": "docs/skill-evals/benchmark/solution.txt",
}


class ConversionError(Exception):
    """The reactions file cannot be converted: a line the format does not
    hold, or a reaction whose atoms do not balance."""


def _parser():
    from rdkit import Chem

    params = Chem.SmilesParserParams()
    # The set carries every hydrogen explicitly, and the condensed graph is
    # over every atom, so the parser must keep them.
    params.removeHs = False
    return params


def _mol(smiles: str, where: str):
    from rdkit import Chem

    mol = Chem.MolFromSmiles(smiles, _parser())
    if mol is None:
        raise ConversionError(f"{where}: cannot read the SMILES {smiles!r}")
    return mol


def _bond_map(mol) -> dict:
    """Every bond keyed by its two atoms' map numbers, which is the set's own
    numbering."""
    bonds = {}
    for bond in mol.GetBonds():
        pair = (bond.GetBeginAtom().GetAtomMapNum(),
                bond.GetEndAtom().GetAtomMapNum())
        if not all(pair):
            raise ConversionError("a bond joins an atom with no map number")
        bonds[tuple(sorted(pair))] = bond.GetBondTypeAsDouble()
    return bonds


def _partner_smiles(smiles: str, where: str) -> str:
    """The partner's SMILES as `new --smiles` takes it: map numbers removed
    and hydrogens implicit, canonical."""
    from rdkit import Chem

    mol = _mol(smiles, where)
    for atom in mol.GetAtoms():
        atom.SetAtomMapNum(0)
    return Chem.MolToSmiles(Chem.RemoveHs(mol))


def _charge_and_multiplicity(mol) -> tuple:
    """TS-tools' rule (`utils.get_charge_and_multiplicity` at the set's
    commit): the formal charge, and the multiplicity from the electron count
    -- an odd count is a doublet, an even one a singlet."""
    charge = sum(atom.GetFormalCharge() for atom in mol.GetAtoms())
    electrons = sum(atom.GetAtomicNum() for atom in mol.GetAtoms()) - charge
    return charge, electrons % 2 + 1


def convert_reaction(reaction_id: str, reaction: str) -> dict:
    """One line of TS-tools' file as one entry of the set."""
    if ">>" not in reaction:
        raise ConversionError(f"{reaction_id}: no '>>' in the reaction")
    left, right = reaction.split(">>", 1)
    where = reaction_id
    reactants = _mol(left, where)
    products = _mol(right, where)
    reactant_atoms = {atom.GetAtomMapNum(): atom.GetSymbol()
                      for atom in reactants.GetAtoms()}
    product_atoms = {atom.GetAtomMapNum(): atom.GetSymbol()
                     for atom in products.GetAtoms()}
    if reactant_atoms != product_atoms:
        only_left = sorted(set(reactant_atoms) - set(product_atoms))
        only_right = sorted(set(product_atoms) - set(reactant_atoms))
        raise ConversionError(
            f"{reaction_id}: the reaction is unbalanced: map numbers "
            f"{only_left} on the reactant side only, {only_right} on the "
            f"product side only")

    fragments = [part for part in left.split(".") if part]
    partner_of = {}
    for index, part in enumerate(fragments):
        for atom in _mol(part, where).GetAtoms():
            partner_of[atom.GetAtomMapNum()] = index

    reactant_bonds = _bond_map(reactants)
    product_bonds = _bond_map(products)
    kept = set(reactant_bonds) & set(product_bonds)
    formed = set(product_bonds) - set(reactant_bonds)
    broken = set(reactant_bonds) - set(product_bonds)
    bonds = ([{"atoms": list(pair), "state": "kept"} for pair in sorted(kept)]
             + [{"atoms": list(pair), "state": "formed"} for pair in sorted(formed)]
             + [{"atoms": list(pair), "state": "broken"} for pair in sorted(broken)])
    bonds.sort(key=lambda bond: (bond["atoms"], bond["state"]))

    forming_bonds = sorted(
        pair for pair in formed
        if len(fragments) > 1 and partner_of[pair[0]] != partner_of[pair[1]])
    if len(fragments) < 2:
        # A molecule on its own is explored as one molecule (#331, #394): its
        # pool is its conformers, not a docking, and it has no inter-partner
        # bond to form.
        scope, reason = "in", None
    elif not forming_bonds:
        scope, reason = "out", REASON_NO_FORMING_BOND
    else:
        scope, reason = "in", None

    charge, multiplicity = _charge_and_multiplicity(reactants)
    smiles = [_partner_smiles(part, where) for part in fragments]
    return {
        "id": reaction_id,
        "scope": scope,
        "reason": reason,
        "smiles": smiles,
        "pair_key": ".".join(sorted(smiles)),
        "charge": charge,
        "multiplicity": multiplicity,
        "atoms": [{"map": number, "element": element,
                   "partner": partner_of[number]}
                  for number, element in sorted(reactant_atoms.items())],
        "bonds": bonds,
        "forming_bonds": [list(pair) for pair in forming_bonds],
    }


def _reaction_lines(text: str):
    """Every (ID, reaction) of TS-tools' file, in the file's order."""
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            raise ConversionError(f"line {number}: expected ID and reaction, "
                                  f"got {line!r}")
        yield parts[0], parts[1].strip()


def convert_text(text: str) -> list:
    """Every reaction of TS-tools' file, in the file's order."""
    return [convert_reaction(reaction_id, reaction)
            for reaction_id, reaction in _reaction_lines(text)]


def convert(path: Path) -> dict:
    entries = []
    for reaction_id, reaction in _reaction_lines(Path(path).read_text()):
        entry = convert_reaction(reaction_id, reaction)
        # The arm is given the mapped reaction as TS-tools gives it to
        # TS-tools' own searcher (`propose --mapped`).
        entry["mapped"] = reaction
        entries.append(entry)
    return {
        "notice": NOTICE,
        "source": SOURCE,
        "entries": entries,
    }


def _solution_lines(text: str):
    """Every (ID, reaction, solvent, barrierless) of the solution-phase file,
    in its order. Its lines carry two columns after the reaction that
    TS-tools' file does not."""
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 4:
            raise ConversionError(f"line {number}: expected ID, reaction, solvent "
                                  f"and barrierless, got {line!r}")
        reaction_id, reaction, solvent, barrierless = parts
        if barrierless not in ("true", "false"):
            raise ConversionError(f"line {number}: barrierless is {barrierless!r}: "
                                  "write true or false")
        yield reaction_id, reaction, solvent, barrierless == "true"


def convert_solution_text(text: str) -> list:
    """Every entry of orcamon's solution-phase file: the converted reaction
    plus its solvent and barrierless flag."""
    entries = []
    for reaction_id, reaction, solvent, barrierless in _solution_lines(text):
        entry = convert_reaction(reaction_id, reaction)
        entry["mapped"] = reaction
        entry["solvent"] = solvent
        entry["barrierless"] = barrierless
        entries.append(entry)
    return entries


def convert_solution(path: Path) -> dict:
    return {
        "notice": SOLUTION_NOTICE,
        "source": SOLUTION_SOURCE,
        "entries": convert_solution_text(Path(path).read_text()),
    }


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(
        description="convert TS-tools' reactions_am.txt, or orcamon's own "
                    "solution-phase file with --solution, into the benchmark's set")
    parser.add_argument("reactions", metavar="FILE",
                        help="the downloaded data/reactions_am.txt, or the "
                             "solution-phase file with --solution")
    parser.add_argument("--out", metavar="FILE",
                        help="where to write the set (default: reactions.json, or "
                             "solution.json with --solution, beside this script)")
    parser.add_argument("--solution", action="store_true",
                        help="read orcamon's own file: ID, reaction, solvent and "
                             "barrierless per line")
    args = parser.parse_args(argv)
    default = Path(__file__).with_name(
        "solution.json" if args.solution else "reactions.json")
    out = Path(args.out) if args.out else default
    try:
        if args.solution:
            document = convert_solution(Path(args.reactions))
        else:
            document = convert(Path(args.reactions))
    except (ConversionError, OSError) as exc:
        print(f"convert: {exc}", file=sys.stderr)
        return 1
    out.write_text(json.dumps(document, indent=1) + "\n")
    print(f"convert: {len(document['entries'])} entries -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
