"""The Consent block of `candidates.json` (ADR 0059): which exploration
inputs were supplied, are known defaults or are unknown, and what a schema-2
file is never given. Every expected list is a literal from the issue's table
or its per-name plan rule, never a production helper's answer."""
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
    _explore_entry,
    _explore_folder,
    _one_partner_draft,
    _plan_folder,
    _plan_one_flexible,
    _prepare_crest,
    _propose_enumerate,
    _propose_enumerate_one,
    _route_env,
    _route_plan_run,
    _with_prepared_crest,
    bench_arm_standins,
    explore_route,
    new_smiles_job,
    one_molecule_plan,
    one_molecule_rigid_folder,
    partner_drafts,
    route_xtb,
    run_json,
    run_orcamon,
    screen_env,
    screen_standin,
)

NAMES = ["bounds", "region", "starts", "solvent", "ceiling", "poses",
         "conformers"]
MAPPED = "[OH-:1].[CH2:2]=[O:3]>>[O:1][CH2:2][O-:3]"


def _document(folder, name="candidates.json"):
    import json
    from pathlib import Path

    return json.loads((Path(folder) / name).read_text())


def _block(folder, name="candidates.json"):
    """The three partition lists, in the file's order, as a tuple."""
    block = _document(folder, name)["consent"]
    return (block["supplied"], block["defaults"], block["unknown"])


def _lists(supplied, defaults):
    """A partition as a test states it: the unknown list is what the other
    two leave of the seven names, written out here by independent filtering."""
    return (supplied, defaults,
            [name for name in NAMES
             if name not in supplied and name not in defaults])


def _consent_line(out):
    return next((line for line in out.splitlines()
                 if line.startswith("consent:")), "")


def _legacy(folder, name="candidates.json"):
    """Rewrite a Candidates file as schema 2: no `consent`, the schema the
    reader still accepts. A literal edit of the JSON, not a writer."""
    import json
    from pathlib import Path

    path = Path(folder) / name
    document = json.loads(path.read_text())
    document.pop("consent", None)
    document["schema"] = 2
    path.write_text(json.dumps(document, indent=1) + "\n")


def _pair_root(root, smiles=(("A", "O"), ("B", "C=O"))):
    failed = partner_drafts(root, list(smiles))
    assert failed is None, failed
    return root


def _screen(root, folder, *flags):
    """`explore --screen` over `folder` with the suite's stand-in xtb."""
    screen = screen_standin(root, {})
    with screen_env(root):
        return explore_route(root, folder, "--screen", *flags, "--xtb",
                             str(screen), "--cores", "1")


def _pair_folder(root, *flags, name="reaction"):
    """A two-partner folder as `propose --enumerate` leaves it: water and
    formaldehyde, with `flags` on the enumeration."""
    folder = root / name
    (folder / "partners").mkdir(parents=True)
    for label, smiles in (("A", "O"), ("B", "C=O")):
        written = new_smiles_job(folder, smiles, f"partners/{label}")
        assert written[0] == 0, written
    proposed = _propose_enumerate(folder, *flags)
    assert proposed[0] == 0, proposed
    return folder


