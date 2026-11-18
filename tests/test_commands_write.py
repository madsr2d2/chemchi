"""The commands that write a job or a set: derive, edit, new,
build, dock, select, connectivity, changes and sites."""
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
    ACETATE_XYZ,
    BRIDGE,
    DIOL_XYZ,
    DONE,
    MOVE_ATOMS,
    SELECT_ATOMS,
    _CHANGES_SHAPES,
    _CH_COMPLEX,
    _CONVERGED,
    _CYCLE,
    _HOST_ATOMS,
    _HYDRIDE_EC,
    _OPT_FREQ,
    _RADIUS_C,
    _RADIUS_H,
    _ROUTE_SCAN_XTB,
    _Remote,
    _Tree,
    _change_jobs,
    _charged_docker_job,
    _count_passes,
    _crest_copies_prepared,
    _crest_plan,
    _derive,
    _derive_job,
    _dock_guest,
    _dock_host,
    _dying_xtb,
    _explore_entry,
    _fake_conformer_plan,
    _fake_orca,
    _fake_program,
    _fake_xtb_on_path,
    _geom_lines,
    _hydride_set,
    _kill_under,
    _multi_guest_docker_job,
    _one_molecule_proposed_folder,
    _opt,
    _plan_folder,
    _plan_job_names,
    _plan_slow_xtb,
    _plan_two_flexible,
    _prepare_crest,
    _prepare_two_dock_jobs,
    _procs_under,
    _propose_enumerate,
    _push_lengths,
    _push_lines,
    _route_env,
    _route_plan_run,
    _runs_tree,
    _same_x,
    _select_jobs,
    _settle,
    _slow_plan,
    _smiles_run,
    _until,
    _water_formaldehyde_set,
    _water_job,
    _xtb_pool_atoms,
    _xyz_frames,
    bench_arm_standins,
    bench_pair_at,
    docker_job,
    explore_route,
    first_geometry_orders_job,
    irc_tree,
    new_smiles_job,
    one_molecule_plan,
    one_molecule_rigid_folder,
    partner_drafts,
    route_xtb,
    run_json,
    run_chemchi,
    screen_env,
    screen_standin,
    sites_cli,
    pair_request,
    xtb_dock_job,
)
import os
import signal
import subprocess
import sys
import tempfile
from chemchi.core import explore_route as exroute
from chemchi.core import explore_records
from chemchi.core import explore_pools as expools

def _docker_input_without_a_result(root):
    """A hand-written `%DOCKER` input of the kind `chemchi dock` drafts, with
    no output at all: its only geometry is the host's."""
    root.mkdir(parents=True)
    (root / "job.inp").write_text(
        "! XTB ALPB(water)\n%DOCKER\n  GUEST \"guest.xyz\"\n  FIXHOST TRUE\n"
        "  DOCKLEVEL COMPLETE\nEND\n* xyzfile 0 1 host.xyz\n")
    (root / "host.xyz").write_text("4\nhost\n" + _HOST_ATOMS)
    (root / "guest.xyz").write_text("2\n0 1\nO 0.0 0.0 5.0\nO 0.0 0.0 6.4\n")
    return root


def _screen_one_molecule(root, folder):
    """Screen a one-molecule folder with the suite's stand-in xtb."""
    screen = screen_standin(root, {})
    with screen_env(root):
        return explore_route(root, folder, "--screen", "--solvent", "none",
                        "--xtb", str(screen), "--cores", "1")


def _slow_dying_xtb(root):
    from pathlib import Path

    script = Path(root) / "slow-dying-xtb"
    script.write_text(
        f"#!{sys.executable}\n"
        "import os, signal, sys, time\n"
        "if 'dock' in sys.argv[1:]:\n"
        "    print('   * xtb-docking algorithm 6.7.1 (fake, slow)', flush=True)\n"
        "    time.sleep(4)\n"
        "    os.kill(os.getpid(), signal.SIGSEGV)\n"
        + _ROUTE_SCAN_XTB)
    script.chmod(0o755)
    return script


def _slow_plan_with_timeout(root, folder, standins, slow, timeout, *extra):
    return subprocess.Popen(
        [sys.executable, "-c",
         "import sys; from chemchi.core import explore_shared as exshared; "
         f"exshared.STEP_TIMEOUT_S = {timeout}; "
         "from chemchi.cli import main; sys.exit(main(sys.argv[1:]))",
         "--root", str(root), "--liveness", "mtime", "--no-cache",
         "explore", str(folder), "--plan",
         "--orca", str(standins["orca"]), "--xtb", str(slow),
         "--crest", str(standins["crest"]), "--cores", "1", *extra],
        start_new_session=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True, env=child_environment())


def test_show_and_ls_name_the_docked_guest_of_a_multi_guest_job():
    print("\nORCA-DOCKER: show and ls name the docked guest, the number --point takes")
    with _Tree() as t:
        # The docked guest is guest 1; the last section ORCA printed is guest 3's.
        _multi_guest_docker_job(t.root / "docker3", docked=1)
        _multi_guest_docker_job(t.root / "running", complete=(1, 2), docked=None,
                                finished=False)
        code, out, err = t.run("show", "docker3")
        check("show names the docked guest and its own interaction energy, not the last section's pose",
              code == 0 and "guest 1 docked · interaction energy -5.00 kcal/mol" in out
              and "(structure" not in out, out + err)
        code, out, err = t.run("ls")
        line = next((l for l in out.splitlines() if "docker3" in l), "")
        check("ls names the docked guest", "docked guest 1" in line and "best pose" not in line,
              out + err)
        code, out, err = t.run("show", "running")
        check("a running job says how many of its guests are docked so far",
              "2 of 3 guests docked" in out and "(structure" not in out, out + err)


def test_a_docker_pool_reads_every_pose_by_energy():
    print("\nORCA-DOCKER: a pool of three guests reads every pose, numbered by energy")
    from chemchi.core.units import EH_TO_KJ_PER_MOL

    # Each guest's pose file holds structure 1 at Eopt+0.005 and structure 2
    # at Eopt, so the six poses' order by energy is written out here.
    want = [
        (-10.1000000000, "guest 3 · structure 2"),
        (-10.0950000000, "guest 3 · structure 1"),
        (-10.0100000000, "guest 1 · structure 2"),
        (-10.0050000000, "guest 1 · structure 1"),
        (-10.0050000000, "guest 2 · structure 2"),
        (-10.0000000000, "guest 2 · structure 1"),
    ]
    with _Tree() as t:
        _multi_guest_docker_job(t.root / "docker3")

        code, doc, err = t.json("energies", "docker3")
        rows = doc["rows"] if doc else []
        check("energies --json lists every frame of the three pose files, by ascending energy",
              code == 0 and doc is not None and doc["mode"] == "docker"
              and [r["point"] for r in rows] == [1, 2, 3, 4, 5, 6]
              and [r["label"] for r in rows] == [label for _e, label in want]
              and all(abs(r["energy_eh"] - e) < 1e-9 for r, (e, _l) in zip(rows, want)),
              f"{code} {doc} {err}")
        check("point 1 is the lowest pose, with dE from it and guest 3's interaction energy",
              rows and rows[0]["dE_kj_mol"] == 0.0
              and rows[0]["monitors"]["Einter_kcal_mol"] == -15.0
              and all(abs(r["dE_kj_mol"] - (e - want[0][0]) * EH_TO_KJ_PER_MOL) < 1e-3
                      for r, (e, _l) in zip(rows, want)),
              f"{rows}")

        code, doc, err = t.json("geom", "docker3", "--point", "1")
        point = doc["point"] if doc else {}
        check("geom --point 1 is that lowest pose, from guest 3's own pose file",
              code == 0 and point.get("source") == "job.docker.struc3.all.optimized.xyz"
              and point.get("energy_eh") == -10.1
              and doc["atoms"][4] == ["O", 0.0, 0.0, 30.0],
              f"{code} {doc} {err}")


def test_derive_from_a_docker_result_without_a_final_charge_line():
    print("\nderive: a DOCKER output with no Final charge line uses the guest file's comment")
    with _Tree() as t:
        docker_job(t.root / "docker")
        code, out, err = t.run("derive", "docker", "--point", "2", "--keywords",
                               "! r2SCAN-3c Opt", "--no-focus",
                               "--draft", str(t.root / "d_plain"))
        written = (t.root / "d_plain" / "job.inp").read_text()
        check("a comment that opens with no charge pair gives the host's 0 1, "
              "with no %DOCKER block",
              code == 0 and "* xyzfile 0 1 job.xyz" in written and "DOCKER" not in written,
              f"{code} {written!r} {out}{err}")
        check("the draft warns that the multiplicity was assumed, and not that the "
              "guest file is missing",
              "was assumed" in out and "guest.xyz" not in out, out)

        # The same fixture whose guest file's comment line opens with -1 1.
        docker_job(t.root / "docker_anion")
        (t.root / "docker_anion" / "guest.xyz").write_text(
            "2\n-1 1\nO 0.0 0.0 5.0\nO 0.0 0.0 6.4\n")
        code, out, err = t.run("derive", "docker_anion", "--point", "2", "--keywords",
                               "! r2SCAN-3c Opt", "--no-focus",
                               "--draft", str(t.root / "d_anion"))
        written = (t.root / "d_anion" / "job.inp").read_text()
        check("a comment that opens with -1 1 gives the host's 0 1 plus -1: -1 1, "
              "with no %DOCKER block",
              code in (0, 1) and "* xyzfile -1 1 job.xyz" in written
              and "DOCKER" not in written,
              f"{code} {written!r} {out}{err}")


def test_derive_every_mode_carries_the_docker_complex_charge():
    print("\nderive: every mode writing a charge from a DOCKER geometry uses the complex's")
    with _Tree() as t:
        _charged_docker_job(t.root / "docker3")

        code, out, err = t.run("derive", "docker3", "--point", "1",
                               "--scan-distance", "4", "5", "2.0", "5", "--keywords",
                               "! r2SCAN-3c Opt", "--no-focus",
                               "--draft", str(t.root / "d_scan"))
        written = (t.root / "d_scan" / "job.inp").read_text()
        check("a --scan-distance draft carries -1 1 and no %DOCKER block",
              code == 0 and "* xyzfile -1 1 job.xyz" in written and "DOCKER" not in written,
              f"{code} {written!r} {out}{err}")

        code, out, err = t.run("derive", "docker3", "--point", "1", "--single-point",
                               "--keywords", "! r2SCAN-3c", "--no-focus",
                               "--draft", str(t.root / "d_sp"))
        written = (t.root / "d_sp" / "job.inp").read_text()
        check("a --single-point draft carries -1 1 and no %DOCKER block",
              code == 0 and "* xyzfile -1 1 job.xyz" in written and "DOCKER" not in written,
              f"{code} {written!r} {out}{err}")

        code, out, err = t.run("derive", "docker3", "--point", "1", "--crest", "imtd-gc",
                               "--method", "gfn2", "--no-focus",
                               "--draft", str(t.root / "d_crest"))
        toml = (t.root / "d_crest" / "job.toml").read_text()
        check("a --crest job takes the complex's charge and multiplicity",
              code == 0 and "chrg = -1" in toml and "uhf = 0" in toml,
              f"{code} {toml!r} {out}{err}")

        # 39 electrons: charge 0 with multiplicity 2 is the pair `check` accepts.
        code, out, err = t.run("derive", "docker3", "--point", "1", "--crest", "imtd-gc",
                               "--method", "gfn2", "--charge", "0", "--mult", "2",
                               "--no-focus", "--draft", str(t.root / "d_crest_given"))
        toml = (t.root / "d_crest_given" / "job.toml").read_text()
        check("an explicit --charge and --mult win over the complex's",
              code == 0 and "chrg = 0" in toml and "uhf = 1" in toml,
              f"{code} {toml!r} {out}{err}")


def test_dock_writes_a_checked_docker_job():
    print("\ndock: a host, a guest ensemble and a guest-first bias, checked and not run")
    from chemchi.core.geometry import read_xyz, read_xyz_frames

    with _Tree() as t:
        _dock_host(t.root / "host")
        _dock_guest(t.root / "guest")

        code, out, err = t.run("dock", "--orca-docker", "host", "guest", "--host-atom", "0",
                               "--guest-atom", "2", "--guest-points", "1,2,3",
                               "--solvent", "water", "--no-focus",
                               "--draft", str(t.root / "ec"))
        written = (t.root / "ec" / "job.inp").read_text()
        check("the input carries the GFN2 method with ALPB, the guest file and a "
              "guest-first bias",
              code == 0 and "! XTB ALPB(water)" in written
              and 'GUEST "guest.xyz"' in written and "BIAS {B 2 0} end" in written,
              f"{code} {written!r} {out}{err}")
        check("the * line names the host's geometry and charge, with no %pal block",
              "* xyzfile 0 1 host.xyz" in written and "%pal" not in written, written)
        check("host.xyz is the host's geometry, 3 atoms",
              len(read_xyz(t.root / "ec" / "host.xyz")) == 3, written)
        guest_frames = read_xyz_frames(t.root / "ec" / "guest.xyz")
        check("guest.xyz holds three records, and each comment line is the guest's -1 1",
              len(guest_frames) == 3
              and all(comment == "-1 1" for comment, _atoms in guest_frames)
              and all(len(atoms) == 3 for _comment, atoms in guest_frames),
              f"{guest_frames!r}")
        check("check accepts the draft", code == 0 and "0 error(s)" in out, out + err)
        check("the text prints the EC atom numbers: the host atom and 3 + the guest atom",
              "EC atoms   0 5 (host atom 0, guest atom 2 at 3 + 2)" in out.splitlines(),
              out)
        check("the draft holds only the input and the two geometries: it started nothing",
              sorted(p.name for p in (t.root / "ec").iterdir())
              == ["guest.xyz", "host.xyz", "job.inp"],
              sorted(p.name for p in (t.root / "ec").iterdir()))

        code, out, err = t.run("notes", "ec")
        check("the Note carries the docking job, its provenance and the EC atom numbers",
              code == 0 and "the docking job:" in out and "chemchi dock: host" in out
              and "guest" in out and "EC atoms: 0 5" in out, out + err)

        code, out, err = t.run("dock", "--orca-docker", "host", "guest", "--host-atom", "1",
                               "--guest-atom", "0", "--guest-points", "1",
                               "--method", "gfnff", "--no-focus",
                               "--draft", str(t.root / "ec_ff"))
        written = (t.root / "ec_ff" / "job.inp").read_text()
        check("gfnff writes ! GFN-FF with no DOCK( and no ALPB without --solvent",
              code == 0 and "! GFN-FF" in written and "DOCK(" not in written
              and "ALPB" not in written and "BIAS {B 0 1} end" in written,
              f"{code} {written!r} {out}{err}")

        # A CREST host: its lowest conformer by default, conformer 2 with
        # --host-point 2; a guest with no --guest-points takes its one latest
        # geometry.
        _dock_guest(t.root / "crest_host", charge=0)
        code, out, err = t.run("dock", "--orca-docker", "crest_host", "host", "--host-atom", "0",
                               "--guest-atom", "0", "--no-focus",
                               "--draft", str(t.root / "d_crest_default"))
        default_host = read_xyz(t.root / "d_crest_default" / "host.xyz")
        one_guest = read_xyz_frames(t.root / "d_crest_default" / "guest.xyz")
        check("a CREST host takes its lowest conformer, and a guest with no points its "
              "latest geometry, one record",
              code == 0 and default_host[0][3] == 0.0 and len(one_guest) == 1
              and len(one_guest[0][1]) == 3,
              f"{code} {default_host!r} {one_guest!r} {out}{err}")
        code, out, err = t.run("dock", "--orca-docker", "crest_host", "host", "--host-atom", "1",
                               "--guest-atom", "0", "--host-point", "2", "--no-focus",
                               "--draft", str(t.root / "d_crest_two"))
        second_host = read_xyz(t.root / "d_crest_two" / "host.xyz")
        check("--host-point 2 takes conformer 2",
              code == 0 and second_host[0][3] == 0.1,
              f"{code} {second_host!r} {out}{err}")

        code, doc, err = t.json("dock", "--orca-docker", "host", "guest", "--host-atom", "0",
                                "--guest-atom", "2", "--guest-points", "1,2",
                                "--no-focus", "--draft", str(t.root / "ec_json"))
        check("--json gives exactly the dock document, its draft meaning derive's",
              code == 0 and doc is not None
              and set(doc) == {"schema", "host", "guest", "bias", "topology_check",
                               "ec_atoms", "draft"}
              and doc["topology_check"] is True
              and set(doc["host"]) == {"job", "point", "atoms", "charge", "mult"}
              and set(doc["guest"]) == {"job", "points", "atoms", "charge", "mult"}
              and set(doc["bias"]) == {"host_atom", "guest_atom"}
              and doc["ec_atoms"] == [0, 5] and doc["guest"]["points"] == [1, 2]
              and set(doc["draft"]) == {"directory", "input", "guest_file", "warnings",
                                        "check", "focus_queued"},
              f"{code} {doc} {err}")


def test_dock_with_no_atoms_writes_no_bias():
    print("\ndock: with neither atom the DOCKER job carries no BIAS block")
    from chemchi.core.geometry import read_xyz_frames

    with _Tree() as t:
        _dock_host(t.root / "host")
        _dock_guest(t.root / "guest")

        code, out, err = t.run("dock", "--orca-docker", "host", "guest", "--guest-points", "1,2,3",
                               "--no-focus", "--draft", str(t.root / "ec_free"))
        written = (t.root / "ec_free" / "job.inp").read_text()
        check("the input has no BIAS block and check accepts it",
              code == 0 and "BIAS" not in written and "0 error(s)" in out,
              f"{code} {written!r} {out}{err}")
        check("the input still names the guest file and the host geometry",
              'GUEST "guest.xyz"' in written and "* xyzfile 0 1 host.xyz" in written
              and len(read_xyz_frames(t.root / "ec_free" / "guest.xyz")) == 3, written)
        check("the text says the docking has no bias and prints no EC atoms",
              "bias       none: DOCKER docks without a bias" in out
              and "EC atoms" not in out, out + err)

        code, doc, err = t.json("dock", "--orca-docker", "host", "guest", "--guest-points", "1",
                                "--no-focus", "--draft", str(t.root / "ec_free_json"))
        check("--json says there is no bias and no EC atom pair",
              code == 0 and doc is not None and doc["bias"] is None
              and doc["ec_atoms"] == [], f"{code} {doc} {err}")


def test_dock_without_the_topology_check():
    print("\n#297: a docking job DOCKER's topology check emptied is flagged, and "
          "dock --no-topology-check writes one that keeps the reacted poses")
    with _Tree() as t:
        _dock_host(t.root / "host")
        _dock_guest(t.root / "guest")
        code, out, err = t.run("dock", "--orca-docker", "host", "guest", "--host-atom", "0",
                               "--guest-atom", "2", "--guest-points", "1",
                               "--no-topology-check", "--no-focus",
                               "--draft", str(t.root / "ec"))
        written = (t.root / "ec" / "job.inp").read_text()
        check("the block carries TOPOCHECK FALSE beside the bias, and the input checks",
              code == 0 and "  BIAS {B 2 0} end\n  TOPOCHECK FALSE\nEND\n" in written
              and "0 error(s)" in out, f"{code} {written!r} {out}{err}")
        check("and the text says the topology is not checked",
              "topology   not checked: a pose whose bonds changed is kept"
              in out.splitlines(), out)
        code, doc, err = t.json("dock", "--orca-docker", "host", "guest", "--host-atom", "0",
                                "--guest-atom", "2", "--guest-points", "1",
                                "--no-topology-check", "--no-focus",
                                "--draft", str(t.root / "ec_json"))
        check("--json says so", doc is not None and doc["topology_check"] is False,
              f"{doc} {err}")

        # The docking job as DOCKER ends it when every pose broke the topology.
        (t.root / "ec" / "job.out").write_text(
            "    1      topology broken                      0.01\n"
            "DOCKER: All geometry optimizations failed,\n"
            "        It seems like the topology was considered broken\n"
            "        The current docking will be considered invalid.\n"
            "[file orca_main/run.cpp, line 1]: ORCA finished with error return - "
            "aborting the run\n")
        code, doc, err = t.json("show", "ec")
        job = (doc or {}).get("job") or {}
        codes = [flag["code"] for flag in job.get("attention") or []]
        check("show calls it failed, with DOCKER's line first, and flags the check",
              job.get("status") == "failed"
              and job.get("crash_lines", [""])[0].startswith(
                  "DOCKER: All geometry optimizations failed")
              and codes == ["failed", "docker_topology"], f"{job} {err}")
        code, out, err = t.run("show", "ec")
        check("and its text names the flag that keeps the poses",
              "dock --no-topology-check" in out, out)


def test_dock_refuses_a_bad_request():
    print("\ndock: every bad request exits 2, names its reason and writes no directory")
    with _Tree() as t:
        _dock_host(t.root / "host")
        _dock_guest(t.root / "guest")
        bare = t.root / "nocharge"
        bare.mkdir()
        (bare / "job.inp").write_text("! XTB Opt\n")

        base = ["dock", "--orca-docker", "host", "guest", "--host-atom", "0", "--guest-atom", "0",
                "--guest-points", "1"]
        cases = [
            (["--host-atom", "99"], "out of range"),
            (["--guest-atom", "99"], "out of range"),
            (["--guest-points", "1,4"], "3"),
            (["--guest-points", ""], "--guest-points"),
            (["--host-point", "4"], "point 4"),
            (["--method", "r2scan-3c"], "invalid choice"),
            (["--solvent", "CPCM(water)"], "plain solvent"),
            (["--solvent", "ALPB(water)"], "plain solvent"),
        ]
        for k, (extra, reason) in enumerate(cases):
            draft = t.root / f"refused_{k}"
            # Replace the flag the case is about, when it is one of the base's.
            argv = list(base)
            for flag in ("--host-atom", "--guest-atom"):
                if flag in extra:
                    i = argv.index(flag)
                    argv[i:i + 2] = extra
                    extra = []
                    break
            code, out, err = t.run(*argv, *extra, "--no-focus", "--draft", str(draft))
            check(f"{extra or argv[2:]}: refused with its reason and no directory",
                  code == 2 and reason in err and not draft.exists(),
                  f"{code} {out!r} {err!r}")

        for k, atom_flag in enumerate(("--host-atom", "--guest-atom")):
            draft = t.root / f"refused_one_atom_{k}"
            code, out, err = t.run("dock", "--orca-docker", "host", "guest", atom_flag, "0",
                                   "--guest-points", "1", "--no-focus", "--draft",
                                   str(draft))
            check(f"{atom_flag} without the other is refused with its reason and no "
                  "directory",
                  code == 2 and "--host-atom and --guest-atom" in err and not draft.exists(),
                  f"{code} {out!r} {err!r}")

        for side, argv in (("host", ["dock", "--orca-docker", "nocharge", "guest",
                                     "--host-atom", "0", "--guest-atom", "0"]),
                           ("guest", ["dock", "--orca-docker", "host", "nocharge",
                                      "--host-atom", "0", "--guest-atom", "0"])):
            draft = t.root / f"refused_{side}_charge"
            code, out, err = t.run(*argv, "--no-focus", "--draft", str(draft))
            check(f"a {side} whose charge is not known is refused, naming it",
                  code == 2 and "charge and multiplicity are not known" in err
                  and not draft.exists(), f"{code} {out!r} {err!r}")

    with _Remote() as r:
        tmp = r.root.parent
        code, out, err = run_chemchi(["--root", r.spec, "dock", "--orca-docker",
                                   "opt_done", "opt_done",
                                   "--host-atom", "0", "--guest-atom", "0",
                                   "--draft", str(tmp / "remote_dock")])
        check("dock refuses a remote root and writes no directory",
              code == 2 and "works only on a local root" in err
              and not (tmp / "remote_dock").exists(), f"{code} {out!r} {err!r}")


def test_dock_writes_an_xtb_job():
    print("\ndock: the default form writes one xtb dock command job per guest "
          "conformer, and starts nothing")
    import shlex

    with _Tree() as t:
        _dock_host(t.root / "host")
        _dock_guest(t.root / "guest")
        code, out, err = t.run("dock", "host", "guest", "--guest-points", "1,2",
                               "--solvent", "water", "--no-focus",
                               "--draft", str(t.root / "dock"))
        job = t.root / "dock" / "g1"
        line = (job / "job.xtb").read_text().splitlines()[-1]
        tokens = shlex.split(line)
        check("the job is an xtb dock command with --gfn2, --nfinal 15, the "
              "complex's charge and multiplicity, and --alpb",
              code == 0 and tokens[:4] == ["xtb", "dock", "host.xyz", "guest.xyz"]
              and "--gfn2" in tokens and "--nfinal" in tokens
              and tokens[tokens.index("--nfinal") + 1] == "15"
              and tokens[tokens.index("--chrg") + 1] == "-1"
              and tokens[tokens.index("--uhf") + 1] == "0"
              and tokens[tokens.index("--alpb") + 1] == "water",
              f"{code} {tokens} {out}{err}")
        check("the job holds no $directed and no %DOCKER block",
              "$directed" not in (job / "job.xtb").read_text()
              and "%DOCKER" not in (job / "job.xtb").read_text(),
              (job / "job.xtb").read_text())
        check("two guest points give two g folders, each with the host and its "
              "guest geometry",
              sorted(path.name for path in (t.root / "dock").iterdir()) == ["g1", "g2"]
              and (job / "host.xyz").is_file() and (job / "guest.xyz").is_file(),
              sorted(path.name for path in (t.root / "dock").iterdir()))
        check("nothing was started: no job.out and no final structures",
              not (job / "job.out").exists()
              and not (job / "final_structures.xyz").exists(),
              sorted(path.name for path in job.iterdir()))


def test_dock_orca_docker_keeps_the_docker_job():
    print("\ndock: --orca-docker keeps the DOCKER job, and its flags need it")
    with _Tree() as t:
        _dock_host(t.root / "host")
        _dock_guest(t.root / "guest")
        for extra in (["--host-atom", "0", "--guest-atom", "0"],
                      ["--method", "gfn2"], ["--no-topology-check"]):
            code, out, err = t.run("dock", "host", "guest", *extra,
                                   "--guest-points", "1", "--no-focus",
                                   "--draft", str(t.root / "refused"))
            check(f"{' '.join(extra)} without --orca-docker is refused",
                  code == 2 and "--orca-docker" in err
                  and not (t.root / "refused").exists(),
                  f"{code} {out!r} {err!r}")


def test_an_unfinished_xtb_docking_holds_no_pose():
    print("\n#358: a docking with no normal termination holds no pose")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        dock = root / "dock"
        job = xtb_dock_job(dock, 1, [(-41.0, _xtb_pool_atoms(1.0))])
        (job / "job.out").write_text("abnormal termination of xtb\n")
        check("the failed job's final structures are not a pose",
              expools.dock_pool(dock) == [], f"{expools.dock_pool(dock)}")
        never = root / "never" / "g1"
        never.mkdir(parents=True)
        (never / "final_structures.xyz").write_text(
            "6\n-41.0\n" + "".join(
                f"{element} {x:.8f} {y:.8f} {z:.8f}\n"
                for element, x, y, z in _xtb_pool_atoms(1.0)))
        check("a job that never ran holds no pose either",
              expools.dock_pool(never.parent) == [], "no pose")


