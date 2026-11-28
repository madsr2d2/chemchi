"""One step of a pot: the tier `chemchi pot plan`, `pot ts`, `pot species`
or `pot status DIR STEP` runs on a Reaction folder.

A Reaction folder is the folder `chemchi pot propose --enumerate` wrote its
`candidates.json` into. One call runs one tier and never a tier it was not
asked for; the tiers' own jobs are its state, so a call resumes what a cut
one left.

The plan chooses the solvent, builds the Start pool, makes `reference.json`
and plans the route; the TS search runs the planned work; the status prints
the folder's counts, one row per Candidate.

The work of each tier lives in the exploration's core: the plan in
`core/explore_plan.py`, the route in `core/explore_route.py` and
`core/explore_run.py`, and the summary each writes in
`core/explore_summary.py`. This module reads the flags, calls the tier and
renders its report.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ...core import bondset, chain
from ...core import explore_network as exnetwork
from ...core import explore_plan as explantier
from ...core import explore_planning as explanning
from ...core import explore_records as exrecords
from ...core import explore_route as exroute
from ...core import explore_run as exrun
from ...core import explore_session as exsession
from ...core import explore_shared as exshared
from ...core import explore_status as exstatus
from ...core.candidates import Candidates, as_candidates
from ...core.explore_drivers import SAME_DRIVERS
from ...core.explore_session import ExploreRequest
from ._shared import Answer, UsageError

# A step's `pot status --json` has its own schema, apart from the outer one every
# command carries: 2 added `candidates`, one row per Candidate; 3 reads every
# energy, the ceiling and the push peaks, in kJ/mol; 4 names the route's plan,
# scans, saddles, funnel and reactions, and pins the route row keys; 5 adds
# `notes`, the scans whose held frame fell back to the pose; 9 renames the
# plan's and the funnel's `poses` to `aligned` and adds the plan's `strained`.
STATUS_SCHEMA = 9


def _ts_text(row: dict) -> str:
    """A status row's TS: its job and every imaginary mode it holds."""
    if not row["ts"]:
        return "no TS"
    if not row.get("imaginary_modes"):
        return row["ts"]
    modes = ", ".join(f"{mode:.2f}" for mode in row["imaginary_modes"])
    return f"{row['ts']} ({modes} cm-1)"


# The stages with nothing to report: no plan yet, no scan for this
# Candidate, or its scans finished and found no saddle. Every other stage is
# a finding, and so is a row with a saddle whatever its stage.
QUIET_STAGES = ("no plan", "not planned", "no peak")


def _status_is_finding(row: dict) -> bool:
    """Whether one `read_status` row is worth printing: it has a saddle, or
    its stage is not one of the quiet ones. This reads the row the route
    already built, so the filter costs no tree read."""
    return row["saddles"] > 0 or not (row["stage"] in QUIET_STAGES
                                      or row["stage"].startswith(SAME_DRIVERS))


def _grid_status_line(grid: dict) -> str:
    """One grid's text line in a step's `pot status`."""
    if grid.get("skipped"):
        return f"grid {grid['name']}: skipped (start 0 above ceiling or no peak)"
    if grid.get("guess") is not None:
        guess = f"guess {grid['guess']}"
    elif grid.get("above_ceiling"):
        guess = "stopped early"
    else:
        guess = "no peak"
    above = " \u00b7 above the ceiling" if grid.get("above_ceiling") else ""
    attempts = (f" \u00b7 {grid['attempts']} attempts"
                if (grid.get("attempts") or 0) > 1 else "")
    return (f"grid {grid['name']}: {grid.get('computed', 0)} computed, "
            f"{grid.get('not_computed', 0)} not computed \u00b7 {guess}"
            f"{above}{attempts}")