def _enumeration_cases(root):
    """Every propose --enumerate argv form of the issue's table."""
    fresh = ["starts", "ceiling", "poses", "conformers"]
    cases = [
        # (flags, supplied, defaults beyond the fresh four, recorded bounds)
        ([], [], ["bounds", "region"], (2, 3, 5)),
        (["--max-form", "2"], ["bounds"], ["region"], (2, 3, 5)),
        (["--max-form=2"], ["bounds"], ["region"], (2, 3, 5)),
        (["--max-break", "0"], ["bounds"], ["region"], (2, 0, 5)),
        (["--max-changes", "5"], ["bounds"], ["region"], (2, 3, 5)),
        (["--max-f", "2"], ["bounds"], ["region"], (2, 3, 5)),
        (["--max-form", "1", "--max-form", "2"], ["bounds"], ["region"],
         (2, 3, 5)),
        (["--atoms", "a0", "b0"], ["region"], ["bounds"], (2, 3, 5)),
        (["--atoms", "a0", "b0", "--max-break=0"], ["bounds", "region"], [],
         (2, 0, 5)),
        (["--product", "OCO"], [], ["bounds", "region"], (2, 3, 5)),
        (["--product", "OCO", "--max-changes", "5"], ["bounds"], ["region"],
         (2, 3, 5)),
    ]
    _pair_root(root)
    for number, (flags, supplied, beyond, bounds) in enumerate(cases):
        label = " ".join(flags) or "no flag"
        out = f"case{number}.json"
        code, text, err = _propose_enumerate(root, *flags, out=out)
        defaults = [name for name in NAMES
                    if name in beyond or name in fresh]
        got = _document(root, out) if code == 0 else {}
        check(f"propose {label}: supplied {supplied}, defaults {defaults}, "
              "solvent unknown, no accepted search",
              code == 0 and _block(root, out) == _lists(supplied, defaults)
              and got["consent"]["crest_ok"] == []
              and got["schema"] == 3
              and list(got)[-1] == "consent",
              f"{code} {(text + err)[-300:]} {got.get('consent')}")
        if "--product" not in flags:
            check(f"propose {label}: the recorded bounds are "
                  f"{bounds} (an explicit zero stays zero)",
                  got["bounds"] == {"max_form": bounds[0],
                                    "max_break": bounds[1],
                                    "max_changes": bounds[2]},
                  f"{got['bounds']}")
        if flags[:2] == ["--max-form", "1"]:
            check("a repeated flag records the last value",
                  got["bounds"]["max_form"] == 2, f"{got['bounds']}")
    # A re-run into the same file changes nothing.
    _propose_enumerate(root, "--max-form", "2", out="rerun.json")
    first = _document(root, "rerun.json")["consent"]
    again = _propose_enumerate(root, "--max-form", "2", out="rerun.json")
    check("a no-op rerun leaves the block as it was",
          again[0] == 0 and _document(root, "rerun.json")["consent"]
          == first and first["supplied"] == ["bounds"],
          f"{first}")


def _mapped_and_one_molecule(root):

    mapped_root = root / "mapped"
    mapped_root.mkdir()
    failed = partner_drafts(mapped_root, [("A", "[OH-]"), ("B", "C=O")])
    code, out, err = _propose_enumerate(mapped_root, "--mapped", MAPPED)
    check("--mapped records bounds supplied, region and the rest default",
          failed is None and code == 0
          and _block(mapped_root) == _lists(
              ["bounds"], ["region", "starts", "ceiling", "poses",
                           "conformers"]),
          f"{failed} {code} {(out + err)[-300:]}")

    one = root / "one"
    one.mkdir()
    made = _one_partner_draft(one, "C1CC1")
    code, out, err = _propose_enumerate_one(
        one, "--max-form", "0", "--max-break", "1", "--atoms", "a0", "a1")
    got = _document(one)
    check("a one-molecule enumeration records its two flags supplied and "
          "its starts, ceiling, poses and conformers as defaults",
          made[0] == 0 and code == 0
          and _block(one) == _lists(
              ["bounds", "region"],
              ["starts", "ceiling", "poses", "conformers"])
          and got["starts"] == 3,
          f"{made} {code} {(out + err)[-300:]} {got.get('consent')}")


