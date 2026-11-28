"""Job folders written before the rename read as they did: the one test file
that spells the old name.

A provenance header and a CREST job's flags line sit in long-lived job
folders, so a reader accepts the old name beside the new one, and a writer
that copies an ancestor's header lines rewrites the old name. Nothing else
falls back: an old environment variable, an old `.env` file and the old XDG
directories are not read.

Every test is black-box: argv in, exit code, output and files out.

    python tests/test_legacy_names.py
"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import FAILURES, check, run_script
from support.fixtures import (
    DONE,
    WATER_XYZ,
    _fake_orca,
    _fake_program,
    _water_job,
    partner_drafts,
    run_chemchi,
    run_json,
)

OLD = "orcamon"
NEW = "chemchi"
WATER = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"
REACTION = "[OH-:1].[CH2:2]=[O:3]>>[O:1][CH2:2][O-:3]"


def _legacy_argv(root):
    return ["--root", str(root), "--liveness", "mtime", "--no-cache"]


def _spelled(text, name):
    """`text` with every `# NEW ` header prefix written under `name`."""
    return text.replace(f"# {NEW} ", f"# {name} ")


def test_describe_and_propose_read_a_legacy_new_header():
    print("\ndescribe and propose: `# orcamon new: smiles …` names the same SMILES as `# chemchi new: …`")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        docs = {}
        for name in (NEW, OLD):
            root = Path(tmp) / name
            (root / "w").mkdir(parents=True)
            (root / "w" / "job.inp").write_text(
                f"# {name} new: smiles O · canonical O\n"
                f"! B97-3c\n* xyz 0 1\n{WATER}*\n")
            code, doc, err = run_json([*_legacy_argv(root), "describe", "w"])
            docs[name] = (code, doc, err)
        check("describe reads the SMILES from the legacy header, so the bonds come from it",
              docs[OLD][0] == 0 and docs[OLD][1] is not None
              and docs[OLD][1]["perception"]["bond_orders"] == "from SMILES"
              and docs[OLD][1]["warnings"] == [],
              f"{docs[OLD]}")
        check("and its document is the one the new spelling gives",
              docs[OLD][1] == docs[NEW][1], f"{docs}")

        sets = {}
        for name in (NEW, OLD):
            root = Path(tmp) / f"set_{name}"
            root.mkdir()
            failed = partner_drafts(root, [("A", "[OH-]"), ("B", "C=O")])
            for label in ("A", "B"):
                path = root / "partners" / label / "job.inp"
                path.write_text(_spelled(path.read_text(), name))
            code, out, err = run_chemchi([*_legacy_argv(root), "pot", "propose", "partners/A",
                                          "partners/B", "--mapped", REACTION,
                                          "--out", str(root / "set.json")])
            document = (json.loads((root / "set.json").read_text())
                        if (root / "set.json").is_file() else {})
            sets[name] = (failed, code, err,
                          [item["smiles"] for item in document.get("partners", [])])
        check("propose's plan names the partners' SMILES from legacy headers",
              sets[OLD] == (None, 0, "", ["[OH-]", "C=O"]), f"{sets[OLD]}")
        check("as the new spelling does", sets[OLD] == sets[NEW], f"{sets}")


def test_derive_keeps_a_legacy_lineage_spelled_as_chemchi():
    print("\nderive: a legacy ancestor's header line is kept as `# chemchi …`, and no line starts `# orcamon`")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        drafts = {}
        for name in (NEW, OLD):
            root = Path(tmp) / name
            job = _water_job(root, "w")
            path = job / "job.inp"
            path.write_text(f"# {name} draft: first generation\n"
                            f"# {name} new: smiles O · canonical O\n"
                            "# Note: an older job's note\n" + path.read_text())
            code, out, err = run_chemchi([
                *_legacy_argv(root), "derive", "w", "--keywords", "! B97-3c Freq",
                "--draft", str(root / "d"), "--no-focus"])
            text = (root / "d" / "job.inp").read_text() if (root / "d" / "job.inp").is_file() else ""
            drafts[name] = (code, text)
        code, text = drafts[OLD]
        lines = text.splitlines()
        check("the draft is written", code == 0, f"{drafts[OLD]}")
        check("no line of it starts with the old name",
              not any(line.startswith(f"# {OLD}") for line in lines), text)
        check("the ancestor's lines are kept, spelled chemchi",
              "# chemchi draft: first generation" in lines
              and "# chemchi new: smiles O · canonical O" in lines, text)
        check("the whole draft is what the new spelling gives",
              drafts[OLD] == drafts[NEW], f"{drafts}")


def test_edit_does_not_add_a_second_replace_header():
    print("\nedit --replace: a job already holding `# orcamon replace:` gets no second replace header")
    import tempfile
    from pathlib import Path

    atoms = ("C 0.0 0.0 0.0\nC 1.5 0.0 0.0\nH -0.5 1.0 0.0\nO 2.0 1.0 0.0\n"
             "H 2.0 1.0 1.0\n")
    with tempfile.TemporaryDirectory() as tmp:
        seen = {}
        for name in (NEW, OLD):
            root = Path(tmp) / name
            job = root / "e"
            job.mkdir(parents=True)
            (job / "job.inp").write_text(f"# {name} replace: older still\n"
                                         f"! B97-3c Opt\n* xyz 0 1\n{atoms}*\n")
            (job / "job.out").write_text(DONE + "\n")
            code, out, err = run_chemchi([
                *_legacy_argv(root), "edit", "e", "--set-angle", "0", "1", "3", "90",
                "--replace", "--yes", "--no-focus"])
            text = (job / "job.inp").read_text()
            seen[name] = (code, [line for line in text.splitlines() if "replace:" in line])
        check("the edit succeeds and the legacy file holds exactly its one replace header",
              seen[OLD] == (0, [f"# {OLD} replace: older still"]), f"{seen[OLD]}")
        check("as the new spelling does", seen[NEW] == (0, [f"# {NEW} replace: older still"]),
              f"{seen[NEW]}")


def _crest_job(root, flags_lines):
    """A CREST job `cjob` under `root`, written by `derive --crest`, carrying
    `flags_lines` at the end of its TOML, and a stand-in CREST that finishes
    on sight of `# FAKE_DONE`. Returns the stand-in's path."""
    from pathlib import Path

    root = Path(root)
    fake_crest = _fake_program(root / "crest_bin", "crest")
    (root / "in.xyz").write_text(WATER_XYZ)
    run_chemchi([*_legacy_argv(root), "new", str(root / "in.xyz"), "--charge", "0", "--mult", "1",
                 "--draft", str(root / "src"), "--no-focus"])
    run_chemchi([*_legacy_argv(root), "derive", "src", "--crest", "ancopt", "--method", "gfnff",
                 "--threads", "2", "--draft", str(root / "cjob"), "--no-focus"])
    toml = root / "cjob" / "job.toml"
    toml.write_text(toml.read_text() + "# FAKE_DONE\n" + flags_lines)
    return fake_crest


