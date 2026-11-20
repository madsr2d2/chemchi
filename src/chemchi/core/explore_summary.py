"""The exploration's summary: `explore.md` written from what the folder
holds, as the route's table or, before a plan, its Candidates count.
"""
from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path

from . import candidates, chain, explore_records as exrecords
from . import explore_ranked as exranked
from . import explore_route as exroute
from . import explore_species as exspecies
from . import explore_status as exstatus
from . import explore_kept as exkept


def render_summary(arm: chain.ArmLike | None, folder: Path,  # noqa: PLR0913
                   document: candidates.Candidates | dict,
                   cores: int = 1,
                   chosen: object = None, states: object = None,
                   selected: object = None, reports: object = None,
                   stopped: bool = False, notes: list | None = None,
                    reference: exrecords.Reference | dict | None = None,
                    reference_note: str | None = None) -> dict:
    """Write `explore.md` from what the folder holds. A route folder's table
    is the route's; before a plan the Candidates count is all there is."""
    plan = exrecords.read_plan(folder)
    if plan is not None:
        write_route_table(folder, document, plan, notes or [], arm=arm)
        return exstatus.read_status(folder, document, arm, cores=cores)
    document = candidates.as_candidates(document)
    (folder / "explore.md").write_text(
        "# The exploration route\n\n"
        f"Candidates {len(document.candidates)}\n\n"
        "No plan exists yet. Run `chemchi explore FOLDER --plan --solvent NAME` "
        "for the pool, reference and plan.\n")
    return exstatus.read_status(folder, document, None, cores=cores)


def write_route_table(folder: Path, document: candidates.Candidates | dict,
                      plan: exrecords.Plan, notes: list,
                      arm: chain.ArmLike | None = None) -> list:
    """Write `explore.md` from what the folder holds, and return its saddles.
    A table is always written from finished saddle records, never from a
    job that had not finished."""
    document = candidates.as_candidates(document)
    kept = exkept.all_kept_for(folder)
    saddles = exrecords.read_saddles(folder, kept)
    if len(document.partners) == 1:
        # A one-molecule pool is not an xtb docking: there is no docking
        # reaction to report.
        docking = []
    else:
        try:
            engine: chain.ArmLike = (arm if arm is not None
                                     else exroute.Arm(None, dict(os.environ)))
            docking = exspecies.docking_reactions(engine, folder, document)
        except Exception:  # a pool that cannot be read is no reaction
            docking = []
    # A saddle the view cannot place is a named error, raised only
    # after the table is written: the saddles that finished and the notes are
    # never lost to it, and their `ts` cells stay blank.
    failure: exranked.RankError | None = None
    try:
        index: dict | None = exstatus.route_index(folder, document, plan,
                                                  saddles)
    except exranked.RankError as error:
        index, failure = None, error
    (folder / "explore.md").write_text(
        exstatus.render_route_table(document, plan, saddles, notes=notes,
                                   tree=folder, docking=docking, index=index))
    if index is None:
        raise failure or exranked.RankError("the ranked view has no index")
    exranked.rebuild_view(folder, index)
    return saddles



def write_on_stop(write: Callable[[], object]) -> None:
    """Run a summary write for a run that was interrupted. A ranked-view
    error is printed, not raised, so the interrupt still ends the command
    with 130 and the caller resumes next time; the table is already written
    (`write_route_table`)."""
    try:
        write()
    except exranked.RankError as error:
        print(f"chemchi: {error}", file=sys.stderr)