def _screen_cases(root, base):
    import shutil

    # The screen: only the solvent moves, whatever way it is spelled.
    spellings = [
        (["--solvent", "none"], None),
        (["--solvent=gas"], None),
        (["--solvent", "gas-phase"], None),
        (["--solvent", "gasphase"], None),
        (["--solvent=water"], "water"),
        (["--solvent", "water", "--ceiling", "100"], "water"),
    ]
    for index, (flags, solvent) in enumerate(spellings):
        copy = root / f"screen{index}"
        shutil.copytree(base, copy)
        code, out, err = _screen(root, copy, *flags)
        got = _document(copy)
        check(f"screen {' '.join(flags)}: only the solvent is supplied "
              f"(a --ceiling here records nothing)",
              code == 0 and got["solvent"] == solvent
              and _block(copy) == _lists(
                  ["region", "solvent"],
                  ["bounds", "starts", "ceiling", "poses", "conformers"])
              and got["ceiling"] is None,
              f"{code} {(out + err)[-300:]} {got['consent']}")
    refused = root / "refused"
    shutil.copytree(base, refused)
    kept = (refused / "candidates.json").read_bytes()
    code, out, err = _screen(root, refused)
    check("a screen with no solvent is refused and writes nothing",
          code == 2 and (refused / "candidates.json").read_bytes() == kept,
          f"{code} {(out + err)[-200:]}")


def _early_starts(root, base):
    import shutil

    # --starts is explore's, recorded on its early write even when the
    # tier refuses.
    early = root / "early"
    shutil.copytree(base, early)
    code, out, err = explore_route(root, early, "--plan", "--starts", "3")
    check("--starts 3 is supplied even when the plan is then refused",
          code == 2 and _block(early) == _lists(
              ["region", "starts"],
              ["bounds", "ceiling", "poses", "conformers"]),
          f"{code} {(out + err)[-200:]} {_document(early)['consent']}")


def _one_molecule_plan_cases(root):
    # The one-molecule plan: ceiling, poses and conformers.
    folder = one_molecule_rigid_folder(root / "rigid")
    xtb = route_xtb(root)
    stored = (["bounds", "region", "solvent"],
              ["starts", "ceiling", "poses", "conformers"])
    check("the screened one-molecule folder starts as enumerated and "
          "screened", _block(folder) == _lists(*stored),
          f"{_document(folder)['consent']}")
    code, out, err = one_molecule_plan(root, folder, xtb=xtb)
    check("a plan with no flag leaves the block as the screen left it",
          code == 0 and _block(folder) == _lists(*stored),
          f"{code} {(out + err)[-300:]} {_document(folder)['consent']}")
    code, out, err = one_molecule_plan(
        root, folder, "--ceiling=250", "--poses", "15", "--conformers",
        "10", xtb=xtb)
    check("--ceiling=250 --poses 15 --conformers 10 are supplied at "
          "their default values and move only those three",
          code == 0 and _block(folder) == _lists(
              ["bounds", "region", "solvent", "ceiling", "poses",
               "conformers"], ["starts"]),
          f"{code} {(out + err)[-300:]} {_document(folder)['consent']}")
    code, out, err = one_molecule_plan(root, folder, "--starts", "3",
                                       xtb=xtb)
    check("--starts 3 moves starts, and a no-op rerun after it moves "
          "nothing",
          code == 0 and _block(folder) == _lists(NAMES, []),
          f"{code} {(out + err)[-300:]} {_document(folder)['consent']}")
    code, out, err = one_molecule_plan(root, folder, xtb=xtb)
    check("the rerun with no flag keeps every name supplied",
          code == 0 and _block(folder) == _lists(NAMES, []),
          f"{code} {_document(folder)['consent']}")


def _pair_plan_cases():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_one_flexible(root)
        _prepare_crest(root, "A", conformers=2)
        crest = _crest_copies_prepared(root)
        screened = (["region", "solvent"],
                    ["bounds", "starts", "ceiling", "poses", "conformers"])
        check("the screened pair folder records its region and solvent as "
              "supplied", _block(folder) == _lists(*screened),
              f"{_document(folder)['consent']}")
        with _with_prepared_crest(root, root / "prepared"):
            code, out, err = _crest_plan(root, folder, "--crest-ok", "A",
                                         crest=crest)
        check("a two-partner plan with no flag leaves the block as it was",
              code == 0 and _block(folder) == _lists(*screened),
              f"{code} {(out + err)[-300:]} {_document(folder)['consent']}")
        with _with_prepared_crest(root, root / "prepared"):
            code, out, err = _crest_plan(
                root, folder, "--ceiling=250", "--poses", "15",
                "--conformers", "10", crest=crest)
        check("the two-partner plan supplies ceiling, poses and conformers "
              "at their default values",
              code == 0 and _block(folder) == _lists(
                  ["region", "solvent", "ceiling", "poses", "conformers"],
                  ["bounds", "starts"]),
              f"{code} {(out + err)[-300:]} {_document(folder)['consent']}")


