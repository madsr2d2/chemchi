"""The text pane's wire, pacing and repaint economy: its colour runs,
the captured frame budget and the cells it rewrites."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    check,
    run_script,
    suite_tmpdir,
)
from support.fixtures import (
    DONE,
    MODE_FREQS,
    MODE_VECTORS,
    _CONVERGED,
    _OPT_FREQ,
    _atoms_job,
    _freqs,
    _normal_modes,
    _opt,
    _water_job,
    geometry_fixture,
    run_chemchi,
    tone_ramp,
)

def _frame_counter(pane):
    """Count a pane's frames by wrapping its `render` on the instance.

    Frame rate is a repaint-economy invariant that no public observable
    exposes, so this pins the rate itself, not how the pane produces it.
    Returns the list the wrapper appends `view().azim` to at each render."""
    frames = []
    original = pane.render

    def render():
        frames.append(pane.view().azim)
        return original()

    pane.render = render
    return frames


def _capture_app(pane, color_system="truecolor"):
    """An app with `pane` as its only widget and a driver that records bytes.

    Pins `constants.COLOR_SYSTEM` at construction so tests exercise either
    truecolour (`38;2;R;G;B`) or fixed 256-colour (`38;5;N`, `16..255`)
    deterministically regardless of the outer terminal's `TERM`/`COLORTERM`."""
    from textual import constants
    from textual.app import App
    from textual.drivers.headless_driver import HeadlessDriver

    pane.id = "geometry"

    class CaptureDriver(HeadlessDriver):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.data: list[str] = []

        @property
        def is_headless(self):
            return False

        def write(self, data):
            self.data.append(data)

        def flush(self):
            pass

    class PaneApp(App):
        def __init__(self):
            super().__init__()
            # The class attribute is overwritten by `App.__init__`; the
            # instance's is what `_build_driver` reads.
            self.driver_class = CaptureDriver

        def compose(self):
            yield pane

    # `App.__init__` builds its console from this constant, so pinning it
    # here, at construction, is the seam; the previous value is restored so
    # the pin covers these tests and no other.
    previous = constants.COLOR_SYSTEM
    constants.COLOR_SYSTEM = color_system
    try:
        return PaneApp()
    finally:
        constants.COLOR_SYSTEM = previous


def _capture_job(root, name, atoms):
    """A finished single-point job whose newest geometry is exactly `atoms`,
    without parsing a log (the pane only reads its state)."""
    from chemchi.core.job import Job
    from chemchi.core.parser import GeometryPoint

    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "job.inp").write_text(
        "! r2SCAN-3c\n* xyz 0 1\n"
        + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in atoms) + "*\n")
    job = Job(d, name, root)
    job.state.points = [GeometryPoint(None, 1, atoms=atoms)]
    job.state.atoms = atoms
    job.state.start_atoms = atoms
    return job


class _Terminal:
    """The smallest terminal the text pane's stream needs: what each cell
    shows, its foreground, and its background.

    It handles cursor moves (`ESC[row;colH`), SGR foreground, background and
    reset, and text; an untouched cell keeps the terminal's default colours.
    Everything else the stream carries -- mouse modes, the OSC terminal
    theme -- changes nothing a cell can show. Textual paints the pane's
    background on every cell, and a span that writes only a foreground
    leaves the cell on the terminal's default background, so the background
    is part of what a replay has to see (#184)."""

    def __init__(self, width, height, default_fg, default_bg=(0, 0, 0)):
        self.width, self.height = width, height
        self.default_fg = tuple(default_fg)
        self.default_bg = tuple(default_bg)
        self.chars = [[" "] * width for _ in range(height)]
        self.colours = [[self.default_fg] * width for _ in range(height)]
        self.background = [[self.default_bg] * width for _ in range(height)]
        self.row = self.col = 0
        self.current = self.default_fg
        self.current_bg = self.default_bg

    def feed(self, data: str) -> None:
        from rich._palettes import EIGHT_BIT_PALETTE

        i, end = 0, len(data)
        while i < end:
            ch = data[i]
            if ch == "\x1b":
                nxt = data[i + 1] if i + 1 < end else ""
                if nxt == "[":
                    j = i + 2
                    while j < end and not ("\x40" <= data[j] <= "\x7e"):
                        j += 1
                    self._csi(data[i + 2:j + 1], EIGHT_BIT_PALETTE)
                    i = j + 1
                elif nxt == "]":
                    j = data.find("\x07", i + 2)
                    i = end if j < 0 else j + 1
                else:
                    i += 2
                continue
            if ch == "\r":
                self.col = 0
            elif ch == "\n":
                self.row = min(self.height - 1, self.row + 1)
            elif 0 <= self.row < self.height and 0 <= self.col < self.width:
                self.chars[self.row][self.col] = ch
                self.colours[self.row][self.col] = self.current
                self.background[self.row][self.col] = self.current_bg
                self.col += 1
            i += 1

    def _csi(self, body: str, palette) -> None:  # noqa: C901, PLR0912
        if not body or body[0] == "?":
            return
        final, params = body[-1], body[:-1]
        if final == "J":
            self.chars = [[" "] * self.width for _ in range(self.height)]
            return
        if final in "Hf":
            parts = [part or "1" for part in params.split(";")] if params else ["1", "1"]
            self.row = max(0, min(self.height - 1, int(parts[0]) - 1))
            self.col = max(0, min(self.width - 1, int(parts[1] if len(parts) > 1 else "1") - 1))
            return
        if final != "m":
            return
        codes = [int(part) if part else 0 for part in params.split(";")] or [0]
        k = 0
        while k < len(codes):
            code = codes[k]
            if code == 0:
                self.current = self.default_fg
                self.current_bg = self.default_bg
            elif code == 39:
                self.current = self.default_fg
            elif code == 49:
                self.current_bg = self.default_bg
            elif code == 38 and k + 1 < len(codes):
                if codes[k + 1] == 5 and k + 2 < len(codes):
                    self.current = tuple(palette[codes[k + 2]])
                    k += 2
                elif codes[k + 1] == 2 and k + 4 < len(codes):
                    self.current = tuple(codes[k + 2:k + 5])
                    k += 4
            elif code == 48 and k + 1 < len(codes):
                if codes[k + 1] == 5 and k + 2 < len(codes):
                    self.current_bg = tuple(palette[codes[k + 2]])
                    k += 2
                elif codes[k + 1] == 2 and k + 4 < len(codes):
                    self.current_bg = tuple(codes[k + 2:k + 5])
                    k += 4
            elif code == 58 and k + 1 < len(codes):
                k += 2 if codes[k + 1] == 5 else 4
            k += 1


