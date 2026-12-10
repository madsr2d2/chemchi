"""A pot read once: its document, its members (the steps found under it and
the jobs it registers), the composition layers its Reaction folders build and
the preparation edges between them.

Every pot query (`pot status`, `pot route`, `pot target`, `pot frontier`)
takes one `PotGraph` and asks it in memory. Each part is read on the first
question that needs it and kept, so a query reads each Reaction folder's
species summary and each geometry once, and a part a query never asks for is
never read. Members are read strictly read-only.

A layer is the species graph of every Reaction folder sharing one
`(formula, charge, mult, method, solvent)`; its reaction edges are verified
saddles inside that layer, and the preparation edges (`protonate`,
`deprotonate`, `tautomerize`, `add_partner`, `drop_fragment`, `supplied`) are
the only links between layers, none of which carries a barrier. An edge is
declared in the pot document, inferred when a job is registered, or derived
from a step's `parent` section.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path

from . import cresttoml
from . import pot_network as exnetwork
from . import pot_records as exrecords
from . import pot_species as exspecies
from . import geometry, orca_input, selection
from . import pot_manifest as pmanifest
from .pot_folder import ReactionFolder
from .pot_shared import FRESH_FOLDER, REFERENCE_LEVEL, STEP_FILE, StatusRecordError
from .pot_manifest import STATE_JOB_KINDS, Member, PotError, PotManifest, PrepEdge

_ENERGY_RE = re.compile(r"(?:energy:\s*|^\s*)(-?\d+\.\d+)", re.IGNORECASE)

STATE_CHARGE_DELTA = {"protonate": 1, "deprotonate": -1, "tautomerize": 0}
STATE_ENSEMBLE_FILE = {
    "protonate": "protonated.xyz",
    "deprotonate": "deprotonated.xyz",
    "tautomerize": "tautomers.xyz",
}

Summaries = Mapping[Path, dict]


# -- Reading one job or geometry -------------------------------------------

def comment_energy(comment: str) -> float | None:
    """The electronic energy (Eh) an xyz comment line carries, or None."""
    match = _ENERGY_RE.search(comment or "")
    if match is None:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def xyz_file_energy(path: Path) -> float | None:
    """The energy on the comment line of an xyz file's first frame."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    return comment_energy(lines[1]) if len(lines) >= 2 else None


def _first_of(folder: Path, name: str, pattern: str) -> Path | None:
    direct = folder / name
    if direct.is_file():
        return direct
    found = sorted(folder.glob(pattern))
    return found[0] if found else None


def job_xyz(folder: Path) -> Path | None:
    """A job folder's input geometry: `job.xyz`, else its first `*.xyz`."""
    return _first_of(folder, "job.xyz", "*.xyz")


def job_inp(folder: Path) -> Path | None:
    """A job folder's ORCA input: `job.inp`, else its first `*.inp`."""
    return orca_input.folder_inp(folder)


def crest_job_level(doc: dict) -> tuple[str, str | None, int, int]:
    """`(method, solvent, charge, mult)` of a CREST `job.toml`'s first level."""
    levels = cresttoml.levels(doc)
    first = levels[0] if levels else {}
    raw_method = str(first.get("method") or "gfn2").strip().lower()
    method = cresttoml.METHOD_NAMES.get(raw_method, raw_method.upper() or REFERENCE_LEVEL)
    solvent: str | None = None
    for key in ("alpb", "gbsa"):
        val = first.get(key)
        if isinstance(val, str) and val.strip():
            solvent = val.strip()
            break
    chrg = first.get("chrg", first.get("charge"))
    charge = int(chrg) if isinstance(chrg, int) else 0
    uhf = first.get("uhf")
    mult = int(uhf) + 1 if isinstance(uhf, int) else 1
    return method, solvent, charge, mult


def orca_job_level(inp: Path) -> tuple[str | None, str | None, int | None, int | None]:
    """`(method, solvent, charge, mult)` of an ORCA input, xtb named as the
    reference level."""
    parsed = orca_input.read_input(inp)
    if parsed is None:
        return None, None, None, None
    charge, mult = orca_input.whole_system_charge(parsed)
    method = parsed.method or None
    if method and method.lower() in ("xtb", "xtb2", "gfn2-xtb"):
        method = REFERENCE_LEVEL
    solv = parsed.solvation or {}
    raw_solvent = solv.get("solvent")
    solvent = str(raw_solvent) if isinstance(raw_solvent, str) and raw_solvent else None
    return method, solvent, charge, mult