def test_the_consent_block_records_supplied_default_and_unknown_inputs():
    print("\n#410: a fresh enumeration, the screen and the plan record each "
          "input as supplied, default or unknown")
    import tempfile
    from pathlib import Path


    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _enumeration_cases(root)
        _mapped_and_one_molecule(root)
        base = _pair_folder(root, "--atoms", "a0", "b0", name="base")
        _screen_cases(root, base)
        _early_starts(root, base)
        _one_molecule_plan_cases(root)
    _pair_plan_cases()


def _reenumeration_keeps_the_docking_provenance(folder, path):
    """Re-enumeration keeps the poses and conformers provenance the file
    recorded: an enumeration does not reset their values, so an unknown
    one is not turned into a default."""
    import json

    document = _document(folder)
    kept = {"supplied": ["region"], "defaults": ["starts"],
            "unknown": ["bounds", "solvent", "ceiling", "poses",
                        "conformers"], "crest_ok": []}
    document["consent"] = kept
    path.write_text(json.dumps(document, indent=1) + "\n")
    again = _propose_enumerate(folder)
    check("re-enumeration over unknown poses and conformers leaves them "
          "unknown",
          again[0] == 0 and _block(folder) == _lists(
              ["region"], ["bounds", "starts", "ceiling"]),
          f"{again[0]} {_document(folder)['consent']}")