def _frame_rows(pane):
    """A fresh render of the pane's current view and size, as cells."""
    from chemchi.shared import geometry_text

    size = pane.content_size
    atoms = pane._atoms
    if not atoms or size.width <= 0 or size.height <= 0:
        return None
    atoms = pane._apply_mode(atoms, pane.session.job)
    view = pane.view()
    orders, _label = pane._orders_for(pane.session.job, pane.session.point)
    frame = geometry_text.render_dots(
        atoms, size.width, size.height, view,
        pane.session.qm_region(pane.session.job), pane._bonds_for(atoms),
        orders, dot_aspect=pane._dot_aspect())
    return None if frame is None else frame.cells()


def _expected_cell(cell, default_fg):
    ch, style = cell
    colour = getattr(style, "color", None) if style is not None else None
    if colour is None or colour.triplet is None:
        return ch, tuple(default_fg)
    return ch, tuple(colour.triplet)


def _terminal_matches(app, terminal, driver):
    """Replay every byte recorded so far and compare the pane's cells.

    A cell matches when the terminal shows the character, the foreground and
    the background a fresh render of the pane's current view gives it. The
    background is the pane's own (`background_colors`), which the full paint
    sets on every cell; a span that leaves a cell on the terminal's default
    background is a stale background (#184)."""
    from textual.color import Color

    terminal.feed("".join(driver.data))
    pane = app.query_one("#geometry")
    default_fg = tuple(Color.parse(app.theme_variables["foreground"]).rgb)
    background = tuple(pane.background_colors[1].rgb)
    rows = _frame_rows(pane)
    if rows is None:
        return True, "the pane draws nothing"
    wrong = []
    for y, row in enumerate(rows):
        for x, cell in enumerate(row):
            ch, fg = _expected_cell(cell, default_fg)
            if (terminal.chars[y][x] != ch or terminal.colours[y][x] != fg
                    or terminal.background[y][x] != background):
                wrong.append((x, y, terminal.chars[y][x], ch,
                              terminal.colours[y][x], fg,
                              terminal.background[y][x], background))
    return not wrong, (f"{len(wrong)} wrong; first {wrong[:3]}" if wrong else "")


def _non_space_foregrounds(data: str):  # noqa: C901, PLR0912
    """`(character, kind, value)` for every non-space character written,
    where `kind` is `"5"` for a 256-colour foreground, `"2"` for truecolour
    and `None` for none. Cursor moves and resets change no character."""
    colour = None
    i, end = 0, len(data)
    while i < end:
        if data[i] == "\x1b":
            nxt = data[i + 1] if i + 1 < end else ""
            if nxt == "[":
                j = i + 2
                while j < end and not ("\x40" <= data[j] <= "\x7e"):
                    j += 1
                body, final = data[i + 2:j], data[j] if j < end else ""
                if final == "m":
                    codes = [int(part) if part else 0 for part in body.split(";")]
                    k = 0
                    while k < len(codes):
                        code = codes[k]
                        if code in (0, 39):
                            colour = None
                        elif code == 38 and k + 1 < len(codes) and codes[k + 1] == 5:
                            colour = ("5", codes[k + 2])
                            k += 2
                        elif code == 38 and k + 1 < len(codes) and codes[k + 1] == 2:
                            colour = ("2", tuple(codes[k + 2:k + 5]))
                            k += 4
                        elif code in (48, 58):
                            k += 2 if k + 1 < len(codes) and codes[k + 1] == 5 else 4
                        k += 1
                i = j + 1
            elif nxt == "]":
                j = data.find("\x07", i + 2)
                i = end if j < 0 else j + 1
            else:
                i += 2
            continue
        if data[i] not in " \n\r":
            yield data[i], (colour if colour is not None else (None, None))
        i += 1


def test_the_wire_backlog_reader_answers_the_writers_queue_depth():
    print("\n#179: the pane reads Textual's terminal writer queue depth, and 0 "
          "when there is no queue to read")
    from pathlib import Path

    from chemchi.tui.app import _driver_backlog

    class Queue:
        def __init__(self, depth=None, error=None):
            self.depth, self.error = depth, error

        def qsize(self):
            if self.error is not None:
                raise self.error
            return self.depth

    class Thread:
        def __init__(self, queue):
            if queue is not None:
                self._queue = queue

    class Driver:
        def __init__(self, thread=None):
            if thread is not None:
                self._writer_thread = thread

    check("a stand-in driver's queue size is answered",
          _driver_backlog(Driver(Thread(Queue(3)))) == 3,
          f"{_driver_backlog(Driver(Thread(Queue(3))))}")
    check("a driver with no writer thread answers 0",
          _driver_backlog(Driver()) == 0, f"{_driver_backlog(Driver())}")
    check("a thread with no queue answers 0",
          _driver_backlog(Driver(Thread(None))) == 0,
          f"{_driver_backlog(Driver(Thread(None)))}")
    check("a qsize that raises answers 0",
          _driver_backlog(Driver(Thread(Queue(error=RuntimeError("gone"))))) == 0,
          f"{_driver_backlog(Driver(Thread(Queue(error=RuntimeError('gone')))))}")
    check("anything at all answers 0 rather than raise",
          _driver_backlog(object()) == 0, f"{_driver_backlog(object())}")

    source = (Path(__file__).parent.parent / "src" / "chemchi" / "tui"
              / "app.py").read_text()
    check("the writer queue is read in exactly one place",
          source.count("_writer_thread") == 1, f"{source.count('_writer_thread')}")


def test_the_tui_starts_one_text_pane():
    print("\nthe TUI has one geometry pane, text; --graphics and P are gone")
    import asyncio
    import inspect
    import tempfile
    from pathlib import Path

    from chemchi.tui import app as tui_app

    check("the pixel widget and the graphics chooser are gone",
          not hasattr(tui_app, "KittyGeometryImage")
          and not hasattr(tui_app, "graphics_probe"))
    check("MonitorApp takes no graphics argument",
          "graphics" not in inspect.signature(tui_app.MonitorApp.__init__).parameters)
    check("the images-extra hint is gone from the app",
          "images extra" not in inspect.getsource(tui_app.MonitorApp))
    check("no binding or key-panel row names the toggle",
          not any(action == "toggle_graphics"
                  for _key, action, _text in tui_app.MonitorApp.BINDINGS)
          and not any(action == "toggle_graphics"
                      for group in tui_app.KEY_PANEL.values()
                      for _keys, actions, _text in group for action in actions))
    check("P is unbound in the app and in the geometry pane",
          all(key != "P" for key, _action, _text in tui_app.MonitorApp.BINDINGS)
          and all(key != "P" for key, _action, _text in tui_app.GEOMETRY_BINDINGS))

    code, out, err = run_chemchi(["tui", "--graphics", "text"])
    check("--graphics text is refused by the parser, so a stale script fails once",
          code == 2 and "unrecognized arguments: --graphics" in err,
          f"{code} {err!r}")
    code, out, err = run_chemchi(["tui", "--help"])
    check("and the help no longer lists --graphics",
          code == 0 and "--graphics" not in out, f"{out!r}")

    with tempfile.TemporaryDirectory() as tmp:
        async def drive():
            from chemchi.tui.app import MonitorApp, TextGeometry
            app = MonitorApp(Path(tmp), liveness="mtime", notify_mode="off")
            async with app.run_test(size=(120, 40)):
                geometry = app.query_one("#geometry")
                check("the composed pane is the text pane",
                      isinstance(geometry, TextGeometry), f"{type(geometry)}")
                check("the pane's border names the view and no backend",
                      "text" not in geometry.border_title
                      and "kitty" not in geometry.border_title
                      and geometry.border_title.startswith("geometry ("),
                      f"{geometry.border_title!r}")
        asyncio.run(drive())

    from chemchi.shared import geometry_text

    water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]
    text = geometry_text.render(water, 20, 10).plain
    rows = text.split("\n")
    check("water in 20x10: all three atoms labelled with their numbers, braille between them",
          len(rows) == 10 and all(len(r) == 20 for r in rows)
          and all(text.count(str(i)) == 1 for i in range(3))
          and any(0x2800 < ord(c) <= 0x28FF for c in text), repr(text))
    bare = geometry_text.render(water, 20, 10, geometry_text.View(show_labels=False)).plain
    frame = geometry_text.render_dots(water, 20, 10, geometry_text.View(show_labels=False))
    check("labels off: every atom is an outline ring, so no symbol is written and "
          "each atom owns a run of braille dots",
          not any(c.isalpha() for c in bare)
          and all(sum(1 for k in range(len(frame.owner))
                      if frame.owner[k] == i and frame.ink[k]) >= 8
                  for i in range(len(water)))
          and any(0x2800 < ord(c) <= 0x28FF for c in bare), repr(bare))
    check("H-H is never a bond", sorted(geometry_text.bonds(water)) == [(0, 1), (0, 2)],
          f"{geometry_text.bonds(water)}")


