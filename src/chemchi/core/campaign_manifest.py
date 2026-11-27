"""Campaign manifest (`campaign.toml`): schema, validation, and atomic I/O.

A campaign is a named set of read-only member folders (explore folders and
state/supplied jobs) plus typed preparation edges linking species across
generations. The campaign owns only its own `campaign.toml` (and future derived
views); it never copies, moves, or modifies a member folder.
"""
from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

MANIFEST_FILE = "campaign.toml"
CAMPAIGN_SCHEMA = 1

MEMBER_KINDS = ("explore", "protonate", "deprotonate", "tautomerize", "supplied")
STATE_JOB_KINDS = ("protonate", "deprotonate", "tautomerize")
PREP_KINDS = (
    "protonate", "deprotonate", "tautomerize",
    "add_partner", "drop_fragment", "supplied",
)
TARGET_KINDS = ("motif", "smiles")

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


@dataclass
class CampaignManifest:
    """The parsed `campaign.toml` document."""

    schema: int
    name: str
    members: list[Member] = field(default_factory=list)
    prep_edges: list[PrepEdge] = field(default_factory=list)
    target: Target | None = None


def manifest_path(campaign_dir: Path | str) -> Path:
    """Path to `campaign.toml` inside `campaign_dir`."""
    return Path(campaign_dir) / MANIFEST_FILE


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


def _parse_member(entry: object, index: int) -> Member:
    if not isinstance(entry, dict):
        raise CampaignError(f"{MANIFEST_FILE}: members[{index}] must be a table")
    path = entry.get("path")
    kind = entry.get("kind")
    if not isinstance(path, str) or not path.strip():
        raise CampaignError(f"{MANIFEST_FILE}: members[{index}] lacks a valid path")
    if not isinstance(kind, str) or kind not in MEMBER_KINDS:
        raise CampaignError(
            f"{MANIFEST_FILE}: members[{index}] has unknown kind {kind!r} "
            f"(expected one of {', '.join(MEMBER_KINDS)})")
    return Member(path=path.strip(), kind=kind)


def _parse_prep_edge(entry: object, index: int) -> PrepEdge:
    if not isinstance(entry, dict):
        raise CampaignError(f"{MANIFEST_FILE}: prep_edges[{index}] must be a table")
    kind = entry.get("kind")
    parent = entry.get("parent")
    child = entry.get("child")
    job = entry.get("job")
    note = entry.get("note", "")
    if not isinstance(kind, str) or kind not in PREP_KINDS:
        raise CampaignError(
            f"{MANIFEST_FILE}: prep_edges[{index}] has unknown kind {kind!r} "
            f"(expected one of {', '.join(PREP_KINDS)})")
    if not isinstance(parent, str) or not parent.strip():
        raise CampaignError(f"{MANIFEST_FILE}: prep_edges[{index}] lacks parent")
    if not isinstance(child, str) or not child.strip():
        raise CampaignError(f"{MANIFEST_FILE}: prep_edges[{index}] lacks child")
    if job is not None and (not isinstance(job, str) or not job.strip()):
        raise CampaignError(f"{MANIFEST_FILE}: prep_edges[{index}] has invalid job")
    if not isinstance(note, str):
        raise CampaignError(f"{MANIFEST_FILE}: prep_edges[{index}] note must be a string")
    split_ref(parent)
    split_ref(child)
    return PrepEdge(
        kind=kind,
        parent=parent.strip(),
        child=child.strip(),
        job=job.strip() if isinstance(job, str) else None,
        note=note,
    )


def _parse_target(entry: object) -> Target | None:
    if entry is None:
        return None
    if not isinstance(entry, dict):
        raise CampaignError(f"{MANIFEST_FILE}: target must be a table")
    kind = entry.get("kind")
    value = entry.get("value")
    mult = entry.get("mult")
    if not isinstance(kind, str) or kind not in TARGET_KINDS:
        raise CampaignError(
            f"{MANIFEST_FILE}: target has unknown kind {kind!r} "
            f"(expected one of {', '.join(TARGET_KINDS)})")
    if not isinstance(value, str) or not value.strip():
        raise CampaignError(f"{MANIFEST_FILE}: target lacks a valid value")
    if mult is not None:
        if kind != "smiles":
            raise CampaignError(f"{MANIFEST_FILE}: target mult applies only to smiles targets")
        if isinstance(mult, bool) or not isinstance(mult, int) or mult < 1:
            raise CampaignError(f"{MANIFEST_FILE}: target mult must be a positive integer")
    return Target(kind=kind, value=value.strip(), mult=mult)


def read_manifest(campaign_dir: Path | str) -> CampaignManifest:
    """Read and validate `campaign.toml` in `campaign_dir`."""
    path = manifest_path(campaign_dir)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise CampaignError(
            f"{path}: no campaign manifest found; run `chemchi campaign init "
            f"{campaign_dir}` first") from None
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
    members = [_parse_member(item, idx) for idx, item in enumerate(raw_members)]
    edges = [_parse_prep_edge(item, idx) for idx, item in enumerate(raw_edges)]
    target = _parse_target(doc.get("target"))
    return CampaignManifest(schema=CAMPAIGN_SCHEMA, name=name.strip(),
                            members=members, prep_edges=edges, target=target)


def _quote(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def render_manifest(manifest: CampaignManifest) -> str:
    """Serialize `manifest` to clean, deterministic TOML."""
    lines = [
        f"schema = {manifest.schema}",
        f"name = {_quote(manifest.name)}",
    ]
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


def write_manifest(campaign_dir: Path | str, manifest: CampaignManifest) -> Path:
    """Atomically write `campaign.toml` inside `campaign_dir`."""
    directory = Path(campaign_dir)
    directory.mkdir(parents=True, exist_ok=True)
    target = manifest_path(directory)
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
    """Atomically store or replace the Target in `campaign.toml`."""
    manifest = read_manifest(campaign_dir)
    manifest.target = target
    write_manifest(campaign_dir, manifest)
    return manifest


def init_campaign(campaign_dir: Path | str,
                  name: str | None = None) -> CampaignManifest:
    """Create a new campaign directory and `campaign.toml`, refusing if one
    already exists."""
    directory = Path(campaign_dir)
    target = manifest_path(directory)
    if target.exists():
        raise CampaignError(f"{target}: campaign already exists")
    chosen_name = (name.strip() if isinstance(name, str) and name.strip()
                   else directory.resolve().name or "campaign")
    manifest = CampaignManifest(schema=CAMPAIGN_SCHEMA, name=chosen_name)
    write_manifest(directory, manifest)
    return manifest