def test_a_docking_killed_by_a_signal_names_the_build():
    print("\n#358: an xtb docking killed by SIGSEGV names the build it needs")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job = root / "dock" / "g1"
        job.mkdir(parents=True)
        (job / "job.xtb").write_text(
            "xtb dock host.xyz guest.xyz --gfn2 --nfinal 15 --chrg 0 --uhf 0\n")
        (job / "host.xyz").write_text("1\nhost\nC 0.0 0.0 0.0\n")
        (job / "guest.xyz").write_text("1\nguest\nC 3.0 0.0 0.0\n")
        binary = root / "xtb"
        binary.write_text(f"#!{sys.executable}\n"
                          "import os, signal, sys\n"
                          "if '--version' in sys.argv:\n"
                          "    print(' * xtb version 6.7.0 (fake)')\n"
                          "    sys.exit(0)\n"
                          "os.kill(os.getpid(), signal.SIGSEGV)\n")
        binary.chmod(0o755)
        code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "run", str(job), "--xtb",
                                   str(binary)])
        check("the run exits 1 and names xtb 6.7.0 and PR #1089",
              code == 1 and "6.7.0" in (out + err) and "PR #1089" in (out + err),
              f"{code} {(out + err).strip()[:400]}")


def test_derive_from_a_docker_input_with_no_result_is_unchanged():
    print("\nderive: a %DOCKER input with no result keeps its block and its charge")
    with _Tree() as t:
        _docker_input_without_a_result(t.root / "dock_draft")
        # A GFN level: the draft keeps `%DOCKER`, and `check` (#172) errors on
        # a DOCKER input whose `!` line names none, which would make `derive`
        # exit 1 for a reason this test is not about.
        code, out, err = t.run("derive", "dock_draft", "--keywords", "! XTB Opt",
                               "--no-focus", "--draft", str(t.root / "d_kept"))
        written = (t.root / "d_kept" / "job.inp").read_text()
        check("the draft keeps the %DOCKER block and the input's 0 1, and warns that the "
              "guest file is beside the source",
              code == 0 and "%DOCKER" in written and '* xyzfile 0 1 job.xyz' in written
              and "the input names guest.xyz" in out,
              f"{code} {written!r} {out}{err}")


def test_escape_removes_one_edit_and_says_what_remains():  # noqa: PLR0915
    print("\nescape removes the newest pending edit, one per press; the pane "
          "draws the rest with the picks and group untouched, and the notice "
          "names how many remain (#122)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core.geometry import measure
    from chemchi.tui.app import MonitorApp

    async def drive(root):  # noqa: PLR0915
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and pane.session.job is not None
                       and pane.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            seen = []
            real = app.notify
            app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]
            title = lambda: pane.border_title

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

            pane.set_group(frozenset({2}))
            await pick("1 0 2")
            await type_value("120")
            await pick("0 1")
            await type_value("1.1")
            await pick("0 2")
            await type_value("1.5")
            first, second, third = pane.session.edits
            check("three edits are pending before the first press",
                  len(pane.session.edits) == 3 and pane.session.live_edit is third,
                  f"{len(pane.session.edits)} {pane.session.live_edit}")

            # Pick the middle edit's atoms: escape still removes the newest,
            # and the edit before it is left live, so no re-pick hint is due.
            await pick("0 1")
            seen.clear()
            picks, group = pane.session.picks, pane.session.group
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("the first press removes the newest edit, draws the one before "
                  "it, keeps the picks and the group, and says two remain",
                  len(pane.session.edits) == 2
                  and pane.session.edits == [first, second]
                  and pane.session.live_edit is second
                  and pane.session.atoms is second.result.atoms
                  and abs(measure(pane.session.atoms, (0, 1))[1] - 1.1) < 1e-9
                  and pane.session.picks == picks and pane.session.group == group
                  and seen == ["2 edits remain"]
                  and title().endswith(
                      "DRAFT 2 edits · newest set distance 0-1 to 1.100 Å "
                      "(was 0.960 Å) · +/- step, w write, esc removes newest"),
                  f"{len(pane.session.edits)} {pane.session.atoms} {seen!r} "
                  f"{pane.session.picks} {pane.session.group} {title()!r}")

            # Leaving the popped edit's picks makes the newest not live, so the
            # notice says how to make it steppable again.
            await pick("0 2")
            seen.clear()
            picks, group = pane.session.picks, pane.session.group
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("the second press removes the newest edit again and says one "
                  "remains with the re-pick hint",
                  len(pane.session.edits) == 1
                  and pane.session.edits == [first]
                  and pane.session.live_edit is None
                  and pane.session.atoms is first.result.atoms
                  and pane.session.picks == picks and pane.session.group == group
                  and seen == ["1 edit remains, re-pick to step the newest"]
                  and "DRAFT set angle 1-0-2 to 120.0° (was 104.5°) · w write, "
                      "esc removes newest" in title()
                  and "+/- step" not in title(),
                  f"{len(pane.session.edits)} {pane.session.atoms} {seen!r} "
                  f"{pane.session.picks} {pane.session.group} {title()!r}")

            seen.clear()
            picks, group = pane.session.picks, pane.session.group
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("the third press removes the last edit and says the draft was "
                  "discarded, keeping the picks and the group",
                  not pane.session.edits and "DRAFT" not in title()
                  and pane.session.picks == picks and pane.session.group == group
                  and seen == ["draft discarded"],
                  f"{pane.session.edits} {pane.session.picks} {pane.session.group} "
                  f"{seen!r} {title()!r}")

            # With no edits left one press takes the next step in the order.
            picks, group = pane.session.picks, pane.session.group
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("with no edits left escape clears the picks, keeping the group",
                  pane.session.picks == () and pane.session.group == group,
                  f"{pane.session.picks} {pane.session.group}")
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("then it clears the group",
                  pane.session.group == frozenset(),
                  f"{pane.session.group}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_edit_writes_a_checked_geometry():
    print("\nedit: a checked copy of a geometry, with the refusals that matter")
    import tempfile
    from pathlib import Path

    from chemchi.core.geometry import read_xyz

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]
    G = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("O", 2.1, 1.2, 0.0),
         ("O", 2.1, -1.9, 0.0), ("H", -0.5, 0.9, 0.0), ("H", -0.5, -0.9, 0.0)]

    def block(atoms):
        return ("CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
                + "".join(f"  {el}      {x:.6f}    {y:.6f}    {z:.6f}\n"
                          for el, x, y, z in atoms))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        out = root / "out"
        out.mkdir()
        for name, atoms in (("f", F), ("g", G)):
            d = root / name
            d.mkdir()
            (d / "job.inp").write_text(
                "! B97-3c Opt\n* xyz 0 1\n"
                + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in atoms) + "*\n")
        ml = root / "ml"
        ml.mkdir()
        (ml / "job.inp").write_text(
            "! QM/XTB B97-3c Opt\n%qmmm\n  QMAtoms {0 1} end\n"
            "  Charge_Total 0\n  Mult_Total 1\nend\n* xyz 0 1\n*\n")
        (ml / "job.out").write_text("QM1 Subsystem                    ...  0 1\n"
                                    + block(G) + "\n" + DONE + "\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out_text, err = run_chemchi([*argv, "edit", "f", "--rotate-bond", "0", "1", "90",
                                        "-o", str(out / "r.xyz")])
        check("a rotation writes the file and names the motion, the atoms and the contact",
              code == 0 and out_text.splitlines() == [
                  "rotate bond 0-1 by +90.0°",
                  "moved 2 of 5 atoms, the 0 side; --move 1 moves the other 3",
                  "closest new contact: 2 H-3 O 2.872 Å",
                  f"wrote {out / 'r.xyz'} (5 atoms)"],
              f"{code} {(out_text + err)!r}")

        atoms = read_xyz(out / "r.xyz")
        check("the new XYZ holds the turned geometry and says where it came from",
              atoms is not None and len(atoms) == 5
              and (atoms[2][0],) + tuple(round(v, 6) for v in atoms[2][1:]) == ("H", -0.5, 0.0, -1.0)
              and (out / "r.xyz").read_text().splitlines()[1]
              == "f · input geometry · rotate bond 0-1 by +90.0°",
              f"{atoms}")

        code, doc, err = run_json([*argv, "edit", "f", "--set-dihedral", "2", "0", "1", "3", "-60",
                                "-o", str(out / "d.xyz")])
        check("--json reports the value reached, the moved atoms and the file written",
              doc is not None and code == 0 and doc["after"] == -60.0 and doc["moved"] == [0, 2]
              and doc["written"] == str(out / "d.xyz") and doc["new_bonds"] == [],
              f"{code} {doc} {err}")

        code, out_text, err = run_chemchi([*argv, "edit", "g", "--rotate-bond", "0", "1", "180",
                                        "-o", str(out / "x.xyz")])
        check("a new bond is named and refused, and nothing is written",
              code == 2 and "new bond: 2 O-3 O 0.700 Å" in out_text
              and "refused: the edit makes 1 new bond; nothing written "
                  "(--allow-new-bonds writes it anyway)" in err
              and not (out / "x.xyz").exists(),
              f"{code} {(out_text + err)!r}")

        code, out_text, err = run_chemchi([*argv, "edit", "g", "--rotate-bond", "0", "1", "180",
                                        "--allow-new-bonds", "-o", str(out / "x.xyz")])
        check("--allow-new-bonds writes it anyway",
              code == 0 and (out / "x.xyz").exists(), f"{code} {(out_text + err)!r}")

        before = (out / "r.xyz").read_text()
        code, out_text, err = run_chemchi([*argv, "edit", "f", "--rotate-bond", "0", "1", "10",
                                        "-o", str(out / "r.xyz")])
        check("an existing file is refused and left untouched",
              code == 2 and "exists: chemchi edit never overwrites a file" in err
              and (out / "r.xyz").read_text() == before,
              f"{code} {(out_text + err)!r}")

        code_a, out_a, err_a = run_chemchi([*argv, "edit", "f", "--rotate-bond", "0", "3", "10",
                                         "-o", str(out / "n.xyz")])
        code_b, out_b, err_b = run_chemchi([*argv, "edit", "f", "--rotate-bond", "0", "1", "abc",
                                         "-o", str(out / "n.xyz")])
        check("atoms that are not bonded, and a value that is not a number, are refused",
              code_a == 2 and "atoms 0 and 3 are not bonded: 2.24 Å apart" in err_a
              and code_b == 2 and "not a number: 'abc'" in err_b,
              f"{code_a} {err_a!r} {code_b} {err_b!r}")

        code, out_text, err = run_chemchi([*argv, "edit", "ml", "--rotate-bond", "0", "1", "90",
                                        "-o", str(out / "m.xyz")])
        check("a multilayer job splits the moved atoms into QM and environment",
              code == 0 and out_text.splitlines()[1]
              == "moved 2 of 6 atoms, the 1 side (1 QM, 1 environment); "
                 "--move 0 moves the other 3",
              f"{code} {(out_text + err)!r}")


def test_edit_moves_a_group():
    print("\nedit --move-group: a rigid group move through the other edits' paths")
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.core.geometry import read_xyz


    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        # The draft below steers a TUI of this process: its state must not be
        # the person's own.
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            mv = root / "mv"
            mv.mkdir(parents=True)
            (mv / "job.inp").write_text(
                "! B97-3c\n* xyz 0 1\n"
                + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in MOVE_ATOMS) + "*\n")
            argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

            code, out_text, err = run_chemchi([
                *argv, "edit", "mv", "--move-group", "2:4", "--away-from", "0:1", "--by", "1",
                "-o", str(root / "out.xyz")])
            check("a group move names the move, the atoms and the closest new contact",
                  code == 0 and out_text.splitlines()[:3] == [
                      "move 3 atoms (2:4) +1.00 Å away from 0:1",
                      "moved 3 of 6 atoms, along (1.000, 0.000, 0.000)",
                      "closest new contact: 3 H-5 He 2.043 Å"]
                  and out_text.splitlines()[-1] == f"wrote {root / 'out.xyz'} (6 atoms)",
                  f"{code} {(out_text + err)!r}")

            atoms = read_xyz(root / "out.xyz")
            check("the rigid move lands the O at x = 5.0 and leaves the other atoms alone",
                  atoms is not None and len(atoms) == 6
                  and tuple(round(v, 9) for v in atoms[2][1:]) == (5.0, 0.0, 0.0)
                  and atoms[0] == MOVE_ATOMS[0] and atoms[5] == MOVE_ATOMS[5],
                  f"{atoms}")

            code, out_text, err = run_chemchi([
                *argv, "edit", "mv", "--move-group", "2:4", "--away-from", "0:1", "--by", "-1",
                "-o", str(root / "out2.xyz")])
            check("a move that makes a new bond is refused and writes nothing",
                  code == 2 and "refused: the edit makes 1 new bond" in err
                  and not (root / "out2.xyz").exists(),
                  f"{code} {(out_text + err)!r}")

            code, doc, err = run_json([
                *argv, "edit", "mv", "--move-group", "2:4", "--away-from", "0:1",
                "--until-clear", "2.8", "-o", str(root / "out3.xyz")])
            check("--json reports the group, the reference, the sweep and the atoms passed",
                  doc is not None and code == 0
                  and doc["edit"] == {
                      "kind": "move-group", "atoms": [2, 3, 4], "value": 6.3,
                      "away_from": [0, 1], "until_clear": 2.8,
                      "direction": [1.0, 0.0, 0.0], "passed": [5]}
                  and doc["before"] is None and doc["after"] is None and doc["fixed_side"] is None,
                  f"{code} {doc} {err}")

            code, out_text, err = run_chemchi([
                *argv, "edit", "mv", "--move-group", "2:4", "--away-from", "0:1",
                "--until-clear", "2.8", "-o", str(root / "out4.xyz")])
            check("a sweep names the atoms it passes closer than the limit to",
                  code == 0
                  and "on the way it passes closer than 2.80 Å to: 5 He" in out_text,
                  f"{code} {(out_text + err)!r}")

            code, out_text, err = run_chemchi([
                *argv, "edit", "mv", "--move-group", "2:3", "--away-from", "0:1", "--by", "1",
                "-o", str(root / "x.xyz")])
            check("a group bonded to the rest is refused",
                  code == 2 and "the group is bonded to the rest" in err
                  and not (root / "x.xyz").exists(),
                  f"{code} {(out_text + err)!r}")

            code, out_text, err = run_chemchi([
                *argv, "edit", "mv", "--rotate-bond", "0", "1", "10", "--by", "1",
                "-o", str(root / "x.xyz")])
            check("--by without --move-group is refused",
                  code == 2 and "--away-from, --by and --until-clear go with --move-group" in err,
                  f"{code} {(out_text + err)!r}")

            code, out_text, err = run_chemchi([
                *argv, "edit", "mv", "--move-group", "2:4", "--by", "1",
                "-o", str(root / "x.xyz")])
            check("--move-group without --away-from is refused",
                  code == 2 and "--move-group needs --away-from" in err,
                  f"{code} {(out_text + err)!r}")

            code, out_text, err = run_chemchi([
                *argv, "edit", "mv", "--move-group", "2:4", "--away-from", "0:1",
                "-o", str(root / "x.xyz")])
            check("--move-group with neither --by nor --until-clear is refused",
                  code == 2 and "--move-group needs --by or --until-clear" in err,
                  f"{code} {(out_text + err)!r}")

            code, out_text, err = run_chemchi([
                *argv, "edit", "mv", "--move-group", "2:4", "--away-from", "0:1",
                "--by", "1", "--until-clear", "2", "-o", str(root / "x.xyz")])
            check("--by with --until-clear is refused: they exclude each other",
                  code == 2 and "--by and --until-clear cannot be combined: give one" in err
                  and not (root / "x.xyz").exists(),
                  f"{code} {(out_text + err)!r}")

            code, out_text, err = run_chemchi([
                *argv, "edit", "mv", "--move-group", "2:4", "--away-from", "0:1", "--by", "1",
                "--move", "0", "-o", str(root / "x.xyz")])
            check("--move does not apply to --move-group",
                  code == 2 and "--move does not apply to --move-group" in err,
                  f"{code} {(out_text + err)!r}")

            steer.write_json(steer.view_path(), {
                "schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                "root": str(root.resolve()), "updated_unix_s": _time.time(),
                "job": {"label": "mv", "file": str(mv / "job.inp")},
                "geometry": {"shown": "input geometry", "following": True, "args": []},
                "atoms_shown": 6, "mode": None,
                "selection": [], "selection_atoms": [],
                "group": [2, 3, 4],
                "focus": None,
            })
            code, out_text, err = run_chemchi([
                *argv, "edit", "mv", "--move-group", "2:4", "--away-from", "0:1", "--by", "1",
                "--draft", str(root / "mv_out")])
            focus = steer.read_json(steer.focus_path(os.getpid()))
            atoms = read_xyz(root / "mv_out" / "job.xyz")
            check("--draft writes the moved geometry and asks the TUI to show the group",
                  code == 0 and atoms is not None
                  and tuple(round(v, 9) for v in atoms[2][1:]) == (5.0, 0.0, 0.0)
                  and (root / "mv_out" / "job.inp").is_file()
                  and focus is not None and focus["group"] == [2, 3, 4] and focus["atoms"] == [],
                  f"{code} {(out_text + err)!r} {focus}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_derive_writes_a_child_job():
    print("\nderive: a new checked job from a source geometry, with new keywords")
    with _Tree() as t:
        child = t.root / "opt_done_freq"
        code, out_text, err = run_chemchi([
            *t.args, "derive", "opt_done", "--keywords", "! B97-3c Freq",
            "--no-focus", "--draft", str(child)])
        check("exit 0 writes job.inp and job.xyz",
              code == 0 and (child / "job.inp").is_file() and (child / "job.xyz").is_file(),
              f"{code} {(out_text + err)!r}")

        lines = (child / "job.inp").read_text().splitlines()
        check("the new input has exactly the new keywords line, no old one, and its xyzfile",
              sum(line.startswith("! B97-3c Freq") for line in lines) == 1
              and not any(line.startswith("! B97-3c Opt") for line in lines)
              and any(line.startswith("* xyzfile") and "job.xyz" in line for line in lines),
              (child / "job.inp").read_text())

        code, out_text, err = run_chemchi([
            *t.args, "derive", "opt_done", "--keywords", "! B97-3c Freq",
            "--no-focus", "--draft", str(child)])
        check("a second run into the same directory exits 2",
              code == 2 and "exists" in err, f"{code} {(out_text + err)!r}")

        code, doc, err = t.json(
            "derive", "opt_done", "--keywords", "! B97-3c Freq",
            "--no-focus", "--draft", str(t.root / "opt_done_freq2"))
        check("--json reports the draft directory and a clean check",
              code == 0 and doc is not None
              and doc["draft"]["directory"] == str(t.root / "opt_done_freq2")
              and doc["draft"]["check"]["errors"] == [],
              f"{code} {doc} {err}")


def test_derive_replaces_the_seed_in_place():
    print("\nderive --replace: --yes overwrites the seed, the first backup is kept")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        d = root / "job"
        d.mkdir(parents=True)
        (d / "job.inp").write_text("! B97-3c Opt\n* xyzfile 0 1 seed.xyz\n")
        (d / "seed.xyz").write_text("3\nseed\nO 0 0 0\nH 0 0 1\nH 0 1 0\n")
        (d / "job.out").write_text(_opt(3, [-76.10, -76.20, -76.25]) + _CONVERGED + "\n"
                                   + DONE + "\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache", "derive", str(d)]

        code, out, err = run_chemchi([*argv, "--replace", "--keywords", "! B97-3c Freq",
                                   "--yes", "--no-focus"])
        lines = (d / "job.inp").read_text().splitlines()
        check("--replace --yes rewrites the input with the new keywords",
              code == 0 and sum(line.startswith("! B97-3c Freq") for line in lines) == 1,
              f"{code} {(out + err)!r}")

        input_bak = d / "job.inp.bak"
        check("the old input is kept as job.inp.bak",
              input_bak.is_file()
              and any(line.startswith("! B97-3c Opt")
                      for line in input_bak.read_text().splitlines()),
              f"{input_bak.read_text()!r}" if input_bak.is_file() else "absent")

        check("the seed geometry is backed up too", (d / "seed.xyz.bak").is_file(),
              f"{sorted(p.name for p in d.iterdir())}")

        input_before = (d / "job.inp").read_text()
        seed_before = (d / "seed.xyz").read_text()
        code, out, err = run_chemchi([*argv, "--replace", "--keywords", "! B97-3c Freq",
                                   "--no-focus"])
        check("without --yes it exits 2 and changes neither the input nor the seed",
              code == 2 and (d / "job.inp").read_text() == input_before
              and (d / "seed.xyz").read_text() == seed_before,
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([*argv, "--replace", "--keywords", "! B97-3c NumFreq",
                                   "--yes", "--no-focus"])
        lines = (d / "job.inp").read_text().splitlines()
        check("a second replace keeps the first backup and names the rerun",
              code == 0
              and any(line.startswith("! B97-3c NumFreq") for line in lines)
              and any(line.startswith("! B97-3c Opt")
                      for line in (d / "job.inp.bak").read_text().splitlines())
              and "--rerun" in out,
              f"{code} {(out + err)!r}")

    with _Tree() as t:
        scan_input = t.dirs["scan_running"] / "job.inp"
        before = scan_input.read_bytes()
        code, out, err = t.run("derive", "scan_running", "--replace", "--yes", "--no-focus")
        check("a job the probe calls alive is refused and its input stays byte for byte",
              code == 2 and "is running" in err and scan_input.read_bytes() == before,
              f"{code} {out!r} {err!r}")


def test_derive_reads_a_hessian_from_another_job():
    print("\nderive --inhess: the written input starts from another job's Hessian")
    import shutil

    with _Tree() as t:
        (t.root / "ts" / "final" / "job.hess").write_text("hessian\n")
        src = t.root / "opt_geom"
        shutil.copytree(t.root / "opt_done", src)
        (src / "job.inp").write_text(
            "! B97-3c Opt Freq\n%geom\n  Calc_Hess true\n  Recalc_Hess 5\n"
            "  MaxIter 50\nend\n* xyz 0 1\nO 0 0 0\n*\n")
        hess_job = str(t.root / "ts" / "final")

        code, out, err = t.run(
            "derive", str(src), "--keywords", "! B97-3c OptTS", "--inhess", hess_job,
            "--no-focus", "--draft", str(t.root / "ts_from_hess"))
        lines = (t.root / "ts_from_hess" / "job.inp").read_text().splitlines()
        check("the draft reads the Hessian from the other job",
              code == 0
              and any(line.strip() == "inhess Read" for line in lines)
              and any(line.strip() == 'InHessName "../ts/final/job.hess"' for line in lines),
              f"{code} {(out + err)!r}")

        check("its Calc_Hess line goes and its other %geom lines stay",
              not any(line.strip().startswith("Calc_Hess") for line in lines)
              and any(line.strip() == "Recalc_Hess 5" for line in lines)
              and any(line.strip() == "MaxIter 50" for line in lines)
              and sum(line.startswith("%geom") for line in lines) == 1,
              "\n".join(lines))

        code, doc, err = t.json("check", str(t.root / "ts_from_hess"))
        errors = [] if doc is None else doc.get("errors", [])
        check("check finds the Hessian the draft names",
              code == 0 and doc is not None
              and not any(f["code"] == "hessian_file" for f in errors),
              f"{code} {doc} {err}")

        code, out, err = t.run(
            "derive", "opt_done", "--keywords", "! B97-3c OptTS", "--inhess", hess_job,
            "--no-focus", "--draft", str(t.root / "opt_from_hess"))
        lines = (t.root / "opt_from_hess" / "job.inp").read_text().splitlines()

        def index_of(pred):
            return next((i for i, line in enumerate(lines) if pred(line)), None)

        i_geom = index_of(lambda line: line.startswith("%geom"))
        i_read = index_of(lambda line: line.strip() == "inhess Read")
        i_xyz = index_of(lambda line: line.startswith("* xyzfile"))
        check("without a %geom block one is made before the geometry line",
              code == 0 and None not in (i_geom, i_read, i_xyz) and i_geom < i_read < i_xyz,
              f"{code} {(out + err)!r}")

        code, out, err = t.run(
            "derive", str(src), "--keywords", "! B97-3c OptTS",
            "--inhess", str(t.root / "opt_maxiter"), "--no-focus",
            "--draft", str(t.root / "no_hess"))
        check("a Hessian job without its .hess is refused before anything is written",
              code == 2 and not (t.root / "no_hess").exists(),
              f"{code} {(out + err)!r}")


def test_derive_writes_an_irc_job():
    print("\nderive --irc: a checked IRC draft that reads the source's Hessian")
    with _Tree() as t:
        (t.root / "opt_done" / "job.hess").write_text("hessian\n")
        draft = t.root / "irc_from_ts"
        code, out, err = t.run("derive", "opt_done", "--keywords", "! B97-3c IRC",
                               "--irc", "--no-focus", "--draft", str(draft))
        inp = (draft / "job.inp").read_text()
        check("exit 0 writes job.inp and job.xyz",
              code == 0 and (draft / "job.inp").is_file() and (draft / "job.xyz").is_file(),
              f"{code} {(out + err)!r}")
        check("the %irc block runs one step each direction, reads the Hessian, "
              "and sets the displacement",
              "%irc" in inp
              and any(line.strip() == "MaxIter 1" for line in inp.splitlines())
              and any(line.strip() == "Direction Both" for line in inp.splitlines())
              and any(line.strip() == "InitHess Read" for line in inp.splitlines())
              and any(line.strip() == 'Hess_Filename "../opt_done/job.hess"'
                      for line in inp.splitlines())
              and any(line.strip() == "DE_Init_Displ 0.1" for line in inp.splitlines()),
              inp)
        check("the IRC ! line and the source geometry are written",
              any(line.startswith("! B97-3c IRC") for line in inp.splitlines())
              and any(line.startswith("* xyzfile") and "job.xyz" in line
                      for line in inp.splitlines()),
              inp)

        code, doc, err = t.json("derive", "opt_done", "--keywords", "! B97-3c IRC",
                                "--irc", "--irc-steps", "5", "--irc-step-size", "0.2",
                                "--no-focus", "--draft", str(t.root / "irc_steps"))
        inp = (t.root / "irc_steps" / "job.inp").read_text()
        check("--irc-steps and --irc-step-size override the defaults",
              code == 0
              and any(line.strip() == "MaxIter 5" for line in inp.splitlines())
              and any(line.strip() == "DE_Init_Displ 0.2" for line in inp.splitlines())
              and doc is not None and doc["draft"]["irc"]["steps"] == 5
              and doc["draft"]["irc"]["step_size"] == 0.2,
              f"{code} {doc} {inp}")


def test_check_flags_a_docker_input():
    print("\ncheck: a %DOCKER input's GFN method and its guest-first BIAS atoms (#172)")
    import tempfile
    from pathlib import Path

    def xyz(n):
        return f"{n}\nguest\n" + "".join(f"H {i} 0 0\n" for i in range(n))

    def host(n):
        return "".join(f"H {i} 0 0\n" for i in range(n))

    def docker(bias="{B 0 0}"):
        return f'%DOCKER\n  GUEST "guest.xyz"\n  BIAS {bias} end\nend\n'

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def write(name, keywords, bias="{B 0 0}", atoms=2, guest=2, extra=""):  # noqa: PLR0913
            d = root / name
            d.mkdir()
            (d / "job.inp").write_text(f"{keywords}\n" + docker(bias)
                                       + extra + f"* xyz 0 1\n{host(atoms)}*\n")
            if guest is not None:
                (d / "guest.xyz").write_text(xyz(guest))

        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        def findings(name):
            return run_json([*argv, "check", name])

        def messages(doc, code):
            return [f["message"] for f in doc["errors"] if f["code"] == code]

        # The method a %DOCKER input needs.
        write("no_method", "! r2SCAN-3c")
        write("dock_only", "! DOCK(GFNFF)")
        d = root / "no_docker"
        d.mkdir()
        (d / "job.inp").write_text("! r2SCAN-3c\n" + "* xyz 0 1\n" + host(2) + "*\n")
        for name in ("no_method", "dock_only"):
            code, doc, err = findings(name)
            check(f"{name}: a %DOCKER input with no GFN method is an error "
                  f"quoting ORCA's reason",
                  code == 1 and doc is not None
                  and any("DOCKER is currently only working with XTB or SURFF" in m
                          for m in messages(doc, "docker_method")),
                  f"{code} {doc} {err}")

        code, doc, err = findings("no_docker")
        check("no %DOCKER block: `! r2SCAN-3c` gets no method finding",
              code == 0 and doc is not None and doc["errors"] == [],
              f"{code} {doc} {err}")

        forms = {
            "xtb_alpb": "! XTB ALPB(water)",
            "xtb_spaced": "!XTB alpb(water)",
            "xtb_two_lines": "!xtb\n!alpb(water)",
            "gfnff": "! GFN-FF",
            "xtb_dock": "! XTB DOCK(GFNFF)",
            "gfn2xtb": "! GFN2-XTB",
            "xtb2_opt": "! XTB2 Opt",
        }
        for name, keywords in forms.items():
            write(name, keywords)
            code, doc, err = findings(name)
            check(f"{name}: {keywords!r} names a GFN method",
                  code == 0 and doc is not None and doc["errors"] == [],
                  f"{code} {doc} {err}")

        # A BIAS is guest atom first, each atom checked in its own molecule.
        write("guest_range", "! XTB", "{B 5 0}", atoms=10, guest=2)
        code, doc, err = findings("guest_range")
        check("a guest atom past the guest's end names the guest side and its count",
              code == 1 and doc is not None
              and any("guest atom 5" in m and "2 atoms" in m
                      for m in messages(doc, "docker_bias")),
              f"{code} {doc} {err}")

        write("guest_first_ok", "! XTB", "{B 5 2}", atoms=4, guest=6)
        code, doc, err = findings("guest_first_ok")
        check("a guest-first bias in range for both molecules gives no error",
              code == 0 and doc is not None and doc["errors"] == [],
              f"{code} {doc} {err}")

        write("host_range", "! XTB", "{B 0 99}", atoms=2, guest=2)
        code, doc, err = findings("host_range")
        check("a host atom past the host's end names the host side",
              code == 1 and doc is not None
              and any("host atom 99" in m for m in messages(doc, "docker_bias")),
              f"{code} {doc} {err}")

        write("several", "! XTB", "{B 5 2} {B 1 3} {B 6 1} {B 3 4}",
              atoms=4, guest=6)
        code, doc, err = findings("several")
        check("each {B} in one BIAS is checked: the bad guest 6 and host 4 are named",
              code == 1 and doc is not None
              and any("guest atom 6" in m for m in messages(doc, "docker_bias"))
              and any("host atom 4" in m for m in messages(doc, "docker_bias")),
              f"{code} {doc} {err}")

        write("guest_missing", "! XTB", "{B 0 99}", atoms=2, guest=None)
        code, doc, err = findings("guest_missing")
        check("a missing guest file leaves the host side checked and does not crash",
              code == 1 and doc is not None
              and any("host atom 99" in m for m in messages(doc, "docker_bias"))
              and not any("guest" in m for m in messages(doc, "docker_bias")),
              f"{code} {doc} {err}")

        # The input-wide atom check still reads everything outside %DOCKER.
        write("geom_outside", "! XTB", "{B 0 0}", atoms=2, guest=2,
              extra="%geom\n  TS_Mode {B 5 0}\nend\n")
        code, doc, err = findings("geom_outside")
        check("a {B} outside %DOCKER is still checked against the geometry",
              code == 1 and doc is not None
              and any(f["code"] == "index_range"
                      and "atom 5 in `{B 5 0}`" in f["message"]
                      for f in doc["errors"])
              and not any(f["code"] == "docker_bias" for f in doc["errors"]),
              f"{code} {doc} {err}")


def test_derive_writes_a_single_point():
    print("\nderive --single-point: the level only, its run-type blocks dropped")
    with _Tree() as t:
        src = t.root / "layer_ts"
        src.mkdir()
        (src / "job.xyz").write_text(
            "3\nseed\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n")
        (src / "job.inp").write_text(
            "! QM/XTB B97-3c OptTS Freq\n"
            "%geom\n  MaxIter 50\n  Calc_Hess true\nend\n"
            "%irc\n  MaxIter 50\n  Direction Both\nend\n"
            "%neb\n  NImages 8\nend\n"
            "%qmmm\n  QMAtoms {0:2}\n  Charge_Total 0\n  Mult_Total 1\nend\n"
            "* xyzfile 0 1 job.xyz\n")
        (src / "job.out").write_text(_opt(2, [-76.10, -76.12]) + _CONVERGED + "\n" + DONE + "\n")
        draft = t.root / "sp"
        code, doc, err = t.json("derive", "layer_ts", "--single-point",
                                "--keywords", "! QM/XTB B97-3c", "--no-focus",
                                "--draft", str(draft))
        inp = (draft / "job.inp").read_text()
        check("exit 0 writes the single-point draft",
              code == 0 and (draft / "job.inp").is_file() and (draft / "job.xyz").is_file(),
              f"{code} {(doc, err)!r}")
        check("no run-type block survives",
              "%geom" not in inp and "%irc" not in inp and "%neb" not in inp, inp)
        check("the multilayer layer and its charge and multiplicity are kept",
              "%qmmm" in inp and "QMAtoms {0:2}" in inp and "Charge_Total 0" in inp
              and "Mult_Total 1" in inp and "* xyzfile 0 1" in inp, inp)
        check("the level-only ! line is written",
              any(line.startswith("! QM/XTB B97-3c") for line in inp.splitlines()), inp)
        check("the JSON marks it a single point",
              doc is not None and doc["draft"]["single_point"] is True, f"{doc}")

        nodraft = t.root / "no_star"
        nodraft.mkdir()
        (nodraft / "job.inp").write_text("! B97-3c Opt\n")
        (nodraft / "job.out").write_text(_opt(1, [-76.0]) + _CONVERGED + "\n" + DONE + "\n")
        code, out, err = t.run("derive", "no_star", "--single-point",
                               "--keywords", "! B97-3c", "--no-focus",
                               "--draft", str(t.root / "sp_bad"))
        check("a source whose geometry cannot be drafted is refused with the reason",
              code == 2 and not (t.root / "sp_bad").exists() and "geometry" in err,
              f"{code} {out} {err}")

        code, out, err = t.run("derive", "layer_ts", "--single-point", "--irc",
                               "--keywords", "! QM/XTB IRC", "--no-focus",
                               "--draft", str(t.root / "sp_irc"))
        check("--single-point with --irc is refused",
              code == 2 and not (t.root / "sp_irc").exists(), f"{code} {out} {err}")


def test_derive_takes_a_crest_source():
    print("\nderive from a CREST job: its geometry and charge, the ! line from --keywords")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        (root / "in.xyz").write_text("3\n\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n")
        run_chemchi([*argv, "new", str(root / "in.xyz"), "--charge", "0", "--mult", "1",
                  "--draft", str(root / "src"), "--no-focus"])
        run_chemchi([*argv, "derive", "src", "--crest", "ancopt", "--method", "gfnff",
                  "--threads", "1", "--draft", str(root / "cj"), "--no-focus"])

        code, out, err = run_chemchi([
            *argv, "derive", "cj", "--keywords", "! XTB Opt",
            "--scan-distance", "0", "1", "2.0", "5", "--no-focus", "--draft", str(root / "d1")])
        written = (root / "d1" / "job.inp").read_text()
        check("a CREST source gives its geometry and --keywords the ! line",
              code == 0 and written.startswith("# chemchi draft: cj")
              and "! XTB Opt\n" in written
              and "%geom\n  Scan\n    B 0 1 = 0.96, 2, 5\n  end\nend\n" in written
              and "* xyzfile 0 1 job.xyz" in written,
              f"{code} {out!r} {err!r} {written!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "cj", "--keywords", "! XTB Opt", "--like", "water",
            "--no-focus", "--draft", str(root / "d2")])
        check("--like takes an ORCA job's input with the CREST job's geometry",
              code == 0 and "input of water, geometry of cj" in out
              and "! XTB Opt" in (root / "d2" / "job.inp").read_text(),
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "cj", "--no-focus", "--draft", str(root / "d3")])
        check("without --keywords or --like a CREST source is refused, writing nothing",
              code == 2 and "needs --keywords for the ! line" in err
              and not (root / "d3").exists(),
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "cj", "--keywords", "! XTB Opt", "--replace", "--yes", "--no-focus"])
        check("--replace is refused for a source with no ORCA input",
              code == 2 and "--replace rewrites the source's own ORCA input" in err,
              f"{code} {out!r} {err!r}")


