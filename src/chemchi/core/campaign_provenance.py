"""Campaign member inspection, provenance walking, and status reporting.

Reads explore folders via `explore_network.species_summary_for` and state or
supplied jobs (`protonate`, `deprotonate`, `tautomerize`, `supplied`) strictly
read-only. Walks `provenance.json` and leading `# chemchi ...` comment headers
to pull ancestor folders and infer typed preparation edges automatically.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from . import campaign_manifest as cmanifest
from . import cresttoml, explore_network as exnetwork
from . import explore_planning as explanning
from . import explore_records as exrecords
from . import explore_species as exspecies
from . import geometry, legacy, orca_input, selection
from .campaign_manifest import (
    CAMPAIGN_SCHEMA,
    PREP_KINDS,
    STATE_JOB_KINDS,
    CampaignError,
    CampaignManifest,
    Member,
    PrepEdge,
)
from .explore_shared import REFERENCE_LEVEL, StatusRecordError

_PARENT_HEADER_RE = re.compile(
    rf"^#\s*{legacy.ANY_NAME}\s+(?:crest job|draft):\s*(.+?)\s*(?:·|$)",
    re.IGNORECASE,
)
_POINT_HEADER_RE = re.compile(
    r"·\s*(?:point|structure|conformer)\s+(\d+)\b", re.IGNORECASE)
_NEW_FILE_HEADER_RE = re.compile(
    rf"^#\s*{legacy.ANY_NAME}\s+new:\s*(?!smiles\b)(.+?)\s*$",
    re.IGNORECASE,
)
_ENERGY_RE = re.compile(r"(?:energy:\s*|^\s*)(-?\d+\.\d+)", re.IGNORECASE)

_STATE_CHARGE_DELTA = {"protonate": 1, "deprotonate": -1, "tautomerize": 0}
_STATE_ENSEMBLE_FILE = {
    "protonate": "protonated.xyz",
    "deprotonate": "deprotonated.xyz",
    "tautomerize": "tautomers.xyz",
}


def classify_member(member_dir: Path | str) -> str:
    """Classify an existing member directory as `explore`, a CREST state job
    (`protonate`, `deprotonate`, `tautomerize`), or `supplied`."""
    path = Path(member_dir)
    if not path.exists():
        raise CampaignError(f"{member_dir}: member does not exist")
    if not path.is_dir():
        raise CampaignError(f"{member_dir}: member must be a directory")
    if (path / "candidates.json").is_file():
        return "explore"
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
    raise CampaignError(
        f"{member_dir}: not a recognized explore folder or job directory")


def _comment_energy(comment: str) -> float | None:
    match = _ENERGY_RE.search(comment or "")
    if match is None:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def _xyz_file_energy(path: Path) -> float | None:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    return _comment_energy(lines[1]) if len(lines) >= 2 else None


def _job_xyz(folder: Path) -> Path | None:
    direct = folder / "job.xyz"
    if direct.is_file():
        return direct
    found = sorted(folder.glob("*.xyz"))
    return found[0] if found else None


def _job_inp(folder: Path) -> Path | None:
    direct = folder / "job.inp"
    if direct.is_file():
        return direct
    found = sorted(folder.glob("*.inp"))
    return found[0] if found else None


def _crest_method_solvent(doc: dict) -> tuple[str, str | None, int | None, int | None]:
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


def _orca_method_solvent(inp: Path) -> tuple[str | None, str | None, int | None, int | None]:
    try:
        parsed = orca_input.parse_input(inp.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None, None, None, None
    charge, mult = orca_input.whole_system_charge(parsed)
    method = parsed.method or None
    if method and method.lower() in ("xtb", "xtb2", "gfn2-xtb"):
        method = REFERENCE_LEVEL
    solv = parsed.solvation or {}
    raw_solvent = solv.get("solvent")
    solvent = str(raw_solvent) if isinstance(raw_solvent, str) and raw_solvent else None
    return method, solvent, charge, mult


def _geometry_summary(atoms: list, charge: int | None,
                      mult: int | None) -> tuple[str, str | None]:
    if not atoms:
        return "", None
    elements = [atom[0] for atom in atoms]
    bond_pairs = geometry.bonds(atoms)
    sp = exspecies.species_of(elements, bond_pairs)
    sp_id = exspecies.species_id(sp, charge, mult) if sp is not None else None
    return selection.formula(atoms), sp_id


def _ensemble_frames(folder: Path, kind: str) -> list[tuple[list, float | None]]:
    name = _STATE_ENSEMBLE_FILE.get(kind)
    if name is None:
        return []
    path = folder / name
    if not path.is_file():
        return []
    try:
        raw_frames = geometry.read_xyz_frames(path)
    except (OSError, ValueError):
        return []
    return [(atoms, _comment_energy(comment)) for comment, atoms in raw_frames]


def _lowest_frame(frames: list[tuple[list, float | None]]) -> tuple[list | None, float | None]:
    if not frames:
        return None, None
    with_energy = [(atoms, energy) for atoms, energy in frames if energy is not None]
    if with_energy:
        return min(with_energy, key=lambda pair: pair[1])
    return frames[0]


def _inspect_explore_member(member: Member, resolved: Path) -> dict:
    try:
        document = exrecords.read_candidates(resolved / "candidates.json")
        summary = exnetwork.species_summary_for(resolved, document, strict=True)
    except (OSError, ValueError, StatusRecordError) as exc:
        raise CampaignError(f"{member.path}: {exc}") from None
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


def _inspect_job_member(member: Member, resolved: Path) -> dict:
    toml_path = resolved / "job.toml"
    inp_path = _job_inp(resolved)
    method: str | None = None
    solvent: str | None = None
    charge: int | None = None
    mult: int | None = None
    if toml_path.is_file():
        doc = cresttoml.read(toml_path)
        if doc is not None:
            method, solvent, charge, mult = _crest_method_solvent(doc)
    elif inp_path is not None:
        method, solvent, charge, mult = _orca_method_solvent(inp_path)

    xyz_path = _job_xyz(resolved)
    in_atoms = (geometry.read_xyz(xyz_path) or []) if xyz_path is not None else []
    in_energy = _xyz_file_energy(xyz_path) if xyz_path is not None else None
    in_formula, in_sp_id = _geometry_summary(in_atoms, charge, mult)

    out_charge = charge
    if member.kind in _STATE_CHARGE_DELTA and charge is not None:
        out_charge = charge + _STATE_CHARGE_DELTA[member.kind]
    frames = _ensemble_frames(resolved, member.kind)
    best_atoms, best_energy = _lowest_frame(frames)
    out_formula, out_sp_id = (
        _geometry_summary(best_atoms, out_charge, mult)
        if best_atoms is not None else (in_formula, None))
    layer_formula = out_formula or in_formula
    return {
        "path": member.path,
        "kind": member.kind,
        "layer": {
            "formula": layer_formula,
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


def inspect_member(campaign_dir: Path | str, member: Member) -> dict:
    """Inspect one campaign member strictly read-only, raising `CampaignError`
    if missing, moved, or unreadable."""
    resolved = Path(campaign_dir) / member.path
    if not resolved.exists() or not resolved.is_dir():
        raise CampaignError(f"{member.path}: member folder is missing or moved")
    detected = classify_member(resolved)
    if member.kind == "explore" and detected != "explore":
        raise CampaignError(
            f"{member.path}: declared as explore, but folder is {detected}")
    if member.kind == "explore":
        return _inspect_explore_member(member, resolved)
    return _inspect_job_member(member, resolved)


def _enclosing_context(target: Path) -> tuple[int | None, int | None]:
    """Find `(charge, mult)` from the enclosing explore folder or job folder
    of a `.xyz` file."""
    for ancestor in (target.parent, *target.parents):
        if (ancestor / "candidates.json").is_file():
            try:
                doc = exrecords.read_candidates(ancestor / "candidates.json")
                layer = exnetwork.folder_layer(ancestor, doc)
                return layer["charge"], layer["mult"]
            except Exception:
                return None, None
        toml_path = ancestor / "job.toml"
        if toml_path.is_file():
            parsed = cresttoml.read(toml_path)
            if parsed is not None:
                _m, _s, chrg, mult = _crest_method_solvent(parsed)
                runtype = str(parsed.get("runtype") or "").strip().lower()
                if (target.name == _STATE_ENSEMBLE_FILE.get(runtype)
                        and chrg is not None):
                    chrg += _STATE_CHARGE_DELTA[runtype]
                return chrg, mult
        inp_path = ancestor / "job.inp"
        if inp_path.is_file():
            _om, _os, chrg, mult = _orca_method_solvent(inp_path)
            return chrg, mult
    return None, None


def _enclosing_explore_energy(target: Path, species_id: str | None) -> float | None:
    """Look up `species_id`'s lowest known energy in an enclosing explore
    folder's species summary when the geometry file's own comment holds none."""
    if not species_id:
        return None
    for ancestor in (target.parent, *target.parents):
        if (ancestor / "candidates.json").is_file():
            try:
                doc = exrecords.read_candidates(ancestor / "candidates.json")
                summary = exnetwork.species_summary_for(ancestor, doc)
            except Exception:
                return None
            for row in summary.get("species") or []:
                if row.get("id") == species_id and row.get("energy_eh") is not None:
                    return float(row["energy_eh"])
            return None
    return None


def _inspect_xyz_endpoint(ref: str, resolved: Path, point: int | None) -> dict:
    try:
        raw_frames = geometry.read_xyz_frames(resolved)
    except (OSError, ValueError) as exc:
        raise CampaignError(f"{ref}: cannot read geometry ({exc})") from None
    if not raw_frames:
        raise CampaignError(f"{ref}: geometry file holds no frames")
    idx = (point - 1) if point is not None else 0
    if idx >= len(raw_frames):
        raise CampaignError(
            f"{ref}: point {point} out of range (file has {len(raw_frames)} frames)")
    comment, atoms = raw_frames[idx]
    charge, mult = _enclosing_context(resolved)
    formula_str, sp_id = _geometry_summary(atoms, charge, mult)
    energy = _comment_energy(comment)
    if energy is None:
        energy = _enclosing_explore_energy(resolved, sp_id)
    return {
        "ref": ref,
        "species_id": sp_id,
        "formula": formula_str,
        "charge": charge,
        "mult": mult,
        "energy_eh": energy,
    }


def _inspect_dir_endpoint(ref: str, resolved: Path, point: int | None) -> dict:
    kind = classify_member(resolved)
    if kind == "explore":
        if point is not None:
            raise CampaignError(f"{ref}: an explore folder has no frame :POINT")
        doc = exrecords.read_candidates(resolved / "candidates.json")
        summary = exnetwork.species_summary_for(resolved, doc, strict=True)
        layer = summary["layer"]
        return {
            "ref": ref,
            "species_id": summary["start"]["species_id"],
            "formula": layer["formula"],
            "charge": layer["charge"],
            "mult": layer["mult"],
            "energy_eh": summary["start"]["energy_eh"],
        }
    ensemble_name = _STATE_ENSEMBLE_FILE.get(kind)
    if ensemble_name and (resolved / ensemble_name).is_file():
        return _inspect_xyz_endpoint(ref, resolved / ensemble_name, point)
    xyz = _job_xyz(resolved)
    if xyz is None:
        raise CampaignError(f"{ref}: no geometry file found in {resolved}")
    return _inspect_xyz_endpoint(ref, xyz, point)


def inspect_endpoint(campaign_dir: Path | str, ref: str) -> dict:
    """Resolve and inspect one preparation-edge endpoint (`PATH` or
    `PATH:POINT`) strictly read-only."""
    path_part, point = cmanifest.split_ref(ref)
    resolved = Path(campaign_dir) / path_part
    if not resolved.exists():
        raise CampaignError(f"{ref}: endpoint does not exist")
    if resolved.is_file():
        return _inspect_xyz_endpoint(ref, resolved, point)
    if resolved.is_dir():
        return _inspect_dir_endpoint(ref, resolved, point)
    raise CampaignError(f"{ref}: unsupported endpoint path")


def _leading_comments(path: Path) -> list[str]:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    comments: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("#"):
            break
        comments.append(stripped)
    return comments


def _parse_header_refs(comments: list[str]) -> list[tuple[str, int | None]]:
    """Extract `(raw_parent, point)` references from leading `# chemchi ...`
    provenance comment lines."""
    refs: list[tuple[str, int | None]] = []
    for line in comments:
        match = _PARENT_HEADER_RE.match(line)
        if match is not None:
            point_match = _POINT_HEADER_RE.search(line)
            point = int(point_match.group(1)) if point_match else None
            refs.append((match.group(1).strip(), point))
            continue
        new_match = _NEW_FILE_HEADER_RE.match(line)
        if new_match is not None:
            raw = new_match.group(1).strip().split()[0]
            refs.append((raw, None))
    return refs


def _resolve_candidate_path(raw: str, bases: list[Path]) -> Path | None:
    candidate = Path(raw)
    if candidate.is_absolute():
        if candidate.exists():
            return candidate
        xyz = Path(f"{candidate}.xyz")
        return xyz if xyz.is_file() else None
    for base in bases:
        joined = base / candidate
        if joined.exists():
            return joined
        xyz = Path(f"{joined}.xyz")
        if xyz.is_file():
            return xyz
    return None


def _enclosing_member_dir(path: Path) -> Path | None:
    """Walk upward from `path` (which may be a file inside `scans/.../irc/` or
    a job folder itself) to find its owning explore folder or job folder."""
    cur = path.parent if path.is_file() else path
    for ancestor in (cur, *cur.parents):
        if (ancestor / "candidates.json").is_file():
            return ancestor
    if cur.is_dir():
        try:
            classify_member(cur)
            return cur
        except CampaignError:
            pass
    return None


def _partner_atom_count(explore_dir: Path) -> int | None:
    try:
        doc = exrecords.read_candidates(explore_dir / "candidates.json")
    except Exception:
        return None
    return sum(len(p.get("elements") or []) for p in doc.partners)


def _explore_raw_refs(member_dir: Path) -> list[tuple[str, int | None]]:
    refs: list[tuple[str, int | None]] = []
    try:
        doc = exrecords.read_candidates(member_dir / "candidates.json")
        jobs = explanning.partner_jobs(doc)
    except Exception:
        return refs
    for label, rel_job in sorted(jobs.items()):
        inp = _job_inp(member_dir / rel_job)
        if inp is not None:
            refs.extend(_parse_header_refs(_leading_comments(inp)))
        for pool_dir in (member_dir / "pool" / label, member_dir / "pool"):
            prov = exrecords.read_provenance(pool_dir)
            if prov is not None and isinstance(prov.source, str) and prov.source:
                refs.append(
                    (str(exrecords.provenance_source(pool_dir, prov)), None))
    return refs


def _job_raw_refs(member_dir: Path) -> list[tuple[str, int | None]]:
    refs: list[tuple[str, int | None]] = []
    for file_path in (member_dir / "job.toml", _job_inp(member_dir)):
        if file_path is not None and file_path.is_file():
            refs.extend(_parse_header_refs(_leading_comments(file_path)))
    return refs


def _member_provenance_sources(member_dir: Path, kind: str,
                               bases: list[Path]) -> list[tuple[Path, int | None]]:
    """Return resolved `(parent_path, point)` provenance targets referenced by
    `member_dir`."""
    raw_refs = (_explore_raw_refs(member_dir) if kind == "explore"
                else _job_raw_refs(member_dir))
    found: list[tuple[Path, int | None]] = []
    seen: set[tuple[Path, int | None]] = set()
    search_bases = [member_dir, member_dir.parent, *bases]
    for raw, point in raw_refs:
        resolved = _resolve_candidate_path(raw, search_bases)
        if resolved is None:
            continue
        key = (resolved.resolve(), point)
        if key not in seen:
            seen.add(key)
            found.append((resolved, point))
    return found


def _infer_prep_edge(campaign_dir: Path, child: tuple[Path, str],
                     parent: tuple[Path, Path, str],
                     point: int | None) -> PrepEdge | None:
    """Infer a typed preparation edge between `parent` `(target, dir, kind)`
    and `child` `(dir, kind)` when provenance crosses a preparation step."""
    child_dir, child_kind = child
    parent_target, parent_dir, parent_kind = parent
    parent_rel = cmanifest.relative_path(campaign_dir, parent_target)
    if point is not None:
        parent_rel = f"{parent_rel}:{point}"
    child_rel = cmanifest.relative_path(campaign_dir, child_dir)
    if child_kind in STATE_JOB_KINDS:
        return PrepEdge(kind=child_kind, parent=parent_rel, child=child_rel,
                        job=child_rel)
    if child_kind != "explore":
        return None
    if parent_kind in STATE_JOB_KINDS:
        return PrepEdge(
            kind=parent_kind,
            parent=parent_rel,
            child=child_rel,
            job=cmanifest.relative_path(campaign_dir, parent_dir),
        )
    if parent_kind == "explore":
        doc = exrecords.read_candidates(child_dir / "candidates.json")
        if len(doc.partners) > 1:
            return PrepEdge(kind="add_partner", parent=parent_rel,
                            child=child_rel)
        child_n = _partner_atom_count(child_dir)
        parent_n = _partner_atom_count(parent_dir)
        if child_n is not None and parent_n is not None and child_n < parent_n:
            return PrepEdge(kind="drop_fragment", parent=parent_rel,
                            child=child_rel)
        return None
    if parent_kind == "supplied":
        return PrepEdge(kind="supplied", parent=parent_rel, child=child_rel,
                        job=cmanifest.relative_path(campaign_dir, parent_dir))
    return None


def _record_inferred_edge(edges: list[PrepEdge], edge: PrepEdge,
                          child_kind: str, parent_kind: str) -> None:
    """Append `edge`, or collapse a redundant `state_job[:point] -> explore`
    edge into the existing `ancestor -> state_job` edge of the same state job
    so one state job produces one clean preparation edge."""
    if child_kind == "explore" and parent_kind in STATE_JOB_KINDS and edge.job:
        _p_path, p_point = cmanifest.split_ref(edge.parent)
        target_child = edge.parent if p_point is not None else edge.child
        for idx, prior in enumerate(edges):
            if prior.kind == edge.kind and prior.job == edge.job:
                edges[idx] = PrepEdge(
                    kind=prior.kind,
                    parent=prior.parent,
                    child=target_child,
                    job=prior.job,
                    note=prior.note,
                )
                return
    edges.append(edge)


@dataclass
class Walk:
    """What a provenance walk found: the members and preparation edges inside
    the pot, oldest first, and the recorded ancestors outside it, which it
    names instead of registering."""
    members: list[Member]
    edges: list[PrepEdge]
    outside: list[str]


def _inside(path: Path, pot: Path) -> bool:
    return path.resolve().is_relative_to(pot)


def walk_provenance(campaign_dir: Path | str, root: Path | str,
                    member_path: Path | str) -> Walk:
    """Walk recorded provenance (`provenance.json` and `# chemchi ...` headers)
    starting from `member_path`, returning ancestors + `member_path` in
    oldest-first order together with any inferred preparation edges. An
    ancestor outside the pot directory is neither visited nor joined by an
    edge: a copied or moved pot whose records still name the old location
    would otherwise pull that study's steps into its own manifest."""
    camp = Path(campaign_dir).resolve()
    bases = [Path(root).resolve(), camp, camp.parent]
    walk = Walk(members=[], edges=[], outside=[])
    visited: set[Path] = set()

    def visit(directory: Path) -> None:
        real = directory.resolve()
        if real in visited:
            return
        visited.add(real)
        kind = classify_member(real)
        for parent_target, point in _member_provenance_sources(real, kind, bases):
            parent_dir = _enclosing_member_dir(parent_target)
            if parent_dir is None or parent_dir.resolve() == real:
                continue
            if not _inside(parent_dir, camp):
                shown = str(parent_target.resolve())
                if shown not in walk.outside:
                    walk.outside.append(shown)
                continue
            parent_kind = classify_member(parent_dir)
            visit(parent_dir)
            edge = _infer_prep_edge(
                camp, (real, kind), (parent_target, parent_dir, parent_kind),
                point)
            if edge is not None:
                _record_inferred_edge(walk.edges, edge, kind, parent_kind)
        walk.members.append(
            Member(path=cmanifest.relative_path(camp, real), kind=kind))

    visit(Path(member_path))
    return walk


