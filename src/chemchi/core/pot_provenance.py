"""Pot provenance walking, job registration, a step's parent and the
pot-level status.

Walks a job folder's leading `# chemchi ...` comment headers to pull ancestor
job folders and infer typed preparation edges, adds them to the pot document,
finds the step a new step starts from, and reads a loaded `PotGraph` into
`pot status`'s document. Members are only ever read.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .pot_shared import STEP_FILE, dir_lock
from . import legacy
from . import pot_manifest as pmanifest
from . import pot_records as exrecords
from .pot_graph import (
    LayerKey,
    PotGraph,
    classify_member,
    inspect_endpoint,
    job_inp,
    level_mismatches,
)
from .pot_manifest import (
    POT_SCHEMA,
    PREP_KINDS,
    STATE_JOB_KINDS,
    Member,
    PotError,
    PotManifest,
    PrepEdge,
)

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


def _existing(path: Path) -> Path | None:
    """`path`, or its `.xyz` file, where it lies: in place, or where a pruned
    step's rename map moved it."""
    def found(here: Path) -> Path | None:
        if here.exists():
            return here
        xyz = Path(f"{here}.xyz")
        return xyz if xyz.is_file() else None

    held = found(path)
    if held is not None:
        return held
    moved = exrecords.pruned_path(path)
    return None if moved is None else found(moved)


def _resolve_candidate_path(raw: str, bases: list[Path]) -> Path | None:
    candidate = Path(raw)
    if candidate.is_absolute():
        return _existing(candidate)
    for base in bases:
        found = _existing(base / candidate)
        if found is not None:
            return found
    return None


def _enclosing_member_dir(path: Path) -> Path | None:
    """Walk upward from `path` (which may be a file inside `grids/.../irc/` or
    a job folder itself) to find its owning step or job folder."""
    cur = path.parent if path.is_file() else path
    for ancestor in (cur, *cur.parents):
        if (ancestor / STEP_FILE).is_file():
            return ancestor
    if cur.is_dir():
        try:
            classify_member(cur)
            return cur
        except PotError:
            pass
    return None


def _job_raw_refs(member_dir: Path) -> list[tuple[str, int | None]]:
    refs: list[tuple[str, int | None]] = []
    for file_path in (member_dir / "job.toml", job_inp(member_dir)):
        if file_path is not None and file_path.is_file():
            refs.extend(_parse_header_refs(_leading_comments(file_path)))
    return refs


def job_parent_refs(job_dir: Path,
                    bases: list[Path]) -> list[tuple[Path, int | None]]:
    """Resolved `(parent_path, point)` provenance targets named in `job_dir`'s
    input headers, searching `job_dir`, its parent, and `bases`."""
    return _member_provenance_sources(job_dir, bases)


def _member_provenance_sources(member_dir: Path,
                               bases: list[Path]) -> list[tuple[Path, int | None]]:
    """Return resolved `(parent_path, point)` provenance targets the job
    folder `member_dir`'s input headers name."""
    raw_refs = _job_raw_refs(member_dir)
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


def step_parent(step: Path, partner_jobs: list[Path]) -> dict | None:
    """The step a new step starts from, as its `parent` section records it:
    the first partner job whose provenance names a geometry inside another
    step, as that step's path relative to this one and the species id of
    that geometry (in the other step's charge and multiplicity), so the link
    names the species, not a file the other step may later rename. None when
    no partner came from another step."""
    step = Path(step)
    for job_dir in partner_jobs:
        for target, point in _member_provenance_sources(Path(job_dir), [step]):
            target = target.resolve()
            owner = next((ancestor for ancestor in (target, *target.parents)
                          if (ancestor / STEP_FILE).is_file()), None)
            if owner is None or owner.resolve() == step.resolve():
                continue
            ref = f"{target}:{point}" if point is not None else str(target)
            try:
                species = inspect_endpoint(owner, ref).species_id
            except PotError:
                species = None
            if species is None:
                continue
            return {"step": pmanifest.relative_path(step, owner),
                    "species": species}
    return None


