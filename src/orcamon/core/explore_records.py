"""The exploration's record files: one dataclass, one reader and one writer
for each document under a Reaction folder, and the queries over them.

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
from dataclasses import dataclass, field, fields
from pathlib import Path

from .units import EH_TO_KJ_PER_MOL

from . import bondset, candidates
from .explore_shared import every_kept, SetIdentity, set_signature, NESTED_SCHEMA, PLAN_SCHEMA, REFERENCE_LEVEL, REFERENCE_SCHEMA, REQUEST_SCHEMA, ROUTE_ENERGY, ROUTE_FREQUENCY, StatusRecordError


class Missing:
    """A key the file did not carry. The writer leaves it out again, and it
    reads as false and as no value, so `or` and `isinstance` behave as they
    did on an absent dictionary key."""

    def __bool__(self) -> bool:
        return False

    def __repr__(self) -> str:
        return "MISSING"


MISSING = Missing()


class Document:
    """A typed record of one of the exploration's files. Its fields are the
    document's keys, in the writer's order; a caller reads them by name,
    never as a mapping."""

    def as_dict(self) -> dict:
        """The record as the plain JSON document the writer emits: what a
        caller that edits a document copies before changing it."""
        return _json(self)


def _json(value):
    """A record as the JSON value to write: its present fields, in order."""
    if isinstance(value, Document):
        return {item.name: _json(getattr(value, item.name))
                for item in fields(value)
                if getattr(value, item.name) is not MISSING
                and not item.metadata.get("derived")}
    if isinstance(value, dict):
        return {key: _json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json(item) for item in value]
    return value


def as_candidates(document):
    """The Candidates record, whether the caller holds the record or the
    mapping it built."""
    if isinstance(document, Candidates) or not isinstance(document, dict):
        return document
    return read_candidates_value(document)


def as_set(document):
    """The set record, whether the caller holds the record or a mapping."""
    if isinstance(document, BondSet) or not isinstance(document, dict):
        return document
    return BondSet(schema=document.get("schema"), partners=document.get("partners") or [],
                   changes=document.get("changes") or [],
                   source=document.get("source"), resolved=document.get("resolved"))


def as_plan(plan):
    """The plan record, whether the caller holds the record or a mapping."""
    if isinstance(plan, Plan) or not isinstance(plan, dict):
        return plan
    return _plan_from({**{"schema": PLAN_SCHEMA}, **plan})


def as_reference(reference):
    """The reference record, whether the caller holds the record or a mapping."""
    if isinstance(reference, Reference) or not isinstance(reference, dict):
        return reference
    return Reference(schema=reference.get("schema"), level=reference.get("level"),
                     solvent=reference.get("solvent"),
                     partners=reference.get("partners") or [],
                     energy_eh=reference.get("energy_eh"))


def _write(path, record) -> bool:
    """Write a record, or a dictionary a caller built, as one JSON document:
    a temporary file beside the target is replaced over it, so a write that
    fails leaves the previous document whole (ADR 0052). The record is
    serialised before the file is made, so a value that cannot be written
    never reaches the target."""
    target = Path(path)
    replaced = target.exists()
    text = json.dumps(_json(record), indent=1) + "\n"
    temporary = target.with_name(f"{target.name}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return replaced


# --------------------------------------------------------------------------
# The set: c<rank>/set.json, and the EC's resolved copy
# --------------------------------------------------------------------------
@dataclass
class BondSet(Document):
    schema: int
    partners: list
    changes: list
    source: dict | None
    resolved: dict | None


def read_set(path) -> BondSet:
    """The set document `path` holds. A schema this orcamon does not know is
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
                                   f"this orcamon reads schema {bondset.SCHEMA}")
    return BondSet(schema=schema, partners=document["partners"],
                   changes=document["changes"], source=document.get("source"),
                   resolved=document.get("resolved"))


