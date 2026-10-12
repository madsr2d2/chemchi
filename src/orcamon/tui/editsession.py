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

from ..core.job import Job


@dataclass
class Outcome:
    """What one edit-session operation did, as a value (D12).

    The caller redraws when something changed and turns a refusal or a
    warning into a notification with the pane's own wording; the session
    never notifies and never touches the screen.
    """

    job_changed: bool = False
    shown_changed: bool = False


class EditSession:
    """The geometry pane's edit session: the shown job and point, and the
    edit state and rules built on them."""

    def __init__(self) -> None:
        # The job and path point the pane is asked to show. `point` is the
        # core's path point (a cycle, step or scan entry), or None for the
        # job's own latest geometry.
        self.job: Job | None = None
        self.point = None

    def show(self, job: Job | None, point) -> Outcome:
        """Record the job and point the pane is asked to show (D5).

        Reports whether the job changed and whether what is shown changed --
        a new job, or another point of the same job. Showing the same pair
        again is the periodic refresh, and reports neither.
        """
        job_changed = job is not self.job
        shown_changed = job_changed or point is not self.point
        self.job = job
        self.point = point
        return Outcome(job_changed=job_changed, shown_changed=shown_changed)
