"""The jobs list, the job tree and the pure TUI pieces: rows,
foldings, search, sort, the table, the header and the geometry pane names."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    HERE,
    check,
    child_environment,
    run_script,
    suite_tmpdir,
)
from support.fixtures import (
    CREST_CONFORMERS_XYZ,
    CREST_DONE_LOG,
    CREST_RUNNING_LOG,
    DIMER_QMXTB_INP,
    DONE,
    IRC_OUT,
    SYNTHETIC_OUTPUT,
    WATER_XYZ,
    _CONVERGED,
    _CYCLE,
    _ERROR_OUT,
    _OPT_FREQ,
    _Remote,
    _TABLE,
    _Tree,
    _age_tree,
    _atoms_job,
    _click_event,
    _coords,
    _cursor_row_key,
    _drawn_border,
    _fake_xtb_on_path,
    _first_pass_over,
    _follows_pass_tree,
    _freqs,
    _held_first_pass,
    _input_job,
    _multi_guest_docker_job,
    _multilayer_mode_job,
    _normal_modes,
    _one_atom_shape,
    _one_partner_draft,
    _open_folders,
    _opt,
    _propose_enumerate_one,
    _scan,
    _select,
    _settle,
    _stamp,
    _summary_text,
    _terminal_free_probe,
    _until,
    _wait_for_jobs,
    _wait_parsed,
    _water_job,
    _water_pair,
    docker_job,
    geometry_fixture,
    irc_tree,
    multilayer_job,
    neb_tree,
    new_smiles_job,
    run_json,
    run_orcamon,
    sites_cli,
)
import os
import subprocess
import sys
import textwrap

_EDIT_SESSION_MODULES = ("orcamon.tui.editsession",)


_PACER_MODULES = ("orcamon.tui.pacer",)


def _hydrogen_job(root, name, count):
    """A finished job whose `count` atoms are C and H in a chain, at least
    40% of them H."""
    atoms = []
    for k in range(count):
        element = "H" if k % 5 in (1, 3) else "C"
        atoms.append((element, 0.0, k * 1.3, 0.0))
    return _atoms_job(root, name, atoms)


_MAYER_DOUBLE = """  Mayer bond orders larger than 0.100000
B(  0-C ,  1-O ) :   2.0000 

"""


_ORDERS_COORDS = ("CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
                  "  C      0.000000    0.000000    0.000000\n"
                  "  O      1.200000    0.000000    0.000000\n")


def _orders_job(root, name="orders", block=True):
    """An optimization whose first printed geometry carries a Mayer block
    with a C-O double bond and whose newest point carries none."""
    d = root / name
    d.mkdir(parents=True)
    (d / "job.inp").write_text("! r2SCAN-3c Opt\n* xyz 0 1\nC 0 0 0\nO 1.2 0 0\n*\n")
    out = ["Max. no of cycles        MaxIter  .... 3"]
    for n in (1, 2):
        out += [_CYCLE.format(n=n), _ORDERS_COORDS]
        if n == 1 and block:
            out.append(_MAYER_DOUBLE)
        out += [f"FINAL SINGLE POINT ENERGY     {-1.0 - n / 100:.9f}",
                _TABLE.format(g=1e-2 / n, c="NO")]
    (d / "job.out").write_text("\n".join(out) + "\n" + DONE + "\n")
    return d


def _orders_mode_job(root, name="orders_mode"):
    """The same two-cycle job, with a normal mode block on its last cycle."""
    d = root / name
    d.mkdir(parents=True)
    (d / "job.inp").write_text(_OPT_FREQ)
    vectors = {0: [0.1, 0.0, 0.0, 0.0, -0.2, 0.0, 0.0, 0.0, 0.3]}
    vectors.update({i: [0.0] * 9 for i in range(1, 9)})
    out = ["Max. no of cycles        MaxIter  .... 3"]
    for n in (1, 2):
        out += [_CYCLE.format(n=n), _coords(n / 10)]
        if n == 1:
            out.append("  Mayer bond orders larger than 0.100000\n"
                       "B(  0-O ,  1-H ) :   2.0000 \n\n")
        out += [f"FINAL SINGLE POINT ENERGY     {-80.0 - n / 10:.9f}",
                _TABLE.format(g=1e-2 / n, c="NO")]
    (d / "job.out").write_text(
        "\n".join(out) + "\n" + _CONVERGED + "\n"
        + _freqs([-100.0, 10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0])
        + _normal_modes(vectors) + DONE + "\n")
    return d


def _text_dot_colour(frame, atom):
    """The colour the text renderer drew an atom's own dots in."""
    return next(frame.colour[k] for k in range(len(frame.owner))
                if frame.owner[k] == atom and frame.ink[k])


def _multilayer_cycles(root):
    """A QM/XTB job whose two cycles printed only the QM subsystem, each with
    an energy; the whole 8-atom system lives in start.xyz."""
    d = root / "multi"
    d.mkdir(parents=True)
    (d / "job.inp").write_text(
        "! QM/XTB r2SCAN-3c Opt PAL8\n%maxcore 4000\n%qmmm\n"
        "  QMAtoms {5:7} end\n  Charge_Total 0\n  Mult_Total 1\nend\n"
        "* xyzfile 0 1 start.xyz\n")
    (d / "start.xyz").write_text(
        "8\nstart\n" + "".join(f"C {i * 1.5:.1f} 0.0 0.0\n" for i in range(8)))
    out = ["QM1 Subsystem                    ...  5 6 7"]
    for n, energy in enumerate((-80.0, -80.1, -80.2), start=1):
        out += [_CYCLE.format(n=n),
                "CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
                f"  O      {n / 10:.6f}    0.000000    0.000000\n"
                f"  H      {n / 10 + 0.96:.6f}    0.000000    0.000000\n"
                f"  H      {n / 10 - 0.24:.6f}    0.930000    0.000000\n",
                f"FINAL SINGLE POINT ENERGY     {energy:.9f}"]
    out.append(DONE)
    (d / "job.out").write_text("\n".join(out) + "\n")
    return d


class _StandInTerminal:
    """A stand-in for the terminal in orcamon's tests: the other end of a
    pseudo-terminal the real `orcamon tui` runs on.

    The headless TUI tests replace Textual's driver and input parser, so none
    of them can see how a mouse report is decoded. This one keeps both and
    plays the terminal instead: it answers what the app asks, sends keys and
    mouse reports, and reads the Job the TUI publishes as shown.

    `in_band_resize`: answers the mode 2048 query "supported, currently off"
    and reports its size when the app turns the mode on, and at each resize
    while it is on. Without it the query is never answered, as on a plain
    terminal.
    `reports_unasked`: reports its size when the app starts and at each
    resize, whatever the app asked for.
    `pixel_mouse_left_on`: honours pixel mouse (mode 1016), reporting the
    mouse in pixels while it is on, and starts with it on, as a program that
    died in the same pane leaves it.
    """

    CELL = (9, 20)  # pixels per cell

    @staticmethod
    def available():
        """Whether this platform hands out pseudo-terminals."""
        try:
            import pty

            ends = pty.openpty()
        except (ImportError, OSError):
            return False
        for end in ends:
            os.close(end)
        return True

    def __init__(self, root, cols, rows, *, in_band_resize=False, reports_unasked=False,  # noqa: PLR0913
                 pixel_mouse_left_on=False):
        import pty

        self._in_band_resize = in_band_resize
        self._reports_unasked = reports_unasked
        self._honours_pixel_mouse = pixel_mouse_left_on
        self._pixel_mouse = pixel_mouse_left_on  # mode 1016, as the terminal holds it
        self._size_reports = False               # mode 2048, likewise
        self._unread = b""
        self._fd, slave = pty.openpty()
        try:
            self._set_size(cols, rows)
            # The child reads this checkout, its own terminal's size, and no
            # driver or switch a person's environment happens to set.
            env = {k: v for k, v in child_environment(
                       TERM="xterm-256color").items()
                   if not k.startswith("TEXTUAL_") and k not in ("COLUMNS", "LINES")}
            self._tui = subprocess.Popen(
                [sys.executable, "-m", "orcamon", "tui", str(root),
                 "--notify", "off", "--liveness", "mtime", "--no-cache"],
                stdin=slave, stdout=slave, stderr=slave, env=env, start_new_session=True)
        except BaseException:
            os.close(self._fd)
            raise
        finally:
            os.close(slave)

    def _set_size(self, cols, rows):
        import fcntl
        import struct
        import termios

        self.cols, self.rows = cols, rows
        fcntl.ioctl(self._fd, termios.TIOCSWINSZ,
                    struct.pack("HHHH", rows, cols, cols * self.CELL[0], rows * self.CELL[1]))

    def _send(self, data):
        os.write(self._fd, data.encode())

    def _report_size(self):
        width, height = self.cols * self.CELL[0], self.rows * self.CELL[1]
        self._send(f"\x1b[48;{self.rows};{self.cols};{height};{width}t")

    def _private_mode(self, mode, request):
        """The app set (`h`), reset (`l`) or queried (`$p`) a private mode."""
        if mode == 1016 and self._honours_pixel_mouse and request != b"$p":
            self._pixel_mouse = request == b"h"
        if mode != 2048:
            return
        if self._reports_unasked and request == b"$p":
            # The app asks once as it starts, with its input already read.
            self._report_size()
        if not self._in_band_resize:
            return
        if request == b"$p":
            self._send(f"\x1b[?2048;{1 if self._size_reports else 2}$y")
        else:
            self._size_reports = request == b"h"
            if self._size_reports:
                self._report_size()

    def listen(self):
        """Read what the app has written, answering as the terminal would,
        until it has been silent for a moment."""
        import re
        import select
        import time

        deadline = time.monotonic() + 0.2
        while time.monotonic() < deadline:
            ready, _, _ = select.select([self._fd], [], [], 0.05)
            if not ready:
                return
            try:
                self._unread += os.read(self._fd, 65536)
            except OSError:  # the app is gone
                return
            end = 0
            for found in re.finditer(rb"\x1b\[\?(\d+)(h|l|\$p)", self._unread):
                self._private_mode(int(found.group(1)), found.group(2))
                end = found.end()
            # A sequence cut in two by the read is finished by the next one.
            self._unread = self._unread[end:][-32:]

    def job(self, other_than=None, timeout=5.0):
        """The Label of the Job the TUI shows, once it is not `other_than`;
        None when it still is at the deadline."""
        import time

        from orcamon.core import steer

        deadline = time.monotonic() + timeout
        while True:
            self.listen()
            shown = (steer.read_json(steer.view_path(self._tui.pid)) or {}).get("job")
            label = shown.get("label") if isinstance(shown, dict) else None
            if label is not None and label != other_than:
                return label
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.05)

    def click(self, col, row):
        """Press and release the left button on a cell, counted from 1."""
        self.listen()
        if self._pixel_mouse:
            # The middle of the cell, in pixels.
            col = (col - 1) * self.CELL[0] + self.CELL[0] // 2
            row = (row - 1) * self.CELL[1] + self.CELL[1] // 2
        self._send(f"\x1b[<0;{col};{row}M\x1b[<0;{col};{row}m")

    def press_down(self):
        self.listen()
        self._send("\x1b[B")

    def resize(self, cols, rows):
        """Change size as a terminal does: the new size is on the device, the
        app is signalled, and a terminal with mode 2048 on reports it too."""
        import signal

        self.listen()
        self._set_size(cols, rows)
        if self._size_reports or self._reports_unasked:
            self._report_size()
        self._tui.send_signal(signal.SIGWINCH)

    def quit(self):
        """Press `q`; the TUI's exit status, or None while it still runs."""
        import time

        self.listen()
        self._send("q")
        deadline = time.monotonic() + 5
        while self._tui.poll() is None and time.monotonic() < deadline:
            self.listen()
        return self._tui.poll()

    def close(self):
        self._tui.terminate()
        try:
            self._tui.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._tui.kill()


def test_the_edit_session_stays_terminal_free():
    print("\nthe edit session imports without the terminal or graphics libraries")
    code, output = _terminal_free_probe(_EDIT_SESSION_MODULES)
    lines = output.strip().splitlines()
    refused = [line for line in lines if line.startswith("IMPORT ")]
    check("the edit session imports with the TUI's dependencies refused",
          code == 0 and output.strip().endswith("OK"),
          "; ".join(refused) or (lines[-1] if lines else ""))


def test_the_frame_pacer_stays_terminal_free():
    print("\nthe frame pacer imports without the terminal or graphics libraries")
    code, output = _terminal_free_probe(_PACER_MODULES)
    lines = output.strip().splitlines()
    refused = [line for line in lines if line.startswith("IMPORT ")]
    check("the frame pacer imports with the TUI's dependencies refused",
          code == 0 and output.strip().endswith("OK"),
          "; ".join(refused) or (lines[-1] if lines else ""))


def test_a_running_multi_guest_docker_job_lists_the_poses_it_has():
    print("\nORCA-DOCKER: a running job of several guests lists the poses it has written")
    with _Tree() as t:
        _multi_guest_docker_job(t.root / "docker3", guests=(1, 2), complete=(1, 2),
                                docked=None, finished=False)

        code, doc, err = t.json("energies", "docker3")
        rows = doc["rows"] if doc else []
        check("guests 1 and 2's four poses are listed and no docked pose is named",
              code in (0, 1) and doc is not None and doc["mode"] == "docker"
              and [r["point"] for r in rows] == [1, 2, 3, 4]
              and [r["label"] for r in rows] == [
                  "guest 1 · structure 2", "guest 1 · structure 1",
                  "guest 2 · structure 2", "guest 2 · structure 1"],
              f"{code} {doc} {err}")

        code, out, err = t.run("energies", "docker3")
        check("the text ends at the footer, with no docked-complex line",
              code in (0, 1) and out.strip().split("\n")[-1].startswith("dE from the lowest pose"),
              out + err)


def test_a_running_docker_job_lists_its_poses_without_a_complete_section():
    print("\nORCA-DOCKER: a pose file written before any section's LOWEST line still reads")
    with _Tree() as t:
        _multi_guest_docker_job(t.root / "docker3", guests=(1,), complete=(),
                                docked=None, finished=False)

        code, doc, err = t.json("energies", "docker3")
        rows = doc["rows"] if doc else []
        check("the two poses it has written are listed",
              code in (0, 1) and doc is not None
              and [r["point"] for r in rows] == [1, 2]
              and [r["label"] for r in rows] == ["structure 2", "structure 1"],
              f"{code} {doc} {err}")


def test_the_pane_draws_a_multilayer_job_whole():
    print("\nthe TUI's geometry pane draws a partial multilayer job as the whole system")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        multilayer_job(root)

        async def drive():
            from orcamon.tui.app import MonitorApp
            app = MonitorApp(root, liveness="mtime", notify_mode="off")
            async with app.run_test(size=(180, 50)) as pilot:
                deadline = _time.monotonic() + 5
                while not (app.jobs and all(j.status_known for j in app.jobs)) \
                        and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                await pilot.pause(0.2)
                title = app.query_one("#geometry").border_title
                check("the pane draws and names the whole system the log did not print",
                      title.endswith("input geometry, start.xyz"), f"{title!r}")

        asyncio.run(drive())


def test_the_pane_animates_a_multilayer_mode_whole():
    print("\nthe pane animates a mode that fits the whole system, not the QM block")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        # Mode 23 covers the input's 8 atoms while the log printed only the QM
        # block's 3; mode 14 covers 5, which no structure of the job holds.
        _multilayer_mode_job(root, "multi", n_freqs=24, n_atoms=8, moving=23)
        _multilayer_mode_job(root, "loose", n_freqs=15, n_atoms=5, moving=14)

        async def drive():
            from orcamon.tui.app import MonitorApp
            app = MonitorApp(root, liveness="mtime", notify_mode="off")
            async with app.run_test(size=(180, 50)) as pilot:
                geometry = app.query_one("#geometry")
                table = app.query_one("#job_table")
                deadline = _time.monotonic() + 5
                while not (app.jobs and all(j.status_known for j in app.jobs)) \
                        and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                # The tree opens on the first job (loose); open multi's folded
                # branch and step onto its file row.
                table.focus()
                await pilot.press("down", "down", "l", "down")
                await pilot.pause(0.4)
                multi = app.selected_job()
                check("the pane shows the whole system the log did not print",
                      multi is not None and multi.label == "multi"
                      and len(geometry.session.atoms) == 8,
                      f"{multi and multi.label} {len(geometry.session.atoms)}")

                check("its Hessian's mode is the job's to animate",
                      geometry.show_mode(23) is True, f"{geometry.mode_index}")
                geometry._mode_s = 1.0
                drawn = geometry._apply_mode(geometry.session.atoms, multi)
                rounded = lambda a: (a[0], round(a[1], 4), round(a[2], 4), round(a[3], 4))
                check("the animation displaces the whole system, the environment included",
                      len(drawn) == 8 and rounded(drawn[0]) == ("C", 0.1155, 0.1155, 0.1155)
                      and rounded(drawn[4]) == ("C", 6.1155, 0.1155, 0.1155),
                      f"{drawn[:5]}")

                await pilot.press("up", "up")
                await pilot.pause(0.4)
                other = app.selected_job()
                check("another job's mode is still the job's to animate",
                      other is not None and other.label == "loose"
                      and geometry.show_mode(14) is True,
                      f"{other and other.label} {geometry.mode_index}")
                geometry._mode_s = 1.0
                shown = geometry.session.atoms
                check("a mode that fits no structure draws the shown atoms unchanged",
                      geometry._apply_mode(shown, other) is shown, f"{geometry.session.atoms}")

        asyncio.run(drive())


def test_the_pane_resolves_a_mode_once_per_geometry():
    print("\nthe mode animation asks the resolver once per shown geometry, not per frame")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import vibrations

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        _multilayer_mode_job(root, "multi", n_freqs=24, n_atoms=8, moving=23)

        calls = []

        async def drive():
            from orcamon.tui.app import MonitorApp
            app = MonitorApp(root, liveness="mtime", notify_mode="off")
            async with app.run_test(size=(180, 50)) as pilot:
                geometry = app.query_one("#geometry")
                table = app.query_one("#job_table")
                deadline = _time.monotonic() + 5
                while not (app.jobs and all(j.status_known for j in app.jobs)) \
                        and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                table.focus()
                await pilot.press("down", "down", "l", "down")
                await pilot.pause(0.4)
                job = app.selected_job()
                before = len(calls)
                geometry.show_mode(23)
                geometry._mode_s = 1.0
                # Five frames of one mode on one geometry: a frame draws
                # through `render`, which applies the mode to the very same
                # atom list the pane shows. Only a count of resolver calls can
                # show that the file read behind one resolution happens once
                # -- how often the pane asks is in no output of the pane's.
                for _ in range(5):
                    geometry.render()
                    geometry._apply_mode(geometry.session.atoms, job)
                check("one resolution for one mode on one geometry, five frames on",
                      len(calls) - before == 1, f"{calls[before:]}")
                # A changed point hands the pane a new atom list, as
                # `geometry_shown` does, and must resolve against it again.
                geometry._apply_mode(list(geometry.session.atoms), job)
                check("a changed geometry resolves again",
                      len(calls) - before == 2, f"{calls[before:]}")

        real = vibrations.resolve_mode

        def counting(job, index, atoms=None):
            calls.append(index)
            return real(job, index, atoms)

        vibrations.resolve_mode = counting
        try:
            asyncio.run(drive())
        finally:
            vibrations.resolve_mode = real


