"""How long the text pane waits between frames while something animates.

A text frame used to be paced for the pixel pane's cost. Measured on a 120x45
pane with synthetic molecules, building one costs about 5 ms at 30 atoms,
10 ms at 150, 20 ms at 600 and 30 ms at 2000, and a truecolour frame is about
12-27 KB, so cells can be redrawn far more often than an image can be sent.

`FramePacer` is told how long each frame took to build and answers the interval
to wait before the next one. It is pure and terminal-free -- no Textual, no
clock of its own -- so the rate is testable with plain numbers.

The rule: wait the longest of the ceiling's interval and the recent frame time
divided by the budget fraction, and never longer than the floor's interval.
Building a frame therefore takes at most about `BUDGET_FRACTION` of the time
between frames, which leaves the rest for Textual's compositing and the
terminal write, and the pane is never slower than the 10 frames a second it ran
at before.
"""
from __future__ import annotations

from collections import deque


class FramePacer:
    """The interval the text pane waits between animation frames."""

    # 24 frames a second. At a 120x45 pane a truecolour frame is about 12 KB
    # (30 atoms) to 27 KB (600), so 24 fps is roughly 0.3-0.7 MB/s while
    # turning -- what a good ssh link carries, and the point where braille
    # motion reads as continuous rather than as steps.
    CEILING_FPS = 24
    # 10 frames a second: the text pane's fixed rate before this pacer, and the
    # slowest it may ever run, so the change can only help.
    FLOOR_FPS = 10
    # Building a frame may take half the interval; the other half is left for
    # Textual's compositing and the terminal write, which are not timed.
    BUDGET_FRACTION = 0.5
    # Eight recent frames. A median over this window ignores one slow frame and
    # follows a sustained change within eight frames -- a third of a second at
    # the ceiling.
    WINDOW = 8

    def __init__(self) -> None:
        self._frames: deque[float] = deque(maxlen=self.WINDOW)

    def feed(self, seconds: float) -> None:
        """Record one frame's build time, in seconds."""
        self._frames.append(max(0.0, seconds))

    def interval(self) -> float:
        """The time to wait before the next frame, in seconds."""
        ceiling = 1.0 / self.CEILING_FPS
        if not self._frames:
            return ceiling
        # The median, not the mean: one slow frame among fast ones must not
        # drop the rate, while a sustained slowdown moves the median within a
        # window.
        recent = sorted(self._frames)[len(self._frames) // 2]
        floor = 1.0 / self.FLOOR_FPS
        return min(max(ceiling, recent / self.BUDGET_FRACTION), floor)
