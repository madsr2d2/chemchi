"""What the Consent block's `crest_ok` and the plan's consent line report: only
a conformer search with a recorded acceptance for the
identity the plan would derive now. Every expected value is a literal."""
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
    _crest_copies_prepared,
    _crest_plan,
    _finished_supplied_search,
    _one_molecule_flexible_folder,
    _plan_one_flexible,
    _plan_two_flexible,
    _prepare_crest,
    _with_prepared_crest,
    bench_arm_standins,
    explore_route,
    one_molecule_plan,
    one_molecule_rigid_folder,
    route_xtb,
    run_json,
)

PLAN_FLAGS = ("--conformers", "2")


def _accepted(folder):
    """The file's `crest_ok` list."""
    import json
    from pathlib import Path

    return json.loads((Path(folder) / "candidates.json").read_text())[
        "consent"]["crest_ok"]


def _plan(root, folder, *flags):
    """`explore --plan` with the suite's stand-ins, the prepared searches in
    place for a derive."""
    crest = _crest_copies_prepared(root)
    with _with_prepared_crest(root, root / "prepared"):
        return _crest_plan(root, folder, *PLAN_FLAGS, *flags, crest=crest)


def _plan_consent_line(out):
    """The plan's consent line, from standard output."""
    return next((line for line in out.splitlines()
                 if line.startswith("consent:")), "")


def _consent_before_count(out):
    """The plan's consent line without the worst-case point count it ends
    with, for the tests that read what the line says about acceptance."""
    return _plan_consent_line(out).split("; worst-case points ")[0]


def _one_flexible(root):
    """A flexible A with a rigid B, one search accepted and finished."""
    folder = _plan_one_flexible(root)
    _prepare_crest(root, "A", conformers=2)
    code, out, err = _plan(root, folder, "--crest-ok", "A")
    assert code == 0, (out, err)
    return folder


def _entries_not_accepted(root):
    """A finished, reused search is accepted only while its entry in
    `crest/consent.json` is a dict whose digest is the current identity's."""
    import json

    folder = _one_flexible(root)
    good = (folder / "crest" / "consent.json").read_bytes()
    check("a search the plan accepted is reported, and a rerun with no flag "
          "(a resume after the search finished) keeps it",
          _accepted(folder) == ["A"]
          and _plan(root, folder)[0] == 0 and _accepted(folder) == ["A"],
          f"{_accepted(folder)}")
    for label, text in (
            ("a missing file", None),
            ("malformed JSON", "{not json"),
            ("a non-dict entry", json.dumps({"A": "yes"})),
            ("an entry with no digest", json.dumps({"A": {"accepted": "x"}})),
            ("a stale-identity digest",
             json.dumps({"A": {"digest": "0" * 64, "accepted": "x"}}))):
        path = folder / "crest" / "consent.json"
        if text is None:
            path.unlink()
        else:
            path.write_text(text)
        code, out, err = _plan(root, folder)
        check(f"{label} is not an acceptance: crest_ok is empty and the "
              "line says none",
              code == 0 and _accepted(folder) == []
              and _consent_before_count(out).endswith(
                  "conformer search accepted for none"),
              f"{code} {_plan_consent_line(out)} {_accepted(folder)}")
    # A resume cut between the consent write and the search folder: the
    # entry is there, the search folder is not, and no flag is passed.
    import shutil

    (folder / "crest" / "consent.json").write_bytes(good)
    shutil.rmtree(folder / "crest" / "A")
    code, out, err = _plan(root, folder)
    check("a resume cut between the consent and the search folder derives "
          "the search on the recorded acceptance and reports it",
          code == 0 and _accepted(folder) == ["A"]
          and _consent_before_count(out).endswith("conformer search accepted for A"),
          f"{code} {(out + err)[-300:]} {_accepted(folder)}")