def test_snapshot_prints_a_text_structure():  # noqa: PLR0915
    print("\nsnapshot: text on stdout by default, plain in a file, colour on a tty")
    import json
    import pty
    import re

    with _Tree() as t:
        code, out, err = t.run("snapshot", "opt_done")
        lines = out.splitlines()
        check("exit 0, and the structure is the only thing on stdout, 100x40 cells",
              code == 0 and len(lines) == 40 and all(len(line) == 100 for line in lines),
              f"{code} {len(lines)} lines, {[len(line) for line in lines][:3]} {err}")
        check("and it ends with exactly one newline, so a prompt starts on its own line",
              out.endswith("\n") and not out.endswith("\n\n"), repr(out[-3:]))
        check("redirected, it is plain: no SGR sequence anywhere in the bytes",
              "\x1b" not in out)
        check("the structure is braille, and no summary line is appended",
              "atoms" not in out
              and any(0x2800 < ord(ch) <= 0x28ff for ch in out),
              f"{out[:80]!r}")

        target = t.root.parent / "view.txt"
        code, out, err = t.run("snapshot", "opt_done", "-o", str(target), "--size", "60x20")
        check("with -o it writes the file and keeps the one-line summary",
              code == 0 and out.strip() == f"{target}: 60x20, 3 atoms, cycle 3",
              f"{code} {out!r} {err}")
        body = target.read_text(encoding="utf-8")
        saved = body.splitlines()
        check("the saved file is plain text at the size asked for, no SGR",
              "\x1b" not in body and len(saved) == 20
              and all(len(line) == 60 for line in saved),
              f"{len(saved)} lines, {[len(line) for line in saved][:3]}")
        check("and the file ends with one newline, so git diff shows no missing one",
              body.endswith("\n") and not body.endswith("\n\n"), repr(body[-3:]))

        code, out, err = t.run("snapshot", "opt_done", "--size", "12")
        check("a bad --size is a usage error worded in cells",
              code == 2 and "use COLSxROWS (e.g. 100x40)" in err, err)
        for too_big in ("100000x100000", "0x100", "257x40"):
            code, out, err = t.run("snapshot", "opt_done", "--size", too_big)
            check(f"--size {too_big} is a usage error in cells, not a MemoryError",
                  code == 2 and "cells" in err and "Traceback" not in err
                  and "each side must be 1 to 256 cells" in err, err)

        code, out, err = t.run("snapshot", "opt_done", "--representation", "licorice")
        check("an unknown representation is refused by argparse",
              code == 2 and "invalid choice: 'licorice'" in err, f"{code} {err}")

        cpk = t.run("snapshot", "opt_done")[1]
        space = t.run("snapshot", "opt_done", "--representation", "vdw")[1]
        check("--representation vdw draws a different structure",
              space != cpk and len(space.splitlines()) == 40, f"{space[:40]!r}")
        see = t.run("snapshot", "opt_done", "--see-through")
        check("--see-through renders too",
              see[0] == 0 and len(see[1].splitlines()) == 40, f"{see[0]} {see[2]}")
        measured = t.run("snapshot", "opt_done", "--distances")[1]
        check("--distances adds the bond lengths", measured != cpk)

        nothing = t.root / "nothing"
        nothing.mkdir()
        (nothing / "job.inp").write_text("! XTB SP\n* xyzfile 0 1 missing.xyz\n")
        empty = t.root.parent / "empty.txt"
        code, out, err = t.run("snapshot", "nothing", "-o", str(empty))
        check("a job with no geometry anywhere exits 2 and says so",
              code == 2 and "no geometry to draw" in err and not empty.exists(),
              f"{code} {out} {err}")

        # A frequency job with one imaginary mode (ORCA mode 0) whose 9
        # printed values cover the three drawn atoms.
        modes_job = t.root / "mode_ts"
        modes_job.mkdir()
        (modes_job / "job.inp").write_text(_OPT_FREQ)
        vectors = {0: [0.1, 0.0, 0.0, 0.0, -0.2, 0.0, 0.0, 0.0, 0.3]}
        vectors.update({i: [0.0] * 9 for i in range(1, 9)})
        (modes_job / "job.out").write_text(
            _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
            + _freqs([-100.0, 10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0])
            + _normal_modes(vectors) + DONE + "\n")
        mode_view = t.root.parent / "mode.txt"
        code, out, err = t.run("snapshot", "mode_ts", "-o", str(mode_view),
                               "--mode", "0", "--size", "60x20")
        check("--mode draws a phase of the imaginary mode and says which",
              code == 0 and mode_view.exists()
              and out.strip().endswith("3 atoms, cycle 2, mode 0 at 90 deg"),
              f"{code} {out} {err}")
        code, out, err = t.run("snapshot", "mode_ts", "-o", str(mode_view), "--mode", "999")
        check("a mode the job does not have exits 2 naming the ones it does",
              code == 2 and "available: [0]" in err, err)
        code, out, err = t.run("snapshot", "opt_done", "-o", str(mode_view), "--mode", "0")
        check("a job with a frequency block but no imaginary mode exits 2",
              code == 2 and "available: none" in err, err)
        code, out, err = t.run("snapshot", "opt_maxiter", "-o", str(mode_view), "--mode", "0")
        check("a job with no frequency block exits 2 naming the cause",
              code == 2 and "no frequency block" in err, err)

        # The renderer is the `tui` extra: with rich unimportable, the handler
        # says what to install instead of failing somewhere inside it.
        probe = textwrap.dedent("""
            import sys
            class Refuse:
                def find_spec(self, name, path=None, target=None):
                    if name.split(".")[0] == "rich":
                        raise ImportError("no rich")
                    return None
            sys.meta_path.insert(0, Refuse())
            from orcamon import cli
            args = %s
            code = cli.main(args)
            print("EXIT", code)
        """) % json.dumps(["--root", str(t.root), "--liveness", "mtime",
                           "--no-cache", "snapshot", "opt_done"])
        done = subprocess.run(
            [sys.executable, "-c", probe], capture_output=True, text=True, cwd=HERE,
            env=child_environment())
        check("without the tui extra it names the install line and exits 2",
              "snapshot needs the tui extra: pip install 'orcamon[tui]'"
              in done.stdout + done.stderr and "EXIT 2" in done.stdout,
              f"{done.returncode} {(done.stdout + done.stderr)!r}")

        # On a terminal, the same structure in 256 colours.
        plain = t.run("snapshot", "opt_done")[1]
        master, slave = pty.openpty()
        try:
            child = subprocess.Popen(
                [sys.executable, "-m", "orcamon", "--root", str(t.root),
                 "--liveness", "mtime", "snapshot", "opt_done"],
                stdin=slave, stdout=slave, stderr=subprocess.PIPE,
                env={key: value
                     for key, value in child_environment(
                         TERM="xterm-256color", COLUMNS="120").items()
                     if not key.startswith("TEXTUAL_")})
        finally:
            os.close(slave)
        chunks = []
        while True:
            try:
                data = os.read(master, 65536)
            except OSError:
                break
            if not data:
                break
            chunks.append(data)
        os.close(master)
        child.wait(timeout=60)
        coloured = b"".join(chunks).decode("utf-8", "replace")
        stripped = re.sub(r"\x1b\[[0-9;]*m", "", coloured).replace("\r\n", "\n")
        check("on a tty it emits 256-colour SGR", "\x1b[38;5;" in coloured,
              coloured[:80].encode())
        check("and the same characters as the plain output",
              child.returncode == 0 and stripped == plain,
              f"{child.returncode} {stripped[:60]!r} vs {plain[:60]!r}")


