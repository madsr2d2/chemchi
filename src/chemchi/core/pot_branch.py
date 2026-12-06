"""Branch a new step partner from a verified species in a pot (`chemchi pot branch`).

Extracts a species' best geometry (optionally stripping spectator fragments
such as solvent or reagents), writes a partner job draft under
`<STEP>/partners/<PARTNER>/` with provenance pointing back to the source
geometry, and records the corresponding preparation edge in `pot.json`.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..build import BuildError
from . import draft, geometry, selection
from . import pot_frontier as pfrontier
from . import pot_manifest as pmanifest
from . import pot_species as exspecies
from .pot_graph import LayerKey, PotGraph, SpeciesNode
from .pot_manifest import POT_SCHEMA, PotError, PrepEdge
from .pot_shared import STEP_FILE, dir_lock

BRANCH_EDGE_KINDS = ("add_partner", "drop_fragment")


@dataclass(frozen=True)
class BranchOptions:
    """Options controlling partner extraction and prep-edge recording."""

    partner: str = "A"
    strip_spectators: bool = False
    charge: int | None = None
    mult: int | None = None
    keywords: str = "! XTB Opt"
    kind: str | None = None
    reason: str = ""


def _validate_partner(partner: str) -> str:
    clean = partner.strip()
    if not clean or "/" in clean or "\\" in clean or clean in (".", ".."):
        raise PotError(f"invalid --partner name {partner!r}")
    return clean


def _find_species(graph: PotGraph, species_id: str) -> tuple[LayerKey, SpeciesNode]:
    for lkey, layer in graph.layers.items():
        node = layer.nodes.get(species_id)
        if node is not None:
            if not node.geometry:
                raise PotError(f"{species_id}: species has no geometry file")
            return lkey, node
    raise PotError(
        f"{species_id}: species id not found in any step layer of this pot")


def _spectator_keys(spectator_smiles: dict[str, str]) -> dict[tuple, int | None]:
    """Map canonical connectivity key -> formal charge (`None` if ambiguous)
    for each spectator species."""
    from ..build import structure

    keys: dict[tuple, int | None] = {}
    for smi in spectator_smiles:
        try:
            elements, bonds, charge, _mult, _canonical = structure.smiles_species(smi)
        except BuildError:
            continue
        sp = exspecies.species_of(elements, bonds)
        if sp is not None and len(sp.molecules) == 1:
            key = exspecies.canonical_molecule_key(*sp.molecules[0])
            if key not in keys:
                keys[key] = charge
            elif keys[key] != charge:
                keys[key] = None
    return keys


def _strip_spectator_atoms(
    atoms: list,
    spectator_keys: dict[tuple, int | None],
    species_id: str,
) -> tuple[list, list[str], int | None]:
    """Remove connected components matching `spectator_keys` from `atoms`.
    Returns `(kept_atoms, stripped_formulas, stripped_charge)` where
    `stripped_charge` is `None` if any stripped spectator's charge is ambiguous."""
    elements = [atom[0] for atom in atoms]
    pairs = geometry.bonds(atoms)
    kept_indices: list[int] = []
    stripped: list[str] = []
    stripped_charge: int | None = 0
    for component in exspecies.component_atoms(elements, pairs):
        key = exspecies.canonical_molecule_key(
            *exspecies.component_molecule(elements, pairs, component))
        if key in spectator_keys:
            stripped.append(selection.formula(atoms, component))
            comp_charge = spectator_keys[key]
            if comp_charge is None:
                stripped_charge = None
            elif stripped_charge is not None:
                stripped_charge += comp_charge
        else:
            kept_indices.extend(component)
    if not kept_indices:
        raise PotError(f"{species_id}: stripping spectators leaves no atoms")
    kept_indices.sort()
    return [atoms[idx] for idx in kept_indices], stripped, stripped_charge


def _resolve_branch_charge(
    options: BranchOptions,
    node: SpeciesNode,
    stripped: list[str],
    stripped_charge: int | None,
) -> int:
    if options.charge is not None:
        return options.charge
    if stripped and stripped_charge is None:
        raise PotError(
            f"{node.id}: stripped spectator charge is ambiguous; pass --charge")
    base_charge = node.charge if node.charge is not None else 0
    return base_charge - (stripped_charge or 0)