def read_atoms(base: Path, rel_geom: str | None) -> list:
    """The atoms of the geometry `rel_geom` names under `base`, or [] when
    there is none or it cannot be read."""
    if not rel_geom:
        return []
    try:
        return geometry.read_xyz(base / rel_geom) or []
    except (OSError, ValueError):
        return []


def geometry_summary(atoms: list, charge: int | None,
                     mult: int | None) -> tuple[str, str | None]:
    """`(formula, species_id)` of a geometry, `("", None)` for none."""
    if not atoms:
        return "", None
    return selection.formula(atoms), exspecies.species_id_of_atoms(atoms, charge, mult)


def classify_member(member_dir: Path | str) -> str:
    """Classify an existing member directory as a `step`, a CREST state job
    (`protonate`, `deprotonate`, `tautomerize`), or `supplied`."""
    path = Path(member_dir)
    if not path.exists():
        raise PotError(f"{member_dir}: member does not exist")
    if not path.is_dir():
        raise PotError(f"{member_dir}: member must be a directory")
    if (path / STEP_FILE).is_file():
        return "step"
    toml_path = path / "job.toml"
    if toml_path.is_file():
        doc = cresttoml.read(toml_path)
        if doc is not None:
            runtype = str(doc.get("runtype") or "").strip().lower()
            if runtype in STATE_JOB_KINDS:
                return runtype
            return "supplied"
    if any(path.glob("*.inp")) or any(path.glob("*.xyz")):
        return "supplied"
    raise PotError(
        f"{member_dir}: not a recognized step or job directory")


def read_species_summary(folder: Path, label: str) -> dict:
    """A Reaction folder's species summary, read strictly; a record that does
    not parse is a `PotError` naming `label`."""
    try:
        document = exrecords.read_candidates(folder)
        return ReactionFolder.open(folder, document, strict=True).species()
    except (OSError, ValueError, StatusRecordError) as exc:
        raise PotError(f"{label}: {exc}") from None


# -- Inspecting members and endpoints ---------------------------------------

def _ensemble_frames(folder: Path, kind: str) -> list[tuple[list, float | None]]:
    name = STATE_ENSEMBLE_FILE.get(kind)
    if name is None:
        return []
    path = folder / name
    if not path.is_file():
        return []
    try:
        raw_frames = geometry.read_xyz_frames(path)
    except (OSError, ValueError):
        return []
    return [(atoms, comment_energy(comment)) for comment, atoms in raw_frames]


def _lowest_frame(frames: list[tuple[list, float | None]]) -> tuple[list | None, float | None]:
    if not frames:
        return None, None
    with_energy = [(atoms, energy) for atoms, energy in frames if energy is not None]
    if with_energy:
        return min(with_energy, key=lambda pair: pair[1])
    return frames[0]


def _step_member_row(member: Member, summary: dict) -> dict:
    species_rows = summary["species"]
    return {
        "path": member.path,
        "kind": member.kind,
        "layer": summary["layer"],
        "species_count": len(species_rows),
        "reachable_count": sum(1 for row in species_rows if row["reachable"]),
        "edge_count": len(summary["edges"]),
        "start_species_id": summary["start"]["species_id"],
        "start_energy_eh": summary["start"]["energy_eh"],
    }


def _job_member_row(member: Member, resolved: Path) -> dict:
    toml_path = resolved / "job.toml"
    inp_path = job_inp(resolved)
    method: str | None = None
    solvent: str | None = None
    charge: int | None = None
    mult: int | None = None
    if toml_path.is_file():
        doc = cresttoml.read(toml_path)
        if doc is not None:
            method, solvent, charge, mult = crest_job_level(doc)
    elif inp_path is not None:
        method, solvent, charge, mult = orca_job_level(inp_path)

    xyz_path = job_xyz(resolved)
    in_atoms = (geometry.read_xyz(xyz_path) or []) if xyz_path is not None else []
    in_energy = xyz_file_energy(xyz_path) if xyz_path is not None else None
    in_formula, in_sp_id = geometry_summary(in_atoms, charge, mult)

    out_charge = charge
    if member.kind in STATE_CHARGE_DELTA and charge is not None:
        out_charge = charge + STATE_CHARGE_DELTA[member.kind]
    frames = _ensemble_frames(resolved, member.kind)
    best_atoms, best_energy = _lowest_frame(frames)
    out_formula, out_sp_id = (
        geometry_summary(best_atoms, out_charge, mult)
        if best_atoms is not None else (in_formula, None))
    return {
        "path": member.path,
        "kind": member.kind,
        "layer": {
            "formula": out_formula or in_formula,
            "charge": out_charge,
            "mult": mult,
            "method": method or REFERENCE_LEVEL,
            "solvent": solvent,
        },
        "species_count": len(frames) if frames else (1 if in_atoms else 0),
        "reachable_count": None,
        "edge_count": 0,
        "start_species_id": out_sp_id or in_sp_id,
        "start_energy_eh": best_energy if best_energy is not None else in_energy,
    }