def test_a_legacy_crest_flags_line_reaches_check_and_run():
    print("\ncheck and run: `# orcamon crest flags: --quick` passes the same flag as the new spelling")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        seen = {}
        for name in (NEW, OLD):
            root = Path(tmp) / name
            root.mkdir()
            fake = _crest_job(root, f"# {name} crest flags: --quick\n")
            check_code, check_out, check_err = run_chemchi([*_legacy_argv(root), "check", "cjob"])
            code, out, err = run_chemchi([*_legacy_argv(root), "run", "cjob", "--crest", str(fake),
                                          "--local", "--settle", "2", "--no-focus"])
            log = root / "cjob" / "job.out"
            seen[name] = (check_code, code,
                          " $ crest job.toml --quick\n" in (log.read_text()
                                                            if log.is_file() else ""))
        check("check passes, run starts CREST with --quick, as with the new spelling",
              seen[OLD] == (0, 0, True), f"{seen}")
        check("and the two spellings agree", seen[OLD] == seen[NEW], f"{seen}")


def test_one_legacy_and_one_new_flags_line_are_two_lines():
    print("\ncheck and run: a legacy and a new flags line are refused as two flags lines are")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        seen = {}
        for label, lines in (("mixed", f"# {OLD} crest flags: --quick\n"
                                        f"# {NEW} crest flags: --squick\n"),
                             ("two new", f"# {NEW} crest flags: --quick\n"
                                         f"# {NEW} crest flags: --squick\n")):
            root = Path(tmp) / label.replace(" ", "_")
            root.mkdir()
            fake = _crest_job(root, lines)
            check_code, check_out, check_err = run_chemchi([*_legacy_argv(root), "check", "cjob"])
            code, out, err = run_chemchi([*_legacy_argv(root), "run", "cjob", "--crest", str(fake),
                                          "--local", "--settle", "2", "--no-focus"])
            seen[label] = (check_code != 0, "2 '" in check_out + check_err
                           and "lines: a CREST job takes one" in check_out + check_err,
                           code != 0, (root / "cjob" / "job.out").exists())
        check("check refuses and run starts nothing, naming two flags lines",
              seen["mixed"] == (True, True, True, False), f"{seen}")
        check("exactly as two lines in the new spelling are", seen["mixed"] == seen["two new"],
              f"{seen}")


