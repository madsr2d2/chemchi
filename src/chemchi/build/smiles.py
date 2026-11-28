"""`chemchi new --smiles`: a checked job's geometry from a SMILES.

The SMILES is the agent's statement of the molecule: the protonation state,
the tautomer and the stereochemistry are in the string, so the charge and the
multiplicity are read from the structure rather than guessed. The SMILES is
parsed with its explicit hydrogens kept (`removeHs = False`), so the atom
order is the written `.xyz`'s order and a later `describe` reads the same order.
ETKDGv3 embeds one conformer with a fixed seed and a force field cleans it up;
the structure is meant to be recognisable, not to be the lowest conformer,
because CREST searches the conformers afterwards.

What the SMILES cannot state is refused rather than guessed: an atom map, a
second molecule, an unassigned stereocentre, an unassigned stereo double bond,
a charge that disagrees with `--charge`, and more than two radical electrons
without `--mult`. A `--mult` that disagrees is used, with a warning, so that
triplet O2 can be written `O=O`. A tautomer RDKit prefers is reported, and
axial stereo SMILES cannot write is a warning.

RDKit is imported at module level: only `chemchi new --smiles` imports this
module, which keeps RDKit out of the CLI's startup.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from rdkit import Chem, rdBase
from rdkit.Chem import rdMolDescriptors
from rdkit.Chem.MolStandardize import rdMolStandardize

from . import BuildError, rdkit_version
from .embed import embed_and_relax

# The one fixed ETKDG seed. The same SMILES gives the same geometry, and the
# seed is written on the Provenance line.
SEED = 42

# The clean-up's iteration limit: `new --smiles` only needs a recognisable
# structure, and the conformer search comes later.
MAX_ITERS = 200

# RDKit's log lines begin with a wall-clock time; the refusal quotes what
# RDKit said about the SMILES, not the time it said it.
_LOG_TIME_RE = re.compile(r"^\[\d{2}:\d{2}:\d{2}\]\s*")


@dataclass
class Molecule:
    """What `new --smiles` made: the geometry and the facts about it that the
    Provenance line and `--json` report."""
    atoms: list
    smiles: str
    canonical: str
    formula: str
    charge: int
    mult: int
    force_field: str
    tautomer: str | None
    stereo: list
    warnings: list

    def provenance(self) -> str:
        """The `new:` Provenance line's own text, after `chemchi new: `: the
        SMILES verbatim, its canonical form, RDKit's version, the seed and the
        force field."""
        return (f"smiles {self.smiles} · canonical {self.canonical} · "
                f"RDKit {rdkit_version()} · seed {SEED} · {self.force_field}")

    def document(self) -> dict:
        """The `--json` document's `molecule`."""
        return {
            "smiles": self.smiles,
            "canonical": self.canonical,
            "formula": self.formula,
            "charge": self.charge,
            "mult": self.mult,
            "force_field": self.force_field,
            "tautomer": self.tautomer,
            "stereo": [dict(entry) for entry in self.stereo],
        }


class _Recorder(logging.Handler):
    """Collects the messages RDKit logs while it parses."""

    def __init__(self):
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record) -> None:
        self.messages.append(record.getMessage())


def _parse(text: str) -> Chem.Mol:
    """The SMILES as a molecule with its explicit hydrogens kept. RDKit's own
    parse error becomes the refusal's message."""
    params = Chem.SmilesParserParams()
    params.removeHs = False
    recorder = _Recorder()
    logger = logging.getLogger("rdkit")
    level, propagate = logger.level, logger.propagate
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    logger.addHandler(recorder)
    rdBase.LogToPythonLogger()
    try:
        mol = Chem.MolFromSmiles(text, params)
    finally:
        rdBase.LogToCppStreams()
        logger.removeHandler(recorder)
        logger.setLevel(level)
        logger.propagate = propagate
    if mol is None:
        message = _LOG_TIME_RE.sub("", recorder.messages[-1]) if recorder.messages \
            else "RDKit could not read it"
        raise BuildError(f"{text} is not a SMILES: {message}")
    if mol.GetNumAtoms() == 0:
        raise BuildError(f"{text} is not a molecule: the SMILES has no atoms")
    return mol