def test_derive_rewrites_qm_atoms():
    print("\nderive --qm-atoms/--add-qm/--remove-qm rewrite an existing QMAtoms list")
    import tempfile
    from pathlib import Path


    geometry = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in SELECT_ATOMS)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        qmx = root / "qmx"
        qmx.mkdir(parents=True)
        (qmx / "job.inp").write_text(
            "! QM/XTB B97-3c\n%qmmm\n  QMAtoms {0:3} end\n  Charge_Total 0\n"
            "  Mult_Total 1\nend\n* xyz 0 1\n" + geometry + "*\n")
        plain = root / "plain"
        plain.mkdir()
        (plain / "job.inp").write_text("! B97-3c\n* xyz 0 1\n" + geometry + "*\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([*argv, "derive", "qmx", "--remove-qm", "3",
                                   "--draft", str(root / "d1")])
        draft_input = (root / "d1" / "job.inp").read_text()
        check("--remove-qm shrinks the list and prints both sizes with the charge warning",
              code == 0 and "QMAtoms {0:2}" in draft_input
              and "QMAtoms 4 -> 3 atoms: {0:2}" in out
              and "warning: the * line's charge 0 and multiplicity 1 are the QM region's; "
                  "QMAtoms changed, so check them" in out,
              f"{code} {(out + err)!r}")

        code, doc, err = run_json([*argv, "derive", "qmx", "--add-qm", "7:9",
                                "--draft", str(root / "d2")])
        check("--add-qm's JSON carries the before and after atoms",
              code == 0 and doc is not None
              and doc["draft"]["qm_atoms"] == {"before": [0, 1, 2, 3],
                                               "after": [0, 1, 2, 3, 7, 8, 9]},
              f"{code} {doc} {err}")

        code, out, err = run_chemchi([*argv, "derive", "qmx", "--qm-atoms", "0:3",
                                   "--draft", str(root / "d3")])
        check("--qm-atoms sets the list and warns about no change",
              code == 0 and "QMAtoms 4 -> 4 atoms: {0:3}" in out
              and "QMAtoms changed" not in out,
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([*argv, "derive", "plain", "--add-qm", "1",
                                   "--draft", str(root / "d4")])
        check("an input without a QMAtoms list is refused before a draft exists",
              code == 2 and "the input has no QMAtoms { } list to change: "
                            "take a multilayer job's input with derive --like JOB" in err
              and not (root / "d4").exists(),
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([*argv, "derive", "qmx", "--remove-qm", "0:3",
                                   "--draft", str(root / "d5")])
        check("removing every QM atom is refused as an empty region",
              code == 2 and "the QM region would be empty" in err
              and not (root / "d5").exists(),
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([*argv, "derive", "qmx", "--add-qm", "12",
                                   "--draft", str(root / "d6")])
        check("an atom outside the geometry is refused naming the range",
              code == 2 and "atom 12 is out of range: the geometry has 10 atoms (0-9)" in err
              and not (root / "d6").exists(),
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([*argv, "derive", "qmx", "--remove-qm", "3",
                                   "--replace", "--yes", "--no-focus"])
        check("--replace rewrites the seed's QMAtoms and keeps the old input as .bak",
              code == 0 and "QMAtoms {0:2}" in (qmx / "job.inp").read_text()
              and "QMAtoms {0:3}" in (qmx / "job.inp.bak").read_text(),
              f"{code} {(out + err)!r}")


def test_derive_takes_the_input_of_a_like_job():
    print("\nderive --like takes the input of a job of the same system, or refuses it")
    import tempfile
    from pathlib import Path


    geometry = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in SELECT_ATOMS)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        qmx = root / "qmx"
        qmx.mkdir(parents=True)
        (qmx / "job.inp").write_text(
            "# the template's own note\n#\n! QM/XTB B97-3c Opt\n%qmmm\n"
            "  QMAtoms {0:3} end\n  Charge_Total 0\n  Mult_Total 1\nend\n"
            "* xyz 0 1\n" + geometry + "*\n")
        plain = root / "plain"
        plain.mkdir()
        plain_input = "! XTB Opt\n* xyz 0 1\n" + geometry + "*\n"
        (plain / "job.inp").write_text(plain_input)
        small = root / "small"
        small.mkdir()
        (small / "job.inp").write_text(
            "! XTB Opt\n* xyz 0 1\n"
            + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in SELECT_ATOMS[:9]) + "*\n")
        nitro = root / "nitro"
        nitro.mkdir()
        (nitro / "job.inp").write_text("! XTB Opt\n* xyz 0 1\nN" + geometry[1:] + "*\n")
        anion = root / "anion"
        anion.mkdir()
        (anion / "job.inp").write_text("! XTB Opt\n* xyz -1 2\n" + geometry + "*\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([
            *argv, "derive", "plain", "--like", "qmx", "--qm-atoms", "0:2",
            "--keywords", "! QM/XTB B97-3c Freq", "--draft", str(root / "d1"), "--no-focus"])
        check("--like writes the template's input with the source's geometry",
              code == 0
              and "input of qmx, geometry of plain · input geometry" in out
              and "QMAtoms 4 -> 3 atoms: {0:2}" in out,
              f"{code} {(out + err)!r}")

        check("the draft is the template's input, its header dropped and charge kept",
              (root / "d1" / "job.inp").read_text()
              == "# chemchi draft: plain · input geometry · input of qmx\n"
                 "! QM/XTB B97-3c Freq\n%qmmm\n  QMAtoms {0:2} end\n"
                 "  Charge_Total 0\n  Mult_Total 1\nend\n* xyzfile 0 1 job.xyz\n",
              repr((root / "d1" / "job.inp").read_text()))

        code, doc, err = run_json([
            *argv, "derive", "plain", "--like", "qmx", "--draft", str(root / "d2"),
            "--no-focus"])
        check("--like's JSON is the same draft document",
              code == 0 and doc is not None
              and sorted(doc["draft"]) == ["check", "directory", "focus_queued", "inhess",
                                           "input", "qm_atoms", "warnings"],
              f"{code} {doc} {err}")

        code, out, err = run_chemchi([
            *argv, "derive", "small", "--like", "qmx", "--draft", str(root / "x1"),
            "--no-focus"])
        check("a template of another size is refused before a draft exists",
              code == 2 and "--like qmx: its system has 10 atoms and the geometry 9: "
                            "--like takes the input of a job of the same system" in err
              and not (root / "x1").exists(),
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "nitro", "--like", "qmx", "--draft", str(root / "x2"),
            "--no-focus"])
        check("a template whose element order differs is refused",
              code == 2 and "--like qmx: atom 0 is C there and N here" in err
              and not (root / "x2").exists(),
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "anion", "--like", "qmx", "--draft", str(root / "x3"),
            "--no-focus"])
        check("a template with another charge or multiplicity is refused",
              code == 2 and "--like qmx: its total charge and multiplicity are 0 1 "
                            "and the source's -1 2" in err
              and not (root / "x3").exists(),
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "plain", "--like", "qmx", "--replace", "--yes", "--no-focus"])
        check("--like with --replace is refused and changes nothing",
              code == 2 and "--like writes a new job: use it with --draft, not --replace" in err
              and (plain / "job.inp").read_text() == plain_input,
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "plain", "--like", "qmx", "--crest", "imtd-gc",
            "--method", "gfn2", "--draft", str(root / "x4"), "--no-focus"])
        check("--like with --crest is refused as an ORCA flag",
              code == 2 and "--inhess, --like and the QM options are for ORCA inputs" in err
              and not (root / "x4").exists(),
              f"{code} {(out + err)!r}")