def _status_lines(document: Candidates | dict, counts: dict,  # noqa: C901, PLR0912
                  show_all: bool = False,
                  folder=None) -> list:
    document = as_candidates(document)
    lines = [f"candidates: {len(counts['candidates'])}"]
    images: dict = {}
    if len(document.partners or []) == 1:
        from ...build import enumeration
        images = enumeration.symmetry_images(document)

    def row_line(row: dict) -> str:
        """One Candidate's text row, marked when it is a symmetry image."""
        mark = (f"  \u00b7 symmetry image of c{images[row['rank']]}"
                if row["rank"] in images else "")
        return (f"c{row['rank']}  {row['stage']}  {row['scans']} scans  "
                f"{row['guesses']} guesses  {row['saddles']} saddles  "
                f"{_ts_text(row)}{mark}")

    def append_rows() -> None:
        """The rows to print, then the count of what is hidden: a finding
        keeps its row, a quiet Candidate does not unless --all."""
        rows = counts["candidates"]
        shown = rows if show_all else [row for row in rows
                                       if _status_is_finding(row)]
        for row in shown:
            lines.append(row_line(row))
        hidden = len(rows) - len(shown)
        if hidden:
            lines.append(f"{hidden} more Candidates with nothing to report "
                         "(--all)")

    if counts.get("plan"):
        plan = counts["plan"]
        built = (f" \u00b7 {plan['aligned']} Aligned ECs "
                 f"({plan['strained']} strained)" if plan["aligned"] else "")
        lines.append(f"plan: {plan['grids']} grids{built} "
                     f"\u00b7 {plan['starts']} starts")
        pool = counts.get("pool") or {}
        if pool.get("source") in ("conf", "supplied"):
            lines.append(explanning.pool_line(pool))
        else:
            # A two-partner plan names each partner's own pool: every supplied
            # one keeps its own line.
            for name in ("A", "B"):
                entry = pool.get(name) or {}
                if entry.get("source") == "supplied":
                    lines.append(explanning.pool_line(entry, name))
        for name, record in (counts.get("crest") or {}).items():
            lines.append(exstatus.crest_line(name, record))
        lines.append(f"saddles: {len(counts.get('saddles') or [])} \u00b7 "
                     f"reactions: {counts.get('reactions', 0)}")
        for grid in counts.get("grids") or []:
            lines.append(_grid_status_line(grid))
        funnel = counts.get("funnel") or {}
        if funnel:
            lines.append(
                f"Candidates {funnel['candidates']} \u2192 coordinates "
                f"{funnel['coordinates']} \u2192 grids {funnel['grids']} "
                f"\u2192 guesses under the ceiling "
                f"{funnel['under_ceiling']} \u2192 OptTS {funnel['gate_passed']} "
                f"\u2192 IRC saddles {funnel['saddles']} "
                f"\u2192 verified {funnel['verified']}")
        if folder is not None:
            states = exstatus.route_states(folder, document,
                                           counts.get("saddles") or [])
            for scan, state in states.items():
                if state in ("later", "not connected"):
                    lines.append(f"{scan}: "
                                 + ("Later step" if state == "later"
                                    else "Not connected"))
        for note in counts.get("notes") or []:
            lines.append(f"note: {note}")
        append_rows()
        return lines
    lines.append("plan: not run: run `chemchi pot plan --solvent NAME` for "
                 "the pool, reference and plan")
    append_rows()
    return lines


def _species_lines(summary: dict) -> list[str]:
    """Compact human- and agent-readable summary of distinct verified species
    and reaction edges in one Reaction folder."""
    layer = summary["layer"]
    species = summary["species"]
    edges = summary["edges"]
    reachable = sum(1 for row in species if row["reachable"])
    charge = "?" if layer["charge"] is None else str(layer["charge"])
    mult = "?" if layer["mult"] is None else str(layer["mult"])
    solvent = layer["solvent"] or "gas"
    lines = [
        f"species: {len(species)} ({reachable} reachable) \u00b7 "
        f"edges: {len(edges)} \u00b7 {layer['formula'] or '?'} "
        f"(charge {charge}, mult {mult}) \u00b7 {layer['method']} / {solvent}"
    ]
    for row in species:
        if row["is_start"]:
            tag = "start"
        elif row["reachable"] and row["min_height_kj"] is not None:
            tag = f"{row['min_height_kj']:+.1f} kJ/mol"
        elif row["reachable"]:
            tag = "reachable"
        else:
            tag = "unreached"
        frags = " + ".join(frag["formula"] for frag in row["fragments"]) or row["formula"]
        parts = [f"{tag:<13s}", row["id"], frags]
        if row["smiles"]:
            parts.append(row["smiles"])
        if row["energy_eh"] is not None:
            parts.append(f"E={row['energy_eh']:.6f} Eh")
        if not row["reachable"] and row["min_barrier_kj"] is not None:
            parts.append(f"barrier {row['min_barrier_kj']:+.1f} kJ/mol")
        if row["geometry"]:
            parts.append(row["geometry"])
        lines.append("  ".join(parts))
        lines.extend(quality_lines(row.get("quality")))
    return lines


def quality_lines(flags: object) -> list[str]:
    """One `! code (scan): message` line per quality flag of a TS on a
    species' route, so a verdict resting on a short or unconverged IRC, or a
    relaxed OptTS, is read beside the species it reaches."""
    if not isinstance(flags, list):
        return []
    return [f"    ! {flag['code']} ({flag.get('scan') or '?'}): {flag['message']}"
            for flag in flags if isinstance(flag, dict)]


