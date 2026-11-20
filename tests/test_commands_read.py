"""The read commands: barrier, ls, show, geom, snapshot, freqs,
displace, measure, compare, tail, grep, files, input, notes, energies, conv,
status, cache and events."""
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
    ACETATE_XYZ,
    CREST_DONE_LOG,
    CREST_HEAD,
    CREST_KILLED_LOG,
    CREST_TOML_OPT_LOG,
    DIMER_QMXTB_INP,
    DIOL_XYZ,
    DONE,
    MODE_FREQS,
    MODE_VECTORS,
    RING_BOAT,
    RING_CHAIR,
    SELECT_ATOMS,
    SYNTHETIC_OUTPUT,
    WATER_XYZ,
    XTBOPT_RINGS,
    XTB_ERROR_LOG,
    XTB_FAIL_LOG,
    XTB_OPT_LOG,
    _CH_COMPLEX,
    _CH_HYDRATE,
    _CONVERGED,
    _CYCLE,
    _ERROR_OUT,
    _OPT_FREQ,
    _RC_EC,
    _TABLE,
    _Tree,
    _atoms_job,
    _barrier_jobs,
    _change_jobs,
    _click_event,
    _crest_copies_prepared,
    _crest_plan,
    _displace_job,
    _drawn_border,
    _explore_entry,
    _explore_folder,
    _fake_orca,
    _freq_job,
    _freqs,
    _has_a_log,
    _molecule_pool_atoms,
    _molecule_pool_document,
    _multilayer_mode_job,
    _normal_modes,
    _one_candidate,
    _one_molecule_image_document,
    _one_partner_draft,
    _opt,
    _plan_folder,
    _plan_two_flexible,
    _prepare_crest,
    _propose_enumerate,
    _propose_enumerate_one,
    _rc_geometry,
    reader_tree,
    _route_env,
    _route_folder,
    _route_plan,
    _route_prepare,
    _route_saddle,
    _route_table_folder,
    _route_ts,
    _runs_tree,
    _select,
    _settle,
    _status_cost_folder,
    _tree,
    _until,
    _wait_for_jobs,
    _water_job,
    _xtb_pool_atoms,
    acetate_toml,
    bench_arm_standins,
    bench_pair_at,
    bench_pair_atoms,
    explore_route,
    first_geometry_orders_job,
    irc_tree,
    partner_drafts,
    resume_cut_patterns,
    route_xtb,
    run_json,
    run_chemchi,
    state_fields,
    pair_dock_job,
    xtb_dock_job,
    xtbopt_frame,
    liveness_file,
)
import json
import os
import tempfile
from chemchi.core import explore_records as exrecords, explore_route as exroute, explore_shared as exshared, explore_status as exstatus
from chemchi.core import explore_records
from chemchi.core import explore_kept as exkept, explore_pools as expools

_ITERATION_LIMIT_BOX = (
    "       The optimization did not converge but reached the maximum number of\n"
    "       optimization cycles.\n\n"
    "ERROR !!!\n"
    "The optimization did not converge but reached the maximum number of optimization cycles.\n\n"
    "    If you did not expect this failure, please check your input.\n")


def _status_record_cases(folder):
    """Each record #314 makes --status read strictly, with a scan name."""

    plan = json.loads((folder / "plan.json").read_text())
    name = exshared.scan_folder_name(plan["scans"][0])
    scan = folder / "scans" / name
    return (("plan.json", folder / "plan.json"),
            ("reference.json", folder / "reference.json"),
            ("nested.json", folder / "nested.json"),
            ("scans/" + name + "/saddle.json", scan / "saddle.json"),
            ("scans/" + name + "/answer.json", scan / "answer.json"),
            ("scans/" + name + "/pass.json", scan / "pass.json"))


def _cheap_answer(directory, text, *, program="orca", log_name="job.out", stem="job",  # noqa: PLR0913
                  alive=False, queued=False, age=0.0, now=None, quiet_after=1800.0,
                  tail_bytes=None, source="test"):
    """One cheap-status answer for a synthetic log at a controlled age."""
    import time as _time
    from pathlib import Path

    from chemchi.core.cheap import TAIL_BYTES, CheapStatus
    from chemchi.core.liveness import Liveness

    now = _time.time() if now is None else now
    tail_bytes = TAIL_BYTES if tail_bytes is None else tail_bytes
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    if text is not None:
        path = directory / (log_name or f"{stem}.out")
        path.write_text(text)
        if age is not None:
            stamp = now - age
            os.utime(path, (stamp, stamp))
    return CheapStatus().status(
        directory, stem, program, log_name,
        Liveness(alive, source, queued=queued), now=now,
        quiet_after=quiet_after, tail_bytes=tail_bytes)


def _cheap_texts():
    """The synthetic outputs the cheap-status cases feed, one per program and
    status. The markers are the programs' own."""

    return {
        "orca": {
            "finished": SYNTHETIC_OUTPUT,
            "failed": _ERROR_OUT,
            "stopped": "step one\nstep two\n",
        },
        "xtb": {
            "finished": XTB_OPT_LOG,
            "failed": XTB_ERROR_LOG,
            "stopped": " CYCLE    1\n * total energy  :    -1.0 Eh\n",
        },
        "crest": {
            "finished": CREST_DONE_LOG,
            "failed": CREST_HEAD + " CREST terminated abnormally.\n",
            "stopped": CREST_KILLED_LOG,
        },
    }


def _reply_or_decode_error(read, *args, **kwargs):
    """A read's reply. Where the locale writes a bad folder name's raw byte, as
    C.UTF-8 does, `subprocess.run(text=True)` raises instead of replying: the
    error then stands in as the reply, with the undecodable bytes it holds."""
    import subprocess

    try:
        return read(*args, **kwargs)
    except UnicodeDecodeError as error:
        return subprocess.CompletedProcess([], "undecodable", repr(error), "")


def test_barrier_chooses_or_refuses_the_temperature():
    print("\nbarrier uses the jobs' one temperature, or asks for --temperature")
    with _Tree() as t:
        _barrier_jobs(t.root)
        _freq_job(t.root, "f_ts", -76.100,
                  [(288.15, 0.020, -76.081, 0.009, -76.090),
                   (298.15, 0.020, -76.080, 0.010, -76.090)],
                  freqs=[-500.0, 100.0, 200.0])
        _freq_job(t.root, "f_rc", -76.120, [(298.15, 0.020, -76.101, 0.008, -76.109)])
        _freq_job(t.root, "f_pc", -76.090, [(298.15, 0.020, -76.070, 0.010, -76.080)])
        args = ["barrier", "sp_ts", "sp_rc", "sp_pc",
                "--ts-freq", "f_ts", "--rc-freq", "f_rc", "--pc-freq", "f_pc"]
        code, out, err = t.run(*args)
        check("a job with several temperatures, no --temperature: refused, naming them",
              code == 2 and "298.15" in err and "288.15" in err and "temperature" in err,
              f"{code} {out} {err}")
        code, doc, err = t.json(*args, "--temperature", "298.15")
        check("--temperature selects the barrier's temperature",
              code == 0 and doc is not None and doc["barrier"]["temperature_k"] == 298.15,
              f"{code} {doc} {err}")
        code, out, err = t.run(*args, "--temperature", "300")
        check("a temperature no job computed is refused",
              code == 2 and "300" in err, f"{code} {out} {err}")


def test_the_chains_reads_answer_what_the_commands_print():
    print("\n#458: chain.Reader calls each read's core function in-process "
          "and answers the document the command prints")
    import os
    import tempfile
    from pathlib import Path

    from chemchi.core import chain

    with tempfile.TemporaryDirectory() as tmp:
        tree = reader_tree(Path(tmp).resolve())
        reader = chain.Reader(exroute.Arm(None, dict(os.environ)), tree)
        cases = [
            ("show", ("show", "opt"), reader.show("opt")),
            ("input", ("input", "opt"), reader.input("opt")),
            ("geom", ("geom", "opt"), reader.geom("opt")),
            ("freqs", ("freqs", "opt"), reader.freqs("opt")),
            ("freqs of a mode", ("freqs", "opt", "--mode", "6"),
             reader.freqs("opt", mode=6)),
            ("energies", ("energies", "scan"), reader.energies("scan")),
        ]
        for name, argv, document in cases:
            code, printed, err = run_json(["--root", str(tree), *argv])
            if printed is not None:
                printed.pop("schema", None)
            check(f"{name}: the command's own document",
                  document is not None and document == printed,
                  f"exit {code} {err[-200:]}\nreader {str(document)[:300]}\n"
                  f"printed {str(printed)[:300]}")
        code, printed, err = run_json(["--root", str(tree), "describe", "opt"])
        reactivity = reader.reactivity("opt")
        check("describe: the chain's reactivity read answers the command's flexibility",
              printed is not None and reactivity is not None
              and reactivity["flexibility"] == printed["flexibility"],
              f"exit {code} {err[-200:]}\nreader {reactivity and reactivity.get('flexibility')}\n"
              f"printed {printed and printed.get('flexibility')}")
        check("a job the tree does not hold reads as None",
              reader.show("nothing here") is None
              and reader.freqs("nothing here", mode=7) is None,
              f"{reader.show('nothing here')}")


def test_only_describe_takes_a_structure_file_as_a_job():
    print("\nthe commands that take a JOB refuse a .xyz JOB, and describe reads it")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        structure = root / "w.xyz"
        structure.write_text("1\n\nO 0 0 0\n")
        names = ["show", "files", "conv", "energies", "geom", "measure",
                 "connectivity", "freqs", "input", "notes", "errors", "tail",
                 "check"]
        wrong = []
        for name in names:
            code, out, err = run_chemchi(["--root", str(root), "--no-cache",
                                          name, str(structure)])
            if (code != 2 or "Traceback" in err
                    or f"{structure.resolve()} is not a job's input or log" not in err):
                wrong.append((name, code, (out + err)[-160:]))
        check("every job-taking command refuses a .xyz JOB with exit 2 and a refusal",
              not wrong, f"{wrong}")
        code, out, err = run_chemchi(["--root", str(root), "describe",
                                      str(structure), "--charge", "0"])
        check("describe still reads the structure file",
              code == 0 and "O  charge" in out, f"{code} {out[:160]!r} {err!r}")


def test_two_readers_on_two_threads_each_read_their_own_environment_and_tree():
    print("\n#458: the route reads from worker threads; each Reader answers from "
          "its own environment and tree, never the process's")
    import os
    import tempfile
    import threading
    from pathlib import Path

    from chemchi.core import chain

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        trees = {}
        for name in ("a", "b"):
            (root / name).mkdir()
            trees[name] = reader_tree(root / name)
            (trees[name] / "opt").rename(trees[name] / f"opt_{name}")
        saved = os.environ.pop("XTBEXE", None)
        seen = {"a": set(), "b": set()}
        others = {"a": set(), "b": set()}

        def read(name):
            environment = {**os.environ, "XTBEXE": f"/{name}/xtb"}
            reader = chain.Reader(exroute.Arm(None, environment), trees[name])
            other = "b" if name == "a" else "a"
            for _ in range(30):
                shown = reader.show(f"opt_{name}") or {}
                seen[name].add((shown.get("external_xtb") or {}).get("value"))
                others[name].add(reader.show(f"opt_{other}") is None)

        try:
            threads = [threading.Thread(target=read, args=(n,)) for n in ("a", "b")]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        finally:
            if saved is not None:
                os.environ["XTBEXE"] = saved
        check("each reader's show names only its own XTBEXE",
              seen == {"a": {"/a/xtb"}, "b": {"/b/xtb"}}, f"{seen}")
        check("and finds no job of the other reader's tree",
              others == {"a": {True}, "b": {True}}, f"{others}")


def test_a_relative_tree_reads_the_jobs_in_it():
    print("\n#458: `chemchi explore FOLDER` from the parent: a relative tree "
          "reads the jobs in it")
    import os
    import tempfile
    from pathlib import Path

    from chemchi.core import chain

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        tree = reader_tree(root)
        here = os.getcwd()
        os.chdir(root)
        try:
            reader = chain.Reader(exroute.Arm(None, dict(os.environ)), Path(tree.name))
            shown = reader.input("opt")
            os.chdir(here)
            again = reader.input("opt")
        finally:
            os.chdir(here)
        check("the relative tree's job is read",
              (shown or {}).get("input") is not None, f"{shown}")
        check("and a later change of the working folder moves nothing",
              again == shown, f"{again} {shown}")


def test_a_tree_through_a_symlink_and_dotdot_reads_the_folder_the_link_names():
    print("\n#458: `link/../rxn` follows the link, as a working-folder change "
          "does and as collapsing the text would not")
    import os
    import tempfile
    from pathlib import Path

    from chemchi.core import chain

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        (root / "elsewhere" / "sub").mkdir(parents=True)
        tree = reader_tree(root / "elsewhere")
        (root / "work").mkdir()
        (root / "work" / "link").symlink_to(root / "elsewhere" / "sub")
        decoy = root / "work" / tree.name
        (decoy / "opt").mkdir(parents=True)
        (decoy / "opt" / "job.inp").write_text(
            "! XTB1 Opt\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n")
        here = os.getcwd()
        os.chdir(root / "work")
        try:
            arm = exroute.Arm(None, dict(os.environ))
            for label, path in (("relative", Path("link") / ".." / tree.name),
                                ("absolute", root / "work" / "link" / ".." / tree.name)):
                shown = chain.Reader(arm, path).input("opt")
                check(f"{label}: the folder the link names",
                      shown is not None and "XTB1" not in str(shown), f"{shown}")
        finally:
            os.chdir(here)


def test_a_tree_that_has_gone_reads_as_nothing():
    print("\n#458: a tree removed under a reader answers None, as a command "
          "that failed to find the job did")
    import os
    import shutil
    import tempfile
    from pathlib import Path

    from chemchi.core import chain

    with tempfile.TemporaryDirectory() as tmp:
        tree = reader_tree(Path(tmp).resolve())
        reader = chain.Reader(exroute.Arm(None, dict(os.environ)), tree)
        shutil.rmtree(tree)
        check("show, input and geom read as None",
              reader.show("opt") is None and reader.input("opt") is None
              and reader.geom("opt") is None, "")


def test_ls_filters_and_groups_by_method():
    print("\nls --method filters jobs by method text; --levels groups them by method")
    with _Tree() as t:
        code, doc, err = t.json("ls", "--method", "qm/xtb")
        check("--method keeps the jobs whose method contains it, case ignored",
              [j["label"] for j in doc["jobs"]] == ["scan_done"], f"{code} {doc} {err}")
        code, doc, err = t.json("ls", "--method", "B97-3C")
        check("a wider method keeps every job that contains it",
              len(doc["jobs"]) == 10, f"{code} {doc and len(doc['jobs'])} {err}")
        code, out, err = t.run("ls", "--method", "nothing")
        check("a method no job uses reads as no match",
              code == 0 and out == "no jobs match\n", f"{code} {out!r} {err}")
        lower = t.root / "lower"
        lower.mkdir()
        (lower / "job.inp").write_text("! b97-3C  Opt\n* xyz 0 1\nO 0 0 0\n*\n")
        import time
        old = time.time() - 7200
        for p in t.dirs["scan_done"].iterdir():
            os.utime(p, (old, old))
        code, doc, err = t.json("ls", "--levels")
        check("--levels groups by casefolded method, newest group first",
              code == 1 and sorted(doc) == ["levels", "root", "schema"]
              and [(l["method"], l["jobs"]) for l in doc["levels"]]
              == [("B97-3c", 10), ("QM/XTB B97-3c", 1)]
              and doc["levels"][1]["newest_job"] == "scan_done"
              and doc["levels"][1]["newest_age_s"] >= 7000,
              f"{code} {doc} {err}")
        code, out, err = t.run("ls", "--levels")
        lines = out.split("\n")
        check("the table carries one row per method and names the newest job",
              lines[0] == "JOBS  NEWEST  METHOD         NEWEST JOB"
              and lines[2].startswith("1     2.0 h   QM/XTB B97-3c  scan_done"),
              f"{code} {out} {err}")
        code, doc, err = t.json("ls", "--levels", "--method", "qm/xtb")
        check("--levels keeps ls's own filters",
              [(l["method"], l["jobs"]) for l in doc["levels"]] == [("QM/XTB B97-3c", 1)],
              f"{code} {doc} {err}")


def test_ls_says_where_an_irc_is():
    print("\nls says where an IRC is and that a direction hit MaxIter")
    import tempfile
    from pathlib import Path
    # One IRC fixture, not two: the duplicate guard reads functions even when
    # they are private, and its rule is to import the other copy, not clone it.

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        irc_tree(root / "irc")
        code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime", "--no-cache", "ls"])
        row = next((line for line in out.split("\n") if "irc" in line), "")
        check("the IRC row carries its progress and its flag",
              "irc B2/F3" in row and "irc_not_converged" in row, f"{code} {out} {err}")


