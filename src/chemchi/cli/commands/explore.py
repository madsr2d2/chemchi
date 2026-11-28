"""`chemchi explore`: one tier of a Reaction folder's exploration, or where
the folder stands.

A Reaction folder is the folder `chemchi propose --enumerate` wrote its
`candidates.json` into. This command runs one tier per call and never a tier
it was not asked for; the tiers' own jobs are its state, so a call resumes
what a cut one left.

`--plan` chooses the solvent, builds the Start pool, makes `reference.json`
and plans the route; `--ts` runs the planned work; `--status` prints the
folder's counts.

The work of each tier lives in the exploration's core: the plan in
`core/explore_plan.py`, the route in `core/explore_route.py` and
`core/explore_run.py`, and the summary each writes in
`core/explore_summary.py`. This module reads the flags, calls the tier and
renders its report.
"""
from __future__ import annotations

import argparse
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
from ._shared import Answer, Command, Result, UsageError, output, read_common, Kind

NAME = "explore"
HELP = "run one tier of a Reaction folder's exploration, or report where it stands"
EXAMPLE = "chemchi explore reaction --plan --solvent water"

# `explore --status --json` has its own schema, apart from the outer one every
# command carries: 2 added `candidates`, one row per Candidate; 3 reads every
# energy, the ceiling and the push peaks, in kJ/mol; 4 names the route's plan,
# scans, saddles, funnel and reactions, and pins the route row keys; 5 adds
# `notes`, the scans whose held frame fell back to the pose; 9 renames the
# plan's and the funnel's `poses` to `aligned` and adds the plan's `strained`.
STATUS_SCHEMA = 9


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("folder", metavar="REACTION_FOLDER",
                   help="the folder holding candidates.json")
    tier = p.add_mutually_exclusive_group()
    tier.add_argument("--status", action="store_true",
                      help="print where the folder stands: the Candidates with "
                           "something to report (--all for every row)")
    tier.add_argument("--species", action="store_true",
                      help="print the distinct verified species and reaction "
                           "edges found in the folder")
    tier.add_argument("--plan", action="store_true",
                      help="run the conformer search, the reference and, for two "
                           "partners, build each Candidate's Aligned ECs, then plan "
                           "the Coordinate grids; a one-molecule plan uses its "
                           "conformers as the Start pool, or the search --pool "
                           "names; starts no ORCA job")
    tier.add_argument("--push", action="store_true", help=argparse.SUPPRESS)
    tier.add_argument("--ts", action="store_true",
                      help="run the planned work, both OptTS stages, the gate, "
                           "the merge and one IRC per saddle")
    p.add_argument("--all", action="store_true",
                   help="with --status: print every Candidate's row, not only the "
                        "findings")
    p.add_argument("--solvent", metavar="NAME",
                   help="with --plan: an ALPB solvent, or 'none' for gas phase; "
                        "the first plan must name it, and later plans read it "
                        "from plan.json")
    p.add_argument("--ceiling", type=float, metavar="KJ",
                   help="with --plan or --ts: the highest barrier in kJ/mol the "
                        "search looks for; a TS guess more than 100 kJ/mol above "
                        "it starts no OptTS (default: 150)")
    p.add_argument("--starts", type=int, metavar="N",
                   help="how many starts the plan grids and the TS search take for "
                        "each Candidate: Aligned ECs from that many conformer pairs "
                        "of two partners, pool members of one molecule (default: 2, "
                        "or 3 for one molecule), stored in candidates.json")
    p.add_argument("--every-candidate", action="store_true",
                   help="with --plan: grid every Candidate, not one Candidate per "
                        "Driver set (the Candidate that breaks the weakest bonds)")
    p.add_argument("--pool", action="append", metavar="DIR|PARTNER=DIR",
                   help="with --plan: use a finished conformer search's conformers "
                        "as the Start pool instead of running one; a one-molecule "
                        "plan takes DIR, a two-partner one A=DIR or B=DIR "
                        "(repeatable). The search is copied in and named as supplied, "
                        "so no --crest-ok is asked and no CREST is needed")
    p.add_argument("--crest-ok", action="append", metavar="A|B|all",
                   help="with --plan or --ts: consent to run this conformer "
                        "search (repeatable): A, B or all; a one-molecule folder "
                        "has only A")
    p.add_argument("--crest-floor", type=int, metavar="N",
                   help="with --plan or --ts: the fewest conformers a "
                        "conformer search must hold")
    p.add_argument("--refresh-crest", action="append", metavar="A|B|all",
                   help="with --plan or --ts: re-run this conformer search, "
                        "keeping the old one as crest/<name>.<n> (repeatable); a "
                        "one-molecule folder has only A")
    p.add_argument("--no-irc", action="store_true",
                   help="with --ts: run both OptTS stages and stop at the merge, "
                        "marking its saddles unverified")
    p.add_argument("--no-early-stop", action="store_true",
                   help="with --ts: run every planned grid and every start "
                        "without adaptive wave stopping or conditional extra "
                        "starts (default skips extra starts when start 0 has "
                        "no peak or lies above the ceiling and stops after a "
                        "dry streak with no new low first-step basin)")
    p.add_argument("--orca", metavar="PATH",
                   help="the ORCA binary (default: $CHEMCHI_ORCA, or the env "
                        "file, else orca on PATH)")
    p.add_argument("--xtb", metavar="PATH",
                   help="the xtb binary (default: $CHEMCHI_XTB, or the env file, "
                        "else xtb on PATH)")
    p.add_argument("--crest", metavar="PATH",
                   help="the CREST binary (default: $CHEMCHI_CREST, or the env "
                        "file, else crest on PATH)")
    p.add_argument("--cores", type=int, metavar="N",
                   help="physical cores to divide between the single-core xtb "
                        "processes (default: the machine's)")
    output(p)