def _merge_members(manifest: CampaignManifest,
                   candidates_list: list[Member]) -> list[Member]:
    existing = {m.path: m for m in manifest.members}
    added: list[Member] = []
    for member in candidates_list:
        prior = existing.get(member.path)
        if prior is not None:
            if prior.kind != member.kind:
                raise CampaignError(
                    f"{member.path}: already registered as {prior.kind}, "
                    f"not {member.kind}")
            continue
        manifest.members.append(member)
        existing[member.path] = member
        added.append(member)
    return added


def _merge_edges(manifest: CampaignManifest,
                 candidates_list: list[PrepEdge]) -> list[PrepEdge]:
    seen = {edge.key() for edge in manifest.prep_edges}
    added: list[PrepEdge] = []
    for edge in candidates_list:
        if edge.key() in seen:
            continue
        manifest.prep_edges.append(edge)
        seen.add(edge.key())
        added.append(edge)
    return added


def _build_explicit_edge(campaign_dir: Path, root: Path, edge: dict,
                         default_child: Path | None) -> PrepEdge:
    kind = str(edge.get("kind") or "")
    if kind not in PREP_KINDS:
        raise CampaignError(
            f"unknown preparation edge kind {kind!r} "
            f"(expected one of {', '.join(PREP_KINDS)})")
    raw_parent = edge.get("parent")
    if not raw_parent:
        raise CampaignError("--edge requires --from REF")
    raw_child = edge.get("child") or (str(default_child) if default_child else None)
    if not raw_child:
        raise CampaignError("--edge requires --to REF or a MEMBER argument")
    parent_rel = cmanifest.relative_ref(campaign_dir, str(raw_parent), base=root)
    child_rel = cmanifest.relative_ref(campaign_dir, str(raw_child), base=root)
    job_raw = edge.get("job")
    job_rel = (cmanifest.relative_ref(campaign_dir, str(job_raw), base=root)
               if job_raw else None)
    # Validate both endpoints exist and can be read before mutating the manifest.
    inspect_endpoint(campaign_dir, parent_rel)
    inspect_endpoint(campaign_dir, child_rel)
    if job_rel is not None and not (campaign_dir / job_rel).is_dir():
        raise CampaignError(f"{job_raw}: --job folder does not exist")
    return PrepEdge(kind=kind, parent=parent_rel, child=child_rel,
                    job=job_rel, note=str(edge.get("note") or ""))