def write_set(path, document) -> bool:
    """Write `document` as `path`, returning whether it replaced a file that
    was there. A set is written whole and never merged."""
    if isinstance(document, dict):
        document = BondSet(schema=document["schema"],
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
# The Candidates document: candidates.json
# --------------------------------------------------------------------------
@dataclass
class Candidates(Document):
    schema: int
    partners: list
    bounds: dict
    region: list | None
    source: dict
    solvent: str | None
    open_shell: bool | None
    ceiling: float | None
    starts: int
    candidates: list


def read_candidates(path) -> Candidates:
    """The Candidates document `path` holds. A schema this orcamon does not
    know is refused, naming it, before any of the document is used."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise candidates.CandidatesFileError(
            f"{path}: the Candidates cannot be read ({exc})") from None
    try:
        document = json.loads(text)
    except ValueError as exc:
        raise candidates.CandidatesFileError(
            f"{path}: the Candidates are not JSON ({exc})") from None
    if not isinstance(document, dict):
        raise candidates.CandidatesFileError(
            f"{path}: the Candidates are not a JSON document")
    schema = document.get("schema")
    if schema != candidates.SCHEMA:
        raise candidates.CandidatesFileError(
            f"{path}: Candidates schema {schema!r} is unknown: this orcamon "
            f"reads schema {candidates.SCHEMA}")
    return Candidates(schema=schema, partners=document["partners"],
                      bounds=document["bounds"], region=document.get("region"),
                      source=document.get("source") or {"kind": "enumerated"},
                      solvent=document.get("solvent"),
                      open_shell=document.get("open_shell"),
                      ceiling=document.get("ceiling"),
                      starts=document.get("starts"),
                      candidates=document["candidates"])


def write_candidates(path, document) -> bool:
    """Write `document` as `path`, returning whether it replaced a file that
    was there. The document is written whole and never merged."""
    if isinstance(document, dict):
        document = read_candidates_value(document)
    try:
        return _write(path, document)
    except OSError as exc:
        raise candidates.CandidatesFileError(
            f"{path}: the Candidates cannot be written ({exc})") from None


def read_candidates_value(document: dict) -> Candidates:
    """One in-memory Candidates mapping as its record, as the writer's caller
    built it."""
    return Candidates(schema=document.get("schema", candidates.SCHEMA),
                      partners=document.get("partners") or [],
                      bounds=document.get("bounds") or {},
                      region=document.get("region"),
                      source=document.get("source") or {"kind": "enumerated"},
                      solvent=document.get("solvent"),
                      open_shell=document.get("open_shell"),
                      ceiling=document.get("ceiling"),
                      starts=document.get("starts"),
                      candidates=document.get("candidates") or [])


# --------------------------------------------------------------------------
# The plan: plan.json
# --------------------------------------------------------------------------
@dataclass
class Plan(Document):
    schema: int
    solvent: str | None
    ceiling: float | None
    starts: int
    pool: dict
    poses: list
    scans: list
    charged_skipped: list
    charged_concerted: bool
    conformers: int | None
    crest: dict
    nested_bound: int


def plan_path(tree):
    return Path(tree) / "plan.json"


def _plan_from(document: dict) -> Plan:
    return Plan(schema=document["schema"], solvent=document.get("solvent"),
                ceiling=document.get("ceiling"), starts=document.get("starts"),
                pool=document.get("pool") or {}, poses=document.get("poses") or [],
                scans=document.get("scans") or [],
                charged_skipped=document.get("charged_skipped") or [],
                charged_concerted=bool(document.get("charged_concerted")),
                conformers=document.get("conformers"),
                crest=document.get("crest") or {},
                nested_bound=document.get("nested_bound") or 0)


def read_plan(tree, *, strict: bool = False) -> Plan | None:
    """The folder's `plan.json`, or None when it holds none or it does not
    read as this schema. `--status` reads it strictly."""
    document = _read_record(tree, plan_path(tree), strict)
    if not isinstance(document, dict) or document.get("schema") != PLAN_SCHEMA:
        return None
    return _plan_from(document)


def plan_schema(tree) -> int | None:
    """The schema an existing `plan.json` names, or None when the file is
    absent or unreadable. A schema this orcamon does not read is why a route
    asks for a new plan rather than silently planning over it."""
    try:
        document = json.loads(plan_path(tree).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(document, dict):
        return None
    schema = document.get("schema")
    return schema if isinstance(schema, int) else None


def write_plan(tree, plan) -> None:
    if isinstance(plan, dict):
        plan = _plan_from(plan)
    plan_path(tree).write_text(json.dumps(_json(plan), indent=1) + "\n")


# --------------------------------------------------------------------------
# The request: request.json
# --------------------------------------------------------------------------
@dataclass
class Request(Document):
    schema: int
    conformers: object = MISSING
    poses: object = MISSING
    charged_concerted: bool = False


def request_path(dock) -> Path:
    return Path(dock) / "request.json"


def read_request(dock) -> Request | None:
    """A docking folder's `request.json` (the conformer cap, poses and
    `--charged-concerted` it was asked for), or a one-molecule Reaction
    folder's (its `--charged-concerted` only), written before the first job.
    None when the folder holds none or it does not
    read as this schema."""
    try:
        document = json.loads(request_path(dock).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(document, dict) or document.get("schema") != REQUEST_SCHEMA:
        return None
    return Request(schema=REQUEST_SCHEMA,
                   conformers=document.get("conformers", MISSING),
                   poses=document.get("poses", MISSING),
                   charged_concerted=bool(document.get("charged_concerted")))


def write_request(dock, conformers: int, poses: int,
                  charged_concerted: bool) -> None:
    """Record what a plan asked the docking for before starting any job, so a
    plan that dies or is stopped resumes as it was asked."""
    path = request_path(dock)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_json(Request(
        schema=REQUEST_SCHEMA, conformers=int(conformers), poses=int(poses),
        charged_concerted=bool(charged_concerted))), indent=1) + "\n")


def write_one_request(folder, charged_concerted: bool) -> None:
    """Record a one-molecule plan's `--charged-concerted` in the Reaction
    folder's `request.json` before its first job, as a pair's docking request
    does, so a plan stopped before `plan.json` resumes as it was asked.
    `read_request(folder)` reads it back."""
    path = request_path(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_json(Request(
        schema=REQUEST_SCHEMA, charged_concerted=bool(charged_concerted))),
        indent=1) + "\n")


# --------------------------------------------------------------------------
# The reference: reference.json
# --------------------------------------------------------------------------
@dataclass
class Reference(Document):
    schema: int
    level: str
    solvent: str | None
    partners: list
    energy_eh: float


def reference_path(tree):
    return Path(tree) / "reference.json"


def read_reference(tree, *, strict: bool = False) -> Reference | None:
    """The folder's `reference.json`, or None when it holds none or cannot
    be read. `--status` and a re-render only read it; `--status`
    reads it strictly."""
    data = _read_record(tree, reference_path(tree), strict)
    if not isinstance(data, dict) or data.get("schema") != REFERENCE_SCHEMA \
            or not isinstance(data.get("energy_eh"), (int, float)) \
            or not isinstance(data.get("partners"), list):
        return None
    return Reference(schema=REFERENCE_SCHEMA, level=data.get("level"),
                    solvent=data.get("solvent"),
                    partners=data["partners"], energy_eh=data["energy_eh"])


def reference_record(document, partners: list) -> Reference:
    """`reference.json`'s record: each partner's source and energy, the level
    and solvent, and the sum the TS heights are measured from."""
    document = as_candidates(document)
    return Reference(
        schema=REFERENCE_SCHEMA, level=REFERENCE_LEVEL,
        solvent=document.solvent if document is not None else None,
        partners=partners,
        energy_eh=sum(float(partner["energy_eh"]) for partner in partners))


def write_reference(tree, reference: Reference) -> Reference:
    """Write `reference.json`. It is written once, and a later call reads
    it."""
    reference_path(tree).write_text(json.dumps(_json(reference), indent=1) + "\n")
    return reference


# --------------------------------------------------------------------------
# A supplied pool: pool/provenance.json, and the docking's pool.json
# --------------------------------------------------------------------------
@dataclass
class Provenance(Document):
    schema: int
    source: str
    given: str
    conformers: int
    lowest_eh: float
    sha256: str
    renumbered: bool
    identity: str
    identity_reason: str | None
    runtype: str | None
    levels: list | None
    quick: str | None
    constraints: list | None
    crest_version: str | None
    note: str
    # The molecule's own charge and multiplicity, from the partner's draft:
    # a pool has no job input for the docking to read them from. A record
    # written before they were recorded keeps them out.
    charge: object = MISSING
    mult: object = MISSING


def read_provenance(directory) -> Provenance | None:
    """A supplied pool's record: the finished search it was copied from, the
    identity that search carried and the note it is not the plan's own search.
    None when the folder holds no readable record. A field the file does not
    carry stays absent when the record is written again."""
    try:
        record = json.loads((Path(directory) / "provenance.json").read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict):
        return None
    try:
        return Provenance(**{item.name: record.get(item.name, MISSING)
                             for item in fields(Provenance)})
    except TypeError:
        return None


def write_provenance(directory, record: Provenance) -> None:
    (Path(directory) / "provenance.json").write_text(
        json.dumps(_json(record), indent=1) + "\n")


@dataclass
class DockingPool(Document):
    schema: int
    poses: list


def read_pool(directory) -> DockingPool:
    """A docking folder's pinned pose numbers, or an empty record when it
    holds none."""
    try:
        document = json.loads((Path(directory) / "pool.json").read_text())
    except (OSError, ValueError):
        return DockingPool(schema=1, poses=[])
    if not isinstance(document, dict) or document.get("schema") != 1:
        return DockingPool(schema=1, poses=[])
    return DockingPool(schema=1, poses=document.get("poses") or [])


def write_pool(directory, pool: DockingPool) -> None:
    (Path(directory) / "pool.json").write_text(
        json.dumps(_json(pool), indent=1) + "\n")


# --------------------------------------------------------------------------
# The queries over the records
# --------------------------------------------------------------------------
def pool_record(tree, source: str, poses=None, name: str | None = None) -> dict:
    """A plan's pool as display reads it from the source now: its source, the
    members kept and the lowest energy. `poses`, when the caller already read
    them, is the pool read once. A supplied pool also names the search
    it was copied from, that search's runtype and whether an identity could be
    read from it.

    A two-partner plan's pool is per partner, and `name` reads that partner's
    own: a supplied one from `pool/<name>/`, while a partner whose conformers
    the plan derived or whose draft is its pose reads nothing."""
    if source not in ("dock", "conf", "crest/A", "supplied"):
        return {"source": source}
    directory = Path(tree) / "pool" / name if name else Path(tree) / "pool"
    if poses is None:
        from .explore_planning import source_poses, supplied_pool

        poses = (supplied_pool(directory) if name
                 else source_poses(tree, source))
    lowest = min((pose.energy_eh for pose in poses), default=None)
    record = {"source": source, "members": len(poses), "lowest_eh": lowest}
    if source == "supplied":
        provenance = read_provenance(directory)
        record["from"] = provenance.source if provenance is not None else None
        record["runtype"] = provenance.runtype if provenance is not None else None
        record["verified"] = (provenance.identity == "read"
                              if provenance is not None else False)
    return record


def _record_name(tree, path) -> str:
    """A record's path as `--status` reports it: relative to the route."""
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
                f"{_record_name(tree, path)}: "
                f"{getattr(exc, 'strerror', None) or exc}") from None
        return None
    try:
        return json.loads(text)
    except ValueError as exc:
        if strict:
            raise StatusRecordError(
                f"{_record_name(tree, path)}: {exc}") from None
        return None


