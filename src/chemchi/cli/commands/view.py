"""`chemchi view`: what the person's chemchi TUI shows. Everything about this
command lives here."""
from __future__ import annotations

import argparse
import time
from dataclasses import dataclass
from pathlib import Path

from ...core import remote, selection, steer
from ...core.geometry import measurement_text
from ...core.units import format_age
from ..constants import EXIT_USAGE
from ._shared import Answer, Command, Result, no_tui, output

NAME = "view"
HELP = "what the person's chemchi TUI shows: job, geometry, picked atoms"
EXAMPLE = "chemchi view --json"


def add_arguments(p: argparse.ArgumentParser) -> None:
    output(p)


@dataclass(frozen=True)
class ViewRequest:
    """`view`: the document the person's TUI keeps of what it shows (None
    when none runs) and the time it is read at."""
    document: dict | None
    now: float


class ViewAnswer(Answer):
    """`view`'s answer: what the TUI shows, as a document and as lines."""


def _read(args) -> ViewRequest:
    return ViewRequest(document=steer.current_view(), now=time.time())


def _render(answer: ViewAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code,
                  error=answer.error)


def _partner_letter(file: str | None) -> str | None:
    """The partner letter a job file sits under, when it is in a reaction
    folder's `partners/A` or `partners/B`."""
    if not file:
        return None
    folder = Path(file).parent
    if folder.name in ("A", "B") and folder.parent.name == "partners":
        return folder.name.lower()
    return None


def _as_region(doc: dict) -> str | None:
    """The person's current selection as `--atoms` region tokens, when every
    picked atom belongs to a reaction folder's partner; None otherwise. The
    pair view's picks name their own job, so each maps to its own partner."""
    if doc.get("beside"):
        files = {item.get("label"): item.get("file")
                 for item in (doc.get("job"), doc.get("beside")) if item}
        tokens = []
        for pick in doc.get("picks") or []:
            letter = _partner_letter(files.get(pick.get("job")))
            if letter is None:
                return None
            tokens.append(f"{letter}{pick['atom']}")
    else:
        letter = _partner_letter((doc.get("job") or {}).get("file"))
        if letter is None:
            return None
        tokens = [f"{letter}{index}" for index in doc.get("selection") or []]
    return "--atoms " + " ".join(tokens) if tokens else None


def read_view(request: ViewRequest) -> ViewAnswer:  # noqa: C901, PLR0912, PLR0915
    """What the person's chemchi TUI shows: the job, the geometry and the
    number of atoms in it, the atoms they picked with their elements and the
    measurement between them, and the ready `chemchi measure` and `chemchi
    geom` commands for exactly that geometry."""
    doc = request.document
    if doc is None:
        return ViewAnswer(code=EXIT_USAGE, error=no_tui())
    age = max(0.0, request.now - doc.get("updated_unix_s", request.now))
    as_region = _as_region(doc)
    json_doc = {**doc, "age_s": round(age, 1), "as_region": as_region}
    where = doc["root"]
    mirror = remote.Mirror.containing(doc["root"])
    if mirror is not None:
        where = f"{mirror.spec} (mirrored at {doc['root']})"
    scanning = bool(doc.get("scanning"))
    lines = [f"TUI pid {doc['pid']} on {doc['host']}, watching {where}, "
             f"last change {format_age(age)} ago"
             + (" (scanning)" if scanning else "")]
    job = doc.get("job")
    if job is None:
        lines.append("job        none")
        return ViewAnswer(document=json_doc, lines=lines)
    lines.append(f"{'job':<11}{job['label']}")
    lines.append(f"{'file':<11}{job['file']}")
    #: the pair view names both jobs, and its picks carry each atom's
    # own job, because the two molecules have separate numberings.
    beside = doc.get("beside")
    if beside:
        lines.append(f"{'pair':<11}{job['label']} | {beside.get('label', '?')}")
    geometry = doc.get("geometry") or {}
    shown = geometry.get("shown", "latest")
    following = geometry.get("following")
    lines.append(f"{'geometry':<11}{shown} "
                 f"({'following the job' if following else 'scrubbed'})")
    if doc.get("atoms_shown"):
        lines.append(f"{'atoms':<11}{doc['atoms_shown']} in this geometry")
    mode = doc.get("mode")
    if mode is not None:
        lines.append(f"{'mode':<11}{mode['index']} ({mode['cm1']:.1f} cm-1)")
    picks = doc.get("selection") or []
    measurement = doc.get("measurement")
    if beside:
        picked = " · ".join(
            f"{one.get('job', '?')}:{one.get('atom', '?')} ({one.get('element') or '?'})"
            for one in doc.get("picks") or [])
        picked = picked or "none"
    elif measurement is not None:
        picked = measurement_text(measurement["kind"], picks, measurement["value"])
    elif picks:
        picked = " ".join(str(i) for i in picks)
    else:
        picked = "none"
    lines.append(f"{'selection':<11}{picked}")
    if doc.get("selection_atoms"):
        lines.append(f"{'elements':<11}"
                     + "-".join(a.get("element") or "?" for a in doc["selection_atoms"]))
    # The person's group and the ready `chemchi select` command for it.
    # An older document has neither key and prints as before.
    group = doc.get("group")
    if group:
        lines.append(f"{'group':<11}{len(group)} atom{'s' if len(group) != 1 else ''} "
                     f"{selection.orca_ranges(group)}")
    # The pick's problem, a draft the TUI is previewing, and the edit
    # command for it. An older document has none of the keys and prints
    # exactly as before.
    if doc.get("selection_note"):
        lines.append(f"{'note':<11}{doc['selection_note']}")
    draft = doc.get("draft")
    if draft is not None:
        #: the document lists every pending edit, oldest first, in
        # `actions`; one edit prints as it always has, and an older TUI's
        # document carries only `action`.
        actions = draft.get("actions")
        pending = (f"{len(actions)} edits: " + " · ".join(actions)
                   if actions and len(actions) > 1 else draft["action"])
        lines.append(f"{'draft':<11}{pending}, in the TUI, not written")
    # The pending QM-region change `G` made and the ready `chemchi
    # derive` command that writes it. An older document has neither key and
    # prints exactly as before.
    qm_change = doc.get("qm_change")
    if qm_change:
        before, after = qm_change.get("before") or [], qm_change.get("after") or []
        lines.append(f"{'QM region':<11}{len(before)} -> {len(after)} atoms "
                     f"{selection.orca_ranges(after)}, in the TUI, not written")
    if doc.get("as_edit"):
        lines.append(f"{'as edit':<11}{doc['as_edit']}")
    if doc.get("as_build"):
        lines.append(f"{'as build':<11}{doc['as_build']}")
    if doc.get("as_derive"):
        lines.append(f"{'as derive':<11}{doc['as_derive']}")
    if doc.get("as_select"):
        lines.append(f"{'as select':<11}{doc['as_select']}")
    if doc.get("as_measure"):
        lines.append(f"{'as measure':<11}{doc['as_measure']}")
    lines.append("as region: " + (as_region or "none"))
    # A provisional geometry has no command: the document's `as_*`
    # values are all None for it, and the geometry line already says why.
    if doc.get("as_xyz"):
        lines.append(f"{'as XYZ':<11}{doc['as_xyz']}")
    return ViewAnswer(document=json_doc, lines=lines)


def handler(args: argparse.Namespace) -> Result:
    """What the person's chemchi TUI shows."""
    return _render(read_view(_read(args)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler)