def test_supplied_provenance_survives_reruns_and_reenumeration():
    print("\n#410: a supplied name stays supplied across omitted flags, "
          "re-enumeration, other owners' writes and refused operations")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _pair_folder(root, "--atoms", "a0", "b0")
        code, out, err = _screen(root, folder, "--solvent", "none")
        screened = (["region", "solvent"],
                    ["bounds", "starts", "ceiling", "poses", "conformers"])
        check("the folder starts as propose and screen left it",
              code == 0 and _block(folder) == _lists(*screened),
              f"{code} {(out + err)[-200:]}")
        path = folder / "candidates.json"

        # A second screen over the screened folder, flag omitted: nothing
        # moves. A different solvent is refused and writes nothing.
        code, out, err = _screen(root, folder)
        check("a rerun of the screen with no --solvent moves nothing",
              code == 0 and _block(folder) == _lists(*screened),
              f"{code} {(out + err)[-200:]}")
        kept = path.read_bytes()
        code, out, err = _screen(root, folder, "--solvent", "water")
        check("a second screen with another solvent is refused, writing "
              "nothing", code == 2 and path.read_bytes() == kept,
              f"{code} {(out + err)[-200:]}")
        code, out, err = explore_route(root, folder, "--plan",
                                       "--conformers", "0")
        check("an out-of-range --conformers is refused before any write",
              code == 2 and path.read_bytes() == kept,
              f"{code} {(out + err)[-200:]}")

        # Explore's --starts is its own entry; the rest stay as they were.
        code, out, err = explore_route(root, folder, "--plan", "--starts",
                                       "2")
        check("explore --starts supplies starts and leaves the other names "
              "alone (the plan is then refused: no pool)",
              _block(folder) == _lists(["region", "starts", "solvent"],
                                       ["bounds", "ceiling", "poses",
                                        "conformers"]),
              f"{code} {(out + err)[-200:]} {_document(folder)['consent']}")

        # Re-enumeration over a schema-3 file keeps every supplied name and
        # recomputes the others as a fresh enumeration does.
        document = _document(folder)
        document["consent"]["crest_ok"] = ["A"]
        path.write_text(json.dumps(document, indent=1) + "\n")
        proposed = _propose_enumerate(folder, "--max-form", "2")
        check("re-enumeration keeps region, solvent and starts supplied, "
              "records the new --max-form, recomputes the rest and keeps "
              "crest_ok",
              proposed[0] == 0 and _block(folder) == _lists(
                  ["bounds", "region", "starts", "solvent"],
                  ["ceiling", "poses", "conformers"])
              and _document(folder)["consent"]["crest_ok"] == ["A"],
              f"{proposed[0]} {(proposed[1] + proposed[2])[-300:]} "
              f"{_document(folder)['consent']}")
        check("the re-enumerated document is a fresh one: no screen, no "
              "solvent",
              _document(folder)["solvent"] is None
              and _document(folder)["starts"] == 2,
              f"{_document(folder)['solvent']}")

        # The block follows --out: another file starts fresh.
        other = _propose_enumerate(folder, out="other.json")
        check("--out names the file whose provenance is read: another path "
              "does not inherit the folder's supplied names",
              other[0] == 0 and _block(folder, "other.json") == _lists(
                  [], ["bounds", "region", "starts", "ceiling", "poses",
                       "conformers"])
              and _block(folder) == _lists(
                  ["bounds", "region", "starts", "solvent"],
                  ["ceiling", "poses", "conformers"]),
              f"{other[0]} {_document(folder, 'other.json')['consent']}")

        # A refused re-enumeration writes nothing: an unsupported schema,
        # an old one and a file that is not a document.
        for label, text in (("schema 4", json.dumps({"schema": 4})),
                            ("schema 1", json.dumps({"schema": 1})),
                            ("a JSON list", "[1, 2]"),
                            ("not JSON", "{"),
                            ("schema 2 with no keys",
                             json.dumps({"schema": 2})),
                            ("a set file", json.dumps(
                                {"schema": 2, "partners": [], "changes": [],
                                 "source": {"kind": "picked"},
                                 "resolved": None})),
                            ("schema 3 with no candidates", json.dumps(
                                {"schema": 3, "partners": [], "bounds": {}})),
                            ("schema 3 with a consent block that is no "
                             "partition", json.dumps(
                                 {"schema": 3, "partners": [], "bounds": {},
                                  "candidates": [],
                                  "consent": {"supplied": ["bounds"]}}))):
            target = folder / "refused.json"
            target.write_text(text)
            code, out, err = _propose_enumerate(folder, out="refused.json")
            check(f"re-enumeration over {label} is refused naming the file, "
                  "writing nothing",
                  code != 0 and target.read_text() == text
                  and "refused.json" in out + err,
                  f"{code} {(out + err)[-200:]}")

        _reenumeration_keeps_the_docking_provenance(folder, path)

        # An ignored flag records nothing: a plan names no --solvent.
        document = _document(folder)
        document["consent"] = {"supplied": ["region"], "defaults": [],
                               "unknown": ["bounds", "starts", "solvent",
                                           "ceiling", "poses", "conformers"],
                               "crest_ok": []}
        path.write_text(json.dumps(document, indent=1) + "\n")
        before = path.read_bytes()
        code, out, err = explore_route(root, folder, "--plan", "--solvent",
                                       "water")
        check("--solvent with --plan records nothing, and the plan that "
              "needs a screen refuses without a write",
              code == 2 and path.read_bytes() == before,
              f"{code} {(out + err)[-200:]}")

        # Other owners: a one-molecule folder across its plan.
        one = one_molecule_rigid_folder(root / "one")
        xtb = route_xtb(root)
        code, out, err = one_molecule_plan(root, one, "--ceiling", "200",
                                           xtb=xtb)
        owned = _block(one)
        again = one_molecule_plan(root, one, xtb=xtb)
        check("plan owns the ceiling: supplied, kept by a rerun that omits it",
              code == 0 and again[0] == 0
              and owned == _lists(["bounds", "region", "solvent", "ceiling"],
                                  ["starts", "poses", "conformers"])
              and _block(one) == owned
              and _document(one)["ceiling"] == 200,
              f"{code} {again[0]} {owned} {_block(one)}")
        reenumerated = run_orcamon(
            ["--root", str(one), "--liveness", "mtime", "--no-cache",
             "propose", "partners/A", "--enumerate", "--max-form", "0",
             "--max-break", "1", "--atoms", "a0", "a1", "--out",
             str(one / "candidates.json")])
        check("re-enumeration keeps the plan's supplied ceiling",
              reenumerated[0] == 0 and _block(one) == _lists(
                  ["bounds", "region", "solvent", "ceiling"],
                  ["starts", "poses", "conformers"]),
              f"{reenumerated[0]} {_block(one)}")