def test_edit_replaces_the_seed_in_place():
    print("\nedit --replace: the same in-place path for a geometry edit")
    import tempfile
    from pathlib import Path

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        d = root / "job"
        d.mkdir(parents=True)
        atoms = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in F)
        (d / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\n" + atoms + "*\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([
            *argv, "edit", str(d), "--set-angle", "0", "1", "3", "90",
            "--replace", "--yes", "--no-focus"])
        check("--replace --yes rewrites the input in place and backs it up",
              code == 0 and (d / "job.inp.bak").is_file(),
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([*argv, "measure", str(d), "0", "1", "3"])
        check("the replaced geometry measures as edited",
              code == 0 and "90.0°" in out, f"{code} {(out + err)!r}")

        # write_replace prepends a "# chemchi replace:" provenance line, so the
        # source's keyword line is no longer the file's first line.
        lines = (d / "job.inp").read_text().splitlines()
        check("the source's own keywords survive the replace",
              any(line.startswith("! B97-3c Opt") for line in lines)
              and sum(line.startswith("! ") for line in lines) == 1,
              repr((d / "job.inp").read_text()))


def test_check_and_connectivity_refuse_max_lines():
    print("\ncheck and connectivity refuse --max-lines: neither report is ever capped")
    import tempfile
    from pathlib import Path

    water = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job = root / "water"
        job.mkdir()
        (job / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\n" + water + "*\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        for command in ("check", "connectivity"):
            code, out, err = run_chemchi([*argv, command, "water", "--max-lines", "1"])
            check(f"{command} --max-lines is a usage error, naming the flag",
                  code == 2 and "--max-lines" in err, f"{code} {out!r} {err!r}")


def test_connectivity_names_bonds_made_and_broken():
    print("\nconnectivity: the bonds a run formed and broke, from what it started with")
    import tempfile
    from pathlib import Path


    G = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("O", 2.1, 1.2, 0.0),
         ("O", 2.1, -1.9, 0.0), ("H", -0.5, 0.9, 0.0), ("H", -0.5, -0.9, 0.0)]
    G2 = [G[0], G[1], ("O", 2.1, 2.0, 0.0), ("O", 2.9, 2.6, 0.0), G[4], G[5]]
    water = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"

    def block(atoms):
        return ("CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
                + "".join(f"  {el}      {x:.6f}    {y:.6f}    {z:.6f}\n"
                          for el, x, y, z in atoms))

    def output(atoms):
        return "\n".join([_CYCLE.format(n=1), block(G),
                          "FINAL SINGLE POINT ENERGY     -80.000000000",
                          _CYCLE.format(n=2), block(atoms),
                          "FINAL SINGLE POINT ENERGY     -80.100000000", DONE]) + "\n"

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, atoms in (("c", G2), ("short", G[:2])):
            d = root / name
            d.mkdir()
            (d / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\n*\n")
            (d / "job.out").write_text(output(atoms))
        draft = root / "draft"
        draft.mkdir()
        (draft / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\n" + water + "*\n")
        irc_tree(root / "irc")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, text, err = run_chemchi([*argv, "connectivity", "c"])
        lines = text.splitlines()
        check("the changes are named from the first geometry to the latest, with both distances",
              code == 0 and lines[0] == "first printed geometry -> cycle 2: 1 bond formed, 1 broken"
              and "formed  2 O-3 O  3.10 -> 1.00 Å" in lines
              and "broken  1 C-2 O  1.34 -> 2.09 Å" in lines
              and lines[-1] == "bonds: under 1.2 × the sum of the two covalent radii (Cordero 2008), "
                               "1.0 Å between hydrogens",
              f"{code} {text!r}")

        code, text, err = run_chemchi([*argv, "connectivity", "c", "--cycle", "1"])
        check("a cycle with no change reports only the count of bonds",
              code == 0 and text.splitlines()[0]
              == "first printed geometry -> cycle 1: no bond formed or broken (4 bonds)",
              f"{code} {text!r}")

        code, doc, err = run_json([*argv, "connectivity", "c"])
        check("--json gives the same changes as atom numbers and rounded distances",
              doc is not None
              and doc["formed"] == [{"atoms": [2, 3], "elements": ["O", "O"],
                                     "before": 3.1, "after": 1.0}]
              and doc["broken"] == [{"atoms": [1, 2], "elements": ["C", "O"],
                                     "before": 1.342, "after": 2.088}]
              and doc["bonds"] == 4, f"{code} {doc} {err}")

        code, text, err = run_chemchi([*argv, "connectivity", "irc", "--point", "1"])
        check("on a path, point 0 (the TS) is the baseline",
              code == 0 and text.splitlines()[0]
              == "IRC TS -> IRC forward 0: no bond formed or broken (2 bonds)",
              f"{code} {text!r}")

        code, text, err = run_chemchi([*argv, "connectivity", "draft"])
        check("an output that printed no geometry has nothing to compare",
              code == 2 and "this output has printed no geometry yet" in err,
              f"{code} {text!r} {err!r}")

        code, text, err = run_chemchi([*argv, "connectivity", "short"])
        check("two printed parts of the system are refused, not compared atom for atom",
              code == 2 and "the first printed geometry has 6 atoms and cycle 2 has 2" in err,
              f"{code} {text!r} {err!r}")

        code, text, err = run_chemchi([*argv, "connectivity", "c", "--list"])
        lines = text.splitlines()
        current = ["current bonds (4):", "bond  0 C-1 C  1.500 Å", "bond  0 C-4 H  1.030 Å",
                   "bond  0 C-5 H  1.030 Å", "bond  2 O-3 O  1.000 Å"]
        at = next((k for k, line in enumerate(lines) if line == "current bonds (4):"), None)
        check("--list names every current bond in order, and the footer stays last",
              code == 0 and at is not None and lines[at:at + len(current)] == current
              and lines[-1] == "bonds: under 1.2 × the sum of the two covalent radii (Cordero 2008), "
                               "1.0 Å between hydrogens",
              f"{code} {text!r}")

        code, text, err = run_chemchi([*argv, "connectivity", "c"])
        check("without --list the current bonds stay out of the text",
              code == 0 and "current bonds" not in text, f"{code} {text!r}")

        code, doc, err = run_json([*argv, "connectivity", "c"])
        check("--json without --list has no current key",
              doc is not None and "current" not in doc, f"{code} {doc} {err!r}")

        code, doc, err = run_json([*argv, "connectivity", "c", "--list"])
        check("--json --list gives every current bond as atoms, elements and distance",
              doc is not None
              and doc["current"] == [{"atoms": [0, 1], "elements": ["C", "C"], "distance": 1.5},
                                     {"atoms": [0, 4], "elements": ["C", "H"], "distance": 1.03},
                                     {"atoms": [0, 5], "elements": ["C", "H"], "distance": 1.03},
                                     {"atoms": [2, 3], "elements": ["O", "O"], "distance": 1.0}]
              and len(doc["current"]) == doc["bonds"],
              f"{code} {doc} {err!r}")


def test_select_builds_a_group_step_by_step():
    print("\nselect: atoms, walks and saved groups applied in command-line order")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _select_jobs(root)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([*argv, "select", "sel", "--atoms", "5", "--molecule"])
        lines = out.splitlines()
        check("a picked atom's molecule: count, formula, ranges, no cuts, electrons and the focus command",
              code == 0 and lines[0] == "7 atoms C4H2S · sel · input geometry"
              and lines[1] == "atoms      {0:6}"
              and lines[2] == "cuts       none"
              and lines[3] == "electrons  42 with 0 H caps: even at charge 0"
              and lines[4].startswith("as focus   chemchi focus ") and lines[4].endswith(" --group 0:6"),
              f"{code} {out!r} {err!r}")

        code, doc, err = run_json([*argv, "select", "sel", "--atoms", "0", "--ring", "0"])
        check("--json: the ring's atoms, formula, one clean cut, its electrons, the cap and no bond order",
              code == 0 and doc is not None and doc["atoms"] == [0, 1, 2] and doc["formula"] == "C3"
              and doc["cuts"] == [{"inside": 0, "outside": 3, "inside_element": "C",
                                   "outside_element": "C", "distance": 1.5, "clean": True,
                                   "reasons": [], "bond_order": None}]
              and doc["electrons"] == 19 and doc["caps"] == 1 and doc["orca"] == "{0:2}",
              f"{code} {doc} {err!r}")

        code, out, err = run_chemchi([*argv, "select", "sel", "--atoms", "0:3"])
        lines = out.splitlines()
        cuts_at = next((k for k, line in enumerate(lines) if line == "cuts       2 bonds, 0 clean"), None)
        check("every unclean cut is named with its distance and reason",
              code == 0 and cuts_at is not None
              and lines[cuts_at + 1] == "           3 C-4 S 1.82 Å: not C-C"
              and lines[cuts_at + 2] == "           3 C-6 H 1.12 Å: hydrogen"
              and "electrons  26 with 2 H caps: even at charge 0" in lines,
              f"{code} {out!r} {err!r}")

        for extra, expected, why in (
            (["--atoms", "4", "--grow", "1", "--hydrogens"], [3, 4, 5, 6],
             "grow before hydrogens reaches C3, so its H6 joins"),
            (["--atoms", "4", "--hydrogens", "--grow", "1"], [3, 4, 5],
             "hydrogens before grow only sees S4's own neighbours"),
            (["--atoms", "0", "--grow", "1", "--subtract", "1"], [0, 2, 3],
             "subtract comes after the grow it trims"),
        ):
            code, doc, err = run_json([*argv, "select", "sel", *extra])
            check(f"steps run in order: {why}",
                  code == 0 and doc is not None and doc["atoms"] == expected,
                  f"{code} {doc and doc.get('atoms')} {err!r}")

        code, doc, err = run_json([*argv, "select", "sel", "--atoms", "5", "--molecule", "--cut", "0", "3"])
        check("a cut bond is never crossed by a walk",
              code == 0 and doc is not None and doc["atoms"] == [3, 4, 5, 6], f"{code} {doc and doc.get('atoms')} {err!r}")
        code, out, err = run_chemchi([*argv, "select", "sel", "--atoms", "5", "--molecule",
                                   "--cut", "0", "4"])
        check("a cut that names no bond is refused with its distance",
              code == 2 and "--cut 0 4: atoms 0 and 4 are not bonded: 2.36 Å apart" in err,
              f"{code} {out!r} {err!r}")

        code, doc, err = run_json([*argv, "select", "sel", "--atoms", "7", "--within", "3.6"])
        check("within R adds the atoms in range",
              code == 0 and doc is not None and doc["atoms"] == [1, 7, 8, 9], f"{code} {doc and doc.get('atoms')} {err!r}")
        code, doc, err = run_json([*argv, "select", "sel", "--atoms", "7", "--invert"])
        check("invert takes every other atom",
              code == 0 and doc is not None and doc["atoms"] == [0, 1, 2, 3, 4, 5, 6, 8, 9],
              f"{code} {doc and doc.get('atoms')} {err!r}")

        code, out, err = run_chemchi([*argv, "select", "sel", "--atoms", "0", "--side", "0", "1"])
        check("the side of a ring bond is refused",
              code == 2 and "the bond 0-1 is in a ring" in err, f"{code} {out!r} {err!r}")
        code, out, err = run_chemchi([*argv, "select", "sel", "--atoms", "3", "--ring", "3"])
        check("an atom in no ring is refused, naming it",
              code == 2 and "atom 3 is in no ring" in err, f"{code} {out!r} {err!r}")
        code, out, err = run_chemchi([*argv, "select", "sel", "--atoms", "0:12"])
        check("an atom outside the geometry is refused with its range",
              code == 2 and "atom 10 is out of range: the geometry has 10 atoms (0-9)" in err,
              f"{code} {out!r} {err!r}")
        code, out, err = run_chemchi([*argv, "select", "sel"])
        check("no steps says what to select",
              code == 2 and "say what to select: --atoms, --name or --input, then the steps that change it" in err,
              f"{code} {out!r} {err!r}")

        code, doc, err = run_json([*argv, "select", "sel", "--atoms", "0:3", "--clean-cuts"])
        check("clean-cuts grows until every cut bond is clean",
              code == 0 and doc is not None and doc["atoms"] == [0, 1, 2, 3, 4, 5, 6], f"{code} {doc and doc.get('atoms')} {err!r}")

        code, out, err = run_chemchi([*argv, "select", "sel", "--atoms", "0", "--molecule"])
        check("one molecule has no pieces row", code == 0 and "pieces" not in out, f"{code} {out!r} {err!r}")
        code, out, err = run_chemchi([*argv, "select", "sel", "--atoms", "0,7"])
        check("two molecules are a pieces row",
              code == 0 and "pieces     2, not bonded to each other" in out, f"{code} {out!r} {err!r}")

        code, doc, err = run_json([*argv, "select", "qm", "--input"])
        check("--input takes the input's QMAtoms", code == 0 and doc is not None and doc["atoms"] == [7, 8, 9],
              f"{code} {doc and doc.get('atoms')} {err!r}")
        code, out, err = run_chemchi([*argv, "select", "sel", "--input"])
        check("--input on an input with no QMAtoms is refused",
              code == 2 and "the input has no QMAtoms" in err, f"{code} {out!r} {err!r}")


def test_bond_orders_reach_connectivity_and_select():
    print("\nconnectivity and select name the bond-order disagreements")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "bo"
        d.mkdir()
        (d / "job.inp").write_text(_OPT_FREQ)
        (d / "job.out").write_text(
            _opt(2, [-80.00, -80.10])
            + "  Mayer bond orders larger than 0.100000\n"
            + "B(  0-O ,  1-H ) :   0.9963 B(  1-H ,  2-H ) :   0.3000 \n\n"
            + _CONVERGED + "\n" + DONE + "\n")
        plain = root / "plain"
        plain.mkdir()
        (plain / "job.inp").write_text(_OPT_FREQ)
        (plain / "job.out").write_text(
            _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n" + DONE + "\n")
        _runs_tree(root)
        # xtb writes a plain `wbo` unless its command line named a namespace,
        # so `wbo` is the file `select` reads; `slurm-7.wbo` beside it is a
        # decoy the old stem rule would have picked.
        (root / "xtb_slurm" / "wbo").write_text(
            "           2           1  0.96244885145753034\n           3           1  0.95\n")
        (root / "xtb_slurm" / "slurm-7.wbo").write_text(
            "           2           1  0.5\n           3           1  0.5\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        rule = ("bonds: under 1.2 × the sum of the two covalent radii (Cordero 2008), "
                "1.0 Å between hydrogens")
        code, text, err = run_chemchi([*argv, "connectivity", "bo"])
        lines = text.splitlines()
        at = next((k for k, line in enumerate(lines) if line == rule), None)
        check("the bond orders sit directly before the bond-rule line, weak and partial named",
              code == 0 and at is not None and at >= 3 and lines[at - 3:at] == [
                  "bond orders (Mayer, cycle 2): 2 pairs the distance rule reads otherwise",
                  "weak     0 O-2 H 0.96 Å: bonded by distance, bond order under 0.1",
                  "partial  1 H-2 H 1.52 Å: not bonded by distance, bond order 0.30"],
              f"{code} {text!r} {err!r}")

        code, doc, err = run_json([*argv, "connectivity", "bo"])
        orders = doc.get("bond_orders") if doc else None
        check("--json carries the Mayer source, the point and both pairs",
              code == 0 and orders is not None and orders["source"] == "Mayer"
              and orders["point"] == "cycle 2" and len(orders["weak"]) == 1
              and orders["weak"][0]["atoms"] == [0, 2] and orders["weak"][0]["order"] == 0.0
              and len(orders["partial"]) == 1 and orders["partial"][0]["atoms"] == [1, 2]
              and orders["partial"][0]["order"] == 0.3,
              f"{code} {doc} {err!r}")

        code, text, err = run_chemchi([*argv, "connectivity", "plain"])
        check("a run with no bond-order block prints no bond orders line",
              code == 0 and "bond orders" not in text, f"{code} {text!r} {err!r}")
        code, doc, err = run_json([*argv, "connectivity", "plain"])
        check("and its JSON says bond_orders is null",
              code == 0 and doc is not None and doc["bond_orders"] is None,
              f"{code} {doc} {err!r}")

        first_geometry_orders_job(root)
        code, doc, err = run_json([*argv, "connectivity", "bo_first"])
        orders = doc.get("bond_orders") if doc else None
        check("a block printed after an earlier cycle is used, and that point is named",
              code == 0 and orders is not None and orders["point"] == "cycle 1"
              and orders["weak"] == [{"atoms": [0, 2], "elements": ["O", "H"],
                                      "distance": 0.96, "order": 0.0}]
              and orders["partial"] == [{"atoms": [1, 2], "elements": ["H", "H"],
                                         "distance": 1.518, "order": 0.3}],
              f"{code} {doc} {err!r}")

        code, doc, err = run_json([*argv, "select", "xtb_slurm", "--atoms", "0"])
        cuts = doc.get("cuts") if doc else None
        check("each select cut carries its Wiberg bond order",
              code == 0 and cuts is not None
              and [(c["inside"], c["outside"], c["bond_order"]) for c in cuts]
                  == [(0, 1, 0.9624), (0, 2, 0.95)],
              f"{code} {doc} {err!r}")

        code, text, err = run_chemchi([*argv, "select", "xtb_slurm", "--atoms", "0"])
        rows = [line for line in text.splitlines() if line.startswith("           0 ")]
        check("the select text rows end with the bond order",
              code == 0 and rows == [
                  "           0 O-1 H 0.96 Å: hydrogen, bond order 0.96",
                  "           0 O-2 H 0.96 Å: hydrogen, bond order 0.95"],
              f"{code} {text!r} {err!r}")


def test_new_smiles_writes_a_checked_job():
    print("\nnew --smiles: a checked, not-run job from a SMILES")
    import re
    import tempfile
    from pathlib import Path

    from chemchi.core.geometry import read_xyz

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        run = _smiles_run(root)
        d = root / "d"
        code, out, err = run_chemchi([*run, "--smiles", "OCc1ccccc1",
                                   "--draft", str(d), "--no-focus"])
        inp = (d / "job.inp").read_text() if code == 0 else ""
        xyz = read_xyz(d / "job.xyz") if code == 0 else None
        # C7H8O: 7 carbon, 8 hydrogen and 1 oxygen atoms.
        expected_atoms = 7 + 8 + 1
        check("exit 0 writes job.xyz and job.inp with charge 0, multiplicity 1 "
              "and the 16 atoms of C7H8O",
              code == 0 and xyz is not None and len(xyz) == expected_atoms
              and inp.splitlines()[1:] == ["! XTB Opt", "* xyzfile 0 1 job.xyz"],
              f"{code} {len(xyz) if xyz else None} {inp!r} {(out + err)!r}")
        line = inp.splitlines()[0] if inp else ""
        pattern = (r"^# chemchi new: smiles OCc1ccccc1 · canonical \S+ · "
                   r"RDKit \d+\.\d+[\w.]* · seed \d+ · MMFF94$")
        check("the Provenance line records the SMILES verbatim, its canonical form, "
              "RDKit's version, the seed and MMFF94",
              re.match(pattern, line) is not None, line)
        code, doc, err = run_json([*run, "--smiles", "OCc1ccccc1",
                                "--draft", str(root / "j"), "--no-focus"])
        check("--json gives source \"smiles\" and the molecule's facts",
              code == 0 and doc is not None and doc.get("source") == "smiles"
              and set(doc) == {"schema", "source", "draft", "molecule"}
              and set(doc["molecule"]) == {"smiles", "canonical", "formula",
                                           "charge", "mult", "force_field",
                                           "tautomer", "stereo"}
              and doc["molecule"]["formula"] == "C7H8O"
              and doc["molecule"]["charge"] == 0
              and doc["molecule"]["mult"] == 1
              and doc["molecule"]["force_field"] == "MMFF94",
              f"{code} {doc} {err!r}")
        code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "check", str(d)])
        check("chemchi check accepts the written draft", code == 0, f"{code} {(out + err)!r}")


def test_new_smiles_takes_charge_and_multiplicity_from_the_smiles():
    print("\nnew --smiles: the charge and the multiplicity are read from the SMILES")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        run = _smiles_run(root)
        # (SMILES, extra args, charge, multiplicity): the formal-charge sum and
        # the radical electrons plus one, and the two cases the spec does not
        # list: the pyridinium's written charge and [N]'s three radicals.
        cases = [
            ("C[O-]", [], -1, 1),
            ("C[NH3+]", [], 1, 1),
            ("[CH2]", [], 0, 3),
            ("c1cc[nH+]cc1", [], 1, 1),
            ("[N]", ["--mult", "4"], 0, 4),
        ]
        for index, (smiles, extra, charge, mult) in enumerate(cases):
            d = root / f"c{index}"
            code, doc, err = run_json([*run, "--smiles", smiles, *extra,
                                    "--draft", str(d), "--no-focus"])
            written = (d / "job.inp").read_text() if code == 0 else ""
            check(f"{smiles}{' '.join(extra)} writes charge {charge} and multiplicity {mult}",
                  code == 0 and doc is not None
                  and doc["molecule"]["charge"] == charge
                  and doc["molecule"]["mult"] == mult
                  and f"* xyzfile {charge} {mult} job.xyz" in written,
                  f"{code} {doc} {written!r} {err!r}")
        code, out, err = run_chemchi([*run, "--smiles", "[N]", "--mult", "4",
                                   "--draft", str(root / "n"), "--no-focus"])
        # 3 radical electrons plus 1 is 4, so --mult 4 agrees with the SMILES.
        warnings = [line for line in out.splitlines() if line.startswith("warning:")]
        check("[N] --mult 4 writes with no warning at all",
              code == 0 and not warnings,
              f"{code} {(out + err)!r}")


def test_new_smiles_refuses_what_it_cannot_state():
    print("\nnew --smiles: what the SMILES cannot state is refused, and nothing is written")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        run = _smiles_run(root)
        (root / "w.xyz").write_text("1\n\nO 0 0 0\n")
        # (extra arguments, the words the message must carry)
        refusals = [
            (["--smiles", "CCO", "--charge", "1"], ["--charge 1", "charge 0"]),
            (["--smiles", "C[C:1]O"], ["atom map"]),
            (["--smiles", "[CH3:1]O"], ["atom map"]),
            (["--smiles", "CO.O"], ["2 molecules"]),
            (["--smiles", "[C]"], ["4 radical electrons", "--mult"]),
            (["--smiles", "C1CC"], ["unclosed ring"]),
            (["--smiles", "CCO", str(root / "w.xyz")], ["mutually exclusive"]),
            (["--smiles", "Cl[Pd]Cl"], ["chemchi new FILE"]),
        ]
        for index, (argv, words) in enumerate(refusals):
            d = root / f"r{index}"
            code, out, err = run_chemchi([*run, *argv, "--draft", str(d), "--no-focus"])
            check(f"{' '.join(argv)} is refused with exit 2, its message and no directory",
                  code == 2 and not d.exists()
                  and all(word in (out + err) for word in words),
                  f"{code} {(out + err)!r} exists={d.exists()}")
        d = root / "missing"
        code, out, err = run_chemchi([*run, str(root / "w.xyz"),
                                   "--draft", str(d), "--no-focus"])
        check("a FILE without --charge and --mult is refused with the old wording",
              code == 2 and "the following arguments are required: --charge, --mult"
              in (out + err) and not d.exists(), f"{code} {(out + err)!r}")
        d = root / "missing-mult"
        code, out, err = run_chemchi([*run, str(root / "w.xyz"), "--charge", "0",
                                   "--draft", str(d), "--no-focus"])
        check("a FILE with only --charge names --mult alone, as argparse did",
              code == 2 and "the following arguments are required: --mult" in (out + err)
              and not d.exists(), f"{code} {(out + err)!r}")


def test_new_smiles_uses_a_disagreeing_mult_with_a_warning():
    print("\nnew --smiles: an agreeing --charge is quiet, a disagreeing --mult warns")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        run = _smiles_run(root)
        code, out, err = run_chemchi([*run, "--smiles", "CCO", "--charge", "0",
                                   "--draft", str(root / "quiet"), "--no-focus"])
        warnings = [line for line in out.splitlines() if line.startswith("warning:")]
        check("CCO --charge 0 writes and says no warning",
              code == 0 and not warnings, f"{code} {(out + err)!r}")
        code, out, err = run_chemchi([*run, "--smiles", "O=O", "--mult", "3",
                                   "--draft", str(root / "triplet"), "--no-focus"])
        written = (root / "triplet" / "job.inp").read_text() if code == 0 else ""
        check("O=O --mult 3 writes a triplet and warns with the SMILES's multiplicity 1",
              code == 0 and "* xyzfile 0 3 job.xyz" in written
              and "warning:" in out
              and "SMILES's multiplicity 1" in out,
              f"{code} {written!r} {(out + err)!r}")


def test_new_smiles_refuses_or_warns_on_stereo():
    print("\nnew --smiles: an unassigned stereocentre is refused, an assigned one is kept")
    import tempfile
    from pathlib import Path

    from rdkit import Chem
    from rdkit.Chem import rdDetermineBonds

    from chemchi.core.geometry import read_xyz

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        run = _smiles_run(root)
        d = root / "centre"
        code, out, err = run_chemchi([*run, "--smiles", "CC(O)CC",
                                   "--draft", str(d), "--no-focus"])
        check("CC(O)CC is refused, naming atom 1 (C), and nothing is written",
              code == 2 and not d.exists() and "atom 1 (C)" in err,
              f"{code} {(out + err)!r}")
        d = root / "bond"
        code, out, err = run_chemchi([*run, "--smiles", "CC=CC",
                                   "--draft", str(d), "--no-focus"])
        check("CC=CC is refused, naming both double-bond atoms with their elements",
              code == 2 and not d.exists()
              and "atom 1 (C)" in err and "atom 2 (C)" in err,
              f"{code} {(out + err)!r}")

        d = root / "assigned"
        code, doc, err = run_json([*run, "--smiles", "C[C@H](O)CC",
                                "--draft", str(d), "--no-focus"])
        check("C[C@H](O)CC writes, and molecule.stereo is the centre's S",
              code == 0 and doc is not None
              and doc["molecule"]["stereo"] == [{"atoms": [1], "label": "S"}],
              f"{code} {doc} {err!r}")
        atoms = read_xyz(d / "job.xyz") if code == 0 else None
        block = "" if atoms is None else (
            f"{len(atoms)}\n\n" + "".join(f"{el} {x!r} {y!r} {z!r}\n"
                                          for el, x, y, z in atoms))
        read_back = Chem.MolFromXYZBlock(block) if atoms else None
        if read_back is not None:
            rdDetermineBonds.DetermineBonds(read_back, charge=0)
            Chem.AssignStereochemistryFrom3D(read_back)
        found = (read_back.GetAtomWithIdx(1).GetProp("_CIPCode")
                 if read_back is not None
                 and read_back.GetAtomWithIdx(1).HasProp("_CIPCode") else None)
        reference = Chem.MolFromSmiles("C[C@H](O)CC")
        Chem.AssignStereochemistry(reference, cleanIt=True, force=True)
        expected = reference.GetAtomWithIdx(1).GetProp("_CIPCode")
        check("the written .xyz's CIP label reads back as the SMILES's",
              found is not None and found == expected, f"{found!r} != {expected!r}")

        d = root / "ring"
        code, out, err = run_chemchi([*run, "--smiles", "C[C@H]1CC[C@@H](C)CC1",
                                   "--draft", str(d), "--no-focus"])
        check("a flagged centre that cannot really vary, labelled, is accepted",
              code == 0 and (d / "job.xyz").is_file(), f"{code} {(out + err)!r}")

        d = root / "allene"
        code, out, err = run_chemchi([*run, "--smiles", "CC=C=CC",
                                   "--draft", str(d), "--no-focus"])
        check("CC=C=CC writes, with a warning about axial stereo",
              code == 0 and (d / "job.xyz").is_file()
              and "warning:" in out and "axial" in out,
              f"{code} {(out + err)!r}")


def test_new_smiles_keeps_the_smiles_atom_order():
    print("\nnew --smiles: the atoms follow the SMILES's order, then the added hydrogens")
    import tempfile
    from pathlib import Path

    from chemchi.core.geometry import read_xyz

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        code, out, err = run_chemchi([*_smiles_run(root), "--smiles", "[H]OC",
                                   "--draft", str(root / "hoc"), "--no-focus"])
        atoms = read_xyz(root / "hoc" / "job.xyz") if code == 0 else None
        check("[H]OC writes 6 atoms, H O C H H H",
              code == 0 and atoms is not None
              and [atom[0] for atom in atoms] == ["H", "O", "C", "H", "H", "H"],
              f"{code} {[a[0] for a in atoms] if atoms else None} {(out + err)!r}")


def test_changes_matches_a_set_up_to_symmetry():
    print("\n#273: changes --against says whether the change is the planned reaction, "
          "up to symmetry")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _change_jobs(root, _CHANGES_SHAPES)
        failed = failed or _water_formaldehyde_set(root)
        for shape, want, why in (
            ("hydrate", True, "the reaction the set plans"),
            ("other", True, "the same reaction with the other of two equivalent "
                            "water hydrogens moved"),
            ("h_on_c", False, "a hydrogen bonded to the carbon, not the oxygen"),
        ):
            code, doc, err = run_json(["--root", str(root), "--liveness", "mtime",
                                    "--no-cache", "changes", "complex", shape,
                                    "--against", str(root / "set.json")])
            check(f"complex to {shape}: match {want} for {why}",
                  failed is None and code == 0 and doc is not None
                  and doc["against"] == {"set": str(root / "set.json"), "match": want},
                  f"{failed or ''} exit {code} {doc} {err.strip()[:200]}")
        code, doc, err = run_json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                "changes", "complex", "h_on_c",
                                "--against", str(root / "set.json")])
        check("a mismatch still lists the observed changes and says `another reaction`",
              doc is not None and doc["formed"] == [[0, 3], [1, 3]]
              and doc["broken"] == [[0, 1]],
              f"{doc}")
        code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                   "changes", "complex", "h_on_c",
                                   "--against", str(root / "set.json")])
        check("the text says `mismatch: another reaction` after the changes",
              code == 0 and out.strip().endswith("mismatch: another reaction"),
              f"{code} {out!r}")
        code, doc, err = run_json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                "changes", "complex", "complex",
                                "--against", str(root / "set.json")])
        check("an unchanged system against a one-bond set is no change and no match",
              code == 0 and doc is not None and doc["formed"] == [] and doc["broken"] == []
              and doc["against"]["match"] is False,
              f"{code} {doc} {err.strip()[:200]}")


def test_changes_refuses_two_different_systems():
    print("\n#273: changes refuses two geometries that are not one system, and a set "
          "of an unknown schema")
    import tempfile
    from pathlib import Path

    from chemchi.core import bondset

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _change_jobs(root, _CHANGES_SHAPES)
        # A six-atom water + formaldehyde without the oxygen that leaves.
        short = [atom for index, atom in enumerate(_CH_COMPLEX) if index != 6]
        # The same complex with water's oxygen read as a sulfur, which keeps
        # the electron count even so `new`'s check stays clean.
        swapped = [("S", 0.0, 0.0, 0.0) if index == 0 else atom
                   for index, atom in enumerate(_CH_COMPLEX)]
        failed = failed or _change_jobs(root, [("short", short), ("swapped", swapped)])
        code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "changes", "complex", "short"])
        check("a different atom count exits 2 naming both counts",
              failed is None and code == 2 and "7 atoms" in (out + err)
              and "6 atoms" in (out + err), f"{code} {(out + err).strip()[:200]}")
        code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "changes", "complex", "swapped"])
        check("another element at one index exits 2 naming the index and both elements",
              failed is None and code == 2 and "atom 0 is O in A and S in B" in (out + err),
              f"{code} {(out + err).strip()[:200]}")

        bad = root / "schema1.json"
        bad.write_text('{"schema": 1, "partners": [], "changes": []}')
        code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "changes", "complex", "hydrate",
                                   "--against", str(bad)])
        check("a set of schema 1 exits 2 with the reader's refusal naming it",
              code == 2 and "schema 1" in (out + err), f"{code} {(out + err).strip()[:200]}")
        try:
            explore_records.read_set(bad)
        except bondset.SetFileError as exc:
            message = str(exc)
        else:
            message = "the reader accepted it"
        check("and the set reader itself refuses it, naming schema 1",
              "schema 1" in message and "unknown" in message, message)


def test_refresh_crest_archives_and_derives_again():
    print("\n#384: --refresh-crest moves the old search to crest/A.1 and "
          "derives a fresh crest/A")
    import os
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, 7, 3)
        old_geometry = (folder / "crest" / "A" / "job.xyz").read_text()
        _prepare_crest(root, "A", conformers=2)
        crest = _crest_copies_prepared(root)
        saved = os.environ.get("CREST_PREPARED")
        os.environ["CREST_PREPARED"] = str(root / "prepared")
        try:
            code, out, err = _crest_plan(root, folder, "--conformers", "2",
                                         "--refresh-crest", "A",
                                         "--crest-ok", "A", crest=crest)
            archive = folder / "crest" / "A.1"
            check("the old search is intact at crest/A.1",
                  code == 0 and archive.is_dir()
                  and (archive / "job.xyz").read_text() == old_geometry,
                  f"{code} {sorted(p.name for p in (folder / 'crest').iterdir())} "
                  f"{(out + err)[-400:]}")
            check("the plan says where the old search went and runs a fresh one",
                  "crest/A: archived as crest/A.1" in out
                  and "crest/A: ran · 2 conformers" in out,
                  out[-500:])
            code, out, err = _crest_plan(root, folder, "--conformers", "2",
                                         "--refresh-crest", "A",
                                         "--crest-ok", "A", crest=crest)
            check("a second refresh moves it to crest/A.2",
                  code == 0 and (folder / "crest" / "A.2").is_dir(),
                  f"{code} {sorted(p.name for p in (folder / 'crest').iterdir())} "
                  f"{(out + err)[-400:]}")
        finally:
            if saved is None:
                os.environ.pop("CREST_PREPARED", None)
            else:
                os.environ["CREST_PREPARED"] = saved


def test_refreshed_search_docks_the_new_ensemble_not_the_archive():
    print("\n#384: after a refresh the plan docks the new crest/A, never the "
          "archived crest/A.1")
    import os
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, 7, 3)
        _prepare_crest(root, "A", conformers=2, shift=0.75)
        crest = _crest_copies_prepared(root)
        saved = os.environ.get("CREST_PREPARED")
        os.environ["CREST_PREPARED"] = str(root / "prepared")
        try:
            code, out, err = _crest_plan(root, folder, "--conformers", "2",
                                         "--refresh-crest", "A",
                                         "--crest-ok", "A", crest=crest)
        finally:
            if saved is None:
                os.environ.pop("CREST_PREPARED", None)
            else:
                os.environ["CREST_PREPARED"] = saved
        placed = sorted((folder / "dock").glob("a2-b1/a.xyz"))
        new_frames = _xyz_frames(
            (folder / "crest" / "A" / "crest_conformers.xyz").read_text())
        old_frames = _xyz_frames(
            (folder / "crest" / "A.1" / "crest_conformers.xyz").read_text())
        used = _xyz_frames(placed[0].read_text()) if placed else []
        check("the docking used a frame of the new crest/A",
              code == 0 and used
              and any(_same_x(used[0], frame) for frame in new_frames)
              and not any(_same_x(used[0], frame) for frame in old_frames),
              f"{code} {[path for path in placed]} {used[:1]} "
              f"{new_frames[:1]} {old_frames[:1]}")


def test_a_one_molecule_conf_pool_rebuilds_for_a_new_molecule():
    print("\n#396: a same-size isomer rebuilds conf/ instead of reusing the "
          "old ensemble")
    import json
    import shutil
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = one_molecule_rigid_folder(root, smiles="C1CC1")
        first, out1, err1 = one_molecule_plan(root, folder)
        before = (folder / "conf" / "1" / "job.xyz").read_text()
        plan1 = (json.loads((folder / "plan.json").read_text())
                 if (folder / "plan.json").is_file() else {})
        # The person remakes the same folder as propene and starts over,
        # keeping the old conf/ and removing everything else.
        shutil.rmtree(folder / "partners")
        for name in ("candidates.json", "plan.json", "reference.json"):
            (folder / name).unlink(missing_ok=True)
        _one_molecule_proposed_folder(root, "reaction", "C=CC")
        screened = _screen_one_molecule(root, folder)
        second, out2, err2 = one_molecule_plan(root, folder)
        after = (folder / "conf" / "1" / "job.xyz").read_text()
        plan2 = (json.loads((folder / "plan.json").read_text())
                 if (folder / "plan.json").is_file() else {})
        check("the first plan is a cyclopropane plan",
              first == 0 and plan1.get("pool") == {"source": "conf"}
              and len(plan1.get("scans") or []) > 0,
              f"{first} {plan1.get('pool')} {(err1 or '')[-300:]}")
        check("the propene screen runs and the second plan exits 0",
              screened[0] == 0 and second == 0,
              f"{screened[0]} {second} {(out2 + err2)[-400:]}")
        check("conf/ is rebuilt with the new molecule's member geometry",
              before != after, "conf/1/job.xyz is byte-for-byte unchanged")
        check("the rebuilt pool plans the propene Candidate's scans",
              len(plan2.get("scans") or []) > 0,
              f"{plan2.get('scans')}")


def test_a_real_dock_log_reads_as_finished():
    print("\n#358: a real xtb dock log opens with the docking banner, so the "
          "job reads finished and `wait` returns at once")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job = root / "dock" / "a1-b1"
        job.mkdir(parents=True)
        atoms = bench_pair_at(2.0)
        (job / "a.xyz").write_text(exroute.scan_xyz(atoms[:5], "0 1"))
        (job / "b.xyz").write_text(exroute.scan_xyz(atoms[5:], "0 1"))
        (job / "job.xtb").write_text(
            "xtb dock a.xyz b.xyz --gfn2 --nfinal 15 --chrg 0 --uhf 0\n")
        (job / "job.out").write_text(
            "      |                          a I S S                          |\n"
            "   * xtb-docking algorithm 6.7.1 (9e3ccc0) compiled by '@Linux' on \n"
            " * started run on 2026/11/05 at 15:25:51.653\n"
            "          omp threads                :                    32\n\n"
            "normal termination of xtb\n")
        (job / "final_structures.xyz").write_text(
            exroute.scan_xyz(atoms, "  -40.65502529078379"))
        code, doc, err = run_json(["--root", str(root), "--liveness", "mtime",
                                "--no-cache", "show", "dock/a1-b1"])
        status = ((doc or {}).get("job") or {}).get("status")
        wait_code, wait_doc, wait_err = run_json(
            ["--root", str(root), "--liveness", "mtime", "--no-cache",
             "wait", "dock/a1-b1", "--until", "done", "--timeout", "5"])
        check("a finished real xtb dock job reads finished",
              code == 0 and status == "finished",
              f"{code} {status!r} {err[-200:]}")
        check("chemchi wait on it returns at once",
              wait_code == 0, f"{wait_code} {wait_err[-200:]} {wait_doc}")


