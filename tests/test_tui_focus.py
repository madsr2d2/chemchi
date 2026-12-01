"""The TUI's focus decisions (`chemchi.tui.focus`) and the view document it
publishes (`chemchi.tui.viewdoc`), with no terminal and no app.

Every test touches a package function in this process, so every one is
internal: `BLACK_BOX_TESTS` is empty. Expected values come from the behaviour
the focus and view tests describe -- a request outside the root is refused, a
job not yet seen waits for one rediscovery and is refused after the wait, a
pair waits for both jobs, a view names the keys `chemchi view` reads -- and
from geometry worked by hand (a right angle at the origin), never from the
modules' own output.
"""
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import FAILURES, check, run_script
from support.fixtures import _terminal_free_probe

FOCUS_MODULES = ("chemchi.tui.focus", "chemchi.tui.viewdoc")

# The keys of a view document, as the view tests and `chemchi view` read them.
VIEW_KEYS = {
    "schema", "pid", "host", "root", "scanning", "job", "geometry", "mode",
    "selection", "measurement", "group", "as_xyz", "as_select", "atoms_shown",
    "selection_atoms", "as_measure", "as_edit", "as_build", "selection_note",
    "draft", "qm_change", "as_derive", "beside", "picks", "focus",
}


def _stub_job(root, name, *, known=True, parsed=True):
    """A stand-in for a Job: the file it is read from and what a scan knows."""
    return SimpleNamespace(file=Path(root) / name / "job.inp", label=name,
                           status_known=known, parsed=parsed)


def _request(root, name, beside=None, **more):
    from chemchi.tui import focus

    doc = {"file": str(Path(root) / name / "job.inp"), **more}
    if beside is not None:
        doc["beside"] = {"file": str(Path(root) / beside / "job.inp")}
    return focus.check(doc, Path(root).resolve())


def test_the_focus_and_view_modules_stay_terminal_free():
    print("\nthe focus and view modules import without the terminal or graphics libraries")
    code, output = _terminal_free_probe(FOCUS_MODULES)
    lines = output.strip().splitlines()
    refused = [line for line in lines if line.startswith("IMPORT ")]
    check("both import with the TUI's dependencies refused",
          code == 0 and output.strip().endswith("OK"),
          "; ".join(refused) or (lines[-1] if lines else ""))


def test_a_request_outside_the_root_is_refused_with_its_reason():
    print("\na focus request outside the TUI's root is refused")
    from chemchi.tui import focus

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        outside = focus.check({"file": "/elsewhere/job.inp"}, root)
        check("a file outside the root is refused, naming it and the root",
              outside == f"/elsewhere/job.inp is outside the TUI's root {root}",
              f"{outside!r}")
        second = focus.check({"file": str(root / "a" / "job.inp"),
                              "beside": {"file": "/elsewhere/b.inp"}}, root)
        check("a pair whose second file is outside the root is refused as well",
              second == f"/elsewhere/b.inp is outside the TUI's root {root}",
              f"{second!r}")
        inside = focus.check({"file": str(root / "a" / "job.inp"), "cycle": 2,
                              "point": 3, "atoms": [0, 1], "group": [2], "mode": 1},
                             root)
        check("a request inside the root keeps the keys it gave, point first",
              isinstance(inside, focus.Request)
              and inside.path == root / "a" / "job.inp"
              and inside.select == (("point", 3), ("cycle", 2))
              and inside.atoms == [0, 1] and inside.group == [2]
              and inside.mode == 1 and inside.beside_path is None, f"{inside!r}")


