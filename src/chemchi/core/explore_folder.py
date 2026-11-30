"""A Reaction folder read once: its plan, reference, answers, saddles and
passes, and the projections a tier or a reader takes from them -- the status
`pot status` prints, the species summary `pot species` and a campaign read,
and the `explore.md` table a tier writes when it ends.

Before a tier runs, `check_ready` refuses a folder it cannot read, as one
`ExploreError`: a set file or a record of another schema, and, for a tier
that only reads, a folder the removed chain left.
"""
from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from . import bondset, candidates
from . import explore_network as exnetwork
from . import explore_ranked as exranked
from . import explore_records as exrecords
from . import explore_status as exstatus
from .explore_pools import pool_line
from .explore_shared import ExploreError

# The tiers that only read a folder: they refuse a plan an older chemchi
# wrote, which a writing tier replans over, and a folder the removed chain
# left rather than print a plan it does not have.
READ_TIERS = ("status", "species")


def check_ready(folder: Path | str, tier: str) -> None:
    """Refuse a Reaction folder `tier` cannot read: a `set.json` of a schema
    this chemchi does not read, a record of another schema (a writing tier
    accepts an older plan, which it replaces), or, for a read tier, a folder
    the removed chain left. Each refusal names the file and the remedy."""
    try:
        exrecords.refuse_unknown_sets(folder)
    except bondset.SetFileError as exc:
        raise ExploreError(str(exc)) from None
    reads = tier in READ_TIERS
    problem = exrecords.unsupported_tree(folder, plan_older_ok=not reads)
    if problem is not None:
        raise ExploreError(f"pot {tier}: {problem}: {exrecords.FRESH_FOLDER}")
    removed = exstatus.removed_chain_folder(folder) if reads else None
    if removed is not None:
        raise ExploreError(
            f"pot {tier}: {removed} was made by the removed route "
            "(the Aligned EC, push, Target complex and NEB-TS chain), "
            "which chemchi no longer reads: start a new exploration "
            "folder with `pot plan --solvent`, then `pot ts`")


@dataclass(frozen=True)
class StatusReport:
    """What `pot status` prints for a folder: the counts and each Candidate's
    row (the `--json` keys), and each verified saddle's connection state by
    scan name (`first`, `later` or `not connected`)."""
    counts: dict
    route_states: dict

    def pool_lines(self) -> list[str]:
        """The pool lines: a one-molecule plan's `conf` or supplied source,
        or each supplied partner's own for a pair."""
        pool = self.counts.get("pool") or {}
        if pool.get("source") in ("conf", "supplied"):
            return [pool_line(pool)]
        return [pool_line(pool[name], name) for name in ("A", "B")
                if (pool.get(name) or {}).get("source") == "supplied"]

    def crest_lines(self) -> list[str]:
        """One line for each conformer search the plan records."""
        return [exstatus.crest_line(name, record)
                for name, record in (self.counts.get("crest") or {}).items()]

    def later_lines(self) -> list[str]:
        """One line for each saddle that is a later step or not connected to
        the reactants: a first step needs no word."""
        words = {"later": "Later step", "not connected": "Not connected"}
        return [f"{scan}: {words[state]}"
                for scan, state in self.route_states.items() if state in words]


class ReactionFolder:
    """One Reaction folder and its Candidates document. Its records are read
    once, on the first projection that needs them; a fresh `species.json` is
    returned without reading them."""

    def __init__(self, tree: Path, document: candidates.Candidates, *,
                 strict: bool) -> None:
        self.tree = tree
        self.document = document
        self.strict = strict

    @classmethod
    def open(cls, folder: Path | str, document: candidates.Candidates | dict,
             *, strict: bool = False) -> ReactionFolder:
        """The folder `folder` with its Candidates `document`. With `strict`,
        a record that exists but does not parse raises `StatusRecordError`
        naming it when it is read; a missing record is a normal absence."""
        return cls(Path(folder), candidates.as_candidates(document),
                   strict=strict)

    @cached_property
    def records(self) -> exrecords.FolderRecords:
        """The plan, reference, kept set, answers and saddles, read once."""
        return exrecords.read_folder_records(self.tree, self.document,
                                             strict=self.strict)

    def status(self) -> StatusReport:
        """The totals, each Candidate's row and each verified saddle's
        connection state, from the one read of the records."""
        records = self.records
        counts = exstatus.read_status(self.tree, self.document,
                                      strict=self.strict, records=records)
        states = (exstatus.route_states(self.tree, self.document,
                                        records.saddles,
                                        reference=records.reference)
                  if records.plan is not None else {})
        return StatusReport(counts=counts, route_states=states)

    def species(self) -> dict:
        """The folder's species and reaction-edge summary: `species.json`
        when it is fresh, else the same summary built from the records,
        without writing anything."""
        stored = exnetwork.stored_species_summary(self.tree, strict=self.strict)
        if stored is not None:
            return stored
        return exnetwork.build_species_summary(
            self.tree, self.document, records=self.records,
            index=self._ranked_index())

    def _ranked_index(self) -> dict | None:
        """The ranked view the species summary numbers `ts` from, or None
        before a plan. A saddle's `hit` is not read: ranking needs only what
        its ends say."""
        records = self.records
        if records.plan is None:
            return None
        marks = {record.scan: exstatus.route_marks(
                     self.tree, self.document, record, records.answers, set())
                 for record in records.saddles}
        return exstatus.ranked_index(
            self.tree, self.document, records.saddles, marks,
            (records.plan.grids or [], records.answers))

    def write_summary(self, notes: list | tuple = ()) -> list:
        """Write `explore.md` from what the folder holds, and return its
        saddles. A route folder's table is the route's, written from finished
        saddle records, never from a job that had not finished, and the ranked
        view and `species.json` are rebuilt beside it; before a plan the
        Candidates count is all there is."""
        records = self.records
        if records.plan is None:
            (self.tree / "explore.md").write_text(
                "# The exploration route\n\n"
                f"Candidates {len(self.document.candidates)}\n\n"
                "No plan exists yet. Run `chemchi pot plan FOLDER --solvent "
                "NAME` for the pool, reference and plan.\n")
            return []
        # A saddle the view cannot place is a named error, raised only after
        # the table is written: the saddles that finished and the notes are
        # never lost to it, and their `ts` cells stay blank.
        failure: exranked.RankError | None = None
        try:
            index: dict | None = exstatus.route_index(
                self.tree, self.document, records.plan, records.saddles)
        except exranked.RankError as error:
            index, failure = None, error
        (self.tree / "explore.md").write_text(exstatus.render_route_table(
            self.document, records.plan, records.saddles, notes=list(notes),
            tree=self.tree, index=index))
        if index is None:
            raise failure or exranked.RankError("the ranked view has no index")
        exranked.rebuild_view(self.tree, index)
        exnetwork.write_species_summary(
            self.tree, exnetwork.build_species_summary(
                self.tree, self.document, records=records, index=index))
        return records.saddles


def write_on_stop(write: Callable[[], object]) -> None:
    """Run a summary write for a run that was interrupted. A ranked-view
    error is printed, not raised, so the interrupt still ends the command
    with 130 and the caller resumes next time; the table is already written
    (`ReactionFolder.write_summary`)."""
    try:
        write()
    except exranked.RankError as error:
        print(f"chemchi: {error}", file=sys.stderr)