def _member_folder(pot_dir: Path, member: Member) -> Path:
    resolved = pot_dir / member.path
    if not resolved.exists() or not resolved.is_dir():
        raise PotError(f"{member.path}: member folder is missing or moved")
    return resolved


def _checked_kind(member: Member, resolved: Path) -> str:
    detected = classify_member(resolved)
    if member.kind == "step" and detected != "step":
        raise PotError(
            f"{member.path}: declared as a step, but folder is {detected}")
    return detected


def _checked_step(member: Member, resolved: Path) -> None:
    """Refuse a step in a layout or format this version does not read, as
    the step's own actions refuse it."""
    problem = exrecords.unsupported_tree(resolved)
    if problem is not None:
        raise PotError(f"{member.path}: {problem}: {FRESH_FOLDER}")


def _partner_atom_count(step: Path) -> int | None:
    try:
        doc = exrecords.read_candidates(step)
    except Exception:
        return None
    return sum(len(p.get("elements") or []) for p in doc.partners)


def _parent_kind(step: Path, parent: Path) -> str | None:
    """The preparation a step's start took from its parent step's species:
    `add_partner` when the step pairs partners, `drop_fragment` when it holds
    fewer atoms than its parent, else None (the two share a layer and need no
    edge)."""
    try:
        if len(exrecords.read_candidates(step).partners) > 1:
            return "add_partner"
    except Exception:
        return None
    child_n, parent_n = _partner_atom_count(step), _partner_atom_count(parent)
    if child_n is not None and parent_n is not None and child_n < parent_n:
        return "drop_fragment"
    return None


def _steps_parents_first(pot_dir: Path, steps: list[str]) -> list[str]:
    """`steps` in path order, each step's parent (when it is one of them)
    moved ahead of it, so a layer starts at the oldest step that holds it."""
    found = set(steps)
    parent_of: dict[str, str] = {}
    for path in steps:
        parent = exrecords.read_parent(pot_dir / path)
        if parent is not None:
            parent_path = pmanifest.relative_path(pot_dir, pot_dir / path / parent[0])
            if parent_path in found and parent_path != path:
                parent_of[path] = parent_path
    ordered: list[str] = []
    placed: set[str] = set()

    def place(path: str, seen: frozenset[str]) -> None:
        if path in placed:
            return
        parent = parent_of.get(path)
        if parent is not None and parent not in seen:
            place(parent, seen | {path})
        placed.add(path)
        ordered.append(path)

    for path in steps:
        place(path, frozenset({path}))
    return ordered


def _known_summary(folder: Path, summaries: Summaries | None) -> dict | None:
    if not summaries:
        return None
    return summaries.get(folder.resolve())


def _enclosing_context(target: Path,
                       summaries: Summaries | None) -> tuple[int | None, int | None]:
    """`(charge, mult)` from the enclosing step or job folder of a
    `.xyz` file."""
    for ancestor in (target.parent, *target.parents):
        if (ancestor / STEP_FILE).is_file():
            known = _known_summary(ancestor, summaries)
            if known is not None:
                return known["layer"]["charge"], known["layer"]["mult"]
            try:
                doc = exrecords.read_candidates(ancestor)
                layer = exnetwork.folder_layer(ancestor, doc)
                return layer["charge"], layer["mult"]
            except Exception:
                return None, None
        toml_path = ancestor / "job.toml"
        if toml_path.is_file():
            parsed = cresttoml.read(toml_path)
            if parsed is not None:
                _m, _s, chrg, mult = crest_job_level(parsed)
                runtype = str(parsed.get("runtype") or "").strip().lower()
                if target.name == STATE_ENSEMBLE_FILE.get(runtype):
                    chrg += STATE_CHARGE_DELTA[runtype]
                return chrg, mult
        inp_path = ancestor / "job.inp"
        if inp_path.is_file():
            _om, _os, ochrg, omult = orca_job_level(inp_path)
            return ochrg, omult
    return None, None


