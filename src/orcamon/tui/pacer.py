"""How long the geometry pane waits between frames while something animates.

`FramePacer` is told how long each frame took to build and answers the
interval to wait before the next one. It is pure and terminal-free -- no
Textual, no clock of its own -- so the rate is testable with plain numbers.
The build rule, the wire interval and the rates are ADR-0047's.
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
    # A depth of two means the wire is behind: the frame before last has still
    # not reached the terminal. A depth of one is the frame the writer thread
    # is sending, which every frame shows for a moment, so it is not congestion
    # and must not slow the pane.
    WIRE_DEPTH = 2
    # Eight queued frames take the interval to the cap, and every drained frame
    # halves it, so a wire that fell behind for a moment is back at the ceiling
    # in three drained frames. The old 1.5 / 0.75 pair took twelve, which held
    # the pane in a sawtooth: a second of near-still rotation, then a slow
    # recovery, over and over.
    WIRE_GROW = 1.25
    WIRE_SHRINK = 0.5
    # The slowest the wire may make the pane: four frames a second still reads
    # as a slow turn rather than as a stop.
    WIRE_MAX_S = 0.25
    # A longer gap between paced frames is an idle pane, and its terminal has
    # had time to draw everything it was given: the next burst starts from the
    # ceiling instead of waiting out the interval the last one left.
    IDLE_S = 0.5

    def __init__(self) -> None:
        self._frames: deque[float] = deque(maxlen=self.WINDOW)
        # The wire's own interval, in seconds, from the queue depth seen
        # before each frame. It starts at the ceiling, where a terminal that
        # never queues leaves it.
        self._wire = 1.0 / self.CEILING_FPS

    def feed(self, seconds: float) -> None:
        """Record one frame's build time, in seconds."""
        self._frames.append(max(0.0, seconds))

    def backlog(self, depth: int, idle: float = 0.0) -> None:
        """Record the terminal writer queue's depth before a frame.

        `idle` is how long the pane went between the previous paced frame and
        this one. After `IDLE_S` the wire has drawn everything it was given, so
        the interval starts again from the ceiling.

        Two or more queued frames mean the terminal is behind, so the wire
        interval grows; a drained queue -- or the single frame the writer is
        sending -- means it is keeping up, so the interval shrinks toward the
        ceiling. It is capped at `WIRE_MAX_S`, and never falls below the
        ceiling.
        """
        ceiling = 1.0 / self.CEILING_FPS
        if idle >= self.IDLE_S:
            self._wire = ceiling
        elif depth >= self.WIRE_DEPTH:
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
