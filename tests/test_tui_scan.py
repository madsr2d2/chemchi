"""The TUI's scan decisions (`chemchi.tui.scan`) and the snapshot a full read
publishes (`Job.publish`), with no terminal and no app.

Every test touches a package function in this process, so every one is
internal: `BLACK_BOX_TESTS` is empty. The expected values come from the rules
the scan is documented to follow -- the selected job first and the rest by
what each has left to read, a finished job read only when it was re-run, a
deleted job found by its directory or input -- and from `os.stat`, never from
the module's own answer.
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import FAILURES, check, run_script
from support.fixtures import (
    DONE,
    _CONVERGED,
    _CYCLE,
    _OPT_FREQ,
    _coords,
    _opt,
    _terminal_free_probe,
)

SCAN_MODULES = ("chemchi.tui.scan",)


def _job(root, name, out=None):
    """A job `name` under `root`: its input, and a log of `out` when given."""
    from chemchi.core.job import Job

    folder = root / name
    folder.mkdir(parents=True)
    (folder / "job.inp").write_text(_OPT_FREQ)
    if out is not None:
        (folder / "job.out").write_text(out)
    return Job(folder, "job", root)


def _finished(cycles=2):
    return (_opt(cycles, [-76.1 - 0.1 * n for n in range(cycles)]) + _CONVERGED
            + "\n" + DONE + "\n")


def _liveness(alive=False, queued=False):
    from chemchi.core.liveness import Liveness

    return Liveness(alive, "process", queued=queued)


def test_the_scan_module_stays_terminal_free():
    print("\nthe scan module imports without the terminal or graphics libraries")
    code, output = _terminal_free_probe(SCAN_MODULES)
    lines = output.strip().splitlines()
    refused = [line for line in lines if line.startswith("IMPORT ")]
    check("the scan module imports with the TUI's dependencies refused",
          code == 0 and output.strip().endswith("OK"),
          "; ".join(refused) or (lines[-1] if lines else ""))


def test_a_pass_reads_the_selected_job_first_then_by_what_is_left_to_read():
    print("\nthe read order: the selected job first, then the least left to read")
    from chemchi.tui import scan

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        small = _job(root, "small", "x" * 10)
        big = _job(root, "big", "x" * 5000)
        middle = _job(root, "middle", "x" * 300)
        empty = _job(root, "no_log")
        jobs = [big, middle, small, empty]
        def names(order):
            return [job.label for job in order]

        check("with nothing selected the order is bytes left, ascending",
              names(scan.read_order(jobs, None)) == ["no_log", "small", "middle", "big"],
              f"{names(scan.read_order(jobs, None))}")
        check("the selected job leads, whatever it has left",
              names(scan.read_order(jobs, big)) == ["big", "no_log", "small", "middle"],
              f"{names(scan.read_order(jobs, big))}")
        small.state.offset = 10
        check("a job that has read all of its log has nothing left",
              names(scan.read_order([big, small], None)) == ["small", "big"],
              f"{names(scan.read_order([big, small], None))}")


def test_a_pass_chooses_between_skipping_the_cheap_status_and_a_full_read():
    print("\nthe choice per job: skip, cheap status or full read")
    from chemchi.core import cheap
    from chemchi.core.status import Status
    from chemchi.tui import scan

    def choose(job, liveness, **given):
        options = {"full": False, "selected": None, "beside_label": None,
                   "cheap_status": cheap.CheapStatus(), "now": 1e12,
                   "quiet_after": 600.0}
        options.update(given)
        return scan.choose(job, liveness, **options)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        done = _job(root, "done", _finished())
        done.refresh(_liveness())
        check("the fixture's job reads as finished", done.status is Status.FINISHED,
              f"{done.status}")
        check("a finished job whose log did not move is not read",
              choose(done, _liveness()).kind == scan.SKIP, "")
        check("a full pass reads it anyway",
              choose(done, _liveness(), full=True).kind != scan.SKIP, "")
        check("a process back on it is a re-run: read in full",
              choose(done, _liveness(alive=True)).kind == scan.FULL, "")
        check("a queued job is read in full",
              choose(done, _liveness(queued=True)).kind == scan.FULL, "")
        rerun = root / "done" / "job.out"
        rerun.write_text(_finished(3))
        # A write inside the filesystem's timestamp tick keeps the mtime.
        os.utime(rerun, (done.state.mtime + 10, done.state.mtime + 10))
        moved = choose(done, _liveness())
        check("a log that moved is a re-run: not skipped, its full state dropped "
              "before the cheap status it gets",
              moved.kind == scan.CHEAP and moved.release_first, f"{moved}")

        done.refresh(_liveness())
        check("a finished job is not read again even when it is the selected one",
              choose(done, _liveness(), selected=done).kind == scan.SKIP, "")

        opened = _job(root, "opened", _finished())
        check("the selected job that was never read is read in full",
              choose(opened, _liveness(), selected=opened).kind == scan.FULL, "")
        check("so is the pair view's second job",
              choose(opened, _liveness(), beside_label="opened").kind == scan.FULL, "")
        check("an unselected one gets the cheap status",
              choose(opened, _liveness()).kind == scan.CHEAP, "")

        released = _job(root, "unread", _finished())
        choice = choose(released, _liveness())
        check("a job never read gets the cheap status, as finished",
              choice.kind == scan.CHEAP and choice.answer.status is Status.FINISHED
              and choice.answer.has_out and not choice.release_first,
              f"{choice}")

        running = _job(root, "running", _opt(1, [-76.1]))
        running.refresh(_liveness(alive=True))
        check("a job the last read left running is read once more after its "
              "process goes",
              choose(running, _liveness(alive=False)).kind == scan.FULL,
              f"{running.status}")
        silent = _job(root, "silent", _opt(1, [-76.1]))
        check("a running-looking job under unknown liveness goes to a full read",
              choose(silent, _liveness(alive=None), now=os.stat(
                  root / "silent" / "job.out").st_mtime + 1).kind == scan.FULL, "")


def test_a_pass_releases_the_jobs_the_person_has_left_and_no_others():
    print("\nthe release choice")
    from chemchi.core.status import Status
    from chemchi.tui import scan

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        jobs = {name: _job(root, name, _finished()) for name in
                ("left", "selected", "beside", "alive", "queued", "unread", "ran")}
        for job in jobs.values():
            job.refresh(_liveness())
        jobs["unread"].parsed = False
        jobs["ran"].status = Status.RUNNING
        live = {name: _liveness() for name in jobs}
        live["alive"] = _liveness(alive=True)
        live["queued"] = _liveness(queued=True)
        out = scan.to_release(list(jobs.values()), live, "selected", "beside")
        check("only the parsed job nothing is looking at, with no process and a "
              "settled status, is released",
              [job.label for job in out] == ["left"], f"{[job.label for job in out]}")
        check("the live selection is what counts: another label releases "
              "the old selection",
              "selected" in [job.label for job in scan.to_release(
                  list(jobs.values()), live, "left", "beside")], "")


def test_a_discovery_names_the_new_jobs_and_the_removed_ones():
    print("\nthe discovery diff: new jobs, removed labels, a log found since")
    from chemchi.core.discovery import discover
    from chemchi.core.job import Job
    from chemchi.tui import scan

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        _job(root, "a", _finished())
        _job(root, "b", _finished())
        jobs = [Job.from_ref(ref, root) for ref in discover(root)]
        check("the fixture lists a and b", [j.label for j in jobs] == ["a", "b"], "")
        new, gone = scan.new_and_gone(jobs, discover(root), root)
        check("an unchanged tree adds and removes nothing", not new and not gone,
              f"{new} {gone}")
        _job(root, "c", _finished())
        import shutil
        shutil.rmtree(root / "b")
        new, gone = scan.new_and_gone(jobs, discover(root), root)
        check("a job that appeared is new, as a Job built from its ref",
              [j.label for j in new] == ["c"] and isinstance(new[0], Job),
              f"{[j.label for j in new]}")
        check("a job that vanished is removed, by label", gone == {"b"}, f"{gone}")

        late = _job(root, "late")
        jobs.append(Job.from_ref(next(r for r in discover(root) if r.label == "late"), root))
        check("a job with no log has no log name yet", jobs[-1].state.log_name is None
              or jobs[-1].out_path is None or not jobs[-1].out_path.is_file(), "")
        (late.state.path / "job.out").write_text(_finished())
        scan.new_and_gone(jobs, discover(root), root)
        check("a log found since the job was built is the one it reads now",
              jobs[-1].out_path is not None and jobs[-1].out_path.name == "job.out",
              f"{jobs[-1].out_path}")


def test_a_job_is_gone_when_its_folder_or_its_input_is_gone():
    print("\nthe per-tick stat that drops a deleted job")
    import shutil

    from chemchi.tui import scan

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        kept = _job(root, "kept", _finished())
        no_input = _job(root, "no_input", _finished())
        no_folder = _job(root, "no_folder", _finished())
        (root / "no_input" / "job.inp").unlink()
        shutil.rmtree(root / "no_folder")
        gone = scan.gone_from_disk([kept, no_input, no_folder])
        check("the job with its folder and input stays; the others go",
              gone == {"no_input", "no_folder"}, f"{gone}")
        check("one job is on disk or it is not",
              scan.job_on_disk(kept) and not scan.job_on_disk(no_folder), "")


def test_the_opening_facts_carry_status_liveness_and_the_newest_file_time():
    print("\nthe opening facts: what the opening rule ranks the jobs by")
    from chemchi.tui import scan

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        read = _job(root, "read", _finished())
        unread = _job(root, "unread")
        read.refresh(_liveness(alive=True))
        os.utime(root / "read" / "job.inp", (1000.0, 1000.0))
        os.utime(root / "read" / "job.out", (3000.0, 3000.0))
        os.utime(root / "unread" / "job.inp", (2000.0, 2000.0))
        facts = scan.opening_facts([read, unread])
        check("a read job has its status value, its liveness start and the "
              "newer of input and log",
              facts[0] == ("read", read.status.value, read.liveness.since, 3000.0),
              f"{facts[0]}")
        check("a job no scan has seen has no status and no liveness; the input "
              "is its newest file",
              facts[1] == ("unread", None, None, 2000.0), f"{facts[1]}")


def test_the_scan_rules_for_timing_the_cache_and_the_opening():
    print("\nthe timing rules: progress, cache saves, the opening's end")
    from chemchi.core.status import Status
    from chemchi.tui import scan

    check("a pass has not pushed for less than the progress interval: not due",
          not scan.progress_due(10.0, 10.0 + scan.PROGRESS_APPLY_S / 2), "")
    check("at the interval it is due", scan.progress_due(10.0, 10.25), "")
    check("the cache is saved after a minute, as the TUI documents",
          scan.cache_save_due(True, 0.0, 60.0) and not scan.cache_save_due(True, 0.0, 59.9),
          "")
    check("with the cache off nothing is due",
          not scan.cache_save_due(False, 0.0, 1e9), "")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        known = _job(root, "known", _finished())
        known.set_cheap(Status.FINISHED, _liveness())
        unknown = _job(root, "unknown", _finished())
        check("the first save waits until every job has a status",
              not scan.first_save_due(True, False, [known, unknown])
              and scan.first_save_due(True, False, [known]), "")
        check("and happens once", not scan.first_save_due(True, True, [known]), "")
        check("and not with an empty tree", not scan.first_save_due(True, False, []), "")

    check("a pass walks the tree when it has no listing, or when forced",
          scan.discovery_kind(False, False) == "full"
          and scan.discovery_kind(True, True) == "full"
          and scan.discovery_kind(True, False) == "relist", "")
    check("retires the opening at the first full pass with a job",
          scan.opening_retired(True, True)
          and not scan.opening_retired(False, True)
          and not scan.opening_retired(True, False), "")


def test_the_scan_cost_document_lists_the_slowest_job_first():
    print("\nthe scan-cost document")
    from chemchi.tui import scan

    cost = scan.pass_cost(2.5, 0.75, [("fast", 0.1), ("slow", 1.9), ("mid", 0.5)], 1700.0)
    check("the jobs read are listed slowest first, with their parse time",
          cost["jobs"] == [{"job": "slow", "parse_s": 1.9},
                           {"job": "mid", "parse_s": 0.5},
                           {"job": "fast", "parse_s": 0.1}], f"{cost['jobs']}")
    earlier = {"pass_s": 9.0}
    doc = scan.scan_document(cost, False, earlier, 123, Path("/r"))
    check("a pass that was not full repeats the last full pass's cost",
          doc["last_full"] is earlier and doc["full"] is False
          and doc["pid"] == 123 and doc["root"] == "/r" and doc["pass_s"] == 2.5
          and doc["discover_s"] == 0.75 and doc["updated_unix_s"] == 1700.0,
          f"{doc}")
    check("a full pass is its own last full pass",
          scan.scan_document(cost, True, earlier, 1, Path("/r"))["last_full"] is cost, "")


def test_a_published_snapshot_is_not_changed_by_the_next_read():
    print("\nthe snapshot: a copy of the read, which the next read does not touch")
    from chemchi.core.job import JobSnapshot

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job = _job(root, "run", _opt(2, [-76.1, -76.2], converged=False))
        check("a job never published has no snapshot", job.snapshot is None, "")
        job.refresh(_liveness(alive=True))
        job.publish()
        snapshot = job.snapshot
        check("a publish is a JobSnapshot of the job, parsed, with its label",
              isinstance(snapshot, JobSnapshot) and snapshot.parsed
              and snapshot.label == "run" and snapshot.origin is job, "")
        before = [point.cycle for point in snapshot.state.points]
        check("it holds the cycles read so far", before == [1, 2], f"{before}")

        out = root / "run" / "job.out"
        out.write_text(out.read_text() + _CYCLE.format(n=3) + "\n" + _coords(0.7)
                       + "FINAL SINGLE POINT ENERGY     -76.300000000\n")
        walking = iter(snapshot.state.points)
        next(walking)
        job.refresh(_liveness(alive=True))
        check("the next read adds the cycle to the job and not to the snapshot",
              [p.cycle for p in job.state.points] == [1, 2, 3]
              and [p.cycle for p in snapshot.state.points] == [1, 2], "")
        try:
            rest = list(walking)
        except RuntimeError as error:
            rest = error
        check("an iteration begun on the snapshot before the read finishes "
              "after it", isinstance(rest, list) and len(rest) == 1, f"{rest}")
        job.publish()
        check("the next publish replaces the snapshot as a whole",
              job.snapshot is not snapshot
              and [p.cycle for p in job.snapshot.state.points] == [1, 2, 3], "")
        job.path_view = ("signature", "view")
        check("a snapshot has no cached path view of its own: it reads the job's",
              job.snapshot.path_view == ("signature", "view"), "")
        job.snapshot.path_view = ("other", "view")
        check("and a view it caches stays on the job",
              job.path_view == ("other", "view"), f"{job.path_view}")
        job.release()
        check("dropping the full state drops the snapshot", job.snapshot is None, "")


def test_a_point_filled_after_a_publish_leaves_the_snapshot_as_it_was():
    print("\nthe snapshot: a point the next read fills in place is a copy, "
          "and an unchanged point keeps its copy")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # The read ends after cycle 2's coordinates and before its energy.
        job = _job(root, "run", "\n".join([
            _CYCLE.format(n=1), _coords(0.0),
            "FINAL SINGLE POINT ENERGY     -76.100000000",
            _CYCLE.format(n=2), _coords(0.1)]) + "\n")
        job.refresh(_liveness(alive=True))
        job.publish()
        first = job.snapshot
        before = [(p.cycle, p.energy) for p in first.state.points]
        check("the publish holds cycle 2 with no energy yet",
              before == [(1, -76.1), (2, None)], f"{before}")

        out = root / "run" / "job.out"
        out.write_text(out.read_text() + "FINAL SINGLE POINT ENERGY     -76.200000000\n")
        job.refresh(_liveness(alive=True))
        after = [(p.cycle, p.energy) for p in first.state.points]
        check("the next read gives the job's point its energy and not the snapshot's",
              [p.energy for p in job.state.points] == [-76.1, -76.2]
              and after == before and first.state.final_energy == -76.1,
              f"{after}, final {first.state.final_energy}")

        job.publish()
        second = job.snapshot
        one, two = list(first.state.points), list(second.state.points)
        check("the next publish holds the filled point",
              [(p.cycle, p.energy) for p in two] == [(1, -76.1), (2, -76.2)], "")
        check("a point the read did not change is the same object in both, "
              "so a pane following it by identity sees no change",
              two[0] is one[0], "")
        check("the point the read filled is a new object", two[1] is not one[1], "")
        check("a point's atoms are shared with the job, for a pending edit's identity",
              two[1].atoms is list(job.state.points)[1].atoms, "")
        job.publish()
        check("a publish with nothing read keeps every point's copy",
              all(a is b for a, b in zip(job.snapshot.state.points, two)), "")


def test_cheap_status_disk_cache_and_fast_tail():
    print("\nCheapStatus uses 4 KB fast tail for terminal logs and persists to disk")
    from chemchi.core import cheap
    from chemchi.core.status import Status

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job_dir = root / "done"
        job_dir.mkdir()
        (job_dir / "job.inp").write_text("! SP\n* xyz 0 1\nH 0 0 0\n*\n")
        # > 10 KB log so the 4 KB fast tail path is exercised.
        (job_dir / "job.out").write_text(
            ("padding line " * 10 + "\n") * 120 + DONE + "\n")
        cache_file = root / "cheap-status.json"

        first = cheap.CheapStatus()
        ans = first.answer(job_dir, "job", "orca", "job.out", _liveness(alive=False))
        check("4 KB fast tail recognises finished ORCA log",
              ans is not None and ans.status is Status.FINISHED and ans.has_out,
              f"{ans}")
        first.save_cache(cache_file)
        check("save_cache writes the cheap-status cache file", cache_file.is_file())

        second = cheap.CheapStatus()
        second.load_cache(cache_file)
        ans2 = second.answer(job_dir, "job", "orca", "job.out", _liveness(alive=False))
        check("loaded cache answers without populating _tails (no file read)",
              ans2 is not None and ans2.status is Status.FINISHED and not second._tails,
              f"{ans2}, tails={len(second._tails)}")

        # Replacing the log invalidates the persisted stamp.
        (job_dir / "job.out").write_text("ORCA finished by error termination in SCF\n")
        ans3 = second.answer(job_dir, "job", "orca", "job.out", _liveness(alive=False))
        check("a changed log bypasses stale cache and reads FAILED",
              ans3 is not None and ans3.status is Status.FAILED, f"{ans3}")


BLACK_BOX_TESTS = []

TESTS = [
    "test_the_scan_module_stays_terminal_free",
    "test_a_pass_reads_the_selected_job_first_then_by_what_is_left_to_read",
    "test_a_pass_chooses_between_skipping_the_cheap_status_and_a_full_read",
    "test_a_pass_releases_the_jobs_the_person_has_left_and_no_others",
    "test_a_discovery_names_the_new_jobs_and_the_removed_ones",
    "test_a_job_is_gone_when_its_folder_or_its_input_is_gone",
    "test_the_opening_facts_carry_status_liveness_and_the_newest_file_time",
    "test_the_scan_rules_for_timing_the_cache_and_the_opening",
    "test_the_scan_cost_document_lists_the_slowest_job_first",
    "test_a_published_snapshot_is_not_changed_by_the_next_read",
    "test_a_point_filled_after_a_publish_leaves_the_snapshot_as_it_was",
    "test_cheap_status_disk_cache_and_fast_tail",
]

SLOW_TESTS = []


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS))