def _resolve_member_arg(raw: str, root: Path, campaign_dir: Path) -> Path:
    path = Path(raw)
    if path.is_absolute():
        return path
    if path.exists():
        return path
    for base in (root, campaign_dir):
        joined = base / path
        if joined.exists():
            return joined
    return path


def add_to_campaign(campaign_dir: Path | str, root: Path | str,
                    members: list[str], *, walk: bool = True,
                    edge: dict | None = None) -> dict:
    """Add members (optionally walking provenance) and/or an explicit
    preparation edge to `campaign.toml`, atomically updating the manifest."""
    camp = Path(campaign_dir)
    root_path = Path(root)
    manifest = cmanifest.read_manifest(camp)
    if not members and edge is None:
        raise CampaignError("pot add requires at least one MEMBER or --edge")

    new_members: list[Member] = []
    new_edges: list[PrepEdge] = []
    outside: list[str] = []
    resolved_args: list[Path] = []
    for raw in members:
        resolved = _resolve_member_arg(raw, root_path, camp)
        resolved_args.append(resolved)
        if walk:
            found = walk_provenance(camp, root_path, resolved)
            new_members.extend(found.members)
            new_edges.extend(found.edges)
            outside.extend(path for path in found.outside if path not in outside)
        else:
            kind = classify_member(resolved)
            new_members.append(
                Member(path=cmanifest.relative_path(camp, resolved), kind=kind))

    if edge is not None:
        default_child = resolved_args[0] if resolved_args else None
        new_edges.append(_build_explicit_edge(camp, root_path, edge, default_child))

    added_members = _merge_members(manifest, new_members)
    added_edges = _merge_edges(manifest, new_edges)
    cmanifest.write_manifest(camp, manifest)
    return {
        "schema": CAMPAIGN_SCHEMA,
        "name": manifest.name,
        "folder": str(camp),
        "added_members": [m.as_dict() for m in added_members],
        "added_edges": [e.as_dict() for e in added_edges],
        "outside": outside,
        "total_members": len(manifest.members),
        "total_edges": len(manifest.prep_edges),
    }