def pose_entries(poses) -> list:
    """The pool's poses as `plan.json` names them: the point, the guest and
    structure that label it, and its energy."""
    return [{"point": pose.index, "label": pose.label, "side": pose.side,
             "guest": pose.guest, "structure": pose.structure,
             "energy_eh": pose.energy_eh}
            for pose in poses]


def scan_folder(tree, name: str) -> Path:
    return Path(tree) / "scans" / name


def _sibling_set(tree, name: str, strict: bool):
    """The Bond-change set the scan folder's `answer.json` names, for a record
    that does not carry one, or None when there is no answer."""
    path = scan_folder(tree, name) / "answer.json"
    document = _read_record(tree, path, strict)
    if not isinstance(document, dict):
        return MISSING, None
    return document.get("set"), document.get("answer")


def saddle_path(tree, scan: dict) -> Path:
    from .explore_planning import scan_folder_name

    return scan_folder(tree, scan_folder_name(scan)) / "saddle.json"


# --------------------------------------------------------------------------
# The four derived records: answer, pass, saddle and the Nested record
# --------------------------------------------------------------------------
@dataclass
class Answer(Document):
    answer: int
    atoms: list
    changes: list
    set: list | None

    @property
    def identity(self):
        return SetIdentity(set_signature(self.set))