def _ceiling_kj(document: Candidates | dict):
    """The folder's stored ceiling in kJ/mol, rounded to 0.1, or None."""
    document = as_candidates(document)
    value = document.ceiling
    return None if value is None else round(value, 1)


@dataclass(frozen=True)
class ExploreAnswer(Answer):
    """A step action's answer: one tier's report, as a document and as lines; the
    status prints capped, every other tier whole."""
    uncapped: bool = True


def _species_answer(folder: Path, document: Candidates) -> ExploreAnswer:
    """Read-only `pot species` answer for one Reaction folder."""
    removed = exstatus.removed_chain_folder(folder)
    if removed is not None:
        raise UsageError(
            f"pot species: {removed} was made by the removed route "
            "(the Aligned EC, push, Target complex and NEB-TS chain), "
            "which chemchi no longer reads: start a new exploration "
            "folder with `pot plan --solvent`, then `pot ts`")
    try:
        summary = exnetwork.species_summary_for(folder, document, strict=True)
    except exshared.StatusRecordError as exc:
        raise UsageError(str(exc)) from None
    return ExploreAnswer(document={"folder": str(folder),
                                   "tier": "species", **summary},
                         lines=_species_lines(summary), uncapped=False)


def _status_answer(folder: Path, document: Candidates,
                   show_all: bool) -> ExploreAnswer:
    """Read-only step `pot status` answer for one Reaction folder."""
    removed = exstatus.removed_chain_folder(folder)
    if removed is not None:
        raise UsageError(
            f"pot status: {removed} was made by the removed route "
            "(the Aligned EC, push, Target complex and NEB-TS chain), "
            "which chemchi no longer reads: start a new exploration "
            "folder with `pot plan --solvent`, then `pot ts`")
    try:
        counts = exstatus.read_status(folder, document, strict=True)
    except exshared.StatusRecordError as exc:
        raise UsageError(str(exc)) from None
    lines = _status_lines(document, counts, show_all, folder)
    return ExploreAnswer(document={"schema": STATUS_SCHEMA,
                                   "folder": str(folder), "tier": "status",
                                   "ceiling": _ceiling_kj(document), **counts},
                         lines=lines, uncapped=False)


def run_step(flags: ExploreRequest) -> ExploreAnswer:
    """Run the tier the request asks for: the plan, the TS search, or a
    report of where the folder stands."""
    chain.reset_children()
    try:
        document = exsession.read_document(flags)
        try:
            explanning.refuse_unknown_sets(flags.folder)
        except bondset.SetFileError as exc:
            raise UsageError(str(exc)) from None
        path = Path(flags.folder) / "candidates.json"
        if flags.crest_floor is not None and flags.crest_floor < 1:
            raise UsageError("--crest-floor takes at least 1")
        tier = ("plan" if flags.plan else "ts" if flags.ts
                else "species" if flags.species else "status")
        problem = exrecords.unsupported_tree(
            flags.folder, plan_older_ok=not (flags.status or flags.species))
        if problem is not None:
            raise UsageError(f"pot {tier}: {problem}: {exrecords.FRESH_FOLDER}")
        owner = exroute.folder_owner(path.parent)
        if not (flags.status or flags.species) and owner is not None:
            who = "a pot plan" if owner == "plan" else "another pot ts"
            raise UsageError(f"pot {tier}: {who} is running on {path.parent}; "
                             "wait for it, or stop it, before running a tier "
                             "that writes")
        if flags.starts is not None:
            exsession.record_starts(flags, document, path)
        if flags.plan:
            lines, extra = explantier.run_plan(flags, document, path)
            return ExploreAnswer(document={"folder": str(Path(flags.folder)), "tier": "plan",
                                           "candidates": len(document.candidates),
                                           "ceiling": _ceiling_kj(document), **extra},
                                 lines=lines)
        if flags.species:
            return _species_answer(Path(flags.folder), document)
        if flags.status:
            return _status_answer(Path(flags.folder), document, flags.all_rows)
        lines, extra = exrun.run_ts(flags, document, path)
        return ExploreAnswer(document={"folder": str(Path(flags.folder)),
                                       "tier": "ts",
                                       "candidates": len(document.candidates),
                                       "ceiling": _ceiling_kj(document), **extra},
                             lines=lines)
    except exshared.ExploreError as exc:
        raise UsageError(str(exc)) from None