def _enclosing_step_energy(target: Path, species_id: str | None,
                           summaries: Summaries | None) -> float | None:
    """`species_id`'s lowest known energy in an enclosing step's
    species summary, for a geometry file whose own comment holds none."""
    if not species_id:
        return None
    for ancestor in (target.parent, *target.parents):
        if (ancestor / STEP_FILE).is_file():
            summary = _known_summary(ancestor, summaries)
            if summary is None:
                try:
                    doc = exrecords.read_candidates(ancestor)
                    summary = ReactionFolder.open(ancestor, doc).species()
                except Exception:
                    return None
            for row in summary.get("species") or []:
                if row.get("id") == species_id and row.get("energy_eh") is not None:
                    return float(row["energy_eh"])
            return None
    return None


@dataclass(frozen=True)
class Endpoint:
    """One preparation-edge endpoint or route end, as read: its reference,
    species, composition and energy."""

    ref: str
    species_id: str | None
    formula: str | None
    charge: int | None
    mult: int | None
    energy_eh: float | None

    def as_dict(self) -> dict:
        return {
            "ref": self.ref,
            "species_id": self.species_id,
            "formula": self.formula,
            "charge": self.charge,
            "mult": self.mult,
            "energy_eh": self.energy_eh,
        }


def _xyz_endpoint(ref: str, resolved: Path, point: int | None,
                  summaries: Summaries | None) -> Endpoint:
    try:
        raw_frames = geometry.read_xyz_frames(resolved)
    except (OSError, ValueError) as exc:
        raise PotError(f"{ref}: cannot read geometry ({exc})") from None
    if not raw_frames:
        raise PotError(f"{ref}: geometry file holds no frames")
    idx = (point - 1) if point is not None else 0
    if idx >= len(raw_frames):
        raise PotError(
            f"{ref}: point {point} out of range (file has {len(raw_frames)} frames)")
    comment, atoms = raw_frames[idx]
    charge, mult = _enclosing_context(resolved, summaries)
    formula_str, sp_id = geometry_summary(atoms, charge, mult)
    energy = comment_energy(comment)
    if energy is None:
        energy = _enclosing_step_energy(resolved, sp_id, summaries)
    return Endpoint(ref, sp_id, formula_str, charge, mult, energy)


def _summary_endpoint(ref: str, summary: dict) -> Endpoint:
    layer = summary["layer"]
    return Endpoint(ref, summary["start"]["species_id"], layer["formula"],
                    layer["charge"], layer["mult"], summary["start"]["energy_eh"])


def _dir_endpoint(ref: str, resolved: Path, point: int | None,
                  summaries: Summaries | None) -> Endpoint:
    kind = classify_member(resolved)
    if kind == "step":
        if point is not None:
            raise PotError(f"{ref}: a step has no frame :POINT")
        summary = _known_summary(resolved, summaries)
        if summary is None:
            doc = exrecords.read_candidates(resolved)
            summary = ReactionFolder.open(resolved, doc, strict=True).species()
        return _summary_endpoint(ref, summary)
    ensemble_name = STATE_ENSEMBLE_FILE.get(kind)
    if ensemble_name and (resolved / ensemble_name).is_file():
        return _xyz_endpoint(ref, resolved / ensemble_name, point, summaries)
    xyz = job_xyz(resolved)
    if xyz is None:
        raise PotError(f"{ref}: no geometry file found in {resolved}")
    return _xyz_endpoint(ref, xyz, point, summaries)


def inspect_endpoint(pot_dir: Path | str, ref: str,
                     summaries: Summaries | None = None) -> Endpoint:
    """Resolve and inspect one preparation-edge endpoint (`PATH` or
    `PATH:POINT`) strictly read-only. `summaries` holds species summaries
    already read, by resolved folder, which are used instead of reading the
    folder again."""
    path_part, point = pmanifest.split_ref(ref)
    resolved = Path(pot_dir) / path_part
    if not resolved.exists():
        resolved = exrecords.pruned_path(resolved) or resolved
    if not resolved.exists():
        raise PotError(f"{ref}: endpoint does not exist")
    if resolved.is_file():
        return _xyz_endpoint(ref, resolved, point, summaries)
    if resolved.is_dir():
        return _dir_endpoint(ref, resolved, point, summaries)
    raise PotError(f"{ref}: unsupported endpoint path")


# -- Layers and level mismatches ---------------------------------------------