def test_a_fast_first_guest_leaves_the_others_docked():
    print("\n#358: a guest that finishes inside the settle does not drop the "
          "later guests from the plan")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}])
        atoms = bench_pair_at(2.0)
        pair_request(folder / "dock")
        for name in ("a1-b1", "a2-b1"):
            job = folder / "dock" / name
            job.mkdir(parents=True)
            (job / "a.xyz").write_text(exroute.scan_xyz(atoms[:5], "0 1"))
            (job / "b.xyz").write_text(exroute.scan_xyz(atoms[5:], "0 1"))
            (job / "job.xtb").write_text(
                "xtb dock a.xyz b.xyz --gfn2 --nfinal 15 --chrg 0 --uhf 0\n")
        xtb = route_xtb(root)
        standins = bench_arm_standins(root)
        with _route_env(root, folder, root):
            code, out, err = _route_plan_run(root, folder, standins, xtb)
        check("both pairs are docked by one --plan",
              code == 0
              and (folder / "dock" / "a1-b1" / "job.out").is_file()
              and (folder / "dock" / "a2-b1" / "job.out").is_file(),
              f"{code} {(out + err)[:300]}")


def test_a_docking_that_dies_after_the_settle_names_the_build():
    print("\n#358: a docking that survives the settle and then dies by signal "
          "names the build within seconds")
    import time
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}])
        xtb = _slow_dying_xtb(root)
        standins = bench_arm_standins(root)
        start = time.time()
        with _route_env(root, folder, root):
            code, out, err = _route_plan_run(root, folder, standins, xtb)
        took = time.time() - start
        check("a docking that dies after the settle names the build, quickly",
              code != 0 and "1089" in out + err and took < 30,
              f"{code} {took:.1f}s {(out + err)[-300:]}")


def test_default_docks_at_most_ten_per_partner():
    print("\n#377: 30 conformers with no flag dock 10, first and last included")
    plan = _fake_conformer_plan({"A": 30, "B": 1})
    points = plan.chosen_points("A")
    check("30 conformers dock at most 10, spread to the last",
          len(points) == 10 and points[0] == 1 and points[-1] == 30,
          f"{points}")


def test_both_flexible_partners_dock():
    print("\n#377: N+N docking jobs, the two-lowest pair once, and a rigid "
          "partner adds none")
    with _Tree() as t:
        _dock_guest(t.root / "host")
        _dock_guest(t.root / "guest")
        code, out, err = t.run("dock", "host", "guest",
                               "--guest-points", "1,2,3",
                               "--host-points", "2,3", "--no-focus",
                               "--draft", str(t.root / "dock"))
        names = sorted(path.name for path in (t.root / "dock").iterdir())
        check("two flexible partners at three conformers write five jobs",
              code == 0 and names == ["g1", "g2", "g3", "h2", "h3"],
              f"{code} {names} {out}{err}")
        for name in names:
            check(f"{name} is a complete job",
                  (t.root / "dock" / name / "job.xtb").is_file()
                  and (t.root / "dock" / name / "host.xyz").is_file()
                  and (t.root / "dock" / name / "guest.xyz").is_file(),
                  name)
    rigid = _fake_conformer_plan({"A": 4, "B": 1})
    check("a rigid partner adds no pair of its own: only A's conformers dock",
          rigid.pairs() == [(1, 1), (2, 1), (3, 1), (4, 1)], f"{rigid.pairs()}")


def test_labelled_docking_argument_grammar():
    print("\n#430: `dock --labels A B` names the two jobs partners A and B: "
          "every row of the input table, and every refusal writes nothing")
    import hashlib
    import shlex

    def snapshot(root):
        return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sorted(root.rglob("*")) if path.is_file()}

    def run(t, draft, *argv):
        return t.run("dock", "a", "b", *argv, "--no-focus", "--draft",
                     str(t.root / draft))

    def names(t, draft):
        folder = t.root / draft
        return (sorted(path.name for path in folder.iterdir())
                if folder.is_dir() else None)

    with _Tree() as t:
        _dock_guest(t.root / "a")
        _dock_guest(t.root / "b", charge=0)
        code, out, err = run(t, "plain", "--guest-points", "1,2")
        check("no --labels: the generic interface, g<N> jobs with host.xyz and "
              "guest.xyz",
              code == 0 and names(t, "plain") == ["g1", "g2"]
              and (t.root / "plain" / "g1" / "host.xyz").is_file(),
              f"{code} {names(t, 'plain')} {out}{err}")
        code, doc, err = t.json("dock", "a", "b", "--labels", "A", "B",
                                "--host-points", "1,3", "--guest-points", "2",
                                "--no-focus", "--json", "--draft",
                                str(t.root / "pairs"))
        check("--labels A B writes the union of (a,1) and (1,b), (1,1) once",
              code == 0 and names(t, "pairs") == ["a1-b1", "a1-b2", "a3-b1"]
              and doc["pairs"] == ["a1-b1", "a3-b1", "a1-b2"]
              and doc["labels"]["A"]["points"] == [1, 3]
              and doc["labels"]["B"]["points"] == [1, 2],
              f"{code} {names(t, 'pairs')} {doc} {err}")
        tokens = shlex.split((t.root / "pairs" / "a3-b1" / "job.xtb")
                             .read_text().splitlines()[-1])
        check("a3-b1 docks A's conformer 3 onto B's lowest: operands b.xyz a.xyz, "
              "header A3 onto B1, the complex's charge -1",
              tokens[:4] == ["xtb", "dock", "b.xyz", "a.xyz"]
              and tokens[tokens.index("--chrg") + 1] == "-1"
              and (t.root / "pairs" / "a3-b1" / "job.xtb").read_text()
              .startswith("# chemchi dock: A3 onto B1\n"),
              f"{tokens}")
        a_text = (t.root / "pairs" / "a3-b1" / "a.xyz").read_text().splitlines()
        b_text = (t.root / "pairs" / "a3-b1" / "b.xyz").read_text().splitlines()
        check("a.xyz is A's third conformer with A's charge and multiplicity, "
              "b.xyz is B's lowest with B's: -1 1 and 0 1",
              a_text[1] == "-1 1" and b_text[1] == "0 1"
              and a_text[2].split()[3] == "0.20000000"
              and b_text[2].split()[3] == "0.00000000",
              f"{a_text[:3]} {b_text[:3]}")

        # Every refusal leaves the tree as it was.
        before = snapshot(t.root)
        refusals = [
            ("B A", ["--labels", "B", "A"]),
            ("lowercase", ["--labels", "a", "b"]),
            ("a duplicate", ["--labels", "A", "A"]),
            ("an arbitrary label", ["--labels", "X", "Y"]),
            ("a path label", ["--labels", "../A", "./B"]),
            ("a missing token", ["--labels", "A"]),
            ("an extra token", ["--labels", "A", "B", "C"]),
            ("--orca-docker", ["--labels", "A", "B", "--orca-docker"]),
            ("--host-point 2", ["--labels", "A", "B", "--host-point", "2"]),
            ("a repeated guest point", ["--labels", "A", "B", "--guest-points", "2,2"]),
            ("a repeated host point", ["--labels", "A", "B", "--host-points", "3,3"]),
            ("point 0", ["--labels", "A", "B", "--guest-points", "0"]),
            ("a negative point", ["--labels", "A", "B", "--host-points", "-1"]),
            ("a point the job lacks", ["--labels", "A", "B", "--guest-points", "9"]),
            ("a non-number", ["--labels", "A", "B", "--guest-points", "x"]),
        ]
        for case, argv in refusals:
            code, out, err = run(t, "refused", *argv)
            check(f"{case}: exit 2 and nothing written",
                  code == 2 and names(t, "refused") is None
                  and snapshot(t.root) == before, f"{code} {out}{err}")
        code, out, err = run(t, "pairs", "--labels", "A", "B", "--guest-points", "3")
        check("an existing folder without --add is refused, untouched",
              code == 2 and snapshot(t.root) == before, f"{code} {out}{err}")
        code, out, err = run(t, "refused", "--labels", "A", "B", "--host-point", "1")
        check("--host-point 1 is the lowest, as it is without it",
              code == 0 and names(t, "refused") == ["a1-b1"], f"{code} {out}{err}")

        # --add appends the points the folder does not hold; what it holds stays.
        held = snapshot(t.root / "pairs")
        code, out, err = run(t, "pairs", "--labels", "A", "B", "--add",
                             "--host-points", "1,3", "--guest-points", "2,3")
        after = snapshot(t.root / "pairs")
        check("--add writes only a1-b3 and leaves every held byte alone",
              code == 0 and names(t, "pairs") == ["a1-b1", "a1-b2", "a1-b3", "a3-b1"]
              and all(after[name] == digest for name, digest in held.items())
              and sorted(set(after) - set(held)) == [
                  "a1-b3/a.xyz", "a1-b3/b.xyz", "a1-b3/job.xtb"],
              f"{code} {out}{err} {sorted(set(after) - set(held))}")

        # A rerun with the same partners reuses; other partners are refused.
        _dock_guest(t.root / "other", charge=0)
        frames = (t.root / "other" / "crest_conformers.xyz").read_text()
        (t.root / "other" / "crest_conformers.xyz").write_text(
            frames.replace("0.100000", "0.150000"))
        held = snapshot(t.root)
        code, out, err = t.run("dock", "a", "b", "--labels", "A", "B", "--add",
                               "--guest-points", "2", "--no-focus",
                               "--draft", str(t.root / "pairs"))
        check("an identical rerun reuses its jobs and writes none",
              code == 0 and "wrote" not in out and snapshot(t.root) == held,
              f"{code} {out}{err}")
        code, out, err = t.run("dock", "a", "other", "--labels", "A", "B", "--add",
                               "--guest-points", "2,3", "--no-focus",
                               "--draft", str(t.root / "pairs"))
        check("a different B with B's charge and multiplicity, same conformer 1, "
              "is refused at a1-b2 with the fresh-folder remedy and no writes",
              code == 2 and "a1-b2" in err
              and err.strip().endswith("rerun the plan in a fresh folder")
              and snapshot(t.root) == held, f"{code} {out}{err}")


def test_a_dead_crest_does_not_blame_the_xtb_build():
    print("\n#379: a dead CREST is named, and the xtb build is not blamed")
    import json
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
        screen = screen_standin(root, {})
        with screen_env(root):
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                      "none", "--xtb", str(screen),
                                      "--cores", "1")
        assert code == 0, (out, err)
        document = json.loads((folder / "candidates.json").read_text())
        document["ceiling"] = 250.0
        for candidate in document["candidates"]:
            candidate["screen"]["above_ceiling"] = None
            candidate["screen"]["product_energy_kj"] = -40.0
        (folder / "candidates.json").write_text(json.dumps(document, indent=1))
        crest = root / "dying-crest"
        crest.write_text("#!/bin/sh\n"
                         'if [ "$1" = "--version" ]; then\n'
                         "  echo 'Conformer-Rotamer Ensemble Sampling Tool'\n"
                         "  echo '        Version 3.0.2'\n  exit 0\nfi\n"
                         "echo 'Conformer-Rotamer Ensemble Sampling Tool'\n"
                         "sleep 2\necho boom\nexit 1\n")
        crest.chmod(0o755)
        xtb = route_xtb(root)
        standins = bench_arm_standins(root)
        with _route_env(root, folder, root):
            code, out, err = explore_route(root, folder, "--plan",
                                      "--crest-ok", "A",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(crest), "--cores", "1")
        text = out + err
        check("a dead CREST exits non-zero naming CREST",
              code != 0 and "crest/a" in text.lower(), f"{code} {text[-400:]}")
        check("a dead CREST does not read as a wrong xtb build",
              "PR #1089" not in text, f"{code} {text[-400:]}")


def test_poses_over_an_unfinished_docking():
    print("\n#379: --plan --poses N rewrites an unfinished docking's jobs at N")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _ = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}])
        standins = bench_arm_standins(root)
        marker = root / "die"
        marker.write_text("x")
        dying = _dying_xtb(root, marker)
        _route_plan_run(root, folder, standins, dying)
        marker.unlink()
        xtb = route_xtb(root)
        with _route_env(root, folder, root):
            code, out, err = _route_plan_run(root, folder, standins, xtb,
                                             "--poses", "7")
        line = (folder / "dock/a1-b1/job.xtb").read_text().splitlines()[-1]
        check("--poses 7 is honoured over an unfinished docking",
              code == 0 and "--nfinal 7" in line,
              f"{code}; {line}; {(out + err)[:200]!r}")


def test_a_timeout_leaves_a_docking_it_did_not_start():
    from pathlib import Path
    print("\n#380: a plan whose docking wait times out stops the job it "
          "started, not one already running")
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
        process = _slow_plan_with_timeout(root, folder, standins, slow, 2,
                                          "--conformers", "1")
        try:
            out = process.communicate(timeout=60)[0]
            time.sleep(2)
            alive_after = bool(_procs_under(folder / "dock/a2-b1"))
            check("the docking running before the timed-out plan outlives it",
                  started[0] == 0 and alive_before and alive_after
                  and process.returncode != 0,
                  f"run {started[0]} {(started[1] + started[2])[:200]}; "
                  f"before {alive_before}, after {alive_after}; "
                  f"exit {process.returncode}; {out[-300:]}")
        finally:
            _kill_under(folder)
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                pass


def test_poses_over_a_running_docking():
    from pathlib import Path
    print("\n#380: --poses over a running docking exits non-zero and leaves "
          "its job and folder alone")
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
        first = _slow_plan(root, folder, standins, slow)
        try:
            deadline = time.time() + 60
            while time.time() < deadline and not (root / "docking").exists():
                time.sleep(0.2)
            time.sleep(1)
            job = folder / "dock" / "a1-b1" / "job.xtb"
            before = job.read_bytes() if job.is_file() else b""
            before_procs = sorted(pid for pid, _cwd, cmd in
                                  _procs_under(folder / "dock" / "a1-b1")
                                  if "slow-xtb" in cmd)
            second = _slow_plan(root, folder, standins, slow, "--poses", "7")
            second.communicate(timeout=40)
            time.sleep(1)
            after_procs = sorted(pid for pid, _cwd, cmd in
                                 _procs_under(folder / "dock" / "a1-b1")
                                 if "slow-xtb" in cmd)
            check("the plan exits non-zero", second.returncode != 0,
                  f"{second.returncode}")
            check("the live job's folder and job file are unchanged",
                  job.is_file() and job.read_bytes() == before,
                  f"{sorted(path.name for path in (folder / 'dock').iterdir())}")
            check("no second xtb was started", after_procs == before_procs,
                  f"before {before_procs}, after {after_procs}")
        finally:
            _kill_under(folder)
            for process in (first,):
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except OSError:
                    pass


def test_added_jobs_keep_the_dockings_poses():
    from pathlib import Path
    print("\n#380: jobs added to a later plan keep the docking's --poses")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root)
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        with _route_env(root, folder, root / "prepared"):
            first = _route_plan_run(root, folder, standins, xtb,
                                    "--conformers", "2", "--poses", "7")
            second = _route_plan_run(root, folder, standins, xtb,
                                     "--conformers", "4")
        finals = {name: (folder / "dock" / name / "job.xtb").read_text()
                  .splitlines()[-1] for name in _plan_job_names(folder)}
        nfinal = {name: line.split("--nfinal")[1].split()[0]
                  for name, line in finals.items()}
        check("every added job keeps --nfinal 7", set(nfinal.values()) == {"7"},
              f"{first[0]} {second[0]} {nfinal} {(second[1] + second[2])[-200:]}")


def test_derive_refuses_a_bad_constraint():
    print("\n#275: derive refuses what a constrained optimisation cannot mean")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _derive_job(root, "src")
        failed = _hydride_set(root)
        cases = [
            ("an atom outside the geometry", ["--constrain", "0", "3", "1.5"],
             "atom 3 is outside the geometry: it has 3 atoms"),
            ("I equal to J", ["--constrain", "1", "1", "1.5"],
             "I and J are both atom 1"),
            ("a value that is not a number", ["--constrain", "0", "1", "near"],
             "positive number"),
            ("a negative value", ["--constrain", "0", "1", "-1.5"], "positive number"),
            ("zero", ["--constrain", "0", "1", "0"], "positive number"),
            ("--from-set with a partner set", ["--from-set", str(root / "set.json"),
                                               "--stage", "aligned"],
             "resolve it with `propose --resolve` first"),
            ("--from-set without --stage", ["--from-set", str(root / "ec.json")],
             "--from-set needs --stage"),
            ("--constrain and --from-set together",
             ["--constrain", "0", "1", "1.5", "--from-set", str(root / "ec.json"),
              "--stage", "aligned"], "use one"),
            ("--constrain and a scan", ["--constrain", "0", "1", "1.5",
                                        "--scan-distance", "0", "1", "2.0", "5"],
             "do not combine with a --scan-*"),
            ("--constrain and an IRC", ["--constrain", "0", "1", "1.5", "--irc"],
             "do not combine with --irc"),
            ("--constrain and an NEB-TS", ["--constrain", "0", "1", "1.5",
                                           "--neb-ts", "src"], "do not combine with --neb-ts"),
            ("--constrain and a single point", ["--constrain", "0", "1", "1.5",
                                                "--single-point"],
             "do not combine with --single-point"),
            ("--crest and a constraint", ["--crest", "ancopt", "--method", "gfn2",
                                          "--constrain", "0", "1", "1.5"],
             "--constrain, --from-set and --stage are for ORCA inputs"),
        ]
        for index, (name, argv, reason) in enumerate(cases):
            code, out, err = _derive(root, "src", *argv, "--draft",
                                     str(root / f"d{index}"), "--no-focus")
            check(f"{name} exits 2 naming the reason",
                  failed is None and code == 2 and reason in (out + err),
                  f"exit {code} {(out + err).strip()[:200]}")
            check(f"{name} writes no draft", not (root / f"d{index}").exists(), "written")

        # A resolved set whose encounter complex is another geometry.
        _derive_job(root, "water")
        code, out, err = _derive(root, "water", "--from-set", str(root / "ec.json"),
                                 "--stage", "aligned", "--draft", str(root / "wrong"),
                                 "--no-focus")
        check("a set resolved to another encounter complex exits 2 naming both atom counts",
              code == 2 and "which has 9 atoms: this geometry has 3" in (out + err),
              f"exit {code} {(out + err).strip()[:200]}")


def test_derive_like_takes_the_unconstrained_input():
    print("\n#275: the free optimisation from a constrained job takes the EC's own input")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _derive_job(root, "constrained",
                    inp=("%geom\n  Constraints\n    { B 0 1 1.500 C }\n  end\nend\n"
                         "! XTB Opt\n* xyzfile 0 1 job.xyz\n"))
        _derive_job(root, "opt")
        code, out, err = _derive(root, "constrained", "--like", "opt",
                                 "--draft", str(root / "free"), "--no-focus")
        lines = _geom_lines(root / "free" / "job.inp") if code == 0 else []
        check("the draft keeps the optimised EC's MaxIter 400 and carries no Constraints",
              code == 0 and lines == ["%geom", "MaxIter 400", "end"],
              f"exit {code} {lines} {(out + err).strip()[:200]}")


def test_derive_push_interpolates_from_the_start():
    print("\n#287: --push writes each set bond at start + (target - start) x K/N")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _hydride_set(root)
        sum_fc = _RADIUS_H + _RADIUS_C
        if failed is None:
            formed, formed_start, broken, broken_start = _push_lengths(root)
            start = (formed_start, broken_start)
            target = (sum_fc * 1.0, sum_fc * 1.6)
            for step in (1, 3, 6):
                code, out, err = _derive(
                    root, "ec", "--from-set", str(root / "ec.json"),
                    "--stage", "target", "--push", f"{step}/6",
                    "--push-start", "ec", "--keywords", "! XTB Opt",
                    "--draft", str(root / f"p{step}"), "--no-focus")
                lines = _geom_lines(root / f"p{step}" / "job.inp") if code == 0 else []
                check(f"step {step}/6 interpolates both set bonds from S's lengths",
                      code == 0 and lines == _push_lines(formed, start, broken,
                                                         target, step, 6),
                      f"{failed or ''} exit {code} {lines} "
                      f"{(out + err).strip()[:200]}")
            code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", "check", str(root / "p3")])
            check("chemchi check accepts the 3/6 push draft",
                  code == 0 and "0 error(s)" in out, f"exit {code} {out[-200:]}")
        else:
            for label in ("step 1/6", "step 3/6", "step 6/6", "the check"):
                check(label, False, failed)


def test_derive_push_step_n_is_the_old_jump():
    print("\n#287: the last push step writes exactly the old one-jump target")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _hydride_set(root)
        if failed is None:
            for label, name, flag in (
                    ("6/6", "six", ["--push", "6/6", "--push-start", "ec"]),
                    ("1/1", "one", ["--push", "1/1", "--push-start", "ec"])):
                code, out, err = _derive(
                    root, "ec", "--from-set", str(root / "ec.json"),
                    "--stage", "target", *flag, "--keywords", "! XTB Opt",
                    "--draft", str(root / f"push-{name}"), "--no-focus")
                pushed = _geom_lines(root / f"push-{name}" / "job.inp") if code == 0 else []
                code, out, err = _derive(
                    root, "ec", "--from-set", str(root / "ec.json"),
                    "--stage", "target", "--keywords", "! XTB Opt",
                    "--draft", str(root / f"jump-{name}"), "--no-focus")
                jumped = _geom_lines(root / f"jump-{name}" / "job.inp") if code == 0 else []
                check(f"--push {label} writes the same lines as --stage target alone",
                      pushed != [] and pushed == jumped, f"{pushed} {jumped}")
        else:
            check("the last push step equals the one jump", False, failed)
            check("1/1 equals the one jump", False, failed)


def test_derive_push_holds_a_pair_outside_the_set():
    print("\n#284: --push-hold I J holds a pair outside the set at its length in the "
          "geometry the step starts from, after the set's own rows, and refuses what "
          "it cannot mean")
    import math
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _hydride_set(root)
        sum_fc = _RADIUS_H + _RADIUS_C
        if failed is None:
            formed, formed_start, broken, broken_start = _push_lengths(root)
            # Methoxide's O (4) and formaldehyde's C (6): no bond of the set.
            held = math.dist(_HYDRIDE_EC[4][1:], _HYDRIDE_EC[6][1:])
            code, out, err = _derive(
                root, "ec", "--from-set", str(root / "ec.json"),
                "--stage", "target", "--push", "3/6", "--push-start", "ec",
                "--push-hold", "4", "6", "--keywords", "! XTB Opt",
                "--draft", str(root / "h3"), "--no-focus")
            lines = _geom_lines(root / "h3" / "job.inp") if code == 0 else []
            expected = _push_lines(formed, (formed_start, broken_start), broken,
                                   (sum_fc * 1.0, sum_fc * 1.6), 3, 6)
            expected = expected[:-2] + [f"{{ B 4 6 {held:.3f} C }}", "end", "end"]
            check("the held pair follows the set's rows at its length in S",
                  code == 0 and lines == expected,
                  f"exit {code} {lines} expected {expected} {(out + err).strip()[:200]}")
            # From a PREV whose H5 moved, a held O4-H5 takes PREV's length:
            # the step holds the pair where the path has it, not where S did.
            moved = [list(atom) for atom in _HYDRIDE_EC]
            moved[5][1] = 3.2
            (root / "shapes" / "moved.xyz").write_text(
                f"{len(moved)}\n\n"
                + "".join(f"{element} {x:.6f} {y:.6f} {z:.6f}\n"
                          for element, x, y, z in moved))
            run_chemchi(["--root", str(root), "--liveness", "mtime", "--no-cache", "new",
                      str(root / "shapes" / "moved.xyz"), "--charge", "-1", "--mult", "1",
                      "--draft", str(root / "moved"), "--no-focus"])
            code, out, err = _derive(
                root, "moved", "--from-set", str(root / "ec.json"),
                "--stage", "target", "--push", "3/6", "--push-start", "ec",
                "--push-hold", "4", "5", "--keywords", "! XTB Opt",
                "--draft", str(root / "h3-moved"), "--no-focus")
            lines = _geom_lines(root / "h3-moved" / "job.inp") if code == 0 else []
            in_prev = math.dist(moved[4][1:], moved[5][1:])
            check("the held pair takes its length in PREV",
                  code == 0 and f"{{ B 4 5 {in_prev:.3f} C }}" in lines,
                  f"exit {code} {lines} expected {in_prev:.3f} {(out + err).strip()[:200]}")
            base = ["--from-set", str(root / "ec.json"), "--stage", "target",
                    "--push", "3/6", "--push-start", "ec"]
            pair = formed
            for index, (name, argv) in enumerate((
                    ("--push-hold without --push", ["--from-set", str(root / "ec.json"),
                                               "--stage", "target", "--push-hold", "4", "6"]),
                    ("--push-hold on a pair of the set",
                     base + ["--push-hold", str(pair[1]), str(pair[0])]),
                    ("--push-hold on one atom", base + ["--push-hold", "4", "4"]),
                    ("--push-hold past the last atom", base + ["--push-hold", "4", "9"]),
                    ("--push-hold that is not two numbers", base + ["--push-hold", "4", "x"]))):
                draft = root / f"bad{index}"
                code, out, err = _derive(root, "ec", *argv, "--keywords", "! XTB Opt",
                                         "--draft", str(draft), "--no-focus")
                check(f"{name} exits 2 and writes no draft",
                      code == 2 and not draft.exists(),
                      f"exit {code} {(out + err).strip()[:200]}")
        else:
            check("the held pair follows the set's rows", False, failed)


def test_derive_push_steps_the_aligned_stage():
    print("\n#284: --push with --stage aligned walks the formed inter-partner bond "
          "from its start to sum + 1.2 A, so the Aligned EC is approached in steps")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _hydride_set(root)
        sum_fc = _RADIUS_H + _RADIUS_C
        if failed is None:
            formed, formed_start, _broken, _broken_start = _push_lengths(root)
            for step in (1, 3, 6):
                code, out, err = _derive(
                    root, "ec", "--from-set", str(root / "ec.json"),
                    "--stage", "aligned", "--push", f"{step}/6",
                    "--push-start", "ec", "--keywords", "! XTB Opt",
                    "--draft", str(root / f"a{step}"), "--no-focus")
                lines = _geom_lines(root / f"a{step}" / "job.inp") if code == 0 else []
                value = formed_start + (sum_fc + 1.2 - formed_start) * step / 6
                check(f"step {step}/6 holds only the formed bond, {step}/6 of the way "
                      f"to sum + 1.2 A",
                      code == 0 and lines == ["%geom", "Constraints",
                                              f"{{ B {formed[0]} {formed[1]} "
                                              f"{value:.3f} C }}", "end", "end"],
                      f"exit {code} {lines} {(out + err).strip()[:200]}")
            code, out, err = _derive(
                root, "ec", "--from-set", str(root / "ec.json"),
                "--stage", "aligned", "--keywords", "! XTB Opt",
                "--draft", str(root / "jump"), "--no-focus")
            jumped = _geom_lines(root / "jump" / "job.inp") if code == 0 else []
            last = root / "a6" / "job.inp"
            stepped = _geom_lines(last) if last.is_file() else []
            check("the last step writes the same lines as --stage aligned alone",
                  jumped != [] and stepped == jumped, f"{stepped} {jumped}")
        else:
            for label in ("step 1/6", "step 3/6", "step 6/6", "the last step"):
                check(label, False, failed)


