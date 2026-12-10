"""One step of a pot: the tier `chemchi pot ts` (or `pot ts --plan-only`),
`pot species` or `pot status DIR STEP` runs on a Reaction folder.

A Reaction folder is the folder `chemchi pot propose` wrote its `step.json`
into. One call runs one tier and never a tier it was not
asked for; the tiers' own jobs are its state, so a call resumes what a cut
one left.

The plan chooses the solvent, builds the Start pool, makes the step's reference
and plans the route; the TS search runs the planned work; the status prints
the folder's counts, one row per Candidate.

The work of each tier lives in the exploration's core: the plan in
`core/pot_plan.py`, the route in `core/pot_step_route.py`, the folder's
lock and the request in `core/pot_runtime.py`, and the folder's checks,
status, species and the summary each writes in `core/pot_folder.py`. This
module reads the flags, calls the tier under the folder's lock and renders its
report.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from ...core import chain
from ...core import pot_plan as explantier
from ...core import pot_prune as exprune
from ...core import pot_step_route as exroute
from ...core import pot_runtime as exruntime
from ...core import pot_shared as exshared
from ...core.pot_shared import STEP_FILE
from ...core.candidates import Candidates, as_candidates
from ...core.pot_drivers import SAME_DRIVERS
from ...core.pot_folder import ReactionFolder, StatusReport, check_ready
from ...core.pot_runtime import PotStepRequest
from ._shared import Answer, UsageError

# A step's `pot status --json` has its own schema, apart from the outer one every
# command carries: 2 added `candidates`, one row per Candidate; 3 reads every
# energy, the ceiling and the push peaks, in kJ/mol; 4 names the route's plan,
# scans, saddles, funnel and reactions, and pins the route row keys; 5 added
# `notes`; 6 added `ranked`; 7 dropped the screen counts; 8 added `grids` and
# the grid funnel; 9 renamed the plan's and the funnel's `poses` to `aligned`
# and added the plan's `strained`; 10 renamed a Candidate row's `scans` to
# `grids`, dropped the top-level and funnel's `scans`, numbered `ranked` and
# `unranked` from 0 with quality `flags`, added `merged`, named `pool` by
# partner label with its `source` (`supplied`, `crest`, `etkdg`, or `rigid`),
# and added `prune` (`ready`, `pruned`, or null while work is left).
STATUS_SCHEMA = 10


def _ts_text(row: dict) -> str:
    """A status row's TS: its job and every imaginary mode it holds."""
    if not row["ts"]:
        return "barrierless" if row.get("stage") == "barrierless" else "no TS"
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
    if grid.get("failed"):
        guess = "failed"
    elif grid.get("guess") is not None:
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


def _grid_bucket(grid: dict, saddle_scans: set, merged_scans: set) -> str:
    """Classify one grid fact into its summary bucket."""
    name = grid.get("name")
    if grid.get("skipped"):
        return "skipped"
    if grid.get("failed"):
        return "failed"
    if name in saddle_scans:
        return "saddles"
    if name in merged_scans:
        return "merged"
    if grid.get("above_ceiling"):
        return "above ceiling"
    if grid.get("guess") is not None:
        return "no saddle" if (grid.get("attempts") or 0) > 0 else "waiting"
    if grid.get("computed", 0) == 0 and grid.get("not_computed", 0) == 0:
        return "waiting"
    return "no peak"


def _grid_summary_line(grids: list, counts: dict) -> str:
    """One-line summary of a step's grids for default `pot status` output."""
    saddle_scans = {s["scan"] for s in counts.get("saddles") or [] if s.get("scan")}
    merged_scans = {m["scan"] for m in counts.get("merged") or [] if m.get("scan")}
    buckets = Counter(_grid_bucket(g, saddle_scans, merged_scans) for g in grids)
    order = ("saddles", "merged", "no saddle", "no peak", "above ceiling",
             "failed", "skipped", "waiting")
    parts = [
        f"{buckets[key]} {'saddle' if key == 'saddles' and buckets[key] == 1 else key}"
        for key in order if buckets.get(key)
    ]
    detail = f" ({', '.join(parts)})" if parts else ""
    return f"grids: {len(grids)}{detail} \u2014 pass --grids for per-grid detail"


