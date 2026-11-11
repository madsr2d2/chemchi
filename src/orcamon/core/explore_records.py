"""The exploration's record files: one dataclass, one reader and one writer
for each document under a Reaction folder, and the queries over them.

A record's fields are its JSON keys, in the order the writer emits them. Its
nested rows stay the lists and mappings the planner and the build tier build:
a scan's keys are in a different order for each kind, and the plan and route
read a row by the keys its kind names.

`Document`'s mapping methods let the callers outside the exploration core
that build and walk these files as dictionaries keep doing so; the
exploration reads the fields.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, fields
from pathlib import Path

from .units import EH_TO_KJ_PER_MOL

from . import bondset, candidates
from .explore_shared import NESTED_SCHEMA, PLAN_SCHEMA, REFERENCE_LEVEL, REFERENCE_SCHEMA, REQUEST_SCHEMA, ROUTE_ENERGY, ROUTE_FREQUENCY, StatusRecordError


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
    """A typed record that still reads like the JSON document it was read
    from, for the callers outside the exploration core that walk these files
    as mappings."""

    def __getitem__(self, key):
        value = getattr(self, key, MISSING)
        if value is MISSING:
            raise KeyError(key)
        return value

    def __setitem__(self, key, value) -> None:
        setattr(self, key, value)

    def __iter__(self):
        return iter(self.keys())

    def __len__(self) -> int:
        return len(self.keys())

    def keys(self) -> tuple:
        return tuple(item.name for item in fields(self)
                     if getattr(self, item.name) is not MISSING)

    def items(self) -> tuple:
        return tuple((key, self[key]) for key in self)

    def values(self) -> tuple:
        return tuple(self[key] for key in self)

    def get(self, key, default=None):
        value = getattr(self, key, MISSING)
        return default if value is MISSING else value


def _json(value):
    """A record as the JSON value to write: its present fields, in order."""
    if isinstance(value, Document):
        return {item.name: _json(getattr(value, item.name))
                for item in fields(value)
                if getattr(value, item.name) is not MISSING}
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
    """Write a record, or a dictionary a caller built, as one JSON document."""
    target = Path(path)
    replaced = target.exists()
    target.write_text(json.dumps(_json(record), indent=1) + "\n", encoding="utf-8")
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


def read_provenance(directory) -> Provenance | None:
    """A supplied pool's record: the finished search it was copied from, the
    identity that search carried and the note it is not the plan's own search.
    None when the folder holds no readable record."""
    try:
        record = json.loads((Path(directory) / "provenance.json").read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict):
        return None
    try:
        return Provenance(**{item.name: record.get(item.name)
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
def pool_record(tree, source: str, poses=None) -> dict:
    """A plan's pool as display reads it from the source now: its source, the
    members kept and the lowest energy. `poses`, when the caller already read
    them, is the pool read once. A supplied pool also names the search
    it was copied from, that search's runtype and whether an identity could be
    read from it."""
    if poses is None:
        from .explore_planning import source_poses

        poses = source_poses(tree, source)
    lowest = min((pose.energy_eh for pose in poses), default=None)
    record = {"source": source, "members": len(poses), "lowest_eh": lowest}
    if source == "supplied":
        provenance = read_provenance(Path(tree) / "pool")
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


def _same_saddle(one: dict, other: dict) -> bool:
    """Whether two passes read as one saddle: energy within 0.4 kJ/mol and
    the lowest imaginary mode within 5 cm-1."""
    if one.get("energy_eh") is None or other.get("energy_eh") is None:
        return False
    if one.get("imaginary") is None or other.get("imaginary") is None:
        return False
    return (abs(one["energy_eh"] - other["energy_eh"]) * EH_TO_KJ_PER_MOL
            <= ROUTE_ENERGY
            and abs(one["imaginary"] - other["imaginary"]) <= ROUTE_FREQUENCY)


def saddle_path(tree, scan: dict) -> Path:
    from .explore_planning import scan_folder_name

    return Path(tree) / "scans" / scan_folder_name(scan) / "saddle.json"


def read_saddles(tree, *, strict: bool = False) -> list:
    """Every saddle the route finished, from each scan folder's
    `saddle.json`, ordered by energy. `--status` reads them strictly."""
    found = []
    for path in sorted(Path(tree).glob("scans/*/saddle.json")):
        record = _read_record(tree, path, strict)
        if isinstance(record, dict):
            found.append(record)
    found.sort(key=lambda item: (item.get("energy_eh") is None,
                                 item.get("energy_eh") or 0.0,
                                 item.get("scan") or ""))
    return found


def _write_saddle(tree, scan: dict, record: dict) -> None:
    path = saddle_path(tree, scan)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=1) + "\n")


def _recorded_answer(tree, scan_name: str, *, strict: bool = False) -> dict | None:
    """The Candidate a finished scan answered to, from its `answer.json`.
    `--status` reads it strictly."""
    path = Path(tree) / "scans" / scan_name / "answer.json"
    found = _read_record(tree, path, strict)
    return found if isinstance(found, dict) else None


def read_answers(tree, *, strict: bool = False) -> dict:
    """Every scan folder's `answer.json`, keyed by folder name, read once
    each. `--status` reads them strictly."""
    found = {}
    for path in sorted(Path(tree).glob("scans/*/answer.json")):
        record = _read_record(tree, path, strict)
        if isinstance(record, dict):
            found[path.parent.name] = record
    return found


def _rank_of_set(document, wanted) -> int | None:
    document = as_candidates(document)
    if wanted is None:
        return None
    for candidate in document.candidates:
        if candidate.get("changes") == wanted:
            return candidate["rank"]
    return None


def scan_answer_rank(tree, document, scan: dict,
                     answers: dict | None = None) -> int | None:
    """The rank a scan answers to in `document` now, or None when its set has
    left the document.

    A scan is identified by its atoms and never by a rank, so a finished scan
    keeps the Candidate it answered to even when a wider region renumbers the
    Candidates. Its recorded set is matched against the document's
    Candidates; when that set is gone the scan answers to no Candidate.
    A scan not yet run answers to the set the plan recorded,
    else to the rank the plan named. `answers` is a render's one read of each
    `answer.json`."""
    document = as_candidates(document)
    from .explore_planning import scan_folder_name

    name = scan.get("scan") or scan_folder_name(scan)
    recorded = (answers.get(name) if answers is not None
                else _recorded_answer(tree, name))
    if recorded is not None:
        wanted = recorded.get("set")
        if wanted is not None:
            return _rank_of_set(document, wanted)
        return scan["answer"]
    wanted = scan.get("set")
    if wanted is not None:
        found = _rank_of_set(document, wanted)
        if found is not None:
            return found
    return scan["answer"]


def answer_ranks(tree, document, scans: list,
                 answers: dict | None = None) -> dict:
    """Each scan folder's folder name mapped to the rank it answers to now."""
    document = as_candidates(document)
    from .explore_planning import scan_folder_name

    return {(scan.get("scan") or scan_folder_name(scan)):
            scan_answer_rank(tree, document, scan, answers)
            for scan in scans}


