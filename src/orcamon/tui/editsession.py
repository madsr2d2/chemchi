"""The geometry pane's edit session, apart from the terminal drawing it (D7,
D12).

`EditSession` owns what the pane shows -- the job, the path point and the
atoms drawn -- the picks, the group and its undo, the pending QM-region
change and the pending edits, and the rules between them. The widget keeps
the camera, the drawing, the keys, the prompts and the timers, and asks the
session what to do. It imports no terminal or graphics library: the core's
edit, selection and geometry code are its only dependencies, so its rules
can be exercised with no terminal.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..core import edit as geometry_edit
from ..core import selection
from ..core.geometry import measure
from ..core.job import Job
from ..core.orca_input import qm_atoms
from ..core.report import describe_point, geometry_shown
from ..core.parser import Program

# D7: what `+`/`-` step a live value edit by, per selection size.
NUDGE_STEP = {2: 0.05, 3: 1.0, 4: 5.0}

# D4: what `+`/`-` step a live group-move edit by (angstrom).
GROUP_MOVE_STEP = 0.25

# The pair view is read-only apart from the picks: every edit, group action,
# QM-region change and `w` answers with this one refusal, so the person reads
# one notice whatever they pressed.
PAIR_REFUSAL = "picks only: the pair view is read-only apart from the picks"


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
    # How many pending edits a change of geometry discarded; the caller says
    # so in the pane's own words when it is not 0.
    edits_dropped: int = 0
    # Why an operation refused and changed nothing, in the pane's own words;
    # the caller turns it into a notification.
    refusal: str | None = None
    # What an edit that still stands warns about (a new bond), in the pane's
    # own words; the caller shows today's warning severity.
    warning: str | None = None
    # The facts a prompt or a notice is built from, when an operation
    # produces them; the prompt's wording stays in the widget.
    info: object | None = None
    # Which of `back_out`'s own steps an operation took, or None: "edit",
    # "qm_change", "picks", "group", or "pair" when escape left the pair
    # view. The widget stops its own animation between the first two
    # and the last two (D1).
    backed_out: str | None = None


@dataclass
class SetPrompt:
    """The facts the `e` prompt is built from (D7): the kind of value the
    picks name, the value the job's geometry has now, and the value the prompt
    is pre-filled with -- the live edit's target when there is one for these
    picks, the job's own value otherwise."""

    kind: str
    now: float
    start: float


@dataclass
class MovePrompt:
    """The facts the `t` prompt is built from (D4): the distance the prompt is
    pre-filled with -- the live group-move edit's target, or one angstrom."""

    start: float


@dataclass
class EditsBackedOut:
    """The facts escape's edit notice is built from: how many pending
    edits remain and whether the one now newest is live."""

    remaining: int
    newest_live: bool