def test_a_request_for_a_job_not_yet_seen_waits_then_rediscovers_then_is_refused():
    print("\nthe wait for a job not seen yet: one rediscovery, then a refusal")
    from chemchi.tui import focus

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        request = _request(root, "draft")
        jobs = [_stub_job(root, "other")]

        def decide(waited, rescanned, listed=jobs):
            return focus.decide(request, listed, waited=waited,
                                rescanned=rescanned, scanning=False)

        first = decide(0.0, False)
        check("a job not found asks for one rediscovery at once",
              first.kind == focus.REDISCOVER, f"{first}")
        during_scan = focus.decide(request, jobs, waited=0.0,
                                   rescanned=False, scanning=True)
        check("a job not found while a scan is already running waits instead "
              "of spending its rediscovery",
              during_scan.kind == focus.WAIT and not during_scan.scan,
              f"{during_scan}")
        late_during_scan = focus.decide(request, jobs, waited=focus.FOCUS_WAIT_S,
                                        rescanned=False, scanning=True)
        check("an absent job while a live scan runs still expires at the deadline",
              late_during_scan.kind == focus.REFUSE, f"{late_during_scan}")
        again = decide(1.0, True)
        check("with the rediscovery asked, it only waits", again.kind == focus.WAIT
              and not again.scan, f"{again}")
        late = decide(focus.FOCUS_WAIT_S, True)
        check("after FOCUS_WAIT_S it is refused, naming the file and the root",
              late.kind == focus.REFUSE
              and late.message == f"{root / 'draft' / 'job.inp'} not found under "
                                  f"{root} within 10 s", f"{late}")
        check("just under FOCUS_WAIT_S it still waits",
              decide(focus.FOCUS_WAIT_S - 0.01, True).kind == focus.WAIT, "")
        check("FOCUS_WAIT_S is the ten seconds the agent is told",
              focus.FOCUS_WAIT_S == 10.0, "")

        found = [_stub_job(root, "draft", known=False)]
        check("a job found but with no status yet waits, with no rediscovery",
              decide(0.0, False, found).kind == focus.WAIT, "")
        check("while the first scan pass is running an absent job waits instead "
              "of expiring or spending its rediscovery",
              focus.decide(request, jobs, waited=focus.FOCUS_WAIT_S * 5,
                           rescanned=False, scanning=True,
                           first_pass=True).kind == focus.WAIT
              and focus.decide(request, jobs, waited=focus.FOCUS_WAIT_S * 5,
                               rescanned=True, scanning=True,
                               first_pass=True).kind == focus.WAIT, "")
        ready = decide(0.0, False, [_stub_job(root, "draft", parsed=False)])
        check("a job with a status is shown, parsed or not: the opened job is "
              "read in full by the scan",
              ready.kind == focus.APPLY and ready.job.label == "draft"
              and ready.other is None and ready.hold is None, f"{ready}")


def test_a_pair_request_waits_for_the_second_job():
    print("\nthe pair request: both jobs, the second read in full")
    from chemchi.tui import focus

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        request = _request(root, "first", beside="second")
        first = _stub_job(root, "first")

        def decide(waited, listed, rescanned=False, scanning=False):
            return focus.decide(request, listed, waited=waited,
                                rescanned=rescanned, scanning=scanning)

        missing = decide(0.0, [first])
        check("a second job not seen asks for the rediscovery",
              missing.kind == focus.REDISCOVER, f"{missing}")
        check("and is refused after the wait, naming the second file",
              decide(10.0, [first], rescanned=True).message
              == f"{root / 'second' / 'job.inp'} not found under {root} within 10 s", "")
        unseen = decide(0.0, [first, _stub_job(root, "second", known=False)])
        check("a second job with no status waits", unseen.kind == focus.WAIT, "")

        unread = [first, _stub_job(root, "second", parsed=False)]
        waiting = decide(1.0, unread)
        check("a second job with a status but not read waits, is held open for "
              "the scan and a scan is asked for",
              waiting.kind == focus.WAIT and waiting.hold == "second" and waiting.scan,
              f"{waiting}")
        check("a scan already running is not asked for again",
              not decide(1.0, unread, scanning=True).scan, "")
        still = decide(focus.FOCUS_WAIT_S * 5, unread, scanning=True)
        check("a second job unread while a normal live scan runs still expires "
              "at the deadline",
              still.kind == focus.REFUSE and still.beside_label == "second",
              f"{still}")
        first_pass_wait = focus.decide(
            request, unread, waited=focus.FOCUS_WAIT_S * 5,
            rescanned=False, scanning=True, first_pass=True)
        check("a second job unread during the startup first pass waits",
              first_pass_wait.kind == focus.WAIT
              and first_pass_wait.hold == "second" and not first_pass_wait.scan,
              f"{first_pass_wait}")
        refused = decide(10.0, unread)
        check("a second job not read within the wait is refused, naming it",
              refused.kind == focus.REFUSE and refused.beside_label == "second"
              and refused.hold == "second"
              and refused.message == f"{root / 'second' / 'job.inp'} was not read "
                                     "within 10 s", f"{refused}")
        ready = decide(1.0, [first, _stub_job(root, "second")])
        check("both read: the pair is applied, the second job held",
              ready.kind == focus.APPLY and ready.job.label == "first"
              and ready.other.label == "second" and ready.hold == "second", f"{ready}")
        check("the first job is not checked for a read, only for a status",
              decide(1.0, [_stub_job(root, "first", parsed=False),
                           _stub_job(root, "second")]).kind == focus.APPLY, "")


