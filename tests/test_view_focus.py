"""The view and focus commands and the pair view: the document an
agent reads, the numbering, the group, the picks and the status line."""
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
    skill_body,
    DONE,
    MODE_FREQS,
    MODE_VECTORS,
    SELECT_ATOMS,
    _CONVERGED,
    _CYCLE,
    _OPT_FREQ,
    _Tree,
    _atoms_job,
    _coords,
    _cursor_row_key,
    _drawn_border,
    _follows_pass_tree,
    _freqs,
    _held_first_pass,
    _normal_modes,
    _opt,
    _scan,
    _select,
    _select_jobs,
    _until,
    _wait_for_jobs,
    _wait_parsed,
    _water_job,
    irc_tree,
    run_json,
    run_chemchi,
)
import os

def _pair_partners(root, source):
    """A pair-view tree: finished jobs `water` and `other`, and `partner_b`,
    a `new FILE` draft that never ran. Returns `new`'s result."""
    _water_job(root, "water")
    _water_job(root, "other")
    source.write_text("3\npartner B\nC 0.0 0.0 0.0\nH 1.09 0.0 0.0\n"
                      "H -0.36 1.03 0.0\n")
    return run_chemchi(["new", str(source), "--charge", "0", "--mult", "1",
                     "--draft", str(root / "partner_b"), "--no-focus"])


def _pair_fake_view(root):
    """A live TUI's view document for a `focus` test that answers by hand."""
    import time as _time

    from chemchi.core import steer

    return {"schema": steer.STEER_SCHEMA, "pid": os.getpid(),
            "host": steer.host_name(), "root": str(root.resolve()),
            "updated_unix_s": _time.time(), "job": None, "geometry": None,
            "mode": None, "selection": [], "measurement": None,
            "as_xyz": None, "focus": None}


def _pair_tree_snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes()
            for path in sorted(root.rglob("*")) if path.is_file()}


_PAIR_PICK_A = [
    ("C", 0.0, 0.0, 0.0),
    ("C", 4.6, 1.2, -0.9),
    ("O", 0.0, 5.0, 0.0),
    ("C", 5.0, 5.0, 0.0),
    ("O", 0.0, 0.0, 5.0),
    ("C", 5.0, 0.0, 5.0),
]


_PAIR_PICK_B = [
    ("N", 0.0, 0.0, 0.0),
    ("C", 4.6, 1.2, -0.9),
    ("O", 0.0, 5.0, 0.0),
    ("C", 5.0, 5.0, 0.0),
]


def _pair_pick_tree(root):
    """The pair-view picking fixture: finished jobs `hex` and `four`."""
    _atoms_job(root, "hex", _PAIR_PICK_A)
    _atoms_job(root, "four", _PAIR_PICK_B)


def _pair_pick_doc():
    """The live TUI's view document, or an empty one before its first publish."""
    from chemchi.core import steer

    return steer.read_json(steer.view_path()) or {}


def _pair_pick_chain(pair, picks):
    """Whether every pick maps through the drawn-index map to exactly one
    `(job, number)` within that job's atom count (#245).

    `pair.owners` is the one map from each drawn atom to its job and own
    number, and `pair.label_map` is what each drawn atom is numbered when
    labels are on. The map covers both jobs' own numbers exactly once.
    """
    counts = {pair.labels[0]: pair.first_count,
              pair.labels[1]: len(pair.atoms) - pair.first_count}
    owners = [pair.owner(index) for index in picks]
    labels = pair.label_map()
    covered = sorted(pair.owners) == sorted(
        (label, number) for label in pair.labels for number in range(counts[label]))
    return (len(pair.owners) == len(pair.atoms) == len(labels)
            and all(0 <= index < len(pair.atoms) for index in picks)
            and all(label in counts and 0 <= number < counts[label]
                    for label, number in owners)
            and all(labels[index] == pair.owners[index][1]
                    for index in range(len(pair.atoms)))
            and covered)


def _pair_click_cell(geometry, index):
    """A cell the pane's public hit-test resolves to drawn atom `index`.

    `core.geometry.pick_atom` is the public hit-test a click falls back on;
    the scan starts at the atom's projected centre, so a cell it returns is
    the one the pane draws that atom at.
    """
    from chemchi.core.geometry import pick_atom, screen_positions

    atoms = list(geometry.session.atoms)
    width, height = geometry.content_size.width, geometry.content_size.height
    view = geometry.view()
    frame = geometry._pick_frame(width, height)
    dot_aspect = geometry._pick_aspect()
    x, y, _depth = screen_positions(atoms, view, frame, dot_aspect)[index]
    centre = (int(x / 2), int(y / 4))
    around = [(col, row)
              for row in range(max(0, centre[1] - 20), min(height, centre[1] + 21))
              for col in range(max(0, centre[0] - 20), min(width, centre[0] + 21))]
    around.sort(key=lambda cell: (cell[0] - centre[0]) ** 2
                + (cell[1] - centre[1]) ** 2)
    for cell in around:
        if pick_atom(atoms, view, frame, (width, height), cell,
                     dot_aspect=dot_aspect) == index:
            return cell
    raise AssertionError(f"no cell hits drawn atom {index}")


def test_notifications_reach_the_terminal_through_tmux():
    print("\nnotifications: bell and OSC, wrapped for tmux byte-exactly")
    from chemchi.core.events import Event
    from chemchi.tui import notify

    check("tmux passthrough doubles every ESC inside the envelope",
          notify.tmux_wrap("\x1b]9;hi\x07") == "\x1bPtmux;\x1b\x1b]9;hi\x07\x1b\\")
    event = Event("status", "a/b", "finished", "b: finished")
    check("all = bell, OSC 9, OSC 777",
          notify.sequences(event, "all", in_tmux=False)
          == "\a\x1b]9;b: finished\x07\x1b]777;notify;chemchi;b: finished\x07")
    check("inside tmux the OSCs are wrapped, the bell is not",
          notify.sequences(event, "all", in_tmux=True)
          == "\a" + notify.tmux_wrap("\x1b]9;b: finished\x07")
          + notify.tmux_wrap("\x1b]777;notify;chemchi;b: finished\x07"))
    check("off is silent", notify.sequences(event, "off") == "")
    check("a BEL or ESC in the text cannot end the OSC early",
          notify.sequences(Event("status", "j", "failed", "x\x07y\x1bz"), "osc", in_tmux=False)
          == "\x1b]9;xyz\x07\x1b]777;notify;chemchi;xyz\x07")