def _two_flexible(root):
    """Two flexible partners with no search yet: both are asked for."""
    import shutil

    folder = _plan_two_flexible(root, 7, 3)
    reused = root / "reused"
    shutil.copytree(folder, reused / "reaction")
    code, out, err = _crest_plan(root, folder, *PLAN_FLAGS)
    check("two finished searches reused with no recorded acceptance are "
          "not accepted",
          code == 0 and _accepted(folder) == []
          and "accepted for none" in _plan_consent_line(out),
          f"{code} {(out + err)[-300:]} {_accepted(folder)}")
    shutil.rmtree(folder / "crest" / "A")
    shutil.rmtree(folder / "crest" / "B")
    before = (folder / "candidates.json").read_bytes()
    _prepare_crest(root, "A", conformers=2)
    _prepare_crest(root, "B", conformers=2)
    code, out, err = _plan(root, folder, "--crest-ok", "A")
    check("a partial acceptance (--crest-ok A while B also needs a search) is "
          "refused with candidates.json unchanged and no consent written",
          code == 2 and (folder / "candidates.json").read_bytes() == before
          and not (folder / "crest" / "consent.json").exists(),
          f"{code} {(out + err)[-300:]}")
    code, out, err = _plan(root, folder, "--crest-ok", "all")
    check("--crest-ok all accepts both partners, in A, B order",
          code == 0 and _accepted(folder) == ["A", "B"]
          and _consent_before_count(out).endswith(
              "conformer search accepted for A, B"),
          f"{code} {(out + err)[-300:]} {_accepted(folder)}")
    # A search folder copied elsewhere without its consent entry.
    copy = root / "copy" / "reaction"
    shutil.copytree(folder, copy)
    (copy / "crest" / "consent.json").unlink()
    code, out, err = _crest_plan(root, copy, *PLAN_FLAGS)
    check("a copied search folder with no consent entry reuses its searches "
          "and accepts none",
          code == 0 and _accepted(copy) == []
          and _consent_before_count(out).endswith("conformer search accepted for none"),
          f"{code} {(out + err)[-300:]} {_accepted(copy)}")


def _no_search_to_accept(root):
    """A rigid partner and a supplied pool have no search to accept."""
    import json
    from pathlib import Path

    folder = one_molecule_rigid_folder(root / "rigid")
    code, out, err = one_molecule_plan(root / "rigid", folder)
    check("a rigid molecule accepts no search",
          code == 0 and _accepted(folder) == []
          and _consent_before_count(out).endswith("conformer search accepted for none"),
          f"{code} {(out + err)[-300:]}")
    flexible = _one_molecule_flexible_folder(root / "supplied")
    source = _finished_supplied_search(root / "supplied", flexible)
    # A leftover acceptance of A must not count for a supplied pool.
    crest_dir = Path(flexible) / "crest"
    crest_dir.mkdir()
    (crest_dir / "consent.json").write_text(json.dumps(
        {"A": {"digest": "0" * 64, "accepted": "x"}}))
    code, out, err = one_molecule_plan(
        root / "supplied", flexible, "--pool", str(source),
        "--crest", str(root / "no-such-crest"))
    check("a supplied pool is never accepted, whatever consent.json holds",
          code == 0 and _accepted(flexible) == [],
          f"{code} {(out + err)[-300:]}")


def test_crest_consent_reports_only_current_recorded_acceptance():
    print("\n#410: crest_ok names only the partners whose search has a "
          "recorded acceptance for the identity the plan would derive now")
    import tempfile
    from pathlib import Path

    for part in (_entries_not_accepted, _two_flexible, _no_search_to_accept):
        with tempfile.TemporaryDirectory() as tmp:
            part(Path(tmp))


def _json_plan(root, folder, *flags):
    return run_json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                     "explore", str(folder), *flags])