@dataclass
class Pass(Document):
    scan: str
    kind: str
    answer: int
    energy_eh: float | None
    imaginary: float | None
    imaginary_modes: list
    pairs: list
    merged_into: object = MISSING
    scan_set: object = field(default=MISSING, metadata={"derived": True})


@dataclass
class Saddle(Document):
    scan: str
    kind: str
    answer: int
    job: str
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
    scan_set: object = field(default=MISSING, metadata={"derived": True})


@dataclass
class NestedAttempt(Document):
    kind: str
    pose: int
    bonds: list
    held: list
    scanned: list
    held_separation: float
    answer: int
    atoms: list
    changes: list
    set: list
    folder: object = MISSING

    @property
    def identity(self):
        return SetIdentity(set_signature(self.set))


@dataclass
class Nested(Document):
    schema: int
    attempts: list


def _answer_from(document: dict) -> Answer:
    return Answer(answer=document["answer"], atoms=document.get("atoms") or [],
                  changes=document.get("changes") or [],
                  set=document.get("set"))


def _pass_from(document: dict, scan_set=MISSING) -> Pass:
    return Pass(scan=document.get("scan"), kind=document.get("kind"),
                answer=document.get("answer"),
                energy_eh=document.get("energy_eh"),
                imaginary=document.get("imaginary"),
                imaginary_modes=document.get("imaginary_modes") or [],
                pairs=document.get("pairs") or [],
                merged_into=document.get("merged_into", MISSING),
                scan_set=scan_set)