def _infer_prep_edge(pot_dir: Path, child: tuple[Path, str],
                     parent_target: Path, point: int | None) -> PrepEdge | None:
    """The typed preparation edge a state job `child` `(dir, kind)` makes
    from the geometry `parent_target` it was derived from; None for a child
    that is no state job."""
    child_dir, child_kind = child
    if child_kind not in STATE_JOB_KINDS:
        return None
    parent_rel = pmanifest.relative_path(pot_dir, parent_target)
    if point is not None:
        parent_rel = f"{parent_rel}:{point}"
    child_rel = pmanifest.relative_path(pot_dir, child_dir)
    return PrepEdge(kind=child_kind, parent=parent_rel, child=child_rel,
                    job=child_rel)


@dataclass
class Walk:
    """What a provenance walk found: the members and preparation edges inside
    the pot, oldest first, and the recorded ancestors outside it, which it
    names instead of registering. A step the walk reaches is listed among
    the members but not walked further: a step is found by its step
    document, and its own parent is its `parent` section."""
    members: list[Member]
    edges: list[PrepEdge]
    outside: list[str]


def _inside(path: Path, pot: Path) -> bool:
    return path.resolve().is_relative_to(pot)


def walk_provenance(pot_dir: Path | str, root: Path | str,
                    member_path: Path | str) -> Walk:
    """Walk recorded provenance (`# chemchi ...` headers) starting from the
    job folder `member_path`, returning ancestors + `member_path` in
    oldest-first order together with any inferred preparation edges. An
    ancestor outside the pot directory is neither visited nor joined by an
    edge: a copied or moved pot whose records still name the old location
    would otherwise pull that study's steps into its own manifest."""
    pot = Path(pot_dir).resolve()
    bases = [Path(root).resolve(), pot, pot.parent]
    walk = Walk(members=[], edges=[], outside=[])
    visited: set[Path] = set()

    def visit(directory: Path) -> None:
        real = directory.resolve()
        if real in visited:
            return
        visited.add(real)
        kind = classify_member(real)
        if kind == "step":
            walk.members.append(
                Member(path=pmanifest.relative_path(pot, real), kind=kind))
            return
        for parent_target, point in _member_provenance_sources(real, bases):
            parent_dir = _enclosing_member_dir(parent_target)
            if parent_dir is None or parent_dir.resolve() == real:
                continue
            if not _inside(parent_dir, pot):
                shown = str(parent_target.resolve())
                if shown not in walk.outside:
                    walk.outside.append(shown)
                continue
            visit(parent_dir)
            edge = _infer_prep_edge(pot, (real, kind), parent_target, point)
            if edge is not None:
                walk.edges.append(edge)
        walk.members.append(
            Member(path=pmanifest.relative_path(pot, real), kind=kind))

    visit(Path(member_path))
    return walk


def _merge_jobs(manifest: PotManifest,
                candidates_list: list[Member]) -> list[Member]:
    existing = {m.path: m for m in manifest.jobs}
    added: list[Member] = []
    for member in candidates_list:
        prior = existing.get(member.path)
        if prior is not None:
            if prior.kind != member.kind:
                raise PotError(
                    f"{member.path}: already registered as {prior.kind}, "
                    f"not {member.kind}")
            continue
        manifest.jobs.append(member)
        existing[member.path] = member
        added.append(member)
    return added


