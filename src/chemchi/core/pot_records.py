"""The exploration's records: the step document `step.json`, one dataclass
for each of its sections with its reader and writer, the one record each grid
keeps (`grids/<name>/grid.json`), and the queries over them.

A step holds one document. Its sections are `partners`, `candidates`,
`consent`, `pools`, `plan`, `reference` and `parent`, versioned together by
the document's `schema`. A derived section names the identity of what it was
built from: the plan names its Candidates' set signatures, so a re-propose
that changes them drops it, and the reference names each pool's identity, so
a pool that changed is measured again.

A record's fields are its JSON keys, in the order the writer emits them. Its
nested rows stay the lists and mappings the planner and the build tier build:
a scan's keys are in a different order for each kind, and the plan and route
read a row by the keys its kind names.

A reader that holds a record reads its fields; a caller that built the
mapping itself hands it to the reader's `as_*` function, and the record's
`as_dict()` is what the writer takes.
"""
from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import overload
from pathlib import Path

from .geometry import read_xyz_frames
from .units import EH_TO_KJ_PER_MOL

from . import bondset, candidates, consent
from .pool import POOL_FILE, POOL_SCHEMA
from .pot_document import MISSING, Document, Missing, to_json
from .pot_grid import axis_record
from .pot_shared import (FRESH_FOLDER, GRID_FILE, GRID_SCHEMA, GRIDS, POOLS,
                         REFERENCE_LEVEL, ROUTE_ENERGY,
                         ROUTE_FREQUENCY, STEP_FILE, STEP_SCHEMA,
                         StatusRecordError, atomic_write_text,
                         scan_folder_name, set_signature)


@overload
def as_plan(plan: Plan) -> Plan: ...


@overload
def as_plan(plan: dict) -> Plan: ...


@overload
def as_plan(plan: None) -> None: ...


def as_plan(plan: Plan | dict | None) -> Plan | None:
    """The plan record, whether the caller holds the record or a mapping."""
    if isinstance(plan, Plan) or not isinstance(plan, dict):
        return plan
    return _plan_from(plan)


def _write(path, record) -> bool:
    """Write a record, or a dictionary a caller built, as one JSON document:
    a unique temporary file beside the target is replaced over it, so a write
    that fails leaves the previous document whole. The record is
    serialised before the file is made, so a value that cannot be written
    never reaches the target."""
    text = json.dumps(to_json(record), indent=1) + "\n"
    return atomic_write_text(path, text)


# --------------------------------------------------------------------------
# The step document: step.json
# --------------------------------------------------------------------------
SECTIONS = ("schema", "partners", "candidates", "consent", "pools", "plan",
            "reference", "parent", "pruned")
# Optional sections written only when present (kept across updates such as
# `pot prune`, without adding null keys to steps that never wrote them).
OPTIONAL_SECTIONS = ("thermo",)

# The roles a partner takes in a step.
SUBSTRATE = "substrate"

CATALYST = "catalyst"

# The files a step kept before its one document. A folder holding one is an
# older step, and each is refused by name.
OLDER_RECORDS = ("candidates.json", "plan.json", "reference.json")


class StepFileError(candidates.CandidatesFileError):
    """A step document that cannot be read or written: absent, not JSON, of
    another schema, or a folder that cannot be written."""


def step_path(tree: Path | str) -> Path:
    return Path(tree) / STEP_FILE


def document_path(path: Path | str) -> Path:
    """The step document a path names: a folder's `step.json`, or a JSON
    file named directly, such as the file `pot propose --out` writes."""
    path = Path(path)
    return path if path.suffix == ".json" and not path.is_dir() else step_path(path)


def older_step_record(tree: Path | str) -> str | None:
    """The refusal of a folder holding a record an older step kept in place
    of its step document, or None."""
    for name in OLDER_RECORDS:
        if (Path(tree) / name).is_file():
            return f"{Path(tree) / name} is an older step record: {FRESH_FOLDER}"
    return None


def _no_step(tree: Path) -> str:
    """Why a folder with no step document cannot be read: a record an older
    step kept, or no Candidates written yet."""
    return older_step_record(tree) or (
        f"{tree} holds no {STEP_FILE}: write the step's Candidates with "
        "`chemchi pot propose`")


def _load_step(tree: Path | str) -> dict | None:
    """The step document's sections, or None when there is none. `tree` is a
    step folder or a step document's path. A document that cannot be read, is
    not a JSON mapping or is of another schema raises `StepFileError` naming
    it."""
    path = document_path(tree)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise StepFileError(f"{path}: the step document cannot be read "
                            f"({getattr(exc, 'strerror', None) or exc}): "
                            f"{FRESH_FOLDER}") from None
    try:
        document = json.loads(text)
    except ValueError as exc:
        raise StepFileError(f"{path}: the step document is not JSON "
                            f"({exc}): {FRESH_FOLDER}") from None
    if not isinstance(document, dict):
        raise StepFileError(f"{path}: the step document is not a JSON "
                            f"document: {FRESH_FOLDER}")
    schema = document.get("schema")
    if schema != STEP_SCHEMA:
        raise StepFileError(f"{path} is schema {schema!r}, not {STEP_SCHEMA}: "
                            f"{FRESH_FOLDER}")
    return document


def _section(tree: Path | str, name: str, strict: bool):
    """One section of the folder's step document, or None when the folder
    holds no readable document. With `strict`, a document that exists but
    cannot be read raises `StatusRecordError` naming it."""
    try:
        document = _load_step(tree)
    except StepFileError as exc:
        if strict:
            raise StatusRecordError(str(exc)) from None
        return None
    return None if document is None else document.get(name)


def update_step(tree: Path | str, **sections: object) -> bool:
    """Replace the named sections of the folder's step document and keep the
    others, as one write a temporary file is replaced over. Returns whether a
    document was there. A document this chemchi cannot read is refused before
    anything is written; one writer at a time holds a step (the folder's
    route record), as for every other record. `tree` is a step folder or a
    step document's path."""
    path = document_path(tree)
    unknown = sorted(set(sections) - (set(SECTIONS[1:]) | set(OPTIONAL_SECTIONS)))
    if unknown:
        raise ValueError(f"the step document has no section {unknown[0]}")
    held = _load_step(tree)
    document = {"schema": STEP_SCHEMA, "partners": [], "candidates": None,
                "consent": consent.block(), "pools": {}, "plan": None,
                "reference": None, "parent": None, "pruned": None,
                **(held or {}),
                **{name: to_json(value) for name, value in sections.items()}}
    ordered = {name: document[name] for name in SECTIONS}
    for name in OPTIONAL_SECTIONS:
        if document.get(name) is not None:
            ordered[name] = document[name]
    try:
        _write(path, ordered)
    except OSError as exc:
        raise StepFileError(f"{path}: the step document cannot be "
                            f"written ({exc})") from None
    return held is not None