@dataclass(frozen=True)
class LayerKey:
    """A composition layer: species on one energy scale share all five."""

    formula: str
    charge: int | None
    mult: int | None
    method: str | None
    solvent: str | None

    @classmethod
    def of(cls, layer: Mapping) -> LayerKey:
        return cls(layer["formula"], layer["charge"], layer["mult"],
                   layer["method"], layer["solvent"])

    @property
    def composition(self) -> tuple[str, int | None, int | None]:
        return (self.formula, self.charge, self.mult)

    @property
    def level(self) -> tuple[str | None, str | None]:
        return (self.method, self.solvent)

    def as_dict(self) -> dict:
        return {
            "formula": self.formula,
            "charge": self.charge,
            "mult": self.mult,
            "method": self.method,
            "solvent": self.solvent,
        }


def _level_order(level: tuple[str | None, str | None]) -> tuple[str, str]:
    return (str(level[0] or ""), str(level[1] or ""))


@dataclass(frozen=True)
class LevelMismatch:
    """One composition read at more than one `(method, solvent)`: the member
    paths at each level, levels in order."""

    composition: tuple[str, int | None, int | None]
    levels: tuple[tuple[tuple[str | None, str | None], tuple[str, ...]], ...]

    def as_dict(self) -> dict:
        formula, charge, mult = self.composition
        return {
            "formula": formula,
            "charge": charge,
            "mult": mult,
            "levels": [{"method": lv[0], "solvent": lv[1], "members": list(paths)}
                       for lv, paths in self.levels],
        }

    def refusal(self) -> str:
        """The reason a route refuses to put these levels on one scale."""
        formula, charge, mult = self.composition
        parts = [f"{lv[0]}/{lv[1] or 'gas'} ({', '.join(paths)})"
                 for lv, paths in self.levels]
        return (f"method/solvent mismatch in {formula} "
                f"(charge {charge}, mult {mult}): " + " vs ".join(parts)
                + "; pot route never mixes levels or solvents on one scale")


def level_mismatches(placed: Iterable[tuple[str, LayerKey]]) -> list[LevelMismatch]:
    """Every composition among `(path, layer)` read at more than one level."""
    by_comp: dict[tuple, dict[tuple, list[str]]] = {}
    for path, key in placed:
        by_comp.setdefault(key.composition, {}).setdefault(key.level, []).append(path)
    return [
        LevelMismatch(comp, tuple(
            (lv, tuple(paths))
            for lv, paths in sorted(levels.items(), key=lambda item: _level_order(item[0]))))
        for comp, levels in sorted(by_comp.items(), key=lambda item: str(item[0]))
        if len(levels) > 1
    ]


@dataclass(frozen=True)
class SpeciesNode:
    """One verified species of a layer, merged across its Reaction folders:
    the lowest energy any of them found and that geometry."""

    id: str
    formula: str
    charge: int | None
    mult: int | None
    smiles: str | None
    inchikey_fixed_h: str | None
    fragments: tuple[Mapping, ...]
    energy_eh: float | None
    geometry: str | None
    folders: tuple[str, ...]


@dataclass(frozen=True)
class ReactionEdge:
    """One verified saddle between two different species of a layer; paths
    relative to the pot."""

    folder: str
    scan: str
    job: str | None
    ts: object
    rc_species: str
    pc_species: str
    ts_energy_eh: float | None
    rc_energy_eh: float | None
    pc_energy_eh: float | None
    imaginary_cm1: float | None
    changes: Mapping
    rc_geometry: str | None
    pc_geometry: str | None
    quality: tuple = ()
    kind: str = "grid"


@dataclass(frozen=True)
class FolderStart:
    """Where one Reaction folder of a layer starts."""

    species_id: str
    energy_eh: float | None


@dataclass(frozen=True)
class PotLayer:
    """One composition layer's species graph; its start is its first
    folder's."""

    key: LayerKey
    start_ref: str
    start_species_id: str
    start_energy_eh: float | None
    nodes: Mapping[str, SpeciesNode]
    edges: tuple[ReactionEdge, ...]
    folders: tuple[str, ...]
    folder_starts: Mapping[str, FolderStart]

    @property
    def start(self) -> tuple[str, str, float | None]:
        return (self.start_ref, self.start_species_id, self.start_energy_eh)


@dataclass(frozen=True)
class PrepTransition:
    """One declared preparation edge with both endpoints read and placed in
    their layers (None for an endpoint no step layer holds)."""

    edge: PrepEdge
    parent: Endpoint
    child: Endpoint
    parent_layer: LayerKey | None
    child_layer: LayerKey | None