def test_a_request_asks_for_picks_checked_against_the_geometry():
    print("\nthe picks a request asks for")
    from chemchi.tui import focus

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        request = _request(root, "a", atoms=[0, 2], group=[1, 2])
        got = focus.picks(request, 3)
        check("atoms and a group inside the geometry are picked, with no note",
              got.atoms == (0, 2) and got.group == frozenset({1, 2}) and not got.notes,
              f"{got}")
        got = focus.picks(_request(root, "a", atoms=[0, 7], group=[1, 9]), 3)
        check("an atom off the geometry is not picked and a note says why",
              got.atoms == () and len(got.notes) == 2
              and got.notes[0].startswith("atoms not picked:"), f"{got}")
        check("a group atom off the geometry is not shown and the note says "
              "how many atoms there are",
              got.group is None and got.notes[-1] == "group not shown: an atom is "
              "out of range (the geometry has 3 atoms)", f"{got}")
        check("a pair request has no group to show or to note",
              focus.picks(_request(root, "a", group=[9]), 3, with_group=False)
              == focus.Picks(), "")
        second, notes = focus.beside_picks(
            _request(root, "a", beside="b", atoms=[0]), 2, "b")
        check("a pair's second picks are none unless its request names atoms",
              second == () and notes == [], f"{second} {notes}")
        request = focus.check({"file": str(root / "a" / "job.inp"),
                               "beside": {"file": str(root / "b" / "job.inp"),
                                          "atoms": [1, 5]}}, root)
        second, notes = focus.beside_picks(request, 2, "b")
        check("a second job's atoms off its geometry are not picked, named by "
              "its label", second == () and len(notes) == 1
              and notes[0].startswith("b's atoms not picked:"), f"{notes}")
        check("the answer's text is what is shown, then each note",
              focus.message("a", None, ["n1", "n2"]) == "showing a; n1; n2"
              and focus.message("a", "b", []) == "showing a | b", "")
        check("a point the chart does not hold is told as such",
              focus.point_note("cycle", 9) == "cycle 9 is not on the chart, "
              "showing the newest", "")


def test_a_request_is_answered_unless_it_is_the_tuis_own_draft():
    print("\nthe answer: published for an agent, never for a draft the TUI showed")
    from chemchi.tui import focus

    doc = {"id": "r1"}
    check("an agent's request is answered with its id, outcome and text",
          focus.answer(doc, True, "showing a", None)
          == {"id": "r1", "ok": True, "message": "showing a"}, "")
    pair = {"id": "r2", "beside": {"file": "/x/b.inp"}}
    check("a pair's answer echoes the second job's label",
          focus.answer(pair, True, "m", "b")["beside"] == "b", "")
    check("or its file when no job by that name was found",
          focus.answer(pair, False, "m", None)["beside"] == "/x/b.inp", "")
    check("a draft the TUI showed answers nobody",
          focus.answer({"id": "r3", "_own": True}, True, "m", None) is None, "")
    check("a refusal is worded for an agent's focus or for a draft",
          focus.refusal_notice({}, "no") == "agent's focus not shown: no"
          and focus.refusal_notice({"_own": True}, "no") == "draft not shown: no", "")
    check("a cancellation notice is worded truthfully for own drafts and agents",
          focus.cancel_notice({}) == f"agent's focus not shown: {focus.CANCELLED_MESSAGE}"
          and focus.cancel_notice({"_own": True})
          == f"draft written but not shown: {focus.CANCELLED_MESSAGE}", "")