def _plans_own_write_migrates():
    import shutil
    import tempfile
    from pathlib import Path

    # The plan's own write over a literal schema-2 pair: no request.json and
    # no docking exist, and no ceiling was recorded.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=None, ceiling=None, reference=False)
        _legacy(folder)
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        prepared = root / "prepared"
        prepared.mkdir()
        with _route_env(root, folder, prepared):
            code, out, err = _route_plan_run(root, folder, standins, xtb)
        check("the pair plan's own write migrates: the ceiling applied "
              "because none was recorded and the poses and conformers "
              "applied because no request, docking or flag named them are "
              "defaults; the rest unknown",
              code == 0 and _document(folder)["schema"] == 3
              and _block(folder) == _lists([], ["ceiling", "poses",
                                                "conformers"]),
              f"{code} {(out + err)[-300:]} {_document(folder)['consent']}")
        check("that first plan prints `consent: not recorded`, though it "
              "wrote schema 3",
              _consent_line(out) == "consent: not recorded",
              f"{_consent_line(out)}")
        with _route_env(root, folder, prepared):
            code, out, err = _route_plan_run(root, folder, standins, xtb)
        # The fixture holds no request.json and no docking before the first
        # plan, and the first plan wrote both: the next plan re-reads them,
        # so the block stays as the first plan left it.
        check("the next plan prints the explicit unknown state",
              code == 0 and _consent_line(out) == (
                  "consent: supplied none; defaults ceiling, poses, "
                  "conformers; unknown bounds, region, starts, solvent; "
                  "conformer search accepted for none"),
              f"{code} {_consent_line(out)}")

    # The one-molecule plan's own write over schema 2: its poses and
    # conformers are not applied, so they stay unknown.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        one = one_molecule_rigid_folder(root / "one")
        _legacy(one)
        code, out, err = one_molecule_plan(root, one, xtb=route_xtb(root))
        check("the one-molecule plan's own write migrates: only the ceiling "
              "it applied is a default",
              code == 0 and _document(one)["schema"] == 3
              and _block(one) == _lists([], ["ceiling"]),
              f"{code} {(out + err)[-300:]} {_document(one)['consent']}")
        check("the first one-molecule plan prints `consent: not recorded`",
              _consent_line(out) == "consent: not recorded",
              f"{_consent_line(out)}")
        code, out, err = one_molecule_plan(root, one, xtb=route_xtb(root))
        # The fixture's screen recorded a ceiling before the legacy edit, and
        # the file holds no request.json: the first plan applied the default
        # ceiling and no poses or conformers (a one-molecule plan applies
        # neither).
        check("the next one-molecule plan prints the explicit unknown state",
              code == 0 and _consent_line(out) == (
                  "consent: supplied none; defaults ceiling; unknown "
                  "bounds, region, starts, solvent, poses, conformers; "
                  "conformer search accepted for none"),
              f"{code} {_consent_line(out)}")
        again = root / "json" / "reaction"
        shutil.copytree(one.parent, again.parent)
        _legacy(again)
        code, document, err = run_json([
            "--root", str(again.parent), "--liveness", "mtime", "--no-cache",
            "explore", str(again), "--plan", "--xtb", str(route_xtb(root)),
            "--cores", "1"])
        check("the --plan JSON of a schema-2 entry has consent null, and "
              "the file it wrote is schema 3",
              code == 0 and document is not None
              and document["consent"] is None
              and _document(again)["schema"] == 3,
              f"{code} {(document or {}).get('consent')} {err[-200:]}")