def test_the_command_is_named_chemchi():
    print("\nthe package runs as `python -m chemchi`: its version line, its refusal prefix "
          "and the cache folder carry the name")
    import re
    import subprocess
    import tempfile
    from pathlib import Path

    from support.runner import CHECKOUT, child_environment

    declared = re.search(r'__version__ = "([^"]+)"',
                         (Path(CHECKOUT) / "src" / "chemchi" / "__init__.py").read_text())

    def run(argv, **updates):
        done = subprocess.run([sys.executable, "-m", "chemchi", *argv], text=True,
                              capture_output=True, timeout=120,
                              env=child_environment(CHECKOUT, **updates))
        return done.returncode, done.stdout, done.stderr

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        (root / "job").mkdir(parents=True)
        (root / "job" / "job.out").write_text(SYNTHETIC_OUTPUT)
        (root / "job" / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n")
        cache = Path(tmp) / "cache"
        code, out, err = run(["--version"])
        check("--version prints `chemchi <version>`",
              code == 0 and declared is not None
              and out.strip() == f"chemchi {declared.group(1)}", f"{code} {out!r} {err!r}")
        code, out, err = run(["--root", str(root), "show", "nosuchjob"])
        check("a refusal's stderr starts `chemchi: `",
              code != 0 and err.startswith("chemchi: "), f"{code} {out!r} {err!r}")
        code, out, err = run(["--root", str(root), "--liveness", "mtime", "show", "job"],
                             XDG_CACHE_HOME=str(cache))
        written = sorted(path.relative_to(cache).parts[0]
                         for path in cache.rglob("*") if path.is_file())
        check("show writes its cache under <cache>/chemchi/ and nowhere else",
              code == 0 and written and set(written) == {"chemchi"},
              f"{code} {err!r} {written}")


def test_show_and_ls_agree():
    print("\nshow and ls report the same numbers for the same job")
    with _Tree() as t:
        _, listed, _ = t.json("ls")
        by_label = {j["label"]: j for j in listed["jobs"]}
        for name in ("opt_done", "scan_done", "ts/final"):
            code, shown, err = t.json("show", name)
            job = shown["job"] if shown else {}
            check(f"{name}: the same energy and status",
                  job.get("energy_eh") == by_label[name]["energy_eh"]
                  and job.get("status") == by_label[name]["status"], err)
        code, out, err = t.run("show", "broken")
        check("show exits 1 on a failed job and prints its crash line",
              code == 1 and "error termination in SCF" in out, out)
        code, out, err = t.run("show", "scan_running")
        check("and 0 on a running one", code == 0 and out.split("\n")[5].startswith("running"), out)


def test_geom_never_substitutes_a_geometry():
    print("\ngeom: XYZ of a real point, or exit 2 naming the nearest earlier one")
    with _Tree() as t:
        code, out, err = t.run("geom", "opt_done")
        lines = out.split("\n")
        check("the latest geometry as XYZ", code == 0 and lines[0] == "3" and "cycle 3" in lines[1]
              and lines[2].startswith("O "), out)
        code, out, err = t.run("geom", "opt_maxiter", "--cycle", "3")
        check("a cycle whose coordinates were never printed exits 2",
              code == 2 and "cycle 3: coordinates not printed; nearest earlier with coordinates: cycle 1" in err,
              err)
        code, out, err = t.run("geom", "opt_done", "--cycle", "9")
        check("a cycle never reached exits 2", code == 2 and "not in the kept history" in err, err)

        # SOLVATOR: no coordinate block in the log, the cluster only in the
        # file the log names.
        solv = t.root / "solvated"
        solv.mkdir()
        (solv / "job.inp").write_text("! XTB ALPB(Water) SOLVATOR\n* xyzfile 0 1 start.xyz\n")
        (solv / "job.solvator.xyz").write_text("2\ncluster\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\n")
        (solv / "job.out").write_text("Final structured saved to        :             job.solvator.xyz\n"
                                      + DONE + "\n")
        code, out, err = t.run("geom", "solvated")
        lines = out.split("\n")
        check("a job that printed no coordinates gives the file it wrote, and names it",
              code == 0 and lines[0] == "2" and lines[1] == "solvated · job.solvator.xyz", out + err)
        code, doc, err = t.json("geom", "solvated")
        check("--json says where it came from", doc is not None and doc["point"]["source"] == "job.solvator.xyz"
              and doc["point"]["cycle"] == 0 and len(doc["atoms"]) == 2, f"{doc}")
        code, out, err = t.run("geom", "solvated", "--cycle", "1")
        check("but a cycle that was never printed is still refused", code == 2, out + err)


def test_an_addressed_cycle_is_never_replaced_by_the_input_geometry():
    print("\na cycle whose coordinates were never printed is refused, not answered with the input's geometry")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        (root / "nocoords").mkdir(parents=True)
        (root / "nocoords" / "job.inp").write_text(
            "! B97-3c Opt\n* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH 0.0 0.96 0.0\n*\n")
        (root / "nocoords" / "job.out").write_text(
            _opt(2, [-76.10, -76.20], coords_at=set()) + _CONVERGED + "\n" + DONE + "\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        code, out, err = run_chemchi([*argv, "geom", "nocoords", "--cycle", "2"])
        check("geom --cycle on a log that printed no coordinates exits 2",
              code == 2 and "cycle 2: coordinates not printed" in err, f"{code} {out} {err}")


def test_displace_names_a_missing_mode_before_a_missing_geometry():
    print("\ndisplace with an unknown mode and an unreachable cycle reports the mode, offering the modes it has")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        _multilayer_mode_job(root, "multi", n_freqs=24, n_atoms=8, moving=23)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        for extra in (["--cycle", "9"], ["--point", "1"]):
            code, out, err = run_chemchi([*argv, "displace", "multi", "--mode", "99", *extra])
            check(f"displace --mode 99 {' '.join(extra)}: no such mode, with the modes the job has",
                  code == 2 and "no mode 99 in this job; available:" in err, f"{code} {out} {err}")


def test_displace_writes_a_displaced_geometry():  # noqa: PLR0915
    print("\ndisplace writes the geometry moved along a normal mode to stdout")
    import tempfile
    from pathlib import Path

    def read_moved(out):
        return [(p[0], float(p[1]), float(p[2]), float(p[3]))
                for p in (line.split() for line in out.splitlines()[2:5])]

    def close(moved, expected):
        return (len(moved) == len(expected) and all(
            m[0] == e[0] and all(abs(a - b) < 1e-6 for a, b in zip(m[1:], e[1:]))
            for m, e in zip(moved, expected)))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _displace_job(root)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3"])
        lines = out.splitlines()
        check("the default amplitude is 0.5 A and direction +, un-weighted (D/sqrt(m))",
              code == 0 and lines[0] == "3" and close(read_moved(out), [
                  ("O", 0.2418343, 0.0, 0.0),
                  ("H", 1.16, -0.3333333, 0.0),
                  ("H", -0.04, 0.93, 0.5)]),
              f"{code} {out!r} {err!r}")
        check("the comment names the job, mode, direction and amplitude",
              lines[1] == "modes_all · cycle 2 · mode 3 (-150.00 cm-1) · "
                          "direction + · amplitude 0.5 Å",
              f"{lines[1]!r}")

        code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3",
                                   "--direction", "-"])
        check("--direction - gives the opposite coordinates to +",
              code == 0 and close(read_moved(out), [
                  ("O", 0.1581657, 0.0, 0.0),
                  ("H", 1.16, 0.3333333, 0.0),
                  ("H", -0.04, 0.93, -0.5)]),
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3",
                                   "--amplitude", "1"])
        check("--amplitude scales the largest-moving atom's travel",
              code == 0 and close(read_moved(out), [
                  ("O", 0.2836686, 0.0, 0.0),
                  ("H", 1.16, -0.6666667, 0.0),
                  ("H", -0.04, 0.93, 1.0)]),
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3",
                                   "--cycle", "1"])
        check("--cycle displaces the geometry that cycle printed",
              code == 0 and close(read_moved(out), [
                  ("O", 0.1418343, 0.0, 0.0),
                  ("H", 1.06, -0.3333333, 0.0),
                  ("H", -0.14, 0.93, 0.5)]),
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "4"])
        check("a real mode is displaced by ORCA's own mode number, like an imaginary one",
              code == 0 and close(read_moved(out), [
                  ("O", 0.2, 0.0, 0.0),
                  ("H", 1.66, 0.0, 0.0),
                  ("H", -0.04, 0.93, 0.0)]),
              f"{code} {out!r} {err!r}")

        code, doc, err = run_json([*argv, "displace", "modes_all", "--mode", "3"])
        atoms_ok = (doc is not None and len(doc.get("atoms", [])) == 3 and all(
            row[0] == e[0] and all(abs(a - b) < 1e-6 for a, b in zip(row[1:], e[1:]))
            for row, e in zip(doc["atoms"], [("O", 0.2418343, 0.0, 0.0),
                                             ("H", 1.16, -0.3333333, 0.0),
                                             ("H", -0.04, 0.93, 0.5)])))
        check("--json returns schema 1, the point, mode, direction, amplitude and atoms",
              code == 0 and doc is not None and doc.get("schema") == 1
              and doc.get("job") == "modes_all" and doc.get("point", {}).get("cycle") == 2
              and doc.get("mode") == {"index": 3, "cm1": -150.0}
              and doc.get("direction") == "+" and doc.get("amplitude") == 0.5
              and doc.get("written") is None and atoms_ok,
              f"{code} {doc} {err}")

        failed = root / "modes_failed"
        failed.mkdir()
        (failed / "job.inp").write_text(_OPT_FREQ)
        (failed / "job.out").write_text(
            _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
            + _freqs(MODE_FREQS) + _normal_modes(MODE_VECTORS)
            + "ORCA finished by error termination in SCF\n")
        code, out, err = run_chemchi([*argv, "displace", "modes_failed", "--mode", "3"])
        check("a failed job's geometry is still written, and the exit code is 1",
              code == 1 and out.splitlines()[0] == "3", f"{code} {out!r} {err!r}")

        _water_job(root)
        code, out, err = run_chemchi([*argv, "displace", "water", "--mode", "0"])
        check("a job with no frequency block is refused with the existing wording",
              code == 2 and "no frequency block (no Freq or NumFreq step)" in err, err)

        code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "0"])
        check("an unknown mode is refused with the modes the job does have",
              code == 2 and "no mode 0 in this job; available: [3] imaginary; "
                            "real: 5 modes, 4-8" in err, err)

        code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3",
                                   "--amplitude", "0"])
        check("a non-positive amplitude is a usage error",
              code == 2 and "--amplitude must be positive" in err, err)

        for bad in ("nan", "inf"):
            code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3",
                                       "--amplitude", bad])
            check(f"a non-finite amplitude ({bad}) is refused rather than writing bad coordinates",
                  code == 2 and "--amplitude must be positive" in err and out == "",
                  f"{code} {out!r} {err!r}")

        zero = dict(MODE_VECTORS)
        zero[3] = [0.0] * 9
        no_motion = root / "modes_no_motion"
        no_motion.mkdir()
        (no_motion / "job.inp").write_text(_OPT_FREQ)
        (no_motion / "job.out").write_text(
            _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
            + _freqs(MODE_FREQS) + _normal_modes(zero) + DONE + "\n")
        code, out, err = run_chemchi([*argv, "displace", "modes_no_motion", "--mode", "3"])
        check("a mode a geometry holds but that moves nothing gets its own refusal",
              code == 2 and "mode 3 moves nothing" in err
              and "no geometry in this job holds" not in err and out == "",
              f"{code} {out!r} {err!r}")

        mismatch = root / "modes_mismatch"
        mismatch.mkdir()
        (mismatch / "job.inp").write_text(_OPT_FREQ)
        (mismatch / "job.out").write_text(
            _CYCLE.format(n=1) + "\n"
            + "CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
            + "  O      0.000000    0.000000    0.000000\n"
            + "  H      0.960000    0.000000    0.000000\n"
            + "FINAL SINGLE POINT ENERGY     -80.000000000\n"
            + _TABLE.format(g=1e-2, c="YES") + "\n"
            + _CONVERGED + "\n\n"
            + _freqs(MODE_FREQS) + _normal_modes(MODE_VECTORS) + DONE + "\n")
        code, out, err = run_chemchi([*argv, "displace", "modes_mismatch", "--mode", "3"])
        check("a mode no geometry holds is refused with the existing wording",
              code == 2 and "no geometry in this job holds mode 3 (3 atoms)" in err, err)

        code, out, err = run_chemchi([*argv, "displace", "modes_all"])
        check("--mode is required", code == 2, f"{code} {err!r}")


def test_displace_writes_the_file_with_o():
    print("\ndisplace -o writes the geometry to a file, and refuses an existing one")
    import tempfile
    from pathlib import Path

    from chemchi.core.geometry import read_xyz

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _displace_job(root)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        target = root / "react.xyz"

        code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3",
                                   "-o", str(target)])
        text = target.read_text() if target.exists() else ""
        atoms = read_xyz(target) if target.exists() else None
        atoms_ok = atoms is not None and len(atoms) == 3 and all(
            a[0] == e[0] and all(abs(x - y) < 1e-6 for x, y in zip(a[1:], e[1:]))
            for a, e in zip(atoms, [("O", 0.2418343, 0.0, 0.0),
                                    ("H", 1.16, -0.3333333, 0.0),
                                    ("H", -0.04, 0.93, 0.5)]))
        check("-o writes the count, provenance and atoms to the file and reports it",
              code == 0 and out == f"wrote {target} (3 atoms)\n"
              and text.splitlines()[0] == "3"
              and text.splitlines()[1]
              == "modes_all · cycle 2 · mode 3 (-150.00 cm-1) · "
                 "direction + · amplitude 0.5 Å"
              and atoms_ok,
              f"{code} {out!r} {err!r} {text!r} {atoms!r}")

        code, doc, err = run_json([*argv, "displace", "modes_all", "--mode", "3",
                                "--direction", "-", "-o", str(root / "react2.xyz")])
        check("--json records the written file",
              code == 0 and doc is not None
              and doc.get("written") == str(root / "react2.xyz"),
              f"{code} {doc} {err}")

        before = target.read_text() if target.exists() else ""
        code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3",
                                   "-o", str(target)])
        after = target.read_text() if target.exists() else ""
        check("an existing file is refused, nothing is written, and stdout stays empty",
              code == 2 and "exists: chemchi displace never overwrites a file" in err
              and after == before and out == "",
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3"])
        check("with no output form the geometry still goes to stdout",
              code == 0 and out.splitlines()[0] == "3"
              and "direction + · amplitude 0.5 Å" in out,
              f"{code} {out!r} {err!r}")


def test_displace_seeds_a_draft_from_another_job():
    print("\ndisplace --inhess: the drafted input starts from another job's Hessian")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _displace_job(root)
        (root / "modes_all" / "job.inp").write_text(
            "! B97-3c Opt Freq\n%geom\n  Calc_Hess true\n  Recalc_Hess 5\n"
            "  MaxIter 50\nend\n* xyz 0 1\nO 0 0 0\n*\n")
        hess_job = root / "seed"
        hess_job.mkdir()
        (hess_job / "job.inp").write_text(_OPT_FREQ)
        (hess_job / "job.hess").write_text("hessian\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        product = root / "product"
        code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3",
                                   "--draft", str(product), "--inhess", "seed",
                                   "--no-focus"])
        lines = ((product / "job.inp").read_text().splitlines()
                 if (product / "job.inp").exists() else [])
        check("the draft reads the Hessian from the other job, relatively",
              code == 0
              and any(line.strip() == "inhess Read" for line in lines)
              and any(line.strip() == 'InHessName "../seed/job.hess"' for line in lines),
              f"{code} {out!r} {err!r} {lines!r}")

        check("its Calc_Hess line goes and its other %geom lines stay",
              not any(line.strip().startswith("Calc_Hess") for line in lines)
              and any(line.strip() == "Recalc_Hess 5" for line in lines)
              and any(line.strip() == "MaxIter 50" for line in lines)
              and sum(line.startswith("%geom") for line in lines) == 1,
              "\n".join(lines))

        code, doc, err = run_json([*argv, "displace", "modes_all", "--mode", "3",
                                "--draft", str(root / "product_json"),
                                "--inhess", "seed", "--no-focus"])
        check("--json names the seed Hessian it used",
              code == 0 and doc is not None and doc["draft"]["inhess"] is not None
              and Path(doc["draft"]["inhess"]).resolve() == (hess_job / "job.hess").resolve(),
              f"{code} {doc} {err}")

        code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3",
                                   "--keywords", "! B97-3c Opt Freq TightOpt",
                                   "--draft", str(root / "kw"), "--inhess", "seed",
                                   "--no-focus"])
        kw_lines = ((root / "kw" / "job.inp").read_text().splitlines()
                    if (root / "kw" / "job.inp").exists() else [])
        check("--keywords sets the reoptimisation's ! line alongside the seed",
              code == 0 and "! B97-3c Opt Freq TightOpt" in kw_lines
              and any(line.strip() == "inhess Read" for line in kw_lines),
              f"{code} {out!r} {err!r} {kw_lines!r}")

        code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3",
                                   "--inhess", "seed"])
        check("--inhess without --draft is refused and writes nothing",
              code == 2 and "--inhess" in err and "--draft" in err, f"{code} {out!r} {err!r}")

        no_hess = root / "no_hess"
        code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3",
                                   "--draft", str(no_hess), "--inhess", "modes_all",
                                   "--no-focus"])
        check("a Job without its <stem>.hess is refused, naming it",
              code == 2 and "modes_all has no job.hess" in err
              and not no_hess.exists(),
              f"{code} {out!r} {err!r}")


def test_measure_names_the_geometry_it_measured():
    print("\nmeasure: the distance, angle or dihedral on the geometry a flag names")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([*argv, "measure", "water", "0", "1"])
        check("a distance prints the atoms, their elements and the cycle",
              code == 0 and out == "distance 0-1: 0.960 Å (O-H) · water · cycle 2\n",
              f"{code} {(out + err)!r}")

        code, doc, err = run_json([*argv, "measure", "water", "1", "0", "2"])
        check("--json gives the kind, the value to four decimals and the atoms",
              doc is not None and doc["kind"] == "angle" and doc["value"] == 104.4703
              and doc["unit"] == "degree"
              and doc["atoms"] == [{"atom": 1, "element": "H"}, {"atom": 0, "element": "O"},
                                   {"atom": 2, "element": "H"}]
              and doc["point"]["cycle"] == 2 and doc["job"] == "water",
              f"{code} {doc} {err}")

        code, out, err = run_chemchi([*argv, "measure", "water", "0", "1", "--cycle", "1"])
        check("--cycle measures the geometry that cycle printed",
              code == 0 and out == "distance 0-1: 0.960 Å (O-H) · water · cycle 1\n",
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([*argv, "measure", "water", "0", "5"])
        check("an atom the geometry does not have is refused with its size",
              code == 2 and "atom 5 is out of range: the geometry has 3 atoms (0-2)" in err, err)

        code, out, err = run_chemchi([*argv, "measure", "water", "0"])
        check("fewer than two atoms is a usage error",
              code == 2 and "measure takes 2 to 4 atoms, got 1" in err, err)

        code, out, err = run_chemchi([*argv, "measure", "water", "0", "1", "--cycle", "9"])
        check("a cycle the kept history does not hold is refused",
              code == 2 and "cycle 9: not in the kept history" in err, err)

        code, out, err = run_chemchi([*argv, "measure", "water", "--group", "0,1", "--group", "1,0,2"])
        check("several --group measurements print one line each",
              code == 0 and out == (
                  "distance 0-1: 0.960 Å (O-H) · water · cycle 2\n"
                  "angle 1-0-2: 104.5° (H-O-H) · water · cycle 2\n"),
              f"{code} {(out + err)!r}")

        code, doc, err = run_json([*argv, "measure", "water", "--group", "0,1", "--group", "1,0,2"])
        check("--json puts several measurements in a measurements list",
              doc is not None and len(doc["measurements"]) == 2
              and doc["measurements"][0]["kind"] == "distance"
              and doc["measurements"][1]["value"] == 104.4703
              and "atoms" not in doc,
              f"{code} {doc} {err}")

        code, out, err = run_chemchi([*argv, "measure", "water", "--atoms", "0,1",
                                   "--atoms", "1 0 2"])
        check("--atoms is --group under another name, comma- or space-separated",
              code == 0 and out == (
                  "distance 0-1: 0.960 Å (O-H) · water · cycle 2\n"
                  "angle 1-0-2: 104.5° (H-O-H) · water · cycle 2\n"),
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([*argv, "measure", "water", "0", "1", "--group", "1,0,2"])
        check("atoms as arguments and --group together are refused",
              code == 2 and "not both" in err, err)

        code, out, err = run_chemchi([*argv, "measure", "water", "0", "1", "--atoms", "1,0,2"])
        check("atoms as arguments and --atoms together are refused too",
              code == 2 and "not both" in err, err)

        code, out, err = run_chemchi([*argv, "measure", "water", "--group", "0,1,2,3,4"])
        check("a --group of more than four atoms is refused with its size",
              code == 2 and "measure takes 2 to 4 atoms, got 5" in err, err)

        code, out, err = run_chemchi([*argv, "measure", "water", "--group", "0,1"])
        code_j, doc, err_j = run_json([*argv, "measure", "water", "--group", "0 1"])
        check("one --group keeps the old text and JSON shape",
              code == 0 and out == "distance 0-1: 0.960 Å (O-H) · water · cycle 2\n"
              and code_j == 0 and doc is not None and doc["kind"] == "distance"
              and doc["value"] == 0.96 and "measurements" not in doc,
              f"{code}/{code_j} {(out + err)!r} {doc} {err_j}")


def test_the_bond_cache_holds_the_geometry_it_answers_for():
    print("\nthe geometry pane's bond cache is keyed by the atom list itself, not its id")
    from types import SimpleNamespace

    from chemchi.tui.app import RotatableGeometryImage

    # An id is an address CPython reuses as soon as a list is freed, so a
    # cache keyed by `id(atoms)` could serve a superseded geometry's bonds to
    # a new one. Holding the list keeps its address from being reused.
    pane = SimpleNamespace(_bond_cache=None)
    water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]
    first = RotatableGeometryImage._bonds_for(pane, water)
    check("the cache holds the list it was computed for",
          pane._bond_cache[0] is water and sorted(first) == [(0, 1), (0, 2)], f"{pane._bond_cache}")
    check("the same list is answered from the cache",
          RotatableGeometryImage._bonds_for(pane, water) is first)
    pair = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0)]
    check("a different list is bonded afresh",
          RotatableGeometryImage._bonds_for(pane, pair) == [(0, 1)] and pane._bond_cache[0] is pair,
          f"{pane._bond_cache}")


def test_errors_and_show_name_an_iteration_limit_and_a_lost_neb_image():
    print("\n#317: errors quotes the iteration-limit box, and a lost NEB image's xtb error")
    with _Tree() as t:
        opt = t.root / "limit_opt"
        opt.mkdir()
        (opt / "job.inp").write_text("! XTB Opt Freq\n* xyz 0 1\nC 0 0 0\nH 1 0 0\n*\n")
        (opt / "job.out").write_text("some output\n" + _ITERATION_LIMIT_BOX)
        code, doc, err = t.json("show", "limit_opt")
        flags = [f["code"] for f in ((doc or {}).get("job") or {}).get("attention", [])]
        check("show lists opt_not_converged for an output that ended in the box",
              "opt_not_converged" in flags, f"{code} {flags} {err}")
        code, out, err = t.run("errors", "limit_opt", "--context", "1")
        check("errors quotes the box's line",
              "did not converge but reached the maximum" in out,
              f"{code} {out!r} {err!r}")

        neb = t.root / "limit_neb"
        neb.mkdir()
        (neb / "job.inp").write_text("! XTB NEB-TS Freq\n* xyz 0 1\nC 0 0 0\nH 1 0 0\n*\n")
        (neb / "job.out").write_text(
            "some output\n" + _ITERATION_LIMIT_BOX
            + "[file orca_main/run.cpp, line 1557]: ORCA finished with error return"
              " - aborting the run\n")
        code, doc, err = t.json("show", "limit_neb")
        flags = [f["code"] for f in ((doc or {}).get("job") or {}).get("attention", [])]
        check("a NEB-TS whose TS optimisation hit the limit carries opt_not_converged",
              "opt_not_converged" in flags, f"{code} {flags} {err}")
        code, out, err = t.run("errors", "limit_neb", "--context", "1")
        check("and errors quotes the box there too",
              "did not converge but reached the maximum" in out,
              f"{code} {out!r} {err!r}")

        lost = t.root / "lost_image"
        lost.mkdir()
        (lost / "job.inp").write_text("! XTB NEB-TS Freq\n* xyz 0 1\nC 0 0 0\nH 1 0 0\n*\n")
        (lost / "job.out").write_text(
            "some output\nERROR: GBW-File job_im4.gbw not found\n"
            "[file orca_main/run.cpp, line 1557]: ORCA finished with error return"
            " - aborting the run\n")
        (lost / "job_im4.xtberr").write_text(
            "Self consistent charge iterator did not converge\n")
        code, doc, err = t.json("show", "lost_image")
        flags = {f["code"]: f["message"]
                 for f in ((doc or {}).get("job") or {}).get("attention", [])}
        message = flags.get("failed", "")
        check("the failed flag names image 4 and its xtb reason, not the run.cpp marker",
              "image 4" in message
              and "Self consistent charge iterator did not converge" in message
              and "run.cpp" not in message,
              f"{code} {message!r} {err}")
        code, out, err = t.run("errors", "lost_image", "--context", "1")
        check("errors quotes the image's job_im4.xtberr line",
              "job_im4.xtberr" in out
              and "Self consistent charge iterator did not converge" in out,
              f"{code} {out!r} {err!r}")

        bare = t.root / "lost_image_bare"
        bare.mkdir()
        (bare / "job.inp").write_text("! XTB NEB-TS Freq\n* xyz 0 1\nC 0 0 0\nH 1 0 0\n*\n")
        (bare / "job.out").write_text(
            "some output\nERROR: GBW-File job_im4.gbw not found\n"
            "[file orca_main/run.cpp, line 1557]: ORCA finished with error return"
            " - aborting the run\n")
        code, doc, err = t.json("show", "lost_image_bare")
        flags = {f["code"]: f["message"]
                 for f in ((doc or {}).get("job") or {}).get("attention", [])}
        check("without the xtberr file the failed message still names image 4",
              "image 4" in flags.get("failed", ""),
              f"{code} {flags.get('failed')!r} {err}")


def test_tail_grep_searches_the_whole_log():
    print("\ntail --grep: the whole log, not a window at its end")
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "job.inp").write_text("! B97-3c Opt\n")
        (d / "job.out").write_text(
            "A_UNIQUE_SETUP_LINE\n" + "".join(f"filler {i}\n" for i in range(2500)) + "END\n")
        code, out, err = run_chemchi(["--root", tmp, "--liveness", "mtime", "--no-cache",
                                   "tail", tmp, "--grep", "A_UNIQUE_SETUP_LINE"])
        check("a match above the old 2000-line window is found",
              code == 0 and out.strip() == "A_UNIQUE_SETUP_LINE", f"{code} {out!r} {err}")
        code, out, err = run_chemchi(["--root", tmp, "--liveness", "mtime", "--no-cache",
                                   "tail", tmp, "--grep", "NO_SUCH_LINE_ANYWHERE"])
        check("a pattern with no match prints nothing and exits 0",
              code == 0 and out == "", f"{code} {out!r} {err}")