def test_pending_focus_has_one_absolute_deadline():
    print("\n#456: one absolute FOCUS_WAIT_S deadline across all pending states "
          "and state transitions, using a supplied clock")
    from chemchi.tui import focus

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        req = _request(root, "first")
        pair_req = _request(root, "first", beside="second")
        t0 = 100.0
        limit = focus.FOCUS_WAIT_S

        # 1. Absent -> expires with file + root, not None.
        doc = {"_since": t0}
        check("absent: before deadline waits (after rediscovery)",
              focus.decide(req, [], waited=focus.elapsed(doc, t0 + limit - 0.01),
                           rescanned=True, scanning=False).kind == focus.WAIT, "")
        exp_absent = focus.decide(req, [], waited=focus.elapsed(doc, t0 + limit),
                                  rescanned=True, scanning=False)
        check("absent: at deadline refuses naming file and root",
              exp_absent.kind == focus.REFUSE
              and exp_absent.message == f"{req.path} not found under {root} within 10 s",
              f"{exp_absent}")

        # 2. Unknown-status -> truthful status message, NEVER 'None not found'.
        doc = {"_since": t0}
        unknown = [_stub_job(root, "first", known=False, parsed=False)]
        check("unknown-status: before deadline waits",
              focus.decide(req, unknown, waited=focus.elapsed(doc, t0 + limit - 0.01),
                           rescanned=True, scanning=False).kind == focus.WAIT, "")
        exp_unk = focus.decide(req, unknown, waited=focus.elapsed(doc, t0 + limit),
                               rescanned=True, scanning=False)
        check("unknown-status: at deadline refuses truthfully (not None not found)",
              exp_unk.kind == focus.REFUSE
              and "None not found" not in exp_unk.message
              and str(req.path) in exp_unk.message
              and "status" in exp_unk.message, f"{exp_unk}")

        # 3. First-unread -> bounded by the same deadline, holds first open.
        doc = {"_since": t0}
        unread_first = [_stub_job(root, "first", known=True, parsed=False)]
        wait_first = focus.decide(req, unread_first,
                                  waited=focus.elapsed(doc, t0 + limit - 0.01),
                                  rescanned=True, scanning=False, first_ready=False)
        check("first-unread: before deadline waits and holds first for full read",
              wait_first.kind == focus.WAIT and wait_first.hold_first == "first"
              and wait_first.scan, f"{wait_first}")
        exp_first = focus.decide(req, unread_first,
                                 waited=focus.elapsed(doc, t0 + limit),
                                 rescanned=True, scanning=False, first_ready=False)
        check("first-unread: at deadline refuses naming first file",
              exp_first.kind == focus.REFUSE
              and exp_first.message == f"{req.path} was not read within 10 s",
              f"{exp_first}")

        # 4. Second-unread -> bounded by the same deadline, echoes beside label.
        doc = {"_since": t0}
        unread_second = [_stub_job(root, "first"), _stub_job(root, "second", parsed=False)]
        check("second-unread: before deadline waits",
              focus.decide(pair_req, unread_second,
                           waited=focus.elapsed(doc, t0 + limit - 0.01),
                           rescanned=True, scanning=False).kind == focus.WAIT, "")
        exp_second = focus.decide(pair_req, unread_second,
                                  waited=focus.elapsed(doc, t0 + limit),
                                  rescanned=True, scanning=False)
        check("second-unread: at deadline refuses naming second file and beside_label",
              exp_second.kind == focus.REFUSE
              and exp_second.beside_label == "second"
              and exp_second.message == f"{pair_req.beside_path} was not read within 10 s",
              f"{exp_second}")

        # 5. Unavailable geometry pane -> bounded by the same deadline.
        doc = {"_since": t0}
        ready_jobs = [_stub_job(root, "first")]
        check("missing pane: before deadline waits",
              focus.decide(req, ready_jobs,
                           waited=focus.elapsed(doc, t0 + limit - 0.01),
                           rescanned=True, scanning=False,
                           pane_ready=False).kind == focus.WAIT, "")
        exp_pane = focus.decide(req, ready_jobs,
                                waited=focus.elapsed(doc, t0 + limit),
                                rescanned=True, scanning=False, pane_ready=False)
        check("missing pane: at deadline refuses naming geometry pane",
              exp_pane.kind == focus.REFUSE
              and "geometry pane" in exp_pane.message, f"{exp_pane}")

        # 6. Transitions across all states never reset `_since`.
        trans = {"_since": t0}
        s1 = focus.decide(pair_req, [], waited=focus.elapsed(trans, t0 + 2.0),
                          rescanned=False, scanning=False)
        s2 = focus.decide(pair_req, [_stub_job(root, "first", known=False, parsed=False),
                                     _stub_job(root, "second", known=False, parsed=False)],
                          waited=focus.elapsed(trans, t0 + 4.0),
                          rescanned=True, scanning=False)
        s3 = focus.decide(pair_req, [_stub_job(root, "first", known=True, parsed=False),
                                     _stub_job(root, "second", known=True, parsed=False)],
                          waited=focus.elapsed(trans, t0 + 6.0),
                          rescanned=True, scanning=False, first_ready=False)
        s4 = focus.decide(pair_req, [_stub_job(root, "first"), _stub_job(root, "second")],
                          waited=focus.elapsed(trans, t0 + limit - 0.01),
                          rescanned=True, scanning=False, first_ready=True,
                          pane_ready=False)
        s5 = focus.decide(pair_req, [_stub_job(root, "first"), _stub_job(root, "second")],
                          waited=focus.elapsed(trans, t0 + limit),
                          rescanned=True, scanning=False, first_ready=True,
                          pane_ready=False)
        check("state transitions share the one absolute deadline and never reset it",
              s1.kind == focus.REDISCOVER and s2.kind == focus.WAIT
              and s3.kind == focus.WAIT and s4.kind == focus.WAIT
              and s5.kind == focus.REFUSE and trans["_since"] == t0
              and s5.beside_label == "second",
              f"{s1.kind} {s2.kind} {s3.kind} {s4.kind} {s5} since={trans['_since']}")


