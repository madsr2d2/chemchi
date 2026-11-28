"""The chemistry package: RDKit-backed code lives here.

RDKit is a declared dependency (`rdkit>=2024.3`), not an extra. The package
boundary is organizational: parsing, job state and route logic stay plain
Python; this package is where RDKit types and cheminformatics live. `build`
(the fragment placement), `new --smiles`, `pot propose`, `describe` and the structure
report use it.
"""
from __future__ import annotations


class BuildError(ValueError):
    """A build that cannot be made, with the reason as its message."""


def rdkit_version() -> str:
    """The installed RDKit's version, imported only when asked for."""
    import rdkit

    return rdkit.__version__