def test_the_plan_and_ts_documents_carry_the_consent_block():
    print("\n#410: the --plan and the planning --ts documents carry the "
          "consent block under their own key set")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_one_flexible(root, keep=False)
        _prepare_crest(root, "A", conformers=2)
        crest = _crest_copies_prepared(root)
        tools = ["--orca", str(bench_arm_standins(root)["orca"]),
                 "--xtb", str(route_xtb(root)), "--crest", str(crest),
                 "--cores", "1"]
        with _with_prepared_crest(root, root / "prepared"):
            code, document, err = _json_plan(
                root, folder, "--plan", "--crest-ok", "A", *PLAN_FLAGS, *tools)
        keys = ["candidates", "ceiling", "consent", "crest", "folder",
                "grids", "new_grids", "notes", "pool", "pose_labels",
                "poses", "schema", "starts", "tier", "worst_case_points"]
        check("the --plan document's keys are exactly these, consent among them",
              code == 0 and document is not None
              and sorted(document) == keys,
              f"{code} {sorted(document or {})} {err[-200:]}")
        block = (document or {}).get("consent") or {}
        check("its consent block has the four nested keys and these values: "
              "the fixture's region, the --conformers flag, and the one "
              "search accepted",
              block == {"supplied": ["region", "conformers"],
                        "defaults": ["bounds", "starts", "ceiling", "poses"],
                        "unknown": ["solvent"], "crest_ok": ["A"]},
              f"{block}")
        with _with_prepared_crest(root, root / "prepared"):
            code, ts_document, err = _json_plan(
                root, folder, "--ts", "--ceiling", "200", *tools)
        check("a planning --ts document carries the block, the ceiling "
              "now supplied and the search still accepted",
              (ts_document or {}).get("consent") == {
                  "supplied": ["region", "ceiling", "conformers"],
                  "defaults": ["bounds", "starts", "poses"],
                  "unknown": ["solvent"], "crest_ok": ["A"]},
              f"{code} {(ts_document or {}).get('consent')} {err[-200:]}")


def _as_schema_two(folder):
    """The folder's Candidates as a schema-2 file: no block. A literal edit
    of the JSON, not a writer."""
    import json
    from pathlib import Path

    path = Path(folder) / "candidates.json"
    document = json.loads(path.read_text())
    document.pop("consent")
    document["schema"] = 2
    path.write_text(json.dumps(document, indent=1) + "\n")


def _ts_tools(root):
    return ["--orca", str(bench_arm_standins(root)["orca"]),
            "--xtb", str(route_xtb(root)),
            "--crest", str(_crest_copies_prepared(root)), "--cores", "1"]


def _ts(root, folder, *flags):
    with _with_prepared_crest(root, root / "prepared"):
        return _json_plan(root, folder, "--ts", *flags, *_ts_tools(root))


def _the_ts_planning_branches(root):
    folder = _plan_one_flexible(root, keep=False)
    _prepare_crest(root, "A", conformers=2)
    crest = _crest_copies_prepared(root)
    with _with_prepared_crest(root, root / "prepared"):
        first = _crest_plan(root, folder, "--crest-ok", "A", crest=crest)
    assert first[0] == 0, first
    implicit = ("consent: supplied region, solvent; defaults bounds, starts, "
                "ceiling, poses, conformers; unknown none; conformer search "
                "accepted for A")
    code, document, err = _ts(root, folder, "--crest-ok", "A")
    check("a --ts that replans returns the consent block under its JSON key",
          code == 0 and document is not None
          and document["consent"] == {
              "supplied": ["region", "solvent"],
              "defaults": ["bounds", "starts", "ceiling", "poses",
                           "conformers"],
              "unknown": [], "crest_ok": ["A"]},
          f"{code} {(document or {}).get('consent')} {err[-200:]}")
    code, text, err = _ts_text(root, folder, "--crest-ok", "A")
    consent_lines = [line for line in text.splitlines()
                     if line.startswith(implicit + "; worst-case points ")]
    check("the replan prints the line with its worst-case point count, "
          "between the crest lines and the plan line",
          code == 0 and consent_lines
          and text.index("crest/A") < text.index(consent_lines[0])
          < text.index("plan: "),
          f"{code} {_plan_consent_line(text)} {err[-200:]}")
    code, text, err = _ts_text(root, folder, "--crest-ok", "A",
                               "--ceiling", "200")
    override = ("consent: supplied region, solvent, ceiling; defaults "
                "bounds, starts, poses, conformers; unknown none; conformer "
                "search accepted for A")
    check("--ts --ceiling 200 replans and prints the line with the ceiling "
          "supplied",
          code == 0 and any(line.startswith(override)
                            and "; worst-case points " in line
                            for line in text.splitlines()),
          f"{code} {_plan_consent_line(text)} {err[-200:]}")
    code, text, err = _ts_text(root, folder)
    check("a --ts with no trigger does not plan: no consent line",
          code == 0 and "consent:" not in text, f"{code} {text[-300:]}")
    code, document, err = _ts(root, folder)
    check("and its JSON has no consent key",
          code == 0 and document is not None and "consent" not in document,
          f"{code} {sorted(document or {})}")