def test_a_text_click_picks_from_the_dot_owner_map():  # noqa: PLR0915
    print("\nD14: a click on a ring, inside it, or on its bond half picks that atom")
    import asyncio
    import math
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core.geometry import atom_radius
    from orcamon.tui.app import MonitorApp

    async def drive(root):  # noqa: PLR0915
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(150, 44)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while ((not app.jobs or not all(job.status_known for job in app.jobs)
                    or pane.session.job is None or pane._pick_map is None)
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            pane.focus()
            await pilot.press("m")
            await pilot.pause(0.2)
            # The eye on +x, so the two carbons' depth difference is depth and
            # not screen distance, and their rings overlap.
            pane.elev, pane.azim = 0.0, 0.0
            pane._input.request()
            await pilot.pause(0.3)
            # A bond must pass through a cell's centre dot row to be a cell
            # "on the bond" the picker can read, so pan the camera by the
            # fraction of a dot its rows are off by.
            preview = pane._pick_map
            if preview is not None:
                _atoms, _view, _frame = preview
                base = _frame.projected[0]
                beyond = [k for k in range(len(_frame.owner))
                          if _frame.owner[k] == 0 and _frame.ink[k]
                          and math.hypot(k % _frame.dots_w - base[0],
                                         k // _frame.dots_w - base[1])
                          > 0.28 * 1.70 * _frame.scale + 1]
                if beyond:
                    row = beyond[len(beyond) // 2] // _frame.dots_w
                    shift = 0 if row % 4 in (1, 2) else (1 - row) % 4
                    pane.pan = (0.0, 0.0, shift / _frame.scale)
                    pane._input.request()
                    await pilot.pause(0.3)
            check("the text pane stores a map with the atoms and view it describes",
                  pane._pick_map is not None
                  and pane._pick_map[0] is pane.session.atoms,
                  f"{pane._pick_map}")
            atoms, view, frame = pane._pick_map
            radius = atom_radius("C", "cpk", True) * frame.scale
            check("this carbon's ring is several cells across", radius >= 4.0,
                  f"R {radius:.1f} dots")
            centre = (int(round(frame.projected[0][0])), int(round(frame.projected[0][1])))
            far = (int(round(frame.projected[1][0])), int(round(frame.projected[1][1])))

            def owned_dots(atom, ink_only=True):
                return [k for k in range(len(frame.owner))
                        if frame.owner[k] == atom and (not ink_only or frame.ink[k])]

            # A centre row of the cell, so the clicked dot IS one of the four
            # centre dots the picker reads first.
            def on_centre_row(k):
                return (k // frame.dots_w) % 4 in (1, 2)

            ring = [k for k in owned_dots(0) if on_centre_row(k)
                    and 4 < math.hypot(k % frame.dots_w - centre[0],
                                       k // frame.dots_w - centre[1]) <= radius]
            inside = [k for k in owned_dots(0) if on_centre_row(k)
                      and 2 < math.hypot(k % frame.dots_w - centre[0],
                                         k // frame.dots_w - centre[1]) < radius - 1]
            bond = [k for k in owned_dots(0) if on_centre_row(k)
                    and math.hypot(k % frame.dots_w - centre[0],
                                   k // frame.dots_w - centre[1]) > radius + 1]
            overlap = [k for k in owned_dots(0) if on_centre_row(k)
                       and math.hypot(k % frame.dots_w - far[0],
                                      k // frame.dots_w - far[1])
                       < atom_radius("C", "cpk", True) * frame.scale - 1]
            check("the scene gives a ring cell, an inside cell, a bond half and an overlap",
                  ring and inside and bond and overlap,
                  f"{len(ring)} ring, {len(inside)} inside, {len(bond)} bond, {len(overlap)} overlap")

            async def click(cell, label):
                dx = pane.content_region.x - pane.region.x
                dy = pane.content_region.y - pane.region.y
                pane.set_selection(())
                await pilot.click("#geometry", offset=(cell[0] + dx, cell[1] + dy))
                await pilot.pause(0.05)
                check(label, pane.session.picks == (0,), f"{pane.session.picks}")

            dot = ring[len(ring) // 2]
            ring_cell = (dot % frame.dots_w // 2, dot // frame.dots_w // 4)
            check("the ring cell clicked is two or more cells from the centre",
                  math.hypot(ring_cell[0] * 2 + 1 - centre[0],
                             ring_cell[1] * 4 + 2 - centre[1]) // 2 >= 2)
            await click(ring_cell, "a cell on the ring, away from the centre, picks the atom")

            dot = inside[len(inside) // 2]
            await click((dot % frame.dots_w // 2, dot // frame.dots_w // 4),
                        "a cell inside the ring, away from the centre, picks the atom")

            dot = bond[len(bond) // 2]
            await click((dot % frame.dots_w // 2, dot // frame.dots_w // 4),
                        "a cell on the atom's half of a bond, beyond its ring, picks the atom")

            dot = overlap[len(overlap) // 2]
            await click((dot % frame.dots_w // 2, dot // frame.dots_w // 4),
                        "where two rings overlap the nearer atom is picked")

            # A pick is left out of the stored view, so ringing an atom does
            # not invalidate the map the click reads.
            pane.set_selection((1,))
            pane.refresh()
            await pilot.pause(0.1)
            atoms, view, frame = pane._pick_map
            check("the stored view carries neither the picks nor the group",
                  view.selected == () and view.group == frozenset(), f"{view}")
            pane.set_selection(())
            await click(ring_cell, "a click still reads the map after a pick was drawn")

            # A view change before the next frame is drawn: the stored map
            # describes the old view, so the click falls back to `pick_atom`
            # and, this far from every centre, finds nothing.
            pane.set_selection(())
            stale = pane._pick_map
            pane.azim += 40.0
            pane.on_click(_click_event(pane, ring_cell[0], ring_cell[1]))
            check("a click after the view moved but before the frame did falls back",
                  pane.session.picks == () and pane._pick_map is stale,
                  f"{pane.session.picks}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # C0 in front of C1 (their rings overlap), and C2 bonded to C0 on
        # the other side, far enough that C0's half of that bond is drawn
        # beyond its own ring.
        _atoms_job(root, "pair", [("C", 0.0, -0.3, 0.0), ("C", -1.5, 0.3, 0.0),
                                  ("C", 0.0, 1.2, 0.06)])
        asyncio.run(drive(root))


def test_a_text_click_falls_back_when_the_map_cannot_decide():  # noqa: PLR0915
    print("\nD14: empty space falls back to pick_atom; an animating mode or a new "
          "view drops the map")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(150, 44)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while ((not app.jobs or not all(job.status_known for job in app.jobs)
                    or pane.session.job is None or pane._pick_map is None)
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            app._select_label("tiny")
            deadline = _time.monotonic() + 3
            while pane.session.job is None or pane.session.job.label != "tiny":
                await pilot.pause(0.05)
                if _time.monotonic() > deadline:
                    break
            pane.focus()
            await pilot.press("m")
            await pilot.pause(0.2)
            atoms, view, frame = pane._pick_map
            hx = int(round(frame.projected[0][0]))
            hy = int(round(frame.projected[0][1]))
            cell = (hx // 2, hy // 4)
            check("the hydrogen is a small atom drawn as its own braille dot",
                  frame.dot_at(hx, hy)[1] != 0
                  and frame.owner[hy * frame.dots_w + hx] == 0,
                  f"R {0.28 * 1.1 * frame.scale:.2f}")
            dx = pane.content_region.x - pane.region.x
            dy = pane.content_region.y - pane.region.y
            await pilot.click("#geometry", offset=(cell[0] + dx, cell[1] - 1 + dy))
            await pilot.pause(0.05)
            check("an empty cell within PICK_RADIUS_CELLS of a dot atom still picks it",
                  pane.session.picks == (0,), f"{pane.session.picks}")

            # A mode animating: no animated frame can have a stored map.
            app._select_label("mode")
            deadline = _time.monotonic() + 3
            while pane.session.job is None or pane.session.job.label != "mode":
                await pilot.pause(0.05)
                if _time.monotonic() > deadline:
                    break
            await pilot.pause(0.2)
            pane.focus()
            await pilot.press("i")
            await pilot.pause(0.2)
            check("a mode plays and the pane stores no map while it does",
                  pane.mode_index is not None and pane._pick_map is None,
                  f"{pane.mode_index} {pane._pick_map}")
            pane.on_click(_click_event(pane, cell[0], cell[1] - 1))
            check("a click while a mode plays is decided by pick_atom, and this one "
                  "lands on nothing", pane.session.picks == (), f"{pane.session.picks}")
            await pilot.press("i")
            await pilot.pause(0.2)

            # No atoms: the pane is blank, stores no map, and a click picks
            # nothing.
            app._select_label("blank")
            deadline = _time.monotonic() + 3
            while pane.session.job is None or pane.session.job.label != "blank":
                await pilot.pause(0.05)
                if _time.monotonic() > deadline:
                    break
            await pilot.pause(0.2)
            check("a job with no geometry draws nothing and stores no map",
                  pane.render() == "" and pane._pick_map is None, f"{pane._pick_map}")
            pane.on_click(_click_event(pane, 2, 2))
            check("a click on the blank pane picks nothing", pane.session.picks == (),
                  f"{pane.session.picks}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _atoms_job(root, "tiny", [("H", 0.0, 0.0, 0.0), ("Br", 0.0, 16.0, 0.0),
                                  ("Br", 0.0, -16.0, 0.0)])
        mode = root / "mode"
        mode.mkdir()
        (mode / "job.inp").write_text(_OPT_FREQ)
        vectors = {0: [0.1, 0.0, 0.0, 0.0, -0.2, 0.0, 0.0, 0.0, 0.3]}
        vectors.update({i: [0.0] * 9 for i in range(1, 9)})
        (mode / "job.out").write_text(
            _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
            + _freqs([-100.0, 10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0])
            + _normal_modes(vectors) + DONE + "\n")
        blank = root / "blank"
        blank.mkdir()
        (blank / "job.inp").write_text("! r2SCAN-3c\n* xyz 0 1\n*\n")
        asyncio.run(drive(root))


def test_the_pane_and_snapshot_need_no_numpy_or_pillow():
    """The pane and the snapshot are pure Python plus Rich.

    No command's output can show that a module failed to import numpy: on a
    machine that has it installed the test would pass whatever the source
    said, and on one that lacks it the failure changes shape with the
    environment. Import purity is therefore pinned in the source, the
    exception CLAUDE.md allows (the same reason the terminal-free probe reads
    imports). `build/core.py` imports numpy on purpose -- it is the chemistry
    tier's own scientific stack, not the pane's -- so `build/` is left out.
    """
    print("\nthe pane and the snapshot import no numpy and no Pillow")
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    forbidden = re.compile(r"^[ \t]*(?:import|from)[ \t]+(numpy|PIL)\b", re.MULTILINE)
    files = sorted((root / "src" / "orcamon" / "tui").glob("*.py"))
    files += sorted((root / "src" / "orcamon" / "shared").glob("*.py"))
    files.append(root / "src" / "orcamon" / "cli" / "commands" / "snapshot.py")
    check("the scan covers the pane's modules and the snapshot handler",
          len(files) >= 5
          and any(path.name == "geometry_text.py" for path in files)
          and any(path.name == "snapshot.py" for path in files),
          f"{[path.name for path in files]}")
    found = [(path.name, match.group(0).strip())
             for path in files
             for match in forbidden.finditer(path.read_text(encoding="utf-8"))]
    check("no module of the pane or the snapshot imports numpy or Pillow",
          not found, f"{found}")

    metadata = (root / "pyproject.toml").read_text(encoding="utf-8")
    check("pyproject has no images extra and requires neither numpy nor pillow",
          "images =" not in metadata
          and "numpy" not in metadata.lower()
          and "pillow" not in metadata.lower(),
          f"{[line for line in metadata.splitlines() if 'numpy' in line.lower() or 'pillow' in line.lower()]}")


def test_the_pane_opens_with_every_hydrogen_shown():
    print("\nD10: the pane hides no hydrogen at any size")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp, TextGeometry

    check("the pane keeps the shared hydrogens default",
          TextGeometry.HYDROGENS_BY_DEFAULT_UP_TO is None)

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(120, 40)) as pilot:
            pane = app.query_one("#geometry")
            shown = {}
            for label in ("h61", "h133"):
                app._select_label(label)
                deadline = _time.monotonic() + 4
                while (pane.session.job is None or pane.session.job.label != label) \
                        and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                shown[label] = pane._show_hydrogens()
            return shown

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _hydrogen_job(root, "h61", 61)
        _hydrogen_job(root, "h133", 133)
        shown = asyncio.run(drive(root))
    check("the pane shows hydrogens at 61 and 133 atoms",
          shown == {"h61": True, "h133": True}, f"{shown}")

    async def text_frame(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(120, 40)) as pilot:
            pane = app.query_one("#geometry")
            app._select_label("h133")
            deadline = _time.monotonic() + 4
            while (pane.session.job is None or pane.session.job.label != "h133"
                   or pane._pick_map is None) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            atoms, _view, frame = pane._pick_map
            hydrogens = [i for i, atom in enumerate(atoms) if atom[0] == "H"]
            shown = sum(1 for i in hydrogens
                        if any(owner == i for owner in frame.owner))
            pane.focus()
            await pilot.press("h")
            deadline = _time.monotonic() + 2
            while pane._pick_map is not None and pane._pick_map[2] is frame \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            hidden_frame = pane._pick_map[2]
            hidden = sum(1 for i in hydrogens
                         if any(owner == i for owner in hidden_frame.owner))
            return shown, hidden

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _atoms_job(root, "h133", geometry_fixture())
        shown, hidden = asyncio.run(text_frame(root))
        check("the pane draws the hydrogens of a 133-atom job, and h drops them",
              shown > 0 and hidden == 0, f"{shown} shown, {hidden} hidden")


def test_a_scrubbed_cycle_without_coordinates_draws_the_borrowed_cycles_orders():
    print("\na scrubbed cycle that printed no coordinates draws the bond orders "
          "of the cycle whose geometry it borrows")
    import tempfile
    from pathlib import Path

    from support.fixtures import _CYCLE, _OPT_FREQ, _coords

    from orcamon.core.job import Job
    from orcamon.core.liveness import Liveness
    from orcamon.tui.app import TextGeometry

    def mayer(order):
        return ("Mayer bond orders larger than 0.100000\n"
                f"B(  0-O ,  1-H ) :   {order:.4f} B(  0-O ,  2-H ) :   {order:.4f}\n\n")

    def energy(value):
        return f"FINAL SINGLE POINT ENERGY     {value:.9f}\n"

    # Cycle 3 prints an energy and no coordinates, so it borrows cycle 2's.
    out = "".join([
        _CYCLE.format(n=1) + "\n", _coords(0.0), "\n", mayer(0.91), energy(-76.1),
        _CYCLE.format(n=2) + "\n", _coords(0.1), "\n", mayer(0.92), energy(-76.2),
        _CYCLE.format(n=3) + "\n", energy(-76.3),
        _CYCLE.format(n=4) + "\n", _coords(0.3), "\n", mayer(0.94), energy(-76.4)])
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "run"
        folder.mkdir()
        (folder / "job.inp").write_text(_OPT_FREQ)
        (folder / "job.out").write_text(out)
        job = Job(folder, "job", Path(tmp))
        job.refresh(Liveness(True, "process"))
        job.publish()
        # The pane is shown what the chart hands it: a point of the snapshot.
        scrubbed = next(p for p in job.snapshot.state.points if p.cycle == 3)
        pane = TextGeometry()
        pane.session.show(job, scrubbed, job.snapshot)
        shown = pane.session.atoms_for(job, scrubbed)
        second = next(p for p in job.snapshot.state.points if p.cycle == 2)
        check("the pane shows cycle 2's geometry for cycle 3", shown is second.atoms, "")
        orders, label = pane._orders_for(job, scrubbed)
        check("and draws cycle 2's orders, not the newest cycle's",
              orders is not None and orders.orders == {(0, 1): 0.92, (0, 2): 0.92}
              and label is None, f"{orders} {label}")


def test_the_pane_draws_bond_orders_from_the_shown_point():  # noqa: PLR0915
    print("\nD16: orders come from the shown point, fall back to the first printed "
          "geometry while following, and are read once per point")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import bondorders as bondorders_module
    from orcamon.shared import geometry_text
    from orcamon.tui.app import MonitorApp, RotatableGeometryImage, TextGeometry

    check("the pane reads its orders through the shared pane method",
          TextGeometry._orders_for is RotatableGeometryImage._orders_for)

    async def drive(root):  # noqa: PLR0915
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(140, 40)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while ((not app.jobs or not all(job.status_known for job in app.jobs)
                    or pane.session.job is None or pane._pick_map is None)
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            app._select_label("orders")
            deadline = _time.monotonic() + 3
            while (pane.session.job is None or pane.session.job.label != "orders") \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await pilot.pause(0.3)
            job = pane.session.job

            counted = []
            real_for_point = bondorders_module.for_point

            def counting(job_arg, point):
                counted.append(point)
                return real_for_point(job_arg, point)

            bondorders_module.for_point = counting
            try:
                orders, label = pane._orders_for(job, None)
                check("(a) following the job borrows the first printed geometry's orders",
                      orders is not None and label == "cycle 1", f"{orders} {label}")
                atoms, view, frame = pane._pick_map
                width, height = frame.width, frame.height
                plain = geometry_text.render_dots(
                    atoms, width, height, view, pane.session.qm_region(job),
                    pane._bonds_for(atoms))
                mx = int((frame.projected[0][0] + frame.projected[1][0]) / 2)
                my = int((frame.projected[0][1] + frame.projected[1][1]) / 2)
                check("(a) the text pane draws the double's second line",
                      frame.to_text() != plain.to_text()
                      and frame.dot_at(mx, my + 2)[1] != 0 and plain.dot_at(mx, my + 2)[1] == 0,
                      f"{frame.dot_at(mx, my + 2)} {plain.dot_at(mx, my + 2)}")

                before = len(counted)
                pane.focus()
                for _ in range(10):
                    await pilot.press("right")
                    await pilot.pause(0.05)
                check("the cache reads one block per (job, point), through 10 rocking frames",
                      len(counted) - before == 0 and len(counted) <= 2,
                      f"{len(counted)} calls")
            finally:
                bondorders_module.for_point = real_for_point

            check("(a) the border title names the borrowed block's geometry",
                  (app.update_detail(), "orders: cycle 1" in pane.border_title)[1],
                  f"{pane.border_title!r}")

            # (c) a point scrubbed to that has no block draws none. The
            # chart's own scrub would re-follow the job on the next update,
            # so the pane is shown the point and titled directly.
            pane.show_job(job, job.state.points[-1])
            app._title_geometry(pane, job, job.state.points[-1], app.query_one("#chart"))
            orders, label = pane._orders_for(job, job.state.points[-1])
            check("(c) a scrubbed point with no block draws no orders and names none",
                  orders is None and label is None and "orders:" not in pane.border_title,
                  f"{orders} {label} {pane.border_title!r}")

            # (b) a pending edit draws none.
            pane.show_job(job, None)
            pane.set_selection((0, 1))
            pane.focus()
            await pilot.press("e")
            await pilot.pause(0.2)
            await pilot.press(*"1.2")
            await pilot.press("enter")
            await pilot.pause(0.2)
            check("(b) a pending edit draws no orders",
                  bool(pane.session.edits) and pane._orders_for(job, None) == (None, None),
                  f"{len(pane.session.edits)} edits")
            await pilot.press("escape")
            await pilot.press("escape")
            await pilot.pause(0.2)

            # (d) a mode animating draws none.
            app._select_label("orders_mode")
            deadline = _time.monotonic() + 3
            while (pane.session.job is None or pane.session.job.label != "orders_mode") \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await pilot.pause(0.2)
            mode_job = pane.session.job
            pane.focus()
            await pilot.press("i")
            await pilot.pause(0.2)
            check("(d) a mode animating draws no orders",
                  pane.mode_index is not None
                  and pane._orders_for(mode_job, None) == (None, None),
                  f"{pane.mode_index} {pane._orders_for(mode_job, None)}")
            await pilot.press("i")
            await pilot.pause(0.2)

            # (e) a multilayer job: the block is numbered over the subsystem
            # and `for_point` maps it onto the whole-system pair.
            from orcamon.core.job import Job
            from orcamon.core.parser import GeometryPoint

            multi_dir = root / "multi"
            multi_dir.mkdir()
            (multi_dir / "job.inp").write_text(
                "! QM/XTB\n%qmmm\n  QMAtoms {2:4} end\nend\n* xyz 0 1\n"
                + "".join(f"C {k} 0 0\n" for k in range(6)) + "*\n")
            multi = Job(multi_dir, "multi", root)
            whole = [(element, k * 1.3, 0.0, 0.0) for k, element in enumerate("CCCCOO")]
            multi.state.orca.qm_atom_indices = {2, 3}
            multi.state.orca.link_atoms = 0
            multi.state.atoms = whole
            multi.state.points = [GeometryPoint(None, 1, atoms=whole,
                                                bond_orders={(0, 1): 2.0})]
            multi.state.start_atoms = whole
            orders, label = pane._orders_for(multi, None)
            check("(e) the subsystem block reaches the whole-system pair through for_point",
                  orders is not None and (2, 3) in orders.orders
                  and orders.orders[(2, 3)] == 2.0, f"{orders}")

            # (f) a finished xtb job's result geometry reads its wbo file.
            from orcamon.core.geometry import FileGeometry

            xtb_dir = root / "xtb_run"
            xtb_dir.mkdir()
            (xtb_dir / "xtb.wbo").write_text("           2           1  2.0000000000\n")
            xtb = Job(xtb_dir, "xtb_run", root, program="xtb")
            result = [("C", 0.0, 0.0, 0.0), ("O", 1.2, 0.0, 0.0)]
            xtb.file_geometry = FileGeometry(result, "xtb.xyz")
            xtb.state.result_geometry_file = "xtb.xyz"
            xtb.state.xtb.namespace = "xtb"
            orders, label = pane._orders_for(xtb, None)
            check("(f) a finished xtb result geometry draws the double from its wbo",
                  orders is not None and orders.source == "Wiberg"
                  and orders.orders.get((0, 1)) == 2.0, f"{orders}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _orders_job(root)
        _orders_mode_job(root)
        asyncio.run(drive(root))


def test_text_fog_mixes_only_the_far_third():
    print("\ntext fog mixes each depth third toward the background, and nothing is dim")
    from orcamon.core.geometry import FOG, View, element_color
    from orcamon.shared import geometry_text

    # Depths (eye on +x) are the x coordinates: -3 far, 0 middle, +3 near.
    atoms = [("N", -3.0, 0.0, 0.0), ("O", 0.0, 2.0, 0.0), ("S", 3.0, -2.0, 0.0)]
    view = View(elev=0, azim=0, show_labels=False)
    frame = geometry_text.render_dots(atoms, 30, 15, view)
    for i, (element, step) in enumerate([("N", 5 / 6), ("O", 1 / 2), ("S", 1 / 6)]):
        got = _text_dot_colour(frame, i)
        want = geometry_text._mix(element_color(element, view.background),
                                  view.background, FOG * step)
        check(f"the {element} takes the {FOG * step:.2f} mix of its depth third (+/-1)",
              max(abs(a - b) for a, b in zip(got, want)) <= 1, f"{got} vs {want}")

    text = geometry_text.render(atoms, 30, 15, view)
    check("no span carries dim, with fog on",
          all(not (span.style and span.style.dim) for span in text.spans))
    clear = geometry_text.render(atoms, 30, 15, View(elev=0, azim=0, fog=False))
    check("no span carries dim, with fog off",
          all(not (span.style and span.style.dim) for span in clear.spans))


def test_text_fog_holds_still_under_rotation():
    print("\ntext fog mixes a cell by its depth, not by the frame's own depth range")
    from orcamon.core.geometry import View
    from orcamon.shared import geometry_text

    # The sulfur sits at depth 0 from both views (eye on +x, then on -x).
    # The carbons put the frame's own depth range at [-1, 3] from the first
    # and [-3, 1] from the second, whose far thirds start at +0.33 and -1.67:
    # read off those, the sulfur was dimmed from one side and not the other.
    atoms = [("S", 0.0, 0.0, 2.0), ("C", 3.0, 2.5, 0.0), ("C", -1.0, -2.5, 0.0),
             ("C", -1.0, 2.5, -1.0), ("C", -1.0, -2.5, -1.0)]

    def sulfur_colour(azim):
        frame = geometry_text.render_dots(atoms, 40, 20,
                                          View(elev=0, azim=azim, show_labels=False))
        return _text_dot_colour(frame, 0)

    front, back = sulfur_colour(0), sulfur_colour(180)
    check("a fixed-depth cell keeps its colour from both sides", front == back,
          f"{front} vs {back}")


def test_the_chart_arrows_follow_the_plotted_x():
    print("\nthe chart's arrows move the ring to the dot left or right on screen, not by step")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            def step():
                point = chart.selected_point()
                return None if point is None else point.scan_step

            check("the chart is the scan profile, one dot per step",
                  chart._mode == "scan" and len(chart._points) == 3,
                  f"{chart._mode} {len(chart._points)}")
            check("following starts on the newest step (step 3)",
                  chart.following and chart.selected_index == 2,
                  f"{chart.following} {chart.selected_index}")

            chart.focus()
            await pilot.press("right")
            await pilot.pause(0.2)
            check("right moves to the dot to its right, step 2 (the coordinate falls)",
                  step() == 2, f"{step()}")
            await pilot.press("right")
            await pilot.pause(0.2)
            check("right again moves to step 1, the rightmost dot",
                  step() == 1, f"{step()}")
            await pilot.press("right")
            await pilot.pause(0.2)
            check("right at the rightmost dot stays on step 1",
                  step() == 1, f"{step()}")
            await pilot.press("left")
            await pilot.pause(0.2)
            check("left moves back to step 2", step() == 2, f"{step()}")

            await pilot.press("end")
            await pilot.pause(0.2)
            await pilot.press("left")
            await pilot.pause(0.2)
            check("end follows the newest step again and left there does not move",
                  chart.following and chart.selected_index == 2,
                  f"{chart.following} {chart.selected_index}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "scan"
        d.mkdir(parents=True)
        (d / "job.inp").write_text("! B97-3c Scan\n%maxcore 1000\n* xyz 0 1\n"
                                   "O 0 0 0\nH 0.9 0 0\n*\n")
        (d / "job.out").write_text(_scan([(2.0, -80.0), (1.5, -80.1), (1.0, -80.2)]))
        asyncio.run(drive(root))


def test_the_border_carries_the_drawn_scans_geometry_energy():
    print("\nthe geometry pane's border carries the selected scan step's energy, "
          "from the first step")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            title = lambda: app.query_one("#geometry").border_title

            check("following the scan shows the newest step's energy and its height "
                  "above the first step",
                  "· scan step 3 · cycle 2 · -80.200000 Eh · -525.1 kJ/mol "
                  "from the first step" in title(), repr(title()))

            chart.focus()
            await pilot.press("right")
            await pilot.pause(0.2)
            check("scrubbing one step changes both numbers with it",
                  "· scan step 2 · cycle 2 · -80.100000 Eh · -262.5 kJ/mol "
                  "from the first step" in title(), repr(title()))

            app.query_one("#geometry").focus()
            await pilot.press("s")
            await pilot.press(*"0 1")
            await pilot.press("enter")
            await pilot.pause(0.2)
            picked = title()
            check("the energy comes before the picks' measurement in the border",
                  "Eh" in picked and "distance 0-1" in picked
                  and picked.index("Eh") < picked.index("distance"), repr(picked))

            chart.focus()
            await pilot.press("a")
            await pilot.pause(0.2)
            check("a plots all cycles and the baseline words follow it",
                  "· -80.200000 Eh · -527.7 kJ/mol from the first geometry" in title(),
                  repr(title()))
            await pilot.press("a")
            await pilot.pause(0.2)
            check("a again returns to the profile and to `the first step`",
                  "· -80.200000 Eh · -525.1 kJ/mol from the first step" in title(),
                  repr(title()))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "scan"
        d.mkdir(parents=True)
        (d / "job.inp").write_text("! B97-3c Scan\n%maxcore 1000\n* xyz 0 1\n"
                                   "O 0 0 0\nH 0.9 0 0\n*\n")
        (d / "job.out").write_text(_scan([(2.0, -80.0), (1.5, -80.1), (1.0, -80.2)]))
        asyncio.run(drive(root))


def test_the_border_quotes_a_borrowed_cycles_geometry_energy():
    print("\na cycle that printed no coordinates shows the borrowed cycle's energy")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and len(chart._points) == 4) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            title = lambda: app.query_one("#geometry").border_title

            chart.focus()
            await pilot.press("left")
            await pilot.pause(0.2)
            check("scrubbed to a cycle with no coordinates, the border names the "
                  "cycle it borrows and shows that cycle's energy",
                  "· cycle 3: not printed, showing cycle 2 · -80.100000 Eh · "
                  "-262.5 kJ/mol from the first geometry" in title()
                  and not chart.following, repr(title()))
            await pilot.press("right")
            await pilot.pause(0.2)
            check("and the newest cycle's own energy comes back with it",
                  "· cycle 4 · -80.300000 Eh · -787.6 kJ/mol "
                  "from the first geometry" in title(), repr(title()))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "opt"
        d.mkdir(parents=True)
        (d / "job.inp").write_text("! B97-3c Opt\n%maxcore 1000\n* xyz 0 1\n"
                                   "O 0 0 0\nH 0.96 0 0\nH -0.24 0.93 0\n*\n")
        (d / "job.out").write_text(
            _opt(4, [-80.0, -80.1, -80.2, -80.3], coords_at={1, 2, 4})
            + "\n" + DONE + "\n")
        asyncio.run(drive(root))


def test_the_border_leaves_the_energy_out_until_it_is_printed():
    """On master the border holds no Eh either: this case is the absence
    working, so the test passes there too."""
    print("\na newest geometry with no energy yet leaves the energy out of the border")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            titles = []
            title = lambda: app.query_one("#geometry").border_title
            for _ in range(20):
                titles.append(title())
                await pilot.pause(0.05)
            check("the newest printed geometry is cycle 3, and the border names it",
                  any(text.endswith("· cycle 3") for text in titles), repr(titles[-5:]))
            check("no stale absolute or relative energy is passed off as cycle 3's",
                  all("Eh" not in text and "kJ/mol" not in text for text in titles),
                  repr(titles[-5:]))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "opt"
        d.mkdir(parents=True)
        (d / "job.inp").write_text("! B97-3c Opt\n%maxcore 1000\n* xyz 0 1\n"
                                   "O 0 0 0\nH 0.96 0 0\nH -0.24 0.93 0\n*\n")
        (d / "job.out").write_text(
            _opt(2, [-80.0, -80.1]) + "\n" + _CYCLE.format(n=3) + "\n"
            + _coords(0.3) + "\n")
        asyncio.run(drive(root))


def test_the_border_carries_a_single_points_geometry_energy():
    print("\na finished single point shows its geometry's energy, with no baseline")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and chart._mode == "scf") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            title = app.query_one("#geometry").border_title
            check("the chart is the single point's SCF iterations",
                  chart._mode == "scf", chart._mode)
            check("the border holds the energy in Eh and no kJ/mol baseline",
                  "-76.100000 Eh" in title and "kJ/mol" not in title, repr(title))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "sp"
        d.mkdir(parents=True)
        (d / "job.inp").write_text("! B97-3c\n* xyz 0 1\nO 0 0 0\nH 0.96 0 0\n"
                                   "H -0.24 0.93 0\n*\n")
        (d / "job.out").write_text(
            "     SCF ITERATIONS\n"
            "    1    -76.10000000    0.0000e+00\n"
            + _coords(0.0)
            + "\nFINAL SINGLE POINT ENERGY    -76.100000000\n" + DONE + "\n")
        asyncio.run(drive(root))


def test_the_border_keeps_the_base_geometrys_energy_under_a_draft():
    print("\na live draft preview shows the base geometry's energy, unmarked, "
          "before the picks and the DRAFT")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and pane.session.job is not None) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            pane.set_selection((0, 1))
            pane.focus()
            await pilot.press("e")
            for _ in range(6):
                await pilot.press("backspace")
            await pilot.press(*"1.2")
            await pilot.press("enter")
            await pilot.pause(0.2)
            title = pane.border_title
            check("the preview keeps the base cycle's energy, with no draft mark on it",
                  "· cycle 2 · -80.100000 Eh · -262.5 kJ/mol "
                  "from the first geometry" in title
                  and title.count("DRAFT") == 1, repr(title))
            check("the order is geometry · energy · measurement · DRAFT",
                  title.index("-80.100000 Eh") < title.index("distance 0-1")
                  < title.index("DRAFT"), repr(title))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        root.mkdir()
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_pane_carries_a_multilayer_cycles_energy():
    print("\na multilayer cycle drawn as the whole system carries that cycle's energy")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and len(chart._points) == 3) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            title = lambda: app.query_one("#geometry").border_title

            check("following draws the file geometry, which carries no energy",
                  title().endswith("input geometry, start.xyz")
                  and "Eh" not in title() and "kJ/mol" not in title(), repr(title()))

            chart.focus()
            await pilot.press("left")
            await pilot.pause(0.2)
            check("scrubbed to a cycle, the subsystem-only wording stays and the "
                  "cycle's own energy follows, unmarked",
                  "· cycle 2: subsystem only, showing input geometry, start.xyz · "
                  "-80.100000 Eh · -262.5 kJ/mol from the first geometry" in title()
                  and title().count("subsystem only") == 1, repr(title()))
            await pilot.press("left")
            await pilot.pause(0.2)
            check("an earlier cycle carries its own energy against the same baseline",
                  "· cycle 1: subsystem only, showing input geometry, start.xyz · "
                  "-80.000000 Eh · +0.0 kJ/mol from the first geometry" in title(),
                  repr(title()))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        root.mkdir()
        _multilayer_cycles(root)
        asyncio.run(drive(root))


def test_the_border_carries_an_irc_points_geometry_energy():
    print("\nan IRC point's border carries its own energy and ORCA's dE from the TS")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root, assert_ts, scrub=True):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            title = lambda: app.query_one("#geometry").border_title
            assert_ts(title)
            if not scrub:
                return
            chart.focus()
            await pilot.press("left")
            await pilot.pause(0.2)
            check("backward 0 carries its own energy and ORCA's row dE",
                  title().endswith("· IRC backward 0 · -100.000797 Eh · "
                                   "-2.1 kJ/mol from the TS"), repr(title()))
            await pilot.press("end")
            await pilot.pause(0.2)
            check("end returns to the TS and its zero",
                  title().endswith("· IRC TS · -100.000000 Eh · "
                                   "+0.0 kJ/mol from the TS"), repr(title()))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "full"
        irc_tree(root)
        asyncio.run(drive(root, lambda title: check(
            "the TS reads its energy and a signed zero relative to itself",
            title().endswith("· IRC TS · -100.000000 Eh · "
                             "+0.0 kJ/mol from the TS"), repr(title()))))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "drawn_none"
        irc_tree(root)
        (root / "job_IRC_Full_trj.xyz").unlink()
        (root / "start.xyz").unlink()
        asyncio.run(drive(root, lambda title: check(
            "a TS with no coordinates to draw still shows its energy",
            "· IRC TS: not printed, showing none · -100.000000 Eh · "
            "+0.0 kJ/mol from the TS" in title(), repr(title())), scrub=False))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "no_energy"
        irc_tree(root)
        (root / "job.out").write_text(
            IRC_OUT.replace("FINAL SINGLE POINT ENERGY      -100.000000000000\n", "")
            .strip("\n") + "\n")
        asyncio.run(drive(root, lambda title: check(
            "a TS whose energy never printed shows no energy at all",
            "Eh" not in title() and "kJ/mol" not in title(), repr(title())), scrub=False))


def test_the_border_carries_a_path_points_geometry_energy():
    print("\nNEB, CREST ensemble, ORCA-DOCKER and a live search carry their points' energies")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root, key, want):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            chart.focus()
            await pilot.press(key)
            await pilot.pause(0.2)
            title = app.query_one("#geometry").border_title
            check(want, want.replace("\n", " ") in title, repr(title))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        neb_tree(root / "neb")
        asyncio.run(drive(root, "left", "· NEB image 1 · -99.995000 Eh · "
                                        "+13.1 kJ/mol from image 0"))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        done = root / "crest_done"
        done.mkdir(parents=True)
        (done / "crest.out").write_text(CREST_DONE_LOG)
        (done / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)
        asyncio.run(drive(root, "right", "· conformer 2 · -12.510000 Eh · "
                                         "+6.1 kJ/mol from the lowest"))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        docker_job(root / "docker")
        asyncio.run(drive(root, "right", "· structure 3 · -10.005000 Eh · "
                                         "+13.1 kJ/mol from the lowest"))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        live = root / "crest_running"
        live.mkdir(parents=True)
        (live / "crest.out").write_text(CREST_RUNNING_LOG)
        (live / "mol.xyz").write_text(WATER_XYZ)
        (live / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)
        asyncio.run(drive(root, "right", "· conformer 2 · -12.510000 Eh · "
                                         "+6.1 kJ/mol from the lowest · "
                                         "running · provisional (not a result)"))


def test_the_job_tree_folds():  # noqa: PLR0915
    print("\nthe job list is a tree of folders and files that folds and its folders count "
          "what needs a look (D2, D8, D9, D10)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    opened_all = ["dir:a", "dir:a/bad", "a/bad", "dir:a/ok", "a/ok",
                  "dir:b/c/deep", "b/c/deep", "dir:top", "top"]
    # The starting folds (D2): the first job's branch open, the rest closed.
    opened_first = ["dir:a", "dir:a/bad", "a/bad", "dir:a/ok",
                    "dir:b/c/deep", "dir:top"]
    closed_all = ["dir:a", "dir:b/c/deep", "dir:top"]

    async def drive(root):  # noqa: PLR0915
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")
            table.focus()
            deadline = _time.monotonic() + 5
            while (not (app.jobs and all(j.status_known for j in app.jobs))
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            # D2's folds are decided at the first scan after which every job
            # is parsed; this pause lets that apply reach the table.
            await pilot.pause(0.3)

            keys = lambda: [row.key.value for row in table.ordered_rows]
            cursor_key = lambda: keys()[table.cursor_coordinate.row]

            check("the tree opens on the first job (a/bad): its branch open and "
                  "every other folder closed, and a closed folder still counts the "
                  "failed job under it (D2, D9, D10)",
                  keys() == opened_first
                  and str(table.get_cell("dir:a", "job")) == "▾ a/"
                  and table.get_cell("dir:a", "status").plain == "1 fail"
                  and table.get_cell("dir:a/bad", "status").plain == ""
                  and str(table.get_cell("a/bad", "job")) == "      job.out",
                  f"{keys()} {table.get_cell('dir:a', 'status')!r} "
                  f"{table.get_cell('dir:a/bad', 'status')!r} "
                  f"{table.get_cell('a/bad', 'job')!r}")

            await pilot.press("W")
            await pilot.pause(0.2)
            check("W closes every folder: only the folder rows remain (D8)",
                  keys() == closed_all, f"{keys()}")

            table.move_cursor(row=1)  # dir:b/c/deep
            await pilot.press("l")
            await pilot.pause(0.2)
            rows = keys()
            check("l opens the closed folder under the cursor (D8)",
                  "dir:b/c/deep" in rows and "b/c/deep" in rows
                  and rows[rows.index("dir:b/c/deep") + 1] == "b/c/deep"
                  and str(table.get_cell("dir:b/c/deep", "job")) == "▾ b/c/deep/",
                  f"{rows} {table.get_cell('dir:b/c/deep', 'job')!r}")

            await pilot.press("l")
            await pilot.pause(0.2)
            check("l again steps into the open folder's first row (D8)",
                  cursor_key() == "b/c/deep" and app.selected_label == "b/c/deep",
                  f"{cursor_key()} {app.selected_label!r}")

            await pilot.press("h")
            await pilot.pause(0.2)
            check("h steps out to the parent folder and the panes stay on the job (D8)",
                  cursor_key() == "dir:b/c/deep" and app.selected_label == "b/c/deep",
                  f"{cursor_key()} {app.selected_label!r}")

            await pilot.press("h")
            await pilot.pause(0.2)
            check("h on the open folder closes it (D8)",
                  keys() == closed_all, f"{keys()}")

            await pilot.press("enter")
            await pilot.pause(0.2)
            check("enter folds the folder under the cursor open (D8)",
                  keys() == ["dir:a", "dir:b/c/deep", "b/c/deep", "dir:top"],
                  f"{keys()}")

            await pilot.press("E")
            await pilot.pause(0.2)
            opened = keys()
            await pilot.press("W")
            await pilot.pause(0.2)
            check("E opens every folder and W closes every folder (D8)",
                  opened == opened_all and keys() == closed_all,
                  f"{opened} {keys()}")

            app._select_label("a/ok")
            await pilot.pause(0.2)
            check("a focus on a hidden job opens its folders and lands on its row (D8)",
                  "a/ok" in keys() and cursor_key() == "a/ok",
                  f"{keys()} {cursor_key()}")

            await pilot.press("W")
            await pilot.pause(0.2)
            _water_job(root, "b/c/later")
            await pilot.press("r")
            deadline = _time.monotonic() + 5
            while (not any(j.label == "b/c/later" for j in app.jobs)
                   and _time.monotonic() < deadline):
                await pilot.pause(0.1)
            closed = keys()
            await pilot.press("E")
            await pilot.pause(0.2)
            rows = keys()
            check("a job discovered later joins its folder in discovery order (D7, D10)",
                  any(j.label == "b/c/later" for j in app.jobs)
                  and closed == ["dir:a", "dir:b/c", "dir:top"]
                  and rows == ["dir:a", "dir:a/bad", "a/bad", "dir:a/ok", "a/ok",
                               "dir:b/c", "dir:b/c/deep", "b/c/deep",
                               "dir:b/c/later", "b/c/later", "dir:top", "top"],
                  f"{closed} {rows}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "top")
            _water_job(root, "b/c/deep")
            _water_job(root, "a/ok")
            bad = root / "a" / "bad"
            bad.mkdir(parents=True)
            (bad / "job.inp").write_text(_OPT_FREQ)
            (bad / "job.out").write_text(_ERROR_OUT)
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_sort_keys_cycle_the_job_list():  # noqa: PLR0915
    print("\ns and a cycle the status/job sort from the table, the drawn header "
          "follows, and esc with no sort active does nothing (sort)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import KeysPanel, MonitorApp

    def _partial(root, name, text):
        d = root / name
        d.mkdir(parents=True)
        (d / "job.inp").write_text(_OPT_FREQ)
        out = d / "job.out"
        out.write_text(text)
        return out

    async def drive(root):  # noqa: PLR0915
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")

            async def until(cond, seconds=5.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.status_known for j in app.jobs)
                        and app.jobs_list.visible_rows)
            await pilot.pause(0.3)
            table.focus()
            await pilot.pause(0.1)

            keys = lambda: [row.key.value for row in table.ordered_rows]
            # The DRAWN header line, not the columns' label objects: a marker
            # written into a label but never redrawn must fail these checks (sort).
            header = lambda: table.render_line(0).text

            async def click_header(index):
                region = table._get_column_region(index)
                dx = table.content_region.x - table.region.x
                dy = table.content_region.y - table.region.y
                await pilot.click("#job_table",
                                  offset=(region.x + region.width // 2 + dx, dy))
                await pilot.pause(0.3)

            app._select_label("opt")
            await pilot.pause(0.2)
            tree = keys()
            status_order = ["run_b", "quiet", "failed", "opt", "todo"]

            await pilot.press("s")
            await pilot.pause(0.3)
            check("s sorts the status cycle's first step: the flat list needs-a-look "
                  "first, and the drawn header carries the marker",
                  keys() == status_order
                  and not any(k.startswith("dir:") for k in keys())
                  and app.sort_column == "status" and not app.sort_reverse
                  and "status▲" in header() and "job▲" not in header(),
                  f"{keys()} {app.sort_column!r} {app.sort_reverse} {header()!r}")

            await pilot.press("s")
            await pilot.pause(0.3)
            check("a second s reverses the sort and the drawn header marker",
                  keys() == list(reversed(status_order))
                  and app.sort_column == "status" and app.sort_reverse
                  and "status▼" in header(),
                  f"{keys()} {app.sort_column!r} {app.sort_reverse} {header()!r}")

            await pilot.press("s")
            await pilot.pause(0.3)
            check("a third s returns to the tree and clears the drawn marker",
                  keys() == tree and app.sort_column is None
                  and "▲" not in header() and "▼" not in header(),
                  f"{keys()} {app.sort_column!r} {header()!r}")

            await pilot.press("a")
            await pilot.pause(0.3)
            check("a sorts by Label A to Z and marks the drawn job header",
                  keys() == sorted(status_order)
                  and not any(k.startswith("dir:") for k in keys())
                  and app.sort_column == "job" and not app.sort_reverse
                  and "job▲" in header() and "status▲" not in header(),
                  f"{keys()} {app.sort_column!r} {app.sort_reverse} {header()!r}")

            await pilot.press("a")
            await pilot.pause(0.3)
            check("a second a reverses by Label",
                  keys() == sorted(status_order, reverse=True)
                  and app.sort_column == "job" and app.sort_reverse
                  and "job▼" in header(),
                  f"{keys()} {app.sort_column!r} {app.sort_reverse} {header()!r}")

            await pilot.press("a")
            await pilot.pause(0.3)
            check("a third a returns to the tree",
                  keys() == tree and app.sort_column is None,
                  f"{keys()} {app.sort_column!r} {header()!r}")

            await click_header(0)  # the job header
            await pilot.press("a")
            await pilot.pause(0.3)
            check("a key after a header click continues the same cycle: the click "
                  "sorted A to Z, the key reverses it",
                  app.sort_column == "job" and app.sort_reverse
                  and keys() == sorted(status_order, reverse=True)
                  and "job▼" in header(),
                  f"{app.sort_column!r} {app.sort_reverse} {keys()} {header()!r}")

            await click_header(1)  # the status header, a fresh cycle
            await pilot.press("s")
            await pilot.pause(0.3)
            check("a key after a click on the other header continues that cycle too",
                  app.sort_column == "status" and app.sort_reverse
                  and keys() == list(reversed(status_order))
                  and "status▼" in header(),
                  f"{app.sort_column!r} {app.sort_reverse} {keys()} {header()!r}")

            await pilot.press("escape")
            await pilot.pause(0.3)
            check("escape on the table leaves the sort",
                  app.sort_column is None and keys() == tree
                  and "▲" not in header() and "▼" not in header(),
                  f"{app.sort_column!r} {keys()} {header()!r}")

            app._select_label("opt")
            await pilot.pause(0.2)
            cursor = table.cursor_coordinate.row
            await pilot.press("escape")
            await pilot.pause(0.3)
            check("escape with no sort active does nothing: the rows and the cursor "
                  "stay where they were",
                  app.sort_column is None and keys() == tree
                  and table.cursor_coordinate.row == cursor
                  and app.selected_label == "opt",
                  f"{app.sort_column!r} {keys()} {table.cursor_coordinate.row} "
                  f"{cursor} {app.selected_label!r}")

            await pilot.press("question_mark")
            deadline = _time.monotonic() + 2
            while not isinstance(app.screen, KeysPanel) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            text = "\n".join(str(widget.content) for widget in app.screen.query("Static"))
            check("the ? panel lists s a as sort, not the old job/status pseudo-keys",
                  "s a" in text and "sort" in text and "job status" not in text,
                  f"{text!r}")
            await pilot.press("escape")
            await pilot.pause(0.2)

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "opt")  # finished
            _partial(root, "run_b", _opt(2, [-80.0, -80.1]))  # fresh: running
            quiet = _partial(root, "quiet", _opt(2, [-80.0, -80.1]))
            old = _time.time() - 4000  # past the default 1800 s quiet window
            os.utime(quiet, (old, old))
            _partial(root, "failed", _ERROR_OUT)
            todo = root / "todo"
            todo.mkdir(parents=True)
            (todo / "job.inp").write_text(_OPT_FREQ)  # no output: not run
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_job_list_is_name_and_status():
    print("\nthe job list is a name and a short status, and a folder counts its worst (D5)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")
            table.focus()
            deadline = _time.monotonic() + 5
            while (not (app.jobs and all(j.status_known for j in app.jobs))
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            await pilot.pause(0.3)
            # Open every folder: the cells below are read on rows the tree
            # starts with closed.
            await pilot.press("E")
            await pilot.pause(0.3)

            columns = [column.key.value for column in table.ordered_columns]
            check("the list's columns are the name and the short status (D5)",
                  columns == ["job", "status"]
                  and str(table.get_cell("top", "status")) == "fin"
                  and str(table.get_cell("a/bad", "status")) == "fail",
                  f"{columns} {table.get_cell('top', 'status')!r} "
                  f"{table.get_cell('a/bad', 'status')!r}")
            check("a folder shows only its most severe kind and its count (D5)",
                  str(table.get_cell("dir:a", "status")) == "1 fail",
                  f"{table.get_cell('dir:a', 'status')!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "top")
            _water_job(root, "b/c/deep")
            _water_job(root, "a/ok")
            bad = root / "a" / "bad"
            bad.mkdir(parents=True)
            (bad / "job.inp").write_text(_OPT_FREQ)
            (bad / "job.out").write_text(_ERROR_OUT)
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_job_list_names_files():
    print("\nthe job list's file rows name the file each job is read from (D8, D9)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path


    from orcamon.tui.app import MonitorApp

    toml = (
        "# orcamon crest job: test\n"
        'input = "job.xyz"\n'
        'runtype = "ancopt"\n'
        "threads = 2\n"
        "\n"
        "[calculation]\n"
        "\n"
        "[[calculation.level]]\n"
        'method = "gfnff"\n'
        "chrg = 0\n"
        "uhf = 0\n"
    )

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(160, 48)) as pilot:
            table = app.query_one("#job_table")
            deadline = _time.monotonic() + 5
            while (not (app.jobs and all(j.status_known for j in app.jobs))
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            await pilot.pause(0.3)
            await pilot.press("E")  # open every folder so every file row is present
            await pilot.pause(0.3)

            check("an ORCA job with no log names its input",
                  str(table.get_cell("orca1", "job")).strip() == "job.inp",
                  f"{table.get_cell('orca1', 'job')!r}")
            check("a CREST TOML job names its job file",
                  str(table.get_cell("crest1", "job")).strip() == "job.toml",
                  f"{table.get_cell('crest1', 'job')!r}")

            (root / "orca1" / "job.out").write_text(
                _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n" + DONE + "\n")
            await pilot.press("r")
            deadline = _time.monotonic() + 5
            while (str(table.get_cell("orca1", "job")).strip() != "job.out"
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            check("once the log is read, the row names the log",
                  str(table.get_cell("orca1", "job")).strip() == "job.out",
                  f"{table.get_cell('orca1', 'job')!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            orca = root / "orca1"
            orca.mkdir()
            (orca / "job.inp").write_text(_OPT_FREQ)
            crest = root / "crest1"
            crest.mkdir()
            (crest / "job.xyz").write_text(WATER_XYZ)
            (crest / "job.toml").write_text(toml)
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_jobs_panel_scrollbars():
    print("\nthe jobs panel scrolls only down and its track takes the pane's surface (D3, D4)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.color import Color

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(120, 40)) as pilot:
            table = app.query_one("#job_table")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(job.status_known for job in app.jobs)) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await pilot.pause(0.2)

            styles = table.styles
            backgrounds = [getattr(styles, name).rgb for name in
                           ("scrollbar_background", "scrollbar_background_hover",
                            "scrollbar_background_active")]
            surface = Color.parse(app.theme_variables["surface"]).rgb
            geometry = app.query_one("#geometry").background_colors[0].rgb
            check("the panel hides its horizontal bar and takes the pane's surface (D3, D4)",
                  styles.overflow_x == "hidden"
                  and styles.overflow_y == "auto"
                  and table.show_horizontal_scrollbar is False
                  and table.show_vertical_scrollbar is True
                  and backgrounds == [surface, surface, surface]
                  and backgrounds[0] == geometry,
                  f"overflow={styles.overflow_x}/{styles.overflow_y} "
                  f"bars={table.show_horizontal_scrollbar}/{table.show_vertical_scrollbar} "
                  f"backgrounds={backgrounds} surface={surface} geometry={geometry}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for i in range(40):
            d = _water_job(root, f"j{i:02d}")
            # File systems may stamp two writes in the same tick: order the
            # jobs explicitly, so the newest-file Job is also the last row.
            _stamp(d / "job.inp", 7200 - i)
            _stamp(d / "job.out", 3600 - i)
        asyncio.run(drive(root))


def test_the_job_table_fits_its_pane():
    print("\nthe job table fits its pane and the status ▲/▼ stays whole as it scrolls (D5, sort)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.widgets.data_table import ColumnKey

    from orcamon.tui.app import SIDE_WIDTH_DEFAULT, SIDE_WIDTH_MAX, MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(120, 40)) as pilot:
            table = app.query_one("#job_table")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(job.status_known for job in app.jobs)) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await pilot.pause(0.3)
            table.focus()

            def status_right() -> int:
                return (table.content_region.x
                        + table.columns[ColumnKey("job")].get_render_width(table)
                        + table.columns[ColumnKey("status")].get_render_width(table))

            def fits(side: int) -> tuple[bool, str]:
                region = table.scrollable_content_region
                return (app.side_width == side
                        and table.show_vertical_scrollbar
                        and table.virtual_size.width <= region.width
                        and status_right() <= region.right,
                        f"side={app.side_width} virtual={table.virtual_size.width} "
                        f"scrollable={region} status_right={status_right()}")

            ok, detail = fits(SIDE_WIDTH_DEFAULT)
            check("at the default side width, with the scrollbar up, the table "
                  "and the status column's right edge fit the scrollable region",
                  ok, detail)

            def marker_whole() -> bool:
                marker = app._sort_marker("status")
                header = table.render_line(0).crop(
                    0, table.scrollable_content_region.width).text
                return marker in ("▲", "▼") and f"status{marker}" in header

            app.cycle_sort("status")
            await pilot.pause(0.2)
            for _ in range(20):
                await pilot.press("down")
            await pilot.pause(0.3)
            check("the ▲ marker of the status sort renders whole as the list "
                  "scrolls down",
                  table.scroll_offset.y > 0 and marker_whole(),
                  f"scroll={table.scroll_offset.y} {table.render_line(0).text!r}")

            app.cycle_sort("status")
            await pilot.pause(0.2)
            check("the reversed ▼ marker renders whole too",
                  marker_whole(), f"{table.render_line(0).text!r}")

            for _ in range(30):
                await pilot.press("greater_than_sign")
            await pilot.pause(0.3)
            ok, detail = fits(SIDE_WIDTH_MAX)
            check("at the widest side width, the table and the status column "
                  "fit the scrollable region too",
                  ok, detail)
            check("and the ▼ marker is whole there as well",
                  marker_whole(), f"{table.render_line(0).text!r}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for i in range(40):
            d = _water_job(root, f"j{i:02d}")
            # File systems may stamp two writes in the same tick: order the
            # jobs explicitly, so the newest-file Job is also the last row.
            _stamp(d / "job.inp", 7200 - i)
            _stamp(d / "job.out", 3600 - i)
        asyncio.run(drive(root))


def test_the_header_names_orcamon_and_the_root():
    print("\nthe header reads orcamon and shows the root as its subtitle (D9)")
    import asyncio
    import tempfile
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await pilot.pause(0.1)
            check("the header reads orcamon, with the root below it (D9)",
                  app.title == "orcamon" and app.sub_title == str(app.root),
                  f"{app.title!r} {app.sub_title!r}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_header_bar_is_gone():
    print("\nthe header bar is gone; the jobs pane's bottom border carries the root (D1)")
    import asyncio
    import tempfile
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await pilot.pause(0.1)
            table = app.query_one("#job_table")
            check("no Header widget is mounted",
                  len(app.query("Header")) == 0, f"{len(app.query('Header'))}")
            check("the jobs pane's bottom border carries the root",
                  table.border_subtitle == str(app.root), repr(table.border_subtitle))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_geometry_pane_names_its_job():
    print("\nthe geometry pane's bottom border names the job it draws (D3)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while (not (app.jobs and all(j.status_known for j in app.jobs))
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            # The opening is the newest-file Job now, so name the Job this
            # test follows; what the test asserts is unchanged.
            app._select_label("water")
            deadline = _time.monotonic() + 2
            while (geometry.session.job is None
                   or geometry.session.job.label != "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            first = geometry.border_subtitle == "water"
            table.focus()
            # The tree opens on the first job (water); water2's folder starts
            # closed, so open it and step onto its file row.
            await pilot.press("down", "down")
            await pilot.press("l")
            await pilot.pause(0.2)
            await pilot.press("down")
            deadline = _time.monotonic() + 2
            while geometry.border_subtitle != "water2" and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            check("the pane names the job it draws, and follows the list's cursor (D3)",
                  first and geometry.border_subtitle == "water2",
                  f"{first} {geometry.border_subtitle!r}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_pair(root)
        asyncio.run(drive(root))


def test_the_pane_draws_an_input_qm_region():
    print("\nthe pane draws the QM region an input-only job names (D2)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path


    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            job = next(j for j in app.jobs if j.label == "dimer")
            app._select_label(job.label)
            deadline = _time.monotonic() + 3
            while pane.session.job is not job and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            check("the input's QMAtoms are what the pane draws",
                  pane.session.qm_region(job) == {0, 1, 2}, f"{pane.session.qm_region(job)}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "dimer"
        d.mkdir()
        (d / "job.inp").write_text(DIMER_QMXTB_INP)
        asyncio.run(drive(root))


def test_the_chart_marks_the_point_it_selected():
    print("\nthe chart marks the selected point in its own braille resolution (D4)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.color import Color

    from orcamon.tui.app import POINT_MARKER, MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and len(chart._points) > 1) and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            # D7: the dot is the theme's error colour, not a fixed Rich word.
            selection_color = Color.parse(app.theme_variables["error"]).rgb
            calls = {"vline": [], "scatter": []}
            real_vline, real_scatter = chart.plt.vline, chart.plt.scatter
            chart.plt.vline = lambda *args, **kw: (
                calls["vline"].append((args, kw)), real_vline(*args, **kw))[1]
            chart.plt.scatter = lambda *args, **kw: (
                calls["scatter"].append((args, kw)), real_scatter(*args, **kw))[1]

            chart.select_point(cycle=1)
            app.update_detail()
            await pilot.pause(0.2)

            marked = [args for args, kw in calls["scatter"]
                      if len(args) >= 2 and args[0] == [1] and len(args[1]) == 1
                      and kw.get("marker") == POINT_MARKER
                      and kw.get("color") == selection_color]
            check("the selection is the theme's error braille dot at cycle 1 "
                  "and no vertical line (D4)",
                  marked and not calls["vline"]
                  and all(kw.get("marker") == POINT_MARKER for _, kw in calls["scatter"]),
                  f"{calls!r} expected color {selection_color!r}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_question_mark_lists_every_key():
    print("\n? lists every key of the app and its widgets, and the footer is gone (D10)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.widgets import Footer, Static

    from orcamon.tui.app import (
        ConvergencePlot, GEOMETRY_BINDINGS, JobTree, KEY_PANEL, KeysPanel,
        MonitorApp,
    )

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            # The opening is the newest-file Job now, so name the Job this
            # test edits; what the test asserts is unchanged.
            app._select_label("water")
            deadline = _time.monotonic() + 5
            while not (geometry.session.job is not None
                       and geometry.session.job.label == "water") \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            groups = (
                ("jobs", JobTree.BINDINGS),
                ("chart", ConvergencePlot.BINDINGS),
                ("geometry", GEOMETRY_BINDINGS),
                ("app", MonitorApp.BINDINGS),
            )
            descriptions = [text for entries in KEY_PANEL.values()
                            for _keys, _actions, text in entries]

            await pilot.press("question_mark")
            await pilot.pause(0.2)
            panel = app.screen
            text = "\n".join(str(widget.content) for widget in panel.query(Static))
            check("? opens a panel holding the four titles and every binding's text",
                  isinstance(panel, KeysPanel)
                  and all(title in text for title, _ in groups)
                  and all(description in text for description in descriptions),
                  f"{type(panel).__name__} {text!r}")

            await pilot.press("question_mark")
            await pilot.pause(0.2)
            closed = not isinstance(app.screen, KeysPanel)
            await pilot.press("question_mark")
            await pilot.pause(0.2)
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("? closes the panel, and ? then escape closes it too",
                  closed and not isinstance(app.screen, KeysPanel),
                  f"{closed} {type(app.screen).__name__}")

            check("the key panel replaces the footer (D10)",
                  len(app.query(Footer)) == 0, f"{len(app.query(Footer))}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_key_panel_is_compact_and_complete():
    print("\nthe ? panel names every action the four widgets bind and stays compact (D6)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.containers import Horizontal

    from orcamon.tui.app import (
        ConvergencePlot, GEOMETRY_BINDINGS, JobTree, KEY_PANEL, KeysPanel,
        MonitorApp,
    )

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await pilot.pause(0.2)
            await pilot.press("question_mark")
            deadline = _time.monotonic() + 2
            while not isinstance(app.screen, KeysPanel) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            panel = app.screen
            listed = {action for entries in KEY_PANEL.values()
                      for _keys, actions, _text in entries for action in actions}
            bound = {action for _, action, _ in (
                list(JobTree.BINDINGS) + list(ConvergencePlot.BINDINGS)
                + list(GEOMETRY_BINDINGS) + list(MonitorApp.BINDINGS))}
            check("the ? panel names every action the four widgets bind (D6)",
                  listed == bound, f"{sorted(listed ^ bound)}")
            box = panel.query_one(Horizontal)
            deadline = _time.monotonic() + 2
            while box.region.width == 0 and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            check("the ? panel is at most 100 cells wide and 26 rows tall (D6)",
                  box.region.width <= 100 and box.region.height <= 26,
                  f"{box.region.width}x{box.region.height}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_keys_fit_a_narrow_pane():
    print("\nthe ? panel fits an 80 x 24 pane in a container that scrolls both ways (D2)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.containers import Horizontal, ScrollableContainer

    from orcamon.tui.app import KeysPanel, MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(80, 24)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            # The opening is the newest-file Job now, so name the Job this
            # test edits; what the test asserts is unchanged.
            app._select_label("water")
            deadline = _time.monotonic() + 5
            while not (geometry.session.job is not None
                       and geometry.session.job.label == "water") \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await pilot.press("question_mark")
            deadline = _time.monotonic() + 2
            while not isinstance(app.screen, KeysPanel) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            panel = app.screen
            box = panel.query_one(Horizontal)
            scroller = panel.query_one(ScrollableContainer)
            deadline = _time.monotonic() + 2
            while box.virtual_size.width == 0 and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            check("at 80 x 24 the ? panel's columns fit the frame, inside a "
                  "ScrollableContainer (D2)",
                  box.virtual_size.width <= 76 and box.virtual_size.height <= 22
                  and box.parent is scroller,
                  f"{box.virtual_size.width}x{box.virtual_size.height} "
                  f"parent {type(box.parent).__name__}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_input_popup_notices_what_it_cannot_show():  # noqa: PLR0915
    print("\nI on a folder row, a deleted input, an unreadable one or under a pop-up opens nothing (#232)")
    import asyncio
    import os
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import InputPanel, KeysPanel, MonitorApp

    opt_inp = "! B97-3c\n* xyz 0 1\nO 0 0 0\n*\n"

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(120, 32)) as pilot:
            async def until(cond, seconds=2.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await _wait_for_jobs(app, pilot)
            await _select(app, pilot, "opt")
            await pilot.pause(0.2)
            table = app.query_one("#job_table")
            notice = lambda: str(table.border_subtitle or "")
            stack_has_panel = lambda: any(isinstance(screen, InputPanel)
                                          for screen in app.screen_stack)

            rows = app.jobs_list.visible_rows
            folder_row = next(i for i, row in enumerate(rows) if row.folder is not None)
            table.move_cursor(row=folder_row)
            await pilot.pause(0.2)
            await pilot.press("I")
            await pilot.pause(0.2)
            check("on a folder row I opens nothing and says no job selected, "
                  "while the panes still show the last job",
                  not stack_has_panel() and "no job selected" in notice()
                  and app.selected_label == "opt",
                  f"{notice()!r} {app.selected_label!r} {app.screen_stack}")

            await _select(app, pilot, "opt")
            await pilot.pause(0.2)
            (root / "opt" / "opt.inp").unlink()
            await pilot.press("I")
            await pilot.pause(0.2)
            check("a job whose input was deleted opens nothing and says so",
                  not stack_has_panel()
                  and "this job has no input file" in notice(),
                  f"{notice()!r} {app.screen_stack}")

            await pilot.press("question_mark")
            await until(lambda: isinstance(app.screen, KeysPanel))
            panel_before = app.screen
            await pilot.press("I")
            await pilot.pause(0.2)
            check("with the keys panel open I opens nothing: the panel is still "
                  "on top and no InputPanel is on the stack",
                  isinstance(app.screen, KeysPanel) and app.screen is panel_before
                  and not stack_has_panel(),
                  f"{type(app.screen).__name__} {app.screen_stack}")
            await pilot.press("escape")
            await pilot.pause(0.2)

    async def unreadable(root):
        from textual.content import Content

        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(120, 32)) as pilot:
            await _wait_for_jobs(app, pilot)
            await _select(app, pilot, "a[red]b")
            await pilot.pause(0.2)
            table = app.query_one("#job_table")
            await pilot.press("I")
            await pilot.pause(0.2)
            # `border_subtitle` reads back as markup; parsing it gives what
            # the border draws.
            notice = Content.from_markup(str(table.border_subtitle or "")).plain
            check("a file that exists but cannot be read opens nothing and gives "
                  "the core's reason as a warning, with a markup-like name as "
                  "written",
                  not any(isinstance(screen, InputPanel)
                          for screen in app.screen_stack)
                  and "cannot read a[red]b.inp: " in notice
                  and "yellow" in str(table.border_subtitle or ""),
                  f"{table.border_subtitle!r} {notice!r} {app.screen_stack}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _input_job(root, "opt", opt_inp)
        asyncio.run(drive(root))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # A self-referential symlink: it exists, so `input_text` reports the
        # `OSError` instead of treating the job as having no input. Its name
        # holds markup, which the notice must draw as written (#234).
        (root / "a[red]b").mkdir()
        os.symlink("a[red]b.inp", root / "a[red]b" / "a[red]b.inp")
        asyncio.run(unreadable(root))


def test_a_markup_like_job_label_draws_as_written_on_the_geometry_border():
    print("\n#417: a job label's brackets draw as written on the geometry "
          "pane's bottom border")
    import asyncio
    import tempfile
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _wait_for_jobs(app, pilot)
            await _select(app, pilot, "a[red]b")
            await _wait_parsed(app, pilot, "a[red]b")
            geometry = app.query_one("#geometry")
            drawn = _drawn_border(geometry.border_subtitle)
            check("the geometry pane's bottom border draws a[red]b as written, "
                  "with no style parsed from it",
                  drawn.plain == "a[red]b" and not drawn.spans,
                  f"{geometry.border_subtitle!r} {drawn.plain!r} {drawn.spans}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "a[red]b")
        asyncio.run(drive(root))


def test_a_quiet_tick_rewrites_no_border():
    print("\n#417: two quiet refreshes write no border again, and an unchanged "
          "border keeps its stored Content")
    import asyncio
    import tempfile
    from pathlib import Path

    from textual.widget import _BorderTitle

    from orcamon.tui.app import MonitorApp

    async def drive(root, label, drawn):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _wait_for_jobs(app, pilot)
            await _select(app, pilot, label)
            await _wait_parsed(app, pilot, label)
            await app.workers.wait_for_complete()
            await pilot.pause(0.2)
            geometry = app.query_one("#geometry")

            # No public observable sees "not rewritten", so this pins the
            # repaint-economy invariant itself: the border setter is never
            # called on a quiet tick and the stored Content is the same
            # object, not an equal replacement (#417).
            writes = []
            real_set = _BorderTitle.__set__

            def counted(descriptor, widget, value):
                writes.append(descriptor._internal_name)
                return real_set(descriptor, widget, value)

            _BorderTitle.__set__ = counted
            try:
                app.refresh_all()
                await app.workers.wait_for_complete()
                await pilot.pause(0.2)
                first = len(writes)
                stored = geometry._border_subtitle

                app.refresh_all()
                await app.workers.wait_for_complete()
                await pilot.pause(0.2)
                second = len(writes)

                app.refresh_all()
                await app.workers.wait_for_complete()
                await pilot.pause(0.2)
                third = len(writes)
            finally:
                _BorderTitle.__set__ = real_set
            check("two quiet refreshes call no border setter, and the stored "
                  "Content is the same object across them",
                  second == first and third == second
                  and geometry._border_subtitle is stored
                  and stored.plain == drawn,
                  f"{label!r} {writes} {first} {second} {third} "
                  f"{geometry._border_subtitle is stored} {stored.plain!r}")

    with tempfile.TemporaryDirectory() as tmp:
        # A tag-like label that markup leaves unescaped, and one Textual
        # normalises: `Content.markup` alone cannot round-trip either.
        for index, (label, drawn) in enumerate((("[Fe]", "[Fe]"),
                                                ("a\tb", "a   b"))):
            root = Path(tmp) / f"root{index}[red]"
            root.mkdir()
            _water_job(root, label)
            asyncio.run(drive(root, label, drawn))


def test_the_input_popup_shows_the_file_as_written():  # noqa: PLR0915
    print("\nthe input pop-up shows a TOML's markup literally and never wraps a long line (#232)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import InputPanel, MonitorApp

    long_line = "# " + "x" * 300
    wide_inp = f"{long_line}\n! B97-3c\n* xyz 0 1\nO 0 0 0\n*\n"
    toml = ('# orcamon crest job: test\n'
            '# [bold]x[/bold]\n'
            'input = "job.xyz"\n'
            'runtype = "ancopt"\n'
            'threads = 2\n'
            '\n'
            '[calculation]\n'
            '\n'
            '[[calculation.level]]\n'
            'method = "gfnff"\n'
            'chrg = 0\n'
            'uhf = 0\n')

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        crest = root / "crest_job"
        crest.mkdir()
        (crest / "job.xyz").write_text(
            "3\nwater\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n")
        (crest / "job.toml").write_text(toml)
        _input_job(root, "wide", wide_inp)
        _input_job(root, "a[red]b", "! B97-3c\n")

        async def drive():
            from textual.containers import ScrollableContainer
            from textual.content import Content

            app = MonitorApp(root, liveness="mtime", notify_mode="off")
            async with app.run_test(size=(80, 24)) as pilot:
                async def until(cond, seconds=2.0):
                    deadline = _time.monotonic() + seconds
                    while not cond() and _time.monotonic() < deadline:
                        await pilot.pause(0.05)
                    return cond()

                await _wait_for_jobs(app, pilot)
                shown = lambda: (str(app.screen.query_one("#input-text").visual.plain)
                                 if isinstance(app.screen, InputPanel) else None)
                title = lambda: (app.screen.query_one("#popup").border_title
                                 if isinstance(app.screen, InputPanel) else None)
                # `border_title` reads back as markup; parsing it gives what
                # the frame draws.
                drawn = lambda: (Content.from_markup(title()).plain
                                 if isinstance(app.screen, InputPanel) else None)

                await _select(app, pilot, "crest_job")
                await pilot.pause(0.2)
                await pilot.press("I")
                await until(lambda: isinstance(app.screen, InputPanel))
                text = shown()
                check("a CREST TOML shows as job.toml, with its markup-like "
                      "comment and its level table exactly as written",
                      title() == "job.toml" and text == toml
                      and "# [bold]x[/bold]" in text
                      and "[[calculation.level]]" in text,
                      f"{title()!r} {text!r}")
                await pilot.press("escape")
                await pilot.pause(0.2)

                await _select(app, pilot, "wide")
                await pilot.pause(0.2)
                await pilot.press("I")
                await until(lambda: isinstance(app.screen, InputPanel)
                            and app.screen.query_one("#input-text").size.width > 0)
                text = shown() or ""
                scroller = app.screen.query_one(ScrollableContainer)
                check("a 300-character line is not wrapped: the shown text has "
                      "the file's own lines and the container scrolls right",
                      text == wide_inp
                      and len(text.splitlines()) == len(wide_inp.splitlines())
                      and scroller.max_scroll_x > 0,
                      f"{len(text.splitlines())} lines "
                      f"max_scroll_x={scroller.max_scroll_x} {text[:60]!r}")
                await pilot.press("escape")
                await pilot.pause(0.2)

                await _select(app, pilot, "a[red]b")
                await pilot.pause(0.2)
                await pilot.press("I")
                await until(lambda: isinstance(app.screen, InputPanel))
                check("a file name with brackets is drawn in the title as written, "
                      "not read as markup",
                      drawn() == "a[red]b.inp", f"{drawn()!r} {title()!r}")

        asyncio.run(drive())


def test_the_input_popup_truncates_a_huge_file():
    print("\na file over 1 MiB shows 1 MiB and a dim truncation line (#232)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core.job import INPUT_TEXT_LIMIT, INPUT_TRUNCATED_LINE
    from orcamon.tui.app import InputPanel, MonitorApp

    pad = "# " + "p" * 78
    big_inp = "\n".join(["! B97-3c", "* xyz 0 1"]
                        + [pad] * (INPUT_TEXT_LIMIT // (len(pad) + 1) + 10)) + "\n"

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(120, 32)) as pilot:
            async def until(cond, seconds=2.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await _wait_for_jobs(app, pilot)
            await _select(app, pilot, "big")
            await pilot.pause(0.2)
            await pilot.press("I")
            await until(lambda: isinstance(app.screen, InputPanel))
            static = (app.screen.query_one("#input-text")
                      if isinstance(app.screen, InputPanel) else None)
            shown = str(static.visual.plain) if static is not None else ""
            expected = (root / "big" / "big.inp").read_bytes()[:INPUT_TEXT_LIMIT]
            last = shown.splitlines()[-1] if shown else ""
            last_start = len(shown) - len(last)
            dim = [span for span in (static.visual.spans if static else [])
                   if span.style.dim]
            check("the pop-up shows the first 1 MiB and ends with the truncation line",
                  shown == expected.decode("utf-8", errors="replace")
                  + INPUT_TRUNCATED_LINE,
                  f"{len(shown)} chars, ends {shown[-40:]!r}")
            check("the truncation line is drawn dim and is the only dim text",
                  last == "… truncated at 1 MiB"
                  and dim and all(span.start >= last_start for span in dim)
                  and any(span.start == last_start and span.end == len(shown)
                          for span in dim),
                  f"{last!r} {[(span.start, span.end, span.style.dim) for span in dim]}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _input_job(root, "big", big_inp)
        asyncio.run(drive(root))


def test_the_input_popup_fits_a_narrow_pane():
    print("\nat 60 x 20 the input pop-up's frame stays inside the screen (#232)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import InputPanel, MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(60, 20)) as pilot:
            async def until(cond, seconds=2.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await _wait_for_jobs(app, pilot)
            await _select(app, pilot, "opt")
            await pilot.pause(0.2)
            await pilot.press("I")
            await until(lambda: isinstance(app.screen, InputPanel))
            box = (app.screen.query_one("#popup")
                   if isinstance(app.screen, InputPanel) else None)
            region = box.region if box is not None else None
            check("the frame lies inside the 60 x 20 screen on both axes",
                  region is not None and region.x >= 0 and region.y >= 0
                  and region.right <= 60 and region.bottom <= 20,
                  f"{region}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _input_job(root, "opt", "! B97-3c\n* xyz 0 1\nO 0 0 0\n*\n")
        asyncio.run(drive(root))


def test_the_keys_need_no_ctrl_or_alt():  # noqa: PLR0915
    print("\nthe key map uses no Ctrl or Alt: + = - zoom, Shift+arrows pan, Tab changes pane (D1–D4)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import (
        ConvergencePlot, GEOMETRY_BINDINGS, JobTree, MonitorApp,
    )

    async def drive(root):  # noqa: PLR0915
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            # The opening is the newest-file Job now, so name the Job this
            # test edits; what the test asserts is unchanged.
            app._select_label("water")
            deadline = _time.monotonic() + 5
            while not (geometry.session.job is not None
                       and geometry.session.job.label == "water") \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            title = lambda: geometry.border_title

            bound = (
                list(JobTree.BINDINGS) + list(ConvergencePlot.BINDINGS)
                + list(GEOMETRY_BINDINGS) + list(MonitorApp.BINDINGS)
            )
            chords = [key for key, _action, _text in bound
                      if "ctrl+" in key or "alt+" in key]
            check("no binding of the four widgets contains ctrl+ or alt+ (D1)",
                  not chords, f"{chords}")

            geometry.focus()
            await pilot.press("plus")
            await pilot.pause(0.2)
            zoomed_in = abs(geometry.zoom - 1.2) < 1e-9
            await pilot.press("minus")
            await pilot.pause(0.2)
            zoomed_out = abs(geometry.zoom - 1.0) < 1e-9
            await pilot.press("equals_sign")
            await pilot.pause(0.2)
            zoomed_again = abs(geometry.zoom - 1.2) < 1e-9
            check("with nothing picked, + - and = zoom the camera (D2)",
                  zoomed_in and zoomed_out and zoomed_again,
                  f"{geometry.zoom} {zoomed_in} {zoomed_out} {zoomed_again}")

            await pilot.press("shift+right")
            await pilot.pause(0.2)
            check("Shift+Right pans the view (D1)",
                  geometry.pan != (0.0, 0.0, 0.0), f"{geometry.pan}")

            geometry.focus()
            await pilot.press("s")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"1 0 2")
            await pilot.press("enter")
            await pilot.pause(0.2)
            await pilot.press("e")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"110")
            await pilot.press("enter")
            await pilot.pause(0.2)
            zoom_before = geometry.zoom
            await pilot.press("plus")
            await pilot.pause(0.2)
            check("+ steps a live preview and leaves the zoom alone (D2)",
                  geometry.session.edits
                  and "to 111.0° (was 104.5°)" in title()
                  and abs(geometry.zoom - zoom_before) < 1e-9,
                  f"{title()!r} {geometry.zoom} {zoom_before}")

            # D1: picks alone must not turn + into an edit key, so pick 0 1
            # (the newest edit is no longer live), bring the camera back to
            # 1.0 with - and check that + zooms rather than stepping the edit
            # (#121: the edit stays).
            geometry.focus()
            await pilot.press("s")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"0 1")
            await pilot.press("enter")
            await pilot.pause(0.2)
            target = geometry.session.edits[-1].target
            await pilot.press("minus")
            await pilot.pause(0.2)
            await pilot.press("plus")
            await pilot.pause(0.2)
            check("with picks but no live edit, + and - zoom the camera and "
                  "leave the edit (D1, #121)",
                  geometry.session.live_edit is None
                  and len(geometry.session.edits) == 1
                  and geometry.session.edits[-1].target == target
                  and abs(geometry.zoom - 1.2) < 1e-9,
                  f"{geometry.session.edits} {geometry.zoom} {target}")

            table = app.query_one("#job_table")
            table.focus()
            await pilot.pause(0.1)
            before = app.focused
            await pilot.press("tab")
            await pilot.pause(0.2)
            check("Tab moves focus off the job list to another pane (D4)",
                  before is table and app.focused is not None and app.focused is not before,
                  f"{before!r} {app.focused!r}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_theme_picker_previews_and_remembers():  # noqa: PLR0915
    print("\nthe theme picker previews a theme, keeps it and remembers it (D6)")
    import asyncio
    import json
    import tempfile
    from pathlib import Path

    from orcamon.tui import settings
    from orcamon.tui.app import MonitorApp, ThemePicker

    config = settings.config_dir() / "settings.json"
    previous = config.read_text() if config.exists() else None
    config.unlink(missing_ok=True)

    try:
        async def drive(root):
            app = MonitorApp(root, liveness="mtime", notify_mode="off")
            async with app.run_test(size=(180, 50)) as pilot:
                await pilot.pause(0.2)
                check("a fresh app starts on tokyo-night when nothing is saved (D6)",
                      app.theme == "tokyo-night", app.theme)

                await pilot.press("T")
                await pilot.pause(0.2)
                check("T opens the theme picker",
                      isinstance(app.screen, ThemePicker), type(app.screen).__name__)

                await pilot.press("down")
                await pilot.pause(0.2)
                check("the highlight previews the first theme when the last wraps, unsaved",
                      app.theme == "atom-one-dark" and not config.exists(),
                      f"{app.theme} {config.exists()}")

                await pilot.press("escape")
                await pilot.pause(0.2)
                check("escape restores the theme it opened on and writes nothing",
                      app.theme == "tokyo-night" and not config.exists()
                      and not isinstance(app.screen, ThemePicker),
                      f"{app.theme} {config.exists()}")

                await pilot.press("T")
                await pilot.pause(0.2)
                await pilot.press("down")
                await pilot.pause(0.2)
                await pilot.press("enter")
                await pilot.pause(0.2)
                stored = json.loads(config.read_text()) if config.exists() else None
                check("enter keeps the previewed theme and saves its name (D6)",
                      app.theme == "atom-one-dark" and stored == {"theme": "atom-one-dark"},
                      f"{app.theme} {stored}")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _water_job(root, "water")
            asyncio.run(drive(root))

            app = MonitorApp(root, liveness="mtime", notify_mode="off")
            check("a new app applies the saved theme at start (D6)",
                  app.theme == "atom-one-dark", app.theme)

            config.write_text(json.dumps({"theme": "no-such-theme"}))
            app = MonitorApp(root, liveness="mtime", notify_mode="off")
            check("an unknown saved name is ignored (D6)",
                  app.theme == "tokyo-night", app.theme)

            config.write_text("not json")
            app = MonitorApp(root, liveness="mtime", notify_mode="off")
            check("a malformed settings file is ignored like no settings (D6)",
                  app.theme == "tokyo-night", app.theme)
    finally:
        if previous is None:
            config.unlink(missing_ok=True)
        else:
            config.write_text(previous)


def test_statuses_take_the_theme_colours():
    print("\nstatuses, the summary and the chart follow the theme (D7)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.color import Color

    from orcamon.tui.app import (POINT_MARKER, MonitorApp, contrast,
                                 theme_palette, themed, themed_markup)

    check("themed() rewrites only the words the palette knows",
          themed("bold red", {"red": "#BF616A"}) == "bold #BF616A"
          and themed("dim", {"red": "#BF616A"}) == "dim",
          f"{themed('bold red', {'red': '#BF616A'})!r} "
          f"{themed('dim', {'red': '#BF616A'})!r}")
    escaped = r"[bold green]finished[/bold green] \[x]"
    check("themed_markup() rewrites tag styles and leaves \\[ alone",
          themed_markup(escaped, {"green": "#A3BE8C"})
          == "[bold #A3BE8C]finished[/bold #A3BE8C] \\[x]",
          themed_markup(escaped, {"green": "#A3BE8C"}))

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(job.status_known for job in app.jobs)
                       and app.jobs_list.status_fact("water") is not None
                       and "summary" in app._rendered_text) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await pilot.pause(0.2)

            # UP4 backlog: _retheme clears the chart's signature, so the next
            # draw after a theme change redraws the selected dot. Record what
            # the chart passes, as test_the_chart_marks_the_point_it_selected
            # does, and read the colour after the switch.
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while len(chart._points) < 2 and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            chart.select_point(cycle=1)
            await pilot.pause(0.2)
            calls = []
            real_scatter = chart.plt.scatter
            chart.plt.scatter = lambda *args, **kw: (
                calls.append((args, kw)), real_scatter(*args, **kw))[1]

            app.theme = "nord"
            await pilot.pause()
            await pilot.pause()
            status_style = str(table.get_cell("water", "status").style).lower()
            check("a finished job's status cell takes nord's success colour (D7)",
                  "#a3be8c" in status_style, status_style)
            summary = app._rendered_text.get("summary", "")
            check("the summary is markup in nord's success colour (D7)",
                  "#A3BE8C" in summary, summary[:200])

            # The chart marks the selected point in the palette's readable
            # red (D1), not the theme's raw error colour (2.45:1 on nord).
            palette_red = theme_palette(app)["red"]
            selection_color = Color.parse(palette_red).rgb
            marked = [args for args, kw in calls
                      if len(args) >= 2 and args[0] == [1] and len(args[1]) == 1
                      and kw.get("marker") == POINT_MARKER
                      and kw.get("color") == selection_color]
            check("the chart redraws the selected dot in nord's readable red (D1)",
                  marked, f"{calls!r} expected color {selection_color!r}")
            surface = app.theme_variables["surface"]
            check("the chart dot's red is readable on nord's surface (D1)",
                  contrast(palette_red, surface) >= 3.0,
                  f"{palette_red} on {surface}: {contrast(palette_red, surface)}")

            app.theme = "textual-light"
            await pilot.pause()
            await pilot.pause()
            background = app.query_one("#geometry").view().background
            check("the geometry pane takes the theme's surface as its background (D8)",
                  background == (216, 216, 216), f"{background}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_every_theme_is_readable():
    print("\nevery theme the picker offers draws every palette colour readably (D3, D4)")
    import asyncio
    import json
    import tempfile
    from pathlib import Path

    from orcamon.tui import settings
    from orcamon.tui.app import MonitorApp, contrast, pickable_themes, readable, theme_palette

    check("readable() steps a colour that misses the minimum until it reaches it (D4)",
          contrast(readable("#4EBF71", "#D8D8D8"), "#D8D8D8") >= 3.0
          and readable("#4EBF71", "#D8D8D8") != "#4EBF71",
          readable("#4EBF71", "#D8D8D8"))

    config = settings.config_dir() / "settings.json"
    previous = config.read_text() if config.exists() else None
    config.unlink(missing_ok=True)
    config.parent.mkdir(parents=True, exist_ok=True)

    try:
        async def drive(root):
            app = MonitorApp(root, liveness="mtime", notify_mode="off")
            names = pickable_themes(app)
            check("the picker offers the 19 themes that are not ANSI (D3)",
                  len(names) == 19 and not any(name.startswith("ansi-") for name in names),
                  f"{names}")

            async with app.run_test(size=(180, 50)) as pilot:
                for name in names:
                    app.theme = name
                    await pilot.pause()
                    await pilot.pause()
                    palette = theme_palette(app)
                    surface = app.theme_variables["surface"]
                    worst = min(contrast(colour, surface) for colour in palette.values())
                    check(f"{name}'s palette colours are readable on its surface (D4)",
                          worst >= 3.0, f"{palette} on {surface}: {worst}")

                app.theme = "nord"
                await pilot.pause()
                await pilot.pause()
                check("a palette colour that is readable already is left alone (D4)",
                      theme_palette(app)["green"] == "#A3BE8C", theme_palette(app))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _water_job(root, "water")
            asyncio.run(drive(root))

            config.write_text(json.dumps({"theme": "ansi-dark"}))
            app = MonitorApp(root, liveness="mtime", notify_mode="off")
            check("a saved ANSI theme is ignored and tokyo-night stays (D3)",
                  app.theme == "tokyo-night", app.theme)
    finally:
        if previous is None:
            config.unlink(missing_ok=True)
        else:
            config.write_text(previous)


def test_the_command_palette_is_off():
    print("\nTextual's ctrl+p command palette is off; the ? panel replaced it (D14)")
    import asyncio

    from orcamon.tui.app import MonitorApp

    check("the app disables Textual's built-in command palette",
          MonitorApp.ENABLE_COMMAND_PALETTE is False)

    async def drive(root):
        app = MonitorApp(root, liveness="test")
        async with app.run_test(size=(180, 50)):
            check("Textual copies the class flag onto the instance",
                  app.use_command_palette is False, f"{app.use_command_palette}")

    with _Tree() as t:
        asyncio.run(drive(t.root))


def test_w_asks_for_the_keywords():  # noqa: PLR0915
    print("\nw asks for the draft's keywords, pre-filled from the source (D7)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp, ValuePrompt

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            # The opening is the newest-file Job now, so name the Job this
            # test edits; what the test asserts is unchanged.
            app._select_label("water")
            deadline = _time.monotonic() + 5
            while not (geometry.session.job is not None
                       and geometry.session.job.label == "water") \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            geometry.focus()
            await pilot.press("s")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"1 0 2")
            await pilot.press("enter")
            await pilot.pause(0.2)
            await pilot.press("e")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"110")
            await pilot.press("enter")
            await pilot.pause(0.2)

            await pilot.press("w")
            await pilot.pause(0.2)
            await pilot.press("enter")
            await pilot.pause(0.2)
            prompt = app.screen
            field = prompt.query_one("#value") if isinstance(prompt, ValuePrompt) else None
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("after the directory, w asks for the keywords from the source; "
                  "escape writes nothing and keeps the preview",
                  isinstance(prompt, ValuePrompt)
                  and getattr(field, "value", None) == "! B97-3c Opt Freq PAL4"
                  and not isinstance(app.screen, ValuePrompt)
                  and not (root / "water_edit1").exists()
                  and geometry.session.edits,
                  f"{prompt!r} {getattr(field, 'value', None)!r} {app.screen!r} "
                  f"{(root / 'water_edit1').exists()} {geometry.session.edits}")

            await pilot.press("w")
            await pilot.pause(0.2)
            await pilot.press("enter")
            await pilot.pause(0.2)
            app.screen.query_one("#value").value = "! B97-3c OptTS Freq"
            await pilot.press("enter")
            await pilot.pause(0.2)
            text = (root / "water_edit1" / "job.inp").read_text()
            check("the keywords line replaces the source's ! lines in the written input",
                  text == ("# orcamon draft: water · cycle 2 · set angle 1-0-2 to "
                           "110.0° (was 104.5°)\n! B97-3c OptTS Freq\n"
                           "%maxcore 2000\n* xyzfile 0 1 job.xyz\n"),
                  repr(text))

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "water")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_group_keys_reach_the_session():  # noqa: C901, PLR0915
    print("\n] [ M and g reach the edit session's walks, the pane shows the "
          "result, and a refusal is notified with today's text (D5, D6)")
    import asyncio
    import math
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):  # noqa: C901, PLR0915
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            # The opening is the newest-file Job now, so name the Job this
            # test edits; what the test asserts is unchanged.
            app._select_label("water")
            deadline = _time.monotonic() + 5
            while not (geometry.session.job is not None
                       and geometry.session.job.label == "water") \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            seen = []
            real = app.notify
            app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]
            title = lambda: geometry.border_title
            while geometry._pick_map is None and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            def cell(i):
                """A cell where the text pane draws atom `i` itself (see
                `test_the_tui_picks_atoms_by_click`)."""
                from orcamon.core.geometry import atom_radius
                from orcamon.shared import geometry_text

                atoms_drawn, _view, drawn = geometry._pick_map
                cx, cy = drawn.projected[i][0], drawn.projected[i][1]
                radius = atom_radius(atoms_drawn[i][0], "cpk", True) * drawn.scale
                for k in range(len(drawn.owner)):
                    if drawn.owner[k] != i or not drawn.ink[k]:
                        continue
                    if (k // drawn.dots_w) % 4 not in (1, 2):
                        continue
                    if not 0.7 * radius <= math.hypot(
                            k % drawn.dots_w - cx, k // drawn.dots_w - cy) <= radius + 1:
                        continue
                    candidate = (k % drawn.dots_w // 2, k // drawn.dots_w // 4)
                    if geometry_text.atom_at(drawn, candidate,
                                             (drawn.width, drawn.height)) == i:
                        return candidate
                raise AssertionError(f"no drawn cell for atom {i}")

            async def click(c, control=False):
                # + 1: the click offset is to the pane's outer region, and the
                # first content cell sits one cell inside the round border.
                await pilot.click("#geometry", offset=(c[0] + 1, c[1] + 1), control=control)
                await pilot.pause(0.2)

            async def press(key):
                geometry.focus()
                await pilot.press(key)
                await pilot.pause(0.2)

            await click(cell(2), control=True)
            check("a ctrl+click starts the group and leaves the picks alone",
                  geometry.session.group == frozenset({2}) and geometry.session.picks == (),
                  f"{geometry.session.group} {geometry.session.picks}")
            await press("right_square_bracket")
            check("] reaches the walk and the pane draws the grown group",
                  geometry.session.group == frozenset({0, 2}) and "group 2" in title(),
                  f"{geometry.session.group} {title()!r}")

            await press("left_square_bracket")
            check("[ reaches the undo and the pane draws the group it restored",
                  geometry.session.group == frozenset({2}) and "group 1" in title(),
                  f"{geometry.session.group} {title()!r}")

            # The click rules are the widget's own, so only a click can pin
            # them: no session test sees which atom a click names or what
            # ctrl does with it.
            await click(cell(1), control=True)
            check("a ctrl+click adds an atom to the group",
                  geometry.session.group == frozenset({1, 2}), f"{geometry.session.group}")
            await click(cell(1), control=True)
            await click(cell(2), control=True)
            check("a ctrl+click on an atom already in the group takes it out",
                  geometry.session.group == frozenset(), f"{geometry.session.group}")

            await click(cell(1))
            check("a plain click still picks the atom",
                  geometry.session.picks == (1,) and geometry.session.group == frozenset(),
                  f"{geometry.session.picks} {geometry.session.group}")
            await press("M")
            check("M reaches the walk and the pane draws the molecule the picks sit in",
                  geometry.session.group == frozenset({0, 1, 2}) and "group 3" in title(),
                  f"{geometry.session.group} {title()!r}")

            await press("left_square_bracket")
            check("[ undoes M", geometry.session.group == frozenset(),
                  f"{geometry.session.group}")
            await press("M")

            await press("escape")
            await press("escape")
            await click(cell(1))
            await press("g")
            check("g reaches the rule and the pane draws the picks moved into the group",
                  geometry.session.group == frozenset({1}) and geometry.session.picks == ()
                  and "group 1" in title(),
                  f"{geometry.session.group} {geometry.session.picks} {title()!r}")

            await press("escape")
            await press("right_square_bracket")
            check("] with nothing picked is refused with today's text",
                  "pick an atom first (click it), or ctrl+click to start a group" in seen
                  and geometry.session.group == frozenset(),
                  f"{seen!r} {geometry.session.group}")

            await press("g")
            check("g with nothing picked is refused with today's text",
                  "pick atoms first (s, or click them)" in seen,
                  f"{seen!r}")

            await press("M")
            check("M with nothing picked is refused with today's text",
                  seen.count("pick an atom first (click it), or ctrl+click to start a group") == 2
                  and geometry.session.group == frozenset(),
                  f"{seen!r} {geometry.session.group}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_every_popup_shares_one_frame():  # noqa: PLR0915
    print("\nevery pop-up shares one 96 x 24 frame (D2)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui import settings
    from orcamon.tui.app import (
        AtomPrompt, KeysPanel, MonitorApp, ThemePicker, ValuePrompt,
    )

    config = settings.config_dir() / "settings.json"
    previous = config.read_text() if config.exists() else None
    config.unlink(missing_ok=True)

    try:
        async def drive(root):
            app = MonitorApp(root, liveness="mtime", notify_mode="off")
            async with app.run_test(size=(180, 50)) as pilot:
                geometry = app.query_one("#geometry")
                deadline = _time.monotonic() + 5
                while not (app.jobs and all(j.status_known for j in app.jobs)
                           and geometry.session.job is not None
                           and geometry.session.job.label == "water") and _time.monotonic() < deadline:
                    await pilot.pause(0.05)

                async def popup(expected, title, label):
                    """Wait for `expected`'s `#popup` to lay out, then check the
                    frame's size and title (D2)."""
                    box = None
                    deadline = _time.monotonic() + 3
                    while _time.monotonic() < deadline:
                        found = app.screen.query("#popup")
                        box = found.first() if found else None
                        if (isinstance(app.screen, expected) and box is not None
                                and box.region.width == 96 and box.region.height == 24
                                and box.border_title == title):
                            break
                        await pilot.pause(0.05)
                    check(label,
                          isinstance(app.screen, expected) and box is not None
                          and (box.region.width, box.region.height) == (96, 24)
                          and box.border_title == title,
                          f"{type(app.screen).__name__} {getattr(box, 'region', None)} "
                          f"{getattr(box, 'border_title', None)!r}")

                geometry.focus()

                await pilot.press("question_mark")
                await popup(KeysPanel, "keys",
                            "? opens the shared 96 x 24 frame titled keys")
                await pilot.press("escape")
                await pilot.pause(0.2)

                await pilot.press("T")
                await popup(ThemePicker, "theme",
                            "T opens the shared 96 x 24 frame titled theme")
                await pilot.press("escape")
                await pilot.pause(0.2)

                await pilot.press("T")
                await pilot.pause(0.2)
                await pilot.press("down")
                await pilot.pause(0.2)
                await pilot.press("enter")
                await pilot.pause(0.2)
                check("keeping a theme closes the picker (D2)",
                      not isinstance(app.screen, ThemePicker),
                      f"{type(app.screen).__name__}")

                geometry.focus()
                await pilot.press("s")
                await popup(AtomPrompt, "pick atoms",
                            "s opens the shared 96 x 24 frame titled pick atoms")
                await pilot.press("escape")
                await pilot.pause(0.2)

                await pilot.press("s")
                for _ in range(5):
                    await pilot.press("backspace")
                await pilot.press(*"1 0 2")
                await pilot.press("enter")
                await pilot.pause(0.2)
                await pilot.press("e")
                await popup(ValuePrompt, "set value",
                            "e opens the shared 96 x 24 frame titled set value")
                await pilot.press("escape")
                await pilot.pause(0.2)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _water_job(root, "water")
            asyncio.run(drive(root))
    finally:
        if previous is None:
            config.unlink(missing_ok=True)
        else:
            config.write_text(previous)


def test_clicks_land_whatever_the_terminal_reports():
    print("\na click selects the Job under it, whatever the terminal says about "
          "in-band resize and pixel mouse")
    import tempfile
    from pathlib import Path

    if not _StandInTerminal.available():
        print("  skip  no pseudo-terminals on this platform")
        return

    # Tall enough for a few rows of the jobs list, and then for rows of it
    # below where the terminal used to end.
    COLS, ROWS, TALLER = 120, 34, 64

    def session(root, cells=(None, None), **terminal):
        """One TUI on one stand-in terminal. Returns what a person would see
        -- the Job shown at start, after a click on a row, after the down
        key, and after a click on a row the terminal only has once it has
        grown, then the exit status `q` ends the TUI with -- and the two
        cells clicked. Given `cells`, those are clicked; without them they
        are found by trying rows, which is how the plain terminal sets them
        for the others, so no row is assumed to hold any particular Job."""
        term = _StandInTerminal(root, COLS, ROWS, **terminal)
        try:
            seen = [term.job(timeout=20)]

            def click(cell, rows):
                # A click can reach the app before it has laid out the size
                # it was just given, so a known cell is tried again.
                for tried in ([cell] * 3 if cell else [(10, row) for row in rows]):
                    term.click(*tried)
                    moved = term.job(other_than=seen[-1], timeout=2)
                    if moved is not None:
                        seen.append(moved)
                        return tried
                seen.append(None)
                return None

            first = click(cells[0], (8, 7, 9, 6, 10))
            term.press_down()
            seen.append(term.job(other_than=seen[-1]))
            term.resize(COLS, TALLER)
            second = click(cells[1], (40, 38, 42, 37, 39))
            seen.append(term.quit())
            return seen, (first, second)
        finally:
            term.close()

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # Enough Jobs to fill the jobs list of the taller terminal. The first
        # Job's input is the newest, so the list opens on row 0 as this test
        # clicks from the top; what it asserts is unchanged.
        import time as _time

        stamp = _time.time()
        for n in range(48):
            path = root / f"job_{n:02d}.inp"
            path.write_text("! HF def2-SVP\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n")
            os.utime(path, (stamp - n, stamp - n))

        plain, cells = session(root)
        start, clicked, keyed, clicked_taller, status = plain
        check("on a plain terminal a click selects another Job, the down key moves on, "
              "a click below the old bottom edge lands once the terminal has grown, "
              "and q ends the TUI",
              None not in plain and len({start, clicked, keyed}) == 3
              and clicked_taller != keyed and status == 0, f"{plain} {cells}")
        if None in plain:
            return

        herdr_like, _ = session(root, cells, in_band_resize=True)
        check("a terminal that offers in-band resize but reports the mouse in cells "
              "does the same",
              herdr_like == plain, f"{herdr_like} != {plain}")

        unasked, _ = session(root, cells, reports_unasked=True)
        check("and so does one that reports its size without being asked",
              unasked == plain, f"{unasked} != {plain}")

        left_on, _ = session(root, cells, in_band_resize=True, pixel_mouse_left_on=True)
        check("and one left reporting the mouse in pixels is put back in cells "
              "at start",
              left_on == plain, f"{left_on} != {plain}")


def test_derive_irc_refuses_without_irc_keywords_or_hessian():
    print("\nderive --irc: refused without IRC on the ! line, or without a Hessian")
    with _Tree() as t:
        (t.root / "opt_done" / "job.hess").write_text("hessian\n")
        draft = t.root / "irc_bad"
        code, out, err = t.run("derive", "opt_done", "--keywords", "! B97-3c Opt",
                               "--irc", "--no-focus", "--draft", str(draft))
        check("a ! line that runs no IRC is refused before anything is written",
              code == 2 and "IRC" in err and not draft.exists(), f"{code} {out} {err}")

        # `opt_maxiter` has no <stem>.hess beside its input.
        code, out, err = t.run("derive", "opt_maxiter", "--keywords", "! B97-3c IRC",
                               "--irc", "--no-focus", "--draft", str(t.root / "irc_nohess"))
        check("a source with no Hessian is refused",
              code == 2 and "hess" in err.lower(), f"{code} {out} {err}")

        code, out, err = t.run("derive", "opt_done", "--keywords", "! B97-3c IRC",
                               "--irc-steps", "3", "--no-focus",
                               "--draft", str(t.root / "irc_nosteps"))
        check("--irc-steps without --irc is refused",
              code == 2 and "--irc-steps" in err, f"{code} {out} {err}")


def test_a_one_molecule_run_enumerates_cyclobutenes_ring_opening():
    print("\n#331: cyclobutene's ring opening is enumerated with --max-form 0")
    import json
    import tempfile
    from pathlib import Path

    # Cyclobutene's SMILES C1=CCC1 numbers the ring C0=C1-C2-C3-C0. The
    # sigma bond the ring opens is C2-C3 (1-based C3-C4).
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _one_partner_draft(root, "C1=CCC1")
        code, out, err = _propose_enumerate_one(root, "--max-form", "0")
        path = root / "candidates.json"
        document = (json.loads(path.read_text()) if path.is_file() else None)
        opened = []
        for candidate in document["candidates"] if document else []:
            shapes = _one_atom_shape(document, candidate)
            if (len(shapes) == 1 and shapes[0][0] == "broken"
                    and set(shapes[0][1]) == {("C", 2), ("C", 3)}):
                opened.append(candidate)
        check("the set that breaks the ring's C2-C3 sigma bond is one Candidate",
              failed[0] == 0 and code == 0 and len(opened) == 1,
              f"{failed} exit {code} "
              f"{[(_one_atom_shape(document, c)) for c in (document or {}).get('candidates', [])][:8]}")
        check("its product is the open butadiene",
              bool(opened)
              and [product["smiles"] for product in opened[0]["products"]]
              == ["[H]C([H])=C([H])C([H])=C([H])[H]"],
              f"{opened[0]['products'] if opened else None}")


def test_opening_a_job_shows_its_status_at_once_and_fills_on_read():
    print("\nthe opened Job: its cheap status at once, the full read when it lands")
    import asyncio

    from orcamon.tui.app import MonitorApp

    async def drive(t):
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _settle(app, pilot)
            done = next(job for job in app.jobs if job.label == "opt_done")
            check("opt_done is not read in full before it is opened", not done.parsed)

            # Hold the lock the scan worker takes to read the Job: the full
            # read is in flight, and nothing public can hold it otherwise.
            with done.lock:
                app._select_label("opt_done")
                # The lock this test holds keeps the full read out for as long
                # as it waits, so a generous wait still shows "before the read".
                shown = await _until(lambda: "opt_done" in _summary_text(app)
                                     and "finished" in _summary_text(app), 30, pilot)
                check("the summary shows the Job's Label and its cheap status at once",
                      shown, f"{_summary_text(app)!r}")
                await pilot.press("m")
                handled = await _until(lambda: app.maximized, 30, pilot)
                await pilot.press("m")
                restored = await _until(lambda: not app.maximized, 30, pilot)
                check("a key press is still handled while the read is held",
                      handled and restored, f"{handled} {restored}")

            def all_filled():
                return (done.parsed and "cycle 3" in _summary_text(app)
                        and app.query_one("#chart")._points
                        and app.query_one("#geometry").session.job is done)

            filled = await _until(all_filled, 8, pilot)
            check("when the read lands the summary, chart and geometry fill", filled,
                  f"parsed={done.parsed} {_summary_text(app)!r} "
                  f"{app.query_one('#chart')._points} "
                  f"{app.query_one('#geometry').session.job}")

            maxiter = next(job for job in app.jobs if job.label == "opt_maxiter")
            with maxiter.lock:
                app._select_label("opt_maxiter")
                shown = await _until(lambda: "opt_maxiter" in _summary_text(app)
                                     and "finished" in _summary_text(app), 30, pilot)
                check("another Job shows its cheap status while held",
                      shown, f"{_summary_text(app)!r}")
            filled = await _until(
                lambda: maxiter.parsed
                and "without converging" in _summary_text(app), 8, pilot)
            check("its full read fills the summary with its flag message", filled,
                  f"parsed={maxiter.parsed} {_summary_text(app)!r}")

    with _Tree() as t:
        asyncio.run(drive(t))


def test_a_render_while_the_scan_holds_the_job_shows_its_last_snapshot():
    print("\nthe snapshot render: a job the scan thread holds is rendered from "
          "its last snapshot, not skipped (ADR 0055)")
    import asyncio
    import threading

    from orcamon.tui.app import MonitorApp

    async def drive(t):
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _settle(app, pilot)
            running = next(job for job in app.jobs if job.label == "scan_running")
            app._select_label("scan_running")
            read = await _until(lambda: running.parsed
                                and "cycle 1" in _summary_text(app), 15, pilot)
            first = _summary_text(app)
            check("the running job is read and its summary shows its cycle 1",
                  read, f"{first!r}")
            # Another job on screen: the render that follows has to replace it.
            app._select_label("opt_done")
            moved = await _until(lambda: "cycle 3" in _summary_text(app), 15, pilot)
            check("another job is on screen first", moved, f"{_summary_text(app)!r}")

            # The scan thread's stand-in: another thread holds the job's lock
            # while the job's output grows. Nothing public can hold it
            # otherwise.
            held, release = threading.Event(), threading.Event()

            def hold():
                with running.lock:
                    held.set()
                    release.wait(30)

            holder = threading.Thread(target=hold, daemon=True)
            holder.start()
            try:
                held.wait(5)
                out = running.out_path
                out.write_text(out.read_text() + _CYCLE.format(n=2) + "\n"
                               + _coords(0.5) + "FINAL SINGLE POINT ENERGY     "
                               "-80.123456789\n")
                app._select_label("scan_running")
                shown = await _until(lambda: "cycle 1" in _summary_text(app),
                                     15, pilot)
                check("the render is not skipped: the pane shows the job's last "
                      "snapshot, with the first read's content, while the read "
                      "of the grown file waits on the lock",
                      shown and "cycle 2" not in _summary_text(app),
                      f"{_summary_text(app)!r}")
                check("the geometry pane is given the job too",
                      app.query_one("#geometry").session.job is running, "")
            finally:
                release.set()
                holder.join(5)
            filled = await _until(lambda: "cycle 2" in _summary_text(app), 15, pilot)
            check("when the lock is released and the scan reads again, the pane "
                  "shows the new content", filled, f"{_summary_text(app)!r}")

    with _Tree() as t:
        asyncio.run(drive(t))


def test_moving_away_releases_a_job_and_reopening_resumes_its_cache():
    print("\nthe opened Job: released on leaving, resumed from its cache on return")
    import asyncio
    import json

    from orcamon.core import cache
    from orcamon.tui.app import MonitorApp

    async def drive(t):
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _settle(app, pilot)
            done = next(job for job in app.jobs if job.label == "opt_done")
            app._select_label("opt_done")
            check("opt_done is read in full when opened", await _until(
                lambda: done.parsed, 8, pilot), "")

            app._select_label("scan_done")
            released = await _until(lambda: not done.parsed, 8, pilot)
            check("moving away releases its full state", released,
                  f"parsed={done.parsed}")
            entry = cache.entry_path(done.out_path)
            check("the release wrote its cache entry first", entry.exists(), f"{entry}")

            # A cycle the output cannot produce: 99 only comes from the entry.
            document = json.loads(entry.read_text())
            cached = cache._decode(document["record"])
            cached.cycle = 99
            done.parser.state = cached
            check("the entry is planted with cycle 99", cache.save(done.parser))

            app._select_label("opt_done")
            resumed = await _until(
                lambda: done.parsed and done.state.cycle == 99, 8, pilot)
            check("reopening resumes from the entry, not from zero", resumed,
                  f"parsed={done.parsed} cycle={done.state.cycle}")

    with _Tree() as t:
        asyncio.run(drive(t))


def test_a_short_terminal_gives_the_rows_to_the_job_list():
    print("\nthe layout: below 30 rows the chart shrinks first and the summary "
          "yields, and below 24 rows the chart goes (#237)")
    import asyncio
    import tempfile
    from pathlib import Path

    from orcamon.tui.app import JobTree, MonitorApp

    async def drive(root, size):
        seen = {}
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=size) as pilot:
            ready = await _until(lambda: bool(app.jobs) and all(
                job.status_known for job in app.jobs), 10, pilot)
            check("every Job's status is known", ready, "")
            await pilot.pause(0.3)
            table = app.query_one("#job_table", JobTree)
            summary = app.query_one("#summary")
            chart = app.query_one("#chart")
            seen.update(
                size=size,
                compact=app.screen.has_class("compact"),
                tiny=app.screen.has_class("tiny"),
                job_rows=(table.scrollable_content_region.height
                          - table.header_height),
                summary=summary.region.height,
                chart=chart.region.height,
                chart_shown=chart.display,
            )
        return seen

    async def hide_then_grow(root):
        # `C` must not record a hide the person cannot see: on a tiny
        # terminal the layout already hides the chart (#237).
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(120, 22)) as pilot:
            ready = await _until(lambda: bool(app.jobs) and all(
                job.status_known for job in app.jobs), 10, pilot)
            check("every Job's status is known", ready, "")
            await pilot.press("C")
            await pilot.pause(0.2)
            no_chart = app.screen.has_class("no-chart")
            await pilot.resize_terminal(120, 50)
            await pilot.pause(0.3)
            return no_chart, app.query_one("#chart").display

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        tall = asyncio.run(drive(root, (120, 50)))
        edge = asyncio.run(drive(root, (120, 30)))
        short = asyncio.run(drive(root, (120, 29)))
        tiny = asyncio.run(drive(root, (120, 22)))
        recorded, chart_back = asyncio.run(hide_then_grow(root))

    check("120x50 is not compact: ten chart rows, an eight-row summary and "
          "eight job rows",
          not tall["compact"] and tall["chart"] == 10 and tall["summary"] == 8
          and tall["job_rows"] >= 8, f"{tall}")
    check("30 rows is the last height that is not compact",
          not edge["compact"] and edge["chart"] == 10 and edge["summary"] == 8
          and edge["job_rows"] >= 8, f"{edge}")
    check("a 29-row terminal is compact: the chart six, the summary six, "
          "eight job rows",
          short["compact"] and not short["tiny"] and short["chart"] == 6
          and short["summary"] == 6 and short["job_rows"] >= 8, f"{short}")
    check("a 22-row terminal hides the chart first",
          tiny["compact"] and tiny["tiny"] and tiny["chart_shown"] is False
          and tiny["summary"] == 6 and tiny["job_rows"] >= 8, f"{tiny}")
    check("C on a tiny terminal records no hide: the chart is back when the "
          "terminal grows", recorded is False and chart_back is True,
          f"no-chart={recorded} shown={chart_back}")


def test_the_opening_follows_the_first_pass():
    print("\nthe start: the opening follows the first full pass until it retires "
          "(#212, #217)")
    import asyncio

    from orcamon.tui.app import READING, JobTree, MonitorApp

    async def drive(t):
        _follows_pass_tree(t)
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            with _held_first_pass() as (reached, release):
                check("the held first pass reaches the rows", await _until(
                    lambda: bool(app.jobs) and reached.is_set(), 10, pilot), "")
                check("while the pass is held, the selection and cursor are still "
                      "on the newest-file Job",
                      app.selected_label == "ts/final"
                      and _cursor_row_key(app) == "ts/final",
                      f"{app.selected_label!r} {_cursor_row_key(app)!r}")
                check("and only its branch is open",
                      _open_folders(app) == {"ts/final"}, f"{_open_folders(app)}")
                release.set()
            seen = await _until(
                lambda: app.selected_label == "scan_running"
                and all(job.status_known for job in app.jobs), 10, pilot)
            await pilot.pause(0.3)
            check("after the first pass the selection and cursor moved to the "
                  "latest-started running Job",
                  seen and _cursor_row_key(app) == "scan_running",
                  f"{app.selected_label!r} {_cursor_row_key(app)!r}")
            table = app.query_one("#job_table", JobTree)
            row = table.cursor_coordinate.row
            offset = table.scroll_offset.y
            visible = table.scrollable_content_region.height
            check("its row is scrolled into view",
                  offset <= row < offset + visible,
                  f"row={row} offset={offset} visible={visible}")
            check("the earlier choice's branch closed and only its own is open",
                  _open_folders(app) == {"scan_running"}, f"{_open_folders(app)}")
            job = app.selected_job()
            summary = _summary_text(app)
            check("the panes show it, read in full",
                  app.query_one("#geometry").border_subtitle == "scan_running"
                  and READING not in summary
                  and job is not None and job.parsed,
                  f"{app.query_one('#geometry').border_subtitle!r} "
                  f"parsed={None if job is None else job.parsed} "
                  f"summary={summary!r}")

    with _Tree() as t:
        asyncio.run(drive(t))


def test_the_opening_follows_the_latest_start():
    print("\nthe start: a known start beats an unknown one, and all unknown "
          "starts fall back to the newest file (#212, #217)")
    import asyncio
    import time as _time

    from orcamon.tui.app import MonitorApp

    async def drive(t, expect):
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            seen = await _until(
                lambda: app.selected_label == expect
                and all(job.status_known for job in app.jobs), 10, pilot)
            await pilot.pause(0.2)
            check(f"after the first pass the selection and cursor are {expect}",
                  seen and _cursor_row_key(app) == expect,
                  f"{app.selected_label!r} {_cursor_row_key(app)!r}")


    running_log = SYNTHETIC_OUTPUT.split("VIBRATIONAL FREQUENCIES")[0]

    with _Tree() as t:
        now = _time.time()
        # The fixture's scan log ends with ORCA's termination line, so it reads
        # finished however live it is: cut it to the running prefix.
        (t.dirs["scan_profile"] / "job.out").write_text(running_log)
        _age_tree(t.root, 3600)
        _stamp(t.dirs["opt_maxiter"] / "job.out", 10)
        t.live({t.dirs["scan_running"], t.dirs["scan_profile"],
                t.dirs["opt_maxiter"]},
               {t.dirs["scan_running"]: now - 300,
                t.dirs["scan_profile"]: now - 100,
                t.dirs["opt_maxiter"]: None})
        asyncio.run(drive(t, "scan_profile"))

    with _Tree() as t:
        (t.dirs["scan_profile"] / "job.out").write_text(running_log)
        _age_tree(t.root, 3600)
        _stamp(t.dirs["scan_running"] / "job.out", 40)
        _stamp(t.dirs["scan_profile"] / "job.out", 20)
        _stamp(t.dirs["opt_done"] / "job.out", 5)  # not live: must not win
        t.live({t.dirs["scan_running"], t.dirs["scan_profile"]},
               {t.dirs["scan_running"]: None, t.dirs["scan_profile"]: None})
        asyncio.run(drive(t, "scan_profile"))


def test_a_person_key_stands_against_the_opening():
    print("\nthe start: a key or a header click before the pass ends stands, "
          "and the rule never moves the cursor again (#212, #217)")
    import asyncio

    from orcamon.tui.app import MonitorApp

    async def drive(t, act):
        _follows_pass_tree(t)
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            with _held_first_pass() as (reached, release):
                check("the held first pass reaches the rows", await _until(
                    lambda: bool(app.jobs) and reached.is_set(), 10, pilot), "")
                await act(app, pilot)
                noted = (app.selected_label, _cursor_row_key(app))
                release.set()
            check("the first pass ends", await _first_pass_over(app, pilot), "")
            await pilot.pause(0.3)
            check("the person's choice stands after the pass",
                  (app.selected_label, _cursor_row_key(app)) == noted,
                  f"{(app.selected_label, _cursor_row_key(app))} != {noted}")
            check("and the rule did not move it to scan_running",
                  app.selected_label != "scan_running", f"{app.selected_label!r}")

    async def press_j(_app, pilot):
        await pilot.press("j")
        await pilot.pause(0.1)

    async def press_tab(_app, pilot):
        await pilot.press("tab")
        await pilot.pause(0.1)

    async def click_summary(_app, pilot):
        await pilot.click("#summary")
        await pilot.pause(0.2)

    async def click_job_header(app, pilot):
        table = app.query_one("#job_table")
        region = table._get_column_region(0)
        dx = table.content_region.x - table.region.x
        dy = table.content_region.y - table.region.y
        await pilot.click("#job_table",
                          offset=(region.x + region.width // 2 + dx, dy))
        await pilot.pause(0.3)
        check("the header click started a Sort", app.sort_column == "job",
              f"{app.sort_column!r}")

    with _Tree() as t:
        asyncio.run(drive(t, press_j))
    with _Tree() as t:
        asyncio.run(drive(t, press_tab))
    with _Tree() as t:
        asyncio.run(drive(t, click_summary))
    with _Tree() as t:
        asyncio.run(drive(t, click_job_header))


def test_a_scroll_of_the_jobs_list_stands_against_the_opening():
    print("\nthe start: a wheel scroll or a scrollbar press that scrolls the "
          "jobs list before the pass ends is the person acting (#212, #217)")
    import asyncio

    from textual.events import (MouseDown, MouseScrollLeft, MouseScrollRight,
                                MouseScrollUp, MouseUp)
    from textual.pilot import _get_mouse_message_arguments
    from textual.scrollbar import ScrollBar

    from orcamon.tui.app import JobTree, MonitorApp

    async def from_the_terminal(app, pilot, events, target, offset):
        # As a terminal's mouse report arrives: through the driver to the
        # App, which forwards it to the screen. Textual's pilot hands mouse
        # events to the screen directly and skips the App, so it cannot show
        # what the App sees of a real wheel or press.
        args = _get_mouse_message_arguments(target, offset)
        for cls in events:
            app._driver.process_message(cls(**args))
            await pilot.pause(0.05)

    async def drive(t, act):
        _follows_pass_tree(t)
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        # Short enough that the jobs list overflows: the pane scrolls, and
        # Textual stops a mouse event that scrolled it before the App's own
        # handlers see it. The compact layout (#237) hides the chart and caps
        # the summary below 24 rows, so a held first pass leaves the table
        # room for the whole ten-row tree at 18; 12 rows always overflows.
        async with app.run_test(size=(120, 12)) as pilot:
            with _held_first_pass() as (reached, release):
                check("the held first pass reaches the rows", await _until(
                    lambda: bool(app.jobs) and reached.is_set(), 10, pilot), "")
                await act(app, pilot)
                noted = app.selected_label
                release.set()
            check("the first pass ends", await _first_pass_over(app, pilot), "")
            await pilot.pause(0.3)
            check("the rule did not move the selection after the scroll",
                  app.selected_label == noted and noted != "scan_running",
                  f"noted={noted!r} now={app.selected_label!r}")

    async def wheel_up(app, pilot):
        table = app.query_one("#job_table", JobTree)
        before = table.scroll_offset.y
        await from_the_terminal(app, pilot, [MouseScrollUp], table, (3, 3))
        await pilot.pause(0.3)
        check("the wheel scrolled the jobs list",
              table.scroll_offset.y != before, f"{before} -> {table.scroll_offset.y}")

    async def press_scrollbar(app, pilot):
        table = app.query_one("#job_table", JobTree)
        hit = next(((x, y) for x in range(table.region.x, table.region.right)
                    for y in range(table.region.y, table.region.bottom)
                    if isinstance(app.get_widget_at(x, y)[0], ScrollBar)), None)
        check("the jobs list shows a scrollbar", hit is not None)
        await from_the_terminal(app, pilot, [MouseDown, MouseUp], app.screen, hit)
        await pilot.pause(0.2)

    def wheel_sideways(cls):
        async def act(app, pilot):
            # A tilt wheel or a sideways swipe: the terminal reports it as
            # wheel button 6 or 7, which Textual reads as a sideways scroll.
            await from_the_terminal(app, pilot, [cls], app.query_one("#job_table"),
                                    (3, 3))
            await pilot.pause(0.2)
        return act

    with _Tree() as t:
        asyncio.run(drive(t, wheel_up))
    with _Tree() as t:
        asyncio.run(drive(t, press_scrollbar))
    with _Tree() as t:
        asyncio.run(drive(t, wheel_sideways(MouseScrollLeft)))
    with _Tree() as t:
        asyncio.run(drive(t, wheel_sideways(MouseScrollRight)))


def test_a_failed_first_sync_opens_on_the_mirror_and_retires_the_opening():
    print("\nthe start: a remote root whose first sync fails opens on the "
          "mirror's Job, and a pass after the failure still ends the rule "
          "(#212, #220)")
    import asyncio
    import time as _time
    from pathlib import Path

    from orcamon.core import steer
    from orcamon.tui.app import MonitorApp

    async def first(t):
        t.mirror.root.mkdir(parents=True, exist_ok=True)
        app = MonitorApp(t.mirror.root, liveness="mtime",
                         notify_mode="off", mirror=t.mirror)
        async with app.run_test(size=(180, 50)) as pilot:
            seen = await _until(
                lambda: app.mirror.state() is not None
                and app.mirror.state().get("complete")
                and app.selected_label == "scan_running"
                and app.jobs and all(job.status_known for job in app.jobs),
                20, pilot)
            check("the first session leaves a complete mirror on scan_running",
                  seen, f"{app.selected_label!r}")

    async def failing(t):
        t.mirror.root.mkdir(parents=True, exist_ok=True)
        app = MonitorApp(t.mirror.root, liveness="mtime",
                         notify_mode="off", mirror=t.mirror)
        async with app.run_test(size=(180, 50)) as pilot:
            opened = await _until(
                lambda: app.selected_label == "scan_running"
                and app.jobs and all(job.status_known for job in app.jobs),
                20, pilot)
            check("the TUI opens on the Job the mirror's opening names, "
                  "scan_running",
                  opened and _cursor_row_key(app) == "scan_running",
                  f"{app.selected_label!r} {_cursor_row_key(app)!r}")
            failed = await _until(
                lambda: "· sync failed" in app.sub_title, 20, pilot)
            check("the failed sync is on the status line and raises nothing",
                  failed and bool(app.jobs), app.sub_title)

            def scan_stamp():
                doc = steer.read_json(steer.scan_path())
                return None if doc is None else doc.get("updated_unix_s")

            # Two passes that end after the failure: the second one certainly
            # started after the first sync ended, so the rule has retired by
            # its end. A Job made newly running in the mirror must then not
            # pull the cursor; an armed rule would move to it.
            stamp = scan_stamp()
            seen_passes, deadline = 0, _time.monotonic() + 30
            while seen_passes < 2 and _time.monotonic() < deadline:
                await pilot.pause(0.1)
                now_stamp = scan_stamp()
                if now_stamp is not None and (stamp is None or now_stamp > stamp):
                    seen_passes += 1
                    stamp = now_stamp
            check("two passes end after the failed sync", seen_passes >= 2,
                  f"{seen_passes}")
            out = t.mirror.root / "opt_maxiter" / "job.out"
            out.write_text(out.read_text().replace(DONE, ""))
            _stamp(out, 1)
            seen = await _until(
                lambda: (app.jobs_list.status_fact("opt_maxiter") or ("", ""))[1]
                == "running", 20, pilot)
            await pilot.pause(0.3)
            check("a mirror Job made newly running does not pull the retired "
                  "cursor",
                  seen and app.selected_label == "scan_running"
                  and _cursor_row_key(app) == "scan_running",
                  f"{app.selected_label!r} {_cursor_row_key(app)!r}")

    with _Remote() as t:
        _age_tree(t.root, 3600)
        _stamp(t.dirs["scan_running"] / "job.out", 5)
        _stamp(t.dirs["not_yet"] / "job.inp", 1)
        asyncio.run(first(t))
        ssh = Path(os.environ["ORCAMON_SSH"]).with_name("ssh-fail")
        ssh.write_text("#!/bin/sh\nexit 1\n")
        ssh.chmod(0o755)
        os.environ["ORCAMON_SSH"] = str(ssh)
        asyncio.run(failing(t))


def test_sites_bounds_the_text_and_says_when_there_is_no_candidate():
    print("\nsites: the text shows 5 per role and counts the rest; He has none")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root, binaries = base / "root", base / "bin"
        root.mkdir()
        code, out, err = new_smiles_job(root, "COCCOC", "ether")
        check("the COCCOC job is written", code == 0, f"{code} {(out + err)!r}")
        with _fake_xtb_on_path(binaries):
            code, doc, err = run_json([*sites_cli(root), "sites", "ether", "--no-fukui"])
            h_donors = [row for row in doc["sites"] if row["role"] == "H donor"]
            check("--json lists all 10 H donors of COCCOC",
                  code == 0 and len(h_donors) == 10
                  and [row["atom"] for row in h_donors] == list(range(6, 16)),
                  f"{code} {len(h_donors)} {err!r}")
            code, out, err = run_orcamon([*sites_cli(root), "sites", "ether",
                                       "--no-fukui"])
            lines = out.splitlines()
            numbers = {str(i) for i in range(6, 16)}
            shown = [line for line in lines
                     if len(line.split()) >= 2 and line.split()[0] in numbers
                     and line.split()[1] == "H"]
            check("the text shows 5 H donors and says 5 more are in --json",
                  code == 0 and len(shown) == 5 and "5 more H donor" in out
                  and any(line == "H donor" for line in lines),
                  f"{code} {shown} {lines} {err!r}")

            (root / "he.xyz").write_text("1\n\nHe 0 0 0\n")
            code, out, err = run_orcamon([*sites_cli(root), "new", str(root / "he.xyz"),
                                       "--charge", "0", "--mult", "1",
                                       "--draft", str(root / "he"), "--no-focus"])
            code2, doc, err2 = run_json([*sites_cli(root), "sites", "he", "--no-fukui"])
            code3, out3, err3 = run_orcamon([*sites_cli(root), "sites", "he",
                                          "--no-fukui"])
            check("[He] has no candidate: an empty sites list, a line saying so, "
                  "and exit 0",
                  code == 0 and code2 == 0 and code3 == 0 and doc["sites"] == []
                  and "no candidate reacting atoms" in out3,
                  f"{code} {code2} {code3} {doc['sites']} {out3!r} {err3!r}")

BLACK_BOX_TESTS = [
    'test_a_running_multi_guest_docker_job_lists_the_poses_it_has',
    'test_a_running_docker_job_lists_its_poses_without_a_complete_section',
    'test_derive_irc_refuses_without_irc_keywords_or_hessian',
    'test_a_one_molecule_run_enumerates_cyclobutenes_ring_opening',
    'test_sites_bounds_the_text_and_says_when_there_is_no_candidate',
]

SLOW_TESTS = []

TESTS = [
    "test_the_edit_session_stays_terminal_free",
    "test_the_frame_pacer_stays_terminal_free",
    "test_a_running_multi_guest_docker_job_lists_the_poses_it_has",
    "test_a_running_docker_job_lists_its_poses_without_a_complete_section",
    "test_the_pane_draws_a_multilayer_job_whole",
    "test_the_pane_animates_a_multilayer_mode_whole",
    "test_the_pane_resolves_a_mode_once_per_geometry",
    "test_snapshot_prints_a_text_structure",
    "test_opening_a_job_shows_its_status_at_once_and_fills_on_read",
    "test_a_render_while_the_scan_holds_the_job_shows_its_last_snapshot",
    "test_moving_away_releases_a_job_and_reopening_resumes_its_cache",
    "test_a_short_terminal_gives_the_rows_to_the_job_list",
    "test_the_opening_follows_the_first_pass",
    "test_the_opening_follows_the_latest_start",
    "test_a_person_key_stands_against_the_opening",
    "test_a_scroll_of_the_jobs_list_stands_against_the_opening",
    "test_a_failed_first_sync_opens_on_the_mirror_and_retires_the_opening",
    "test_the_pane_and_snapshot_need_no_numpy_or_pillow",
    "test_a_text_click_picks_from_the_dot_owner_map",
    "test_a_text_click_falls_back_when_the_map_cannot_decide",
    "test_the_pane_opens_with_every_hydrogen_shown",
    "test_the_pane_draws_bond_orders_from_the_shown_point",
    "test_a_scrubbed_cycle_without_coordinates_draws_the_borrowed_cycles_orders",
    "test_text_fog_mixes_only_the_far_third",
    "test_text_fog_holds_still_under_rotation",
    "test_the_chart_arrows_follow_the_plotted_x",
    "test_the_border_carries_the_drawn_scans_geometry_energy",
    "test_the_border_quotes_a_borrowed_cycles_geometry_energy",
    "test_the_border_leaves_the_energy_out_until_it_is_printed",
    "test_the_border_carries_a_single_points_geometry_energy",
    "test_the_border_keeps_the_base_geometrys_energy_under_a_draft",
    "test_the_pane_carries_a_multilayer_cycles_energy",
    "test_the_border_carries_an_irc_points_geometry_energy",
    "test_the_border_carries_a_path_points_geometry_energy",
    "test_the_job_tree_folds",
    "test_the_sort_keys_cycle_the_job_list",
    "test_the_job_list_is_name_and_status",
    "test_the_job_list_names_files",
    "test_the_jobs_panel_scrollbars",
    "test_the_job_table_fits_its_pane",
    "test_the_header_names_orcamon_and_the_root",
    "test_the_header_bar_is_gone",
    "test_the_geometry_pane_names_its_job",
    "test_the_pane_draws_an_input_qm_region",
    "test_the_chart_marks_the_point_it_selected",
    "test_question_mark_lists_every_key",
    "test_the_key_panel_is_compact_and_complete",
    "test_the_keys_fit_a_narrow_pane",
    "test_a_markup_like_job_label_draws_as_written_on_the_geometry_border",
    "test_a_quiet_tick_rewrites_no_border",
    "test_the_input_popup_notices_what_it_cannot_show",
    "test_the_input_popup_shows_the_file_as_written",
    "test_the_input_popup_truncates_a_huge_file",
    "test_the_input_popup_fits_a_narrow_pane",
    "test_the_keys_need_no_ctrl_or_alt",
    "test_the_theme_picker_previews_and_remembers",
    "test_statuses_take_the_theme_colours",
    "test_every_theme_is_readable",
    "test_the_command_palette_is_off",
    "test_w_asks_for_the_keywords",
    "test_the_group_keys_reach_the_session",
    "test_every_popup_shares_one_frame",
    "test_clicks_land_whatever_the_terminal_reports",
    "test_derive_irc_refuses_without_irc_keywords_or_hessian",
    "test_a_one_molecule_run_enumerates_cyclobutenes_ring_opening",
    "test_sites_bounds_the_text_and_says_when_there_is_no_candidate",
]


if __name__ == "__main__":
    # A worker keeps the suite's shared temporary folder it was handed:
    # a second private one here would hide every fixture another worker
    # built.
    if os.environ.get("ORCAMON_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