def test_input_names_one_frozen_atom():
    print("\ninput: a constraint that freezes one atom is singular")
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "job.inp").write_text(
            "! B97-3c Opt\n"
            "%geom\n"
            "  Constraints\n"
            "    { C 2 C }\n"
            "  end\n"
            "end\n"
            "* xyz 0 1\n"
            "O 0 0 0\n"
            "H 0 0 1\n"
            "H 0 1 0\n"
            "H 1 0 0\n"
            "*\n")
        code, out, err = run_chemchi(["--root", tmp, "--liveness", "mtime", "--no-cache",
                                   "input", tmp])
        check("'frozen     1 atom: 2', never '1 atoms'",
              code == 0 and "frozen     1 atom: 2" in out and "1 atoms" not in out,
              f"{code} {out!r} {err}")


def test_a_cached_state_equals_a_fresh_parse():  # noqa: PLR0915
    print("\nthe state cache: a resumed parse equals a fresh one, and a stale entry is refused")
    import tempfile
    from pathlib import Path
    from chemchi.core import cache
    from chemchi.core.dispatch import new_parser
    from chemchi.core.parser import update_job

    saved = os.environ.get("XDG_CACHE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            job_dir = Path(tmp) / "job"
            job_dir.mkdir()
            out = job_dir / "job.out"
            cut = SYNTHETIC_OUTPUT.index("VIBRATIONAL FREQUENCIES")
            head, rest = SYNTHETIC_OUTPUT[:cut], SYNTHETIC_OUTPUT[cut:]
            out.write_text(head)

            first = new_parser(job_dir)
            update_job(first)
            check("an entry is written for a parsed output", cache.save(first))

            with open(out, "a") as f:
                f.write(rest)
            resumed = new_parser(job_dir)
            check("and read back", cache.restore(resumed)
                  and resumed.state.offset == len(head.encode()))
            update_job(resumed)
            fresh = new_parser(job_dir)
            update_job(fresh)
            a, b = state_fields(resumed.state), state_fields(fresh.state)
            differ = [k for k in a if k not in ("mtime",) and a[k] != b[k]]
            check("restored, then updated with the appended bytes, it equals a fresh parse",
                  not differ, f"{differ}")

            original_version = cache.CACHE_VERSION
            try:
                cache.CACHE_VERSION = original_version + 1
                check("an entry of another version is refused",
                      not cache.restore(new_parser(job_dir)))
            finally:
                cache.CACHE_VERSION = original_version

            cache.save(fresh)
            replacement = job_dir / "job.out.new"
            replacement.write_text(SYNTHETIC_OUTPUT + "\n" * 10)
            os.replace(replacement, out)
            check("a replaced file (a new inode) is refused",
                  not cache.restore(new_parser(job_dir)))

            long = new_parser(job_dir)
            update_job(long)
            cache.save(long)
            out.write_text("short\n")  # truncated in place: same inode
            check("so is a file shorter than the entry's offset",
                  not cache.restore(new_parser(job_dir)))

            cache.entry_path(out).write_text("not a cache entry")
            check("and a corrupt entry is no entry, not an error", not cache.restore(new_parser(job_dir)))

            mid = new_parser(job_dir)
            mid.feed_text("CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n")
            mid.state.has_out, mid.state.offset = True, 10
            check("a state caught inside a block is not saved", not cache.save(mid))
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_a_cache_entry_at_any_cut_point_resumes_like_a_fresh_parse():
    print("\nthe cache carries the parser's state between blocks: a parse "
          "resumed at any cut point equals a fresh one")
    import tempfile
    from pathlib import Path

    from chemchi.core import cache
    from chemchi.core.dispatch import new_parser
    from chemchi.core.parser import update_job

    saved = os.environ.get("XDG_CACHE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            for label, (name, text, cut) in enumerate(resume_cut_patterns()):
                phrase = name.replace("_", " ")
                job_dir = Path(tmp) / f"cut{label}"
                job_dir.mkdir()
                out = job_dir / "job.out"
                out.write_text(text[:cut])
                first = new_parser(job_dir)
                update_job(first)
                check(f"{phrase}: an entry is written", cache.save(first))
                with open(out, "a") as handle:
                    handle.write(text[cut:])
                resumed = new_parser(job_dir)
                check(f"{phrase}: and read back", cache.restore(resumed))
                update_job(resumed)
                fresh = new_parser(job_dir)
                update_job(fresh)
                a, b = state_fields(resumed.state), state_fields(fresh.state)
                differ = [key for key in a
                          if key not in ("mtime",) and a[key] != b[key]]
                check(f"{phrase}: resumed equals fresh", not differ,
                      f"{differ}")
                check(f"{phrase}: start_atoms is the first point's own atoms",
                      any(point.atoms is resumed.state.start_atoms
                          for point in resumed.state.points),
                      f"{[(point.key, point.atoms is resumed.state.start_atoms) for point in resumed.state.points]}")
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_the_cli_uses_the_cache_and_can_refuse_it():
    print("\nthe CLI reads through the cache, and --no-cache bypasses it")
    from chemchi.core import cache
    with _Tree() as t:
        entry = cache.entry_path(t.dirs["opt_done"] / "job.out")
        code, _, _ = t.run("--no-cache", "show", "opt_done")
        check("--no-cache writes nothing", code == 0 and not entry.exists())
        code, first, _ = t.json("show", "opt_done")
        check("a command writes an entry", code == 0 and entry.exists())
        code, second, _ = t.json("show", "opt_done")
        check("and a second run from it reports the same", first == second or
              {k: v for k, v in first["job"].items() if k != "last_output_age_s"}
              == {k: v for k, v in second["job"].items() if k != "last_output_age_s"})


def test_a_cached_connectivity_run_equals_the_cold_run():
    print("\na cached connectivity run keeps the start geometry's identity, "
          "so it prints what a cold run prints")
    import json
    import tempfile
    from pathlib import Path

    saved = os.environ.get("XDG_CACHE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "root"
        root.mkdir(parents=True, exist_ok=True)
        first_geometry_orders_job(root)
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            argv = ["--root", str(root), "--liveness", "mtime",
                    "connectivity", "bo_first", "--json"]
            cold_code, cold, cold_err = run_chemchi(argv)
            warm_code, warm, warm_err = run_chemchi(argv)
            cold_orders = json.loads(cold).get("bond_orders") if cold_code == 0 else None
            warm_orders = json.loads(warm).get("bond_orders") if warm_code == 0 else None
            check("the cold run reports the first geometry's bond orders",
                  cold_code == 0 and cold_orders is not None
                  and cold_orders.get("point") == "cycle 1",
                  f"{cold_code} {cold_orders} {cold_err[-300:]}")
            check("the cached run reports the same",
                  warm_code == 0 and warm == cold and warm_err == cold_err,
                  f"{warm_code} {warm_orders} {warm_err[-300:]}")
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_an_xtb_or_crest_cache_entry_is_read_back():
    print("\nan xtb and a CREST cache entry restore")
    import tempfile
    from pathlib import Path

    from chemchi.core import cache
    from chemchi.core.dispatch import new_parser
    from chemchi.core.parser import update_job

    saved = os.environ.get("XDG_CACHE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            for program, name, text in (
                    ("xtb", "xtb.log", XTB_OPT_LOG),
                    ("crest", "crest.log", CREST_DONE_LOG)):
                job_dir = Path(tmp) / program
                job_dir.mkdir()
                (job_dir / name).write_text(text)
                parser = new_parser(job_dir, "job", program, name)
                update_job(parser)
                check(f"{program}: an entry is written", cache.save(parser))
                resumed = new_parser(job_dir, "job", program, name)
                check(f"{program}: and read back", cache.restore(resumed))
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_a_pick_ring_leaves_the_nearer_atoms_cells_to_it():
    print("\na pick's ring takes no dot in the owner map, so a click "
          "on the nearer atom under it picks the nearer atom")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core.geometry import SELECTION_RGB
    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(150, 44)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while ((not app.jobs or not all(job.status_known for job in app.jobs)
                    or pane.session.job is None or pane._pick_map is None)
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            pane.focus()
            pane.elev, pane.azim = 0.0, 0.0
            pane._input.request()
            await pilot.pause(0.3)

            pane.set_selection((0,))
            deadline = _time.monotonic() + 3
            cell = None
            while cell is None and _time.monotonic() < deadline:
                await pilot.pause(0.05)
                stored = pane._pick_map
                if stored is None:
                    continue
                _atoms, _view, frame = stored
                for row in range(frame.height):
                    for col in range(frame.width):
                        x0, y0 = col * 2, row * 4
                        dots = [(y0 + dy) * frame.dots_w + x0 + dx
                                for dy in range(4) for dx in (0, 1)]
                        near = any(frame.owner[k] == 1 for k in dots)
                        ring = any(frame.colour[k] == SELECTION_RGB and frame.ink[k]
                                   for k in dots)
                        if near and ring:
                            cell = (col, row)
                            break
                    if cell is not None:
                        break
            check("a cell holds the nearer atom's dots under the pick's ring",
                  cell is not None, f"{cell}")

            if cell is not None:
                pane.on_click(_click_event(pane, *cell))
                check("the click picks the nearer atom, not the ringed one",
                      pane.session.picks == (0, 1), f"{pane.session.picks}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # Atom 1 is nearer the camera, so atom 0's pick ring crosses its ball.
        _atoms_job(root, "ring", [("C", 0.0, 0.0, 0.0), ("O", 0.7, 0.25, 0.0)])
        asyncio.run(drive(root))


def test_the_order_cache_notices_a_late_block():
    print("\na block that lands on a point after the frame that borrowed "
          "cycle 1's orders is read on the next call")
    import tempfile
    from pathlib import Path

    from chemchi.core.job import Job
    from chemchi.core.parser import GeometryPoint
    from chemchi.tui.app import TextGeometry

    def make_job(root, name, first_block, second_block):
        d = root / name
        d.mkdir()
        (d / "job.inp").write_text("! r2SCAN-3c Opt\n* xyz 0 1\nC 0 0 0\nO 1.2 0 0\n*\n")
        job = Job(d, name, root)
        first = [("C", 0.0, 0.0, 0.0), ("O", 1.2, 0.0, 0.0)]
        second = [("C", 0.0, 0.0, 0.0), ("O", 1.3, 0.0, 0.0)]
        p1 = GeometryPoint(None, 1, atoms=first, bond_orders=first_block)
        p2 = GeometryPoint(None, 2, atoms=second, bond_orders=second_block)
        job.state.points = [p1, p2]
        job.state.atoms = second
        job.state.start_atoms = first
        return job, p1, p2

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job, _p1, p2 = make_job(root, "late_second", {(0, 1): 2.0}, None)
        pane = TextGeometry()
        orders, label = pane._orders_for(job, None)
        check("following before the shown point's block lands borrows cycle 1",
              orders is not None and orders.orders == {(0, 1): 2.0} and label == "cycle 1",
              f"{orders and orders.orders} {label}")
        p2.bond_orders = {(0, 1): 1.0}
        orders, label = pane._orders_for(job, None)
        check("the block that lands on the shown point replaces the borrowed one",
              orders is not None and orders.orders == {(0, 1): 1.0} and label is None,
              f"{orders and orders.orders} {label}")

        job, p1, _p2 = make_job(root, "late_first", None, None)
        pane = TextGeometry()
        check("with no block anywhere there is no fallback to title",
              pane._orders_for(job, None) == (None, None))
        p1.bond_orders = {(0, 1): 2.0}
        orders, label = pane._orders_for(job, None)
        check("the first geometry's block arriving later is read and named",
              orders is not None and orders.orders == {(0, 1): 2.0} and label == "cycle 1",
              f"{orders and orders.orders} {label}")


def test_summary_rows_wrap_under_their_value():
    print("\na long summary row wraps under its value, not under its label")
    import io
    import tempfile
    from pathlib import Path

    from rich.console import Console


    from chemchi.core.job import Job
    from chemchi.core.liveness import Liveness
    from chemchi.core.report import build_report, summary_lines
    from chemchi.tui.app import summary_renderable

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "job.inp").write_text(DIMER_QMXTB_INP)
        job = Job(d, "job", d.parent)
        job.refresh(Liveness(None, "mtime"))
        stream = io.StringIO()
        console = Console(width=30, record=True, file=stream)
        console.print(summary_renderable(summary_lines(build_report(job)), {}))
        shown = stream.getvalue().splitlines()

    labels = ("status", "run", "level", "system", "QM", "frozen",
              "coords", "procs")
    check("a labelled row starts on its label's line",
          any(line.startswith("system   6 atoms") for line in shown), f"{shown}")
    check("and a wrapped value continues under the value, not the label",
          all(line.startswith(labels) or line.startswith(" " * 9) for line in shown),
          f"{shown}")


def test_a_markup_like_source_name_draws_as_written_on_the_geometry_title():
    print("\n#417: a coords file named with markup draws as written on the "
          "geometry pane's title")
    import asyncio
    import tempfile
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _wait_for_jobs(app, pilot)
            await _select(app, pilot, "job")
            await app.workers.wait_for_complete()
            await pilot.pause(0.2)
            geometry = app.query_one("#geometry")
            drawn = _drawn_border(geometry.border_title)
            check("the title draws the input's source file as written, with "
                  "no style parsed from it",
                  drawn.plain.endswith("input geometry, geom[red].xyz")
                  and not drawn.spans,
                  f"{geometry.border_title!r} {drawn.plain!r} {drawn.spans}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job = root / "job"
        job.mkdir()
        (job / "job.inp").write_text("! B97-3c\n* xyzfile 0 1 geom[red].xyz\n")
        (job / "geom[red].xyz").write_text(
            "3\nwater\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n")
        asyncio.run(drive(root))


def test_a_typed_value_lands_on_the_geometry_shown():
    print("\na value typed into e previews the geometry the pane shows at enter")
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
            await pilot.press("s")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"1 0 2")
            await pilot.press("enter")
            await pilot.pause(0.2)

            await pilot.press("e")
            await pilot.pause(0.2)
            # The prompt is answered later, and the pane can move meanwhile
            # (a running job printing a new cycle, here the chart scrubbing
            # to cycle 1): the value belongs on the geometry shown at enter,
            # not the one the prompt was opened on.
            chart = app.query_one("#chart")
            chart.select_point(cycle=1)
            app.update_detail()
            await pilot.pause(0.2)

            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"110")
            await pilot.press("enter")
            await pilot.pause(0.2)

            check("the typed value previews on the geometry shown at enter",
                  geometry.session.edits
                  and geometry.session.edits[-1].where == "cycle 1"
                  and "DRAFT set angle 1-0-2 to 110.0°" in geometry.border_title,
                  f"{geometry.session.edits} {geometry.border_title!r}")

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


def test_check_reads_the_neb_end_file():
    print("\ncheck: the NEB end file a %neb block names (#113)")
    import tempfile
    from pathlib import Path

    G = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"

    def neb_input(name="NEB_End_XYZFile", geometry="O 0.0 0.0 0.0\nH 0.96 0.0 0.0\n"
                                                   "H -0.24 0.93 0.0\n"):
        return (f"! B97-3c NEB-TS\n%neb\n  {name} \"product.xyz\"\nend\n"
                f"* xyz 0 1\n{geometry}*\n")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        cases = {
            "missing": neb_input(),
            "count": neb_input(),
            "elem": neb_input(),
            "ok": neb_input(),
            "lower": neb_input(name="neb_end_xyzfile"),
            "coords": ("! B97-3c NEB-TS\n%coords\n  CTyp xyz\n  Charge 0\n  Mult 1\n"
                       "  coords\n" + G + "  end\nend\n%neb\n"
                       "  NEB_End_XYZFile \"product.xyz\"\nend\n"),
        }
        for name, body in cases.items():
            d = root / name
            d.mkdir()
            (d / "job.inp").write_text(body)
        end = root / "count" / "product.xyz"
        end.write_text("2\nend\nO 0 0 0\nH 1.4 0 0\n")
        (root / "elem" / "product.xyz").write_text(
            "3\nend\nO 0 0 0\nO 1.4 0 0\nH -0.24 0.93 0\n")
        (root / "ok" / "product.xyz").write_text("3\nend\n" + G.replace("0.96", "1.40"))
        (root / "lower" / "product.xyz").write_text("2\nend\nO 0 0 0\nH 1.4 0 0\n")
        (root / "coords" / "product.xyz").write_text(
            "9\nend\n" + "".join("O 0 0 0\n" for _ in range(9)))
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, doc, err = run_json([*argv, "check", "missing"])
        check("a missing end file is an error and check exits 1",
              code == 1 and doc is not None
              and any(f["code"] == "neb_end_file" and "does not exist" in f["message"]
                      for f in doc["errors"]), f"{code} {doc} {err}")
        code, out, err = run_chemchi([*argv, "run", "missing", "--dry-run"])
        check("and run --dry-run exits 2", code == 2, f"{code} {out!r} {err!r}")

        code, doc, err = run_json([*argv, "check", "count"])
        check("another atom count is an error naming both counts",
              code == 1 and doc is not None
              and any(f["code"] == "neb_end_file"
                      and f["message"] == "product.xyz: the NEB end has 2 atoms and the "
                                          "input's geometry 3" for f in doc["errors"]),
              f"{code} {doc} {err}")
        code, out, err = run_chemchi([*argv, "run", "count", "--dry-run"])
        check("and run --dry-run exits 2", code == 2, f"{code} {out!r} {err!r}")

        code, doc, err = run_json([*argv, "check", "elem"])
        check("an element out of order is an error naming the first such atom",
              code == 1 and doc is not None
              and any(f["code"] == "neb_end_file"
                      and f["message"] == "product.xyz: atom 1 is O there and H in the "
                                          "input's geometry" for f in doc["errors"]),
              f"{code} {doc} {err}")
        code, out, err = run_chemchi([*argv, "run", "elem", "--dry-run"])
        check("and run --dry-run exits 2", code == 2, f"{code} {out!r} {err!r}")

        code, doc, err = run_json([*argv, "check", "ok"])
        check("the same atoms in the same order give no finding, and the key set is the base's",
              code == 0 and doc is not None
              and set(doc) == {"schema", "job", "atoms", "electrons", "charge", "mult",
                               "seed_hessian_displacements", "final_hessian_displacements",
                               "errors", "warnings"}
              and not any(f["code"] == "neb_end_file" for f in doc["errors"]),
              f"{code} {doc} {err}")

        code, doc, err = run_json([*argv, "check", "lower"])
        check("the key is read in any letter case, and a mismatched file is still an error",
              code == 1 and doc is not None
              and any(f["code"] == "neb_end_file" for f in doc["errors"])
              and not any(f["code"] == "neb_end_file" for f in doc["warnings"]),
              f"{code} {doc} {err}")

        code, doc, err = run_json([*argv, "check", "coords"])
        check("an input whose own geometry is not read checks the file's existence only",
              code == 0 and doc is not None
              and not any(f["code"] == "neb_end_file" for f in doc["errors"]),
              f"{code} {doc} {err}")


def test_irc_leaves_no_empty_geom():
    print("\nderive --irc: a %geom the Hessian lines leave empty goes too")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = root / "ts"
        src.mkdir()
        (src / "job.inp").write_text(
            "! B97-3c OptTS Freq\n%geom\n  inhess Read\n  InHessName \"ts.hess\"\nend\n"
            "* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
        (src / "job.hess").write_text("hessian\n")
        (src / "job.out").write_text("")
        code, out, err = run_chemchi([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "derive", "ts", "--keywords", "! B97-3c IRC", "--irc", "--no-focus",
            "--draft", str(root / "irc")])
        written = (root / "irc" / "job.inp").read_text()
        check("the %geom the inhess lines emptied is not written",
              code == 0 and "%geom" not in written and "inhess" not in written
              and written.count("%irc") == 1, f"{code} {out!r} {err!r} {written!r}")


def test_check_finds_what_would_fail():
    print("\ncheck: the input faults that would waste a run, before it runs")
    import tempfile
    from pathlib import Path

    water = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        def draft(name, body, out=False):
            d = root / name
            d.mkdir()
            (d / "job.inp").write_text(body)
            if out:
                (d / "job.out").write_text("")

        draft("water", "! B97-3c Opt\n* xyz 0 1\n" + water + "*\n")
        code, out_text, err = run_chemchi([*argv, "check", "water"])
        check("a clean input exits 0 and counts the whole system",
              code == 0 and out_text.splitlines()[-1]
              == "0 error(s), 0 warning(s) · 3 atoms, 10 electrons, charge 0, multiplicity 1",
              f"{code} {(out_text + err)!r}")

        draft("doublet", "! B97-3c Opt\n* xyz 0 2\n" + water + "*\n")
        code, out_text, err = run_chemchi([*argv, "check", "doublet"])
        check("an even electron count cannot have an odd multiplicity",
              code == 1 and "error: 10 electrons cannot have multiplicity 2: "
                            "it needs an odd number" in out_text,
              f"{code} {(out_text + err)!r}")

        draft("scan", "! B97-3c Opt\n%geom\n  Scan\n    B 0 5 = 1.0, 2.0, 3\n  end\nend\n"
                      "* xyz 0 1\n" + water + "*\n")
        code, out_text, err = run_chemchi([*argv, "check", "scan"])
        check("an atom number past the geometry names the group it came from",
              code == 1 and "error: atom 5 in `Scan B 0 5` is out of range: "
                            "the geometry has 3 atoms (0-2)" in out_text,
              f"{code} {(out_text + err)!r}")

        draft("missing", "! B97-3c Opt\n* xyzfile 0 1 missing.xyz\n")
        code, out_text, err = run_chemchi([*argv, "check", "missing"])
        check("a geometry file that is not there is an error, not a silent skip",
              code == 1 and "error: missing.xyz: missing or not an XYZ file" in out_text,
              f"{code} {(out_text + err)!r}")

        draft("pal", "! B97-3c Opt\n%pal nprocs 100000 end\n* xyz 0 1\n" + water + "*\n")
        code, out_text, err = run_chemchi([*argv, "check", "pal"])
        check("more processes than this machine's physical cores is a warning, not an error",
              code == 0 and "warning: nprocs 100000 is more than this machine's "
                            "16 physical cores" in out_text.splitlines(),
              f"{code} {(out_text + err)!r}")

        draft("pal10", "! XTB SP PAL10\n* xyz 0 1\n" + water + "*\n")
        code, out_text, err = run_chemchi([*argv, "check", "pal10"])
        code_json, doc, json_err = run_json([*argv, "check", "pal10"])
        check("a PALn ORCA has no keyword for is an error naming the form that takes any count",
              code == 1 and code_json == 1 and doc is not None
              and {"code": "pal_keyword",
                   "message": "PAL10 is not an ORCA keyword: PAL takes (2-8, 16, 32, 64) "
                              "processes; `%pal nprocs 10 end` takes any process count"}
              in doc["errors"],
              f"{code} {doc} {(out_text + err + json_err)!r}")

        draft("pal1", "! XTB SP PAL1\n* xyz 0 1\n" + water + "*\n")
        code, doc, err = run_json([*argv, "check", "pal1"])
        check("PAL1, below ORCA's keyword set, is a pal_keyword error too",
              code == 1 and doc is not None
              and any(f["code"] == "pal_keyword" and "PAL1 is not an ORCA keyword" in f["message"]
                      and "`%pal nprocs 1 end`" in f["message"] for f in doc["errors"]),
              f"{code} {doc} {err}")

        draft("pal32", "! XTB SP PAL32\n* xyz 0 1\n" + water + "*\n")
        code, out_text, err = run_chemchi([*argv, "check", "pal32"], cpus=24)
        check("a PALn ORCA has a keyword for is fine, and warns above the physical cores",
              code == 0 and "warning: nprocs 32 is more than this machine's "
                            "24 physical cores" in out_text.splitlines(),
              f"{code} {(out_text + err)!r}")

        draft("pal_nprocs", "! XTB SP\n%pal nprocs 10 end\n* xyz 0 1\n" + water + "*\n")
        code, out_text, err = run_chemchi([*argv, "check", "pal_nprocs"], cpus=24)
        code_json, doc, json_err = run_json([*argv, "check", "pal_nprocs"], cpus=24)
        check("%pal nprocs takes any count: no pal_keyword error, no warning on enough cores",
              code == 0 and code_json == 0 and doc is not None
              and all(f["code"] != "pal_keyword" for f in doc["errors"])
              and all(f["code"] != "nprocs" for f in doc["warnings"])
              and "warning:" not in out_text,
              f"{code} {doc} {(out_text + err + json_err)!r}")

        draft("again", "! B97-3c Opt\n* xyz 0 1\n" + water + "*\n", out=True)
        code, doc, err = run_json([*argv, "check", "again"])
        check("an output a run would overwrite is reported in the JSON",
              code == 0 and doc is not None and {"code": "output_exists",
                  "message": "job.out exists: running this job again overwrites it"}
              in doc["warnings"], f"{code} {doc} {err}")

        draft("boundary", "! QM/XTB B97-3c Opt\n%qmmm\n  QMAtoms {0 1} end\n"
                          "  Charge_Total 0\n  Mult_Total 1\nend\n* xyz 0 1\n" + water + "*\n")
        code, out_text, err = run_chemchi([*argv, "check", "boundary"])
        check("a bond to a hydrogen across the QM boundary is named",
              code == 0 and "warning: QM atom 0 O is 0.96 Å from environment atom 2 H: "
                            "a bond to hydrogen crosses the QM boundary" in out_text,
              f"{code} {(out_text + err)!r}")

        code, doc, err = run_json([*argv, "check", "doublet"])
        check("--json reports the parity code and the electron count",
              doc is not None and code == 1 and doc["errors"][0]["code"] == "parity"
              and doc["electrons"] == 10, f"{code} {doc} {err}")


def test_check_reads_physical_cores():
    print("\ncheck: physical cores come from cpuinfo's pairs, then lscpu, then cpu_count")
    # The sources cannot be supplied through `check`: the declared machine
    # (`CHEMCHI_MACHINE_CPUS`) replaces the detection these parsers feed. A test that read the host's real
    # `/proc/cpuinfo` or lscpu would pass or fail on the machine, so the
    # parsers are pinned directly and the fallback order is pinned with them.
    from chemchi.core import inputcheck

    threads, sockets, per_socket = 32, 2, 12
    cpuinfo = "\n\n".join(
        f"processor\t: {n}\nphysical id\t: {n % sockets}\n"
        f"core id\t\t: {(n // sockets) % per_socket}\nsiblings\t: {threads // sockets}"
        for n in range(threads)) + "\n"
    lscpu = ("Architecture:            x86_64\n"
             f"CPU(s):                  {threads}\n"
             "Thread(s) per core:      2\n"
             f"Core(s) per socket:      {per_socket}\n"
             f"Socket(s):               {sockets}\n")
    physical = sockets * per_socket

    check("cpuinfo's 32 hardware threads are 24 unique (physical id, core id) pairs",
          inputcheck._physical_cores_from_cpuinfo(cpuinfo) == physical,
          f"{inputcheck._physical_cores_from_cpuinfo(cpuinfo)}")
    check("lscpu's 12 cores per socket times 2 sockets is 24, not its 32 CPUs",
          inputcheck._physical_cores_from_lscpu(lscpu) == physical,
          f"{inputcheck._physical_cores_from_lscpu(lscpu)}")
    check("a source without the fields reads no cores, so the next source is tried",
          inputcheck._physical_cores_from_cpuinfo("processor\t: 0\n") is None
          and inputcheck._physical_cores_from_lscpu("CPU(s): 32\n") is None)

    real = (inputcheck._cpuinfo_text, inputcheck._lscpu_text, inputcheck.os.cpu_count)
    inputcheck._cpuinfo_text = lambda: cpuinfo
    inputcheck._lscpu_text = lambda: lscpu
    inputcheck.os.cpu_count = lambda: threads
    try:
        check("cpuinfo answers before lscpu and the 32 hardware threads",
              inputcheck._machine_cpus() == physical,
              f"{inputcheck._machine_cpus()}")
        inputcheck._cpuinfo_text = lambda: None
        check("lscpu answers when cpuinfo is absent",
              inputcheck._machine_cpus() == physical,
              f"{inputcheck._machine_cpus()}")
        inputcheck._lscpu_text = lambda: None
        check("os.cpu_count answers, as the old behaviour, when neither source exists",
              inputcheck._machine_cpus() == threads,
              f"{inputcheck._machine_cpus()}")
    finally:
        inputcheck._cpuinfo_text, inputcheck._lscpu_text, inputcheck.os.cpu_count = real


def test_check_names_a_missing_hessian_and_the_freq_cost():
    print("\ncheck: the Hessian a quoted InHessName reads, and the numerical Hessians a job would run")
    import tempfile
    from pathlib import Path

    atoms = "H 0 0 0\nH 0 0 1.5\nH 0 1.5 0\nH 1.5 0 0\n"

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def write(name, body):
            d = root / name
            d.mkdir()
            (d / "job.inp").write_text(body)
            return d

        def check_json(d):
            return run_json(["--root", str(d), "--liveness", "mtime", "--no-cache", "check", str(d)])

        read_hess = write("a_read", "! B97-3c OptTS NumFreq\n%geom\n inhess Read\n"
                                    " InHessName \"job.hess\"\nend\n* xyz 0 1\n" + atoms + "*\n")
        code, doc, err = check_json(read_hess)
        check("a quoted Hessian that is not there is an error",
              code == 1 and doc is not None
              and any(f["code"] == "hessian_file" for f in doc["errors"]),
              f"{code} {doc} {err}")
        check("a read seed is not computed; a NumFreq final Hessian is",
              doc is not None and doc["final_hessian_displacements"] == 24
              and doc["seed_hessian_displacements"] is None, f"{doc}")

        (read_hess / "job.hess").write_text("any text")
        code, doc, err = check_json(read_hess)
        check("the error goes when the Hessian file exists",
              code == 0 and doc is not None
              and all(f["code"] != "hessian_file" for f in doc["errors"]),
              f"{code} {doc} {err}")

        anfreq = write("b_anfreq", "! B97-3c OptTS AnFreq\n%geom\n Calc_Hess true\n"
                                   " NumHess true\nend\n* xyz 0 1\n" + atoms + "*\n")
        code, doc, err = check_json(anfreq)
        check("a numerical seed is named; an analytic AnFreq final Hessian is not",
              doc is not None and doc["seed_hessian_displacements"] == 12
              and doc["final_hessian_displacements"] is None, f"{code} {doc} {err}")

        freq = write("c_freq", "! B97-3c OptTS Freq\n%geom\n Calc_Hess true\nend\n"
                               "* xyz 0 1\n" + atoms + "*\n")
        code, doc, err = check_json(freq)
        code_text, out_text, err_text = run_chemchi(
            ["--root", str(freq), "--liveness", "mtime", "--no-cache", "check", str(freq)])
        check("a single-layer Freq computes neither Hessian numerically",
              doc is not None and doc["seed_hessian_displacements"] is None
              and doc["final_hessian_displacements"] is None
              and code_text == 0 and "numerical Hessian" not in out_text,
              f"{code} {doc} {code_text} {(out_text + err_text)!r}")


def test_check_reads_the_qm_boundary():
    print("\ncheck: the QM boundary's cuts and the QM region's electron parity")
    import tempfile
    from pathlib import Path


    geometry = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in SELECT_ATOMS)

    def input_text(qm, mult):
        return (f"! QM/XTB B97-3c\n%qmmm\n  QMAtoms {{{qm}}} end\n  Charge_Total 0\n"
                f"  Mult_Total 1\nend\n* xyz 0 {mult}\n{geometry}*\n")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, qm, mult in (("q02", "0:2", 1), ("q02t", "0:2", 2),
                               ("q03", "0:3", 1), ("q0", "0", 1)):
            d = root / name
            d.mkdir()
            (d / "job.inp").write_text(input_text(qm, mult))
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, doc, err = run_json([*argv, "check", "q02"])
        warnings = [] if doc is None else doc["warnings"]
        check("a QM region with an odd electron count is named against its multiplicity",
              code == 0 and any(
                  w["code"] == "qm_parity" and w["message"] ==
                  "the QM region has 19 electrons (18 from its 3 atoms, 1 from link atoms, "
                  "charge 0): multiplicity 1 needs an even number" for w in warnings),
              f"{code} {doc} {err}")
        check("and its one clean C-C boundary cut is not warned about",
              not any(w["code"] == "qm_boundary_cut" for w in warnings), f"{warnings}")

        code, doc, err = run_json([*argv, "check", "q02t"])
        warnings = [] if doc is None else doc["warnings"]
        check("the same region with multiplicity 2 needs no parity warning",
              code == 0 and not any(w["code"] == "qm_parity" for w in warnings),
              f"{code} {doc} {err}")

        code, doc, err = run_json([*argv, "check", "q03"])
        warnings = [] if doc is None else doc["warnings"]
        check("a C-S cut is named with its reason, and the C-H cut keeps its old finding",
              code == 0 and any(
                  w["code"] == "qm_boundary_cut" and w["message"] ==
                  "the QM boundary cuts 3 C-4 S (1.82 Å): not C-C; "
                  "a link atom fits a single C-C bond best" for w in warnings)
              and any(w["code"] == "qm_boundary_h" for w in warnings),
              f"{code} {doc} {err}")
        check("26 electrons with multiplicity 1 need no parity warning",
              not any(w["code"] == "qm_parity" for w in warnings), f"{warnings}")

        code, doc, err = run_json([*argv, "check", "q0"])
        warnings = [] if doc is None else doc["warnings"]
        cuts = [w for w in warnings if w["code"] == "qm_boundary_cut"]
        check("a lone ring atom cuts both ring bonds, each with the ring reason",
              code == 0 and [w["message"] for w in cuts] == [
                  "the QM boundary cuts 0 C-1 C (1.50 Å): ring; "
                  "a link atom fits a single C-C bond best",
                  "the QM boundary cuts 0 C-2 C (1.50 Å): ring; "
                  "a link atom fits a single C-C bond best"],
              f"{code} {warnings}")
        parity = [w for w in warnings if w["code"] == "qm_parity"]
        check("and its 9 electrons cannot have multiplicity 1",
              len(parity) == 1 and parity[0]["message"] ==
              "the QM region has 9 electrons (6 from its 1 atoms, 3 from link atoms, "
              "charge 0): multiplicity 1 needs an even number",
              f"{parity}")


def test_check_and_show_report_the_external_xtb():
    print("\ncheck and show name the effective XTBEXE for a job that calls xtb")
    import tempfile
    from pathlib import Path

    saved = os.environ.get("XTBEXE")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job = root / "qxtb"
        job.mkdir()
        (job / "job.inp").write_text(
            "! XTB Opt\n* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
        (job / "job.out").write_text(
            "CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
            "  O  0.000000  0.000000  0.000000\n  H  0.960000  0.000000  0.000000\n"
            "  H -0.240000  0.930000  0.000000\n"
            "                             ****ORCA TERMINATED NORMALLY****\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        try:
            os.environ["XTBEXE"] = "/proc/wrap/xtb"
            code, out, err = run_chemchi([*argv, "show", "qxtb"])
            check("show names the XTBEXE from the process environment",
                  code == 0 and "external xtb  XTBEXE=/proc/wrap/xtb" in out,
                  f"{code} {out!r} {err!r}")
            code, doc, err = run_json([*argv, "show", "qxtb"])
            check("show --json carries external_xtb, from the process",
                  doc is not None
                  and doc.get("external_xtb") == {"value": "/proc/wrap/xtb", "source": "process"},
                  f"{code} {doc} {err}")

            os.environ.pop("XTBEXE", None)
            (root / ".chemchi.env").write_text("XTBEXE=/file/wrap/xtb\n")
            code, out, err = run_chemchi([*argv, "check", "qxtb"])
            check("check names the env-file XTBEXE with its source",
                  code == 0
                  and f"external xtb  XTBEXE=/file/wrap/xtb (from {root / '.chemchi.env'})" in out,
                  f"{code} {out!r} {err!r}")
            code, doc, err = run_json([*argv, "check", "qxtb"])
            check("check --json carries external_xtb",
                  doc is not None and doc.get("external_xtb") == {
                      "value": "/file/wrap/xtb", "source": str(root / ".chemchi.env")},
                  f"{code} {doc} {err}")

            (root / ".chemchi.env").unlink()
            code, out, err = run_chemchi([*argv, "show", "qxtb"])
            check("with nothing set the line says unset",
                  code == 0 and "external xtb  XTBEXE unset" in out,
                  f"{code} {out!r} {err!r}")

            code, doc, err = run_json([*argv, "show", "qxtb"])
            check("the line raises no attention flag",
                  code == 0 and doc is not None and doc["job"]["status"] == "finished"
                  and doc["job"]["attention"] == [],
                  f"{code} {doc} {err}")

            plain = root / "plain"
            plain.mkdir()
            (plain / "job.inp").write_text(
                "! B97-3c Opt\n* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
            code, out, err = run_chemchi([*argv, "show", "plain"])
            code2, doc2, err2 = run_json([*argv, "show", "plain"])
            check("a job that does not call xtb gets neither line nor key",
                  "external xtb" not in out and doc2 is not None
                  and "external_xtb" not in doc2,
                  f"{code} {out!r} | {code2} {doc2} {err2}")

            qm = root / "qmxtb"
            qm.mkdir()
            (qm / "job.inp").write_text(
                "! QM/XTB B97-3c Opt\n%qmmm\n  QMAtoms { 0:2 }\nend\n"
                "* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
            code, out, err = run_chemchi([*argv, "show", "qmxtb"])
            check("a QM/XTB keyword gets the line too",
                  code == 0 and "external xtb  XTBEXE unset" in out,
                  f"{code} {out!r} {err!r}")
        finally:
            if saved is None:
                os.environ.pop("XTBEXE", None)
            else:
                os.environ["XTBEXE"] = saved


def test_conv_and_files_speak_for_crest_and_xtb():
    print("\nconv names what an xtb run has; files know a CREST run's own files")
    import tempfile
    from pathlib import Path

    from chemchi.core import inventory

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        _runs_tree(root)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        code, out, err = run_chemchi([*argv, "conv", "xtb_slurm"])
        wanted = ("xtb prints no ORCA convergence criteria: chemchi energies "
                  "xtb_slurm gives the energy of every cycle")
        check("conv on an xtb run names its energies instead of ORCA's criteria",
              code == 0 and out.splitlines() == [wanted], f"{code} {out!r} {err!r}")

        d = Path(tmp) / "crest_files"
        d.mkdir()
        (d / "crest_dynamics.trj").write_bytes(b"x" * 100)
        for name in ("crest_0.mdrestart", "crest_conformers.xyz", "crest_best.xyz",
                     ".cre_1.xyz", "job.toml", "job.xcontrol"):
            (d / name).write_text("")
        inv = inventory.group_files(d)
        groups = {g.name: g.files for g in inv.groups}
        check("files groups a CREST run's trajectory, ensembles and input apart",
              groups == {"trajectory": 2, "ensemble": 3, "input": 2}
              and inv.total_files == 7, f"{groups} total={inv.total_files}")


def test_every_reader_refuses_a_schema_1_file():
    print("\n#349: every reader refuses a schema-1 file, naming the schema")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _change_jobs(root, [("complex", _CH_COMPLEX),
                                     ("hydrate", _CH_HYDRATE)])
        failed = failed or _rc_geometry(root, "ec", _RC_EC)
        bad_set = root / "schema1.json"
        bad_set.write_text(json.dumps({
            "schema": 1, "partners": [], "changes": [], "reacting_pair": 0,
            "source": {"kind": "given"}, "resolved": None}))
        folder = root / "reaction"
        folder.mkdir()
        (folder / "candidates.json").write_text(json.dumps({
            "schema": 1, "partners": [], "bounds": {}, "region": None,
            "source": {"kind": "enumerated"}, "solvent": None,
            "open_shell": None, "ceiling": None, "candidates": []}))

        calls = [
            ("explore --plan", ["explore", str(folder), "--plan", "--solvent", "none"]),
            ("explore --ts", ["explore", str(folder), "--ts"]),
            ("explore --status", ["explore", str(folder), "--status"]),
            ("changes --against", ["changes", "complex", "hydrate",
                                   "--against", str(bad_set)]),
            ("derive --from-set", ["derive", "complex", "--from-set", str(bad_set),
                                   "--stage", "aligned", "--no-focus",
                                   "--draft", str(root / "refused_draft")]),
            ("propose --resolve", ["propose", "--resolve", "ec", "--set",
                                   str(bad_set), "--out", str(root / "out.json")]),
            ("propose --pick", ["propose", "--pick", "1", "--candidates",
                                str(folder / "candidates.json"), "--out",
                                str(root / "picked.json")]),
        ]
        for name, argv in calls:
            code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", *argv])
            check(f"{name}: exits non-zero, naming schema 1",
                  failed is None and code != 0 and "schema 1" in (out + err),
                  f"{failed or ''} exit {code} {(out + err).strip()[:200]}")


def test_a_one_molecule_image_count_is_reported():
    print("\n#399: a one-molecule run's text prints the symmetry image count; "
          "the two-partner text is unchanged")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _one_partner_draft(root, "[O-]CC[O-]")
        code, out, err = _propose_enumerate_one(
            root, "--max-form", "1", "--max-break", "1", "--max-changes", "2")
        # Hand-worked from [O-]CC[O-]: the H shifts and the ring closures give
        # 14 Candidates, of which the eight mirrors of an earlier set are
        # images.
        check("the run prints candidates: 14 \u00b7 symmetry images: 8",
              failed[0] == 0 and code == 0
              and "candidates: 14 \u00b7 symmetry images: 8" in out,
              f"{failed} exit {code} {(out + err).strip()[:400]}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "O"), ("B", "C=O")])
        code, out, err = _propose_enumerate(root)
        path = root / "candidates.json"
        document = (json.loads(path.read_text()) if path.is_file() else None)
        lines = out.splitlines()
        check("the two-partner text carries no image count",
              failed is None and code == 0 and document is not None
              and lines[0] == f"candidates: {len(document['candidates'])}"
              and "symmetry images" not in out,
              f"{failed} exit {code} {lines[:2]}")


def test_charge_free_reads_an_adjacent_sulfoxide_as_no_charge():
    print("\n#358: a product's absolute charge counts an adjacent [S+]-[O-] as "
          "none, and a separated ion pair is charged")
    from chemchi.core import candidates as documents

    partners = [{"label": "A", "smiles": "CS(C)=O", "elements": ["C"], "bonds": []}]
    sulfoxide = {"products": [{"smiles": "C[S+]([O-])C", "charge": 0,
                               "unpaired": 0}]}
    separated = {"products": [{"smiles": "C[N+](C)(C)C.[O-]C", "charge": 0,
                               "unpaired": 0}]}
    check("the adjacent [S+]-[O-] counts as no charge, so the product is "
          "charge-free", documents.charge_free({"partners": partners}, sulfoxide),
          f"{documents.charge_separation('C[S+]([O-])C')}")
    check("the separated [N+] and [O-] are over the partners' charge, so the "
          "product is not",
          not documents.charge_free({"partners": partners}, separated),
          f"{documents.charge_separation('C[N+](C)(C)C.[O-]C')}")


def test_charge_free_reads_every_bonded_opposite_pair_as_neutral():
    print("\n#404: charge_free measures Charge separation: a bonded pair of "
          "opposite charges is neutral, a remote one counts")
    from chemchi.core import candidates as documents

    partners = [{"label": "A", "smiles": "C", "elements": ["C"], "bonds": []}]
    bonded = [("[C-]#[O+]", "CO"),
              ("C[N+](C)(C)[O-]", "an N-oxide"),
              ("C[S+]([O-])C", "a sulfoxide"),
              ("[CH2-][N+](C)(C)C", "a ylide")]
    remote = [("C[N+](C)(C)C.[O-]C", "a separated ion pair"),
              ("[O-]CCCC[N+](C)(C)C", "a remote zwitterion")]
    for smiles, name in bonded:
        candidate = {"products": [{"smiles": smiles, "charge": 0, "unpaired": 0}]}
        check(f"{name} is charge-free",
              documents.charge_free({"partners": partners}, candidate),
              f"{documents.charge_separation(smiles)}")
    for smiles, name in remote:
        candidate = {"products": [{"smiles": smiles, "charge": 0, "unpaired": 0}]}
        check(f"{name} is not charge-free",
              not documents.charge_free({"partners": partners}, candidate),
              f"{documents.charge_separation(smiles)}")
    # The #404 fixture's local addition: a carbanion bonded to both an
    # alkoxide and an oxonium. The C-/O+ bond is a bonded opposite pair, so
    # it neutralises; only the alkoxide charge is left.
    carbanion = ("[H]C([H])([H])[C-]([O-])[O+]1OC([H])([H])C([H])([H])O1")
    candidate = {"products": [{"smiles": carbanion, "charge": 0, "unpaired": 0}]}
    check("a local carbanion-oxonium bond leaves only the alkoxide charge",
          documents.charge_separation(carbanion) == 1
          and not documents.charge_free({"partners": partners}, candidate),
          f"{documents.charge_separation(carbanion)}")


def test_refresh_crest_checks_consent_before_it_moves_anything():
    print("\n#385: --refresh-crest without --crest-ok leaves the search where "
          "it was, and with it goes ahead")
    import os
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, 7, 3)
        before = (folder / "crest" / "A" / "job.toml").read_text()
        code, out, err = _crest_plan(root, folder, "--refresh-crest", "A")
        text = out + err
        check("a refresh without consent stops with the consent line",
              code == 2 and "--crest-ok A" in text
              and (folder / "crest" / "A" / "job.toml").read_text() == before
              and not (folder / "crest" / "A.1").exists(),
              f"{code} {text[-400:]}")
        _prepare_crest(root, "A", conformers=2)
        crest = _crest_copies_prepared(root)
        saved = os.environ.get("CREST_PREPARED")
        os.environ["CREST_PREPARED"] = str(root / "prepared")
        try:
            code, out, err = _crest_plan(root, folder, "--refresh-crest", "A",
                                         "--crest-ok", "A", crest=crest)
        finally:
            if saved is None:
                os.environ.pop("CREST_PREPARED", None)
            else:
                os.environ["CREST_PREPARED"] = saved
        check("the refresh goes ahead with consent",
              code == 0 and (folder / "crest" / "A.1").is_dir(),
              f"{code} {(out + err)[-400:]}")


def test_an_xtb_optimisation_still_reads_as_an_optimisation():
    print("\n#422: an xtb job without RELAXED SCAN keeps its optimisation "
          "reading")
    import tempfile
    from pathlib import Path


    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = root / "opt-job"
        folder.mkdir()
        (folder / "xtb.out").write_text(XTB_OPT_LOG)
        (folder / "job.xtb").write_text("xtb job.xyz --opt\n")
        args = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        code, document, err = run_json([*args, "show", "opt-job", "--json"])
        job = (document or {}).get("job") or {}
        code_e, energies, err_e = run_json([*args, "energies", "opt-job",
                                         "--json"])
        check("show keeps the optimisation run type",
              code == 0 and "Opt" in (job.get("run_types") or [])
              and "Scan" not in (job.get("run_types") or []),
              f"{code} {job.get('run_types')} {err[-200:]}")
        check("energies keeps the optimisation mode",
              code_e == 0 and (energies or {}).get("mode") == "opt",
              f"{code_e} {(energies or {}).get('mode')} {err_e[-200:]}")


def test_irc_input_quotes_the_hessian():
    print("\n#358: the IRC input names the full OptTS Hessian in quotes")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["scans"][0])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["scans"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        text = (folder / "scans" / name / "irc" / "job.inp").read_text()
        check("the IRC input holds the quoted Hess_Filename",
              code == 0 and '  Hess_Filename "../full/job.hess"' in text,
              f"{code} {text}")


def test_table_reads_the_minimised_ends():
    print("\n#358: a saddle's reaction and the table read the minimised ends, "
          "not the raw IRC ends")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["scans"][0])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["scans"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        irc = prepared / "scans" / name / "irc"
        for side in "FB":
            (irc / f"min{side}.xtbopt.xyz").write_text(
                exroute.scan_xyz(bench_pair_atoms(2.10),
                                 "energy: -20.0 gnorm: 0.001"))
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        record = json.loads((folder / "scans" / name / "saddle.json").read_text())
        table = (folder / "explore.md").read_text()
        check("saddle.json, read from the minimised ends, shows no change",
              code == 0
              and record["reaction"] == {"formed": [], "broken": []},
              f"{code} {record['reaction']}")
        check("the table agrees with the minimised ends",
              "No reaction was found." in table,
              next((line for line in table.splitlines()
                    if line.startswith("### ")), ""))


def test_a_first_step_reads_from_the_partners():
    print("\n#358: a first step with the partners at the B end takes its "
          "barrier and RC energy from that side")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        record = _route_saddle(folder, "p1-0-5", bench_pair_atoms(1.40),
                               bench_pair_atoms(2.10), energy=-75.0)
        path = folder / "scans" / "p1-0-5" / "saddle.json"
        data = json.loads(path.read_text())
        data["pc_energy_eh"] = -74.99
        path.write_text(json.dumps(data))
        record = json.loads(path.read_text())
        marks = exstatus.route_marks(folder, document, record)
        expected = (-75.0 - -74.99) * 2625.4996
        check("the partners at the B end make it a first step",
              marks["first_step"] is True, f"{marks}")
        check("the barrier and RC read the partners' side",
              abs(marks["barrier_kj"] - expected) < 1e-6
              and marks["rc_energy_eh"] == -74.99,
              f"{marks['barrier_kj']} vs {expected}, rc {marks['rc_energy_eh']}")


def test_status_cost_on_a_large_document():
    print("\n#358: --status reads each answer.json and saddle.json once for "
          "800 Candidates and 80 saddles")
    import tempfile
    from pathlib import Path
    from unittest import mock

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _explore_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            None)
        document = json.loads((folder / "candidates.json").read_text())
        base = document["candidates"][0]
        document["candidates"] = [
            {**json.loads(json.dumps(base)), "rank": number + 1,
             "changes": [{"kind": "formed",
                          "atoms": [["A", 0], ["B", number % 5]]}],
             "screen": {"stable": True, "product_energy_kj": -40.0,
                        "above_ceiling": False, "open_shell": False}}
            for number in range(800)]
        scans = [{"kind": "one-bond", "pose": 1,
                  "bonds": [[number, number + 1]],
                  "answer": number + 1, "atoms": [number, number + 1],
                  "changes": [],
                  "set": document["candidates"][number]["changes"]}
                 for number in range(800)]
        plan = {"schema": exshared.PLAN_SCHEMA, "solvent": None,
                "ceiling": 250.0, "starts": 2,
                "poses": [{"point": 1}], "scans": scans,
                "charged_skipped": []}
        exrecords.write_plan(folder, plan)
        for scan in scans[:80]:
            name = exshared.scan_folder_name(scan)
            folder_ = folder / "scans" / name
            (folder_ / "scan").mkdir(parents=True, exist_ok=True)
            (folder_ / "scan" / "job.out").write_text(
                "normal termination of xtb\n")
            (folder_ / "ts-active").mkdir()
            _route_saddle(folder, name, bench_pair_atoms(2.10),
                          bench_pair_atoms(1.40))
        for scan in scans:
            name = exshared.scan_folder_name(scan)
            path = folder / "scans" / name
            path.mkdir(parents=True, exist_ok=True)
            (path / "answer.json").write_text(json.dumps(
                {"answer": scan["answer"], "atoms": [], "changes": [],
                 "set": scan["set"]}))
        (folder / "candidates.json").write_text(json.dumps(document))
        reads = {}
        real = Path.read_text

        def counted(path, *args, **kwargs):
            if path.name in ("answer.json", "saddle.json"):
                reads[str(path)] = reads.get(str(path), 0) + 1
            return real(path, *args, **kwargs)

        with mock.patch.object(Path, "read_text", counted):
            exstatus.read_status(folder, document, None)
        check("each answer.json and saddle.json is opened at most once",
              reads and max(reads.values()) == 1,
              f"{max(reads.values()) if reads else 0} reads, "
              f"{len(reads)} files")


def test_a_lone_h_end_reads_h_atom_lost():
    print("\n#358: a saddle whose IRC end holds a lone H reads H atom lost and "
          "is left out of the reactions")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        broken = list(bench_pair_atoms(1.40))
        broken[1] = ("H", 20.0, 0.0, 0.0)
        _route_saddle(folder, "p1-0-5", bench_pair_atoms(2.10), broken)
        groups = exstatus.route_groups(folder, document, exrecords.read_saddles(folder, exkept.kept_for(folder)))
        text = exstatus.render_route_table(document, _route_plan(),
                                          exrecords.read_saddles(folder, exkept.kept_for(folder)), tree=folder)
        check("the saddle reads H atom lost",
              len(groups["h_lost"]) == 1 and not groups["reactions"],
              f"{groups}")
        check("it has its own section and is left out of the reactions",
              "## H atom lost" in text and "## Reactions" in text,
              text[:800])


def test_no_irc_reads_unverified():
    print("\n#358: --no-irc runs both OptTS stages, skips the IRC, writes its "
          "own section and marks the saddle unverified")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["scans"][0])
        modes = {name: "interior"}
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = explore_route(root, folder, "--ts", "--no-irc",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        record = json.loads((folder / "scans" / name / "saddle.json").read_text())
        text = (folder / "explore.md").read_text()
        code_status, status, err_status = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "explore", str(folder), "--status"])
        check("both OptTS stages ran and no IRC did",
              code == 0
              and (folder / "scans" / name / "ts-active" / "job.out").is_file()
              and (folder / "scans" / name / "full" / "job.out").is_file()
              and not (folder / "scans" / name / "irc").exists(),
              f"{code} {(out + err)[:400]}")
        check("the saddle is unverified and in its own section",
              record["verified"] is False and record["no_irc"] is True
              and "## Unverified saddles (--no-irc)" in text,
              f"{record} {text[:500]}")
        check("--status --json marks it unverified and uses schema 7",
              code_status == 0 and status.get("schema") == 7
              and status["candidates"][0]["stage"] == "unverified",
              f"{code_status} {status} {err_status[-200:]}")


def test_no_peak_is_never_barrierless():
    print("\n#358: a Candidate with no guess reads no peak; barrierless comes "
          "only from a reacted pool pose")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        modes = {exshared.scan_folder_name(scan): "last" for scan in plan["scans"]}
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = explore_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        code_status, status, err_status = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "explore", str(folder), "--status"])
        text = (folder / "explore.md").read_text()
        check("the Candidate reads no peak, never barrierless",
              code == 0 and code_status == 0
              and status["candidates"][0]["stage"] == "no peak"
              and "barrierless" not in text,
              f"{code} {status} {err_status[-200:]}")
        # A pose whose bond graph is the product is the route's barrierless.
        reacted = folder / "dock" / "a1-b1"
        (reacted / "job.out").write_text("normal termination of xtb\n")
        atoms = list(bench_pair_atoms(1.30))
        (reacted / "final_structures.xyz").write_text(
            f"{len(atoms)}\n-41.0000000000\n"
            + "".join(f"{element} {x:.8f} {y:.8f} {z:.8f}\n"
                      for element, x, y, z in atoms))
        code2, status2, err2 = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "explore", str(folder), "--status"])
        check("a reacted pose answers the Candidate as barrierless",
              code2 == 0 and status2["candidates"][0]["stage"]
              == "barrierless, product reached",
              f"{code2} {status2} {err2[-300:]}")


