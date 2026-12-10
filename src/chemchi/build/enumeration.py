"""Public entry point for Bond-change set enumeration (`build.enumeration`).

Composes the pure enumeration engine (`build.enum_core`) with Relay and
Spectator catalysis (`build.catalysis`) so imports stay strictly one-way.
"""
from __future__ import annotations

from . import catalysis, enum_core
from .enum_core import (  # noqa: F401
    _side,
    _symmetry_key,
    total_charge,
)


def symmetry_images(document) -> dict[int, list[int]]:
    """Every Candidate rank mapped to all symmetry-equivalent ranks."""
    return enum_core.symmetry_images(document)


def products_for(partners, changes) -> list[dict]:
    """Product molecules produced by applying `changes` to `partners`."""
    return enum_core.products_for(partners, changes)


def product_key(candidate: dict,
                expected_elements: dict[str, int]) -> tuple:
    """Canonical product multiset `(smiles, charge, unpaired)` for
    product-graph deduplication, or `()` when products are absent or do not
    conserve the partners' element counts."""
    return enum_core.product_key(candidate, expected_elements)


def enumerate_sets(partners, *, max_form: int = 2, max_break: int = 2,  # noqa: PLR0913
                   max_changes: int = 5, region=None, product=None, charge=None,
                   progress=None, pruned=None, unchanged=None,
                   catalyst: str | None = None, catalysed: list | None = None,
                   given=None, max_heavy_form: int | None = None):
    """Enumerate distinct Bond-change sets for one or two partners, adding
    Relay and Spectator Catalysed Candidates when a catalyst is detected.
    `given`, when not None, is the only sets tried; `max_heavy_form`, when
    not None, is the most formed bonds with no hydrogen at either end."""
    def _add_catalysis(found: dict) -> None:
        cat_label = catalysis.detect_catalyst(partners, explicit=catalyst)
        if cat_label is None:
            return
        cat_entries = catalysis.catalysed_candidates(
            partners, catalyst_label=cat_label, region=region,
            existing_keys=set(found.keys()))
        for index, entry in enumerate(cat_entries):
            found[f"cat:{index}"] = entry
            if catalysed is not None:
                catalysed.append(cat_label)

    return enum_core.enumerate_sets(
        partners, max_form=max_form, max_break=max_break,
        max_changes=max_changes, region=region, product=product,
        charge=charge, progress=progress, pruned=pruned, unchanged=unchanged,
        catalysis_hook=_add_catalysis, given=given,
        max_heavy_form=max_heavy_form)