def _refuse_an_atom_map(mol: Chem.Mol) -> None:
    """A mapped atom is refused: a mapped bracket atom carries only the
    hydrogens written in it, so `[C:1]` is a bare carbon, not the CH3 the
    writer of the map meant (measured)."""
    mapped = [a for a in mol.GetAtoms() if a.GetAtomMapNum()]
    if not mapped:
        return
    named = ", ".join(f"atom {a.GetIdx()} ({a.GetSymbol()})" for a in mapped)
    raise BuildError(f"the SMILES carries an atom map on {named}: a mapped bracket atom "
                     "carries only the hydrogens written in it, so drop the map")


def _ends_unsymmetric(mol_h: Chem.Mol, ranks: list[int], chain: list[int]) -> bool:
    """Whether both ends of a cumulated double-bond chain hold two distinct
    substituents (the requirement for axial stereo in an even cumulene)."""
    for end_idx, inward in ((chain[0], chain[1]), (chain[-1], chain[-2])):
        subs = [n.GetIdx() for n in mol_h.GetAtomWithIdx(end_idx).GetNeighbors()
                if n.GetIdx() != inward]
        if len(subs) != 2 or ranks[subs[0]] == ranks[subs[1]]:
            return False
    return True


def _walk_double_chain(start: int, nxt: int, internal: set[int],
                       double_adj: dict[int, list[int]],
                       visited_edges: set[tuple[int, int]]) -> list[int]:
    chain = [start, nxt]
    visited_edges.add((min(start, nxt), max(start, nxt)))
    while chain[-1] in internal:
        prev, cur = chain[-2], chain[-1]
        other = next(n for n in double_adj[cur] if n != prev)
        edge = (min(cur, other), max(cur, other))
        if edge in visited_edges:
            break
        visited_edges.add(edge)
        chain.append(other)
    return chain


def _axial_cumulene_atoms(mol: Chem.Mol) -> set[int]:
    """Atoms belonging to an even-length cumulated double-bond chain (such as an
    allene `C=C=C`) whose two ends each carry two distinguishable substituents.
    Computed directly from the bond graph and canonical ranks rather than
    relying on `FindPotentialStereo` emitting `Bond_Double` for cumulated
    bonds, which changed across RDKit releases."""
    mol_h = Chem.AddHs(mol)
    ranks = list(Chem.CanonicalRankAtoms(mol_h, breakTies=False))
    double_adj: dict[int, list[int]] = {}
    for bond in mol.GetBonds():
        if bond.GetBondType() == Chem.BondType.DOUBLE:
            u, v = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
            double_adj.setdefault(u, []).append(v)
            double_adj.setdefault(v, []).append(u)
    internal = {idx for idx, nbrs in double_adj.items()
                if len(nbrs) == 2 and mol_h.GetAtomWithIdx(idx).GetDegree() == 2}
    if not internal:
        return set()
    axial: set[int] = set()
    visited_edges: set[tuple[int, int]] = set()
    for start, nbrs in double_adj.items():
        if start in internal:
            continue
        for nxt in nbrs:
            edge = (min(start, nxt), max(start, nxt))
            if nxt not in internal or edge in visited_edges:
                continue
            chain = _walk_double_chain(start, nxt, internal, double_adj, visited_edges)
            if (len(chain) - 1) % 2 == 0 and _ends_unsymmetric(mol_h, ranks, chain):
                axial.update(chain)
    return axial


