"""The build package: RDKit lives here and only here (D3).

`orcamon build` is the one command whose chemistry needs RDKit, an optional
extra (`build = ["rdkit>=2024.3"]`). `orcamon.core` and `orcamon.cli` are
standard library only, so nothing outside this package may import RDKit:
`rdkit_version` imports it inside the function, and the geometry code in
`core.py` imports it (and numpy) at module level -- neither is reached until
`orcamon build` runs.
"""
from __future__ import annotations


class BuildError(ValueError):
    """A build that cannot be made, with the reason as its message."""


def rdkit_version() -> str:
    """The installed RDKit's version, imported only when asked for."""
    import rdkit

    return rdkit.__version__
