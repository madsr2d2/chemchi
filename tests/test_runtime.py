"""Running and stopping jobs: run, stop, wait, clean, liveness,
scheduler and Slurm probes, and the process tree a run starts."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    check,
    child_environment,
    run_script,
    suite_tmpdir,
)
from support.fixtures import (
    dock_poses,
    skill_body,
    ACETATE_XYZ,
    BENCH_CREST_LOG,
    CREST_CONFORMERS_XYZ,
    CREST_DONE_LOG,
    CREST_KILLED_LOG,
    CREST_RUNNING_LOG,
    DONE,
    MEASURED_TS_FREQ_INPUT,
    WATER_XYZ,
    XTB_ERROR_LOG,
    XTB_FAIL_LOG,
    XTB_OPT_LOG,
    _CONVERGED,
    _CYCLE,
    _OPT_FREQ,
    _ROUTE_SCAN_XTB,
    _SP_INPUT,
    _TABLE,
    _Tree,
    _barrier_jobs,
    _coords,
    _crest_plan,
    _explore_chain_env,
    _explore_entry,
    _explore_three_ec_folder,
    _flexible_route_folder,
    _fake_orca,
    _fake_program,
    _freq_job,
    _freqs,
    _kill_under,
    _long_crest,
    _multi_guest_docker_job,
    _normal_modes,
    _one_atom_shape,
    _one_partner_draft,
    _opt,
    _plan_folder,
    _plan_one_flexible,
    _plan_slow_xtb,
    _prepare_crest,
    _prepare_two_dock_jobs,
    _procs_under,
    _propose_enumerate,
    _propose_enumerate_one,
    _route_env,
    _route_folder,
    _route_plan_run,
    _route_prepare,
    _route_ts,
    _settle,
    _slow_plan,
    _until,
    _wait_for_jobs,
    _water_job,
    _with_prepared_crest,
    _xtb_pool_atoms,
    acetate_toml,
    bench_arm_standins,
    bench_job,
    bench_pair_at,
    bench_pair_atoms,
    docker_job,
    pot_step_route,
    multilayer_job,
    new_smiles_job,
    one_guest_docker_job,
    one_molecule_rigid_folder,
    run_json,
    run_chemchi,
    pair_dock_job,
)


WATER_MOL = '''water
  chemchi

  3  2  0  0  0  0  0  0  0  0999 V2000
    0.0000    0.0000    0.0000 O   0  0  0  0  0  0  0  0  0  0  0  0
    0.9570    0.0000    0.0000 H   0  0  0  0  0  0  0  0  0  0  0  0
   -0.2400    0.9270    0.0000 H   0  0  0  0  0  0  0  0  0  0  0  0
  1  2  1  0
  1  3  1  0
M  END
$$$$
'''


def _age_job(job):
    """Make every file of a job a day old, so its output reads as left behind."""
    import os
    import time

    old = time.time() - 86400
    for path in job.iterdir():
        os.utime(path, (old, old))

import json
import os
import signal
import subprocess
import sys
import tempfile
from chemchi.core import pot_shared as exshared, pot_status as exstatus
from chemchi.core import pot_runtime as exruntime

def _start_route(root, folder, standins, xtb, env):
    return subprocess.Popen(
        [sys.executable, "-c",
         "import sys; from chemchi.cli import main; sys.exit(main(sys.argv[1:]))",
         "--root", str(root), "--liveness", "mtime", "--no-cache",
         "pot", "ts", str(folder), "--orca", str(standins["orca"]), "--xtb", str(xtb),
         "--crest", str(standins["crest"]), "--cores", "1"],
        env=env, start_new_session=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)


def _children_named(text):
    done = subprocess.run(["pgrep", "-af", text], capture_output=True, text=True, env=child_environment())
    return [line for line in done.stdout.splitlines() if "pgrep" not in line]


def _stop_cleanup(process, folder):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except OSError:
        pass
    process.communicate()
    for line in _children_named(str(folder)):
        try:
            os.kill(int(line.split()[0]), signal.SIGKILL)
        except OSError:
            pass


def _orca_bystander(root):
    """A live process whose program name is `orca`, not started by the run."""
    from pathlib import Path

    path = Path(root) / "bystander" / "orca"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to("/bin/sleep")
    return subprocess.Popen([str(path), "60"], start_new_session=True, env=child_environment())


def _sleepy_xtb(root, log):
    """The route's stand-in xtb, with each scan taking 2 s and logging its
    start."""
    from pathlib import Path

    path = Path(root) / "sleepy-xtb"
    path.write_text(f"#!{sys.executable}\n"
                    "import sys, time, os\n"
                    "if '--input' in sys.argv[1:]:\n"
                    f"    handle = open({str(log)!r}, 'a')\n"
                    "    handle.write(os.getcwd() + chr(10))\n"
                    "    handle.flush()\n"
                    "    time.sleep(2)\n"
                    + _ROUTE_SCAN_XTB)
    path.chmod(0o755)
    return path


def _stop_a_route_job(signum):
    """Start a route job that sleeps, stop the command with `signum`, and
    return what the stop left behind."""
    import tempfile
    import time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["grids"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        try:
            with _route_env(root, folder, prepared, modes):
                marker = root / "orca-sleep.marker"
                env = {**child_environment(), "CHEMCHI_TEST_SLEEP": "1",
                       "CHEMCHI_TEST_SLEEP_MARKER": str(marker)}
                process = _start_route(root, folder, standins, xtb, env)
                job = folder / "scans" / name / "full" / "job.inp"
                deadline = time.time() + 120
                while time.time() < deadline and not (
                        job.is_file() and marker.is_file()):
                    time.sleep(0.2)
                time.sleep(0.5)
                if signum == signal.SIGINT:
                    os.kill(process.pid, signal.SIGINT)
                else:
                    process.terminate()
                out = process.communicate(timeout=40)[0]
                time.sleep(3)
                left = [p for p in _procs_under(folder) if "orca" in p[2]]
                show = subprocess.run(
                    [sys.executable, "-c",
                     "import sys; from chemchi.cli import main; "
                     "sys.exit(main(sys.argv[1:]))",
                     "--root", str(root), "--liveness", "mtime",
                     "--no-cache", "show",
                     str(folder / "scans" / name / "full")],
                    capture_output=True, text=True, env=child_environment())
            with _route_env(root, folder, prepared, modes):
                code, out2, err2 = _route_ts(root, folder, standins, xtb)
            resumed = folder / "scans" / name / "full" / "job.out"
            return (process.returncode, out, left, show.stdout, code,
                    resumed.read_text() if resumed.is_file() else "")
        finally:
            _kill_under(folder)


def _hanging_xtb(root):
    """The stand-in xtb, with the hang keyed by the grid folder's own name.
    The shared stand-in reads the folder above the working directory, which
    is `scans/` for a grid's outer 1-D scan."""
    from pathlib import Path

    path = Path(root) / "hanging-xtb"
    path.write_text(
        f"#!{sys.executable}\n"
        "import os, sys, time\n"
        "here = os.path.basename(os.getcwd())\n"
        "if os.path.basename(os.path.dirname(os.getcwd())) != 'scans':\n"
        "    here = os.path.basename(os.path.dirname(os.getcwd()))\n"
        "if os.environ.get('ROUTE_SCAN_HANG') == here "
        "and '--input' in sys.argv[1:]:\n"
        "    open(os.environ['ROUTE_SCAN_HANG_MARKER'], 'w').write(here)\n"
        "    time.sleep(3600)\n"
        "    sys.exit(0)\n"
        + _ROUTE_SCAN_XTB)
    path.chmod(0o755)
    return path


def _route_stopped_folder(root):
    """A planned folder with one finished saddle, then a widened plan whose
    last new scan hangs in the stand-in. Returns what the stop tests need."""

    folder, plan, standins, xtb = _flexible_route_folder(root, 3, 1)
    first = exshared.scan_folder_name(plan["grids"][0])
    modes = {exshared.scan_folder_name(scan): "last" for scan in plan["grids"]}
    modes[first] = "interior"
    prepared = _route_prepare(root, folder, plan, modes)
    with _route_env(root, folder, prepared, modes):
        code, out, err = _route_ts(root, folder, standins, xtb)
    if code != 0:
        raise AssertionError(f"the stop fixture's first --ts exited {code}: "
                             f"{out}{err}")
    with _route_env(root, folder, prepared, modes):
        code, out, err = _route_plan_run(root, folder, standins, xtb,
                                     "--starts", "3")
    if code != 0:
        raise AssertionError(f"the stop fixture's widened --plan exited {code}: "
                             f"{out}{err}")
    widened = json.loads((folder / "plan.json").read_text())
    names = [exshared.scan_folder_name(scan) for scan in widened["grids"]]
    fresh = [name for name in names if name not in modes]
    hang = fresh[-1]
    modes = {name: "last" for name in names}
    modes[first] = "interior"
    return (folder, widened, standins, _hanging_xtb(root), prepared, modes,
            hang, first)


def test_barrier_refuses_a_freq_job_without_thermochemistry():
    print("\nbarrier refuses a frequency job with no thermochemistry block")
    with _Tree() as t:
        _barrier_jobs(t.root)
        plain = t.root / "f_plain"
        plain.mkdir()
        (plain / "job.inp").write_text("! B97-3c Freq\n* xyz 0 1\nO 0 0 0\n*\n")
        (plain / "job.out").write_text(
            "FINAL SINGLE POINT ENERGY    -76.100000000\n" + DONE + "\n")
        _freq_job(t.root, "f_rc", -76.120, [(298.15, 0.020, -76.101, 0.008, -76.109)])
        _freq_job(t.root, "f_pc", -76.090, [(298.15, 0.020, -76.070, 0.010, -76.080)])
        code, out, err = t.run("barrier", "sp_ts", "sp_rc", "sp_pc",
                               "--ts-freq", "f_plain", "--rc-freq", "f_rc", "--pc-freq", "f_pc")
        check("it is refused, naming the job and why",
              code == 2 and "f_plain" in err and "thermochemistry" in err,
              f"{code} {out} {err}")


def test_barrier_refuses_a_job_that_did_not_finish():
    print("\nbarrier refuses a job that did not terminate normally or has no energy")
    with _Tree() as t:
        _barrier_jobs(t.root)
        # A job that ended normally but printed no energy at all.
        no_energy = t.root / "sp_noenergy"
        no_energy.mkdir()
        (no_energy / "job.inp").write_text(_SP_INPUT)
        (no_energy / "job.out").write_text(DONE + "\n")

        code, out, err = t.run("barrier", "sp_ts", "sp_rc", "broken")
        check("a failed job is refused, saying why",
              code == 2 and "broken" in err and "did not terminate normally" in err,
              f"{code} {out} {err}")
        code, out, err = t.run("barrier", "sp_ts", "not_yet", "sp_pc")
        check("a job that has not run is refused, saying why",
              code == 2 and "not_yet" in err and "did not terminate normally" in err,
              f"{code} {out} {err}")
        code, out, err = t.run("barrier", "sp_ts", "sp_rc", "sp_noenergy")
        check("a finished job with no energy is refused, saying why",
              code == 2 and "sp_noenergy" in err and "no final energy" in err,
              f"{code} {out} {err}")
        check("no barrier is printed when a job is refused",
              "forward" not in out and "forward" not in err, out + err)


def test_lightweight_commands_do_not_eagerly_import_rdkit():
    print("\nstartup, help and the lightweight reads never import RDKit")
    import subprocess
    import tempfile
    from pathlib import Path

    from chemchi.cli.commands import COMMANDS

    # A fresh process per command, so a module-level import anywhere in what the
    # command loads is seen; an in-process run shares sys.modules with every
    # test before it, which no assertion could tell from a lazy import.
    blocker = (
        "import os, sys\n"
        "class _Block:\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        "        if name == 'rdkit' or name.startswith('rdkit.'):\n"
        "            with open(os.environ['CHEMCHI_RDKIT_ATTEMPTS'], 'a') as log:\n"
        "                log.write(name + '\\n')\n"
        "            raise ImportError('rdkit is blocked by the test: ' + name)\n"
        "sys.meta_path.insert(0, _Block())\n")

    def start(argv, attempts, blocked, env_extra=None):
        env = child_environment(pythonpath=[blocked],
                                CHEMCHI_RDKIT_ATTEMPTS=str(attempts),
                                **(env_extra or {}))
        done = subprocess.run([sys.executable, "-m", "chemchi", *argv], env=env,
                              capture_output=True, text=True, timeout=120)
        tried = attempts.read_text().split() if attempts.exists() else []
        attempts.unlink(missing_ok=True)
        return done.returncode, done.stderr, tried

    with tempfile.TemporaryDirectory(prefix="chemchi_rdkit_") as tmp:
        blocked = Path(tmp) / "blocked"
        blocked.mkdir()
        (blocked / "sitecustomize.py").write_text(blocker)
        attempts = Path(tmp) / "attempts.log"

        code, err, tried = start(["--help"], attempts, blocked)
        check("chemchi --help exits 0 and never asks for rdkit",
              code == 0 and not tried, f"code={code} tried={tried} {err[-200:]}")
        code, err, tried = start(["--version"], attempts, blocked)
        check("chemchi --version exits 0 and never asks for rdkit",
              code == 0 and not tried, f"code={code} tried={tried} {err[-200:]}")
        refused = []
        for command in COMMANDS:
            code, err, tried = start([command.name, "--help"], attempts, blocked)
            if code != 0 or tried:
                refused.append((command.name, code, tried, err[-120:]))
        check("every command's --help exits 0 and never asks for rdkit",
              not refused and len(COMMANDS) >= 30, f"{refused}")

        with _Tree() as t:
            one_job = str(t.dirs["opt_done"])
            reads = [["--root", one_job, "--liveness", "test", "ls"]]
            reads += [[*t.args, name, "opt_done"] for name in
                      ("show", "conv", "energies", "files", "freqs", "errors",
                       "input", "geom", "notes", "tail")]
            refused = []
            for argv in reads:
                code, err, tried = start(argv, attempts, blocked)
                if code != 0 or tried:
                    refused.append((argv[-2:], code, tried, err[-120:]))
            check("ls and the lightweight reads over a tree exit 0 and never ask for rdkit",
                  not refused, f"{refused}")

        done = subprocess.run(
            [sys.executable, "-c", "from chemchi.build import smiles"],
            env=child_environment(pythonpath=[blocked],
                                  CHEMCHI_RDKIT_ATTEMPTS=str(attempts)),
            capture_output=True, text=True, timeout=120)
        tried = attempts.read_text().split() if attempts.exists() else []
        check("the control: importing a chemistry module fails and is logged, so the blocker bites",
              done.returncode != 0 and "rdkit" in tried, f"{done.returncode} {tried}")


def test_a_job_argument_names_one_job():
    print("\na JOB argument resolves to one job, or is refused with the candidates")
    with _Tree() as t:
        code, out, err = t.run("show", "opt_done")
        check("a unique substring of a label", code == 0 and "opt_done" in out, err)
        code, out, err = t.run("show", "opt")
        check("an ambiguous one exits 2 and lists the candidates",
              code == 2 and "opt_done" in err and "opt_maxiter" in err, err)
        code, out, err = t.run("show", "no_such_job")
        check("no match exits 2", code == 2 and "no job matches" in err, err)
        code, out, err = t.run("show", "ts/final")
        check("an exact label wins over the labels it is a substring of", code == 0, err)
        code, out, err = t.run("show", "ts")
        check("a directory holding no job of its own falls through to the label it is part of",
              code == 0 and out.startswith("ts/final"), out + err)
        code, out, err = t.run("show", str(t.dirs["spaced"]))
        check("a directory with two jobs exits 2 naming both files",
              code == 2 and "opt.inp" in err and "freq.inp" in err, err)
        code, out, err = t.run("show", str(t.dirs["spaced"] / "opt.out"))
        check("a path with a space in it resolves, by its file", code == 0 and "pair/opt" in out, out + err)
        code, doc, err = t.json("ls")
        labels = [j["label"] for j in doc["jobs"]]
        check("two jobs in one directory are two jobs, labelled dir/stem",
              "B97-3c_XTB /pair/opt" in labels and "B97-3c_XTB /pair/freq" in labels, f"{labels}")
        check("and ORCA's generated inputs are not jobs",
              not any("scfgrad" in label for label in labels), f"{labels}")