def test_derive_push_refuses_what_it_cannot_mean():
    print("\n#287: each push refusal exits 2 and writes no draft")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _hydride_set(root)
        # A start with one atom too many, and one of the same count in another
        # order: the push cannot measure its starts there.
        for name, atoms, charge, mult in (
                ("extra", _HYDRIDE_EC + [("H", 8.0, 0.0, 0.0)], "0", "1"),
                ("reordered", [_HYDRIDE_EC[1], _HYDRIDE_EC[0]]
                 + _HYDRIDE_EC[2:], "-1", "1")):
            (root / "shapes" / f"{name}.xyz").write_text(
                f"{len(atoms)}\n\n"
                + "".join(f"{element} {x:.6f} {y:.6f} {z:.6f}\n"
                          for element, x, y, z in atoms))
            code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", "new",
                                       str(root / "shapes" / f"{name}.xyz"),
                                       "--charge", charge, "--mult", mult,
                                       "--draft", str(root / name), "--no-focus"])
            if code != 0:
                failed = failed or f"{name}: exit {code} {(out + err).strip()}"
        base = ["--from-set", str(root / "ec.json"), "--stage", "target",
                "--push-start", "ec"]
        cases = [
            ("--push without --stage", ["--push", "1/6", "--from-set",
                                        str(root / "ec.json"), "--push-start", "ec"]),
            ("--push without --from-set", ["--push", "1/6", "--push-start", "ec"]),
            ("--push without --push-start", ["--push", "1/6", "--from-set",
                                             str(root / "ec.json"),
                                             "--stage", "target"]),
            ("--push-start without --push", ["--push-start", "ec", "--from-set",
                                             str(root / "ec.json"),
                                             "--stage", "target"]),
            ("step 0", ["--push", "0/6"] + base),
            ("step past N", ["--push", "7/6"] + base),
            ("N of 0", ["--push", "1/0"] + base),
            ("not two integers", ["--push", "3"] + base),
            ("not integers at all", ["--push", "a/b"] + base),
            ("a start with one atom too many", ["--push", "1/6", "--from-set",
                                                str(root / "ec.json"),
                                                "--stage", "target",
                                                "--push-start", "extra"]),
            ("a start in another order", ["--push", "1/6", "--from-set",
                                          str(root / "ec.json"),
                                          "--stage", "target",
                                          "--push-start", "reordered"]),
            ("a scan", ["--push", "1/6", "--scan-distance", "0", "1", "2.0", "5"]
             + base),
            ("an IRC", ["--push", "1/6", "--irc"] + base),
            ("an NEB-TS", ["--push", "1/6", "--neb-ts", "ec"] + base),
            ("a single point", ["--push", "1/6", "--single-point"] + base),
            ("a --constrain", ["--push", "1/6", "--constrain", "0", "1", "1.5"]
             + base),
        ]
        for index, (name, argv) in enumerate(cases):
            draft = root / f"r{index}"
            code, out, err = _derive(root, "ec", *argv, "--keywords", "! XTB Opt",
                                     "--draft", str(draft), "--no-focus")
            check(f"{name} exits 2 and writes no draft",
                  failed is None and code == 2 and not draft.exists(),
                  f"{failed or ''} exit {code} {(out + err).strip()[:200]}")


def test_build_replaces_the_picked_atoms():
    print("\nbuild: a picked atom and its far side give way to a fragment end")
    import tempfile
    from pathlib import Path

    from rdkit import Chem
    from rdkit.Chem import rdDetermineBonds

    from chemchi.build.core import BuildError, build
    from chemchi.core.geometry import read_xyz

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "diol.xyz"
        path.write_text(DIOL_XYZ)
        atoms = read_xyz(path)

        bridged = build(atoms, 0, [1, 7], BRIDGE)
        check("a bridge replaces 5 + 5 atoms around two anchors: 16 kept, 30 atoms, "
              "C8H16O2 -> C11H14O5 at charge 0, bonds (0, 16) and (4, 24) 1.40-1.60 A",
              bridged.kept == 16 and bridged.removed == [5, 5]
              and len(bridged.atoms) == 30
              and bridged.formula == ("C8H16O2", "C11H14O5")
              and bridged.charge == (0, 0)
              and [(a, b) for a, b, _ in bridged.new_bonds] == [(0, 16), (4, 24)]
              and all(1.40 <= d <= 1.60 for _, _, d in bridged.new_bonds),
              f"{bridged.kept} {bridged.removed} {len(bridged.atoms)} "
              f"{bridged.formula} {bridged.charge} {bridged.new_bonds}")

        expected_kept = [2, 3, 4, 5, 6, 9, 13, 14, 15, 16, 17, 18, 19, 20, 24, 25]
        check("the 16 kept atoms are the source's in order and keep their coordinates",
              bridged.kept_atoms == expected_kept
              and bridged.atoms[:16] == [atoms[i] for i in expected_kept],
              f"{bridged.kept_atoms}")

        block = (f"{len(bridged.atoms)}\n\n"
                 + "".join(f"{el} {x!r} {y!r} {z!r}\n"
                           for el, x, y, z in bridged.atoms))
        product = Chem.MolFromXYZBlock(block)
        rdDetermineBonds.DetermineBonds(product, charge=0)
        Chem.AssignStereochemistryFrom3D(product)
        smiles = Chem.MolToSmiles(Chem.RemoveHs(product))
        expected = Chem.MolFromSmiles("O=C1COC(=O)[C@@H]2CCC[C@@H](C2)C(=O)OC1")
        check("the product is the meso diester: the kept ring keeps its cis configuration",
              smiles == Chem.MolToSmiles(expected),
              f"got {smiles}, expected {Chem.MolToSmiles(expected)}")

        check("the fit onto the two sites is real and the closest contact is clear",
              bridged.contact[0] >= 1.5 and bridged.fit is not None
              and 0.0 <= bridged.fit < 2.0,
              f"contact {bridged.contact} fit {bridged.fit}")

        methyl = build(atoms, 0, [10], "[*:1]C")
        check("one pick substitutes the H on O0: 25 kept, 29 atoms, C9H18O2, no fit",
              methyl.kept == 25 and len(methyl.atoms) == 29
              and methyl.formula == ("C8H16O2", "C9H18O2")
              and [(a, b) for a, b, _ in methyl.new_bonds] == [(0, 25)]
              and methyl.fit is None,
              f"{methyl.kept} {len(methyl.atoms)} {methyl.formula} "
              f"{methyl.new_bonds} {methyl.fit}")

        ketone = build(atoms, 0, [10], "[*:1]C(=O)C")
        check("a three-heavy-atom fragment gives C10H18O3, bonded (0, 25), clear contact",
              ketone.formula == ("C8H16O2", "C10H18O3")
              and [(a, b) for a, b, _ in ketone.new_bonds] == [(0, 25)]
              and ketone.contact[0] >= 1.5,
              f"{ketone.formula} {ketone.new_bonds} {ketone.contact}")

        def refused(picks_arg, charge_arg, fragment_arg, message, startswith=False):
            try:
                build(atoms, charge_arg, picks_arg, fragment_arg)
            except BuildError as exc:
                got = str(exc)
                return got.startswith(message) if startswith else got == message
            return False

        check("the six refusals say exactly what is wrong",
              refused([3], 0, "[*:1]C",
                      "replacing atom 3 would remove 25 of 26 atoms: pick the atom "
                      "that leaves, not one that stays")
              and refused([1], 0, BRIDGE,
                          "1 atom(s) given: the fragment needs exactly [*:1]")
              and refused([1, 7], 0, "[*:1]C",
                          "2 atom(s) given: the fragment needs exactly [*:1] and [*:2]")
              and refused([1, 2], 0, "[*:1]CC[*:2]",
                          "replacing atom 2 would remove 21 of 26 atoms: pick the atom "
                          "that leaves, not one that stays")
              and refused([1, 1], 0, "[*:1]CC[*:2]",
                          "the two picked atoms replace overlapping parts of the molecule")
              and refused([1, 7], 1, "[*:1]CC[*:2]",
                          "the bond orders cannot be read at charge 1: ", startswith=True),
              "one of the refusals was not exact")

        again = build(atoms, 0, [1, 7], BRIDGE)
        check("a second build gives identical atoms", again.atoms == bridged.atoms,
              "the build is not deterministic")

        # The atom map is built inside `build` from the picks and the fragment,
        # so no argument a caller can pass gives it a wrong one; the helper is
        # the only place the guard against fitting a wrong map can be seen.
        from chemchi.build.core import _align, _conformers, _fragment, _molecule
        frag, dummies, ends = _fragment("[*:1]C", 1)
        shapes = _conformers(frag, dummies, 11, 1)
        host = _molecule(atoms, 0)
        cid = shapes.GetConformers()[0].GetId()

        def map_refused(pairs):
            try:
                _align(shapes, cid, host, pairs)
            except BuildError:
                return True
            return False

        check("a wrong atom map is refused: one pair, an atom outside either molecule, "
              "an atom matched twice",
              map_refused([(dummies[0], 0)])
              and map_refused([(dummies[0], 0), (shapes.GetNumAtoms(), 10)])
              and map_refused([(dummies[0], 0), (ends[1], len(atoms))])
              and map_refused([(dummies[0], 0), (ends[1], 0)])
              and not map_refused([(dummies[0], 0), (ends[1], 10)]),
              "a wrong map was fitted, or a right one refused")


def test_build_writes_a_checked_draft():
    print("\nbuild: a checked draft from a job, the picks and the fragment")
    import tempfile
    from pathlib import Path

    from chemchi.core.geometry import read_xyz

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        P = str(root / "diol.xyz")
        (root / "diol.xyz").write_text(DIOL_XYZ)
        run = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([*run, "new", P, "--charge", "0", "--mult", "1",
                                   "--draft", str(root / "diol"), "--no-focus"])
        made = code == 0 and not err

        bridged = root / "bridged"
        code, out, err = run_chemchi([*run, "build", "diol", "--at", "1", "7",
                                   "--fragment", BRIDGE, "--draft", str(bridged),
                                   "--no-focus"])
        lines = out.splitlines()
        check("the text is the write, the replacements, the formula, the bonds, the fit, "
              "the contact, the ranges and the check summary",
              made and code == 0 and len(lines) == 8
              and lines[0] == (f"wrote draft {bridged}: job.inp, job.xyz "
                               "(30 atoms: 16 kept, 14 new)")
              and lines[1] == (f"replaced atom 1 (and 4 beyond it), atom 7 (and 4 beyond it) "
                               f"with {BRIDGE}")
              and lines[2] == "formula C8H16O2 -> C11H14O5, charge 0 -> 0"
              and lines[3].startswith("new bonds 0-16 C-C ") and ", 4-24 C-C " in lines[3]
              and lines[4].startswith("fit onto the sites ")
              and lines[5].startswith("closest new contact ")
              and lines[6] == "kept atoms 0-15 keep their order; new atoms 16-29"
              and lines[7] == ("0 error(s), 0 warning(s) · 30 atoms, 120 electrons, "
                               "charge 0, multiplicity 1"),
              f"{code} {lines!r}")

        check("the draft input is the source input with the build note and the new charge",
              (bridged / "job.inp").read_text()
              == f"# chemchi draft: diol · input geometry, job.xyz · build {BRIDGE} at 1 7\n"
                 f"# chemchi new: {P}\n! XTB Opt\n* xyzfile 0 1 job.xyz\n",
              repr((bridged / "job.inp").read_text()))

        written = read_xyz(bridged / "job.xyz")
        source = read_xyz(root / "diol.xyz")
        kept = [2, 3, 4, 5, 6, 9, 13, 14, 15, 16, 17, 18, 19, 20, 24, 25]
        check("the draft xyz has 30 atoms and its first 16 are the source's kept atoms in order",
              written is not None and len(written) == 30
              and all(written[i][0] == source[j][0]
                      and all(abs(written[i][k] - source[j][k]) <= 1e-6 for k in (1, 2, 3))
                      for i, j in enumerate(kept)),
              f"{len(written) if written else None}")

        code, doc, err = run_json([*run, "build", "diol", "--at", "1", "7",
                                "--fragment", BRIDGE, "--draft", str(root / "b2"),
                                "--no-focus"])
        check("--json reports the counts, the formula and the new bonds",
              code == 0 and doc is not None
              and doc["build"]["atoms"] == 30 and doc["build"]["kept"] == 16
              and doc["build"]["new"] == [16, 29] and doc["build"]["removed"] == [5, 5]
              and doc["build"]["formula"] == ["C8H16O2", "C11H14O5"]
              and [b["atoms"] for b in doc["build"]["new_bonds"]] == [[0, 16], [4, 24]],
              f"{code} {doc} {err!r}")

        # `.get`, so on a tree without the map this fails as a check rather than
        # raising: the map is what the ticket adds, and its absence is the failure.
        mapped = doc["build"].get("kept_atoms") if doc and "build" in doc else None
        check("--json reports the source-to-product map: `kept_atoms` is the kept "
              "atoms' source indices in product order",
              mapped == kept, f"{mapped!r}")

        built = read_xyz(root / "b2" / "job.xyz")
        check("indexing the built geometry through the map returns the source's kept atoms, "
              "and the new atoms are the product range above `kept`",
              isinstance(mapped, list) and built is not None
              and len(mapped) == doc["build"]["kept"]
              and doc["build"]["new"] == [doc["build"]["kept"], doc["build"]["atoms"] - 1]
              and all(built[i][0] == source[j][0]
                      and all(abs(built[i][k] - source[j][k]) <= 1e-6 for k in (1, 2, 3))
                      for i, j in enumerate(mapped) if i < doc["build"]["kept"]),
              f"{mapped!r} {len(built) if built else None}")

        ether = root / "ether.xyz"
        code, out, err = run_chemchi([*run, "build", "diol", "--at", "10",
                                   "--fragment", "[*:1]C", "-o", str(ether)])
        lines = out.splitlines()
        over, out2, err2 = run_chemchi([*run, "build", "diol", "--at", "10",
                                     "--fragment", "[*:1]C", "-o", str(ether)])
        single = read_xyz(ether)
        check("one pick with -o writes a 29-atom XYZ and a second run never overwrites it",
              code == 0 and len(lines) >= 6 and lines[1] == "replaced atom 10 with [*:1]C"
              and not any(line.startswith("fit onto") for line in lines)
              and single is not None and len(single) == 29
              and over == 2 and "exists: build never writes over a file" in err2,
              f"{code} {lines!r} {over} {(out2 + err2)!r}")

        multi = root / "multi"
        run_chemchi([*run, "new", P, "--charge", "0", "--mult", "1",
                  "--draft", str(multi), "--no-focus"])
        (multi / "job.inp").write_text("! QM/XTB B97-3c Opt\n%qmmm QMAtoms {0:9} end end\n"
                                       "* xyzfile 0 1 job.xyz\n")
        code, out, err = run_chemchi([*run, "build", "multi", "--at", "10",
                                   "--fragment", "[*:1]C", "--draft", str(root / "bad1"),
                                   "--no-focus"])
        layered = code == 2 and "build works on a single-layer job" in err
        code, out, err = run_chemchi([*run, "build", "diol", "--at", "1", "7",
                                   "--fragment", "[*:1]C", "--draft", str(root / "bad2"),
                                   "--no-focus"])
        check("a multilayer source and a fragment that does not match the picks are refused",
              layered and code == 2
              and "2 atom(s) given: the fragment needs exactly [*:1] and [*:2]" in err,
              f"{layered} {code} {(out + err)!r}")


def test_build_replaces_only_across_a_single_bond():
    print("\nbuild: a pick joined to its anchor by a double bond is refused")
    import tempfile
    from pathlib import Path

    from chemchi.build.core import BuildError, build
    from chemchi.core.geometry import read_xyz

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "diol.xyz"
        path.write_text(DIOL_XYZ)
        bridged = build(read_xyz(path), 0, [1, 7], BRIDGE)

        try:
            build(bridged.atoms, 0, [17], "[*:1]C")
            got = None
        except BuildError as exc:
            got = str(exc)
        check("a pick joined to its anchor by a double bond is refused exactly",
              got == "atom 17 is joined to atom 16 by a double bond: "
                     "build replaces an atom only across a single bond",
              f"{got!r}")


def test_derive_writes_a_crest_job():  # noqa: PLR0915
    print("\nderive --crest: a CREST TOML job, with the chosen method, solvent and hold")
    import tempfile
    import tomllib
    from pathlib import Path


    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "diol.xyz").write_text(DIOL_XYZ)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        run_chemchi([*argv, "new", str(root / "diol.xyz"), "--charge", "0", "--mult", "1",
                  "--draft", str(root / "diol"), "--no-focus"])

        def contents(path):
            path = Path(path)
            return path.read_text() if path.is_file() else None

        code, out, err = run_chemchi([
            *argv, "derive", "diol", "--crest", "imtd-gc", "--method", "gfnff",
            "--solvent", "water", "--threads", "8", "--draft", str(root / "x1"),
            "--no-focus"])
        toml = contents(root / "x1" / "job.toml")
        check("derive --crest writes the runtype, method, solvent and threads into job.toml",
              code == 0 and toml == (
                  "# chemchi crest job: diol · input geometry, job.xyz\n"
                  'input = "job.xyz"\n'
                  'runtype = "imtd-gc"\n'
                  "threads = 8\n"
                  "\n"
                  "[calculation]\n"
                  "\n"
                  "[[calculation.level]]\n"
                  'method = "gfnff"\n'
                  "chrg = 0\n"
                  "uhf = 0\n"
                  'alpb = "water"\n'),
              f"{code} {(out + err)!r} {toml!r}")

        check("the text's first line names the draft, its files, the runtype "
              "and the method",
              code == 0 and out.splitlines()[0] == (
                  f"wrote CREST job {root / 'x1'}: job.toml, job.xyz "
                  f"(26 atoms) · imtd-gc · gfnff"),
              f"{code} {out!r} {err!r}")

        solvent = 'a"b\\c'
        code, out, err = run_chemchi([
            *argv, "derive", "diol", "--crest", "imtd-gc", "--method", "gfnff",
            "--threads", "2", "--solvent", solvent, "--draft", str(root / "x9"),
            "--no-focus"])
        job_toml = root / "x9" / "job.toml"
        alpb = None
        if job_toml.is_file():
            alpb = tomllib.loads(job_toml.read_text())["calculation"]["level"][0]["alpb"]
        check("a solvent holding a quote and a backslash is written as one TOML string",
              code in (0, 1) and alpb == 'a"b\\c',
              f"{code} {(out + err)!r} {alpb!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "diol", "--crest", "imtd-gc", "--method", "gfn2",
            "--threads", "2", "--hold", "0:3", "--draft", str(root / "x1h"),
            "--no-focus"])
        toml = contents(root / "x1h" / "job.toml") or ""
        xcontrol = contents(root / "x1h" / "job.xcontrol")
        check("--hold names job.xcontrol and writes the $constrain and $metadyn blocks",
              code == 0
              and toml.splitlines()[:5] == [
                  "# chemchi crest job: diol · input geometry, job.xyz",
                  'input = "job.xyz"', 'runtype = "imtd-gc"', "threads = 2",
                  'constraints = "job.xcontrol"']
              and xcontrol == "$constrain\n   atoms: 1-4\n   force constant=0.5\n"
                             "   reference=job.xyz\n$metadyn\n   atoms: 5-26\n$end\n",
              f"{code} {(out + err)!r} {toml!r} {xcontrol!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "diol", "--crest", "ancopt", "--method", "gfn2",
            "--threads", "2", "--hold", "0:3", "--draft", str(root / "a1"),
            "--no-focus"])
        xcontrol = contents(root / "a1" / "job.xcontrol")
        check("ancopt holds the atoms without a $metadyn block",
              code == 0 and xcontrol == "$constrain\n   atoms: 1-4\n"
                            "   force constant=0.5\n   reference=job.xyz\n$end\n",
              f"{code} {(out + err)!r} {xcontrol!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "diol", "--crest", "dynamics", "--method", "gfnff",
            "--threads", "2", "--md-length", "2", "--draft", str(root / "d1"),
            "--no-focus"])
        toml = contents(root / "d1" / "job.toml") or ""
        check("dynamics writes the [dynamics] block with the default temperature",
              code == 0 and toml.endswith(
                  "[dynamics]\nlength_ps = 2.0\ntstep = 2.0\ndump = 100.0\n"
                  "temp = 298.15\nshake = 2\n"),
              f"{code} {(out + err)!r} {toml!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "diol", "--crest", "ancopt", "--method", "gfn2",
            "--threads", "2", "--charge", "1", "--mult", "2",
            "--draft", str(root / "x10"), "--no-focus"])
        toml = contents(root / "x10" / "job.toml") or ""
        check("--charge and --mult override the source's charge and multiplicity",
              code == 0 and "chrg = 1" in toml.splitlines()
              and "uhf = 1" in toml.splitlines(),
              f"{code} {(out + err)!r} {toml!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "diol", "--crest", "ancopt", "--method", "gfn2",
            "--draft", str(root / "x11"), "--no-focus"])
        toml = contents(root / "x11" / "job.toml") or ""
        check("without --threads the job.toml gets every core the machine has",
              code == 0 and f"threads = {os.cpu_count()}" in toml.splitlines(),
              f"{code} {(out + err)!r} {toml!r}")

        import json
        fake = _fake_orca(root / "orca_bin")
        orca = os.path.realpath(fake)
        orca_toml = (
            "# chemchi crest job: diol · input geometry, job.xyz\n"
            'input = "job.xyz"\n'
            'runtype = "ancopt"\n'
            "threads = 8\n"
            "\n"
            "[calculation]\n"
            "\n"
            "[[calculation.level]]\n"
            'method = "orca"\n'
            "chrg = 0\n"
            "uhf = 0\n"
            f"orca_cmd = {json.dumps(orca)}\n"
            'orca_template = "job.orcatemplate"\n')
        orca_template = "! r2scan-3c def2/J PAL4\n"
        code, out, err = run_chemchi([
            *argv, "derive", "diol", "--crest", "ancopt", "--method", "orca",
            "--orca-cmd", str(fake), "--orca-input", "! r2scan-3c def2/J PAL4",
            "--threads", "8", "--draft", str(root / "o1"), "--no-focus"])
        check("derive --method orca writes the level, its template and the cost warning",
              code == 0 and contents(root / "o1" / "job.toml") == orca_toml
              and contents(root / "o1" / "job.orcatemplate") == orca_template
              and "warning: an ORCA level on runtype ancopt: a plain ORCA job does "
                  "this faster" in out,
              f"{code} {(out + err)!r} {contents(root / 'o1' / 'job.toml')!r} "
              f"{contents(root / 'o1' / 'job.orcatemplate')!r}")

        saved_orca = os.environ.get("CHEMCHI_ORCA")
        try:
            os.environ["CHEMCHI_ORCA"] = str(fake)
            code, out, err = run_chemchi([
                *argv, "derive", "diol", "--crest", "ancopt", "--method", "orca",
                "--orca-input", "! r2scan-3c", "--draft", str(root / "o3"),
                "--no-focus"])
        finally:
            if saved_orca is None:
                os.environ.pop("CHEMCHI_ORCA", None)
            else:
                os.environ["CHEMCHI_ORCA"] = saved_orca
        toml = contents(root / "o3" / "job.toml") or ""
        check("without --orca-cmd the ORCA binary comes from CHEMCHI_ORCA",
              code == 0 and f"orca_cmd = {json.dumps(orca)}" in toml.splitlines(),
              f"{code} {(out + err)!r} {toml!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "diol", "--crest", "imtd-gc", "--method", "orca",
            "--orca-cmd", str(fake), "--orca-input", "! r2scan-3c", "--hold", "0:3",
            "--draft", str(root / "h1"), "--no-focus"])
        toml = contents(root / "h1" / "job.toml") or ""
        xcontrol = contents(root / "h1" / "job.xcontrol") or ""
        check("--hold works with --method orca and the template stays one line",
              code == 0 and 'constraints = "job.xcontrol"' in toml.splitlines()
              and 'method = "orca"' in toml.splitlines()
              and "$constrain" in xcontrol and "$metadyn" in xcontrol
              and contents(root / "h1" / "job.orcatemplate") == "! r2scan-3c\n",
              f"{code} {(out + err)!r} {toml!r} {xcontrol!r}")

        refusals = [
            (["--crest", "imtd-gc"], "--crest needs --method"),
            (["--crest", "dynamics", "--method", "gfnff"],
             "--crest dynamics needs --md-length PS"),
            (["--crest", "dynamics", "--method", "gfnff", "--md-length", "0"],
             "--md-length must be positive"),
            (["--crest", "ancopt", "--method", "gfnff", "--threads", "0"],
             "--threads must be at least 1"),
            (["--crest", "ancopt", "--method", "gfn2", "--md-length", "1"],
             "--md-length and --md-temp work with --crest dynamics"),
            (["--crest", "protonate", "--method", "gfn2", "--hold", "0:3"],
             "--hold cannot be used with --crest protonate"),
            (["--crest", "imtd-gc", "--method", "gfn2", "--hold", "0:25"],
             "--hold covers every atom"),
            (["--crest", "imtd-gc", "--method", "gfn2", "--keywords", "! XTB"],
             "are for ORCA inputs"),
            (["--method", "gfn2"], "work with --crest"),
            (["--crest", "ancopt", "--method", "orca", "--orca-cmd", str(fake)],
             "--method orca needs --orca-input"),
            (["--crest", "ancopt", "--method", "gfn2", "--orca-input", "! x"],
             "work with --method orca"),
            (["--crest", "ancopt", "--method", "orca", "--orca-cmd", str(fake),
              "--orca-input", "! x", "--solvent", "water"],
             "--method orca takes no --solvent"),
            (["--crest", "ancopt", "--method", "orca", "--orca-cmd", str(fake),
              "--orca-input", "r2scan-3c"],
             "--orca-input must be an ORCA ! line"),
            (["--crest", "ancopt", "--method", "orca", "--orca-cmd", str(fake),
              "--orca-input", "! r2scan-3c\n%maxcore 3000"],
             "--orca-input must be one line"),
            (["--crest", "ancopt", "--method", "orca", "--orca-cmd", str(fake),
              "--orca-input", "! x", "--mult", "3"],
             "--method orca needs a closed-shell job"),
            (["--crest", "ancopt", "--method", "orca", "--orca-cmd", str(fake),
              "--orca-input", "! x", "--orca-memory", "100"],
             "unrecognized arguments"),
            (["--crest", "ancopt", "--method", "orca", "--orca-cmd", str(root / "nothing"),
              "--orca-input", "! x"], "is not an executable file"),
            (["--crest", "ancopt", "--method", "orca", "--orca-cmd", str(fake),
              "--orca-template", "t.inp"],
             "unrecognized arguments"),
            (["--orca-input", "! x"], "work with --crest"),
        ]
        messages = []
        for i, (flags, message) in enumerate(refusals):
            target = root / f"r{i}"
            code, out, err = run_chemchi([*argv, "derive", "diol", *flags,
                                       "--draft", str(target), "--no-focus"])
            messages.append((code, target.exists(), message in err, err.strip()))
        check("every bad --crest derive exits 2 with its message and creates nothing",
              all(code == 2 and not exists and said for code, exists, said, _ in messages),
              f"{messages}")

        code, out, err = run_chemchi([*argv, "derive", "diol", "--xtb", "--opt",
                                   "--draft", str(root / "xt"), "--no-focus"])
        check("derive --xtb is gone: argparse refuses the argument",
              code == 2 and not (root / "xt").exists(),
              f"{code} {(out + err)!r}")

        code, doc, err = run_json([*argv, "derive", "diol", "--crest", "ancopt",
                                "--method", "gfn2", "--draft", str(root / "j1"),
                                "--no-focus"])
        draft = doc["draft"] if doc else {}
        check("--json reports the CREST program and `crest job.toml` command",
              code == 0 and draft.get("program") == "crest"
              and draft.get("command") == ["crest", "job.toml"],
              f"{code} {doc} {err}")

        check("--json's draft holds exactly the directory, program, command, "
              "hold, check and focus_queued keys",
              code == 0 and set(draft) == {"directory", "program", "command", "hold",
                                           "check", "focus_queued"},
              f"{code} {sorted(draft)} {err}")

        code, doc, err = run_json([*argv, "ls"])
        by_label = {j["label"]: j for j in doc["jobs"]} if doc else {}
        check("ls lists the derived CREST job with its program and not-run status",
              code == 0 and by_label.get("x1", {}).get("program") == "crest"
              and by_label.get("x1", {}).get("status") == "not run",
              f"{code} {doc} {err}")

        check("ls sees the ORCA-level job and not its template as a job",
              code == 0 and by_label.get("o1", {}).get("program") == "crest"
              and not any(label.startswith("o1/") for label in by_label),
              f"{code} {doc} {err}")


