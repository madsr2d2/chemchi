"""The geometry pane's selection session, apart from the terminal drawing it.

`EditSession` owns what the pane shows -- the job, the path point and the
atoms drawn -- the ordered atom selection and its undo, the pair view, and
the rules between them. The widget keeps the camera, the drawing, the keys,
the prompts and the timers, and asks the session what to do. It imports no
terminal or graphics library: the core's selection and report code are its
only dependencies, so its rules can be exercised with no terminal.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..core import selection
from ..core.job import Job
from ..core.report import geometry_shown

# The pair view is read-only apart from clicking/entering atoms: bond-graph
# expansion actions answer with this one refusal.
PAIR_REFUSAL = "the pair view does not expand selections across bonds"


@dataclass
class Outcome:
    """What one session operation did, as a value.

    The caller redraws when something changed and turns a refusal into a
    notification with the pane's own wording; the session never notifies and
    never touches the screen.
    """

    changed: bool = False
    job_changed: bool = False
    shown_changed: bool = False
    # Why an operation refused and changed nothing, in the pane's own words;
    # the caller turns it into a notification.
    refusal: str | None = None
    # Which of `back_out`'s own steps an operation took, or None: "selection",
    # or "pair" when escape left the pair view.
    backed_out: str | None = None


@dataclass(frozen=True)
class PairState:
    """What the pair view draws: two jobs' atoms in one list, and the
    one map from each drawn atom to the job and number it belongs to.

    `labels` are the two jobs' labels in drawing order, `atoms` the combined
    atom list -- the first job's atoms, then the second's -- and `owners`
    one `(label, number)` per drawn atom, the number inside that job's own
    numbering. `first_count` is how many atoms the first job contributes, so
    a drawn index below it is the first job's own number and one at or above
    it is the second's, offset by it. `files` are the two jobs' input files,
    as the focus request named them.

    One frozen value: `EditSession.show_pair` clears the old state and
    assigns this whole, so a drawing worker reading the session from its own
    thread never sees the new pair beside the old job's picks or group.
    """

    labels: tuple[str, str]
    atoms: list
    owners: tuple
    first_count: int
    files: tuple[str, str]

    def owner(self, index: int) -> tuple[str, int]:
        """The `(job, number)` the drawn atom at `index` belongs to."""
        return self.owners[index]

    def label_map(self) -> dict:
        """The number each drawn atom shows when labels are on: its own
        job's 0-based number, the map `core.geometry.View.atom_labels` takes."""
        return {index: number for index, (_label, number) in enumerate(self.owners)}


