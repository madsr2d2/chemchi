"""The geometry pane's frame budget, measured rather than asserted (#155 B1).

    HERDR_ENV=0 python tests/bench_geometry.py

Not a test: timing flakes on a shared machine, so no `TESTS` list runs this;
it stays a script. It imports the deterministic 133-atom fixture from
the shared fixtures module and prints, for text CPK and text vdW at 100x40
cells, the render + encode time in ms and the UTF-8 bytes of one full repaint
with the pane's background on every cell. Run it on both trees, same command,
and compare.
"""
import io
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from rich.console import Console  # noqa: E402

from orcamon.core.geometry import View  # noqa: E402
from orcamon.tui import geometry_text  # noqa: E402
from support.fixtures import geometry_fixture  # noqa: E402


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(int(round(c)) for c in rgb)

WIDTH, HEIGHT = 100, 40
REPEATS = 5


def encode(text, background) -> bytes:
    """One full repaint as the terminal receives it: the whole Text styled
    with the pane's background on every cell, printed in truecolour."""
    text.stylize("on %s" % _hex(background))
    stream = io.StringIO()
    Console(file=stream, color_system="truecolor", force_terminal=True,
            width=WIDTH, height=HEIGHT, highlight=False).print(text, end="")
    return stream.getvalue().encode("utf-8")


def text_case(atoms, representation):
    view = View(show_labels=False, representation=representation)
    best_ms, payload = None, None
    for _ in range(REPEATS):
        started = time.perf_counter()
        rendered = geometry_text.render(atoms, WIDTH, HEIGHT, view)
        payload = encode(rendered, view.background)
        elapsed = (time.perf_counter() - started) * 1000.0
        best_ms = elapsed if best_ms is None else min(best_ms, elapsed)
    return best_ms, len(payload)


def main():
    atoms = geometry_fixture()
    print(f"fixture: {len(atoms)} atoms "
          f"({sum(1 for atom in atoms if atom[0] == 'H')} H), "
          f"{WIDTH}x{HEIGHT} cells")
    for representation in ("cpk", "vdw"):
        ms, size = text_case(atoms, representation)
        print(f"text {representation:9s}: {ms:6.1f} ms render+encode, "
              f"{size / 1024.0:5.1f} KB per full repaint")


if __name__ == "__main__":
    main()