@dataclass
class PendingEdit:
    """One pending edit of the pane's own geometry (D7).

    `base` is the atom list the result was computed from, held by identity so
    the edit is dropped the moment the pane stops showing it. `w` is what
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


@dataclass
class DraftPlan:
    """What `w` would write, or nothing to write (D6, D10).

    `job` is the job the draft is written from, `atoms` the geometry of the
    new job (the composite the edits draw, or the atoms of the geometry shown
    when only the QM region changes), `note` the line that names the job, the
    geometry's place on the path and each change oldest first, `qm_atoms` the
    new QM region when the region changes, and `picked` and `group` the
    session's selection at the moment of `w`, which the written job is shown
    with.
    """

    job: Job
    atoms: list
    note: str
    qm_atoms: frozenset | None
    picked: tuple
    group: frozenset | None


class EditSession:
    """The geometry pane's edit session: the shown job and point, the picks,
    the group and its undo, the pending QM-region change and the pending
    edits, and the rules between them."""

    def __init__(self) -> None:
        # The job and path point the pane is asked to show. `point` is the
        # core's path point (a cycle, step or scan entry), or None for the
        # job's own latest geometry.
        self.job: Job | None = None
        # What the pane reads the job's geometry and QM region from: the job's
        # published snapshot, which no scan thread writes (ADR 0055), or None
        # for the job itself. Identity -- which job, which edits -- stays
        # `job`'s.
        self.view: Job | None = None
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
        # The pending edits the pane draws instead of the job's geometry,
        # oldest first (D7); never written until `w`.
        self.edits: list[PendingEdit] = []
        # The pair view's state, or None while the pane shows one job.
        # One frozen value, replaced whole, so a drawing worker never pairs
        # the new atoms with the old job's picks or group.
        self.pair: PairState | None = None
        # The last `selection_problem` answer for a (geometry atoms, picks)
        # pair, so a redraw does not recompute every bond (`pick_problem`).
        self._note_cache: tuple | None = None
        # The last `new_bonds` answer for several edits, keyed by the geometry
        # the first edit was made on and the composite, so a redraw does not
        # rescan every bond of both.
        self._bonds_cache: tuple | None = None

    def show(self, job: Job | None, point, view: Job | None = None) -> Outcome:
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
        # A pair belongs to the one job and point it was drawn for: showing
        # any other job, or another point of the same job, leaves it, and
        # its combined picks are meaningless in a single job's numbering.
        if self.pair is not None and shown_changed:
            self.pair = None
            self.picks = ()
            self.group = frozenset()
            self._group_undo.clear()
        if job_changed:
            self.picks = ()
            self.group = frozenset()
            self._group_undo.clear()
            self.qm_change = None
        # The job is recorded after its predecessor's edit state is cleared:
        # a drawing worker reads this session from its own thread, and must
        # never pair the new job with the old job's group or QM split.
        self.view = view
        self.job = job
        self.point = point
        return Outcome(job_changed=job_changed, shown_changed=shown_changed)

    def show_pair(self, first_job: Job | None, first_point, first_label: str,  # noqa: PLR0913
                  first_atoms, second_job: Job | None, second_label: str,
                  second_atoms, first_picks=(), second_picks=(),
                  first_file: str = "", second_file: str = "") -> Outcome:
        """Show two jobs in the one pane: the combined atom list, the
        map from every drawn atom to its own job and number, and the picks
        in each job's own numbering.

        Called after the app has resolved each job's geometry and laid the
        two out (`tui/pairview.py`). The old picks and group are cleared
        first and the pair is one value, assigned once after them, as `show`
        orders a new job -- a drawing worker never sees the new pair beside
        the old picks or group. The pair's picks are the two requests' picks,
        in pick order: the first job's, then the second's, as drawn indices.
        """
        self.picks = ()
        self.group = frozenset()
        self._group_undo.clear()
        if first_job is not self.job:
            # As a plain focus of a new job: its pending QM-region change is
            # dropped; the pending edits are the app's to drop with its own
            # notice, exactly as for a plain focus.
            self.qm_change = None
        self.view = None
        self.job = first_job
        self.point = first_point
        drawn = list(first_atoms) + list(second_atoms)
        owners = tuple((first_label, i) for i in range(len(first_atoms))) + tuple(
            (second_label, i) for i in range(len(second_atoms)))
        self.pair = PairState(labels=(first_label, second_label), atoms=drawn,
                              owners=owners, first_count=len(first_atoms),
                              files=(first_file, second_file))
        self.picks = tuple(first_picks) + tuple(
            len(first_atoms) + index for index in second_picks)
        return Outcome(changed=True, shown_changed=True)

    def clear_pair(self) -> Outcome:
        """Leave the pair view, keeping the first job and point shown
        as a single job from now on. The pair's combined picks cannot be
        read in that numbering, so they clear; the pending edits and the
        pending QM-region change stay, exactly as a plain focus keeps them."""
        if self.pair is None:
            return Outcome()
        self.pair = None
        self.picks = ()
        self.group = frozenset()
        self._group_undo.clear()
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
        """The atoms the pane draws for `job` and `point`: the pair's
        combined list while it shows this job, the newest edit's own while
        the list was made on exactly this geometry (D7), the job's
        otherwise. Free of side effects -- worker threads call it, so
        `self.edits` is read once, into a snapshot that a later append or
        clear cannot change under the caller."""
        pair = self.pair
        if pair is not None and job is self.job:
            return pair.atoms
        data = self.data_for(job)
        edits = tuple(self.edits)
        if (edits and edits[0].job is job
                and edits[0].base is geometry_shown(data, point)[0]):
            return edits[-1].result.atoms
        return geometry_shown(data, point)[0]

    def data_for(self, job: Job | None) -> Job | None:
        """What a read of `job` goes to: its snapshot when `job` is the shown
        job and has one, else `job` itself."""
        if job is not None and job is self.job and self.view is not None:
            return self.view
        return job

    def qm_region(self, job: Job | None) -> set | None:
        """The QM region the pane draws (D6): the pending change's `after`
        while one is set for this job, else the job's own split, or None.
        The pair view draws neither job's split: its atoms are one list and
        a QM boundary around one partner would colour the other."""
        if self.pair is not None:
            return None
        change = self.qm_change
        if change is not None and job is self.job:
            return set(change[1])
        return self.data_for(job).qm_region() if job is not None else None

    def _pair_refusal(self) -> Outcome | None:
        """The one refusal every write in the pair view gives, or None when
        the pane is not showing a pair."""
        return Outcome(refusal=PAIR_REFUSAL) if self.pair is not None else None

    def set_picks(self, atoms) -> Outcome:
        """Show `atoms` as picked: ringed and labelled, and measured in the
        pane title (D5, D7). New picks discard nothing: the edits stay and
        only the newest stops being live while the picks are someone else's
        (D7, ADR 0011)."""
        self.picks = tuple(atoms)
        return Outcome(changed=True)

    def set_group(self, atoms, keep_undo: bool = False) -> Outcome:
        """Show `atoms` as the group (D1): tinted by the renderer, never
        ringed. Every change empties the undo stack except those `[`/`]`/`M`
        make, which keep it so `[` undoes them exactly (D5). A new group
        discards nothing: a group-move edit stops being live while the group
        is someone else's (D4, ADR 0011)."""
        refusal = self._pair_refusal()
        if refusal is not None:
            return refusal
        self.group = frozenset(atoms)
        if not keep_undo:
            self._group_undo.clear()
        return Outcome(changed=True)

    def set_qm_change(self, change: tuple[frozenset, frozenset] | None) -> Outcome:
        """Show `change` as the pane's QM split, or drop it with None (D6):
        `G` builds it, escape and a new job drop it, `w` writes it."""
        refusal = self._pair_refusal()
        if refusal is not None:
            return refusal
        self.qm_change = change
        return Outcome(changed=True)

    def set_preview(self, edit: PendingEdit | None) -> Outcome:
        """Draw `edit` as the pane's one pending edit, or drop the list with
        None (D7)."""
        refusal = self._pair_refusal()
        if refusal is not None:
            return refusal
        self.edits = [] if edit is None else [edit]
        return Outcome(changed=True)

    def drop_stale_preview(self, job: Job | None, point,
                           view: Job | None = None) -> Outcome:
        """Drop every pending edit when the pane no longer shows the geometry
        they were made on (D9); reports how many were dropped, so the caller
        can say so. A pair focus runs this too, so its pending edits go by
        the same rule as a plain focus's; the pair view itself never draws
        them, whatever remains."""
        edits = tuple(self.edits)
        if not edits or (edits[0].job is job
                         and edits[0].base is geometry_shown(job if view is None else view, point)[0]):
            return Outcome()
        self.edits.clear()
        return Outcome(edits_dropped=len(edits))

    @property
    def live_edit(self) -> PendingEdit | None:
        """The newest edit while the picks -- ordered, as the edit recorded
        them -- and, for a group move, the group are the ones it was made
        with; no other edit is ever live (D7, ADR 0011)."""
        edit = self.edits[-1] if self.edits else None
        if edit is None or edit.picked != tuple(self.picks):
            return None
        if edit.group is not None and edit.group != self.group:
            return None
        return edit

    @property
    def has_live_edit(self) -> bool:
        """Whether `+`/`-`/`=` have a live edit to step, rather than a camera
        zoom to change; picks alone do not start one (D1)."""
        return self.live_edit is not None

    def new_bonds(self) -> list[tuple[int, int]]:
        """The bonds the pending edits formed, as `(a, b)` pairs:
        bonded in the composite the pane draws and not in the geometry the
        first edit was made on, leaving out the pair each value edit set on
        purpose -- the pair an edit's own `new_bonds` leaves out too, so a bond
        counts the same with one edit pending or several. One edit answers
        from its own result, with no second bond scan on every `+` (D12);
        several are compared once per composite."""
        edits = tuple(self.edits)
        if not edits:
            return []
        if len(edits) == 1:
            return [(a, b) for a, b, _ in edits[0].result.new_bonds]
        before, after = edits[0].base, edits[-1].result.atoms
        cached = self._bonds_cache
        if cached is not None and cached[0] is before and cached[1] is after:
            return cached[2]
        chosen = {(min(edit.result.fixed, edit.result.mover),
                   max(edit.result.fixed, edit.result.mover))
                  for edit in edits if edit.group is None}
        formed = [(a, b) for a, b, _, _ in geometry_edit.bond_changes(before, after)[0]
                  if (a, b) not in chosen]
        self._bonds_cache = (before, after, formed)
        return formed

    def _base(self) -> list:
        """The job's OWN atoms for the shown job and point."""
        return geometry_shown(self.data_for(self.job), self.point)[0]

    def _edit_base(self, index: int) -> list:
        """The geometry edit `index` is computed from: the job's own atoms for
        the first edit, the previous edit's result after it (D7)."""
        return self._base() if index == 0 else self.edits[index - 1].result.atoms

    def pick_problem(self, atoms=None, picks=None) -> str | None:
        """The refusal a value edit of `picks` on `atoms` would give, or None
        (D7, D12). Cached by the atom list and the picks, so the pane's
        `e`/`+`/`-` and a redraw do not each rerun the whole edit; the cache
        holds the atom LIST, not its id, because an id can be reused by a
        superseded geometry."""
        if atoms is None:
            atoms = self._base()
        if picks is None:
            picks = self.picks
        cached = self._note_cache
        if cached is not None and cached[0] is atoms and cached[1] == picks:
            return cached[2]
        if len(picks) not in (2, 3, 4):
            note = ("pick 2, 3 or 4 atoms first (s, or click them): a distance, "
                    "an angle or a dihedral")
        else:
            note = geometry_edit.selection_problem(atoms, picks)
        self._note_cache = (atoms, picks, note)
        return note

    def value_prompt(self) -> Outcome:
        """The facts the `e` prompt is built from, or a refusal (D7). A new
        edit's "now" is its value on the composite the pane draws; the live
        value edit's is its value on the geometry before it. The prompt's own
        wording stays in the widget."""
        refusal = self._pair_refusal()
        if refusal is not None:
            return refusal
        live = self._live_value_edit()
        base = (self._edit_base(len(self.edits) - 1)
                if live is not None else self.atoms)
        problem = self.pick_problem(base, self.picks)
        if problem is not None:
            return Outcome(refusal=problem)
        kind, now = measure(base, self.picks)
        return Outcome(info=SetPrompt(kind=kind, now=now,
                                      start=now if live is None else live.target))

    def move_prompt(self) -> Outcome:
        """The facts the `t` prompt is built from, or a refusal (D4). The
        prompt's own wording stays in the widget."""
        refusal = self._pair_refusal()
        if refusal is not None:
            return refusal
        if not self.group or not self.picks:
            return Outcome(refusal="ctrl+click the atoms to move, then click the "
                                   "atoms to move them away from")
        live = self._live_move_edit()
        return Outcome(info=MovePrompt(start=1.0 if live is None else live.target))

    def preview_value(self, target: float) -> Outcome:
        """`e`: preview the picked distance, angle or dihedral at `target`
        (D7).

        A new edit is computed on the composite the pane draws; on the live
        value edit it replaces the newest entry, recomputed from the geometry
        before it, never on top of itself -- so "was" names that geometry. A
        refused edit says why and changes nothing. An edit that makes a new
        bond is still previewed and still writable, with today's warning."""
        refusal = self._pair_refusal()
        if refusal is not None:
            return refusal
        live = self._live_value_edit()
        if live is not None:
            base = self._edit_base(len(self.edits) - 1)
            where = live.where
        else:
            base = self.atoms
            where = describe_point(geometry_shown(self.data_for(self.job), self.point)[1]) or "latest"
        problem = self.pick_problem(base, self.picks)
        if problem is not None:
            return Outcome(refusal=problem)
        try:
            result = geometry_edit.set_value(base, self.picks, target)
        except geometry_edit.EditError as error:
            return Outcome(refusal=str(error))
        edit = PendingEdit(
            job=self.job, base=base, picked=tuple(self.picks), target=target,
            result=result, action=geometry_edit.set_text(self.picks, result),
            where=where)
        if live is not None:
            self.edits[-1] = edit
        else:
            self.edits.append(edit)
        return self._previewed(result)

    def preview_move(self, distance: float) -> Outcome:
        """`t`: preview moving the group away from the picks by `distance` Å
        (D4). A new move is computed on the composite; on the live group move
        it replaces the newest entry, recomputed from the geometry before it.
        A refused move says why and changes nothing."""
        refusal = self._pair_refusal()
        if refusal is not None:
            return refusal
        live = self._live_move_edit()
        if live is not None:
            base = self._edit_base(len(self.edits) - 1)
            where = live.where
        else:
            base = self.atoms
            where = describe_point(geometry_shown(self.data_for(self.job), self.point)[1]) or "latest"
        try:
            result = geometry_edit.move_group(base, self.group, set(self.picks),
                                              distance=distance)
        except ValueError as error:
            return Outcome(refusal=str(error))
        edit = PendingEdit(
            job=self.job, base=base, picked=tuple(self.picks), target=distance,
            result=result, action=geometry_edit.move_text(self.group, self.picks, result),
            where=where, group=frozenset(self.group))
        if live is not None:
            self.edits[-1] = edit
        else:
            self.edits.append(edit)
        return self._previewed(result)

    def step(self, sign: float) -> Outcome:
        """`+`/`=`/`-`: step the live edit by one step (D1, D4, D7).

        A group move steps by GROUP_MOVE_STEP, and a step heading through zero
        goes one more step so the move lands on the other side. A value steps
        by NUDGE_STEP[its kind] from the live edit's target, measured on the
        geometry before it, and a dihedral wraps at ±180°. With no live edit
        the value starts at the composite's own, as a new edit would."""
        refusal = self._pair_refusal()
        if refusal is not None:
            return refusal
        live = self.live_edit
        if live is not None and live.group is not None:
            target = live.target + sign * GROUP_MOVE_STEP
            if abs(target) < 1e-9:
                target += sign * GROUP_MOVE_STEP
            return self.preview_move(target)
        base = (self._edit_base(len(self.edits) - 1)
                if live is not None else self.atoms)
        problem = self.pick_problem(base, self.picks)
        if problem is not None:
            return Outcome(refusal=problem)
        kind, now = measure(base, self.picks)
        target = live.target if live is not None else now
        target += sign * NUDGE_STEP[len(self.picks)]
        if kind == "dihedral":
            target = ((target + 180.0) % 360.0) - 180.0
        return self.preview_value(target)

    def _live_value_edit(self) -> PendingEdit | None:
        """The live edit when it is a value edit; a group move's `target` is
        the distance the group travels, not the picked value `e` sets (D4)."""
        edit = self.live_edit
        return edit if edit is not None and edit.group is None else None

    def _live_move_edit(self) -> PendingEdit | None:
        """The live edit when it is a group move."""
        edit = self.live_edit
        return edit if edit is not None and edit.group is not None else None

    def _previewed(self, result) -> Outcome:
        """The outcome of an edit that was just made: what changed, plus
        today's warning when the edit makes a new bond."""
        outcome = Outcome(changed=True)
        if result.new_bonds:
            bonds = ", ".join(f"{a}-{b} {d:.3f} Å" for a, b, d in result.new_bonds)
            outcome.warning = (f"the edit makes {len(result.new_bonds)} new bond(s): "
                               f"{bonds}; w still writes it")
        return outcome

    def _remember_group(self) -> None:
        """Remember the group now, so a later `[` can undo the `]`/`M` about
        to replace it exactly (D5)."""
        self._group_undo.append(self.group)

    def _recall_group(self) -> frozenset | None:
        """The group `[` restores: the last remembered one, or None when
        nothing is remembered and `[` peels the outer layer instead (D5)."""
        return self._group_undo.pop() if self._group_undo else None

    def _adjacency(self, bonds: list) -> list[list[int]]:
        """The bond graph of the atoms drawn now, from the bonds the widget
        hands in -- the bond cache stays with the widget (D2)."""
        n = len(self.atoms)
        return selection.adjacency(n, bonds)

    def grow(self, bonds: list) -> Outcome:
        """`]`: add one bond shell to the group, starting from the picks when
        it is empty (D5, D6). The replaced group is remembered so `[` undoes
        this exactly."""
        refusal = self._pair_refusal()
        if refusal is not None:
            return refusal
        base = self.group or frozenset(self.picks)
        if not base:
            return Outcome(refusal="pick an atom first (click it), or ctrl+click to start a group")
        self._remember_group()
        self.set_group(selection.grow(self._adjacency(bonds), base), keep_undo=True)
        return Outcome(changed=True)

    def molecule(self, bonds: list) -> Outcome:
        """`M`: the whole molecule(s) the group -- or the picks, when the group
        is empty -- sit in (D5, D6). The replaced group is remembered so `[`
        undoes this exactly."""
        refusal = self._pair_refusal()
        if refusal is not None:
            return refusal
        base = self.group or frozenset(self.picks)
        if not base:
            return Outcome(refusal="pick an atom first (click it), or ctrl+click to start a group")
        self._remember_group()
        self.set_group(selection.molecule(self._adjacency(bonds), base), keep_undo=True)
        return Outcome(changed=True)

    def shrink(self, bonds: list) -> Outcome:
        """`[`: undo the last `]`/`M`; with nothing to undo, take the group's
        outer layer off (D5)."""
        refusal = self._pair_refusal()
        if refusal is not None:
            return refusal
        remembered = self._recall_group()
        if remembered is not None:
            self.set_group(remembered, keep_undo=True)
            return Outcome(changed=True)
        if not self.group:
            return Outcome()
        self.set_group(selection.shrink(self._adjacency(bonds), self.group),
                       keep_undo=True)
        return Outcome(changed=True)

    def move_picks(self) -> Outcome:
        """`g`: move the picks into the group, or out when every one of them is
        already in it; either way the picks clear and the undo stack is
        cleared (D6)."""
        refusal = self._pair_refusal()
        if refusal is not None:
            return refusal
        picks = frozenset(self.picks)
        if not picks:
            return Outcome(refusal="pick atoms first (s, or click them)")
        if picks <= self.group:
            self.set_group(self.group - picks)
        else:
            self.set_group(self.group | picks)
        self.set_picks(())
        return Outcome(changed=True)

    def cycle_qm(self) -> Outcome:
        """`G`: toggle the group -- or the picks when there is no group --
        between the QM region and the environment of an ORCA multilayer job,
        as a pending change the pane draws and `w` writes (D5-D7).

        Every refusal says why and changes nothing; the `before` set is always
        the input's own `QMAtoms`, never the output's (D7)."""
        refusal = self._pair_refusal()
        if refusal is not None:
            return refusal
        job = self.job
        if job is None:
            return Outcome()
        if job.state.program != Program.ORCA:
            return Outcome(refusal=f"G changes an ORCA job's QM region; this is a "
                                   f"{job.state.program} job")
        try:
            text = job.inp_path.read_text(errors="replace")
        except OSError:
            text = ""
        found = qm_atoms(text)
        if found is None:
            return Outcome(refusal="this input has no QMAtoms list: G changes the QM "
                                   "region of a multilayer job")
        before = frozenset(found)
        shown = self.atoms_for(job, self.point)
        system = job.system_atoms()
        if system is not None and len(shown) < system:
            return Outcome(refusal=f"the pane shows {len(shown)} of the system's {system} "
                                   "atoms: pick a geometry of the whole system")
        target = self.group or frozenset(self.picks)
        if not target:
            return Outcome(refusal="pick atoms (click them) or build a group first")
        current = self.qm_change[1] if self.qm_change is not None else before
        after = current - target if target <= current else current | target
        if not after:
            return Outcome(refusal="the QM region would be empty")
        self.set_qm_change(None if after == before else (before, after))
        return Outcome(changed=True)

    def back_out(self, past_animation: bool = False) -> Outcome:
        """`escape`: back out one step, in the pane's own order (D1, D5-D7).

        The session's own steps come first -- the newest pending edit, then
        the pending QM-region change -- and it reports which one it took, or
        that it had none of its own. Removing an edit leaves the ones before
        it drawn and reports how many remain and whether the one now newest
        is live, which the pane words. `past_animation` says the
        widget's mode animation and its rocking, which stop at their place
        between the pending change and the picks, are behind us: only then do
        the picks clear, then the group. Each step is one escape; nothing
        changes when there is nothing left to back out of.

        The pair view's own order: escape with picks clears them and
        keeps the pair, and one with no picks leaves the pair. The pending
        edits and the QM-region change are not its steps, because it never
        drew them."""
        if self.pair is not None:
            if self.picks:
                self.set_picks(())
                return Outcome(changed=True, backed_out="picks")
            self.pair = None
            return Outcome(changed=True, shown_changed=True, backed_out="pair")
        if self.edits:
            self.edits.pop()
            return Outcome(changed=True, backed_out="edit",
                           info=EditsBackedOut(remaining=len(self.edits),
                                               newest_live=self.has_live_edit))
        if self.qm_change is not None:
            self.qm_change = None
            return Outcome(changed=True, backed_out="qm_change")
        if not past_animation:
            return Outcome()
        if self.picks:
            self.set_picks(())
            return Outcome(changed=True, backed_out="picks")
        if self.group:
            self.set_group(frozenset())
            return Outcome(changed=True, backed_out="group")
        return Outcome()

    def write_target(self) -> Outcome:
        """What `w` would write as a new job, or nothing when there is no
        change to write (D6, D10).

        The atoms are the composite (the newest edit's own), or the atoms of
        the geometry shown when only the QM region changes; the note names the
        job, the geometry's place on the path and each change, every edit's
        action oldest first, then the QM-region change; the picks and the
        group are the session's at the moment of `w`, which is what the
        written job is shown with. The prompts, the keywords and the core
        draft operation stay in the widget."""
        refusal = self._pair_refusal()
        if refusal is not None:
            return refusal
        edits = tuple(self.edits)
        change = self.qm_change
        if not edits and change is None:
            return Outcome()
        if edits:
            job = edits[0].job
            atoms = edits[-1].result.atoms
            where = edits[0].where
        else:
            job = self.job
            atoms, shown = geometry_shown(self.data_for(self.job), self.point)
            where = describe_point(shown) or "latest"
        picked, group = tuple(self.picks), self.group or None
        actions = [edit.action for edit in edits]
        if change is not None:
            actions.append(f"QMAtoms {len(change[0])} -> {len(change[1])}")
        return Outcome(info=DraftPlan(
            job=job, atoms=atoms,
            note=f"{job.label} · {where} · {' · '.join(actions)}",
            qm_atoms=None if change is None else change[1],
            picked=picked, group=group))

    def written(self) -> Outcome:
        """The plan `write_target` described has been written: the pending
        edits and the pending QM-region change are gone (D6, D10). The widget
        makes the draft through the core operation and reports it here; a
        refused write never reaches this."""
        refusal = self._pair_refusal()
        if refusal is not None:
            return refusal
        self.edits.clear()
        self.qm_change = None
        return Outcome(changed=True)
