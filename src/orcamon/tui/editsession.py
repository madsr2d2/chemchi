"""The geometry pane's edit session, apart from the terminal drawing it (D7,
D12).

`EditSession` owns what the pane shows -- the job, the path point and the
atoms drawn -- the picks, the group and its undo, the pending QM-region
change and the preview, and the rules between them. The widget keeps the
camera, the drawing, the keys, the prompts and the timers, and asks the
session what to do. It imports no terminal or graphics library: the core's
edit, selection and geometry code are its only dependencies, so its rules
can be exercised with no terminal.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..core import edit as geometry_edit
from ..core.job import Job
from ..core.report import geometry_shown


@dataclass
class Outcome:
    """What one edit-session operation did, as a value (D12).

    The caller redraws when something changed and turns a refusal or a
    warning into a notification with the pane's own wording; the session
    never notifies and never touches the screen.
    """

    changed: bool = False
    job_changed: bool = False
    shown_changed: bool = False
    preview_dropped: bool = False


@dataclass
class Preview:
    """One previewed edit of the pane's own geometry (D7).

    `base` is the atom list the result was computed from, held by identity so
    the preview is dropped the moment the pane stops showing it. `w` is what
    writes `result.atoms`; nothing is written before then. `result` is an
    `EditResult` for a value edit and a `GroupMove` for a group move; `group`
    names the moved atoms of a group move and is None for a value edit (D4).
    """

    job: Job
    base: list
    picked: tuple
    target: float
    result: geometry_edit.EditResult | geometry_edit.GroupMove
    action: str
    where: str
    group: frozenset | None = None


class EditSession:
    """The geometry pane's edit session: the shown job and point, the picks,
    the group and its undo, the pending QM-region change and the preview, and
    the rules between them."""

    def __init__(self) -> None:
        # The job and path point the pane is asked to show. `point` is the
        # core's path point (a cycle, step or scan entry), or None for the
        # job's own latest geometry.
        self.job: Job | None = None
        self.point = None
        # ORCA's 0-based numbers of the atoms the person picked (D5): kept
        # while the job stays the same -- a scrub re-measures them on the new
        # geometry -- and cleared when the pane changes job.
        self.picks: tuple = ()
        # The person's group (D1, D5): a second, unordered selection of any
        # size, separate from the picks. `_group_undo` holds the groups `]`
        # and `M` replaced, so `[` undoes them exactly.
        self.group: frozenset = frozenset()
        self._group_undo: list[frozenset] = []
        # The pending QM-region change `G` made (D6): (before, after) as the
        # input's QMAtoms and the region the pane draws, or None. The pane
        # draws `after` as the QM split, escape drops it, a new job drops it,
        # and `w` writes it as a checked draft.
        self.qm_change: tuple[frozenset, frozenset] | None = None
        # The previewed edit the pane draws instead of the job's geometry, or
        # None (D7); never written until `w`.
        self.preview: Preview | None = None

    def show(self, job: Job | None, point) -> Outcome:
        """Record the job and point the pane is asked to show (D5).

        Reports whether the job changed and whether what is shown changed --
        a new job, or another point of the same job. Showing the same pair
        again is the periodic refresh, and reports neither. A new job starts
        with nothing picked, no group, no undo and no pending QM-region
        change (D5, D14, D6); another point of the same job keeps them, and a
        scrub re-measures the picks on the new geometry.
        """
        job_changed = job is not self.job
        shown_changed = job_changed or point is not self.point
        self.job = job
        self.point = point
        if job_changed:
            self.picks = ()
            self.group = frozenset()
            self._group_undo.clear()
            self.qm_change = None
        return Outcome(job_changed=job_changed, shown_changed=shown_changed)

    @property
    def atoms(self) -> list:
        """The atoms the pane draws for the shown job and point."""
        return self.atoms_for(self.job, self.point)

    def atoms_for(self, job: Job | None, point) -> list:
        """The atoms the pane draws for `job` and `point`: the preview's own
        while a preview made on exactly this geometry is live (D7), the job's
        otherwise. Free of side effects -- worker threads call it, so
        `self.preview` is read once."""
        preview = self.preview
        if (preview is not None and preview.job is job
                and preview.base is geometry_shown(job, point)[0]):
            return preview.result.atoms
        return geometry_shown(job, point)[0]

    def qm_region(self, job: Job | None) -> set | None:
        """The QM region the pane draws (D6): the pending change's `after`
        while one is set for this job, else the job's own split, or None."""
        change = self.qm_change
        if change is not None and job is self.job:
            return set(change[1])
        return job.qm_region() if job is not None else None

    def set_picks(self, atoms) -> Outcome:
        """Show `atoms` as picked: ringed and labelled, and measured in the
        pane title (D5, D7). A preview was made for other atoms, so it goes."""
        self.picks = tuple(atoms)
        if self.preview is not None and self.preview.picked != self.picks:
            self.preview = None
        return Outcome(changed=True)

    def set_group(self, atoms, keep_undo: bool = False) -> Outcome:
        """Show `atoms` as the group (D1): tinted in both renderers, never
        ringed. Every change empties the undo stack except those `[`/`]`/`M`
        make, which keep it so `[` undoes them exactly (D5). A group-move
        preview was made for other atoms, so it goes (D4)."""
        self.group = frozenset(atoms)
        if (self.preview is not None and self.preview.group is not None
                and self.preview.group != self.group):
            self.preview = None
        if not keep_undo:
            self._group_undo.clear()
        return Outcome(changed=True)

    def set_qm_change(self, change: tuple[frozenset, frozenset] | None) -> Outcome:
        """Show `change` as the pane's QM split, or drop it with None (D6):
        `G` builds it, escape and a new job drop it, `w` writes it."""
        self.qm_change = change
        return Outcome(changed=True)

    def set_preview(self, preview: Preview | None) -> Outcome:
        """Draw `preview` on the pane, or drop it with None (D7)."""
        self.preview = preview
        return Outcome(changed=True)

    def drop_stale_preview(self, job: Job | None, point) -> Outcome:
        """Drop the preview when the pane no longer shows the geometry it was
        made on (D9); reports that one was dropped, so the caller can say so."""
        preview = self.preview
        if preview is None or (preview.job is job
                               and preview.base is geometry_shown(job, point)[0]):
            return Outcome()
        self.preview = None
        return Outcome(preview_dropped=True)

    def remember_group(self) -> None:
        """Remember the group now, so a later `[` can undo the `]`/`M` about
        to replace it exactly (D5)."""
        self._group_undo.append(self.group)

    def recall_group(self) -> frozenset | None:
        """The group `[` restores: the last remembered one, or None when
        nothing is remembered and `[` peels the outer layer instead (D5)."""
        return self._group_undo.pop() if self._group_undo else None