class EditSession:
    """The geometry pane's selection session: the shown job and point, the
    ordered atom selection and its undo, the pair view, and the rules between
    them."""

    def __init__(self) -> None:
        self.job: Job | None = None
        # What the pane reads the job's geometry and QM region from: the job's
        # published snapshot, which no scan thread writes, or None for the job
        # itself. Identity -- which job -- stays `job`'s.
        self.view: Job | None = None
        self.point = None
        # ORCA's 0-based numbers of the selected atoms, in selection order.
        # Kept while the job stays the same -- a scrub re-measures them on the
        # new geometry -- and cleared when the pane changes job.
        # `_selection_undo` holds the tuples `]` and `g` replaced, so `[`
        # undoes them exactly.
        self.selection: tuple[int, ...] = ()
        self._selection_undo: list[tuple[int, ...]] = []
        # The pair view's state, or None while the pane shows one job.
        self.pair: PairState | None = None

    def show(self, job: Job | None, point, view: Job | None = None) -> Outcome:
        """Record the job and point the pane is asked to show.

        Reports whether the job changed and whether what is shown changed --
        a new job, or another point of the same job. A new job starts with
        nothing selected and no undo; another point of the same job keeps the
        selection, and a scrub re-measures it on the new geometry.
        """
        job_changed = job is not self.job
        shown_changed = job_changed or point is not self.point
        if self.pair is not None and shown_changed:
            self.pair = None
            self.selection = ()
            self._selection_undo.clear()
        if job_changed:
            self.selection = ()
            self._selection_undo.clear()
        self.view = view
        self.job = job
        self.point = point
        return Outcome(job_changed=job_changed, shown_changed=shown_changed)

    def show_pair(self, first_job: Job | None, first_point, first_label: str,  # noqa: PLR0913
                  first_atoms, second_job: Job | None, second_label: str,
                  second_atoms, first_selection=(), second_selection=(),
                  first_file: str = "", second_file: str = "") -> Outcome:
        """Show two jobs in the one pane: the combined atom list, the
        map from every drawn atom to its own job and number, and the selected
        atoms in each job's own numbering."""
        self.selection = ()
        self._selection_undo.clear()
        self.view = None
        self.job = first_job
        self.point = first_point
        drawn = list(first_atoms) + list(second_atoms)
        owners = tuple((first_label, i) for i in range(len(first_atoms))) + tuple(
            (second_label, i) for i in range(len(second_atoms)))
        self.pair = PairState(labels=(first_label, second_label), atoms=drawn,
                              owners=owners, first_count=len(first_atoms),
                              files=(first_file, second_file))
        self.selection = tuple(first_selection) + tuple(
            len(first_atoms) + index for index in second_selection)
        return Outcome(changed=True, shown_changed=True)

    def clear_pair(self) -> Outcome:
        """Leave the pair view, keeping the first job and point shown
        as a single job from now on."""
        if self.pair is None:
            return Outcome()
        self.pair = None
        self.selection = ()
        self._selection_undo.clear()
        return Outcome(changed=True, shown_changed=True)

    @property
    def atoms(self) -> list:
        """The atoms the pane draws: the pair's combined list while the pair
        view lasts, else the shown job and point's own."""
        pair = self.pair
        if pair is not None:
            return pair.atoms
        return self.atoms_for(self.job, self.point)

    def atoms_for(self, job: Job | None, point) -> list:
        """The atoms the pane draws for `job` and `point`."""
        pair = self.pair
        if pair is not None and job is self.job:
            return pair.atoms
        return geometry_shown(self.data_for(job), point)[0]

    def data_for(self, job: Job | None) -> Job | None:
        """What a read of `job` goes to: its snapshot when `job` is the shown
        job and has one, else `job` itself."""
        if job is not None and job is self.job and self.view is not None:
            return self.view
        return job

    def qm_region(self, job: Job | None) -> set | None:
        """The QM region the pane draws: the job's own split, or None.
        The pair view draws neither job's split."""
        if self.pair is not None:
            return None
        return self.data_for(job).qm_region() if job is not None else None

    def _pair_refusal(self) -> Outcome | None:
        return Outcome(refusal=PAIR_REFUSAL) if self.pair is not None else None

    def set_selection(self, atoms, keep_undo: bool = False) -> Outcome:
        """Show `atoms` as selected: tinted in electric cyan, labelled with
        their numbers, and measured in the pane title for 1-4 atoms. Every
        change empties the undo stack except `[`/`]`/`g`, which keep it so
        `[` undoes them exactly."""
        self.selection = tuple(dict.fromkeys(atoms))
        if not keep_undo:
            self._selection_undo.clear()
        return Outcome(changed=True)

    def _remember_selection(self) -> None:
        self._selection_undo.append(self.selection)

    def _recall_selection(self) -> tuple[int, ...] | None:
        return self._selection_undo.pop() if self._selection_undo else None

    def _adjacency(self, bonds: list) -> list[list[int]]:
        return selection.adjacency(len(self.atoms), bonds)

    def grow(self, bonds: list) -> Outcome:
        """`]`: add one bond shell to the selection. The replaced selection is
        remembered so `[` undoes this; a press that adds no atoms is a no-op
        and pushes nothing to undo."""
        refusal = self._pair_refusal()
        if refusal is not None:
            return refusal
        if not self.selection:
            return Outcome(refusal="select an atom first (click it, or press s)")
        grown = selection.grow(self._adjacency(bonds), frozenset(self.selection))
        added = sorted(grown - set(self.selection))
        if not added:
            return Outcome()
        self._remember_selection()
        self.set_selection(self.selection + tuple(added), keep_undo=True)
        return Outcome(changed=True)

    def molecule(self, bonds: list) -> Outcome:
        """`g`: add the whole molecule(s) the selection sits in. The replaced
        selection is remembered so `[` undoes this; a press that adds no atoms
        is a no-op and pushes nothing to undo."""
        refusal = self._pair_refusal()
        if refusal is not None:
            return refusal
        if not self.selection:
            return Outcome(refusal="select an atom first (click it, or press s)")
        grown = selection.molecule(self._adjacency(bonds), frozenset(self.selection))
        added = sorted(grown - set(self.selection))
        if not added:
            return Outcome()
        self._remember_selection()
        self.set_selection(self.selection + tuple(added), keep_undo=True)
        return Outcome(changed=True)

    def shrink(self, bonds: list) -> Outcome:
        """`[`: undo the last `]`/`g`; with nothing to undo, peel the outer
        bond layer off the selection."""
        refusal = self._pair_refusal()
        if refusal is not None:
            return refusal
        remembered = self._recall_selection()
        if remembered is not None:
            self.set_selection(remembered, keep_undo=True)
            return Outcome(changed=True)
        if not self.selection:
            return Outcome()
        shrunk = selection.shrink(self._adjacency(bonds), frozenset(self.selection))
        self.set_selection(tuple(i for i in self.selection if i in shrunk),
                           keep_undo=True)
        return Outcome(changed=True)

    def back_out(self, past_animation: bool = False) -> Outcome:
        """`escape`: back out one step, in the pane's own order.

        In the pair view, escape with a selection clears it and escape with
        none leaves the pair. In a single view, once animation has stopped
        (`past_animation`), escape clears the selection in one press."""
        if self.pair is not None:
            if self.selection:
                self.set_selection(())
                return Outcome(changed=True, backed_out="selection")
            self.pair = None
            return Outcome(changed=True, shown_changed=True, backed_out="pair")
        if not past_animation:
            return Outcome()
        if self.selection:
            self.set_selection(())
            return Outcome(changed=True, backed_out="selection")
        return Outcome()