def _saddle_from(document: dict, scan_set=MISSING) -> Saddle:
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
                  barrier_kj=document.get("barrier_kj"),
                  scan_set=scan_set)


def _nested_from(document: dict) -> NestedAttempt:
    return NestedAttempt(kind=document.get("kind"), pose=document.get("pose"),
                         bonds=document.get("bonds") or [],
                         held=document.get("held") or [],
                         scanned=document.get("scanned") or [],
                         held_separation=document.get("held_separation") or 0.0,
                         answer=document.get("answer"),
                         atoms=document.get("atoms") or [],
                         changes=document.get("changes") or [],
                         set=document.get("set") or [],
                         folder=document.get("folder", MISSING))


def read_answers(tree, kept, *, strict: bool = False) -> dict:
    """Every scan folder's `answer.json` whose Candidate is in the kept set,
    keyed by folder name, read once each. `--status` reads them strictly."""
    found = {}
    for path in sorted(Path(tree).glob("scans/*/answer.json")):
        document = _read_record(tree, path, strict)
        if not isinstance(document, dict):
            continue
        answer = _answer_from(document)
        if kept.holds(answer.identity):
            found[path.parent.name] = answer
    return found


def _record_set(tree, folder_name: str, strict: bool, answers):
    """The set a record's sibling `answer.json` names, from a reader's one
    read of the answers when it has them, else from the file."""
    if answers is not None:
        answer = answers.get(folder_name)
        return answer.set if answer is not None else MISSING
    return _sibling_set(tree, folder_name, strict)[0]


def _record_identity(kept, folder_name: str, answer, scan_set):
    """A shared scan's record is identified by its scan's spec, its folder
    and the first Candidate the standing plan says planned it; a Nested
    record answers to its own Candidate's set signature."""
    if scan_set is not MISSING:
        return SetIdentity(set_signature(scan_set))
    return kept.scan_identity(folder_name, answer)


def _is_nested(name: str, document: dict) -> bool:
    return document.get("kind") == "nested" or "-nested-" in name


