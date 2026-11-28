"""Pot / campaign manifest (`pot.toml`, backwards-compatible with `campaign.toml`):
schema, validation, and atomic I/O.

A pot (or campaign) is a named set of read-only member folders (explore folders
and state/supplied jobs), optional reaction `[conditions]`, an optional
`[target]`, and typed preparation edges linking species across generations. The
pot owns only its own manifest (and derived views); it never copies, moves, or
modifies a member folder.
"""
from __future__ import annotations

import json
import math
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

POT_MANIFEST_FILE = "pot.toml"
MANIFEST_FILE = "campaign.toml"
CAMPAIGN_SCHEMA = 1
DEFAULT_TEMPERATURE_K = 298.15

MEMBER_KINDS = ("explore", "protonate", "deprotonate", "tautomerize", "supplied")
STATE_JOB_KINDS = ("protonate", "deprotonate", "tautomerize")
PREP_KINDS = (
    "protonate", "deprotonate", "tautomerize",
    "add_partner", "drop_fragment", "supplied",
)
TARGET_KINDS = ("motif", "smiles")
MEDIUM_KINDS = ("acidic", "neutral", "basic")
REAGENT_ROLES = ("substrate", "reagent", "catalyst", "acid", "base", "solvent")

_POINT_SUFFIX_RE = re.compile(r"^(.*):([0-9]+)$")


class CampaignError(Exception):
    """A campaign manifest, member, or preparation edge cannot be read or is
    invalid."""


@dataclass(frozen=True)
class Member:
    """One member directory referenced by relative path from the campaign."""

    path: str
    kind: str

    def as_dict(self) -> dict[str, str]:
        return {"path": self.path, "kind": self.kind}


@dataclass(frozen=True)
class PrepEdge:
    """One non-barrier preparation edge linking a parent and child reference."""

    kind: str
    parent: str
    child: str
    job: str | None = None
    note: str = ""

    def key(self) -> tuple[str, str, str, str | None]:
        return (self.kind, self.parent, self.child, self.job)

    def as_dict(self) -> dict[str, str | None]:
        return {
            "kind": self.kind,
            "parent": self.parent,
            "child": self.child,
            "job": self.job,
            "note": self.note,
        }


@dataclass(frozen=True)
class Target:
    """The campaign's stored Target: either a Motif (`kind == "motif"`) or an
    exact species (`kind == "smiles"`, with optional multiplicity)."""

    kind: str
    value: str
    mult: int | None = None

    def as_dict(self) -> dict[str, object]:
        doc: dict[str, object] = {"kind": self.kind, "value": self.value}
        if self.kind == "smiles":
            doc["mult"] = self.mult if self.mult is not None else 1
        return doc


@dataclass(frozen=True)
class Reagent:
    """One named species present in the pot (`smiles` or `job` path, plus
    optional `role` tag)."""

    name: str
    smiles: str | None = None
    job: str | None = None
    role: str | None = None

    def as_dict(self) -> dict[str, str | None]:
        return {
            "name": self.name,
            "smiles": self.smiles,
            "job": self.job,
            "role": self.role,
        }


@dataclass(frozen=True)
class Conditions:
    """Reaction environment stored under `[conditions]` in `pot.toml`."""

    solvent: str | None = None
    temperature_k: float = DEFAULT_TEMPERATURE_K
    medium: str | None = None
    ph: float | None = None
    reagents: tuple[Reagent, ...] = ()
    acid_ref: str | None = None
    base_ref: str | None = None
    ref_pka: float | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "solvent": self.solvent,
            "temperature_k": self.temperature_k,
            "medium": self.medium,
            "ph": self.ph,
            "reagents": [r.as_dict() for r in self.reagents],
            "acid_ref": self.acid_ref,
            "base_ref": self.base_ref,
            "ref_pka": self.ref_pka,
        }


@dataclass
class CampaignManifest:
    """The parsed `pot.toml` or `campaign.toml` document."""

    schema: int
    name: str
    members: list[Member] = field(default_factory=list)
    prep_edges: list[PrepEdge] = field(default_factory=list)
    target: Target | None = None
    conditions: Conditions | None = None


def manifest_path(campaign_dir: Path | str) -> Path:
    """Path to `campaign.toml` inside `campaign_dir`."""
    return Path(campaign_dir) / MANIFEST_FILE