def test_the_report_states_the_known_limits():
    print("\n#358: explore.md states each of the known limits")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        text = exstatus.render_route_table(document, _route_plan(), [], tree=folder)
        for phrase in ("three bonds", "+150 is an xtb height",
                       "not found in this search", "Charged pairs have never",
                       "conformer search takes hours",
                       "reused ensemble is only what that search found",
                       "10-conformer default is chosen for cost"):
            check(f"the report states {phrase!r}", phrase in text, text[:800])


def test_status_marks_a_symmetry_image():
    print("\n#399: --status marks a one-molecule Candidate that is a symmetry "
          "image of an earlier one")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = root / "reaction"
        folder.mkdir()
        document = _one_molecule_image_document()
        (folder / "candidates.json").write_text(json.dumps(document, indent=1))
        code, out, err = explore_route(root, folder, "--status", "--all")
        rows = {line.split()[0]: line for line in out.splitlines()
                if line.startswith(("c1", "c2", "c3"))}
        check("the later image's text row ends with its mark",
              code == 0 and rows.get("c2", "").endswith(
                  "\u00b7 symmetry image of c1"),
              f"{code} {out!r} {(err or '')[-200:]}")
        check("the earlier Candidate carries no mark",
              "symmetry image" not in rows.get("c1", "c1"), f"{rows}")
        check("a Candidate whose classes match no earlier one carries no mark",
              "symmetry image" not in rows.get("c3", "c3"), f"{rows}")
        code, status, err = run_json(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "explore", str(folder),
                                   "--status"])
        row = (status or {}).get("candidates", [{}, {}, {}])[1]
        check("the status row key set is unchanged, and STATUS_SCHEMA is 7",
              code == 0 and status.get("schema") == 7
              and list(row) == ["rank", "stage", "scans", "guesses", "saddles",
                                "ts", "imaginary_modes"],
              f"{code} {status and status.get('schema')} {row}")