def read_passes(tree, kept, *, strict: bool = False, answers=None) -> list:
    """Every gate pass the route recorded that belongs to the kept set, as
    `(scan name, pass record)`. A guess that merged into another Candidate's
    saddle still holds its own pass, which is how a saddle knows every
    Candidate it belongs to. `--status` reads them strictly."""
    found = []
    for path in sorted(Path(tree).glob("scans/*/pass.json")):
        document = _read_record(tree, path, strict)
        if not isinstance(document, dict):
            continue
        name = document.get("scan") or path.parent.name
        scan_set = MISSING
        if _is_nested(path.parent.name, document):
            scan_set = _record_set(tree, path.parent.name, strict, answers)
        record = _pass_from(document, scan_set)
        if kept.holds(_record_identity(kept, path.parent.name, record.answer,
                                       scan_set)):
            found.append((name, record))
    return found


def read_saddles(tree, kept, *, strict: bool = False, answers=None) -> list:
    """Every saddle the route finished that belongs to the kept set, from
    each scan folder's `saddle.json`, ordered by energy. `--status` reads
    them strictly."""
    found = []
    for path in sorted(Path(tree).glob("scans/*/saddle.json")):
        document = _read_record(tree, path, strict)
        if not isinstance(document, dict):
            continue
        scan_set = MISSING
        if _is_nested(path.parent.name, document):
            scan_set = _record_set(tree, path.parent.name, strict, answers)
        record = _saddle_from(document, scan_set)
        if kept.holds(_record_identity(kept, path.parent.name, record.answer,
                                       scan_set)):
            found.append(record)
    found.sort(key=lambda item: (item.energy_eh is None, item.energy_eh or 0.0,
                                 item.scan or ""))
    return found


def as_saddle(record):
    """A saddle record, whether the caller holds the record or a mapping."""
    if isinstance(record, Saddle) or not isinstance(record, dict):
        return record
    return _saddle_from(record)


_UNREAD = object()


def kept_for(tree, document=None, plan=_UNREAD, *, strict: bool = False,  # noqa: PLR0913
             sets=None, poses=None):
    """The kept set the folder's standing plan keeps, for a derived record's
    reader. A folder that holds no readable Candidates document keeps
    nothing. A caller that already read the document and plan passes them,
    so neither is read twice."""
    from .explore_planning import one_consent
    from .explore_shared import kept_sets

    if document is None:
        try:
            document = read_candidates(Path(tree) / "candidates.json")
        except candidates.CandidatesFileError:
            return kept_sets(None, None, True)
    if plan is _UNREAD:
        plan = read_plan(tree, strict=strict)
    return kept_sets(document, document.ceiling, bool(document.open_shell),
                     read_reference(tree, strict=strict), plan=plan, tree=tree,
                     sets=sets, poses=poses, by_screen=one_consent(document))


def all_kept_for(tree):
    """Every Candidate the folder's document names, and every scan its plan
    lists: the set a caller passes when the base branch's output showed the
    route's records unfiltered."""
    try:
        document = read_candidates(Path(tree) / "candidates.json")
    except candidates.CandidatesFileError:
        return every_kept(None)
    return every_kept(document, read_plan(tree), tree)


def write_answer(folder, answer) -> None:
    """Write one scan folder's `answer.json`."""
    if isinstance(answer, dict):
        answer = _answer_from(answer)
    Path(folder).mkdir(parents=True, exist_ok=True)
    (Path(folder) / "answer.json").write_text(
        json.dumps(_json(answer), indent=1) + "\n")


def write_pass(folder, record) -> None:
    """Write one scan folder's `pass.json`, the merge's rewrite included."""
    if isinstance(record, dict):
        record = _pass_from(record)
    (Path(folder) / "pass.json").write_text(
        json.dumps(_json(record), indent=1) + "\n")


def write_saddle(tree, scan: dict, record) -> None:
    if isinstance(record, dict):
        record = _saddle_from(record)
    path = saddle_path(tree, scan)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_json(record), indent=1) + "\n")


def write_nested(tree, attempts: list) -> None:
    """Write `nested.json`: the Nested attempts, in the order they were
    planned."""
    record = Nested(schema=NESTED_SCHEMA,
                    attempts=[attempt if isinstance(attempt, NestedAttempt)
                              else _nested_from(attempt)
                              for attempt in attempts])
    (Path(tree) / "nested.json").write_text(
        json.dumps(_json(record), indent=1) + "\n")


