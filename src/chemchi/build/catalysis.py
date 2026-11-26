"""Catalysed Candidates for two-partner explorations: Relay (proton shuttle)
and Spectator (H-bonded intramolecular substrate rearrangements).

A Catalysed Candidate leaves the catalyst partner's net bond graph unchanged:
- **Relay**: expands a substrate 1-H transfer (`H: donor -> acceptor`) into a
  concerted 2-H shuttle through a protic `X-H` or 1,3-bifunctional `Y=Z-X-H`
  motif on the catalyst (`X, Y in {O, N, S}`).
- **Spectator**: keeps compact polar intramolecular substrate steps (1-bond
  polar ring closures and neutral 2-form/1-break polar rearrangements) so the
  route docks the catalyst as an H-bond spectator at the reacting site.

Auto-enabled when one partner is a small protic shuttle (`<= AUTO_MAX_HEAVY`
heavy atoms with an `X-H` group) and the other is a larger substrate, or
explicitly selected via `--catalyst A|B` (and disabled via `--catalyst none`).
"""
from __future__ import annotations

from dataclasses import dataclass

from ..core import bondset, graph as graphs
from ..core.candidates import charge_separation

AUTO_MAX_HEAVY = 6
_MIN_AUTO_SUBSTRATE_HEAVY = 3
_PROTIC_ELEMENTS = frozenset({"O", "N", "S"})
_HETERO_ELEMENTS = frozenset({"O", "N", "S", "P", "B", "F", "Cl", "Br", "I"})
_BIFUNC_CENTERS = frozenset({"C", "S", "P"})


def _heavy_count(partner: dict) -> int:
    return sum(1 for element in partner["elements"] if element != "H")


def _adjacency(partner: dict) -> dict[int, list[int]]:
    adj: dict[int, list[int]] = {i: [] for i in range(len(partner["elements"]))}
    for first, second in partner["bonds"]:
        adj[first].append(second)
        adj[second].append(first)
    return adj


def _partner_orbits(partner: dict) -> list[int]:
    return graphs.orbits(graphs.graph(
        partner["elements"],
        [(first, second, "") for first, second in partner["bonds"]]))


def protic_xh_sites(partner: dict) -> list[tuple[int, int]]:
    """Symmetry-distinct `(X, H)` protic sites (`X in {O, N, S}`) on `partner`."""
    elements = partner["elements"]
    adj = _adjacency(partner)
    orbits = _partner_orbits(partner)
    seen: set[tuple[int, int]] = set()
    found: list[tuple[int, int]] = []
    for index, element in enumerate(elements):
        if element not in _PROTIC_ELEMENTS:
            continue
        for neighbour in adj[index]:
            if elements[neighbour] != "H":
                continue
            key = (orbits[index], orbits[neighbour])
            if key not in seen:
                seen.add(key)
                found.append((index, neighbour))
    return found


def bifunctional_13_sites(partner: dict) -> list[tuple[int, int, int]]:
    """Symmetry-distinct `(Y_acc, X_don, H)` 1,3-bifunctional relay motifs
    (`Y=Z-X-H`, e.g. carboxylic acid or amide) on `partner`."""
    elements = partner["elements"]
    adj = _adjacency(partner)
    orbits = _partner_orbits(partner)
    seen: set[tuple[int, int, int]] = set()
    found: list[tuple[int, int, int]] = []
    for x_atom, h_atom in protic_xh_sites(partner):
        for center in adj[x_atom]:
            if elements[center] not in _BIFUNC_CENTERS:
                continue
            for y_atom in adj[center]:
                if (y_atom == x_atom or elements[y_atom] not in _PROTIC_ELEMENTS
                        or len(adj[y_atom]) != 1):
                    continue
                key = (orbits[y_atom], orbits[x_atom], orbits[h_atom])
                if key not in seen:
                    seen.add(key)
                    found.append((y_atom, x_atom, h_atom))
    return found