def test_derive_crest_tautomerize_warns_on_a_charged_source():
    print("\nderive --crest tautomerize: a charged source gets the charge warning, a neutral one none")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "acetate.xyz").write_text(ACETATE_XYZ)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        # Acetate has 31 electrons, so the neutral source is a doublet.
        for name, charge, mult in (("anion", -1, 1), ("neutral", 0, 2)):
            run_chemchi([*argv, "new", str(root / "acetate.xyz"), "--charge", str(charge),
                         "--mult", str(mult), "--draft", str(root / name), "--no-focus"])

        def derive(name):
            target = root / f"{name}_taut"
            code, out, err = run_chemchi([
                *argv, "derive", name, "--crest", "tautomerize", "--method", "gfn2",
                "--draft", str(target), "--no-focus"])
            code_json, doc, err_json = run_json([
                *argv, "derive", name, "--crest", "tautomerize", "--method", "gfn2",
                "--draft", str(root / f"{name}_taut_json"), "--no-focus"])
            codes = [f["code"] for f in ((doc or {}).get("draft", {}).get("check", {})
                                         .get("warnings", []))]
            return code, out + err, code_json, codes, err_json

        code, text, code_json, codes, err_json = derive("anion")
        check("a source at charge -1 prints the warning and its JSON check holds the code",
              code == 0 and code_json == 0 and "warning: tautomerize at charge -1" in text
              and "crest_charged_tautomerize" in codes,
              f"{code} {text!r} {code_json} {codes} {err_json!r}")
        code, text, code_json, codes, err_json = derive("neutral")
        check("a neutral source prints no such warning and its JSON check lacks the code",
              code == 0 and code_json == 0 and "tautomerize at charge" not in text
              and "crest_charged_tautomerize" not in codes,
              f"{code} {text!r} {code_json} {codes} {err_json!r}")


def test_derive_crest_dynamics_level_and_bounded_search():  # noqa: PLR0915
    print("\nderive --crest: --md-method writes a second level; --quick-mode reaches CREST")
    import shutil
    import tempfile
    import tomllib
    from pathlib import Path


    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "diol.xyz").write_text(DIOL_XYZ)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        fake = _fake_program(root / "crest_bin", "crest")
        run_chemchi([*argv, "new", str(root / "diol.xyz"), "--charge", "0", "--mult", "1",
                  "--draft", str(root / "diol"), "--no-focus"])

        def toml_of(path):
            file = Path(path) / "job.toml"
            return tomllib.loads(file.read_text()) if file.is_file() else {}

        for rt in ("imtd-gc", "nci-mtd", "entropy"):
            target = root / f"md_{rt}"
            code, out, err = run_chemchi([
                *argv, "derive", "diol", "--crest", rt, "--method", "gfn2",
                "--md-method", "gfnff", "--solvent", "water",
                "--draft", str(target), "--no-focus"])
            doc = toml_of(target)
            tables = doc.get("calculation", {}).get("level", [])
            check(f"{rt}: two levels, gfn2 then gfnff, with the same charge, uhf and solvent",
                  code == 0
                  and [table.get("method") for table in tables] == ["gfn2", "gfnff"]
                  and all(table.get("chrg") == 0 and table.get("uhf") == 0
                          and table.get("alpb") == "water" for table in tables)
                  and doc.get("dynamics", {}).get("active") == [2],
                  f"{code} {out!r} {err!r} {tables!r} {doc.get('dynamics')!r}")

        target = root / "md_hold"
        code, out, err = run_chemchi([
            *argv, "derive", "diol", "--crest", "imtd-gc", "--method", "gfn2",
            "--md-method", "gfnff", "--hold", "0:3", "--draft", str(target),
            "--no-focus"])
        check_code, check_out, check_err = run_chemchi([*argv, "check", "md_hold"])
        check("a two-level job with --hold checks clean: the constraints apply to both",
              code == 0 and check_code == 0 and "0 error(s)" in check_out,
              f"{code} {out!r} {err!r} / {check_code} {check_out!r} {check_err!r}")

        def run(name):
            return run_chemchi([*argv, "run", name, "--crest", str(fake), "--settle", "2",
                             "--no-focus"])

        seen = {}
        for mode in ("quick", "squick", "mquick"):
            target = root / f"q_{mode}"
            code, out, err = run_chemchi([
                *argv, "derive", "diol", "--crest", "imtd-gc", "--method", "gfn2",
                "--quick-mode", mode, "--draft", str(target), "--no-focus"])
            job_toml = target / "job.toml"
            text = job_toml.read_text() if job_toml.is_file() else ""
            (job_toml.write_text(text + "# FAKE_DONE\n") if job_toml.is_file() else None)
            code2, out2, err2 = run(f"q_{mode}")
            log = (target / "job.out").read_text() if (target / "job.out").is_file() else ""
            seen[mode] = (code, f"# chemchi crest flags: --{mode}" in text,
                          code2, f" $ crest job.toml --{mode}\n" in log, err2)
        check("--quick-mode records the flag in job.toml and run passes it to CREST",
              all(code == 0 and recorded and run_code == 0 and passed
                  for code, recorded, run_code, passed, _ in seen.values()),
              f"{seen}")

        target = root / "plain"
        run_chemchi([*argv, "derive", "diol", "--crest", "imtd-gc", "--method", "gfn2",
                  "--draft", str(target), "--no-focus"])
        text = (target / "job.toml").read_text()
        check("without --quick-mode there is no flags line",
              "# chemchi crest flags" not in text, f"{text!r}")
        (target / "job.toml").write_text(text + "# FAKE_DONE\n")
        code, out, err = run("plain")
        log = (target / "job.out").read_text()
        check("and the stand-in sees exactly job.toml",
              code == 0 and " $ crest job.toml\n" in log, f"{code} {out!r} {err!r} {log!r}")

        def hand_written(name, extra):
            directory = root / name
            shutil.copytree(target, directory)
            (directory / "job.out").unlink()
            toml = directory / "job.toml"
            toml.write_text("\n".join(line for line in toml.read_text().splitlines()
                                      if not line.startswith("# FAKE_DONE"))
                            + "\n# FAKE_DONE\n" + extra)
            return directory

        hand_written("hand", "# chemchi crest flags: --squick\n")
        code, out, err = run("hand")
        log = (root / "hand" / "job.out").read_text()
        check("a hand-written flags line reaches the stand-in too",
              code == 0 and " $ crest job.toml --squick\n" in log,
              f"{code} {out!r} {err!r} {log!r}")

        bad = {
            "two_lines": "# chemchi crest flags: --quick\n# chemchi crest flags: --squick\n",
            "no_token": "# chemchi crest flags:\n",
            "two_tokens": "# chemchi crest flags: --quick --mquick\n",
            "other_token": "# chemchi crest flags: --gfn2\n",
        }
        refused = []
        for name, extra in bad.items():
            hand_written(name, extra)
            check_code, check_out, check_err = run_chemchi([*argv, "check", name])
            run_code, run_out, run_err = run(name)
            ls_code, ls_doc, ls_err = run_json([*argv, "ls"])
            listed = next((j for j in (ls_doc or {}).get("jobs", [])
                           if j["label"] == name), None)
            refused.append((name, check_code, (name / "job.out").exists()
                            if isinstance(name, Path) else (root / name / "job.out").exists(),
                            run_code, run_err, listed))
        check("every malformed flags line is a check error, so run starts nothing",
              all(check_code != 0 and not ran and run_code != 0 and "error" in run_err
                  and listed is not None and listed.get("program") == "crest"
                  for _, check_code, ran, run_code, run_err, listed in refused),
              f"{refused}")

        code, doc, err = run_json([*argv, "show", "md_imtd-gc", "--json"])
        job = (doc or {}).get("job", {})
        check("show --json reads both levels' methods in order",
              code == 0 and "GFN2-xTB" in job.get("method", "")
              and job["method"].index("GFN2-xTB") < job["method"].index("GFN-FF")
              and job.get("run_types") == ["Conformers"],
              f"{code} {doc} {err}")

        refusals = [
            (["--crest", "imtd-gc", "--method", "gfn2", "--md-method", "gfn2"],
             "--md-method must differ from --method"),
            (["--crest", "dynamics", "--method", "gfnff", "--md-length", "1",
              "--md-method", "gfnff"], "--md-method sets the dynamics level"),
            (["--crest", "ancopt", "--method", "gfn2", "--md-method", "gfnff"],
             "--md-method works with --crest"),
            (["--crest", "imtd-gc", "--method", "orca", "--orca-cmd", str(fake),
              "--orca-input", "! x", "--md-method", "gfnff"],
             "--md-method takes a GFN dynamics level"),
            (["--crest", "ancopt", "--method", "gfn2", "--quick-mode", "quick"],
             "--quick-mode works with --crest imtd-gc"),
            (["--md-method", "gfnff"], "--md-method works with --crest"),
            (["--quick-mode", "quick"], "--quick-mode works with --crest"),
        ]
        messages = []
        for i, (flags, message) in enumerate(refusals):
            target = root / f"r{i}"
            code, out, err = run_chemchi([*argv, "derive", "diol", *flags,
                                       "--draft", str(target), "--no-focus"])
            messages.append((code, target.exists(), message in err, err.strip()))
        check("every refusal exits 2 naming its option and creates nothing",
              all(code == 2 and not exists and said
                  for code, exists, said, _ in messages),
              f"{messages}")

        # A multilayer source: CREST simulates every atom, so both levels take
        # the whole system's Charge_Total, not the `*` line's QM-region charge.
        for stem, total in (("ml_total", "  Charge_Total -2\n  Mult_Total 1\n"),
                            ("ml_untotalled", "")):
            (root / stem).mkdir()
            (root / stem / "job.inp").write_text(
                "! QM/XTB B97-3c Opt\n%qmmm\n  QMAtoms {0:2} end\n" + total
                + "end\n* xyzfile 0 1 start.xyz\n")
            (root / stem / "start.xyz").write_text(
                "7\nx\nO 0 0 0\nH 0.96 0 0\nH -0.24 0.93 0\nO 5 0 0\nH 5.96 0 0\n"
                "O 10 0 0\nH 10.96 0 0\n")
        code, out, err = run_chemchi([
            *argv, "derive", "ml_total", "--crest", "imtd-gc", "--method", "gfn2",
            "--md-method", "gfnff", "--hold", "0:2", "--draft", str(root / "ml_crest"),
            "--no-focus"])
        tables = toml_of(root / "ml_crest").get("calculation", {}).get("level", [])
        check("a multilayer source gives both levels the whole system's charge",
              code == 0 and [table.get("chrg") for table in tables] == [-2, -2]
              and [table.get("uhf") for table in tables] == [0, 0],
              f"{code} {out!r} {err!r} {tables!r}")
        code, out, err = run_chemchi([
            *argv, "derive", "ml_untotalled", "--crest", "imtd-gc", "--method", "gfn2",
            "--draft", str(root / "ml_crest2"), "--no-focus"])
        check("and one with no Charge_Total is refused, not given the QM region's charge",
              code == 2 and "--charge" in err and not (root / "ml_crest2").exists(),
              f"{code} {out!r} {err!r}")


def test_new_jobs_appear_within_two_ticks():  # noqa: PLR0915
    print("\nnew Jobs appear within two ticks without `r`")
    import asyncio
    import tempfile
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    async def drive(t):
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _settle(app, pilot)
            passes = _count_passes(app)

            async def ticks(count=2):
                for _ in range(count):
                    before = len(passes)
                    app.refresh_all()
                    check("a pass runs", await _until(
                        lambda: len(passes) > before, 8, pilot), "")

            nested = t.root / "added" / "nested"
            nested.mkdir(parents=True)
            (nested / "job.inp").write_text(_OPT_FREQ)
            await ticks()
            check("a Job directory two levels below an existing folder gets a row",
                  "added/nested" in [job.label for job in app.jobs]
                  and app.jobs_list.status_fact("added/nested") is not None,
                  f"{[job.label for job in app.jobs]} "
                  f"{app.jobs_list.status_fact('added/nested')}")

            (t.dirs["opt_done"] / "freq.inp").write_text("! B97-3c Freq\n* xyz 0 1\n*\n")
            await ticks()
            check("a new stem in an existing Job directory gets a row",
                  "opt_done/freq" in [job.label for job in app.jobs],
                  f"{[job.label for job in app.jobs]}")

    with _Tree() as t:
        asyncio.run(drive(t))

    saved_cache = os.environ.get("XDG_CACHE_HOME")
    saved_state = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        os.environ["XDG_CACHE_HOME"] = str(base / "cache")
        os.environ["XDG_STATE_HOME"] = str(base / "state")
        try:
            root = base / "empty"
            root.mkdir()

            async def drive_empty():
                app = MonitorApp(root, liveness="mtime", notify_mode="off")
                async with app.run_test(size=(180, 50)) as pilot:
                    check("the first listing lands and its scan lock is free", await _until(
                        lambda: app._listing is not None
                        and not app._scan_lock.locked(), 5, pilot), "")
                    check("the tree starts with no Job row",
                          app.jobs == [] and "new" not in [
                              job.label for job in app.jobs], f"{app.jobs}")
                    passes = _count_passes(app)
                    new = root / "new"
                    new.mkdir()
                    (new / "job.inp").write_text(_OPT_FREQ)
                    for _ in range(2):
                        before = len(passes)
                        app.refresh_all()
                        check("a pass runs", await _until(
                            lambda: len(passes) > before, 8, pilot), "")
                    check("a Job added to an empty tree gets a row within two ticks",
                          "new" in [job.label for job in app.jobs]
                          and app.jobs_list.status_fact("new") is not None,
                          f"{[job.label for job in app.jobs]} "
                          f"{app.jobs_list.status_fact('new')}")

            asyncio.run(drive_empty())
        finally:
            for key, value in (("XDG_CACHE_HOME", saved_cache),
                               ("XDG_STATE_HOME", saved_state)):
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def test_sites_ranks_benzyl_alcohols_candidates():
    print("\nsites: benzyl alcohol's benzylic H lead f(-), the O is a weak nucleophile")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root, binaries = base / "root", base / "bin"
        root.mkdir()
        code, out, err = new_smiles_job(root, "OCc1ccccc1", "benzyl")
        check("the SMILES job is written", code == 0, f"{code} {(out + err)!r}")
        # In this geometry's atom order (O0, C1, ring C2-C7, H8 on O, H9-H10
        # on the benzylic C, ring H11-H15): the two benzylic H tie on f(-) and
        # lead the O-H H, in the order the numbers break the tie.
        values = [[0.0, 0.0, 0.0] for _ in range(16)]
        values[0] = [0.0, 0.10, 0.05]
        values[8] = [0.0, 0.05, 0.025]
        values[9] = [0.0, 0.20, 0.10]
        values[10] = [0.0, 0.20, 0.10]
        with _fake_xtb_on_path(binaries, values):
            code, doc, err = run_json([*sites_cli(root), "sites", "benzyl"])
            check("exit 0, a document of the spec's keys, and bonds_from smiles",
                  code == 0 and doc is not None
                  and set(doc) == {"schema", "job", "point", "atom_count", "charge",
                                   "mult", "bonds_from", "fukui", "sites", "classes",
                                   "pairs", "flexibility", "warnings"}
                  and doc["bonds_from"] == "smiles" and doc["warnings"] == [],
                  f"{code} {doc} {err!r}")
            h_donors = [row for row in doc["sites"] if row["role"] == "H donor"]
            check("the benzylic H are ranks 1 and 2 by atom number at their tie, "
                  "then the O-H H is rank 3",
                  [(row["atom"], row["element"], row["rank"]) for row in h_donors]
                  == [(9, "H", 1), (10, "H", 2), (8, "H", 3)]
                  and abs(h_donors[0]["index"] - 0.20) < 1e-9
                  and abs(h_donors[2]["index"] - 0.05) < 1e-9,
                  f"{h_donors}")
            weak = [row for row in doc["sites"] if row["role"] == "weak nucleophile"]
            check("the neutral O is a weak nucleophile, rank 1 at its f(-) value",
                  [(row["atom"], row["element"], row["rank"]) for row in weak]
                  == [(0, "O", 1)]
                  and abs(weak[0]["index"] - 0.10) < 1e-9,
                  f"{weak}")
            strong = [row for row in doc["sites"] if row["role"] == "strong nucleophile"]
            check("no atom of benzyl alcohol is a strong nucleophile", strong == [],
                  f"{strong}")
            check("fukui is GFN2 and its f_minus is in atom order",
                  doc["fukui"]["method"] == "GFN2"
                  and len(doc["fukui"]["f_minus"]) == 16
                  and abs(doc["fukui"]["f_minus"][9] - 0.20) < 1e-9
                  and abs(doc["fukui"]["f_minus"][8] - 0.05) < 1e-9,
                  f"{doc['fukui']}")
            check("flexibility is the spec's 1 rotatable bond, no ring, not rigid",
                  doc["flexibility"] == {"rotatable_bonds": 1, "flexible_rings": [],
                                         "rigid": False},
                  f"{doc['flexibility']}")

            code, out, err = run_chemchi([*sites_cli(root), "sites", "benzyl"])
            lines = out.splitlines()
            h_lines = [line for line in lines if line.split()[:1] in (["9"], ["10"], ["8"])]
            check("the text puts the flexibility line first and prints the H donors "
                  "in rank order with f(-) and the rank",
                  code == 0 and lines[0].startswith("rigid: no")
                  and len(h_lines) == 3 and h_lines[0].split()[0] == "9"
                  and "#1" in h_lines[0] and "#2" in h_lines[1]
                  and "#3" in h_lines[2] and "f(-) 0.200" in h_lines[0],
                  f"{code} {lines} {err!r}")


def test_sites_finds_dmdo_cyclohexane_and_benzoquinone_sites():
    print("\nsites: dioxirane O are electrophiles; flexibility tells the rings apart")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root, binaries = base / "root", base / "bin"
        root.mkdir()
        code, out, err = new_smiles_job(root, "CC1(C)OO1", "dmdo")
        check("the DMDO job is written", code == 0, f"{code} {(out + err)!r}")
        # C0, C1(ring), C2, O3, O4, H5-H10: the two ring O's f(+) values.
        values = [[0.0, 0.0, 0.0] for _ in range(11)]
        values[3] = [0.15, 0.0, 0.0]
        values[4] = [0.31, 0.0, 0.0]
        with _fake_xtb_on_path(binaries, values):
            code, doc, err = run_json([*sites_cli(root), "sites", "dmdo"])
            electrophiles = [row for row in doc["sites"]
                             if row["role"] == "electrophile"]
            check("both ring O are electrophiles, ranked by the f(+) values set",
                  code == 0
                  and [(row["atom"], row["element"], row["rank"]) for row in electrophiles]
                  == [(4, "O", 1), (3, "O", 2)]
                  and abs(electrophiles[0]["index"] - 0.31) < 1e-9
                  and abs(electrophiles[1]["index"] - 0.15) < 1e-9,
                  f"{code} {electrophiles} {err!r}")
            check("DMDO is rigid", doc["flexibility"] == {"rotatable_bonds": 0,
                                                         "flexible_rings": [],
                                                         "rigid": True},
                  f"{doc['flexibility']}")

        code, out, err = new_smiles_job(root, "C1CCCCC1", "cyclohexane")
        with _fake_xtb_on_path(binaries):
            code2, doc, err2 = run_json([*sites_cli(root), "sites", "cyclohexane",
                                      "--no-fukui"])
            check("cyclohexane has 0 rotatable bonds, one 6-atom flexible ring, and is "
                  "not rigid",
                  code == 0 and code2 == 0
                  and doc["flexibility"] == {"rotatable_bonds": 0,
                                             "flexible_rings": [[0, 1, 2, 3, 4, 5]],
                                             "rigid": False},
                  f"{code} {code2} {doc['flexibility']} {err2!r}")

        code, out, err = new_smiles_job(root, "O=C1C=CC(=O)C=C1", "benzoquinone")
        with _fake_xtb_on_path(binaries):
            code2, doc, err2 = run_json([*sites_cli(root), "sites", "benzoquinone",
                                      "--no-fukui"])
            check("benzoquinone has no sp3 ring atom, so it is rigid",
                  code == 0 and code2 == 0
                  and doc["flexibility"] == {"rotatable_bonds": 0,
                                             "flexible_rings": [], "rigid": True},
                  f"{code} {code2} {doc['flexibility']} {err2!r}")