def _values(**given):
    from chemchi.tui import viewdoc

    base = {"pid": 42, "host": "h", "root": "/r", "focus": None}
    base.update(given)
    return viewdoc.ViewValues(**base)


# A right angle at the origin: O at (0, 0, 0), H at (1, 0, 0) and (0, 1, 0).
RIGHT_ANGLE = [("O", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0), ("H", 0.0, 1.0, 0.0)]


def test_the_view_document_holds_every_key_and_names_what_is_shown():
    print("\nthe view document built from plain values")
    import shlex

    from chemchi.tui import viewdoc

    empty = viewdoc.build(_values())
    check("with nothing shown the document still has every key",
          set(empty) == VIEW_KEYS and empty["job"] is None
          and empty["scanning"] is False
          and empty["geometry"] is None and empty["selection"] == []
          and empty["pid"] == 42 and empty["root"] == "/r" and empty["host"] == "h"
          and empty["schema"] == 1, f"{sorted(set(empty) ^ VIEW_KEYS)}")
    scanning_doc = viewdoc.build(_values(scanning=True))
    check("a scanning view document differs from an idle one",
          scanning_doc["scanning"] is True
          and not viewdoc.unchanged(scanning_doc, viewdoc.without_stamp(empty)),
          f"{scanning_doc['scanning']}")

    doc = viewdoc.build(_values(
        job_label="water", job_file="/r/water/job.inp", atoms=RIGHT_ANGLE,
        shown=None, following=True, energy=-80.1, de=-262.5512, de_from="the first geometry",
        picks=(1, 0, 2), group=frozenset({2}), mode={"index": 6, "cm1": -500.0},
        pick_problem=lambda atoms, picked: None))
    check("a shown job names its label, file and geometry",
          doc["job"] == {"label": "water", "file": "/r/water/job.inp"}
          and doc["geometry"] == {"shown": "latest", "following": True, "args": [],
                                  "energy_eh": -80.1, "dE_kj_mol": -262.5512,
                                  "dE_from": "the first geometry"}
          and doc["as_xyz"] == shlex.join(["chemchi", "geom", "/r/water/job.inp"]),
          f"{doc['job']} {doc['geometry']}")
    check("the picks are the selection, with their elements and the job's own label",
          doc["selection"] == [1, 0, 2] and doc["atoms_shown"] == 3
          and doc["selection_atoms"] == [{"atom": 1, "element": "H"},
                                         {"atom": 0, "element": "O"},
                                         {"atom": 2, "element": "H"}]
          and doc["picks"] == [{"job": "water", "atom": 1, "element": "H"},
                               {"job": "water", "atom": 0, "element": "O"},
                               {"job": "water", "atom": 2, "element": "H"}],
          f"{doc['picks']}")
    check("three picks measure an angle of 90 degrees, as drawn by hand",
          doc["measurement"] == {"kind": "angle", "value": 90.0, "unit": "degree"},
          f"{doc['measurement']}")
    check("the commands that stand for the picks are the measure, edit and "
          "select lines",
          doc["as_measure"] == "chemchi measure /r/water/job.inp 1 0 2"
          and doc["as_edit"] == "chemchi edit /r/water/job.inp --set-angle 1 0 2 "
                                "VALUE --draft DIR"
          and doc["as_build"] is None
          and doc["as_select"] == "chemchi select /r/water/job.inp --atoms 2"
          and doc["group"] == [2] and doc["mode"] == {"index": 6, "cm1": -500.0},
          f"{doc['as_measure']!r} {doc['as_edit']!r} {doc['as_select']!r}")
    two = viewdoc.build(_values(job_label="w", job_file="/w", atoms=RIGHT_ANGLE,
                                picks=(0, 1), pick_problem=lambda *_: "no"))
    check("two picks measure a distance of 1 angstrom and offer a build line "
          "and the edit's refusal",
          two["measurement"] == {"kind": "distance", "value": 1.0, "unit": "angstrom"}
          and two["as_build"] == "chemchi build /w --at 0 1 --fragment FRAGMENT "
                                 "--draft DIR"
          and two["selection_note"] == "no", f"{two}")
    off = viewdoc.build(_values(job_label="w", job_file="/w", atoms=RIGHT_ANGLE,
                                picks=(0, 9), pick_problem=lambda *_: "no"))
    check("a pick off the geometry offers no command and no element",
          off["as_measure"] is None and off["as_build"] is None
          and off["selection_atoms"][1] == {"atom": 9, "element": None}, f"{off}")