def test_a_finished_freq_job_with_no_frequencies_is_flagged():
    print("\na finished OptTS Freq with no frequency block: show and ls name the trap")
    from pathlib import Path
    from chemchi.core.report import REPORT_SCHEMA

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "ts_missing"
        d.mkdir()
        (d / "job.inp").write_text(MEASURED_TS_FREQ_INPUT)
        (d / "job.out").write_text(
            _opt(2, [-80.00, -79.99], hessian=1) + "\n"
            "      *** OPTIMIZATION RUN DONE ***\n" + DONE + "\n")
        argv = ["--root", tmp, "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([*argv, "show", str(d)])
        check("show exits 0 for a finished job", code == 0, f"{code} {out} {err}")
        flagged = [ln for ln in out.split("\n") if ln.startswith("! ")]
        check("show prints the flag as a ! line naming the trap",
              any("asked for Freq but has no frequencies" in ln
                  and "not a frequency result" in ln for ln in flagged), out)

        code, doc, err = run_json([*argv, "show", str(d)])
        attention = doc["job"]["attention"] if doc else None
        check("show --json carries freq_missing in attention",
              code == 0 and attention is not None
              and [a["code"] for a in attention] == ["freq_missing"],
              f"{code} {doc} {err}")
        check("and attention stays a list of {code, message}",
              attention is not None and all(set(a) == {"code", "message"} for a in attention),
              f"{attention}")
        message = attention[0]["message"] if attention else ""
        check("the report's schema did not move and the message names the trap",
              doc is not None and doc["job"].get("schema") == REPORT_SCHEMA
              and "not a frequency result" in message,
              f"{doc and doc['job'].get('schema')} {attention}")

        code, out, err = run_chemchi([*argv, "ls", "--attention"])
        check("ls --attention lists the job",
              code == 0 and "ts_missing" in out, f"{code} {out} {err}")
        code, doc, err = run_json([*argv, "ls", "--attention"])
        jobs = doc["jobs"] if doc else []
        check("ls --json carries the code too",
              code == 0 and len(jobs) == 1 and jobs[0]["label"] == "ts_missing"
              and [a["code"] for a in jobs[0]["attention"]] == ["freq_missing"],
              f"{code} {doc} {err}")


def test_a_docker_job_shows_the_docked_complex():
    print("\nORCA-DOCKER: the docked pair the log wrote is drawn and counted, not the host alone")
    with _Tree() as t:
        docker_job(t.root / "docker")
        code, out, err = t.run("geom", "docker")
        lines = out.split("\n")
        check("geom gives the docked complex, named by the file the log wrote",
              code == 0 and lines[0] == "6" and "job.docker.xyz" in lines[1], out + err)
        code, out, err = t.run("show", "docker")
        check("show counts the whole docked complex", code == 0 and "6 atoms" in out, out + err)
        code, doc, err = t.json("geom", "docker")
        check("--json names job.docker.xyz as the source of all 6 atoms",
              doc is not None and doc["point"]["source"] == "job.docker.xyz"
              and len(doc["atoms"]) == 6, f"{doc} {err}")


def test_a_docker_job_is_a_path_of_poses():
    print("\nORCA-DOCKER: the poses are a path, numbered by energy, labelled by structure")
    with _Tree() as t:
        docker_job(t.root / "docker")
        code, doc, err = t.json("energies", "docker")
        rows = doc["rows"] if doc else []
        check("energies --json lists the poses by energy, dE from the lowest",
              code == 0 and doc is not None and doc["mode"] == "docker"
              and [r["point"] for r in rows] == [1, 2, 3]
              and [r["label"] for r in rows] == ["structure 2", "structure 3",
                                                 "structure 1"]
              and all(abs(r["dE_kj_mol"] - want) < 1e-3 for r, want in
                      zip(rows, [0.0, 13.1275, 26.255]))
              and [r["monitors"]["Einter_kcal_mol"] for r in rows] == [-5.0, -3.0, -1.0],
              f"{code} {doc} {err}")

        code, out, err = t.run("energies", "docker")
        lines = out.strip().split("\n")
        check("the text names the docked structure and the unit of Einter",
              code == 0
              and lines[-2:] == [
                  "dE from the lowest pose; Einter is ORCA's interaction energy in kcal/mol",
                  "job.docker.xyz is pose 1 (structure 2)"]
              and any("+13.13" in line and "-3.00" in line for line in lines),
              out + err)

        code, doc, err = t.json("geom", "docker", "--point", "3")
        point = doc["point"] if doc else {}
        code_text, out, err_text = t.run("geom", "docker", "--point", "3")
        text_lines = out.split("\n")
        check("geom --point 3 is the third pose by energy, ORCA's structure 1",
              code == 0 and doc is not None
              and point.get("source") == "job.docker.struc1.all.optimized.xyz"
              and point.get("energy_eh") == -10.0
              and doc["atoms"][4] == ["O", 0.0, 0.0, 9.0]
              and code_text == 0 and "structure 1" in text_lines[1],
              f"{code} {doc} {err} / {code_text} {out} {err_text}")

        code, out, err = t.run("show", "docker")
        check("show summarises the lowest interaction energy",
              code == 0
              and "DOCKER     lowest interaction energy -5.00 kcal/mol (structure 2)" in out,
              out + err)

        code, out, err = t.run("geom", "opt_done", "--point", "1")
        check("--point on a job with no path names the DOCKER pose set",
              code == 2 and "or an ORCA-DOCKER pose set" in err, out + err)


def test_a_one_guest_docker_job_numbers_poses_by_energy():
    print("\nORCA-DOCKER: a one-guest job numbers poses by energy, its label naming ORCA's structure")
    with _Tree() as t:
        one_guest_docker_job(t.root / "docker")

        code, doc, err = t.json("energies", "docker")
        rows = doc["rows"] if doc else []
        check("point 1 is the lowest pose, though ORCA numbered it structure 2; each "
              "label names ORCA's structure",
              code == 0 and doc is not None and doc["mode"] == "docker"
              and [r["point"] for r in rows] == [1, 2, 3]
              and [r["label"] for r in rows] == ["structure 2", "structure 3",
                                                 "structure 1"]
              and rows[0]["energy_eh"] == -10.01,
              f"{code} {doc} {err}")

        code, out, err = t.run("energies", "docker")
        check("the text still names the docked structure",
              code == 0 and out.strip().split("\n")[-1]
              == "job.docker.xyz is pose 1 (structure 2)",
              out + err)


def test_a_multi_guest_docker_job_without_a_lowest_line():
    print("\nORCA-DOCKER: a guest section with no LOWEST line still lists its poses")
    with _Tree() as t:
        _multi_guest_docker_job(t.root / "docker3", complete=(1, 3))

        code, doc, err = t.json("energies", "docker3")
        rows = doc["rows"] if doc else []
        check("all six poses are listed, guest 2's included",
              code == 0 and doc is not None
              and [r["point"] for r in rows] == [1, 2, 3, 4, 5, 6]
              and [r["label"] for r in rows] == [
                  "guest 3 · structure 2", "guest 3 · structure 1",
                  "guest 1 · structure 2", "guest 1 · structure 1",
                  "guest 2 · structure 2", "guest 2 · structure 1"],
              f"{code} {doc} {err}")

        code, doc, err = t.json("geom", "docker3", "--point", "3")
        check("--point 3 is guest 1's best pose",
              code == 0 and doc is not None
              and doc["point"]["source"] == "job.docker.struc1.all.optimized.xyz"
              and doc["atoms"][4] == ["O", 0.0, 0.0, 10.0], f"{code} {doc} {err}")

        code, out, err = t.run("energies", "docker3")
        check("the text names the pose job.docker.xyz is",
              code == 0 and out.strip().split("\n")[-1]
              == "job.docker.xyz is pose 1 (guest 3 · structure 2)",
              out + err)


def test_a_rerun_leaves_existing_pose_numbers():
    print("\n#358: reading the pool again, and refusing to dock over it, keeps "
          "every pose's number")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        dock = root / "dock"
        pair_dock_job(dock, 1, 1, [(-41.0, _xtb_pool_atoms(1.0))])
        pair_dock_job(dock, 2, 1, [(-41.5, _xtb_pool_atoms(3.0))])
        first = [(pose.index, pose.label) for pose in dock_poses(dock)]
        second = [(pose.index, pose.label) for pose in dock_poses(dock)]
        check("a second read gives every pose the same number and label",
              first == second, f"{first} {second}")


def test_a_multilayer_job_uses_the_whole_system():
    print("\na multilayer job whose log printed only a QM block is resolved whole by the CLI")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        multilayer_job(root)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([*argv, "geom", "multi"])
        lines = out.split("\n")
        check("geom gives the whole system, named by its source",
              code == 0 and lines[0] == "8" and "input geometry, start.xyz" in lines[1],
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([*argv, "geom", "multi", "--region", "qm"])
        lines = out.split("\n")
        check("--region qm gives the QM subsystem of the whole system",
              code == 0 and lines[0] == "3", f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([*argv, "geom", "multi", "--cycle", "0"])
        lines = out.split("\n")
        check("an explicit cycle is the whole system too",
              code == 0 and lines[0] == "8", f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([*argv, "measure", "multi", "0", "7"])
        check("measure numbers atoms in the whole system, and names the geometry",
              code == 0 and "10.500 Å" in out and "input geometry, start.xyz" in out,
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([*argv, "connectivity", "multi"])
        check("connectivity compares the printed blocks",
              code == 0 and "no bond formed or broken" in out, f"{code} {(out + err)!r}")

        target = Path(tmp) / "x.txt"
        code, out, err = run_chemchi([*argv, "snapshot", "multi", "-o", str(target), "--size",
                                   "60x20"])
        check("snapshot draws the whole system too",
              code == 0 and "8 atoms, input geometry, start.xyz" in out,
              f"{code} {(out + err)!r}")


def test_wait_returns_when_the_job_is_done():
    print("\nwait: returns on the condition, times out with 4")
    import threading
    with _Tree() as t:
        out_file = t.dirs["scan_running"] / "job.out"

        def finish():
            import time as _time
            _time.sleep(1.0)
            with open(out_file, "a") as f:
                f.write(DONE + "\n")
            t.live(set())

        writer = threading.Thread(target=finish)
        import time as _time
        started = _time.monotonic()
        writer.start()
        code, out, err = t.run("wait", "scan_running", "--until", "done", "--interval", "0.2", "--timeout", "10")
        elapsed = _time.monotonic() - started
        writer.join()
        check("exit 0 once the termination line lands", code == 0 and "met --until done" in out,
              f"{code} {out} {err}")
        check("within 5 s", elapsed < 5, f"{elapsed:.1f} s")

        t.live({t.dirs["scan_running"]})
        code, out, err = t.run("wait", "scan_done", "scan_running", "--until", "done")
        check("with several jobs, any one done returns at once", code == 0 and "scan_done" in out, out + err)
        code, out, err = t.run("wait", "opt_done", "--until", "change", "--interval", "0.2", "--timeout", "1")
        check("nothing changing times out with 4", code == 4 and "timed out" in out, f"{code} {out}")
        check("and says nothing moved during the wait",
              "during the wait: no new cycle, step or Hessian gradient" in out, out)
        code, out, err = t.run("wait", "opt_done", "--until", "sometime")
        check("a bad condition is a usage error", code == 2, err)


def test_wait_rediscovers_crest_log_and_reports_finished():
    print("\n#523: wait re-discovers a CREST log written after wait starts and reports finished")
    import subprocess
    import tempfile
    from pathlib import Path

    from chemchi.core.runner import write_pidfile

    with tempfile.TemporaryDirectory(prefix="chemchi_wait_523_") as tmp:
        root = Path(tmp)
        job_dir = root / "crest_fast"
        job_dir.mkdir()
        (job_dir / "mol.xyz").write_text(WATER_XYZ)
        (job_dir / "job.toml").write_text('input = "mol.xyz"\nruntype = "imtd-gc"\n')
        # Launch a short-lived child that sleeps briefly, writes job.out with
        # CREST's normal termination banner, and exits; record its pidfile so
        # `wait` starts before `job.out` exists.
        script = (
            "import time, pathlib\n"
            "time.sleep(0.25)\n"
            f"pathlib.Path({str(job_dir / 'crest_best.xyz')!r}).write_text({WATER_XYZ!r})\n"
            f"pathlib.Path({str(job_dir / 'job.out')!r}).write_text({CREST_DONE_LOG!r})\n"
        )
        proc = subprocess.Popen([sys.executable, "-c", script])
        try:
            write_pidfile(job_dir, "job", proc.pid, "crest")
            code, out, err = run_chemchi([
                "--root", str(root), "--no-cache",
                "wait", "crest_fast", "--until", "done",
                "--interval", "0.1", "--timeout", "5",
            ])
        finally:
            proc.wait(timeout=5)
        check("wait reports finished with no false no-log or stopped flag",
              code == 0 and "met --until done (finished)" in out
              and "no log found" not in out and "stopped" not in out,
              f"exit {code}\nOUT:\n{out}\nERR:\n{err}")


def test_wait_says_what_moved():
    print("\nwait: a timeout says what moved during the wait")
    from dataclasses import replace

    from chemchi.cli.commands.wait import _wait_moved
    from chemchi.core.report import JobReport

    base = JobReport(
        schema=1, label="rxn/ts_anion", path="/x", stem="job", run_types=["OptTS"], method="", basis=None,
        charge=0, mult=1, layers={}, multilayer=False, n_atoms=None, n_qm_atoms=None, nprocs=None,
        maxcore_mb=None, status="running", liveness_source="process", sched_id=None, cycle=3,
        max_cycles=None, scan_step=None, scan_total=None, scan_coordinate=None, wall_time_s=None,
        last_output_age_s=None, opt_converged=False, opt_maxiter_reached=False,
        hessian_done=None, hessian_total=None, criteria=None,
        negative_eigenvalues=None, imaginary_freqs=None, freq_cycle=None, energy_eh=None,
        energy_label=None, delta_kj_mol=None, scan_max_kj_mol=None, scan_max_at=None, qm2_errors=0,
        crash_lines=[], attention=[],
    )
    check("a cycle count that moved is shown from and to",
          _wait_moved(replace(base, cycle=98, max_cycles=400),
                      replace(base, cycle=151, max_cycles=400)) == "cyc 98/400 -> cyc 151/400")
    h = replace(base, cycle=1, max_cycles=400, hessian_done=40, hessian_total=397)
    check("a Hessian's gradients that moved are shown",
          _wait_moved(h, replace(h, hessian_done=188)) == "Hessian 40 -> 188/397 gradients")
    check("a scan's step and cycle are shown",
          _wait_moved(replace(base, cycle=7, scan_step=3, scan_total=16),
                      replace(base, cycle=2, scan_step=5, scan_total=16)) == "step 3/16·7 -> step 5/16·2")
    check("nothing moving says so",
          _wait_moved(base, base) == "no new cycle, step or Hessian gradient")


def test_wait_takes_crest_conditions():
    print("\nwait: CREST conditions read a CREST run's stage, iteration and MTDs")
    import tempfile
    import time as _time
    from pathlib import Path

    # Iteration 2 with 3 MTDs completed: the count restarts each iteration,
    # so `mtd>=3` names the three done since that banner.
    running = CREST_RUNNING_LOG + "\n*MTD   3 completed successfully ...        1 min,  3.000 sec\n"

    with tempfile.TemporaryDirectory(prefix="chemchi_wait_crest_") as tmp:
        root = Path(tmp)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        search = root / "search"
        search.mkdir()
        (search / "crest.out").write_text(running)
        (search / "mol.xyz").write_text(WATER_XYZ)

        done = root / "done"
        done.mkdir()
        (done / "crest.out").write_text(CREST_DONE_LOG)
        (done / "crest_best.xyz").write_text(WATER_XYZ)

        orca = root / "orca_job"
        orca.mkdir()
        (orca / "job.inp").write_text("! B97-3c SP\n* xyz 0 1\nH 0 0 0\n*\n")

        fast = ["--interval", "0.1", "--timeout", "0.3"]
        for cond in ("iteration>=2", "mtd>=3", "stage=mtd iteration 2"):
            code, out, err = run_chemchi([*argv, "wait", "search", "--until", cond, *fast])
            check(f"a running search meets --until {cond!r} on the first poll",
                  code == 0 and "search: met" in out, f"{code} {out!r} {err!r}")
        code, out, err = run_chemchi([*argv, "wait", "search", "--until",
                                   "stage=mtd iteration 02", *fast])
        check("an iteration number is compared as a number: `02` is iteration 2",
              code == 0 and "search: met" in out, f"{code} {out!r} {err!r}")
        code, doc, err = run_json([*argv, "wait", "search", "--until", "mtd>=3", *fast])
        check("and --json puts it in `met` with the condition named",
              code == 0 and doc is not None and doc.get("until") == "mtd>=3"
              and doc.get("met") == ["search"] and len(doc.get("jobs", [])) == 1,
              f"{code} {doc} {err}")

        for cond in ("iteration>=3", "mtd>=4"):
            code, doc, err = run_json([*argv, "wait", "search", "--until", cond, *fast])
            check(f"a condition the search has not met runs to the timeout: exit 4, {cond!r}",
                  code == 4 and doc is not None and doc.get("timed_out") is True,
                  f"{code} {doc} {err}")

        for cond in ("stage=final-ensemble", "stage=Final Ensemble"):
            code, out, err = run_chemchi([*argv, "wait", "done", "--until", cond, *fast])
            check(f"a finished search meets {cond!r}",
                  code == 0 and "done: met" in out, f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([*argv, "wait", "search", "--until", "stage=nonsense", *fast])
        check("an unknown stage lists the stage names",
              code == 2 and "initial optimization" in err and "final ensemble" in err,
              f"{code} {out!r} {err!r}")
        code, out, err = run_chemchi([*argv, "wait", "search", "--until", "bogus", *fast])
        check("a malformed condition lists the new conditions beside the old ones",
              code == 2 and all(word in err for word in
                                ("cycle>=N", "step>=N", "mtd>=N", "iteration>=N", "stage=NAME")),
              f"{code} {out!r} {err!r}")

        started = _time.monotonic()
        code, out, err = run_chemchi([*argv, "wait", "orca_job", "--until", "mtd>=1",
                                   "--interval", "5", "--timeout", "30"])
        elapsed = _time.monotonic() - started
        check("a CREST condition on an ORCA job is a usage error naming the job, without waiting",
              code == 2 and "orca_job" in err and elapsed < 3,
              f"{code} {out!r} {err!r} {elapsed:.1f}s")


def test_show_and_wait_report_the_phase():
    print("\nshow and wait report the phase read from the output's last banner")
    with _Tree() as t:
        job = t.root / "phase_job"
        job.mkdir()
        (job / "job.inp").write_text("! DLPNO-CCSD(T) def2-TZVPP\n* xyz 0 1\n"
                                     "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
        (job / "job.out").write_text(
            "SCF SETTINGS\n"
            "Number of Triples that are to be computed   ...      1487\n"
            "\n  10% done  \n")
        t.live({job})

        code, out, err = t.run("show", "phase_job")
        check("show prints the phase line",
              code == 0 and "phase      DLPNO triples" in out, f"{code} {out!r} {err!r}")

        code, doc, err = t.json("show", "phase_job")
        check("show --json carries the phase, and the report's schema is 7",
              code == 0 and doc is not None and doc["job"]["phase"] == "DLPNO triples"
              and doc["job"]["schema"] == 7,
              f"{code} {doc} {err}")

        code, out, err = t.run("wait", "phase_job", "--until", "done",
                               "--timeout", "0.5", "--interval", "0.2")
        check("wait reports the phase while the job runs",
              code == 4 and "phase DLPNO triples" in out,
              f"{code} {out!r} {err!r}")

        code, doc, err = t.json("wait", "phase_job", "--until", "done",
                                "--timeout", "0.5", "--interval", "0.2")
        check("wait --json carries the phase too",
              code == 4 and doc is not None and doc.get("timed_out") is True
              and doc["jobs"][0]["phase"] == "DLPNO triples",
              f"{code} {doc} {err}")

        done = t.root / "done_job"
        done.mkdir()
        (done / "job.inp").write_text("! DLPNO-CCSD(T) def2-TZVPP\n* xyz 0 1\n"
                                      "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
        (done / "job.out").write_text(
            "Number of Triples that are to be computed   ...      1487\n"
            "                             ****ORCA TERMINATED NORMALLY****\n")
        code, out, err = t.run("show", "done_job")
        code2, doc2, err2 = t.json("show", "done_job")
        check("a job that has ended has no current stage: no phase line, null phase",
              "phase " not in out
              and doc2 is not None and doc2["job"]["phase"] is None,
              f"{code} {out!r} {err!r} | {code2} {doc2} {err2}")

        plain = t.root / "plain_job"
        plain.mkdir()
        (plain / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\nO 0.0 0.0 0.0\n"
                                       "H 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
        (plain / "job.out").write_text("FINAL SINGLE POINT ENERGY      -76.000000000000\n\n")
        code, out, err = t.run("show", "plain_job")
        code2, doc2, err2 = t.json("show", "plain_job")
        check("no phase banner means no phase line and a null phase",
              "phase " not in out
              and doc2 is not None and doc2["job"]["phase"] is None,
              f"{code} {out!r} {err!r} | {code2} {doc2} {err2}")


def test_files_summarises_a_job_directory():
    print("\nfiles: a job directory by family, never a line per file")
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        for name in ("job.inp", "job.out", "job.hess", "job_D00001.gbw",
                     "job_D00002.gbw", "job_D00003.gbw", "job_L_QM2.xtb.cosmo",
                     "job_extra.tmp"):
            (d / name).write_text("")
        code, doc, err = run_json(["--root", tmp, "--liveness", "mtime", "--no-cache",
                                "files", tmp, "--json"])
        groups = {g["name"]: g for g in doc["groups"]} if doc else {}
        check("the displaced Hessian gradients are one group of three",
              groups.get("displaced", {}).get("files") == 3, f"{doc} {err}")
        check("cosmo and tmp are groups of their own",
              groups.get("cosmo", {}).get("files") == 1 and groups.get("tmp", {}).get("files") == 1,
              f"{doc} {err}")
        check("the directory's eight files are the total",
              doc is not None and doc["total_files"] == 8, f"{doc} {err}")
        code, out, err = run_chemchi(["--root", tmp, "--liveness", "mtime", "--no-cache",
                                   "files", tmp])
        check("the text names the families, never a scratch file",
              "displaced" in out and "job_D" not in out and ".cosmo" not in out
              and ".tmp" not in out, out + err)


def test_a_fold_keeps_the_last_job_selected():
    print("\nfolding a folder with a job at row 0 keeps the detail panes on the last job")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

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
            keys = lambda: [row.key.value for row in table.ordered_rows]
            cursor_key = lambda: keys()[table.cursor_coordinate.row]

            # The root job `.` comes first, so row 0 is a job's file row:
            # rebuilding the table after a fold posts a transient highlight
            # for that row before the cursor is put back on the folder that
            # was folded.
            app._select_label("b/x")
            await pilot.pause(0.2)
            await pilot.press("k")  # onto its own folder, dir:b/x
            await pilot.pause(0.2)
            await pilot.press("enter")
            await pilot.pause(0.2)
            check("folding the folder under the cursor keeps the panes on the last job",
                  keys() == [".", "dir:aa", "dir:b", "dir:b/x", "dir:b/y"]
                  and cursor_key() == "dir:b/x"
                  and app.selected_label == "b/x",
                  f"{keys()} {cursor_key()} {app.selected_label!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            # A job in the root itself: row 0 is a job's file row.
            (root / "job.inp").write_text(_OPT_FREQ)
            (root / "job.out").write_text(
                _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n" + DONE + "\n")
            _water_job(root, "aa")
            _water_job(root, "b/x")
            _water_job(root, "b/y")
            # The root Job's files are the newest, so the list opens on it and
            # every folder starts closed, as this test's folds expect; what it
            # asserts is unchanged.
            stamp = _time.time()
            for n, path in enumerate([root / "job.inp", root / "job.out"]):
                os.utime(path, (stamp - n, stamp - n))
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_escape_stops_an_animation():  # noqa: PLR0915
    print("\nescape stops a mode animation or a rocking molecule, keeping the picks")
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
            while not (app.jobs and all(j.status_known for j in app.jobs)) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            mode_job = next(j for j in app.jobs if j.label == "mode_ts")
            app._select_label(mode_job.label)
            deadline = _time.monotonic() + 2
            while geometry.session.job is not mode_job and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            title = lambda: geometry.border_title

            async def pick(numbers):
                geometry.focus()
                await pilot.press("s")
                for _ in range(5):
                    await pilot.press("backspace")
                await pilot.press(*numbers)
                await pilot.press("enter")
                await pilot.pause(0.2)

            await pick("0 1")
            await pilot.press("i")
            await pilot.pause(0.2)
            started = geometry.mode_index
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("escape stops a mode animation and keeps the picks",
                  started == 0 and geometry.mode_index is None
                  and geometry.session.picks == (0, 1) and "cm-1" not in title(),
                  f"{started} {geometry.mode_index} {geometry.session.picks} {title()!r}")

            await pilot.press("o")
            await pilot.pause(0.2)
            rocking = geometry._rock_timer is not None
            await pilot.press("escape")
            await pilot.pause(0.2)
            kept = geometry._rock_timer is None and geometry.session.picks == (0, 1)
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("escape stops the rocking and keeps the picks, then clears them",
                  rocking and kept and geometry.session.picks == (),
                  f"{rocking} {kept} {geometry._rock_timer} {geometry.session.picks}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        # A job with an imaginary mode, written the way `test_the_tui_runs_
        # headless` writes `mode_ts`: the tree's own frequency jobs carry no
        # `NORMAL MODES` block.
        mode_dir = root / "mode_ts"
        mode_dir.mkdir()
        (mode_dir / "job.inp").write_text(_OPT_FREQ)
        vectors = {0: [0.1, 0.0, 0.0, 0.0, -0.2, 0.0, 0.0, 0.0, 0.3]}
        vectors.update({i: [0.0] * 9 for i in range(1, 9)})
        (mode_dir / "job.out").write_text(
            _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
            + _freqs([-100.0, 10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0])
            + _normal_modes(vectors) + DONE + "\n")
        asyncio.run(drive(root))


def test_the_rerun_hint_names_the_job():
    print("\nthe --rerun hint names the real job in the text and the JSON")
    import tempfile
    from pathlib import Path

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]
    with tempfile.TemporaryDirectory() as tmp:
        base = ["--root", tmp, "--liveness", "mtime", "--no-cache"]

        r = Path(tmp) / "r"
        r.mkdir()
        (r / "job.inp").write_text("! B97-3c Opt\n* xyzfile 0 1 seed.xyz\n")
        (r / "seed.xyz").write_text("3\nseed\nO 0 0 0\nH 0 0 1\nH 0 1 0\n")
        (r / "job.out").write_text(_opt(3, [-76.10, -76.20, -76.25]) + _CONVERGED + "\n"
                                   + DONE + "\n")
        code, doc, err = run_json([*base, "derive", str(r), "--replace",
                                "--keywords", "! B97-3c Freq", "--yes", "--no-focus"])
        check("derive --replace's next names the job, not <label>",
              code == 0 and doc is not None
              and doc["replace"]["next"] == "chemchi run r --rerun",
              f"{code} {doc} {err}")

        e = Path(tmp) / "e"
        e.mkdir()
        atoms = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in F)
        (e / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\n" + atoms + "*\n")
        (e / "job.out").write_text(DONE + "\n")
        code, doc, err = run_json([*base, "edit", str(e), "--set-angle", "0", "1", "3", "90",
                                "--replace", "--yes", "--no-focus"])
        check("edit --replace's next names the job too",
              code == 0 and doc is not None
              and doc["replace"]["next"] == "chemchi run e --rerun",
              f"{code} {doc} {err}")


def test_the_runner_finds_orca_and_stops_what_it_started():  # noqa: PLR0915
    print("\nthe runner: finding ORCA, starting it detached, stopping its tree")
    import socket
    import tempfile
    from pathlib import Path

    from chemchi.core import runner

    started = []
    with tempfile.TemporaryDirectory(prefix="chemchi_runner_") as tmp:
        root = Path(tmp)
        fake = _fake_orca(root / "bin")
        try:
            old_orca = os.environ.get("CHEMCHI_ORCA")
            try:
                os.environ["CHEMCHI_ORCA"] = str(fake)
                from_env = runner.find_orca()
            finally:
                if old_orca is None:
                    os.environ.pop("CHEMCHI_ORCA", None)
                else:
                    os.environ["CHEMCHI_ORCA"] = old_orca
            lone = root / "lone"
            lone.mkdir()
            (lone / "orca").write_text("#!/bin/sh\nexit 0\n")
            (lone / "orca").chmod(0o755)
            try:
                runner.find_orca(str(lone / "orca"))
                lone_message = ""
            except runner.RunError as exc:
                lone_message = str(exc)
            check("find_orca takes --orca then $CHEMCHI_ORCA, and refuses a binary "
                  "with no orca_* modules beside it",
                  runner.find_orca(str(fake)) == fake.resolve()
                  and from_env == fake.resolve()
                  and "is not ORCA: no orca_* programs beside it" in lone_message,
                  f"fake={runner.find_orca(str(fake))} env={from_env} lone={lone_message!r}")

            def draft(name, first=""):
                d = root / name
                d.mkdir()
                (d / "job.inp").write_text(
                    first + "! B97-3c Opt\n* xyz 0 1\n"
                    "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
                return d

            job = draft("job")
            pid, code, tail = runner.start_orca(fake, job, "job", 0.5)
            started.append(pid)
            try:
                comm = Path(f"/proc/{pid}/comm").read_text().strip()
            except OSError:
                comm = ""
            check("start_orca leaves ORCA running detached, in its own directory, "
                  "on its own input",
                  code is None and runner.alive(pid) and comm == "orca"
                  and runner.driver_pids(job, "job") == [pid]
                  and len(runner.descendants(pid)) == 1
                  and "fake ORCA running job.inp" in (job / "job.out").read_text(),
                  f"code={code} alive={runner.alive(pid)} comm={comm!r} "
                  f"drivers={runner.driver_pids(job, 'job')} children={runner.descendants(pid)} "
                  f"out={(job / 'job.out').read_text()!r}")

            stopped, killed = runner.stop_tree([pid], 2.0)
            check("stop_tree takes the driver and its child, and leaves nothing of either",
                  len(stopped) == 2 and killed == []
                  and not any(runner.alive(p) for p in stopped)
                  and runner.driver_pids(job, "job") == [],
                  f"stopped={stopped} killed={killed} "
                  f"alive={[p for p in stopped if runner.alive(p)]}")

            stubborn = draft("stubborn", "# FAKE_STUBBORN\n")
            pid_stubborn, _, _ = runner.start_orca(fake, stubborn, "job", 0.5)
            started.append(pid_stubborn)
            stubborn_pids, stubborn_killed = runner.stop_tree([pid_stubborn], 0.5)
            fails = draft("fails", "# FAKE_FAIL\n")
            pid_fail, code_fail, tail_fail = runner.start_orca(fake, fails, "job", 0.5)
            started.append(pid_fail)
            check("a SIGTERM-ignoring tree is SIGKILLed whole, and an ORCA that dies "
                  "at once brings its tail back",
                  len(stubborn_pids) == 2 and len(stubborn_killed) == 2
                  and set(stubborn_killed) == set(stubborn_pids)
                  and not any(runner.alive(p) for p in stubborn_pids)
                  and code_fail == 1
                  and (tail_fail[-1] if tail_fail else None)
                  == "ORCA finished by error termination in SCF",
                  f"stubborn={stubborn_pids}/{stubborn_killed} "
                  f"alive={[p for p in stubborn_pids if runner.alive(p)]} "
                  f"fail=({code_fail}, {tail_fail!r})")

            slurm_bin = root / "slurm"
            slurm_bin.mkdir()
            (slurm_bin / "squeue").write_text("#!/bin/sh\nexit 0\n")
            (slurm_bin / "squeue").chmod(0o755)
            sinfo = slurm_bin / "sinfo"
            sinfo.write_text("#!/bin/sh\necho node01\necho node02\n")
            sinfo.chmod(0o755)
            old_path = os.environ.get("PATH")
            try:
                os.environ["PATH"] = str(slurm_bin)
                login = runner.slurm_login_node()
                sinfo.write_text(f"#!/bin/sh\necho {socket.gethostname()}\n")
                this_machine = runner.slurm_login_node()
                empty = root / "empty"
                empty.mkdir()
                os.environ["PATH"] = str(empty)
                no_slurm = runner.slurm_login_node()
            finally:
                if old_path is None:
                    os.environ.pop("PATH", None)
                else:
                    os.environ["PATH"] = old_path
            check("slurm_login_node names a login node, and says nothing where sinfo "
                  "is absent or lists this machine",
                  login is not None
                  and "is not one of SLURM's nodes (node01, node02)" in login
                  and this_machine is None and no_slurm is None,
                  f"login={login!r} this_machine={this_machine!r} none={no_slurm!r}")
        finally:
            still = [p for p in started if runner.alive(p)]
            if still:
                runner.stop_tree(still, 1.0)


def test_run_reads_a_per_root_environment():  # noqa: PLR0915
    print("\nrun: a per-root .chemchi.env reaches the started job, process env wins")
    import tempfile
    from pathlib import Path

    from chemchi.core import runner

    started = []
    saved = {k: os.environ.get(k)
             for k in ("XTBEXE", "OMP_STACKSIZE", "XDG_STATE_HOME")}
    with tempfile.TemporaryDirectory(prefix="chemchi_cli_env_") as tmp:
        root = Path(tmp)
        try:
            # A state home of its own: `run` must not queue a focus into any
            # TUI that happens to be live on this machine.
            os.environ["XDG_STATE_HOME"] = str(root / "state")
            os.environ.pop("XTBEXE", None)
            os.environ.pop("OMP_STACKSIZE", None)
            fake_orca = _fake_orca(root / "orca_bin")
            fake_xtb = _fake_program(root / "xtb_bin", "xtb")
            fake_crest = _fake_program(root / "crest_bin", "crest")
            (root / "in.xyz").write_text(WATER_XYZ)
            water = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"
            base = ["--root", str(root), "--liveness", "process", "--no-cache"]

            def run(name, *extra):
                return run_chemchi([*base, "run", name, "--local", "--settle", "0.5",
                                 "--no-focus", *extra])

            def pid_of(text):
                first = text.splitlines()[0] if text else ""
                return (int(first.split("pid ", 1)[1].split(",", 1)[0])
                        if "pid " in first else 0)

            def orca_job(name):
                d = root / name
                d.mkdir()
                (d / "job.inp").write_text("# FAKE_DONE\n! B97-3c Opt\n* xyz 0 1\n"
                                           + water + "*\n")

            env_path = root / ".chemchi.env"
            env_path.write_text("# the project's xtb wrapper\n"
                                "XTBEXE=/opt/wrap/xtb\nOMP_STACKSIZE=9G\n")

            orca_job("a")
            code, out, err = run("a", "--orca", str(fake_orca))
            a_out = (root / "a" / "job.out").read_text()
            check("a variable set only in <root>/.chemchi.env reaches the ORCA job",
                  code == 0 and "ENV XTBEXE=/opt/wrap/xtb" in a_out,
                  f"{code} {out!r} {err!r} {a_out!r}")

            orca_job("b")
            os.environ["XTBEXE"] = "/proc/xtb"
            try:
                code, out, err = run("b", "--orca", str(fake_orca))
            finally:
                os.environ.pop("XTBEXE", None)
            b_out = (root / "b" / "job.out").read_text()
            check("the process environment wins over the file on a clash",
                  code == 0 and "ENV XTBEXE=/proc/xtb" in b_out
                  and "ENV XTBEXE=/opt/wrap/xtb" not in b_out,
                  f"{code} {out!r} {err!r} {b_out!r}")

            other = root / "other.env"
            other.write_text("XTBEXE=/other/xtb\n")
            orca_job("c")
            code, out, err = run("c", "--orca", str(fake_orca), "--env-file", str(other))
            c_out = (root / "c" / "job.out").read_text()
            check("--env-file selects another file, and the root's is not read",
                  code == 0 and "ENV XTBEXE=/other/xtb" in c_out
                  and "/opt/wrap/xtb" not in c_out,
                  f"{code} {out!r} {err!r} {c_out!r}")

            xd = root / "xjob"
            xd.mkdir()
            (xd / "job.xyz").write_text(WATER_XYZ)
            (xd / "job.xtb").write_text("# test\nxtb job.xyz --opt\n")
            code, out, err = run("xjob", "--xtb", str(fake_xtb))
            started.append(pid_of(out))
            x_out = (xd / "job.out").read_text()
            check("the same file reaches an xtb job, and OMP_STACKSIZE from it is "
                  "not overwritten by the 4G default",
                  code == 0 and "ENV XTBEXE=/opt/wrap/xtb" in x_out
                  and "ENV OMP_STACKSIZE=9G" in x_out,
                  f"{code} {out!r} {err!r} {x_out!r}")

            run_chemchi([*base, "new", str(root / "in.xyz"), "--charge", "0", "--mult", "1",
                      "--draft", str(root / "src"), "--no-focus"])
            run_chemchi([*base, "derive", "src", "--crest", "ancopt", "--method", "gfnff",
                      "--threads", "2", "--draft", str(root / "cjob"), "--no-focus"])
            code, out, err = run("cjob", "--crest", str(fake_crest))
            started.append(pid_of(out))
            cj_out = (root / "cjob" / "job.out").read_text()
            check("and a CREST job",
                  code == 0 and "ENV XTBEXE=/opt/wrap/xtb" in cj_out,
                  f"{code} {out!r} {err!r} {cj_out!r}")

            env_path.unlink()
            orca_job("d")
            code, out, err = run("d", "--orca", str(fake_orca))
            d_out = (root / "d" / "job.out").read_text()
            check("a missing file is not an error and sets nothing",
                  code == 0 and "ENV XTBEXE=None" in d_out,
                  f"{code} {out!r} {err!r} {d_out!r}")

            env_path.write_text("GOOD=1\nthis is not KEY=VALUE\n")
            orca_job("f")
            code, out, err = run("f", "--orca", str(fake_orca))
            check("a malformed line is refused with its number, and nothing runs",
                  code == 2 and "line 2" in err
                  and not (root / "f" / "job.out").exists(),
                  f"{code} {out!r} {err!r}")

            env_path.write_text("# comment\nXTBEXE=/opt/wrap/xtb\nOMP_STACKSIZE=9G\n")
            orca_job("g")
            code, out, err = run("g", "--orca", str(fake_orca), "--dry-run")
            check("--dry-run names the file used and the keys it sets, and starts nothing",
                  code == 0
                  and f"env file: {env_path} (keys: XTBEXE, OMP_STACKSIZE)" in out
                  and "would start: " in out
                  and not (root / "g" / "job.out").exists(),
                  f"{code} {out!r} {err!r}")

            code, doc, err = run_json([*base, "run", "g", "--local", "--settle", "0.5",
                                    "--no-focus", "--orca", str(fake_orca), "--dry-run"])
            check("--json --dry-run carries the file and its keys",
                  code == 0 and doc is not None
                  and doc.get("env_file") == str(env_path)
                  and doc.get("env_keys") == ["XTBEXE", "OMP_STACKSIZE"],
                  f"{code} {doc} {err}")

            env_path.unlink()
            orca_job("h")
            code, out, err = run("h", "--orca", str(fake_orca), "--dry-run")
            check("with no file, --dry-run names none",
                  code == 0 and "env file: none" in out,
                  f"{code} {out!r} {err!r}")

            code, out, err = run("h", "--orca", str(fake_orca), "--dry-run",
                                 "--env-file", str(root / "nope.env"))
            check("a missing --env-file is silent, and --dry-run names the file looked for",
                  code == 0 and f"env file: none (looked for {root / 'nope.env'})" in out,
                  f"{code} {out!r} {err!r}")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            still = [p for p in started if p and runner.alive(p)]
            if still:
                runner.stop_tree(still, 1.0)


def test_run_starts_a_charged_tautomerize_and_carries_the_warning():
    print("\nrun: a tautomerize at charge -1 is not refused, and its answer carries the warning")
    import tempfile
    from pathlib import Path

    from chemchi.core import runner

    started = []
    with tempfile.TemporaryDirectory(prefix="chemchi_cli_charged_taut_") as tmp:
        root = Path(tmp)
        fake = _fake_program(root / "crest_bin", "crest")
        job = root / "anion"
        job.mkdir()
        (job / "job.xyz").write_text(ACETATE_XYZ)
        (job / "job.toml").write_text(acetate_toml() + "# FAKE_DONE\n")
        base = ["--root", str(root), "--liveness", "process", "--no-cache"]
        try:
            code, doc, err = run_json([*base, "run", "anion", "--crest", str(fake),
                                       "--settle", "0.5", "--no-focus"])
            started.append((doc or {}).get("pid") or 0)
            codes = [w["code"] for w in (doc or {}).get("warnings", [])]
            check("run --json starts the job and its warnings hold crest_charged_tautomerize",
                  code == 0 and doc is not None and "crest_charged_tautomerize" in codes
                  and (job / "job.out").is_file(),
                  f"{code} {doc} {err!r}")
        finally:
            still = [p for p in started if p and runner.alive(p)]
            if still:
                runner.stop_tree(still, 1.0)


def test_show_says_whether_the_run_had_xtbexe():  # noqa: PLR0915
    print("\nshow reads a run's own XTBEXE fact from the output, or falls back to the next run's")
    import tempfile
    from pathlib import Path

    saved = os.environ.get("XTBEXE")
    xtb_inp = "! XTB Opt\n* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n"
    other_inp = ("! B97-3c Opt\n* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\n"
                 "H -0.24 0.93 0.0\n*\n")
    header = ("CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
              "  O  0.000000  0.000000  0.000000\n  H  0.960000  0.000000  0.000000\n"
              "  H -0.240000  0.930000  0.000000\n")
    done = "                             ****ORCA TERMINATED NORMALLY****\n"
    set_line = "Environment variable XTBEXE for xtb has been set!\n"
    banner = ("   * xtb version 6.7.1 (edcfbbe) compiled by gfortran\n"
              "          program call               : /opt/xtb/otool_xtb job_XTB.xyz --grad\n")

    with tempfile.TemporaryDirectory(prefix="chemchi_show_xtbexe_") as tmp:
        root = Path(tmp)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        def job(name, output, inp=xtb_inp):
            d = root / name
            d.mkdir()
            (d / "job.inp").write_text(inp)
            if output is not None:
                (d / "job.out").write_text(output)
            return d

        try:
            # The caller's environment and the root's own file both say the
            # next run would use a wrapper; the output says what THIS run did.
            os.environ["XTBEXE"] = "/proc/wrap/xtb"
            (root / ".chemchi.env").write_text("XTBEXE=/file/wrap/xtb\n")

            job("ran_with", header + set_line + done)
            code, out, err = run_chemchi([*argv, "show", "ran_with"])
            check("an output with ORCA's line says the run had XTBEXE set, "
                  "whatever the caller and the file say",
                  code == 0 and "external xtb  this run had XTBEXE set" in out
                  and "XTBEXE=" not in out and "XTBEXE unset" not in out,
                  f"{code} {out!r} {err!r}")
            code, doc, err = run_json([*argv, "show", "ran_with"])
            check("show --json carries xtbexe_set true beside the unchanged external_xtb",
                  code == 0 and doc["job"]["xtbexe_set"] is True
                  and doc.get("external_xtb") == {"value": "/proc/wrap/xtb",
                                                  "source": "process"},
                  f"{code} {doc} {err}")

            job("own_xtb", header + banner + done)
            code, out, err = run_chemchi([*argv, "show", "own_xtb"])
            check("a call with no such line says the run used ORCA's own xtb",
                  code == 0 and "external xtb  this run used ORCA's own xtb" in out,
                  f"{code} {out!r} {err!r}")
            code, doc, err = run_json([*argv, "show", "own_xtb"])
            check("show --json carries xtbexe_set false, external_xtb still the coming run's",
                  code == 0 and doc["job"]["xtbexe_set"] is False
                  and doc.get("external_xtb") == {"value": "/proc/wrap/xtb",
                                                  "source": "process"},
                  f"{code} {doc} {err}")

            job("no_output", None)
            code, out, err = run_chemchi([*argv, "show", "no_output"])
            check("a job with no output prints the coming run's binary, as before",
                  code == 0 and "external xtb  XTBEXE=/proc/wrap/xtb" in out,
                  f"{code} {out!r} {err!r}")
            code, doc, err = run_json([*argv, "show", "no_output"])
            check("and its xtbexe_set is null",
                  code == 0 and doc["job"]["xtbexe_set"] is None, f"{code} {doc} {err}")

            job("before_call", header)
            code, out, err = run_chemchi([*argv, "show", "before_call"])
            check("an output that has not reached the call prints the coming run's binary",
                  code == 0 and "external xtb  XTBEXE=/proc/wrap/xtb" in out,
                  f"{code} {out!r} {err!r}")
            code, doc, err = run_json([*argv, "show", "before_call"])
            check("and its xtbexe_set is null too",
                  code == 0 and doc["job"]["xtbexe_set"] is None, f"{code} {doc} {err}")

            job("plain", header + done, inp=other_inp)
            code, out, err = run_chemchi([*argv, "show", "plain"])
            code2, doc2, err2 = run_json([*argv, "show", "plain"])
            check("an ORCA job that calls no xtb prints no line and its key is null",
                  code == 0 and "external xtb" not in out and doc2 is not None
                  and "external_xtb" not in doc2 and doc2["job"]["xtbexe_set"] is None,
                  f"{code} {out!r} {err!r} | {code2} {doc2} {err2}")
        finally:
            if saved is None:
                os.environ.pop("XTBEXE", None)
            else:
                os.environ["XTBEXE"] = saved


def test_run_with_an_env_file_is_reported_by_show():
    print("\na run's own XTBEXE reaches show, ls and wait through the output")
    import tempfile
    from pathlib import Path

    saved = os.environ.get("XTBEXE")
    water = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"
    with tempfile.TemporaryDirectory(prefix="chemchi_run_xtbexe_") as tmp:
        root = Path(tmp)
        try:
            os.environ.pop("XTBEXE", None)
            os.environ["XDG_STATE_HOME"] = str(root / "state")
            fake_orca = _fake_orca(root / "orca_bin")
            base = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

            def make(name):
                d = root / name
                d.mkdir()
                (d / "job.inp").write_text("# FAKE_DONE\n! XTB Opt\n* xyz 0 1\n"
                                           + water + "*\n")
                return d

            def run(name):
                return run_chemchi([*base, "run", name, "--local", "--settle", "0.5",
                                 "--no-focus", "--orca", str(fake_orca)])

            env_path = root / ".chemchi.env"
            env_path.write_text(f"XTBEXE={root / 'wrap_xtb'}\n")
            make("with_env")
            code, out, err = run("with_env")
            gcode, gout, gerr = run_chemchi([*base, "show", "with_env"])
            check("a run with an env file's XTBEXE, then show: this run had XTBEXE set",
                  code == 0 and gcode == 0
                  and "external xtb  this run had XTBEXE set" in gout,
                  f"{code} {out!r} {err!r} | {gcode} {gout!r} {gerr!r}")
            lcode, doc, lerr = run_json([*base, "ls"])
            wcode, wdoc, werr = run_json([*base, "wait", "with_env", "--until", "finished"])
            check("ls --json and wait --json carry the key for the job",
                  lcode == 0 and wcode == 0
                  and {j["label"]: j["xtbexe_set"] for j in doc["jobs"]} == {"with_env": True}
                  and [j["xtbexe_set"] for j in wdoc["jobs"]] == [True],
                  f"{lcode} {doc} {lerr} | {wcode} {wdoc} {werr}")

            env_path.unlink()
            make("without_env")
            code, out, err = run("without_env")
            gcode, gout, gerr = run_chemchi([*base, "show", "without_env"])
            check("a run with no XTBEXE anywhere, then show: this run used ORCA's own xtb",
                  code == 0 and gcode == 0
                  and "external xtb  this run used ORCA's own xtb" in gout,
                  f"{code} {out!r} {err!r} | {gcode} {gout!r} {gerr!r}")
            gcode, doc, gerr = run_json([*base, "show", "without_env"])
            check("and --json says false for it",
                  gcode == 0 and doc["job"]["xtbexe_set"] is False,
                  f"{gcode} {doc} {gerr}")
        finally:
            if saved is None:
                os.environ.pop("XTBEXE", None)
            else:
                os.environ["XTBEXE"] = saved


def test_a_launched_job_with_a_dead_pid_is_stopped():
    print("\nliveness: a run's recorded pid decides when the probe cannot")
    import socket
    import tempfile
    from pathlib import Path

    from chemchi.core import runner

    with tempfile.TemporaryDirectory(prefix="chemchi_pidfile_") as tmp:
        d = Path(tmp)
        (d / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\nH 0 0 0\n*\n")
        (d / "job.out").write_text("CARTESIAN COORDINATES (ANGSTROEM)\n")
        pidfile = d / f"job{runner.PIDFILE_SUFFIX}"
        host = socket.gethostname()

        gone = subprocess.Popen([sys.executable, "-c", "pass"], env=child_environment())
        gone.wait()
        dead = gone.pid

        def show():
            return run_json(["--root", str(d), "--liveness", "mtime", "--quiet-after", "999999",
                          "--no-cache", "show", str(d)])[1]["job"]

        pidfile.write_text(f"{dead} {host} 0\n")
        job = show()
        check("a recorded pid that is gone reads stopped, with the stopped flag",
              job["status"] == "stopped"
              and "stopped" in [f["code"] for f in job["attention"]], f"{job}")
        check("and show names the pidfile as the source",
              job["liveness_source"] == "pidfile", f"{job}")

        runner.write_pidfile(d, "job", os.getpid())
        job = show()
        check("a live recorded pid with its real start time is not stopped",
              job["status"] != "stopped", f"{job}")

        pidfile.write_text(f"{os.getpid()} {host} 1\n")
        job = show()
        check("an alive pid whose start time differs was reused: stopped",
              job["status"] == "stopped", f"{job}")

        pidfile.write_text(f"{dead} other-host.invalid 0\n")
        job = show()
        check("a pidfile from another host is ignored",
              job["status"] == "running" and job["liveness_source"] == "mtime", f"{job}")


def test_stop_ends_the_whole_run():
    print("\nstop: ends the job's whole tree, gently first, and nothing else")
    import tempfile
    from pathlib import Path

    from chemchi.core import runner

    started = []
    with tempfile.TemporaryDirectory(prefix="chemchi_cli_stop_") as tmp:
        root = Path(tmp)
        try:
            fake = _fake_orca(root / "orca_bin")
            water = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"

            def draft(name, first=""):
                d = root / name
                d.mkdir()
                (d / "job.inp").write_text(
                    first + "! B97-3c Opt\n* xyz 0 1\n" + water + "*\n")
                return d

            draft("water")
            draft("stubborn", first="# FAKE_STUBBORN\n")
            base = ["--root", str(root), "--liveness", "process", "--no-cache"]

            def run(*argv):
                return run_chemchi([*base, "run", *argv, "--orca", str(fake),
                                 "--settle", "0.5", "--local"])

            def pid_of(text):
                first = text.splitlines()[0] if text else ""
                return int(first.split("pid ", 1)[1].split(",", 1)[0]) if "pid " in first else 0

            code, out, err = run("water")
            pid = pid_of(out)
            started.append(pid)
            children = runner.descendants(pid)
            code2, out2, err2 = run_chemchi([*base, "stop", "water", "--grace", "2"])
            check("stop water takes the driver and its sleep child and says so",
                  code == 0 and code2 == 0
                  and (out2.splitlines() or [""])[0].startswith(
                      "stopped water: SIGTERM to 2 processes (")
                  and len(children) == 1
                  and not runner.alive(pid) and not runner.alive(children[0]),
                  f"{code} {out!r} {err!r} | {code2} {out2!r} {err2!r} children={children}")

            code, out, err = run_chemchi([*base, "stop", "water"])
            check("a second stop says there is no ORCA of that job running",
                  code == 2 and "water is not running: no ORCA in" in err
                  and "names job.inp" in err,
                  f"{code} {out!r} {err!r}")

            code, out, err = run("stubborn")
            pid = pid_of(out)
            started.append(pid)
            code2, doc, err2 = run_json([*base, "stop", "stubborn", "--grace", "0.5"])
            doc = doc or {}
            terminated = doc.get("terminated") or []
            killed = doc.get("killed") or []
            check("stop --json reports what SIGTERM ended and what needed SIGKILL",
                  code == 0 and code2 == 0 and len(terminated) == 2 and len(killed) == 2
                  and not any(runner.alive(p) for p in terminated),
                  f"{code} {out!r} {err!r} | {code2} {doc} {err2!r}")

            body = skill_body()
            check("the skill names run and stop, and no longer forbids stopping "
                  "on your own initiative",
                  "`chemchi run`" in body and "`chemchi stop`" in body
                  and "Never kill, signal, edit or resubmit a running job on your own initiative."
                  not in body,
                  f"run={'`chemchi run`' in body} stop={'`chemchi stop`' in body}")
        finally:
            still = [p for p in started if p and runner.alive(p)]
            if still:
                runner.stop_tree(still, 1.0)


def test_clean_removes_only_scratch():
    print("\nclean --scratch: the job's own scratch, dry-run first, --yes to delete")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory(prefix="chemchi_clean_") as tmp:
        d = Path(tmp)
        (d / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\nH 0 0 0\n*\n")
        (d / "job.out").write_text(DONE + "\n")
        names = ("job.hess", "job.gbw", "job_D00001.gbw", "job_D00001.cosmo",
                 "job_extra.tmp", "other_D00001.gbw")
        for name in names:
            (d / name).write_text("")
        argv = ["--root", str(d), "--liveness", "mtime", "--no-cache", "clean", str(d)]

        code, out, err = run_chemchi([*argv, "--scratch", "--dry-run"])
        check("--dry-run names the three scratch files and removes nothing",
              code == 0 and "would remove 3 file(s)" in out
              and all((d / name).exists() for name in ("job.inp", "job.out", *names)),
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([*argv, "--scratch"])
        check("without --yes it exits 2 and removes nothing",
              code == 2 and "refusing to delete without --yes" in err
              and all((d / name).exists() for name in ("job.inp", "job.out", *names)),
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([*argv, "--scratch", "--yes"])
        check("--yes removes exactly the three scratch files",
              code == 0 and "removed 3 file(s)" in out
              and not any((d / name).exists()
                          for name in ("job_D00001.gbw", "job_D00001.cosmo", "job_extra.tmp")),
              f"{code} {out!r} {err!r}")

        check("the input, output, Hessian, final gbw and the other job's file stay",
              all((d / name).is_file()
                  for name in ("job.inp", "job.out", "job.hess", "job.gbw", "other_D00001.gbw")),
              f"{sorted(p.name for p in d.iterdir())}")

    with _Tree() as t:
        scratch = t.root / "scan_running" / "job_D00001.gbw"
        scratch.write_text("")
        code, out, err = t.run("clean", "scan_running", "--scratch", "--yes")
        check("a job the probe calls alive is refused and its scratch stays",
              code == 2 and "is running" in err and scratch.is_file(),
              f"{code} {out!r} {err!r}")


def test_clean_leaves_a_sibling_jobs_files():
    print("\nclean --scratch never claims a sibling job's files, even a stem that extends this one")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "d"
        d.mkdir()
        inp = "! B97-3c Opt\n* xyz 0 1\nH 0 0 0\n*\n"
        (d / "opt.inp").write_text(inp)
        (d / "opt_ts.inp").write_text(inp)
        (d / "opt.out").write_text(DONE + "\n")
        (d / "opt_ts.out").write_text(DONE + "\n")
        for name in ("opt_D00001.gbw", "opt_ts.gbw", "opt_ts.tmp", "opt_ts_D00001.gbw"):
            (d / name).write_text("")
        base = ["--root", tmp, "--liveness", "mtime", "--no-cache"]

        code, doc, err = run_json([*base, "clean", str(d / "opt.inp"), "--scratch", "--dry-run"])
        check("cleaning opt lists only opt's own scratch",
              code == 0 and doc is not None and doc["files"] == ["opt_D00001.gbw"],
              f"{code} {doc} {err}")

        code, doc, err = run_json([*base, "clean", str(d / "opt_ts.inp"), "--scratch", "--dry-run"])
        check("cleaning opt_ts still claims its own scratch, not opt's",
              code == 0 and doc is not None
              and doc["files"] == ["opt_ts.tmp", "opt_ts_D00001.gbw"],
              f"{code} {doc} {err}")

        code, out, err = run_chemchi([*base, "clean", str(d / "opt.inp"), "--scratch", "--yes"])
        check("--yes removes opt's scratch and leaves every other file alone",
              code == 0 and not (d / "opt_D00001.gbw").exists()
              and all((d / name).is_file() for name in
                      ("opt_ts.gbw", "opt_ts.tmp", "opt_ts_D00001.gbw", "opt.inp", "opt_ts.inp")),
              f"{code} {out!r} {err!r} {sorted(p.name for p in d.iterdir())}")


def test_slurm_names_what_the_login_node_cannot_see():  # noqa: PLR0915
    print("\nSLURM: squeue's view of a job, and the fallbacks when it has none")
    import stat
    import time as _time
    from chemchi.core import liveness

    def reset():
        liveness.SlurmProbe._cache = None
        liveness.SlurmProbe._dirs_cache = {}
        liveness.SlurmProbe._warned = False

    with _Tree() as t:
        bin_dir = t.root.parent / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "squeue"
        fake.write_text('#!/bin/sh\ncat "$FAKE_SQUEUE_OUT"\nexit "${FAKE_SQUEUE_EXIT:-0}"\n')
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        unfinished = _opt(2, [-5.0, -5.1], converged=False)
        for rel in ("batch/sub", "multi/a", "multi/b", "lonely"):
            d = t.root / rel
            d.mkdir(parents=True)
            (d / "job.inp").write_text(_OPT_FREQ)
            (d / "job.out").write_text(unfinished)
        canned = t.root.parent / "squeue.out"
        canned.write_text("\n".join([
            f"101|PENDING|{t.dirs['not_yet']}|N/A",
            f"102|RUNNING|{t.dirs['scan_running']}|2026-09-28T10:00:00",
            f"103|RUNNING|{t.root / 'batch'}|2026-09-28T10:00:00",
            f"104|RUNNING|{t.root / 'multi'}|2026-09-28T10:00:00",
            "this line is garbage",
            f"105|COMPLETED|{t.dirs['opt_done']}|2026-09-28T09:00:00",
        ]) + "\n")
        saved = {k: os.environ.get(k) for k in ("PATH", "FAKE_SQUEUE_OUT", "FAKE_SQUEUE_EXIT")}
        os.environ["PATH"] = f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"
        os.environ["FAKE_SQUEUE_OUT"] = str(canned)
        slurm = ["--root", str(t.root), "--liveness", "slurm"]
        try:
            reset()
            check("auto picks slurm when squeue is on PATH", liveness.make_probe("auto").name == "slurm")

            def status(name, argv=slurm):
                code, doc, err = run_json([*argv, "show", name])
                return (doc or {}).get("job", {}), err

            job, _ = status("not_yet")
            check("PENDING is queued, with the SLURM job id", job.get("status") == "queued"
                  and job.get("sched_id") == "101", f"{job.get('status')} {job.get('sched_id')}")
            job, _ = status("scan_running")
            check("RUNNING at the job's own directory is running", job.get("status") == "running"
                  and job.get("sched_id") == "102" and job.get("liveness_source") == "slurm")
            job, _ = status("batch/sub")
            check("a working directory above exactly one unfinished job matches it",
                  job.get("status") == "running" and job.get("sched_id") == "103", f"{job}")
            job, _ = status("multi/a")
            code, out, err = run_chemchi([*slurm, "show", "multi/a"])
            check("above two unfinished jobs it matches neither, and says why",
                  job.get("sched_id") is None and job.get("liveness_source") == "mtime"
                  and "squeue workdir ambiguous" in out, out)
            check("which, output being fresh, is not called stopped", job.get("status") == "running")
            job, _ = status("lonely")
            check("a job squeue does not mention, fresh, is not declared dead", job.get("status") == "running")
            old = _time.time() - 7200
            os.utime(t.root / "lonely" / "job.out", (old, old))
            reset()
            job, _ = status("lonely")
            check("and, silent past --quiet-after, is stopped", job.get("status") == "stopped", f"{job}")
            job, _ = status("scan_running", ["--root", str(t.root), "--liveness", "process"])
            check("--liveness process ignores squeue", job.get("status") == "stopped" and job.get("sched_id") is None)
            # A machine with SLURM installed can still run ORCA by hand: the
            # local process table answers for what squeue does not mention.
            real = liveness._orca_entries
            liveness._orca_entries = lambda: [
                ("orca", (t.root / "lonely").resolve(), _time.time() - 60, ["orca", "job.inp"])]
            try:
                reset()
                job, _ = status("lonely")
                check("in slurm mode a local ORCA process still counts, quiet or not",
                      job.get("status") == "running" and job.get("liveness_source") == "process", f"{job}")
            finally:
                liveness._orca_entries = real

            reset()
            os.environ["FAKE_SQUEUE_EXIT"] = "1"
            code, out, err = run_chemchi([*slurm, "ls"])
            code2, out2, err2 = run_chemchi([*slurm, "show", "scan_running"])
            check("squeue failing does not crash, and says so once",
                  code in (0, 1) and err.count("squeue failed") == 1 and "squeue failed" not in err2, err + err2)
            check("the fallback reads the output's age", "running" in out2.split("\n")[5], out2)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            reset()


def test_squeue_lines_parse():
    print("\nsqueue's lines parse, and garbage is skipped")
    from pathlib import Path
    from chemchi.core.liveness import parse_squeue
    rows = parse_squeue("1|RUNNING|/w|2026-09-28T10:00:00\n2|PENDING|/v|N/A\nnope\n3|x|relative|N/A\n")
    check("two good lines, two skipped", [(r[0], r[1], r[2]) for r in rows]
          == [("1", "RUNNING", Path("/w").resolve()), ("2", "PENDING", Path("/v").resolve())], f"{rows}")
    check("a start time is read, N/A is None", rows[0][3] is not None and rows[1][3] is None)


def test_liveness_names_the_job_not_only_the_directory():
    print("\nliveness names the job, not only the directory, and chemchi is not ORCA")
    import json
    import shutil
    import tempfile
    from pathlib import Path
    from chemchi.core.liveness import is_orca_process
    from chemchi.core.runner import input_stem

    check("only the driver and its modules count as ORCA",
          is_orca_process("orca") and is_orca_process("orca_scf_mpi")
          and not is_orca_process("chemchi") and not is_orca_process("orcabox"))
    check("the driver's first input file names the job it runs",
          input_stem(["./orca", "-f", "opt.inp", ""]) == "opt"
          and input_stem(["/x/orca", "/a/b/job.inp"]) == "job"
          and input_stem(["orca_scf_mpi", "job.scfinp", "job"]) is None)

    inp = "! B97-3c Opt\n* xyz 0 1\nH 0 0 0\n*\n"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        j = root / "j"
        j.mkdir()
        for stem in ("opt", "freq", "old"):
            (j / f"{stem}.inp").write_text(inp)
        for stem in ("opt", "old"):
            (j / f"{stem}.out").write_text("partial output\n")
        # A copy of tail is an `orca` driver that names opt.inp and stays
        # up: the same argument vector `orca opt.inp` has.
        fake = j / "orca"
        shutil.copy("/bin/tail", fake)
        os.chmod(fake, 0o755)
        proc = subprocess.Popen([str(fake), "-f", "opt.inp"], cwd=j,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=child_environment())
        try:
            _code, doc, err = run_json(["--root", str(root), "--liveness", "process",
                                     "--no-cache", "ls"])
            status = {r["label"]: r["status"] for r in (doc or {}).get("jobs", [])}
            check("the driver's own job is running", status.get("j/opt") == "running", f"{status} {err}")
            check("a job the driver does not name is not running",
                  status.get("j/freq") == "not run", f"{status}")
            check("a stopped sibling stays stopped", status.get("j/old") == "stopped", f"{status}")
        finally:
            proc.kill()
            proc.wait()

    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as cache:
        d = Path(tmp)
        (d / "job.inp").write_text(inp)
        (d / "job.out").write_text("partial output\n")
        # Run the console script FROM the job directory: its own `comm` is
        # `chemchi`, which is not an ORCA process.
        done = subprocess.run(
            [str(Path(sys.executable).with_name("chemchi")), "--liveness", "process",
             "--no-cache", "ls", "--json"],
            cwd=d, capture_output=True, text=True, timeout=60,
            env={**os.environ, "XDG_CACHE_HOME": cache, "HERDR_ENV": "0"})
        jobs = json.loads(done.stdout)["jobs"] if done.stdout else []
        check("chemchi does not count itself as the job's ORCA process",
              len(jobs) == 1 and jobs[0]["status"] == "stopped",
              f"{done.returncode} {done.stdout[:200]} {done.stderr[:200]}")


def test_a_run_says_how_it_stands():  # noqa: PLR0915
    print("\nan xtb or CREST run's status, flags and geometry come from its own files")
    import tempfile
    import time
    from pathlib import Path
    from chemchi.core.discovery import JobRef
    from chemchi.core.job import Job
    from chemchi.core.liveness import Liveness
    from chemchi.core.status import Status

    def refresh(directory, stem, program, log, liveness):
        job = Job.from_ref(JobRef(directory, stem, "x", program, log), directory)
        job.refresh(liveness, now=time.time(), quiet_after=1800)
        return job

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "xtb.out").write_text(XTB_OPT_LOG)
        (d / "mol.xyz").write_text(WATER_XYZ)
        (d / "xtbopt.xyz").write_text(WATER_XYZ)
        job = refresh(d, "xtb", "xtb", "xtb.out", Liveness(False, "process"))
        check("a finished xtb run is finished, with the geometry it wrote",
              job.status is Status.FINISHED
              and [f.code for f in job.flags] == ["minimum_imaginary"]
              and job.file_geometry is not None
              and job.file_geometry.source == "xtbopt.xyz",
              f"{job.status} {[f.code for f in job.flags]} {job.file_geometry}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "xtb.out").write_text(XTB_ERROR_LOG)
        job = refresh(d, "xtb", "xtb", "xtb.out", Liveness(False, "process"))
        check("a failed xtb run names xtb, not ORCA, in its first flag",
              job.status is Status.FAILED and job.flags
              and job.flags[0].message == "xtb error: [ERROR] Program stopped due to fatal error",
              f"{job.status} {[(f.code, f.message) for f in job.flags]}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "run.log").write_text(XTB_FAIL_LOG)
        job = refresh(d, "fast", "xtb", "run.log", Liveness(False, "process"))
        check("an xtb opt that hit MaxIter is finished, with its own flag message",
              job.status is Status.FINISHED
              and [f.to_dict() for f in job.flags] == [{
                  "code": "opt_not_converged",
                  "message": "optimization hit MaxIter (2) without converging"}],
              f"{job.status} {[f.to_dict() for f in job.flags]}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "crest.out").write_text(CREST_KILLED_LOG)
        (d / "crest_conformers.xyz").write_text(WATER_XYZ)
        os.utime(d / "crest_conformers.xyz", (time.time() - 100000, time.time() - 100000))
        job = refresh(d, "crest", "crest", "crest.out", Liveness(False, "process"))
        check("a killed CREST run is stopped, not failed",
              job.status is Status.STOPPED
              and [f.code for f in job.flags] == ["stopped"],
              f"{job.status} {[f.code for f in job.flags]}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "crest.out").write_text(CREST_DONE_LOG)
        (d / "crest_best.xyz").write_text(WATER_XYZ)
        job = refresh(d, "crest", "crest", "crest.out", Liveness(False, "process"))
        check("a finished CREST run is finished, with crest_best.xyz as its geometry",
              job.status is Status.FINISHED and [f.code for f in job.flags] == []
              and job.file_geometry is not None
              and job.file_geometry.source == "crest_best.xyz",
              f"{job.status} {[f.code for f in job.flags]} {job.file_geometry}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "xtbopt.xyz").write_text(WATER_XYZ)
        (d / ".xtboptok").write_text("")
        job = refresh(d, "xtb", "xtb", None, Liveness(False, "process"))
        gone = (job.status is Status.STOPPED
                and [f.code for f in job.flags] == ["stopped", "no_log"]
                and job.file_geometry is not None
                and job.file_geometry.source == "xtbopt.xyz")
        job.refresh(Liveness(None, "mtime"), now=time.time(), quiet_after=1800)
        check("a run with no log stands by its process and file ages, and says so",
              gone and job.status is Status.RUNNING
              and [f.code for f in job.flags] == ["no_log"],
              f"{gone} {job.status} {[f.code for f in job.flags]}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "run.sh").write_text(
            'cd "$(dirname "$0")"\n/opt/crest/crest mol.xyz --gfnff > crest.out 2>&1\n')
        (d / "mol.xyz").write_text(WATER_XYZ)
        job = refresh(d, "crest", "crest", None, Liveness(False, "process"))
        check("a launcher's run that never wrote a file is not run, with no flag",
              job.status is Status.NOT_RUN and job.flags == [],
              f"{job.status} {job.flags}")


def test_new_makes_a_job_from_a_structure_file():
    print("\nnew: a checked job from a structure file, charge and multiplicity given")
    import tempfile
    from pathlib import Path

    from chemchi.core.geometry import read_xyz

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        P = str(root / "water.xyz")
        (root / "water.xyz").write_text(WATER_XYZ)
        (root / "water.mol").write_text(WATER_MOL)
        (root / "notes.txt").write_text("not a structure\n")
        (root / "empty.xyz").write_text("")
        run = ["--root", str(root), "--liveness", "mtime", "--no-cache", "new"]

        w = root / "w"
        code, out, err = run_chemchi([*run, P, "--charge", "0", "--mult", "1",
                                   "--draft", str(w), "--no-focus"])
        check("exit 0 writes job.inp exactly and job.xyz with the same atoms",
              code == 0
              and (w / "job.inp").read_text()
              == f"# chemchi new: {P}\n! XTB Opt\n* xyzfile 0 1 job.xyz\n"
              and read_xyz(w / "job.xyz") == read_xyz(root / "water.xyz"),
              f"{code} {(out + err)!r}")

        check("stdout is the write line and the check summary",
              out.splitlines() == [
                  f"wrote job {root}/w: job.inp, job.xyz (3 atoms)",
                  "0 error(s), 0 warning(s) · 3 atoms, 10 electrons, charge 0, multiplicity 1"],
              repr(out))

        code, out, err = run_chemchi([*run, str(root / "water.mol"), "--charge", "0", "--mult", "1",
                                   "--draft", str(root / "m"), "--no-focus"])
        expected = read_xyz(root / "water.xyz")
        written = read_xyz(root / "m" / "job.xyz")
        check("a molfile's atoms reach the written xyz unchanged",
              code == 0 and written is not None
              and [a[0] for a in written] == [a[0] for a in expected]
              and all(abs(a[i] - b[i]) <= 1e-6
                      for a, b in zip(written, expected) for i in (1, 2, 3)),
              f"{code} {written} {err!r}")

        before = (w / "job.inp").read_text()
        code, out, err = run_chemchi([*run, P, "--charge", "0", "--mult", "1",
                                   "--draft", str(w), "--no-focus"])
        check("a second run into the same directory is refused and changes nothing",
              code == 2 and "exists: a draft never goes into an existing directory" in err
              and (w / "job.inp").read_text() == before,
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([*run, P, "--charge", "-1", "--mult", "2",
                                   "--keywords", "B97-3c Opt", "--stem", "water",
                                   "--draft", str(root / "a"), "--no-focus"])
        check("the charge, multiplicity, keywords and stem reach a/water.inp",
              code == 0
              and (root / "a" / "water.inp").read_text()
              == f"# chemchi new: {P}\n! B97-3c Opt\n* xyzfile -1 2 water.xyz\n",
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([*run, str(root / "notes.txt"), "--charge", "0", "--mult", "1",
                                   "--draft", str(root / "n"), "--no-focus"])
        suffix_refused = code == 2 and "chemchi new reads .xyz, .mol and .sdf files" in err
        code, out, err = run_chemchi([*run, str(root / "empty.xyz"), "--charge", "0", "--mult", "1",
                                   "--draft", str(root / "e"), "--no-focus"])
        check("a suffix that is not .xyz/.mol/.sdf and an empty xyz are refused",
              suffix_refused and code == 2 and "no atoms in" in err,
              f"{suffix_refused} {code} {(out + err)!r}")

        code, doc, err = run_json([*run, P, "--charge", "0", "--mult", "1",
                                "--draft", str(root / "j"), "--no-focus"])
        check("--json reports the source, the draft and a clean check",
              code == 0 and doc is not None
              and doc["draft"]["atoms"] == 3
              and doc["draft"]["check"]["errors"] == []
              and doc["draft"]["focus_queued"] is False
              and set(doc) == {"schema", "source", "draft"},
              f"{code} {doc} {err!r}")


def test_a_one_molecule_run_enumerates_acetaldehydes_keto_enol_shift():
    print("\n#331: one molecule enumerates its own reactions, and acetaldehyde's "
          "keto-enol shift is among them")
    import json
    import tempfile
    from pathlib import Path

    # Acetaldehyde's SMILES CC=O numbers C0 (methyl), C1 (carbonyl), O2, then
    # the methyl hydrogens H3-H5 and the aldehyde hydrogen H6. The keto-enol
    # shift breaks one methyl C-H and forms O-H with that same hydrogen.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _one_partner_draft(root, "CC=O")
        code, out, err = _propose_enumerate_one(root)
        path = root / "candidates.json"
        document = (json.loads(path.read_text()) if path.is_file() else None)
        check("the one-partner run exits 0 and writes candidates.json",
              failed[0] == 0 and code == 0 and document is not None,
              f"{failed} exit {code} {(out + err).strip()[:300]}")
        if document is None:
            return
        shifts = []
        for candidate in document["candidates"]:
            changes = _one_atom_shape(document, candidate)
            if len(changes) != 2:
                continue
            broken = [atoms for kind, atoms in changes if kind == "broken"]
            formed = [atoms for kind, atoms in changes if kind == "formed"]
            if (len(broken) == 1 and len(formed) == 1
                    and sorted(broken[0]) == [("C", 0), ("H", 3)]
                    and sorted(formed[0]) == [("H", 3), ("O", 2)]):
                shifts.append(candidate)
        check("one Candidate breaks a methyl C-H and forms O-H with the same H",
              len(shifts) == 1,
              f"{[(_one_atom_shape(document, c)) for c in document['candidates']]}")
        check("its product is the enol, C=C-OH",
              bool(shifts) and [product["smiles"] for product in shifts[0]["products"]]
              == ["[H]OC([H])=C([H])[H]"],
              f"{shifts[0]['products'] if shifts else None}")


def test_a_regionless_one_molecule_run_refuses_above_the_nonbond_bound():
    print("\n#331: a regionless one-molecule run above 1,000 non-bonds is refused "
          "with the exact count and --atoms; below it enumerates")
    import tempfile
    from pathlib import Path

    # C30H62 has 92 atoms and 91 bonds, so 92*91/2 - 91 = 4095 non-bonds.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _one_partner_draft(root, "C" * 30)
        code, out, err = _propose_enumerate_one(root)
        check("the big molecule's regionless run exits 2 with its exact count",
              failed[0] == 0 and code == 2 and "4095 non-bonds" in (out + err)
              and "--atoms" in (out + err),
              f"{failed} exit {code} {(out + err).strip()[:300]}")
        check("it writes no Candidates file", not (root / "candidates.json").exists(),
              "candidates.json was written")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _one_partner_draft(root, "CCO")
        code, out, err = _propose_enumerate_one(root)
        path = root / "candidates.json"
        check("a molecule below the bound enumerates",
              failed[0] == 0 and code == 0 and path.is_file(),
              f"{failed} exit {code} {(out + err).strip()[:300]}")


def test_a_one_molecule_run_refuses_a_job_that_states_no_charge():
    print("\n#331: a one-molecule run refuses a job whose input states no charge, "
          "naming it")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job = root / "partners" / "A"
        job.mkdir(parents=True)
        geometry = ("3\n\nO 0 0 0\nH 0.96 0 0\nH -0.24 0.93 0\n")
        (job / "job.xyz").write_text(geometry)
        (job / "xtbopt.xyz").write_text(geometry)
        (job / "job.xtb").write_text("$chrg 0\n$uhf 0\n")
        code, out, err = _propose_enumerate_one(root, "--atoms", "a0")
        check("exit 2 names the job and the missing charge",
              code == 2 and "partners/A" in (out + err)
              and "no charge" in (out + err),
              f"exit {code} {(out + err).strip()[:300]}")


def test_a_one_molecule_run_reads_a_multilayer_jobs_total_charge():
    print("\n#331: a multilayer job's charge is its total layer's")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _one_partner_draft(root, "[O-]C=O")
        inp = root / "partners" / "A" / "job.inp"
        text = inp.read_text()
        # The high-level region is neutral; the whole system is the formate
        # anion. The enumeration must read the total layer's -1.
        inp.write_text("%qmmm\n  Charge_Total -1\n  Mult_Total 1\nend\n"
                       + text.replace("* xyz -1 1", "* xyz 0 1"))
        code, out, err = _propose_enumerate_one(root, "--atoms", "a0", "a1", "a2")
        path = root / "candidates.json"
        document = (json.loads(path.read_text()) if path.is_file() else None)
        charges = ({sum(product["charge"] for product in candidate["products"])
                    for candidate in (document or {}).get("candidates", [])})
        check("the run enumerates at the total layer's charge",
              failed[0] == 0 and code == 0 and document is not None
              and charges == {-1},
              f"{failed} exit {code} {charges} {(out + err).strip()[:300]}")


def test_a_first_crest_search_without_consent_stops():
    print("\n#385: a first derive without --crest-ok stops, names the flag "
          "and its settings, and starts nothing")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_one_flexible(root)
        code, out, err = _crest_plan(root, folder)
        text = out + err
        check("the plan stops with one consent line naming --crest-ok A",
              code == 2 and "--crest-ok A" in text
              and "crest/A (16 atoms" in text and "gfn2/gfnff" in text
              and "solvent none" in text and "needs consent" in text,
              f"{code} {text[-400:]}")
        check("nothing is derived, started or written",
              not (folder / "crest").exists()
              and not (folder / "dock").exists(),
              f"{sorted(path.name for path in folder.iterdir())}")


def test_a_crest_search_outliving_a_chunk_is_waited_on_again():
    print("\n#387: a search that outlives one chunk is waited on again in the "
          "same plan call, one progress line per chunk, and the plan goes on")
    import tempfile
    import time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_one_flexible(root)
        _prepare_crest(root, "A", conformers=2)
        crest = _long_crest(root, 6)
        saved = exshared.CREST_CHUNK_S
        exshared.CREST_CHUNK_S = 0.5
        begin = time.monotonic()
        try:
            with _with_prepared_crest(root, root / "prepared"):
                code, out, err = _crest_plan(root, folder, "--crest-ok", "A",
                                             crest=crest)
        finally:
            exshared.CREST_CHUNK_S = saved
        elapsed = time.monotonic() - begin
        text = out + err
        progress = [line for line in err.splitlines() if "still running" in line]
        check("a search outliving a chunk is waited on again",
              code == 0 and len(progress) >= 2,
              f"{code} {elapsed:.1f}s {text[-600:]}")
        check("each progress line names the search and its chunk",
              all(line.startswith("crest/A: still running")
                  and "chunk " in line for line in progress),
              f"{progress}")
        check("the plan goes on once the search finishes",
              code == 0 and "crest/A: ran · 2 conformers" in out
              and (folder / "plan.json").is_file(),
              f"{code} {text[-600:]}")


def test_a_crest_search_that_dies_in_a_chunk_ends_the_wait():
    print("\n#387: a search that dies without normal termination ends the "
          "wait at once, with no further chunk, and the plan names it")
    import tempfile
    import time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_one_flexible(root)
        crest = _long_crest(root, 4, die=True, name="dying-chunk-crest")
        saved = exshared.CREST_CHUNK_S
        exshared.CREST_CHUNK_S = 2.0
        begin = time.monotonic()
        try:
            code, out, err = _crest_plan(root, folder, "--crest-ok", "A",
                                         crest=crest)
        finally:
            exshared.CREST_CHUNK_S = saved
        elapsed = time.monotonic() - begin
        text = out + err
        progress = [line for line in out.splitlines() if "still running" in line]
        check("the dead search ends the plan, named as CREST did not finish",
              code != 0 and "CREST did not finish" in text
              and "crest/a" in text.lower(),
              f"{code} {text[-600:]}")
        check("no chunk starts after the search died",
              progress == [] and elapsed < 30,
              f"{elapsed:.1f}s {progress} {text[-600:]}")
        check("no plan is invented for the dead search",
              not (folder / "plan.json").is_file(),
              f"{sorted(path.name for path in folder.iterdir())}")


def test_sigterm_during_a_one_molecule_conf_build_stops_the_member():
    print("\n#396: SIGTERM during a conf/ member's optimisation exits 130, "
          "stops the stand-in, and leaves no route.pid")
    import tempfile
    import time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = one_molecule_rigid_folder(root)
        started = root / "started"
        xtb = root / "slow-conf-xtb"
        xtb.write_text(
            f"#!{sys.executable}\n"
            "import ctypes, os, sys, time\n"
            "ctypes.CDLL(None).prctl(15, b'xtb', 0, 0, 0)\n"
            "if '--version' in sys.argv:\n"
            "    print('   * xtb version 6.7.0 (fake, slow conf)')\n"
            "    sys.exit(0)\n"
            "if '--opt' in sys.argv:\n"
            f"    open({str(started)!r}, 'a').write('x')\n"
            "    time.sleep(120)\n"
            "    sys.exit(0)\n"
            "sys.exit(0)\n")
        xtb.chmod(0o755)
        process = subprocess.Popen(
            [sys.executable, "-c",
             "import sys; from chemchi.cli import main; "
             "sys.exit(main(sys.argv[1:]))",
             "--root", str(root), "--liveness", "mtime", "--no-cache",
             "pot", "ts", str(folder), "--plan-only", "--xtb", str(xtb),
             "--cores", "1"],
            start_new_session=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, env=child_environment())
        try:
            deadline = time.time() + 60
            while time.time() < deadline and not started.is_file():
                time.sleep(0.2)
            time.sleep(1)
            process.terminate()
            out = process.communicate(timeout=40)[0]
            time.sleep(2)
            left = _procs_under(folder)
            check("the plan ended on SIGTERM at 130",
                  process.returncode == 130,
                  f"{process.returncode} {out[-300:]}")
            check("no stand-in optimisation is left", not left,
                  "\n".join(str(item) for item in left))
            check("it leaves no route.pid",
                  not (folder / "route.pid").is_file(),
                  f"{sorted(path.name for path in folder.iterdir())}")
        finally:
            _kill_under(folder)
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                pass


def test_the_run_cores_reach_the_starts_and_crest():
    print("\n#358, #431: --cores sets OMP_NUM_THREADS for CREST, and the starts' "
          "xtb runs split the cores between them")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = root / "reaction"
        (folder / "partners").mkdir(parents=True)
        for smiles, name in (("OCc1ccccc1", "partners/A"), ("C", "partners/B")):
            written = new_smiles_job(folder, smiles, name)
            assert written[0] == 0, (name, written)
        proposed = _propose_enumerate(folder, "--atoms", "a0", "b0",
                                      out="candidates.json")
        assert proposed[0] == 0, proposed
        document = json.loads((folder / "candidates.json").read_text())
        document["schema"] = 4
        document["solvent"] = "none"
        (folder / "candidates.json").write_text(json.dumps(document, indent=1))
        prepared = root / "prepared"
        crest = prepared / "crest" / "A"
        crest.mkdir(parents=True)
        geometry = (folder / "partners" / "A" / "job.xyz").read_text()
        (crest / "job.out").write_text(
            BENCH_CREST_LOG.replace("-12.51000", "-12.51000"))
        (crest / "crest_best.xyz").write_text(geometry)
        (crest / "crest_conformers.xyz").write_text(geometry * 3)
        env_log = root / "env.log"
        crest_bin = root / "route-crest"
        crest_bin.write_text(
            f"#!{sys.executable}\n"
            "import os, shutil, sys\n"
            "if '--version' in sys.argv:\n"
            "    print('Conformer-Rotamer Ensemble Sampling Tool')\n"
            "    print('        Version 3.0.2 (fake, route)')\n"
            "    sys.exit(0)\n"
            f"open({str(env_log)!r}, 'a').write("
            "'crest ' + str(os.environ.get(\"OMP_NUM_THREADS\")) + chr(10))\n"
            "prepared = os.environ.get('ROUTE_CREST_PREPARED')\n"
            "here = os.path.basename(os.getcwd())\n"
            "if prepared:\n"
            "    source = os.path.join(prepared, 'crest', here)\n"
            "    for name in os.listdir(source):\n"
            "        shutil.copy2(os.path.join(source, name), name)\n"
            "sys.exit(0)\n")
        crest_bin.chmod(0o755)
        xtb = root / "route-xtb"
        xtb.write_text(
            f"#!{sys.executable}\n"
            "import os, sys\n"
            "args = sys.argv[1:]\n"
            "if '--version' in args:\n"
            "    print('   * xtb version 6.7.1 (fake, route)')\n"
            "    sys.exit(0)\n"
            "if '--opt' in args:\n"
            f"    open({str(env_log)!r}, 'a').write("
            "'opt ' + str(os.environ.get(\"OMP_NUM_THREADS\")) + chr(10))\n"
            "    lines = open(args[0]).read().splitlines()\n"
            "    name = 'xtbopt.xyz' if 'hold.inp' in args else 'job.xtbopt.xyz'\n"
            "    open(name, 'w').write(lines[0] + chr(10) + 'energy: -20.0' + chr(10)\n"
            "        + chr(10).join(lines[2:2 + int(lines[0])]) + chr(10))\n"
            "    print(':: TOTAL ENERGY  -20.0000000000 Eh')\n"
            "    print('normal termination of xtb', flush=True)\n"
            "    sys.exit(0)\n"
            "sys.exit(0)\n")
        xtb.chmod(0o755)
        standins = bench_arm_standins(root)
        saved = {key: os.environ.get(key)
                 for key in ("ROUTE_CREST_PREPARED",)}
        os.environ["ROUTE_CREST_PREPARED"] = str(prepared)
        try:
            code, out, err = pot_step_route(root, folder, "--plan",
                                      "--solvent", "none",
                                      "--crest-ok", "A",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(crest_bin),
                                      "--cores", "4")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        seen = env_log.read_text().splitlines() if env_log.is_file() else []
        relaxations = [line for line in seen if line.startswith("opt ")]
        # The starts' stage on 4 cores: min(starts, 4) workers of
        # max(1, min(8, 4 // workers)) threads each (ADR 0074).
        split = max(1, min(8, 4 // max(1, min(len(relaxations), 4))))
        check("CREST runs at the core count and each start's relaxation at "
              "the stage's share of it",
              code == 0 and "crest 4" in seen and relaxations
              and all(line == f"opt {split}" for line in relaxations),
              f"{code} {seen} {(out + err)[-300:]}")


def test_a_candidate_whose_jobs_died_reads_job_failed():
    print("\n#358: a Candidate whose guesses all died reads job failed, not "
          "gate failed")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        for item in plan["grids"]:
            scan = folder / "scans" / exshared.scan_folder_name(item)
            scan.mkdir(parents=True, exist_ok=True)
            (scan / "grid.json").write_text("{}\n")
        active = folder / "scans" / name / "ts-active"
        active.mkdir(parents=True, exist_ok=True)
        (active / "job.out").write_text(
            "ORCA finished by error termination in SCF\n")
        code, status, err = run_json(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "pot", "status", str(folder)])
        rows = {row["rank"]: row["stage"] for row in status["candidates"]}
        check("a Candidate whose only guess died reads job failed",
              code == 0 and rows[1] == "job failed", f"{code} {rows}")


def test_sigterm_during_an_orca_job_stops_the_run():
    print("\n#358: SIGTERM during an OptTS job ends the command, writes the "
          "table and leaves no wait behind")
    import tempfile
    import time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["grids"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            marker = root / "orca-sleep.marker"
            env = {**child_environment(), "CHEMCHI_TEST_SLEEP": "1",
                   "CHEMCHI_TEST_SLEEP_MARKER": str(marker)}
            process = _start_route(root, folder, standins, xtb, env)
            job = folder / "scans" / name / "full" / "job.inp"
            deadline = time.time() + 120
            while time.time() < deadline and not (job.is_file()
                                                  and marker.is_file()):
                time.sleep(0.2)
            time.sleep(0.5)
            process.terminate()
            try:
                out = process.communicate(timeout=40)[0]
                stopped = True
            except subprocess.TimeoutExpired:
                stopped = False
                out = ""
            waits = _children_named(f"wait scans/{name}/full")
            deadline = time.time() + 3
            while waits and time.time() < deadline:
                time.sleep(0.2)
                waits = _children_named(f"wait scans/{name}/full")
        check("SIGTERM during an ORCA job ends the command within 40 s",
              stopped and process.returncode == 130,
              f"code {process.returncode} {out[-300:]}")
        check("the wait did not outlive it", not waits, f"{waits}")
        check("the stopped run wrote reactions.md",
              (folder / "reactions.md").is_file(), out[-300:])
        for line in waits:
            try:
                os.kill(int(line.split()[0]), signal.SIGKILL)
            except OSError:
                pass
        _stop_cleanup(process, folder)


def test_a_stop_signals_only_the_runs_children():
    print("\n#358: a stop signals only the run's own children, never a "
          "bystander named orca")
    import tempfile
    import time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["grids"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        bystander = _orca_bystander(root)
        try:
            with _route_env(root, folder, prepared, modes):
                marker = root / "orca-sleep.marker"
                env = {**child_environment(), "CHEMCHI_TEST_SLEEP": "1",
                       "CHEMCHI_TEST_SLEEP_MARKER": str(marker)}
                process = _start_route(root, folder, standins, xtb, env)
                job = folder / "scans" / name / "full" / "job.inp"
                deadline = time.time() + 120
                while time.time() < deadline and not (job.is_file()
                                                      and marker.is_file()):
                    time.sleep(0.2)
                time.sleep(0.5)
                process.terminate()
                try:
                    process.communicate(timeout=40)
                except subprocess.TimeoutExpired:
                    pass
            check("the bystander named orca is still alive",
                  bystander.poll() is None, f"return {bystander.poll()}")
            for line in _children_named(f"wait scans/{name}/full"):
                try:
                    os.kill(int(line.split()[0]), signal.SIGKILL)
                except OSError:
                    pass
        finally:
            try:
                process.kill()
            except Exception:  # already gone is fine
                pass
            bystander.kill()
            bystander.wait()
            _stop_cleanup(process, folder)


def test_ctrl_c_during_an_orca_job_stops_the_run():
    print("\n#358: Ctrl-C during an OptTS job starts no next stage and ends "
          "the command")
    import tempfile
    import time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        poses = [bench_pair_at(2.0), bench_pair_at(2.5)]
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=poses)
        names = [exshared.scan_folder_name(scan) for scan in plan["grids"]]
        modes = {name: "interior" for name in names}
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            marker = root / "orca-sleep.marker"
            env = {**child_environment(), "CHEMCHI_TEST_SLEEP": "1",
                   "CHEMCHI_TEST_SLEEP_MARKER": str(marker)}
            process = _start_route(root, folder, standins, xtb, env)
            deadline = time.time() + 120
            first = None
            while time.time() < deadline and first is None:
                if marker.is_file():
                    for name in sorted(names):
                        if (folder / "scans" / name / "full" /
                                "job.inp").is_file():
                            first = name
                            break
                time.sleep(0.2)
            time.sleep(0.5)
            os.killpg(process.pid, signal.SIGINT)
            time.sleep(25)
            started = sorted(str(path.parent.relative_to(folder))
                             for path in folder.glob("scans/*/*/job.inp"))
            running = process.poll() is None
            print("started after the signal:", started, "still running:", running)
        check("Ctrl-C starts no further ORCA job", len(started) == 1, str(started))
        check("Ctrl-C ends the command within 25 s", not running)
        _stop_cleanup(process, folder)


def test_ctrl_c_stops_the_queue():
    print("\n#367: Ctrl-C starts no further scan and writes the table")
    import tempfile
    import time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        poses = [bench_pair_at(2.0 + 0.1 * index) for index in range(4)]
        folder, _plan, standins, _xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=poses)
        with _route_env(root, folder, root / "prepared"):
            code, out, err = _route_plan_run(root, folder, standins, _xtb,
                                             "--starts", "4")
        plan = json.loads((folder / "plan.json").read_text())
        log = root / "scans.log"
        xtb = _sleepy_xtb(root, log)
        with _route_env(root, folder, root / "prepared"):
            process = _start_route(root, folder, standins, xtb, dict(os.environ))
            deadline = time.time() + 60
            while time.time() < deadline and not log.is_file():
                time.sleep(0.1)
            time.sleep(0.5)
            at_signal = len(log.read_text().splitlines())
            os.killpg(process.pid, signal.SIGINT)
            try:
                out = process.communicate(timeout=60)[0]
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                out = process.communicate()[0]
        total = len(log.read_text().splitlines())
        table = folder / "reactions.md"
        check("Ctrl-C starts no further scan", total == at_signal,
              f"{at_signal} at the signal, {total} in all of {len(plan['grids'])}")
        check("Ctrl-C writes the table as SIGTERM does", table.is_file(),
              out[-300:])
        _stop_cleanup(process, folder)


def test_sigterm_leaves_the_orca_job_running():
    print("\n#379: SIGTERM during a route job stops the job it started, and "
          "the next --ts reruns it")
    code, out, left, show, again, job_out = _stop_a_route_job(signal.SIGTERM)
    check("the command ended 130", code == 130, f"{code}")
    check("no ORCA job of the run is left running", not left, f"{left}")
    check("show reads the stopped job", "stopped" in show,
          show[:200])
    check("the next --ts reruns the job",
          again == 0 and "ORCA TERMINATED NORMALLY" in job_out,
          f"{again} {job_out[-200:]}")


def test_ctrl_c_stops_the_orca_job():
    print("\n#379: Ctrl-C during a route job stops the job it started too")
    code, out, left, show, again, job_out = _stop_a_route_job(signal.SIGINT)
    check("the command ended 130", code == 130, f"{code}")
    check("no ORCA job of the run is left running", not left, f"{left}")
    check("the next --ts reruns the job",
          again == 0 and "ORCA TERMINATED NORMALLY" in job_out,
          f"{again} {job_out[-200:]}")


def test_a_stop_leaves_a_docking_it_did_not_start():
    from pathlib import Path
    print("\n#380: a stop stops the docking this plan started, not one that "
          "was already running")
    import time

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _ = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}])
        standins = bench_arm_standins(root)
        marker = root / "sleep"
        marker.write_text("x")
        slow = _plan_slow_xtb(root, marker)
        _prepare_two_dock_jobs(root, folder)
        started = run_chemchi(["--root", str(root), "--liveness", "mtime",
                            "--no-cache", "run", str(folder / "dock/a2-b1"),
                            "--no-focus", "--xtb", str(slow)])
        time.sleep(2)
        alive_before = bool(_procs_under(folder / "dock/a2-b1"))
        process = _slow_plan(root, folder, standins, slow)
        try:
            time.sleep(8)
            process.terminate()
            out = process.communicate(timeout=40)[0]
            time.sleep(2)
            alive_after = bool(_procs_under(folder / "dock/a2-b1"))
            check("the docking running before the plan outlives the plan's "
                  "stop",
                  started[0] == 0 and alive_before and alive_after,
                  f"run {started[0]} {(started[1] + started[2])[:200]}; "
                  f"before {alive_before}, after {alive_after}; "
                  f"exit {process.returncode}; {out[-300:]}")
        finally:
            _kill_under(folder)
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                pass


def test_a_stopped_job_does_not_read_running():
    from pathlib import Path
    print("\n#380: after the run's stop, nothing is left and --status does "
          "not read running")
    import time

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["grids"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        try:
            with _route_env(root, folder, prepared, modes):
                marker = root / "orca-sleep.marker"
                env = {**child_environment(), "CHEMCHI_TEST_SLEEP": "1",
                       "CHEMCHI_TEST_SLEEP_MARKER": str(marker)}
                process = _start_route(root, folder, standins, xtb, env)
                job = folder / "scans" / name / "full" / "job.inp"
                deadline = time.time() + 120
                while time.time() < deadline and not (
                        job.is_file() and marker.is_file()):
                    time.sleep(0.2)
                time.sleep(0.5)
                process.terminate()
                process.communicate(timeout=40)
                time.sleep(3)
                left = [item for item in _procs_under(folder)
                        if "orca" in item[2]]
            document = json.loads((folder / "candidates.json").read_text())
            row = exstatus.read_status(folder, document)["candidates"][0]
            check("after a stop, nothing is running and --status reads "
                  "stopped (gate 52)", not left and row["stage"] == "stopped",
                  f"left {left}; stage {row['stage']}")
        finally:
            _kill_under(folder)


def test_a_stopped_job_reads_as_chemchi_stop_leaves_it():
    from pathlib import Path
    print("\n#380: show after the run's stop reads the same as after "
          "chemchi stop, under every liveness mode")
    from chemchi.core import runner

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        standins = bench_arm_standins(root)
        saved = os.environ.get("CHEMCHI_TEST_SLEEP")
        os.environ["CHEMCHI_TEST_SLEEP"] = "1"
        try:
            for name in ("one", "two"):
                job = root / name
                job.mkdir()
                (job / "job.inp").write_text(
                    "! XTB Opt\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n")
                code, out, err = run_chemchi([
                    "--root", str(root), "--liveness", "process", "--no-cache",
                    "run", name, "--orca", str(standins["orca"]),
                    "--settle", "0.5", "--local", "--no-focus"])
                assert code == 0, (out, err)
            arm = exruntime.Arm(None, exruntime.step_environment())
            run_env = arm.check_env(root)
            # The run's own stop, and the stop command a person gives.
            exruntime.stop_jobs(arm, root, run_env, ["one"])
            run_chemchi(["--root", str(root), "--liveness", "process",
                      "--no-cache", "stop", "two"])
            for mode in ("auto", "process", "mtime"):
                statuses = {}
                for name in ("one", "two"):
                    code, document, err = run_json([
                        "--root", str(root), "--liveness", mode,
                        "--no-cache", "show", name])
                    statuses[name] = (document or {}).get("job", {}).get("status")
                check(f"under {mode}, both stops read stopped",
                      statuses["one"] == statuses["two"] == "stopped",
                      f"{statuses}")
        finally:
            if saved is None:
                os.environ.pop("CHEMCHI_TEST_SLEEP", None)
            else:
                os.environ["CHEMCHI_TEST_SLEEP"] = saved
            for name in ("one", "two"):
                pidfile = runner.pidfile_path(root / name, "job", "orca")
                try:
                    pid = int(pidfile.read_text().split()[0])
                except (OSError, ValueError, IndexError):
                    continue
                if runner.alive(pid):
                    runner.stop_tree([pid], 0.5)


def test_a_restarted_job_is_not_read_as_stopped():
    from pathlib import Path
    print("\n#381: a job the person restarts by hand after chemchi stop "
          "reads running under process and auto")
    import time

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job = root / "job"
        job.mkdir()
        (job / "job.inp").write_text(
            "! XTB Opt\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n")
        (job / "job.out").write_text(
            "                                 * O   R   C   A *\n")
        standins = bench_arm_standins(root)
        env = {**child_environment(), "CHEMCHI_TEST_SLEEP": "1",
               "CHEMCHI_TEST_SLEEP_MARKER": str(root / "running.marker")}
        first = second = None
        try:
            first = subprocess.Popen(
                [str(standins["orca"]), "job.inp"], cwd=job, env=env,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)
            deadline = time.time() + 30
            while time.time() < deadline and not (
                    root / "running.marker").is_file():
                time.sleep(0.1)
            code, out, err = run_chemchi([
                "--root", str(root), "--liveness", "process", "--no-cache",
                "stop", "job", "--grace", "1"])
            first.wait(timeout=20)
            marker = root / "restarted.marker"
            env = {**env, "CHEMCHI_TEST_SLEEP_MARKER": str(marker)}
            second = subprocess.Popen(
                [str(standins["orca"]), "job.inp"], cwd=job, env=env,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)
            deadline = time.time() + 30
            while time.time() < deadline and not marker.is_file():
                time.sleep(0.1)
            statuses = {}
            for mode in ("process", "auto"):
                code, document, err = run_json([
                    "--root", str(root), "--liveness", mode, "--no-cache",
                    "show", "job"])
                statuses[mode] = (document or {}).get("job", {}).get("status")
            check("the stop wrote its marker", code == 0, f"{code} {err[-200:]}")
            check("the restarted job reads running under process and auto",
                  statuses == {"process": "running", "auto": "running"},
                  f"{statuses} {err[-200:]}")
        finally:
            for process in (first, second):
                if process is not None and process.poll() is None:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except OSError:
                        pass
                    process.wait(timeout=10)


def test_a_stopped_run_shows_what_finished():
    print("\n#367: SIGTERM mid-run leaves reactions.md and --status holding the "
          "finished saddles and not the unfinished one")
    import os
    import signal
    import subprocess
    import sys
    import tempfile
    import time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (folder, _plan, standins, xtb, prepared, modes, hang,
         first) = _route_stopped_folder(root)
        marker = root / "scan-hang.marker"
        with _route_env(root, folder, prepared, modes, hang=hang):
            process = subprocess.Popen(
                [sys.executable, "-c",
                 "import sys; from chemchi.cli import main; "
                 "sys.exit(main(sys.argv[1:]))",
                 "--root", str(root), "--liveness", "mtime", "--no-cache",
                 "pot", "ts", str(folder), "--orca", str(standins["orca"]),
                 "--xtb", str(xtb),
                 "--crest", str(standins["crest"]),
                 "--cores", "1"],
                env=child_environment(),
                start_new_session=True,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            deadline = time.time() + 120
            while time.time() < deadline and not marker.is_file():
                time.sleep(0.2)
            check("the stand-in reached the hanging scan", marker.is_file(),
                  f"{hang} {sorted(path.name for path in folder.rglob('*'))[-10:]}")
            process.terminate()
            try:
                out, _ = process.communicate(timeout=120)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                out, _ = process.communicate()
        table = (folder / "reactions.md").read_text()
        code, status, err = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "pot", "status", str(folder)])
        saddles = (status or {}).get("saddles") or []
        check("the interrupted run exits 130 and writes the table",
              process.returncode == 130 and "interrupted" in out
              and (folder / "reactions.md").is_file(),
              f"exit {process.returncode} {out[-300:]}")
        check("the table holds the finished saddle, not the hung scan",
              f"scans/{first}/full" in table and f"scans/{hang}/full" not in table,
              table[:800])
        check("--status names only the finished saddle",
              code == 0 and len(saddles) == 1
              and saddles[0]["scan"] == first, f"{code} {saddles} {err[-300:]}")


def test_a_stopped_run_resumes_without_repeating():
    print("\n#367: the next --ts starts no job that had finished before the stop")
    import os
    import signal
    import subprocess
    import sys
    import tempfile
    import time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (folder, plan, standins, xtb, prepared, modes, hang,
         first) = _route_stopped_folder(root)
        marker = root / "scan-hang.marker"
        with _route_env(root, folder, prepared, modes, hang=hang):
            process = subprocess.Popen(
                [sys.executable, "-c",
                 "import sys; from chemchi.cli import main; "
                 "sys.exit(main(sys.argv[1:]))",
                 "--root", str(root), "--liveness", "mtime", "--no-cache",
                 "pot", "ts", str(folder), "--orca", str(standins["orca"]),
                 "--xtb", str(xtb),
                 "--crest", str(standins["crest"]),
                 "--cores", "1"],
                env=child_environment(),
                start_new_session=True,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            deadline = time.time() + 120
            while time.time() < deadline and not marker.is_file():
                time.sleep(0.2)
            process.terminate()
            try:
                process.communicate(timeout=120)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
        finished = {path: path.stat().st_mtime_ns
                    for path in folder.rglob("job.out")
                    if path.is_file() and path.stat().st_size}
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        restarted = [path for path, stamp in finished.items()
                     if path.is_file() and path.stat().st_mtime_ns != stamp]
        check("the next --ts resumes and writes the table",
              code == 0 and (folder / "reactions.md").is_file(),
              f"{code} {(out + err)[-400:]}")
        check("no finished job is started again", not restarted,
              f"{restarted}")


def test_one_function_says_how_a_job_ended():
    print("\n#323: chain.job_end classifies a job from its folder: finished, "
          "failed, running, killed and never run")
    import tempfile
    from pathlib import Path

    from chemchi.core import chain

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, prepared, _entry = _explore_three_ec_folder(root, numbers=(1,))
        atoms = bench_pair_atoms(2.00)
        cases = {
            "never": ("! XTB NEB-TS Freq", None),
            "limit": ("! XTB NEB-TS Freq",
                      "       The optimization did not converge but reached "
                      "the maximum number of\n       optimization cycles.\n\n"
                      "ERROR !!!\nThe optimization did not converge but "
                      "reached the maximum number of optimization cycles.\n"),
            "lost": ("! XTB NEB-TS Freq",
                     "ERROR: GBW-File job_im4.gbw not found\n"),
            "partial": ("! XTB NEB-TS Freq", "partial output\n"),
        }
        for name, (keywords, output) in cases.items():
            job = bench_job(folder, f"c1/ec-1/{name}", keywords, atoms)
            if output is not None:
                (job / "job.out").write_text(output)
                _age_job(job)
        (folder / "c1/ec-1/lost/job_im4.xtberr").write_text(
            "abnormal termination of xtb\n")
        standins = bench_arm_standins(root)
        with _explore_chain_env(root, folder, prepared):
            arm = exruntime.Arm(None, exruntime.step_environment())
            view = chain.View(chain.Reader(arm, folder))
            ends = {name: chain.job_end(view, f"c1/ec-1/{name}")
                    for name in (*cases, "target", "absent")}
        del standins
        check("an input with no output is never run",
              ends["never"].kind == "never run", f"{ends['never']}")
        check("the iteration-limit box is a failure, with its message",
              ends["limit"].kind == "failed"
              and "maximum number of optimization cycles" in ends["limit"].reason
              or ends["limit"].kind == "failed" and "MaxIter" in ends["limit"].reason,
              f"{ends['limit']}")
        check("a lost image is a failure that names the image and xtb's error",
              ends["lost"].kind == "failed"
              and "NEB image 4" in ends["lost"].reason
              and "abnormal termination of xtb" in ends["lost"].reason,
              f"{ends['lost']}")
        check("an aged output with no termination line is killed",
              ends["partial"].kind == "killed", f"{ends['partial']}")
        check("a finished job is finished", ends["target"].kind == "finished",
              f"{ends['target']}")
        check("a folder with no input is absent",
              ends["absent"].kind == "absent", f"{ends['absent']}")


def test_a_job_file_is_a_job():
    print("\nan xtb or CREST job file is that program's run, log or no log")
    import tempfile
    from pathlib import Path
    from chemchi.core.discovery import discover

    xtb_job = "# chemchi xtb job: test\nxtb job.xyz --opt --gfnff --chrg 0 --uhf 0\n"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "jobs"
        for name in ("a", "b", "c", "d", "e"):
            (root / name).mkdir(parents=True)
        (root / "a" / "job.xyz").write_text(WATER_XYZ)
        (root / "a" / "job.xtb").write_text(xtb_job)
        (root / "b" / "job.xyz").write_text(WATER_XYZ)
        (root / "b" / "job.crest").write_text("crest job.xyz --gfnff --chrg 0 --uhf 0\n")
        (root / "b" / "job.out").write_text(CREST_DONE_LOG)
        (root / "b" / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)
        (root / "c" / "job.xyz").write_text(WATER_XYZ)
        (root / "c" / "job.xtb").write_text(xtb_job)
        (root / "c" / "job.out").write_text(XTB_OPT_LOG)
        (root / "c" / "xtbopt.xyz").write_text(WATER_XYZ)
        (root / "d" / "job.xtb").write_text(xtb_job)
        (root / "e" / "job.xyz").write_text(WATER_XYZ)
        (root / "e" / "job.xtb").write_text("crest job.xyz --gfnff\n")

        refs = discover(root)
        check("a job file commands a run whose coordinate file is there, and "
              "its own log is the run's log",
              [r.label for r in refs] == ["a", "b", "c"]
              and [(r.program, r.log) for r in refs]
              == [("xtb", None), ("crest", "job.out"), ("xtb", "job.out")],
              f"{[(r.label, r.program, r.log) for r in refs]}")

        args = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        code, doc, err = run_json([*args, "show", "a"])
        check("show reads the job file's command before the run",
              code == 0 and doc is not None and doc["job"]["status"] == "not run"
              and doc["job"]["program"] == "xtb"
              and doc["job"]["run_types"] == ["Opt"]
              and doc["job"]["method"] == "GFN-FF"
              and doc["job"]["charge"] == 0 and doc["job"]["mult"] == 1,
              f"{code} {doc} {err}")

        code, out, err = run_chemchi([*args, "show", str(root / "a" / "job.xtb")])
        check("a job file's path resolves to the run it commands",
              code == 0 and out.splitlines()[:1] == ["a"],
              f"{code} {out[:200]} {err[:200]}")

        code, doc, err = run_json([*args, "ls"])
        by_label = {j["label"]: j for j in doc["jobs"]} if doc else {}
        check("ls lists each job file's run once: b finished from its log, c xtb",
              code == 0 and set(by_label) == {"a", "b", "c"}
              and by_label["b"]["status"] == "finished"
              and by_label["c"]["program"] == "xtb",
              f"{code} {doc} {err}")


def test_check_reads_a_renamed_runs_job_file():
    print("\ncheck reads a renamed run's job file and reports its command")
    import tempfile
    from pathlib import Path


    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pair = root / "pair"
        pair.mkdir()
        (pair / "opt.xyz").write_text(WATER_XYZ)
        (pair / "opt.crest").write_text("crest opt.xyz --gfn2\n")
        (pair / "opt.xtb").write_text("xtb opt.xyz --opt --chrg 0 --uhf 0\n")

        code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "check", "pair/opt.xtb"])
        check("check reads opt.xtb and counts its atoms and electrons",
              code == 0 and out.splitlines()[-1]
              == "0 error(s), 0 warning(s) · 3 atoms, 10 electrons, charge 0, multiplicity 1",
              f"{code} {(out + err)!r}")


def test_check_warns_about_crest_run_state():  # noqa: PLR0915
    print("\ncheck: a CREST job warns about an earlier run's state, naming what it found")
    import tempfile
    from pathlib import Path


    def crest_toml(extra_top=""):
        return ("# chemchi crest job: test\n"
                'input = "job.xyz"\n'
                'runtype = "ancopt"\n'
                "threads = 1\n"
                + extra_top
                + "\n[calculation]\n\n[[calculation.level]]\n"
                'method = "gfnff"\nchrg = 0\nuhf = 0\n')

    with tempfile.TemporaryDirectory(prefix="chemchi_cli_crest_state_") as tmp:
        root = Path(tmp)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        def plant(name, files=(), text=None):
            d = root / name
            d.mkdir()
            (d / "job.xyz").write_text(WATER_XYZ)
            (d / "job.toml").write_text(crest_toml() if text is None else text)
            for item in files:
                path = d / item
                if item.endswith("/"):
                    path.mkdir()
                else:
                    path.write_text("x")
            return d

        def state_warnings(doc):
            return [f for f in (doc or {}).get("warnings", [])
                    if f["code"] == "crest_run_state"]

        planted = plant("planted", ["crest.restart", "METADYN1/",
                                    "calculation.level.1/", "crest_conformers.xyz"])
        code, doc, err = run_json([*argv, "check", "planted"])
        found = state_warnings(doc)
        plant("clean")
        code_clean, doc_clean, err_clean = run_json([*argv, "check", "clean"])
        check("the clean job has no crest_run_state warning",
              code_clean == 0 and doc_clean is not None
              and not state_warnings(doc_clean),
              f"{code_clean} {doc_clean} {err_clean}")
        check("a job with an earlier run's state gets exactly one, naming all four",
              code == 0 and len(doc["warnings"]) == 1 and len(found) == 1
              and all(item in found[0]["message"] for item in
                      ("crest.restart", "METADYN1", "calculation.level.1",
                       "crest_conformers.xyz")),
              f"{code} {doc} {err}")
        check("the exit code is the clean job's, and `errors` is unchanged",
              code == code_clean and doc["errors"] == doc_clean["errors"] == [],
              f"{code} {doc} {err} {code_clean} {doc_clean}")
        check("and every planted file and directory is still there",
              all((planted / item).exists() for item in
                  ("crest.restart", "METADYN1", "calculation.level.1",
                   "crest_conformers.xyz")))

        plant("md", ["run.mdrestart"])
        code, doc, err = run_json([*argv, "check", "md"])
        found = state_warnings(doc)
        message = found[0]["message"] if found else ""
        check("a lone file ending .mdrestart is named, and nothing else is",
              len(found) == 1 and "run.mdrestart" in message
              and all(other not in message for other in
                      ("crest.restart", "METADYN", "calculation.level", "crest_conformers")),
              f"{code} {doc} {err}")

        plant("ensemble_in", ["crest_conformers.xyz"],
              text=crest_toml('input_ensemble = "crest_conformers.xyz"\n'))
        code, doc, err = run_json([*argv, "check", "ensemble_in"])
        check("an ensemble the job file names as its input is not leftover state",
              not state_warnings(doc), f"{code} {doc} {err}")

        line = root / "one_line"
        line.mkdir()
        (line / "job.xyz").write_text(WATER_XYZ)
        (line / "crest_conformers.xyz").write_text("x")
        (line / "job.crest").write_text("crest job.xyz --cregen crest_conformers.xyz --gfn2\n")
        code, doc, err = run_json([*argv, "check", "one_line"])
        check("nor is an ensemble a one-line job names on its command line",
              doc is not None and not state_warnings(doc), f"{code} {doc} {err}")

        plant("elsewhere", ["crest_conformers.xyz"],
              text=crest_toml('input_ensemble = "../ensemble_in/crest_conformers.xyz"\n'))
        code, doc, err = run_json([*argv, "check", "elsewhere"])
        found = state_warnings(doc)
        check("an ensemble named in another directory does not hide a leftover here",
              len(found) == 1 and "crest_conformers.xyz" in found[0]["message"],
              f"{code} {doc} {err}")

        orca = root / "orca_job"
        orca.mkdir()
        (orca / "job.inp").write_text("! B97-3c SP\n* xyz 0 1\nH 0 0 0\n*\n")
        (orca / "crest.restart").write_text("x")
        (orca / "crest_conformers.xyz").write_text("x")
        (orca / "METADYN1").mkdir()
        code, doc, err = run_json([*argv, "check", "orca_job"])
        check("an ORCA job in a directory with those names gets no such warning",
              doc is not None and not any(f["code"] == "crest_run_state"
                                          for f in doc["warnings"]),
              f"{code} {doc} {err}")


def test_run_and_stop_an_xtb_or_crest_job():  # noqa: PLR0915
    print("\nrun and stop: an xtb or CREST job starts and ends with the same commands")
    import tempfile
    from pathlib import Path

    from chemchi.core import runner

    started = []
    with tempfile.TemporaryDirectory(prefix="chemchi_cli_program_") as tmp:
        root = Path(tmp)
        fake = {"xtb": _fake_program(root / "xtb_bin", "xtb"),
                "crest": _fake_program(root / "crest_bin", "crest")}
        (root / "water.xyz").write_text(WATER_XYZ)
        base = ["--root", str(root), "--liveness", "process", "--no-cache"]
        try:
            run_chemchi([*base, "new", str(root / "water.xyz"), "--charge", "0",
                      "--mult", "1", "--draft", str(root / "src"), "--no-focus"])
            xtb_jobs = {"x1": "# test\nxtb job.xyz --opt --chrg 0 --uhf 0\n",
                        "f1": "# test\nxtb job.xyz --opt FAKE_FAIL\n",
                        "d1": "# test\nxtb job.xyz --opt\n"}
            for target, text in xtb_jobs.items():
                d = root / target
                d.mkdir()
                (d / "job.xyz").write_text(WATER_XYZ)
                (d / "job.xtb").write_text(text)
            run_chemchi([*base, "derive", "src", "--crest", "ancopt", "--method", "gfnff",
                      "--threads", "2", "--draft", str(root / "c1"), "--no-focus"])
            _orca_bin = _fake_orca(root / "orca_bin")
            run_chemchi([*base, "derive", "src", "--crest", "ancopt", "--method", "orca",
                      "--orca-cmd", str(_orca_bin), "--orca-input", "! r2scan-3c",
                      "--threads", "2", "--draft", str(root / "c2"), "--no-focus"])

            def run(name, program, *extra):
                return run_chemchi([*base, "run", name, f"--{program}", str(fake[program]),
                                 "--settle", "0.5", "--no-focus", *extra])

            def pid_of(text):
                first = text.splitlines()[0] if text else ""
                return int(first.split("pid ", 1)[1].split(",", 1)[0]) if "pid " in first else 0

            code, out, err = run("x1", "xtb")
            pid = pid_of(out)
            started.append(pid)
            code_ls, doc, err_ls = run_json([*base, "ls"])
            by_label = {j["label"]: j for j in doc["jobs"]} if doc else {}
            x1 = by_label.get("x1", {})
            check("run x1 starts the fake xtb, records job.xtb.pid, and ls sees it running",
                  code == 0 and out.startswith("started x1: pid ")
                  and "job.xyz --opt --chrg 0 --uhf 0, output " in out
                  and (root / "x1" / "job.xtb.pid").is_file()
                  and x1.get("status") == "running" and x1.get("program") == "xtb",
                  f"{code} {out!r} {err!r} | {code_ls} {x1} {err_ls!r}")

            code, out, err = run("x1", "xtb")
            check("a second run is refused while the fake xtb is alive",
                  code == 2 and "x1 is already running" in err, f"{code} {out!r} {err!r}")

            code, out, err = run_chemchi([*base, "stop", "x1"])
            left = runner.program_pids(root / "x1", "xtb", "job.xyz")
            check("stop x1 ends the fake xtb and its child",
                  code == 0 and left == [], f"{code} {out!r} {err!r} left={left}")

            code, out, err = run("x1", "xtb")
            code2, out2, err2 = run("x1", "xtb", "--rerun")
            started.append(pid_of(out2))
            code3, out3, err3 = run_chemchi([*base, "stop", "x1"])
            check("the old output needs --rerun, which keeps it as job.out.1 and runs again",
                  code == 2 and "job.out exists: --rerun" in err
                  and code2 == 0 and (root / "x1" / "job.out.1").is_file()
                  and code3 == 0
                  and runner.program_pids(root / "x1", "xtb", "job.xyz") == [],
                  f"{code} {out!r} {err!r} | {code2} {out2!r} {err2!r} | "
                  f"{code3} {out3!r} {err3!r}")

            code, out, err = run("f1", "xtb")
            check("an xtb that dies at once is reported with its status and exit 1",
                  code == 1 and "abnormal termination of xtb" in out
                  and "xtb exited with status 1 within 0.5 s" in err,
                  f"{code} {out!r} {err!r}")

            code, out, err = run("c1", "crest")
            started.append(pid_of(out))
            code2, out2, err2 = run_chemchi([*base, "stop", "c1"])
            check("run c1 starts CREST on its TOML, and stop c1 ends it",
                  code == 0 and "crest job.toml" in (out.splitlines() or [""])[0]
                  and code2 == 0
                  and runner.program_pids(root / "c1", "crest", "job.toml") == [],
                  f"{code} {out!r} {err!r} | {code2} {out2!r} {err2!r}")

            code, out, err = run("c2", "crest")
            started_line = next((line for line in out.splitlines()
                                 if line.startswith("started ")), "")
            started.append(pid_of(started_line))
            code2, out2, err2 = run_chemchi([*base, "stop", "c2"])
            check("run c2 starts CREST on an ORCA level and stop c2 ends it",
                  code == 0 and "crest job.toml" in out
                  and "warning: an ORCA level on runtype ancopt" in out
                  and code2 == 0
                  and runner.program_pids(root / "c2", "crest", "job.toml") == [],
                  f"{code} {out!r} {err!r} | {code2} {out2!r} {err2!r}")

            logjob = root / "logjob"
            logjob.mkdir()
            (logjob / "xtb.out").write_text(XTB_OPT_LOG)
            code, out, err = run("logjob", "xtb")
            code2, out2, err2 = run("d1", "xtb", "--dry-run")
            check("a log-only run has no job file to start, and --dry-run starts nothing",
                  code == 2
                  and "has no xtb.xtb job file: chemchi writes no xtb jobs; "
                      "chemchi derive --crest ancopt writes a CREST optimization" in err
                  and code2 == 0 and "would start: " in out2
                  and not (root / "d1" / "job.out").exists()
                  and runner.program_pids(root / "d1", "xtb", "job.xyz") == [],
                  f"{code} {out!r} {err!r} | {code2} {out2!r} {err2!r}")
        finally:
            still = [p for p in started if p and runner.alive(p)]
            if still:
                runner.stop_tree(still, 1.0)


def test_a_crest_toml_job_is_found():
    print("\na CREST TOML input file is a job: found, named, run and stopped")
    import tempfile
    from pathlib import Path

    from chemchi.core import runner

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

    started = []
    with tempfile.TemporaryDirectory(prefix="chemchi_cli_toml_") as tmp:
        root = Path(tmp)
        for name in ("jobdir", "notoml", "both"):
            (root / name).mkdir()
        (root / "jobdir" / "job.xyz").write_text(WATER_XYZ)
        (root / "jobdir" / "job.toml").write_text(toml)
        (root / "notoml" / "a.xyz").write_text(WATER_XYZ)
        (root / "notoml" / "pyproject.toml").write_text('[project]\nname = "x"\n')
        (root / "both" / "job.xyz").write_text(WATER_XYZ)
        (root / "both" / "job.toml").write_text(toml)
        (root / "both" / "job.crest").write_text("crest job.xyz --gfnff\n")

        base = ["--root", str(root), "--liveness", "process", "--no-cache"]
        try:
            ls_code, doc, err_ls = run_json([*base, "ls"])
            jobs = doc["jobs"] if doc else []
            here = [j for j in jobs if j["label"] == "jobdir"]
            check("ls lists the TOML directory as one crest job that has not run",
                  ls_code == 0 and len(here) == 1
                  and here[0]["program"] == "crest"
                  and here[0]["status"] == "not run",
                  f"{ls_code} {jobs} {err_ls}")

            code, out, err = run_chemchi([*base, "show", "jobdir"])
            check("show names the runtype and method the TOML sets",
                  code == 0 and out.splitlines()[1:2] == ["CREST · Opt  GFN-FF"],
                  f"{code} {out!r} {err!r}")

            check("a pyproject.toml beside a geometry makes no job",
                  ls_code == 0 and not any(j["label"] == "notoml" for j in jobs),
                  f"{ls_code} {jobs} {err_ls}")

            code2, out2, err2 = run_chemchi([*base, "show", "both"])
            check("a job.crest beside its job.toml is one job, and the TOML is the run",
                  ls_code == 0 and [j["label"] for j in jobs].count("both") == 1
                  and not any(j["label"].startswith("both/") for j in jobs)
                  and code2 == 0 and "CREST · Opt" in out2,
                  f"{ls_code} {jobs} {code2} {out2!r} {err2!r}")

            fake = _fake_program(root / "crest_bin", "crest")
            code, out, err = run_chemchi([*base, "run", str(root / "jobdir"),
                                       "--crest", str(fake), "--settle", "0.5",
                                       "--no-focus"])
            started_line = next((l for l in out.splitlines() if l.startswith("started ")), "")
            pid = (int(started_line.split("pid ", 1)[1].split(",", 1)[0])
                   if "pid " in started_line else 0)
            started.append(pid)
            output = root / "jobdir" / "job.out"
            check("run starts the fake CREST on the TOML and its output says so",
                  code == 0 and pid and output.is_file()
                  and " $ crest job.toml" in output.read_text(errors="replace"),
                  f"{code} {out!r} {err!r}")

            code, out, err = run_chemchi([*base, "stop", str(root / "jobdir"), "--grace", "1"])
            left = runner.program_pids(root / "jobdir", "crest", "job.toml")
            check("stop ends the fake CREST the TOML started",
                  code == 0 and left == [], f"{code} {out!r} {err!r} left={left}")
        finally:
            still = [p for p in started if p and runner.alive(p)]
            if still:
                runner.stop_tree(still, 1.0)


def test_a_newer_job_file_has_not_run():
    print("\na job file written after a run's files has not run")
    import tempfile
    import time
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

    with tempfile.TemporaryDirectory(prefix="chemchi_cli_jobfile_age_") as tmp:
        root = Path(tmp) / "root"
        d = root / "d"
        d.mkdir(parents=True)
        (d / "job.xyz").write_text(WATER_XYZ)
        (d / "crest_best.xyz").write_text(WATER_XYZ)
        (d / "crest_conformers.xyz").write_text(WATER_XYZ)
        (d / "job.toml").write_text(toml)
        now = time.time()
        for name in ("crest_best.xyz", "crest_conformers.xyz"):
            os.utime(d / name, (now - 600, now - 600))
        os.utime(d / "job.toml", (now - 60, now - 60))

        base = ["--root", str(root), "--liveness", "process", "--no-cache"]
        code, doc, err = run_json([*base, "ls"])
        job = next((j for j in (doc or {}).get("jobs", []) if j["label"] == "d"), {})
        check("a job file newer than the run's files means the job has not run",
              code == 0 and job.get("status") == "not run"
              and "no_log" not in [f["code"] for f in job.get("attention", [])],
              f"{code} {doc} {err!r}")

        for name in ("crest_best.xyz", "crest_conformers.xyz"):
            os.utime(d / name, (now - 10, now - 10))
        code, doc, err = run_json([*base, "ls"])
        job = next((j for j in (doc or {}).get("jobs", []) if j["label"] == "d"), {})
        check("files newer than the job file are the run's: it reads stopped",
              job.get("status") == "stopped"
              and "no_log" in [f["code"] for f in job.get("attention", [])],
              f"{code} {doc} {err!r}")


def test_a_job_event_raises_no_notice():
    print("\na job event reaches the bell and the hook, and takes no status line")
    import asyncio
    import time as _time

    from chemchi.tui.app import MonitorApp

    async def drive(t, hook_file):
        app = MonitorApp(t.root, liveness="test", notify_mode="bell",
                         on_event=f'echo "$CHEMCHI_JOB $CHEMCHI_STATUS" >> "{hook_file}"')
        async with app.run_test(size=(180, 50)) as pilot:
            await _wait_for_jobs(app, pilot)
            written = []
            driver = app._driver
            real_write = driver.write
            driver.write = lambda data: (written.append(data), real_write(data))[1]

            with open(t.dirs["scan_running"] / "job.out", "a") as f:
                f.write(DONE + "\n")
            t.live(set())
            await pilot.press("r")
            deadline = _time.monotonic() + 5
            while _time.monotonic() < deadline and not hook_file.exists():
                await pilot.pause(0.1)
            await pilot.pause(0.3)
            fired = hook_file.read_text() if hook_file.exists() else ""
            check("the --on-event hook receives the event",
                  "scan_running finished" in fired, repr(fired))
            check("the driver is written the bell",
                  any("\a" in data for data in written), f"{written!r}")
            check("no notification is registered and the line does not move",
                  not app._notifications
                  and app.sub_title == str(t.root.resolve())
                  and app.query_one("#job_table").border_subtitle
                  == str(t.root.resolve()),
                  f"{app._notifications!r} {app.sub_title!r}")

    with _Tree() as t:
        asyncio.run(drive(t, t.root.parent / "event_hook.log"))


def test_a_plateaued_live_job_reads_running_through_the_cli():
    print("\nthe CLI: a plateaued live Job is running, with no stalled value or flag")
    with _Tree() as t:
        plateau = t.root / "plateau"
        plateau.mkdir()
        (plateau / "job.inp").write_text(_OPT_FREQ)
        out = ["Max. no of cycles        MaxIter  .... 3"]
        for n in range(1, 21):
            out += [_CYCLE.format(n=n), _coords(n / 10),
                    f"FINAL SINGLE POINT ENERGY     {-76.0 - n * 1e-6:.9f}",
                    _TABLE.format(g=4.5e-4, c="NO")]
        (plateau / "job.out").write_text("\n".join(out) + "\n")
        t.live({t.dirs["scan_running"], plateau.resolve()})

        code, doc, err = t.json("show", "plateau")
        report = (doc or {}).get("job") or {}
        check("show --json reports running, no stalled flag and schema 7",
              code == 0 and report.get("status") == "running"
              and "stalled" not in [f["code"] for f in report.get("attention", [])]
              and report.get("schema") == 7,
              f"{code} {report.get('status')} {report.get('attention')} "
              f"{report.get('schema')} {err}")

        code, out, err = t.run("show", "plateau")
        check("show's text says running and no line says stalled",
              code == 0 and "running" in out and "stalled" not in out, out + err)

        code, doc, err = t.json("ls")
        jobs = {job["label"]: job for job in (doc or {}).get("jobs", [])}
        check("ls --json lists the plateaued Job as running, with schema 7",
              code in (0, 1) and jobs.get("plateau", {}).get("status") == "running"
              and jobs.get("plateau", {}).get("schema") == 7,
              f"{code} {jobs.get('plateau')} {err}")

        code, out, err = t.run("ls")
        check("ls's text contains no stalled", code in (0, 1) and "stalled" not in out,
              out + err)

        code, out, err = t.run("wait", "plateau", "--until", "attention",
                               "--interval", "0.1", "--timeout", "1")
        check("wait --until attention times out with 4, reporting the Job running",
              code == 4 and "running" in out and "stalled" not in out,
              f"{code} {out} {err}")

        for wanted in ("stalled", "stalled?"):
            code, out, err = t.run("ls", "--status", wanted)
            allowed = (out + err).partition("one of")[2]
            check(f"ls --status {wanted!r} is refused, naming the remaining statuses",
                  code == 2 and allowed and "stalled" not in allowed
                  and "running" in allowed,
                  f"{code} {out} {err}")

        code, out, err = t.run("ls", "--status", "running")
        check("ls --status running lists the plateaued Job",
              code == 0 and "plateau" in out, out + err)


def test_a_plateaued_live_job_reads_running():
    print("\nthe scan: a never-opened plateaued live Job reads running")
    import asyncio

    from chemchi.tui.app import MonitorApp

    with _Tree() as t:
        plateau = t.root / "zz_plateau"
        plateau.mkdir()
        (plateau / "job.inp").write_text(_OPT_FREQ)
        out = ["Max. no of cycles        MaxIter  .... 3"]
        for n in range(1, 21):
            out.append(_CYCLE.format(n=n))
            out.append(_coords(n / 10))
            out.append(f"FINAL SINGLE POINT ENERGY     {-76.0 - n * 1e-6:.9f}")
            out.append(_TABLE.format(g=4.5e-4, c="NO"))
        (plateau / "job.out").write_text("\n".join(out) + "\n")
        t.live({t.dirs["scan_running"], plateau.resolve()})

        async def drive():
            app = MonitorApp(t.root, liveness="test", notify_mode="off")
            async with app.run_test(size=(180, 50)) as pilot:
                await _settle(app, pilot)
                check("the never-opened Job reads running", await _until(
                    lambda: app.jobs_list.status_fact("zz_plateau") is not None
                    and app.jobs_list.status_fact("zz_plateau")[1] == "running",
                    8, pilot), "")
                check("the never-opened Job reads running",
                      app.jobs_list.status_fact("zz_plateau")[1] == "running",
                      f"{app.jobs_list.status_fact('zz_plateau')}")

        asyncio.run(drive())


def test_unknown_liveness_reads_a_fresh_job_in_full_and_leaves_a_quiet_one():
    print("\nthe scan: unknown liveness full-reads a fresh Job, not a quiet one")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import cache
    from chemchi.tui.app import MonitorApp

    def writable(root, name, text, age=None):
        d = root / name
        d.mkdir()
        (d / "job.inp").write_text(_OPT_FREQ)
        (d / "job.out").write_text(text)
        if age is not None:
            # Both files are old, so a quiet Job cannot be the startup
            # opening's newest file and be read in full for it.
            stamp = _time.time() - age
            os.utime(d / "job.inp", (stamp, stamp))
            os.utime(d / "job.out", (stamp, stamp))

    saved = os.environ.get("XDG_CACHE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            writable(root, "a_open", _opt(2, [-1.0, -1.1]) + _CONVERGED + "\n" + DONE + "\n")
            writable(root, "b_fresh", "a cycle that is still going\n", age=10)
            writable(root, "c_old", "a cycle that went quiet\n", age=4000)

            async def drive():
                app = MonitorApp(root, liveness="mtime", notify_mode="off")
                async with app.run_test(size=(180, 50)) as pilot:
                    await _settle(app, pilot)
                    fresh = next(j for j in app.jobs if j.label == "b_fresh")
                    old = next(j for j in app.jobs if j.label == "c_old")
                    check("the fresh Job's cache entry is written", await _until(
                        lambda: cache.entry_path(fresh.out_path).exists(), 10, pilot), "")
                    await pilot.pause(0.3)
                    check("the fresh Job is running and was read in full",
                          app.jobs_list.status_fact("b_fresh")[1] == "running"
                          and cache.entry_path(fresh.out_path).exists(),
                          f"{app.jobs_list.status_fact('b_fresh')} "
                          f"{cache.entry_path(fresh.out_path).exists()}")
                    check("the quiet Job shows quiet with no full read and no entry",
                          app.jobs_list.status_fact("c_old")[1] == "quiet"
                          and not cache.entry_path(old.out_path).exists(),
                          f"{app.jobs_list.status_fact('c_old')} "
                          f"{cache.entry_path(old.out_path).exists()}")

            asyncio.run(drive())
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_an_opened_finished_job_that_is_rerun_reads_running():
    print("\nthe TUI's memory: a finished Job read in full is seen re-run")
    import asyncio

    from chemchi.core.status import may_still_run
    from chemchi.tui.app import MonitorApp

    async def drive(t):
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _settle(app, pilot)
            done = next(job for job in app.jobs if job.label == "opt_done")
            app._select_label("opt_done")
            check("opt_done is read in full when opened", await _until(
                lambda: done.parsed, 8, pilot), "")
            check("opt_done is read in full and finished",
                  done.parsed and app.jobs_list.status_fact("opt_done")[1] == "finished",
                  f"{app.jobs_list.status_fact('opt_done')}")

            # Re-run in place: its ORCA alive again, its log rewritten.
            (t.dirs["opt_done"] / "job.out").write_text(_opt(1, [-76.10]) + "\n")
            t.live({t.dirs["scan_running"], t.dirs["opt_done"].resolve()})

            def running() -> bool:
                app.refresh_all()
                fact = app.jobs_list.status_fact("opt_done")
                return fact is not None and fact[1] == "running"
            seen = await _until(running, 8, pilot)
            check("its row reads running once the re-run starts", seen,
                  f"{app.jobs_list.status_fact('opt_done')}")
            check("and the delete refusal sees it may still run", may_still_run(done))

    with _Tree() as t:
        asyncio.run(drive(t))


def test_the_rows_have_their_statuses_from_the_first_pass():
    print("\nthe start: the walk's own pass gives every row its status")
    import asyncio

    from chemchi.tui import app as app_module
    from chemchi.tui.app import MonitorApp

    async def drive(t):
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _settle(app, pilot)
            check("every Job has a status with no tick after the first pass",
                  app.jobs and all(job.status_known for job in app.jobs),
                  f"{[(job.label, job.status_known) for job in app.jobs]}")

    # No second tick within the test: only the pass that walked can answer.
    real = app_module.REFRESH_SECONDS
    app_module.REFRESH_SECONDS = 3600.0
    try:
        with _Tree() as t:
            asyncio.run(drive(t))
    finally:
        app_module.REFRESH_SECONDS = real


def test_a_long_attention_message_keeps_the_job_rows():
    print("\nthe layout: a wrapping attention message leaves the jobs list its "
          "eight rows at a 24-row terminal (#237)")
    import asyncio
    import tempfile
    from pathlib import Path

    from chemchi.core.report import build_report
    from chemchi.tui.app import JobTree, MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(120, 24)) as pilot:
            ready = await _until(lambda: bool(app.jobs) and all(
                job.status_known for job in app.jobs), 10, pilot)
            check("every Job's status is known", ready, "")
            app._select_label("j00")
            check("j00 is selected", await _until(
                lambda: app.selected_label == "j00", 5, pilot), "")
            await pilot.pause(0.3)
            table = app.query_one("#job_table", JobTree)
            summary = app.query_one("#summary")
            job = app.selected_job()
            flags = build_report(job).attention if job is not None else []
            message = next((f["message"] for f in flags
                            if f["code"] == "freq_missing"), "")
            content_width = summary.content_region.width
            check("the selected Job's attention message wraps in the summary pane",
                  job is not None and job.label == "j00"
                  and len("! " + message) > content_width,
                  f"{job and job.label!r} {len(message)} > {content_width}")
            # `scrollable_content_region` holds the header line too: the job
            # rows are what the person counts.
            job_rows = (table.scrollable_content_region.height
                        - table.header_height)
            check("the jobs list keeps eight job rows",
                  job_rows >= 8,
                  f"{table.scrollable_content_region} in {table.region}, "
                  f"header {table.header_height}")
            check("and the summary is capped rather than taking them",
                  summary.region.height <= 6,
                  f"{summary.region}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for i in range(40):
            _water_job(root, f"j{i:02d}")
        asyncio.run(drive(root))


def test_run_wait_stop_and_derive_are_processes_and_a_read_is_not():
    print("\n#458: run, wait, stop and derive are real processes; a read is not")
    import tempfile
    from pathlib import Path

    from chemchi.core import chain

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree = root / "tree"
        tree.mkdir()
        log = root / "calls.log"
        bin_dir = root / "bin"
        bin_dir.mkdir()
        shim = bin_dir / "chemchi"
        shim.write_text("#!/bin/sh\n"
                        f'echo "$@" >> {str(log)!r}\n'
                        "exit 0\n")
        shim.chmod(0o755)
        arm = exruntime.Arm(bin_dir, child_environment())
        env = arm.check_env(tree)
        steps = [chain.Run("job"), chain.Wait("job", "10"), chain.Stop("job"),
                 chain.DeriveCrest("A", None, 1)]
        for step in steps:
            done = chain.execute(arm, tree, env, step)
            check(f"{step.words()[0]} ran as a real process",
                  done is not None and done.returncode == 0,
                  f"{step.words()[0]}: {done}")
        calls = log.read_text().splitlines() if log.is_file() else []
        check("the four steps reached the arm's own executable, with the words "
              "their lines print",
              [line.split()[0] for line in calls]
              == ["run", "wait", "stop", "derive"]
              and all(call == " ".join(step.words())
                      for call, step in zip(calls, steps)),
              f"{calls}")
        reader = chain.Reader(arm, tree)
        reader.show("missing")
        calls = log.read_text().splitlines() if log.is_file() else []
        check("a read does not reach the arm's executable",
              len(calls) == 4, f"{calls}")


def test_the_chains_stop_is_a_process_and_ends_the_stand_in_orca():
    print("\n#458: a job started and stopped through the chain: the stand-in "
          "ORCA's own process ends, and a process did it")
    import sys
    import tempfile
    import time
    from pathlib import Path

    from chemchi.core import chain, runner

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        standins = bench_arm_standins(root)
        tree = root / "tree"
        job = tree / "one"
        job.mkdir(parents=True)
        (job / "job.inp").write_text(
            "! XTB Opt\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n")
        log = root / "calls.log"
        bin_dir = root / "bin"
        bin_dir.mkdir()
        shim = bin_dir / "chemchi"
        shim.write_text("#!/bin/sh\n"
                        f'echo "$$ $@" >> {str(log)!r}\n'
                        f'exec {sys.executable} -P -m chemchi "$@"\n')
        shim.chmod(0o755)
        environment = {**exruntime.step_environment(),
                       "CHEMCHI_ORCA": str(standins["orca"]),
                       "CHEMCHI_TEST_SLEEP": "30"}
        arm = exruntime.Arm(bin_dir, environment)
        env = arm.check_env(tree)
        pid = None
        try:
            started = chain.execute(arm, tree, env, chain.Run("one", settle=1))
            pidfile = runner.pidfile_path(job, "job", "orca")
            try:
                pid = int(pidfile.read_text().split()[0])
            except (OSError, ValueError, IndexError):
                pid = None
            check("the run step started the stand-in ORCA",
                  started is not None and started.returncode == 0
                  and pid is not None and runner.alive(pid),
                  f"{started and (started.returncode, started.stderr[-200:])} {pid}")
            stopped = chain.execute(arm, tree, env, chain.Stop("one"))
            deadline = time.time() + 20
            while pid is not None and runner.alive(pid) and time.time() < deadline:
                time.sleep(0.2)
            check("the stop step exited cleanly",
                  stopped is not None and stopped.returncode == 0,
                  f"{stopped and (stopped.returncode, stopped.stderr[-200:])}")
            check("the stand-in ORCA's own pid is gone",
                  pid is not None and not runner.alive(pid), f"{pid}")
            calls = log.read_text().splitlines() if log.is_file() else []
            stops = [line for line in calls if " stop " in f" {line} "]
            check("an `chemchi stop` process did it, not this one",
                  len(stops) == 1 and stops[0].split()[0] != str(os.getpid()),
                  f"{calls}")
        finally:
            if pid is not None and runner.alive(pid):
                runner.stop_tree([pid], 0.5)


def test_start_orca_confines_threads_and_openmpi_binding():
    print("\nstart_orca confines OpenMP/BLAS threads to 1 and prevents OpenMPI affinity escape")
    import json
    import tempfile
    from pathlib import Path
    from chemchi.core import runner

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        seen = root / "seen.json"
        standin = root / "orca"
        standin.write_text(
            f"#!{sys.executable}\n"
            "import json, os, pathlib\n"
            "keys = ('OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS', "
            "'OMPI_MCA_hwloc_base_binding_policy')\n"
            f"pathlib.Path({str(seen)!r}).write_text("
            "json.dumps({k: os.environ.get(k) for k in keys}))\n"
        )
        standin.chmod(0o755)
        job1 = root / "job1"
        job1.mkdir()
        (job1 / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n")
        _pid, code, tail = runner.start_orca(
            standin, job1, "job", 5.0,
            env={
                "PATH": os.environ.get("PATH", ""),
                "OMP_NUM_THREADS": "16",
                "MKL_NUM_THREADS": "16",
                "OPENBLAS_NUM_THREADS": "16",
            },
        )
        got1 = json.loads(seen.read_text()) if seen.is_file() else {}
        check("start_orca caps OMP/MKL/OPENBLAS threads to 1 and sets OpenMPI binding policy to none",
              code == 0
              and got1.get("OMP_NUM_THREADS") == "1"
              and got1.get("MKL_NUM_THREADS") == "1"
              and got1.get("OPENBLAS_NUM_THREADS") == "1"
              and got1.get("OMPI_MCA_hwloc_base_binding_policy") == "none",
              f"code={code} tail={tail} got={got1}")

        seen.unlink(missing_ok=True)
        job2 = root / "job2"
        job2.mkdir()
        (job2 / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n")
        _pid, code2, tail2 = runner.start_orca(
            standin, job2, "job", 5.0,
            env={
                "PATH": os.environ.get("PATH", ""),
                "OMPI_MCA_hwloc_base_binding_policy": "core",
            },
        )
        got2 = json.loads(seen.read_text()) if seen.is_file() else {}
        check("start_orca preserves an explicit OpenMPI binding policy from the caller",
              code2 == 0 and got2.get("OMPI_MCA_hwloc_base_binding_policy") == "core",
              f"code={code2} tail={tail2} got={got2}")


BLACK_BOX_TESTS = [
    'test_a_job_argument_names_one_job',
    'test_a_docker_job_shows_the_docked_complex',
    'test_a_docker_job_is_a_path_of_poses',
    'test_a_one_guest_docker_job_numbers_poses_by_energy',
    'test_a_multi_guest_docker_job_without_a_lowest_line',
    'test_a_multilayer_job_uses_the_whole_system',
    'test_wait_returns_when_the_job_is_done',
    'test_wait_takes_crest_conditions',
    'test_show_and_wait_report_the_phase',
    'test_files_summarises_a_job_directory',
    'test_a_plateaued_live_job_reads_running_through_the_cli',
    'test_the_rerun_hint_names_the_job',
    'test_barrier_refuses_a_freq_job_without_thermochemistry',
    'test_barrier_refuses_a_job_that_did_not_finish',
    'test_run_starts_a_charged_tautomerize_and_carries_the_warning',
    'test_show_says_whether_the_run_had_xtbexe',
    'test_run_with_an_env_file_is_reported_by_show',
    'test_clean_removes_only_scratch',
    'test_clean_leaves_a_sibling_jobs_files',
    'test_a_one_molecule_run_enumerates_acetaldehydes_keto_enol_shift',
    'test_a_regionless_one_molecule_run_refuses_above_the_nonbond_bound',
    'test_a_one_molecule_run_refuses_a_job_that_states_no_charge',
    'test_a_one_molecule_run_reads_a_multilayer_jobs_total_charge',
    'test_a_first_crest_search_without_consent_stops',
    'test_the_run_cores_reach_the_starts_and_crest',
    'test_a_restarted_job_is_not_read_as_stopped',
    'test_check_reads_a_renamed_runs_job_file',
    'test_check_warns_about_crest_run_state',
    'test_a_newer_job_file_has_not_run',
]

SLOW_TESTS = [
    "test_a_stopped_run_resumes_without_repeating",
]

TESTS = [
    "test_run_wait_stop_and_derive_are_processes_and_a_read_is_not",
    "test_the_chains_stop_is_a_process_and_ends_the_stand_in_orca",
    "test_lightweight_commands_do_not_eagerly_import_rdkit",
    "test_a_job_argument_names_one_job",
    "test_a_finished_freq_job_with_no_frequencies_is_flagged",
    "test_a_docker_job_shows_the_docked_complex",
    "test_a_docker_job_is_a_path_of_poses",
    "test_a_one_guest_docker_job_numbers_poses_by_energy",
    "test_a_multi_guest_docker_job_without_a_lowest_line",
    "test_a_rerun_leaves_existing_pose_numbers",
    "test_a_multilayer_job_uses_the_whole_system",
    "test_wait_returns_when_the_job_is_done",
    "test_wait_rediscovers_crest_log_and_reports_finished",
    "test_wait_says_what_moved",
    "test_wait_takes_crest_conditions",
    "test_show_and_wait_report_the_phase",
    "test_files_summarises_a_job_directory",
    "test_a_job_event_raises_no_notice",
    "test_a_plateaued_live_job_reads_running",
    "test_a_plateaued_live_job_reads_running_through_the_cli",
    "test_unknown_liveness_reads_a_fresh_job_in_full_and_leaves_a_quiet_one",
    "test_an_opened_finished_job_that_is_rerun_reads_running",
    "test_the_rows_have_their_statuses_from_the_first_pass",
    "test_a_long_attention_message_keeps_the_job_rows",
    "test_a_fold_keeps_the_last_job_selected",
    "test_escape_stops_an_animation",
    "test_the_rerun_hint_names_the_job",
    "test_barrier_refuses_a_freq_job_without_thermochemistry",
    "test_barrier_refuses_a_job_that_did_not_finish",
    "test_the_runner_finds_orca_and_stops_what_it_started",
    "test_run_reads_a_per_root_environment",
    "test_run_starts_a_charged_tautomerize_and_carries_the_warning",
    "test_show_says_whether_the_run_had_xtbexe",
    "test_run_with_an_env_file_is_reported_by_show",
    "test_a_launched_job_with_a_dead_pid_is_stopped",
    "test_stop_ends_the_whole_run",
    "test_clean_removes_only_scratch",
    "test_clean_leaves_a_sibling_jobs_files",
    "test_slurm_names_what_the_login_node_cannot_see",
    "test_squeue_lines_parse",
    "test_liveness_names_the_job_not_only_the_directory",
    "test_a_run_says_how_it_stands",
    "test_new_makes_a_job_from_a_structure_file",
    "test_a_one_molecule_run_enumerates_acetaldehydes_keto_enol_shift",
    "test_a_regionless_one_molecule_run_refuses_above_the_nonbond_bound",
    "test_a_one_molecule_run_refuses_a_job_that_states_no_charge",
    "test_a_one_molecule_run_reads_a_multilayer_jobs_total_charge",
    "test_a_first_crest_search_without_consent_stops",
    "test_a_crest_search_outliving_a_chunk_is_waited_on_again",
    "test_a_crest_search_that_dies_in_a_chunk_ends_the_wait",
    "test_the_run_cores_reach_the_starts_and_crest",
    "test_a_candidate_whose_jobs_died_reads_job_failed",
    "test_sigterm_during_an_orca_job_stops_the_run",
    "test_a_stop_signals_only_the_runs_children",
    "test_ctrl_c_during_an_orca_job_stops_the_run",
    "test_ctrl_c_stops_the_queue",
    "test_sigterm_during_a_one_molecule_conf_build_stops_the_member",
    "test_a_stopped_run_shows_what_finished",
    "test_a_stopped_run_resumes_without_repeating",
    "test_sigterm_leaves_the_orca_job_running",
    "test_ctrl_c_stops_the_orca_job",
    "test_a_stop_leaves_a_docking_it_did_not_start",
    "test_a_stopped_job_does_not_read_running",
    "test_a_stopped_job_reads_as_chemchi_stop_leaves_it",
    "test_a_restarted_job_is_not_read_as_stopped",
    "test_one_function_says_how_a_job_ended",
    "test_a_job_file_is_a_job",
    "test_check_reads_a_renamed_runs_job_file",
    "test_check_warns_about_crest_run_state",
    "test_run_and_stop_an_xtb_or_crest_job",
    "test_a_crest_toml_job_is_found",
    "test_a_newer_job_file_has_not_run",
    "test_start_orca_confines_threads_and_openmpi_binding",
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
