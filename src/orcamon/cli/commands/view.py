"""`orcamon view`: what the person's orcamon TUI shows. Everything about this
command lives here."""
from __future__ import annotations

import argparse

import time
from dataclasses import dataclass

from ...core import remote, selection, steer
from ...core.geometry import measurement_text
from ...core.units import format_age
from ..constants import EXIT_USAGE
from ._shared import Answer, Command, Result, no_tui, output

NAME = "view"
HELP = "what the person's orcamon TUI shows: job, geometry, picked atoms"
EXAMPLE = "orcamon view --json"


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


def read_view(request: ViewRequest) -> ViewAnswer:  # noqa: C901, PLR0912, PLR0915
    """What the person's orcamon TUI shows: the job, the geometry and the
    number of atoms in it, the atoms they picked with their elements and the
    measurement between them, and the ready `orcamon measure` and `orcamon
    geom` commands for exactly that geometry."""
    doc = request.document
    if doc is None:
        return ViewAnswer(code=EXIT_USAGE, error=no_tui())
    age = max(0.0, request.now - doc.get("updated_unix_s", request.now))
    json_doc = {**doc, "age_s": round(age, 1)}
    where = doc["root"]
    mirror = remote.Mirror.containing(doc["root"])
    if mirror is not None:
        where = f"{mirror.spec} (mirrored at {doc['root']})"
    lines = [f"TUI pid {doc['pid']} on {doc['host']}, watching {where}, "
             f"last change {format_age(age)} ago"]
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
    # GS6: the person's group and the ready `orcamon select` command for it
    # (D11, D12). An older document has neither key and prints as before.
    group = doc.get("group")
    if group:
        lines.append(f"{'group':<11}{len(group)} atom{'s' if len(group) != 1 else ''} "
                     f"{selection.orca_ranges(group)}")
    # DE5: the pick's problem, a draft the TUI is previewing, and the edit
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
    # PF6/D8: the pending QM-region change `G` made and the ready `orcamon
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
    # A provisional geometry (ADR 0008) has no command: the document's `as_*`
    # values are all None for it, and the geometry line already says why.
    if doc.get("as_xyz"):
        lines.append(f"{'as XYZ':<11}{doc['as_xyz']}")
    return ViewAnswer(document=json_doc, lines=lines)


def handler(args: argparse.Namespace) -> Result:
    """What the person's orcamon TUI shows."""
    return _render(read_view(_read(args)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler)
