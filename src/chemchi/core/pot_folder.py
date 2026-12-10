"""A Reaction folder read once: its plan, reference, answers, saddles and
passes, and the projections a tier or a reader takes from them -- the status
`pot status` prints, and the species summary `pot species` and the pot
read, which a tier writes as `species.json` when it ends.

Before a tier runs, `check_ready` refuses a folder it cannot read, as one
`PotStepError`: an entry an older layout wrote or a record of another schema.
"""
from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from . import candidates
from . import pot_network as exnetwork
from . import pot_prune as exprune
from . import pot_ranked as exranked
from . import pot_records as exrecords
from . import pot_status as exstatus
from .pot_pools import pool_line
from .pot_ranked import ts_name
from .pot_shared import PotStepError

def check_ready(folder: Path | str, tier: str) -> None:
    """Refuse a Reaction folder `tier` cannot read: an entry or a record an
    older chemchi wrote. Each refusal names the file and the remedy."""
    problem = exrecords.unsupported_tree(folder)
    if problem is not None:
        raise PotStepError(f"pot {tier}: {problem}: {exrecords.FRESH_FOLDER}")


# Why an unranked saddle takes no rank, as a step's status prints it beside
# its provisional number, by the `unranked` array it is in.
UNRANKED_WORDS = {"later_step": "Later step", "not_connected": "Not connected",
                  "unverified": "unverified", "h_atom_lost": "H atom lost",
                  "no_change": "no change of bonds", "no_height": "no height"}


def _kj(label: str, value: float | None) -> str | None:
    return None if value is None else f"{label} {value:+.2f} kJ/mol"


def _saddle_facts(row: dict, saddle: dict, height: bool) -> str:
    """One saddle's facts after its name: its height when it has one from
    the reference, its IRC barrier, its Candidate, its TS job with every
    imaginary mode (or `barrierless` when no TS exists), and its IRC ends."""
    modes = ", ".join(f"{mode:.2f}" for mode in saddle.get("imaginary_modes")
                      or ())
    ends = saddle.get("ends") or {}
    job_text = ("barrierless" if saddle.get("kind") == "barrierless"
                else f"{row.get('job')} ({modes} cm-1)" if modes
                else row.get("job"))
    parts = [_kj("height", row.get("height_kj")) if height else None,
             _kj("barrier", row.get("barrier_kj")),
             f"c{row['candidate']}" if row.get("candidate") is not None
             else None,
             job_text,
             f"ends {ends['rc']}, {ends['pc']}"
             if ends.get("rc") and ends.get("pc") else "no IRC ends"]
    return "  ".join(part for part in parts if part)


@dataclass(frozen=True)
class StatusReport:
    """What `pot status` prints for a folder: the counts and each Candidate's
    row (the `--json` keys)."""
    counts: dict

    def pool_lines(self) -> list[str]:
        """One pool line for each partner whose pool is not a search of the
        plan's own: an ETKDG ensemble or a supplied search."""
        pool = self.counts.get("pool") or {}
        return [pool_line(pool[name], name) for name in ("A", "B")
                if (pool.get(name) or {}).get("source") in ("etkdg", "supplied")]

    def crest_lines(self) -> list[str]:
        """One line for each conformer search the plan records."""
        return [exstatus.crest_line(name, record)
                for name, record in (self.counts.get("crest") or {}).items()]

    def saddle_lines(self) -> list[str]:
        """One line per saddle in its provisional `ts-NN` number order, an
        unranked one with why it has no rank beside its number, then any
        quality flag, each followed by the passes merged into it. A Later step and a Not connected saddle
        print no height: their start is not the partners, so their IRC
        barrier is their only barrier."""
        saddles = {saddle.get("scan"): saddle
                   for saddle in self.counts.get("saddles") or []}
        merged: dict = {}
        for item in self.counts.get("merged") or []:
            merged.setdefault(item["into"], []).append(item)
        lines: list[str] = []

        def add(head: str, row: dict, height: bool) -> None:
            facts = _saddle_facts(row, saddles.get(row["scan"]) or {}, height)
            lines.append(f"{head}  {facts}")
            for item in merged.get(row["scan"]) or ():
                modes = ", ".join(f"{mode:.2f}"
                                  for mode in item["imaginary_modes"])
                lines.append(f"  {item['job']} merged into {row['job']} "
                             f"\u00b7 imaginary {modes or 'none'} cm-1")

        rows = [(row, None) for row in self.counts.get("ranked") or []]
        rows += [(row, name) for name, items
                 in (self.counts.get("unranked") or {}).items()
                 for row in items]
        rows.sort(key=lambda pair: pair[0]["ts"])
        for row, name in rows:
            why = "" if name is None else f"  {UNRANKED_WORDS[name]}"
            flags = "".join(f"  ! {flag}" for flag in row.get("flags") or ())
            add(f"{ts_name(row['ts'])}  {row['scan']}{why}{flags}", row,
                name not in ("later_step", "not_connected"))
        return lines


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
        """The plan, reference, answers and saddles, read once."""
        return exrecords.read_folder_records(self.tree, strict=self.strict)

    def status(self) -> StatusReport:
        """The totals, each Candidate's row, every saddle's rank or why it
        has none, and the prune a finished step offers, from the one read of
        the records."""
        counts = exstatus.read_status(self.tree, self.document,
                                      strict=self.strict, records=self.records)
        with exrecords.reading(self.records):
            counts["prune"] = exprune.offer(self.tree, counts)
        return StatusReport(counts=counts)

    def species(self) -> dict:
        """The folder's species and reaction-edge summary: `species.json`
        when it is fresh, else the same summary built from the records,
        without writing anything."""
        stored = exnetwork.stored_species_summary(self.tree, strict=self.strict)
        if stored is not None:
            return stored
        with exrecords.reading(self.records):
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

    def write_species(self) -> list:
        """Write `species.json` from what the folder holds, and return its
        saddles: finished saddle records, never a job that had not finished.
        Before a plan there is nothing to summarise and nothing is written."""
        records = self.records
        if records.plan is None:
            return []
        with exrecords.reading(records):
            summary = exnetwork.build_species_summary(
                self.tree, self.document, records=records,
                index=self._ranked_index())
        exnetwork.write_species_summary(self.tree, summary)
        return records.saddles


def write_on_stop(write: Callable[[], object]) -> None:
    """Run a summary write for a run that was interrupted. A saddle the
    ranking cannot place is printed, not raised, so the interrupt still ends
    the command with 130 and the caller resumes next time."""
    try:
        write()
    except exranked.RankError as error:
        print(f"chemchi: {error}", file=sys.stderr)