def test_the_text_pane_draws_with_the_cells_dot_aspect():
    print("\nthe text pane reads the terminal's cell and hands its dot aspect "
          "to the render")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.shared import geometry_text
    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(120, 40)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while ((not app.jobs or not all(job.status_known for job in app.jobs)
                    or pane.session.job is None or pane._pick_map is None)
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            seen = []
            real = geometry_text.render_dots

            def recording(*args, **kwargs):
                seen.append(kwargs.get("dot_aspect"))
                return real(*args, **kwargs)

            async def until(cond, seconds=5):
                end = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < end:
                    await pilot.pause(0.02)
                return cond()

            geometry_text.render_dots = recording
            try:
                pane.cell_pixels = lambda: (10, 24)
                pane._input.request()
                await until(lambda: any(aspect is not None for aspect in seen))
                check("a 10x24 cell is handed to the render as (10 / 2) / (24 / 4)",
                      seen and abs(seen[-1] - (10 / 2) / (24 / 4)) < 1e-12,
                      f"{seen[-1:]}")
                before = len(seen)
                pane.cell_pixels = lambda: None
                pane._input.request()
                await until(lambda: len(seen) > before)
                check("with no cell size the render is handed 1.0",
                      seen[-1] == 1.0, f"{seen[-1]}")
            finally:
                geometry_text.render_dots = real

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _atoms_job(root, "one", [("C", 0.0, 0.0, 0.0)])
        asyncio.run(drive(root))


def test_the_text_pane_rocks_and_animates_at_the_pacers_rate():  # noqa: PLR0915
    print("\nthe text pane rocks and animates at up to the pacer's ceiling, "
          "slower when a frame costs more (#167)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.shared import geometry_text
    from chemchi.tui.app import MonitorApp
    from chemchi.tui.pacer import FramePacer

    def rate(frames, since, seconds):
        return (len(frames) - since) / seconds

    async def quiet(pilot, frames):
        """Frames drawn between 0.3 s and 0.8 s after the animation stopped."""
        await pilot.pause(0.3)
        mark = len(frames)
        await pilot.pause(0.5)
        return len(frames) - mark

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(140, 45)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while ((not app.jobs or not all(job.status_known for job in app.jobs)
                    or pane.session.job is None) and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            pane.focus()
            await pilot.pause(0.1)
            frames = _frame_counter(pane)

            await pilot.press("o")
            since = len(frames)
            await pilot.pause(2.0)
            rocking = rate(frames, since, 2.0)
            check("rocking draws at least 15 frames a second", rocking >= 15,
                  f"{rocking:.1f}")

            original = geometry_text.render_dots

            def slow(*args, **kwargs):
                _time.sleep(0.040)
                return original(*args, **kwargs)

            geometry_text.render_dots = slow
            since = len(frames)
            await pilot.pause(2.0)
            slow_rate = rate(frames, since, 2.0)
            check("40 ms builds hold the pane to no more than 16 frames a second",
                  slow_rate <= 16, f"{slow_rate:.1f}")
            # Under the pilot, the untimed work of each frame (compositing, the
            # headless write) costs about as much as a 40 ms build, so the
            # frame count alone cannot tell whether the pane feeds its pacer:
            # a pane that never fed it measured 12 frames a second, a fed one
            # 11. The pane's own `pacer` answers what the pane will wait.
            slowed = pane.pacer.interval()
            check("40 ms builds make the pane's pacer wait about twice that",
                  slowed >= 0.075, f"{slowed:.3f}")
            geometry_text.render_dots = original
            since = len(frames)
            await pilot.pause(2.0)
            recovered = rate(frames, since, 2.0)
            check("with cheap frames again, rocking is back to at least 15 a second",
                  recovered >= 15, f"{recovered:.1f}")
            cheap = pane.pacer.interval()
            check("and the pacer is back at the ceiling's interval",
                  cheap <= 1.0 / FramePacer.CEILING_FPS + 1e-9, f"{cheap:.4f}")

            await pilot.press("o")
            drawn = await quiet(pilot, frames)
            check("o leaves no frame drawn after the rock stopped", drawn == 0,
                  f"{drawn}")

            await pilot.press("i")
            await pilot.press("o")
            await pilot.pause(0.3)
            since = len(frames)
            await pilot.pause(2.0)
            both = rate(frames, since, 2.0)
            check("a mode and the rock together draw no more than one tick per "
                  "ceiling interval (not one per animation)",
                  both <= FramePacer.CEILING_FPS * 1.15, f"{both:.1f}")
            await pilot.press("escape")
            drawn = await quiet(pilot, frames)
            check("escape stops the mode and the rock and draws nothing after",
                  drawn == 0, f"{drawn}")

            await pilot.press("i")
            await pilot.pause(0.3)
            await pilot.press("i")
            drawn = await quiet(pilot, frames)
            check("the i cycle's end stops the mode and draws nothing after",
                  drawn == 0, f"{drawn}")


    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        job_dir = root / "modes_all"
        job_dir.mkdir()
        (job_dir / "job.inp").write_text(_OPT_FREQ)
        (job_dir / "job.out").write_text(
            _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
            + _freqs(MODE_FREQS) + _normal_modes(MODE_VECTORS) + DONE + "\n")
        asyncio.run(drive(root))


def test_a_held_arrow_key_turns_the_text_pane_at_the_pacers_rate():
    print("\na held arrow key turns the text pane at the pacer's rate, not every "
          "0.12 s (#168)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import ROTATE_STEP_DEG, MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(140, 45)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while ((not app.jobs or not all(job.status_known for job in app.jobs)
                    or pane.session.job is None) and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            pane.focus()
            await pilot.pause(0.1)
            frames = _frame_counter(pane)
            start = pane.azim
            # A key repeat of 30 a second. `pilot.press` takes about 0.1 s a
            # key, so it cannot stand in for the repeat.
            for _ in range(30):
                pane.action_rotate_left()
                await asyncio.sleep(1 / 30)
            await pilot.pause(0.3)
            # At the ceiling's 1/24 s the burst is about 24 frames. A throttle
            # that restarts its trailing timer at every press fires on every
            # second one, 15 frames of two steps each; the 0.12 s window drew 8.
            check("the burst draws at least 20 frames, not every second press's 15",
                  len(frames) >= 20, f"{len(frames)}")
            expected = (start - 30 * ROTATE_STEP_DEG) % 360
            check("the stored azimuth is the start's minus 30 steps of 5 degrees",
                  abs(pane.azim - expected) < 1e-9, f"{pane.azim} vs {expected}")
            check("the last frame drawn shows the final azimuth",
                  bool(frames) and abs(frames[-1] - expected) < 1e-9,
                  f"{frames[-1] if frames else None} vs {expected}")
            mark = len(frames)
            await pilot.pause(0.5)
            check("no frame is drawn from 0.3 s to 0.8 s after the last press",
                  len(frames) == mark, f"{len(frames) - mark}")

            await pilot.pause(1.0)
            before = len(frames)
            pane.action_rotate_left()
            deadline = _time.monotonic() + 0.05
            while _time.monotonic() < deadline and len(frames) == before:
                await pilot.pause(0.005)
            check("a lone press after a second of quiet draws its frame within 50 ms",
                  len(frames) > before, f"{len(frames) - before}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_a_backlogged_wire_slows_the_text_pane():  # noqa: PLR0915
    print("\n#179: a text pane whose writer queue stays full slows to the rate "
          "the link carries, no further than the cap, and recovers at once")
    import asyncio
    import math
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import (
        ROCK_AMPLITUDE_DEG, ROCK_PERIOD_S, MonitorApp,
    )
    from chemchi.tui.pacer import FramePacer

    ceiling = 1.0 / FramePacer.CEILING_FPS

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(140, 45)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while ((not app.jobs or not all(job.status_known for job in app.jobs)
                    or pane.session.job is None) and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            pane.focus()
            await pilot.pause(0.1)
            pane.backlog_depth = lambda driver: 3

            samples = []
            original = pane.render

            def render():
                # The phase is what the tick set for this frame; record the
                # pane's own clock beside it, so the frame's own time is what
                # the phase is checked against.
                samples.append((_time.monotonic(), pane._rock_offset))
                return original()

            pane.render = render
            await pilot.press("o")
            end = _time.monotonic() + 3.0
            while (pane.pacer.interval() < FramePacer.WIRE_MAX_S - 1e-9
                   and _time.monotonic() < end):
                await pilot.pause(0.02)
            interval = pane.pacer.interval()
            check("with a queued frame every time, the interval reaches the "
                  "0.25 s cap within 3 s",
                  abs(interval - FramePacer.WIRE_MAX_S) < 1e-9, f"{interval:.3f}")
            mark = len(samples)
            await pilot.pause(2.0)
            drawn = len(samples) - mark
            check("the slow link draws at most the cap's nine frames in 2 s",
                  drawn <= 9, f"{drawn}")

            peak = 0.0
            for when, offset in samples:
                phase = (when - pane._rock_t0) / ROCK_PERIOD_S
                peak = max(peak, abs(offset - ROCK_AMPLITUDE_DEG
                                     * math.sin(2.0 * math.pi * phase)))
            check("every drawn frame's offset is the sine for its own time, so the "
                  "rock never slows down", peak < 0.5, f"{peak:.3f} deg")

            pane.backlog_depth = lambda driver: 0
            end = _time.monotonic() + 3.0
            while pane.pacer.interval() > ceiling + 1e-9 and _time.monotonic() < end:
                await pilot.pause(0.02)
            check("with the queue drained the interval is back at the ceiling",
                  pane.pacer.interval() <= ceiling + 1e-9,
                  f"{pane.pacer.interval():.4f}")
            mark = len(samples)
            await pilot.pause(2.0)
            rate = (len(samples) - mark) / 2.0
            check("and the pane rocks at 15 or more frames a second again",
                  rate >= 15, f"{rate:.1f}")
            await pilot.press("o")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_text_pane_styles_its_runs_in_256_colours():
    print("\ntruecolour consoles emit 38;2;R;G;B; 256-colour consoles emit fixed "
          "38;5;N (16..255, never theme ANSI 0..15)")
    import asyncio
    import tempfile
    from pathlib import Path

    from textual.color import Color

    from chemchi.shared import geometry_text
    from chemchi.tui.app import TextGeometry

    async def drive(root):
        atoms = geometry_fixture()
        job = _capture_job(root, "qm", atoms)
        job.state.orca.qm_atom_indices = {0, 1, 2, 3, 4, 5, 6, 7}
        for representation in ("cpk", "vdw", "wireframe"):
            pane = TextGeometry()
            pane._atoms = atoms
            app = _capture_app(pane, color_system="truecolor")
            async with app.run_test(headless=False, size=(100, 40)) as pilot:
                await pilot.pause(0.2)
                pane.show_job(job)
                pane.representation = representation
                pane.show_labels = True
                pane.session.set_picks((3,))
                pane.session.set_group(frozenset({10, 11, 12}))
                pane.see_through = True
                pane.refresh()
                await pilot.pause(0.3)
                drawn = list(_non_space_foregrounds("".join(app._driver.data)))
                wrong = [(ch, colour) for ch, colour in drawn if colour[0] != "2"]
                check(f"{representation} (truecolour): every drawn character uses 38;2",
                      drawn and not wrong,
                      f"{len(wrong)} of {len(drawn)}; first {wrong[:3]}")

            pane256 = TextGeometry()
            pane256._atoms = atoms
            app256 = _capture_app(pane256, color_system="256")
            async with app256.run_test(headless=False, size=(100, 40)) as pilot:
                await pilot.pause(0.2)
                pane256.show_job(job)
                pane256.representation = representation
                pane256.show_labels = True
                pane256.session.set_picks((3,))
                pane256.session.set_group(frozenset({10, 11, 12}))
                pane256.see_through = True
                pane256.refresh()
                await pilot.pause(0.3)
                drawn = list(_non_space_foregrounds("".join(app256._driver.data)))
                surface = tuple(Color.parse(app256.theme_variables["surface"]).rgb)
                surface_index, _ = geometry_text._quant240(
                    tuple(int(round(c)) for c in surface))

                def visible_in_256(colour):
                    return (
                        (colour[0] == "5" and 16 <= colour[1] <= 255)
                        or (colour[0] == "2"
                            and geometry_text._quant240(colour[1])[0] == surface_index)
                    )

                wrong = [(ch, colour) for ch, colour in drawn
                         if not visible_in_256(colour)]
                check(f"{representation} (256-colour): every drawn character uses fixed "
                      "16..255 (never ANSI 0..15)",
                      drawn and not wrong,
                      f"{len(wrong)} of {len(drawn)}; first {wrong[:3]}")

    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(drive(Path(tmp)))


def test_the_text_frame_fits_the_captured_repaint_budget():
    print("\na captured full frame at 100x40 fits the wire budget in both "
          "256-colour and truecolour modes")
    import asyncio
    import math
    import tempfile

    from chemchi.core.geometry import bonds
    from chemchi.tui.app import TextGeometry

    atoms = geometry_fixture()
    adjacency = {i: set() for i in range(len(atoms))}
    for i, j in bonds(atoms):
        adjacency[i].add(j)
        adjacency[j].add(i)
    seen, stack = {0}, [0]
    while stack:
        for neighbour in adjacency[stack.pop()]:
            if neighbour not in seen:
                seen.add(neighbour)
                stack.append(neighbour)
    centre = tuple(sum(atom[k] for atom in atoms) / len(atoms) for k in (1, 2, 3))
    across = 2 * max(math.dist(atom[1:], centre) for atom in atoms)
    check("the fixture is 133 atoms, 63 H, one bonded component, about 15 A across",
          len(atoms) == 133
          and sum(1 for atom in atoms if atom[0] == "H") >= 0.4 * len(atoms)
          and len(seen) == len(atoms) and 12.0 <= across <= 18.0,
          f"{len(atoms)} atoms, {len(seen)} reached, {across:.1f} A")

    async def measure(representation, color_system):
        pane = TextGeometry()
        pane._atoms = atoms
        pane.representation = representation
        app = _capture_app(pane, color_system=color_system)
        async with app.run_test(headless=False, size=(100, 40)) as pilot:
            await pilot.pause(0.2)
            app._driver.data.clear()
            pane.refresh()
            await pilot.pause(0.2)
            return sum(len(data.encode()) for data in app._driver.data)

    async def drive():
        cpk_tc = await measure("cpk", "truecolor")
        vdw_tc = await measure("vdw", "truecolor")
        cpk_256 = await measure("cpk", "256")
        vdw_256 = await measure("vdw", "256")
        check("one captured full frame is at most 42,000 bytes in truecolour CPK",
              cpk_tc <= 42_000, f"{cpk_tc}")
        check("one captured full frame is at most 52,000 bytes in truecolour vdW",
              vdw_tc <= 52_000, f"{vdw_tc}")
        check("one captured full frame is at most 32,000 bytes in 256-colour CPK",
              cpk_256 <= 32_000, f"{cpk_256}")
        check("one captured full frame is at most 44,000 bytes in 256-colour vdW",
              vdw_256 <= 44_000, f"{vdw_256}")

    with tempfile.TemporaryDirectory():
        asyncio.run(drive())


def test_a_full_text_frame_grows_with_the_pane():
    print("\n#181: a full text frame's bytes grow with the pane (user story 5)")
    import asyncio
    import tempfile


    from chemchi.tui.app import TextGeometry

    async def measure(width, height):
        pane = TextGeometry()
        pane._atoms = geometry_fixture()
        app = _capture_app(pane)
        async with app.run_test(headless=False, size=(width, height)) as pilot:
            await pilot.pause(0.2)
            app._driver.data.clear()
            pane.refresh()
            await pilot.pause(0.2)
            return sum(len(data.encode()) for data in app._driver.data)

    async def drive():
        small = await measure(80, 24)
        middle = await measure(94, 45)
        large = await measure(120, 50)
        check("80x24 is smaller than 94x45, which is smaller than 120x50",
              small < middle < large, f"{small} {middle} {large}")

    with tempfile.TemporaryDirectory():
        asyncio.run(drive())


def test_the_text_palette_never_swallows_a_colour():
    print("\nover every pickable theme, 256-colour mode uses fixed 16..255 and "
          "keeps truecolour whenever a colour would merge with the surface")
    import asyncio
    import tempfile

    from rich.color import ColorType

    from chemchi.core.geometry import (
        ELEMENT_COLORS, FOG, HOST_FOG, HOST_FOG_POWER, element_color,
    )
    from chemchi.shared import geometry_text
    from chemchi.tui.app import TextGeometry, pickable_themes

    async def drive():
        app = _capture_app(TextGeometry())
        async with app.run_test(headless=False, size=(40, 10)) as pilot:
            await pilot.pause(0.2)
            merged, quantised, tc_bad, checked = [], 0, [], 0
            from textual.color import Color

            for name in pickable_themes(app):
                app.theme = name
                await pilot.pause(0.05)
                background = tuple(Color.parse(app.theme_variables["surface"]).rgb)
                background_index, _ = geometry_text._quant240(background)
                elements = list(ELEMENT_COLORS) + ["Xx"]
                for element in elements:
                    base = element_color(element, background)
                    for amount in (FOG / 6.0, FOG / 2.0, FOG * 5.0 / 6.0,
                                   HOST_FOG * (1.0 / 6.0) ** HOST_FOG_POWER,
                                   HOST_FOG * 0.5 ** HOST_FOG_POWER,
                                   HOST_FOG * (5.0 / 6.0) ** HOST_FOG_POWER):
                        lit = geometry_text._mix(base, background, amount)
                        for rgb in tone_ramp(lit):
                            checked += 1
                            tc_style = geometry_text._style(rgb, background, truecolour=True)
                            if tc_style.color.type != ColorType.TRUECOLOR:
                                tc_bad.append((name, element, rgb))
                            index, _ = geometry_text._quant240(
                                tuple(int(round(c)) for c in rgb))
                            style = geometry_text._style(rgb, background, truecolour=False)
                            if index == background_index:
                                if style.color.type != ColorType.TRUECOLOR:
                                    merged.append((name, element, amount, rgb))
                            else:
                                quantised += 1
                                if (style.color.type != ColorType.EIGHT_BIT
                                        or style.color.number != index
                                        or not 16 <= style.color.number <= 255):
                                    merged.append((name, element, amount, rgb))
            check("truecolour mode always emits exact RGB",
                  not tc_bad, f"{len(tc_bad)} bad; first {tc_bad[:5]}")
            check("256-colour mode uses fixed 16..255 and never swallows a colour "
                  f"({checked} pairs; {quantised} quantise away from the surface)",
                  not merged, f"{len(merged)} merged; first {merged[:5]}")

    with tempfile.TemporaryDirectory():
        asyncio.run(drive())


def test_the_text_pane_sends_only_the_cells_that_changed():
    print("\n#180: a paced text frame writes only its changed spans, and an "
          "unchanged one writes nothing")
    import asyncio
    import tempfile
    from pathlib import Path


    from chemchi.shared import geometry_text
    from chemchi.tui.app import TextGeometry

    def spans(old, new):
        """`(start, width)` for each run of cells that differ."""
        x = 0
        while x < len(new):
            if old[x] == new[x]:
                x += 1
                continue
            start = x
            while x < len(new) and old[x] != new[x]:
                x += 1
            yield (start, x - start)

    async def drive(root):
        atoms = geometry_fixture()
        pane = TextGeometry()
        pane._atoms = atoms
        app = _capture_app(pane)
        async with app.run_test(headless=False, size=(100, 40)) as pilot:
            await pilot.pause(0.2)
            driver = app._driver
            full = sum(len(data.encode()) for data in driver.data)
            check("a full paint of the fixture at 100x40 arrives", full > 0,
                  f"{full} bytes")

            driver.data.clear()
            pane._input.request()
            await pilot.pause(0.3)
            idle = sum(len(data.encode()) for data in driver.data)
            check("a paced frame with nothing changed writes 0 bytes", idle == 0,
                  f"{idle}")

            driver.data.clear()
            pane.refresh()
            await pilot.pause(0.2)
            full = sum(len(data.encode()) for data in driver.data)

            before = geometry_text.render_dots(
                atoms, pane.content_size.width, pane.content_size.height,
                pane.view(), None, pane._bonds_for(atoms))
            pane.azim = (pane.azim + 1.0) % 360
            after = geometry_text.render_dots(
                atoms, pane.content_size.width, pane.content_size.height,
                pane.view(), None, pane._bonds_for(atoms))
            old_rows, new_rows = before.cells(), after.cells()
            changed = sum(1 for y in range(len(old_rows)) for x in range(len(old_rows[y]))
                          if old_rows[y][x] != new_rows[y][x])
            count = sum(1 for y in range(len(old_rows))
                        for _ in spans(old_rows[y], new_rows[y]))

            driver.data.clear()
            pane._input.request()
            await pilot.pause(0.3)
            turned = sum(len(data.encode()) for data in driver.data)
            check("after the azimuth turns 1 degree the frame is at most half a "
                  "full frame", turned <= full / 2, f"{turned} of {full}")
            check("and it really is a small change (a few hundred cells)",
                  changed < 1000, f"{changed} of {len(old_rows) * len(old_rows[0])} cells, "
                                  f"{count} spans")

    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(drive(Path(tmp)))


def test_the_text_pane_terminal_model_never_keeps_a_stale_cell():  # noqa: PLR0915
    print("\n#180: replaying the captured stream, every pane cell matches a fresh "
          "render across turns, a label toggle, a resize, a theme, new atoms and "
          "a pop-up")
    import asyncio
    import tempfile
    from pathlib import Path


    from chemchi.tui.app import TextGeometry

    async def drive(root):
        atoms = geometry_fixture()
        pane = TextGeometry()
        pane._atoms = atoms
        app = _capture_app(pane)
        async with app.run_test(headless=False, size=(100, 40)) as pilot:
            await pilot.pause(0.2)
            driver = app._driver
            terminal = _Terminal(100, 40, (224, 224, 224))

            def compare(step):
                from textual.color import Color

                nonlocal terminal
                width, height = app.size.width, app.size.height
                default_fg = tuple(Color.parse(app.theme_variables["foreground"]).rgb)
                if ((terminal.width, terminal.height) != (width, height)
                        or terminal.default_fg != default_fg):
                    terminal = _Terminal(width, height, default_fg)
                ok, detail = _terminal_matches(app, terminal, driver)
                check(f"after {step}, every cell matches a fresh render", ok, detail)

            compare("the full paint")

            for _ in range(3):
                pane.action_rotate_left()
                await pilot.pause(0.2)
            compare("three paced turns")

            pane.action_toggle_labels()
            await pilot.pause(0.2)
            compare("the label toggle")

            await pilot.resize_terminal(90, 45)
            await pilot.pause(0.3)
            compare("a resize")

            app.theme = "textual-light"
            await pilot.pause(0.3)
            compare("a theme change")

            other = geometry_fixture()[1:]
            pane.show_job(_capture_job(root, "new_atoms", other))
            await pilot.pause(0.3)
            compare("new atoms through show_job")

            pane.action_toggle_rock()
            await pilot.pause(0.3)

            from textual.screen import ModalScreen

            class Cover(ModalScreen):
                pass

            app.push_screen(Cover())
            await pilot.pause(0.3)
            app.pop_screen()
            await pilot.pause(0.3)
            pane.action_toggle_rock()
            await pilot.pause(0.2)
            compare("a pop-up opened and closed while the pane rocked")

            pane.action_rotate_right()
            pane.action_rotate_up()
            await pilot.pause(0.3)
            compare("more paced frames")

    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(drive(Path(tmp)))


def test_a_still_text_pane_writes_nothing():
    print("\n#180: once the rock stops, the text pane writes no bytes at all")
    import asyncio
    import tempfile
    from pathlib import Path


    from chemchi.tui.app import TextGeometry

    async def drive(root):
        pane = TextGeometry()
        pane._atoms = geometry_fixture()
        app = _capture_app(pane)
        async with app.run_test(headless=False, size=(100, 40)) as pilot:
            await pilot.pause(0.2)
            driver = app._driver
            pane.action_toggle_rock()
            await pilot.pause(0.5)
            pane.action_toggle_rock()
            await pilot.pause(0.3)
            driver.data.clear()
            await pilot.pause(0.5)
            written = sum(len(data.encode()) for data in driver.data)
            check("the still pane writes 0 bytes over the next 0.5 s",
                  written == 0, f"{written}")

    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(drive(Path(tmp)))


def test_a_paced_span_keeps_the_panes_background():
    print("\n#184: a paced span writes the pane's own background")
    import asyncio
    import tempfile


    from chemchi.tui.app import TextGeometry

    async def drive():
        pane = TextGeometry()
        pane._atoms = geometry_fixture()
        app = _capture_app(pane)
        async with app.run_test(headless=False, size=(100, 40)) as pilot:
            await pilot.pause(0.3)
            terminal = _Terminal(100, 40, (224, 224, 224), default_bg=(1, 2, 3))
            terminal.feed("".join(app._driver.data))
            before = [row[:] for row in terminal.background]
            app._driver.data.clear()
            pane.azim = (pane.azim + 1.0) % 360
            pane._input.request()
            await pilot.pause(0.3)
            terminal.feed("".join(app._driver.data))
            changed = [(x, y, before[y][x], terminal.background[y][x])
                       for y in range(40) for x in range(100)
                       if before[y][x] != terminal.background[y][x]]
            check("a paced turn leaves every cell's background as the full "
                  "paint set it", not changed,
                  f"{len(changed)} cells now have the terminal's default "
                  f"background; first {changed[:3]}")

    with tempfile.TemporaryDirectory():
        asyncio.run(drive())


def test_a_rocking_pane_never_draws_over_a_pop_up():
    print("\n#184: a rocking pane writes nothing into a modal screen's cells")
    import asyncio
    import tempfile

    from textual.screen import ModalScreen
    from textual.widgets import Static

    from chemchi.tui.app import TextGeometry

    class Cover(ModalScreen):
        DEFAULT_CSS = "Cover { align: center middle; } #box { width: 60; height: 20; }"

        def compose(self):
            yield Static("X" * 60 * 20, id="box")

    async def drive():
        pane = TextGeometry()
        pane._atoms = geometry_fixture()
        app = _capture_app(pane)
        async with app.run_test(headless=False, size=(100, 40)) as pilot:
            await pilot.pause(0.3)
            pane.action_toggle_rock()
            await pilot.pause(0.3)
            app.push_screen(Cover())
            await pilot.pause(0.3)
            term = _Terminal(100, 40, (224, 224, 224))
            term.feed("".join(app._driver.data))
            box = [(x, y) for y in range(40) for x in range(100)
                   if term.chars[y][x] == "X"]
            app._driver.data.clear()
            await pilot.pause(1.0)
            written = "".join(app._driver.data)
            term.feed(written)
            lost = [(x, y, term.chars[y][x]) for x, y in box
                    if term.chars[y][x] != "X"]
            check("the pop-up shows (its X cells were painted)", len(box) > 500,
                  f"{len(box)}")
            check("one second of rocking under the pop-up leaves every pop-up "
                  "cell intact", not lost,
                  f"{len(lost)} of {len(box)} pop-up cells overwritten; "
                  f"{len(written)} bytes written while covered; first {lost[:3]}")
            app.pop_screen()
            pane.action_toggle_rock()
            await pilot.pause(0.2)

    with tempfile.TemporaryDirectory():
        asyncio.run(drive())


def test_an_overlay_over_the_rocking_text_pane_stays_and_leaves_no_stale_cell():
    print("\n#184: a widget on a higher layer over the rocking text pane keeps "
          "its cells, and removing it leaves no stale pane cell")
    import asyncio
    import tempfile

    from textual.color import Color
    from textual.widgets import Static

    from chemchi.tui.app import TextGeometry

    async def drive():
        pane = TextGeometry()
        pane._atoms = geometry_fixture()
        app = _capture_app(pane)
        async with app.run_test(headless=False, size=(100, 40)) as pilot:
            await pilot.pause(0.3)
            app.screen.styles.layers = ("base", "top")
            fg = tuple(Color.parse(app.theme_variables["foreground"]).rgb)
            pane.action_toggle_rock()
            await pilot.pause(0.3)
            note = Static("Q" * 30 + "\n" + "Q" * 30)
            note.styles.layer = "top"
            note.styles.width = 30
            note.styles.height = 2
            note.styles.offset = (35, 15)
            await app.screen.mount(note)
            await pilot.pause(0.3)
            term = _Terminal(100, 40, fg)
            term.feed("".join(app._driver.data))
            mark = len(app._driver.data)
            shown = [(x, y) for y in range(40) for x in range(100)
                     if term.chars[y][x] == "Q"]
            await pilot.pause(0.6)
            term.feed("".join(app._driver.data[mark:]))
            lost = [(x, y) for x, y in shown if term.chars[y][x] != "Q"]
            check("the overlay shows", len(shown) >= 50, f"{len(shown)}")
            check("0.6 s of rocking leaves the overlay's cells intact", not lost,
                  f"{len(lost)} of {len(shown)} overwritten")
            pane.action_toggle_rock()
            await pilot.pause(0.3)
            await note.remove()
            await pilot.pause(0.4)
            ok, detail = _terminal_matches(app, _Terminal(100, 40, fg), app._driver)
            check("after the overlay is removed from the still pane, every pane "
                  "cell matches a fresh render", ok, detail)

    with tempfile.TemporaryDirectory():
        asyncio.run(drive())


def test_textuals_own_repaint_after_a_span_write_sends_the_current_picture():
    print("\n#184: after the pane writes a paced frame's spans itself, a repaint "
          "Textual makes from its own cache sends that frame, not an older one")
    import asyncio

    from textual.color import Color

    from chemchi.tui.app import TextGeometry

    async def drive():
        pane = TextGeometry()
        pane._atoms = geometry_fixture()
        app = _capture_app(pane)
        async with app.run_test(headless=False, size=(100, 40)) as pilot:
            await pilot.pause(0.3)
            fg = tuple(Color.parse(app.theme_variables["foreground"]).rgb)
            for _ in range(3):
                pane.azim = (pane.azim + 5.0) % 360
                pane._input.request()
                await pilot.pause(0.2)
            # A screen-level repaint -- a pop-up closing, a resume -- composites
            # every widget from Textual's caches without asking the pane to
            # render again.
            app.screen.refresh()
            await pilot.pause(0.3)
            ok, detail = _terminal_matches(app, _Terminal(100, 40, fg), app._driver)
            check("after paced span writes and a screen repaint from Textual's "
                  "cache, every pane cell matches a fresh render", ok, detail)

    asyncio.run(drive())


def test_a_covered_text_pane_keeps_turning_where_it_shows():
    print("\n#184: a toast over a corner of the rocking text pane, or a small "
          "pop-up over it, leaves the rest of the pane turning")
    import asyncio

    from textual.color import Color
    from textual.screen import ModalScreen
    from textual.widgets import Static

    from chemchi.tui.app import TextGeometry

    class Cover(ModalScreen):
        DEFAULT_CSS = "Cover { align: center middle; } #box { width: 20; height: 4; }"

        def compose(self):
            yield Static("X" * 20 * 4, id="box")

    async def drive():
        pane = TextGeometry()
        pane._atoms = geometry_fixture()
        app = _capture_app(pane)
        async with app.run_test(headless=False, size=(100, 40)) as pilot:
            await pilot.pause(0.3)
            app.screen.styles.layers = ("base", "top")
            fg = tuple(Color.parse(app.theme_variables["foreground"]).rgb)
            pane.action_toggle_rock()
            await pilot.pause(0.3)
            # A toast's shape: a small widget on a higher layer in the corner.
            note = Static("Q" * 12 + "\n" + "Q" * 12)
            note.styles.layer = "top"
            note.styles.width = 12
            note.styles.height = 2
            note.styles.offset = (86, 37)
            await app.screen.mount(note)
            await pilot.pause(0.3)
            term = _Terminal(100, 40, fg)
            term.feed("".join(app._driver.data))
            mark = len(app._driver.data)
            before = [row[:] for row in term.chars]
            await pilot.pause(1.0)
            term.feed("".join(app._driver.data[mark:]))
            moved = sum(1 for y in range(36) for x in range(100)
                        if term.chars[y][x] != before[y][x])
            check("one second of rocking with a toast in the pane's corner still "
                  "moves the rest of the pane", moved > 0,
                  f"{moved} cells outside the toast changed")
            await note.remove()
            await pilot.pause(0.3)

            app.push_screen(Cover())
            await pilot.pause(0.3)
            term.feed("".join(app._driver.data[mark:]))
            mark = len(app._driver.data)
            before = [row[:] for row in term.chars]
            await pilot.pause(1.0)
            term.feed("".join(app._driver.data[mark:]))
            moved = sum(1 for y in range(40) for x in range(100)
                        if term.chars[y][x] != before[y][x] and before[y][x] != "X")
            check("one second of rocking under a small pop-up still moves the "
                  "pane around it", moved > 0, f"{moved} cells outside the pop-up changed")
            app.pop_screen()
            pane.action_toggle_rock()
            await pilot.pause(0.2)

    asyncio.run(drive())


def test_text_geometry_double_buffer_protects_pick_map():
    print("\nTextGeometry double-buffers Frame slots so _pick_map is never mutated "
          "by the next render")
    import asyncio
    import tempfile

    from chemchi.shared import geometry_text
    from chemchi.tui.app import TextGeometry

    async def drive():
        atoms = geometry_fixture()
        pane = TextGeometry()
        pane._atoms = atoms
        app = _capture_app(pane)
        async with app.run_test(headless=False, size=(100, 40)) as pilot:
            await pilot.pause(0.2)
            seen_frames = []
            for step in range(4):
                prev_atoms, prev_view, prev_frame = pane._pick_map
                snap_ink = list(prev_frame.ink)
                snap_depth = list(prev_frame.depth)
                snap_bits = list(prev_frame.cell_bits)
                snap_plain = prev_frame.to_text().plain
                seen_frames.append(prev_frame)

                pane.azim = (pane.azim + 10.0) % 360
                pane._input.request()
                await pilot.pause(0.2)

                check(f"step {step}: previous _pick_map frame was not mutated during render",
                      prev_frame.ink == snap_ink and prev_frame.depth == snap_depth
                      and prev_frame.cell_bits == snap_bits
                      and prev_frame.to_text().plain == snap_plain)
                _cur_atoms, cur_view, cur_frame = pane._pick_map
                check(f"step {step}: new _pick_map uses the spare buffer slot",
                      cur_frame is not prev_frame)

                fresh = geometry_text.render_dots(
                    atoms, cur_frame.width, cur_frame.height,
                    pane.view(), pane.session.qm_region(pane.session.job),
                    pane._bonds_for(atoms), dot_aspect=pane._dot_aspect())
                cells = (cur_frame.width, cur_frame.height)
                bad = [
                    (c, r) for r in range(cur_frame.height)
                    for c in range(cur_frame.width)
                    if geometry_text.atom_at(cur_frame, (c, r), cells)
                    != geometry_text.atom_at(fresh, (c, r), cells)]
                check(f"step {step}: atom_at matches fresh render everywhere",
                      not bad, f"{bad[:3]}")

            check("frames are recycled across the 2-slot double buffer",
                  seen_frames[2] is seen_frames[0] and seen_frames[3] is seen_frames[1])

    with tempfile.TemporaryDirectory():
        asyncio.run(drive())


def test_paced_span_writes_use_synchronized_output_when_supported():
    print("\npaced span writes bracket frames with DEC mode 2026 only when "
          "the terminal advertises synchronized output")
    import asyncio
    import tempfile

    from chemchi.tui.app import TextGeometry

    async def drive():
        pane = TextGeometry()
        pane._atoms = geometry_fixture()
        app = _capture_app(pane)
        async with app.run_test(headless=False, size=(100, 40)) as pilot:
            await pilot.pause(0.2)
            driver = app._driver

            app._sync_available = False
            driver.data.clear()
            pane.azim = (pane.azim + 5.0) % 360
            pane._input.request()
            await pilot.pause(0.1)
            unsynced = "".join(driver.data)
            check("without sync support, spans emit no mode 2026 brackets",
                  unsynced and "\x1b[?2026h" not in unsynced and "\x1b[?2026l" not in unsynced,
                  f"{len(unsynced)} bytes")

            app._sync_available = True
            driver.data.clear()
            pane.azim = (pane.azim + 5.0) % 360
            pane._input.request()
            await pilot.pause(0.1)
            synced = "".join(driver.data)
            check("with sync support, spans start with ?2026h and end with ?2026l",
                  synced.startswith("\x1b[?2026h") and synced.endswith("\x1b[?2026l"),
                  f"start={synced[:16]!r} end={synced[-16:]!r}")

            from chemchi.shared import geometry_text

            calls = 0
            real_render_dots = geometry_text.render_dots

            def count_dots(*args, **kwargs):
                nonlocal calls
                calls += 1
                return real_render_dots(*args, **kwargs)

            geometry_text.render_dots = count_dots
            try:
                app.screen.refresh()
                await pilot.pause(0.1)
            finally:
                geometry_text.render_dots = real_render_dots
            check("a lazy compositor repaint after a paced span reuses the held visual "
                  "without re-running render_dots", calls == 0, f"{calls}")

    with tempfile.TemporaryDirectory():
        asyncio.run(drive())


BLACK_BOX_TESTS = []

SLOW_TESTS = []

TESTS = [
    "test_the_wire_backlog_reader_answers_the_writers_queue_depth",
    "test_the_tui_starts_one_text_pane",
    "test_the_text_pane_draws_with_the_cells_dot_aspect",
    "test_the_text_pane_sends_only_the_cells_that_changed",
    "test_the_text_pane_terminal_model_never_keeps_a_stale_cell",
    "test_a_still_text_pane_writes_nothing",
    "test_a_paced_span_keeps_the_panes_background",
    "test_a_rocking_pane_never_draws_over_a_pop_up",
    "test_an_overlay_over_the_rocking_text_pane_stays_and_leaves_no_stale_cell",
    "test_textuals_own_repaint_after_a_span_write_sends_the_current_picture",
    "test_a_covered_text_pane_keeps_turning_where_it_shows",
    "test_the_text_pane_styles_its_runs_in_256_colours",
    "test_the_text_frame_fits_the_captured_repaint_budget",
    "test_a_full_text_frame_grows_with_the_pane",
    "test_the_text_palette_never_swallows_a_colour",
    "test_the_text_pane_rocks_and_animates_at_the_pacers_rate",
    "test_a_held_arrow_key_turns_the_text_pane_at_the_pacers_rate",
    "test_a_backlogged_wire_slows_the_text_pane",
    "test_text_geometry_double_buffer_protects_pick_map",
    "test_paced_span_writes_use_synchronized_output_when_supported",
]


if __name__ == "__main__":
    # A worker keeps the suite's shared temporary folder it was handed:
    # a second private one here would hide every fixture another worker
    # built.
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