def _pass_records(tree, *, strict: bool = False) -> list:
    """Every gate pass the route recorded, as `(scan name, pass record)`.
    A guess that merged into another Candidate's saddle still holds its own
    pass, which is how a saddle knows every Candidate it belongs to.
    `--status` reads them strictly."""
    found = []
    for path in sorted(Path(tree).glob("scans/*/pass.json")):
        record = _read_record(tree, path, strict)
        if isinstance(record, dict):
            found.append((record.get("scan") or path.parent.name, record))
    return found


def saddle_members(tree, document, saddles: list,
                   answers: dict | None = None,
                   passes: list | None = None) -> dict:
    """Each saddle's scan folder mapped to every rank whose guess is that
    saddle: the scan's own answer and every pass within the merge's energy
    and frequency."""
    document = as_candidates(document)
    if passes is None:
        passes = _pass_records(tree)
    found = {}
    for saddle in saddles:
        name = saddle.get("scan")
        ranks = set()
        own = scan_answer_rank(tree, document, saddle, answers)
        if own is not None:
            ranks.add(own)
        for pass_name, record in passes:
            if not _same_saddle(record, saddle):
                continue
            recorded = (answers.get(pass_name) if answers is not None
                        else _recorded_answer(tree, pass_name))
            if recorded is not None:
                wanted = recorded.get("set")
                rank = (_rank_of_set(document, wanted)
                        if wanted is not None else record.get("answer"))
            else:
                rank = record.get("answer")
            if rank is not None:
                ranks.add(rank)
        found[name] = ranks
    return found


def write_nested(tree, attempts: list) -> None:
    (Path(tree) / "nested.json").write_text(json.dumps(
        {"schema": NESTED_SCHEMA, "attempts": attempts}, indent=1) + "\n")


def read_nested(tree, *, strict: bool = False) -> list | None:
    """The Nested attempts this folder's route recorded, or None when it
    recorded none. `--status` reads it strictly and once per status."""
    document = _read_record(tree, Path(tree) / "nested.json", strict)
    if not isinstance(document, dict) \
            or document.get("schema") != NESTED_SCHEMA:
        return None
    return document.get("attempts") or []


def route_scan_entries(tree) -> list:
    """`plan.json`'s scans with the folder each one runs in."""
    from .explore_planning import scan_folder_name

    plan = read_plan(tree) or Plan(schema=PLAN_SCHEMA, solvent=None,
                                   ceiling=None, starts=0, pool={}, poses=[],
                                   scans=[], charged_skipped=[],
                                   charged_concerted=False, conformers=0,
                                   crest={}, nested_bound=0)
    return [{**scan, "folder": scan_folder_name(scan)} for scan in plan.scans]