def test_pending_edits_and_a_qm_change_are_published_for_a_single_job_only():
    print("\nthe pending edits, the QM change and the pair view in the document")
    from chemchi.tui import viewdoc
    from chemchi.tui.editsession import PairState

    single = viewdoc.build(_values(
        job_label="w", job_file="/w", atoms=RIGHT_ANGLE,
        actions=("set distance 0-1", "set angle 1-0-2"),
        qm_change=({0, 1}, {0, 1, 2})))
    check("every pending edit is listed oldest first, the newest as the action",
          single["draft"] == {"action": "set angle 1-0-2",
                              "actions": ["set distance 0-1", "set angle 1-0-2"]},
          f"{single['draft']}")
    check("a QM change names both sides and the command that writes it",
          single["qm_change"] == {"before": [0, 1], "after": [0, 1, 2]}
          and single["as_derive"] == "chemchi derive /w --qm-atoms 0:2 --draft DIR",
          f"{single['qm_change']} {single['as_derive']!r}")

    pair = PairState(labels=("a", "b"), atoms=RIGHT_ANGLE + [("H", 5.0, 5.0, 5.0)],
                     owners=(("a", 0), ("a", 1), ("a", 2), ("b", 0)), first_count=3,
                     files=("/a", "/b"))
    both = viewdoc.build(_values(
        job_label="a", job_file="/a", atoms=RIGHT_ANGLE, pair=pair,
        picks=(0, 1, 2, 3), actions=("x",), qm_change=({0}, {1}),
        pick_problem=lambda *_: None))
    check("the pair view names the second job and every pick with its own job",
          both["beside"] == {"label": "b", "file": "/b", "atoms_shown": 1}
          and both["atoms_shown"] == 3
          and both["picks"] == [{"job": "a", "atom": 0, "element": "O"},
                                {"job": "a", "atom": 1, "element": "H"},
                                {"job": "a", "atom": 2, "element": "H"},
                                {"job": "b", "atom": 0, "element": "H"}],
          f"{both['beside']} {both['picks']}")
    check("its selection and measurement are the first job's: the angle at atom "
          "1 between the right-angle's O and second H is 45 degrees",
          both["selection"] == [0, 1, 2]
          and both["measurement"] == {"kind": "angle", "value": 45.0, "unit": "degree"},
          f"{both['measurement']}")
    check("the pair view is read-only: no command, no edit, no QM change",
          all(both[key] is None for key in ("as_xyz", "as_measure", "as_edit",
                                            "as_build", "as_select", "as_derive",
                                            "draft", "qm_change")), f"{both}")


