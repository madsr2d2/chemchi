"""The exploration's summary: `explore.md` written from what the folder
holds, as the screen's counts or the route's table.
"""
from __future__ import annotations

import os
from pathlib import Path

from . import explore_records as exrecords
from . import explore_route as exroute
from . import explore_species as exspecies
from . import explore_status as exstatus
from . import explore_kept as exkept


def render_summary(arm, folder: Path, document: dict, cores: int = 1,  # noqa: PLR0913
                    chosen=None, states=None, selected=None, reports=None,
                    stopped: bool = False, notes=None,
                    reference: dict | None = None,
                    reference_note: str | None = None) -> dict:
    """Write `explore.md` from what the folder holds. A route folder's table
    is the route's; before a plan the screen's counts are all there is."""
    plan = exrecords.read_plan(folder)
    if plan is not None:
        write_route_table(folder, document, plan, notes or [], arm=arm)
        return exstatus.read_status(folder, document, arm, cores=cores)
    (folder / "explore.md").write_text(
        exstatus.render_screen_table(document, reference))
    return exstatus.read_status(folder, document, None, cores=cores)


def write_route_table(folder: Path, document: dict, plan: dict,
                       notes: list, arm=None) -> list:
    """Write `explore.md` from what the folder holds, and return its saddles.
    A table is always written from finished saddle records, never from a
    job that had not finished."""
    kept = exkept.all_kept_for(folder)
    saddles = exrecords.read_saddles(folder, kept)
    if len(document.partners) == 1:
        # A one-molecule pool is not an xtb docking: there is no docking
        # reaction to report.
        docking = []
    else:
        try:
            docking = exspecies.docking_reactions(
                arm or exroute.Arm(None, dict(os.environ)), folder,
                document)
        except Exception:  # a pool that cannot be read is no reaction
            docking = []
    (folder / "explore.md").write_text(
        exstatus.render_route_table(document, plan, saddles, notes=notes,
                                   tree=folder, docking=docking))
    return saddles
