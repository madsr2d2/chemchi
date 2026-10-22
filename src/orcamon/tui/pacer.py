"""How long the geometry pane waits between frames while something animates.

A frame used to be weighed against sending a whole image: the pixel path
this replaced paid a PNG's quantisation and a Kitty transmit per frame.
Measured while it existed, on a 120x45 pane with synthetic molecules,
building a text frame costs about 5 ms at 30 atoms, 10 ms at 150, 20 ms at
600 and 30 ms at 2000, and a 256-colour frame is about 12-27 KB, so cells can
be redrawn far more often than an image could be sent.

`FramePacer` is told how long each frame took to build and answers the interval
to wait before the next one. It is pure and terminal-free -- no Textual, no
clock of its own -- so the rate is testable with plain numbers.

The rule: wait the longest of the ceiling's interval and the recent frame time
divided by the budget fraction, and never longer than the floor's interval.
Building a frame therefore takes at most about `BUDGET_FRACTION` of the time
between frames, which leaves the rest for Textual's compositing and the
terminal write, and the pane is never slower than the 10 frames a second it ran
at before.

The build is not the only thing that can be behind. Textual writes each frame
into a 30-deep terminal writer queue whose `put` blocks when it is full, so on a
link that cannot carry the frames the UI thread itself blocks behind the
backlog. `backlog` records the depth of that queue before each paced frame: a
queued frame multiplies the wire interval by `WIRE_GROW`, a drained one by
`WIRE_SHRINK`, held between the ceiling and `WIRE_MAX_S`. The interval is the
longer of the build rule and the wire interval, so a fast local terminal that
never queues keeps 24 frames a second while a slow link settles at the rate it
can carry -- down to one frame a second, never slower, so the pane still turns.
"""
from __future__ import annotations

from collections import deque


class FramePacer:
    """The interval the text pane waits between animation frames."""

    # 24 frames a second. At a 120x45 pane a 256-colour frame is about 12 KB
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
    # One queued frame among eight drained ones leaves the ceiling in place,
    # and 12 drained frames bring a one-second interval back to it.
    WIRE_GROW = 1.5
    WIRE_SHRINK = 0.75
    # The slowest the wire may make the pane: one frame a second still turns.
    WIRE_MAX_S = 1.0

    def __init__(self) -> None:
        self._frames: deque[float] = deque(maxlen=self.WINDOW)
        # The wire's own interval, in seconds, from the queue depth seen
        # before each frame. It starts at the ceiling, where a terminal that
        # never queues leaves it.
        self._wire = 1.0 / self.CEILING_FPS

    def feed(self, seconds: float) -> None:
        """Record one frame's build time, in seconds."""
        self._frames.append(max(0.0, seconds))

    def backlog(self, depth: int) -> None:
        """Record the terminal writer queue's depth before a frame.

        A non-empty queue means the terminal is behind, so the wire interval
        grows; a drained one means it has caught up, so the interval shrinks
        toward the ceiling. It is capped at `WIRE_MAX_S`, a link that carries
        one frame a second still turns, and never falls below the ceiling.
        """
        ceiling = 1.0 / self.CEILING_FPS
        if depth > 0:
            self._wire = min(self.WIRE_MAX_S, self._wire * self.WIRE_GROW)
        else:
            self._wire = max(ceiling, self._wire * self.WIRE_SHRINK)

    def interval(self) -> float:
        """The time to wait before the next frame, in seconds."""
        ceiling = 1.0 / self.CEILING_FPS
        build = ceiling
        if self._frames:
            # The median, not the mean: one slow frame among fast ones must not
            # drop the rate, while a sustained slowdown moves the median within
            # a window.
            recent = sorted(self._frames)[len(self._frames) // 2]
            floor = 1.0 / self.FLOOR_FPS
            build = min(max(ceiling, recent / self.BUDGET_FRACTION), floor)
        # The build's own floor is 10 fps; only the wire may go below it.
        return max(build, self._wire)
