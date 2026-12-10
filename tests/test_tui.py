"""The TUI application and pane: opening, keys, themes, pop-ups,
scrolling, edits, drafts and the messages it leaves for an agent."""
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
    CREST_CONFORMERS_MORE_XYZ,
    CREST_CONFORMERS_XYZ,
    CREST_DONE_LOG,
    CREST_KILLED_LOG,
    CREST_RUNNING_LOG,
    DONE,
    MODE_FREQS,
    MODE_VECTORS,
    WATER_XYZ,
    _CONVERGED,
    _ERROR_OUT,
    _OPT_FREQ,
    _Tree,
    _age_tree,
    liveness_file,
    _cursor_row_key,
    _freqs,
    _held_first_pass,
    _input_job,
    _multi_guest_docker_job,
    _normal_modes,
    _open_folders,
    _opt,
    _select,
    _settle,
    _skill_home,
    _skill_version_line,
    _stamp,
    _summary_text,
    _until,
    _wait_for_jobs,
    _water_job,
    _water_pair,
    _write_installed_skill,
    docker_job,
    irc_tree,
    run_json,
    run_chemchi,
)
import os
import subprocess
import sys
import tempfile
import textwrap

def test_the_tui_saves_its_cache_early():  # noqa: PLR0915
    print("\nthe TUI saves the cache after its first full scan, at exit and on SIGHUP")
    import asyncio
    import json
    import time as _time
    from pathlib import Path

    from chemchi.core import cache

    script = textwrap.dedent("""
        import asyncio, os, signal, sys, time
        from pathlib import Path

        from chemchi.tui.app import MonitorApp


        async def main(root):
            app = MonitorApp(Path(root), liveness="mtime",
                             notify_mode="off")
            async with app.run_test(size=(120, 40)) as pilot:
                deadline = time.monotonic() + 10
                while not (app.jobs and all(job.parsed for job in app.jobs)) \\
                        and time.monotonic() < deadline:
                    await pilot.pause(0.05)
                os.kill(os.getpid(), signal.SIGHUP)
                await asyncio.sleep(1)
            print("exited", flush=True)


        asyncio.run(main(sys.argv[1]))
    """)

    saved = os.environ.get("XDG_CACHE_HOME")
    with tempfile.TemporaryDirectory(prefix="chemchi_tui_cache_") as tmp:
        base = Path(tmp)
        os.environ["XDG_CACHE_HOME"] = str(base / "cache")
        try:
            root = base / "tree"
            root.mkdir()
            water = _water_job(root)
            out = water / "job.out"

            async def drive():
                from chemchi.tui.app import MonitorApp

                app = MonitorApp(root, liveness="mtime", notify_mode="off")
                async with app.run_test(size=(120, 40)) as pilot:
                    deadline = _time.monotonic() + 5
                    while not (app.jobs and all(job.status_known for job in app.jobs)) \
                            and _time.monotonic() < deadline:
                        await pilot.pause(0.05)
                    # The first full scan writes the entry itself: neither the
                    # 60 s timer nor unmount is needed for it.
                    job = app.jobs[0]
                    entry = cache.entry_path(job.state.log_path())
                    deadline = _time.monotonic() + 5
                    while not entry.exists() and _time.monotonic() < deadline:
                        await pilot.pause(0.05)
                    check("the cache entry is written while the app still runs",
                          entry.exists(), f"{entry}")

                    # A terminal job is not re-read until a rediscovery, so
                    # `r` forces the scan that reads the appended newline; the
                    # unmount save must then write that offset.
                    with open(out, "a") as f:
                        f.write("\n")
                    size = out.stat().st_size
                    await pilot.press("r")
                    deadline = _time.monotonic() + 10
                    while job.state.offset != size and _time.monotonic() < deadline:
                        await pilot.pause(0.05)
                    check("the forced scan reads the appended newline",
                          job.state.offset == size, f"{job.state.offset} != {size}")
                document = json.loads(cache.entry_path(out).read_text())
                cached = cache._decode(document["record"])
                check("leaving the TUI writes the cache with the offset it read to",
                      cached.offset == size, f"{cached.offset} != {size}")

            asyncio.run(drive())

            env = {
                **os.environ,
                "HERDR_ENV": "0",
                "XDG_CACHE_HOME": str(base / "sub_cache"),
                "XDG_STATE_HOME": str(base / "sub_state"),
                "XDG_CONFIG_HOME": str(base / "sub_config"),
            }
            done = subprocess.run(
                [sys.executable, "-c", script, str(root)],
                capture_output=True, text=True, timeout=60, env=env, cwd=HERE)
            check("a SIGHUP is handled and the process exits cleanly",
                  done.returncode == 0 and "exited" in done.stdout,
                  f"rc={done.returncode} out={done.stdout[-200:]!r} err={done.stderr[-300:]!r}")
            os.environ["XDG_CACHE_HOME"] = str(base / "sub_cache")
            sub_entry = cache.entry_path(out)
            os.environ["XDG_CACHE_HOME"] = str(base / "cache")
            check("and the process left the cache entry behind",
                  sub_entry.exists(), f"{sub_entry}")
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_the_tui_starts_from_the_cache():
    print("\nthe TUI's first scan resumes each job from its cache entry, not from byte 0")
    import asyncio
    import time as _time
    from pathlib import Path

    from chemchi.core import cache
    from chemchi.core.dispatch import new_parser
    from chemchi.core.parser import update_job

    saved = os.environ.get("XDG_CACHE_HOME")
    with tempfile.TemporaryDirectory(prefix="chemchi_tui_restore_") as tmp:
        base = Path(tmp)
        os.environ["XDG_CACHE_HOME"] = str(base / "cache")
        try:
            root = base / "tree"
            root.mkdir()
            water = _water_job(root)
            # A valid entry for the whole output, marked with a cycle count the
            # output cannot produce: a job that shows it was restored, one that
            # shows the output's own two cycles was parsed again from zero --
            # on a real tree, minutes of a busy scan thread at every start.
            parser = new_parser(water)
            update_job(parser)
            state = parser.state
            check("the parsed fixture has its own two cycles", state.cycle == 2, f"{state.cycle}")
            state.cycle = 99
            check("and its entry is written", cache.save(parser))

            async def drive():
                from chemchi.tui.app import MonitorApp

                app = MonitorApp(root, liveness="mtime", notify_mode="off")
                async with app.run_test(size=(120, 40)) as pilot:
                    deadline = _time.monotonic() + 5
                    while not (app.jobs and all(job.status_known for job in app.jobs)) \
                            and _time.monotonic() < deadline:
                        await pilot.pause(0.05)
                    job = app.jobs[0]
                    check("the TUI resumes the job from its cache entry",
                          job.parsed and job.state.cycle == 99,
                          f"parsed={job.parsed} cycle={job.state.cycle}")

            asyncio.run(drive())
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_the_tui_runs_headless():  # noqa: PLR0915
    print("\nthe TUI, headless: selection, maximize, refresh, a new job, an event")
    import asyncio
    import io
    import time as _time

    from rich.console import Console

    from chemchi.tui.app import MonitorApp

    async def drive(t, hook_file):  # noqa: PLR0915
        # The `i` checks need a job whose `NORMAL MODES` block holds an
        # imaginary mode; the tree's own frequency jobs carry none (and
        # adding one to the tree would change ls's row count).
        mode_dir = t.root / "mode_ts"
        mode_dir.mkdir()
        (mode_dir / "job.inp").write_text(_OPT_FREQ)
        vectors = {0: [0.1, 0.0, 0.0, 0.0, -0.2, 0.0, 0.0, 0.0, 0.3]}
        vectors.update({i: [0.0] * 9 for i in range(1, 9)})
        (mode_dir / "job.out").write_text(
            _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
            + _freqs([-100.0, 10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0])
            + _normal_modes(vectors) + DONE + "\n")
        app = MonitorApp(t.root, liveness="test", notify_mode="off",
                         on_event=f'echo "$CHEMCHI_JOB $CHEMCHI_STATUS" >> "{hook_file}"')
        async with app.run_test(size=(180, 50)) as pilot:
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await pilot.press("down")
            await pilot.pause(0.3)
            label = app.selected_label
            job = app.selected_job()
            # The summary is a Rich renderable: render the Group the
            # widget actually holds. `Static.render()` would give its repr,
            # and the app's cache only the markup from before the update.
            buf = io.StringIO()
            Console(width=80, file=buf).print(app.query_one("#summary").content)
            summary = buf.getvalue()
            check("the geometry pane names the job, the summary its status",
                  label in app.query_one("#geometry").border_subtitle
                  and job.status.value in summary, summary[:200])
            await pilot.press("m")
            await pilot.pause(0.1)
            check("m maximizes the geometry", app.maximized)
            await pilot.press("m")
            geometry = app.query_one("#geometry")
            geometry.focus()
            check("the atom labels are off when the pane opens",
                  geometry.show_labels is False, f"{geometry.show_labels}")
            await pilot.press("l")
            await pilot.pause(0.2)
            check("l on the geometry pane turns the atom labels on", geometry.show_labels is True)
            await pilot.press("l")
            await pilot.pause(0.2)
            await pilot.press("v")
            await pilot.pause(0.2)
            check("v cycles the text pane to vdW, and the title says so",
                  geometry.representation == "vdw" and "vdW" in geometry.border_title,
                  f"{geometry.representation} {geometry.border_title!r}")
            await pilot.press("v")
            await pilot.pause(0.2)
            check("then to wireframe",
                  geometry.representation == "wireframe"
                  and "wireframe" in geometry.border_title, geometry.representation)
            await pilot.press("v")
            await pilot.pause(0.2)
            check("and again wraps back to CPK",
                  geometry.representation == "cpk", geometry.representation)
            hydrogens = geometry._show_hydrogens()
            await pilot.press("h")
            await pilot.pause(0.2)
            check("h flips the hydrogen flag", geometry._show_hydrogens() is not hydrogens)

            # `i` cycles the imaginary modes: on with the title naming the
            # mode, off again, and nothing at all on a job with no Hessian.
            mode_job = next(j for j in app.jobs if j.label == "mode_ts")
            app._select_label(mode_job.label)
            deadline = _time.monotonic() + 2
            while geometry.session.job is not mode_job and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await pilot.press("i")
            await pilot.pause(0.2)
            check("i starts the imaginary mode and the title names it",
                  geometry.mode_index == 0 and "cm-1" in geometry.border_title,
                  f"{geometry.mode_index} {geometry.border_title!r}")
            await pilot.press("i")
            await pilot.pause(0.2)
            check("and i again turns it off, title and all",
                  geometry.mode_index is None and "cm-1" not in geometry.border_title,
                  f"{geometry.mode_index} {geometry.border_title!r}")
            no_freq = next(j for j in app.jobs if j.label == "opt_maxiter")
            app._select_label(no_freq.label)
            deadline = _time.monotonic() + 2
            while geometry.session.job is not no_freq and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await pilot.press("i")
            await pilot.pause(0.2)
            check("i on a job with no frequencies changes nothing",
                  geometry.mode_index is None, f"{geometry.mode_index}")

            await pilot.press("x")
            await pilot.pause(0.2)
            check("x turns see-through on, and the title says so",
                  geometry.see_through is True and "see-through" in geometry.border_title,
                  f"{geometry.see_through} {geometry.border_title!r}")
            await pilot.press("x")
            await pilot.pause(0.2)
            check("and x again turns it off, title and all",
                  geometry.see_through is False and "see-through" not in geometry.border_title,
                  f"{geometry.see_through} {geometry.border_title!r}")

            await pilot.press("up")
            await pilot.pause(0.1)
            moved = (geometry.elev, geometry.azim)
            await pilot.press("0")
            await pilot.pause(0.1)
            check("0 resets the camera after a rotation",
                  moved != (20.0, -60.0) and geometry.elev == 20.0 and geometry.azim == -60.0
                  and geometry.zoom == 1.0 and geometry.pan == (0.0, 0.0, 0.0),
                  f"{moved} -> {(geometry.elev, geometry.azim, geometry.zoom, geometry.pan)}")
            await pilot.press("o")
            await pilot.pause(0.4)
            check("o rocks: view()'s azim moves while the stored azim does not",
                  geometry._rock_timer is not None and geometry.view().azim != geometry.azim
                  and geometry.azim == -60.0,
                  f"{geometry.view().azim} vs {geometry.azim}")
            offset = geometry.view().azim
            await pilot.pause(0.2)
            check("and the offset keeps changing", geometry.view().azim != offset)
            await pilot.press("o")
            await pilot.pause(0.1)
            check("o again stops rocking and clears the offset",
                  geometry._rock_timer is None and geometry._rock_offset == 0.0)
            app.query_one("#job_table").focus()

            new = t.root / "submitted_later"
            new.mkdir()
            (new / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\n*\n")
            with open(t.dirs["scan_running"] / "job.out", "a") as f:
                f.write(DONE + "\n")
            t.live(set())
            await pilot.press("r")
            deadline = _time.monotonic() + 5
            while _time.monotonic() < deadline and not (
                    any(j.label == "submitted_later" for j in app.jobs) and hook_file.exists()):
                await pilot.pause(0.1)
            check("r finds a job submitted after launch",
                  any(j.label == "submitted_later" for j in app.jobs))
            fired = hook_file.read_text() if hook_file.exists() else ""
            check("and a job finishing runs the --on-event hook with its environment",
                  "scan_running finished" in fired, repr(fired))

    started = _time.monotonic()
    with _Tree() as t:
        asyncio.run(drive(t, t.root.parent / "hook.log"))
    elapsed = _time.monotonic() - started
    check("in under 10 s", elapsed < 10, f"{elapsed:.1f} s")


def test_the_tui_scrubs_a_path():
    print("\nthe TUI charts the IRC path, and left/right/end scrub the geometry pane")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            title = lambda: app.query_one("#geometry").border_title
            check("the chart is the IRC path, one dot per point",
                  chart._mode == "irc" and len(chart._points) == 6,
                  f"{chart._mode} {len(chart._points)}")
            check("while following, the geometry pane is on the TS",
                  title().endswith("· IRC TS · -100.000000 Eh · "
                                   "+0.0 kJ/mol from the TS"), title())
            chart.focus()
            await pilot.press("right")
            await pilot.pause(0.2)
            check("right walks the pane forward along the path",
                  title().endswith("· IRC forward 0 · -100.001594 Eh · "
                                   "-4.2 kJ/mol from the TS"), title())
            await pilot.press("left")
            await pilot.press("left")
            await pilot.pause(0.2)
            check("left walks it back",
                  title().endswith("· IRC backward 0 · -100.000797 Eh · "
                                   "-2.1 kJ/mol from the TS"), title())
            await pilot.press("end")
            await pilot.pause(0.2)
            check("end follows the focus again, which is the TS",
                  title().endswith("· IRC TS · -100.000000 Eh · "
                                   "+0.0 kJ/mol from the TS"), title())

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        irc_tree(root / "irc")
        asyncio.run(drive(root))


def test_the_tui_cycles_real_modes():
    print("\nthe TUI's n cycles the real modes, lowest frequency first; i keeps the imaginary ones")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import InputPanel, MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and geometry.session.job is app.jobs[0]) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            geometry.focus()
            title = lambda: geometry.border_title

            await pilot.press("I")
            await pilot.pause(0.2)
            check("I no longer cycles the real modes: it opens the input pop-up "
                  "over the geometry pane, and n is the modes' key",
                  isinstance(app.screen, InputPanel) and geometry.mode_index is None,
                  f"{type(app.screen).__name__} {geometry.mode_index} {title()!r}")
            await pilot.press("I")
            await pilot.pause(0.2)

            await pilot.press("n")
            await pilot.pause(0.2)
            check("n starts the real cycle at its lowest mode and the title names it",
                  geometry.mode_index == 5 and "mode 5 50.0 cm-1 (real 1/5)" in title(),
                  f"{geometry.mode_index} {title()!r}")
            await pilot.press("n")
            await pilot.pause(0.2)
            check("n steps on to the next real mode and counts the position",
                  geometry.mode_index == 4 and "(real 2/5)" in title(),
                  f"{geometry.mode_index} {title()!r}")
            await pilot.press("i")
            await pilot.pause(0.2)
            check("i on a real mode starts the imaginary cycle at its first",
                  geometry.mode_index == 3 and "mode 3 -150.0 cm-1 (1/1)" in title(),
                  f"{geometry.mode_index} {title()!r}")
            await pilot.press("n")
            await pilot.pause(0.2)
            check("n on an imaginary mode starts the real cycle at its lowest again",
                  geometry.mode_index == 5, f"{geometry.mode_index} {title()!r}")
            for _ in range(4):
                await pilot.press("n")
                await pilot.pause(0.2)
            check("the real cycle reaches the highest mode and says so",
                  geometry.mode_index == 8 and "mode 8 400.0 cm-1 (real 5/5)" in title(),
                  f"{geometry.mode_index} {title()!r}")
            await pilot.press("n")
            await pilot.pause(0.2)
            check("and n past the last turns the animation off, title and all",
                  geometry.mode_index is None and "cm-1" not in title(),
                  f"{geometry.mode_index} {title()!r}")

            await pilot.press("n")
            geometry._mode_s = 1.0
            drawn = geometry._apply_mode(list(app.selected_job().state.atoms),
                                         app.selected_job())
            rounded = lambda atom: (atom[0], round(atom[1], 6), round(atom[2], 6),
                                    round(atom[3], 6))
            check("the real mode displaces the cycle-2 geometry at full amplitude",
                  rounded(drawn[0]) == ("O", 0.2, 0.0, 0.2)
                  and rounded(drawn[1]) == ("H", 1.31, 0.0, 0.0),
                  f"{drawn[:2]}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job_dir = root / "modes_all"
        job_dir.mkdir()
        (job_dir / "job.inp").write_text(_OPT_FREQ)
        (job_dir / "job.out").write_text(
            _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
            + _freqs(MODE_FREQS) + _normal_modes(MODE_VECTORS) + DONE + "\n")
        asyncio.run(drive(root))


def test_the_tui_selects_atoms_by_number():  # noqa: PLR0915
    print("\nthe TUI's s picks atoms by number and the geometry title measures them")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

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
            title = lambda: geometry.border_title

            await pilot.press("s")
            await pilot.press(*"1 0 2")
            await pilot.press("enter")
            await pilot.pause(0.2)
            check("s and the numbers select the three atoms and the title measures them",
                  geometry.session.selection == (1, 0, 2) and "angle 1-0-2: 104.5°" in title(),
                  f"{geometry.session.selection} {title()!r}")

            chart = app.query_one("#chart")
            chart.focus()
            await pilot.press("left")
            await pilot.pause(0.2)
            check("scrubbing the chart keeps the selection and measures it there",
                  "cycle 1" in title() and "angle 1-0-2: 104.5°" in title()
                  and geometry.session.selection == (1, 0, 2),
                  f"{geometry.session.selection} {title()!r}")

            geometry.focus()
            await pilot.press("s")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press("7")
            await pilot.press("enter")
            await pilot.pause(0.2)
            check("an atom number the geometry does not have is refused, changing nothing",
                  geometry.session.selection == (1, 0, 2),
                  f"{geometry.session.selection} {title()!r}")

            await pilot.press("s")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press("enter")
            await pilot.pause(0.2)
            check("an empty entry clears the selection and the title",
                  geometry.session.selection == () and "angle" not in title(),
                  f"{geometry.session.selection} {title()!r}")

            await pilot.press("s")
            await pilot.press(*"0 1")
            await pilot.press("enter")
            await pilot.pause(0.2)
            check("two atoms give the distance in the title",
                  "distance 0-1: 0.960 Å" in title(), f"{title()!r}")

            app.query_one("#job_table").focus()
            # The tree opens on the first job (water); water2's folder starts
            # closed, so open it and step onto its file row.
            await pilot.press("down", "down")
            await pilot.press("l")
            await pilot.pause(0.2)
            await pilot.press("down")
            await pilot.pause(0.4)
            check("moving to another job clears the selection",
                  app.selected_label == "water2" and geometry.session.selection == (),
                  f"{app.selected_label} {geometry.session.selection}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_pair(root)
        asyncio.run(drive(root))


def test_the_tui_searches_the_job_list():  # noqa: PLR0915
    print("\n/ focuses a search field that filters the job list live to a flat "
          "list, and esc clears it (search)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    async def drive(root):
        from chemchi.core import steer

        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")
            field = app.query_one("#search")
            geometry = app.query_one("#geometry")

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
            published = lambda: (steer.read_json(steer.view_path()) or {}).get("job") or {}

            check("a one-line search field with a placeholder sits above the table",
                  field is not None and app.focused is table
                  and field.placeholder == "search label or file"
                  and field.region.height == 1 and field.region.y < table.region.y,
                  f"{field.placeholder!r} {field.region} {table.region} {app.focused}")

            app._select_label("gamma/scan")
            await pilot.pause(0.2)
            tree = keys()
            check("before searching the pane is the folder tree with the job selected",
                  any(k.startswith("dir:") for k in tree)
                  and app.selected_label == "gamma/scan",
                  f"{tree} {app.selected_label!r}")

            await pilot.press("slash")
            await pilot.pause(0.2)
            check("/ focuses the search field", app.focused is field, f"{app.focused}")

            await pilot.press(*"mopt")
            await pilot.pause(0.3)
            check("typing filters live, without enter, to a flat list of full labels",
                  keys() == ["beta/mol_opt"]
                  and str(table.get_cell("beta/mol_opt", "job")) == "beta/mol_opt",
                  f"{keys()}")

            check("the selected job was filtered out, so the first row is selected "
                  "and the summary and geometry panes follow it",
                  app.selected_label == "beta/mol_opt"
                  and geometry.border_subtitle == "beta/mol_opt"
                  and published().get("label") == "beta/mol_opt",
                  f"{app.selected_label!r} {geometry.border_subtitle!r} {published()}")

            await pilot.press("escape")
            await pilot.pause(0.3)
            check("escape clears the query, returns focus to the table and restores the tree",
                  app.focused is table and field.value == ""
                  and keys() == tree and app.selected_label == "beta/mol_opt",
                  f"{app.focused} {field.value!r} {keys()} {app.selected_label!r}")

            app._select_label("beta/mol_opt")
            await pilot.pause(0.2)
            await pilot.press("slash")
            await pilot.press(*"opt")
            await pilot.pause(0.3)
            rows = keys()
            check("a selected job that matches the query stays selected, not the first match",
                  "alpha/opt" in rows and "beta/mol_opt" in rows
                  and app.selected_label == "beta/mol_opt",
                  f"{rows} {app.selected_label!r}")

            code, out, err = run_chemchi(
                ["--root", str(root), "--liveness", "mtime", "--no-cache",
                 "focus", "gamma/scan", "--timeout", "0"])
            check("an agent's focus still finds and shows its job while a query is active",
                  code == 0 and await until(
                      lambda: app.selected_label == "gamma/scan"
                      and field.value == "" and "gamma/scan" in keys()
                      and geometry.border_subtitle == "gamma/scan", 3),
                  f"{code} {app.selected_label!r} {field.value!r} {keys()} "
                  f"{geometry.border_subtitle!r} {out!r} {err!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "alpha/opt")
            _water_job(root, "beta/mol_opt")
            _water_job(root, "gamma/scan")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_sorts_the_job_list():  # noqa: PLR0915
    print("\nclicking a column header sorts the flat list by status or label, "
          "reverses, returns to the tree, and esc leaves sort mode (sort)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import KeysPanel, MonitorApp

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
            field = app.query_one("#search")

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
            # written into a label but never redrawn must fail these checks
            # (sort).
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
            check("the pane starts as the folder tree",
                  any(k.startswith("dir:") for k in tree), f"{tree}")

            await click_header(1)  # the status column
            status_order = ["run_b", "quiet", "failed", "opt", "todo"]
            check("clicking the status header sorts needs-a-look first as a flat "
                  "list, ties by label, and marks the header",
                  keys() == status_order
                  and not any(k.startswith("dir:") for k in keys())
                  and "status▲" in header()
                  and "job▲" not in header() and "job▼" not in header(),
                  f"{keys()} {header()!r}")

            check("starting the sort selects the first row, and the panes follow it",
                  app.selected_label == "run_b"
                  and table.cursor_coordinate.row == 0
                  and str(table.get_cell("run_b", "job")) == "run_b"
                  and app.query_one("#geometry").border_subtitle == "run_b",
                  f"{app.selected_label!r} {table.cursor_coordinate.row} "
                  f"{app.query_one('#geometry').border_subtitle!r}")

            await click_header(1)
            check("a second click reverses the order, the marker, and selects "
                  "the new first row",
                  keys() == list(reversed(status_order))
                  and "status▼" in header()
                  and table.cursor_coordinate.row == 0
                  and app.selected_label == "todo",
                  f"{keys()} {header()!r} "
                  f"{table.cursor_coordinate.row} {app.selected_label!r}")

            await click_header(1)
            check("a third click returns to the tree and keeps the current selection",
                  keys() == tree
                  and "▲" not in header() and "▼" not in header()
                  and app.selected_label == "todo",
                  f"{keys()} {header()!r} "
                  f"{app.selected_label!r}")

            await click_header(0)  # the job column
            check("clicking the job header sorts the flat list A to Z by label",
                  keys() == sorted(status_order)
                  and not any(k.startswith("dir:") for k in keys())
                  and "job▲" in header() and "status▲" not in header(),
                  f"{keys()} {header()!r}")

            # Search and sort are independent in both directions. A status
            # sort puts quiet before failed, while the entries' own order puts
            # failed first.
            await click_header(1)
            await pilot.press("slash")
            await pilot.press(*"e")
            await pilot.pause(0.3)
            check("a query filters the sorted list, reordered by the sort",
                  keys() == ["quiet", "failed"] and app.sort_column == "status"
                  and "status▲" in header(),
                  f"{keys()} {app.sort_column!r} {field.value!r} "
                  f"{app.search_query!r} {app.focused}")

            await pilot.press("escape")
            await pilot.pause(0.3)
            check("escape in the search field clears the query but keeps the sort",
                  field.value == "" and app.sort_column == "status"
                  and keys() == status_order and app.focused is table,
                  f"{field.value!r} {app.sort_column!r} {keys()} {app.focused}")

            await pilot.press("slash")
            await pilot.press(*"e")
            await pilot.pause(0.3)
            table.focus()
            await pilot.pause(0.1)
            await pilot.press("escape")
            await pilot.pause(0.3)
            check("escape on the table leaves the sort but keeps the query",
                  app.sort_column is None and app.search_query == "e"
                  and "▲" not in header() and "▼" not in header()
                  and keys() == ["failed", "quiet"],
                  f"{app.sort_column!r} {app.search_query!r} {keys()} {header()!r}")

            await pilot.press("slash")
            await pilot.press("escape")
            await pilot.pause(0.3)
            check("clearing the query returns to the tree",
                  field.value == "" and app.search_query == ""
                  and keys() == tree,
                  f"{field.value!r} {app.search_query!r} {keys()}")

            await pilot.press("question_mark")
            deadline = _time.monotonic() + 2
            while not isinstance(app.screen, KeysPanel) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            text = "\n".join(str(widget.content) for widget in app.screen.query("Static"))
            check("the ? panel's jobs group lists the sort and table-esc keys",
                  "s a" in text and "job status" not in text
                  and "sort" in text and "leave sort" in text,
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


def test_the_tui_sort_starts_at_the_top():  # noqa: PLR0915
    print("\nstarting a sort moves the cursor to row 0, scrolls the view to the "
          "top and follows that row's job; search and leaving the sort keep "
          "the job selected (sort)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    def _partial(root, name, text):
        d = root / name
        d.mkdir(parents=True)
        (d / "job.inp").write_text(_OPT_FREQ)
        out = d / "job.out"
        out.write_text(text)
        return out

    async def drive(root):
        from chemchi.core import steer

        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(120, 40)) as pilot:
            table = app.query_one("#job_table")
            field = app.query_one("#search")
            geometry = app.query_one("#geometry")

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
            published = lambda: (steer.read_json(steer.view_path()) or {}).get("job") or {}

            # Scroll the open tree away from its top, so the sort's jump back
            # to the top is observable.
            for _ in range(30):
                await pilot.press("down")
            await pilot.pause(0.2)
            check("the tree is scrolled away from the top before the sort",
                  table.cursor_coordinate.row > 0 and table.scroll_offset.y > 0,
                  f"row={table.cursor_coordinate.row} scroll={table.scroll_offset.y}")

            await pilot.press("s")
            await pilot.pause(0.3)
            check("starting a status sort puts the cursor on row 0, scrolls the "
                  "view to the top, and selects the running job the sort ranks first",
                  app.sort_column == "status" and not app.sort_reverse
                  and keys()[0] == "zz_run"
                  and table.cursor_coordinate.row == 0
                  and table.scroll_offset.y == 0
                  and app.selected_label == "zz_run",
                  f"{app.sort_column!r} {app.sort_reverse} {keys()[:3]} "
                  f"row={table.cursor_coordinate.row} scroll={table.scroll_offset.y} "
                  f"{app.selected_label!r}")

            check("the summary and geometry follow the job at the top",
                  app.selected_job() is not None
                  and app.selected_job().label == "zz_run"
                  and geometry.border_subtitle == "zz_run"
                  and published().get("label") == "zz_run",
                  f"{app.selected_job()} {geometry.border_subtitle!r} {published()}")

            # A person moving down the sorted list, then searching: the job
            # they picked stays selected through the search and its clearing.
            for _ in range(6):
                await pilot.press("down")
            await pilot.pause(0.2)
            check("moving down the sorted list selects a later job",
                  table.cursor_coordinate.row == 6 and app.selected_label == "j05",
                  f"{table.cursor_coordinate.row} {app.selected_label!r}")

            await pilot.press("slash")
            await pilot.press("j", "0")
            await pilot.pause(0.3)
            check("a search over the sorted list keeps the job, not the matched top row",
                  keys() == ([f"j{i:02d}" for i in range(10)]
                             + ["j10", "j20", "j30"])
                  and app.search_query == "j0"
                  and table.cursor_coordinate.row == 5
                  and app.selected_label == "j05",
                  f"{keys()} {app.search_query!r} "
                  f"{table.cursor_coordinate.row} {app.selected_label!r}")

            await pilot.press("escape")
            await pilot.pause(0.3)
            check("clearing the search keeps the sort and the selected job",
                  field.value == "" and app.search_query == ""
                  and app.sort_column == "status" and app.sort_reverse is False
                  and table.cursor_coordinate.row == 6
                  and app.selected_label == "j05",
                  f"{field.value!r} {app.sort_column!r} {table.cursor_coordinate.row} "
                  f"{app.selected_label!r}")

            await pilot.press("escape")
            await pilot.pause(0.3)
            check("leaving the sort returns to the tree and keeps the selected job: "
                  "the cursor rests on the folder that hides it",
                  app.sort_column is None
                  and any(k.startswith("dir:") for k in keys())
                  and app.selected_label == "j05"
                  and table.coordinate_to_cell_key(
                      table.cursor_coordinate).row_key.value == "dir:j05"
                  and geometry.border_subtitle == "j05",
                  f"{app.sort_column!r} {keys()[:3]} {app.selected_label!r} "
                  f"{geometry.border_subtitle!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            for i in range(39):
                _water_job(root, f"j{i:02d}")  # finished, tie-broken by label
            _partial(root, "zz_run", _opt(2, [-80.0, -80.1]))  # fresh: running
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_warns_on_every_start_unless_silenced():
    print("\n#136: the TUI warns on every start and stays silent when asked")
    import asyncio
    import tempfile
    from pathlib import Path

    from chemchi.cli import build_parser
    from chemchi.cli.commands import tui as tui_command
    from chemchi.tui.app import MonitorApp

    async def drive(root, silenced=False):
        if silenced:
            os.environ["CHEMCHI_NO_SKILL_CHECK"] = "1"
        files = tui_command.skill_files(build_parser().parse_args(["tui"]))
        app = MonitorApp(root, liveness="mtime", notify_mode="off", skill_files=files)
        async with app.run_test(size=(180, 50)) as pilot:
            await pilot.pause(0.15)
            return app.query_one("#job_table").border_subtitle or ""

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        home = base / "home"
        home.mkdir()
        root = home / "tree"
        root.mkdir()
        _water_job(root, "water")
        _write_installed_skill(home / ".claude" / "skills" / "chemchi", version="0.0.1")
        line = _skill_version_line("~/.claude/skills/chemchi", "0.0.1")
        with _skill_home(home, base / "state"):
            first = asyncio.run(drive(root))
            second = asyncio.run(drive(root))
            silenced = asyncio.run(drive(root, silenced=True))
        check("two starts in a row both show the line",
              line in first and line in second, f"{first!r} {second!r}")
        check("CHEMCHI_NO_SKILL_CHECK=1 shows nothing and leaves the root",
              silenced == str(root.resolve()), silenced)


def test_the_tui_opens_the_selected_jobs_input():  # noqa: PLR0915
    print("\nI opens the selected job's input in the shared frame; I and esc close it (#232)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import InputPanel, MonitorApp

    opt_inp = "! B97-3c Opt\n%maxcore 2000\n* xyz 0 1\nO 0 0 0\nH 0.96 0 0\nH -0.24 0.93 0\n*\n"

    async def drive(root):  # noqa: PLR0915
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
            geometry = app.query_one("#geometry")
            shown = lambda: (str(app.screen.query_one("#input-text").visual.plain)
                             if isinstance(app.screen, InputPanel) else None)
            title = lambda: (app.screen.query_one("#popup").border_title
                             if isinstance(app.screen, InputPanel) else None)
            subtitle = lambda: (app.screen.query_one("#popup").border_subtitle
                                if isinstance(app.screen, InputPanel) else None)

            await pilot.press("I")
            await until(lambda: isinstance(app.screen, InputPanel))
            check("I puts an InputPanel on top, titled with the file's name and "
                  "subtitled with its close keys, showing the file's text exactly",
                  isinstance(app.screen, InputPanel)
                  and title() == "opt.inp" and subtitle() == "I · esc close"
                  and shown() == opt_inp,
                  f"{type(app.screen).__name__} {title()!r} {subtitle()!r} "
                  f"{shown()!r}")

            await pilot.press("I")
            await pilot.pause(0.2)
            check("I again closes it: the main screen is on top again",
                  app.screen is app.screen_stack[0],
                  f"{type(app.screen).__name__} {app.screen_stack}")

            table.focus()
            await pilot.press("s")
            await pilot.pause(0.2)
            sort_before = app.sort_column
            await pilot.press("I")
            await until(lambda: isinstance(app.screen, InputPanel))
            opened = isinstance(app.screen, InputPanel)
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("esc closes it and does not reach the jobs list behind: the "
                  "sort it would have left is still on",
                  sort_before is not None and opened
                  and app.sort_column == sort_before
                  and app.screen is app.screen_stack[0],
                  f"{sort_before!r} {opened} {app.sort_column!r} "
                  f"{type(app.screen).__name__}")

            await _select(app, pilot, "opt")
            await pilot.pause(0.2)
            await pilot.press("I")
            await until(lambda: isinstance(app.screen, InputPanel))
            first = shown()
            (root / "opt" / "opt.inp").write_text(
                "! HF-3c\n* xyz 0 1\nH 0 0 0\n*\n")
            await pilot.press("I")
            await pilot.pause(0.2)
            await pilot.press("I")
            await until(lambda: isinstance(app.screen, InputPanel))
            second = shown()
            check("the text is a snapshot read on open: reopening after an edit "
                  "shows the file's new text",
                  first == opt_inp and second == "! HF-3c\n* xyz 0 1\nH 0 0 0\n*\n",
                  f"{first!r} -> {second!r}")
            await pilot.press("escape")
            await pilot.pause(0.2)

            geometry.focus()
            await pilot.press("I")
            await until(lambda: isinstance(app.screen, InputPanel))
            from_geometry = isinstance(app.screen, InputPanel)
            await pilot.press("I")
            await pilot.pause(0.2)
            await pilot.press("m")
            await pilot.pause(0.2)
            await pilot.press("I")
            await until(lambda: isinstance(app.screen, InputPanel))
            check("I opens the pop-up from the geometry pane, maximized included",
                  from_geometry and isinstance(app.screen, InputPanel)
                  and app.maximized,
                  f"{from_geometry} {type(app.screen).__name__} {app.maximized}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _input_job(root, "opt", opt_inp)
        asyncio.run(drive(root))


def test_the_tui_survives_a_missing_geometry_pane():
    print("\nthe focus check, the view publish and b survive a missing #geometry pane")
    import asyncio
    import time as _time

    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await app.query_one("#geometry").remove()
            await pilot.pause(0.1)
            job = next(j for j in app.jobs if j.label == "opt_done")

            try:
                app._pending_focus = {"file": str(job.file), "_since": _time.monotonic()}
                app._check_focus()
                focus_exc = None
            except Exception as exc:
                focus_exc = exc
            check("a focus check with the pane gone raises nothing",
                  focus_exc is None, repr(focus_exc))

            try:
                app._publish_view(job, None)
                publish_exc = None
            except Exception as exc:
                publish_exc = exc
            check("publishing the view with the pane gone raises nothing",
                  publish_exc is None, repr(publish_exc))

            app._back = ("opt_done", (), None)
            try:
                app.action_agent_back()
                back_exc = None
            except Exception as exc:
                back_exc = exc
            check("going back with the pane gone raises nothing",
                  back_exc is None, repr(back_exc))

    with _Tree() as t:
        asyncio.run(drive(t.root))


def test_the_tui_deletes_a_file_row():  # noqa: PLR0915
    print("\nd on a file row asks to delete that Shown file: enter removes it "
          "and its row at once, escape changes nothing, from the tree or the "
          "flat list, and an empty list does nothing (delete)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.widgets import Static

    from chemchi.tui.app import DeletePrompt, KeysPanel, MonitorApp

    def make(root, name):
        directory = root / name
        directory.mkdir(parents=True)
        (directory / "calc.inp").write_text(_OPT_FREQ)
        (directory / "keep.txt").write_text("do not touch\n")
        return directory

    async def drive(root):  # noqa: PLR0915
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")
            search = app.query_one("#search")

            async def until(cond, seconds=6.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.status_known for j in app.jobs))
            await pilot.pause(0.3)
            keys = lambda: [row.key.value for row in table.ordered_rows]
            labels = lambda: [job.label for job in app.jobs]
            popup_text = lambda: "\n".join(
                str(widget.content) for widget in app.screen.query(Static))
            table.focus()
            await pilot.pause(0.1)

            app._select_label("alpha")
            await pilot.pause(0.2)
            target = root / "alpha" / "calc.inp"
            await pilot.press("d")
            await until(lambda: isinstance(app.screen, DeletePrompt))
            check("d on a file row opens a popup naming that Shown file's path",
                  isinstance(app.screen, DeletePrompt) and str(target) in popup_text(),
                  f"{type(app.screen).__name__} {popup_text()!r}")

            await pilot.press("escape")
            await until(lambda: not isinstance(app.screen, DeletePrompt))
            check("escape cancels and removes nothing",
                  target.is_file() and "alpha" in keys()
                  and (root / "alpha" / "keep.txt").is_file(),
                  f"{target.is_file()} {keys()}")

            await pilot.press("delete")
            await until(lambda: isinstance(app.screen, DeletePrompt))
            await pilot.press("enter")
            await until(lambda: not target.exists())
            await pilot.pause(0.2)
            check("enter removes exactly the selected file, nothing else",
                  not target.exists()
                  and (root / "alpha" / "keep.txt").is_file()
                  and (root / "beta").is_dir(),
                  f"{target.exists()} {sorted(p.name for p in (root / 'alpha').iterdir())}")
            check("the deleted row disappears at once, without a manual rescan",
                  "alpha" not in labels() and "alpha" not in keys(),
                  f"{labels()} {keys()}")

            await pilot.press("slash")
            await until(lambda: app.focused is search)
            await pilot.press(*"beta")
            await until(lambda: keys() == ["beta"])
            await pilot.press("tab")
            await until(lambda: app.focused is table)
            await pilot.press("d")
            await until(lambda: isinstance(app.screen, DeletePrompt))
            await pilot.press("enter")
            await until(lambda: not (root / "beta" / "calc.inp").exists())
            await pilot.pause(0.2)
            check("delete removes a row in the flat list under a search",
                  "beta" not in labels() and "beta" not in keys(),
                  f"{labels()} {keys()} {app.search_query!r}")

            await pilot.press("slash")
            await until(lambda: app.focused is search)
            await pilot.press("escape")
            await until(lambda: not app.search_query and app.focused is table)
            await pilot.press("a")
            await pilot.pause(0.2)
            check("a sort shows the flat list of the remaining job",
                  app.sort_column == "job" and keys() == ["gamma"],
                  f"{app.sort_column!r} {keys()}")
            target = root / "gamma" / "calc.inp"
            await pilot.press("d")
            await until(lambda: isinstance(app.screen, DeletePrompt))
            await pilot.press("enter")
            await until(lambda: not target.exists())
            await pilot.pause(0.2)
            check("delete removes a row in the flat list under a sort",
                  labels() == [] and app.selected_label is None,
                  f"{labels()} {keys()} {app.selected_label!r}")

            await pilot.press("d")
            await pilot.pause(0.2)
            check("d on an empty list does nothing",
                  not isinstance(app.screen, DeletePrompt),
                  f"{type(app.screen).__name__}")

            await pilot.press("question_mark")
            await until(lambda: isinstance(app.screen, KeysPanel))
            text = "\n".join(str(widget.content) for widget in app.screen.query(Static))
            check("the ? panel lists d as delete", "delete" in text, f"{text!r}")
            await pilot.press("escape")
            await until(lambda: not isinstance(app.screen, KeysPanel))

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            for name in ("alpha", "beta", "gamma"):
                make(root, name)
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_deletes_a_folder_row():  # noqa: PLR0915
    print("\nd on a folder row asks to delete that directory and everything "
          "under it, naming its file and Job counts; enter removes it, escape "
          "changes nothing, and an emptied ancestor stays (delete)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.widgets import Static

    from chemchi.tui.app import DeletePrompt, MonitorApp

    def job(root, name):
        directory = root / name
        directory.mkdir(parents=True)
        (directory / "calc.inp").write_text(_OPT_FREQ)
        return directory

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")

            async def until(cond, seconds=6.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.status_known for j in app.jobs))
            await pilot.pause(0.3)
            keys = lambda: [row.key.value for row in table.ordered_rows]
            labels = lambda: [job.label for job in app.jobs]
            popup_text = lambda: "\n".join(
                str(widget.content) for widget in app.screen.query(Static))
            table.focus()
            await pilot.press("E")
            await pilot.pause(0.2)

            outer = root / "outer"
            table.move_cursor(row=table.get_row_index("dir:outer"))
            await pilot.pause(0.1)
            await pilot.press("d")
            await until(lambda: isinstance(app.screen, DeletePrompt))
            text = popup_text()
            check("d on a folder row names the directory and its file/job counts",
                  isinstance(app.screen, DeletePrompt) and str(outer) in text
                  and "3 files" in text and "2 jobs" in text, f"{text!r}")

            await pilot.press("escape")
            await until(lambda: not isinstance(app.screen, DeletePrompt))
            check("escape cancels and leaves the whole folder",
                  outer.is_dir() and (outer / "keep.txt").is_file()
                  and "dir:outer" in keys(), f"{outer.is_dir()} {keys()}")

            table.move_cursor(row=table.get_row_index("dir:outer"))
            await pilot.press("d")
            await until(lambda: isinstance(app.screen, DeletePrompt))
            await pilot.press("enter")
            await until(lambda: not outer.exists())
            await pilot.pause(0.2)
            check("enter removes that directory and everything under it",
                  not outer.exists() and (root / "other" / "calc.inp").is_file(),
                  f"{outer.exists()} {(root / 'other').is_dir()}")
            check("the folder's row and every row under it disappear at once",
                  not any(k == "dir:outer" or k.startswith("dir:outer/")
                          or k in ("outer/a", "outer/b") for k in keys())
                  and not any(name.startswith("outer/") for name in labels()),
                  f"{keys()} {labels()}")

            solo = root / "solo"
            table.move_cursor(row=table.get_row_index("dir:solo/deep"))
            await pilot.press("d")
            await until(lambda: isinstance(app.screen, DeletePrompt))
            await pilot.press("enter")
            await until(lambda: not (solo / "deep").exists())
            await pilot.pause(0.2)
            check("an emptied ancestor directory is left in place",
                  solo.is_dir() and not any(solo.iterdir()),
                  f"{solo.is_dir()} {list(solo.iterdir())}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            for name in ("outer/a", "outer/b", "other", "solo/deep"):
                job(root, name)
            (root / "outer" / "keep.txt").write_text("do not touch\n")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_deletes_a_running_job_after_a_warning():  # noqa: PLR0915
    print("\nd on a job that may still be running warns but still confirms, "
          "for its file row or a folder holding one (delete)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.widgets import Static

    from chemchi.tui.app import DeletePrompt, MonitorApp

    def job(root, name):
        directory = root / name
        directory.mkdir(parents=True)
        (directory / "calc.inp").write_text(_OPT_FREQ)
        return directory

    async def drive(root):
        app = MonitorApp(root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")

            async def until(cond, seconds=6.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.status_known for j in app.jobs))
            await pilot.pause(0.3)
            payload = lambda: "\n".join(
                str(widget.content) for widget in app.screen.query(Static))
            subtitle = lambda: app.screen.query_one("#popup").border_subtitle
            table.focus()
            await pilot.pause(0.1)

            app._select_label("busy")
            await pilot.pause(0.2)
            busy = root / "busy" / "calc.inp"
            await pilot.press("d")
            await until(lambda: isinstance(app.screen, DeletePrompt))
            check("d on a running job warns, naming it, its status and delete anyway",
                  isinstance(app.screen, DeletePrompt)
                  and subtitle() == "⏎ delete anyway · esc cancel"
                  and "busy" in payload() and "running" in payload(),
                  f"{subtitle()!r} {payload()!r}")

            await pilot.press("escape")
            await until(lambda: not isinstance(app.screen, DeletePrompt))
            check("escape cancels the warning, removing nothing",
                  busy.is_file(), f"{busy.is_file()}")

            await pilot.press("d")
            await until(lambda: isinstance(app.screen, DeletePrompt))
            await pilot.press("enter")
            await until(lambda: not busy.exists())
            check("enter deletes the running job once the person insists",
                  not busy.exists(), f"{busy.is_file()}")

            table.move_cursor(row=table.get_row_index("dir:grp"))
            await pilot.press("d")
            await until(lambda: isinstance(app.screen, DeletePrompt))
            check("d on a folder holding a running job warns with the count",
                  isinstance(app.screen, DeletePrompt)
                  and subtitle() == "⏎ delete anyway · esc cancel"
                  and "1 of its jobs" in payload(), f"{subtitle()!r} {payload()!r}")

            await pilot.press("enter")
            await until(lambda: not (root / "grp").exists())
            check("enter deletes the folder and everything under it",
                  not (root / "grp").exists(), f"{(root / 'grp').exists()}")

            app._select_label("idle")
            await pilot.pause(0.2)
            idle = root / "idle" / "calc.inp"
            await pilot.press("d")
            await until(lambda: isinstance(app.screen, DeletePrompt))
            check("a job that is not running still offers the plain confirm",
                  subtitle() == "⏎ delete · esc cancel", f"{subtitle()!r}")
            await pilot.press("enter")
            await until(lambda: not idle.exists())
            check("confirming a resting job removes its file",
                  not idle.exists(), f"{idle.exists()}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp, liveness_file() as live:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            for name in ("busy", "idle", "grp/a", "grp/b"):
                job(root, name)
            (root / "grp" / "keep.txt").write_text("do not touch\n")
            live({(root / "busy").resolve(), (root / "grp" / "a").resolve()})
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_refuses_to_delete_a_gone_row():  # noqa: C901, PLR0915
    print("\nd on a row whose path is already gone says so and rescans, with "
          "no popup, from the tree, the flat list or a folder row (delete)")
    import asyncio
    import shutil
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import DeletePrompt, MonitorApp

    async def drive(root, kind):
        seen = []
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        real = app.notify
        app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")

            async def until(cond, seconds=6.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.status_known for j in app.jobs))
            await pilot.pause(0.2)
            if kind == "folder":
                table.move_cursor(row=table.get_row_index("dir:grp"))
                await pilot.pause(0.1)
                shutil.rmtree(root / "grp")
            elif kind == "tree":
                app._select_label("target")
                await pilot.pause(0.1)
                (root / "target" / "job.out").unlink()
            else:
                await pilot.press("slash")
                await pilot.press(*"target")
                await until(lambda: [row.key.value for row in table.ordered_rows]
                            == ["target"])
                await pilot.press("tab")
                await until(lambda: app.focused is table)
                (root / "target" / "job.out").unlink()
            await pilot.press("d")
            await pilot.pause(0.2)
            check(f"d on a gone {kind} row says nothing to delete, no popup",
                  not isinstance(app.screen, DeletePrompt)
                  and any("nothing to delete" in message for message in seen),
                  f"{type(app.screen).__name__} {seen!r}")
            if kind == "folder":
                check("the gone folder row's Delete rescans it away",
                      await until(lambda: not any(
                          job.label.startswith("grp/") for job in app.jobs)),
                      f"{[job.label for job in app.jobs]}")
            else:
                check(f"the gone row's Delete rescans, so the row re-points ({kind})",
                      await until(lambda: app._tree_files.get("target") == "job.inp"),
                      f"{app._tree_files.get('target')!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            for kind in ("tree", "flat", "folder"):
                root = Path(tmp) / kind
                root.mkdir()
                if kind == "folder":
                    for name in ("grp/a", "grp/b"):
                        _water_job(root, name)
                else:
                    _water_job(root, "target")
                asyncio.run(drive(root, kind))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_deletes_through_a_link_only_the_link():  # noqa: PLR0915
    print("\nd removes a symlink row and nothing it points at: a Shown-file "
          "link, a linked directory inside a folder, and a folder row that is "
          "itself a link (delete)")
    import asyncio
    import shutil
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import DeletePrompt, MonitorApp

    async def drive(root, outside, kind):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")

            async def until(cond, seconds=6.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.status_known for j in app.jobs))
            await pilot.pause(0.2)
            table.focus()
            if kind == "file":
                app._select_label("link")
                await pilot.pause(0.1)
                link = root / "link" / "job.out"
            else:
                await pilot.press("E")
                await pilot.pause(0.1)
                link = root / "grp" / "linkdir" if kind == "inside" else root / "grp"
                if kind == "folder":
                    shutil.rmtree(root / "grp")
                    link.symlink_to(outside, target_is_directory=True)
                table.move_cursor(row=table.get_row_index("dir:grp"))
                await pilot.pause(0.1)
            await pilot.press("d")
            await until(lambda: isinstance(app.screen, DeletePrompt))
            await pilot.press("enter")
            await until(lambda: not os.path.lexists(link))
            check(f"a {kind} symlink is removed and its target untouched",
                  not os.path.lexists(link) and (outside / "sentinel.txt").is_file(),
                  f"link={os.path.lexists(link)} sentinel={(outside / 'sentinel.txt').is_file()}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            base = Path(tmp)
            # a Shown-file symlink to a file outside the root
            root, outside = base / "file", base / "file_out"
            _water_job(root, "link")
            outside.mkdir()
            (outside / "sentinel.txt").write_text("TARGET\n" + DONE + "\n")
            (root / "link" / "job.out").unlink()
            (root / "link" / "job.out").symlink_to(outside / "sentinel.txt")
            asyncio.run(drive(root, outside, "file"))

            # a symlinked directory inside a folder the person deletes
            root, outside = base / "inside", base / "inside_out"
            for name in ("grp/a", "grp/b"):
                _water_job(root, name)
            outside.mkdir()
            (outside / "sentinel.txt").write_text("keep\n")
            (root / "grp" / "linkdir").symlink_to(outside, target_is_directory=True)
            asyncio.run(drive(root, outside, "inside"))

            # a folder row whose own path is a symlink to a directory
            root, outside = base / "folder", base / "folder_out"
            for name in ("grp/a", "grp/b"):
                job_dir = root / name
                job_dir.mkdir(parents=True)
                (job_dir / "calc.inp").write_text(_OPT_FREQ)
            for name in ("a", "b"):
                (outside / name).mkdir(parents=True)
                (outside / name / "calc.inp").write_text(_OPT_FREQ)
            (outside / "sentinel.txt").write_text("keep\n")
            asyncio.run(drive(root, outside, "folder"))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_reports_a_partial_delete_failure():  # noqa: PLR0915
    print("\nDelete removes what it can, reports a count and the first reason "
          "for what it cannot, and rescans (delete)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import DeletePrompt, MonitorApp

    async def drive(root):
        seen = []
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        real = app.notify
        app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")

            async def until(cond, seconds=6.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.status_known for j in app.jobs))
            await pilot.pause(0.2)
            table.focus()

            app._select_label("solo")
            await pilot.pause(0.1)
            solo = root / "solo" / "job.out"
            await pilot.press("d")
            await until(lambda: isinstance(app.screen, DeletePrompt))
            await pilot.press("enter")
            await until(lambda: not solo.exists())
            check("a fully successful Delete reports no failure",
                  not any("could not be deleted" in message for message in seen),
                  f"{seen!r}")

            app._select_label("ro2")
            await pilot.pause(0.1)
            locked = root / "ro2" / "job.out"
            await pilot.press("d")
            await until(lambda: isinstance(app.screen, DeletePrompt))
            await pilot.press("enter")
            await until(lambda: any("could not be deleted" in m for m in seen))
            check("a failed file Delete reports a count and reason, keeping the row",
                  locked.is_file() and "ro2" in [job.label for job in app.jobs]
                  and any("could not be deleted" in message and "Permission denied" in message
                          for message in seen),
                  f"{locked.is_file()} {[job.label for job in app.jobs]} {seen!r}")

            await pilot.press("E")
            await pilot.pause(0.1)
            table.move_cursor(row=table.get_row_index("dir:grp"))
            await pilot.pause(0.1)
            await pilot.press("d")
            await until(lambda: isinstance(app.screen, DeletePrompt))
            await pilot.press("enter")
            await until(lambda: any("could not be deleted" in m for m in seen))
            check("a partial failure reports a count and the first reason",
                  any("could not be deleted" in message and "Permission denied" in message
                      for message in seen), f"{seen!r}")
            check("the already-removed path is gone and the rest stays",
                  not (root / "grp" / "a").exists()
                  and (root / "grp" / "keep" / "job.inp").is_file(),
                  f"{sorted(p.name for p in (root / 'grp').iterdir())}")
            check("the list rescans after the partial failure",
                  await until(lambda: "grp/keep" in [job.label for job in app.jobs]),
                  f"{[job.label for job in app.jobs]}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        root = Path(tmp) / "tree"
        try:
            _water_job(root, "solo")
            _water_job(root, "ro2")
            _water_job(root, "grp/a")
            _water_job(root, "grp/keep")
            os.chmod(root / "ro2", 0o500)
            os.chmod(root / "grp" / "keep", 0o500)
            asyncio.run(drive(root))
        finally:
            for locked in (root / "ro2", root / "grp" / "keep"):
                if locked.exists():
                    os.chmod(locked, 0o700)
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_tells_the_agent_what_it_shows():  # noqa: PLR0915
    print("\nthe TUI publishes what it shows, and chemchi view reads it")
    import asyncio
    import shlex
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.tui.app import MonitorApp

    def view():
        return steer.read_json(steer.view_path())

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

            check("the TUI clears a dead pid's files when it starts",
                  not steer.view_path(dead).exists() and not steer.focus_path(dead).exists(),
                  f"{steer.view_path(dead)} {steer.focus_path(dead)}")

            document = view()
            check("and publishes the pid, root, job, geometry and as-XYZ command",
                  document is not None
                  and document.get("pid") == os.getpid()
                  and document.get("root") == str(root.resolve())
                  and document.get("job") == {"label": "water", "file": file}
                  and document.get("geometry") == {"shown": "cycle 2", "following": True,
                                                   "args": [], "energy_eh": -80.1,
                                                   "dE_kj_mol": -262.55,
                                                   "dE_from": "the first geometry"}
                  and document.get("selection") == []
                  and document.get("measurement") is None
                  and document.get("mode") is None
                  and document.get("focus") is None
                  and document.get("as_xyz") == shlex.join(["chemchi", "geom", file]),
                  f"{document}")

            geometry.focus()
            await pilot.press("s")
            await pilot.press(*"1 0 2")
            await pilot.press("enter")
            await pilot.pause(0.2)
            document = view()
            check("picking atoms publishes the selection and the measurement",
                  document is not None and document.get("selection") == [1, 0, 2]
                  and document.get("measurement") == {"kind": "angle", "value": 104.4703,
                                                       "unit": "degree"},
                  f"{document}")

            chart = app.query_one("#chart")
            chart.focus()
            await pilot.press("left")
            await pilot.pause(0.2)
            document = view()
            check("scrubbing the chart publishes the geometry and its address",
                  document is not None
                  and document.get("geometry") == {"shown": "cycle 1", "following": False,
                                                   "args": ["--cycle", "1"],
                                                   "energy_eh": -80.0, "dE_kj_mol": 0.0,
                                                   "dE_from": "the first geometry"}
                  and document.get("as_xyz") == shlex.join(["chemchi", "geom", file,
                                                            "--cycle", "1"]),
                  f"{document}")

            code, out, err = run_chemchi(["view"])
            lines = out.strip().split("\n")
            check("`chemchi view` prints the job, geometry, picked atoms and the geom command",
                  code == 0 and lines and lines[0].startswith(f"TUI pid {os.getpid()} on ")
                  and "job        water" in lines
                  and "geometry   cycle 1 (scrubbed)" in lines
                  and "selection  angle 1-0-2: 104.5°" in lines
                  and lines[-1] == "as XYZ     " + shlex.join(["chemchi", "geom", file,
                                                               "--cycle", "1"]),
                  f"{code} {out!r} {err!r}")

            code, doc, err = run_json(["view"])
            check("`chemchi view --json` is a new document with the view and its age",
                  code == 0 and doc is not None and doc.get("schema") == 1
                  and doc.get("job", {}).get("label") == "water" and "age_s" in doc,
                  f"{code} {doc} {err}")

    proc = subprocess.Popen([sys.executable, "-c", "pass"], env=child_environment())
    proc.wait()
    dead = proc.pid
    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "water")
            file = str((root / "water" / "job.inp").resolve())
            steer.write_json(steer.view_path(dead), {"pid": dead, "updated_unix_s": 1.0})
            steer.write_json(steer.focus_path(dead), {})
            asyncio.run(drive(root, file))
            code, out, err = run_chemchi(["view"])
            check("a TUI that exits removes its file, and view then exits 2",
                  steer.view_path().exists() is False and code == 2
                  and "no chemchi TUI is running" in err,
                  f"{steer.view_path().exists()} {code} {out!r} {err!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_publishes_its_scan_cost():  # noqa: PLR0915
    print("\nthe TUI publishes how long its scan pass and each job took")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.tui.app import MonitorApp

    def scan_doc():
        return steer.read_json(steer.scan_path())

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            deadline = _time.monotonic() + 5
            doc = None
            while _time.monotonic() < deadline:
                doc = scan_doc()
                if (doc is not None and doc.get("full")
                        and all(job.status_known for job in app.jobs)):
                    break
                await pilot.pause(0.05)
            check("the first pass writes the file with its keys, both jobs, slowest first",
                  doc is not None
                  and set(doc) == {"schema", "pid", "root", "updated_unix_s",
                                   "pass_s", "full", "discover_s", "jobs", "last_full"}
                  and doc["schema"] == 1 and doc["pid"] == os.getpid()
                  and doc["root"] == str(root.resolve()) and doc["full"] is True
                  and isinstance(doc["pass_s"], (int, float)) and doc["pass_s"] >= 0
                  and isinstance(doc["discover_s"], (int, float))
                  and {j["job"] for j in doc["jobs"]} == {"run", "done"}
                  and all(isinstance(j["parse_s"], (int, float)) and j["parse_s"] >= 0
                          for j in doc["jobs"])
                  and [j["parse_s"] for j in doc["jobs"]]
                  == sorted((j["parse_s"] for j in doc["jobs"]), reverse=True),
                  f"{doc}")
            check("the first pass is a full one, and is kept as the last full pass",
                  doc is not None and doc.get("last_full") == {
                      key: doc[key] for key in ("updated_unix_s", "pass_s",
                                                "discover_s", "jobs")},
                  f"{doc}")
            first = doc["updated_unix_s"]

            app.refresh_all()
            deadline = _time.monotonic() + 5
            later = None
            while _time.monotonic() < deadline:
                later = scan_doc()
                if (later is not None and later["updated_unix_s"] >= first
                        and later["full"] is False
                        and [j["job"] for j in later["jobs"]] == ["run"]):
                    break
                await pilot.pause(0.05)
            check("a later pass rewrites it, never backwards, and drops the finished job",
                  later is not None and later["updated_unix_s"] >= first
                  and later["full"] is False
                  and [j["job"] for j in later["jobs"]] == ["run"],
                  f"{later}")
            check("which still carries the last full pass: both jobs and the discovery",
                  later is not None and later["discover_s"] is None
                  and later.get("last_full") is not None
                  and later["last_full"] == doc.get("last_full")
                  and {j["job"] for j in later["last_full"]["jobs"]} == {"run", "done"}
                  and isinstance(later["last_full"]["discover_s"], (int, float)),
                  f"{later}")

            check("a scan file planted for a dead pid is removed when a TUI starts",
                  not steer.scan_path(dead).exists(), f"{steer.scan_path(dead)}")

        check("the TUI removes its scan file when it exits",
              not steer.scan_path().exists(), f"{steer.scan_path()}")

    proc = subprocess.Popen([sys.executable, "-c", "pass"], env=child_environment())
    proc.wait()
    dead = proc.pid
    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            for name, tail in (("run", ""), ("done", DONE + "\n")):
                d = root / name
                d.mkdir()
                (d / "job.inp").write_text("! B97-3c SP\n* xyz 0 1\nH 0 0 0\n*\n")
                (d / "job.out").write_text("FINAL SINGLE POINT ENERGY -76.0\n" + tail)
            steer.write_json(steer.scan_path(dead), {"pid": dead, "schema": 1})
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_publishes_the_numbering_it_shows():  # noqa: PLR0915
    print("\nthe TUI publishes the numbering it shows, beside the geometry")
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
            await pilot.press(*"1 0 2")
            await pilot.press("enter")
            await pilot.pause(0.2)
            check("the TUI publishes the atom count of the geometry it draws",
                  (doc() or {}).get("atoms_shown") == 3, f"{doc()}")

            check("and the element of every picked atom at the number it shows",
                  (doc() or {}).get("selection_atoms") == [
                      {"job": "water", "atom": 1, "element": "H"},
                      {"job": "water", "atom": 0, "element": "O"},
                      {"job": "water", "atom": 2, "element": "H"}],
                  f"{doc()}")

            check("and a measure command for exactly those atoms on that geometry",
                  (doc() or {}).get("as_measure")
                  == shlex.join(["chemchi", "measure", file, "1", "0", "2"]),
                  f"{doc()}")

            chart = app.query_one("#chart")
            chart.focus()
            await pilot.press("left")
            await pilot.pause(0.2)
            check("scrubbing carries the geometry's own --cycle into the measure command",
                  (doc() or {}).get("as_measure")
                  == shlex.join(["chemchi", "measure", file, "1", "0", "2", "--cycle", "1"]),
                  f"{doc()}")

            geometry.focus()
            await pilot.press("s")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press("enter")
            await pilot.pause(0.2)
            check("clearing the selection clears the elements and the command",
                  (doc() or {}).get("as_measure") is None
                  and (doc() or {}).get("selection_atoms") == [],
                  f"{doc()}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "water")
            file = str((root / "water" / "job.inp").resolve())
            asyncio.run(drive(root, file))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_publishes_an_edit_command():  # noqa: PLR0915
    print("\nthe TUI publishes the edit command for the atoms it shows picked")
    import asyncio
    import shlex
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.tui.app import MonitorApp

    note = ("the angle 0-1-2 is not a bond angle: 1 is not bonded to 2 (1.52 Å); "
            "the bond angle of these atoms is 1-0-2, now 104.5°")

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
            await pilot.press(*"1 0 2")
            await pilot.press("enter")
            await pilot.pause(0.2)
            check("the published edit command names the picked angle with VALUE and DIR",
                  (doc() or {}).get("as_edit")
                  == shlex.join(["chemchi", "edit", file, "--set-angle", "1", "0", "2",
                                 "VALUE", "--draft", "DIR"])
                  and (doc() or {}).get("selection_note") is None
                  and (doc() or {}).get("draft") is None,
                  f"{doc()}")

            await pilot.press("s")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"0 1 2")
            await pilot.press("enter")
            await pilot.pause(0.2)
            check("a vertex not bonded to both arms publishes the note",
                  (doc() or {}).get("selection_note") == note, f"{doc()}")

            await pilot.press("s")
            for _ in range(5):
                await pilot.press("backspace")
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
            check("two atoms publish a set-distance command and one publishes neither "
                  "an edit command nor a note",
                  two.get("as_edit")
                  == shlex.join(["chemchi", "edit", file, "--set-distance", "0", "1",
                                 "VALUE", "--draft", "DIR"])
                  and one.get("as_edit") is None
                  and one.get("selection_note") is None,
                  f"{two} {one}")

            await pilot.press("s")
            await pilot.press("backspace")
            await pilot.press(*"1 0 2")
            await pilot.press("enter")
            await pilot.pause(0.2)
            chart = app.query_one("#chart")
            chart.focus()
            await pilot.press("left")
            await pilot.pause(0.2)
            check("a scrubbed geometry carries its --cycle into the edit command",
                  (doc() or {}).get("as_edit")
                  == shlex.join(["chemchi", "edit", file, "--set-angle", "1", "0", "2",
                                 "VALUE", "--cycle", "1", "--draft", "DIR"]),
                  f"{doc()}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "water")
            file = str((root / "water" / "job.inp").resolve())
            asyncio.run(drive(root, file))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_picks_atoms_by_click():  # noqa: C901, PLR0915
    print("\na click in the geometry pane toggles the atom under it")
    import asyncio
    import math
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core.geometry import pick_atom
    from chemchi.tui.app import MonitorApp

    async def drive(root):  # noqa: C901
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
            while geometry._pick_map is None and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            width, height = geometry.content_size.width, geometry.content_size.height

            def cell(i):
                """A cell where the text pane draws atom `i` itself: one of its
                ring dots, on a centre row, chosen by the pane's own map. The
                old form clicked the atom's projected centre, which the pane
                now gives to a nearer atom drawn over it."""
                from chemchi.core.geometry import atom_radius
                from chemchi.shared import geometry_text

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

            async def click(c):
                # + 1: the click offset is to the pane's outer region, and the
                # first content cell sits one cell inside the round border.
                await pilot.click("#geometry", offset=(c[0] + 1, c[1] + 1))
                await pilot.pause(0.2)

            await click(cell(2))
            check("a click on an atom selects it",
                  geometry.session.selection == (2,),
                  f"{geometry.session.selection} {cell(2)} {width}x{height}")

            await click(cell(2))
            check("a second click on the same atom drops it",
                  geometry.session.selection == (), f"{geometry.session.selection}")

            await click(cell(0))
            await click(cell(1))
            check("clicking a second atom adds it, and the title measures the pair",
                  geometry.session.selection == (0, 1) and "distance 0-1: 0.960 Å" in title(),
                  f"{geometry.session.selection} {title()!r}")

            atoms = geometry.session.atoms
            empty = pick_atom(atoms, geometry.view(), geometry._pick_frame(width, height),
                              (width, height), (0, 0))
            await click((0, 0))
            check("a click on nothing leaves the selection alone",
                  empty is None and geometry.session.selection == (0, 1),
                  f"{empty} {geometry.session.selection}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_tui_shares_its_group_with_an_agent():  # noqa: C901, PLR0915
    print("\nthe view hands over the group and its select command; focus --group shows one and b restores the old")
    import asyncio
    import math
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.tui.app import MonitorApp

    async def drive(root):  # noqa: C901, PLR0915
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            cli = lambda *a: run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", *a])
            doc = lambda: steer.read_json(steer.view_path()) or {}

            async def until(cond, seconds):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.1)
                return cond()

            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            while geometry._pick_map is None and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            def cell(i):
                """A cell where the text pane draws atom `i` itself (see
                `test_the_tui_picks_atoms_by_click`)."""
                from chemchi.core.geometry import atom_radius
                from chemchi.shared import geometry_text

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

            await click(cell(0))
            await click(cell(2))
            check("the view carries the selection and the ready select command",
                  await until(lambda: doc().get("selection") == [0, 2]
                              and str(doc().get("as_select", "")).startswith("chemchi select ")
                              and str(doc().get("as_select", "")).endswith("--atoms 0,2"), 3),
                  f"{doc()}")

            await press("escape")
            check("with no selection the view is empty and has no select command",
                  await until(lambda: doc().get("selection") == []
                              and doc().get("as_select") is None, 3),
                  f"{doc()}")

            await click(cell(1))
            check("with one selected atom, the select command names it",
                  await until(lambda: doc().get("selection") == [1]
                              and str(doc().get("as_select", "")).endswith("--atoms 1"), 3),
                  f"{doc()}")

            await press("escape")
            code, out, err = cli("focus", "water", "--atoms", "0:1", "--timeout", "0")
            check("focus --atoms with a range is taken and selects the atoms in the pane",
                  code == 0 and await until(lambda: geometry.session.selection == (0, 1), 3),
                  f"{code} {geometry.session.selection} {out!r} {err!r}")

            await pilot.press("b")
            await pilot.pause(0.3)
            check("b restores the selection the pane held before the focus",
                  geometry.session.selection == (),
                  f"{geometry.session.selection} {geometry.border_title!r}")

            await click(cell(0))
            # The CLI refuses `--atoms 5` before it queues it, so write the
            # request the CLI would never make and check the pane's own guard.
            steer.write_json(steer.focus_path(os.getpid()), {
                "schema": steer.STEER_SCHEMA, "id": "out-of-range",
                "file": str(geometry.session.job.file), "point": None, "step": None,
                "cycle": None, "mode": None, "atoms": [5],
                "requested_unix_s": _time.time(),
            })
            check("an atom out of range keeps the pane's selection and is named in the note",
                  await until(lambda: (doc().get("focus") or {}).get("message")
                              == "showing water; atoms not selected: atom 5 is out of range: "
                                 "the geometry has 3 atoms (0-2)", 3)
                  and geometry.session.selection == (0,),
                  f"{doc().get('focus')} {geometry.session.selection}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = str(Path(tmp) / "state")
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


def test_the_tui_shows_a_running_crest_search_provisional():
    print("\nthe TUI charts a running CREST search's progress, marked provisional")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    async def drive(root, liveness):
        app = MonitorApp(root, liveness=liveness, notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and chart._mode == "live") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await pilot.pause(0.2)
            return (chart._mode, len(chart._points), chart.plt.monitor.title,
                    app.query_one("#geometry").border_title)

    with tempfile.TemporaryDirectory() as tmp:
        running = Path(tmp) / "running" / "crest_running"
        running.mkdir(parents=True)
        (running / "crest.out").write_text(CREST_RUNNING_LOG)
        (running / "mol.xyz").write_text(WATER_XYZ)
        killed = Path(tmp) / "killed" / "crest_killed"
        killed.mkdir(parents=True)
        (killed / "crest.out").write_text(CREST_KILLED_LOG)
        (killed / "mol.xyz").write_text(WATER_XYZ)

        saved = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            # mtime liveness: a fresh log is a run that may still be going.
            mode, points, title, pane = asyncio.run(drive(running.parent, "mtime"))
            check("the chart stops saying `no energies yet` and names the progress",
                  mode == "live" and points == 0
                  and title == "CREST search (running): MTD iteration 2 · 2/6 MTDs · provisional",
                  f"{mode} {points} {title!r}")
            check("the pane keeps the input geometry, and its border says provisional",
                  pane.endswith("· running · provisional (not a result)")
                  and "input geometry, mol.xyz" in pane,
                  f"{pane!r}")

            # A killed run is not running: no process holds it.
            mode, points, title, pane = asyncio.run(drive(killed.parent, "process"))
            check("a killed run is not shown as running or provisional",
                  mode != "live" and "provisional" not in pane,
                  f"{mode} {points} {title!r} {pane!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_the_tui_follows_a_running_crest_searchs_conformers():  # noqa: PLR0915
    print("\nthe TUI follows the conformers a running CREST search has found so far")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and chart._mode == "live" and len(chart._points) == 3) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            pane = lambda: app.query_one("#geometry").border_title
            check("the chart plots the conformers found so far, marked not a result",
                  chart._mode == "live" and len(chart._points) == 3
                  and chart.plt.monitor.title
                  == "CREST ensemble so far: 3 conformers (running — not a result)",
                  f"{chart._mode} {len(chart._points)} {chart.plt.monitor.title!r}")
            check("the pane follows the lowest conformer so far, still provisional",
                  pane().endswith("· conformer 1 · -12.512340 Eh · "
                                  "+0.0 kJ/mol from the lowest · "
                                  "running · provisional (not a result)"),
                  f"{pane()!r}")

            # CREST rewrites the file at its next checkpoint: the list grows,
            # and the pane follows the newest again.
            (root / "crest_running" / "crest_conformers.xyz").write_text(
                CREST_CONFORMERS_MORE_XYZ)
            deadline = _time.monotonic() + 8
            while len(chart._points) < 4 and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            check("a rewritten file grows the chart and the pane stays on the lowest",
                  len(chart._points) == 4
                  and pane().endswith("· conformer 1 · -12.512340 Eh · "
                                      "+0.0 kJ/mol from the lowest · "
                                      "running · provisional (not a result)"),
                  f"{len(chart._points)} {pane()!r}")

            chart.focus()
            await pilot.press("right")
            await pilot.pause(0.2)
            check("right scrubs along the conformers found so far",
                  pane().endswith("· conformer 2 · -12.510000 Eh · "
                                  "+6.1 kJ/mol from the lowest · "
                                  "running · provisional (not a result)"),
                  f"{pane()!r}")

            # An agent reading the view is told the geometry is provisional
            # and is handed no command for it: `--point` would be
            # refused, and a command without it would answer for the input
            # geometry, a different structure from the one drawn.
            app.query_one("#geometry").focus()
            await pilot.press("s")
            await pilot.press(*"0 1")
            await pilot.press("enter")
            await pilot.pause(0.2)
            document = steer.read_json(steer.view_path()) or {}
            commands = {key: value for key, value in document.items()
                        if key.startswith("as_")}
            check("the published view marks the conformer provisional and gives no command",
                  document.get("geometry") == {
                      "shown": "conformer 2 · provisional (not a result)",
                      "following": False, "args": [],
                      "energy_eh": -12.51, "dE_kj_mol": 6.1437,
                      "dE_from": "the lowest"}
                  and document.get("selection") == [0, 1]
                  and (document.get("measurement") or {}).get("kind") == "distance"
                  and commands and all(value is None for value in commands.values()),
                  f"{document.get('geometry')} {document.get('selection')} {commands}")
            code, out, err = run_chemchi(["view"])
            check("`chemchi view` says so and prints no command line",
                  code == 0
                  and any(line.startswith("geometry   conformer 2 · provisional (not a result)")
                          for line in out.split("\n"))
                  and not any(line.startswith("as ") and line != "as region: none"
                              for line in out.split("\n")),
                  f"{code} {out!r} {err!r}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        job = root / "crest_running"
        job.mkdir(parents=True)
        (job / "crest.out").write_text(CREST_RUNNING_LOG)
        (job / "mol.xyz").write_text(WATER_XYZ)
        (job / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)

        saved = {name: os.environ.get(name) for name in ("XDG_CACHE_HOME", "XDG_STATE_HOME")}
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        os.environ["XDG_STATE_HOME"] = str(Path(tmp) / "state")
        try:
            asyncio.run(drive(root))
        finally:
            for name, value in saved.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value


def test_the_tui_scrubs_an_ensemble():
    print("\nthe TUI charts a finished CREST ensemble and scrubs its conformers")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            title = lambda: app.query_one("#geometry").border_title
            check("the chart is the ensemble, one dot per conformer, on the first",
                  chart._mode == "ensemble" and len(chart._points) == 3
                  and title().endswith("· conformer 1 · -12.512340 Eh · "
                                       "+0.0 kJ/mol from the lowest"),
                  f"{chart._mode} {len(chart._points)} {title()!r}")
            chart.focus()
            await pilot.press("right")
            await pilot.pause(0.2)
            check("right walks the pane to the next conformer",
                  title().endswith("· conformer 2 · -12.510000 Eh · "
                                   "+6.1 kJ/mol from the lowest"), title())

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        done = root / "crest_done"
        done.mkdir(parents=True)
        (done / "crest.out").write_text(CREST_DONE_LOG)
        (done / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)

        saved = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_the_tui_scrubs_docker_poses():
    print("\nthe TUI charts an ORCA-DOCKER pose set and scrubs its poses")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            title = lambda: app.query_one("#geometry").border_title
            check("the chart is the pose set, on the docked structure",
                  chart._mode == "docker" and len(chart._points) == 3
                  and title().endswith("· structure 2 · -10.010000 Eh · "
                                       "+0.0 kJ/mol from the lowest"),
                  f"{chart._mode} {len(chart._points)} {title()!r}")
            chart.focus()
            await pilot.press("right")
            await pilot.pause(0.2)
            check("right walks the pane to the next pose to the right",
                  title().endswith("· structure 3 · -10.005000 Eh · "
                                   "+13.1 kJ/mol from the lowest"), title())

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        docker_job(root / "docker")

        saved = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_the_tui_charts_a_multi_guest_docker_job():
    print("\nthe TUI charts every pose of an ORCA-DOCKER job")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            title = lambda: app.query_one("#geometry").border_title
            check("the chart is every pose, on the one the docked complex holds",
                  chart._mode == "docker" and len(chart._points) == 6
                  and [p.label for p in chart._points] == [
                      "guest 3 · structure 2", "guest 3 · structure 1",
                      "guest 1 · structure 2", "guest 1 · structure 1",
                      "guest 2 · structure 2", "guest 2 · structure 1"]
                  and title().endswith("· guest 3 · structure 2 · -10.100000 Eh · "
                                       "+0.0 kJ/mol from the lowest"),
                  f"{chart._mode} {[p.label for p in chart._points]} {title()!r}")
            chart.focus()
            await pilot.press("right")
            await pilot.pause(0.2)
            check("right walks the pane to the next pose by energy",
                  title().endswith("· guest 3 · structure 1 · -10.095000 Eh · "
                                   "+13.1 kJ/mol from the lowest"), title())

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        _multi_guest_docker_job(root / "docker3")

        saved = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_the_jobs_pane_rebuilds_once_a_pass_ends():
    print("\nthe jobs pane: a Job that gains its log renames its row, and the "
          "list is rebuilt once the pass ends, not on each of its batches")
    import asyncio
    import tempfile
    from pathlib import Path

    from chemchi.tui.app import JobTree, MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(120, 30)) as pilot:
            ready = await _until(lambda: bool(app.jobs) and all(
                job.status_known for job in app.jobs), 10, pilot)
            check("the Job is listed before it has a log", ready, "")
            table = app.query_one("#job_table", JobTree)
            check("its row names the input it is read from",
                  table.get_row("d/job")[0] == "    job.inp",
                  f"{table.get_row('d/job')!r}")

            # The run starts writing: the scan's next listing sets the log and
            # its read finds the file, which changes the shown file.
            (root / "d" / "job" / "job.out").write_text(DONE + "\n")
            job = app.jobs[0]
            job.set_log("job.out")
            job.refresh(app.probe.default(job.state.path))
            check("the Job now names the log", job.shown_file == "job.out",
                  job.shown_file)

            rebuilds = []
            real = app._rebuild_rows

            def counted(*args, **kwargs):
                rebuilds.append(1)
                return real(*args, **kwargs)

            app._rebuild_rows = counted
            try:
                # A pass holds the lock while it pushes its batches, so this
                # is one batch of a pass that has not ended.
                with app._scan_lock:
                    app._apply_scan((), (), final=False)
                    check("a batch of a running pass rebuilds nothing, so the "
                          "pane keeps its name until the pass ends",
                          rebuilds == [] and table.get_row("d/job")[0] == "    job.inp",
                          f"{len(rebuilds)} rebuilds, {table.get_row('d/job')!r}")
                    app._apply_scan((), (), final=True)
                    check("the pass's end rebuilds the list once and the row "
                          "names the log",
                          len(rebuilds) == 1
                          and table.get_row("d/job")[0] == "    job.out",
                          f"{len(rebuilds)} rebuilds, {table.get_row('d/job')!r}")
            finally:
                app._rebuild_rows = real

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "d" / "job").mkdir(parents=True)
        (root / "d" / "job" / "job.inp").write_text(
            "! B97-3c SP\n* xyz 0 1\nH 0 0 0\n*\n")
        asyncio.run(drive(root))


def test_the_tui_opens_on_the_newest_file_job():
    print("\nthe start: the tree opens on the Job with the newest input or log "
          "(#212, #216)")
    import asyncio

    from chemchi.tui.app import READING, MonitorApp

    async def drive(t, newest):
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            with _held_first_pass() as (reached, release):
                check("the held first pass reaches the rows", await _until(
                    lambda: bool(app.jobs) and reached.is_set(), 10, pilot), "")
                check(f"when the rows appear, the selection is {newest}",
                      app.selected_label == newest, f"{app.selected_label!r}")
                check(f"the cursor's row is {newest}", _cursor_row_key(app) == newest,
                      _cursor_row_key(app))
                check("only that Job's branch is open",
                      _open_folders(app) == {newest}, f"{_open_folders(app)}")
                release.set()
            await _settle(app, pilot)
            await pilot.pause(0.2)
            check(f"once every Job has a status it is still {newest}",
                  app.selected_label == newest and _cursor_row_key(app) == newest,
                  f"{app.selected_label!r} {_cursor_row_key(app)!r}")
            job = app.selected_job()
            summary = _summary_text(app)
            check(f"the panes show {newest} read in full",
                  app.query_one("#geometry").border_subtitle == newest
                  and READING not in summary
                  and job is not None and job.parsed,
                  f"subtitle={app.query_one('#geometry').border_subtitle!r} "
                  f"parsed={None if job is None else job.parsed} summary={summary!r}")

    with _Tree() as t:
        t.live(set())
        _age_tree(t.root, 3600)
        _stamp(t.dirs["ts/final"] / "job.out", 10)
        asyncio.run(drive(t, "ts/final"))

    with _Tree() as t:
        t.live(set())
        _age_tree(t.root, 3600)
        _stamp(t.dirs["not_yet"] / "job.inp", 10)
        asyncio.run(drive(t, "not_yet"))


def test_the_tui_scrolls_the_opening_row_into_view():
    print("\nthe start: the chosen row is scrolled into view (#212, #216)")
    import asyncio
    import tempfile
    from pathlib import Path

    from chemchi.tui.app import JobTree, MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(120, 24)) as pilot:
            ready = await _until(lambda: bool(app.jobs) and all(
                job.status_known for job in app.jobs), 10, pilot)
            check("every Job's status is known", ready, "")
            await pilot.pause(0.3)
            table = app.query_one("#job_table", JobTree)
            row = table.cursor_coordinate.row
            offset = table.scroll_offset.y
            visible = table.scrollable_content_region.height
            check("the selected Label is the newest-file Job, which sorts last",
                  app.selected_label == "j39", f"{app.selected_label!r}")
            check("its row is in view: scroll_offset.y <= row < offset + visible rows",
                  offset <= row < offset + visible,
                  f"row={row} offset={offset} visible={visible}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for i in range(40):
            d = _water_job(root, f"j{i:02d}")
            # This test is about the row, not about a flag: the fixture asks
            # for no frequencies, so no attention message wraps in the
            # summary and squeezes the list at 24 rows.
            (d / "job.inp").write_text(
                "! B97-3c Opt PAL4\n%maxcore 2000\n* xyz 0 1\nO 0 0 0\n*\n")
            # File systems may stamp two writes in the same tick: order the
            # jobs explicitly, so the newest-file Job is also the last row.
            _stamp(d / "job.inp", 7200 - i)
            _stamp(d / "job.out", 3600 - i)
        asyncio.run(drive(root))


def test_the_tui_starts_on_an_empty_root():
    print("\nthe start: an empty root opens with no selection and no error "
          "(#212, #216)")
    import asyncio
    import tempfile
    from pathlib import Path

    from chemchi.tui.app import JobTree, MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(120, 40)) as pilot:
            check("the first full scan finishes", await _until(
                lambda: app._last_full_scan is not None, 10, pilot), "")
            await pilot.pause(0.2)
            table = app.query_one("#job_table", JobTree)
            check("the first pass leaves no selection",
                  app.selected_label is None, f"{app.selected_label!r}")
            check("the table has no rows", table.row_count == 0, f"{table.row_count}")

    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(drive(Path(tmp)))

BLACK_BOX_TESTS = []

SLOW_TESTS = []

TESTS = [
    "test_the_tui_opens_on_the_newest_file_job",
    "test_the_jobs_pane_rebuilds_once_a_pass_ends",
    "test_the_tui_scrolls_the_opening_row_into_view",
    "test_the_tui_starts_on_an_empty_root",
    "test_the_tui_saves_its_cache_early",
    "test_the_tui_starts_from_the_cache",
    "test_the_tui_runs_headless",
    "test_the_tui_scrubs_a_path",
    "test_the_tui_cycles_real_modes",
    "test_the_tui_selects_atoms_by_number",
    "test_the_tui_searches_the_job_list",
    "test_the_tui_sorts_the_job_list",
    "test_the_tui_sort_starts_at_the_top",
    "test_the_tui_warns_on_every_start_unless_silenced",
    "test_the_tui_opens_the_selected_jobs_input",
    "test_the_tui_survives_a_missing_geometry_pane",
    "test_the_tui_deletes_a_file_row",
    "test_the_tui_deletes_a_folder_row",
    "test_the_tui_deletes_a_running_job_after_a_warning",
    "test_the_tui_refuses_to_delete_a_gone_row",
    "test_the_tui_deletes_through_a_link_only_the_link",
    "test_the_tui_reports_a_partial_delete_failure",
    "test_the_tui_tells_the_agent_what_it_shows",
    "test_the_tui_publishes_its_scan_cost",
    "test_the_tui_publishes_the_numbering_it_shows",
    "test_the_tui_publishes_an_edit_command",
    "test_the_tui_picks_atoms_by_click",
    "test_the_tui_shares_its_group_with_an_agent",
    "test_the_tui_shows_a_running_crest_search_provisional",
    "test_the_tui_follows_a_running_crest_searchs_conformers",
    "test_the_tui_scrubs_an_ensemble",
    "test_the_tui_scrubs_docker_poses",
    "test_the_tui_charts_a_multi_guest_docker_job",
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