def _read(args) -> ExploreRequest:
    """The command line as the request a tier runs with."""
    if not (args.plan or args.ts or args.status or args.species or args.push):
        raise UsageError(
            "one of the arguments --status --species --plan --ts is required")
    common = read_common(args)
    return ExploreRequest(root=common.root, liveness=common.liveness,
                             quiet_after=common.quiet_after,
                             no_cache=common.no_cache,
                             folder=args.folder,
                             status=args.status, all_rows=args.all,
                             plan=args.plan, push=args.push, ts=args.ts,
                             no_irc=args.no_irc,
                             no_early_stop=args.no_early_stop,
                             species=args.species,
                             solvent=args.solvent,
                             ceiling=args.ceiling, starts=args.starts,
                             every_candidate=args.every_candidate,
                             pool=args.pool, crest_ok=args.crest_ok,
                             crest_floor=args.crest_floor,
                             refresh_crest=args.refresh_crest,
                             orca=args.orca, xtb=args.xtb, crest=args.crest,
                             cores=args.cores)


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
    """One grid's text line in `explore --status`."""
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
    lines.append("plan: not run: run --plan --solvent NAME for the pool, "
                 "reference and plan")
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
    """`explore`'s answer: one tier's report, as a document and as lines; the
    status prints capped, every other tier whole."""
    uncapped: bool = True


def _render(answer: ExploreAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code,
                  kind=Kind.UNCAPPED if answer.uncapped else Kind.CAPPED)


def _refuse_misplaced(flags: ExploreRequest) -> None:
    """Refuse a flag given to a tier that does not read it."""
    for flag, given in (("--starts", flags.starts is not None),
                        ("--ceiling", flags.ceiling is not None),
                        ("--refresh-crest", flags.refresh_crest is not None),
                        ("--crest-floor", flags.crest_floor is not None),
                        ("--crest-ok", flags.crest_ok is not None)):
        if given and not (flags.plan or flags.ts):
            raise UsageError(f"{flag} needs --plan or --ts")
    if flags.every_candidate and not flags.plan:
        raise UsageError("--every-candidate needs --plan")
    if flags.pool:
        if flags.ts:
            raise UsageError(
                "explore --ts: --pool rebuilds the plan; run --plan --pool "
                "DIR (or A=DIR / B=DIR) first")
        if not flags.plan:
            raise UsageError("--pool needs --plan")
    if flags.no_irc and not flags.ts:
        raise UsageError("--no-irc needs --ts")
    if flags.no_early_stop and not flags.ts:
        raise UsageError("--no-early-stop needs --ts")