def detect_catalyst(partners: list, explicit: str | None = None) -> str | None:
    """Which partner acts as catalyst (`'A'` or `'B'`), or None.

    `explicit='none'` disables catalysis; `explicit='A'|'B'` forces that
    partner; `explicit=None` auto-enables for a small protic shuttle paired
    with a larger substrate (`>= 3` heavy atoms).
    """
    if len(partners) != 2:
        return None
    if explicit is not None:
        token = explicit.strip().lower()
        if token == "none":
            return None
        chosen = token.upper()
        labels = {partner["label"] for partner in partners}
        if chosen not in labels:
            raise ValueError(
                f"unknown catalyst partner {explicit!r}: expected A, B or none")
        return chosen
    qualifies = [
        partner for partner in partners
        if _heavy_count(partner) <= AUTO_MAX_HEAVY and protic_xh_sites(partner)
    ]
    if not qualifies:
        return None
    if len(qualifies) == 1:
        cat = qualifies[0]
        sub = next(p for p in partners if p["label"] != cat["label"])
        return cat["label"] if _heavy_count(sub) >= _MIN_AUTO_SUBSTRATE_HEAVY else None
    # Both qualify (e.g. H2O + AcOH): pick the strictly smaller partner if the
    # larger one is big enough to host intramolecular chemistry.
    ordered = sorted(partners, key=_heavy_count)
    if (_heavy_count(ordered[0]) < _heavy_count(ordered[1])
            and _heavy_count(ordered[1]) >= _MIN_AUTO_SUBSTRATE_HEAVY):
        return ordered[0]["label"]
    return None


def substrate_reactive_atoms(partner: dict,
                             region: list | tuple | None = None) -> list[tuple[str, int]]:
    """Heavy atoms of `partner` eligible for catalysed substrate steps.

    Respects `region` when given; otherwise selects heteroatoms, unsaturated
    carbons (degree < 4), and alpha-C-H carbons adjacent to either.
    """
    label = partner["label"]
    if region is not None:
        return [(lbl, idx) for lbl, idx in region if lbl == label]
    elements = partner["elements"]
    adj = _adjacency(partner)
    core: set[int] = set()
    for index, element in enumerate(elements):
        if element == "H":
            continue
        if element in _HETERO_ELEMENTS or (element == "C" and len(adj[index]) < 4):
            core.add(index)
    reactive = set(core)
    for index, element in enumerate(elements):
        if element != "C" or index in reactive:
            continue
        has_h = any(elements[nb] == "H" for nb in adj[index])
        if has_h and any(nb in core for nb in adj[index]):
            reactive.add(index)
    return [(label, index) for index in sorted(reactive)]


def _polar_ring_bond(partner: dict, pair: tuple[int, int]) -> bool:
    """Whether `pair` joins a nucleophilic heteroatom (`O/N/S`) to an
    unsaturated carbon (degree < 4) in `partner`."""
    elements = partner["elements"]
    adj = _adjacency(partner)
    first, second = pair
    for hetero, carbon in ((first, second), (second, first)):
        if (elements[hetero] in _PROTIC_ELEMENTS
                and elements[carbon] == "C" and len(adj[carbon]) < 4):
            return True
    return False


def _hetero_bond(partner: dict, pair: tuple[int, int]) -> bool:
    elements = partner["elements"]
    return (elements[pair[0]] in _PROTIC_ELEMENTS
            or elements[pair[1]] in _PROTIC_ELEMENTS)


def _single_h_transfer(partner: dict, candidate: dict) -> tuple[int, int, int] | None:
    """If `candidate` is a single H transfer to a heteroatom acceptor, return
    `(h_idx, donor_idx, acceptor_idx)` in `partner`'s numbering, else None."""
    changes = candidate.get("changes") or []
    formed = [c["atoms"] for c in changes if c["kind"] == graphs.FORMED]
    broken = [c["atoms"] for c in changes if c["kind"] == graphs.BROKEN]
    if len(formed) != 1 or len(broken) != 1:
        return None
    elements = partner["elements"]
    f_pair = (formed[0][0][1], formed[0][1][1])
    b_pair = (broken[0][0][1], broken[0][1][1])
    shared = set(f_pair) & set(b_pair)
    if len(shared) != 1:
        return None
    h_idx = next(iter(shared))
    if elements[h_idx] != "H":
        return None
    acceptor = f_pair[1] if f_pair[0] == h_idx else f_pair[0]
    donor = b_pair[1] if b_pair[0] == h_idx else b_pair[0]
    if elements[acceptor] not in _PROTIC_ELEMENTS:
        return None
    return h_idx, donor, acceptor