def _stereo(mol: Chem.Mol) -> tuple[list, list, list, list[str]]:  # noqa: C901
    """The assigned stereo, the centres and double bonds to check after the
    embedding, and the axial-stereo warnings.

    `Chem.FindPotentialStereo` names every centre and double bond that could
    carry stereo. An unspecified one is refused, naming its atoms: SMILES is
    where the choice lives. Two double bonds that share an atom are cumulated,
    which is an allene's axial stereo that SMILES cannot write, so it is a
    warning rather than a refusal. A centre with no R/S label, as RDKit gives
    for a symmetrically substituted ring, is accepted and left out of the
    reported stereo.
    """
    Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
    entries: list = []
    centres: list = []
    bonds: list = []
    axial: set[int] = _axial_cumulene_atoms(mol)
    unassigned: list = []
    for info in Chem.FindPotentialStereo(mol):
        if info.type == Chem.StereoType.Atom_Tetrahedral:
            atom = mol.GetAtomWithIdx(info.centeredOn)
            if not info.specified:
                unassigned.append(f"atom {atom.GetIdx()} ({atom.GetSymbol()})")
                continue
            label = atom.GetProp("_CIPCode") if atom.HasProp("_CIPCode") else None
            centres.append((info.centeredOn, label))
            if label is not None:
                entries.append({"atoms": [atom.GetIdx()], "label": label})
        elif info.type == Chem.StereoType.Bond_Double:
            bond = mol.GetBondWithIdx(info.centeredOn)
            if _cumulated(bond):
                continue
            if not info.specified:
                unassigned.append(_bond_name(bond))
                continue
            label = _ez(bond)
            bonds.append((info.centeredOn, label))
            if label is not None:
                entries.append({"atoms": [bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()],
                                "label": label})
    warnings: list[str] = []
    if axial:
        named = ", ".join(f"atom {i} ({mol.GetAtomWithIdx(i).GetSymbol()})" for i in sorted(axial))
        warnings.append(f"the SMILES has cumulated double bonds ({named}): SMILES cannot "
                        "name axial stereo, so the geometry's is not checked")
    if unassigned:
        raise BuildError("the SMILES leaves " + ", ".join(unassigned)
                         + " with no stereo assignation: write @ or @@ on a centre, "
                         "and / or \\ on a double bond")
    return entries, centres, bonds, warnings


def _cumulated(bond: Chem.Bond) -> bool:
    """Whether `bond` is one of two or more double bonds sharing an atom,
    which is an allene's axis rather than an E/Z choice."""
    for atom in (bond.GetBeginAtom(), bond.GetEndAtom()):
        doubles = sum(1 for other in atom.GetBonds()
                      if other.GetBondType() == Chem.BondType.DOUBLE)
        if doubles > 1:
            return True
    return False


def _bond_name(bond: Chem.Bond) -> str:
    """A double bond named by both atoms and their elements."""
    begin, end = bond.GetBeginAtom(), bond.GetEndAtom()
    return (f"the double bond between atom {begin.GetIdx()} ({begin.GetSymbol()}) "
            f"and atom {end.GetIdx()} ({end.GetSymbol()})")


def _ez(bond: Chem.Bond) -> str | None:
    """The bond's E/Z label, or None when RDKit gives it none."""
    if bond.GetStereo() == Chem.BondStereo.STEREOE:
        return "E"
    if bond.GetStereo() == Chem.BondStereo.STEREOZ:
        return "Z"
    return None


def _cip(atom: Chem.Atom) -> str | None:
    """The atom's R/S label, or None when RDKit gives it none."""
    return atom.GetProp("_CIPCode") if atom.HasProp("_CIPCode") else None


def _check_embedded_stereo(mol: Chem.Mol, centres: list, bonds: list) -> None:
    """Refuse a geometry whose stereo RDKit reads back differently from the
    SMILES. Only a label the SMILES gave is compared: a centre or bond RDKit
    names on neither side is accepted."""
    Chem.AssignStereochemistryFrom3D(mol)
    for index, expected in centres:
        atom = mol.GetAtomWithIdx(index)
        found = _cip(atom)
        if expected is not None and found != expected:
            raise BuildError(f"the embedded geometry gives atom {index} ({atom.GetSymbol()}) "
                             f"the stereo label {found}, not {expected}: the SMILES's "
                             "stereochemistry did not survive the embedding")
    for index, expected in bonds:
        bond = mol.GetBondWithIdx(index)
        found = _ez(bond)
        if expected is not None and found != expected:
            raise BuildError(f"the embedded geometry gives {_bond_name(bond)} the label "
                             f"{found}, not {expected}: the SMILES's stereochemistry "
                             "did not survive the embedding")