def _merge_edges(manifest: PotManifest,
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


def _build_explicit_edge(pot_dir: Path, root: Path, edge: dict,
                         default_child: Path | None) -> PrepEdge:
    kind = str(edge.get("kind") or "")
    if kind not in PREP_KINDS:
        raise PotError(
            f"unknown preparation edge kind {kind!r} "
            f"(expected one of {', '.join(PREP_KINDS)})")
    raw_parent = edge.get("parent")
    if not raw_parent:
        raise PotError("--edge requires --from REF")
    raw_child = edge.get("child") or (str(default_child) if default_child else None)
    if not raw_child:
        raise PotError("--edge requires --to REF or a MEMBER argument")
    parent_rel = pmanifest.relative_ref(pot_dir, str(raw_parent), base=root)
    child_rel = pmanifest.relative_ref(pot_dir, str(raw_child), base=root)
    job_raw = edge.get("job")
    job_rel = (pmanifest.relative_ref(pot_dir, str(job_raw), base=root)
               if job_raw else None)
    # Validate both endpoints exist and can be read before mutating the manifest.
    inspect_endpoint(pot_dir, parent_rel)
    inspect_endpoint(pot_dir, child_rel)
    if job_rel is not None and not (pot_dir / job_rel).is_dir():
        raise PotError(f"{job_raw}: --job folder does not exist")
    return PrepEdge(kind=kind, parent=parent_rel, child=child_rel,
                    job=job_rel, note=str(edge.get("note") or ""))


def add_to_pot(pot_dir: Path | str, root: Path | str,
               members: list[str], *, walk: bool = True,
               edge: dict | None = None) -> dict:
    """Register state or supplied job folders (optionally walking their
    provenance) and/or an explicit preparation edge in the pot document,
    atomically. A step is refused: the pot finds it by its step document."""
    pot = Path(pot_dir)
    root_path = Path(root)
    if not pot.is_dir():
        pmanifest.read_manifest(pot)
    if not members and edge is None:
        raise PotError("pot add requires at least one JOB or --edge")

    with dir_lock(pot):
        manifest = pmanifest.read_manifest(pot)
        new_members: list[Member] = []
        new_edges: list[PrepEdge] = []
        outside: list[str] = []
        resolved_args: list[Path] = []
        for raw in members:
            resolved = pmanifest.resolve_user_path(raw, root_path, pot)
            resolved_args.append(resolved)
            kind = classify_member(resolved)
            if kind == "step":
                raise PotError(
                    f"{raw}: a step is not registered: the pot finds every folder "
                    f"under it holding {STEP_FILE}")
            if walk:
                found = walk_provenance(pot, root_path, resolved)
                new_members.extend(m for m in found.members if m.kind != "step")
                new_edges.extend(found.edges)
                outside.extend(path for path in found.outside if path not in outside)
            else:
                new_members.append(
                    Member(path=pmanifest.relative_path(pot, resolved), kind=kind))

        if edge is not None:
            default_child = resolved_args[0] if resolved_args else None
            new_edges.append(_build_explicit_edge(pot, root_path, edge, default_child))

        added_jobs = _merge_jobs(manifest, new_members)
        added_edges = _merge_edges(manifest, new_edges)
        pmanifest.write_manifest(pot, manifest)
        return {
            "schema": POT_SCHEMA,
            "name": manifest.name,
            "folder": str(pot),
            "added_jobs": [m.as_dict() for m in added_jobs],
            "added_edges": [e.as_dict() for e in added_edges],
            "outside": outside,
            "total_jobs": len(manifest.jobs),
            "total_edges": len(manifest.prep_edges),
        }


def _status_layers(rows: list[dict]) -> list[dict]:
    """Members grouped by exact layer, in formula, charge, method and solvent
    order."""
    by_layer: dict[LayerKey, list[str]] = {}
    for row in rows:
        by_layer.setdefault(LayerKey.of(row["layer"]), []).append(row["path"])
    ordered = sorted(by_layer.items(), key=lambda item: (
        str(item[0].formula or ""), item[0].charge is None, item[0].charge or 0,
        str(item[0].method or ""), str(item[0].solvent or "")))
    return [{**key.as_dict(), "members": paths} for key, paths in ordered]


def pot_status(graph: PotGraph) -> dict:
    """Every member and preparation edge of the pot, read strictly
    read-only, its layers grouped and its method/solvent mismatches flagged
    (here, unlike a route, a mismatch is reported, not refused)."""
    rows = graph.member_rows
    edges = [{**tr.edge.as_dict(), "parent_info": tr.parent.as_dict(),
              "child_info": tr.child.as_dict()}
             for tr in graph.transitions]
    mismatches = level_mismatches(
        (row["path"], LayerKey.of(row["layer"])) for row in rows)
    return {
        "schema": POT_SCHEMA,
        "name": graph.name,
        "folder": str(graph.pot_dir),
        "conditions": (graph.manifest.conditions.as_dict()
                       if graph.manifest.conditions is not None else None),
        "members": rows,
        "prep_edges": edges,
        "layers": _status_layers(rows),
        "mismatches": [m.as_dict() for m in mismatches],
    }
