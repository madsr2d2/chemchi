# The text pane's frame pacer weighs a text frame, not an image

`FramePacer` is told how long each text frame took to build and answers how
long to wait before the next. It is pure and terminal-free, so the rate is
tested with plain numbers. The interval is the longest of the ceiling's
interval and the recent frame time divided by `BUDGET_FRACTION`, and never
longer than the floor's; building a frame then takes about `BUDGET_FRACTION`
of the time between frames, leaving the rest for Textual's compositing and the
terminal write. The build rule never runs the pane below 10 frames a second
(`FLOOR_FPS`); only the wire interval may take it to four (`WIRE_MAX_S`).

Text frames are cheap where the pixel path this replaced was not: measured on
a 120x45 pane with synthetic molecules, building one costs about 5 ms at 30
atoms, 10 ms at 150, 20 ms at 600 and 30 ms at 2000, and a 256-colour frame is
about 12-27 KB. A frame was once weighed against sending a whole image, whose
PNG quantisation and Kitty transmit could not keep up; cells can be redrawn far
more often than an image could be sent (ADR-0014 records the renderer
comparison).

Textual writes each frame into a 30-deep terminal writer queue whose `put`
blocks when full, so a link that cannot carry the frames blocks the UI thread
behind the backlog. `backlog` records the queue's depth before each paced
frame: two frames deep multiplies the wire interval by `WIRE_GROW`, a drained
one by `WIRE_SHRINK`, held between the ceiling and `WIRE_MAX_S`. The wait is
the longer of the build rule and the wire interval.

Growing is slow and recovering is quick on purpose. A 1.5/0.75 pair with a
one-second cap is a ratchet rather than a governor: one brief hitch took the
pane to a frame a second, and a dozen drained frames were needed to bring it
back, so a held key on a marginal link froze and recovered over and over.
`IDLE_S` forgets the wire after a gap between frames, so a burst that ended
while the link was behind does not leave its long interval for the next
burst's first press to wait out.

Rejected: pacing by the wire alone (a local terminal then waits for a link it
does not have); a fixed 60 frames a second without wire pacing (a slow link
queues and blocks); a 24 frames a second ceiling (causes 3:2 pulldown judder
on 60 Hz displays and beat aliasing with ~30 Hz OS key repeat); ratcheting
down fast and up slowly (the measured freeze above).