def test_schema_two_migration_does_not_invent_consent_history():
    print("\n#410: a schema-2 Candidates file has no history: the first "
          "write records unknown, plus only what the command knows")
    import json
    import shutil
    import tempfile
    from pathlib import Path

    unknown_all = _lists([], [])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # A literal schema-2 pair folder, no screen yet.
        folder, _entries = _explore_folder(
            root / "plain", [{"rank": 1, "entry": _explore_entry(True),
                              "product": {"smiles": "CC", "charge": 0,
                                          "unpaired": 0}}], None)
        base = json.loads((folder / "candidates.json").read_text())
        check("the literal fixture is schema 2 with no block",
              base["schema"] == 2 and "consent" not in base, f"{list(base)}")
        screen_root = root / "sroot"
        screen_root.mkdir()

        copy = root / "checkpoint"
        shutil.copytree(folder, copy)
        code, out, err = _screen(screen_root, copy, "--solvent", "none")
        check("a screen checkpoint over schema 2 writes schema 3: only the "
              "solvent is known",
              code == 0 and _document(copy)["schema"] == 3
              and _block(copy) == _lists(["solvent"], []),
              f"{code} {(out + err)[-300:]} {_document(copy).get('consent')}")
        again = copy.parent / "again"
        shutil.copytree(copy, again)
        _legacy(again)
        code, out, err = _screen(screen_root, again, "--solvent", "none")
        check("the no-pending screen write over a screened schema-2 file "
              "migrates too, the solvent supplied",
              code == 0 and _document(again)["schema"] == 3
              and _block(again) == _lists(["solvent"], []),
              f"{code} {(out + err)[-300:]} {_document(again).get('consent')}")
        none = root / "no_flag"
        shutil.copytree(copy, none)
        _legacy(none)
        code, out, err = _screen(screen_root, none)
        check("with no --solvent the migrated block knows nothing: every "
              "name unknown",
              code == 0 and _document(none)["schema"] == 3
              and _block(none) == unknown_all,
              f"{code} {(out + err)[-300:]} {_document(none).get('consent')}")

        early = root / "early"
        shutil.copytree(folder, early)
        code, out, err = explore_route(screen_root, early, "--plan",
                                       "--starts", "3")
        check("the explicit --starts early write migrates, starts supplied; "
              "the unscreened plan is then refused",
              code == 2 and _document(early)["schema"] == 3
              and _block(early) == _lists(["starts"], [])
              and _document(early)["starts"] == 3,
              f"{code} {(out + err)[-300:]} {_document(early).get('consent')}")

        # Re-enumeration over a literal schema-2 file.
        re_root = root / "re"
        re_root.mkdir()
        _pair_root(re_root)
        shutil.copy(folder / "candidates.json", re_root / "candidates.json")
        code, out, err = _propose_enumerate(re_root, "--max-form", "2")
        got = _document(re_root)
        check("re-enumeration over schema 2: bounds supplied, region, "
              "starts and ceiling defaults, solvent, poses and conformers "
              "unknown",
              code == 0 and got["schema"] == 3
              and _block(re_root) == _lists(["bounds"],
                                            ["region", "starts", "ceiling"]),
              f"{code} {(out + err)[-300:]} {got.get('consent')}")

        # Refused: schema 4 and schema 1 write nothing, whichever command.
        for number in (4, 1):
            refused = root / f"schema{number}"
            shutil.copytree(folder, refused)
            document = _document(refused)
            document["schema"] = number
            document.pop("consent", None)
            (refused / "candidates.json").write_text(
                json.dumps(document, indent=1) + "\n")
            kept = (refused / "candidates.json").read_bytes()
            code, out, err = _screen(screen_root, refused, "--solvent",
                                     "none")
            check(f"explore over a schema-{number} file is refused naming "
                  "the schema, writing nothing",
                  code == 2 and f"schema {number}" in out + err
                  and (refused / "candidates.json").read_bytes() == kept,
                  f"{code} {(out + err)[-200:]}")
    _plans_own_write_migrates()


