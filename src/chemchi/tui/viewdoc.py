"""The view document the TUI publishes, built from plain values.

`chemchi view` reads what the TUI shows -- which job, which geometry, which
atoms the person picked -- from a file the TUI writes. The application reads
the values off the chart and the geometry session; this module builds the
document from them and says whether a rewrite would change anything. It
imports no Textual.
"""
from __future__ import annotations

import shlex
from collections.abc import Callable
from dataclasses import dataclass, field

from ..core import selection, steer
from ..core.geometry import measure
from ..core.report import describe_point

STAMP = "updated_unix_s"


@dataclass(frozen=True)
class ViewValues:
    """What the document is built from, read off the screen's state.

    `job_label` and `job_file` are None when no job is shown; `atoms` and
    `shown` are the geometry the pane draws and the point it is (None when the
    job's own input geometry is drawn), `following` whether the chart follows
    the newest point, and `energy`, `de` and `de_from` the border's energy
    values. `pair` is the pair view's state or None. `actions` are the pending
    edits' actions, oldest first. `mode` is the shown mode as `{index, cm1}`.
    `pick_problem` answers what a value edit of some atoms and picks would
    refuse with."""

    pid: int
    host: str
    root: str
    focus: dict | None
    job_label: str | None = None
    job_file: str | None = None
    atoms: list = field(default_factory=list)
    shown: object = None
    following: bool = True
    energy: float | None = None
    de: float | None = None
    de_from: str | None = None
    picks: tuple = ()
    group: frozenset = frozenset()
    pair: object = None
    actions: tuple = ()
    qm_change: tuple | None = None
    mode: dict | None = None
    pick_problem: Callable | None = None
    scanning: bool = False


def _skeleton(values: ViewValues) -> dict:
    """The document with every key and nothing shown."""
    return {
        "schema": steer.STEER_SCHEMA,
        "pid": values.pid,
        "host": values.host,
        "root": values.root,
        "scanning": values.scanning,
        "job": None,
        "geometry": None,
        "mode": None,
        "selection": [],
        "measurement": None,
        "group": [],
        "as_xyz": None,
        "as_select": None,
        "atoms_shown": None,
        "selection_atoms": [],
        "as_measure": None,
        "as_edit": None,
        "as_build": None,
        "selection_note": None,
        "draft": None,
        "qm_change": None,
        "as_derive": None,
        # The pair view's second job and every pick with its own job;
        # both are empty or None for a single job.
        "beside": None,
        "picks": [],
        "focus": values.focus,
    }


def _measurement(atoms: list, picks) -> dict | None:
    """The measurement two to four picks make on `atoms`, or None."""
    try:
        kind, value = measure(atoms, picks)
    except ValueError:
        return None
    return {
        "kind": kind,
        "value": round(value, 4),
        "unit": "angstrom" if kind == "distance" else "degree",
    }


def _element(atoms: list, index: int) -> str | None:
    return atoms[index][0] if 0 <= index < len(atoms) else None


def _pair_part(doc: dict, values: ViewValues) -> None:
    """The pair view: `selection`, `selection_atoms` and `measurement` are the
    first job's picks in its own numbering, `picks` gives every pick with the
    job it belongs to, and every command stays None because the view is
    read-only."""
    pair = values.pair
    first_count = pair.first_count
    doc["atoms_shown"] = first_count
    a_picks = [i for i in values.picks if i < first_count]
    doc["selection"] = a_picks
    doc["selection_atoms"] = [
        {"atom": i, "element": pair.atoms[i][0]} for i in a_picks]
    if 2 <= len(a_picks) <= 4:
        kind, value = measure(pair.atoms[:first_count], a_picks)
        doc["measurement"] = {
            "kind": kind, "value": round(value, 4),
            "unit": "angstrom" if kind == "distance" else "degree",
        }
    doc["picks"] = [
        {"job": pair.owners[index][0], "atom": pair.owners[index][1],
         "element": pair.atoms[index][0]}
        for index in values.picks]
    doc["beside"] = {
        "label": pair.labels[1], "file": pair.files[1],
        "atoms_shown": len(pair.atoms) - first_count,
    }
    # Every as_* value is null: the pair view is read-only.
    doc["as_xyz"] = None