def _canonical_tautomer(mol: Chem.Mol) -> str | None:
    """RDKit's canonical tautomer, or None when it is the input's own.

    The two cleanup flags keep stereo: with RDKit's defaults every stereocentre
    that can tautomerise is stripped, so every amino acid would be reported as
    a different tautomer (measured). Both sides are canonicalised before the
    comparison.
    """
    params = rdMolStandardize.CleanupParameters()
    params.tautomerRemoveSp3Stereo = False
    params.tautomerRemoveBondStereo = False
    enumerator = rdMolStandardize.TautomerEnumerator(params)
    # The enumerator moves implicit hydrogens: given a molecule with explicit
    # ones, it returns a tautomer whose moved hydrogen is still written on the
    # atom that lost the bond, so its SMILES has a three-valent oxygen
    # (measured). Removing every explicit hydrogen, isotopes included, before
    # the comparison keeps both sides on implicit counts (a deuterated enol
    # otherwise keeps its deuterium on the oxygen).
    implicit = Chem.RemoveAllHs(mol)
    canonical = enumerator.Canonicalize(implicit)
    ours = Chem.MolToSmiles(implicit)
    theirs = Chem.MolToSmiles(canonical)
    return None if theirs == ours else theirs


def prepare(text: str, charge: int | None, mult: int | None) -> Molecule:
    """The molecule a SMILES describes: its atoms, charge, multiplicity,
    force field, tautomer and assigned stereo, or a `BuildError` naming what
    the SMILES cannot state.

    `charge` and `mult` are the command line's `--charge` and `--mult`, or
    None. A disagreeing `--charge` is refused; a disagreeing `--mult` is used
    with a warning.
    """
    mol = _parse(text)
    fragments = len(Chem.GetMolFrags(mol))
    if fragments > 1:
        raise BuildError(f"the SMILES describes {fragments} molecules: give one molecule "
                         "per job, because each partner is its own job")
    _refuse_an_atom_map(mol)

    formal = Chem.GetFormalCharge(mol)
    if charge is not None and charge != formal:
        raise BuildError(f"--charge {charge} disagrees with the SMILES's charge {formal}: "
                         "drop --charge, or give the charge the molecule has")
    radicals = sum(atom.GetNumRadicalElectrons() for atom in mol.GetAtoms())
    smi_mult = radicals + 1 if radicals else 1
    warnings: list[str] = []
    if mult is None:
        if radicals > 2:
            raise BuildError(f"the SMILES has {radicals} radical electrons, so multiplicity "
                             f"{smi_mult}: give --mult, because more than 2 radical electrons "
                             "is almost always a bracket written without its hydrogens")
        mult = smi_mult
    elif mult != smi_mult:
        warnings.append(f"--mult {mult} disagrees with the SMILES's multiplicity {smi_mult}: "
                        f"using {mult}")

    stereo, centres, bonds, stereo_warnings = _stereo(mol)
    warnings += stereo_warnings
    tautomer = _canonical_tautomer(mol)
    canonical = Chem.MolToSmiles(Chem.RemoveHs(mol))

    mol = Chem.AddHs(mol)
    mol, field, relax_warnings = embed_and_relax(
        mol, conformers=1, seed=SEED, max_iters=MAX_ITERS, allow_uff=True)
    warnings += relax_warnings
    _check_embedded_stereo(mol, centres, bonds)

    conf = mol.GetConformer()
    atoms = []
    for atom in mol.GetAtoms():
        position = conf.GetAtomPosition(atom.GetIdx())
        atoms.append((atom.GetSymbol(), position.x, position.y, position.z))
    return Molecule(
        atoms=atoms,
        smiles=text,
        canonical=canonical,
        formula=rdMolDescriptors.CalcMolFormula(mol),
        charge=formal,
        mult=mult,
        force_field=field,
        tautomer=tautomer,
        stereo=stereo,
        warnings=warnings,
    )


def without_hydrogens(smiles: str) -> str:
    """`smiles` canonical with its hydrogens implicit, as a person writes it
    (`[H]OC([H])([H])[H]` -> `CO`); the text unchanged when RDKit cannot read
    it."""
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return smiles
    return Chem.MolToSmiles(Chem.RemoveHs(mol))