def test_a_mapped_pair_plan_writes_the_candidates_and_ignores_a_ceiling():
    print("\n#410: a mapped pair plan writes candidates.json and an ignored "
          "--ceiling records nothing")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = root / "reaction"
        (folder / "partners").mkdir(parents=True)
        for label, smiles in (("A", "[OH-]"), ("B", "C=O")):
            written = new_smiles_job(folder, smiles, f"partners/{label}")
            assert written[0] == 0, written
        proposed = run_orcamon(
            ["--root", str(folder), "--liveness", "mtime", "--no-cache",
             "propose", "partners/A", "partners/B", "--enumerate",
             "--mapped", MAPPED, "--out", str(folder / "candidates.json")])
        assert proposed[0] == 0, proposed
        code, out, err = _screen(root, folder, "--solvent", "none")
        assert code == 0, (out, err)
        # A schema-2 copy proves the plan writes: only a write migrates it.
        _legacy(folder)
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        prepared = root / "prepared"
        prepared.mkdir()
        with _route_env(root, folder, prepared):
            code, out, err = _route_plan_run(root, folder, standins, xtb,
                                             "--ceiling", "100")
        got = _document(folder)
        check("the mapped plan migrates the file: schema 3, ceiling still "
              "null, and the ignored --ceiling recorded nothing",
              code == 0 and got["schema"] == 3 and got["ceiling"] is None
              and _block(folder) == _lists([], ["poses", "conformers"]),
              f"{code} {(out + err)[-300:]} {got.get('consent')}")
        check("the mapped plan's first line is `not recorded`",
              _consent_line(out) == "consent: not recorded",
              f"{_consent_line(out)}")
        with _route_env(root, folder, prepared):
            code, out, err = _route_plan_run(root, folder, standins, xtb)
        check("the next mapped plan states the unknown state and accepts no "
              "search",
              code == 0 and _consent_line(out) == (
                  "consent: supplied none; defaults poses, conformers; "
                  "unknown bounds, region, starts, solvent, ceiling; "
                  "conformer search accepted for none"),
              f"{code} {_consent_line(out)}")


def test_the_bound_flags_state_their_published_defaults():
    print("\n#410: the bound flags default to None, and their help still "
          "states the published 2, 3 and 5")
    code, out, err = run_orcamon(["propose", "--help"])
    flat = " ".join(out.split())
    check("propose --help exits 0", code == 0, f"{code} {err[-200:]}")
    for flag, default in (("--max-form N", "2"), ("--max-break N", "3"),
                          ("--max-changes N", "5")):
        at = flat.find(f"{flag} with --enumerate:")
        end = flat.find(")", at)
        line = flat[at:end + 1] if at >= 0 else ""
        check(f"{flag} states its default {default} and never None",
              at >= 0 and line.endswith(f"(default: {default})")
              and "None" not in line,
              line or flat[:300])


SLOW_TESTS = [
    "test_the_consent_block_records_supplied_default_and_unknown_inputs",
    "test_supplied_provenance_survives_reruns_and_reenumeration",
    "test_schema_two_migration_does_not_invent_consent_history",
    "test_a_mapped_pair_plan_writes_the_candidates_and_ignores_a_ceiling",
]

BLACK_BOX_TESTS = [
    "test_the_bound_flags_state_their_published_defaults",
    "test_the_consent_block_records_supplied_default_and_unknown_inputs",
    "test_supplied_provenance_survives_reruns_and_reenumeration",
    "test_schema_two_migration_does_not_invent_consent_history",
    "test_a_mapped_pair_plan_writes_the_candidates_and_ignores_a_ceiling",
]

TESTS = [
    "test_the_bound_flags_state_their_published_defaults",
    "test_the_consent_block_records_supplied_default_and_unknown_inputs",
    "test_supplied_provenance_survives_reruns_and_reenumeration",
    "test_schema_two_migration_does_not_invent_consent_history",
    "test_a_mapped_pair_plan_writes_the_candidates_and_ignores_a_ceiling",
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
