"""The exploration's tier runners: the TS tier, which runs the route and
rewrites `explore.md` when it ends, and the `--ts` entry that replans first
when a flag changes the plan.
"""
from __future__ import annotations

import sys
from pathlib import Path

from . import explore_records as exrecords
from .explore_plan import route_arm, route_binaries, run_plan
from .explore_records import Plan
from .explore_session import ExploreRequest, cores
from .candidates import Candidates, as_candidates
from .explore_shared import ExploreError, PLAN_SCHEMA
from .explore_summary import write_on_stop, write_route_table
from . import explore_route as exroute


def _route_needs_crest(document: Candidates | dict, plan: Plan | None) -> bool:
    """Whether a conformer search could still run under `plan`: a derived
    partner (neither rigid nor supplied) whose finished search the plan does
    not record. The plan's own pool sources decide, as `--plan` decided
    which searches exist; a pair plan that names no partner's source keeps
    asking for CREST."""
    document = as_candidates(document)
    if len(document.partners) < 2:
        return False
    if plan is None:  # a folder with no plan runs the planning tier first
        return True
    pool = plan.pool or {}
    sources = {name: pool[name].get("source") for name in ("A", "B")
               if isinstance(pool.get(name), dict)}
    if not sources:
        return True
    return any(source == "derived" and name not in (plan.crest or {})
               for name, source in sources.items())


def route_tier(options: ExploreRequest, document: Candidates | dict, path: Path,
               plan: Plan | None) -> tuple:
    """The route's TS tier: every planned scan, each guess's two OptTS
    stages, the gate, the merge and one IRC per distinct saddle.
    A SIGTERM during the tier still writes `explore.md` from what finished,
    then the command exits through the interrupt."""
    folder = Path(options.folder)
    owner = exroute.folder_owner(folder)
    if owner is not None:
        # One route owns a folder's jobs at a time: a second would rewrite
        # the first's record and stop markers, and the line
        # names the tier it found.
        who = "a --plan" if owner == "plan" else "another --ts"
        raise ExploreError(f"explore --ts: {who} is running on {folder}; "
                         "wait for it, or stop it, before starting one")
    if plan is None:  # `run_ts` replans before it gets here
        raise ExploreError("explore --ts: the plan could not be written")
    binaries = route_binaries(options, crest=_route_needs_crest(document, plan))
    core_count = cores(options)
    notes: list = []
    interrupted = False
    arm = route_arm(options, binaries)
    env = arm.check_env(folder)
    try:
        result = exroute.run_route(exroute.RouteInputs(
            arm=arm, tree=folder, env=env, document=document,
            plan=plan, binaries=binaries, cores=core_count,
            no_irc=options.no_irc,
            no_early_stop=options.no_early_stop,
            progress=lambda text: print(text, file=sys.stderr)))
        notes = result["notes"]
    except KeyboardInterrupt:
        interrupted = True
        notes = ["interrupted: the run was stopped"]
    if interrupted:
        # The table is written; the interrupt still ends the command the
        # way it began, so a caller sees 130 and resumes next time.
        write_on_stop(lambda: write_route_table(folder, document, plan, notes,
                                                arm=arm))
        raise KeyboardInterrupt
    saddles = write_route_table(folder, document, plan, notes, arm=arm)
    saddles = [saddle.as_dict() for saddle in saddles]
    guesses = result["guesses"]
    scans = result["scans"]
    verified = sum(1 for saddle in saddles if saddle.get("verified"))
    lines = [f"ts: {len(saddles)} saddles \u00b7 {guesses} TS guesses "
             f"\u00b7 {scans} grids",
             f"verified: {verified} \u00b7 wrote {folder / 'explore.md'}"]
    lines += [f"note: {note}" for note in notes]
    extra: dict = {"scans": scans, "guesses": guesses,
                   "saddles": saddles, "verified": verified, "notes": notes}
    if result.get("early_stopped") is not None:
        extra["early_stopped"] = result["early_stopped"]
    return lines, extra


def run_ts(options: ExploreRequest, document: Candidates | dict, path: Path) -> tuple:
    """The route's TS tier. A folder with no readable `plan.json` is refused,
    naming the plan command: the ceiling lives in the plan, and an old plan
    is never replaced by this call. A flag that changes the plan replans
    first, and the planning tier's lines are shown with the route's."""
    folder = Path(options.folder)
    plan = exrecords.read_plan(folder)
    if plan is None:
        raise ExploreError(f"explore --ts: {folder} holds no plan this chemchi "
                           "reads: run "
                           f"`explore {folder} --plan --solvent NAME` first")
    if plan.schema != PLAN_SCHEMA:
        raise ExploreError(f"explore --ts: plan.json is schema {plan.schema}, "
                           f"not {PLAN_SCHEMA}: run "
                           f"`explore {folder} --plan` again")
    replan = (options.starts is not None
              or options.ceiling is not None
              or options.refresh_crest is not None
              or options.crest_floor is not None
              or options.crest_ok is not None)
    plan_lines: list = []
    plan_extra: dict = {}
    if replan:
        plan_lines, plan_extra = run_plan(options, document, path)
        if plan_extra.get("stopped"):
            return plan_lines, plan_extra
        plan = exrecords.read_plan(folder)
        if plan is None:
            raise ExploreError("explore --ts: the plan could not be written")
    lines, extra = route_tier(options, document, path, plan)
    # A --ts that replans carries the plan's notes and grids in its JSON.
    extra["notes"] = [*plan_extra.get("notes", []), *extra.get("notes", [])]
    for key in ("consent", "grids", "worst_case_points"):
        if key in plan_extra:
            extra[key] = plan_extra[key]
    return [*plan_lines, *lines], extra
