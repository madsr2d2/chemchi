"""The exploration's runtime: the folder lock a writing tier holds, and the
import seam that keeps the plan and status tiers off the route.

The lock's refusal through the command line is pinned in
`tests/test_pot_step_route.py` (`test_a_second_ts_leaves_the_first_routes_record`);
these tests pin what only the lock itself can show: that a tier nested in
the same process takes the record over and hands it back.
"""
import ast
import os
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    check,
    run_script,
)

from chemchi.core import pot_runtime as exruntime
from chemchi.core.pot_shared import PotStepError

_CORE = Path(__file__).resolve().parents[1] / "src" / "chemchi" / "core"


def _kind(folder):
    fields = (Path(folder) / "route.pid").read_text().split()
    return fields[3] if len(fields) > 3 else None


def test_a_folder_lock_refuses_a_live_owner_and_keeps_its_record():
    print("\nruntime: a folder another tier holds refuses the lock")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        # This process stands in for a live route started elsewhere.
        exruntime.write_route_pid(folder)
        before = (folder / "route.pid").read_text()
        try:
            with exruntime.folder_lock(folder, "plan"):
                entered = True
        except PotStepError as exc:
            entered, message = False, str(exc)
        else:
            message = ""
        check("the lock refuses and names the running tier",
              not entered and "another pot ts is running" in message, message)
        check("the running tier's record is untouched",
              (folder / "route.pid").read_text() == before,
              (folder / "route.pid").read_text())
        exruntime.clear_route_pid(folder)


def test_a_folder_lock_nests_in_its_own_process():
    print("\nruntime: a route inside a plan's lock takes the record and hands "
          "it back")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        with exruntime.folder_lock(folder, "plan"):
            outer = _kind(folder)
            with exruntime.folder_lock(folder, "route"):
                inner = _kind(folder)
                running = exruntime.route_owner(folder)
            after = _kind(folder)
            planning = exruntime.route_owner(folder)
        check("the outer lock records a plan", outer == "plan", f"{outer}")
        check("the nested lock records the route, which reads running",
              inner == "route" and running == "running", f"{inner} {running}")
        check("leaving the nested lock records the plan again, which is no "
              "route", after == "plan" and planning is None,
              f"{after} {planning}")
        check("leaving the outer lock removes the record",
              not (folder / "route.pid").exists(), "route.pid left behind")


def test_a_folder_lock_that_cannot_write_holds_nothing():
    print("\nruntime: a lock whose record cannot be written leaves no hold "
          "behind, so the next lock still checks the owner")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "missing"
        try:
            with exruntime.folder_lock(folder, "plan"):
                pass
        except OSError:
            failed = True
        else:
            failed = False
        folder.mkdir()
        # A live owner started elsewhere, which this process stands in for.
        exruntime.write_route_pid(folder)
        try:
            with exruntime.folder_lock(folder, "plan"):
                refused = False
        except PotStepError:
            refused = True
        check("the unwritable lock raises", failed, "no error")
        check("the next lock on the folder still refuses a live owner",
              refused, "the failed lock left the folder held")
        exruntime.clear_route_pid(folder)


def test_the_plan_and_status_tiers_do_not_import_the_route():
    print("\nruntime: pot_plan and pot_status reach the runtime, "
          "never the route")
    # An import graph is the invariant: no command output shows which module
    # a helper lives in, and the route may import the plan only while the
    # plan does not import it back.
    for name in ("pot_plan", "pot_status"):
        tree = ast.parse((_CORE / f"{name}.py").read_text())
        found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                found.add(node.module or "")
                found.update(f"{node.module or ''}.{alias.name}".lstrip(".")
                             for alias in node.names)
            elif isinstance(node, ast.Import):
                found.update(alias.name for alias in node.names)
        hits = sorted(item for item in found if "pot_step_route" in item)
        check(f"{name} imports nothing from pot_step_route", not hits, f"{hits}")