def pot_manifest_path(pot_dir: Path | str) -> Path:
    """Path to `pot.toml` inside `pot_dir`."""
    return Path(pot_dir) / POT_MANIFEST_FILE


def resolve_manifest_path(directory: Path | str) -> Path | None:
    """Return `pot.toml` if present in `directory`, else `campaign.toml` if
    present, else `None`."""
    base = Path(directory)
    pot_file = base / POT_MANIFEST_FILE
    if pot_file.is_file():
        return pot_file
    camp_file = base / MANIFEST_FILE
    if camp_file.is_file():
        return camp_file
    return None


def split_ref(ref: str) -> tuple[str, int | None]:
    """Split a `PATH[:POINT]` reference into `(path_str, point)`. A point is a
    1-based integer frame index; `:0` is refused."""
    text = ref.strip()
    if not text:
        raise CampaignError("an empty reference is not valid")
    match = _POINT_SUFFIX_RE.match(text)
    if match is None:
        return text, None
    path_part, digits = match.group(1), match.group(2)
    if not path_part:
        raise CampaignError(f"{ref!r}: missing path before :{digits}")
    point = int(digits)
    if point < 1:
        raise CampaignError(f"{ref!r}: point index must be at least 1")
    return path_part, point


def _posix_relpath(target: Path, base: Path) -> str:
    return Path(os.path.relpath(target.resolve(), base.resolve())).as_posix()


def relative_path(campaign_dir: Path | str, target: Path | str) -> str:
    """Normalize `target` as a POSIX path relative to `campaign_dir`."""
    return _posix_relpath(Path(target), Path(campaign_dir))


def relative_ref(campaign_dir: Path | str, ref: str,
                 *, base: Path | str | None = None) -> str:
    """Normalize a `PATH[:POINT]` reference relative to `campaign_dir`.
    Relative inputs are resolved from `base` (default: current directory) when
    they exist there, else from `campaign_dir`."""
    path_part, point = split_ref(ref)
    raw = Path(path_part)
    camp = Path(campaign_dir)
    if raw.is_absolute():
        resolved = raw
    elif base is not None and (Path(base) / raw).exists():
        resolved = Path(base) / raw
    elif raw.exists():
        resolved = raw
    else:
        resolved = camp / raw
    rel = _posix_relpath(resolved, camp)
    return f"{rel}:{point}" if point is not None else rel


def _parse_member(entry: object, index: int, source: str) -> Member:
    if not isinstance(entry, dict):
        raise CampaignError(f"{source}: members[{index}] must be a table")
    path = entry.get("path")
    kind = entry.get("kind")
    if not isinstance(path, str) or not path.strip():
        raise CampaignError(f"{source}: members[{index}] lacks a valid path")
    if not isinstance(kind, str) or kind not in MEMBER_KINDS:
        raise CampaignError(
            f"{source}: members[{index}] has unknown kind {kind!r} "
            f"(expected one of {', '.join(MEMBER_KINDS)})")
    return Member(path=path.strip(), kind=kind)


def _parse_prep_edge(entry: object, index: int, source: str) -> PrepEdge:
    if not isinstance(entry, dict):
        raise CampaignError(f"{source}: prep_edges[{index}] must be a table")
    kind = entry.get("kind")
    parent = entry.get("parent")
    child = entry.get("child")
    job = entry.get("job")
    note = entry.get("note", "")
    if not isinstance(kind, str) or kind not in PREP_KINDS:
        raise CampaignError(
            f"{source}: prep_edges[{index}] has unknown kind {kind!r} "
            f"(expected one of {', '.join(PREP_KINDS)})")
    if not isinstance(parent, str) or not parent.strip():
        raise CampaignError(f"{source}: prep_edges[{index}] lacks parent")
    if not isinstance(child, str) or not child.strip():
        raise CampaignError(f"{source}: prep_edges[{index}] lacks child")
    if job is not None and (not isinstance(job, str) or not job.strip()):
        raise CampaignError(f"{source}: prep_edges[{index}] has invalid job")
    if not isinstance(note, str):
        raise CampaignError(f"{source}: prep_edges[{index}] note must be a string")
    split_ref(parent)
    split_ref(child)
    return PrepEdge(
        kind=kind,
        parent=parent.strip(),
        child=child.strip(),
        job=job.strip() if isinstance(job, str) else None,
        note=note,
    )


