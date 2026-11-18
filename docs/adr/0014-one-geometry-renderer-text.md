# One geometry renderer: text

chemchi draws a molecule one way: as text, `tui/geometry_text.py` -- depth-ordered braille dots and filled `●` atoms in 256 colours. The pixel path is gone whole: the rasteriser (`raster.py`), its PNG wrapper (`geometry_render.py`), the Kitty transport (`kitty.py`), the pixel pane widget, the graphics chooser (`graphics_probe.py`), the `--graphics` option, the `P` toggle and the `images` extra (numpy and Pillow). `P` is left unbound and no setting replaces it, so the pane starts text on every terminal.

The pane is the faster of the two renderers and the one that fits the person the tool is for: an ssh session, tmux, a slow link. Measured before the deletion, with the then-current `tests/bench_geometry.py` (which still had its pixel case), on its 133-atom fixture at 100x40 cells for text and 1000x800 px for pixels (best of five for text, median of five for pixels). The figures are the record of that measurement; today's script keeps only the text cases:

| representation | text (render + encode) | pixel (render only) |
| --- | --- | --- |
| cpk | 15.7 ms, 21.6 KB per repaint | 92.2 ms |
| vdw | 32.8 ms, 22.9 KB per repaint | 82.9 ms |

The pixel figures exclude the 256-colour quantisation, the base64 of the payload and the Kitty transmit every pixel frame also paid, and the pane re-sent its image every 20 frames to heal a scrolled region, so "3-5 times slower" is the conservative reading. The pixel pane's only remaining purpose was a file to show a person, and that is now the text snapshot's job.

## The deliberate no-fallback decision

UTF-8 braille, `●` and 256 colours are the rendering. There is no ASCII or `#` alphabet and no runtime encoding check. `textual>=8` is already required, so a terminal that cannot draw the pane is not a terminal this tool targets; a second cell alphabet would double the drawing rules the deletion exists to remove.

## `snapshot` is a text snapshot

Same command name and job argument. With no output flag the structure goes to standard output, and `-o`/`--output` saves it to a file with a one-line summary on standard output; `-o` is no longer required. Size is in cells (`--size COLSxROWS`, default `100x40`), with a cap of 256 cells a side -- about the dot count, since a frame is 2x4 dots per cell -- so a huge size is a usage error rather than a `MemoryError`. Colour is 256-colour ANSI only when standard output is a terminal; with `-o`, or when it is redirected, the bytes are plain braille, dots and numbers with no SGR sequence, so a saved structure is greppable and diff-able. Every view flag survives: `--representation`, `--size`, `--elev`, `--azim`, `--no-labels`, `--no-fog`, `--see-through`, `--mode`/`--phase`, `--distances` and `--point`. The renderer is the `tui` extra, imported lazily inside the handler as `images` was, and its refusal is the install line.

Distance labels, the one drawing rule the text pane lacked, are ported from the pixel renderer: for each bond-length pair whose ends are visible QM atoms, `f"{distance:.2f}"` centred on the projected midpoint (the number straddles the midpoint cell, as the pixel renderer's `anchor="mm"` did), in the shared distance colour, drawn between the labels and the picks so a pick's number still wins its cell. A pair hidden behind a nearer atom is not labelled. `show_distances` stays a `View` field reached only through the command; there is no new TUI key.

## The dependency removal

`images` is gone from the package metadata, and no module of the pane imports numpy or Pillow. Installing chemchi with `tui` no longer pulls a scientific stack for a pane that was removed (amended 2026-11-16, below).

## Rejected

Keeping a second renderer "just for pictures": a rasteriser under another name is the same second set of drawing rules. A fallback alphabet for older terminals: it doubles the rules again. Probing the terminal and degrading with a note: the pane is text everywhere, so there is nothing to probe. Sixel or iTerm2 inline images, a web or browser viewer, and a new TUI key for distances are all out of scope.

## Amended 2026-11-16: RDKit is a dependency

This file said "The core and the CLI remain standard library only". That tier
is gone: RDKit is a declared dependency, installed with the package, and the
core and the CLI may import it (ADR 0058). The `tui` extra still carries only
Textual and its plotting packages, imported lazily inside the handler as
before, and `images` stays out of the metadata.
