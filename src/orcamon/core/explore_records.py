"""The exploration's record files: one reader and one writer for
each document under a Reaction folder, and the queries over them.
"""
from __future__ import annotations

import json
from pathlib import Path

from .units import EH_TO_KJ_PER_MOL

from .explore_shared import NESTED_SCHEMA, PLAN_SCHEMA, REFERENCE_LEVEL, REFERENCE_SCHEMA, REQUEST_SCHEMA, ROUTE_ENERGY, ROUTE_FREQUENCY, StatusRecordError
from .explore_planning import scan_folder_name, source_poses

def pool_provenance(directory) -> dict:
    """A supplied pool's record: the finished search it was copied from, the
    identity that search carried and the note it is not the plan's own search.
    `{}` when the folder holds no readable record."""
    try:
        record = json.loads((Path(directory) / "provenance.json").read_text())
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}

def pool_record(tree, source: str, poses=None) -> dict:
    """A plan's pool as display reads it from the source now: its source, the
    members kept and the lowest energy. `poses`, when the caller already read
    them, is the pool read once. A supplied pool also names the search
    it was copied from, that search's runtype and whether an identity could be
    read from it."""
    if poses is None:
        poses = source_poses(tree, source)
    lowest = min((pose.energy_eh for pose in poses), default=None)
    record = {"source": source, "members": len(poses), "lowest_eh": lowest}
    if source == "supplied":
        provenance = pool_provenance(Path(tree) / "pool")
        record["from"] = provenance.get("source")
        record["runtype"] = provenance.get("runtype")
        record["verified"] = provenance.get("identity") == "read"
    return record

def plan_path(tree):
    return Path(tree) / "plan.json"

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

def read_plan(tree, *, strict: bool = False) -> dict | None:
    """The folder's `plan.json`, or None when it holds none or it does not
    read as this schema. `--status` reads it strictly."""
    document = _read_record(tree, plan_path(tree), strict)
    if not isinstance(document, dict) or document.get("schema") != PLAN_SCHEMA:
        return None
    return document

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

def write_plan(tree, plan: dict) -> None:
    plan_path(tree).write_text(json.dumps(plan, indent=1) + "\n")

def request_path(dock) -> Path:
    return Path(dock) / "request.json"

def read_request(dock) -> dict | None:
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
    return document

def write_request(dock, conformers: int, poses: int,
                  charged_concerted: bool) -> None:
    """Record what a plan asked the docking for before starting any job, so a
    plan that dies or is stopped resumes as it was asked."""
    path = request_path(dock)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "schema": REQUEST_SCHEMA, "conformers": int(conformers),
        "poses": int(poses), "charged_concerted": bool(charged_concerted),
    }, indent=1) + "\n")

def write_one_request(folder, charged_concerted: bool) -> None:
    """Record a one-molecule plan's `--charged-concerted` in the Reaction
    folder's `request.json` before its first job, as a pair's docking request
    does, so a plan stopped before `plan.json` resumes as it was asked.
    `read_request(folder)` reads it back."""
    path = request_path(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "schema": REQUEST_SCHEMA, "charged_concerted": bool(charged_concerted),
    }, indent=1) + "\n")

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

def _rank_of_set(document: dict, wanted) -> int | None:
    if wanted is None:
        return None
    for candidate in document["candidates"]:
        if candidate.get("changes") == wanted:
            return candidate["rank"]
    return None

def scan_answer_rank(tree, document: dict, scan: dict,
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

def answer_ranks(tree, document: dict, scans: list,
                 answers: dict | None = None) -> dict:
    """Each scan folder's folder name mapped to the rank it answers to now."""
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

def saddle_members(tree, document: dict, saddles: list,
                   answers: dict | None = None,
                   passes: list | None = None) -> dict:
    """Each saddle's scan folder mapped to every rank whose guess is that
    saddle: the scan's own answer and every pass within the merge's energy
    and frequency."""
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

def reference_path(tree):
    return Path(tree) / "reference.json"

def read_reference(tree, *, strict: bool = False) -> dict | None:
    """The folder's `reference.json`, or None when it holds none or cannot
    be read. `--status` and a re-render only read it; `--status`
    reads it strictly."""
    data = _read_record(tree, reference_path(tree), strict)
    if not isinstance(data, dict) or data.get("schema") != REFERENCE_SCHEMA \
            or not isinstance(data.get("energy_eh"), (int, float)) \
            or not isinstance(data.get("partners"), list):
        return None
    return data

def write_reference(tree, document: dict, partners: list) -> dict:
    """Write `reference.json`: each partner's source and energy, the level
    and solvent, and the sum the TS heights are measured from. It is written
    once, and a later call reads it."""
    data = {
        "schema": REFERENCE_SCHEMA,
        "level": REFERENCE_LEVEL,
        "solvent": document.get("solvent"),
        "partners": partners,
        "energy_eh": sum(float(partner["energy_eh"]) for partner in partners),
    }
    reference_path(tree).write_text(json.dumps(data, indent=1) + "\n")
    return data


def route_scan_entries(tree) -> list:
    """`plan.json`'s scans with the folder each one runs in."""
    plan = read_plan(tree) or {"scans": []}
    return [{**scan, "folder": scan_folder_name(scan)} for scan in plan["scans"]]