def test_folder_lock_uses_flock_and_atomic_write_preserves_target():
    print("\nruntime: folder_lock enforces flock and atomic_write_text is atomic")
    import fcntl
    import os
    from chemchi.core.pot_shared import atomic_write_text

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        fd = os.open(folder, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                with exruntime.folder_lock(folder, "route"):
                    refused = False
            except PotStepError:
                refused = True
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        check("folder_lock refuses when another fd holds the directory flock",
              refused, "acquired lock despite held flock")

        target = folder / "state.json"
        target.write_text('{"ok": true}\n', encoding="utf-8")
        replaced = atomic_write_text(target, '{"ok": false}\n')
        check("atomic_write_text reports replacement and writes content",
              replaced and target.read_text(encoding="utf-8") == '{"ok": false}\n',
              f"replaced={replaced}")
        leftovers = [p.name for p in folder.iterdir() if p.name != "state.json"]
        check("atomic_write_text leaves no temp files behind",
              not leftovers, f"leftovers={leftovers}")


def test_thermo_entry_uses_last_block_and_rigid_partner_falls_back_to_draft():
    print("\nruntime: _thermo_entry picks the final block and rigid partner falls back to draft")
    from chemchi.core.job import Job
    from chemchi.core.parser import Thermochemistry
    from chemchi.core.pot_plan import _draft_partner_form
    from chemchi.core.reads import _thermo_entry
    from chemchi.build import species as chemistry

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job = Job(root, "job", root, label="ts")
        job.state.thermochemistry.entries = [
            Thermochemistry(temperature=298.15, enthalpy=-53.967964, free_energy=-54.020),
            Thermochemistry(temperature=298.15, enthalpy=-53.985009, free_energy=-54.040),
        ]
        chosen = _thermo_entry(job, 298.15)
        check("_thermo_entry returns the last thermochemistry block at 298.15 K",
              chosen is not None and chosen.enthalpy == -53.985009,
              f"got {chosen}")

        partner_dir = root / "partners" / "B"
        partner_dir.mkdir(parents=True)
        (partner_dir / "job.xyz").write_text(
            "3\nwater\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n",
            encoding="utf-8",
        )
        (partner_dir / "job.inp").write_text(
            "! XTB Opt ALPB(water)\n* xyzfile -1 2 job.xyz\n",
            encoding="utf-8",
        )
        form = _draft_partner_form(
            {"label": "B", "smiles": None}, partner_dir, chemistry)
        check("_draft_partner_form reads geometry, charge, and spin from draft",
              form is not None and len(form.atoms) == 3
              and form.charge == -1 and form.unpaired == 1,
              f"got {form}")


def test_interrupt_signals_stops_children_without_signal_handler_deadlock():
    print("\nruntime: interrupt_signals raises in handler and stops children after unwinding lock")
    import signal
    from chemchi.core import chain
    from chemchi.core.pot_runtime import interrupt_signals

    chain.reset_children()
    caught = False
    try:
        with interrupt_signals():
            handler = signal.getsignal(signal.SIGTERM)
            with chain.CHILDREN._lock:
                # Firing the handler while holding CHILDREN._lock would
                # deadlock if the handler called chain.stop_children().
                assert callable(handler)
                handler(signal.SIGTERM, None)
    except KeyboardInterrupt:
        caught = True
    check("interrupt_signals propagates KeyboardInterrupt without deadlocking",
          caught)
    check("interrupt_signals stops chain children in except KeyboardInterrupt",
          chain.CHILDREN._stopped)
    chain.reset_children()


SLOW_TESTS = []

BLACK_BOX_TESTS = []

TESTS = [
    "test_a_folder_lock_refuses_a_live_owner_and_keeps_its_record",
    "test_a_folder_lock_nests_in_its_own_process",
    "test_a_folder_lock_that_cannot_write_holds_nothing",
    "test_the_plan_and_status_tiers_do_not_import_the_route",
    "test_folder_lock_uses_flock_and_atomic_write_preserves_target",
    "test_thermo_entry_uses_last_block_and_rigid_partner_falls_back_to_draft",
    "test_interrupt_signals_stops_children_without_signal_handler_deadlock",
]


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                                SLOW_TESTS))