def _parse_target(entry: object, source: str) -> Target | None:
    if entry is None:
        return None
    if not isinstance(entry, dict):
        raise CampaignError(f"{source}: target must be a table")
    kind = entry.get("kind")
    value = entry.get("value")
    mult = entry.get("mult")
    if not isinstance(kind, str) or kind not in TARGET_KINDS:
        raise CampaignError(
            f"{source}: target has unknown kind {kind!r} "
            f"(expected one of {', '.join(TARGET_KINDS)})")
    if not isinstance(value, str) or not value.strip():
        raise CampaignError(f"{source}: target lacks a valid value")
    if mult is not None:
        if kind != "smiles":
            raise CampaignError(f"{source}: target mult applies only to smiles targets")
        if isinstance(mult, bool) or not isinstance(mult, int) or mult < 1:
            raise CampaignError(f"{source}: target mult must be a positive integer")
    return Target(kind=kind, value=value.strip(), mult=mult)


def _is_finite_number(val: object) -> bool:
    return (not isinstance(val, bool) and isinstance(val, (int, float))
            and math.isfinite(float(val)))


def _clean_opt_str(val: object, label: str, source: str) -> str | None:
    if val is None:
        return None
    if not isinstance(val, str) or not val.strip():
        raise CampaignError(f"{source}: {label} must be a non-empty string")
    return val.strip()


def validate_reagent(reagent: Reagent,
                     source: str = POT_MANIFEST_FILE) -> Reagent:
    """Validate one `Reagent` entry, normalizing stripped strings."""
    if not isinstance(reagent.name, str) or not reagent.name.strip():
        raise CampaignError(f"{source}: reagent name must be a non-empty string")
    smiles = _clean_opt_str(reagent.smiles, f"reagent {reagent.name!r} smiles", source)
    job = _clean_opt_str(reagent.job, f"reagent {reagent.name!r} job", source)
    role = _clean_opt_str(reagent.role, f"reagent {reagent.name!r} role", source)
    if (smiles is None) == (job is None):
        raise CampaignError(
            f"{source}: reagent {reagent.name!r} must set exactly one of smiles or job")
    return Reagent(name=reagent.name.strip(), smiles=smiles, job=job, role=role)


def _validate_ref_pair(cond: Conditions,
                       source: str) -> tuple[str | None, str | None, float | None]:
    acid_ref = _clean_opt_str(cond.acid_ref, "conditions.acid_ref", source)
    base_ref = _clean_opt_str(cond.base_ref, "conditions.base_ref", source)
    ref_pka: float | None = None
    if cond.ref_pka is not None:
        if not _is_finite_number(cond.ref_pka):
            raise CampaignError(f"{source}: conditions.ref_pka must be a finite number")
        ref_pka = float(cond.ref_pka)
    provided = sum(x is not None for x in (acid_ref, base_ref, ref_pka))
    if provided not in (0, 3):
        raise CampaignError(
            f"{source}: conditions acid_ref, base_ref, and ref_pka must all be set together")
    return acid_ref, base_ref, ref_pka


def validate_conditions(cond: Conditions,
                        source: str = POT_MANIFEST_FILE) -> Conditions:
    """Validate and normalize a `[conditions]` block."""
    solvent = _clean_opt_str(cond.solvent, "conditions.solvent", source)
    if not _is_finite_number(cond.temperature_k) or float(cond.temperature_k) <= 0:
        raise CampaignError(
            f"{source}: conditions.temperature_k must be a positive number")
    temp = float(cond.temperature_k)
    medium: str | None = None
    if cond.medium is not None:
        if not isinstance(cond.medium, str) or cond.medium.strip() not in MEDIUM_KINDS:
            raise CampaignError(
                f"{source}: conditions.medium {cond.medium!r} is unknown "
                f"(expected one of {', '.join(MEDIUM_KINDS)})")
        medium = cond.medium.strip()
    ph: float | None = None
    if cond.ph is not None:
        if not _is_finite_number(cond.ph):
            raise CampaignError(f"{source}: conditions.ph must be a finite number")
        ph = float(cond.ph)
    seen: set[str] = set()
    cleaned_reagents: list[Reagent] = []
    for item in cond.reagents:
        clean = validate_reagent(item, source=source)
        if clean.name in seen:
            raise CampaignError(f"{source}: duplicate reagent name {clean.name!r}")
        seen.add(clean.name)
        cleaned_reagents.append(clean)
    acid_ref, base_ref, ref_pka = _validate_ref_pair(cond, source)
    return Conditions(
        solvent=solvent,
        temperature_k=temp,
        medium=medium,
        ph=ph,
        reagents=tuple(cleaned_reagents),
        acid_ref=acid_ref,
        base_ref=base_ref,
        ref_pka=ref_pka,
    )