def _species_answer(folder: Path, document: Candidates) -> ExploreAnswer:
    """Read-only `--species` answer for one Reaction folder."""
    removed = exstatus.removed_chain_folder(folder)
    if removed is not None:
        raise UsageError(
            f"explore --species: {removed} was made by the removed route "
            "(the Aligned EC, push, Target complex and NEB-TS chain), "
            "which chemchi no longer reads: start a new exploration "
            "folder with --plan --solvent, then --ts")
    try:
        summary = exnetwork.species_summary_for(folder, document, strict=True)
    except exshared.StatusRecordError as exc:
        raise UsageError(str(exc)) from None
    return ExploreAnswer(document={"folder": str(folder),
                                   "tier": "species", **summary},
                         lines=_species_lines(summary), uncapped=False)


def _status_answer(folder: Path, document: Candidates,
                   show_all: bool) -> ExploreAnswer:
    """Read-only `--status` answer for one Reaction folder."""
    removed = exstatus.removed_chain_folder(folder)
    if removed is not None:
        raise UsageError(
            f"explore --status: {removed} was made by the removed route "
            "(the Aligned EC, push, Target complex and NEB-TS chain), "
            "which chemchi no longer reads: start a new exploration "
            "folder with --plan --solvent, then --ts")
    try:
        counts = exstatus.read_status(folder, document, strict=True)
    except exshared.StatusRecordError as exc:
        raise UsageError(str(exc)) from None
    lines = _status_lines(document, counts, show_all, folder)
    return ExploreAnswer(document={"schema": STATUS_SCHEMA,
                                   "folder": str(folder), "tier": "status",
                                   "ceiling": _ceiling_kj(document), **counts},
                         lines=lines, uncapped=False)


def explore_tier(flags: ExploreRequest) -> ExploreAnswer:  # noqa: C901, PLR0912
    """Run the tier the request asks for: the plan, the TS search, or a
    report of where the folder stands."""
    chain.reset_children()
    try:
        if flags.push:
            raise UsageError("explore --push is gone: run --plan, then --ts")
        if flags.all_rows and not flags.status:
            raise UsageError("--all needs --status")
        document = exsession.read_document(flags)
        try:
            explanning.refuse_unknown_sets(flags.folder)
        except bondset.SetFileError as exc:
            raise UsageError(str(exc)) from None
        path = Path(flags.folder) / "candidates.json"
        if flags.crest_floor is not None and flags.crest_floor < 1:
            raise UsageError("--crest-floor takes at least 1")
        _refuse_misplaced(flags)
        if flags.solvent is not None and not flags.plan:
            raise UsageError("--solvent applies to --plan: --ts, --status and "
                             "--species read it from plan.json")
        tier = ("plan" if flags.plan else "ts" if flags.ts
                else "species" if flags.species else "status")
        if flags.plan or flags.ts or flags.status or flags.species:
            problem = exrecords.unsupported_tree(
                flags.folder, plan_older_ok=not (flags.status or flags.species))
            if problem is not None:
                raise UsageError(f"explore --{tier}: {problem}: "
                                 f"{exrecords.FRESH_FOLDER}")
        owner = exroute.folder_owner(path.parent)
        if not (flags.status or flags.species) and owner is not None:
            who = "a --plan" if owner == "plan" else "another --ts"
            raise UsageError(f"explore: {who} is running on {path.parent}; "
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


def handler(args: argparse.Namespace) -> Result:
    """Run the tier the command line asks for: the plan, the TS search, or a
    report of where the folder stands."""
    return _render(explore_tier(_read(args)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler,
                  remote_refused=True)