def test_status_filters_the_rows_read_status_built():
    print("\n#409: the filter reads the stages the settled decision names and "
          "selects from read_status's rows, once")
    import json
    import tempfile
    from pathlib import Path
    from unittest import mock


    quiet = ("no plan", "not planned", "no peak")
    findings = ("job failed", "stopped", "running", "scans waiting",
                "proton-transfer scan waiting", "nested scan waiting",
                "gate failed", "barrierless, product reached", "hit",
                "another reaction", "unverified", "H atom lost", "no change")
    rows = [{"rank": number + 1, "stage": stage, "scans": 0, "guesses": 0,
             "saddles": 0, "ts": None, "imaginary_modes": None}
            for number, stage in enumerate(quiet + findings)]
    rows.append({"rank": 99, "stage": "no peak", "scans": 1, "guesses": 0,
                 "saddles": 1, "ts": "scans/x/full", "imaginary_modes": None})
    counts = {"candidates": rows, "plan": {"scans": 1, "poses": 1, "starts": 2},
              "saddles": [], "reactions": 0}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = root / "reaction"
        folder.mkdir()
        (folder / "candidates.json").write_text(
            json.dumps(_one_molecule_image_document(), indent=1))
        with mock.patch.object(exstatus, "read_status", return_value=counts) as read:
            code, out, err = explore_route(root, folder, "--status")
        printed = {int(line.split()[0][1:]) for line in out.splitlines()
                   if line.startswith("c") and line.split()[0][1:].isdigit()}
        check("every stage but the three quiet ones is a finding",
              code == 0 and printed == set(range(len(quiet) + 1, 17)) | {99},
              f"{code} {sorted(printed)} {(err or '')[-200:]}")
        check("a quiet stage with a saddle is printed anyway", 99 in printed,
              f"{sorted(printed)}")
        check("the closing count is the quiet rows alone",
              "3 more Candidates with nothing to report (--all)" in out, out)
        check("it selects from read_status's one build, with no second read",
              read.call_count == 1, f"{read.call_count}")


def test_status_fails_on_an_unreadable_record():
    print("\n#314: --status fails, naming the file, when a record it reads "
          "does not parse, with or without a plan")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _plan, _standins, _xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])

        def malformed(name, path, label):
            saved = path.read_text() if path.is_file() else None
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{not json\n")
            try:
                code, _status, err = run_json([
                    "--root", str(root), "--liveness", "mtime", "--no-cache",
                    "explore", str(folder), "--status"])
            finally:
                if saved is None:
                    path.unlink()
                else:
                    path.write_text(saved)
            check(f"a malformed {name} fails and is named {label}",
                  code != 0 and name in err,
                  f"{code} {name!r} {err[-300:]!r}")

        cases = _status_record_cases(folder)
        for name, path in cases:
            malformed(name, path, "with a plan")
        # A folder whose plan.json is gone still reads its scan records
        # strictly; the plan's absence must not hide a broken answer.json
        # (#314, review).
        plan = folder / "plan.json"
        saved_plan = plan.read_text()
        plan.unlink()
        try:
            for name, path in cases:
                if name != "plan.json":
                    malformed(name, path, "with no plan")
        finally:
            plan.write_text(saved_plan)


def test_status_reads_a_missing_record_as_absent():
    print("\n#314: a missing record is a normal absence, not a --status "
          "failure")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _plan, _standins, _xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        document = json.loads((folder / "candidates.json").read_text())
        for _name, path in _status_record_cases(folder):
            if path.is_file():
                path.unlink()
        code, status, err = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "explore", str(folder), "--status"])
        rows = (status or {}).get("candidates") or []
        check("--status exits 0 with the no-plan counts",
              code == 0 and status.get("candidate_count")
              == len(document["candidates"])
              and [row["stage"] for row in rows]
              == ["no plan"] * len(document["candidates"]),
              f"{code} {status and status.get('candidate_count')} "
              f"{[row['stage'] for row in rows]} {err[-300:]}")


def test_status_reads_a_record_that_is_not_utf8():
    print("\n#314: a record whose bytes are not UTF-8 fails --status by name "
          "and is skipped by a render")
    import tempfile
    from pathlib import Path


    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        records = [("plan.json", tree / "plan.json",
                    lambda: exrecords.read_plan(tree, strict=True),
                    lambda: exrecords.read_plan(tree)),
                   ("reference.json", tree / "reference.json",
                    lambda: exrecords.read_reference(tree, strict=True),
                    lambda: exrecords.read_reference(tree)),
                   ("nested.json", tree / "nested.json",
                    lambda: exrecords.read_nested(tree, exkept.kept_for(tree), strict=True),
                    lambda: exrecords.read_nested(tree, exkept.kept_for(tree)))]
        scan = tree / "scans" / "p1-0-5"
        scan.mkdir(parents=True)
        records += [
            ("saddle.json", scan / "saddle.json",
             lambda: exrecords.read_saddles(tree, exkept.kept_for(tree), strict=True),
             lambda: exrecords.read_saddles(tree, exkept.kept_for(tree))),
            ("answer.json", scan / "answer.json",
             lambda: exrecords.read_answers(tree, exkept.kept_for(tree), strict=True),
             lambda: exrecords.read_answers(tree, exkept.kept_for(tree))),
            ("pass.json", scan / "pass.json",
             lambda: exrecords.read_passes(tree, exkept.kept_for(tree), strict=True),
             lambda: exrecords.read_passes(tree, exkept.kept_for(tree)))]
        for name, path, strict, tolerant in records:
            path.write_bytes(b"\xff\xfe not UTF-8")
            try:
                tolerant()
            except Exception as exc:
                check(f"a render skips a non-UTF-8 {name}", False,
                      f"{type(exc).__name__}: {exc}")
            else:
                check(f"a render skips a non-UTF-8 {name}", True)
            try:
                strict()
            except exshared.StatusRecordError as exc:
                check(f"--status names a non-UTF-8 {name}", name in str(exc),
                      str(exc))
            except Exception as exc:
                check(f"--status names a non-UTF-8 {name}", False,
                      f"{type(exc).__name__}: {exc}")
            else:
                check(f"--status names a non-UTF-8 {name}", False, "no error")


def test_a_crest_output_that_cannot_be_read_is_named():
    print("\n#314: a CREST output that exists but cannot be read is a named "
          "record error, and a render keeps drawing")
    import tempfile
    from pathlib import Path


    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        job = tree / "crest" / "A"
        job.mkdir(parents=True)
        (job / "job.out").mkdir()
        identity = {"elements": ["C"] * 2, "levels": [{"method": "gfn2"}]}
        try:
            record = exstatus.crest_record("A", identity, None, tree,
                                          "reused", None)
        except Exception as exc:
            check("a render skips an unreadable CREST output", False,
                  f"{type(exc).__name__}: {exc}")
        else:
            check("a render skips an unreadable CREST output",
                  record["conformers"] is None and record["lowest_eh"] is None,
                  f"{record}")
        try:
            exstatus.crest_record("A", identity, None, tree, "reused", None,
                                 strict=True)
        except exshared.StatusRecordError as exc:
            check("--status names an unreadable CREST output",
                  "crest/A/job.out" in str(exc), str(exc))
        except Exception as exc:
            check("--status names an unreadable CREST output", False,
                  f"{type(exc).__name__}: {exc}")
        else:
            check("--status names an unreadable CREST output", False,
                  "no error")
        (job / "job.out").rmdir()
        record = exstatus.crest_record("A", identity, None, tree, "reused",
                                      None, strict=True)
        check("a missing CREST output is still a normal absence",
              record["conformers"] is None and record["lowest_eh"] is None,
              f"{record}")


def test_pool_labels_name_the_partner():
    print("\n#377: the pool labels a guest and a host pose, and --point reads "
          "both")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        dock = root / "dock"
        xtb_dock_job(dock, 1, [(-41.0, _xtb_pool_atoms(1.0))], side="g")
        xtb_dock_job(dock, 2, [(-40.0, _xtb_pool_atoms(3.0))], side="h")
        poses = expools.dock_pool(dock)
        labels = [pose.label for pose in poses]
        check("the pool names the guest and host conformers",
              labels == ["guest 1 · structure 1", "host 2 · structure 1"],
              f"{labels}")
        host = next(pose for pose in poses if pose.side == "host")
        code, doc, err = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "geom", str(dock), "--point", str(host.index), "--json"])
        check("geom --point reads the host pose's own geometry",
              code == 0 and doc is not None
              and [tuple(atom) for atom in doc["atoms"]] == [
                  tuple(atom) for atom in host.atoms],
              f"{code} {doc and doc.get('atoms')} {host.atoms} {err}")