def test_the_view_document_publishes_the_geometry_energy():
    print("\nthe published view carries the shown geometry's energy and its baseline")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.tui.app import MonitorApp

    async def scan(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            chart.focus()
            await pilot.press("right")
            await pilot.pause(0.2)
            await pilot.press("right")
            await pilot.pause(0.2)
            geom = (steer.current_view() or {}).get("geometry") or {}
            check("after scrubbing, the document holds the drawn step's energy, "
                  "its dE to one decimal and `the first step`",
                  geom.get("energy_eh") == -80.0
                  and round(geom.get("dE_kj_mol"), 1) == 0.0
                  and geom.get("dE_from") == "the first step", geom)
            await pilot.press("a")
            await pilot.pause(0.2)
            geom = (steer.current_view() or {}).get("geometry") or {}
            check("after a, the words follow the plot to `the first geometry` "
                  "and the dE is its height above it",
                  geom.get("energy_eh") == -80.2
                  and round(geom.get("dE_kj_mol"), 1) == -527.7
                  and geom.get("dE_from") == "the first geometry", geom)

    async def irc(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            geom = (steer.current_view() or {}).get("geometry") or {}
            check("the IRC document names the TS as the baseline and publishes its dE",
                  geom.get("energy_eh") == -100.0
                  and geom.get("dE_kj_mol") == 0.0
                  and geom.get("dE_from") == "the TS", geom)
            chart.focus()
            await pilot.press("left")
            await pilot.pause(0.2)
            geom = (steer.current_view() or {}).get("geometry") or {}
            check("a scrubbed IRC point publishes ORCA's own dE, not a subtraction",
                  geom.get("energy_eh") == -100.000797
                  and geom.get("dE_kj_mol") == -2.092
                  and geom.get("dE_from") == "the TS", geom)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "scan"
        d.mkdir(parents=True)
        (d / "job.inp").write_text("! B97-3c Scan\n%maxcore 1000\n* xyz 0 1\n"
                                   "O 0 0 0\nH 0.9 0 0\n*\n")
        (d / "job.out").write_text(_scan([(2.0, -80.0), (1.5, -80.1), (1.0, -80.2)]))
        asyncio.run(scan(root))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "irc"
        irc_tree(root)
        asyncio.run(irc(root))


def test_the_view_document_publishes_null_for_an_unknown_energy():
    print("\nthe published view keeps the energy keys and sets them null when unknown")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.tui.app import MonitorApp

    async def drive(root, expect):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and chart._mode is not None) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await pilot.pause(0.2)
            geom = (steer.current_view() or {}).get("geometry") or {}
            expect(geom)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "opt"
        d.mkdir(parents=True)
        (d / "job.inp").write_text("! B97-3c Opt\n%maxcore 1000\n* xyz 0 1\n"
                                   "O 0 0 0\nH 0.96 0 0\nH -0.24 0.93 0\n*\n")
        (d / "job.out").write_text(
            _opt(2, [-80.0, -80.1]) + "\n" + _CYCLE.format(n=3) + "\n"
            + _coords(0.3) + "\n")
        asyncio.run(drive(root, lambda geom: check(
            "an unknown energy publishes all three keys as null",
            all(key in geom for key in ("energy_eh", "dE_kj_mol", "dE_from"))
            and geom["energy_eh"] is None and geom["dE_kj_mol"] is None
            and geom["dE_from"] is None, geom)))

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
        asyncio.run(drive(root, lambda geom: check(
            "a single point publishes its energy with no baseline",
            geom.get("energy_eh") == -76.1 and geom.get("dE_kj_mol") is None
            and geom.get("dE_from") is None, geom)))

        check("the steering schema is unchanged", steer.STEER_SCHEMA == 1,
              steer.STEER_SCHEMA)


def test_view_text_ignores_the_geometry_energy_keys():
    """On master the command never sees the keys, so this check passes there
    too: it pins that `chemchi view`'s text ignores them wherever they exist."""
    print("\n`chemchi view` prints the same text with or without the energy keys")
    import os
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            file = str((root / "water" / "job.inp").resolve())
            plain = {
                "schema": steer.STEER_SCHEMA, "pid": os.getpid(),
                "host": steer.host_name(), "root": str(root.resolve()),
                "job": {"label": "water", "file": file},
                "geometry": {"shown": "cycle 2", "following": True, "args": []},
                "selection": [], "measurement": None, "group": [],
                "updated_unix_s": _time.time(),
            }
            with_keys = {
                **plain,
                "geometry": {
                    **plain["geometry"], "energy_eh": -80.1,
                    "dE_kj_mol": -262.55, "dE_from": "the first geometry",
                },
            }
            steer.write_json(steer.view_path(), with_keys)
            code1, out1, err1 = run_chemchi(["view"])
            steer.write_json(steer.view_path(), plain)
            code2, out2, err2 = run_chemchi(["view"])
            check("the text lines are identical with and without the three keys",
                  code1 == 0 and code2 == 0 and out1 == out2,
                  f"{code1} {code2} {out1!r} {out2!r} {err1!r} {err2!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_geometry_title_names_the_view_only():
    print("\nthe geometry title names the view, not the graphics backend")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    async def drive(root):
        seen = []
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        real = app.notify
        app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while (not (app.jobs and all(j.status_known for j in app.jobs))
                   or geometry.session.job is None) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            title = geometry.border_title
            inside = title[title.index("(") + 1:title.index(")")] if "(" in title else title
            check("the pane's title names the view, and nothing says how it is drawn",
                  title.startswith("geometry (CPK")
                  and not any(name in inside for name in ("text", "kitty", "herdr")),
                  f"{title!r}")
        return seen

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root)
        seen = asyncio.run(drive(root))
    check("and no graphics note is announced at startup",
          not any("graphics" in message for message in seen), f"{seen!r}")


def test_the_pair_view_draws_markup_like_labels_as_written():
    print("\n#417: the pair view draws both job labels as written on its title "
          "and bottom border, with a bracket label as either partner")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            cli = lambda *a: run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", *a])

            async def until(cond, seconds=5):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await _wait_for_jobs(app, pilot)
            # A bracket label as the first partner and as the second: both
            # borders join the labels, so either side could eat one.
            for first, second in (("a[red]b", "c[blue]d"),
                                  ("c[blue]d", "a[red]b")):
                code, out, err = cli("focus", first, "--beside", second,
                                     "--timeout", "0")
                paired = code == 0 and await until(
                    lambda: geometry.session.pair is not None
                    and geometry.session.pair.labels == (first, second))
                title = _drawn_border(geometry.border_title)
                subtitle = _drawn_border(geometry.border_subtitle)
                joined = f"{first} | {second}"
                check(f"{first} beside {second}: the title and bottom border "
                      "draw both labels as written",
                      paired and title.plain.startswith(joined)
                      and subtitle.plain == joined
                      and not title.spans and not subtitle.spans,
                      f"{code} {out!r} {err!r} {title.plain!r} "
                      f"{subtitle.plain!r} {title.spans} {subtitle.spans}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "a[red]b")
        _water_job(root, "c[blue]d")
        asyncio.run(drive(root))


def test_a_markup_like_root_path_draws_as_written_on_the_status_line():
    print("\n#417: a root whose path holds markup draws as written on the jobs "
          "pane's resting bottom border")
    import asyncio
    import tempfile
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _wait_for_jobs(app, pilot)
            table = app.query_one("#job_table")
            drawn = _drawn_border(table.border_subtitle)
            check("the jobs pane's resting bottom border draws the root path "
                  "as written, with no style parsed from it",
                  drawn.plain == str(root.resolve()) and not drawn.spans,
                  f"{table.border_subtitle!r} {drawn.plain!r} {drawn.spans}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "root[red]"
        root.mkdir()
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_view_names_the_geometry_its_numbers_belong_to():
    print("\nview names the geometry its atom numbers belong to, in full")
    import tempfile
    import time as _time

    from chemchi.core import steer

    file = "/r/irc/job.inp"
    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            base = {
                "schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                "root": "/r", "updated_unix_s": _time.time(),
                "job": {"label": "irc", "file": file},
                "geometry": {"shown": "IRC TS", "following": True,
                             "args": ["--point", "0"]},
                "atoms_shown": 137, "mode": None,
                "selection": [133, 134, 135],
                "selection_atoms": [{"atom": 133, "element": "O"},
                                    {"atom": 134, "element": "O"},
                                    {"atom": 135, "element": "H"}],
                "measurement": {"kind": "angle", "value": 98.1764, "unit": "degree"},
                "as_measure": f"chemchi measure {file} 133 134 135 --point 0",
                "as_xyz": f"chemchi geom {file} --point 0",
                "focus": None,
            }

            def view():
                code, out, err = run_chemchi(["view"])
                return code, out.strip().split("\n"), err

            steer.write_json(steer.view_path(), base)
            code, lines, err = view()
            check("view names the geometry and says the pane follows the job",
                  code == 0 and "geometry   IRC TS (following the job)" in lines,
                  f"{code} {lines} {err!r}")

            check("view carries the atom count of the geometry it names",
                  "atoms      137 in this geometry" in lines, f"{lines}")

            picked = "selection  angle 133-134-135: 98.2°"
            check("view prints the picked atoms' elements right under the measurement",
                  picked in lines and lines[lines.index(picked) + 1] == "elements   O-O-H",
                  f"{lines}")

            check("view hands over both ready commands and the region line, "
                  "measure above XYZ",
                  lines[-3] == f"as measure chemchi measure {file} 133 134 135 --point 0"
                  and lines[-2] == "as region: none"
                  and lines[-1] == f"as XYZ     chemchi geom {file} --point 0",
                  f"{lines}")

            base["geometry"] = {**base["geometry"], "following": False}
            steer.write_json(steer.view_path(), base)
            code, lines, err = view()
            check("a scrubbed pane says scrubbed, not following",
                  code == 0 and "geometry   IRC TS (scrubbed)" in lines,
                  f"{code} {lines} {err!r}")

            older = {k: v for k, v in base.items()
                     if k not in ("atoms_shown", "selection_atoms", "as_measure")}
            steer.write_json(steer.view_path(), older)
            code, lines, err = view()
            check("an older TUI's document prints exactly as before",
                  code == 0
                  and not any(line.startswith(("atoms ", "elements ", "as measure"))
                              for line in lines)
                  and lines[-1] == f"as XYZ     chemchi geom {file} --point 0",
                  f"{code} {lines} {err!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_view_hands_over_an_edit():
    print("\nview hands over an edit command and names a pick that is not editable")
    import tempfile
    import time as _time

    from chemchi.core import steer

    file = "/r/w/job.inp"
    note = ("the angle 0-1-2 is not a bond angle: 1 is not bonded to 2 (1.52 Å); "
            "the bond angle of these atoms is 1-0-2, now 104.5°")
    action = "set angle 1-0-2 to 110.0° (was 104.5°)"
    as_edit = f"chemchi edit {file} --set-angle 1 0 2 VALUE --draft DIR"
    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            base = {
                "schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                "root": "/r", "updated_unix_s": _time.time(),
                "job": {"label": "w", "file": file},
                "geometry": {"shown": "cycle 2", "following": True, "args": []},
                "atoms_shown": 3, "mode": None,
                "selection": [1, 0, 2],
                "selection_atoms": [{"atom": 1, "element": "H"},
                                    {"atom": 0, "element": "O"},
                                    {"atom": 2, "element": "H"}],
                "measurement": {"kind": "angle", "value": 104.4703, "unit": "degree"},
                "as_measure": f"chemchi measure {file} 1 0 2",
                "as_xyz": f"chemchi geom {file}",
                "selection_note": note,
                "draft": {"action": action},
                "as_edit": as_edit,
                "focus": None,
            }

            def view():
                code, out, err = run_chemchi(["view"])
                return code, out.strip().split("\n"), err

            steer.write_json(steer.view_path(), base)
            code, lines, err = view()
            check("view prints the note, the unwritten draft and the edit command "
                  "above the ready measure command",
                  code == 0 and lines[-6:] == [
                      f"note       {note}",
                      f"draft      {action}, in the TUI, not written",
                      f"as edit    {as_edit}",
                      f"as measure chemchi measure {file} 1 0 2",
                      "as region: none",
                      f"as XYZ     chemchi geom {file}",
                  ],
                  f"{code} {lines} {err!r}")

            older = {k: v for k, v in base.items()
                     if k not in ("selection_note", "draft", "as_edit")}
            steer.write_json(steer.view_path(), older)
            code, lines, err = view()
            check("a document without the three keys prints none of the three rows",
                  code == 0
                  and not any(line.startswith(("note", "draft", "as edit"))
                              for line in lines),
                  f"{code} {lines} {err!r}")

            steer.write_json(steer.view_path(), base)
            code, doc, err = run_json(["view"])
            check("view --json carries the note, the draft and the edit command",
                  code == 0 and doc["selection_note"] == note
                  and doc["draft"] == {"action": action} and doc["as_edit"] == as_edit,
                  f"{code} {doc} {err!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_view_prints_an_older_documents_draft_as_before():
    """A document from before #124 has `draft: {action}` and no `actions`;
    this passes on master too, pinning what the ticket leaves unchanged."""
    print("\nview prints an older document's one draft action exactly as before")
    import tempfile
    import time as _time

    from chemchi.core import steer

    action = "set angle 1-0-2 to 110.0° (was 104.5°)"
    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            base = {
                "schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                "root": "/r", "updated_unix_s": _time.time(),
                "job": {"label": "w", "file": "/r/w/job.inp"},
                "geometry": {"shown": "latest", "following": True, "args": []},
                "selection": [], "group": [],
                "draft": {"action": action}, "focus": None,
            }
            steer.write_json(steer.view_path(), base)
            code, out, err = run_chemchi(["view"])
            check("the older draft prints today's one-action line",
                  code == 0
                  and f"draft      {action}, in the TUI, not written"
                  in out.strip().split("\n"),
                  f"{code} {out!r} {err!r}")
            code, doc, err = run_json(["view"])
            check("view --json passes the older draft through unchanged",
                  code == 0 and doc["draft"] == {"action": action},
                  f"{code} {doc} {err!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_view_shows_a_pending_qm_change():  # noqa: PLR0915
    print("\nview shows the pending QM change and the derive command that writes it")
    import asyncio
    import shlex
    import tempfile
    import time as _time
    from pathlib import Path


    from chemchi.core import steer
    from chemchi.tui.app import MonitorApp

    file = "/r/w/job.inp"
    atoms_text = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in SELECT_ATOMS)

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while (not (app.jobs and all(j.status_known for j in app.jobs))
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            qmx_job = next(j for j in app.jobs if j.label == "qmx")
            app._select_label(qmx_job.label)
            deadline = _time.monotonic() + 3
            while pane.session.job is not qmx_job and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            pane.set_group(frozenset({7, 8, 9}))
            pane.focus()
            await pilot.press("G")
            await pilot.pause(0.2)
            doc = steer.read_json(steer.view_path()) or {}
            check("the TUI publishes the pending QM change and the derive command",
                  doc.get("qm_change") == {"before": [0, 1, 2, 3],
                                           "after": [0, 1, 2, 3, 7, 8, 9]}
                  and doc.get("as_derive")
                  == shlex.join(["chemchi", "derive",
                                 str((root / "qmx" / "job.inp").resolve()),
                                 "--qm-atoms", "0:3,7:9", "--draft", "DIR"]),
                  f"{doc}")
            await pilot.press("escape")
            await pilot.pause(0.2)
            doc = steer.read_json(steer.view_path()) or {}
            check("escape drops the pending change from the published view",
                  doc.get("qm_change") is None and doc.get("as_derive") is None,
                  f"{doc}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            base = {
                "schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                "root": "/r", "updated_unix_s": _time.time(),
                "job": {"label": "w", "file": file},
                "geometry": {"shown": "cycle 2", "following": True, "args": []},
                "atoms_shown": 10, "mode": None,
                "selection": [], "selection_atoms": [], "measurement": None,
                "as_xyz": f"chemchi geom {file}",
                "qm_change": {"before": [0, 1, 2, 3],
                              "after": [0, 1, 2, 3, 7, 8, 9]},
                "as_derive": f"chemchi derive {file} --qm-atoms 0:3,7:9 --draft DIR",
                "focus": None,
            }

            def view():
                code, out, err = run_chemchi(["view"])
                return code, out.strip().split("\n"), err

            steer.write_json(steer.view_path(), base)
            code, lines, err = view()
            check("view prints the pending QM region and the derive command "
                  "that writes it, above as XYZ",
                  code == 0 and lines[-4:] == [
                      "QM region  4 -> 7 atoms {0:3 7:9}, in the TUI, not written",
                      f"as derive  chemchi derive {file} --qm-atoms 0:3,7:9 --draft DIR",
                      "as region: none",
                      f"as XYZ     chemchi geom {file}",
                  ],
                  f"{code} {lines} {err!r}")

            older = {k: v for k, v in base.items()
                     if k not in ("qm_change", "as_derive")}
            steer.write_json(steer.view_path(), older)
            code, lines, err = view()
            check("a document without the two keys prints neither row",
                  code == 0
                  and not any(line.startswith(("QM region", "as derive"))
                              for line in lines),
                  f"{code} {lines} {err!r}")

            root = Path(tmp) / "tree"
            root.mkdir()
            qmx = root / "qmx"
            qmx.mkdir(parents=True)
            (qmx / "job.inp").write_text(
                "! QM/XTB B97-3c\n%qmmm\n  QMAtoms {0:3} end\n  Charge_Total 0\n"
                "  Mult_Total 1\nend\n* xyz 0 1\n" + atoms_text + "*\n")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_focus_waits_for_the_tui_to_take_it():  # noqa: PLR0915
    print("\nfocus sends a checked request and waits for the TUI to take it")
    import tempfile
    import threading
    import time as _time
    from pathlib import Path

    from chemchi.core import steer

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as other:
        root = Path(tmp) / "tree"
        root.mkdir()
        _water_job(root, "water")
        cli = lambda *a: run_chemchi(["--root", str(root), "--liveness", "mtime", "--no-cache", *a])
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            code, out, err = cli("focus", "water")
            check("with no TUI running focus refuses and says so",
                  code == 2 and "no chemchi TUI is running" in err, f"{code} {out!r} {err!r}")

            fake = {"schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                    "root": str(root.resolve()), "updated_unix_s": _time.time(),
                    "job": None, "geometry": None, "mode": None, "selection": [],
                    "measurement": None, "as_xyz": None, "focus": None}
            taken = []

            def ack(ok, message):
                # A fake TUI: take the request when it appears and publish the
                # answer through the view file, as MonitorApp will.
                def run():
                    deadline = _time.monotonic() + 3
                    while (not steer.focus_path(os.getpid()).exists()
                           and _time.monotonic() < deadline):
                        _time.sleep(0.02)
                    req = steer.take_focus(os.getpid())
                    taken.append(req)
                    fake["focus"] = {"id": req["id"], "ok": ok, "message": message}
                    fake["updated_unix_s"] = _time.time()
                    steer.write_json(steer.view_path(), fake)
                threading.Thread(target=run).start()

            steer.write_json(steer.view_path(), fake)
            ack(True, "showing water (test)")
            code, out, err = cli("focus", "water", "--atoms", "1,0", "--timeout", "3")
            req = taken[0] if taken else None
            check("the TUI takes the checked request and focus reports what it showed",
                  code == 0
                  and f"showing water (test) in the TUI (pid {os.getpid()})" in out
                  and req is not None
                  and req.get("file") == str((root / "water" / "job.inp").resolve())
                  and req.get("atoms") == [1, 0]
                  and req.get("point") is None and req.get("mode") is None,
                  f"{code} {out!r} {err!r} {req!r}")

            ack(False, "nope")
            code, out, err = cli("focus", "water", "--timeout", "3")
            check("a TUI that could not show it exits 2 with its message",
                  code == 2 and "could not show it: nope" in err, f"{code} {out!r} {err!r}")

            code, out, err = cli("focus", "water", "--timeout", "0.3")
            check("a TUI that does not take it times out, exit 4, and it stays queued",
                  code == 4 and "has not taken the request within 0.3 s" in err
                  and steer.focus_path(os.getpid()).exists(),
                  f"{code} {out!r} {err!r}")

            code, out, err = cli("focus", "water", "--timeout", "0")
            check("--timeout 0 queues the request and returns",
                  code == 0 and "queued for the TUI" in out, f"{code} {out!r} {err!r}")

            code, out, err = cli("focus", "water", "--atoms", "0,9")
            bad_atoms = code == 2 and "atom 9 is out of range: the geometry has 3 atoms (0-2)" in err
            code, out, err = cli("focus", "--atoms", "0,1", "water")
            bad_atoms = (bad_atoms and code == 2
                         and "put JOB before --atoms" in err)
            code, out, err = cli("focus", "water", "--atoms", "0", "9")
            bad_atoms = (bad_atoms and code == 2
                         and "atom 9 is out of range: the geometry has 3 atoms (0-2)" in err)
            code, out, err = cli("focus", "water", "--mode", "3")
            no_freq = code == 2 and "this job has no frequency block" in err
            code, out, err = cli("focus", "water", "--step", "1", "--cycle", "1")
            two_axes = code == 2 and "focus takes one of --point, --step or --cycle" in err
            code, out, err = cli("focus", "water", "--point", "0")
            no_path = (code == 2
                       and "--point needs an IRC, an NEB or a finished CREST ensemble" in err)
            check("the geometry, the atoms and the mode are checked before anything is sent",
                  bad_atoms and no_freq and two_axes and no_path,
                  f"{bad_atoms} {no_freq} {two_axes} {no_path}")

            fake["root"] = str(Path(other).resolve())
            fake["updated_unix_s"] = _time.time()
            steer.write_json(steer.view_path(), fake)
            code, out, err = cli("focus", "water", "--timeout", "0")
            check("a job outside what the TUI watches is refused, not queued",
                  code == 2 and "outside it" in err, f"{code} {out!r} {err!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_takes_the_agents_focus():  # noqa: PLR0915
    print("\nthe TUI takes the agent's chemchi focus, and b goes back")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            cli = lambda *a: run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", *a])
            title = lambda: geometry.border_title

            async def until(cond, seconds):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.1)
                return cond()

            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "irc") and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            code, out, err = cli("focus", "modes_all", "--atoms", "1,0,2",
                                 "--mode", "5", "--timeout", "0")
            check("focus shows the job, its atoms and its mode, and the title measures them",
                  code == 0 and await until(
                      lambda: app.selected_label == "modes_all"
                      and geometry.session.picks == (1, 0, 2)
                      and geometry.mode_index == 5
                      and "mode 5 50.0 cm-1 (real 1/5)" in title()
                      and "angle 1-0-2: 104.5°" in title(), 3),
                  f"{code} {app.selected_label} {geometry.session.picks} "
                  f"{geometry.mode_index} {title()!r} {out!r} {err!r}")

            focus = (steer.read_json(steer.view_path()) or {}).get("focus")
            check("the TUI records the focus it took for the agent to read back",
                  isinstance(focus, dict) and focus.get("ok") is True
                  and focus.get("message") == "showing modes_all",
                  f"{focus}")

            code, out, err = cli("focus", "irc", "--point", "1", "--timeout", "0")
            check("focus on a path point scrubs the chart and the pane follows it",
                  code == 0 and await until(
                      lambda: app.selected_label == "irc"
                      and title().endswith("· IRC forward 0 · -100.001594 Eh · "
                                           "-4.2 kJ/mol from the TS")
                      and (steer.read_json(steer.view_path()) or {}).get(
                          "geometry", {}).get("args") == ["--point", "1"], 3),
                  f"{code} {app.selected_label} {title()!r} {out!r} {err!r}")

            await pilot.press("b")
            await pilot.pause(0.4)
            check("b returns to the job, atoms and mode the agent interrupted",
                  app.selected_label == "modes_all" and geometry.session.picks == (1, 0, 2)
                  and geometry.mode_index == 5,
                  f"{app.selected_label} {geometry.session.picks} {geometry.mode_index} "
                  f"{title()!r}")

            await pilot.press("b")
            await pilot.pause(0.2)
            check("b with nothing left to go back to changes nothing",
                  app.selected_label == "modes_all",
                  f"{app.selected_label} {title()!r}")

            (root / "draft").mkdir()
            (root / "draft" / "job.inp").write_text(
                "! B97-3c Opt\n* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\n"
                "H -0.24 0.93 0.0\n*\n")
            code, out, err = cli("focus", "draft", "--atoms", "0,1", "--timeout", "0")
            check("focus finds a draft input written after the TUI started",
                  code == 0 and await until(
                      lambda: app.selected_label == "draft"
                      and "input geometry" in title()
                      and "distance 0-1: 0.960 Å" in title(), 8),
                  f"{code} {app.selected_label} {title()!r} "
                  f"{[j.label for j in app.jobs]} {out!r} {err!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            irc_tree(root / "irc")
            job_dir = root / "modes_all"
            job_dir.mkdir()
            (job_dir / "job.inp").write_text(_OPT_FREQ)
            (job_dir / "job.out").write_text(
                _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
                + _freqs(MODE_FREQS) + _normal_modes(MODE_VECTORS) + DONE + "\n")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_view_document_lists_every_pending_edit():  # noqa: PLR0915
    print("\nthe view document lists every pending edit oldest first, view prints "
          "them all, and the skill says what stays on the job's geometry (#124)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.core.geometry import measure
    from chemchi.core.report import geometry_shown
    from chemchi.tui.app import MonitorApp

    actions = (
        "set angle 1-0-2 to 120.0° (was 104.5°)",
        "set distance 0-1 to 1.100 Å (was 0.960 Å)",
        "set distance 0-2 to 1.500 Å (was 0.960 Å)",
    )
    published = {}

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and pane.session.job is not None
                       and pane.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            async def pick(numbers):
                pane.focus()
                await pilot.press("s")
                for _ in range(5):
                    await pilot.press("backspace")
                await pilot.press(*numbers)
                await pilot.press("enter")
                await pilot.pause(0.2)

            async def type_value(text):
                await pilot.press("e")
                for _ in range(5):
                    await pilot.press("backspace")
                await pilot.press(*text)
                await pilot.press("enter")
                await pilot.pause(0.2)

            await pick("1 0 2")
            await type_value("120")
            await pick("0 1")
            await type_value("1.1")
            await pick("0 2")
            await type_value("1.5")
            await pilot.pause(0.2)

            doc = steer.read_json(steer.view_path()) or {}
            draft = doc.get("draft") or {}
            check("three edits publish every action oldest first, the newest as "
                  "action, and no count",
                  draft.get("actions") == list(actions)
                  and len(draft.get("actions") or []) == 3
                  and draft.get("action") == actions[-1]
                  and "count" not in draft,
                  f"{draft}")
            job_atoms = geometry_shown(pane.session.job, pane.session.point)[0]
            picked = tuple(doc.get("selection") or ())
            measurement = doc.get("measurement") or {}
            check("the document's measurement is on the job's own geometry, not "
                  "the composite",
                  len(picked) == 2
                  and abs(measure(job_atoms, picked)[1]
                          - measurement.get("value", -1)) < 1e-3
                  and abs(measure(pane.session.atoms, picked)[1] - 1.5) < 1e-9,
                  f"{picked} {measurement} {measure(job_atoms, picked)} "
                  f"{measure(pane.session.atoms, picked)}")
            published["doc"] = doc

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "water")
            asyncio.run(drive(root))

            doc = published["doc"]
            steer.write_json(steer.view_path(), doc)
            code, out, err = run_chemchi(["view"])
            lines = out.strip().split("\n")
            check("view prints the three edits oldest first, with the draft note's "
                  "` · ` separator",
                  code == 0
                  and f"draft      {len(actions)} edits: " + " · ".join(actions)
                      + ", in the TUI, not written" in lines,
                  f"{code} {lines} {err!r}")

            one = {**doc, "draft": {"action": actions[0], "actions": [actions[0]]}}
            steer.write_json(steer.view_path(), one)
            code, out, err = run_chemchi(["view"])
            check("one edit prints exactly as it did before",
                  code == 0
                  and f"draft      {actions[0]}, in the TUI, not written"
                  in out.strip().split("\n"),
                  f"{code} {out!r} {err!r}")

            body = skill_body()
            check("the skill says view's draft names every pending edit",
                  "`draft` line naming every pending edit, oldest first" in body,
                  "the draft sentence is missing")
            check("the skill says measure, edit and the note are on the job's own "
                  "geometry while a draft is pending",
                  "`as measure`, `as edit` and the selection `note` are on the "
                  "job's own geometry" in body,
                  "the job-geometry sentence is missing")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_focus_and_view_carry_a_group():
    print("\nthe group travels both ways: view prints it, focus --group queues it")
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "jobs"
        root.mkdir()
        _select_jobs(root)
        os.environ["XDG_STATE_HOME"] = str(Path(tmp) / "state")
        file = str((root / "sel" / "job.inp").resolve())
        cli = lambda *a: run_chemchi(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", *a])
        try:
            base = {
                "schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                "root": str(root.resolve()), "updated_unix_s": _time.time(),
                "job": {"label": "sel", "file": file},
                "geometry": {"shown": "input geometry", "following": True, "args": []},
                "atoms_shown": 10, "mode": None,
                "selection": [0],
                "selection_atoms": [{"atom": 0, "element": "C"}],
                "measurement": None,
                "group": [0, 1, 2, 5],
                "as_select": "chemchi select /r/w/job.inp --atoms 0:2,5",
                "as_measure": f"chemchi measure {file} 0",
                "as_xyz": f"chemchi geom {file}",
                "focus": None,
            }

            def view():
                code, out, err = run_chemchi(["view"])
                return code, out.strip().split("\n"), err

            steer.write_json(steer.view_path(), base)
            code, lines, err = view()
            check("view prints the group after the elements row and the select command "
                  "directly before the measure command",
                  code == 0
                  and lines[lines.index("elements   C") + 1] == "group      4 atoms {0:2 5}"
                  and lines[lines.index("as select  chemchi select /r/w/job.inp --atoms 0:2,5")
                             + 1] == f"as measure chemchi measure {file} 0",
                  f"{code} {lines} {err!r}")

            older = {k: v for k, v in base.items() if k not in ("group", "as_select")}
            steer.write_json(steer.view_path(), older)
            code, lines, err = view()
            check("a document without the two keys prints neither row",
                  code == 0
                  and not any(line.startswith(("group ", "as select")) for line in lines)
                  and lines[-1] == f"as XYZ     chemchi geom {file}",
                  f"{code} {lines} {err!r}")

            code, out, err = cli("focus", "sel", "--group", "0:2", "--timeout", "0")
            request = steer.read_json(steer.focus_path(os.getpid()))
            check("focus --group queues the parsed, sorted group",
                  code == 0 and request is not None and request.get("group") == [0, 1, 2],
                  f"{code} {out!r} {err!r} {request}")

            code, out, err = cli("focus", "sel", "--group", "0:12", "--timeout", "0")
            check("a group atom outside the geometry is refused with the range",
                  code == 2 and "atom 10 is out of range: the geometry has 10 atoms (0-9)" in err,
                  f"{code} {out!r} {err!r}")

            code, out, err = cli("focus", "sel", "--timeout", "0")
            request = steer.read_json(steer.focus_path(os.getpid()))
            check("focus without --group queues a null group",
                  code == 0 and request is not None and request.get("group") is None,
                  f"{code} {out!r} {err!r} {request}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_view_offers_the_selection_as_a_region():
    print("\nview: a reaction folder's partner selection becomes --atoms tokens")
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "jobs"
        root.mkdir()
        partners = root / "reaction" / "partners"
        _water_job(partners, "A")
        _water_job(partners, "B")
        _water_job(root, "water")
        os.environ["XDG_STATE_HOME"] = str(Path(tmp) / "state")
        file_a = str((partners / "A" / "job.inp").resolve())
        file_b = str((partners / "B" / "job.inp").resolve())
        base = {
            "schema": 1, "pid": os.getpid(), "host": steer.host_name(),
            "root": str(root.resolve()), "updated_unix_s": _time.time(),
            "job": {"label": "A", "file": file_a},
            "geometry": {"shown": "input geometry", "following": True, "args": []},
            "atoms_shown": 3, "mode": None,
            "selection": [0, 2],
            "selection_atoms": [{"atom": 0, "element": "O"},
                                {"atom": 2, "element": "H"}],
            "measurement": None, "focus": None,
        }

        def view():
            code, out, err = run_chemchi(["view"])
            return code, out.strip().split("\n"), err

        try:
            steer.write_json(steer.view_path(), base)
            code, lines, err = view()
            check("a partner selection prints the atoms with their letter",
                  code == 0 and "as region: --atoms a0 a2" in lines,
                  f"{code} {lines} {err!r}")
            code, document, err = run_json(["view"])
            check("the JSON carries the same tokens",
                  code == 0 and (document or {}).get("as_region")
                  == "--atoms a0 a2", f"{code} {document} {err!r}")

            outside = {**base,
                       "job": {"label": "water",
                               "file": str((root / "water" / "job.inp").resolve())}}
            steer.write_json(steer.view_path(), outside)
            code, lines, err = view()
            check("outside a reaction folder the line says none",
                  code == 0 and "as region: none" in lines,
                  f"{code} {lines} {err!r}")
            code, document, err = run_json(["view"])
            check("and the JSON key is null",
                  code == 0 and (document or {}).get("as_region") is None,
                  f"{code} {document} {err!r}")

            pair = {**base,
                    "beside": {"label": "B", "file": file_b, "atoms_shown": 3},
                    "picks": [{"job": "A", "atom": 0, "element": "O"},
                              {"job": "B", "atom": 1, "element": "H"}]}
            steer.write_json(steer.view_path(), pair)
            code, lines, err = view()
            check("the pair view maps each pick to its partner letter",
                  code == 0 and "as region: --atoms a0 b1" in lines,
                  f"{code} {lines} {err!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_view_hands_over_a_build():  # noqa: PLR0915
    print("\nview hands over the build command for the atoms the person picked")
    import asyncio
    import shlex
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.tui.app import MonitorApp

    async def drive(root, file):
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

            doc = lambda: steer.read_json(steer.view_path())

            geometry.focus()
            await pilot.press("s")
            await pilot.press(*"0 1")
            await pilot.press("enter")
            await pilot.pause(0.2)
            two = doc() or {}

            await pilot.press("s")
            for _ in range(3):
                await pilot.press("backspace")
            await pilot.press("0")
            await pilot.press("enter")
            await pilot.pause(0.2)
            one = doc() or {}

            await pilot.press("s")
            await pilot.press("backspace")
            await pilot.press(*"0 1")
            await pilot.press("enter")
            await pilot.pause(0.2)
            chart = app.query_one("#chart")
            chart.focus()
            await pilot.press("left")
            await pilot.pause(0.2)
            scrubbed = doc() or {}

            check("the TUI publishes the build command for two picks and for one, "
                  "with the geometry's own arguments",
                  two.get("as_build") == shlex.join(
                      ["chemchi", "build", file, "--at", "0", "1",
                       "--fragment", "FRAGMENT", "--draft", "DIR"])
                  and one.get("as_build") == shlex.join(
                      ["chemchi", "build", file, "--at", "0",
                       "--fragment", "FRAGMENT", "--draft", "DIR"])
                  and scrubbed.get("as_build") == shlex.join(
                      ["chemchi", "build", file, "--at", "0", "1",
                       "--fragment", "FRAGMENT", "--cycle", "1", "--draft", "DIR"])
                  and scrubbed.get("as_edit") == shlex.join(
                      ["chemchi", "edit", file, "--set-distance", "0", "1",
                       "VALUE", "--cycle", "1", "--draft", "DIR"]),
                  f"{two} {one} {scrubbed}")

    view_file = "/r/w/job.inp"
    as_edit = f"chemchi edit {view_file} --set-distance 0 1 VALUE --cycle 1 --draft DIR"
    as_build = (f"chemchi build {view_file} --at 0 1 --fragment FRAGMENT "
                "--cycle 1 --draft DIR")
    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "water")
            water_file = str((root / "water" / "job.inp").resolve())
            asyncio.run(drive(root, water_file))

            base = {
                "schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                "root": "/r", "updated_unix_s": _time.time(),
                "job": {"label": "w", "file": view_file},
                "geometry": {"shown": "cycle 1", "following": False,
                             "args": ["--cycle", "1"]},
                "atoms_shown": 3, "mode": None,
                "selection": [0, 1],
                "selection_atoms": [{"atom": 0, "element": "O"},
                                    {"atom": 1, "element": "H"}],
                "as_edit": as_edit,
                "as_build": as_build,
                "as_xyz": f"chemchi geom {view_file} --cycle 1",
                "focus": None,
            }

            def view():
                code, out, err = run_chemchi(["view"])
                return code, out.strip().split("\n"), err

            steer.write_json(steer.view_path(), base)
            code, lines, err = view()
            edit_row = f"as edit    {as_edit}"
            build_row = f"as build   {as_build}"
            check("view prints the build command right after the edit command",
                  code == 0 and build_row in lines
                  and lines[lines.index(edit_row) + 1] == build_row,
                  f"{code} {lines} {err!r}")

            older = {k: v for k, v in base.items() if k != "as_build"}
            steer.write_json(steer.view_path(), older)
            code, lines, err = view()
            check("a document without as_build prints no as build row",
                  code == 0
                  and not any(line.startswith("as build") for line in lines),
                  f"{code} {lines} {err!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_status_line_carries_each_notice_and_no_toast():  # noqa: PLR0915
    print("\nthe status line: a refusal, a replacement, a style, and a clear")
    import asyncio

    import chemchi.tui.app as tui_app
    from chemchi.tui.app import MonitorApp

    async def drive(root):  # noqa: PLR0915
        app = MonitorApp(root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _wait_for_jobs(app, pilot)
            await _select(app, pilot, "opt_maxiter")
            await _wait_parsed(app, pilot, "opt_maxiter")
            table = app.query_one("#job_table")
            geometry = app.query_one("#geometry")
            check("the line rests on the root and no notification is registered",
                  table.border_subtitle == str(root.resolve())
                  and not app._notifications,
                  f"{table.border_subtitle!r} {app._notifications}")

            geometry.focus()
            await pilot.press("i")
            await pilot.pause(0.2)
            check("a refusal goes to the jobs pane's status line",
                  "this job computes no frequencies (no Freq or NumFreq step)"
                  in (table.border_subtitle or ""), f"{table.border_subtitle!r}")
            check("and no toast is registered",
                  not app._notifications, f"{app._notifications}")

            app.notify("the first notice")
            await pilot.pause(0.1)
            first = table.border_subtitle
            app.notify("the second notice", severity="error")
            await pilot.pause(0.1)
            second = table.border_subtitle
            check("a second notice replaces the first",
                  "the second notice" in (second or "")
                  and "the first notice" not in (second or ""),
                  f"{first!r} -> {second!r}")
            check("severity has a style: the error is red, the information is not",
                  "red" in (second or "") and "red" not in (first or ""),
                  f"{first!r} {second!r}")

            app.notify("the same notice")
            await pilot.pause(0.1)
            same_plain = table.border_subtitle
            app.notify("the same notice", severity="error")
            await pilot.pause(0.1)
            same_error = table.border_subtitle
            app.notify("the same notice")
            await pilot.pause(0.1)
            same_again = table.border_subtitle
            check("the same text at another severity restyles the line, and "
                  "back again",
                  "red" not in (same_plain or "") and "red" in (same_error or "")
                  and "red" not in (same_again or ""),
                  f"{same_plain!r} -> {same_error!r} -> {same_again!r}")

            table.focus()
            await pilot.press("down")
            await pilot.pause(0.2)
            check("the next key that raises no notice returns the resting content",
                  table.border_subtitle == str(root.resolve()),
                  f"{table.border_subtitle!r}")

            # With no key, the line clears after STATUS_MESSAGE_S.
            saved = tui_app.STATUS_MESSAGE_S
            tui_app.STATUS_MESSAGE_S = 0.15
            try:
                app.notify("a passing notice")
                await pilot.pause(0.05)
                check("the notice is up first",
                      "a passing notice" in (table.border_subtitle or ""),
                      f"{table.border_subtitle!r}")
                await pilot.pause(0.4)
                check("and clears after STATUS_MESSAGE_S with no key",
                      table.border_subtitle == str(root.resolve()),
                      f"{table.border_subtitle!r}")

                # The getter's markup is never parsed back (#417): a notice
                # holding `[/` is not valid markup, and parsing it would
                # raise on the next paint.
                app.notify("cannot read a[/b.inp: nope", severity="error")
                await pilot.pause(0.05)
                check("a notice holding [/ is shown as written, not parsed",
                      "a[/b.inp" in (table.border_subtitle or ""),
                      f"{table.border_subtitle!r}")
                await pilot.pause(0.4)
                check("and clears on its timer without re-parsing its text",
                      table.border_subtitle == str(root.resolve())
                      and app._status_message is None,
                      f"{table.border_subtitle!r} {app._status_message!r}")
            finally:
                tui_app.STATUS_MESSAGE_S = saved

    with _Tree() as t:
        asyncio.run(drive(t.root))


def test_a_maximized_pane_carries_the_status_line():
    print("\nthe status line with the geometry maximized")
    import asyncio

    import chemchi.tui.app as tui_app
    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _wait_for_jobs(app, pilot)
            await _select(app, pilot, "opt_maxiter")
            await _wait_parsed(app, pilot, "opt_maxiter")
            geometry = app.query_one("#geometry")
            await pilot.press("m")
            await pilot.pause(0.2)
            await pilot.press("i")
            await pilot.pause(0.2)
            check("a refusal is never silent: it shows on the geometry pane's border",
                  "this job computes no frequencies (no Freq or NumFreq step)"
                  in (geometry.border_subtitle or ""),
                  f"{geometry.border_subtitle!r}")

            saved = tui_app.STATUS_MESSAGE_S
            tui_app.STATUS_MESSAGE_S = 0.15
            try:
                app.notify("another notice")
                await pilot.pause(0.05)
                check("the geometry pane carries the notice while maximized",
                      "another notice" in (geometry.border_subtitle or ""),
                      f"{geometry.border_subtitle!r}")
                await pilot.pause(0.4)
                check("and the border's own text comes back when it clears",
                      geometry.border_subtitle == "opt_maxiter",
                      f"{geometry.border_subtitle!r}")
            finally:
                tui_app.STATUS_MESSAGE_S = saved

    with _Tree() as t:
        asyncio.run(drive(t.root))


def test_notifications_are_off_by_default():
    print("\nthe TUI notifies only when asked: --notify defaults to off")
    import argparse
    import inspect
    from pathlib import Path

    from chemchi.cli.commands import tui
    from chemchi.tui.app import MonitorApp

    parser = argparse.ArgumentParser()
    tui.add_arguments(parser)
    check("--notify defaults to off and keeps its choices",
          parser.parse_args([]).notify == "off"
          and parser.parse_args(["--notify", "bell"]).notify == "bell",
          f"{parser.parse_args([]).notify}")
    check("MonitorApp's notify_mode defaults to off",
          inspect.signature(MonitorApp.__init__).parameters["notify_mode"].default
          == "off")

    manual = (Path(__file__).resolve().parents[1] / "docs" / "tui.md").read_text(
        encoding="utf-8")
    paragraph = manual.split("- **Notifications**:", 1)[-1].split("\n- ", 1)[0]
    check("the TUI page's Notifications paragraph says off by default, no toasts",
          "default `off`" in paragraph and "no toasts" in paragraph,
          paragraph[:300])


def test_a_waiting_focus_wins_over_the_opening():
    print("\nthe start: an agent focus waiting at startup or taken during the "
          "first pass wins and retires the rule (#212, #217)")
    import asyncio
    import time as _time

    from chemchi.core import steer
    from chemchi.tui.app import MonitorApp

    async def drive(t, during_pass):
        request = {
            "schema": steer.STEER_SCHEMA, "id": "opening-focus",
            "file": str((t.dirs["opt_done"] / "job.inp").resolve()),
            "point": None, "step": None, "cycle": None, "mode": None,
            "atoms": [], "group": None, "requested_unix_s": _time.time(),
        }
        steer.focus_path(os.getpid()).unlink(missing_ok=True)
        if not during_pass:
            steer.write_json(steer.focus_path(os.getpid()), request)
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            if during_pass:
                with _held_first_pass() as (reached, release):
                    check("the held first pass reaches the rows", await _until(
                        lambda: bool(app.jobs) and reached.is_set(), 10, pilot), "")
                    steer.write_json(steer.focus_path(os.getpid()), request)
                    taken = await _until(
                        lambda: not steer.focus_path(os.getpid()).exists(), 5, pilot)
                    check("the request is claimed during the pass", taken, "")
                    release.set()
            seen = await _until(
                lambda: app.selected_label == "opt_done"
                and all(job.status_known for job in app.jobs), 10, pilot)
            await pilot.pause(0.2)
            check("the focus's Job is shown, and the cursor is on it",
                  seen and _cursor_row_key(app) == "opt_done",
                  f"{app.selected_label!r} {_cursor_row_key(app)!r}")
            steer.focus_path(os.getpid()).unlink(missing_ok=True)

    with _Tree() as t:
        _follows_pass_tree(t)
        asyncio.run(drive(t, False))
    with _Tree() as t:
        _follows_pass_tree(t)
        asyncio.run(drive(t, True))


def test_focus_beside_shows_the_pair_in_one_view():  # noqa: PLR0915
    print("\n#243: focus A --beside B shows both partners, each atom in its own "
          "numbering, and the view document says so")
    import asyncio
    import math
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            cli = lambda *a: run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", *a])

            async def until(cond, seconds):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.1)
                return cond()

            deadline = _time.monotonic() + 5
            while not (app.jobs and all(job.status_known for job in app.jobs)) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            code, out, err = cli("focus", "water", "--beside", "partner_b",
                                 "--atoms", "0,1", "--beside-atoms", "2",
                                 "--timeout", "0")
            check("focus takes the pair and the pane draws both jobs",
                  code == 0 and await until(
                      lambda: geometry.session.pair is not None
                      and geometry.session.pair.labels == ("water", "partner_b")
                      and len(geometry.session.pair.atoms) == 6, 5),
                  f"{code} {out!r} {err!r} {geometry.session.pair}")

            pair = geometry.session.pair
            check("the second job is the never-run new draft",
                  pair is not None
                  and (root / "partner_b" / "job.out").exists() is False
                  and pair.files[1] == str((root / "partner_b" / "job.inp").resolve()),
                  f"{None if pair is None else pair.files}")
            first_count = pair.first_count if pair is not None else 0
            nearest = min(math.dist(a[1:], b[1:])
                          for a in pair.atoms[:first_count]
                          for b in pair.atoms[first_count:])
            check("the two molecules are drawn side by side, 4 A apart",
                  abs(nearest - 4.0) < 1e-6, f"{nearest}")
            check("the title names both jobs", "water | partner_b" in geometry.border_title,
                  f"{geometry.border_title!r}")

            doc = steer.read_json(steer.view_path()) or {}
            check("the view document's beside block names the second job",
                  doc.get("beside") == {
                      "label": "partner_b",
                      "file": str((root / "partner_b" / "job.inp").resolve()),
                      "atoms_shown": 3}, f"{doc.get('beside')}")
            check("picks give each atom its own job and numbering, in pick order",
                  doc.get("picks") == [
                      {"job": "water", "atom": 0, "element": "O"},
                      {"job": "water", "atom": 1, "element": "H"},
                      {"job": "partner_b", "atom": 2, "element": "H"}],
                  f"{doc.get('picks')}")
            check("selection, selection_atoms and measurement are the first "
                  "job's picks only",
                  doc.get("selection") == [0, 1]
                  and doc.get("selection_atoms") == [
                      {"atom": 0, "element": "O"}, {"atom": 1, "element": "H"}]
                  and doc.get("measurement", {}).get("kind") == "distance"
                  and abs(doc["measurement"]["value"] - 0.96) < 1e-6
                  and doc.get("atoms_shown") == 3,
                  f"{doc.get('selection')} {doc.get('selection_atoms')} "
                  f"{doc.get('measurement')} {doc.get('atoms_shown')}")
            check("every as_* value is null in the pair view",
                  all(doc.get(key) is None for key in
                      ("as_xyz", "as_select", "as_measure", "as_edit", "as_build",
                       "as_derive")), f"{doc}")

            code, text, err = cli("view")
            lines = text.strip().split("\n")
            check("view prints the pair and each pick with its job",
                  code == 0 and "pair       water | partner_b" in lines
                  and "selection  water:0 (O) · water:1 (H) · partner_b:2 (H)" in lines,
                  f"{code} {lines} {err!r}")

            code, out, err = cli("focus", "water", "--beside", "partner_b",
                                 "--timeout", "0")
            check("a pair with no picks shows both partners and an empty picks list",
                  code == 0 and await until(
                      lambda: (steer.read_json(steer.view_path()) or {}).get("beside")
                      is not None
                      and (steer.read_json(steer.view_path()) or {}).get("picks") == [], 5),
                  f"{code} {out!r} {err!r} "
                  f"{steer.read_json(steer.view_path())}")
            snapshot_before = [tuple(atom) for atom in geometry.session.pair.atoms]

            code, out, err = cli("focus", "water", "--beside", "partner_b",
                                 "--atoms", "2,0", "--beside-atoms", "1",
                                 "--timeout", "0")
            def first_pick_faces_plus_x():
                pair = geometry.session.pair
                if pair is None or pair.atoms == snapshot_before:
                    return False
                first = pair.atoms[:pair.first_count]
                centre = tuple(sum(atom[axis] for atom in first) / len(first)
                               for axis in (1, 2, 3))
                pick = first[2]
                return (pick[1] - centre[0] > 0
                        and abs(pick[2] - centre[1]) < 1e-9
                        and abs(pick[3] - centre[2]) < 1e-9)

            turned = await until(first_pick_faces_plus_x, 5)
            pair = geometry.session.pair
            check("the first pick is the order given: atom 2 of 2,0 is the one "
                  "turned toward +x",
                  code == 0 and turned and pair is not None
                  and pair.owners[2] == ("water", 2),
                  f"{code} {None if pair is None else pair.atoms} {out!r} {err!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            code, out, err = _pair_partners(root, Path(tmp) / "partner_b.xyz")
            check("the fixture writes a new FILE draft that never ran",
                  code == 0 and (root / "partner_b" / "job.inp").is_file()
                  and not (root / "partner_b" / "job.out").exists(),
                  f"{code} {out!r} {err!r}")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_focus_beside_refuses_bad_requests_before_the_tui():
    print("\n#243: focus refuses a bad pair before the TUI sees it")
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            code, out, err = _pair_partners(root, Path(tmp) / "partner_b.xyz")
            cli = lambda *a: run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", *a])
            fake = _pair_fake_view(root)
            steer.write_json(steer.view_path(), fake)
            request = steer.focus_path(os.getpid())

            def refused(label, *argv, message):
                request.unlink(missing_ok=True)
                code, out, err = cli(*argv)
                check(label, code == 2 and message in err and not request.exists(),
                      f"{code} {out!r} {err!r} {request.exists()}")

            refused("--beside-atoms without --beside is a usage error",
                    "focus", "partner_b", "--beside-atoms", "0",
                    message="--beside-atoms needs --beside")
            refused("--mode with --beside is a usage error",
                    "focus", "water", "--beside", "partner_b", "--mode", "0",
                    message="--mode cannot be combined with --beside")
            refused("--group with --beside is a usage error",
                    "focus", "water", "--beside", "partner_b", "--group", "0",
                    message="--group cannot be combined with --beside")
            refused("--beside naming JOB itself is a usage error",
                    "focus", "water", "--beside", "water",
                    message="--beside names water itself")
            refused("an out-of-range --beside-atoms is refused",
                    "focus", "water", "--beside", "partner_b",
                    "--beside-atoms", "9",
                    message="atom 9 is out of range")
            refused("more than four picks in total is refused",
                    "focus", "water", "--beside", "partner_b",
                    "--atoms", "0,1,2", "--beside-atoms", "0,1",
                    message="at most 4 picked atoms in the pair view")

            request.unlink(missing_ok=True)
            fake["updated_unix_s"] = _time.time()
            steer.write_json(steer.view_path(), fake)
            code, out, err = cli("focus", "water", "--beside", "partner_b",
                                 "--atoms", "2,0", "--beside-atoms", "1",
                                 "--timeout", "0")
            taken = steer.take_focus(os.getpid())
            check("a valid pair request keeps the given pick order and carries "
                  "the second job with its own atoms",
                  code == 0 and taken is not None
                  and taken.get("atoms") == [2, 0]
                  and taken.get("beside") == {
                      "file": str((root / "partner_b" / "job.inp").resolve()),
                      "atoms": [1]}
                  and taken.get("schema") == steer.STEER_SCHEMA == 1,
                  f"{code} {out!r} {err!r} {taken}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_focus_beside_needs_the_tuis_echo():
    print("\n#243: a TUI that does not echo beside makes focus --beside exit 2")
    import tempfile
    import threading
    import time as _time
    from pathlib import Path

    from chemchi.core import steer

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _pair_partners(root, Path(tmp) / "partner_b.xyz")
            cli = lambda *a: run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", *a])
            fake = _pair_fake_view(root)
            taken = []

            def answer(echo):
                def run():
                    deadline = _time.monotonic() + 3
                    while (not steer.focus_path(os.getpid()).exists()
                           and _time.monotonic() < deadline):
                        _time.sleep(0.02)
                    request = steer.take_focus(os.getpid())
                    taken.append(request)
                    answer_doc = {"id": request["id"], "ok": True,
                                  "message": "showing water | partner_b"}
                    if echo:
                        answer_doc["beside"] = "partner_b"
                    fake["focus"] = answer_doc
                    fake["updated_unix_s"] = _time.time()
                    steer.write_json(steer.view_path(), fake)
                threading.Thread(target=run).start()

            steer.write_json(steer.view_path(), fake)
            answer(False)
            code, out, err = cli("focus", "water", "--beside", "partner_b",
                                 "--timeout", "3")
            check("an answer without beside is refused with the restart message",
                  code == 2
                  and "this TUI cannot show a pair; restart it" in err,
                  f"{code} {out!r} {err!r}")

            answer(True)
            code, out, err = cli("focus", "water", "--beside", "partner_b",
                                 "--timeout", "3")
            check("an answer that echoes beside reports what the TUI showed",
                  code == 0 and "showing water | partner_b" in out,
                  f"{code} {out!r} {err!r}")

            steer.write_json(steer.view_path(), fake)
            code, out, err = cli("focus", "water", "--timeout", "0")
            request = steer.take_focus(os.getpid())
            check("a single-job request has no beside key at all, so an older "
                  "TUI sees exactly today's request",
                  code == 0 and request is not None and "beside" not in request,
                  f"{code} {out!r} {err!r} {request}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_pair_view_is_read_only_apart_from_the_picks():  # noqa: PLR0915
    print("\n#243: w and the edit keys refuse with the picks-only notice in the "
          "pair view, the files stay byte-identical, and s takes a3 b5")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.tui.app import MonitorApp

    expected = "picks only: the pair view is read-only apart from the picks"

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            cli = lambda *a: run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", *a])

            async def until(cond, seconds):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.1)
                return cond()

            deadline = _time.monotonic() + 5
            while not (app.jobs and all(job.status_known for job in app.jobs)) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            code, out, err = cli("focus", "water", "--beside", "partner_b",
                                 "--atoms", "0,1", "--beside-atoms", "2",
                                 "--timeout", "0")
            check("the pair is up before the keys are pressed",
                  code == 0 and await until(
                      lambda: geometry.session.pair is not None, 5),
                  f"{code} {out!r} {err!r}")
            before = _pair_tree_snapshot(root)

            geometry.focus()
            for key, label in (("w", "w"), ("e", "e"), ("right_square_bracket", "]"),
                               ("G", "G")):
                await pilot.press(key)
                await pilot.pause(0.2)
                notice = (app._status_message or ("", ""))[0]
                check(f"{label} refuses with the picks-only notice",
                      notice == expected, f"{key} {app._status_message}")
            check("nothing was written: every file under the root is byte-identical",
                  _pair_tree_snapshot(root) == before, "the tree changed")

            await pilot.press("s")
            await pilot.press(*(["backspace"] * 12))
            await pilot.press(*"a0 b1")
            await pilot.press("enter")
            await pilot.pause(0.3)
            pair = geometry.session.pair
            check("s with a0 b1 picks one atom on each molecule, in its own numbering",
                  pair is not None
                  and geometry.session.picks == (0, pair.first_count + 1)
                  and (steer.read_json(steer.view_path()) or {}).get("picks") == [
                      {"job": "water", "atom": 0, "element": "O"},
                      {"job": "partner_b", "atom": 1, "element": "H"}],
                  f"{None if pair is None else geometry.session.picks} "
                  f"{steer.read_json(steer.view_path())}")

            await pilot.press("s")
            await pilot.press(*(["backspace"] * 12))
            await pilot.press("3")
            await pilot.press("enter")
            await pilot.pause(0.3)
            notice = (app._status_message or ("", ""))[0]
            check("a bare number is refused, saying how to name it, and the picks stay",
                  "name each atom with its molecule, a3 b5" in notice
                  and geometry.session.picks == (0, pair.first_count + 1),
                  f"{notice} {geometry.session.picks}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _pair_partners(root, Path(tmp) / "partner_b.xyz")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_pair_view_leaves_on_every_way_it_should():  # noqa: PLR0915
    print("\n#243: escape, b, a jobs-list selection and a plain focus all leave "
          "the pair, and a second pair replaces it")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            cli = lambda *a: run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", *a])

            async def until(cond, seconds):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.1)
                return cond()

            async def pair_up(*argv):
                code, out, err = cli("focus", "water", "--beside", "partner_b",
                                     "--timeout", "0", *argv)
                ok = code == 0 and await until(
                    lambda: geometry.session.pair is not None, 5)
                return ok, f"{code} {out!r} {err!r}"

            deadline = _time.monotonic() + 5
            while not (app.jobs and all(job.status_known for job in app.jobs)) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            ok, detail = await pair_up("--atoms", "0,1", "--beside-atoms", "2")
            geometry.focus()
            await pilot.press("escape")
            await pilot.pause(0.3)
            check("escape with picks clears them and keeps the pair",
                  ok and geometry.session.picks == ()
                  and geometry.session.pair is not None, f"{detail} {geometry.session}")
            await pilot.press("escape")
            await pilot.pause(0.3)
            check("a second escape leaves the pair, and the view says beside null",
                  geometry.session.pair is None
                  and (steer.read_json(steer.view_path()) or {}).get("beside") is None,
                  f"{geometry.session.pair} {steer.read_json(steer.view_path())}")

            ok, detail = await pair_up("--atoms", "0", "--beside-atoms", "1")
            await pilot.press("b")
            await pilot.pause(0.5)
            check("b leaves the pair too", ok and geometry.session.pair is None,
                  f"{detail} {geometry.session.pair}")

            ok, detail = await pair_up("--atoms", "0", "--beside-atoms", "1")
            app.open_all_folders()
            await pilot.pause(0.3)
            table = app.query_one("#job_table")
            table.focus()
            table.move_cursor(row=table.get_row_index("other"))
            check("selecting a job in the jobs list leaves the pair",
                  ok and await until(lambda: geometry.session.pair is None, 3)
                  and app.selected_label == "other",
                  f"{detail} {geometry.session.pair} {app.selected_label}")

            ok, detail = await pair_up("--atoms", "0", "--beside-atoms", "1")
            code, out, err = cli("focus", "water", "--timeout", "0")
            check("a plain focus arriving during the pair leaves it",
                  ok and code == 0
                  and await until(lambda: geometry.session.pair is None, 5),
                  f"{detail} {code} {out!r} {err!r} {geometry.session.pair}")

            ok, detail = await pair_up("--atoms", "2,0", "--beside-atoms", "1")
            ok2, detail2 = await pair_up("--atoms", "0", "--beside-atoms", "2")
            # Water has 3 atoms, so partner_b's atom 2 is drawn at index 3 + 2.
            replaced = await until(lambda: geometry.session.picks == (0, 5), 5)
            check("a second pair replaces the first with its own fresh picks",
                  ok and ok2 and replaced
                  and geometry.session.pair is not None
                  and geometry.session.pair.labels == ("water", "partner_b"),
                  f"{detail} {detail2} {geometry.session.picks} "
                  f"{None if geometry.session.pair is None else geometry.session.pair.labels}")

            geometry.focus()
            await pilot.press("w")
            await pilot.pause(0.3)
            check("back in the pair, edits are refused again",
                  (app._status_message or ("", ""))[0].startswith("picks only"),
                  f"{app._status_message}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _pair_partners(root, Path(tmp) / "partner_b.xyz")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_pair_view_keeps_pending_work_and_the_snapshot():  # noqa: PLR0915
    print("\n#243: the pair view keeps A's pending edits without drawing them, "
          "draws A's own geometry, and holds its snapshot, and B stays read")
    import asyncio
    import math
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core.report import geometry_shown
    from chemchi.tui.app import MonitorApp

    async def drive(root):  # noqa: PLR0915
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            cli = lambda *a: run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", *a])

            async def until(cond, seconds):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.1)
                return cond()

            async def scan():
                deadline = _time.monotonic() + 5
                while app._scan_lock.locked() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                app.refresh_all()
                await pilot.pause(0.3)
                deadline = _time.monotonic() + 5
                while app._scan_lock.locked() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                await pilot.pause(0.3)

            deadline = _time.monotonic() + 5
            while not (app.jobs and all(job.status_known for job in app.jobs)) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            cli("focus", "water", "--atoms", "0,1", "--timeout", "0")
            await until(lambda: geometry.session.picks == (0, 1), 5)
            geometry.focus()
            await pilot.press("e")
            await pilot.press(*(["backspace"] * 12))
            await pilot.press(*"1.200")
            await pilot.press("enter")
            await pilot.pause(0.3)
            edits = [edit.action for edit in geometry.session.edits]
            check("a pending edit is made on A before the pair",
                  len(edits) == 1, f"{edits}")

            code, out, err = cli("focus", "water", "--beside", "partner_b",
                                 "--atoms", "0,1", "--beside-atoms", "2",
                                 "--timeout", "0")
            shown = await until(lambda: geometry.session.pair is not None, 5)
            pair = geometry.session.pair
            own = geometry_shown(next(j for j in app.jobs if j.label == "water"),
                                 None)[0]

            def shape(atoms):
                return sorted(math.dist(a[1:], b[1:])
                              for index, a in enumerate(atoms)
                              for b in atoms[index + 1:])

            check("the pair keeps A's pending edit list, undrawn, and draws A's "
                  "own geometry, not the edit's composite",
                  code == 0 and shown and pair is not None
                  and [edit.action for edit in geometry.session.edits] == edits
                  and max(abs(a - b) for a, b in
                          zip(shape(pair.atoms[:pair.first_count]), shape(own))) < 1e-9
                  and abs(math.dist(pair.atoms[0][1:], pair.atoms[1][1:]) - 0.96) < 1e-6,
                  f"{code} {out!r} {err!r} {edits} "
                  f"{None if pair is None else pair.atoms[:pair.first_count]} {own}")

            partner = next(j for j in app.jobs if j.label == "partner_b")
            await scan()
            await scan()
            snapshot = [tuple(atom) for atom in pair.atoms]
            (root / "partner_b" / "job.xyz").write_text(
                "3\nrewritten\nC 5.0 5.0 5.0\nH 6.09 5.0 5.0\nH 4.64 6.03 5.0\n")
            await scan()
            check("the second job stays read in full while the pair lasts",
                  partner.parsed, f"{partner.parsed}")
            check("and rewriting B's xyz does not move the drawing until the next "
                  "focus",
                  [tuple(atom) for atom in geometry.session.pair.atoms] == snapshot,
                  f"{geometry.session.pair.atoms}")

            geometry.focus()
            await pilot.press("escape")
            await pilot.pause(0.3)
            await pilot.press("escape")
            await pilot.pause(0.3)
            check("escape leaves the pair and A's pending edits are still the same list",
                  geometry.session.pair is None
                  and [edit.action for edit in geometry.session.edits] == edits,
                  f"{geometry.session.pair} {[e.action for e in geometry.session.edits]}")

            await scan()
            await scan()
            check("after leaving the pair, the scan releases B's full state again",
                  await until(lambda: not partner.parsed, 5), f"{partner.parsed}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _pair_partners(root, Path(tmp) / "partner_b.xyz")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_view_prints_the_pair():
    print("\n#243: view prints the pair line and each pick with its own job")
    import tempfile
    import time as _time

    from chemchi.core import steer

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            doc = {
                "schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                "root": "/r", "updated_unix_s": _time.time(),
                "job": {"label": "A", "file": "/r/A/job.inp"},
                "geometry": {"shown": "latest", "following": True, "args": []},
                "atoms_shown": 4, "mode": None,
                "selection": [1], "selection_atoms": [{"atom": 1, "element": "O"}],
                "measurement": None,
                "beside": {"label": "B", "file": "/r/B/job.inp", "atoms_shown": 2},
                "picks": [{"job": "A", "atom": 1, "element": "O"},
                          {"job": "B", "atom": 0, "element": "C"}],
                "as_xyz": None, "as_select": None, "as_measure": None,
                "as_edit": None, "as_build": None, "as_derive": None,
                "focus": None,
            }
            steer.write_json(steer.view_path(), doc)
            code, out, err = run_chemchi(["view"])
            lines = out.strip().split("\n")
            check("view prints the pair line and the picks with their jobs",
                  code == 0 and "pair       A | B" in lines
                  and "selection  A:1 (O) · B:0 (C)" in lines
                  and not any(line.startswith("as ") and line != "as region: none"
                              for line in lines),
                  f"{code} {lines} {err!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_pair_view_s_names_each_atom_with_its_molecule():  # noqa: PLR0915
    print("\n#245: s in the pair view takes a0 b1 in each molecule's numbering, "
          "ignores the letters' case, and refuses a bare number or an atom "
          "outside its molecule")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    expected_notice = "name each atom with its molecule, a3 b5"

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            cli = lambda *a: run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", *a])

            async def until(cond, seconds):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.1)
                return cond()

            deadline = _time.monotonic() + 5
            while not (app.jobs and all(job.status_known for job in app.jobs)) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            code, out, err = cli("focus", "hex", "--beside", "four",
                                 "--timeout", "0")
            shown = await until(lambda: geometry.session.pair is not None, 5)
            pair = geometry.session.pair
            first = pair.first_count if pair is not None else 0
            check("the pair of hex and four is up before s is typed",
                  code == 0 and shown and pair is not None
                  and pair.labels == ("hex", "four"), f"{code} {out!r} {err!r}")

            async def enter(text):
                geometry.focus()
                await pilot.press("s")
                await pilot.press(*(["backspace"] * 24))
                await pilot.press(*text)
                await pilot.press("enter")
                await pilot.pause(0.3)

            await enter("a0 b1")
            picks = (0, first + 1)
            _pair_pick_doc()
            check("s a0 b1 picks atom 0 of hex and atom 1 of four, each with "
                  "its own job and number",
                  await until(lambda: _pair_pick_doc().get("picks") == [
                      {"job": "hex", "atom": 0, "element": _PAIR_PICK_A[0][0]},
                      {"job": "four", "atom": 1, "element": _PAIR_PICK_B[1][0]}], 3)
                  and geometry.session.picks == picks,
                  f"{geometry.session.picks} {_pair_pick_doc()}")
            check("and every pick maps through the drawn-index map to one job "
                  "and number within its atom count",
                  _pair_pick_chain(geometry.session.pair, geometry.session.picks),
                  f"{geometry.session.pair} {geometry.session.picks}")

            before = _pair_pick_doc().get("picks")
            await enter("3")
            notice = (app._status_message or ("", ""))[0]
            check("s with a bare 3 is refused with the notice and leaves the "
                  "picks as they were",
                  expected_notice in notice
                  and geometry.session.picks == picks
                  and _pair_pick_doc().get("picks") == before,
                  f"{notice!r} {geometry.session.picks} {_pair_pick_doc()}")

            await enter("A0,B1")
            check("A0,B1 is the same picks: the letters ignore case and a "
                  "comma separates like a space",
                  await until(lambda: _pair_pick_doc().get("picks") == before, 3)
                  and geometry.session.picks == picks,
                  f"{geometry.session.picks} {_pair_pick_doc()}")

            await enter("c0")
            notice = (app._status_message or ("", ""))[0]
            check("a letter that is neither a nor b is refused with the notice, "
                  "and the picks stay",
                  expected_notice in notice
                  and geometry.session.picks == picks
                  and _pair_pick_doc().get("picks") == before,
                  f"{notice!r} {geometry.session.picks} {_pair_pick_doc()}")

            await enter("a99")
            notice = (app._status_message or ("", ""))[0]
            check("an atom outside hex is refused, naming hex and its atom count",
                  "a99 is out of range" in notice and "hex" in notice
                  and "6 atoms" in notice
                  and geometry.session.picks == picks
                  and _pair_pick_doc().get("picks") == before,
                  f"{notice!r} {geometry.session.picks} {_pair_pick_doc()}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _pair_pick_tree(root)
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_a_click_in_the_pair_view_picks_the_atoms_own_job_and_number():
    print("\n#245: a click picks the atom under it in its own molecule, and the "
          "reported number is that job's, not the drawn index")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            cli = lambda *a: run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", *a])

            async def until(cond, seconds):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.1)
                return cond()

            async def click(index):
                cell = _pair_click_cell(geometry, index)
                await pilot.click("#geometry", offset=(cell[0] + 1, cell[1] + 1))
                await pilot.pause(0.25)
                return cell

            deadline = _time.monotonic() + 5
            while not (app.jobs and all(job.status_known for job in app.jobs)) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            code, out, err = cli("focus", "hex", "--beside", "four",
                                 "--timeout", "0")
            shown = await until(lambda: geometry.session.pair is not None, 5)
            current = await until(
                lambda: geometry._pick_map is not None
                and geometry._pick_map[0] is geometry.session.atoms, 5)
            pair = geometry.session.pair
            first = pair.first_count if pair is not None else 0
            check("the pair is up and its owner map is drawn before clicking",
                  code == 0 and shown and current and pair is not None,
                  f"{code} {out!r} {err!r} {current}")

            cell = await click(2)
            check("a click on hex's drawn atom 2 picks hex's own atom 2",
                  await until(lambda: _pair_pick_doc().get("picks") == [
                      {"job": "hex", "atom": 2, "element": _PAIR_PICK_A[2][0]}], 3)
                  and geometry.session.picks == (2,),
                  f"{cell} {geometry.session.picks} {_pair_pick_doc()}")

            cell = await click(first + 1)
            check("a click on four's drawn atom 1 adds four's own atom 1, not "
                  "the drawn index",
                  await until(lambda: _pair_pick_doc().get("picks") == [
                      {"job": "hex", "atom": 2, "element": _PAIR_PICK_A[2][0]},
                      {"job": "four", "atom": 1, "element": _PAIR_PICK_B[1][0]}], 3)
                  and geometry.session.picks == (2, first + 1)
                  and geometry.session.pair.owner(first + 1) == ("four", 1),
                  f"{cell} {geometry.session.picks} {_pair_pick_doc()}")
            check("after clicks every pick maps through the drawn-index map to "
                  "one job and number within its atom count",
                  _pair_pick_chain(geometry.session.pair, geometry.session.picks),
                  f"{geometry.session.pair} {geometry.session.picks}")

            await click(first + 1)
            check("a second click on four's atom 1 drops it again",
                  await until(lambda: len(_pair_pick_doc().get("picks") or []) == 1, 3)
                  and geometry.session.picks == (2,),
                  f"{geometry.session.picks} {_pair_pick_doc()}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _pair_pick_tree(root)
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_pair_view_picks_in_order_and_bounds_the_fifth_pick():  # noqa: PLR0915
    print("\n#245: picks report in pick order, and a fifth click drops the "
          "oldest exactly as the single view does")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            cli = lambda *a: run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", *a])

            async def until(cond, seconds):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.1)
                return cond()

            async def click(index):
                cell = _pair_click_cell(geometry, index)
                await pilot.click("#geometry", offset=(cell[0] + 1, cell[1] + 1))
                await pilot.pause(0.25)

            deadline = _time.monotonic() + 5
            while not (app.jobs and all(job.status_known for job in app.jobs)) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            code, out, err = cli("focus", "hex", "--beside", "four",
                                 "--timeout", "0")
            shown = await until(lambda: geometry.session.pair is not None, 5)
            check("the pair is up before the picks", code == 0 and shown,
                  f"{code} {out!r} {err!r}")

            geometry.focus()
            await pilot.press("s")
            await pilot.press(*(["backspace"] * 24))
            await pilot.press(*"a5 b2 a1")
            await pilot.press("enter")
            await pilot.pause(0.3)
            ordered = [
                {"job": "hex", "atom": 5, "element": _PAIR_PICK_A[5][0]},
                {"job": "four", "atom": 2, "element": _PAIR_PICK_B[2][0]},
                {"job": "hex", "atom": 1, "element": _PAIR_PICK_A[1][0]},
            ]
            check("the picks a5, b2, a1 report in pick order, each with its job",
                  await until(lambda: _pair_pick_doc().get("picks") == ordered, 3),
                  f"{geometry.session.picks} {_pair_pick_doc()}")
            check("and every pick maps through the drawn-index map to one job "
                  "and number within its atom count",
                  _pair_pick_chain(geometry.session.pair, geometry.session.picks),
                  f"{geometry.session.pair} {geometry.session.picks}")

            # Clear the picks the way the pair view does, then pick four atoms
            # of A by clicking and a fifth: the same four-then-one sequence the
            # single view of A gets below.
            geometry.focus()
            await pilot.press("escape")
            await pilot.pause(0.3)
            for index in range(5):
                await click(index)
            pair_doc = _pair_pick_doc()
            pair_picks = [(one["job"], one["atom"]) for one in pair_doc.get("picks") or []]
            check("a fifth click in the pair view keeps four picks and drops "
                  "the oldest",
                  len(pair_picks) == 4
                  and pair_picks == [("hex", index) for index in (1, 2, 3, 4)],
                  f"{pair_picks} {geometry.session.picks} {pair_doc}")

            await pilot.press("escape")
            await pilot.pause(0.3)
            await pilot.press("escape")
            left = await until(lambda: geometry.session.pair is None, 3)
            check("two escapes clear the picks and leave the pair, showing hex alone",
                  left and geometry.session.job is not None
                  and geometry.session.job.label == "hex",
                  f"{geometry.session.pair} "
                  f"{None if geometry.session.job is None else geometry.session.job.label}")

            for index in range(5):
                await click(index)
            single_doc = _pair_pick_doc()
            single_picks = [(one["job"], one["atom"])
                            for one in single_doc.get("picks") or []]
            check("the same four-then-one clicks in the single view of hex give "
                  "the same pick list",
                  single_picks == pair_picks
                  and single_picks == [("hex", index) for index in (1, 2, 3, 4)],
                  f"pair {pair_picks} single {single_picks} {single_doc}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _pair_pick_tree(root)
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_pair_view_measures_only_within_one_molecule():  # noqa: PLR0915
    print("\n#245: the pair view measures A's picks like the single view and "
          "draws no measurement across the two molecules")
    import asyncio
    import math
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    def distance(first, second):
        """The a0-a1 distance from the fixture's own coordinates (#245)."""
        return math.sqrt(sum((first[axis] - second[axis]) ** 2 for axis in (1, 2, 3)))

    expected = distance(_PAIR_PICK_A[0], _PAIR_PICK_A[1])
    expected_text = f"distance 0-1: {expected:.3f} Å"

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            cli = lambda *a: run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", *a])

            async def until(cond, seconds):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.1)
                return cond()

            async def enter(text):
                geometry.focus()
                await pilot.press("s")
                await pilot.press(*(["backspace"] * 24))
                await pilot.press(*text)
                await pilot.press("enter")
                await pilot.pause(0.3)

            deadline = _time.monotonic() + 5
            while not (app.jobs and all(job.status_known for job in app.jobs)) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            code, out, err = cli("focus", "hex", "--beside", "four",
                                 "--timeout", "0")
            shown = await until(lambda: geometry.session.pair is not None, 5)
            check("the pair is up before the picks", code == 0 and shown,
                  f"{code} {out!r} {err!r}")

            await enter("a0 a1")
            doc = _pair_pick_doc()
            check("two picks on A draw and report A's own distance",
                  await until(lambda: (_pair_pick_doc().get("measurement") or {}).get(
                      "value") == round(expected, 4), 3)
                  and expected_text in geometry.border_title
                  and doc.get("measurement") == {
                      "kind": "distance", "value": round(expected, 4),
                      "unit": "angstrom"},
                  f"{geometry.border_title!r} {doc.get('measurement')} {expected}")

            await enter("a0 b0")
            doc = _pair_pick_doc()
            check("one pick on each molecule draws no measurement between them, "
                  "and measurement is null",
                  await until(lambda: _pair_pick_doc().get("measurement") is None, 3)
                  and "distance" not in geometry.border_title
                  and doc.get("measurement") is None,
                  f"{geometry.border_title!r} {doc.get('measurement')}")

            await enter("a0 b0 a1")
            doc = _pair_pick_doc()
            check("with picks a0, b0, a1 the measurement is A's a0-a1 distance",
                  await until(lambda: (_pair_pick_doc().get("measurement") or {}).get(
                      "value") == round(expected, 4), 3)
                  and expected_text in geometry.border_title
                  and doc.get("measurement") == {
                      "kind": "distance", "value": round(expected, 4),
                      "unit": "angstrom"},
                  f"{geometry.border_title!r} {doc.get('measurement')} {expected}")

            # A measurement inside the second molecule is drawn as usual, in
            # B's own numbering; `view`'s measurement stays A's, so it is null.
            b_expected = distance(_PAIR_PICK_B[0], _PAIR_PICK_B[1])
            b_text = f"distance 0-1: {b_expected:.3f} Å"
            await enter("b0 b1")
            doc = _pair_pick_doc()
            check("two picks on B draw B's own distance, and view's measurement "
                  "is still A's, so it is null",
                  await until(lambda: _pair_pick_doc().get("measurement") is None, 3)
                  and b_text in geometry.border_title
                  and doc.get("measurement") is None
                  and doc.get("selection") == [],
                  f"{geometry.border_title!r} {doc.get('measurement')} {b_expected}")

            # The single view of A, with the same two picks, reports the same
            # measurement -- so the pair view's is A's, not the layout's.
            await pilot.press("escape")
            await pilot.pause(0.3)
            await pilot.press("escape")
            left = await until(lambda: geometry.session.pair is None, 3)
            await enter("0 1")
            doc = _pair_pick_doc()
            check("the single view of hex reports the same a0-a1 measurement",
                  left and expected_text in geometry.border_title
                  and doc.get("measurement") == {
                      "kind": "distance", "value": round(expected, 4),
                      "unit": "angstrom"},
                  f"{left} {geometry.border_title!r} {doc.get('measurement')}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _pair_pick_tree(root)
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_back_after_a_pair_view_names_atoms_of_the_job_it_shows():  # noqa: PLR0915
    print("\n#250: b after a pair view restores the first job's own picks, never "
          "the pair's combined indices")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            cli = lambda *a: run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", *a])

            async def until(cond, seconds):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.1)
                return cond()

            def picks_name_atoms_of_water():
                """Every pick is an atom of the single job shown, with its
                element: what an agent reading `view` must be able to trust."""
                view = steer.read_json(steer.view_path()) or {}
                count = len(geometry.session.atoms)
                return (geometry.session.job is not None
                        and geometry.session.job.label == "water"
                        and all(0 <= index < count
                                for index in geometry.session.picks)
                        and all(row.get("element")
                                for row in view.get("selection_atoms") or []))

            await until(lambda: app.jobs and all(job.status_known for job in app.jobs), 5)
            code, out, err = cli("focus", "water", "--beside", "partner_b",
                                 "--atoms", "0", "--beside-atoms", "2", "--timeout", "0")
            paired = code == 0 and await until(
                lambda: geometry.session.pair is not None
                and geometry.session.picks == (0, 5), 5)
            check("the pair shows water's atom 0 and partner_b's atom 2 (drawn 5)",
                  paired, f"{code} {out!r} {err!r} {geometry.session.picks}")

            code, out, err = cli("focus", "other", "--timeout", "0")
            check("a plain focus interrupts the pair",
                  code == 0 and await until(
                      lambda: geometry.session.pair is None
                      and app.selected_label == "other", 5),
                  f"{code} {out!r} {err!r} {geometry.session.pair}")

            await pilot.pause(0.5)
            app.action_agent_back()  # what `b` runs
            await until(lambda: geometry.session.job is not None
                        and geometry.session.job.label == "water", 5)
            await pilot.pause(2.0)
            check("after b, every pick names an atom of the job shown",
                  picks_name_atoms_of_water()
                  and geometry.session.picks == (0,),
                  f"{geometry.session.picks} "
                  f"{(steer.read_json(steer.view_path()) or {}).get('selection_atoms')}")

            code, out, err = cli("focus", "water", "--beside", "partner_b",
                                 "--atoms", "0", "--beside-atoms", "2", "--timeout", "0")
            first_pair = code == 0 and await until(
                lambda: geometry.session.pair is not None
                and geometry.session.pair.labels == ("water", "partner_b"), 5)
            code, out, err = cli("focus", "water", "--beside", "other",
                                 "--atoms", "1", "--beside-atoms", "1", "--timeout", "0")
            replaced = code == 0 and await until(
                lambda: geometry.session.pair is not None
                and geometry.session.pair.labels == ("water", "other")
                and geometry.session.picks == (1, 4), 5)
            check("a second pair replaces the first", first_pair and replaced,
                  f"{code} {out!r} {err!r} {geometry.session.picks} "
                  f"{None if geometry.session.pair is None else geometry.session.pair.labels}")

            app.action_agent_back()
            await until(lambda: geometry.session.pair is None
                        and geometry.session.job is not None
                        and geometry.session.job.label == "water", 5)
            await pilot.pause(2.0)
            check("after b, a replaced pair leaves only water's own picks, all in range",
                  picks_name_atoms_of_water() and geometry.session.picks == (0,),
                  f"{geometry.session.picks} "
                  f"{(steer.read_json(steer.view_path()) or {}).get('selection_atoms')}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _pair_partners(root, Path(tmp) / "partner_b.xyz")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_view_and_focus_work_during_a_held_first_pass():  # noqa: PLR0915
    print("\n#496: view sees a scanning TUI at start, focus survives a long pass, "
          "and an absent job still expires")
    import asyncio
    import json
    import tempfile
    import threading
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.tui import focus as focus_module, scan as scan_module
    from chemchi.tui.app import MonitorApp

    async def drive(root):
        cli = lambda *a: run_chemchi(["--root", str(root), "--liveness", "mtime",
                                      "--no-cache", *a])
        reached = threading.Event()
        release = threading.Event()
        real_full_discovery = scan_module.full_discovery

        def held_discovery(r, exclude):
            if not reached.is_set():
                reached.set()
                release.wait(60)
            return real_full_discovery(r, exclude)

        real_wait = focus_module.FOCUS_WAIT_S
        focus_module.FOCUS_WAIT_S = 0.3
        scan_module.full_discovery = held_discovery
        try:
            app = MonitorApp(root, liveness="mtime", notify_mode="off")
            async with app.run_test(size=(180, 50)) as pilot:
                check("the first pass reaches full_discovery and holds",
                      await _until(reached.is_set, 5, pilot), "")
                # Before discovery finishes, view already sees a live TUI in
                # scanning state rather than refusing with "no chemchi TUI".
                code, out, err = cli("view")
                check("view sees the TUI while the first pass is held and says scanning",
                      code == 0 and f"TUI pid {os.getpid()}" in out
                      and "(scanning)" in out and "job        none" in out,
                      f"{code} {out!r} {err!r}")
                code_j, out_j, err_j = cli("view", "--json")
                doc_j = json.loads(out_j) if code_j == 0 else {}
                check("view --json reports scanning=True and job=None",
                      code_j == 0 and doc_j.get("scanning") is True
                      and doc_j.get("job") is None, f"{code_j} {doc_j!r} {err_j!r}")

                # Queue a focus request while the first pass is still held,
                # then wait longer than FOCUS_WAIT_S across multiple focus
                # ticks and extra refresh triggers.
                code_f, out_f, err_f = cli("focus", "opt_done", "--timeout", "0")
                check("focus queues against the scanning TUI",
                      code_f == 0 and "queued for the TUI" in out_f,
                      f"{code_f} {out_f!r} {err_f!r}")
                claimed = await _until(
                    lambda: not steer.focus_path(os.getpid()).exists(), 3, pilot)
                check("the TUI claims the request during the held first pass",
                      claimed, "")
                for _ in range(3):
                    app.refresh_all()
                    await pilot.pause(0.2)
                pending = app._pending_focus
                view_mid = steer.read_json(steer.view_path()) or {}
                check("after waiting past FOCUS_WAIT_S while scanning, the request "
                      "is still pending and not refused",
                      pending is not None and view_mid.get("focus") is None,
                      f"pending={pending!r} focus={view_mid.get('focus')!r}")

                # Release the first pass: it finishes, clears scanning, and
                # takes the pending focus.
                release.set()
                applied = await _until(
                    lambda: app.selected_label == "opt_done"
                    and (steer.read_json(steer.view_path()) or {}).get("scanning") is False
                    and isinstance((steer.read_json(steer.view_path()) or {}).get("focus"), dict)
                    and (steer.read_json(steer.view_path()) or {})["focus"].get("ok") is True,
                    8, pilot)
                check("when the first pass ends, scanning clears and the focus is applied",
                      applied, f"sel={app.selected_label!r} view={steer.read_json(steer.view_path())!r}")
                code2, out2, err2 = cli("view")
                check("once live, view prints without (scanning) and names opt_done",
                      code2 == 0 and "(scanning)" not in out2
                      and "opt_done" in out2, f"{code2} {out2!r} {err2!r}")

                # A request for a job that never appears still expires after
                # FOCUS_WAIT_S and one rediscovery.
                missing = (root / "ghost" / "job.inp").resolve()
                steer.write_json(steer.focus_path(os.getpid()), {
                    "schema": steer.STEER_SCHEMA, "id": "ghost-req",
                    "file": str(missing), "point": None, "step": None,
                    "cycle": None, "mode": None, "atoms": [], "group": None,
                    "requested_unix_s": _time.time(),
                })
                expired = await _until(
                    lambda: isinstance((steer.read_json(steer.view_path()) or {}).get("focus"), dict)
                    and (steer.read_json(steer.view_path()) or {})["focus"].get("id") == "ghost-req",
                    5, pilot)
                reply = (steer.read_json(steer.view_path()) or {}).get("focus") or {}
                check("a request for an absent job still expires with a refusal",
                      expired and reply.get("ok") is False
                      and "not found under" in (reply.get("message") or ""),
                      f"{reply!r}")
        finally:
            release.set()
            scan_module.full_discovery = real_full_discovery
            focus_module.FOCUS_WAIT_S = real_wait

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "opt_done")
            _water_job(root, "other")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_user_selection_cancels_a_pending_draft_focus():  # noqa: PLR0915
    print("\n#456: selecting another job cancels a pending own-draft focus; "
          "stays on user job, preserves draft files and prior receipt, and G refuses")
    import asyncio
    import tempfile
    import threading
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.core.job import Job
    from chemchi.tui import focus as focus_module
    from chemchi.tui.app import JobTree, MonitorApp

    async def drive(root):  # noqa: PLR0915
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        seen = []
        real_notify = app.notify
        app.notify = lambda message, **kw: (seen.append(str(message)), real_notify(message, **kw))[1]
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            table = app.query_one("#job_table", JobTree)
            await _until(lambda: bool(app.jobs) and all(j.status_known for j in app.jobs),
                         10, pilot)
            app._select_label("qmx")
            await _until(lambda: pane.session.job is not None
                         and pane.session.job.label == "qmx", 10, pilot)
            app.open_all_folders()
            await pilot.pause(0.1)
            # Record a completed agent receipt before the own-draft focus.
            prior_receipt = {"id": "prior-agent", "ok": True, "message": "showing qmx"}
            app._last_focus = prior_receipt
            app.update_detail()

            # Create a draft on disk and hold its first full read with an Event.
            draft_dir = root / "qmx_qm"
            draft_dir.mkdir()
            draft_inp = draft_dir / "job.inp"
            draft_inp.write_text((root / "qmx" / "job.inp").read_text())
            read_started = threading.Event()
            release_read = threading.Event()
            draft = Job(draft_dir, "job", root)
            real_refresh = draft.refresh

            def held_refresh(*args, **kwargs):
                read_started.set()
                release_read.wait(30)
                return real_refresh(*args, **kwargs)

            draft.refresh = held_refresh
            app.jobs.append(draft)
            draft.set_cheap(draft.status, draft.liveness, False)
            app._rebuild_rows()
            app.show_draft(draft_inp, (0,))
            await _until(lambda: read_started.is_set(), 5, pilot)
            check("draft has cheap status and pending own-draft focus waits",
                  draft.status_known and draft.snapshot is None
                  and app._pending_focus is not None,
                  f"{draft.status_known} {draft.snapshot} {app._pending_focus}")

            # Select readable no-QM job 'water' using real keys on JobTree.
            table.focus()
            water_row = table.get_row_index("water")
            steps = water_row - table.cursor_coordinate.row
            key = "down" if steps > 0 else "up"
            for _ in range(abs(steps)):
                await pilot.press(key)
                await pilot.pause(0.05)
            await _until(lambda: app.selected_label == "water"
                         and pane.session.job is not None
                         and pane.session.job.label == "water", 5, pilot)
            app._check_focus()
            check("user key navigation cancels pending draft focus immediately",
                  app._pending_focus is None
                  and any(focus_module.CANCELLED_MESSAGE in m
                          and "draft written but not shown" in m for m in seen),
                  f"pending={app._pending_focus!r} seen={seen!r}")

            # Release the held read and tick focus again: no pullback.
            release_read.set()
            await _until(lambda: draft.snapshot is not None, 5, pilot)
            app._check_focus()
            await pilot.pause(0.2)
            check("after releasing read, row/summary/geometry stay on water, "
                  "draft files survive and prior agent receipt stays intact",
                  app.selected_label == "water"
                  and _cursor_row_key(app) == "water"
                  and pane.session.job is not None
                  and pane.session.job.label == "water"
                  and draft_inp.is_file()
                  and (steer.read_json(steer.view_path()) or {}).get("focus") == prior_receipt,
                  f"sel={app.selected_label!r} cursor={_cursor_row_key(app)!r} "
                  f"pane={pane.session.job} view={(steer.read_json(steer.view_path()) or {}).get('focus')!r}")

            # G on the rendered no-QM water job gives its existing refusal.
            pane.set_selection((0,))
            pane.focus()
            await pilot.press("G")
            refusal = ("this input has no QMAtoms list: G changes the QM region of a "
                       "multilayer job")
            check("G on water gives its existing no-QM refusal",
                  await _until(lambda: refusal in seen, 5, pilot), f"{seen!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            qmx = root / "qmx"
            qmx.mkdir(parents=True)
            atoms_text = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in SELECT_ATOMS)
            (qmx / "job.inp").write_text(
                "! QM/XTB B97-3c\n%qmmm\n  QMAtoms {0:3} end\n  Charge_Total 0\n"
                "  Mult_Total 1\nend\n* xyz 0 1\n" + atoms_text + "*\n")
            _water_job(root, "water")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_user_mouse_selection_cancels_agent_focus_with_a_receipt():  # noqa: PLR0915
    print("\n#456: mouse selection cancels an agent focus, persists negative receipt "
          "and CLI exits 2 before read release; late read cannot overwrite it")
    import asyncio
    import tempfile
    import threading
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.tui import focus as focus_module
    from chemchi.tui.app import JobTree, MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            table = app.query_one("#job_table", JobTree)
            await _until(lambda: bool(app.jobs) and all(j.status_known for j in app.jobs),
                         10, pilot)
            app._select_label("alpha")
            await _until(lambda: pane.session.job is not None
                         and pane.session.job.label == "alpha", 10, pilot)
            app.open_all_folders()
            await pilot.pause(0.1)

            # Release 'gamma' and hold its next full read with an Event.
            gamma = next(j for j in app.jobs if j.label == "gamma")
            gamma.release()
            gamma.set_cheap(gamma.status, gamma.liveness, True)
            read_started = threading.Event()
            release_read = threading.Event()
            real_refresh = gamma.refresh

            def held_refresh(*args, **kwargs):
                read_started.set()
                release_read.wait(30)
                return real_refresh(*args, **kwargs)

            gamma.refresh = held_refresh

            # Run the real CLI `chemchi focus gamma` in a background thread so
            # it writes a real ID-bearing request and waits for the receipt.
            cli_result = {}

            def run_cli():
                code, out, err = run_chemchi([
                    "--root", str(root), "--liveness", "mtime", "--no-cache",
                    "focus", "gamma", "--timeout", "5", "--json",
                ])
                cli_result.update(code=code, out=out, err=err)

            cli_thread = threading.Thread(target=run_cli)
            cli_thread.start()
            await _until(lambda: app._pending_focus is not None and read_started.is_set(),
                         5, pilot)
            req_id = app._pending_focus["id"]

            # Deliver a real mouse click on row 'beta' in JobTree.
            # JobTree has a 1-row border and 1-row column header, so row `r`
            # sits at widget y = 2 + r.
            beta_row = table.get_row_index("beta")
            await pilot.click(JobTree, offset=(4, 2 + beta_row))
            await _until(lambda: app.selected_label == "beta", 5, pilot)
            cli_thread.join(timeout=5)

            import json
            view_doc = steer.read_json(steer.view_path()) or {}
            receipt = view_doc.get("focus") or {}
            cli_doc = json.loads(cli_result.get("out") or "{}")
            check("mouse click cancels agent focus with negative receipt before release",
                  app._pending_focus is None
                  and receipt.get("id") == req_id
                  and receipt.get("ok") is False
                  and receipt.get("message") == focus_module.CANCELLED_MESSAGE,
                  f"pending={app._pending_focus!r} receipt={receipt!r}")
            check("CLI sees taken=True, ok=False, exit 2 (not timeout)",
                  cli_result.get("code") == 2
                  and cli_doc.get("taken") is True
                  and cli_doc.get("ok") is False
                  and cli_doc.get("message") == focus_module.CANCELLED_MESSAGE,
                  f"{cli_result!r}")

            # Release gamma's read: late read cannot resurrect or overwrite receipt.
            release_read.set()
            await _until(lambda: gamma.snapshot is not None, 5, pilot)
            app._check_focus()
            await pilot.pause(0.2)
            after_receipt = (steer.read_json(steer.view_path()) or {}).get("focus") or {}
            check("no later success overwrites the negative receipt and beta stays shown",
                  app.selected_label == "beta" and after_receipt == receipt,
                  f"sel={app.selected_label!r} after={after_receipt!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "alpha")
            _water_job(root, "beta")
            _water_job(root, "gamma")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_cancelled_pair_focus_releases_only_pending_retention():  # noqa: PLR0915
    print("\n#456: cancelling a pending pair focus drops only pending retention, "
          "preserves beside echo, completed pair/back state, and subsequent requests")
    import asyncio
    import tempfile
    import threading
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.tui import focus as focus_module
    from chemchi.tui.app import JobTree, MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            table = app.query_one("#job_table", JobTree)
            await _until(lambda: bool(app.jobs) and all(j.status_known for j in app.jobs),
                         10, pilot)
            app._select_label("alpha")
            await _until(lambda: pane.session.job is not None
                         and pane.session.job.label == "alpha", 10, pilot)
            app.open_all_folders()
            await pilot.pause(0.1)

            # Establish a completed pair (alpha | beta) so `_pair_beside_label`
            # and `_back` hold completed state.
            steer.write_json(steer.focus_path(os.getpid()), {
                "schema": steer.STEER_SCHEMA, "id": "pair-1",
                "file": str((root / "alpha" / "job.inp").resolve()),
                "beside": {"file": str((root / "beta" / "job.inp").resolve()), "atoms": []},
                "point": None, "step": None, "cycle": None, "mode": None,
                "atoms": [], "group": None, "requested_unix_s": _time.time(),
            })
            await _until(lambda: pane.session.pair is not None
                         and app._pair_beside_label == "beta"
                         and app._pending_focus is None, 5, pilot)
            saved_back = app._back

            # Hold delta's read so a second pair request (gamma | delta) waits.
            delta = next(j for j in app.jobs if j.label == "delta")
            delta.release()
            delta.set_cheap(delta.status, delta.liveness, True)
            read_started = threading.Event()
            release_read = threading.Event()
            real_refresh = delta.refresh

            def held_refresh(*args, **kwargs):
                read_started.set()
                release_read.wait(30)
                return real_refresh(*args, **kwargs)

            delta.refresh = held_refresh

            steer.write_json(steer.focus_path(os.getpid()), {
                "schema": steer.STEER_SCHEMA, "id": "pair-2",
                "file": str((root / "gamma" / "job.inp").resolve()),
                "beside": {"file": str((root / "delta" / "job.inp").resolve()), "atoms": []},
                "point": None, "step": None, "cycle": None, "mode": None,
                "atoms": [], "group": None, "requested_unix_s": _time.time(),
            })
            await _until(lambda: app._pending_focus is not None
                         and "delta" in app._pending_focus_holds
                         and read_started.is_set(), 5, pilot)
            check("while pair-2 waits, pending hold tracks delta while shown pair keeps beta",
                  "delta" in app._pending_focus_holds
                  and app._pair_beside_label == "beta"
                  and pane.session.pair is not None,
                  f"holds={app._pending_focus_holds!r} beside={app._pair_beside_label!r}")

            # Cancel pair-2 via `_cancel_pending_focus` triggered by user
            # navigation (pressing `b` cancels pair-2 and returns to saved_back,
            # or first verify expiry/cancel on shown pair keeps beta):
            # Test 1: cancel pair-2 by selecting another job via keys (gamma),
            # wait: first check preserving already-shown pair retention when
            # pair-2 is cancelled via non-pair-clearing path vs pressing `b`.
            # Here, hold `_back` check via pressing `b` (cancels pair-2 and
            # preserves completed back target!):
            # First test: expire/cancel pair-2 while pair-1 stays shown.
            app._cancel_pending_focus()
            receipt = (steer.read_json(steer.view_path()) or {}).get("focus") or {}
            check("cancelled pair-2 echoes beside=delta, drops pending holds, "
                  "and keeps already-shown pair beta and completed back target",
                  app._pending_focus is None
                  and not app._pending_focus_holds
                  and app._pair_beside_label == "beta"
                  and pane.session.pair is not None
                  and pane.session.pair.labels == ("alpha", "beta")
                  and app._back == saved_back
                  and receipt.get("id") == "pair-2"
                  and receipt.get("ok") is False
                  and receipt.get("beside") == "delta"
                  and receipt.get("message") == focus_module.CANCELLED_MESSAGE,
                  f"holds={app._pending_focus_holds!r} beside={app._pair_beside_label!r} "
                  f"back={app._back!r} receipt={receipt!r}")

            # Release delta's read: no late pair-2 application.
            release_read.set()
            await pilot.pause(0.3)
            app._check_focus()
            check("releasing delta's read does not apply cancelled pair-2",
                  pane.session.pair is not None
                  and pane.session.pair.labels == ("alpha", "beta"),
                  f"{pane.session.pair}")

            # Subsequent focus request works normally.
            table.focus()
            steer.write_json(steer.focus_path(os.getpid()), {
                "schema": steer.STEER_SCHEMA, "id": "after-pair-cancel",
                "file": str((root / "gamma" / "job.inp").resolve()),
                "point": None, "step": None, "cycle": None, "mode": None,
                "atoms": [], "group": None, "requested_unix_s": _time.time(),
            })
            ok_next = await _until(
                lambda: app.selected_label == "gamma"
                and (steer.read_json(steer.view_path()) or {}).get("focus", {}).get("id")
                == "after-pair-cancel"
                and (steer.read_json(steer.view_path()) or {}).get("focus", {}).get("ok") is True,
                5, pilot)
            check("subsequent focus request succeeds normally", ok_next,
                  f"sel={app.selected_label!r} view={(steer.read_json(steer.view_path()) or {}).get('focus')!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            for name in ("alpha", "beta", "gamma", "delta"):
                _water_job(root, name)
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_focus_receipts_do_not_wait_for_a_render():  # noqa: PLR0915
    print("\n#456: cancellation and expiry receipts publish even when detail cannot "
          "render or the geometry pane is absent")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.tui import focus as focus_module
    from chemchi.tui.app import JobTree, MonitorApp

    async def drive(root):
        now = [1000.0]
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        app._clock = lambda: now[0]
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table", JobTree)
            await _until(lambda: bool(app.jobs) and all(j.status_known for j in app.jobs)
                         and app._first_pass_done, 10, pilot)
            app._select_label("alpha")
            await _until(lambda: app.query_one("#geometry").session.job is not None
                         and app.query_one("#geometry").session.job.label == "alpha",
                         10, pilot)
            app.open_all_folders()
            await pilot.pause(0.1)
            # Remove the geometry pane so detail cannot render.
            await app.query_one("#geometry").remove()
            await pilot.pause(0.1)

            # 1. Expiry with geometry pane absent still publishes receipt.
            #    Focus 'alpha' (already parsed with a snapshot) so only
            #    pane_ready=False holds it back.
            steer.write_json(steer.focus_path(os.getpid()), {
                "schema": steer.STEER_SCHEMA, "id": "exp-no-pane",
                "file": str((root / "alpha" / "job.inp").resolve()),
                "point": None, "step": None, "cycle": None, "mode": None,
                "atoms": [], "group": None, "requested_unix_s": _time.time(),
            })
            app._check_focus()
            check("with geometry pane absent, request waits before deadline",
                  app._pending_focus is not None, "")
            now[0] += focus_module.FOCUS_WAIT_S
            app._check_focus()
            exp_receipt = (steer.read_json(steer.view_path()) or {}).get("focus") or {}
            check("expiry publishes receipt without geometry pane",
                  app._pending_focus is None
                  and exp_receipt.get("id") == "exp-no-pane"
                  and exp_receipt.get("ok") is False
                  and "geometry pane" in (exp_receipt.get("message") or ""),
                  f"{exp_receipt!r}")

            # 2. Cancellation via real key navigation with geometry pane absent
            #    still publishes negative receipt.
            steer.write_json(steer.focus_path(os.getpid()), {
                "schema": steer.STEER_SCHEMA, "id": "cancel-no-pane",
                "file": str((root / "beta" / "job.inp").resolve()),
                "point": None, "step": None, "cycle": None, "mode": None,
                "atoms": [], "group": None, "requested_unix_s": _time.time(),
            })
            app._check_focus()
            check("second request is pending while pane is absent",
                  app._pending_focus is not None, "")
            table.focus()
            beta_row = table.get_row_index("beta")
            steps = beta_row - table.cursor_coordinate.row
            for _ in range(abs(steps)):
                await pilot.press("down" if steps > 0 else "up")
                await pilot.pause(0.05)
            await _until(lambda: app._pending_focus is None, 3, pilot)
            cancel_receipt = (steer.read_json(steer.view_path()) or {}).get("focus") or {}
            check("cancellation publishes receipt without geometry pane",
                  cancel_receipt.get("id") == "cancel-no-pane"
                  and cancel_receipt.get("ok") is False
                  and cancel_receipt.get("message") == focus_module.CANCELLED_MESSAGE,
                  f"{cancel_receipt!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "alpha")
            _water_job(root, "beta")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_focus_cancellation_distinguishes_user_and_internal_selection():  # noqa: PLR0915
    print("\n#456: every event-table row: user navigation cancels, internal/nonselecting "
          "events keep pending")
    import asyncio
    import tempfile
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.tui import focus as focus_module, jobtree
    from chemchi.tui.app import JobTree, MonitorApp, SearchField

    async def drive(root):  # noqa: PLR0915
        now = [2000.0]
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        app._clock = lambda: now[0]
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table", JobTree)
            pane = app.query_one("#geometry")
            await _until(lambda: bool(app.jobs) and all(j.status_known for j in app.jobs)
                         and app._first_pass_done, 10, pilot)
            app._select_label("alpha")
            await _until(lambda: pane.session.job is not None
                         and pane.session.job.label == "alpha", 10, pilot)
            app.open_all_folders()
            await pilot.pause(0.1)

            def plant_pending(req_id):
                missing = (root / "never_here" / "job.inp").resolve()
                app._pending_focus = {
                    "id": req_id, "file": str(missing), "_since": now[0],
                    "_rescan": True,
                }

            # --- Negative cases: MUST keep pending ---
            plant_pending("neg-1")
            # 1. Programmatic rebuild & cursor restoration & opening & _show_label.
            app._rebuild_rows()
            await pilot.pause(0.1)
            app._show_label("beta")
            await pilot.pause(0.1)
            app._open_at("alpha")
            await pilot.pause(0.1)
            app.open_all_folders()
            await pilot.pause(0.1)
            check("programmatic rebuild, _show_label and _open_at keep pending",
                  app._pending_focus is not None and app._pending_focus["id"] == "neg-1",
                  f"{app._pending_focus!r}")

            # 2. Same-job click on alpha row.
            alpha_row = table.get_row_index("alpha")
            await pilot.click(JobTree, offset=(4, 2 + alpha_row))
            await pilot.pause(0.1)
            check("same-job mouse click keeps pending",
                  app._pending_focus is not None and app._pending_focus["id"] == "neg-1",
                  f"{app._pending_focus!r}")

            # 3. Unrelated keys and geometry picks.
            pane.focus()
            await pilot.press("v")
            await pilot.pause(0.1)
            await pilot.press("v")
            await pilot.pause(0.1)
            await pilot.press("v")
            await pilot.pause(0.1)
            pane.set_selection((0,))
            check("unrelated keys and geometry picks keep pending",
                  app._pending_focus is not None and app._pending_focus["id"] == "neg-1",
                  f"{app._pending_focus!r}")

            # 4. Folder-only movement (cursor onto folder row, toggle fold).
            table.focus()
            folder_key = next(k.value for k in table.rows if jobtree.is_folder_key(k.value))
            folder_row = table.get_row_index(folder_key)
            steps = folder_row - table.cursor_coordinate.row
            for _ in range(abs(steps)):
                await pilot.press("down" if steps > 0 else "up")
                await pilot.pause(0.05)
            await pilot.press("enter")
            await pilot.pause(0.1)
            await pilot.press("enter")
            await pilot.pause(0.1)
            check("folder-only cursor movement and fold toggle keep pending",
                  app._pending_focus is not None and app._pending_focus["id"] == "neg-1",
                  f"{app._pending_focus!r}")

            # 5. Search that keeps the current job (alpha) selected.
            await pilot.press("/")
            await pilot.pause(0.05)
            search = app.query_one("#search", SearchField)
            search.value = "a"
            await pilot.pause(0.15)
            check("search keeping alpha selected keeps pending",
                  app.selected_label == "alpha"
                  and app._pending_focus is not None
                  and app._pending_focus["id"] == "neg-1",
                  f"sel={app.selected_label!r} pending={app._pending_focus!r}")
            await pilot.press("escape")
            await pilot.pause(0.1)

            # --- Positive cases: MUST cancel once ---
            # 1. Search that filters out alpha and switches selected job.
            plant_pending("pos-search")
            await pilot.press("/")
            await pilot.pause(0.05)
            search.value = "beta"
            await pilot.pause(0.15)
            check("search that changes selected job cancels pending focus",
                  app.selected_label == "beta" and app._pending_focus is None
                  and (steer.read_json(steer.view_path()) or {}).get("focus", {}).get("id")
                  == "pos-search",
                  f"sel={app.selected_label!r} pending={app._pending_focus!r}")
            await pilot.press("escape")
            await pilot.pause(0.1)

            # 2. Sort that moves selection to another job (top row alpha).
            plant_pending("pos-sort")
            table.focus()
            await pilot.press("a")
            await pilot.pause(0.15)
            check("sort that changes selected job cancels pending focus",
                  app.selected_label == "alpha" and app._pending_focus is None
                  and (steer.read_json(steer.view_path()) or {}).get("focus", {}).get("id")
                  == "pos-sort",
                  f"sel={app.selected_label!r} pending={app._pending_focus!r}")
            await pilot.press("escape")
            await pilot.pause(0.1)

            # 3. Keyboard arrow move to another job.
            plant_pending("pos-key")
            table.focus()
            beta_row = table.get_row_index("beta")
            steps = beta_row - table.cursor_coordinate.row
            for _ in range(abs(steps)):
                await pilot.press("down" if steps > 0 else "up")
                await pilot.pause(0.05)
            await pilot.pause(0.15)
            check("keyboard navigation to another job cancels pending focus",
                  app.selected_label == "beta" and app._pending_focus is None
                  and (steer.read_json(steer.view_path()) or {}).get("focus", {}).get("id")
                  == "pos-key",
                  f"sel={app.selected_label!r} pending={app._pending_focus!r}")

            # 4. Mouse click on another job row.
            plant_pending("pos-mouse")
            alpha_row = table.get_row_index("alpha")
            await pilot.click(JobTree, offset=(4, 2 + alpha_row))
            await pilot.pause(0.15)
            check("mouse click on another job cancels pending focus",
                  app.selected_label == "alpha" and app._pending_focus is None
                  and (steer.read_json(steer.view_path()) or {}).get("focus", {}).get("id")
                  == "pos-mouse",
                  f"sel={app.selected_label!r} pending={app._pending_focus!r}")

            # 5. Pressing `b` cancels even with no established back target.
            app._back = None
            plant_pending("pos-b")
            await pilot.press("b")
            await pilot.pause(0.15)
            b_receipt = (steer.read_json(steer.view_path()) or {}).get("focus") or {}
            check("pressing b with no prior back target still cancels pending focus",
                  app._pending_focus is None
                  and b_receipt.get("id") == "pos-b"
                  and b_receipt.get("ok") is False
                  and b_receipt.get("message") == focus_module.CANCELLED_MESSAGE,
                  f"pending={app._pending_focus!r} receipt={b_receipt!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "alpha")
            _water_job(root, "beta")
            _water_job(root, "sub/gamma")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved

async def _drive_active_scan_focus(root):
    import threading
    from chemchi.core import steer
    from chemchi.tui.app import MonitorApp

    hold_next = False
    held = threading.Event()
    release = threading.Event()
    app = MonitorApp(root, liveness="mtime", notify_mode="off")
    real_snapshot = app.probe.snapshot

    def gated_snapshot(paths):
        nonlocal hold_next
        if hold_next:
            hold_next = False
            held.set()
            release.wait(10)
        return real_snapshot(paths)

    async def hold_scan(pilot, label):
        nonlocal hold_next
        hold_next = True
        held.clear()
        release.clear()
        app.refresh_all()
        check(f"{label}: active scan holds in probe.snapshot",
              await _until(held.is_set, 5, pilot), "")

    def view_doc():
        return steer.read_json(steer.view_path()) or {}

    def receipt():
        doc = view_doc().get("focus")
        return doc if isinstance(doc, dict) else {}

    def claimed():
        return not steer.focus_path(os.getpid()).exists()

    app.probe.snapshot = gated_snapshot
    try:
        async with app.run_test(size=(180, 50)) as pilot:
            check("TUI finishes initial scan",
                  await _until(lambda: view_doc().get("scanning") is False
                               and app.selected_label is not None, 5, pilot),
                  f"view={view_doc()!r} sel={app.selected_label!r}")

            await hold_scan(pilot, "first")
            _water_job(root, "partners/bnoh")
            req1 = steer.write_focus(view_doc(), (root / "partners/bnoh/job.inp").resolve())
            check("TUI claims new draft focus while active scan is held",
                  await _until(claimed, 3, pilot), "")
            release.set()
            check("after active scan finishes, rediscovery runs and shows partners/bnoh",
                  await _until(lambda: app.selected_label == "partners/bnoh"
                               and receipt().get("id") == req1
                               and receipt().get("ok") is True, 3, pilot),
                  f"sel={app.selected_label!r} view={view_doc()!r}")

            await hold_scan(pilot, "second")
            _water_job(root, "partners/new2")
            new2_inp = (root / "partners/new2/job.inp").resolve()
            hpp_inp = (root / "partners/hpp/job.inp").resolve()
            steer.write_focus(view_doc(), new2_inp)
            check("TUI claims draft auto-focus while second scan is held",
                  await _until(claimed, 3, pilot), "")
            req_beside = steer.write_focus(
                view_doc(), new2_inp, beside={"file": str(hpp_inp), "atoms": []})
            # While the scan is held, no receipt is published yet; checking that
            # the second focus file is claimed verifies it superseded the pending
            # agent focus instead of blocking behind it.
            check("newer focus --beside supersedes pending agent focus immediately",
                  await _until(claimed, 3, pilot), "")
            release.set()
            check("focus --beside completes cleanly with pair receipt after active scan",
                  await _until(lambda: app.selected_label == "partners/new2"
                               and receipt().get("id") == req_beside
                               and receipt().get("ok") is True
                               and receipt().get("beside") == "partners/hpp", 3, pilot),
                  f"sel={app.selected_label!r} view={view_doc()!r}")
    finally:
        release.set()


def test_new_focus_and_immediate_beside_focus_survive_an_active_scan():
    print("\nnew auto-focus and immediate focus --beside survive an active scan without dropping")
    import asyncio
    import tempfile
    from pathlib import Path

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "alpha")
            _water_job(root, "partners/hpp")
            asyncio.run(_drive_active_scan_focus(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


BLACK_BOX_TESTS = []

SLOW_TESTS = []

TESTS = [
    "test_the_status_line_carries_each_notice_and_no_toast",
    "test_a_maximized_pane_carries_the_status_line",
    "test_notifications_are_off_by_default",
    "test_a_waiting_focus_wins_over_the_opening",
    "test_view_and_focus_work_during_a_held_first_pass",
    "test_user_selection_cancels_a_pending_draft_focus",
    "test_user_mouse_selection_cancels_agent_focus_with_a_receipt",
    "test_cancelled_pair_focus_releases_only_pending_retention",
    "test_focus_receipts_do_not_wait_for_a_render",
    "test_focus_cancellation_distinguishes_user_and_internal_selection",
    "test_notifications_reach_the_terminal_through_tmux",
    "test_the_view_document_publishes_the_geometry_energy",
    "test_the_view_document_publishes_null_for_an_unknown_energy",
    "test_view_text_ignores_the_geometry_energy_keys",
    "test_the_geometry_title_names_the_view_only",
    "test_the_pair_view_draws_markup_like_labels_as_written",
    "test_a_markup_like_root_path_draws_as_written_on_the_status_line",
    "test_view_names_the_geometry_its_numbers_belong_to",
    "test_view_hands_over_an_edit",
    "test_view_prints_an_older_documents_draft_as_before",
    "test_view_shows_a_pending_qm_change",
    "test_focus_waits_for_the_tui_to_take_it",
    "test_the_tui_takes_the_agents_focus",
    "test_the_view_document_lists_every_pending_edit",
    "test_focus_and_view_carry_a_group",
    "test_view_offers_the_selection_as_a_region",
    "test_view_hands_over_a_build",
    "test_focus_beside_shows_the_pair_in_one_view",
    "test_focus_beside_refuses_bad_requests_before_the_tui",
    "test_focus_beside_needs_the_tuis_echo",
    "test_the_pair_view_is_read_only_apart_from_the_picks",
    "test_the_pair_view_leaves_on_every_way_it_should",
    "test_the_pair_view_keeps_pending_work_and_the_snapshot",
    "test_view_prints_the_pair",
    "test_the_pair_view_s_names_each_atom_with_its_molecule",
    "test_a_click_in_the_pair_view_picks_the_atoms_own_job_and_number",
    "test_the_pair_view_picks_in_order_and_bounds_the_fifth_pick",
    "test_the_pair_view_measures_only_within_one_molecule",
    "test_back_after_a_pair_view_names_atoms_of_the_job_it_shows",
    "test_new_focus_and_immediate_beside_focus_survive_an_active_scan",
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