def _ts_text(root, folder, *flags):
    with _with_prepared_crest(root, root / "prepared"):
        return explore_route(root, folder, "--ts", *flags, *_ts_tools(root))


def _the_one_molecule_branch(root):
    folder = one_molecule_rigid_folder(root)
    code, text, err = one_molecule_plan(root, folder)
    line = ("consent: supplied bounds, region, solvent; defaults starts, "
            "ceiling, poses, conformers; unknown none; conformer search "
            "accepted for none")
    check("a one-molecule plan prints the line: poses and conformers are "
          "option provenance, defaults on a fresh enumeration whatever the "
          "pool size",
          code == 0 and _plan_consent_line(text).startswith(line)
          and "; worst-case points " in _plan_consent_line(text),
          f"{code} {_plan_consent_line(text)} {err[-200:]}")
    code, document, err = _json_plan(root, folder, "--plan", "--xtb",
                                     str(route_xtb(root)), "--cores", "1")
    check("and the --plan JSON carries the block",
          code == 0 and (document or {}).get("consent") == {
              "supplied": ["bounds", "region", "solvent"],
              "defaults": ["starts", "ceiling", "poses", "conformers"],
              "unknown": [], "crest_ok": []},
          f"{code} {(document or {}).get('consent')}")


def _status_writes_nothing(root):
    import shutil

    folder = _plan_one_flexible(root)
    older = root / "older" / "reaction"
    shutil.copytree(folder, older)
    _as_schema_two(older)
    for label, target in (("schema-3", folder), ("schema-2", older)):
        path = target / "candidates.json"
        before = (path.read_bytes(), path.stat().st_mtime_ns)
        code, text, err = explore_route(root, target, "--status")
        check(f"--status over a {label} folder leaves candidates.json "
              "byte-identical, mtime included, and prints no consent line",
              code == 0 and "consent:" not in text
              and (path.read_bytes(), path.stat().st_mtime_ns) == before,
              f"{code} {text[-200:]} {err[-200:]}")


def test_implicit_plan_and_status_preserve_consent():
    print("\n#410: --ts that plans prints and returns the consent block, "
          "--ts that does not plan and --status do neither and write nothing")
    import tempfile
    from pathlib import Path

    for part in (_the_ts_planning_branches, _the_one_molecule_branch,
                 _status_writes_nothing):
        with tempfile.TemporaryDirectory() as tmp:
            part(Path(tmp))


SLOW_TESTS = [
    "test_crest_consent_reports_only_current_recorded_acceptance",
    "test_implicit_plan_and_status_preserve_consent",
    "test_implicit_plan_and_status_preserve_consent",
]

BLACK_BOX_TESTS = [
    "test_crest_consent_reports_only_current_recorded_acceptance",
    "test_implicit_plan_and_status_preserve_consent",
    "test_implicit_plan_and_status_preserve_consent",
    "test_the_plan_and_ts_documents_carry_the_consent_block",
]

TESTS = [
    "test_crest_consent_reports_only_current_recorded_acceptance",
    "test_implicit_plan_and_status_preserve_consent",
    "test_the_plan_and_ts_documents_carry_the_consent_block",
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