def test_the_plan_names_its_pair_poses():
    from pathlib import Path
    print("\n#377: --plan --json names an exploration's poses by their pair")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        planned, _entries = _plan_folder(
            root / "planned",
            [{"rank": 1, "entry": _explore_entry(False),
              "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        pair_dock_job(planned / "dock", 2, 1,
                      [(-45.0, bench_pair_at(3.3))])
        standins = bench_arm_standins(root / "planned")
        with _route_env(root / "planned", planned, root / "planned" / "prepared"):
            code, plan_doc, err = run_json([
                "--root", str(root / "planned"), "--liveness", "mtime",
                "--no-cache", "explore", str(planned), "--plan", "--json",
                "--orca", str(standins["orca"]), "--xtb",
                str(route_xtb(root / "planned")), "--crest",
                str(standins["crest"]), "--cores", "1"])
        labels = (plan_doc or {}).get("pose_labels") or []
        check("--plan --json names each pose by its A and B conformers",
              code == 0 and "A1 · B1, structure 1" in labels
              and "A2 · B1, structure 1" in labels,
              f"{code} {labels} {err[-200:]}")


def test_point_reads_the_pinned_numbers():
    print("\n#379: geom --point reads the numbers dock_pool pinned")
    import math
    import tempfile
    from pathlib import Path

    gap = lambda atoms: round(math.dist(atoms[0][1:4], atoms[5][1:4]), 2)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _ = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        expools.dock_pool(folder / "dock")
        pair_dock_job(folder / "dock", 1, 2,
                      [(-45.0, bench_pair_at(3.3))])
        pool = {pose.index: gap(pose.atoms)
                for pose in expools.dock_pool(folder / "dock")}
        code, doc, err = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "geom", str(folder / "dock"), "--point", "1", "--json"])
        check("geom dock --point 1 is the pool's pose 1",
              code == 0 and doc is not None and gap(doc["atoms"]) == pool[1],
              f"pool pose 1 C-C {pool[1]}, geom --point 1 "
              f"{None if doc is None else gap(doc['atoms'])} {err}")


def test_status_reads_each_file_once():
    from pathlib import Path
    print("\n#380: --status reads each set.json once and the docking pool "
          "once")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _status_cost_folder(root, 5, 10)
        real_read = explore_records.read_set
        real_pool = expools.dock_pool
        reads = {}
        pool_calls = []

        def counted_read(path):
            reads[str(path)] = reads.get(str(path), 0) + 1
            return real_read(path)

        def counted_pool(directory, *args, **kwargs):
            pool_calls.append(str(directory))
            return real_pool(directory, *args, **kwargs)

        explore_records.read_set = counted_read
        expools.dock_pool = counted_pool
        try:
            exstatus.read_status(folder, document)
        finally:
            explore_records.read_set = real_read
            expools.dock_pool = real_pool
        # Only the set files are named; a private sees the reads, since a
        # public command would only show that --status finished (#380).
        check("every set.json is read once",
              reads and all(count == 1 for count in reads.values())
              and len(reads) == len(document["candidates"]),
              f"{reads}")
        check("the docking pool is read once", len(pool_calls) == 1,
              f"{pool_calls}")


def test_status_time_with_real_sets():
    from pathlib import Path
    print("\n#380: --status on 27 Candidates and 300 scans with real sets "
          "stays under 5 s")
    import time

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _status_cost_folder(root, 27, 300)
        started = time.time()
        exstatus.read_status(folder, document)
        took = time.time() - started
        check("the status cost stays near a second", took < 5,
              f"{took:.1f} s")


def test_a_read_only_pool_is_readable():
    from pathlib import Path
    print("\n#380: geom --point and energies read a read-only docking")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        xtb_dock_job(root / "dock", 1, [(-41.0, bench_pair_at(2.0))])
        (root / "dock").chmod(0o555)
        try:
            point = run_chemchi(["--root", str(root), "--no-cache", "geom",
                              str(root / "dock"), "--point", "1"])
            energies = run_chemchi(["--root", str(root), "--no-cache",
                                 "energies", str(root / "dock")])
        finally:
            (root / "dock").chmod(0o755)
        check("geom --point on a read-only pool", point[0] == 0,
              f"{point[0]} {(point[1] + point[2])[-300:]}")
        check("energies on a read-only pool", energies[0] == 0,
              f"{energies[0]} {(energies[1] + energies[2])[-300:]}")


def test_read_commands_write_nothing():
    from pathlib import Path
    print("\n#380: geom --point and energies leave no pool.json")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        xtb_dock_job(root / "dock", 1, [(-41.0, bench_pair_at(2.0))])
        codes = [run_chemchi(["--root", str(root), "--no-cache", "geom",
                              str(root / "dock"), "--point", "1"])[0],
                 run_chemchi(["--root", str(root), "--no-cache", "energies",
                              str(root / "dock")])[0]]
        check("both reads succeed", codes == [0, 0], f"{codes}")
        check("the reads wrote no pool.json",
              not (root / "dock" / "pool.json").exists(),
              f"{sorted(path.name for path in (root / 'dock').iterdir())}")


def test_a_stale_rank_set_is_not_barrierless():
    from pathlib import Path
    print("\n#381: a stale rank-numbered set does not make its Candidate "
          "barrierless")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _plan, _standins, _xtb = _one_candidate(root)
        document = json.loads((folder / "candidates.json").read_text())
        base = document["candidates"][0]
        new = {**json.loads(json.dumps(base)), "rank": 2,
               "changes": [{"kind": "formed", "atoms": [["A", 9], ["B", 9]]}]}
        new["screen"] = {**(new.get("screen") or {}), "above_ceiling": True}
        document["candidates"].append(new)
        (folder / "c2").mkdir(exist_ok=True)
        (folder / "c2" / "set.json").write_text(
            (folder / "c1" / "set.json").read_text())
        (folder / "candidates.json").write_text(json.dumps(document))
        reacted = folder / "dock" / "a1-b1"
        (reacted / "job.out").write_text("normal termination of xtb\n")
        atoms = list(bench_pair_atoms(1.30))
        (reacted / "final_structures.xyz").write_text(
            f"{len(atoms)}\n-41.0000000000\n"
            + "".join(f"{element} {x:.8f} {y:.8f} {z:.8f}\n"
                      for element, x, y, z in atoms))
        rows = {row["rank"]: row for row in
                exstatus.read_status(folder, document)["candidates"]}
        check("c1 reads barrierless from its own set (control)",
              rows[1]["stage"] == "barrierless, product reached",
              rows[1]["stage"])
        check("a stale set does not make c2 barrierless",
              rows[2]["stage"] != "barrierless, product reached",
              f"c2 stage {rows[2]['stage']}")


def test_show_raises_opt_not_converged_after_a_neb_banner():
    print("\n#321: the iteration-limit box after a NEB convergence banner "
          "still raises opt_not_converged")
    with _Tree() as t:
        neb = t.root / "neb"
        neb.mkdir()
        (neb / "job.inp").write_text("! XTB NEB-TS Freq\n* xyz 0 1\nC 0 0 0\nH 1 0 0\n*\n")
        (neb / "job.out").write_text(
            "        ***        THE NEB OPTIMIZATION HAS CONVERGED     ***\n"
            + _ITERATION_LIMIT_BOX
            + "[file orca_main/run.cpp, line 1557]: ORCA finished with error "
              "return - aborting the run\n")
        code, doc, err = t.json("show", "neb")
        flags = {flag["code"] for flag in
                 (((doc or {}).get("job") or {}).get("attention") or [])}
        check("show raises opt_not_converged", "opt_not_converged" in flags,
              f"{code} {flags} {err}")


def test_show_names_a_lost_image_without_a_crash_marker():
    print("\n#321: an output that ends at the lost GBW line is failed, and "
          "names the image and its xtb error")
    import os
    import time
    with _Tree() as t:
        neb = t.root / "lost"
        neb.mkdir()
        (neb / "job.inp").write_text("! XTB NEB-TS Freq\n* xyz 0 1\nC 0 0 0\nH 1 0 0\n*\n")
        (neb / "job.out").write_text("LBFGS 0 4 40.6\n"
                                     "ERROR: GBW-File job_im4.gbw not found\n")
        (neb / "job_im4.xtberr").write_text(
            "Self consistent charge iterator did not converge\n")
        old = time.time() - 86400
        for path in neb.iterdir():
            os.utime(path, (old, old))
        code, doc, err = t.json("show", "lost")
        flags = {flag["code"]: flag["message"] for flag in
                 (((doc or {}).get("job") or {}).get("attention") or [])}
        status = ((doc or {}).get("job") or {}).get("status")
        text = " ".join(flags.values())
        check("the job is failed, never stopped", status == "failed",
              f"{code} {status} {flags} {err}")
        check("the message names image 4 and its reason",
              "image 4" in text and "Self consistent charge iterator" in text,
              f"{status} {flags}")


def test_a_one_molecule_shortlist_is_three_lowest_energies_when_no_bond_forms():
    print("\n#331: a one-molecule set that forms no bond shortlists the 3 lowest "
          "energies, and the default is 3")
    from chemchi.core import pool

    document = _molecule_pool_document((1, 2, "broken"))
    shape = [(1, 20.0, -10.000), (2, 40.0, -10.001), (3, 60.0, -10.002),
             (4, 80.0, -10.003), (5, 100.0, -10.004)]
    poses = [pool.Pose(index, tuple(_molecule_pool_atoms(angle)), energy,
                       guest=index, structure=1)
             for index, angle, energy in shape]
    chosen = pool.shortlist(document, poses)
    check("one molecule's default starts is 3",
          pool.starts(document) == 3 and pool.starts(document, 5) == 5,
          f"{pool.starts(document)} {pool.starts(document, 5)}")
    check("the shortlist is the 3 lowest energies, in order",
          [pose.index for pose in chosen] == [5, 4, 3],
          [pose.index for pose in chosen])
    two = {"partners": [{}, {}], "changes": []}
    check("two partners keep the default 2",
          pool.starts(two) == 2 and pool.starts(two, 4) == 4,
          f"{pool.starts(two)} {pool.starts(two, 4)}")


def test_a_one_molecule_duplicate_compares_every_internal_distance():
    print("\n#331: one molecule's duplicate rule compares every internal heavy-atom "
          "distance per element pair, so a different shape stays a separate member")
    from chemchi.core import pool

    document = _molecule_pool_document((1, 2, "broken"))
    first = pool.Pose(1, tuple(_molecule_pool_atoms(20.0)), -10.0,
                      guest=1, structure=1)
    other_shape = pool.Pose(2, tuple(_molecule_pool_atoms(80.0)), -10.0,
                            guest=2, structure=1)
    same_shape = pool.Pose(3, tuple(_molecule_pool_atoms(20.0)), -10.0,
                           guest=3, structure=1)
    one = pool.resolve(document, first.atoms)
    check("two members within the energy threshold but shaped differently are "
          "kept apart",
          one is not None
          and not pool.duplicates(one, pool.resolve(document, other_shape.atoms),
                                  first.energy_eh, other_shape.energy_eh),
          f"{one} {pool.resolve(document, other_shape.atoms)}")
    check("two members of the same shape and energy within the threshold are one",
          pool.duplicates(one, pool.resolve(document, same_shape.atoms),
                          first.energy_eh, same_shape.energy_eh),
          "merged")
    check("the shortlist keeps both differently shaped members",
          [pose.index for pose in pool.shortlist(document, [first, other_shape], 2)]
          == [1, 2],
          [pose.index for pose in pool.shortlist(document, [first, other_shape], 2)])
    check("and merges the same-shaped one",
          [pose.index for pose in pool.shortlist(
              document, [first, same_shape], 2)] == [1],
          [pose.index for pose in pool.shortlist(document, [first, same_shape], 2)])


def test_an_xtb_optimisation_has_geometries():
    print("\nan xtb optimisation's cycles are the frames of its xtbopt.log")
    import tempfile
    from pathlib import Path


    def same(got, want):
        """`got`'s [element, x, y, z] rows against `want`'s atoms, within 1e-6."""
        return (len(got) == len(want)
                and all(row[0] == atom[0]
                        and all(abs(a - b) <= 1e-6 for a, b in zip(row[1:], atom[1:]))
                        for row, atom in zip(got, want)))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        ring = root / "ring"
        ring.mkdir()
        (ring / "xtb.out").write_text(XTB_OPT_LOG)
        (ring / "xtbopt.log").write_text(XTBOPT_RINGS)
        fast = root / "fast"
        fast.mkdir()
        (fast / "run.log").write_text(XTB_FAIL_LOG)
        (fast / "fast.xtbopt.log").write_text(
            xtbopt_frame(RING_CHAIR, -5.07) + xtbopt_frame(RING_CHAIR, -5.08))
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, doc, err = run_json([*argv, "geom", "ring", "--cycle", "3"])
        code1, doc1, err1 = run_json([*argv, "geom", "ring", "--cycle", "1"])
        check("frame k is cycle k+1: cycle 3 is the boat, cycle 1 the chair (within 1e-6)",
              code == 0 and doc is not None and same(doc["atoms"], RING_BOAT)
              and code1 == 0 and doc1 is not None and same(doc1["atoms"], RING_CHAIR),
              f"{code} {doc} {err!r} {code1} {doc1} {err1!r}")

        code, out, err = run_chemchi([*argv, "connectivity", "ring"])
        check("the first frame is what the run started from, and no bond changed",
              code == 0 and out.splitlines()[:1]
              == ["first printed geometry -> cycle 3: no bond formed or broken (6 bonds)"],
              f"{code} {out!r} {err!r}")

        code, doc, err = run_json([*argv, "geom", "fast", "--cycle", "2"])
        check("a namespaced run reads its own fast.xtbopt.log",
              code == 0 and doc is not None and same(doc["atoms"], RING_CHAIR),
              f"{code} {doc} {err!r}")


def test_check_reads_an_xtb_or_crest_job():
    print("\ncheck: an xtb or CREST job file is read before the program runs")
    import tempfile
    from pathlib import Path


    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        def job(name, program, command):
            d = root / name
            d.mkdir()
            (d / "job.xyz").write_text(WATER_XYZ)
            (d / f"job.{program}").write_text(command)
            return d

        job("water", "xtb", "xtb job.xyz --opt --chrg 0 --uhf 0\n")
        code, out_text, err = run_chemchi([*argv, "check", "water"])
        check("a clean xtb job exits 0 and counts its electrons",
              code == 0 and out_text.splitlines()[-1]
              == "0 error(s), 0 warning(s) · 3 atoms, 10 electrons, charge 0, multiplicity 1",
              f"{code} {(out_text + err)!r}")

        job("charged", "xtb", "xtb job.xyz --opt --chrg 1 --uhf 0\n")
        code, out_text, err = run_chemchi([*argv, "check", "charged"])
        check("a charge the multiplicity cannot have is an error",
              code == 1 and "error: 9 electrons cannot have multiplicity 1: "
                            "it needs an even number" in out_text,
              f"{code} {(out_text + err)!r}")

        job("missing_xtb", "xtb", "xtb job.xyz --opt --chrg 0 --uhf 0 --input c.xcontrol\n")
        job("missing_crest", "crest", "crest job.xyz --gfnff -cinp c.xcontrol\n")
        code_x, out_x, err_x = run_chemchi([*argv, "check", "missing_xtb"])
        code_c, out_c, err_c = run_chemchi([*argv, "check", "missing_crest"])
        check("a constraint file the command names and that is not there is an error for both",
              code_x == 1 and "error: c.xcontrol: the file the command names does not exist"
              in out_x and code_c == 1
              and "error: c.xcontrol: the file the command names does not exist" in out_c,
              f"{code_x} {(out_x + err_x)!r} {code_c} {(out_c + err_c)!r}")

        (root / "water" / "job.out").write_text("no banner here\n")
        code, out_text, err = run_chemchi([*argv, "check", "water"])
        check("an output --rerun would keep is a warning, not an error",
              code == 0 and "warning: job.out exists: run --rerun keeps it as job.out.N"
              in out_text,
              f"{code} {(out_text + err)!r}")


def test_check_reads_a_crest_toml():  # noqa: PLR0915
    print("\ncheck: a CREST TOML job is read before CREST runs")
    import tempfile
    from pathlib import Path


    toml = (
        "# chemchi crest job: test\n"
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

    with tempfile.TemporaryDirectory(prefix="chemchi_cli_toml_check_") as tmp:
        root = Path(tmp)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        def run(name, text, extra=None):
            d = root / name
            d.mkdir()
            (d / "job.xyz").write_text(WATER_XYZ)
            (d / "job.toml").write_text(text)
            for file_name, file_text in (extra or {}).items():
                (d / file_name).write_text(file_text)
            return run_json([*argv, "check", name])

        def level(text):
            return toml.replace('method = "gfnff"', text)

        code, doc, err = run("clean", toml)
        check("a clean CREST TOML exits 0 and counts its atoms and electrons",
              code == 0 and doc is not None and doc["errors"] == []
              and doc["atoms"] == 3 and doc["electrons"] == 10
              and doc["charge"] == 0 and doc["mult"] == 1,
              f"{code} {doc} {err}")

        code, doc, err = run("qcg", toml.replace('runtype = "ancopt"', 'runtype = "qcg"'))
        check("a runtype CREST refuses is an error",
              code == 1 and doc is not None
              and any(f["code"] == "crest_runtype" for f in doc["errors"]),
              f"{code} {doc} {err}")

        code, doc, err = run(
            "orca_ok",
            level('method = "orca"\norca_cmd = "/x/orca"\norca_template = "job.orcatemplate"'),
            {"job.orcatemplate": "! r2scan-3c\n"})
        check("a well-formed ORCA level exits 0",
              code == 0 and doc is not None and doc["errors"] == [],
              f"{code} {doc} {err}")

        code, doc, err = run(
            "orca_bare",
            level('orca_cmd = "/x/orca"\norca_template = "job.orcatemplate"'),
            {"job.orcatemplate": "! r2scan-3c\n"})
        _, show_out, _ = run_chemchi([*argv, "show", "orca_bare"])
        check("a level with no method but ORCA keys is named ORCA",
              code == 0 and doc is not None and doc["errors"] == []
              and "CREST · Opt  ORCA" in show_out,
              f"{code} {doc} {err} {show_out!r}")

        code, doc, err = run(
            "orca_nocmd",
            level('method = "orca"\norca_template = "job.orcatemplate"'),
            {"job.orcatemplate": "! r2scan-3c\n"})
        check("an ORCA level with no orca_cmd is an error",
              code == 1 and doc is not None
              and any(f["code"] == "crest_orca_cmd" for f in doc["errors"])
              and not any(f["code"] == "crest_orca_cmd" for f in doc["warnings"]),
              f"{code} {doc} {err}")

        code, doc, err = run("orca_none",
                             level('method = "orca"\norca_cmd = "/x/orca"'))
        check("an ORCA level with neither template nor input is an error",
              code == 1 and doc is not None
              and any(f["code"] == "crest_orca_level" for f in doc["errors"]),
              f"{code} {doc} {err}")

        code, doc, err = run(
            "orca_both",
            level('method = "orca"\norca_cmd = "/x/orca"\norca_input = "! r2scan-3c"\n'
                  'orca_template = "job.orcatemplate"'),
            {"job.orcatemplate": "! r2scan-3c\n"})
        check("an ORCA level with both orca_input and orca_template is an error",
              code == 1 and doc is not None
              and any(f["code"] == "crest_orca_level" for f in doc["errors"]),
              f"{code} {doc} {err}")

        code, doc, err = run(
            "orca_missing",
            level('method = "orca"\norca_cmd = "/x/orca"\norca_template = "gone.orcatemplate"'))
        messages = [f["message"] for f in doc["errors"]] if doc else []
        check("an ORCA template that is not there is an error naming the file",
              code == 1 and doc is not None
              and any(f["code"] == "crest_orca_template" for f in doc["errors"])
              and any(message.startswith("gone.orcatemplate:") for message in messages),
              f"{code} {doc} {err}")

        code, doc, err = run(
            "orca_v31",
            level('method = "orca"\norca_cmd = "/x/orca"\norca_input = "! r2scan-3c"\n'
                  "orca_memory = 3000\nthreads = 4"))
        keys = [f["message"] for f in doc["warnings"]
                if f["code"] == "crest_orca_key"] if doc else []
        check("CREST 3.1 keys on an ORCA level warn, one each",
              code == 0 and doc is not None and doc["errors"] == []
              and [message.split(":")[0] for message in keys]
              == ["orca_input", "orca_memory", "threads"],
              f"{code} {doc} {err}")

        ok = toml.replace('method = "gfnff"',
                          'method = "orca"\norca_cmd = "/x/orca"\n'
                          'orca_template = "job.orcatemplate"')
        code_uhf, doc_uhf, err_uhf = run("spin_uhf", ok.replace("uhf = 0", "uhf = 1"),
                                        {"job.orcatemplate": "! r2scan-3c\n"})
        code_mult, doc_mult, err_mult = run(
            "spin_mult", ok.replace("uhf = 0", "multiplicity = 2"),
            {"job.orcatemplate": "! r2scan-3c\n"})
        check("an open-shell ORCA level is an error, by uhf or by multiplicity",
              code_uhf == 1 and doc_uhf is not None
              and any(f["code"] == "crest_orca_spin" for f in doc_uhf["errors"])
              and code_mult == 1 and doc_mult is not None
              and any(f["code"] == "crest_orca_spin" for f in doc_mult["errors"]),
              f"{code_uhf} {doc_uhf} {err_uhf} | {code_mult} {doc_mult} {err_mult}")
        traps = [
            "! r2scan-3c Opt\n",
            "! r2scan-3c Freq\n",
            "! r2scan-3c SMD(water)\n",
            "! r2scan-3c\n%coords\nend\n",
            "! r2scan-3c\n$new_job\n! r2scan-3c\n",
            "%maxcore 3000\n",
            "! r2scan-3c\n%maxcore 3000\n",
            "! r2scan-3c\n\n",
        ]
        trapped = []
        for i, template in enumerate(traps):
            code_i, doc_i, err_i = run(f"trap{i}", ok, {"job.orcatemplate": template})
            trapped.append(code_i == 1 and doc_i is not None
                           and any(f["code"] == "crest_orca_template"
                                   for f in doc_i["errors"]))
        code, doc, err = run(
            "trap_ok", ok,
            {"job.orcatemplate": "! r2scan-3c def2/J PAL4\n"})
        check("each template CREST would refuse is an error, a plain one passes",
              all(trapped) and code == 0 and doc is not None and doc["errors"] == [],
              f"{trapped} {code} {doc} {err}")

        nopath = root / "nopath"
        nopath.mkdir()
        mpi = root / "mpi"
        mpi.mkdir()
        (mpi / "mpirun").write_text("#!/bin/sh\n")
        (mpi / "mpirun").chmod(0o755)
        saved_path = os.environ.get("PATH")
        try:
            os.environ["PATH"] = str(nopath)
            code_nompi, doc_nompi, err_nompi = run(
                "pal_nompi", ok, {"job.orcatemplate": "! r2scan-3c PAL4\n"})
            code_serial, doc_serial, err_serial = run(
                "serial", ok, {"job.orcatemplate": "! r2scan-3c\n"})
            os.environ["PATH"] = str(mpi)
            code_mpi, doc_mpi, err_mpi = run(
                "pal_mpi", ok, {"job.orcatemplate": "! r2scan-3c PAL4\n"})
        finally:
            if saved_path is None:
                os.environ.pop("PATH", None)
            else:
                os.environ["PATH"] = saved_path
        check("a PAL template warns when mpirun is not on PATH, and not when it is",
              code_nompi == 0 and doc_nompi is not None
              and any(f["code"] == "crest_orca_mpirun" for f in doc_nompi["warnings"])
              and code_serial == 0 and doc_serial is not None
              and not any(f["code"] == "crest_orca_mpirun"
                          for f in doc_serial["warnings"])
              and code_mpi == 0 and doc_mpi is not None
              and not any(f["code"] == "crest_orca_mpirun"
                          for f in doc_mpi["warnings"]),
              f"{code_nompi} {doc_nompi} {err_nompi} | {code_serial} {doc_serial} "
              f"{err_serial} | {code_mpi} {doc_mpi} {err_mpi}")

        code, doc, err = run("cost_opt", ok, {"job.orcatemplate": "! r2scan-3c\n"})
        costs = [f["message"] for f in doc["warnings"]
                 if f["code"] == "crest_orca_cost"] if doc else []
        check("an ORCA level on a runtype plain ORCA runs warns a plain job is faster",
              code == 0 and costs == [
                  "an ORCA level on runtype ancopt: a plain ORCA job does this faster, "
                  "because CREST starts ORCA again for every energy and gradient"],
              f"{code} {doc} {err}")

        code, doc, err = run("cost_search",
                             ok.replace('runtype = "ancopt"', 'runtype = "imtd-gc"'),
                             {"job.orcatemplate": "! r2scan-3c\n"})
        costs = [f["message"] for f in doc["warnings"]
                 if f["code"] == "crest_orca_cost"] if doc else []
        code_gfn, doc_gfn, err_gfn = run("cost_gfn", toml)
        gfn_costs = [f["code"] for f in doc_gfn["warnings"]
                     if f["code"] == "crest_orca_cost"] if doc_gfn else []
        check("an ORCA level on a search warns of thousands of calls, a GFN level does not",
              code == 0 and len(costs) == 1
              and costs[0].endswith("often thousands of times") and not gfn_costs,
              f"{code} {doc} {err} {code_gfn} {doc_gfn} {err_gfn}")

        code, doc, err = run("parity", toml.replace("uhf = 0", "uhf = 1"))
        check("a multiplicity the electron count cannot have is an error",
              code == 1 and doc is not None
              and any(f["code"] == "parity" for f in doc["errors"]),
              f"{code} {doc} {err}")

        code, doc, err = run("freeze", toml.replace("threads = 2",
                                                    'threads = 2\nfreeze = "1-4"'))
        messages = [f["message"] for f in doc["errors"]] if doc else []
        check("a frozen atom past the structure's end names the atom and the size",
              code == 1 and doc is not None
              and any(f["code"] == "index_range" for f in doc["errors"])
              and "freeze names atom 4, but the structure has 3 atoms (1-3)" in messages,
              f"{code} {doc} {err}")

        code, doc, err = run("threads", toml.replace("threads = 2\n", ""))
        check("a TOML without threads warns that CREST runs on one",
              code == 0 and doc is not None
              and any(f["code"] == "threads" for f in doc["warnings"]),
              f"{code} {doc} {err}")

        code, doc, err = run("missing", toml.replace('input = "job.xyz"',
                                                     'input = "missing.xyz"'))
        check("a structure that is not there is an error",
              code == 1 and doc is not None
              and any(f["code"] == "geometry" for f in doc["errors"]),
              f"{code} {doc} {err}")


def test_new_keeps_the_multiplicity_it_is_given():
    print("\nnew: a stated --mult 0 is written as given and refused by the check")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "h2.xyz").write_text("2\n\nH 0 0 0\nH 0 0 0.74\n")
        code, out, err = run_chemchi(["--root", str(root), "new", str(root / "h2.xyz"),
                                      "--charge", "0", "--mult", "0",
                                      "--draft", str(root / "job"), "--no-focus"])
        inp = root / "job" / "job.inp"
        text = inp.read_text() if inp.is_file() else ""
        check("the input carries charge 0 and multiplicity 0, not a default",
              "* xyzfile 0 0 " in text, text)
        check("the check refuses multiplicity 0 for two electrons and exits 1",
              code == 1 and "multiplicity 0 is impossible with 2 electrons" in out + err,
              f"{code} {out!r} {err!r}")