def read_nested(tree, kept, *, strict: bool = False) -> list | None:
    """The Nested attempts this folder's route recorded whose Candidate is in
    the kept set, or None when it recorded none. `--status` reads it strictly
    and once per status."""
    document = _read_record(tree, Path(tree) / "nested.json", strict)
    if not isinstance(document, dict) \
            or document.get("schema") != NESTED_SCHEMA:
        return None
    attempts = [_nested_from(item) for item in document.get("attempts") or []
                if isinstance(item, dict)]
    # A Nested attempt belongs to one Candidate: its set signature decides,
    # and its rank decides when the set no longer answers to any Candidate.
    return [attempt for attempt in attempts
            if kept.holds(attempt.identity) and kept.holds_rank(attempt.answer)]


def _rank_of_set(document, wanted) -> int | None:
    document = as_candidates(document)
    if wanted is None:
        return None
    for candidate in document.candidates:
        if candidate.get("changes") == wanted:
            return candidate["rank"]
    return None


def scan_answer_rank(document, scan: dict, answers: dict) -> int | None:
    """The rank a scan answers to in `document` now, or None when its set has
    left the document.

    A scan is identified by its atoms and never by a rank, so a finished scan
    keeps the Candidate it answered to even when a wider region renumbers the
    Candidates. Its recorded set is matched against the document's
    Candidates; when that set is gone the scan answers to no Candidate.
    A scan not yet run answers to the set the plan recorded, else to the rank
    the plan named. `answers` is a render's one read of each `answer.json`."""
    document = as_candidates(document)
    from .explore_planning import scan_folder_name

    name = scan.get("scan") or scan_folder_name(scan)
    recorded = answers.get(name)
    if recorded is not None:
        wanted = recorded.set
        if wanted is not None:
            return _rank_of_set(document, wanted)
        return scan.get("answer")
    wanted = scan.get("set")
    if wanted is not None:
        found = _rank_of_set(document, wanted)
        if found is not None:
            return found
    return scan.get("answer")


def answer_ranks(document, scans: list, answers: dict) -> dict:
    """Each scan folder's folder name mapped to the rank it answers to now."""
    document = as_candidates(document)
    from .explore_planning import scan_folder_name

    return {(scan.get("scan") or scan_folder_name(scan)):
            scan_answer_rank(document, scan, answers)
            for scan in scans}


def saddle_members(document, saddles: list, answers: dict,
                   passes: list) -> dict:
    """Each saddle's scan folder mapped to every rank whose guess is that
    saddle: the scan's own answer and every pass within the merge's energy
    and frequency."""
    document = as_candidates(document)
    found = {}
    for saddle in saddles:
        name = saddle.scan if isinstance(saddle, Document) else saddle.get("scan")
        answer = (saddle.answer if isinstance(saddle, Document)
                  else saddle.get("answer"))
        ranks = set()
        own = scan_answer_rank(document, {"scan": name, "answer": answer},
                               answers)
        if own is not None:
            ranks.add(own)
        for pass_name, record in passes:
            if not _same_saddle(record, saddle):
                continue
            answer = answers.get(pass_name)
            if answer is not None:
                wanted = answer.set
                rank = (_rank_of_set(document, wanted)
                        if wanted is not None else record.answer)
            else:
                rank = record.answer
            if rank is not None:
                ranks.add(rank)
        found[name] = ranks
    return found


def _same_saddle(one, other) -> bool:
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
    if isinstance(record, Document):
        return record.energy_eh, record.imaginary
    return record.get("energy_eh"), record.get("imaginary")


def route_scan_entries(tree) -> list:
    """`plan.json`'s scans with the folder each one runs in."""
    from .explore_planning import scan_folder_name

    plan = read_plan(tree) or Plan(schema=PLAN_SCHEMA, solvent=None,
                                   ceiling=None, starts=0, pool={}, poses=[],
                                   scans=[], charged_skipped=[],
                                   charged_concerted=False, conformers=0,
                                   crest={}, nested_bound=0)
    return [{**scan, "folder": scan_folder_name(scan)} for scan in plan.scans]