def _relay_shuttles(catalyst: dict) -> list[tuple[int, int, int]]:
    """`(cat_acc, cat_don, cat_h)` relay motifs on `catalyst`: 1-atom `X-H`
    followed by 1,3-bifunctional `Y=Z-X-H`."""
    shuttles = [(x, x, h) for x, h in protic_xh_sites(catalyst)]
    shuttles.extend(bifunctional_13_sites(catalyst))
    return shuttles


def _make_change(kind: str, pair: tuple[int, int], names: dict,
                 orbits: dict) -> dict:
    atoms = sorted((names[pos] for pos in pair), key=lambda a: (a[0], a[1]))
    return {
        "atoms": [[label, index] for label, index in atoms],
        "classes": [orbits[label][index] for label, index in atoms],
        "kind": kind,
    }


@dataclass(frozen=True)
class _Context:
    partners: list
    catalyst: dict
    substrate: dict
    cat_products: list
    sub_base_sep: int
    labels: list
    before: set
    number: dict
    orbits: dict
    names: dict


def _build_entry(ctx: _Context, formed: list[tuple[int, int]],
                 broken: list[tuple[int, int]], products: list) -> dict:
    formed_changes = sorted(
        (_make_change(graphs.FORMED, pair, ctx.names, ctx.orbits)
         for pair in formed),
        key=bondset.change_key)
    broken_changes = sorted(
        (_make_change(graphs.BROKEN, pair, ctx.names, ctx.orbits)
         for pair in broken),
        key=bondset.change_key)
    provisional = {
        "schema": bondset.SCHEMA,
        "partners": ctx.partners,
        "changes": formed_changes + broken_changes,
        "source": {"kind": "enumeration", "value": ""},
        "resolved": None,
    }
    between = [c for c in formed_changes if c["atoms"][0][0] != c["atoms"][1][0]]
    if between:
        chosen = bondset.chosen_change(provisional)
        ordered = (formed_changes[chosen:chosen + 1]
                   + formed_changes[:chosen]
                   + formed_changes[chosen + 1:] + broken_changes)
    elif formed_changes:
        elements = {p["label"]: p["elements"] for p in ctx.partners}
        heavy = [c for c in formed_changes
                 if "H" not in (elements[c["atoms"][0][0]][c["atoms"][0][1]],
                                elements[c["atoms"][1][0]][c["atoms"][1][1]])]
        chosen = formed_changes.index((heavy or formed_changes)[0])
        ordered = (formed_changes[chosen:] + formed_changes[:chosen]
                   + broken_changes)
    else:
        ordered = list(broken_changes)
    return {"changes": ordered, "products": products}


def _spectator_accept(substrate: dict, candidate: dict,
                      sub_base_sep: int) -> bool:
    """Whether an intramolecular substrate Candidate belongs in the compact
    Spectator pool: a 1-bond polar ring closure, or a neutral 2-form/1-break
    polar rearrangement."""
    changes = candidate.get("changes") or []
    formed = [(c["atoms"][0][1], c["atoms"][1][1])
              for c in changes if c["kind"] == graphs.FORMED]
    broken = [(c["atoms"][0][1], c["atoms"][1][1])
              for c in changes if c["kind"] == graphs.BROKEN]
    if len(formed) == 1 and len(broken) == 0:
        return _polar_ring_bond(substrate, formed[0])
    if len(formed) == 2 and len(broken) == 1:
        products = candidate.get("products") or []
        if any((p.get("unpaired") or 0) > 0 for p in products):
            return False
        sep = sum(charge_separation(p.get("smiles") or "") for p in products)
        if sep > sub_base_sep:
            return False
        return (any(_polar_ring_bond(substrate, pair) for pair in formed)
                and _hetero_bond(substrate, broken[0]))
    return False


def _record_entry(ctx: _Context, seen: set[str], results: list[dict],
                  spec: tuple[list, list, list]) -> None:
    from . import enumeration

    formed_pairs, broken_pairs, sub_prods = spec
    after = (ctx.before - set(broken_pairs)) | set(formed_pairs)
    key = enumeration._symmetry_key(ctx.labels, ctx.before, after)
    if key in seen:
        return
    seen.add(key)
    results.append(_build_entry(
        ctx, formed_pairs, broken_pairs, [*sub_prods, *ctx.cat_products]))