def test_check_warns_of_a_charged_tautomerize():
    print("\ncheck: a tautomerize run at a charge other than 0 is warned about")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory(prefix="chemchi_cli_tautomer_check_") as tmp:
        root = Path(tmp)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        def run(name, text, geometry="job.xyz"):
            d = root / name
            d.mkdir()
            (d / geometry).write_text(ACETATE_XYZ)
            (d / "job.toml").write_text(text)
            return run_json([*argv, "check", name])

        def messages(doc):
            return [f["message"] for f in doc["warnings"]
                    if f["code"] == "crest_charged_tautomerize"] if doc else []

        code, doc, err = run("anion", acetate_toml())
        anion = messages(doc)
        check("a tautomerize job at chrg -1 warns and still exits 0",
              code == 0 and len(anion) == 1 and doc["errors"] == [],
              f"{code} {doc} {err!r}")
        check("the -1 message names charge -1, CREST's charge 0, adding 1 proton and deprotonate",
              len(anion) == 1 and "charge -1" in anion[0]
              and "charge 0 whatever chrg says" in anion[0]
              and "adding 1 proton " in anion[0] and "deprotonate" in anion[0]
              and "protons" not in anion[0],
              f"{anion}")

        code, doc, err = run("neutral", acetate_toml(charge=0, uhf=1))
        check("the same job at chrg 0 has no such warning",
              code == 0 and doc["errors"] == [] and messages(doc) == [],
              f"{code} {doc} {err!r}")

        code, doc, err = run("proton", acetate_toml(runtype="protonate"))
        check("a protonate job at chrg -1 has no such warning",
              code == 0 and messages(doc) == [],
              f"{code} {doc} {err!r}")

        code, doc, err = run("unread", acetate_toml(geometry="job.pdb"), geometry="job.pdb")
        check("a charged tautomerize job whose geometry is not an .xyz still warns",
              code == 0 and len(messages(doc)) == 1
              and any(f["code"] == "geometry_unread" for f in doc["warnings"]),
              f"{code} {doc} {err!r}")

        code, doc, err = run("dianion", acetate_toml(charge=-2, uhf=1))
        dianion = messages(doc)
        check("the -2 message names adding 2 protons and 2 deprotonations",
              code == 0 and len(dianion) == 1 and "adding 2 protons" in dianion[0]
              and "deprotonate" in dianion[0] and "2 times" in dianion[0],
              f"{code} {doc} {err!r}")

        code, doc, err = run("cation", acetate_toml(charge=1))
        cation = messages(doc)
        check("the +1 message names removing 1 proton and protonate, not deprotonate",
              code == 0 and len(cation) == 1 and "removing 1 proton " in cation[0]
              and "`--crest protonate`" in cation[0] and "deprotonate" not in cation[0],
              f"{code} {doc} {err!r}")


def test_show_flags_a_crest_log_whose_charge_is_not_the_jobs():
    print("\nshow: a TOML CREST run whose log prints another charge raises crest_charge_mismatch")
    import tempfile
    from pathlib import Path

    def toml_log(runtype, chrg, printed):
        return (CREST_TOML_OPT_LOG
                .replace('* runtype = "ancopt"', f'* runtype = "{runtype}"')
                .replace("* chrg = 0", f"* chrg = {chrg}")
                .replace(" :   Molecular charge    : 0",
                         f" :   Molecular charge    : {printed}"))

    def cli_log(flag, chrg, printed):
        return (CREST_DONE_LOG.replace("--chrg 1 -nci", f"--chrg {chrg} {flag}")
                .replace("Molecular charge    : 1", f"Molecular charge    : {printed}"))

    with tempfile.TemporaryDirectory(prefix="chemchi_cli_charge_flag_") as tmp:
        root = Path(tmp)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        jobs = {
            "taut_zero": toml_log("tautomerize", -1, 0),
            "taut_kept": toml_log("tautomerize", -1, -1),
            "search_zero": toml_log("imtd-gc", 1, 0),
            "protonate": toml_log("protonate", -1, 0),
            "deprotonate": toml_log("deprotonate", 1, 0),
            "cli_protonate": cli_log("--protonate", 0, 1),
            "cli_tautomerize": cli_log("--tautomerize", -1, 0),
            "xtb": XTB_OPT_LOG.replace("--chrg -1", "--chrg 0"),
        }
        for name, text in jobs.items():
            (root / name).mkdir()
            (root / name / "job.out").write_text(text)

        def codes(name):
            code, doc, err = run_json([*argv, "show", name])
            flags = (doc or {}).get("job", {}).get("attention", [])
            return [f["code"] for f in flags], flags, f"{code} {err!r}"

        got, flags, detail = codes("taut_zero")
        message = next((f["message"] for f in flags
                        if f["code"] == "crest_charge_mismatch"), "")
        check("a tautomerize at chrg -1 whose log prints 0 is flagged, naming both charges",
              got == ["crest_charge_mismatch"] and "0" in message and "-1" in message
              and "log" in message,
              f"{got} {message!r} {detail}")
        code, out, err = run_chemchi([*argv, "show", "taut_zero"])
        bang = [line for line in out.splitlines() if line.lstrip().startswith("!")]
        check("plain show prints one ! line with the same message",
              code == 0 and len(bang) == 1 and message in bang[0],
              f"{code} {bang} {err!r}")

        got, _, detail = codes("taut_kept")
        check("the same job whose log prints -1 has no such flag", got == [], f"{got} {detail}")
        got, _, detail = codes("search_zero")
        check("any other TOML runtype is flagged too: a search at chrg 1 whose log prints 0",
              got == ["crest_charge_mismatch"], f"{got} {detail}")
        for name in ("protonate", "deprotonate", "cli_protonate", "cli_tautomerize", "xtb"):
            got, _, detail = codes(name)
            check(f"{name} has no such flag", "crest_charge_mismatch" not in got,
                  f"{got} {detail}")