# --------------------------------------------------------------------------
# A set file: an encounter complex's resolved copy, and a step's Candidate
# --------------------------------------------------------------------------
def read_set(path: Path | str) -> bondset.BondSet:
    """The set document `path` holds. A schema this chemchi does not know is
    refused, naming it, before any of the document is used."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise bondset.SetFileError(f"{path}: the set cannot be read "
                                   f"({exc})") from None
    try:
        document = json.loads(text)
    except ValueError as exc:
        raise bondset.SetFileError(f"{path}: the set is not JSON "
                                   f"({exc})") from None
    if not isinstance(document, dict):
        raise bondset.SetFileError(f"{path}: the set is not a JSON document")
    schema = document.get("schema")
    if schema != bondset.SCHEMA:
        raise bondset.SetFileError(f"{path}: set schema {schema!r} is unknown: "
                                   f"this chemchi reads schema {bondset.SCHEMA}")
    return bondset.BondSet(schema=schema, partners=document["partners"],
                   changes=document["changes"], source=document.get("source"),
                   resolved=document.get("resolved"))


def read_named_set(path: Path | str, rank: int | None) -> bondset.BondSet:
    """The set `path` names: Candidate `rank` of a step document (a step
    folder or a step document's path), which may leave `rank` out when it
    holds one Candidate, or a set file such as an encounter complex's
    resolved copy."""
    path = Path(path)
    if path.is_dir() or is_step_document(path):
        try:
            document = read_candidates(path)
        except candidates.CandidatesFileError as exc:
            raise bondset.SetFileError(str(exc)) from None
        if rank is None:
            if len(document.candidates) != 1:
                raise bondset.SetFileError(
                    f"{path} holds {len(document.candidates)} Candidates: "
                    "name one with --candidate N")
            return candidate_set(document, document.candidates[0])
        try:
            return candidate_set(document, candidates.candidate(document, rank))
        except candidates.CandidatesFileError as exc:
            raise bondset.SetFileError(f"--candidate: {exc}") from None
    if rank is not None:
        raise bondset.SetFileError(f"--candidate names a step's Candidate: "
                                   f"{path} is a set file")
    return read_set(path)


def is_step_document(path: Path) -> bool:
    """Whether a file holds a step document rather than a set file: it
    names a step schema and a `candidates` section."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return path.name == STEP_FILE
    return isinstance(document, dict) and "changes" not in document \
        and ("candidates" in document or path.name == STEP_FILE)


def write_set(path: Path | str, document: bondset.BondSet | dict) -> bool:
    """Write `document` as `path`, returning whether it replaced a file that
    was there. A set is written whole and never merged."""
    if isinstance(document, dict):
        document = bondset.BondSet(schema=document["schema"],
                           partners=document["partners"],
                           changes=document["changes"],
                           source=document.get("source"),
                           resolved=document.get("resolved"))
    try:
        return _write(path, document)
    except OSError as exc:
        raise bondset.SetFileError(f"{path}: the set cannot be written "
                                   f"({exc})") from None


# --------------------------------------------------------------------------
# The partners, the Candidates and the consent
# --------------------------------------------------------------------------
def read_candidates(tree: Path | str) -> candidates.Candidates:
    """The step's partners, Candidates and consent as one record, from a
    step folder or a step document's path. A step with no document, or one
    this chemchi cannot read, is refused naming it before any of it is
    used."""
    path = document_path(tree)
    document = _load_step(path)
    if document is None:
        raise StepFileError(_no_step(path.parent) if path.name == STEP_FILE
                            else f"{path}: no step document")
    section = document.get("candidates")
    if not isinstance(section, dict) or not isinstance(
            section.get("ranked"), list):
        raise StepFileError(f"{path}: the step holds no Candidates")
    if not consent_shape_ok(document.get("consent")):
        raise StepFileError(f"{path}: the step's consent block is "
                            "not a partition of the exploration inputs")
    return candidates.Candidates(
        partners=[{key: value for key, value in partner.items()
                   if key != "role"}
                  for partner in document.get("partners") or []],
        bounds=section.get("bounds") or {}, region=section.get("region"),
        source=section.get("source") or {"kind": "enumerated"},
        solvent=section.get("solvent"), ceiling=section.get("ceiling"),
        starts=section.get("starts"), candidates=section["ranked"],
        consent=document["consent"])


def consent_shape_ok(block: object) -> bool:
    """Whether `block` is a Consent block: exactly its four keys, lists of
    names, the first three partitioning the inputs in their fixed order."""
    if not isinstance(block, dict) or set(block) != set(consent.KEYS):
        return False
    if not all(isinstance(block[key], list) for key in consent.KEYS):
        return False
    kinds = (consent.SUPPLIED, consent.DEFAULT, consent.UNKNOWN)
    joined = [name for kind in kinds for name in block[kind]]
    if sorted(joined, key=str) != sorted(consent.NAMES):
        return False
    return all(block[kind] == [name for name in consent.NAMES
                               if name in block[kind]] for kind in kinds)


def candidate_signatures(document: candidates.Candidates | dict) -> list:
    """Each Candidate's set signature, in rank order: the identity the plan
    records of the Candidates it was made from."""
    return [set_signature(item.get("changes"))
            for item in candidates.as_candidates(document).candidates]


def _roles(partners: list, catalyst: str | None) -> list:
    """The partners as the step document holds them: each with its role."""
    return [{**partner, "role": CATALYST if partner.get("label") == catalyst
             else SUBSTRATE} for partner in partners]


def _held_roles(held: dict) -> str | None:
    """The catalyst partner a step document already names, or None."""
    for partner in held.get("partners") or []:
        if isinstance(partner, dict) and partner.get("role") == CATALYST:
            return partner.get("label")
    return None


def write_candidates(tree: Path | str, document: candidates.Candidates | dict,
                     *, catalyst: str | None | Missing = MISSING,
                     parent: dict | None | Missing = MISSING) -> bool:
    """Write the step's partners, Candidates and consent, returning whether a
    step document was there. A Candidate set other than the one the plan was
    made from drops the plan, so the next `pot ts` replans from this set; the
    same set keeps it byte for byte. `catalyst` names the partner the
    Candidates treat as a catalyst, and `parent` the step this one starts
    from; each left out keeps what the document holds."""
    document = candidates.as_candidates(document)
    held = _load_step(tree) or {}
    plan = held.get("plan")
    if isinstance(plan, dict) and plan.get("candidates") != \
            candidate_signatures(document):
        plan = None
    role = _held_roles(held) if isinstance(catalyst, Missing) else catalyst
    sections = {
        "partners": _roles(document.partners, role),
        "candidates": {"bounds": document.bounds, "region": document.region,
                       "source": document.source,
                       "solvent": document.solvent,
                       "ceiling": document.ceiling,
                       "starts": document.starts,
                       "ranked": document.candidates},
        "consent": consent.current(document),
        "plan": plan,
    }
    if not isinstance(parent, Missing):
        sections["parent"] = parent
    return update_step(tree, **sections)


# --------------------------------------------------------------------------
# The plan
# --------------------------------------------------------------------------
@dataclass
class Plan(Document):
    candidates: list
    solvent: str | None
    ceiling: float | None
    starts: int | None
    pool: dict
    poses: list
    aligned: list
    grids: list
    conformers: int | None
    crest: dict


def _plan_from(document: dict) -> Plan:
    return Plan(candidates=document.get("candidates") or [],
                solvent=document.get("solvent"),
                ceiling=document.get("ceiling"), starts=document.get("starts"),
                pool=document.get("pool") or {}, poses=document.get("poses") or [],
                aligned=document.get("aligned") or [],
                grids=document.get("grids") or [],
                conformers=document.get("conformers"),
                crest=document.get("crest") or {})


def read_partners(tree: Path | str) -> list[dict]:
    """The step's partners list, or empty when the step holds none."""
    partners = _section(tree, "partners", False)
    return list(partners) if isinstance(partners, list) else []


def read_plan(tree: Path | str, *, strict: bool = False) -> Plan | None:
    """The step's plan, or None when it holds none: before a first plan, or
    after a re-propose dropped it. `pot status` reads it strictly."""
    document = _section(tree, "plan", strict)
    if not isinstance(document, dict):
        return None
    return _plan_from(document)


def read_parent(tree: Path | str) -> tuple[str, str] | None:
    """The step this one starts from, as its `parent` section records it:
    `(step path relative to this step, species id)`, or None for a step
    that starts from no other step."""
    document = _section(tree, "parent", False)
    if not isinstance(document, dict):
        return None
    step, species = document.get("step"), document.get("species")
    if not isinstance(step, str) or not isinstance(species, str):
        return None
    return step, species


# --------------------------------------------------------------------------
# A pruned step: the `pruned` section
# --------------------------------------------------------------------------
def read_pruned(tree: Path | str) -> dict | None:
    """The step's `pruned` section, or None for a step not pruned: the
    rename map (`renames`, each old `grids/<name>/{full,irc}` to its
    `ts-NN/...`), the kept saddles (`saddles`) and every grid's record as the
    prune folded it (`grids`), which readers take in place of the deleted
    `grids/` folder."""
    document = _section(tree, "pruned", False)
    return document if isinstance(document, dict) else None


def read_thermo(tree: Path | str) -> dict | None:
    """The step's cached `thermo` section, or None when absent."""
    document = _section(tree, "thermo", False)
    return document if isinstance(document, dict) else None


def renamed(renames: dict, path: str) -> str | None:
    """`path`, relative to its step, through the rename map: the new path of
    the longest old prefix it starts with, or None when none matches."""
    for old in sorted(renames, key=len, reverse=True):
        if path == old or path.startswith(old + "/"):
            return renames[old] + path[len(old):]
    return None


def pruned_path(path: Path | str) -> Path | None:
    """Where a path inside a pruned step lies now, or None: the step is the
    nearest folder above it holding a step document, and the path resolves
    through that document's rename map, so a provenance header or a command
    argument written before the prune still finds its source."""
    path = Path(path).absolute()
    for ancestor in path.parents:
        if not (ancestor / STEP_FILE).is_file():
            continue
        try:
            document = json.loads((ancestor / STEP_FILE).read_text())
        except (OSError, ValueError):
            return None
        pruned = document.get("pruned") if isinstance(document, dict) else None
        renames = pruned.get("renames") if isinstance(pruned, dict) else None
        if not isinstance(renames, dict):
            return None
        moved = renamed(renames, path.relative_to(ancestor).as_posix())
        return None if moved is None else ancestor / moved
    return None


def write_plan(tree: Path | str, plan: Plan | dict) -> None:
    """Write the step's plan section. It names the Candidates' signatures it
    was made from."""
    if isinstance(plan, dict):
        plan = _plan_from(plan)
    update_step(tree, plan=plan)


def _record_problem(path: Path, name: str, current: int) -> str | None:
    """Why the record at `path` is not one this version reads, or None when it
    is absent (a normal state) or reads at `current`."""
    try:
        text = path.read_text()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        return f"{name} cannot be read ({getattr(exc, 'strerror', None) or exc})"
    try:
        document = json.loads(text)
    except ValueError as exc:
        return f"{name} is malformed ({exc})"
    if not isinstance(document, dict) or not isinstance(document.get("schema"), int):
        return f"{name} names no schema"
    if document["schema"] != current:
        return f"{name} is schema {document['schema']}, not {current}"
    return None


# The entries only an older layout wrote: the grids' older folder with its
# per-outcome records, the nested-scan record, the records a step kept before
# its one document, and the pool and start folders before `pools/` and
# `starts/`. Each is a glob under the folder and what its refusal calls it.
_OLDER_ENTRIES = (("scans", "an older grid folder"),
                  ("nested.json", "the older nested attempts"),
                  *((name, "an older step record") for name in OLDER_RECORDS),
                  ("c*/set.json", "an older step record"),
                  ("pool", "an older pool folder"),
                  ("crest", "an older pool folder"),
                  ("conf", "an older pool folder"),
                  ("aligned", "an older start folder"))


def _older_entry(tree: Path) -> str | None:
    """The first entry of an older layout `tree` holds, named, or None."""
    for pattern, what in _OLDER_ENTRIES:
        found = sorted(tree.glob(pattern))
        if found:
            return f"{found[0].relative_to(tree).as_posix()} is {what}"
    return None


def unsupported_tree(tree: Path | str) -> str | None:
    """What makes a Reaction folder unreadable by this version, or None: an
    entry only an older layout wrote, or a step document, pool record or grid
    record of another schema, or one that exists and is malformed or unreadable. An
    absent pool record is normal. The text names the entry or the record and
    its schema; the caller adds `FRESH_FOLDER` to it."""
    tree = Path(tree)
    problem = _older_entry(tree)
    if problem is not None:
        return problem
    for path, current in ((step_path(tree), STEP_SCHEMA),
                          (tree / "dock" / POOL_FILE, POOL_SCHEMA)):
        problem = _record_problem(path, str(path.relative_to(tree)), current)
        if problem is not None:
            return problem
    for path in sorted(tree.glob(f"{GRIDS}/*/{GRID_FILE}")):
        problem = _record_problem(path, path.relative_to(tree).as_posix(),
                                  GRID_SCHEMA)
        if problem is not None:
            return problem
    return None


# --------------------------------------------------------------------------
# The reference
# --------------------------------------------------------------------------
@dataclass
class Reference(Document):
    level: str | None
    solvent: str | None
    partners: list
    energy_eh: float | None


def stored_reference(tree: Path | str, *,
                     strict: bool = False) -> Reference | None:
    """The reference section as the step document holds it, or None when it
    holds none, whatever the pools now hold."""
    data = _section(tree, "reference", strict)
    if not isinstance(data, dict) \
            or not isinstance(data.get("energy_eh"), (int, float)) \
            or not isinstance(data.get("partners"), list):
        return None
    return Reference(level=data.get("level"), solvent=data.get("solvent"),
                     partners=data["partners"], energy_eh=data["energy_eh"])


def read_reference(tree: Path | str, *, strict: bool = False) -> Reference | None:
    """The step's reference as its pools stand now, or None when it holds
    none. A pool whose identity is no longer the one the stored reference
    names is not that reference's pool, so its partner is measured again in
    memory from the pool's lowest frame, and the step is not written: the
    next plan writes the reference again. `pot status` reads it strictly."""
    reference = stored_reference(tree, strict=strict)
    if reference is None:
        return None
    partners: list = []
    for entry in reference.partners:
        current = (_current_partner(tree, entry) if isinstance(entry, dict)
                   else entry)
        if current is None:
            return None
        partners.append(current)
    if all(new is old for new, old in zip(partners, reference.partners)):
        return reference
    return Reference(level=reference.level, solvent=reference.solvent,
                     partners=partners,
                     energy_eh=sum(float(entry["energy_eh"])
                                   for entry in partners))


def _current_partner(tree: Path | str, entry: dict) -> dict | None:
    """A reference partner as its pool stands now: the entry itself while its
    pool's identity is the one it names, or while the step records no pool
    for it to compare; else the pool's lowest
    frame under its current identity, or None when the pool states no
    energy."""
    job = entry.get("job")
    if entry.get("source") not in POOL_SOURCES or not isinstance(job, str) \
            or not job.startswith(f"{POOLS}/"):
        return entry
    record = read_pool_record(tree, job.split("/", 1)[1])
    if record is None:
        return entry
    path = frames_file(Path(tree) / job, record.source)
    identity = pool_identity(record.source, record.inputs, frames_digest(path))
    if identity == entry.get("identity"):
        return entry
    lowest = min((energy for _n, _a, energy in pool_frames(path)),
                 default=None)
    if lowest is None:
        return None
    return {**entry, "source": record.source, "identity": identity,
            "energy_eh": lowest}


def reference_record(document: candidates.Candidates | dict,
                     partners: list) -> Reference:
    """The reference section: each partner's source, the identity of the
    pool its energy was read from and that energy, the level and solvent, and
    the sum the TS heights are measured from."""
    document = candidates.as_candidates(document)
    return Reference(
        level=REFERENCE_LEVEL,
        solvent=document.solvent if document is not None else None,
        partners=partners,
        energy_eh=sum(float(partner["energy_eh"]) for partner in partners))


def reference_is_current(reference: Reference | None, identities: dict,
                         solvent: str | None) -> bool:
    """Whether `reference` was measured from the pools as they stand now and
    in `solvent`: each partner it names carries the identity `identities`
    gives that partner's pool, and it names every partner there. A rigid or
    supplied partner keeps its identity across a solvent change, so the
    solvent is checked on its own."""
    if reference is None or reference.solvent != solvent:
        return False
    held = {entry.get("label"): entry.get("identity")
            for entry in reference.partners if isinstance(entry, dict)}
    return held == identities


def write_reference(tree: Path | str, reference: Reference) -> Reference:
    """Write the step's reference section, and return it."""
    update_step(tree, reference=reference)
    return reference


# --------------------------------------------------------------------------
# A partner's pool: the step's `pools` section
# --------------------------------------------------------------------------
# The sources a pool's conformers come from: a finished search copied in, the
# step's own CREST search, or a rigid molecule's ETKDG ensemble.
POOL_SOURCES = ("supplied", "crest", "etkdg")


@dataclass
class PoolRecord(Document):
    """One partner's pool, whatever its source: the source, the inputs it was
    built from, the identity those inputs and its conformers make, and each
    frame's energy. `charge` and `mult` are the molecule's own, from the
    partner's draft: a pool has no job input to read them from."""
    source: str
    inputs: dict
    identity: str
    frames: list
    lowest_eh: float | None
    charge: int | None = None
    mult: int | None = None


# The file a supplied or ETKDG pool holds its frames in.
CONFORMERS = "conformers.xyz"


def frames_file(directory: Path | str, source: str) -> Path:
    """The file a pool of `source` holds its frames in: a CREST search's own
    ensemble, and `conformers.xyz` for the others."""
    name = "crest_conformers.xyz" if source == "crest" else CONFORMERS
    return Path(directory) / name


def pool_frames(path: Path) -> list:
    """Each frame of a pool's file that states an energy first in its
    comment: its number, from 1 in the file's order, its atoms and that
    energy."""
    found = []
    for number, (comment, atoms) in enumerate(read_xyz_frames(path), 1):
        try:
            energy = float(str(comment).split()[0])
        except (ValueError, IndexError):
            continue
        found.append((number, tuple(atoms), energy))
    return found


def frames_digest(path: Path) -> str | None:
    """A frames file's digest: the SHA-256 of its bytes, or None when it
    cannot be read."""
    import hashlib

    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def pool_identity(source: str, inputs: dict, conformers: str | None) -> str:
    """A pool's identity: the SHA-256 of its source, its inputs and the
    digest of its conformers file, so a change of any of them is another
    pool."""
    import hashlib

    text = json.dumps({"source": source, "inputs": inputs,
                       "conformers": conformers}, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def pool_owner(directory: Path | str) -> tuple[Path, str] | None:
    """The step a pool folder `pools/<label>` belongs to and the label its
    record has there, or None for a folder no step holds that way."""
    directory = Path(directory)
    tree = directory.parent.parent
    if directory.parent.name != POOLS or not step_path(tree).is_file():
        return None
    return tree, directory.name


def read_pool_record(tree: Path | str, label: str) -> PoolRecord | None:
    """Partner `label`'s pool record, or None when the step holds none."""
    pools = _section(tree, "pools", False)
    record = pools.get(label) if isinstance(pools, dict) else None
    if not isinstance(record, dict) or record.get("source") not in POOL_SOURCES:
        return None
    def number(key: str):
        value = record.get(key)
        return value if isinstance(value, (int, float)) else None

    return PoolRecord(source=str(record["source"]),
                      inputs=dict(record.get("inputs") or {}),
                      identity=str(record.get("identity") or ""),
                      frames=list(record.get("frames") or []),
                      lowest_eh=number("lowest_eh"),
                      charge=number("charge"), mult=number("mult"))


def read_pool_folder(directory: Path | str) -> PoolRecord | None:
    """The pool record of the folder `pools/<label>`, or None."""
    found = pool_owner(directory)
    return read_pool_record(*found) if found is not None else None


def write_pool_record(tree: Path | str, label: str,
                      record: PoolRecord | None) -> None:
    """Record partner `label`'s pool in the step's `pools` section, or remove
    it with None."""
    pools = _section(tree, "pools", False)
    pools = dict(pools) if isinstance(pools, dict) else {}
    if record is None:
        pools.pop(label, None)
    else:
        pools[label] = record
    update_step(tree, pools=pools)


def stored_source(directory: Path, source: Path) -> str:
    """The search a supplied pool came from, as its record stores it: relative
    to the pool's own folder, so a pot copied or moved with the search inside
    it still names that search."""
    return Path(os.path.relpath(Path(source).resolve(),
                                Path(directory).resolve())).as_posix()


def pool_origin(directory: Path | str, record: PoolRecord) -> Path | None:
    """The search a supplied pool was copied from: its record's relative
    `from` read from the pool's own folder, an absolute one as it stands;
    None for a pool of another source."""
    origin = (record.inputs or {}).get("from") if record.source == "supplied" else None
    if not isinstance(origin, str) or not origin:
        return None
    source = Path(origin)
    if source.is_absolute():
        return source
    return Path(os.path.normpath(Path(directory).resolve() / source))


# --------------------------------------------------------------------------
# The queries over the records
# --------------------------------------------------------------------------
def record_name(tree: Path | str, path: Path | str) -> str:
    """A record's path as `pot status` reports it: relative to the route."""
    try:
        return str(Path(path).relative_to(Path(tree)))
    except ValueError:
        return str(path)


def _read_record(tree, path, strict: bool):
    """The JSON document at `path`, or None when the file is absent or does
    not parse. With `strict`, a file that exists but cannot be read or does
    not parse raises `StatusRecordError` naming it, and an absent file is
    still None."""
    try:
        text = Path(path).read_text()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        if strict:
            raise StatusRecordError(
                f"{record_name(tree, path)}: "
                f"{getattr(exc, 'strerror', None) or exc}") from None
        return None
    try:
        return json.loads(text)
    except ValueError as exc:
        if strict:
            raise StatusRecordError(
                f"{record_name(tree, path)}: {exc}") from None
        return None


def pose_entries(poses: list) -> list:
    """The pool's poses as the step's plan names them: the point, the label,
    the side and guest, the structure and the energy."""
    return [{"point": pose.index, "label": pose.label, "side": pose.side,
             "guest": pose.guest, "structure": pose.structure,
             "energy_eh": pose.energy_eh} for pose in poses]


def grid_folder(tree: Path | str, name: str) -> Path:
    """A grid's folder under the step's `grids/`."""
    return Path(tree) / GRIDS / name


# --------------------------------------------------------------------------
# The grid record: one `grids/<name>/grid.json` per grid
# --------------------------------------------------------------------------
# One writer at a time for any grid record: the route's grids run beside each
# other, and the merge rewrites another grid's pass.
_GRID_LOCK = threading.Lock()

# The grid records a render already read, as `(step folder, {name: record})`,
# while `reading` holds them; None reads the files.
_SNAPSHOT: ContextVar[tuple[Path, dict] | None] = ContextVar(
    "grid_snapshot", default=None)


def read_grid(folder: Path | str, *, tree: Path | str | None = None,
              strict: bool = False) -> dict | None:
    """The grid record in `folder`, or None when it holds none or (unless
    `strict`) it does not parse. `tree` names the step a strict refusal is
    reported from."""
    snapshot = _SNAPSHOT.get()
    if snapshot is not None and Path(folder).parent == snapshot[0] / GRIDS:
        return snapshot[1].get(Path(folder).name)
    path = Path(folder) / GRID_FILE
    step = Path(folder).parent.parent
    # A pruned step has no `grids/` folder: its records live in its step
    # document, which only then is read for them.
    if Path(folder).parent.name == GRIDS and not Path(folder).parent.is_dir():
        pruned = read_pruned(step)
        if pruned is not None:
            document = (pruned.get("grids") or {}).get(Path(folder).name)
            return document if isinstance(document, dict) else None
    document = _read_record(tree if tree is not None else step, path, strict)
    return document if isinstance(document, dict) else None


# A section `update_grid` is given as DROP is removed from the record.
DROP = Missing()


def update_grid(folder: Path | str, **sections: object) -> None:
    """Merge `sections` into the grid record in `folder`, written whole; a
    section given as `DROP` is removed. The identity a grid is built from
    (its start, Drivers and axes) and every outcome section live in this one
    record."""
    folder = Path(folder)
    with _GRID_LOCK:
        folder.mkdir(parents=True, exist_ok=True)
        held = _read_record(folder.parent.parent, folder / GRID_FILE, False)
        if not isinstance(held, dict):
            held = {}
        document = {"schema": GRID_SCHEMA,
                    **{key: value for key, value in held.items()
                       if key != "schema"}}
        for key, value in sections.items():
            if value is DROP:
                document.pop(key, None)
            else:
                document[key] = to_json(value)
        _write(folder / GRID_FILE, document)


def grid_identity(grid: dict) -> dict:
    """What a grid is built from, as its record stores it: its start, its
    ordered Drivers and its axes."""
    return json.loads(json.dumps({
        "start": grid["start"], "drivers": grid["drivers"],
        "axes": [axis_record(axis) for axis in grid["axes"]]}))


def grid_matches(record: dict | None, grid: dict) -> bool:
    """Whether a grid record was built from `grid`'s start, Drivers and axes:
    a record that names other axes is another grid's work, and reruns."""
    if record is None or "axes" not in record:
        return True
    identity = grid_identity(grid)
    return all(record.get(key) == value for key, value in identity.items())


def scan_ended(record: dict | None) -> bool:
    """Whether a grid record holds its scan's outcome."""
    return isinstance(record, dict) and "computed" in record


def _grid_records(tree: Path | str, strict: bool) -> list:
    """Every grid record under the step's `grids/`, as `(name, record)`, in
    name order."""
    snapshot = _SNAPSHOT.get()
    if snapshot is not None and Path(tree) == snapshot[0]:
        return sorted(snapshot[1].items())
    pruned = None if (Path(tree) / GRIDS).is_dir() else read_pruned(tree)
    if pruned is not None:
        return sorted((name, record) for name, record
                      in (pruned.get("grids") or {}).items()
                      if isinstance(record, dict))
    found = []
    for path in sorted(Path(tree).glob(f"{GRIDS}/*/{GRID_FILE}")):
        document = _read_record(tree, path, strict)
        if isinstance(document, dict):
            found.append((path.parent.name, document))
    return found


def reference_stamp(reference: Reference | None) -> dict | None:
    """The reference a grid's heights were measured from, as its record
    names it: the energy and each partner's pool identity."""
    if reference is None or reference.energy_eh is None:
        return None
    return {"energy_eh": reference.energy_eh,
            "partners": {entry.get("label"): entry.get("identity")
                         for entry in reference.partners
                         if isinstance(entry, dict)}}


def _height(energy, reference: Reference | None) -> float | None:
    if (not isinstance(energy, (int, float)) or reference is None
            or reference.energy_eh is None):
        return None
    return (energy - reference.energy_eh) * EH_TO_KJ_PER_MOL


def _measured(record: dict, reference: Reference | None) -> dict:
    """A grid record with every height and guess barrier measured from
    `reference`, when the reference it names is another one: nothing reruns,
    the stored energies are measured from the new zero."""
    stamp = reference_stamp(reference)
    if record.get("reference") == stamp or stamp is None:
        return record
    record = json.loads(json.dumps(record))
    for key in ("guesses",):
        if isinstance(record.get(key), list):
            record[key] = [{**guess, "barrier": _height(guess.get("energy"),
                                                        reference)}
                           if isinstance(guess, dict) else guess
                           for guess in record[key]]
    saddles = [record.get("saddle")] + [attempt.get("saddle")
                                        for attempt in record.get("attempts") or []
                                        if isinstance(attempt, dict)]
    for saddle in saddles:
        if isinstance(saddle, dict):
            if saddle.get("kind") == "barrierless":
                pc_e = saddle.get("pc_energy_eh")
                if (not isinstance(pc_e, bool)
                        and isinstance(pc_e, (int, float))
                        and reference is not None
                        and reference.energy_eh is not None):
                    ref_e = float(reference.energy_eh)
                    height = max(0.0, (float(pc_e) - ref_e) * EH_TO_KJ_PER_MOL)
                    saddle["energy_eh"] = max(ref_e, float(pc_e))
                    saddle["height_kj"] = height
                    saddle["rc_energy_eh"] = ref_e
                    saddle["barrier_kj"] = height
                else:
                    saddle["height_kj"] = _height(saddle.get("energy_eh"), reference)
            else:
                saddle["height_kj"] = _height(saddle.get("energy_eh"), reference)
    record["reference"] = stamp
    return record


def remeasure_grids(tree: Path | str, reference: Reference | None) -> None:
    """Measure every grid record the step holds from `reference` when it
    names another: a pool that changed is a different zero, and each height
    and guess barrier moves with it without rerunning anything."""
    # A pruned step holds its grid records in `step.json` alone: writing one
    # would make a `grids/` that shadows them all.
    if reference_stamp(reference) is None or not (Path(tree) / GRIDS).is_dir():
        return
    for name, record in _grid_records(tree, False):
        measured = _measured(record, reference)
        if measured is not record:
            update_grid(grid_folder(tree, name), **{
                key: value for key, value in measured.items()
                if key in ("guesses", "saddle", "attempts", "reference")})


# --------------------------------------------------------------------------
# The grid record's outcome sections: answer, pass and saddle
# --------------------------------------------------------------------------
@dataclass
class Answer(Document):
    answer: int
    atoms: list
    changes: list
    set: list | None


@dataclass
class Pass(Document):
    scan: str | None
    kind: str | None
    answer: int | None
    energy_eh: float | None
    imaginary: float | None
    imaginary_modes: list
    pairs: list
    start: str = "guess"
    attempt: int = 1
    merged_into: object = MISSING


@dataclass
class Saddle(Document):
    scan: str | None
    kind: str | None
    answer: int | None
    job: str | None
    energy_eh: float | None
    imaginary: float | None
    imaginary_modes: list
    height_kj: float | None
    verified: bool
    no_irc: bool
    reaction: dict | None
    ends: dict | None
    rc_energy_eh: float | None
    pc_energy_eh: float | None
    barrier_kj: float | None


def _answer_from(document: dict) -> Answer:
    return Answer(answer=document["answer"], atoms=document.get("atoms") or [],
                  changes=document.get("changes") or [],
                  set=document.get("set"))


def _pass_from(document: dict) -> Pass:
    return Pass(scan=document.get("scan"), kind=document.get("kind"),
                answer=document.get("answer"),
                energy_eh=document.get("energy_eh"),
                imaginary=document.get("imaginary"),
                imaginary_modes=document.get("imaginary_modes") or [],
                pairs=document.get("pairs") or [],
                start=document.get("start") or "guess",
                attempt=int(document.get("attempt") or 1),
                merged_into=document.get("merged_into", MISSING))


def _saddle_from(document: dict) -> Saddle:
    return Saddle(scan=document.get("scan"), kind=document.get("kind"),
                  answer=document.get("answer"), job=document.get("job"),
                  energy_eh=document.get("energy_eh"),
                  imaginary=document.get("imaginary"),
                  imaginary_modes=document.get("imaginary_modes") or [],
                  height_kj=document.get("height_kj"),
                  verified=bool(document.get("verified")),
                  no_irc=bool(document.get("no_irc")),
                  reaction=document.get("reaction"),
                  ends=document.get("ends"),
                  rc_energy_eh=document.get("rc_energy_eh"),
                  pc_energy_eh=document.get("pc_energy_eh"),
                  barrier_kj=document.get("barrier_kj"))


def read_answers(tree: Path | str, *, strict: bool = False) -> dict:
    """Every grid record's answer, keyed by grid name, read once each. A
    record whose set the document no longer names is read too: it answers
    to no Candidate (`scan_answer_rank`). `pot status` reads them strictly."""
    found = {}
    for name, record in _grid_records(tree, strict):
        answer = record.get("answer")
        if isinstance(answer, dict) and "answer" in answer:
            found[name] = _answer_from(answer)
    return found


def read_passes(tree: Path | str, *, strict: bool = False) -> list:
    """Every gate pass the route recorded, as `(grid name, pass record)`. A
    guess that merged into another Candidate's saddle still holds its own
    pass, which is how a saddle knows every Candidate it belongs to. `pot
    status` reads them strictly."""
    found = []
    for name, record in _grid_records(tree, strict):
        held = record.get("pass")
        if isinstance(held, dict):
            found.append((held.get("scan") or name, _pass_from(held)))
    return found


def read_saddles(tree: Path | str, *, strict: bool = False,
                 reference: Reference | None | Missing = MISSING) -> list:
    """Every saddle the route finished, from each grid record, ordered by
    energy, its height measured from the step's reference (`reference`, when
    the caller read it): a record measured from another reference is
    measured again from the stored energy. A saddle whose Candidate the
    document no longer names is a real saddle and is read, answering to
    none. `pot status` reads them strictly."""
    if isinstance(reference, Missing):
        reference = read_reference(tree, strict=strict)
    found = []
    for _name, record in _grid_records(tree, strict):
        if isinstance(record.get("saddle"), dict):
            found.append(_saddle_from(_measured(record, reference)["saddle"]))
    found.sort(key=lambda item: (item.energy_eh is None, item.energy_eh or 0.0,
                                 item.scan or ""))
    return found


def grid_saddle(tree: Path | str, name: str) -> dict | None:
    """One grid's saddle section, or None when it holds none."""
    record = read_grid(grid_folder(tree, name))
    saddle = (record or {}).get("saddle")
    return saddle if isinstance(saddle, dict) else None


def as_saddle(record: Saddle | dict | None) -> Saddle | None:
    """A saddle record, whether the caller holds the record or a mapping."""
    if isinstance(record, Saddle) or not isinstance(record, dict):
        return record
    return _saddle_from(record)


def write_answer(folder: Path, answer: Answer | dict) -> None:
    """Write one grid record's answer."""
    if isinstance(answer, dict):
        answer = _answer_from(answer)
    update_grid(folder, answer=answer)


def write_pass(folder: Path, record: Pass | dict) -> None:
    """Write one grid record's pass, the merge's rewrite included."""
    if isinstance(record, dict):
        record = _pass_from(record)
    update_grid(folder, **{"pass": record})


def write_saddle(tree: Path | str, scan: dict, record: Saddle | dict,
                 reference: Reference | None = None) -> None:
    """Write one grid record's saddle, naming the reference its height was
    measured from."""
    if isinstance(record, dict):
        record = _saddle_from(record)
    stamp = reference_stamp(reference)
    update_grid(grid_folder(tree, scan_folder_name(scan)), saddle=record,
                **({} if stamp is None else {"reference": stamp}))


def _candidate_rank_index(document: candidates.Candidates) -> dict[str, int]:
    index: dict[str, int] = {}
    for candidate in document.candidates:
        key = set_signature(candidate.get("changes"))
        if key not in index:
            index[key] = candidate["rank"]
    return index


def _rank_of_set(document, wanted,
                 rank_index: dict[str, int] | None = None) -> int | None:
    if wanted is None:
        return None
    if rank_index is not None:
        return rank_index.get(set_signature(wanted))
    return _candidate_rank_index(
        candidates.as_candidates(document)).get(set_signature(wanted))


def scan_answer_rank(document: candidates.Candidates | dict, scan: dict,
                     answers: dict,
                     rank_index: dict[str, int] | None = None) -> int | None:
    """The rank a scan answers to in `document` now, or None when its set has
    left the document.

    A scan is identified by its atoms and never by a rank, so a finished scan
    keeps the Candidate it answered to even when a wider region renumbers the
    Candidates. Its recorded set is matched against the document's
    Candidates; when that set is gone the scan answers to no Candidate.
    A scan not yet run answers to the set the plan recorded, else to the rank
    the plan named. `answers` is a render's one read of each grid record's answer."""
    document = candidates.as_candidates(document)
    index = (_candidate_rank_index(document) if rank_index is None
             else rank_index)
    name = scan.get("scan") or scan_folder_name(scan)
    recorded = answers.get(name)
    if recorded is not None:
        wanted = recorded.set
        if wanted is not None:
            return _rank_of_set(document, wanted, index)
        return scan.get("answer")
    wanted = scan.get("set")
    if wanted is not None:
        found = _rank_of_set(document, wanted, index)
        if found is not None:
            return found
    return scan.get("answer")


def answer_ranks(document: candidates.Candidates | dict, scans: list,
                 answers: dict) -> dict:
    """Each scan folder's folder name mapped to the rank it answers to now."""
    document = candidates.as_candidates(document)
    rank_index = _candidate_rank_index(document)
    return {(scan.get("scan") or scan_folder_name(scan)):
            scan_answer_rank(document, scan, answers, rank_index)
            for scan in scans}


def saddle_members(document: candidates.Candidates | dict, saddles: list,
                   answers: dict, passes: list) -> dict:
    """Each saddle's scan folder mapped to every rank whose guess is that
    saddle: the scan's own answer and every pass within the merge's energy
    and frequency."""
    document = candidates.as_candidates(document)
    rank_index = _candidate_rank_index(document)
    found = {}
    for saddle in saddles:
        name = (saddle.scan if isinstance(saddle, (Pass, Saddle))
                else saddle.get("scan"))
        answer = (saddle.answer if isinstance(saddle, (Pass, Saddle))
                  else saddle.get("answer"))
        ranks = set()
        own = scan_answer_rank(
            document, {"scan": name, "answer": answer}, answers, rank_index)
        if own is not None:
            ranks.add(own)
        for pass_name, record in passes:
            if not same_saddle(record, saddle):
                continue
            answer = answers.get(pass_name)
            if answer is not None:
                wanted = answer.set
                rank = (_rank_of_set(document, wanted, rank_index)
                        if wanted is not None else record.answer)
            else:
                rank = record.answer
            if rank is not None:
                ranks.add(rank)
        found[name] = ranks
    return found


def same_saddle(one: Pass | Saddle | dict, other: Pass | Saddle | dict) -> bool:
    """Whether two passes read as one saddle: energy within 0.4 kJ/mol and
    the lowest imaginary mode within 5 cm-1."""
    energy, imaginary = _saddle_facts(one)
    other_energy, other_imaginary = _saddle_facts(other)
    if energy is None or imaginary is None:
        return False
    if other_energy is None or other_imaginary is None:
        return False
    return (abs(energy - other_energy) * EH_TO_KJ_PER_MOL <= ROUTE_ENERGY
            and abs(imaginary - other_imaginary) <= ROUTE_FREQUENCY)


def _saddle_facts(record):
    if isinstance(record, (Pass, Saddle)):
        return record.energy_eh, record.imaginary
    return record.get("energy_eh"), record.get("imaginary")


def route_grid_entries(tree: Path | str) -> list:
    """The plan's grids with the folder each one runs in."""
    plan = read_plan(tree)
    return [{**grid, "folder": grid["name"]}
            for grid in (plan.grids if plan is not None else [])]


# --------------------------------------------------------------------------
# The Candidates a tier runs
# --------------------------------------------------------------------------
def chosen(document: candidates.Candidates | dict) -> list:
    """The Candidates a tier runs: every Candidate the document names."""
    return list(candidates.as_candidates(document).candidates)


def one_consent(document: candidates.Candidates | dict) -> bool:
    """Whether a given mapped reaction made this document. Its one Candidate
    has no Energy ceiling and no top-K: the reaction itself is the consent."""
    return candidates.is_mapped(candidates.as_candidates(document))


@dataclass(frozen=True)
class FolderRecords:
    """A Reaction folder's records, each read once: the plan and reference,
    every grid record by name, and the answers and saddles those hold. Every
    reader of a folder's state takes these rather than reading the files
    again: inside `reading(records)` a grid record is served from `grids`."""
    plan: Plan | None
    reference: Reference | None
    answers: dict
    saddles: list
    tree: Path | None = None
    grids: dict | None = None


def read_folder_records(tree: Path | str, *,
                        strict: bool = False) -> FolderRecords:
    """Read a Reaction folder's records once. With `strict`, a record that
    exists but does not parse raises `StatusRecordError` naming it; a missing
    record is a normal absence."""
    reference = read_reference(tree, strict=strict)
    plan = read_plan(tree, strict=strict)
    grids = dict(_grid_records(tree, strict))
    token = _SNAPSHOT.set((Path(tree), grids))
    try:
        return FolderRecords(
            plan=plan, reference=reference,
            answers=read_answers(tree, strict=strict),
            saddles=read_saddles(tree, strict=strict, reference=reference),
            tree=Path(tree), grids=grids)
    finally:
        _SNAPSHOT.reset(token)


@contextmanager
def reading(records: FolderRecords) -> Iterator[None]:
    """Serve every grid record of `records`' folder from its one read for the
    duration: a render reads each record once, however many of its readers
    look at one grid."""
    if records.tree is None or records.grids is None:
        yield
        return
    token = _SNAPSHOT.set((records.tree, records.grids))
    try:
        yield
    finally:
        _SNAPSHOT.reset(token)


# --------------------------------------------------------------------------
# The Candidates document's partners as the chain reads them
# --------------------------------------------------------------------------
def partner_offsets(document: candidates.Candidates | dict) -> dict:
    """Each partner's first atom index in the partners' one numbering."""
    document = candidates.as_candidates(document)
    offsets, offset = {}, 0
    for partner in document.partners:
        offsets[partner["label"]] = offset
        offset += len(partner["elements"])
    return offsets


def candidate_set(document: candidates.Candidates | dict,
                  candidate: dict) -> bondset.BondSet:
    """One Candidate as an ordinary partner set: the document's partners, the
    Candidate's changes and the source the enumeration recorded."""
    document = candidates.as_candidates(document)
    return bondset.BondSet(schema=bondset.SCHEMA, partners=document.partners,
                           changes=candidate["changes"],
                           source=candidates.source(document), resolved=None)


def partner_jobs(document: candidates.Candidates | dict) -> dict:
    """Each partner's job as the document names it, defaulting to the names
    the chain's own plan uses for the benchmark arm's trees."""
    document = candidates.as_candidates(document)
    return {name: partner.get("job") or f"partners/{name}"
            for name, partner in zip(("A", "B"), document.partners)}


# The folders one attempt writes, moved together under `attempt-<n>/` when
# that attempt fails, or its saddle shows no change, and a later guess runs.
ATTEMPT_PARTS = ("full", "full-unconverged", "irc", "irc-short")


def attempt_indices(folder: Path | str) -> list[int]:
    """The attempt folders a grid has already moved, in order."""
    found = []
    for path in Path(folder).glob("attempt-*"):
        suffix = path.name[len("attempt-"):]
        if path.is_dir() and suffix.isdigit():
            found.append(int(suffix))
    return sorted(found)


def has_standard_attempt(folder: Path | str) -> bool:
    """Whether the grid's standard folders hold its latest attempt."""
    folder = Path(folder)
    record = read_grid(folder) or {}
    saddle = record.get("saddle")
    if (isinstance(saddle, dict) and saddle.get("kind") == "barrierless"
            and not (folder / "full").is_dir()):
        return False
    return (isinstance(record.get("pass"), dict)
            or any((folder / part).is_dir() for part in ATTEMPT_PARTS))


def grid_files(folder: Path | str) -> dict | None:
    """What a pruned grid's deleted files said, as the prune folded them into
    its record (`attempts`, `states`, `searched`, `scan_input` and, for a
    kept saddle, `quality`), or None for a grid whose files still stand."""
    files = (read_grid(folder) or {}).get("files")
    return files if isinstance(files, dict) else None


def attempt_count(folder: Path | str) -> int:
    """How many attempts a grid has run: the moved ones plus the one whose
    folders still stand in the standard places, or the count a pruned grid
    folded into its record."""
    files = grid_files(folder)
    if files is not None:
        return int(files.get("attempts") or 0)
    moved = attempt_indices(folder)
    return (moved[-1] if moved else 0) + (1 if has_standard_attempt(folder) else 0)