def _parse_reagent(entry: object, index: int, source: str) -> Reagent:
    if not isinstance(entry, dict):
        raise CampaignError(f"{source}: conditions.reagents[{index}] must be a table")
    raw_name = entry.get("name")
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise CampaignError(f"{source}: conditions.reagents[{index}] lacks a valid name")
    return validate_reagent(
        Reagent(
            name=raw_name,
            smiles=entry.get("smiles"),
            job=entry.get("job"),
            role=entry.get("role"),
        ),
        source=source,
    )


def _parse_conditions(entry: object, source: str) -> Conditions | None:
    if entry is None:
        return None
    if not isinstance(entry, dict):
        raise CampaignError(f"{source}: conditions must be a table")
    raw_reagents = entry.get("reagents", [])
    if not isinstance(raw_reagents, list):
        raise CampaignError(f"{source}: conditions.reagents must be an array of tables")
    reagents = tuple(_parse_reagent(item, idx, source)
                     for idx, item in enumerate(raw_reagents))
    raw_temp = entry.get("temperature_k", DEFAULT_TEMPERATURE_K)
    return validate_conditions(
        Conditions(
            solvent=entry.get("solvent"),
            temperature_k=raw_temp,
            medium=entry.get("medium"),
            ph=entry.get("ph"),
            reagents=reagents,
            acid_ref=entry.get("acid_ref"),
            base_ref=entry.get("base_ref"),
            ref_pka=entry.get("ref_pka"),
        ),
        source=source,
    )


def read_manifest(campaign_dir: Path | str) -> CampaignManifest:
    """Read and validate `pot.toml` (falling back to `campaign.toml`) in
    `campaign_dir`."""
    path = resolve_manifest_path(campaign_dir)
    if path is None:
        expected = pot_manifest_path(campaign_dir)
        raise CampaignError(
            f"{expected}: no pot or campaign manifest found; run "
            f"`chemchi pot init {campaign_dir}` first")
    source = path.name
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CampaignError(
            f"{path}: cannot be read ({getattr(exc, 'strerror', None) or exc})"
        ) from None
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise CampaignError(f"{path}: malformed TOML ({exc})") from None
    schema = doc.get("schema")
    if schema != CAMPAIGN_SCHEMA:
        raise CampaignError(
            f"{path}: schema {schema!r} is unknown (expected {CAMPAIGN_SCHEMA})")
    name = doc.get("name")
    if not isinstance(name, str) or not name.strip():
        raise CampaignError(f"{path}: campaign name must be a non-empty string")
    raw_members = doc.get("members", [])
    raw_edges = doc.get("prep_edges", [])
    if not isinstance(raw_members, list) or not isinstance(raw_edges, list):
        raise CampaignError(f"{path}: members and prep_edges must be arrays of tables")
    members = [_parse_member(item, idx, source) for idx, item in enumerate(raw_members)]
    edges = [_parse_prep_edge(item, idx, source) for idx, item in enumerate(raw_edges)]
    target = _parse_target(doc.get("target"), source)
    conditions = _parse_conditions(doc.get("conditions"), source)
    return CampaignManifest(schema=CAMPAIGN_SCHEMA, name=name.strip(),
                            members=members, prep_edges=edges, target=target,
                            conditions=conditions)