def _add_relay(ctx: _Context, sub_region: list, sub_charge: int,
               seen: set[str], results: list[dict]) -> None:
    from . import enumeration

    shuttles = _relay_shuttles(ctx.catalyst)
    if not shuttles:
        return
    h_cands = enumeration.enumerate_sets(
        [ctx.substrate], max_form=1, max_break=1, max_changes=2,
        region=sub_region, charge=sub_charge, catalyst="none")
    cat_lbl = ctx.catalyst["label"]
    sub_lbl = ctx.substrate["label"]
    for cand in h_cands:
        ht = _single_h_transfer(ctx.substrate, cand)
        if ht is None:
            continue
        sub_h, sub_don, sub_acc = ht
        for cat_acc, cat_don, cat_h in shuttles:
            f_pairs = [
                tuple(sorted((ctx.number[(cat_lbl, cat_acc)],
                              ctx.number[(sub_lbl, sub_h)]))),
                tuple(sorted((ctx.number[(cat_lbl, cat_h)],
                              ctx.number[(sub_lbl, sub_acc)]))),
            ]
            b_pairs = [
                tuple(sorted((ctx.number[(sub_lbl, sub_don)],
                              ctx.number[(sub_lbl, sub_h)]))),
                tuple(sorted((ctx.number[(cat_lbl, cat_don)],
                              ctx.number[(cat_lbl, cat_h)]))),
            ]
            _record_entry(ctx, seen, results, (f_pairs, b_pairs, cand["products"]))


def _add_spectator(ctx: _Context, sub_region: list, sub_charge: int,
                   seen: set[str], results: list[dict]) -> None:
    from . import enumeration

    has_hbond = bool(protic_xh_sites(ctx.catalyst)
                     or any(el in _PROTIC_ELEMENTS
                            for el in ctx.catalyst["elements"]))
    if not has_hbond:
        return
    spec_cands = enumeration.enumerate_sets(
        [ctx.substrate], max_form=2, max_break=1, max_changes=3,
        region=sub_region, charge=sub_charge, catalyst="none")
    sub_lbl = ctx.substrate["label"]
    for cand in spec_cands:
        if not _spectator_accept(ctx.substrate, cand, ctx.sub_base_sep):
            continue
        f_pairs = [
            tuple(sorted((ctx.number[(sub_lbl, c["atoms"][0][1])],
                          ctx.number[(sub_lbl, c["atoms"][1][1])])))
            for c in cand["changes"] if c["kind"] == graphs.FORMED
        ]
        b_pairs = [
            tuple(sorted((ctx.number[(sub_lbl, c["atoms"][0][1])],
                          ctx.number[(sub_lbl, c["atoms"][1][1])])))
            for c in cand["changes"] if c["kind"] == graphs.BROKEN
        ]
        _record_entry(ctx, seen, results, (f_pairs, b_pairs, cand["products"]))


def catalysed_candidates(partners: list, *, catalyst_label: str,
                         region=None,
                         existing_keys: set[str] | None = None) -> list[dict]:
    """Generate Relay and Spectator Catalysed Candidates for a two-partner
    system, deduplicated by full-pair symmetry against `existing_keys`."""
    from . import enumeration

    catalyst = next(p for p in partners if p["label"] == catalyst_label)
    substrate = next(p for p in partners if p["label"] != catalyst_label)
    sub_region = substrate_reactive_atoms(substrate, region)
    if not sub_region:
        return []
    sub_charge = enumeration.total_charge([substrate])
    cat_charge = enumeration.total_charge([catalyst])
    cat_products = enumeration._products(
        catalyst["elements"],
        sorted(tuple(sorted(pair)) for pair in catalyst["bonds"]),
        cat_charge)
    if not cat_products:
        return []
    sub_base_sep = enumeration._partner_separation(
        substrate["elements"],
        {tuple(sorted(pair)) for pair in substrate["bonds"]},
        sub_charge)
    labels, _side_of, before, number = enumeration._side(partners)
    ctx = _Context(
        partners=partners, catalyst=catalyst, substrate=substrate,
        cat_products=cat_products, sub_base_sep=sub_base_sep,
        labels=labels, before=before, number=number,
        orbits=enumeration._orbits(partners),
        names={pos: atom for atom, pos in number.items()},
    )
    seen: set[str] = set(existing_keys or ())
    results: list[dict] = []
    _add_relay(ctx, sub_region, sub_charge, seen, results)
    _add_spectator(ctx, sub_region, sub_charge, seen, results)
    return results
