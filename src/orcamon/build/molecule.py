"""One RDKit molecule from supplied bonds: the shared constructor (ADR 0058).

orcamon decides what is bonded (`geometry.bonds`, or a set file's pairs), and
RDKit is handed that connectivity rather than perceiving its own: a molecule
built here has exactly the supplied pairs as single bonds, so a migration that
asks RDKit a question about a graph asks it about the graph orcamon reads.
`DetermineConnectivity`, `DetermineBonds` and `DetermineBondOrders` are never
called here; a caller that wants bond orders calls `DetermineBondOrders` on the
returned molecule itself.
"""
from __future__ import annotations

from rdkit import Chem
from rdkit.Geometry import Point3D

from . import BuildError

# RDKit's own elements, 1 to 118, read by atomic number: asking the periodic
# table about a symbol it does not know prints a C++ error to standard error,
# so a symbol is checked against this set before RDKit is handed it.
_ELEMENTS = frozenset(Chem.GetPeriodicTable().GetElementSymbol(number)
                      for number in range(1, 119))


def _checked(symbols, bonds, coordinates) -> list[tuple[int, int]]:
    """The bond pairs as ints, or BuildError for the first thing wrong."""
    for index, symbol in enumerate(symbols):
        if symbol not in _ELEMENTS:
            raise BuildError(f"atom {index}: {symbol!r} is not a chemical element")
    count = len(symbols)
    seen: set[tuple[int, int]] = set()
    pairs: list[tuple[int, int]] = []
    for first, second in bonds:
        first, second = int(first), int(second)
        if not (0 <= first < count and 0 <= second < count):
            raise BuildError(f"bond ({first}, {second}) names an atom outside "
                             f"the {count} given")
        if first == second:
            raise BuildError(f"bond ({first}, {second}) joins an atom to itself")
        key = (min(first, second), max(first, second))
        if key in seen:
            raise BuildError(f"bond ({first}, {second}) is given twice")
        seen.add(key)
        pairs.append((first, second))
    if coordinates is not None and len(coordinates) != count:
        raise BuildError(f"{len(coordinates)} coordinates for {count} atoms")
    return pairs


def supplied_bond_mol(symbols: list[str], bonds: list[tuple[int, int]],
                      coordinates: list[tuple[float, float, float]] | None = None):
    """A fresh unsanitised RDKit molecule of `symbols`, in that order, with the
    `bonds` pairs as single bonds.

    Every atom is explicit (`SetNoImplicit(True)`), so a lone carbon stays C
    with no hydrogen and a hydrogen is only an atom the caller lists. Atoms
    with no bond stay as disconnected fragments. `coordinates`, one `(x, y, z)`
    per atom, become one 3D conformer; without them the molecule has none, and
    no geometry is invented. An empty inventory gives an empty molecule.

    The molecule is not sanitised, so any valence is accepted (five bonds to a
    carbon are kept). What it is initialised for is exactly this: the property
    cache (`UpdatePropertyCache(strict=False)`, so valences and degrees can be
    read) and the ring information (`FastFindRings`, so ring queries work).
    `DetermineBondOrders` needs a conformer (`coordinates`, or one the caller
    adds) and needs nothing more; sanitising, and any perception, are the
    caller's.

    `symbols` and `bonds` are only read. A symbol that is not one of RDKit's
    118 elements (checked before RDKit sees it, since RDKit prints a C++
    error for an unknown one), a bond index out of range, a bond from an atom
    to itself, a bond given twice (in either orientation) or coordinates that
    do not match the atoms raise `BuildError` naming the problem.
    """
    pairs = _checked(symbols, bonds, coordinates)
    count = len(symbols)

    rw = Chem.RWMol()
    for symbol in symbols:
        atom = Chem.Atom(symbol)
        atom.SetNoImplicit(True)
        rw.AddAtom(atom)
    for first, second in pairs:
        rw.AddBond(first, second, Chem.BondType.SINGLE)
    mol = rw.GetMol()
    if coordinates is not None:
        conformer = Chem.Conformer(count)
        conformer.Set3D(True)
        for index, (x, y, z) in enumerate(coordinates):
            conformer.SetAtomPosition(index, Point3D(float(x), float(y), float(z)))
        mol.AddConformer(conformer, assignId=True)
    mol.UpdatePropertyCache(strict=False)
    Chem.FastFindRings(mol)
    return mol