def _grid_lines(counts: dict, detail: bool) -> list[str]:
    """Grid lines for `pot status`: per-grid detail or a 1-line summary."""
    grids = counts.get("grids") or []
    if not grids:
        return []
    return ([_grid_status_line(grid) for grid in grids] if detail
            else [_grid_summary_line(grids, counts)])


def size_text(count: int) -> str:
    """A byte count as a person reads it: `512 B`, `12.3 kB`, `1.7 GB`."""
    value = float(count)
    for unit in ("B", "kB", "MB"):
        if value < 1000:
            return f"{count} B" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1000
    return f"{value:.1f} GB"


def _prune_line(folder: str, prune: dict | None) -> list:
    """The status line a finished step's prune takes: the command and what
    it frees, or that a pruned step is final."""
    if not prune:
        return []
    if prune["state"] == "pruned":
        return ["pruned: final; a wider search is a new step folder"]
    return [f"prune: `chemchi pot prune {folder}` keeps {prune['saddles']} "
            f"saddles as ts-NN and frees {size_text(prune['frees_bytes'])}"]


def _status_lines(document: Candidates | dict, report: StatusReport,
                  show_all: bool = False, folder: str = "STEP",
                  show_grids: bool = False) -> list:
    document = as_candidates(document)
    counts = report.counts
    lines = [f"candidates: {len(counts['candidates'])}"]
    images: dict = {}
    if len(document.partners or []) == 1:
        from ...build import enumeration
        images = enumeration.symmetry_images(document)

    def row_line(row: dict) -> str:
        """One Candidate's text row, marked when it is a symmetry image."""
        mark = (f"  \u00b7 symmetry image of c{images[row['rank']]}"
                if row["rank"] in images else "")
        return (f"c{row['rank']}  {row['stage']}  {row['grids']} grids  "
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
        lines += report.pool_lines()
        lines += report.crest_lines()
        lines.append(_saddles_line(counts))
        lines += _grid_lines(counts, show_grids or show_all)
        funnel = counts.get("funnel") or {}
        if funnel:
            lines.append(
                f"Candidates {funnel['candidates']} \u2192 coordinates "
                f"{funnel['coordinates']} \u2192 grids {funnel['grids']} "
                f"\u2192 guesses under the ceiling "
                f"{funnel['under_ceiling']} \u2192 OptTS {funnel['gate_passed']} "
                f"\u2192 IRC saddles {funnel['saddles']} "
                f"\u2192 verified {funnel['verified']}")
        lines += report.saddle_lines()
        lines += _prune_line(folder, counts.get("prune"))
        append_rows()
        return lines
    lines.append("plan: not run: run `chemchi pot ts --plan-only --solvent "
                 "NAME` for the pool, reference and plan")
    if counts.get("saddles"):
        lines.append(_saddles_line(counts))
    append_rows()
    return lines


def _saddles_line(counts: dict) -> str:
    """`saddles: N · reactions: M`, with M's planned/discovered split."""
    reactions = counts.get("reactions", 0)
    planned = counts.get("planned_reactions")
    discovered = counts.get("discovered_reactions")
    breakdown = (
        f" ({planned} planned, {discovered} discovered)"
        if reactions and planned is not None and discovered is not None
        else "")
    return (f"saddles: {len(counts.get('saddles') or [])} \u00b7 "
            f"reactions: {reactions}{breakdown}")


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
    """One `! code (label): message` line per quality flag of a TS on a
    species' route, using `ts-NN` after pruning and the scan name otherwise."""
    if not isinstance(flags, list):
        return []
    return [f"    ! {flag['code']} "
            f"({flag.get('ts') or flag.get('scan') or '?'}): {flag['message']}"
            for flag in flags if isinstance(flag, dict)]


def _ceiling_kj(document: Candidates | dict):
    """The folder's stored ceiling in kJ/mol, rounded to 0.1, or None."""
    document = as_candidates(document)
    value = document.ceiling
    return None if value is None else round(value, 1)


@dataclass(frozen=True)
class PotStepAnswer(Answer):
    """A step action's answer: one tier's report, as a document and as lines; the
    status prints capped, every other tier whole."""
    uncapped: bool = True


def _species_answer(folder: Path, document: Candidates) -> PotStepAnswer:
    """Read-only `pot species` answer for one Reaction folder."""
    try:
        summary = ReactionFolder.open(folder, document, strict=True).species()
    except exshared.StatusRecordError as exc:
        raise UsageError(str(exc)) from None
    return PotStepAnswer(document={"folder": str(folder),
                                   "tier": "species", **summary},
                         lines=_species_lines(summary), uncapped=False)


def _status_answer(folder: Path, document: Candidates,
                   show_all: bool, show_grids: bool = False) -> PotStepAnswer:
    """Read-only step `pot status` answer for one Reaction folder."""
    try:
        report = ReactionFolder.open(folder, document, strict=True).status()
    except exshared.StatusRecordError as exc:
        raise UsageError(str(exc)) from None
    return PotStepAnswer(document={"schema": STATUS_SCHEMA,
                                   "folder": str(folder), "tier": "status",
                                   "ceiling": _ceiling_kj(document),
                                   **report.counts},
                         lines=_status_lines(document, report, show_all,
                                             str(folder), show_grids),
                         uncapped=show_all or show_grids)


def _prune_answer(folder: Path, document: Candidates) -> PotStepAnswer:
    """Prune the finished step and write its species summary from the
    records the prune folded, so the pot reads it without a rebuild."""
    result = exprune.prune(folder, document)
    ReactionFolder.open(folder, document).write_species()
    lines = [f"pruned {folder}: kept {len(result['saddles'])} saddles, "
             f"freed {size_text(result['freed_bytes'])}"]
    for saddle in result["saddles"]:
        flags = "".join(f"  ! {flag}" for flag in saddle["flags"])
        lines.append(f"{saddle['ts']}  {saddle['grid']}{flags}")
    return PotStepAnswer(document={"folder": str(folder), "tier": "prune",
                                   **result}, lines=lines)


def _refuse_search_flags(flags: PotStepRequest) -> None:
    """Refuse a flag of the search given with `--plan-only`, which stops
    before the search and would otherwise drop it unread, and `--irc` with
    `--no-irc`."""
    if flags.no_irc and flags.irc is not None:
        raise UsageError("pot ts: --irc cannot be used with --no-irc")
    if not flags.plan_only:
        return
    for flag, given in (("--no-irc", flags.no_irc),
                        ("--irc", flags.irc is not None),
                        ("--no-early-stop", flags.no_early_stop)):
        if given:
            raise UsageError(f"pot ts: {flag} applies to the search, "
                             "which --plan-only does not run")


def run_step(flags: PotStepRequest) -> PotStepAnswer:
    """Run the tier the request asks for: the plan, the TS search, or a
    report of where the folder stands."""
    chain.reset_children()
    try:
        document = exruntime.read_document(flags)
        if flags.crest_floor is not None and flags.crest_floor < 1:
            raise UsageError("--crest-floor takes at least 1")
        path = Path(flags.folder) / STEP_FILE
        tier = ("ts" if flags.ts or flags.plan_only
                else "species" if flags.species
                else "prune" if flags.prune else "status")
        check_ready(flags.folder, tier)
        if tier == "ts":
            exprune.refuse_pruned(flags.folder, tier)
        if flags.prune:
            return _prune_answer(Path(flags.folder), document)
        if flags.species:
            return _species_answer(Path(flags.folder), document)
        if flags.status:
            return _status_answer(Path(flags.folder), document, flags.all_rows,
                                  flags.show_grids)
        _refuse_search_flags(flags)
        # The lock covers the `--starts` write too, so a second tier never
        # rewrites the step document under a running one; the route takes the
        # record over from this plan-kind hold when it starts.
        with exruntime.folder_lock(path.parent, "plan"):
            if flags.starts is not None:
                exruntime.record_starts(flags, document, path)
            if flags.plan_only:
                lines, extra = explantier.run_plan(flags, document, path)
                tier = "plan"
            else:
                lines, extra = exroute.run_ts(flags, document, path)
        return PotStepAnswer(document={"folder": str(Path(flags.folder)),
                                       "tier": tier,
                                       "candidates": len(document.candidates),
                                       "ceiling": _ceiling_kj(document), **extra},
                             lines=lines)
    except exshared.PotStepError as exc:
        raise UsageError(str(exc)) from None