def test_a_provisional_geometry_has_no_command_standing_for_it():
    print("\na provisional geometry: told what is shown, handed no command")
    from chemchi.tui import viewdoc

    from chemchi.core.paths import PathPoint

    provisional = PathPoint(kind="crest", index=1, label="conformer 1", energy=None,
                            de_kj_mol=0.0, atoms=RIGHT_ANGLE, provisional=True)
    doc = viewdoc.build(_values(job_label="c", job_file="/c", atoms=RIGHT_ANGLE,
                                shown=provisional, picks=(0, 1),
                                pick_problem=lambda *_: None))
    check("every as_ command is None, whatever was picked",
          all(value is None for key, value in doc.items() if key.startswith("as_")),
          f"{doc}")
    check("the geometry says it is provisional, in the pane's words",
          doc["geometry"]["shown"].endswith(" · provisional (not a result)"),
          f"{doc['geometry']}")


def test_two_documents_differing_only_in_their_timestamp_are_unchanged():
    print("\nthe rewrite check: a moved timestamp alone is no change")
    from chemchi.tui import viewdoc

    first = viewdoc.build(_values(job_label="w", job_file="/w", atoms=RIGHT_ANGLE))
    stored = viewdoc.without_stamp(first)
    check("a document never written is changed", not viewdoc.unchanged(first, None), "")
    stamped = dict(first, updated_unix_s=1.0)
    check("the document against the one stored without its stamp is unchanged",
          viewdoc.unchanged(stamped, stored) and "updated_unix_s" not in stored, "")
    later = dict(first, updated_unix_s=2.0)
    check("two stamped documents with different stamps are unchanged",
          viewdoc.unchanged(later, stamped), "")
    moved = viewdoc.build(_values(job_label="w", job_file="/w", atoms=RIGHT_ANGLE,
                                  picks=(0,)))
    check("a document that differs in anything else is changed",
          not viewdoc.unchanged(dict(moved, updated_unix_s=1.0), stored), "")


BLACK_BOX_TESTS = []

TESTS = [
    "test_the_focus_and_view_modules_stay_terminal_free",
    "test_a_request_outside_the_root_is_refused_with_its_reason",
    "test_a_request_for_a_job_not_yet_seen_waits_then_rediscovers_then_is_refused",
    "test_a_pair_request_waits_for_the_second_job",
    "test_a_request_asks_for_picks_checked_against_the_geometry",
    "test_a_request_is_answered_unless_it_is_the_tuis_own_draft",
    "test_pending_focus_has_one_absolute_deadline",
    "test_the_view_document_holds_every_key_and_names_what_is_shown",
    "test_pending_edits_and_a_qm_change_are_published_for_a_single_job_only",
    "test_a_provisional_geometry_has_no_command_standing_for_it",
    "test_two_documents_differing_only_in_their_timestamp_are_unchanged",
]

SLOW_TESTS = []


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS))