def _quote(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _render_reagent(reagent: Reagent) -> list[str]:
    lines = ["", "[[conditions.reagents]]", f"name = {_quote(reagent.name)}"]
    if reagent.smiles is not None:
        lines.append(f"smiles = {_quote(reagent.smiles)}")
    if reagent.job is not None:
        lines.append(f"job = {_quote(reagent.job)}")
    if reagent.role is not None:
        lines.append(f"role = {_quote(reagent.role)}")
    return lines


def _render_conditions(conditions: Conditions) -> list[str]:
    lines = ["", "[conditions]"]
    for key, val in (
        ("solvent", conditions.solvent),
        ("medium", conditions.medium),
        ("acid_ref", conditions.acid_ref),
        ("base_ref", conditions.base_ref),
    ):
        if val is not None:
            lines.append(f"{key} = {_quote(val)}")
    lines.append(f"temperature_k = {conditions.temperature_k:g}")
    if conditions.ph is not None:
        lines.append(f"ph = {conditions.ph:g}")
    if conditions.ref_pka is not None:
        lines.append(f"ref_pka = {conditions.ref_pka:g}")
    for reagent in conditions.reagents:
        lines.extend(_render_reagent(reagent))
    return lines


def render_manifest(manifest: CampaignManifest) -> str:
    """Serialize `manifest` to clean, deterministic TOML."""
    lines = [
        f"schema = {manifest.schema}",
        f"name = {_quote(manifest.name)}",
    ]
    if manifest.conditions is not None:
        lines.extend(_render_conditions(manifest.conditions))
    if manifest.target is not None:
        lines += [
            "",
            "[target]",
            f"kind = {_quote(manifest.target.kind)}",
            f"value = {_quote(manifest.target.value)}",
        ]
        if manifest.target.kind == "smiles":
            mult_val = manifest.target.mult if manifest.target.mult is not None else 1
            lines.append(f"mult = {mult_val}")
    for member in manifest.members:
        lines += [
            "",
            "[[members]]",
            f"path = {_quote(member.path)}",
            f"kind = {_quote(member.kind)}",
        ]
    for edge in manifest.prep_edges:
        lines += [
            "",
            "[[prep_edges]]",
            f"kind = {_quote(edge.kind)}",
            f"parent = {_quote(edge.parent)}",
            f"child = {_quote(edge.child)}",
        ]
        if edge.job is not None:
            lines.append(f"job = {_quote(edge.job)}")
        if edge.note:
            lines.append(f"note = {_quote(edge.note)}")
    return "\n".join(lines) + "\n"


def write_manifest(campaign_dir: Path | str, manifest: CampaignManifest,
                   *, filename: str | None = None) -> Path:
    """Atomically write `pot.toml` or `campaign.toml` inside `campaign_dir`."""
    directory = Path(campaign_dir)
    directory.mkdir(parents=True, exist_ok=True)
    if filename is not None:
        target = directory / filename
    else:
        target = resolve_manifest_path(directory) or manifest_path(directory)
    text = render_manifest(manifest)
    temp = target.with_name(f".{target.name}.tmp")
    try:
        temp.write_text(text, encoding="utf-8")
        os.replace(temp, target)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    return target


def set_campaign_target(campaign_dir: Path | str,
                        target: Target) -> CampaignManifest:
    """Atomically store or replace the Target in the manifest."""
    manifest = read_manifest(campaign_dir)
    manifest.target = target
    write_manifest(campaign_dir, manifest)
    return manifest


def set_campaign_conditions(campaign_dir: Path | str,
                            conditions: Conditions | None) -> CampaignManifest:
    """Atomically store, update, or clear `[conditions]` in the manifest."""
    manifest = read_manifest(campaign_dir)
    manifest.conditions = (validate_conditions(conditions)
                           if conditions is not None else None)
    write_manifest(campaign_dir, manifest)
    return manifest


def init_campaign(campaign_dir: Path | str,
                  name: str | None = None,
                  *, filename: str = MANIFEST_FILE,
                  conditions: Conditions | None = None) -> CampaignManifest:
    """Create a new campaign/pot directory and manifest, refusing if a
    `pot.toml` or `campaign.toml` already exists."""
    directory = Path(campaign_dir)
    existing = resolve_manifest_path(directory)
    if existing is not None:
        raise CampaignError(f"{existing}: manifest already exists")
    clean_cond = (validate_conditions(conditions, source=filename)
                  if conditions is not None else None)
    chosen_name = (name.strip() if isinstance(name, str) and name.strip()
                   else directory.resolve().name or "pot")
    manifest = CampaignManifest(schema=CAMPAIGN_SCHEMA, name=chosen_name,
                                conditions=clean_cond)
    write_manifest(directory, manifest, filename=filename)
    return manifest


def init_pot(pot_dir: Path | str,
             name: str | None = None,
             *, conditions: Conditions | None = None) -> CampaignManifest:
    """Create a new pot directory and `pot.toml`, refusing if a manifest
    already exists."""
    return init_campaign(pot_dir, name=name, filename=POT_MANIFEST_FILE,
                         conditions=conditions)