def test_input_describes_a_crest_toml():
    print("\ninput: a CREST TOML job says what it asks CREST to do")
    import tempfile
    from pathlib import Path


    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "diol.xyz").write_text(DIOL_XYZ)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        run_chemchi([*argv, "new", str(root / "diol.xyz"), "--charge", "0", "--mult", "1",
                  "--draft", str(root / "diol"), "--no-focus"])
        run_chemchi([*argv, "derive", "diol", "--crest", "imtd-gc", "--method", "gfnff",
                  "--solvent", "water", "--threads", "8", "--draft", str(root / "x1"),
                  "--no-focus"])

        code, out, err = run_chemchi([*argv, "input", "x1"])
        check("input reads the runtype, the method, the solvent and the threads "
              "off the derived job.toml",
              code == 0 and "runtype    imtd-gc  (Conformers)" in out
              and "method     GFN-FF · ALPB(water)" in out and "threads    8" in out,
              f"{code} {out!r} {err!r}")

        code, doc, err = run_json([*argv, "input", "x1", "--json"])
        crest = (doc or {}).get("crest", {})
        check("--json reports the runtype, the level methods as written, the "
              "threads and that the file is the source",
              code == 0 and crest.get("runtype") == "imtd-gc"
              and crest.get("methods") == ["gfnff"] and crest.get("threads") == 8
              and crest.get("source") == "file",
              f"{code} {doc} {err!r}")

        fake = _fake_orca(root / "orca_bin")
        orca = os.path.realpath(fake)
        run_chemchi([
            *argv, "derive", "diol", "--crest", "ancopt", "--method", "orca",
            "--orca-cmd", str(fake), "--orca-input", "! r2scan-3c def2/J PAL4",
            "--draft", str(root / "x2"), "--no-focus"])
        code, out, err = run_chemchi([*argv, "input", "x2"])
        check("input shows an ORCA level's binary, ! line and template",
              code == 0 and "method     ORCA" in out
              and f"orca cmd   {orca}" in out
              and "orca line  ! r2scan-3c def2/J PAL4" in out
              and "template   job.orcatemplate" in out,
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([*argv, "show", "x2"])
        check("show names the ORCA level on the run line",
              code == 0 and "CREST · Opt  ORCA" in out,
              f"{code} {out!r} {err!r}")

        code, doc, err = run_json([*argv, "input", "x2", "--json"])
        crest = (doc or {}).get("crest", {})
        check("--json keeps its twelve crest keys and reports the method as orca",
              code == 0
              and set(crest) == {"runtype", "label", "methods", "charge", "uhf",
                                 "solvent", "threads", "input", "input_ensemble",
                                 "constraints", "freeze", "source"}
              and crest.get("methods") == ["orca"],
              f"{code} {doc} {err!r}")


def test_input_reads_the_log_and_every_line():
    print("\ninput: the log's own TOML copy, and the frozen and dynamics lines")
    import tempfile
    from pathlib import Path


    toml = (
        'input = "job.xyz"\n'
        'runtype = "dynamics"\n'
        "threads = 2\n"
        'freeze = "1,2"\n'
        "\n"
        "[calculation]\n"
        "\n"
        "[[calculation.level]]\n"
        'method = "gfnff"\n'
        "chrg = 0\n"
        "uhf = 0\n"
        "\n"
        "[dynamics]\n"
        "length_ps = 1.0\n"
        "temp = 298.15\n"
    )

    with tempfile.TemporaryDirectory(prefix="chemchi_cli_input_") as tmp:
        root = Path(tmp)
        echoed = root / "echoed"
        echoed.mkdir()
        (echoed / "job.out").write_text(CREST_TOML_OPT_LOG)
        md1 = root / "md1"
        md1.mkdir()
        (md1 / "job.xyz").write_text(WATER_XYZ)
        (md1 / "job.toml").write_text(toml)

        base = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        code, doc, err = run_json([*base, "input", "echoed"])
        crest = (doc or {}).get("crest", {})
        check("--json reads the log's copy: the source, the runtype, the threads "
              "and the constraint file",
              code == 0 and crest.get("source") == "log"
              and crest.get("runtype") == "ancopt" and crest.get("threads") == 4
              and crest.get("constraints") == "job.xcontrol",
              f"{code} {doc} {err!r}")

        code, out, err = run_chemchi([*base, "input", "echoed"])
        check("the plain text names the log as the source and prints the held file",
              code == 0 and "echoed  (the run's log)" in out
              and "held       job.xcontrol" in out,
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([*base, "input", "md1"])
        check("the file's own freeze and dynamics lines are printed",
              code == 0 and "frozen     1,2" in out
              and "dynamics   1.0 ps at 298.15 K" in out,
              f"{code} {out!r} {err!r}")


def test_the_cheap_status_reads_each_programs_tail():
    print("\nthe cheap status: each program and each status a tail can answer")
    import tempfile
    from pathlib import Path

    from chemchi.core.status import Status

    texts = _cheap_texts()
    cases = []
    for program, by_status in texts.items():
        for word, status in (("finished", Status.FINISHED), ("failed", Status.FAILED),
                             ("stopped", Status.STOPPED)):
            cases.append((f"{program} {word}", program, by_status[word], {},
                          status))
        # A re-submitted job with an old output; a job whose output is fresh
        # but whose liveness cannot tell; one that went quiet.
        cases.append((f"{program} queued", program, by_status["stopped"],
                      {"queued": True}, Status.QUEUED))
        cases.append((f"{program} quiet", program, by_status["stopped"],
                      {"alive": None, "age": 4000.0}, Status.QUIET))
        cases.append((f"{program} running under unknown liveness", program,
                      by_status["stopped"], {"alive": None, "age": 10.0},
                      Status.RUNNING))
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        for i, (name, program, text, kwargs, expected) in enumerate(cases):
            got = _cheap_answer(base / str(i), text, program=program, **kwargs)
            check(f"{name} reads {expected.value}",
                  got is expected, f"{got}")

        # An ORCA job with no log has not run (the input is its identity).
        got = _cheap_answer(base / "notrun", None, program="orca", log_name=None)
        check("an ORCA job with no log reads not run", got is Status.NOT_RUN, f"{got}")

        # An xtb or CREST run with no log stands on its process and its files.
        for program in ("xtb", "crest"):
            # The plain program stem means no namespace, so the fixed names
            # are the plain ones a run writes.
            directory = base / f"{program}_files"
            directory.mkdir()
            (directory / "mol.xyz").write_text("1\n\nH 0 0 0\n")
            written = "xtbopt.xyz" if program == "xtb" else "crest_best.xyz"
            (directory / written).write_text("1\n\nH 0 0 0\n")
            got = _cheap_answer(directory, None, program=program, stem=program,
                                log_name=None)
            check(f"a {program} run with files and a dead process reads stopped",
                  got is Status.STOPPED, f"{got}")
            import time as _time
            now = _time.time()
            import os as _os
            stamp = now - 10.0
            for name in ("mol.xyz", written):
                _os.utime(directory / name, (stamp, stamp))
            got = _cheap_answer(directory, None, program=program, stem=program,
                                log_name=None, alive=None, age=None, now=now)
            check(f"a {program} run with fresh files and unknown liveness reads running",
                  got is Status.RUNNING, f"{got}")
            stamp = now - 4000.0
            for name in ("mol.xyz", written):
                _os.utime(directory / name, (stamp, stamp))
            got = _cheap_answer(directory, None, program=program, stem=program,
                                log_name=None, alive=None, age=None, now=now)
            check(f"a {program} run with stale files and unknown liveness reads quiet",
                  got is Status.QUIET, f"{got}")
            empty = base / f"{program}_empty"
            empty.mkdir()
            got = _cheap_answer(empty, None, program=program, stem=program,
                                log_name=None)
            check(f"a {program} run that left no file reads not run",
                  got is Status.NOT_RUN, f"{got}")


def test_the_cheap_status_agrees_with_a_full_read():
    print("\nthe cheap status: every fixture reads as its full read does")
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core.cheap import CheapStatus
    from chemchi.core.discovery import discover
    from chemchi.core.job import Job
    from chemchi.core.liveness import lookup
    from chemchi.core.status import Status

    documented = {
        # A crash marker before the tail, a normal termination inside it.
        (Status.FINISHED, Status.FAILED): "a crash marker before the tail",
        # A CREST interrupt before the tail, its abnormal line inside it.
        (Status.FAILED, Status.STOPPED): "a CREST interrupt before the tail",
    }

    def pairs(root, alive_dirs, tail_bytes, now):
        from chemchi.core.liveness import TestFileProbe

        with liveness_file(alive_dirs):
            probe = TestFileProbe()
            snapshot = probe.snapshot()
            cheap = CheapStatus()
            out = []
            for ref in discover(root):
                job = Job.from_ref(ref, root)
                liveness = lookup(snapshot, probe, ref.path, ref.stem, program=ref.program)
                job.refresh(liveness, now=now, quiet_after=1800.0)
                tail = cheap.status(ref.path, ref.stem, ref.program, ref.log,
                                    liveness, now=now, quiet_after=1800.0,
                                    tail_bytes=tail_bytes)
                out.append((ref.label, job.status, tail, liveness))
            return out

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        tree = base / "tree"
        tree.mkdir()
        dirs = _tree(tree)
        runs = base / "runs"
        runs.mkdir()
        _runs_tree(runs)
        now = _time.time()
        for root, alive in ((tree, [dirs["scan_running"]]), (runs, [])):
            for tail_bytes, word in ((None, "default tail"), (256, "256-byte tail")):
                from chemchi.core.cheap import TAIL_BYTES
                at = TAIL_BYTES if tail_bytes is None else tail_bytes
                for label, full, cheap, liveness in pairs(root, alive, at, now):
                    if cheap is None:
                        check(f"{label} ({word}): only an alive job needs a full read",
                              liveness.alive is True, f"{liveness}")
                    else:
                        check(f"{label} ({word}): {cheap.value} matches its full read "
                              f"or is a documented exception",
                              cheap is full or (cheap, full) in documented,
                              f"{cheap} vs {full}")


def test_the_cheap_status_memoises_by_inode_size_and_mtime():
    print("\nthe cheap status: an unchanged log gives its memoised answer")
    import time as _time

    from chemchi.core.cheap import CheapStatus
    from chemchi.core.liveness import Liveness
    from chemchi.core.status import Status

    normal = "****ORCA TERMINATED NORMALLY****\n"
    failed = "ORCA finished by error termination in SCF\n"

    def padded(line, size):
        return "\n" * (size - len(line)) + line

    def answer(cheap, directory, now):
        return cheap.status(directory, "job", "orca", "job.out",
                            Liveness(False, "test"), now=now, quiet_after=1800.0)

    with tempfile.TemporaryDirectory() as tmp:
        from pathlib import Path
        d = Path(tmp)
        now = _time.time()
        path = d / "job.out"
        cheap = CheapStatus()
        stamp = now - 100.0
        path.write_text(padded(normal, 200))
        os.utime(path, (stamp, stamp))
        check("a normal termination reads finished",
              answer(cheap, d, now) is Status.FINISHED)
        before = path.stat()

        # Same inode, size and mtime: the new content is not read.
        path.write_text(padded(failed, 200))
        os.utime(path, (before.st_mtime, before.st_mtime))
        after = path.stat()
        check("the overwrite kept the inode, size and mtime",
              (after.st_ino, after.st_size, after.st_mtime)
              == (before.st_ino, before.st_size, before.st_mtime),
              f"{before} {after}")
        check("an unchanged log gives the memoised finished",
              answer(cheap, d, now) is Status.FINISHED)

        # A different size: a fresh read.
        path.write_text(padded(failed, 210))
        os.utime(path, (before.st_mtime, before.st_mtime))
        check("a changed size gives a fresh answer",
              answer(cheap, d, now) is Status.FAILED)

        # A different mtime at the size just read: a fresh read.
        path.write_text(padded(normal, 210))
        os.utime(path, (before.st_mtime + 10.0, before.st_mtime + 10.0))
        check("a changed mtime gives a fresh answer",
              answer(cheap, d, now) is Status.FINISHED)

        # A different inode at the same size and mtime: a fresh read.
        moved = d / "replacement"
        moved.write_text(padded(failed, 210))
        os.replace(moved, path)
        os.utime(path, (before.st_mtime + 10.0, before.st_mtime + 10.0))
        check("a replaced file (a new inode) gives a fresh answer",
              answer(cheap, d, now) is Status.FAILED)


def test_the_cheap_status_survives_a_cut_inside_a_character_or_line():
    print("\nthe cheap status: a tail starting mid-character and mid-line")
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core.cheap import CheapStatus
    from chemchi.core.liveness import Liveness
    from chemchi.core.status import Status

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        now = _time.time()
        # A one-line comment of two-byte characters, then the termination. A
        # tail of `size - 101` bytes starts on the second byte of one of
        # those characters, at the start of a line.
        text = "é" * 120 + "\nthe run ended with a normal termination\n"
        (d / "job.out").write_text(text + "****ORCA TERMINATED NORMALLY****\n")
        size = (d / "job.out").stat().st_size
        tail = size - 101
        start = size - tail
        raw = (d / "job.out").read_bytes()
        check("this tail starts in the middle of a multi-byte character",
              start > 0 and raw[start] & 0xC0 == 0x80, f"{raw[start - 1:start + 1]!r}")
        got = CheapStatus().status(d, "job", "orca", "job.out", Liveness(False, "test"),
                                   now=now, quiet_after=1800.0, tail_bytes=tail)
        check("the complete termination line after the cut still reads finished",
              got is Status.FINISHED, f"{got}")


def test_a_parser_change_re_reads_only_the_opened_and_running_jobs():
    print("\nthe scan: a stale parser key costs the opened and running Jobs only")
    import asyncio

    from chemchi.core import cache
    from chemchi.core.discovery import discover
    from chemchi.core.parser import update_job
    from chemchi.core.job import Job
    from chemchi.tui.app import MonitorApp

    with _Tree() as t:
        # Plant a valid entry of another version, for every Job with a log:
        # a record change leaves these behind.
        import json
        real_version = cache.CACHE_VERSION
        try:
            cache.CACHE_VERSION = real_version + 1
            planted = []
            for ref in discover(t.root):
                job = Job.from_ref(ref, t.root)
                if not _has_a_log(job):
                    continue
                update_job(job.parser)
                check(f"an entry is planted for {job.label}", cache.save(job.parser))
                planted.append(job.label)
        finally:
            cache.CACHE_VERSION = real_version

        async def drive(t):
            app = MonitorApp(t.root, liveness="test", notify_mode="off")
            async with app.run_test(size=(180, 50)) as pilot:
                await _settle(app, pilot)
                running = next(job for job in app.jobs if job.label == "scan_running")
                entry = cache.entry_path(running.out_path)

                def rewritten():
                    try:
                        return json.loads(entry.read_text())["version"] \
                            == cache.CACHE_VERSION
                    except Exception:
                        return False

                check("the cache entry is rewritten in this version", await _until(
                    rewritten, 10, pilot), "")
                opened = app.selected_label
                for label in planted:
                    job = next(one for one in app.jobs if one.label == label)
                    version = json.loads(
                        cache.entry_path(job.out_path).read_text())["version"]
                    expected = label in (opened, "scan_running")
                    check(f"{label}'s entry carries the current version only if re-read",
                          (version == cache.CACHE_VERSION) is expected,
                          f"opened={opened} version={version}")

        asyncio.run(drive(t))


def test_the_rows_agree_with_ls():
    print("\nthe Jobs list's rows carry the status `chemchi ls` reports")
    import asyncio
    import tempfile
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    def ls_statuses(root, liveness):
        code, doc, err = run_json(["--root", str(root), "--liveness", liveness,
                                "--no-cache", "ls", "--json"])
        return code, {job["label"]: job["status"] for job in (doc or {}).get("jobs", [])}, err

    async def drive(root, liveness):
        app = MonitorApp(root, liveness=liveness, notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _settle(app, pilot)
            code, wanted, err = ls_statuses(root, liveness)
            # `ls` exits 1 when a job is failed; the statuses are what this
            # check reads.
            check(f"ls answers for {root.name}", bool(wanted), f"{code} {err}")
            for job in app.jobs:
                fact = app.jobs_list.status_fact(job.label)
                check(f"{job.label}: the row and ls agree",
                      fact is not None and fact[1] == wanted.get(job.label),
                      f"{fact} vs {wanted.get(job.label)}")
            return {job.label for job in app.jobs}, set(wanted)

    with _Tree() as t:
        labels, listed = asyncio.run(drive(t.root, "test"))
        check("_tree: the list and ls hold the same Jobs", labels == listed,
              f"{labels ^ listed}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        root.mkdir()
        _runs_tree(root)
        labels, listed = asyncio.run(drive(root, "mtime"))
        check("_runs_tree: the list and ls hold the same Jobs", labels == listed,
              f"{labels ^ listed}")


def test_the_status_sort_ranks_by_status_alone():
    print("\nthe status Sort: a flagged finish ties with a clean one, then Label order")
    import asyncio

    from chemchi.tui.app import MonitorApp

    async def drive(t):
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _settle(app, pilot)
            app._select_label("opt_maxiter")
            maxiter = next(job for job in app.jobs if job.label == "opt_maxiter")
            check("opt_maxiter is read in full when opened", await _until(
                lambda: maxiter.parsed, 8, pilot), "")
            await pilot.press("s")
            await pilot.pause(0.3)
            keys = [row.key for row in app.jobs_list.visible_rows]
            check("the status sort is active", app.sort_column == "status",
                  f"{app.sort_column!r}")
            check("opt_done sorts before the flagged opt_maxiter by Label",
                  "opt_done" in keys and "opt_maxiter" in keys
                  and keys.index("opt_done") < keys.index("opt_maxiter"),
                  f"{keys}")

    with _Tree() as t:
        asyncio.run(drive(t))


def test_the_declared_machine_reaches_a_child_process():
    print("\nthe environment's declared machine reaches a child: check's core "
          "and memory verdicts")
    import subprocess
    import sys
    import tempfile
    from pathlib import Path

    from support.runner import child_environment

    water = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"
    cores, memory_mb, processes, maxcore_mb = 1, 1000, 3, 700
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job = root / "big"
        job.mkdir()
        (job / "job.inp").write_text(
            f"! XTB SP\n%pal nprocs {processes} end\n%maxcore {maxcore_mb}\n"
            "* xyz 0 1\n" + water + "*\n")
        done = subprocess.run(
            [sys.executable, "-m", "chemchi", "--root", str(root),
             "--liveness", "mtime", "--no-cache", "check", "big"],
            cwd=root, capture_output=True, text=True,
            env=child_environment(CHEMCHI_MACHINE_CPUS=str(cores),
                                  CHEMCHI_MACHINE_MEMORY_MB=str(memory_mb)))
        lines = done.stdout.splitlines()
        check("a job with more processes than the declared cores is warned, "
              "naming that core count",
              done.returncode == 0
              and f"warning: nprocs {processes} is more than this machine's "
                  f"{cores} physical cores" in lines,
              f"{done.returncode} {done.stdout!r} {done.stderr!r}")
        total = processes * maxcore_mb
        check("its processes times maxcore over the declared memory is warned, "
              "naming that memory",
              done.returncode == 0
              and f"warning: {processes} processes x {maxcore_mb} MB maxcore = "
                  f"{total} MB is more than this machine's {memory_mb} MB" in lines,
              f"{done.returncode} {done.stdout!r} {done.stderr!r}")


def test_the_test_liveness_file_reaches_a_child_process():
    print("\nthe test liveness file reaches a child: a job reads running, "
          "and then not once the file marks it dead")
    import json
    import subprocess
    import sys
    import tempfile
    from pathlib import Path

    from support.runner import child_environment

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root = base / "tree"
        dirs = _tree(root)
        path = base / "liveness.json"

        def mark(alive):
            path.write_text(json.dumps(
                {"alive": [str(Path(job).resolve()) for job in alive],
                 "starts": {}}))

        command = [sys.executable, "-m", "chemchi", "--root", str(root),
                   "--liveness", "test", "--no-cache", "show", "scan_running",
                   "--json"]
        env = child_environment(CHEMCHI_TEST_LIVENESS=str(path))

        mark([dirs["scan_running"]])
        first = subprocess.run(command, cwd=root, env=env,
                               capture_output=True, text=True)
        try:
            live_doc = json.loads(first.stdout)["job"]
        except (ValueError, KeyError):
            live_doc = {}
        check("the file's live job reads running in a child process",
              first.returncode == 0 and live_doc.get("status") == "running",
              f"{first.returncode} {first.stdout!r} {first.stderr!r}")

        mark([])
        second = subprocess.run(command, cwd=root, env=env,
                                capture_output=True, text=True)
        try:
            dead_doc = json.loads(second.stdout)["job"]
        except (ValueError, KeyError):
            dead_doc = {}
        check("after the file is rewritten, the next read does not show it running",
              second.returncode in (0, 1) and dead_doc.get("status") != "running",
              f"{second.returncode} {second.stdout!r} {second.stderr!r}")


def test_the_helpers_run_against_a_named_executable():
    print("\nCHEMCHI_TEST_EXECUTABLE: the helpers' (code, stdout, stderr) and "
          "written files are the in-process ones")
    import sys
    import tempfile
    from pathlib import Path

    def tree_files(folder):
        return {path.relative_to(folder): path.read_bytes()
                for path in sorted(Path(folder).rglob("*")) if path.is_file()}

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        binary = base / "chemchi"
        marker = base / "ran.txt"
        binary.write_text(
            "#!/bin/sh\n"
            f'printf "%s\\n" "$*" >> "{marker}"\n'
            f'exec "{sys.executable}" -m chemchi "$@"\n')
        binary.chmod(0o755)

        with _Tree() as t:
            saved = os.environ.get("CHEMCHI_TEST_EXECUTABLE")

            def restore():
                if saved is None:
                    os.environ.pop("CHEMCHI_TEST_EXECUTABLE", None)
                else:
                    os.environ["CHEMCHI_TEST_EXECUTABLE"] = saved

            def in_process(argv):
                os.environ.pop("CHEMCHI_TEST_EXECUTABLE", None)
                try:
                    return run_chemchi([*t.args, *argv])
                finally:
                    restore()

            def through_executable(argv):
                os.environ["CHEMCHI_TEST_EXECUTABLE"] = str(binary)
                try:
                    return run_chemchi([*t.args, *argv])
                finally:
                    restore()

            for label, argv in (
                    ("a text read", ["show", "opt_done"]),
                    ("a JSON read", ["check", "opt_done", "--json"]),
                    ("a failing read", ["show", "no_such_job"]),
                    ("a read of a live job", ["show", "scan_running"])):
                inside = in_process(argv)
                outside = through_executable(argv)
                check(f"{label}: the executable's triple equals the in-process one",
                      inside == outside, f"{inside!r} vs {outside!r}")

            written = {}
            for label, name in (("in-process", "draft_inside"),
                                ("executable", "draft_outside")):
                os.environ.pop("CHEMCHI_TEST_EXECUTABLE", None)
                if label == "executable":
                    os.environ["CHEMCHI_TEST_EXECUTABLE"] = str(binary)
                try:
                    code, out, err = run_chemchi([
                        *t.args, "derive", "opt_done", "--keywords", "! B97-3c Freq",
                        "--no-focus", "--draft", str(t.root / name)])
                finally:
                    restore()
                written[label] = tree_files(t.root / name)
                check(f"the {label} derive wrote its draft",
                      code == 0 and written[label], f"{code} {out!r} {err!r}")
            check("a command that writes a file: the executable's files are "
                  "byte-identical",
                  written["in-process"] == written["executable"],
                  f"{sorted(written['in-process'])} vs {sorted(written['executable'])}")
            check("the executable really ran the helper's commands",
                  marker.is_file() and len(marker.read_text().splitlines()) >= 5,
                  "the shim was never run")


def test_the_cache_version_and_record_shape_stay_in_step():
    print("\nthe cache version and the record's declared shape are the stored pair")
    import dataclasses
    import hashlib
    import re

    from chemchi.core import cache, parser as core_parser
    from chemchi.core.crestlog import CrestParser, CrestState
    from chemchi.core.xtblog import XtbParser, XtbState

    # Bump both this version and this digest when a record or a parser field
    # changes.
    expected = (2, "d0ab0b51094a99cc0753e8d1051a352d7e011c0c9b1de47e516c088cdda7e838")
    lines = []
    seen = set()

    def walk(cls):
        if cls in seen:
            return
        seen.add(cls)
        for item in dataclasses.fields(cls):
            lines.append(f"{cls.__name__}.{item.name}: {item.type}")
            for name in re.findall(r"[A-Za-z_]\w*", str(item.type)):
                target = getattr(core_parser, name, None)
                if isinstance(target, type) and dataclasses.is_dataclass(target):
                    walk(target)

    for cls in (core_parser.JobState, XtbState, CrestState):
        walk(cls)
    for cls in (core_parser.Parser, XtbParser, CrestParser):
        for item in dataclasses.fields(cls):
            if item.name == "state":
                continue
            lines.append(f"{cls.__name__}.{item.name}: {item.type}")
    digest = hashlib.sha256("\n".join(sorted(lines)).encode()).hexdigest()
    check("the cache version and the record's declared shape match the stored pair",
          (cache.CACHE_VERSION, digest) == expected,
          f"stored {expected}, found {(cache.CACHE_VERSION, digest)}")


BLACK_BOX_TESTS = [
    'test_ls_filters_and_groups_by_method',
    'test_ls_says_where_an_irc_is',
    'test_show_and_ls_agree',
    'test_geom_never_substitutes_a_geometry',
    'test_an_addressed_cycle_is_never_replaced_by_the_input_geometry',
    'test_displace_names_a_missing_mode_before_a_missing_geometry',
    'test_displace_writes_a_displaced_geometry',
    'test_displace_seeds_a_draft_from_another_job',
    'test_measure_names_the_geometry_it_measured',
    'test_errors_and_show_name_an_iteration_limit_and_a_lost_neb_image',
    'test_tail_grep_searches_the_whole_log',
    'test_input_names_one_frozen_atom',
    'test_check_reads_the_neb_end_file',
    'test_irc_leaves_no_empty_geom',
    'test_check_finds_what_would_fail',
    'test_check_names_a_missing_hessian_and_the_freq_cost',
    'test_check_reads_the_qm_boundary',
    'test_barrier_chooses_or_refuses_the_temperature',
    'test_check_and_show_report_the_external_xtb',
    'test_a_one_molecule_image_count_is_reported',
    'test_every_reader_refuses_a_schema_1_file',
    'test_refresh_crest_checks_consent_before_it_moves_anything',
    'test_an_xtb_optimisation_still_reads_as_an_optimisation',
    'test_status_marks_a_symmetry_image',
    'test_a_read_only_pool_is_readable',
    'test_read_commands_write_nothing',
    'test_show_raises_opt_not_converged_after_a_neb_banner',
    'test_show_names_a_lost_image_without_a_crash_marker',
    'test_an_xtb_optimisation_has_geometries',
    'test_check_reads_an_xtb_or_crest_job',
    'test_check_reads_a_crest_toml',
    'test_check_warns_of_a_charged_tautomerize',
    'test_show_flags_a_crest_log_whose_charge_is_not_the_jobs',
    'test_input_describes_a_crest_toml',
    'test_new_keeps_the_multiplicity_it_is_given',
    'test_input_reads_the_log_and_every_line',
]

SLOW_TESTS = []

TESTS = [
    "test_the_command_is_named_chemchi",
    "test_only_describe_takes_a_structure_file_as_a_job",
    "test_two_readers_on_two_threads_each_read_their_own_environment_and_tree",
    "test_the_chains_reads_answer_what_the_commands_print",
    "test_a_relative_tree_reads_the_jobs_in_it",
    "test_a_tree_through_a_symlink_and_dotdot_reads_the_folder_the_link_names",
    "test_a_tree_that_has_gone_reads_as_nothing",
    "test_ls_filters_and_groups_by_method",
    "test_ls_says_where_an_irc_is",
    "test_show_and_ls_agree",
    "test_geom_never_substitutes_a_geometry",
    "test_an_addressed_cycle_is_never_replaced_by_the_input_geometry",
    "test_displace_names_a_missing_mode_before_a_missing_geometry",
    "test_displace_writes_a_displaced_geometry",
    "test_displace_writes_the_file_with_o",
    "test_displace_seeds_a_draft_from_another_job",
    "test_measure_names_the_geometry_it_measured",
    "test_the_bond_cache_holds_the_geometry_it_answers_for",
    "test_errors_and_show_name_an_iteration_limit_and_a_lost_neb_image",
    "test_tail_grep_searches_the_whole_log",
    "test_input_names_one_frozen_atom",
    "test_a_cached_state_equals_a_fresh_parse",
    "test_a_cache_entry_at_any_cut_point_resumes_like_a_fresh_parse",
    "test_the_cache_version_and_record_shape_stay_in_step",
    "test_the_cheap_status_reads_each_programs_tail",
    "test_the_cheap_status_agrees_with_a_full_read",
    "test_the_cheap_status_memoises_by_inode_size_and_mtime",
    "test_the_cheap_status_survives_a_cut_inside_a_character_or_line",
    "test_a_parser_change_re_reads_only_the_opened_and_running_jobs",
    "test_the_rows_agree_with_ls",
    "test_the_status_sort_ranks_by_status_alone",
    "test_the_cli_uses_the_cache_and_can_refuse_it",
    "test_a_cached_connectivity_run_equals_the_cold_run",
    "test_an_xtb_or_crest_cache_entry_is_read_back",
    "test_a_pick_ring_leaves_the_nearer_atoms_cells_to_it",
    "test_the_order_cache_notices_a_late_block",
    "test_summary_rows_wrap_under_their_value",
    "test_a_markup_like_source_name_draws_as_written_on_the_geometry_title",
    "test_a_typed_value_lands_on_the_geometry_shown",
    "test_check_reads_the_neb_end_file",
    "test_irc_leaves_no_empty_geom",
    "test_check_finds_what_would_fail",
    "test_the_declared_machine_reaches_a_child_process",
    "test_the_test_liveness_file_reaches_a_child_process",
    "test_the_helpers_run_against_a_named_executable",
    "test_check_reads_physical_cores",
    "test_check_names_a_missing_hessian_and_the_freq_cost",
    "test_check_reads_the_qm_boundary",
    "test_barrier_chooses_or_refuses_the_temperature",
    "test_check_and_show_report_the_external_xtb",
    "test_conv_and_files_speak_for_crest_and_xtb",
    "test_a_one_molecule_image_count_is_reported",
    "test_charge_free_reads_an_adjacent_sulfoxide_as_no_charge",
    "test_charge_free_reads_every_bonded_opposite_pair_as_neutral",
    "test_every_reader_refuses_a_schema_1_file",
    "test_a_one_molecule_shortlist_is_three_lowest_energies_when_no_bond_forms",
    "test_a_one_molecule_duplicate_compares_every_internal_distance",
    "test_refresh_crest_checks_consent_before_it_moves_anything",
    "test_irc_input_quotes_the_hessian",
    "test_table_reads_the_minimised_ends",
    "test_a_first_step_reads_from_the_partners",
    "test_status_cost_on_a_large_document",
    "test_an_xtb_optimisation_still_reads_as_an_optimisation",
    "test_a_lone_h_end_reads_h_atom_lost",
    "test_no_irc_reads_unverified",
    "test_no_peak_is_never_barrierless",
    "test_the_report_states_the_known_limits",
    "test_status_marks_a_symmetry_image",
    "test_status_filters_the_rows_read_status_built",
    "test_status_fails_on_an_unreadable_record",
    "test_status_reads_a_missing_record_as_absent",
    "test_status_reads_a_record_that_is_not_utf8",
    "test_a_crest_output_that_cannot_be_read_is_named",
    "test_pool_labels_name_the_partner",
    "test_the_plan_names_its_pair_poses",
    "test_point_reads_the_pinned_numbers",
    "test_status_reads_each_file_once",
    "test_status_time_with_real_sets",
    "test_a_read_only_pool_is_readable",
    "test_read_commands_write_nothing",
    "test_a_stale_rank_set_is_not_barrierless",
    "test_show_raises_opt_not_converged_after_a_neb_banner",
    "test_show_names_a_lost_image_without_a_crash_marker",
    "test_an_xtb_optimisation_has_geometries",
    "test_check_reads_an_xtb_or_crest_job",
    "test_check_reads_a_crest_toml",
    "test_check_warns_of_a_charged_tautomerize",
    "test_show_flags_a_crest_log_whose_charge_is_not_the_jobs",
    "test_new_keeps_the_multiplicity_it_is_given",
    "test_input_describes_a_crest_toml",
    "test_input_reads_the_log_and_every_line",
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