def _record_branch_edge(pot_path: Path, edge: PrepEdge) -> tuple[str, bool]:
    """Atomically append `edge` to `pot.json` if not already present."""
    with dir_lock(pot_path):
        manifest = pmanifest.read_manifest(pot_path)
        seen = {existing.key() for existing in manifest.prep_edges}
        added = edge.key() not in seen
        if added:
            manifest.prep_edges.append(edge)
            pmanifest.write_manifest(pot_path, manifest)
        return manifest.name, added


def branch_species(
    pot_dir: Path | str,
    root: Path | str,
    species_id: str,
    step: str,
    options: BranchOptions,
) -> dict:
    """Extract `species_id` from `pot_dir` into `<step>/partners/<partner>/`
    and record the preparation edge in `pot.json`."""
    partner = _validate_partner(options.partner)
    if options.kind is not None and options.kind not in BRANCH_EDGE_KINDS:
        raise PotError(
            f"invalid --kind {options.kind!r} "
            f"(expected one of {', '.join(BRANCH_EDGE_KINDS)})")
    pot_path = Path(pot_dir)
    graph = PotGraph.load(pot_path)
    step_dir = pmanifest.resolve_step_dir(step, Path(root), pot_path)
    if not step_dir.resolve().is_relative_to(pot_path.resolve()):
        raise PotError(f"{step}: target step must lie inside the pot {pot_path}")

    _lkey, node = _find_species(graph, species_id.strip())
    assert node.geometry is not None
    atoms = graph.atoms(node.geometry)
    if not atoms:
        raise PotError(f"{node.id}: cannot read geometry {node.geometry}")

    if options.strip_spectators:
        spec_map = pfrontier.spectator_map(graph.manifest.conditions, graph.layers)
        extracted_atoms, stripped, stripped_charge = _strip_spectator_atoms(
            atoms, _spectator_keys(spec_map), node.id)
    else:
        extracted_atoms, stripped, stripped_charge = list(atoms), [], 0

    charge = _resolve_branch_charge(options, node, stripped, stripped_charge)
    mult = (options.mult if options.mult is not None
            else (node.mult if node.mult is not None else 1))
    if mult < 1:
        raise PotError(f"--mult must be at least 1, got {mult}")
    if not options.keywords.strip():
        raise PotError("the keywords line is empty")

    partner_dir = step_dir / "partners" / partner
    if partner_dir.exists():
        raise PotError(
            f"{partner_dir} exists: a draft never goes into an existing directory")
    partner_dir.parent.mkdir(parents=True, exist_ok=True)
    source = pmanifest.relative_path(partner_dir, pot_path / node.geometry)
    try:
        written = draft.write_new(
            extracted_atoms, partner_dir, source, options.keywords, charge, mult)
    except draft.DraftError as exc:
        raise PotError(str(exc)) from None

    edge_kind = options.kind or ("drop_fragment" if stripped else "add_partner")
    child_target = step_dir if (step_dir / STEP_FILE).is_file() else partner_dir
    note = options.reason.strip() or (
        f"stripped {', '.join(stripped)}" if stripped else "")
    edge = PrepEdge(
        kind=edge_kind,
        parent=node.geometry,
        child=pmanifest.relative_path(pot_path, child_target),
        job=None,
        note=note,
    )
    name, edge_added = _record_branch_edge(pot_path, edge)
    return {
        "schema": POT_SCHEMA,
        "name": name,
        "folder": str(pot_path),
        "species_id": node.id,
        "source_geometry": node.geometry,
        "step": pmanifest.relative_path(pot_path, step_dir),
        "partner": partner,
        "draft": {
            "directory": pmanifest.relative_path(pot_path, written.directory),
            "input": pmanifest.relative_path(pot_path, written.input),
            "geometry": pmanifest.relative_path(pot_path, written.geometry),
            "atoms": len(extracted_atoms),
            "formula": selection.formula(extracted_atoms),
            "charge": charge,
            "mult": mult,
        },
        "stripped": stripped,
        "edge": edge.as_dict(),
        "edge_added": edge_added,
    }