def _layer_key(layer: dict) -> tuple:
    return (layer["formula"], layer["charge"], layer["mult"],
            layer["method"], layer["solvent"])


def _group_layers(inspected_members: list[dict]) -> tuple[list[dict], list[dict]]:
    """Group inspected members by exact layer `(formula, charge, mult, method,
    solvent)` and detect composition-matched `(method, solvent)` mismatches."""
    by_layer: dict[tuple, list[str]] = {}
    by_comp: dict[tuple, dict[tuple, list[str]]] = {}
    for row in inspected_members:
        layer = row["layer"]
        lkey = _layer_key(layer)
        by_layer.setdefault(lkey, []).append(row["path"])
        ckey = (layer["formula"], layer["charge"], layer["mult"])
        ms_key = (layer["method"], layer["solvent"])
        by_comp.setdefault(ckey, {}).setdefault(ms_key, []).append(row["path"])

    layers = [
        {
            "formula": key[0],
            "charge": key[1],
            "mult": key[2],
            "method": key[3],
            "solvent": key[4],
            "members": paths,
        }
        for key, paths in sorted(
            by_layer.items(),
            key=lambda item: (str(item[0][0] or ""), item[0][1] is None,
                              item[0][1] or 0, str(item[0][3] or ""),
                              str(item[0][4] or "")))
    ]
    mismatches = []
    for ckey, levels in sorted(by_comp.items(), key=lambda item: str(item[0])):
        if len(levels) > 1:
            mismatches.append({
                "formula": ckey[0],
                "charge": ckey[1],
                "mult": ckey[2],
                "levels": [
                    {"method": ms[0], "solvent": ms[1], "members": paths}
                    for ms, paths in sorted(
                        levels.items(),
                        key=lambda item: (str(item[0][0] or ""), str(item[0][1] or "")))
                ],
            })
    return layers, mismatches


def campaign_status(campaign_dir: Path | str) -> dict:
    """Inspect every member and preparation edge in `campaign.toml` strictly
    read-only, grouping layers and flagging method/solvent mismatches."""
    camp = Path(campaign_dir)
    manifest = cmanifest.read_manifest(camp)
    members = [inspect_member(camp, member) for member in manifest.members]
    edges = []
    for edge in manifest.prep_edges:
        parent_info = inspect_endpoint(camp, edge.parent)
        child_info = inspect_endpoint(camp, edge.child)
        edges.append({
            **edge.as_dict(),
            "parent_info": parent_info,
            "child_info": child_info,
        })
    layers, mismatches = _group_layers(members)
    return {
        "schema": CAMPAIGN_SCHEMA,
        "name": manifest.name,
        "folder": str(camp),
        "conditions": (manifest.conditions.as_dict()
                       if manifest.conditions is not None else None),
        "members": members,
        "prep_edges": edges,
        "layers": layers,
        "mismatches": mismatches,
    }