def test_sites_finds_the_aromatic_electrophile_in_any_electron_poor_ring():
    print("\nsites: an aromatic C bearing a leaving group is an electrophile in any "
          "electron-poor ring, five-membered ones included")
    import tempfile
    from pathlib import Path

    # (SMILES, the ring C bearing the leaving group if the ring is electron-poor).
    # NO2 or a pyridine-type ring N makes a ring electron-poor whatever its size;
    # a pyrrole-type N (N-H, or N bearing a substituent) donates and does not.
    cases = [
        ("Clc1ccc([N+](=O)[O-])s1", 1),   # 2-chloro-5-nitrothiophene
        ("Clc1nccs1", 1),                 # 2-chlorothiazole
        ("Clc1ccccn1", 1),                # 2-chloropyridine
        ("Clc1ccc([N+](=O)[O-])cc1", 1),  # 4-nitrochlorobenzene
        ("Clc1ccc[nH]1", None),           # 2-chloropyrrole
        ("Clc1cccn1C", None),             # 1-methyl-2-chloropyrrole
        ("Clc1ccccc1", None),             # chlorobenzene
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "root"
        root.mkdir()
        for n, (smiles, expected) in enumerate(cases):
            code, out, err = new_smiles_job(root, smiles, f"m{n}")
            code2, doc, err2 = run_json([*sites_cli(root), "sites", f"m{n}", "--no-fukui"])
            found = [row["atom"] for row in doc.get("sites", [])
                     if row["role"] == "electrophile"
                     and row["environment"] == "aromatic C bearing a leaving group"]
            check(f"{smiles}: the aromatic electrophile is "
                  f"{'atom %d' % expected if expected is not None else 'absent'}",
                  code == 0 and code2 == 0
                  and found == ([expected] if expected is not None else []),
                  f"{code} {code2} {found} {(err + err2)!r}")


def test_sites_gives_aromatic_heteroatoms_and_five_membered_rings_their_roles():
    print("\nsites: aromatic N, O and S have their lone-pair roles, an N-H on an "
          "aromatic N is acidic, and a five-membered ring can be activated")
    import tempfile
    from pathlib import Path

    # (SMILES, {atom: roles it must have}, {atom: roles it must not have}).
    # A pyridine-type N (two ring neighbours, no H) holds a lone pair; a
    # pyrrole-type N gives its lone pair to the ring, and so does a cationic one.
    cases = [
        ("c1ccncc1", {3: {"H acceptor", "strong nucleophile"}}, {}),
        ("[H]n1cccc1", {0: {"H donor"}}, {1: {"H acceptor", "strong nucleophile"}}),
        ("Cn1ccnc1", {4: {"H acceptor", "strong nucleophile"}}, {1: {"H acceptor", "strong nucleophile"}}),
        ("c1cc[nH+]cc1", {}, {3: {"H acceptor", "strong nucleophile"}}),
        ("o1cccc1", {0: {"H acceptor"}}, {}),
        ("s1cccc1", {0: {"H acceptor"}}, {}),
    ]
    activated = [
        ("COc1cccs1", [2, 3, 4, 5]),        # 2-methoxythiophene
        ("Nc1ccco1", [1, 2, 3, 4]),         # 2-aminofuran
        ("COc1ccccc1", [2, 3, 4, 5, 6, 7]),  # anisole, as before
        ("c1ccsc1", []),                    # thiophene: no activating group
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "root"
        root.mkdir()
        for n, (smiles, must, must_not) in enumerate(cases):
            code, out, err = new_smiles_job(root, smiles, f"h{n}")
            code2, doc, err2 = run_json([*sites_cli(root), "sites", f"h{n}", "--no-fukui"])
            rows = doc.get("sites", [])
            have = {atom: {row["role"] for row in rows if row["atom"] == atom}
                    for atom in {*must, *must_not}}
            check(f"{smiles}: the roles named are present and the excluded ones absent",
                  code == 0 and code2 == 0
                  and all(roles <= have[atom] for atom, roles in must.items())
                  and all(not (roles & have[atom]) for atom, roles in must_not.items()),
                  f"{code} {code2} {have} {(err + err2)!r}")
        pyridinium = run_json([*sites_cli(root), "sites", "h3", "--no-fukui"])[1]
        check("pyridinium's N-H hydrogen is an acidic H donor",
              any(row["role"] == "H donor" and row["environment"] == "acidic H on O, N or S"
                  for row in pyridinium.get("sites", [])), f"{pyridinium.get('sites')}")
        for n, (smiles, expected) in enumerate(activated):
            code, out, err = new_smiles_job(root, smiles, f"a{n}")
            code2, doc, err2 = run_json([*sites_cli(root), "sites", f"a{n}", "--no-fukui"])
            found = sorted(row["atom"] for row in doc.get("sites", [])
                           if row["environment"] == "activated aromatic C")
            check(f"{smiles}: the activated aromatic C are {expected}",
                  code == 0 and code2 == 0 and found == expected,
                  f"{code} {code2} {found} {(err + err2)!r}")


def test_sites_reads_bonds_from_the_geometry_without_a_smiles():
    print("\nsites: an xyz job has no new: smiles line, so its bonds are perceived")
    import tempfile
    from pathlib import Path

    from rdkit import Chem
    from rdkit.Chem import AllChem

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root, binaries = base / "root", base / "bin"
        root.mkdir()
        # The test's own benzyl alcohol: RDKit here, not the embedding helper.
        mol = Chem.AddHs(Chem.MolFromSmiles("OCc1ccccc1"))
        AllChem.EmbedMolecule(mol, randomSeed=7)
        conformer = mol.GetConformer()
        lines = [str(mol.GetNumAtoms()), "benzyl alcohol"]
        for atom in mol.GetAtoms():
            position = conformer.GetAtomPosition(atom.GetIdx())
            lines.append(f"{atom.GetSymbol()} {position.x!r} {position.y!r} "
                         f"{position.z!r}")
        (root / "benzyl.xyz").write_text("\n".join(lines) + "\n")
        code, out, err = run_chemchi([*sites_cli(root), "new", str(root / "benzyl.xyz"),
                                   "--charge", "0", "--mult", "1",
                                   "--draft", str(root / "from_file"), "--no-focus"])
        check("the FILE job is written", code == 0, f"{code} {(out + err)!r}")
        code, out, err = new_smiles_job(root, "OCc1ccccc1", "from_smiles")
        check("the SMILES job is written", code == 0, f"{code} {(out + err)!r}")
        with _fake_xtb_on_path(binaries):
            code, geometry, err = run_json([*sites_cli(root), "sites", "from_file",
                                         "--no-fukui"])
            code2, smiles, err2 = run_json([*sites_cli(root), "sites", "from_smiles",
                                         "--no-fukui"])
            pairs = lambda doc: sorted((row["atom"], row["role"])
                                       for row in doc["sites"])
            check("the FILE job's bonds come from the geometry and its (atom, role) "
                  "pairs are the SMILES job's",
                  code == 0 and code2 == 0
                  and geometry["bonds_from"] == "geometry"
                  and geometry["warnings"] == []
                  and pairs(geometry) == pairs(smiles),
                  f"{code} {code2} {geometry['bonds_from']} "
                  f"{geometry['warnings']} {pairs(geometry)} != {pairs(smiles)} "
                  f"{err!r} {err2!r}")


def test_sites_uses_the_smiles_or_falls_back_to_the_geometry():
    print("\nsites: the SMILES survives a derived job, and a disagreement falls back")
    import tempfile
    from pathlib import Path

    from chemchi.core.draft import xyz_text
    from chemchi.core.geometry import read_xyz

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root, binaries = base / "root", base / "bin"
        root.mkdir()
        with _fake_xtb_on_path(binaries):
            code, out, err = new_smiles_job(root, "OCc1ccccc1", "parent")
            code2, out2, err2 = run_chemchi([*sites_cli(root), "derive", "parent",
                                          "--draft", str(root / "derived"),
                                          "--no-focus"])
            atoms = read_xyz(root / "derived" / "job.xyz")
            (root / "derived" / "job.xyz").write_text(
                xyz_text([(element, x + 0.001, y + 0.001, z + 0.001)
                          for element, x, y, z in atoms], "derived"))
            code3, doc, err3 = run_json([*sites_cli(root), "sites", "derived",
                                      "--no-fukui"])
            check("a derived job with a slightly displaced geometry still reads the "
                  "SMILES from its Provenance line",
                  code == 0 and code2 == 0 and code3 == 0
                  and doc["bonds_from"] == "smiles" and doc["warnings"] == [],
                  f"{code} {code2} {code3} {doc} {err3!r}")

            code, out, err = new_smiles_job(root, "OCc1ccccc1", "permuted")
            lines = (root / "permuted" / "job.xyz").read_text().splitlines()
            head, body = lines[:2], lines[2:]
            body[0], body[1] = body[1], body[0]
            (root / "permuted" / "job.xyz").write_text("\n".join(head + body) + "\n")
            code2, doc, err2 = run_json([*sites_cli(root), "sites", "permuted",
                                      "--no-fukui"])
            check("a hand-permuted job's elements disagree with its SMILES, so the "
                  "bonds come from the geometry with a warning saying why",
                  code == 0 and code2 == 0 and doc["bonds_from"] == "geometry"
                  and any("elements in order" in warning
                          and "geometry" in warning
                          for warning in doc["warnings"]),
                  f"{code} {code2} {doc['bonds_from']} {doc['warnings']} {err2!r}")

            code, out, err = new_smiles_job(root, "OCc1ccccc1", "fewer")
            text = (root / "fewer" / "job.inp").read_text()
            (root / "fewer" / "job.inp").write_text(
                text.replace("smiles OCc1ccccc1 ", "smiles CO ", 1))
            code2, doc, err2 = run_json([*sites_cli(root), "sites", "fewer",
                                      "--no-fukui"])
            check("a SMILES naming fewer atoms than the geometry falls back with a "
                  "warning naming both counts",
                  code == 0 and code2 == 0 and doc["bonds_from"] == "geometry"
                  and any("6 atoms" in warning and "16" in warning
                          for warning in doc["warnings"]),
                  f"{code} {code2} {doc['bonds_from']} {doc['warnings']} {err2!r}")


def test_sites_marks_the_symmetry_class_charge_and_no_site():  # noqa: PLR0915
    print("\nsites: rows name their symmetry class and formal charge, a "
          "non-positive index is no site, and the provenance line is printed")
    import json
    import tempfile
    from pathlib import Path

    from chemchi.core.geometry import read_xyz

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root, binaries = base / "root", base / "bin"
        root.mkdir()
        # Dimethyl succinate is symmetric about its middle C-C: the two acyl
        # carbons (atoms 2 and 6 in the written atom order) are one class.
        failed = partner_drafts(root, [("A", "COC(=O)CCC(=O)OC"), ("B", "O")])
        check("the diester and water drafts are written", failed is None,
              f"{failed}")
        count = len(read_xyz(root / "partners" / "A" / "job.xyz"))
        values = [[0.0, 0.0, 0.0] for _ in range(count)]
        with _fake_xtb_on_path(binaries, values):
            code, doc, err = run_json([*sites_cli(root), "sites", "partners/A"])
        check("the document carries class on every row and classes beside the "
              "existing keys", code == 0 and doc is not None
              and set(doc) == {"schema", "job", "point", "atom_count", "charge",
                               "mult", "bonds_from", "fukui", "sites", "classes",
                               "pairs", "flexibility", "warnings"}
              and all("class" in row and "charge" in row for row in doc["sites"]),
              f"{code} {doc} {err!r}")
        if code != 0 or doc is None:
            return
        rows = {(row["atom"], row["role"]): row for row in doc["sites"]}
        acyl = rows[(2, "electrophile")]
        other_acyl = rows[(6, "electrophile")]
        acceptor = rows[(1, "H acceptor")]
        # The class is the orbit's smallest atom (atoms 2 and 6 here), and an
        # ether O in a different environment has its own class.
        check("the two equivalent acyl carbons share class 2 and the ether O "
              "has class 1", acyl["class"] == 2 and other_acyl["class"] == 2
              and acceptor["class"] == 1,
              f"{acyl['class']} {other_acyl['class']} {acceptor['class']}")
        # Every class maps to every atom a row carries it, ascending.
        listed = {}
        for row in doc["sites"]:
            listed.setdefault(str(row["class"]), set()).add(row["atom"])
        check("classes maps each class to its listed atoms, ascending",
              doc["classes"] == {name: sorted(atoms)
                                 for name, atoms in listed.items()},
              f"{doc['classes']} expected "
              f"{ {name: sorted(atoms) for name, atoms in listed.items()} }")

        # The enumeration writes the same class for a change naming either
        # equivalent acyl carbon.
        code2, out2, err2 = run_chemchi(
            ["--root", str(root), "--liveness", "mtime", "--no-cache",
             "propose", "partners/A", "partners/B", "--enumerate",
             "--out", str(root / "candidates.json")])
        path = root / "candidates.json"
        candidates = json.loads(path.read_text()) if path.is_file() else None
        named = {2: set(), 6: set()}
        for candidate in (candidates or {}).get("candidates", []):
            for change in candidate["changes"]:
                for atom, name in zip(change["atoms"], change["classes"]):
                    if atom[0] == "A" and atom[1] in named:
                        named[atom[1]].add(name)
        check("propose --enumerate's change naming either acyl carbon carries the "
              "same class sites prints",
              code2 == 0 and candidates is not None
              and named[2] == {acyl["class"]} and named[6] == {acyl["class"]},
              f"{code2} {named} {acyl['class']} {err2!r}")

        # The formal charge, in both JSON and text.
        code, out, err = new_smiles_job(root, "[O-]O", "hoo")
        code2, hoo, err2 = run_json([*sites_cli(root), "sites", "hoo", "--no-fukui"])
        code3, text, err3 = run_chemchi([*sites_cli(root), "sites", "hoo",
                                      "--no-fukui"])
        hoo_rows = {(row["atom"], row["role"]): row
                    for row in (hoo or {}).get("sites", [])}
        lines = text.splitlines()
        anion_line = next((line for line in lines
                           if len(line.split()) >= 2 and line.split()[:2] == ["0", "O"]),
                          "")
        neutral_line = next((line for line in lines
                             if len(line.split()) >= 2 and line.split()[:2] == ["1", "O"]),
                            "")
        check("the anion O reads charge -1 and its neutral neighbour charge 0 in "
              "JSON and text",
              code == 0 and code2 == 0 and code3 == 0
              and hoo_rows[(0, "strong nucleophile")]["charge"] == -1
              and hoo_rows[(1, "weak nucleophile")]["charge"] == 0
              and hoo_rows[(1, "electrophile")]["charge"] == 0
              and "charge -1" in anion_line and "charge 0" in neutral_line,
              f"{code} {code2} {code3} {hoo_rows} {anion_line!r} "
              f"{neutral_line!r} {(err + err2 + err3)!r}")

        # A non-positive index is no site: rank null, index kept, sorted last,
        # and the positive row keeps rank 1.
        code, out, err = new_smiles_job(root, "CC1(C)OO1", "dmdo")
        fukui = [[0.0, 0.0, 0.0] for _ in range(11)]
        fukui[3] = [-0.015, 0.0, 0.0]
        fukui[4] = [0.31, 0.0, 0.0]
        with _fake_xtb_on_path(binaries, fukui):
            code2, dmdo, err2 = run_json([*sites_cli(root), "sites", "dmdo"])
            code3, dmdo_text, err3 = run_chemchi([*sites_cli(root), "sites", "dmdo"])
        electrophiles = [row for row in (dmdo or {}).get("sites", [])
                         if row["role"] == "electrophile"]
        dmdo_lines = dmdo_text.splitlines()
        no_site_line = next((line for line in dmdo_lines
                             if len(line.split()) >= 2
                             and line.split()[:2] == ["3", "O"]), "")
        real_line = next((line for line in dmdo_lines
                          if len(line.split()) >= 2
                          and line.split()[:2] == ["4", "O"]), "")
        check("an index at or below zero reads no site with rank null, sorts "
              "last in its role and leaves rank 1 alone",
              code == 0 and code2 == 0 and code3 == 0
              and [(row["atom"], row["rank"]) for row in electrophiles]
              == [(4, 1), (3, None)]
              and abs(electrophiles[1]["index"] + 0.015) < 1e-9
              and "no site (f(+) -0.015)" in no_site_line
              and "f(+) 0.310" in real_line and "#1" in real_line,
              f"{code} {code2} {code3} {electrophiles} {no_site_line!r} "
              f"{real_line!r} {(err + err2 + err3)!r}")

        # The provenance line, all three forms.
        with _fake_xtb_on_path(binaries, values):
            code, computed, err = run_chemchi([*sites_cli(root), "sites",
                                            "partners/A"])
        code2, skipped, err2 = run_chemchi([*sites_cli(root), "sites", "partners/A",
                                         "--no-fukui"])
        geometry = root / "geom"
        geometry.mkdir()
        (geometry / "job.xyz").write_text(
            (root / "partners" / "A" / "job.xyz").read_text())
        (geometry / "job.inp").write_text(
            "# chemchi new: geom.xyz\n! XTB Opt\n* xyzfile 0 1 job.xyz\n")
        with _fake_xtb_on_path(binaries, values):
            code3, from_geometry, err3 = run_chemchi([*sites_cli(root), "sites",
                                                   "geom"])
        check("the provenance line names GFN2, gas phase, this geometry and the "
              "bond source; --no-fukui says not computed",
              code == 0 and code2 == 0 and code3 == 0
              and "fukui: GFN2 gas phase, this geometry · bonds: smiles" in computed
              and "fukui: not computed · bonds: smiles" in skipped
              and "fukui: GFN2 gas phase, this geometry · bonds: geometry"
              in from_geometry,
              f"{code} {code2} {code3} "
              f"{[line for line in computed.splitlines() if line.startswith('fukui')]} "
              f"{[line for line in skipped.splitlines() if line.startswith('fukui')]} "
              f"{[line for line in from_geometry.splitlines() if line.startswith('fukui')]} "
              f"{(err + err2 + err3)!r}")

        # One note line per shared class among the rows the text prints, the
        # class's name last among its atoms.
        order = ("strong nucleophile", "weak nucleophile", "electrophile",
                 "H donor", "H acceptor", "radical")
        printed = set()
        for role in order:
            group = [row for row in doc["sites"] if row["role"] == role]
            printed.update(row["atom"] for row in group[:5])
        shared = {}
        for row in doc["sites"]:
            if row["atom"] in printed:
                shared.setdefault(row["class"], set()).add(row["atom"])
        expected = [
            f"class {name}: "
            + ", ".join(str(atom) for atom in sorted(atoms, reverse=True))
            + " — one site; the indices differ only in this geometry; the pool "
              "decides reachability"
            for name, atoms in sorted(shared.items()) if len(atoms) > 1]
        with _fake_xtb_on_path(binaries, values):
            code, noted, err = run_chemchi([*sites_cli(root), "sites", "partners/A"])
        notes = [line for line in noted.splitlines() if line.startswith("class ")]
        check("the text prints one note line per class with more than one "
              "listed atom", code == 0 and notes == expected,
              f"{code} {notes} expected {expected} {err!r}")
        new_smiles_job(root, "C=O", "formaldehyde")
        code, plain, err = run_chemchi([*sites_cli(root), "sites", "formaldehyde",
                                     "--no-fukui"])
        check("no class note appears when no class repeats",
              code == 0 and not any(line.startswith("class ")
                                    for line in plain.splitlines()),
              f"{code} {plain!r} {err!r}")


def test_sites_skips_the_class_search_when_no_row_needs_it():
    print("\nsites: a large molecule with no candidate site does not pay for "
          "the symmetry-class search")
    import tempfile
    import time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root = base / "root"
        root.mkdir()
        # A 60-carbon alkane has no role, so `sites` prints no row and the
        # orbit search would label nothing. Its cost is the only observable;
        # a budget pins it as the suite's status and repaint budgets do, since
        # no shape assertion can see work that prints nothing.
        from rdkit import Chem
        from rdkit.Chem import AllChem

        mol = Chem.AddHs(Chem.MolFromSmiles("C" * 60))
        AllChem.EmbedMolecule(mol, randomSeed=7)
        conformer = mol.GetConformer()
        lines = [str(mol.GetNumAtoms()), "big alkane"]
        for atom in mol.GetAtoms():
            position = conformer.GetAtomPosition(atom.GetIdx())
            lines.append(f"{atom.GetSymbol()} {position.x!r} {position.y!r} "
                         f"{position.z!r}")
        (root / "big.xyz").write_text("\n".join(lines) + "\n")
        code, out, err = run_chemchi([*sites_cli(root), "new", str(root / "big.xyz"),
                                   "--charge", "0", "--mult", "1",
                                   "--draft", str(root / "big"), "--no-focus"])
        start = time.monotonic()
        code2, doc, err2 = run_json([*sites_cli(root), "sites", "big", "--no-fukui"])
        elapsed = time.monotonic() - start
        check("a 182-atom alkane's job is written and its sites arrive with no "
              "row and without the orbit search's cost",
              code == 0 and code2 == 0 and doc is not None
              and doc["atom_count"] == 182 and doc["sites"] == []
              and elapsed < 15.0,
              f"{code} {code2} {elapsed:.1f} s {doc and doc.get('sites')} "
              f"{(err + err2)!r}")


def test_sites_reads_a_smiles_through_a_crest_jobs_lineage():
    print("\nsites: a CREST job derived from a new --smiles draft reads its "
          "parent's SMILES, and says so when the parent is gone")
    import shutil
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "root"
        root.mkdir()
        code, out, err = new_smiles_job(root, "OCc1ccccc1", "ba")
        code2, out2, err2 = run_chemchi([*sites_cli(root), "derive", "ba",
                                      "--crest", "imtd-gc", "--method", "gfn2",
                                      "--draft", str(root / "ba-crest"), "--no-focus"])
        code3, doc, err3 = run_json([*sites_cli(root), "sites", "ba-crest", "--no-fukui"])
        check("a CREST job of a new --smiles draft reads its parent's SMILES",
              code == 0 and code2 == 0 and code3 == 0 and doc is not None
              and doc["bonds_from"] == "smiles" and doc["warnings"] == [],
              f"{code} {code2} {code3} {doc and doc.get('bonds_from')} "
              f"{doc and doc.get('warnings')} {(out + out2 + err3)[-200:]!r}")

        shutil.rmtree(root / "ba")
        code4, doc4, err4 = run_json([*sites_cli(root), "sites", "ba-crest", "--no-fukui"])
        check("with the parent gone the bonds come from the geometry, and a "
              "warning says why",
              code4 == 0 and doc4 is not None
              and doc4["bonds_from"] == "geometry"
              and any("ba" in warning and "geometry" in warning
                      for warning in doc4["warnings"]),
              f"{code4} {doc4 and doc4.get('bonds_from')} "
              f"{doc4 and doc4.get('warnings')} {err4[-200:]!r}")


def test_sites_follows_every_lineage_to_a_smiles_or_says_why_not():
    print("\nsites: a SMILES is found through an ORCA child of a CREST job and a "
          "--like draft; a broken lineage warns, matching the parent's label exactly")
    import shutil
    import tempfile
    from pathlib import Path

    def sites(root, label):
        code, doc, err = run_json([*sites_cli(root), "sites", label, "--no-fukui"])
        return (code, doc and doc.get("bonds_from"), doc and doc.get("warnings"),
                err[-200:])

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "root"
        root.mkdir()
        made = [new_smiles_job(root, "OCc1ccccc1", "ba"),
                new_smiles_job(root, "OCc1ccccc1", "tmpl", "--keywords", "! r2SCAN-3c Opt")]
        for args in (["derive", "ba", "--crest", "imtd-gc", "--method", "gfn2",
                      "--draft", str(root / "ba-crest"), "--no-focus"],
                     ["derive", "ba-crest", "--keywords", "r2SCAN-3c Opt",
                      "--draft", str(root / "ba-orca"), "--no-focus"],
                     ["derive", "ba", "--like", "tmpl",
                      "--draft", str(root / "ba-like"), "--no-focus"]):
            made.append(run_chemchi([*sites_cli(root), *args]))
        xyz = Path(tmp) / "plain.xyz"
        xyz.write_text((root / "ba" / "job.xyz").read_text())
        made.append(run_chemchi([*sites_cli(root), "new", str(xyz), "--charge", "0",
                              "--mult", "1", "--draft", str(root / "plain"), "--no-focus"]))
        made.append(run_chemchi([*sites_cli(root), "derive", "plain", "--keywords",
                              "r2SCAN-3c Opt", "--draft", str(root / "plain-orca"),
                              "--no-focus"]))
        check("the lineage is written", all(code == 0 for code, _, _ in made),
              f"{[(code, (out + err)[-120:]) for code, out, err in made if code]}")

        got = sites(root, "ba-orca")
        check("an ORCA job derived from a CREST child of a SMILES draft reads the SMILES",
              got[0] == 0 and got[1] == "smiles" and got[2] == [], f"{got}")
        got = sites(root, "ba-like")
        check("a --like draft of a SMILES draft reads the SMILES",
              got[0] == 0 and got[1] == "smiles" and got[2] == [], f"{got}")

        shutil.rmtree(root / "plain")
        got = sites(root, "plain-orca")
        check("a lineage that starts at new FILE needs no parent, so no warning when "
              "it is gone", got[0] == 0 and got[1] == "geometry" and got[2] == [], f"{got}")

        # `ba` gone while `ba-crest`, `ba-orca` and `ba-like` contain its label.
        shutil.rmtree(root / "ba")
        for label in ("ba-crest", "ba-orca", "ba-like"):
            got = sites(root, label)
            check(f"{label}: with ba gone the bonds come from the geometry, and a "
                  "warning names ba",
                  got[0] == 0 and got[1] == "geometry"
                  and any("ba" in warning and "geometry" in warning
                          for warning in got[2] or []), f"{got}")

BLACK_BOX_TESTS = [
    'test_show_and_ls_name_the_docked_guest_of_a_multi_guest_job',
    'test_derive_from_a_docker_result_without_a_final_charge_line',
    'test_derive_every_mode_carries_the_docker_complex_charge',
    'test_derive_from_a_docker_input_with_no_result_is_unchanged',
    'test_dock_without_the_topology_check',
    'test_dock_writes_an_xtb_job',
    'test_labelled_docking_argument_grammar',
    'test_dock_orca_docker_keeps_the_docker_job',
    'test_a_docking_killed_by_a_signal_names_the_build',
    'test_derive_writes_a_child_job',
    'test_derive_replaces_the_seed_in_place',
    'test_derive_reads_a_hessian_from_another_job',
    'test_derive_writes_an_irc_job',
    'test_check_flags_a_docker_input',
    'test_derive_writes_a_single_point',
    'test_derive_takes_a_crest_source',
    'test_derive_rewrites_qm_atoms',
    'test_derive_takes_the_input_of_a_like_job',
    'test_edit_replaces_the_seed_in_place',
    'test_check_and_connectivity_refuse_max_lines',
    'test_connectivity_names_bonds_made_and_broken',
    'test_select_builds_a_group_step_by_step',
    'test_bond_orders_reach_connectivity_and_select',
    'test_new_smiles_takes_charge_and_multiplicity_from_the_smiles',
    'test_new_smiles_refuses_what_it_cannot_state',
    'test_new_smiles_uses_a_disagreeing_mult_with_a_warning',
    'test_changes_matches_a_set_up_to_symmetry',
    'test_derive_refuses_a_bad_constraint',
    'test_derive_like_takes_the_unconstrained_input',
    'test_derive_push_interpolates_from_the_start',
    'test_derive_push_step_n_is_the_old_jump',
    'test_derive_push_holds_a_pair_outside_the_set',
    'test_derive_push_steps_the_aligned_stage',
    'test_derive_push_refuses_what_it_cannot_mean',
    'test_refresh_crest_archives_and_derives_again',
    'test_refreshed_search_docks_the_new_ensemble_not_the_archive',
    'test_a_docking_that_dies_after_the_settle_names_the_build',
    'test_a_dead_crest_does_not_blame_the_xtb_build',
    'test_poses_over_an_unfinished_docking',
    'test_added_jobs_keep_the_dockings_poses',
    'test_derive_writes_a_crest_job',
    'test_derive_crest_dynamics_level_and_bounded_search',
    'test_derive_crest_tautomerize_warns_on_a_charged_source',
    'test_sites_ranks_benzyl_alcohols_candidates',
    'test_sites_finds_dmdo_cyclohexane_and_benzoquinone_sites',
    'test_sites_finds_the_aromatic_electrophile_in_any_electron_poor_ring',
    'test_sites_gives_aromatic_heteroatoms_and_five_membered_rings_their_roles',
    'test_sites_reads_bonds_from_the_geometry_without_a_smiles',
    'test_sites_skips_the_class_search_when_no_row_needs_it',
    'test_sites_reads_a_smiles_through_a_crest_jobs_lineage',
    'test_sites_follows_every_lineage_to_a_smiles_or_says_why_not',
]

SLOW_TESTS = []

TESTS = [
    "test_a_docker_pool_reads_every_pose_by_energy",
    "test_show_and_ls_name_the_docked_guest_of_a_multi_guest_job",
    "test_derive_from_a_docker_result_without_a_final_charge_line",
    "test_derive_every_mode_carries_the_docker_complex_charge",
    "test_derive_from_a_docker_input_with_no_result_is_unchanged",
    "test_dock_writes_a_checked_docker_job",
    "test_dock_with_no_atoms_writes_no_bias",
    "test_dock_without_the_topology_check",
    "test_dock_refuses_a_bad_request",
    "test_dock_writes_an_xtb_job",
    "test_dock_orca_docker_keeps_the_docker_job",
    "test_an_unfinished_xtb_docking_holds_no_pose",
    "test_a_docking_killed_by_a_signal_names_the_build",
    "test_new_jobs_appear_within_two_ticks",
    "test_escape_removes_one_edit_and_says_what_remains",
    "test_edit_writes_a_checked_geometry",
    "test_edit_moves_a_group",
    "test_derive_writes_a_child_job",
    "test_derive_replaces_the_seed_in_place",
    "test_derive_reads_a_hessian_from_another_job",
    "test_derive_writes_an_irc_job",
    "test_check_flags_a_docker_input",
    "test_derive_writes_a_single_point",
    "test_derive_takes_a_crest_source",
    "test_derive_rewrites_qm_atoms",
    "test_derive_takes_the_input_of_a_like_job",
    "test_edit_replaces_the_seed_in_place",
    "test_check_and_connectivity_refuse_max_lines",
    "test_connectivity_names_bonds_made_and_broken",
    "test_select_builds_a_group_step_by_step",
    "test_bond_orders_reach_connectivity_and_select",
    "test_new_smiles_writes_a_checked_job",
    "test_new_smiles_takes_charge_and_multiplicity_from_the_smiles",
    "test_new_smiles_refuses_what_it_cannot_state",
    "test_new_smiles_uses_a_disagreeing_mult_with_a_warning",
    "test_new_smiles_refuses_or_warns_on_stereo",
    "test_new_smiles_keeps_the_smiles_atom_order",
    "test_changes_matches_a_set_up_to_symmetry",
    "test_changes_refuses_two_different_systems",
    "test_derive_refuses_a_bad_constraint",
    "test_derive_like_takes_the_unconstrained_input",
    "test_derive_push_interpolates_from_the_start",
    "test_derive_push_step_n_is_the_old_jump",
    "test_derive_push_holds_a_pair_outside_the_set",
    "test_derive_push_steps_the_aligned_stage",
    "test_derive_push_refuses_what_it_cannot_mean",
    "test_refresh_crest_archives_and_derives_again",
    "test_refreshed_search_docks_the_new_ensemble_not_the_archive",
    "test_a_real_dock_log_reads_as_finished",
    "test_a_fast_first_guest_leaves_the_others_docked",
    "test_a_docking_that_dies_after_the_settle_names_the_build",
    "test_a_one_molecule_conf_pool_rebuilds_for_a_new_molecule",
    "test_default_docks_at_most_ten_per_partner",
    "test_both_flexible_partners_dock",
    "test_labelled_docking_argument_grammar",
    "test_a_dead_crest_does_not_blame_the_xtb_build",
    "test_poses_over_an_unfinished_docking",
    "test_a_timeout_leaves_a_docking_it_did_not_start",
    "test_poses_over_a_running_docking",
    "test_added_jobs_keep_the_dockings_poses",
    "test_build_replaces_the_picked_atoms",
    "test_build_writes_a_checked_draft",
    "test_build_replaces_only_across_a_single_bond",
    "test_derive_writes_a_crest_job",
    "test_derive_crest_dynamics_level_and_bounded_search",
    "test_derive_crest_tautomerize_warns_on_a_charged_source",
    "test_sites_ranks_benzyl_alcohols_candidates",
    "test_sites_finds_dmdo_cyclohexane_and_benzoquinone_sites",
    "test_sites_finds_the_aromatic_electrophile_in_any_electron_poor_ring",
    "test_sites_gives_aromatic_heteroatoms_and_five_membered_rings_their_roles",
    "test_sites_reads_bonds_from_the_geometry_without_a_smiles",
    "test_sites_uses_the_smiles_or_falls_back_to_the_geometry",
    "test_sites_marks_the_symmetry_class_charge_and_no_site",
    "test_sites_skips_the_class_search_when_no_row_needs_it",
    "test_sites_reads_a_smiles_through_a_crest_jobs_lineage",
    "test_sites_follows_every_lineage_to_a_smiles_or_says_why_not",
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