def _commands(doc: dict, values: ViewValues, file: str, args: list) -> None:
    """The commands that stand for the picks: measure, edit, build, select."""
    picks, atoms = list(values.picks), values.atoms
    in_range = all(0 <= i < len(atoms) for i in picks)
    if 2 <= len(picks) <= 4 and in_range:
        doc["as_measure"] = shlex.join(
            ["chemchi", "measure", file, *(str(i) for i in picks), *args])
        flag = {2: "--set-distance", 3: "--set-angle", 4: "--set-dihedral"}[len(picks)]
        doc["as_edit"] = shlex.join(
            ["chemchi", "edit", file, flag, *(str(i) for i in picks), "VALUE",
             *args, "--draft", "DIR"])
        doc["selection_note"] = (values.pick_problem(atoms, tuple(picks))
                                 if values.pick_problem is not None else None)
    if 1 <= len(picks) <= 2 and in_range:
        # The person's picks are the build's --at; the agent copies this
        # line and fills in FRAGMENT and DIR.
        doc["as_build"] = shlex.join(
            ["chemchi", "build", file, "--at", *(str(i) for i in picks),
             "--fragment", "FRAGMENT", *args, "--draft", "DIR"])
    chosen = values.group or frozenset(picks)
    if chosen:
        doc["as_select"] = shlex.join(
            ["chemchi", "select", file, "--atoms", selection.cli_ranges(chosen), *args])


def _single_part(doc: dict, values: ViewValues, file: str, args: list) -> None:
    """One job's own view: its atoms, picks, measurement, mode, QM change and
    the commands that stand for them."""
    atoms = values.atoms
    picks = list(values.picks)
    doc["atoms_shown"] = len(atoms)
    doc["selection_atoms"] = [{"atom": i, "element": _element(atoms, i)} for i in picks]
    _commands(doc, values, file, args)
    if values.mode is not None:
        doc["mode"] = values.mode
    doc["selection"] = picks
    doc["group"] = sorted(values.group)
    if 2 <= len(picks) <= 4:
        doc["measurement"] = _measurement(atoms, picks)
    if values.qm_change is not None:
        before, after = values.qm_change
        doc["qm_change"] = {"before": sorted(before), "after": sorted(after)}
        doc["as_derive"] = shlex.join(
            ["chemchi", "derive", file, "--qm-atoms", selection.cli_ranges(after),
             *args, "--draft", "DIR"])
    # Every pick with its own job, as the pair view gives it: for one job the
    # job is this one and the number is ORCA's.
    doc["picks"] = [
        {"job": values.job_label, "atom": i, "element": _element(atoms, i)}
        for i in picks]


def build(values: ViewValues) -> dict:
    """The view document for `values`. The pair view draws neither job's
    pending edits nor a QM split, so it does not publish them either: they
    stay the session's, for the single view it leaves to."""
    doc = _skeleton(values)
    pair = values.pair
    if values.actions and pair is None:
        # Every pending edit, oldest first; `action` stays the newest so a
        # reader of an older document still works.
        doc["draft"] = {"action": values.actions[-1], "actions": list(values.actions)}
    if values.job_label is None:
        return doc
    file = values.job_file
    args = steer.geometry_address(values.shown, values.following)
    doc["job"] = {"label": values.job_label, "file": file}
    where = describe_point(values.shown) or "latest"
    provisional = getattr(values.shown, "provisional", False)
    if provisional:
        # What is drawn is not a result, and the agent reading this
        # is told so in the same words the pane uses.
        where += " · provisional (not a result)"
    doc["geometry"] = {
        "shown": where,
        "following": values.following,
        "args": args,
        "energy_eh": values.energy,
        "dE_kj_mol": None if values.de is None else round(values.de, 4),
        "dE_from": values.de_from if values.de is not None else None,
    }
    doc["as_xyz"] = shlex.join(["chemchi", "geom", file, *args])
    if pair is not None:
        _pair_part(doc, values)
    else:
        _single_part(doc, values, file, args)
        if provisional:
            # No command may stand for a provisional geometry: `--point` is
            # refused for it, and a command without an address would answer
            # for the job's input geometry -- another structure than the one
            # drawn. The agent is told what is shown, and nothing addresses it
            # until the run ends.
            for key in doc:
                if key.startswith("as_"):
                    doc[key] = None
    return doc


def without_stamp(doc: dict) -> dict:
    """The document with its timestamp left out."""
    return {key: value for key, value in doc.items() if key != STAMP}


def unchanged(doc: dict, published: dict | None) -> bool:
    """Whether `doc` says what the last published document said: a tick that
    changed nothing must not rewrite the file, or the newest live TUI would be
    the one whose timestamp merely moved. The timestamp is not compared."""
    return published is not None and without_stamp(doc) == without_stamp(published)