def _join_rel(folder: str, child: str | None) -> str | None:
    if not child:
        return None
    return f"{folder.rstrip('/')}/{child}" if folder not in ("", ".") else child


@dataclass
class _LayerBuild:
    """A layer while its folders are merged into it."""

    key: LayerKey
    start_ref: str
    start: FolderStart
    nodes: dict[str, dict] = field(default_factory=dict)
    edges: list[ReactionEdge] = field(default_factory=list)
    folder_starts: dict[str, FolderStart] = field(default_factory=dict)

    def add_folder(self, folder: str, summary: dict) -> None:
        self.folder_starts[folder] = FolderStart(
            summary["start"]["species_id"], summary["start"]["energy_eh"])
        for row in summary["species"]:
            self._merge_node(folder, row)
        for edge in summary["edges"]:
            if edge.get("same_graph") or edge["rc_species"] == edge["pc_species"]:
                continue
            self.edges.append(_reaction_edge(folder, edge))

    def _merge_node(self, folder: str, row: dict) -> None:
        geom = _join_rel(folder, row.get("geometry"))
        existing = self.nodes.get(row["id"])
        if existing is None:
            self.nodes[row["id"]] = {
                "id": row["id"], "formula": row["formula"],
                "charge": row["charge"], "mult": row["mult"],
                "smiles": row["smiles"],
                "inchikey_fixed_h": row["inchikey_fixed_h"],
                "fragments": tuple(row["fragments"] or ()),
                "energy_eh": row["energy_eh"], "geometry": geom,
                "folders": [folder],
            }
            return
        if folder not in existing["folders"]:
            existing["folders"].append(folder)
        if existing["smiles"] is None and row["smiles"] is not None:
            existing["smiles"] = row["smiles"]
            existing["inchikey_fixed_h"] = row["inchikey_fixed_h"]
        new_e = row["energy_eh"]
        if new_e is not None and (existing["energy_eh"] is None
                                  or new_e < existing["energy_eh"]):
            existing["energy_eh"] = new_e
            if geom is not None:
                existing["geometry"] = geom

    def frozen(self) -> PotLayer:
        return PotLayer(
            key=self.key, start_ref=self.start_ref,
            start_species_id=self.start.species_id,
            start_energy_eh=self.start.energy_eh,
            nodes={sp: SpeciesNode(**{**node, "folders": tuple(node["folders"])})
                   for sp, node in self.nodes.items()},
            edges=tuple(self.edges),
            folders=tuple(self.folder_starts),
            folder_starts=dict(self.folder_starts),
        )


def _reaction_edge(folder: str, edge: dict) -> ReactionEdge:
    return ReactionEdge(
        folder=folder,
        scan=edge["scan"],
        job=_join_rel(folder, edge.get("job")),
        ts=edge.get("ts"),
        rc_species=edge["rc_species"],
        pc_species=edge["pc_species"],
        ts_energy_eh=edge.get("ts_energy_eh"),
        rc_energy_eh=edge.get("rc_energy_eh"),
        pc_energy_eh=edge.get("pc_energy_eh"),
        imaginary_cm1=edge.get("imaginary_cm1"),
        changes=edge.get("changes") or {"formed": [], "broken": []},
        rc_geometry=_join_rel(folder, edge.get("rc_geometry")),
        pc_geometry=_join_rel(folder, edge.get("pc_geometry")),
        quality=tuple(edge.get("quality") or ()),
        kind=str(edge.get("kind") or "grid"),
    )


def build_layers(summaries: Iterable[tuple[str, dict]]) -> dict[LayerKey, PotLayer]:
    """Compose `(folder, species summary)` pairs into layers, in folder order."""
    builds: dict[LayerKey, _LayerBuild] = {}
    for folder, summary in summaries:
        key = LayerKey.of(summary["layer"])
        build = builds.get(key)
        if build is None:
            build = _LayerBuild(key, folder, FolderStart(
                summary["start"]["species_id"], summary["start"]["energy_eh"]))
            builds[key] = build
        build.add_folder(folder, summary)
    return {key: build.frozen() for key, build in builds.items()}


# -- The pot ------------------------------------------------------------------