def test_the_old_environment_names_are_not_read():
    print(f"\nrun: ${OLD.upper()}_ORCA alone and a lone .{OLD}.env are not read; "
          "$CHEMCHI_ORCA and .chemchi.env are")
    import tempfile
    from pathlib import Path

    saved = {k: os.environ.get(k) for k in ("PATH", "CHEMCHI_ORCA", f"{OLD.upper()}_ORCA",
                                             "XDG_STATE_HOME")}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        try:
            os.environ["XDG_STATE_HOME"] = str(root / "state")
            os.environ.pop("CHEMCHI_ORCA", None)
            os.environ.pop(f"{OLD.upper()}_ORCA", None)
            fake = _fake_orca(root / "orca_bin")
            # A PATH holding python3 and nothing named orca: the machine's own
            # ORCA is never found, so no case here can reach it.
            bin_dir = root / "path"
            bin_dir.mkdir()
            (bin_dir / "python3").symlink_to(sys.executable)
            os.environ["PATH"] = str(bin_dir)
            job = root / "a"
            job.mkdir()
            (job / "job.inp").write_text(f"! B97-3c Opt\n* xyz 0 1\n{WATER}*\n")

            def run():
                return run_chemchi([*_legacy_argv(root), "run", "a", "--local", "--dry-run",
                                    "--no-focus"])

            os.environ["CHEMCHI_ORCA"] = str(fake)
            code, out, err = run()
            check("$CHEMCHI_ORCA names the stand-in ORCA, and run would start it",
                  code == 0 and f"would start: {fake.resolve()} " in out,
                  f"{code} {out!r} {err!r}")
            os.environ.pop("CHEMCHI_ORCA")

            os.environ[f"{OLD.upper()}_ORCA"] = str(fake)
            code, out, err = run()
            check(f"${OLD.upper()}_ORCA alone is not used: ORCA is not found",
                  code == 2 and "ORCA not found" in err, f"{code} {out!r} {err!r}")
            os.environ.pop(f"{OLD.upper()}_ORCA")

            (root / f".{OLD}.env").write_text(f"CHEMCHI_ORCA={fake}\n")
            code, out, err = run()
            check(f"a lone .{OLD}.env is not read: ORCA is not found",
                  code == 2 and "ORCA not found" in err, f"{code} {out!r} {err!r}")
            (root / f".{OLD}.env").unlink()

            (root / f".{NEW}.env").write_text(f"CHEMCHI_ORCA={fake}\n")
            code, out, err = run()
            check("a .chemchi.env in the root is read",
                  code == 0 and f"would start: {fake.resolve()} " in out,
                  f"{code} {out!r} {err!r}")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def test_the_old_state_directory_is_not_read():
    print(f"\nview: a TUI's document under <state>/chemchi/ is read, one under <state>/{OLD}/ is not")
    import json
    import re
    import socket
    import tempfile
    import time
    from pathlib import Path

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp) / "state"
        os.environ["XDG_STATE_HOME"] = str(state)
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            host = re.sub(r"[^A-Za-z0-9._-]", "_", socket.gethostname()) or "localhost"
            document = {
                "schema": 1, "pid": os.getpid(), "host": host, "root": str(root.resolve()),
                "job": {"label": "water", "file": str((root / "water" / "job.inp").resolve())},
                "geometry": {"shown": "cycle 2", "following": True, "args": []},
                "selection": [], "measurement": None, "group": [],
                "updated_unix_s": time.time(),
            }
            name = f"view-{host}-{os.getpid()}.json"
            (state / OLD).mkdir(parents=True)
            (state / OLD / name).write_text(json.dumps(document))
            code, out, err = run_chemchi(["view"])
            check("a document under the old state directory is no view",
                  code != 0 and "water" not in out, f"{code} {out!r} {err!r}")
            (state / NEW).mkdir()
            (state / NEW / name).write_text(json.dumps(document))
            code, out, err = run_chemchi(["view"])
            check("the same document under <state>/chemchi/ is the view",
                  code == 0 and "water" in out, f"{code} {out!r} {err!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


BLACK_BOX_TESTS = [
    "test_describe_and_propose_read_a_legacy_new_header",
    "test_derive_keeps_a_legacy_lineage_spelled_as_chemchi",
    "test_edit_does_not_add_a_second_replace_header",
    "test_a_legacy_crest_flags_line_reaches_check_and_run",
    "test_one_legacy_and_one_new_flags_line_are_two_lines",
    "test_the_old_environment_names_are_not_read",
    "test_the_old_state_directory_is_not_read",
]

SLOW_TESTS = []

TESTS = list(BLACK_BOX_TESTS)


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS))