class PotGraph:
    """One pot, read once. `load` reads only the document; the steps found
    under the pot, layers, transitions and geometries are read on first use
    and kept. `in_memory` builds a graph from parts already in hand, which
    reads nothing."""

    def __init__(self, pot_dir: Path, manifest: PotManifest) -> None:
        self.pot_dir = pot_dir
        self.manifest = manifest
        self._atoms: dict[str, list] = {}

    @classmethod
    def load(cls, pot_dir: Path | str) -> PotGraph:
        """The pot in `pot_dir`, its manifest read and validated."""
        directory = Path(pot_dir)
        return cls(directory, pmanifest.read_manifest(directory))

    @classmethod
    def in_memory(cls, manifest: PotManifest,
                  layers: Iterable[PotLayer],
                  transitions: Iterable[PrepTransition] = (),
                  *, atoms: Mapping[str, list] | None = None,
                  pot_dir: Path | str = ".") -> PotGraph:
        """A graph of `layers` and `transitions` with `atoms` by geometry
        path, for a caller that already holds them."""
        graph = cls(Path(pot_dir), manifest)
        layer_map = {layer.key: layer for layer in layers}
        graph.__dict__.update(
            members=[*(Member(path=folder, kind="step")
                       for layer in layer_map.values() for folder in layer.folders),
                     *manifest.jobs],
            step_summaries={}, layers=layer_map,
            folder_to_layer={folder: layer.key for layer in layer_map.values()
                             for folder in layer.folders},
            transitions=tuple(transitions))
        graph._atoms.update(atoms or {})
        return graph

    @property
    def name(self) -> str:
        return self.manifest.name

    @cached_property
    def members(self) -> list[Member]:
        """Every member: the steps found under the pot, each parent ahead of
        the steps that start from it, then the registered jobs in document
        order."""
        steps = _steps_parents_first(
            self.pot_dir, pmanifest.discover_steps(self.pot_dir))
        return [*(Member(path=path, kind="step") for path in steps),
                *self.manifest.jobs]

    @cached_property
    def step_summaries(self) -> dict[str, dict]:
        """Each step's species summary by its path, every member folder
        checked present and recognised and every step in this version's
        format."""
        found: dict[str, dict] = {}
        for member in self.members:
            resolved = _member_folder(self.pot_dir, member)
            _checked_kind(member, resolved)
            if member.kind == "step":
                _checked_step(member, resolved)
                found[member.path] = read_species_summary(resolved, member.path)
        return found

    @cached_property
    def _summaries_by_folder(self) -> dict[Path, dict]:
        return {(self.pot_dir / path).resolve(): summary
                for path, summary in self.step_summaries.items()}

    @cached_property
    def member_rows(self) -> list[dict]:
        """`pot status`'s row for every member, steps first."""
        summaries = self.step_summaries
        return [
            _step_member_row(member, summaries[member.path])
            if member.kind == "step"
            else _job_member_row(member, self.pot_dir / member.path)
            for member in self.members
        ]

    @cached_property
    def layers(self) -> dict[LayerKey, PotLayer]:
        return build_layers(self.step_summaries.items())

    @cached_property
    def folder_to_layer(self) -> dict[str, LayerKey]:
        return {path: LayerKey.of(summary["layer"])
                for path, summary in self.step_summaries.items()}

    def step_mismatches(self) -> list[LevelMismatch]:
        """The compositions the steps read at more than one level."""
        return level_mismatches(self.folder_to_layer.items())

    def require_one_level_per_composition(self) -> None:
        """Refuse a pot whose steps put one composition at two
        levels: no query mixes energy scales."""
        mismatches = self.step_mismatches()
        if mismatches:
            raise PotError(mismatches[0].refusal())

    def resolve_endpoint(self, ref: str) -> tuple[Endpoint, LayerKey | None]:
        """Read `ref` and place it in a layer: the layer of the step
        it is or lies inside, else the layer holding its species, else one of
        its composition."""
        path_part, point = pmanifest.split_ref(ref)
        resolved = (self.pot_dir / path_part).resolve()
        enclosing: LayerKey | None = None
        for folder, key in self.folder_to_layer.items():
            f_resolved = (self.pot_dir / folder).resolve()
            partners_dir = f_resolved / "partners"
            if point is None and (resolved == f_resolved
                                  or resolved == partners_dir
                                  or partners_dir in resolved.parents):
                return _summary_endpoint(ref, self.step_summaries[folder]), key
            if enclosing is None and (resolved == f_resolved
                                      or f_resolved in resolved.parents):
                enclosing = key
        info = inspect_endpoint(self.pot_dir, ref, self._summaries_by_folder)
        if enclosing is not None:
            return info, enclosing
        for key, layer in self.layers.items():
            if info.species_id and info.species_id in layer.nodes:
                return info, key
        comp = (info.formula, info.charge, info.mult)
        for key in self.layers:
            if key.composition == comp:
                return info, key
        return info, None

    @cached_property
    def transitions(self) -> tuple[PrepTransition, ...]:
        """Every preparation edge, read and placed: the pot document's in
        its order, then each one a step's `parent` section derives. A state
        job named as a child without a point stands for each of its frames a
        step starts from."""
        placed = []
        for declared_edge in self.manifest.prep_edges:
            parent, p_layer = self.resolve_endpoint(declared_edge.parent)
            for child_ref in self._child_refs(declared_edge):
                edge = (declared_edge if child_ref == declared_edge.child
                        else replace(declared_edge, child=child_ref))
                child, c_layer = self.resolve_endpoint(child_ref)
                placed.append(PrepTransition(edge, parent, child, p_layer, c_layer))
        declared = {tr.edge.key() for tr in placed}
        linked = {
            (tr.parent_layer, tr.parent.species_id, tr.child_layer, tr.child.species_id)
            for tr in placed
        }
        placed.extend(
            tr for tr in self._parent_transitions()
            if tr.edge.key() not in declared
            and (tr.parent_layer, tr.parent.species_id,
                 tr.child_layer, tr.child.species_id) not in linked
        )
        return tuple(placed)

    def _child_refs(self, edge: PrepEdge) -> list[str]:
        """The references an edge's child stands for: a state job named
        without a point, each of its frames whose species some step starts
        from (`JOB:POINT`), else the child as named. The step's start is
        matched by species id, so no step's provenance is read."""
        path_part, point = pmanifest.split_ref(edge.child)
        folder = self.pot_dir / path_part
        if point is not None or edge.kind not in STATE_JOB_KINDS or not folder.is_dir():
            return [edge.child]
        frames = _ensemble_frames(folder, edge.kind)
        if not frames:
            return [edge.child]
        toml_path = folder / "job.toml"
        toml_doc = cresttoml.read(toml_path) if toml_path.is_file() else None
        if toml_doc is not None:
            _m, _s, base_charge, mult = crest_job_level(toml_doc)
            charge: int | None = base_charge + STATE_CHARGE_DELTA[edge.kind]
            frame_mult: int | None = mult
        else:
            charge, frame_mult = _enclosing_context(
                folder / STATE_ENSEMBLE_FILE[edge.kind], self._summaries_by_folder)
        starts = {start.species_id for layer in self.layers.values()
                  for start in layer.folder_starts.values()}
        refs = [
            f"{edge.child}:{number}"
            for number, (atoms, _energy) in enumerate(frames, 1)
            if exspecies.species_id_of_atoms(atoms, charge, frame_mult) in starts
        ]
        return refs or [edge.child]

    def _parent_transitions(self) -> list[PrepTransition]:
        """The edge from each step's parent to it: from the parent's species
        the `parent` section names, by its id, to the step's start. A parent
        no longer under the pot gives no edge."""
        summaries = self.step_summaries
        found = []
        for path, summary in summaries.items():
            step = self.pot_dir / path
            parent = exrecords.read_parent(step)
            if parent is None:
                continue
            parent_path = pmanifest.relative_path(self.pot_dir, step / parent[0])
            if parent_path not in summaries or parent_path == path:
                continue
            kind = _parent_kind(step, self.pot_dir / parent_path)
            if kind is None:
                continue
            p_layer = self.folder_to_layer[parent_path]
            node = self.layers[p_layer].nodes.get(parent[1])
            ref = (node.geometry if node is not None and node.geometry
                   else parent_path)
            parent_end = Endpoint(
                ref, parent[1], node.formula if node is not None else p_layer.formula,
                p_layer.charge, p_layer.mult,
                node.energy_eh if node is not None else None)
            edge = PrepEdge(kind=kind, parent=ref, child=path)
            found.append(PrepTransition(edge, parent_end,
                                        _summary_endpoint(path, summary),
                                        p_layer, self.folder_to_layer[path]))
        return found

    def atoms(self, rel_geom: str | None) -> list:
        """The atoms of a geometry path relative to the pot, read once."""
        if not rel_geom:
            return []
        if rel_geom not in self._atoms:
            self._atoms[rel_geom] = read_atoms(self.pot_dir, rel_geom)
        return self._atoms[rel_geom]
