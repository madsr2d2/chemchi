"""
The contract orcamon's command-line tier holds.

    python tests/test_orcamon.py

`test_monitor.py` holds the parser to ORCA's output; this holds what orcamon
does with it: the dependency rule, job resolution, every command's output and
exit status, the report contract, the cache, notifications, graphics
selection, the scheduler probe, and the agent skill that ships with it.

Every case runs on a temporary tree of synthetic outputs, never on real jobs:
orcamon is a general tool, and a test that read someone's jobs would pass or
fail on whatever happened to be running.
"""
import os
import subprocess
import sys
import tempfile
import textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
# Test this checkout, not whichever one the editable install points at: a run
# from a git worktree must import the worktree's own `src`.
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))
# The TUI tests run headless. Inheriting a herdr pane would draw the
# molecule over the pane this runs in.
os.environ["HERDR_ENV"] = "0"

# The TUI publishes what it shows under $XDG_STATE_HOME/orcamon, and `view`
# and `focus` read it there: a run must never see -- or steer -- the
# person's own TUI.
_STATE_HOME = tempfile.TemporaryDirectory(prefix="orcamon_state_")
os.environ["XDG_STATE_HOME"] = _STATE_HOME.name

# The theme picker keeps its choice under $XDG_CONFIG_HOME/orcamon; a run must
# never read or write the person's own settings either.
_CONFIG_HOME = tempfile.TemporaryDirectory(prefix="orcamon_config_")
os.environ["XDG_CONFIG_HOME"] = _CONFIG_HOME.name

# The TUI writes its parse cache at unmount (UP6), so a run must not write
# into the person's own ~/.cache either.
_CACHE_HOME = tempfile.TemporaryDirectory(prefix="orcamon_cache_")
os.environ["XDG_CACHE_HOME"] = _CACHE_HOME.name

# The pixel pane asks the terminal on stderr for its cell size (TIOCGWINSZ).
# A run in a terminal must not: the frames the tests check would follow the
# person's font. A test that needs a cell size injects one on the pane.
try:
    from orcamon.tui import app as _tui_app
except ImportError:  # without the TUI's dependencies no pane is started
    pass
else:
    _tui_app.KittyGeometryImage.cell_pixels = staticmethod(lambda: None)

FAILURES = []


def check(label, ok, detail=""):
    # The detail is for reading a FAILURE; on a pass it would bury the list.
    print(f"  {'pass' if ok else 'FAIL'}  {label}" + (f": {detail}" if detail and not ok else ""))
    if not ok:
        FAILURES.append(label)


# The modules only the TUI and its pixel graphics may import. A core or CLI
# module importing any of them would make `pip install orcamon` on an
# agents-only server fail at the first command.
_FORBIDDEN = ("textual", "rich", "plotext", "textual_plotext", "matplotlib",
              "numpy", "PIL", "psutil", "rdkit")

_STDLIB_ONLY_PROBE = textwrap.dedent("""
    import importlib, io, sys, contextlib, pkgutil
    FORBIDDEN = %r

    class Refuse:
        def find_spec(self, name, path=None, target=None):
            if name.split(".")[0] in FORBIDDEN:
                raise ImportError(f"forbidden import: {name}")
            return None

    sys.meta_path.insert(0, Refuse())
    import orcamon.core, orcamon.cli

    def walk(package):
        # A command module is one module per command inside a package, so every
        # module of every package is imported, not only its subpackages' names.
        for info in pkgutil.iter_modules(package.__path__):
            module = importlib.import_module(f"{package.__name__}.{info.name}")
            if info.ispkg:
                walk(module)

    for pkg in (orcamon.core, orcamon.cli):
        walk(pkg)
    import orcamon.validate
    COMMANDS = %r
    for argv in COMMANDS:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = orcamon.cli.main(argv)
        print(argv[-2] if len(argv) > 1 else argv, "->", code)
    print("OK")
""")


def _stdlib_probe(commands):
    """Import every core and CLI module, and run `commands`, with the TUI's
    dependencies made unimportable. Returns (exit code, output)."""
    # The probe imports THIS checkout: without the path, a worktree's probe
    # would import whatever copy is installed and pass whatever the branch does.
    src = os.path.join(os.path.dirname(HERE), "src")
    path = os.pathsep.join(filter(None, [src, os.environ.get("PYTHONPATH")]))
    done = subprocess.run(
        [sys.executable, "-c", _STDLIB_ONLY_PROBE % (_FORBIDDEN, commands)],
        capture_output=True, text=True, cwd=HERE, env={**os.environ, "PYTHONPATH": path},
    )
    return done.returncode, done.stdout + done.stderr


# The jobs-list modules must stay free of the terminal and graphics libraries
# (#61): the list's state and its row layout are what makes the jobs-list
# refactor testable, and only the TUI's own drawing modules may reach for
# Textual or numpy. This probe pins that boundary the way `_STDLIB_ONLY_PROBE`
# pins the command tier's.
_JOBS_LIST_MODULES = ("orcamon.tui.jobslist", "orcamon.tui.jobtree")

_TERMINAL_FREE_PROBE = textwrap.dedent("""
    import importlib, sys
    FORBIDDEN = %r
    MODULES = %r
    refused = []

    class Refused(ImportError):
        pass

    class Refuse:
        def find_spec(self, name, path=None, target=None):
            if name.split(".")[0] in FORBIDDEN:
                # The chain of import statements that reached it, outermost
                # first: the frames that are a module's own, the ones between
                # being the import machinery's. It is recorded here, not where
                # the error surfaces, so the line names the statement to edit
                # even when a probed module reaches the library through
                # another module, and an import a module guards with
                # `except ImportError` is named as well.
                chain, frame = [], sys._getframe(1)
                while frame is not None:
                    module = frame.f_globals.get("__name__")
                    if (not frame.f_code.co_filename.startswith("<")
                            and module != "importlib"):
                        chain.append(f"{module} line {frame.f_lineno}")
                    frame = frame.f_back
                where = " > ".join(reversed(chain)) or "?"
                line = f"{where} -> forbidden import: {name}"
                if line not in refused:
                    refused.append(line)
                raise Refused(f"forbidden import: {name}")
            return None

    sys.meta_path.insert(0, Refuse())
    failed = []
    for module in MODULES:
        try:
            importlib.import_module(module)
        except Refused:
            pass
        except Exception as exc:
            failed.append(f"{module} -> {type(exc).__name__}: {exc}")
    if refused or failed:
        for line in refused + failed:
            print("IMPORT " + line)
        sys.exit(1)
    print("OK")
""")


def _terminal_free_probe(modules):
    """Import every module in `modules` with the TUI's dependencies made
    unimportable. Returns (exit code, output)."""
    # As in `_stdlib_probe`, the probe imports THIS checkout: without the path,
    # a worktree's probe would import whatever copy is installed.
    src = os.path.join(os.path.dirname(HERE), "src")
    path = os.pathsep.join(filter(None, [src, os.environ.get("PYTHONPATH")]))
    done = subprocess.run(
        [sys.executable, "-c", _TERMINAL_FREE_PROBE % (_FORBIDDEN, modules)],
        capture_output=True, text=True, cwd=HERE, env={**os.environ, "PYTHONPATH": path},
    )
    return done.returncode, done.stdout + done.stderr


# The edit session owns the geometry pane's edit rules and must stay free of
# the terminal and graphics libraries too (#75), the way the jobs-list modules
# do. A `import textual` or `import numpy` creeping into it would break that
# silently -- import purity is invisible in every pane the session drives -- so
# this probe pins the boundary mechanically.
_EDIT_SESSION_MODULES = ("orcamon.tui.editsession",)


def test_the_core_needs_only_the_standard_library():
    print("\nthe core and the CLI import only the standard library")
    code, output = _stdlib_probe([])
    check("every orcamon.core and orcamon.cli module imports with the TUI's "
          "dependencies refused", code == 0 and output.strip().endswith("OK"),
          output.strip().splitlines()[-1] if output.strip() else "")
    with _Tree() as t:
        root = ["--root", str(t.root), "--liveness", "process"]
        commands = [
            [*root, "ls"], [*root, "ls", "--json"],
            [*root, "show", "opt_done"], [*root, "show", "opt_done", "--json"],
            [*root, "wait", "opt_done", "--until", "done", "--timeout", "5"],
        ]
        code, output = _stdlib_probe(commands)
        ran = [line for line in output.splitlines() if "->" in line]
        check("and ls, show and wait run with them refused",
              code == 0 and output.strip().endswith("OK") and len(ran) == len(commands),
              output.strip()[-400:])


def test_the_jobs_list_modules_stay_terminal_free():
    print("\nthe jobs-list modules import without the terminal or graphics libraries")
    code, output = _terminal_free_probe(_JOBS_LIST_MODULES)
    lines = output.strip().splitlines()
    refused = [line for line in lines if line.startswith("IMPORT ")]
    check("every jobs-list module imports with the TUI's dependencies refused",
          code == 0 and output.strip().endswith("OK"),
          "; ".join(refused) or (lines[-1] if lines else ""))


def test_the_edit_session_stays_terminal_free():
    print("\nthe edit session imports without the terminal or graphics libraries")
    code, output = _terminal_free_probe(_EDIT_SESSION_MODULES)
    lines = output.strip().splitlines()
    refused = [line for line in lines if line.startswith("IMPORT ")]
    check("the edit session imports with the TUI's dependencies refused",
          code == 0 and output.strip().endswith("OK"),
          "; ".join(refused) or (lines[-1] if lines else ""))


# --- the synthetic tree ------------------------------------------------------
#
# One of each kind of job an agent asks about. Built fresh per run in a
# temporary directory; the state cache is pointed there too, so a run never
# reads or writes the user's own ~/.cache.

_CYCLE = "         *                GEOMETRY OPTIMIZATION CYCLE  {n:>2}            *"
_TABLE = """          Energy change      -0.0000038757            0.0000050000      {c}
          RMS gradient        {g:.10f}            0.0001000000      {c}
          MAX gradient        0.0025000000            0.0003000000      {c}
          RMS step            0.0020825435            0.0020000000      {c}
          MAX step            0.0192646101            0.0040000000      YES"""
_DONE = "                             ****ORCA TERMINATED NORMALLY****"
_CONVERGED = "                  ***        THE OPTIMIZATION HAS CONVERGED     ***"
_MAXITER_TEXT = ("       The optimization did not converge but reached the maximum \n"
                 "       number of optimization cycles.")


def _coords(x):
    return ("CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
            f"  O      {x:.6f}    0.000000    0.000000\n"
            f"  H      {x + 0.96:.6f}    0.000000    0.000000\n"
            f"  H      {x - 0.24:.6f}    0.930000    0.000000\n")


def _freqs(values):
    rows = "\n".join(f"   {i:>3}:   {f:>9.2f} cm**-1" + ("  ***imaginary mode***" if f < 0 else "")
                     for i, f in enumerate(values))
    return ("VIBRATIONAL FREQUENCIES\n-----------------------\n\n"
            "Scaling factor for frequencies =  1.000000000  (already applied!)\n\n"
            f"{rows}\n\n------------\n")


def _normal_modes(vectors):
    """A `NORMAL MODES` block: {mode index: its printed coordinate-major
    values}. ORCA prints six mode columns at a time and repeats every
    coordinate row under each block's own integer header line."""
    indices = sorted(vectors)
    n_coords = len(vectors[indices[0]])
    lines = ["NORMAL MODES", "------------", ""]
    for start in range(0, len(indices), 6):
        columns = indices[start:start + 6]
        lines.append("".join(f"{c:>11}" for c in columns))
        for row in range(n_coords):
            lines.append(f"{row:>7}" + "".join(f"{vectors[c][row]:12.6f}" for c in columns))
    return "\n".join(lines) + "\n\n"


def _opt(cycles, energies, coords_at=None, converged=True, hessian=None):
    out = ["Max. no of cycles        MaxIter  .... 3"]
    for n in range(1, cycles + 1):
        out.append(_CYCLE.format(n=n))
        if coords_at is None or n in coords_at:
            out.append(_coords(n / 10))
        out.append(f"FINAL SINGLE POINT ENERGY     {energies[n - 1]:.9f}")
        if hessian is not None:
            out.append(f"        Hessian has     {hessian} negative eigenvalue")
        last = n == cycles and converged
        out.append(_TABLE.format(g=1e-2 / n, c="YES" if last else "NO"))
    return "\n".join(out) + "\n"


def _scan(steps):
    """A finished one-parameter relaxed scan: (coordinate, energy) per step,
    two cycles each (coordinates printed on both)."""
    out = ["There is 1 parameter to be scanned.",
           f"There will be   {len(steps)} constrained geometry optimizations."]
    for k, (value, energy) in enumerate(steps, start=1):
        out += ["         *************************************************************",
                f"         *               RELAXED SURFACE SCAN STEP   {k}               *",
                f"         *                 Bond (0, 1)  :   {value:.8f}           *",
                "         *************************************************************"]
        for c in (1, 2):
            out += [_CYCLE.format(n=c), _coords(value), f"FINAL SINGLE POINT ENERGY     {energy + (2 - c) * 1e-3:.9f}"]
        out.append(_CONVERGED)
    return "\n".join(out) + "\n" + _DONE + "\n"


def _water_job(root, name="water"):
    """The water fixture: two cycles of one three-atom structure, the second
    shifted 0.1 A in x, so `--cycle 1` is a different geometry from the
    latest. Distance 0-1 is 0.960 A, angle 1-0-2 is 104.4702941 degrees."""
    d = root / name
    d.mkdir(parents=True)
    (d / "job.inp").write_text(_OPT_FREQ)
    (d / "job.out").write_text(_opt(2, [-80.00, -80.10]) + _CONVERGED + "\n" + _DONE + "\n")
    return d


def _select_jobs(root):
    """The `select` fixture: `sel`, the ten-atom cyclopropyl-methanethiol of
    `test_monitor.SELECT_ATOMS` with only an input, and `qm`, the same
    geometry whose input also names `QMAtoms {7:9}`. Nothing is ever written
    into either job directory."""
    from test_monitor import SELECT_ATOMS

    geometry = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in SELECT_ATOMS)
    sel = root / "sel"
    sel.mkdir(parents=True)
    (sel / "job.inp").write_text("! B97-3c\n* xyz 0 1\n" + geometry + "*\n")
    qm = root / "qm"
    qm.mkdir(parents=True)
    (qm / "job.inp").write_text(
        "! B97-3c\n%qmmm QMAtoms {7:9} end end\n* xyz 0 1\n" + geometry + "*\n")
    return sel, qm


_SP_INPUT = "! B97-3c\n* xyz 0 1\nO 0 0 0\n*\n"


def _barrier_jobs(root, ts=-76.10, rc=-76.12, pc=-76.09):
    """Write three finished single-point jobs with known final energies, for
    `barrier`: `sp_ts`, `sp_rc` and `sp_pc`."""
    for name, energy in (("sp_ts", ts), ("sp_rc", rc), ("sp_pc", pc)):
        d = root / name
        d.mkdir()
        (d / "job.inp").write_text(_SP_INPUT)
        (d / "job.out").write_text(
            f"FINAL SINGLE POINT ENERGY    {energy:.9f}\n" + _DONE + "\n")


def _thermo_block(temperature, zpe, enthalpy, entropy_term, free_energy):
    """One ORCA thermochemistry block, in the format a `Freq` job prints."""
    return (
        f" THERMOCHEMISTRY AT {temperature}K\n"
        " --------------------------\n"
        f" Temperature         ...   {temperature} K\n"
        f"Zero point energy                ...      {zpe:.8f} Eh      14.50 kcal/mol\n"
        f" Total Enthalpy                    ...    {enthalpy:.8f} Eh\n"
        f" Final entropy term                ...      {entropy_term:.8f} Eh     12.88 kcal/mol\n"
        f" Final Gibbs free energy         ...    {free_energy:.8f} Eh\n"
        f" G-E(el)                           ...      0.00000000 Eh\n"
    )


def _freq_job(root, name, energy, thermos, freqs=None):
    """A finished Freq job whose thermochemistry blocks are `thermos`, a list
    of `(temperature, zpe, enthalpy, T*S, G)` tuples, one per temperature, and
    whose frequency block is `freqs` (cm-1, negative for imaginary) when given."""
    d = root / name
    d.mkdir()
    (d / "job.inp").write_text("! B97-3c Opt Freq\n* xyz 0 1\nO 0 0 0\n*\n")
    out = f"FINAL SINGLE POINT ENERGY    {energy:.9f}\n"
    out += "".join(_thermo_block(*t) for t in thermos)
    if freqs:
        out += _freqs(list(freqs))
    (d / "job.out").write_text(out + _DONE + "\n")
    return d


_OPT_FREQ = "! B97-3c Opt Freq PAL4\n%maxcore 2000\n* xyz 0 1\nO 0 0 0\n*\n"
_OPTTS_FREQ = "! B97-3c OptTS Freq\n* xyzfile -1 2 start.xyz\n"
_SCAN_INPUT = "! B97-3c Opt\n%geom\n  Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\nend\n* xyz 0 1\n*\n"
_NUMFREQ_INPUT = "! B97-3c NumFreq\n* xyz 0 1\nO 0 0 0\n*\n"
_NUMFREQ_OUT = (
    "                           ORCA NUMERICAL FREQUENCIES\n"
    "Number of displacements        ... 5 - 0\n"
    "\t<< Calculating gradient on displaced geometry   3 (of 5) >>\n"
    "\t<< Calculating gradient on displaced geometry   1 (of 5) >>\n"
    "\t<< Calculating gradient on displaced geometry   2 (of 5) >>\n"
)
_ERROR_OUT = "\n".join([
    "some setup line",
    "     SCF ITERATIONS",
    "  line before the error 1",
    "  line before the error 2",
    "ORCA finished by error termination in SCF",
    "Calling Command: mpirun ...",
    "[file orca_tools/qcmsg.cpp, line 394]:",
]) + "\n"

# The fake ORCA: it renames itself `orca` (PR_SET_NAME = 15) so `/proc` and
# `driver_pids` see what the real driver looks like, starts one child the way
# ORCA starts its modules, and does what words in its input tell it to. No
# test may ever start the real ORCA, so this is the only thing that runs.
_FAKE_ORCA = '''#!/usr/bin/env python3
"""A stand-in for ORCA in orcamon's tests: it calls itself `orca`, starts one
child, and does what words in its input tell it to."""
import ctypes, os, signal, subprocess, sys, time
ctypes.CDLL(None).prctl(15, b"orca", 0, 0, 0)
text = open(sys.argv[1]).read()
print("fake ORCA running", sys.argv[1], flush=True)
print(f"ENV XTBEXE={os.environ.get('XTBEXE')}", flush=True)
# ORCA's own setup line when it set the variable, and xtb's own banner when
# the run calls xtb -- the two things `show` reads to say what a run did.
if os.environ.get("XTBEXE"):
    print("Environment variable XTBEXE for xtb has been set!", flush=True)
if "XTB" in text:
    print("   * xtb version 6.7.1 (fake)", flush=True)
    print("          program call               : otool_xtb job_XTB.xyz --grad", flush=True)
if "FAKE_DONE" in text:
    print("                             ****ORCA TERMINATED NORMALLY****", flush=True)
    sys.exit(0)
if "FAKE_FAIL" in text:
    print("ORCA finished by error termination in SCF", flush=True)
    sys.exit(1)
if "FAKE_STUBBORN" in text:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
subprocess.Popen(["sleep", "60"])
time.sleep(60)
'''


def _fake_orca(directory):
    """Write the fake above as `directory/orca` (mode 755) with the ten
    `orca_N` files `find_orca` wants beside it; returns the script's path."""
    from pathlib import Path

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    orca = directory / "orca"
    orca.write_text(_FAKE_ORCA)
    orca.chmod(0o755)
    for n in range(10):
        (directory / f"orca_{n}").write_text("")
    return orca


# The fake xtb and CREST, in the fake ORCA's pattern: each renames itself so
# `/proc/<pid>/comm` reads the program the way `program_pids` looks for it,
# answers `--version` the way `find_program` checks it, and otherwise prints
# the banner `_fake_program` substitutes before it starts one child and
# sleeps. No test may ever start the real xtb or CREST.
_FAKE_XTB = '''#!/usr/bin/env python3
"""A stand-in for xtb in orcamon's tests: it calls itself `xtb`, prints a
banner and its environment, and does what words in its arguments say."""
import ctypes, os, signal, subprocess, sys, time
ctypes.CDLL(None).prctl(15, b"xtb", 0, 0, 0)
if sys.argv[1:] == ["--version"]:
    print("   * xtb version 6.7.1 (fake)", flush=True)
    sys.exit(0)
print("""@@BANNER@@""", end="", flush=True)
print(f"          program call               : xtb {' '.join(sys.argv[1:])}", flush=True)
print(f"ENV OMP_NUM_THREADS={os.environ.get('OMP_NUM_THREADS')}", flush=True)
print(f"ENV OMP_STACKSIZE={os.environ.get('OMP_STACKSIZE')}", flush=True)
print(f"ENV XTBEXE={os.environ.get('XTBEXE')}", flush=True)
if "FAKE_FAIL" in sys.argv[1:]:
    print("abnormal termination of xtb", flush=True)
    sys.exit(1)
if "FAKE_STUBBORN" in sys.argv[1:]:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
subprocess.Popen(["sleep", "60"])
time.sleep(60)
'''

_FAKE_CREST = '''#!/usr/bin/env python3
"""A stand-in for CREST in orcamon's tests: it calls itself `crest`, prints a
banner and its environment, and does what words in its arguments say."""
import ctypes, os, signal, subprocess, sys, time
ctypes.CDLL(None).prctl(15, b"crest", 0, 0, 0)
if sys.argv[1:] == ["--version"]:
    print("       ║    Conformer-Rotamer Ensemble Sampling Tool    ║", flush=True)
    sys.exit(0)
print("""@@BANNER@@""", end="", flush=True)
print(" Command line input:", flush=True)
print(f" $ crest {' '.join(sys.argv[1:])}", flush=True)
print(f"ENV OMP_NUM_THREADS={os.environ.get('OMP_NUM_THREADS')}", flush=True)
print(f"ENV OMP_STACKSIZE={os.environ.get('OMP_STACKSIZE')}", flush=True)
print(f"ENV XTBEXE={os.environ.get('XTBEXE')}", flush=True)
for arg in sys.argv[1:]:
    if arg.endswith(".toml") and os.path.isfile(arg):
        text = open(arg).read()
        if "FAKE_DONE" in text:
            print(" CREST terminated normally.", flush=True)
            sys.exit(0)
        if "FAKE_QUIET" in text:
            sys.exit(0)
if "FAKE_FAIL" in sys.argv[1:]:
    print(" CREST terminated abnormally.", flush=True)
    sys.exit(1)
if "FAKE_STUBBORN" in sys.argv[1:]:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
subprocess.Popen(["sleep", "60"])
time.sleep(60)
'''


def _fake_program(directory, program):
    """Write `_FAKE_XTB` or `_FAKE_CREST` as `directory/<program>` (mode 755),
    with `test_monitor`'s own banner inside the script; returns its path."""
    from pathlib import Path
    from test_monitor import CREST_HEAD, XTB_BANNER

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    script = directory / program
    if program == "xtb":
        source, banner = _FAKE_XTB, XTB_BANNER
    else:
        # CREST's banner through its version line; the fake writes its own
        # `Command line input:` block after it.
        source = _FAKE_CREST
        banner = "".join(CREST_HEAD.splitlines(keepends=True)[:7])
    script.write_text(source.replace("@@BANNER@@", banner))
    script.chmod(0o755)
    return script


def _tree(base):
    """Write the synthetic tree under `base`; returns {name: directory}."""
    from test_monitor import SYNTHETIC_OUTPUT

    jobs = {
        "opt_done": (_OPT_FREQ, _opt(3, [-76.10, -76.20, -76.25]) + _CONVERGED + "\n"
                     + _freqs([0.0, 0.0, 1600.0, 3700.0, 3800.0]) + _DONE + "\n"),
        "opt_maxiter": (_OPT_FREQ, _opt(3, [-76.10, -76.15, -76.18], coords_at={1}, converged=False)
                        + _MAXITER_TEXT + "\n" + _DONE + "\n"),
        "ts/final": (_OPTTS_FREQ, _opt(2, [-80.00, -79.99], hessian=1) + _CONVERGED + "\n"
                     + _freqs([0.0, -512.3, 45.0, 120.5]) + _DONE + "\n"),
        "scan_done": (_SCAN_INPUT.replace("! B97-3c Opt", "! QM/XTB B97-3c Opt"), SYNTHETIC_OUTPUT),
        "scan_running": (_SCAN_INPUT, SYNTHETIC_OUTPUT.split("VIBRATIONAL FREQUENCIES")[0]),
        "scan_profile": (_SCAN_INPUT, _scan([(1.0, -100.000), (1.5, -99.990), (2.0, -99.995)])),
        "broken": (_OPT_FREQ, _ERROR_OUT),
        "not_yet": (_OPT_FREQ, None),
    }
    dirs = {}
    for name, (inp, out) in jobs.items():
        d = base / name
        d.mkdir(parents=True)
        (d / "job.inp").write_text(inp)
        if out is not None:
            (d / "job.out").write_text(out)
        dirs[name] = d
    spaced = base / "B97-3c_XTB " / "pair"
    spaced.mkdir(parents=True)
    (spaced / "opt.inp").write_text(_OPT_FREQ)
    (spaced / "opt.out").write_text(_opt(2, [-10.0, -10.5]) + _CONVERGED + "\n" + _DONE + "\n")
    (spaced / "freq.inp").write_text("! B97-3c Freq\n* xyz 0 1\n*\n")
    # ORCA's own generated inputs are not jobs.
    (dirs["opt_done"] / "job.scfgrad.inp").write_text("! engrad\n")
    (dirs["opt_done"] / "job_D00001.scfgrad.inp").write_text("! engrad\n")
    dirs["spaced"] = spaced
    return dirs


class _AliveProbe:
    """Test liveness: every directory in ALIVE has a running ORCA."""
    name = "test"
    ALIVE: set = set()

    def snapshot(self, job_dirs=None):
        from orcamon.core.liveness import Liveness
        import time as _time
        return {d.resolve(): Liveness(True, self.name, since=_time.time() - 60) for d in self.ALIVE}

    def default(self, job_dir):
        from orcamon.core.liveness import Liveness
        return Liveness(False, self.name)


def _orcamon(argv):
    """`orcamon ARGV` in-process: (exit code, stdout, stderr)."""
    import contextlib
    import io
    from orcamon import cli
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def _json(argv):
    import json
    code, out, err = _orcamon([*argv, "--json"])
    try:
        return code, json.loads(out), err
    except ValueError:
        return code, None, out + err


class _Tree:
    """The synthetic tree, the test liveness registered, the cache isolated."""

    def __enter__(self):
        import tempfile
        from pathlib import Path
        from orcamon.core import liveness
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self._env = {k: os.environ.get(k) for k in ("XDG_CACHE_HOME", "ORCAMON_ROOT", "COLUMNS")}
        os.environ["XDG_CACHE_HOME"] = str(base / "cache")
        os.environ.pop("ORCAMON_ROOT", None)
        os.environ["COLUMNS"] = "120"
        self.root = base / "tree"
        self.dirs = _tree(self.root)
        liveness.PROBES["test"] = _AliveProbe
        _AliveProbe.ALIVE = {self.dirs["scan_running"]}
        self.args = ["--root", str(self.root), "--liveness", "test"]
        return self

    def run(self, *argv):
        return _orcamon([*self.args, *argv])

    def json(self, *argv):
        return _json([*self.args, *argv])

    def __exit__(self, *exc):
        from orcamon.core import liveness
        liveness.PROBES.pop("test", None)
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()


def test_barrier_reports_the_electronic_barrier():
    print("\nbarrier prints the forward and reverse electronic barriers of three jobs")
    from orcamon.core.units import EH_TO_KJ_PER_MOL

    ts, rc, pc = -76.100, -76.120, -76.090
    with _Tree() as t:
        _barrier_jobs(t.root, ts=ts, rc=rc, pc=pc)
        forward = (ts - rc) * EH_TO_KJ_PER_MOL
        reverse = (ts - pc) * EH_TO_KJ_PER_MOL
        code, out, err = t.run("barrier", "sp_ts", "sp_rc", "sp_pc")
        check("it exits 0", code == 0, out + err)
        check("the text names the forward barrier and its value",
              "forward" in out and f"{forward:+.2f}" in out, out)
        check("the text names the reverse barrier and its value",
              "reverse" in out and f"{reverse:+.2f}" in out, out)

        code, doc, err = t.json("barrier", "sp_ts", "sp_rc", "sp_pc")
        check("the JSON carries both barriers",
              code == 0 and doc is not None
              and abs(doc["barrier"]["forward_kj_mol"] - forward) < 0.01
              and abs(doc["barrier"]["reverse_kj_mol"] - reverse) < 0.01,
              f"{code} {doc} {err}")
        check("the JSON names the three jobs and their energies",
              doc is not None
              and abs(doc["single_points"]["ts"]["energy_eh"] - ts) < 1e-9
              and abs(doc["single_points"]["rc"]["energy_eh"] - rc) < 1e-9
              and abs(doc["single_points"]["pc"]["energy_eh"] - pc) < 1e-9,
              f"{doc}")


def test_barrier_reports_the_free_energy_barrier():
    print("\nbarrier reports the free-energy barrier, its dH and T*dS")
    from orcamon.core.units import EH_TO_KJ_PER_MOL

    with _Tree() as t:
        _barrier_jobs(t.root, ts=-76.112, rc=-76.126, pc=-76.095)
        _freq_job(t.root, "f_ts", -76.100, [(298.15, 0.020, -76.080, 0.010, -76.090)],
                  freqs=[-500.0, 100.0, 200.0])
        _freq_job(t.root, "f_rc", -76.120, [(298.15, 0.020, -76.101, 0.008, -76.109)])
        _freq_job(t.root, "f_pc", -76.090, [(298.15, 0.020, -76.070, 0.010, -76.080)])
        args = ["barrier", "sp_ts", "sp_rc", "sp_pc",
                "--ts-freq", "f_ts", "--rc-freq", "f_rc", "--pc-freq", "f_pc"]
        code, out, err = t.run(*args)
        check("it exits 0", code == 0, out + err)
        check("the text names the free-energy barrier",
              "G(TS)-G(RC)" in out and "G(TS)-G(PC)" in out, out)
        check("the text names dH and T*dS separately",
              "H(TS)-H(RC)" in out and "T*dS" in out, out)
        check("the text gives the temperature and the standard state",
              "298.15" in out and "1 atm" in out, out)

        code, doc, err = t.json(*args)
        std = 7.93  # RT ln(RT/p) at 298.15 K: the known 1 atm -> 1 M term
        check("the JSON gives the composite forward and reverse free energy",
              code == 0 and doc is not None
              and abs(doc["barrier"]["forward_g_kj_mol"] - (0.013 * EH_TO_KJ_PER_MOL + std)) < 0.1
              and abs(doc["barrier"]["reverse_g_kj_mol"] - (-0.017 * EH_TO_KJ_PER_MOL + std)) < 0.1,
              f"{code} {doc} {err}")
        check("the standard-state term is named",
              doc is not None and abs(doc["barrier"]["standard_state_kj_mol"] - std) < 0.05,
              f"{doc}")
        check("dH and T*dS are the geometry tier's own differences",
              doc is not None
              and abs(doc["barrier"]["forward_h_kj_mol"] - 0.021 * EH_TO_KJ_PER_MOL) < 0.05
              and abs(doc["barrier"]["forward_t_s_kj_mol"] - 0.002 * EH_TO_KJ_PER_MOL) < 0.05
              and abs(doc["barrier"]["reverse_t_s_kj_mol"]) < 0.05,
              f"{doc}")
        check("the temperature is the jobs' own",
              doc is not None and doc["barrier"]["temperature_k"] == 298.15, f"{doc}")
        check("the geometry jobs' own thermochemistry is reported",
              doc is not None
              and abs(doc["geometry"]["ts"]["free_energy_eh"] - (-76.090)) < 1e-9
              and abs(doc["geometry"]["ts"]["enthalpy_eh"] - (-76.080)) < 1e-9
              and abs(doc["geometry"]["ts"]["entropy_term_eh"] - 0.010) < 1e-9
              and abs(doc["geometry"]["ts"]["zpe_eh"] - 0.020) < 1e-9,
              f"{doc}")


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


def test_barrier_reports_the_wigner_coefficient_and_rates():
    print("\nbarrier reports the Wigner coefficient and both TST rates")
    import math

    from orcamon.core.units import EH_TO_KJ_PER_MOL

    with _Tree() as t:
        _barrier_jobs(t.root, ts=-76.112, rc=-76.126, pc=-76.095)
        _freq_job(t.root, "f_ts", -76.100, [(298.15, 0.020, -76.080, 0.010, -76.090)],
                  freqs=[-500.0, 100.0, 200.0])
        _freq_job(t.root, "f_rc", -76.120, [(298.15, 0.020, -76.101, 0.008, -76.109)])
        _freq_job(t.root, "f_pc", -76.090, [(298.15, 0.020, -76.070, 0.010, -76.080)])
        args = ["barrier", "sp_ts", "sp_rc", "sp_pc",
                "--ts-freq", "f_ts", "--rc-freq", "f_rc", "--pc-freq", "f_pc"]
        code, out, err = t.run(*args)
        check("it exits 0", code == 0, out + err)
        check("the text names the Wigner coefficient",
              "Wigner" in out and "kappa" in out, out)

        code, doc, err = t.json(*args)
        # A 500 cm-1 imaginary mode at 298.15 K, by hand:
        # kappa = 1 + (1/24)(h c nu / k_B T)^2 = 1 + (1/24)(2.4128)^2 = 1.2426
        check("kappa matches the Wigner formula",
              code == 0 and doc is not None
              and abs(doc["barrier"]["wigner_kappa"] - 1.2426) < 0.001,
              f"{code} {doc} {err}")
        check("the TS imaginary frequency is named",
              doc is not None and doc["barrier"]["imaginary_frequency_cm1"] == -500.0,
              f"{doc}")
        # The Eyring rate from the displayed composite barrier, by hand:
        # dG_forward = 0.013 Eh + the ~7.9273 kJ/mol standard-state term;
        # k = (k_B T / h) exp(-dG/RT).
        kb, h, r = 1.380649e-23, 6.62607015e-34, 8.314462618
        dg_j = (0.013 * EH_TO_KJ_PER_MOL + 7.9273) * 1000.0
        k_uncorrected = kb * 298.15 / h * math.exp(-dg_j / (r * 298.15))
        check("the uncorrected rate is the Eyring rate",
              doc is not None
              and abs(doc["barrier"]["forward_rate_s"] - k_uncorrected) / k_uncorrected < 0.02,
              f"{doc and doc['barrier'].get('forward_rate_s')} vs {k_uncorrected}")
        check("the Wigner rate is kappa times the uncorrected one",
              doc is not None
              and abs(doc["barrier"]["forward_rate_wigner_s"]
                      / doc["barrier"]["forward_rate_s"]
                      - doc["barrier"]["wigner_kappa"]) < 1e-6,
              f"{doc}")
        check("both directions carry both rates",
              doc is not None and doc["barrier"]["reverse_rate_s"] > 0
              and doc["barrier"]["reverse_rate_wigner_s"] > 0, f"{doc}")


def test_barrier_refuses_a_ts_without_one_imaginary_frequency():
    print("\nbarrier refuses a transition state without exactly one imaginary mode")
    with _Tree() as t:
        _barrier_jobs(t.root)
        _freq_job(t.root, "f_rc", -76.120, [(298.15, 0.020, -76.101, 0.008, -76.109)])
        _freq_job(t.root, "f_pc", -76.090, [(298.15, 0.020, -76.070, 0.010, -76.080)])
        # A "TS" whose frequency block has no imaginary mode, and one with two.
        _freq_job(t.root, "f_ts_clean", -76.100, [(298.15, 0.020, -76.080, 0.010, -76.090)],
                  freqs=[100.0, 200.0, 300.0])
        _freq_job(t.root, "f_ts_two", -76.100, [(298.15, 0.020, -76.080, 0.010, -76.090)],
                  freqs=[-500.0, -100.0, 200.0])
        for name in ("f_ts_clean", "f_ts_two"):
            code, out, err = t.run("barrier", "sp_ts", "sp_rc", "sp_pc",
                                   "--ts-freq", name, "--rc-freq", "f_rc", "--pc-freq", "f_pc")
            check(f"{name} is refused, saying why",
                  code == 2 and "imaginary" in err, f"{code} {out} {err}")


def test_barrier_refuses_a_freq_job_without_thermochemistry():
    print("\nbarrier refuses a frequency job with no thermochemistry block")
    with _Tree() as t:
        _barrier_jobs(t.root)
        plain = t.root / "f_plain"
        plain.mkdir()
        (plain / "job.inp").write_text("! B97-3c Freq\n* xyz 0 1\nO 0 0 0\n*\n")
        (plain / "job.out").write_text(
            "FINAL SINGLE POINT ENERGY    -76.100000000\n" + _DONE + "\n")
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
        (no_energy / "job.out").write_text(_DONE + "\n")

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


def test_a_numerical_hessian_job_reports_progress():
    print("\nshow reports a numerical Hessian's displaced-gradient progress, then drops it at the result")
    with _Tree() as t:
        # Local to this test: `_tree`'s job count is pinned by
        # test_ls_lists_every_job_boundedly.
        d = t.root / "numfreq_running"
        d.mkdir()
        (d / "job.inp").write_text(_NUMFREQ_INPUT)
        (d / "job.out").write_text(_NUMFREQ_OUT)
        code, doc, err = _json(["--root", str(t.root), "--liveness", "mtime", "--no-cache",
                                "show", "numfreq_running", "--json"])
        check("the job's report carries the count, the total and report schema 6",
              code == 0 and doc.get("schema") == 1 and doc["job"]["schema"] == 6
              and doc["job"]["hessian_done"] == 3 and doc["job"]["hessian_total"] == 5,
              err or str(doc.get("job", {}).get("hessian_done")))
        code, out, err = _orcamon(["--root", str(t.root), "--liveness", "mtime", "--no-cache",
                                   "show", "numfreq_running"])
        check("show's text names the gradient count",
              code == 0 and "Hessian    3/5 gradients" in out, out + err)
        code, doc, err = _json(["--root", str(t.root), "--liveness", "mtime", "--no-cache",
                                "show", "opt_done", "--json"])
        check("a job whose Hessian printed its result carries no progress",
              code == 0 and doc["job"]["hessian_done"] is None
              and doc["job"]["hessian_total"] is None, err)


def test_only_orca_inputs_are_jobs():
    print("\nonly a .inp that reads as ORCA's is a job")
    import tempfile
    from pathlib import Path
    from orcamon.core.discovery import discover, stems_in

    # A `!`/`%`/`*` line is ORCA's; CREST and xtb use `$constrain ... $end`.
    inputs = {
        "orca/job.inp": "! B97-3c SP\n* xyz 0 1\nH 0 0 0\n*\n",
        "indented/job.inp": "   ! B97-3c SP\n",
        "blockonly/job.inp": "%pal nprocs 4 end\n",
        "commented/job.inp": "# a comment\n$metadyn\n  atoms: 1-3\n$end\n",
        "empty/job.inp": "",
        "crest/fixhost.inp": "$constrain\n  atoms: 1-130\n  force constant=0.05\n$end\n",
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel, text in inputs.items():
            path = root / rel
            path.parent.mkdir(parents=True)
            path.write_text(text)
        labels = [r.label for r in discover(root)]
        check("discover keeps only the three inputs that read as ORCA's",
              labels == ["blockonly", "indented", "orca"], f"{labels}")
        stems = stems_in(root / "crest")
        check("a CREST constraint file is not a stem", stems == [], f"{stems}")
        code, doc, err = _json(["--root", str(root), "--liveness", "mtime", "--no-cache", "ls"])
        listed = doc["jobs"] if doc else None
        check("ls lists exactly those three jobs",
              listed is not None and [j["label"] for j in listed] == ["blockonly", "indented", "orca"],
              f"{code} {listed if listed is not None else err}")


def test_ls_lists_every_job_boundedly():
    print("\nls: one line per job, bounded, with a JSON twin")
    with _Tree() as t:
        code, out, err = t.run("ls")
        lines = out.strip().split("\n")
        check("exit 1, because one listed job failed", code == 1, f"{code} {err}")
        check("a header and one line per job", len(lines) == 1 + 10, f"{len(lines)}\n{out}")
        check("the failed job carries its flag", any("broken" in ln and "! failed" in ln for ln in lines), out)
        check("the MaxIter job reads finished with its flag, not converged",
              any("opt_maxiter" in ln and ln.startswith("finished") and "opt_not_converged" in ln
                  for ln in lines), out)
        code, out, err = t.run("ls", "--max-lines", "4")
        lines = out.strip().split("\n")
        check("--max-lines holds, and the cut says so", len(lines) == 4 and "more lines" in lines[-1], out)
        code, doc, err = t.json("ls")
        check("--json parses and carries the schema", doc is not None and doc.get("schema") == 1, err)
        check("without crash lines or criteria per job",
              doc is not None and all("crash_lines" not in j and "criteria" not in j for j in doc["jobs"]))
        code, doc, err = t.json("ls", "--attention")
        check("--attention keeps only flagged jobs",
              doc is not None and doc["jobs"] and all(j["attention"] for j in doc["jobs"]))
        code, doc, err = t.json("ls", "--status", "running")
        check("--status filters", doc is not None and [j["label"] for j in doc["jobs"]] == ["scan_running"],
              f"{doc and [j['label'] for j in doc['jobs']]}")
        code, out, err = t.run("ls", "--status", "bogus")
        check("an unknown status is a usage error", code == 2, err)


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


def test_ls_prints_labels_an_agent_can_pass_back():
    print("\nls prints labels whole: the label is the handle the other commands take")
    import tempfile
    from pathlib import Path

    label = ("reaction_with_a_long_descriptive_name/geometry_b973c-xtb_with_implicit_solvent"
             "/ts/optts_freq_tight_attempt2")
    saved = os.environ.get("COLUMNS")
    try:
        os.environ["COLUMNS"] = "120"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job_dir = root / label
            job_dir.mkdir(parents=True)
            (job_dir / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\nH 0 0 0\n*\n")
            argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
            code, out, err = _orcamon([*argv, "ls"])
            check("the whole 107-character label is printed", label in out,
                  f"{code} {out[:300]} {err[:200]}")
            check("ls shortens nothing", "…" not in out, out[:300])
            code, out, err = _orcamon([*argv, "show", label])
            check("show takes the label ls printed", code == 0, f"{code} {out[:200]} {err[:200]}")
    finally:
        if saved is None:
            os.environ.pop("COLUMNS", None)
        else:
            os.environ["COLUMNS"] = saved


def test_ls_says_where_an_irc_is():
    print("\nls says where an IRC is and that a direction hit MaxIter")
    import tempfile
    from pathlib import Path
    # One IRC fixture, not two: the duplicate guard reads functions even when
    # they are private, and its rule is to import the other copy, not clone it.
    from test_monitor import _irc_tree

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _irc_tree(root / "irc")
        code, out, err = _orcamon(["--root", str(root), "--liveness", "mtime", "--no-cache", "ls"])
        row = next((line for line in out.split("\n") if "irc" in line), "")
        check("the IRC row carries its progress and its flag",
              "irc B2/F3" in row and "irc_not_converged" in row, f"{code} {out} {err}")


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
                                      + _DONE + "\n")
        code, out, err = t.run("geom", "solvated")
        lines = out.split("\n")
        check("a job that printed no coordinates gives the file it wrote, and names it",
              code == 0 and lines[0] == "2" and lines[1] == "solvated · job.solvator.xyz", out + err)
        code, doc, err = t.json("geom", "solvated")
        check("--json says where it came from", doc is not None and doc["point"]["source"] == "job.solvator.xyz"
              and doc["point"]["cycle"] == 0 and len(doc["atoms"]) == 2, f"{doc}")
        code, out, err = t.run("geom", "solvated", "--cycle", "1")
        check("but a cycle that was never printed is still refused", code == 2, out + err)


def _docker_job(root):
    """An ORCA-DOCKER job whose log prints no coordinates: the docked complex
    exists only in `job.docker.xyz`, the last file its saved-to lines name.
    Its optimized pose file `job.docker.struc1.all.optimized.xyz` holds three
    poses in energy order, numbered 2, 3 and 1 in their comments."""
    root.mkdir(parents=True)
    (root / "job.inp").write_text(
        "! XTB ALPB(water)\n%DOCKER\n  GUEST \"guest.xyz\"\n  FIXHOST TRUE\n"
        "  DOCKLEVEL COMPLETE\nEND\n* xyzfile 0 1 host.xyz\n")
    (root / "host.xyz").write_text("4\nhost\nC 0.0 0.0 0.0\nC 1.5 0.0 0.0\n"
                                   "C 3.0 0.0 0.0\nC 4.5 0.0 0.0\n")
    (root / "guest.xyz").write_text("2\nguest\nO 0.0 0.0 5.0\nO 0.0 0.0 6.4\n")
    (root / "job.docker.xyz").write_text(
        "6\n-10.0100000000\nC 0.0 0.0 0.0\nC 1.5 0.0 0.0\nC 3.0 0.0 0.0\nC 4.5 0.0 0.0\n"
        "O 0.0 0.0 5.0\nO 0.0 0.0 6.4\n")
    (root / "job.docker.struc1.all.optimized.xyz").write_text(
        "6\n2 Eopt=-10.0100000000 (Eh) Einter=-5.000000 (kcal/mol)\n"
        "C 0.0 0.0 0.0\nC 1.5 0.0 0.0\nC 3.0 0.0 0.0\nC 4.5 0.0 0.0\n"
        "O 0.0 0.0 5.0\nO 0.0 0.0 6.4\n"
        "6\n3 Eopt=-10.0050000000 (Eh) Einter=-3.000000 (kcal/mol)\n"
        "C 0.0 0.0 0.0\nC 1.5 0.0 0.0\nC 3.0 0.0 0.0\nC 4.5 0.0 0.0\n"
        "O 0.0 0.0 7.0\nO 0.0 0.0 8.4\n"
        "6\n1 Eopt=-10.0000000000 (Eh) Einter=-1.000000 (kcal/mol)\n"
        "C 0.0 0.0 0.0\nC 1.5 0.0 0.0\nC 3.0 0.0 0.0\nC 4.5 0.0 0.0\n"
        "O 0.0 0.0 9.0\nO 0.0 0.0 10.4\n")
    (root / "job.out").write_text(
        "All preoptimized structures saved to:      job.docker.struc1.all.preoptimized.xyz\n"
        "All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz\n"
        "LOWEST INTERACTION ENERGY: -5.000000 kcal/mol (structure 2)\n"
        "Docked structures saved to    job.docker.xyz\n"
        + _DONE + "\n")
    return root


def test_a_docker_job_shows_the_docked_complex():
    print("\nORCA-DOCKER: the docked pair the log wrote is drawn and counted, not the host alone")
    with _Tree() as t:
        _docker_job(t.root / "docker")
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
    print("\nORCA-DOCKER: the poses are a path, numbered as ORCA numbers them")
    with _Tree() as t:
        _docker_job(t.root / "docker")
        code, doc, err = t.json("energies", "docker")
        rows = doc["rows"] if doc else []
        check("energies --json lists the poses in file order by ORCA's numbers, dE from the lowest",
              code == 0 and doc is not None and doc["mode"] == "docker"
              and [r["point"] for r in rows] == [2, 3, 1]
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
                  "job.docker.xyz is structure 2"]
              and any("+13.13" in line and "-3.00" in line for line in lines),
              out + err)

        code, doc, err = t.json("geom", "docker", "--point", "3")
        point = doc["point"] if doc else {}
        code_text, out, err_text = t.run("geom", "docker", "--point", "3")
        text_lines = out.split("\n")
        check("geom --point 3 is ORCA's structure 3, not the third frame",
              code == 0 and doc is not None
              and point.get("source") == "job.docker.struc1.all.optimized.xyz"
              and point.get("energy_eh") == -10.005
              and doc["atoms"][4] == ["O", 0.0, 0.0, 7.0]
              and code_text == 0 and "structure 3" in text_lines[1],
              f"{code} {doc} {err} / {code_text} {out} {err_text}")

        code, out, err = t.run("show", "docker")
        check("show summarises the lowest interaction energy",
              code == 0
              and "DOCKER     lowest interaction energy -5.00 kcal/mol (structure 2)" in out,
              out + err)

        code, out, err = t.run("geom", "opt_done", "--point", "1")
        check("--point on a job with no path names the DOCKER pose set",
              code == 2 and "or an ORCA-DOCKER pose set" in err, out + err)


def test_a_multilayer_job_uses_the_whole_system():
    print("\na multilayer job whose log printed only a QM block is resolved whole by the CLI")
    import tempfile
    from pathlib import Path
    from test_monitor import _multilayer_job

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        _multilayer_job(root)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = _orcamon([*argv, "geom", "multi"])
        lines = out.split("\n")
        check("geom gives the whole system, named by its source",
              code == 0 and lines[0] == "8" and "input geometry, start.xyz" in lines[1],
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([*argv, "geom", "multi", "--region", "qm"])
        lines = out.split("\n")
        check("--region qm gives the QM subsystem of the whole system",
              code == 0 and lines[0] == "3", f"{code} {(out + err)!r}")

        code, out, err = _orcamon([*argv, "geom", "multi", "--cycle", "0"])
        lines = out.split("\n")
        check("an explicit cycle is the whole system too (D2)",
              code == 0 and lines[0] == "8", f"{code} {(out + err)!r}")

        code, out, err = _orcamon([*argv, "measure", "multi", "0", "7"])
        check("measure numbers atoms in the whole system, and names the geometry",
              code == 0 and "10.500 Å" in out and "input geometry, start.xyz" in out,
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([*argv, "connectivity", "multi"])
        check("connectivity compares the printed blocks (D9)",
              code == 0 and "no bond formed or broken" in out, f"{code} {(out + err)!r}")

        target = Path(tmp) / "x.png"
        code, out, err = _orcamon([*argv, "snapshot", "multi", "-o", str(target), "--size",
                                   "120x100"])
        check("snapshot draws the whole system too",
              code == 0 and "8 atoms, input geometry, start.xyz" in out,
              f"{code} {(out + err)!r}")


def test_the_pane_draws_a_multilayer_job_whole():
    print("\nthe TUI's geometry pane draws a partial multilayer job as the whole system")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path
    from test_monitor import _multilayer_job

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        _multilayer_job(root)

        async def drive():
            from orcamon.tui.app import MonitorApp
            app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
            async with app.run_test(size=(180, 50)) as pilot:
                deadline = _time.monotonic() + 5
                while not (app.jobs and all(j.parsed for j in app.jobs)) \
                        and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                await pilot.pause(0.2)
                title = app.query_one("#geometry").border_title
                check("the pane draws and names the whole system the log did not print",
                      title.endswith("input geometry, start.xyz"), f"{title!r}")

        asyncio.run(drive())


def test_the_pane_animates_a_multilayer_mode_whole():
    print("\nthe pane animates a mode that fits the whole system, not the QM block")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        # Mode 23 covers the input's 8 atoms while the log printed only the QM
        # block's 3; mode 14 covers 5, which no structure of the job holds.
        _multilayer_mode_job(root, "multi", n_freqs=24, n_atoms=8, moving=23)
        _multilayer_mode_job(root, "loose", n_freqs=15, n_atoms=5, moving=14)

        async def drive():
            from orcamon.tui.app import MonitorApp
            app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
            async with app.run_test(size=(180, 50)) as pilot:
                geometry = app.query_one("#geometry")
                table = app.query_one("#job_table")
                deadline = _time.monotonic() + 5
                while not (app.jobs and all(j.parsed for j in app.jobs)) \
                        and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                # The tree opens on the first job (loose); open multi's folded
                # branch and step onto its file row.
                table.focus()
                await pilot.press("down", "down", "l", "down")
                await pilot.pause(0.4)
                multi = app.selected_job()
                check("the pane shows the whole system the log did not print",
                      multi is not None and multi.label == "multi"
                      and len(geometry.session.atoms) == 8,
                      f"{multi and multi.label} {len(geometry.session.atoms)}")

                check("its Hessian's mode is the job's to animate",
                      geometry.show_mode(23) is True, f"{geometry.mode_index}")
                geometry._mode_s = 1.0
                drawn = geometry._apply_mode(geometry.session.atoms, multi)
                rounded = lambda a: (a[0], round(a[1], 4), round(a[2], 4), round(a[3], 4))
                check("the animation displaces the whole system, the environment included",
                      len(drawn) == 8 and rounded(drawn[0]) == ("C", 0.1155, 0.1155, 0.1155)
                      and rounded(drawn[4]) == ("C", 6.1155, 0.1155, 0.1155),
                      f"{drawn[:5]}")

                await pilot.press("up", "up")
                await pilot.pause(0.4)
                other = app.selected_job()
                check("another job's mode is still the job's to animate",
                      other is not None and other.label == "loose"
                      and geometry.show_mode(14) is True,
                      f"{other and other.label} {geometry.mode_index}")
                geometry._mode_s = 1.0
                shown = geometry.session.atoms
                check("a mode that fits no structure draws the shown atoms unchanged",
                      geometry._apply_mode(shown, other) is shown, f"{geometry.session.atoms}")

        asyncio.run(drive())


def test_the_pane_resolves_a_mode_once_per_geometry():
    print("\nthe mode animation asks the resolver once per shown geometry, not per frame")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import vibrations

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        _multilayer_mode_job(root, "multi", n_freqs=24, n_atoms=8, moving=23)

        calls = []

        async def drive():
            from orcamon.tui.app import MonitorApp
            app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
            async with app.run_test(size=(180, 50)) as pilot:
                geometry = app.query_one("#geometry")
                table = app.query_one("#job_table")
                deadline = _time.monotonic() + 5
                while not (app.jobs and all(j.parsed for j in app.jobs)) \
                        and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                table.focus()
                await pilot.press("down", "down", "l", "down")
                await pilot.pause(0.4)
                job = app.selected_job()
                before = len(calls)
                geometry.show_mode(23)
                geometry._mode_s = 1.0
                # Five frames of one mode on one geometry: a frame draws
                # through `render`, which applies the mode to the very same
                # atom list the pane shows. Only a count of resolver calls can
                # show that the file read behind one resolution happens once
                # -- how often the pane asks is in no output of the pane's.
                for _ in range(5):
                    geometry.render()
                    geometry._apply_mode(geometry.session.atoms, job)
                check("one resolution for one mode on one geometry, five frames on",
                      len(calls) - before == 1, f"{calls[before:]}")
                # A changed point hands the pane a new atom list, as
                # `geometry_shown` does, and must resolve against it again.
                geometry._apply_mode(list(geometry.session.atoms), job)
                check("a changed geometry resolves again",
                      len(calls) - before == 2, f"{calls[before:]}")

        real = vibrations.resolve_mode

        def counting(job, index, atoms=None):
            calls.append(index)
            return real(job, index, atoms)

        vibrations.resolve_mode = counting
        try:
            asyncio.run(drive())
        finally:
            vibrations.resolve_mode = real


def test_snapshot_writes_a_png():
    print("\nsnapshot: renders a job's geometry to a PNG, or exits 2 with no geometry")
    from PIL import Image

    with _Tree() as t:
        target = t.root.parent / "x.png"
        code, out, err = t.run("snapshot", "opt_done", "-o", str(target), "--size", "120x100")
        check("exit 0, and the file is a PNG at the size asked for",
              code == 0 and target.read_bytes()[:4] == b"\x89PNG"
              and Image.open(target).size == (120, 100), f"{code} {out} {err}")
        check("and the one line names the file, size, atom count and source",
              out.strip() == f"{target}: 120x100, 3 atoms, cycle 3", out)

        nothing = t.root / "nothing"
        nothing.mkdir()
        (nothing / "job.inp").write_text("! XTB SP\n* xyzfile 0 1 missing.xyz\n")
        empty = t.root.parent / "empty.png"
        code, out, err = t.run("snapshot", "nothing", "-o", str(empty))
        check("a job with no geometry anywhere exits 2 and says so",
              code == 2 and "no geometry to draw" in err and not empty.exists(), f"{code} {out} {err}")

        code, out, err = t.run("snapshot", "opt_done", "-o", str(target), "--size", "12")
        check("a bad --size is a usage error", code == 2 and "--size" in err, err)
        for too_big in ("100000x100000", "0x100"):
            code, out, err = t.run("snapshot", "opt_done", "-o", str(target), "--size", too_big)
            check(f"--size {too_big} is a usage error, not a MemoryError",
                  code == 2 and "--size" in err and "Traceback" not in err, err)

        space = t.root.parent / "space.png"
        code, out, err = t.run("snapshot", "opt_done", "-o", str(space), "--size", "120x100",
                               "--representation", "vdw")
        check("--representation vdw renders too",
              code == 0 and space.read_bytes()[:4] == b"\x89PNG", f"{code} {out} {err}")
        code, out, err = t.run("snapshot", "opt_done", "-o", str(space), "--size", "120x100",
                               "--representation", "licorice")
        check("--representation licorice is refused: the choices are cpk, vdw and wireframe",
              code == 2 and "invalid choice: 'licorice'" in err, f"{code} {out} {err}")

        see = t.root.parent / "see.png"
        code, out, err = t.run("snapshot", "opt_done", "-o", str(see), "--size", "120x100",
                               "--see-through")
        check("--see-through renders too", code == 0 and see.read_bytes()[:4] == b"\x89PNG",
              f"{code} {out} {err}")

        # A frequency job with one imaginary mode (ORCA mode 0) whose 9
        # printed values cover the three drawn atoms, so --mode can draw a
        # phase displaced along that mode's own pattern.
        modes_job = t.root / "mode_ts"
        modes_job.mkdir()
        (modes_job / "job.inp").write_text(_OPT_FREQ)
        vectors = {0: [0.1, 0.0, 0.0, 0.0, -0.2, 0.0, 0.0, 0.0, 0.3]}
        vectors.update({i: [0.0] * 9 for i in range(1, 9)})
        (modes_job / "job.out").write_text(
            _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
            + _freqs([-100.0, 10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0])
            + _normal_modes(vectors) + _DONE + "\n")
        mode_png = t.root.parent / "mode.png"
        code, out, err = t.run("snapshot", "mode_ts", "-o", str(mode_png),
                               "--mode", "0", "--size", "120x100")
        check("--mode renders a phase of the imaginary mode and says which",
              code == 0 and mode_png.read_bytes()[:4] == b"\x89PNG"
              and out.strip().endswith("3 atoms, cycle 2, mode 0 at 90 deg"), f"{code} {out} {err}")
        code, out, err = t.run("snapshot", "mode_ts", "-o", str(mode_png), "--mode", "999")
        check("a mode the job does not have exits 2 naming the ones it does",
              code == 2 and "available: [0]" in err, err)
        code, out, err = t.run("snapshot", "opt_done", "-o", str(mode_png), "--mode", "0")
        check("a job with a frequency block but no imaginary mode exits 2",
              code == 2 and "available: none" in err, err)
        code, out, err = t.run("snapshot", "opt_maxiter", "-o", str(mode_png), "--mode", "0")
        check("a job with no frequency block exits 2 naming the cause",
              code == 2 and "no frequency block" in err, err)


def test_a_path_is_listed_and_drawn():
    print("\nan IRC path is listed by energies and drawn by geom/snapshot --point")
    import tempfile
    from pathlib import Path
    # One IRC fixture, not two: the duplicate guard reads functions even when
    # they are private, and its rule is to import the other copy, not clone it.
    from test_monitor import _irc_tree

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _irc_tree(root / "irc")
        (root / "plain").mkdir()
        (root / "plain" / "job.inp").write_text(
            "! B97-3c SP\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, doc, err = _json([*argv, "energies", "irc"])
        rows = doc["rows"] if doc else []
        first = rows[0] if rows else {}
        check("energies --json lists the path's points with their dE and monitors",
              code == 0 and doc is not None and doc["mode"] == "irc" and len(rows) == 6
              and {**first, "dE_kj_mol": round(first.get("dE_kj_mol", 0.0), 3)} == {
                  "point": -2, "label": "IRC backward 1", "energy_eh": -100.00239,
                  "dE_kj_mol": -6.276,
                  "monitors": {"B(O 0,H 1)": 0.94, "B(O 0,H 2)": 0.98}},
              f"{code} {doc} {err}")

        code, out, err = _orcamon([*argv, "energies", "irc"])
        check("energies prints the path with ORCA's own dE, and says where dE is from",
              code == 0 and "IRC TS" in out and "dE from the TS" in out, out + err)

        code, out, err = _orcamon([*argv, "geom", "irc", "--point", "1"])
        lines = out.split("\n")
        check("geom --point gives that point's geometry",
              code == 0 and len(lines) > 2 and "IRC forward 0" in lines[1]
              and lines[2].split()[-1] == "3.00000000", f"{code} {out} {err}")

        code, out, err = _orcamon([*argv, "geom", "irc", "--point", "9"])
        check("a point off the path exits 2 with the range it does have",
              code == 2 and "not on the path (points -2 to 3)" in err, err)

        code, out, err = _orcamon([*argv, "geom", "irc", "--point", "0", "--cycle", "1"])
        check("--point refuses to be combined with a cycle or a step",
              code == 2, f"{code} {out} {err}")

        code, out, err = _orcamon([*argv, "geom", "plain", "--point", "0"])
        check("a job with no path refuses --point",
              code == 2 and "--point needs an IRC, an NEB or a finished CREST ensemble" in err, err)

        png = root / "p.png"
        code, out, err = _orcamon([*argv, "snapshot", "irc", "--point", "-2", "-o", str(png)])
        check("snapshot --point draws that point and names it",
              code == 0 and png.exists() and "IRC backward 1" in out, f"{code} {out} {err}")

        code, out, err = _orcamon([*argv, "snapshot", "irc", "--point", "0", "--mode", "6",
                                   "-o", str(root / "q.png")])
        check("snapshot --point refuses --mode", code == 2, f"{code} {out} {err}")


def test_an_neb_is_listed_and_drawn():
    print("\nan NEB path is listed by energies and drawn by geom, show and the TUI")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path
    # One NEB fixture, not two: the duplicate guard reads functions even when
    # they are private, and its rule is to import the other copy, not clone it.
    from test_monitor import _neb_tree

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _neb_tree(root / "neb")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, doc, err = _json([*argv, "energies", "neb"])
        rows = doc["rows"] if doc else []
        check("energies --json lists one row per image, in path order, "
              "dE from image 0 and CI on the latest row's image",
              doc is not None and doc["mode"] == "neb" and len(rows) == 4
              and [round(r["dE_kj_mol"], 4) for r in rows] == [0.0, 13.1275, 21.004, 5.251]
              and rows[2]["label"] == "NEB image 2 (CI)", f"{doc} {err}")

        code, out, err = _orcamon([*argv, "geom", "neb", "--point", "2"])
        lines = out.split("\n")
        check("geom --point gives the image's own geometry",
              code == 0 and len(lines) > 2 and lines[2].split()[-1] == "2.00000000",
              f"{code} {out} {err}")

        code, out, err = _orcamon([*argv, "show", "neb"])
        check("`show` prints where the NEB is and what barrier it has",
              "NEB        iteration 2 · climbing image 2 · E(CI)-E(0) +21.0 kJ/mol" in out,
              f"{code} {out} {err}")

        code, out, err = _orcamon([*argv, "ls"])
        row = next((line for line in out.split("\n") if "neb" in line), "")
        check("the ls row carries the NEB's progress", "neb 2 CI2" in row, f"{code} {out} {err}")

        async def drive():
            from orcamon.tui.app import MonitorApp
            app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
            async with app.run_test(size=(180, 50)) as pilot:
                chart = app.query_one("#chart")
                deadline = _time.monotonic() + 5
                while not (app.jobs and all(j.parsed for j in app.jobs)
                           and chart._points) and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                title = app.query_one("#geometry").border_title
                check("the chart is the NEB path and the pane follows the climbing image",
                      chart._mode == "neb" and title.endswith(
                          "· NEB image 2 (CI) · -99.992000 Eh · "
                          "+21.0 kJ/mol from image 0"),
                      f"{chart._mode} {title!r}")

        asyncio.run(drive())


def test_any_mode_is_drawn_and_described():
    print("\nsnapshot --mode draws any mode; freqs --mode names the atoms it moves")
    import tempfile
    from pathlib import Path
    from test_monitor import _MODE_FREQS, _MODE_VECTORS

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job_dir = root / "modes_all"
        job_dir.mkdir()
        (job_dir / "job.inp").write_text(_OPT_FREQ)
        (job_dir / "job.out").write_text(
            _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
            + _freqs(_MODE_FREQS) + _normal_modes(_MODE_VECTORS) + _DONE + "\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        png = root / "p.png"
        code, out, err = _orcamon([*argv, "snapshot", "modes_all", "--mode", "5",
                                   "-o", str(png), "--size", "120x100"])
        check("a real mode is drawn like an imaginary one, and named",
              code == 0 and png.read_bytes()[:4] == b"\x89PNG"
              and out.strip().endswith("3 atoms, cycle 2, mode 5 at 90 deg"),
              f"{code} {out} {err}")
        code, out, err = _orcamon([*argv, "snapshot", "modes_all", "--mode", "0",
                                   "-o", str(root / "q.png")])
        check("a zero-frequency mode is refused, with what the job does have",
              code == 2 and "available: [3] imaginary; real: 5 modes, 4-8" in err, err)

        code, out, err = _orcamon([*argv, "freqs", "modes_all", "--mode", "3"])
        lines = out.strip().split("\n")
        check("freqs --mode heads with the mode, then its atoms largest first",
              code == 0 and lines[0] == "mode 3  -150.00 cm-1 (imaginary), drawn on 3 atoms"
              and lines[1] == "  atom  el  relative"
              and lines[2:5] == ["     2  H       1.00", "     1  H       0.67", "     0  O       0.33"],
              f"{code} {out} {err}")
        code, doc, err = _json([*argv, "freqs", "modes_all", "--mode", "3"])
        check("--json gives the same ranking to four decimals",
              doc is not None and doc["mode"] == {
                  "index": 3, "cm1": -150.0,
                  "atoms": [{"atom": 2, "element": "H", "relative": 1.0},
                            {"atom": 1, "element": "H", "relative": 0.6667},
                            {"atom": 0, "element": "O", "relative": 0.3333}]},
              f"{code} {doc} {err}")
        code, out, err = _orcamon([*argv, "freqs", "modes_all", "--mode", "5", "--top", "1"])
        lines = out.strip().split("\n")
        check("--top bounds the ranking",
              code == 0 and lines[2] == "     0  O       1.00" and lines[3].startswith("relative:"),
              f"{code} {out} {err}")
        code, out, err = _orcamon([*argv, "freqs", "modes_all", "--mode", "0"])
        check("a mode the job does not have is refused naming the ones it does",
              code == 2 and "available: [3] imaginary" in err, err)
        code, out, err = _orcamon([*argv, "freqs", "modes_all", "--top", "3"])
        check("--top without --mode is a usage error", code == 2 and "--top needs --mode" in err, err)
        code, out, err = _orcamon([*argv, "freqs", "modes_all"])
        check("plain freqs is unchanged",
              code == 0 and "9 modes (3 zero, 1 imaginary)" in out and "lowest 5 real:" in out, out)


def _multilayer_mode_job(root, stem, n_freqs, n_atoms, moving):
    """A multilayer job whose log printed only its QM block (3 atoms of the
    8-atom input) and whose Hessian covers the whole model: `n_freqs` modes,
    the one at `moving` carrying a pattern for `n_atoms` atoms."""
    d = root / stem
    d.mkdir(parents=True)
    (d / "job.inp").write_text(
        "! QM/XTB r2SCAN-3c Opt Freq PAL8\n%maxcore 4000\n%qmmm\n"
        "  QMAtoms {5:7} end\n  Charge_Total 0\n  Mult_Total 1\nend\n"
        "* xyzfile 0 1 start.xyz\n")
    (d / "start.xyz").write_text(
        "8\nstart\n" + "".join(f"C {i * 1.5:.1f} 0.0 0.0\n" for i in range(8)))
    freqs = [float(i + 1) for i in range(n_freqs)]
    vectors = {i: [0.0] * (3 * n_atoms) for i in range(n_freqs)}
    vectors[moving] = [0.1] * (3 * n_atoms)
    (d / "job.out").write_text(
        "QM1 Subsystem                    ...  5 6 7\n"
        "CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
        "  O      0.000000    0.000000    0.000000\n"
        "  H      0.960000    0.000000    0.000000\n"
        "  H     -0.240000    0.930000    0.000000\n"
        "\n"
        + _freqs(freqs) + _normal_modes(vectors) + _DONE + "\n")
    return d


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
            _opt(2, [-76.10, -76.20], coords_at=set()) + _CONVERGED + "\n" + _DONE + "\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        code, out, err = _orcamon([*argv, "geom", "nocoords", "--cycle", "2"])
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
            code, out, err = _orcamon([*argv, "displace", "multi", "--mode", "99", *extra])
            check(f"displace --mode 99 {' '.join(extra)}: no such mode, with the modes the job has",
                  code == 2 and "no mode 99 in this job; available:" in err, f"{code} {out} {err}")


def test_a_multilayer_mode_is_resolved_whole_by_every_command():
    print("\na mode that fits the whole system is drawn and described whole by every command")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        # A Hessian whose mode 23 covers the input's 8 atoms, while the log
        # printed only the QM block's 3.
        _multilayer_mode_job(root, "multi", n_freqs=24, n_atoms=8, moving=23)
        # And one whose mode 14 covers 5 atoms: no structure of the job holds it.
        _multilayer_mode_job(root, "loose", n_freqs=15, n_atoms=5, moving=14)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = _orcamon([*argv, "freqs", "multi", "--mode", "23", "--top", "2"])
        check("freqs --mode ranks the whole system's atoms, not the QM block's",
              code == 0 and "drawn on 8 atoms" in out, f"{code} {out} {err}")

        png = Path(tmp) / "m.png"
        try:
            import PIL  # noqa: F401
            have_images = True
        except ImportError:
            have_images = False
        if have_images:
            code, out, err = _orcamon([*argv, "snapshot", "multi", "--mode", "23",
                                       "-o", str(png), "--size", "120x100"])
            check("snapshot --mode draws the same whole system, and names it",
                  code == 0 and ", 8 atoms, input geometry, start.xyz, " in out,
                  f"{code} {out} {err}")
        else:
            print("  skip  no images extra: snapshot --mode not rendered")

        code, doc, err = _json([*argv, "displace", "multi", "--mode", "23"])
        check("displace --mode moves that same whole system",
              code == 0 and doc is not None and len(doc["atoms"]) == 8,
              f"{code} {doc} {err}")

        for name, extra in (("freqs", []), ("snapshot", ["-o", str(png)]),
                            ("displace", [])):
            code, out, err = _orcamon([*argv, name, "loose", "--mode", "14", *extra])
            check(f"{name} refuses a mode no structure holds with the same message",
                  code == 2 and "no geometry in this job holds mode 14 (5 atoms)" in err
                  and out == "", f"{code} {out!r} {err!r}")


def _displace_job(root):
    """The `modes_all` fixture: three atoms, one imaginary and five real
    modes, from the shared `_MODE_FREQS` / `_MODE_VECTORS`. The latest (cycle
    2) geometry is O (0.2,0,0), H (1.16,0,0), H (-0.04,0.93,0)."""
    from test_monitor import _MODE_FREQS, _MODE_VECTORS

    job_dir = root / "modes_all"
    job_dir.mkdir()
    (job_dir / "job.inp").write_text(_OPT_FREQ)
    (job_dir / "job.out").write_text(
        _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
        + _freqs(_MODE_FREQS) + _normal_modes(_MODE_VECTORS) + _DONE + "\n")
    return job_dir


def test_displace_writes_a_displaced_geometry():
    print("\ndisplace writes the geometry moved along a normal mode to stdout")
    import tempfile
    from pathlib import Path
    from test_monitor import _MODE_FREQS, _MODE_VECTORS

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

        code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3"])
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

        code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3",
                                   "--direction", "-"])
        check("--direction - gives the opposite coordinates to +",
              code == 0 and close(read_moved(out), [
                  ("O", 0.1581657, 0.0, 0.0),
                  ("H", 1.16, 0.3333333, 0.0),
                  ("H", -0.04, 0.93, -0.5)]),
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3",
                                   "--amplitude", "1"])
        check("--amplitude scales the largest-moving atom's travel",
              code == 0 and close(read_moved(out), [
                  ("O", 0.2836686, 0.0, 0.0),
                  ("H", 1.16, -0.6666667, 0.0),
                  ("H", -0.04, 0.93, 1.0)]),
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3",
                                   "--cycle", "1"])
        check("--cycle displaces the geometry that cycle printed",
              code == 0 and close(read_moved(out), [
                  ("O", 0.1418343, 0.0, 0.0),
                  ("H", 1.06, -0.3333333, 0.0),
                  ("H", -0.14, 0.93, 0.5)]),
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "4"])
        check("a real mode is displaced by ORCA's own mode number, like an imaginary one",
              code == 0 and close(read_moved(out), [
                  ("O", 0.2, 0.0, 0.0),
                  ("H", 1.66, 0.0, 0.0),
                  ("H", -0.04, 0.93, 0.0)]),
              f"{code} {out!r} {err!r}")

        code, doc, err = _json([*argv, "displace", "modes_all", "--mode", "3"])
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
            + _freqs(_MODE_FREQS) + _normal_modes(_MODE_VECTORS)
            + "ORCA finished by error termination in SCF\n")
        code, out, err = _orcamon([*argv, "displace", "modes_failed", "--mode", "3"])
        check("a failed job's geometry is still written, and the exit code is 1",
              code == 1 and out.splitlines()[0] == "3", f"{code} {out!r} {err!r}")

        _water_job(root)
        code, out, err = _orcamon([*argv, "displace", "water", "--mode", "0"])
        check("a job with no frequency block is refused with the existing wording",
              code == 2 and "no frequency block (no Freq or NumFreq step)" in err, err)

        code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "0"])
        check("an unknown mode is refused with the modes the job does have",
              code == 2 and "no mode 0 in this job; available: [3] imaginary; "
                            "real: 5 modes, 4-8" in err, err)

        code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3",
                                   "--amplitude", "0"])
        check("a non-positive amplitude is a usage error",
              code == 2 and "--amplitude must be positive" in err, err)

        for bad in ("nan", "inf"):
            code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3",
                                       "--amplitude", bad])
            check(f"a non-finite amplitude ({bad}) is refused rather than writing bad coordinates",
                  code == 2 and "--amplitude must be positive" in err and out == "",
                  f"{code} {out!r} {err!r}")

        zero = dict(_MODE_VECTORS)
        zero[3] = [0.0] * 9
        no_motion = root / "modes_no_motion"
        no_motion.mkdir()
        (no_motion / "job.inp").write_text(_OPT_FREQ)
        (no_motion / "job.out").write_text(
            _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
            + _freqs(_MODE_FREQS) + _normal_modes(zero) + _DONE + "\n")
        code, out, err = _orcamon([*argv, "displace", "modes_no_motion", "--mode", "3"])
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
            + _freqs(_MODE_FREQS) + _normal_modes(_MODE_VECTORS) + _DONE + "\n")
        code, out, err = _orcamon([*argv, "displace", "modes_mismatch", "--mode", "3"])
        check("a mode no geometry holds is refused with the existing wording",
              code == 2 and "no geometry in this job holds mode 3 (3 atoms)" in err, err)

        code, out, err = _orcamon([*argv, "displace", "modes_all"])
        check("--mode is required", code == 2, f"{code} {err!r}")


def test_displace_writes_the_file_with_o():
    print("\ndisplace -o writes the geometry to a file, and refuses an existing one")
    import tempfile
    from pathlib import Path

    from orcamon.core.geometry import read_xyz

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _displace_job(root)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        target = root / "react.xyz"

        code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3",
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

        code, doc, err = _json([*argv, "displace", "modes_all", "--mode", "3",
                                "--direction", "-", "-o", str(root / "react2.xyz")])
        check("--json records the written file",
              code == 0 and doc is not None
              and doc.get("written") == str(root / "react2.xyz"),
              f"{code} {doc} {err}")

        before = target.read_text() if target.exists() else ""
        code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3",
                                   "-o", str(target)])
        after = target.read_text() if target.exists() else ""
        check("an existing file is refused, nothing is written, and stdout stays empty",
              code == 2 and "exists: orcamon displace never overwrites a file" in err
              and after == before and out == "",
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3"])
        check("with no output form the geometry still goes to stdout",
              code == 0 and out.splitlines()[0] == "3"
              and "direction + · amplitude 0.5 Å" in out,
              f"{code} {out!r} {err!r}")


def test_displace_drafts_a_checked_job():
    print("\ndisplace --draft: a new checked job from the displaced geometry, shown in the TUI")
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import steer
    from orcamon.core.geometry import read_xyz
    from test_monitor import _MODE_FREQS, _MODE_VECTORS

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _displace_job(root)
            argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

            product = root / "product"
            code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3",
                                       "--draft", str(product)])
            draft_input = ((product / "job.inp").read_text()
                           if (product / "job.inp").exists() else "")
            atoms = read_xyz(product / "job.xyz") if (product / "job.xyz").exists() else None
            atoms_ok = atoms is not None and len(atoms) == 3 and all(
                a[0] == e[0] and all(abs(x - y) < 1e-6 for x, y in zip(a[1:], e[1:]))
                for a, e in zip(atoms, [("O", 0.2418343, 0.0, 0.0),
                                        ("H", 1.16, -0.3333333, 0.0),
                                        ("H", -0.04, 0.93, 0.5)]))
            check("--draft writes job.inp and the displaced job.xyz and reports the check",
                  code == 0 and out.splitlines() == [
                      f"wrote draft {product}: job.inp, job.xyz (3 atoms)",
                      "0 error(s), 0 warning(s) · 3 atoms, 10 electrons, "
                      "charge 0, multiplicity 1"] and atoms_ok,
                  f"{code} {out!r} {err!r} {atoms!r}")

            lines = draft_input.splitlines()
            check("the draft keeps the source's ! line and names the displaced xyz",
                  lines[:1] == ["# orcamon draft: modes_all · cycle 2 · mode 3 "
                                "(-150.00 cm-1) · direction + · amplitude 0.5 Å"]
                  and any(line == "! B97-3c Opt Freq PAL4" for line in lines)
                  and any(line.startswith("* xyzfile 0 1 job.xyz") for line in lines),
                  repr(draft_input))

            kw = root / "product_kw"
            code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3",
                                       "--keywords", "! B97-3c TightOpt",
                                       "--draft", str(kw)])
            kw_lines = (kw / "job.inp").read_text().splitlines() if kw.exists() else []
            check("--keywords replaces the draft's ! line",
                  code == 0 and "! B97-3c TightOpt" in kw_lines
                  and not any(line.startswith("! B97-3c Opt Freq") for line in kw_lines),
                  f"{code} {out!r} {err!r} {kw_lines!r}")

            noopt = root / "product_noopt"
            code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3",
                                       "--keywords", "! B97-3c Freq",
                                       "--draft", str(noopt)])
            check("a keyword line with no optimizer is refused before writing",
                  code == 2 and "needs an optimization on the ! line" in err
                  and not noopt.exists(),
                  f"{code} {out!r} {err!r}")

            before = (product / "job.inp").read_text()
            code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3",
                                       "--draft", str(product)])
            check("an existing draft directory is refused and left untouched",
                  code == 2 and "a draft never goes into an existing directory" in err
                  and (product / "job.inp").read_text() == before,
                  f"{code} {out!r} {err!r}")

            code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3",
                                       "-o", str(root / "x.xyz"), "--draft", str(root / "y")])
            check("-o and --draft are a mutually exclusive pair",
                  code == 2 and not (root / "x.xyz").exists() and not (root / "y").exists(),
                  f"{code} {out!r} {err!r}")

            code, doc, err = _json([*argv, "displace", "modes_all", "--mode", "3",
                                    "--no-focus", "--draft", str(root / "product_json")])
            check("--json reports the mode, atoms and the draft block",
                  code == 0 and doc is not None and doc.get("schema") == 1
                  and doc.get("mode") == {"index": 3, "cm1": -150.0}
                  and doc.get("direction") == "+" and doc.get("amplitude") == 0.5
                  and len(doc.get("atoms", [])) == 3
                  and doc.get("written") == str(root / "product_json" / "job.xyz")
                  and doc.get("draft") == {
                      "directory": str(root / "product_json"),
                      "input": str(root / "product_json" / "job.inp"),
                      "warnings": [],
                      "inhess": None,
                      "check": {"errors": [], "warnings": []},
                      "focus_queued": False},
                  f"{code} {doc} {err}")

            bad = root / "modes_bad"
            bad.mkdir()
            (bad / "job.inp").write_text("! B97-3c Opt Freq\n* xyz 0 2\nO 0 0 0\n*\n")
            (bad / "job.out").write_text(
                _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
                + _freqs(_MODE_FREQS) + _normal_modes(_MODE_VECTORS) + _DONE + "\n")
            bad_product = root / "bad_product"
            code, out, err = _orcamon([*argv, "displace", "modes_bad", "--mode", "3",
                                       "--draft", str(bad_product)])
            check("a draft whose input fails the check is kept and exits 1",
                  code == 1 and (bad_product / "job.inp").is_file()
                  and (bad_product / "job.xyz").is_file()
                  and "error: 10 electrons cannot have multiplicity 2: "
                      "it needs an odd number" in out,
                  f"{code} {out!r} {err!r}")

            steer.write_json(steer.view_path(), {
                "schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                "root": str(root.resolve()), "updated_unix_s": _time.time(),
                "job": None, "geometry": None, "mode": None, "focus": None,
            })
            focus_path = steer.focus_path(os.getpid())
            focus_path.unlink(missing_ok=True)
            code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3",
                                       "--no-focus", "--draft", str(root / "product_nofocus")])
            check("--no-focus writes no focus request",
                  code == 0 and not focus_path.exists(),
                  f"{code} {out!r} {err!r}")

            code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3",
                                       "--draft", str(root / "product_focus")])
            focus = steer.read_json(focus_path)
            check("a live TUI whose root holds the draft is asked to show it",
                  code == 0
                  and out.splitlines()[-1] == f"queued for the TUI (pid {os.getpid()})"
                  and focus is not None
                  and focus["file"] == str((root / "product_focus" / "job.inp").resolve()),
                  f"{code} {out!r} {err!r} {focus}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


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
        code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3",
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

        code, doc, err = _json([*argv, "displace", "modes_all", "--mode", "3",
                                "--draft", str(root / "product_json"),
                                "--inhess", "seed", "--no-focus"])
        check("--json names the seed Hessian it used",
              code == 0 and doc is not None and doc["draft"]["inhess"] is not None
              and Path(doc["draft"]["inhess"]).resolve() == (hess_job / "job.hess").resolve(),
              f"{code} {doc} {err}")

        code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3",
                                   "--keywords", "! B97-3c Opt Freq TightOpt",
                                   "--draft", str(root / "kw"), "--inhess", "seed",
                                   "--no-focus"])
        kw_lines = ((root / "kw" / "job.inp").read_text().splitlines()
                    if (root / "kw" / "job.inp").exists() else [])
        check("--keywords sets the reoptimisation's ! line alongside the seed",
              code == 0 and "! B97-3c Opt Freq TightOpt" in kw_lines
              and any(line.strip() == "inhess Read" for line in kw_lines),
              f"{code} {out!r} {err!r} {kw_lines!r}")

        code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3",
                                   "--inhess", "seed"])
        check("--inhess without --draft is refused and writes nothing",
              code == 2 and "--inhess" in err and "--draft" in err, f"{code} {out!r} {err!r}")

        no_hess = root / "no_hess"
        code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3",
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

        code, out, err = _orcamon([*argv, "measure", "water", "0", "1"])
        check("a distance prints the atoms, their elements and the cycle",
              code == 0 and out == "distance 0-1: 0.960 Å (O-H) · water · cycle 2\n",
              f"{code} {(out + err)!r}")

        code, doc, err = _json([*argv, "measure", "water", "1", "0", "2"])
        check("--json gives the kind, the value to four decimals and the atoms",
              doc is not None and doc["kind"] == "angle" and doc["value"] == 104.4703
              and doc["unit"] == "degree"
              and doc["atoms"] == [{"atom": 1, "element": "H"}, {"atom": 0, "element": "O"},
                                   {"atom": 2, "element": "H"}]
              and doc["point"]["cycle"] == 2 and doc["job"] == "water",
              f"{code} {doc} {err}")

        code, out, err = _orcamon([*argv, "measure", "water", "0", "1", "--cycle", "1"])
        check("--cycle measures the geometry that cycle printed",
              code == 0 and out == "distance 0-1: 0.960 Å (O-H) · water · cycle 1\n",
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([*argv, "measure", "water", "0", "5"])
        check("an atom the geometry does not have is refused with its size",
              code == 2 and "atom 5 is out of range: the geometry has 3 atoms (0-2)" in err, err)

        code, out, err = _orcamon([*argv, "measure", "water", "0"])
        check("fewer than two atoms is a usage error",
              code == 2 and "measure takes 2 to 4 atoms, got 1" in err, err)

        code, out, err = _orcamon([*argv, "measure", "water", "0", "1", "--cycle", "9"])
        check("a cycle the kept history does not hold is refused",
              code == 2 and "cycle 9: not in the kept history" in err, err)

        code, out, err = _orcamon([*argv, "measure", "water", "--group", "0,1", "--group", "1,0,2"])
        check("several --group measurements print one line each",
              code == 0 and out == (
                  "distance 0-1: 0.960 Å (O-H) · water · cycle 2\n"
                  "angle 1-0-2: 104.5° (H-O-H) · water · cycle 2\n"),
              f"{code} {(out + err)!r}")

        code, doc, err = _json([*argv, "measure", "water", "--group", "0,1", "--group", "1,0,2"])
        check("--json puts several measurements in a measurements list",
              doc is not None and len(doc["measurements"]) == 2
              and doc["measurements"][0]["kind"] == "distance"
              and doc["measurements"][1]["value"] == 104.4703
              and "atoms" not in doc,
              f"{code} {doc} {err}")

        code, out, err = _orcamon([*argv, "measure", "water", "--atoms", "0,1",
                                   "--atoms", "1 0 2"])
        check("--atoms is --group under another name, comma- or space-separated",
              code == 0 and out == (
                  "distance 0-1: 0.960 Å (O-H) · water · cycle 2\n"
                  "angle 1-0-2: 104.5° (H-O-H) · water · cycle 2\n"),
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([*argv, "measure", "water", "0", "1", "--group", "1,0,2"])
        check("atoms as arguments and --group together are refused",
              code == 2 and "not both" in err, err)

        code, out, err = _orcamon([*argv, "measure", "water", "0", "1", "--atoms", "1,0,2"])
        check("atoms as arguments and --atoms together are refused too",
              code == 2 and "not both" in err, err)

        code, out, err = _orcamon([*argv, "measure", "water", "--group", "0,1,2,3,4"])
        check("a --group of more than four atoms is refused with its size",
              code == 2 and "measure takes 2 to 4 atoms, got 5" in err, err)

        code, out, err = _orcamon([*argv, "measure", "water", "--group", "0,1"])
        code_j, doc, err_j = _json([*argv, "measure", "water", "--group", "0 1"])
        check("one --group keeps the old text and JSON shape",
              code == 0 and out == "distance 0-1: 0.960 Å (O-H) · water · cycle 2\n"
              and code_j == 0 and doc is not None and doc["kind"] == "distance"
              and doc["value"] == 0.96 and "measurements" not in doc,
              f"{code}/{code_j} {(out + err)!r} {doc} {err_j}")


def test_compare_reports_the_rmsd_and_movers():
    print("\ncompare: the RMSD, the max displacement and the atoms that moved most")
    import tempfile
    from pathlib import Path

    def geo_job(root, name, atoms):
        d = root / name
        d.mkdir()
        (d / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\n"
                                   + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in atoms)
                                   + "*\n")
        (d / "job.out").write_text(
            "CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
            + "".join(f"  {el}  {x:.6f}  {y:.6f}  {z:.6f}\n" for el, x, y, z in atoms)
            + "FINAL SINGLE POINT ENERGY     -76.000000000000\n"
            + "                             ****ORCA TERMINATED NORMALLY****\n")
        return d

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        geo_job(root, "a", [("O", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0), ("H", 0.0, 1.0, 0.0)])
        geo_job(root, "b", [("O", 0.0, 0.0, 0.0), ("H", 1.0, 1.0, 0.0), ("H", 0.0, 1.0, 0.0)])
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = _orcamon([*argv, "compare", "a", "b"])
        check("compare prints the RMSD, the max displacement and the top movers",
              code == 0 and "RMSD 0.5774 Å" in out and "max 1.0000 Å at atom 1 H" in out
              and "1.0000" in out,
              f"{code} {out!r} {err!r}")

        code, doc, err = _json([*argv, "compare", "a", "b"])
        check("--json carries the RMSD, the max and the movers",
              code == 0 and doc is not None and abs(doc["rmsd"] - 0.5774) < 1e-4
              and doc["max"] == 1.0
              and doc["atoms"] == [{"atom": 1, "element": "H", "displacement": 1.0},
                                   {"atom": 0, "element": "O", "displacement": 0.0},
                                   {"atom": 2, "element": "H", "displacement": 0.0}]
              and doc["a"]["label"] == "a" and doc["b"]["label"] == "b",
              f"{code} {doc} {err}")

        code, out, err = _orcamon([*argv, "compare", "a", "b", "--top", "1"])
        check("--top bounds the movers",
              code == 0 and "atom 0" not in out and "atom 1" in out,
              f"{code} {out!r} {err!r}")

        geo_job(root, "c", [("O", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0)])
        code, out, err = _orcamon([*argv, "compare", "a", "c"])
        check("a mismatched atom count is refused, with both counts",
              code == 2 and "3 atoms" in err and "2 atoms" in err, f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([*argv, "compare", "a", "b", "--a-cycle", "9"])
        check("a side can name a geometry the job does not hold",
              code == 2 and "cycle 9" in err, f"{code} {out!r} {err!r}")


def test_geom_atoms_prints_a_subset():
    print("\ngeom --atoms prints only the atoms named, by ORCA's numbers")
    import tempfile
    from pathlib import Path
    from test_monitor import _multilayer_job

    with tempfile.TemporaryDirectory() as tmp:
        _water_job(Path(tmp))
        argv = ["--root", tmp, "--liveness", "mtime", "--no-cache"]
        _multilayer_job(Path(tmp) / "tree")
        margv = ["--root", str(Path(tmp) / "tree"), "--liveness", "mtime", "--no-cache"]

        code, out, err = _orcamon([*argv, "geom", "water", "--atoms", "0,2"])
        lines = out.strip().split("\n")
        check("--atoms keeps only the atoms named, still as XYZ",
              code == 0 and len(lines) == 4 and lines[0] == "2"
              and lines[1].endswith(" · atoms 0,2"),
              f"{code} {(out + err)!r}")

        check("the rows are the atoms selected, in geometry order",
              len(lines) > 3 and lines[2].startswith("O ") and lines[3].startswith("H "),
              f"{lines!r}")

        code, doc, err = _json([*argv, "geom", "water", "--atoms", "0:1"])
        check("--json adds their ORCA indices",
              doc is not None and doc["indices"] == [0, 1] and doc["region"] == "all"
              and len(doc["atoms"]) == 2,
              f"{code} {doc} {err}")

        code, doc, err = _json([*argv, "geom", "water", "--atoms", "5"])
        check("an atom outside the geometry is refused with its size",
              code == 2 and "atom 5 is out of range: the geometry has 3 atoms (0-2)" in err,
              f"{code} {doc} {err}")

        code, out, err = _orcamon([*argv, "geom", "water"])
        lines = out.strip().split("\n")
        code_j, doc, err_j = _json([*argv, "geom", "water"])
        check("without --atoms the whole geometry and no indices key",
              code == 0 and len(lines) == 5 and lines[0] == "3"
              and code_j == 0 and doc is not None and "indices" not in doc,
              f"{code}/{code_j} {len(lines)} {doc} {err} {err_j}")

        code, doc, err = _json([*margv, "geom", "multi", "--region", "qm", "--atoms", "0,6:7"])
        check("with --region qm, --atoms keeps those of them in the QM region",
              doc is not None and doc["indices"] == [6, 7] and doc["region"] == "qm"
              and len(doc["atoms"]) == 2,
              f"{code} {doc} {err}")

        code, out, err = _orcamon([*margv, "geom", "multi", "--region", "qm", "--atoms", "0"])
        check("--atoms that names no QM atom is refused",
              code == 2 and "none of the atoms 0 is in the QM region" in err,
              f"{code} {(out + err)!r}")


def test_the_bond_cache_holds_the_geometry_it_answers_for():
    print("\nthe geometry pane's bond cache is keyed by the atom list itself, not its id")
    from types import SimpleNamespace

    from orcamon.tui.app import RotatableGeometryImage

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


def test_wait_returns_when_the_job_is_done():
    print("\nwait: returns on the condition, times out with 4")
    import threading
    with _Tree() as t:
        out_file = t.dirs["scan_running"] / "job.out"

        def finish():
            import time as _time
            _time.sleep(1.0)
            with open(out_file, "a") as f:
                f.write(_DONE + "\n")
            _AliveProbe.ALIVE = set()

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

        _AliveProbe.ALIVE = {t.dirs["scan_running"]}
        code, out, err = t.run("wait", "scan_done", "scan_running", "--until", "done")
        check("with several jobs, any one done returns at once", code == 0 and "scan_done" in out, out + err)
        code, out, err = t.run("wait", "opt_done", "--until", "change", "--interval", "0.2", "--timeout", "1")
        check("nothing changing times out with 4", code == 4 and "timed out" in out, f"{code} {out}")
        check("and says nothing moved during the wait",
              "during the wait: no new cycle, step or Hessian gradient" in out, out)
        code, out, err = t.run("wait", "opt_done", "--until", "sometime")
        check("a bad condition is a usage error", code == 2, err)


def test_wait_says_what_moved():
    print("\nwait: a timeout says what moved during the wait")
    from dataclasses import replace

    from orcamon.cli.commands.wait import _wait_moved
    from orcamon.core.report import JobReport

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
    from test_monitor import CREST_DONE_LOG, CREST_RUNNING_LOG, WATER_XYZ

    # Iteration 2 with 3 MTDs completed: the count restarts each iteration,
    # so `mtd>=3` names the three done since that banner.
    running = CREST_RUNNING_LOG + "\n*MTD   3 completed successfully ...        1 min,  3.000 sec\n"

    with tempfile.TemporaryDirectory(prefix="orcamon_wait_crest_") as tmp:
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
            code, out, err = _orcamon([*argv, "wait", "search", "--until", cond, *fast])
            check(f"a running search meets --until {cond!r} on the first poll",
                  code == 0 and "search: met" in out, f"{code} {out!r} {err!r}")
        code, out, err = _orcamon([*argv, "wait", "search", "--until",
                                   "stage=mtd iteration 02", *fast])
        check("an iteration number is compared as a number: `02` is iteration 2",
              code == 0 and "search: met" in out, f"{code} {out!r} {err!r}")
        code, doc, err = _json([*argv, "wait", "search", "--until", "mtd>=3", *fast])
        check("and --json puts it in `met` with the condition named",
              code == 0 and doc is not None and doc.get("until") == "mtd>=3"
              and doc.get("met") == ["search"] and len(doc.get("jobs", [])) == 1,
              f"{code} {doc} {err}")

        for cond in ("iteration>=3", "mtd>=4"):
            code, doc, err = _json([*argv, "wait", "search", "--until", cond, *fast])
            check(f"a condition the search has not met runs to the timeout: exit 4, {cond!r}",
                  code == 4 and doc is not None and doc.get("timed_out") is True,
                  f"{code} {doc} {err}")

        for cond in ("stage=final-ensemble", "stage=Final Ensemble"):
            code, out, err = _orcamon([*argv, "wait", "done", "--until", cond, *fast])
            check(f"a finished search meets {cond!r}",
                  code == 0 and "done: met" in out, f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([*argv, "wait", "search", "--until", "stage=nonsense", *fast])
        check("an unknown stage lists the stage names",
              code == 2 and "initial optimization" in err and "final ensemble" in err,
              f"{code} {out!r} {err!r}")
        code, out, err = _orcamon([*argv, "wait", "search", "--until", "bogus", *fast])
        check("a malformed condition lists the new conditions beside the old ones",
              code == 2 and all(word in err for word in
                                ("cycle>=N", "step>=N", "mtd>=N", "iteration>=N", "stage=NAME")),
              f"{code} {out!r} {err!r}")

        started = _time.monotonic()
        code, out, err = _orcamon([*argv, "wait", "orca_job", "--until", "mtd>=1",
                                   "--interval", "5", "--timeout", "30"])
        elapsed = _time.monotonic() - started
        check("a CREST condition on an ORCA job is a usage error naming the job, without waiting",
              code == 2 and "orca_job" in err and elapsed < 3,
              f"{code} {out!r} {err!r} {elapsed:.1f}s")


def test_wait_reports_without_blocking():
    print("\nwait --report: one poll, one line per job, never blocks or exits 4")
    import tempfile
    import time as _time
    from pathlib import Path
    from test_monitor import CREST_RUNNING_LOG, WATER_XYZ

    with _Tree() as t:
        started = _time.monotonic()
        code, out, err = t.run("wait", "scan_running", "scan_done", "--report",
                               "--interval", "30")
        elapsed = _time.monotonic() - started
        lines = out.strip().split("\n")
        check("--report returns at once with one line per job, exit 0",
              code == 0 and elapsed < 5 and len(lines) == 2
              and any("scan_running" in line for line in lines)
              and any("scan_done" in line for line in lines),
              f"{code} {elapsed:.2f}s {out!r} {err!r}")

        code, doc, err = t.json("wait", "scan_running", "scan_done", "--report",
                                "--interval", "30")
        check("its document is exactly until/met/jobs, met empty and until null",
              code == 0 and doc is not None
              and set(doc) == {"schema", "until", "met", "jobs"}
              and doc["until"] is None and doc["met"] == []
              and {j["label"] for j in doc["jobs"]} == {"scan_running", "scan_done"},
              f"{code} {doc} {err}")

        code, out, err = t.run("wait", "scan_running", "scan_done", "--report",
                               "--until", "done")
        running_line = next(line for line in out.splitlines() if "scan_running" in line)
        done_line = next(line for line in out.splitlines() if "scan_done" in line)
        check("--report --until says on each line whether that job meets it, exit 0",
              code == 0 and "does not meet --until done" in running_line
              and "meets --until done" in done_line,
              f"{code} {out!r} {err!r}")
        code, doc, err = t.json("wait", "scan_running", "scan_done", "--report",
                                "--until", "done")
        check("and `met` holds only the finished job",
              code == 0 and doc is not None and doc["met"] == ["scan_done"]
              and doc["until"] == "done", f"{code} {doc} {err}")

        code, out, err = t.run("wait", "broken", "--report")
        check("--report on a failed job exits 1", code == 1, f"{code} {out!r} {err!r}")
        code, out, err = t.run("wait", "scan_running")
        check("neither --until nor --report exits 2", code == 2, f"{code} {out!r} {err!r}")
        code, out, err = t.run("wait", "scan_running", "--report", "--until", "change")
        check("--report --until change exits 2: one poll cannot see a change",
              code == 2 and "change" in err and "--report" in err,
              f"{code} {out!r} {err!r}")

    with tempfile.TemporaryDirectory(prefix="orcamon_report_crest_") as tmp:
        root = Path(tmp)
        search = root / "search"
        search.mkdir()
        (search / "crest.out").write_text(CREST_RUNNING_LOG)
        (search / "mol.xyz").write_text(WATER_XYZ)
        code, out, err = _orcamon(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                   "wait", "search", "--report"])
        check("a running CREST search's report line carries its stage and MTD progress",
              code == 0 and "MTD iteration 2" in out and "MTDs" in out,
              f"{code} {out!r} {err!r}")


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
        _AliveProbe.ALIVE = {job}

        code, out, err = t.run("show", "phase_job")
        check("show prints the phase line",
              code == 0 and "phase      DLPNO triples" in out, f"{code} {out!r} {err!r}")

        code, doc, err = t.json("show", "phase_job")
        check("show --json carries the phase, and the report's schema is 6 since schema 5 added it",
              code == 0 and doc is not None and doc["job"]["phase"] == "DLPNO triples"
              and doc["job"]["schema"] == 6,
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


def test_the_other_commands_answer_boundedly():
    print("\nconv, energies, freqs, input, errors, tail")
    with _Tree() as t:
        code, out, err = t.run("conv", "opt_done")
        lines = out.strip().split("\n")
        check("conv: header, tolerances, one row per cycle, the legend",
              code == 0 and len(lines) == 2 + 3 + 1 and lines[-2].lstrip().startswith("3 "), out)
        check("with the met criteria starred in the text", lines[-2].count("*") == 5, lines[-2])
        code, doc, err = t.json("conv", "opt_done", "--last", "2")
        check("--last and --json: the latest cycles, each criterion with value, tol and ok",
              doc is not None and [r["cycle"] for r in doc["cycles"]] == [2, 3]
              and doc["cycles"][-1]["criteria"]["RMS grad"]["ok"] is True, f"{doc}")
        code, out, err = t.run("conv", "opt_done", "--max-lines", "3")
        check("and --max-lines holds there too", len(out.strip().split("\n")) == 3, out)

        code, doc, err = t.json("energies", "opt_done")
        check("energies of an optimization: one row per cycle, dE from the first",
              doc is not None and doc["mode"] == "opt" and len(doc["rows"]) == 3
              and abs(doc["rows"][-1]["dE_kj_mol"] - (-0.15 * 2625.4996394799)) < 1e-6, f"{doc}")
        code, out, err = t.run("energies", "scan_profile")
        lines = out.strip().split("\n")
        check("energies of a scan: a row per step with its coordinate, the maximum marked",
              code == 0 and len(lines) == 5 and "<- max" in lines[2] and "1.5" in lines[2], out)
        check("and a footer names the largest step-to-step change",
              lines[4] == "largest change between neighbouring steps: 1 -> 2, +26.25 kJ/mol")
        code, doc, err = t.json("energies", "scan_profile")
        top = max(doc["rows"], key=lambda r: r["energy_eh"]) if doc else {}
        check("and --json agrees with show's scan maximum",
              doc is not None and top.get("max") is True
              and abs(top["dE_first_kj_mol"] - t.json("show", "scan_profile")[1]["job"]["scan_max_kj_mol"]) < 1e-9,
              f"{doc}")

        code, out, err = t.run("freqs", "ts/final")
        check("freqs: the count, the imaginary mode with its index, then the lowest real",
              code == 0 and "4 modes (1 zero, 1 imaginary)" in out and "mode    1     -512.30" in out
              and "lowest 2 real" in out, out)
        code, doc, err = t.json("freqs", "ts/final", "--lowest", "1")
        check("--lowest bounds the real modes", doc is not None and len(doc["lowest_real"]) == 1
              and doc["lowest_real"][0]["cm1"] == 45.0, f"{doc}")
        code, out, err = t.run("freqs", "not_yet")
        check("no block yet says so", code == 0 and out.strip() == "no frequency block yet", out)
        code, out, err = t.run("freqs", "not_yet", "--max-lines", "0")
        check("and --max-lines does not cut that one line",
              code == 0 and out.strip() == "no frequency block yet", out)

        code, out, err = t.run("input", "ts/final")
        check("input: run types, spin and the coordinate file",
              code == 0 and "OptTS Freq" in out and "charge -1 · doublet" in out and "xyzfile start.xyz" in out, out)
        code, doc, err = t.json("input", "not_yet")
        check("and it works on a job with no output",
              code == 0 and doc is not None and doc["input"]["nprocs"] == 4 and doc["input"]["maxcore_mb"] == 2000,
              f"{doc} {err}")

        code, out, err = t.run("errors", "broken", "--context", "2")
        check("errors: the error line with its context, exit 1 for a failed job",
              code == 1 and "> ORCA finished by error termination in SCF" in out
              and "  line before the error 2" in out and "  Calling Command: mpirun ..." in out
              and "line before the error 1" in out and "some setup line" not in out, out)
        code, doc, err = t.json("errors", "broken", "--context", "0")
        check("--json counts them", doc is not None and doc["crash_count"] == 1 and doc["qm2_error_count"] == 0
              and doc["matches"][0]["before"] == [], f"{doc}")
        code, out, err = t.run("errors", "not_yet")
        check("no output is a usage error, not a crash", code == 2 and "no output yet" in err, err)

        code, out, err = t.run("tail", "opt_done", "-n", "2")
        check("tail -n: the last lines", out.split("\n")[:2] == ["------------", _DONE], out)
        code, out, err = t.run("tail", "opt_done", "--grep", "FINAL SINGLE")
        check("tail --grep: the matching lines only", code == 0 and len(out.strip().split("\n")) == 3
              and all("FINAL SINGLE" in line for line in out.strip().split("\n")), out)
        code, out, err = t.run("tail", "opt_done", "--grep", "(")
        check("a bad pattern is a usage error", code == 2, err)

        code, out, err = t.run()
        check("bare `orcamon` without a terminal points to the commands instead of hanging in the TUI",
              code == 2 and "orcamon ls" in err, err)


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
        code, doc, err = _json(["--root", tmp, "--liveness", "mtime", "--no-cache",
                                "files", tmp, "--json"])
        groups = {g["name"]: g for g in doc["groups"]} if doc else {}
        check("the displaced Hessian gradients are one group of three",
              groups.get("displaced", {}).get("files") == 3, f"{doc} {err}")
        check("cosmo and tmp are groups of their own",
              groups.get("cosmo", {}).get("files") == 1 and groups.get("tmp", {}).get("files") == 1,
              f"{doc} {err}")
        check("the directory's eight files are the total",
              doc is not None and doc["total_files"] == 8, f"{doc} {err}")
        code, out, err = _orcamon(["--root", tmp, "--liveness", "mtime", "--no-cache",
                                   "files", tmp])
        check("the text names the families, never a scratch file",
              "displaced" in out and "job_D" not in out and ".cosmo" not in out
              and ".tmp" not in out, out + err)


def test_tail_grep_searches_the_whole_log():
    print("\ntail --grep: the whole log, not a window at its end")
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "job.inp").write_text("! B97-3c Opt\n")
        (d / "job.out").write_text(
            "A_UNIQUE_SETUP_LINE\n" + "".join(f"filler {i}\n" for i in range(2500)) + "END\n")
        code, out, err = _orcamon(["--root", tmp, "--liveness", "mtime", "--no-cache",
                                   "tail", tmp, "--grep", "A_UNIQUE_SETUP_LINE"])
        check("a match above the old 2000-line window is found",
              code == 0 and out.strip() == "A_UNIQUE_SETUP_LINE", f"{code} {out!r} {err}")
        code, out, err = _orcamon(["--root", tmp, "--liveness", "mtime", "--no-cache",
                                   "tail", tmp, "--grep", "NO_SUCH_LINE_ANYWHERE"])
        check("a pattern with no match prints nothing and exits 0",
              code == 0 and out == "", f"{code} {out!r} {err}")


def test_input_reports_the_setup():
    print("\ninput: solvation, QM/active groups, constraints and the Hessian source")
    import tempfile
    from pathlib import Path
    atoms = ("O 0 0 0\nH 0 0 1\nH 0 1 0\nH 1 0 0\n")
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "setup"
        d.mkdir()
        (d / "job.inp").write_text(
            "! QM/XTB B97-3c ddCOSMO(Water) OptTS Freq TightSCF\n"
            "%qmmm\n"
            "QMATOMS { 0 1 }\n"
            "ActiveAtoms { 0 1 2 3 }\n"
            "END\n"
            "%geom\n"
            "  Constraints\n"
            "    { C 0:1 C }\n"
            "  end\n"
            "  Calc_Hess true\n"
            "end\n"
            "* xyz 0 1\n" + atoms + "*\n")
        code, doc, err = _json(["--root", str(d), "--liveness", "mtime", "--no-cache",
                                "input", str(d), "--json"])
        check("the solvation model and the solvent in its parentheses",
              doc is not None
              and doc["input"]["solvation"] == {"model": "ddCOSMO", "solvent": "Water"},
              f"{doc} {err}")
        check("the QM/active groups under their canonical names",
              doc is not None
              and doc["input"]["regions"] == {"QMAtoms": [0, 1], "ActiveAtoms": [0, 1, 2, 3]},
              f"{doc} {err}")
        check("the constraint is the range it freezes",
              doc is not None and doc["input"]["constraints"] == [[0, 1]], f"{doc} {err}")
        check("a Calc_Hess seed is named as such",
              doc is not None and doc["input"]["hessian"] == {"kind": "Calc_Hess", "value": True},
              f"{doc} {err}")
        code, out, err = _orcamon(["--root", str(d), "--liveness", "mtime", "--no-cache",
                                   "input", str(d)])
        check("the text shows the same facts",
              code == 0 and "ddCOSMO(Water)" in out and "frozen" in out
              and "Calc_Hess" in out, out + err)

        second = Path(tmp) / "inhess"
        second.mkdir()
        (second / "job.inp").write_text(
            "! QM/XTB B97-3c OptTS Freq\n"
            "%geom\n"
            "  inhess Read\n"
            '  InHessName "job.hess"\n'
            "end\n"
            "* xyz 0 1\n" + atoms + "*\n")
        code, doc, err = _json(["--root", str(second), "--liveness", "mtime", "--no-cache",
                                "input", str(second), "--json"])
        check("an inhess read reports its mode and its InHessName file",
              doc is not None
              and doc["input"]["hessian"] == {"kind": "inhess", "mode": "Read", "file": "job.hess"},
              f"{doc} {err}")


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
        code, out, err = _orcamon(["--root", tmp, "--liveness", "mtime", "--no-cache",
                                   "input", tmp])
        check("'frozen     1 atom: 2', never '1 atoms'",
              code == 0 and "frozen     1 atom: 2" in out and "1 atoms" not in out,
              f"{code} {out!r} {err}")


def test_notes_prints_the_leading_comments():
    print("\nnotes: the input's own comments before its first keyword")
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as root:
        base = Path(root)
        B = "! B97-3c Opt\n* xyz 0 1\nO 0 0 0\nO 1.4 0 0\n*\n"
        for name, text in (("n", "# Ring-closure TS search\n# QM region: atoms 0:5\n" + B),
                           ("gap", "\n# Ring-closure TS search\n\n#   seed: scan step 7\n" + B),
                           ("bare", B)):
            (base / name).mkdir()
            (base / name / "job.inp").write_text(text)
        (base / "noinp").mkdir()
        (base / "noinp" / "job.out").write_text("x\n")
        argv = ["--root", root, "--liveness", "mtime", "--no-cache"]

        code, out, err = _orcamon([*argv, "notes", "n"])
        check("the comments come back without their #, in order",
              code == 0 and out == "Ring-closure TS search\nQM region: atoms 0:5\n",
              f"{code} {out!r} {err}")
        code, doc, err = _json([*argv, "notes", "n"])
        check("the JSON names the input file and carries the same notes",
              doc is not None and doc["input"] == "job.inp"
              and doc["notes"] == "Ring-closure TS search\nQM region: atoms 0:5",
              f"{doc} {err}")
        code, doc, err = _json([*argv, "notes", "gap"])
        check("a blank line between comments is kept",
              doc is not None and doc["notes"] == "Ring-closure TS search\n\nseed: scan step 7",
              f"{doc} {err}")
        code, out, err = _orcamon([*argv, "notes", "bare"])
        check("an input with no leading comments says so",
              code == 0 and out == "job.inp: no leading notes\n",
              f"{code} {out!r} {err}")
        (base / "cj").mkdir()
        (base / "cj" / "job.toml").write_text(
            '# orcamon crest job: src · conformer 1\ninput = "job.xyz"\n'
            'runtype = "imtd-gc"\n')
        (base / "cj" / "job.xyz").write_text("2\n\nO 0 0 0\nH 0.96 0 0\n")
        (base / "xj").mkdir()
        (base / "xj" / "job.xtb").write_text("# a cheap pre-optimisation\nxtb job.xyz --opt\n")
        (base / "xj" / "job.xyz").write_text("2\n\nO 0 0 0\nH 0.96 0 0\n")
        code, out, err = _orcamon([*argv, "notes", "cj"])
        check("a CREST job.toml's leading comments come back too",
              code == 0 and out == "orcamon crest job: src · conformer 1\n",
              f"{code} {out!r} {err}")
        code, doc, err = _json([*argv, "notes", "cj"])
        check("and the JSON names job.toml",
              doc is not None and doc["input"] == "job.toml"
              and doc["notes"] == "orcamon crest job: src · conformer 1",
              f"{doc} {err}")
        code, out, err = _orcamon([*argv, "notes", "xj"])
        check("an xtb job's leading comments come back too",
              code == 0 and out == "a cheap pre-optimisation\n",
              f"{code} {out!r} {err}")

        code, out, err = _orcamon([*argv, "notes", "noinp"])
        check("a job with no readable input is refused with exit 2",
              code == 2 and "no readable input" in err,
              f"{code} {out!r} {err}")


def test_a_cached_state_equals_a_fresh_parse():
    print("\nthe state cache: a resumed parse equals a fresh one, and a stale entry is refused")
    import tempfile
    from pathlib import Path
    from test_monitor import SYNTHETIC_OUTPUT, _state_fields
    from orcamon.core import cache
    from orcamon.core.parser import new_state, update_job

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

            first = new_state(job_dir)
            update_job(first)
            check("an entry is written for a parsed output", cache.save(first))

            with open(out, "a") as f:
                f.write(rest)
            resumed = new_state(job_dir)
            check("and read back", cache.restore(resumed) and resumed.offset == len(head.encode()))
            update_job(resumed)
            fresh = new_state(job_dir)
            update_job(fresh)
            a, b = _state_fields(resumed), _state_fields(fresh)
            differ = [k for k in a if k not in ("mtime",) and a[k] != b[k]]
            check("restored, then updated with the appended bytes, it equals a fresh parse",
                  not differ, f"{differ}")

            original_key = cache.CACHE_KEY
            try:
                cache.CACHE_KEY = "a different parser"
                check("an entry written by another parser is refused",
                      not cache.restore(new_state(job_dir)))
            finally:
                cache.CACHE_KEY = original_key

            cache.save(fresh)
            replacement = job_dir / "job.out.new"
            replacement.write_text(SYNTHETIC_OUTPUT + "\n" * 10)
            os.replace(replacement, out)
            check("a replaced file (a new inode) is refused",
                  not cache.restore(new_state(job_dir)))

            long = new_state(job_dir)
            update_job(long)
            cache.save(long)
            out.write_text("short\n")  # truncated in place: same inode
            check("so is a file shorter than the entry's offset",
                  not cache.restore(new_state(job_dir)))

            cache.entry_path(out).write_bytes(b"not a pickle")
            check("and a corrupt entry is no entry, not an error", not cache.restore(new_state(job_dir)))

            mid = new_state(job_dir)
            mid.feed_text("CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n")
            mid.has_out, mid.offset = True, 10
            check("a state caught inside a block is not saved", not cache.save(mid))
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_the_cli_uses_the_cache_and_can_refuse_it():
    print("\nthe CLI reads through the cache, and --no-cache bypasses it")
    from orcamon.core import cache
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


def test_the_tui_saves_its_cache_early():
    print("\nthe TUI saves the cache after its first full scan, at exit and on SIGHUP (D10)")
    import asyncio
    import pickle
    import time as _time
    from pathlib import Path

    from orcamon.core import cache

    script = textwrap.dedent("""
        import asyncio, os, signal, sys, time
        from pathlib import Path

        from orcamon.tui.app import MonitorApp


        async def main(root):
            app = MonitorApp(Path(root), liveness="mtime", graphics="text",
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
    with tempfile.TemporaryDirectory(prefix="orcamon_tui_cache_") as tmp:
        base = Path(tmp)
        os.environ["XDG_CACHE_HOME"] = str(base / "cache")
        try:
            root = base / "tree"
            root.mkdir()
            water = _water_job(root)
            out = water / "job.out"

            async def drive():
                from orcamon.tui.app import MonitorApp

                app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
                async with app.run_test(size=(120, 40)) as pilot:
                    deadline = _time.monotonic() + 5
                    while not (app.jobs and all(job.parsed for job in app.jobs)) \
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
                with open(cache.entry_path(out), "rb") as f:
                    _key, cached = pickle.load(f)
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


def test_events_announce_changes_not_the_first_scan():
    print("\nevents: a change is announced, the first sighting is not")
    from dataclasses import replace
    from orcamon.core.events import events
    from orcamon.core.report import JobReport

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
    flag = {"code": "ts_imaginary", "message": "2 imaginary frequencies (a TS wants 1)"}
    done = replace(base, status="finished", attention=[flag])
    check("the first report of a job raises nothing", events(None, done) == [])
    check("an unchanged report raises nothing", events(base, base) == [])
    raised = events(base, done)
    check("finishing raises one event that carries its flag",
          len(raised) == 1 and raised[0].text == "ts_anion: finished · 2 imaginary frequencies (a TS wants 1)",
          f"{raised}")
    later = replace(done, attention=[flag, {"code": "qm2_errors", "message": "1 QM2 error"}])
    raised = events(done, later)
    check("a new flag on its own raises a flag event",
          [(e.kind, e.text) for e in raised] == [("flag", "ts_anion: 1 QM2 error")], f"{raised}")
    check("reaching running is not news", events(replace(base, status="queued"), base) == [])


def test_notifications_reach_the_terminal_through_tmux():
    print("\nnotifications: bell and OSC, wrapped for tmux byte-exactly")
    from orcamon.core.events import Event
    from orcamon.tui import notify

    check("tmux passthrough doubles every ESC inside the envelope",
          notify.tmux_wrap("\x1b]9;hi\x07") == "\x1bPtmux;\x1b\x1b]9;hi\x07\x1b\\")
    event = Event("status", "a/b", "finished", "b: finished")
    check("all = bell, OSC 9, OSC 777",
          notify.sequences(event, "all", in_tmux=False)
          == "\a\x1b]9;b: finished\x07\x1b]777;notify;orcamon;b: finished\x07")
    check("inside tmux the OSCs are wrapped, the bell is not",
          notify.sequences(event, "all", in_tmux=True)
          == "\a" + notify.tmux_wrap("\x1b]9;b: finished\x07")
          + notify.tmux_wrap("\x1b]777;notify;orcamon;b: finished\x07"))
    check("off is silent", notify.sequences(event, "off") == "")
    check("a BEL or ESC in the text cannot end the OSC early",
          notify.sequences(Event("status", "j", "failed", "x\x07y\x1bz"), "osc", in_tmux=False)
          == "\x1b]9;xyz\x07\x1b]777;notify;orcamon;xyz\x07")


def test_the_geometry_pane_degrades_to_text():
    print("\ngraphics: auto picks text in a multiplexer or under herdr; the probe and the "
          "text renderer")
    import random
    import time as _time
    from orcamon.tui import geometry_text, graphics_probe as gp

    calls = []

    def answering(answer):
        def probe():
            calls.append(answer)
            return answer
        return probe

    def auto(env, images=True, kitty=True):
        return gp.choose("auto", environ=env, have_images=images,
                         kitty_probe=answering(kitty))
    check("auto inside tmux is text", auto({"TMUX": "/tmp/x"}) == ("text", None))
    check("and inside screen", auto({"STY": "1.pts"}) == ("text", None))
    calls.clear()
    check("auto under herdr is text, with the note, and never asks the terminal",
          auto({"HERDR_ENV": "1"}) == ("text", "text under herdr; --graphics kitty for pixels")
          and calls == [], f"{calls!r}")
    calls.clear()
    check("herdr plus a multiplexer is text without the note, and no probe",
          auto({"HERDR_ENV": "1", "TMUX": "/tmp/x"}) == ("text", None)
          and auto({"HERDR_ENV": "1", "STY": "1.pts"}) == ("text", None)
          and calls == [], f"{calls!r}")
    calls.clear()
    check("herdr without the images extra gives the images note, and no probe",
          auto({"HERDR_ENV": "1"}, images=False) == ("text", "images extra not installed")
          and calls == [], f"{calls!r}")
    calls.clear()
    check("outside herdr the terminal is asked", auto({"HERDR_ENV": "0"}) == ("kitty", None)
          and auto({}) == ("kitty", None) and calls == [True, True], f"{calls!r}")
    check("outside herdr a terminal that says no is text",
          auto({}, kitty=False) == ("text", None))
    check("no images extra means text, with the reason",
          auto({}, images=False) == ("text", "images extra not installed"))
    check("--graphics kitty forces it", gp.choose("kitty", environ={"TMUX": "x"}, have_images=True)
          == ("kitty", None))
    check("--graphics kitty under herdr is still kitty",
          gp.choose("kitty", environ={"HERDR_ENV": "1"}, have_images=True) == ("kitty", None))
    check("--graphics text is text", gp.choose("text", environ={"HERDR_ENV": "1"},
                                               have_images=True) == ("text", None))
    check("GRAPHICS_MODES names exactly the three modes",
          gp.GRAPHICS_MODES == ("auto", "kitty", "text"), f"{gp.GRAPHICS_MODES}")
    code, out, err = _orcamon(["tui", "--graphics", "herdr"])
    check("--graphics herdr is an argparse error",
          code == 2 and "invalid choice: 'herdr'" in err, f"{code} {err!r}")
    code, out, err = _orcamon(["tui", "--help"])
    check("the help lists exactly auto, kitty and text",
          code == 0 and "--graphics {auto,kitty,text}" in out, f"{out!r}")

    check("probe: a Kitty OK before DA1 is kitty",
          gp.parse_probe_reply(b"\x1b_Gi=31;OK\x1b\\\x1b[?62;22c") is True)
    check("probe: DA1 alone is not", gp.parse_probe_reply(b"\x1b[?62;22c") is False)
    check("probe: nothing yet is undecided", gp.parse_probe_reply(b"") is None
          and gp.parse_probe_reply(b"\x1b_Gi=31;OK\x1b\\") is None)

    water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]
    text = geometry_text.render(water, 20, 10).plain
    rows = text.split("\n")
    check("water in 20x10: all three atoms labelled with their numbers, braille between them",
          len(rows) == 10 and all(len(r) == 20 for r in rows)
          and all(text.count(str(i)) == 1 for i in range(3))
          and any(0x2800 < ord(c) <= 0x28FF for c in text), repr(text))
    bare = geometry_text.render(water, 20, 10, geometry_text.View(show_labels=False)).plain
    frame = geometry_text.render_dots(water, 20, 10, geometry_text.View(show_labels=False))
    check("labels off: every atom is an outline ring, so no symbol is written and "
          "each atom owns a run of braille dots",
          not any(c.isalpha() for c in bare)
          and all(sum(1 for k in range(len(frame.owner))
                      if frame.owner[k] == i and frame.ink[k]) >= 8
                  for i in range(len(water)))
          and any(0x2800 < ord(c) <= 0x28FF for c in bare), repr(bare))
    check("H-H is never a bond", sorted(geometry_text.bonds(water)) == [(0, 1), (0, 2)],
          f"{geometry_text.bonds(water)}")
    random.seed(7)
    big = [(random.choice("CCCNOH"), random.uniform(0, 12), random.uniform(0, 12), random.uniform(0, 12))
           for _ in range(300)]
    started = _time.perf_counter()
    geometry_text.render(big, 80, 30)
    elapsed = (_time.perf_counter() - started) * 1000
    check("300 atoms in under 50 ms", elapsed < 50, f"{elapsed:.1f} ms")


def _atoms_job(root, name, atoms):
    """A finished single-point job with exactly `atoms`."""
    d = root / name
    d.mkdir(parents=True)
    (d / "job.inp").write_text("! r2SCAN-3c\n* xyz 0 1\n"
                               + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in atoms)
                               + "*\n")
    coords = ("CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
              + "".join(f"  {el:<2} {x:12.6f} {y:12.6f} {z:12.6f}\n"
                        for el, x, y, z in atoms))
    (d / "job.out").write_text(coords + "\nFINAL SINGLE POINT ENERGY     -1.000000000\n"
                               + _DONE + "\n")
    return d


def _click_event(pane, col, row):
    """A Click whose content offset is `(col, row)` in the pane, so a test can
    call the handler without waiting for a frame in between."""
    from textual.events import Click

    gutter = pane.gutter
    x = col + gutter.left
    y = row + gutter.top
    return Click(pane, x, y, 0, 0, 1, False, False, False,
                 screen_x=pane.region.x + x, screen_y=pane.region.y + y)


def test_a_text_click_picks_from_the_dot_owner_map():
    print("\nD14: a click on a ring, inside it, or on its bond half picks that atom")
    import asyncio
    import math
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core.geometry import atom_radius
    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(150, 44)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while ((not app.jobs or not all(job.parsed for job in app.jobs)
                    or pane.session.job is None or pane._pick_map is None)
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            pane.focus()
            await pilot.press("m")
            await pilot.pause(0.2)
            # The eye on +x, so the two carbons' depth difference is depth and
            # not screen distance, and their rings overlap.
            pane.elev, pane.azim = 0.0, 0.0
            pane._input.request()
            await pilot.pause(0.3)
            # A bond must pass through a cell's centre dot row to be a cell
            # "on the bond" the picker can read, so pan the camera by the
            # fraction of a dot its rows are off by.
            preview = pane._pick_map
            if preview is not None:
                _atoms, _view, _frame = preview
                base = _frame.projected[0]
                beyond = [k for k in range(len(_frame.owner))
                          if _frame.owner[k] == 0 and _frame.ink[k]
                          and math.hypot(k % _frame.dots_w - base[0],
                                         k // _frame.dots_w - base[1])
                          > 0.28 * 1.70 * _frame.scale + 1]
                if beyond:
                    row = beyond[len(beyond) // 2] // _frame.dots_w
                    shift = 0 if row % 4 in (1, 2) else (1 - row) % 4
                    pane.pan = (0.0, 0.0, shift / _frame.scale)
                    pane._input.request()
                    await pilot.pause(0.3)
            check("the text pane stores a map with the atoms and view it describes",
                  pane._pick_map is not None
                  and pane._pick_map[0] is pane.session.atoms,
                  f"{pane._pick_map}")
            atoms, view, frame = pane._pick_map
            radius = atom_radius("C", "cpk", True) * frame.scale
            check("this carbon's ring is several cells across", radius >= 4.0,
                  f"R {radius:.1f} dots")
            centre = (int(round(frame.projected[0][0])), int(round(frame.projected[0][1])))
            far = (int(round(frame.projected[1][0])), int(round(frame.projected[1][1])))

            def owned_dots(atom, ink_only=True):
                return [k for k in range(len(frame.owner))
                        if frame.owner[k] == atom and (not ink_only or frame.ink[k])]

            # A centre row of the cell, so the clicked dot IS one of the four
            # centre dots the picker reads first.
            def on_centre_row(k):
                return (k // frame.dots_w) % 4 in (1, 2)

            ring = [k for k in owned_dots(0) if on_centre_row(k)
                    and 4 < math.hypot(k % frame.dots_w - centre[0],
                                       k // frame.dots_w - centre[1]) <= radius]
            inside = [k for k in owned_dots(0, ink_only=False) if on_centre_row(k)
                      and frame.ink[k] == 0
                      and 2 < math.hypot(k % frame.dots_w - centre[0],
                                         k // frame.dots_w - centre[1]) < radius - 1]
            bond = [k for k in owned_dots(0) if on_centre_row(k)
                    and math.hypot(k % frame.dots_w - centre[0],
                                   k // frame.dots_w - centre[1]) > radius + 1]
            overlap = [k for k in owned_dots(0) if on_centre_row(k)
                       and math.hypot(k % frame.dots_w - far[0],
                                      k // frame.dots_w - far[1])
                       < atom_radius("C", "cpk", True) * frame.scale - 1]
            check("the scene gives a ring cell, an inside cell, a bond half and an overlap",
                  ring and inside and bond and overlap,
                  f"{len(ring)} ring, {len(inside)} inside, {len(bond)} bond, {len(overlap)} overlap")

            async def click(cell, label):
                dx = pane.content_region.x - pane.region.x
                dy = pane.content_region.y - pane.region.y
                pane.set_selection(())
                await pilot.click("#geometry", offset=(cell[0] + dx, cell[1] + dy))
                await pilot.pause(0.05)
                check(label, pane.session.picks == (0,), f"{pane.session.picks}")

            dot = ring[len(ring) // 2]
            ring_cell = (dot % frame.dots_w // 2, dot // frame.dots_w // 4)
            check("the ring cell clicked is two or more cells from the centre",
                  math.hypot(ring_cell[0] * 2 + 1 - centre[0],
                             ring_cell[1] * 4 + 2 - centre[1]) // 2 >= 2)
            await click(ring_cell, "a cell on the ring, away from the centre, picks the atom")

            dot = inside[len(inside) // 2]
            await click((dot % frame.dots_w // 2, dot // frame.dots_w // 4),
                        "a cell inside the ring, away from the centre, picks the atom")

            dot = bond[len(bond) // 2]
            await click((dot % frame.dots_w // 2, dot // frame.dots_w // 4),
                        "a cell on the atom's half of a bond, beyond its ring, picks the atom")

            dot = overlap[len(overlap) // 2]
            await click((dot % frame.dots_w // 2, dot // frame.dots_w // 4),
                        "where two rings overlap the nearer atom is picked")

            # A pick is left out of the stored view, so ringing an atom does
            # not invalidate the map the click reads.
            pane.set_selection((1,))
            pane.refresh()
            await pilot.pause(0.1)
            atoms, view, frame = pane._pick_map
            check("the stored view carries neither the picks nor the group",
                  view.selected == () and view.group == frozenset(), f"{view}")
            pane.set_selection(())
            await click(ring_cell, "a click still reads the map after a pick was drawn")

            # A view change before the next frame is drawn: the stored map
            # describes the old view, so the click falls back to `pick_atom`
            # and, this far from every centre, finds nothing.
            pane.set_selection(())
            stale = pane._pick_map
            pane.azim += 40.0
            pane.on_click(_click_event(pane, ring_cell[0], ring_cell[1]))
            check("a click after the view moved but before the frame did falls back",
                  pane.session.picks == () and pane._pick_map is stale,
                  f"{pane.session.picks}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # C0 in front of C1 (their rings overlap), and C2 bonded to C0 on
        # the other side, far enough that C0's half of that bond is drawn
        # beyond its own ring.
        _atoms_job(root, "pair", [("C", 0.0, -0.3, 0.0), ("C", -1.5, 0.3, 0.0),
                                  ("C", 0.0, 1.2, 0.06)])
        asyncio.run(drive(root))


def test_a_text_click_falls_back_when_the_map_cannot_decide():
    print("\nD14: empty space falls back to pick_atom; an animating mode or a new "
          "view drops the map")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(150, 44)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while ((not app.jobs or not all(job.parsed for job in app.jobs)
                    or pane.session.job is None or pane._pick_map is None)
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            app._select_label("tiny")
            deadline = _time.monotonic() + 3
            while pane.session.job is None or pane.session.job.label != "tiny":
                await pilot.pause(0.05)
                if _time.monotonic() > deadline:
                    break
            pane.focus()
            await pilot.press("m")
            await pilot.pause(0.2)
            atoms, view, frame = pane._pick_map
            hx = int(round(frame.projected[0][0]))
            hy = int(round(frame.projected[0][1]))
            cell = (hx // 2, hy // 4)
            check("the hydrogen is a dot, below the level-of-detail threshold",
                  frame.dot(hx, hy)[2] is None
                  and 0.28 * 1.1 * frame.scale < 1.6, f"R {0.28 * 1.1 * frame.scale:.2f}")
            dx = pane.content_region.x - pane.region.x
            dy = pane.content_region.y - pane.region.y
            await pilot.click("#geometry", offset=(cell[0] + dx, cell[1] - 1 + dy))
            await pilot.pause(0.05)
            check("an empty cell within PICK_RADIUS_CELLS of a dot atom still picks it",
                  pane.session.picks == (0,), f"{pane.session.picks}")

            # A mode animating: no animated frame can have a stored map.
            app._select_label("mode")
            deadline = _time.monotonic() + 3
            while pane.session.job is None or pane.session.job.label != "mode":
                await pilot.pause(0.05)
                if _time.monotonic() > deadline:
                    break
            await pilot.pause(0.2)
            pane.focus()
            await pilot.press("i")
            await pilot.pause(0.2)
            check("a mode plays and the pane stores no map while it does",
                  pane.mode_index is not None and pane._pick_map is None,
                  f"{pane.mode_index} {pane._pick_map}")
            pane.on_click(_click_event(pane, cell[0], cell[1] - 1))
            check("a click while a mode plays is decided by pick_atom, and this one "
                  "lands on nothing", pane.session.picks == (), f"{pane.session.picks}")
            await pilot.press("i")
            await pilot.pause(0.2)

            # No atoms: the pane is blank, stores no map, and a click picks
            # nothing.
            app._select_label("blank")
            deadline = _time.monotonic() + 3
            while pane.session.job is None or pane.session.job.label != "blank":
                await pilot.pause(0.05)
                if _time.monotonic() > deadline:
                    break
            await pilot.pause(0.2)
            check("a job with no geometry draws nothing and stores no map",
                  pane.render() == "" and pane._pick_map is None, f"{pane._pick_map}")
            pane.on_click(_click_event(pane, 2, 2))
            check("a click on the blank pane picks nothing", pane.session.picks == (),
                  f"{pane.session.picks}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _atoms_job(root, "tiny", [("H", 0.0, 0.0, 0.0), ("Br", 0.0, 16.0, 0.0),
                                  ("Br", 0.0, -16.0, 0.0)])
        mode = root / "mode"
        mode.mkdir()
        (mode / "job.inp").write_text(_OPT_FREQ)
        vectors = {0: [0.1, 0.0, 0.0, 0.0, -0.2, 0.0, 0.0, 0.0, 0.3]}
        vectors.update({i: [0.0] * 9 for i in range(1, 9)})
        (mode / "job.out").write_text(
            _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
            + _freqs([-100.0, 10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0])
            + _normal_modes(vectors) + _DONE + "\n")
        blank = root / "blank"
        blank.mkdir()
        (blank / "job.inp").write_text("! r2SCAN-3c\n* xyz 0 1\n*\n")
        asyncio.run(drive(root))


def test_the_text_click_path_never_imports_numpy():
    print("\nthe text pane's click needs no numpy and no raster module")
    import asyncio
    import math
    import sys
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(120, 40)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while ((not app.jobs or not all(job.parsed for job in app.jobs)
                    or pane.session.job is None or pane._pick_map is None)
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            atoms, view, frame = pane._pick_map
            centre = frame.projected[0]
            radius = 0.28 * 1.70 * frame.scale
            dot = next(k for k in range(len(frame.owner))
                       if frame.owner[k] == 0 and frame.ink[k]
                       and (k // frame.dots_w) % 4 in (1, 2)
                       and 4 < math.hypot(k % frame.dots_w - centre[0],
                                          k // frame.dots_w - centre[1]) <= radius)
            cell = (dot % frame.dots_w // 2, dot // frame.dots_w // 4)
            saved = {name: sys.modules.pop(name) for name in ("numpy", "orcamon.tui.raster")
                     if name in sys.modules}
            sys.modules["numpy"] = None
            try:
                pane.on_click(_click_event(pane, cell[0], cell[1]))
            finally:
                sys.modules.pop("numpy", None)
                sys.modules.update(saved)
            check("the click picked from the owner map with numpy unimportable",
                  pane.session.picks == (0,), f"{pane.session.picks}")
            source = (Path(__file__).parent.parent / "src" / "orcamon" / "tui"
                      / "geometry_text.py").read_text()
            check("geometry_text.py imports neither numpy nor raster",
                  "import numpy" not in source and "from numpy" not in source
                  and "import raster" not in source and "from . import raster" not in source)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _atoms_job(root, "one", [("C", 0.0, 0.0, 0.0)])
        asyncio.run(drive(root))


def test_v_cycles_the_same_representations_in_both_panes():
    print("\nD7: v cycles CPK -> vdW -> wireframe -> CPK in text, and both panes offer "
          "the same three")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core.geometry import REPRESENTATIONS
    from orcamon.tui.app import KittyGeometryImage, MonitorApp, TextGeometry

    check("both panes offer VMD's three representations",
          TextGeometry.SUPPORTED == REPRESENTATIONS == KittyGeometryImage.SUPPORTED,
          f"{TextGeometry.SUPPORTED} {KittyGeometryImage.SUPPORTED}")

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(120, 40)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while ((not app.jobs or not all(job.parsed for job in app.jobs)
                    or pane.session.job is None) and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            pane.focus()
            seen = []
            for _ in range(3):
                await pilot.press("v")
                await pilot.pause(0.2)
                seen.append(pane.representation)
            check("v in text steps CPK -> vdW -> wireframe -> CPK",
                  seen == ["vdw", "wireframe", "cpk"], f"{seen}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def _hydrogen_job(root, name, count):
    """A finished job whose `count` atoms are C and H in a chain, at least
    40% of them H."""
    atoms = []
    for k in range(count):
        element = "H" if k % 5 in (1, 3) else "C"
        atoms.append((element, 0.0, k * 1.3, 0.0))
    return _atoms_job(root, name, atoms)


def test_both_panes_open_with_every_hydrogen_shown():
    print("\nD10: neither pane hides hydrogens at any size")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import KittyGeometryImage, MonitorApp, TextGeometry

    check("neither pane overrides the shared hydrogens default",
          TextGeometry.HYDROGENS_BY_DEFAULT_UP_TO is None
          and KittyGeometryImage.HYDROGENS_BY_DEFAULT_UP_TO is None)

    async def drive(root, graphics):
        app = MonitorApp(root, liveness="mtime", graphics=graphics, notify_mode="off")
        async with app.run_test(size=(120, 40)) as pilot:
            pane = app.query_one("#geometry")
            shown = {}
            for label in ("h61", "h133"):
                app._select_label(label)
                deadline = _time.monotonic() + 4
                while (pane.session.job is None or pane.session.job.label != label) \
                        and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                if graphics == "text":
                    while pane._pick_map is None and _time.monotonic() < deadline:
                        await pilot.pause(0.05)
                shown[label] = pane._show_hydrogens()
            return shown, pane

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _hydrogen_job(root, "h61", 61)
        _hydrogen_job(root, "h133", 133)
        for graphics in ("text", "kitty"):
            shown, pane = asyncio.run(drive(root, graphics))
            check(f"the {graphics} pane shows hydrogens at 61 and 133 atoms",
                  shown == {"h61": True, "h133": True}, f"{shown}")

    async def text_frame(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(120, 40)) as pilot:
            pane = app.query_one("#geometry")
            app._select_label("h133")
            deadline = _time.monotonic() + 4
            while (pane.session.job is None or pane.session.job.label != "h133"
                   or pane._pick_map is None) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            atoms, _view, frame = pane._pick_map
            hydrogens = [i for i, atom in enumerate(atoms) if atom[0] == "H"]
            shown = sum(1 for i in hydrogens
                        if any(owner == i for owner in frame.owner))
            pane.focus()
            await pilot.press("h")
            deadline = _time.monotonic() + 2
            while pane._pick_map is not None and pane._pick_map[2] is frame \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            hidden_frame = pane._pick_map[2]
            hidden = sum(1 for i in hydrogens
                         if any(owner == i for owner in hidden_frame.owner))
            return shown, hidden

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        from test_monitor import geometry_fixture
        _atoms_job(root, "h133", geometry_fixture())
        shown, hidden = asyncio.run(text_frame(root))
        check("the text pane draws the hydrogens of a 133-atom job, and h drops them",
              shown > 0 and hidden == 0, f"{shown} shown, {hidden} hidden")


def test_the_cell_size_comes_from_the_winsize():
    print("\nthe cell's pixel size comes from TIOCGWINSZ, or is None")
    import fcntl
    import pty
    import struct
    import tempfile
    import termios

    from orcamon.tui import graphics_probe as gp

    def size(fd, rows, cols, x_px, y_px):
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, x_px, y_px))
        return gp.cell_pixels(fd)

    master, slave = pty.openpty()
    try:
        check("175x49 cells at 2975x1911 px is a 17x39 cell",
              size(slave, 49, 175, 2975, 1911) == (17, 39),
              f"{gp.cell_pixels(slave)}")
        check("zero pixel fields give no size, which reaches the fallback",
              size(slave, 49, 175, 0, 0) is None)
        check("fewer pixels than cells gives no zero-sized cell",
              size(slave, 49, 175, 100, 0) is None)
    finally:
        os.close(slave)
        os.close(master)

    with tempfile.TemporaryFile() as plain:
        check("a regular file has no winsize", gp.cell_pixels(plain.fileno()) is None)

    saved = sys.modules["fcntl"]
    sys.modules["fcntl"] = None
    try:
        check("without fcntl there is no size", gp.cell_pixels(0) is None)
    finally:
        sys.modules["fcntl"] = saved


def test_the_images_extra_needs_no_matplotlib():
    print("\nthe pixel panes need numpy and Pillow, not matplotlib")
    import importlib.util
    from orcamon.tui import graphics_probe

    real_find_spec = importlib.util.find_spec
    hidden = {"matplotlib"}

    def hiding_find_spec(name, *args, **kwargs):
        if name in hidden:
            return None
        return real_find_spec(name, *args, **kwargs)

    importlib.util.find_spec = hiding_find_spec
    try:
        check("with matplotlib hidden the images extra is still available",
              graphics_probe.images_available() is True)
        hidden = {"PIL"}
        check("with PIL hidden it is not", graphics_probe.images_available() is False)
    finally:
        importlib.util.find_spec = real_find_spec


def _text_dot_colour(frame, atom):
    """The colour the text renderer drew an atom's own dots in."""
    return next(frame.colour[k] for k in range(len(frame.owner))
                if frame.owner[k] == atom and frame.ink[k])


def test_text_fog_mixes_only_the_far_third():
    print("\ntext fog mixes each depth third toward the background, and nothing is dim")
    from orcamon.core.geometry import FOG, View, element_color
    from orcamon.tui import geometry_text

    # Depths (eye on +x) are the x coordinates: -3 far, 0 middle, +3 near.
    atoms = [("N", -3.0, 0.0, 0.0), ("O", 0.0, 2.0, 0.0), ("S", 3.0, -2.0, 0.0)]
    view = View(elev=0, azim=0, show_labels=False)
    frame = geometry_text.render_dots(atoms, 30, 15, view)
    for i, (element, step) in enumerate([("N", 5 / 6), ("O", 1 / 2), ("S", 1 / 6)]):
        got = _text_dot_colour(frame, i)
        want = geometry_text._mix(element_color(element, view.background),
                                  view.background, FOG * step)
        check(f"the {element} takes the {FOG * step:.2f} mix of its depth third (+/-1)",
              max(abs(a - b) for a, b in zip(got, want)) <= 1, f"{got} vs {want}")

    text = geometry_text.render(atoms, 30, 15, view)
    check("no span carries dim, with fog on",
          all(not (span.style and span.style.dim) for span in text.spans))
    clear = geometry_text.render(atoms, 30, 15, View(elev=0, azim=0, fog=False))
    check("no span carries dim, with fog off",
          all(not (span.style and span.style.dim) for span in clear.spans))


def test_text_fog_holds_still_under_rotation():
    print("\ntext fog mixes a cell by its depth, not by the frame's own depth range")
    from orcamon.core.geometry import View
    from orcamon.tui import geometry_text

    # The sulfur sits at depth 0 from both views (eye on +x, then on -x).
    # The carbons put the frame's own depth range at [-1, 3] from the first
    # and [-3, 1] from the second, whose far thirds start at +0.33 and -1.67:
    # read off those, the sulfur was dimmed from one side and not the other.
    atoms = [("S", 0.0, 0.0, 2.0), ("C", 3.0, 2.5, 0.0), ("C", -1.0, -2.5, 0.0),
             ("C", -1.0, 2.5, -1.0), ("C", -1.0, -2.5, -1.0)]

    def sulfur_colour(azim):
        frame = geometry_text.render_dots(atoms, 40, 20,
                                          View(elev=0, azim=azim, show_labels=False))
        return _text_dot_colour(frame, 0)

    front, back = sulfur_colour(0), sulfur_colour(180)
    check("a fixed-depth cell keeps its colour from both sides", front == back,
          f"{front} vs {back}")


def test_the_tui_runs_headless():
    print("\nthe TUI, headless: selection, maximize, refresh, a new job, an event")
    import asyncio
    import io
    import time as _time

    from rich.console import Console

    from orcamon.tui.app import MonitorApp

    async def drive(t, hook_file):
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
            + _normal_modes(vectors) + _DONE + "\n")
        app = MonitorApp(t.root, liveness="test", graphics="text", notify_mode="off",
                         on_event=f'echo "$ORCAMON_JOB $ORCAMON_STATUS" >> "{hook_file}"')
        async with app.run_test(size=(180, 50)) as pilot:
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await pilot.press("down")
            await pilot.pause(0.3)
            label = app.selected_label
            job = app.selected_job()
            # The summary is a Rich renderable (RV4): render the Group the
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
                f.write(_DONE + "\n")
            _AliveProbe.ALIVE = set()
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

    from orcamon.tui.app import MonitorApp
    from test_monitor import _irc_tree

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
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
        _irc_tree(root / "irc")
        asyncio.run(drive(root))


def test_the_chart_arrows_follow_the_plotted_x():
    print("\nthe chart's arrows move the ring to the dot left or right on screen, not by step")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            def step():
                point = chart.selected_point()
                return None if point is None else point.scan_step

            check("the chart is the scan profile, one dot per step",
                  chart._mode == "scan" and len(chart._points) == 3,
                  f"{chart._mode} {len(chart._points)}")
            check("following starts on the newest step (step 3)",
                  chart.following and chart.selected_index == 2,
                  f"{chart.following} {chart.selected_index}")

            chart.focus()
            await pilot.press("right")
            await pilot.pause(0.2)
            check("right moves to the dot to its right, step 2 (the coordinate falls)",
                  step() == 2, f"{step()}")
            await pilot.press("right")
            await pilot.pause(0.2)
            check("right again moves to step 1, the rightmost dot",
                  step() == 1, f"{step()}")
            await pilot.press("right")
            await pilot.pause(0.2)
            check("right at the rightmost dot stays on step 1",
                  step() == 1, f"{step()}")
            await pilot.press("left")
            await pilot.pause(0.2)
            check("left moves back to step 2", step() == 2, f"{step()}")

            await pilot.press("end")
            await pilot.pause(0.2)
            await pilot.press("left")
            await pilot.pause(0.2)
            check("end follows the newest step again and left there does not move",
                  chart.following and chart.selected_index == 2,
                  f"{chart.following} {chart.selected_index}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "scan"
        d.mkdir(parents=True)
        (d / "job.inp").write_text("! B97-3c Scan\n%maxcore 1000\n* xyz 0 1\n"
                                   "O 0 0 0\nH 0.9 0 0\n*\n")
        (d / "job.out").write_text(_scan([(2.0, -80.0), (1.5, -80.1), (1.0, -80.2)]))
        asyncio.run(drive(root))


def test_the_border_carries_the_drawn_scans_geometry_energy():
    print("\nthe geometry pane's border carries the selected scan step's energy, "
          "from the first step")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            title = lambda: app.query_one("#geometry").border_title

            check("following the scan shows the newest step's energy and its height "
                  "above the first step",
                  "· scan step 3 · cycle 2 · -80.200000 Eh · -525.1 kJ/mol "
                  "from the first step" in title(), repr(title()))

            chart.focus()
            await pilot.press("right")
            await pilot.pause(0.2)
            check("scrubbing one step changes both numbers with it",
                  "· scan step 2 · cycle 2 · -80.100000 Eh · -262.5 kJ/mol "
                  "from the first step" in title(), repr(title()))

            app.query_one("#geometry").focus()
            await pilot.press("s")
            await pilot.press(*"0 1")
            await pilot.press("enter")
            await pilot.pause(0.2)
            picked = title()
            check("the energy comes before the picks' measurement in the border",
                  "Eh" in picked and "distance 0-1" in picked
                  and picked.index("Eh") < picked.index("distance"), repr(picked))

            chart.focus()
            await pilot.press("a")
            await pilot.pause(0.2)
            check("a plots all cycles and the baseline words follow it",
                  "· -80.200000 Eh · -527.7 kJ/mol from the first geometry" in title(),
                  repr(title()))
            await pilot.press("a")
            await pilot.pause(0.2)
            check("a again returns to the profile and to `the first step`",
                  "· -80.200000 Eh · -525.1 kJ/mol from the first step" in title(),
                  repr(title()))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "scan"
        d.mkdir(parents=True)
        (d / "job.inp").write_text("! B97-3c Scan\n%maxcore 1000\n* xyz 0 1\n"
                                   "O 0 0 0\nH 0.9 0 0\n*\n")
        (d / "job.out").write_text(_scan([(2.0, -80.0), (1.5, -80.1), (1.0, -80.2)]))
        asyncio.run(drive(root))


def test_the_border_quotes_a_borrowed_cycles_geometry_energy():
    print("\na cycle that printed no coordinates shows the borrowed cycle's energy")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and len(chart._points) == 4) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            title = lambda: app.query_one("#geometry").border_title

            chart.focus()
            await pilot.press("left")
            await pilot.pause(0.2)
            check("scrubbed to a cycle with no coordinates, the border names the "
                  "cycle it borrows and shows that cycle's energy",
                  "· cycle 3: not printed, showing cycle 2 · -80.100000 Eh · "
                  "-262.5 kJ/mol from the first geometry" in title()
                  and not chart.following, repr(title()))
            await pilot.press("right")
            await pilot.pause(0.2)
            check("and the newest cycle's own energy comes back with it",
                  "· cycle 4 · -80.300000 Eh · -787.6 kJ/mol "
                  "from the first geometry" in title(), repr(title()))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "opt"
        d.mkdir(parents=True)
        (d / "job.inp").write_text("! B97-3c Opt\n%maxcore 1000\n* xyz 0 1\n"
                                   "O 0 0 0\nH 0.96 0 0\nH -0.24 0.93 0\n*\n")
        (d / "job.out").write_text(
            _opt(4, [-80.0, -80.1, -80.2, -80.3], coords_at={1, 2, 4})
            + "\n" + _DONE + "\n")
        asyncio.run(drive(root))


def test_a_full_history_names_its_oldest_geometry_kept():
    print("\npast the kept history, the baseline is named the oldest geometry kept")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import steer
    from orcamon.core.parser import HISTORY_LEN
    from orcamon.core.units import EH_TO_KJ_PER_MOL
    from orcamon.tui.app import MonitorApp

    n = HISTORY_LEN + 10
    energies = [-80.0 - 0.001 * k for k in range(1, n + 1)]

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(220, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 20
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await pilot.pause(0.3)
            title = app.query_one("#geometry").border_title
            # The first geometry kept is cycle 11: cycles 1-10 fell out of
            # the history, so the chart plots against cycle 11, not cycle 1.
            de = (energies[-1] - energies[10]) * EH_TO_KJ_PER_MOL
            check("the border names the oldest geometry kept, with the chart's own height",
                  f"· cycle {n} · {energies[-1]:.6f} Eh · {de:+.1f} kJ/mol "
                  "from the oldest geometry kept" in title
                  and "first geometry" not in title, repr(title))
            geom = (steer.current_view() or {}).get("geometry") or {}
            check("and the document names the same baseline",
                  geom.get("dE_from") == "the oldest geometry kept"
                  and round(geom.get("dE_kj_mol") or 0.0, 1) == round(de, 1), f"{geom}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "opt"
        d.mkdir(parents=True)
        (d / "job.inp").write_text("! B97-3c Opt\n%maxcore 1000\n* xyz 0 1\n"
                                   "O 0 0 0\nH 0.96 0 0\nH -0.24 0.93 0\n*\n")
        (d / "job.out").write_text(_opt(n, energies) + "\n" + _DONE + "\n")
        asyncio.run(drive(root))


def test_the_border_leaves_the_energy_out_until_it_is_printed():
    """On master the border holds no Eh either: this case is the absence
    working, so the test passes there too."""
    print("\na newest geometry with no energy yet leaves the energy out of the border")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            titles = []
            title = lambda: app.query_one("#geometry").border_title
            for _ in range(20):
                titles.append(title())
                await pilot.pause(0.05)
            check("the newest printed geometry is cycle 3, and the border names it",
                  any(text.endswith("· cycle 3") for text in titles), repr(titles[-5:]))
            check("no stale absolute or relative energy is passed off as cycle 3's",
                  all("Eh" not in text and "kJ/mol" not in text for text in titles),
                  repr(titles[-5:]))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "opt"
        d.mkdir(parents=True)
        (d / "job.inp").write_text("! B97-3c Opt\n%maxcore 1000\n* xyz 0 1\n"
                                   "O 0 0 0\nH 0.96 0 0\nH -0.24 0.93 0\n*\n")
        (d / "job.out").write_text(
            _opt(2, [-80.0, -80.1]) + "\n" + _CYCLE.format(n=3) + "\n"
            + _coords(0.3) + "\n")
        asyncio.run(drive(root))


def test_the_border_carries_a_single_points_geometry_energy():
    print("\na finished single point shows its geometry's energy, with no baseline")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and chart._mode == "scf") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            title = app.query_one("#geometry").border_title
            check("the chart is the single point's SCF iterations",
                  chart._mode == "scf", chart._mode)
            check("the border holds the energy in Eh and no kJ/mol baseline",
                  "-76.100000 Eh" in title and "kJ/mol" not in title, repr(title))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "sp"
        d.mkdir(parents=True)
        (d / "job.inp").write_text("! B97-3c\n* xyz 0 1\nO 0 0 0\nH 0.96 0 0\n"
                                   "H -0.24 0.93 0\n*\n")
        (d / "job.out").write_text(
            "     SCF ITERATIONS\n"
            "    1    -76.10000000    0.0000e+00\n"
            + _coords(0.0)
            + "\nFINAL SINGLE POINT ENERGY    -76.100000000\n" + _DONE + "\n")
        asyncio.run(drive(root))


def test_the_border_keeps_the_base_geometrys_energy_under_a_draft():
    print("\na live draft preview shows the base geometry's energy, unmarked, "
          "before the picks and the DRAFT")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and pane.session.job is not None) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            pane.set_selection((0, 1))
            pane.focus()
            await pilot.press("e")
            for _ in range(6):
                await pilot.press("backspace")
            await pilot.press(*"1.2")
            await pilot.press("enter")
            await pilot.pause(0.2)
            title = pane.border_title
            check("the preview keeps the base cycle's energy, with no draft mark on it",
                  "· cycle 2 · -80.100000 Eh · -262.5 kJ/mol "
                  "from the first geometry" in title
                  and title.count("DRAFT") == 1, repr(title))
            check("the order is geometry · energy · measurement · DRAFT",
                  title.index("-80.100000 Eh") < title.index("distance 0-1")
                  < title.index("DRAFT"), repr(title))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        root.mkdir()
        _water_job(root, "water")
        asyncio.run(drive(root))


def _multilayer_cycles(root):
    """A QM/XTB job whose two cycles printed only the QM subsystem, each with
    an energy; the whole 8-atom system lives in start.xyz."""
    d = root / "multi"
    d.mkdir(parents=True)
    (d / "job.inp").write_text(
        "! QM/XTB r2SCAN-3c Opt PAL8\n%maxcore 4000\n%qmmm\n"
        "  QMAtoms {5:7} end\n  Charge_Total 0\n  Mult_Total 1\nend\n"
        "* xyzfile 0 1 start.xyz\n")
    (d / "start.xyz").write_text(
        "8\nstart\n" + "".join(f"C {i * 1.5:.1f} 0.0 0.0\n" for i in range(8)))
    out = ["QM1 Subsystem                    ...  5 6 7"]
    for n, energy in enumerate((-80.0, -80.1, -80.2), start=1):
        out += [_CYCLE.format(n=n),
                "CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
                f"  O      {n / 10:.6f}    0.000000    0.000000\n"
                f"  H      {n / 10 + 0.96:.6f}    0.000000    0.000000\n"
                f"  H      {n / 10 - 0.24:.6f}    0.930000    0.000000\n",
                f"FINAL SINGLE POINT ENERGY     {energy:.9f}"]
    out.append(_DONE)
    (d / "job.out").write_text("\n".join(out) + "\n")
    return d


def test_the_pane_carries_a_multilayer_cycles_energy():
    print("\na multilayer cycle drawn as the whole system carries that cycle's energy")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and len(chart._points) == 3) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            title = lambda: app.query_one("#geometry").border_title

            check("following draws the file geometry, which carries no energy",
                  title().endswith("input geometry, start.xyz")
                  and "Eh" not in title() and "kJ/mol" not in title(), repr(title()))

            chart.focus()
            await pilot.press("left")
            await pilot.pause(0.2)
            check("scrubbed to a cycle, the subsystem-only wording stays and the "
                  "cycle's own energy follows, unmarked",
                  "· cycle 2: subsystem only, showing input geometry, start.xyz · "
                  "-80.100000 Eh · -262.5 kJ/mol from the first geometry" in title()
                  and title().count("subsystem only") == 1, repr(title()))
            await pilot.press("left")
            await pilot.pause(0.2)
            check("an earlier cycle carries its own energy against the same baseline",
                  "· cycle 1: subsystem only, showing input geometry, start.xyz · "
                  "-80.000000 Eh · +0.0 kJ/mol from the first geometry" in title(),
                  repr(title()))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        root.mkdir()
        _multilayer_cycles(root)
        asyncio.run(drive(root))


def test_the_border_carries_an_irc_points_geometry_energy():
    print("\nan IRC point's border carries its own energy and ORCA's dE from the TS")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp
    from test_monitor import _IRC_OUT, _irc_tree

    async def drive(root, assert_ts, scrub=True):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            title = lambda: app.query_one("#geometry").border_title
            assert_ts(title)
            if not scrub:
                return
            chart.focus()
            await pilot.press("left")
            await pilot.pause(0.2)
            check("backward 0 carries its own energy and ORCA's row dE",
                  title().endswith("· IRC backward 0 · -100.000797 Eh · "
                                   "-2.1 kJ/mol from the TS"), repr(title()))
            await pilot.press("end")
            await pilot.pause(0.2)
            check("end returns to the TS and its zero",
                  title().endswith("· IRC TS · -100.000000 Eh · "
                                   "+0.0 kJ/mol from the TS"), repr(title()))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "full"
        _irc_tree(root)
        asyncio.run(drive(root, lambda title: check(
            "the TS reads its energy and a signed zero relative to itself",
            title().endswith("· IRC TS · -100.000000 Eh · "
                             "+0.0 kJ/mol from the TS"), repr(title()))))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "drawn_none"
        _irc_tree(root)
        (root / "job_IRC_Full_trj.xyz").unlink()
        (root / "start.xyz").unlink()
        asyncio.run(drive(root, lambda title: check(
            "a TS with no coordinates to draw still shows its energy",
            "· IRC TS: not printed, showing none · -100.000000 Eh · "
            "+0.0 kJ/mol from the TS" in title(), repr(title())), scrub=False))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "no_energy"
        _irc_tree(root)
        (root / "job.out").write_text(
            _IRC_OUT.replace("FINAL SINGLE POINT ENERGY      -100.000000000000\n", "")
            .strip("\n") + "\n")
        asyncio.run(drive(root, lambda title: check(
            "a TS whose energy never printed shows no energy at all",
            "Eh" not in title() and "kJ/mol" not in title(), repr(title())), scrub=False))


def test_the_border_carries_a_path_points_geometry_energy():
    print("\nNEB, CREST ensemble, ORCA-DOCKER and a live search carry their points' energies")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp
    from test_monitor import (
        CREST_CONFORMERS_XYZ, CREST_DONE_LOG, CREST_RUNNING_LOG, WATER_XYZ, _neb_tree,
    )

    async def drive(root, key, want):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            chart.focus()
            await pilot.press(key)
            await pilot.pause(0.2)
            title = app.query_one("#geometry").border_title
            check(want, want.replace("\n", " ") in title, repr(title))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _neb_tree(root / "neb")
        asyncio.run(drive(root, "left", "· NEB image 1 · -99.995000 Eh · "
                                        "+13.1 kJ/mol from image 0"))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        done = root / "crest_done"
        done.mkdir(parents=True)
        (done / "crest.out").write_text(CREST_DONE_LOG)
        (done / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)
        asyncio.run(drive(root, "right", "· conformer 2 · -12.510000 Eh · "
                                         "+6.1 kJ/mol from the lowest"))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        _docker_job(root / "docker")
        asyncio.run(drive(root, "right", "· structure 3 · -10.005000 Eh · "
                                         "+13.1 kJ/mol from the lowest"))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        live = root / "crest_running"
        live.mkdir(parents=True)
        (live / "crest.out").write_text(CREST_RUNNING_LOG)
        (live / "mol.xyz").write_text(WATER_XYZ)
        (live / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)
        asyncio.run(drive(root, "right", "· conformer 2 · -12.510000 Eh · "
                                         "+6.1 kJ/mol from the lowest · "
                                         "running · provisional (not a result)"))


def test_the_view_document_publishes_the_geometry_energy():
    print("\nthe published view carries the shown geometry's energy and its baseline")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import steer
    from orcamon.tui.app import MonitorApp
    from test_monitor import _irc_tree

    async def scan(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            chart.focus()
            await pilot.press("right")
            await pilot.pause(0.2)
            await pilot.press("right")
            await pilot.pause(0.2)
            geom = (steer.current_view() or {}).get("geometry") or {}
            check("after scrubbing, the document holds the drawn step's energy, "
                  "its dE to one decimal and `the first step`",
                  geom.get("energy_eh") == -80.0
                  and round(geom.get("dE_kj_mol"), 1) == 0.0
                  and geom.get("dE_from") == "the first step", geom)
            await pilot.press("a")
            await pilot.pause(0.2)
            geom = (steer.current_view() or {}).get("geometry") or {}
            check("after a, the words follow the plot to `the first geometry` "
                  "and the dE is its height above it",
                  geom.get("energy_eh") == -80.2
                  and round(geom.get("dE_kj_mol"), 1) == -527.7
                  and geom.get("dE_from") == "the first geometry", geom)

    async def irc(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            geom = (steer.current_view() or {}).get("geometry") or {}
            check("the IRC document names the TS as the baseline and publishes its dE",
                  geom.get("energy_eh") == -100.0
                  and geom.get("dE_kj_mol") == 0.0
                  and geom.get("dE_from") == "the TS", geom)
            chart.focus()
            await pilot.press("left")
            await pilot.pause(0.2)
            geom = (steer.current_view() or {}).get("geometry") or {}
            check("a scrubbed IRC point publishes ORCA's own dE, not a subtraction",
                  geom.get("energy_eh") == -100.000797
                  and geom.get("dE_kj_mol") == -2.092
                  and geom.get("dE_from") == "the TS", geom)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "scan"
        d.mkdir(parents=True)
        (d / "job.inp").write_text("! B97-3c Scan\n%maxcore 1000\n* xyz 0 1\n"
                                   "O 0 0 0\nH 0.9 0 0\n*\n")
        (d / "job.out").write_text(_scan([(2.0, -80.0), (1.5, -80.1), (1.0, -80.2)]))
        asyncio.run(scan(root))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "irc"
        _irc_tree(root)
        asyncio.run(irc(root))


def test_the_view_document_publishes_null_for_an_unknown_energy():
    print("\nthe published view keeps the energy keys and sets them null when unknown")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import steer
    from orcamon.tui.app import MonitorApp

    async def drive(root, expect):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and chart._mode is not None) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await pilot.pause(0.2)
            geom = (steer.current_view() or {}).get("geometry") or {}
            expect(geom)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "opt"
        d.mkdir(parents=True)
        (d / "job.inp").write_text("! B97-3c Opt\n%maxcore 1000\n* xyz 0 1\n"
                                   "O 0 0 0\nH 0.96 0 0\nH -0.24 0.93 0\n*\n")
        (d / "job.out").write_text(
            _opt(2, [-80.0, -80.1]) + "\n" + _CYCLE.format(n=3) + "\n"
            + _coords(0.3) + "\n")
        asyncio.run(drive(root, lambda geom: check(
            "an unknown energy publishes all three keys as null",
            all(key in geom for key in ("energy_eh", "dE_kj_mol", "dE_from"))
            and geom["energy_eh"] is None and geom["dE_kj_mol"] is None
            and geom["dE_from"] is None, geom)))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "sp"
        d.mkdir(parents=True)
        (d / "job.inp").write_text("! B97-3c\n* xyz 0 1\nO 0 0 0\nH 0.96 0 0\n"
                                   "H -0.24 0.93 0\n*\n")
        (d / "job.out").write_text(
            "     SCF ITERATIONS\n"
            "    1    -76.10000000    0.0000e+00\n"
            + _coords(0.0)
            + "\nFINAL SINGLE POINT ENERGY    -76.100000000\n" + _DONE + "\n")
        asyncio.run(drive(root, lambda geom: check(
            "a single point publishes its energy with no baseline",
            geom.get("energy_eh") == -76.1 and geom.get("dE_kj_mol") is None
            and geom.get("dE_from") is None, geom)))

        check("the steering schema is unchanged", steer.STEER_SCHEMA == 1,
              steer.STEER_SCHEMA)


def test_view_text_ignores_the_geometry_energy_keys():
    """On master the command never sees the keys, so this check passes there
    too: it pins that `orcamon view`'s text ignores them wherever they exist."""
    print("\n`orcamon view` prints the same text with or without the energy keys")
    import os
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import steer

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            file = str((root / "water" / "job.inp").resolve())
            plain = {
                "schema": steer.STEER_SCHEMA, "pid": os.getpid(),
                "host": steer.host_name(), "root": str(root.resolve()),
                "job": {"label": "water", "file": file},
                "geometry": {"shown": "cycle 2", "following": True, "args": []},
                "selection": [], "measurement": None, "group": [],
                "updated_unix_s": _time.time(),
            }
            with_keys = {
                **plain,
                "geometry": {
                    **plain["geometry"], "energy_eh": -80.1,
                    "dE_kj_mol": -262.55, "dE_from": "the first geometry",
                },
            }
            steer.write_json(steer.view_path(), with_keys)
            code1, out1, err1 = _orcamon(["view"])
            steer.write_json(steer.view_path(), plain)
            code2, out2, err2 = _orcamon(["view"])
            check("the text lines are identical with and without the three keys",
                  code1 == 0 and code2 == 0 and out1 == out2,
                  f"{code1} {code2} {out1!r} {out2!r} {err1!r} {err2!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_cycles_real_modes():
    print("\nthe TUI's I cycles the real modes, lowest frequency first; i keeps the imaginary ones")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp
    from test_monitor import _MODE_FREQS, _MODE_VECTORS

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is app.jobs[0]) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            geometry.focus()
            title = lambda: geometry.border_title

            await pilot.press("I")
            await pilot.pause(0.2)
            check("I starts the real cycle at its lowest mode and the title names it",
                  geometry.mode_index == 5 and "mode 5 50.0 cm-1 (real 1/5)" in title(),
                  f"{geometry.mode_index} {title()!r}")
            await pilot.press("I")
            await pilot.pause(0.2)
            check("I steps on to the next real mode and counts the position",
                  geometry.mode_index == 4 and "(real 2/5)" in title(),
                  f"{geometry.mode_index} {title()!r}")
            await pilot.press("i")
            await pilot.pause(0.2)
            check("i on a real mode starts the imaginary cycle at its first",
                  geometry.mode_index == 3 and "mode 3 -150.0 cm-1 (1/1)" in title(),
                  f"{geometry.mode_index} {title()!r}")
            await pilot.press("I")
            await pilot.pause(0.2)
            check("I on an imaginary mode starts the real cycle at its lowest again",
                  geometry.mode_index == 5, f"{geometry.mode_index} {title()!r}")
            for _ in range(4):
                await pilot.press("I")
                await pilot.pause(0.2)
            check("the real cycle reaches the highest mode and says so",
                  geometry.mode_index == 8 and "mode 8 400.0 cm-1 (real 5/5)" in title(),
                  f"{geometry.mode_index} {title()!r}")
            await pilot.press("I")
            await pilot.pause(0.2)
            check("and I past the last turns the animation off, title and all",
                  geometry.mode_index is None and "cm-1" not in title(),
                  f"{geometry.mode_index} {title()!r}")

            await pilot.press("I")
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
            + _freqs(_MODE_FREQS) + _normal_modes(_MODE_VECTORS) + _DONE + "\n")
        asyncio.run(drive(root))


def test_the_tui_selects_atoms_by_number():
    print("\nthe TUI's s picks atoms by number and the geometry title measures them")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            geometry.focus()
            title = lambda: geometry.border_title

            await pilot.press("s")
            await pilot.press(*"1 0 2")
            await pilot.press("enter")
            await pilot.pause(0.2)
            check("s and the numbers pick the three atoms and the title measures them",
                  geometry.session.picks == (1, 0, 2) and "angle 1-0-2: 104.5°" in title(),
                  f"{geometry.session.picks} {title()!r}")

            chart = app.query_one("#chart")
            chart.focus()
            await pilot.press("left")
            await pilot.pause(0.2)
            check("scrubbing the chart keeps the selection and measures it there",
                  "cycle 1" in title() and "angle 1-0-2: 104.5°" in title()
                  and geometry.session.picks == (1, 0, 2),
                  f"{geometry.session.picks} {title()!r}")

            geometry.focus()
            await pilot.press("s")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press("7")
            await pilot.press("enter")
            await pilot.pause(0.2)
            check("an atom number the geometry does not have is refused, changing nothing",
                  geometry.session.picks == (1, 0, 2),
                  f"{geometry.session.picks} {title()!r}")

            await pilot.press("s")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press("enter")
            await pilot.pause(0.2)
            check("an empty entry clears the selection and the title",
                  geometry.session.picks == () and "angle" not in title(),
                  f"{geometry.session.picks} {title()!r}")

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
                  app.selected_label == "water2" and geometry.session.picks == (),
                  f"{app.selected_label} {geometry.session.picks}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        _water_job(root, "water2")
        asyncio.run(drive(root))


def test_the_job_tree_folds():
    print("\nthe job list is a tree of folders and files that folds and its folders count "
          "what needs a look (D2, D8, D9, D10)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    opened_all = ["dir:a", "dir:a/bad", "a/bad", "dir:a/ok", "a/ok",
                  "dir:b/c/deep", "b/c/deep", "dir:top", "top"]
    # The starting folds (D2): the first job's branch open, the rest closed.
    opened_first = ["dir:a", "dir:a/bad", "a/bad", "dir:a/ok",
                    "dir:b/c/deep", "dir:top"]
    closed_all = ["dir:a", "dir:b/c/deep", "dir:top"]

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")
            table.focus()
            deadline = _time.monotonic() + 5
            while (not (app.jobs and all(j.parsed for j in app.jobs))
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            # D2's folds are decided at the first scan after which every job
            # is parsed; this pause lets that apply reach the table.
            await pilot.pause(0.3)

            keys = lambda: [row.key.value for row in table.ordered_rows]
            cursor_key = lambda: keys()[table.cursor_coordinate.row]

            check("the tree opens on the first job (a/bad): its branch open and "
                  "every other folder closed, and a closed folder still counts the "
                  "failed job under it (D2, D9, D10)",
                  keys() == opened_first
                  and str(table.get_cell("dir:a", "job")) == "▾ a/"
                  and table.get_cell("dir:a", "status").plain == "1 fail"
                  and table.get_cell("dir:a/bad", "status").plain == ""
                  and str(table.get_cell("a/bad", "job")) == "      job.out",
                  f"{keys()} {table.get_cell('dir:a', 'status')!r} "
                  f"{table.get_cell('dir:a/bad', 'status')!r} "
                  f"{table.get_cell('a/bad', 'job')!r}")

            await pilot.press("W")
            await pilot.pause(0.2)
            check("W closes every folder: only the folder rows remain (D8)",
                  keys() == closed_all, f"{keys()}")

            table.move_cursor(row=1)  # dir:b/c/deep
            await pilot.press("l")
            await pilot.pause(0.2)
            rows = keys()
            check("l opens the closed folder under the cursor (D8)",
                  "dir:b/c/deep" in rows and "b/c/deep" in rows
                  and rows[rows.index("dir:b/c/deep") + 1] == "b/c/deep"
                  and str(table.get_cell("dir:b/c/deep", "job")) == "▾ b/c/deep/",
                  f"{rows} {table.get_cell('dir:b/c/deep', 'job')!r}")

            await pilot.press("l")
            await pilot.pause(0.2)
            check("l again steps into the open folder's first row (D8)",
                  cursor_key() == "b/c/deep" and app.selected_label == "b/c/deep",
                  f"{cursor_key()} {app.selected_label!r}")

            await pilot.press("h")
            await pilot.pause(0.2)
            check("h steps out to the parent folder and the panes stay on the job (D8)",
                  cursor_key() == "dir:b/c/deep" and app.selected_label == "b/c/deep",
                  f"{cursor_key()} {app.selected_label!r}")

            await pilot.press("h")
            await pilot.pause(0.2)
            check("h on the open folder closes it (D8)",
                  keys() == closed_all, f"{keys()}")

            await pilot.press("enter")
            await pilot.pause(0.2)
            check("enter folds the folder under the cursor open (D8)",
                  keys() == ["dir:a", "dir:b/c/deep", "b/c/deep", "dir:top"],
                  f"{keys()}")

            await pilot.press("E")
            await pilot.pause(0.2)
            opened = keys()
            await pilot.press("W")
            await pilot.pause(0.2)
            check("E opens every folder and W closes every folder (D8)",
                  opened == opened_all and keys() == closed_all,
                  f"{opened} {keys()}")

            app._select_label("a/ok")
            await pilot.pause(0.2)
            check("a focus on a hidden job opens its folders and lands on its row (D8)",
                  "a/ok" in keys() and cursor_key() == "a/ok",
                  f"{keys()} {cursor_key()}")

            await pilot.press("W")
            await pilot.pause(0.2)
            _water_job(root, "b/c/later")
            await pilot.press("r")
            deadline = _time.monotonic() + 5
            while (not any(j.label == "b/c/later" for j in app.jobs)
                   and _time.monotonic() < deadline):
                await pilot.pause(0.1)
            closed = keys()
            await pilot.press("E")
            await pilot.pause(0.2)
            rows = keys()
            check("a job discovered later joins its folder in discovery order (D7, D10)",
                  any(j.label == "b/c/later" for j in app.jobs)
                  and closed == ["dir:a", "dir:b/c", "dir:top"]
                  and rows == ["dir:a", "dir:a/bad", "a/bad", "dir:a/ok", "a/ok",
                               "dir:b/c", "dir:b/c/deep", "b/c/deep",
                               "dir:b/c/later", "b/c/later", "dir:top", "top"],
                  f"{closed} {rows}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "top")
            _water_job(root, "b/c/deep")
            _water_job(root, "a/ok")
            bad = root / "a" / "bad"
            bad.mkdir(parents=True)
            (bad / "job.inp").write_text(_OPT_FREQ)
            (bad / "job.out").write_text(_ERROR_OUT)
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_searches_the_job_list():
    print("\n/ focuses a search field that filters the job list live to a flat "
          "list, and esc clears it (search)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        from orcamon.core import steer

        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")
            field = app.query_one("#search")
            geometry = app.query_one("#geometry")

            async def until(cond, seconds=5.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.parsed for j in app.jobs)
                        and app._rows)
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

            code, out, err = _orcamon(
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


def test_the_tui_sorts_the_job_list():
    print("\nclicking a column header sorts the flat list by status or label, "
          "reverses, returns to the tree, and esc leaves sort mode (sort)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import KeysPanel, MonitorApp

    def _partial(root, name, text):
        d = root / name
        d.mkdir(parents=True)
        (d / "job.inp").write_text(_OPT_FREQ)
        out = d / "job.out"
        out.write_text(text)
        return out

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")
            field = app.query_one("#search")

            async def until(cond, seconds=5.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.parsed for j in app.jobs)
                        and app._rows)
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


def test_the_sort_keys_cycle_the_job_list():
    print("\ns and a cycle the status/job sort from the table, the drawn header "
          "follows, and esc with no sort active does nothing (sort)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import KeysPanel, MonitorApp

    def _partial(root, name, text):
        d = root / name
        d.mkdir(parents=True)
        (d / "job.inp").write_text(_OPT_FREQ)
        out = d / "job.out"
        out.write_text(text)
        return out

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")

            async def until(cond, seconds=5.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.parsed for j in app.jobs)
                        and app._rows)
            await pilot.pause(0.3)
            table.focus()
            await pilot.pause(0.1)

            keys = lambda: [row.key.value for row in table.ordered_rows]
            # The DRAWN header line, not the columns' label objects: a marker
            # written into a label but never redrawn must fail these checks (sort).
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
            status_order = ["run_b", "quiet", "failed", "opt", "todo"]

            await pilot.press("s")
            await pilot.pause(0.3)
            check("s sorts the status cycle's first step: the flat list needs-a-look "
                  "first, and the drawn header carries the marker",
                  keys() == status_order
                  and not any(k.startswith("dir:") for k in keys())
                  and app.sort_column == "status" and not app.sort_reverse
                  and "status▲" in header() and "job▲" not in header(),
                  f"{keys()} {app.sort_column!r} {app.sort_reverse} {header()!r}")

            await pilot.press("s")
            await pilot.pause(0.3)
            check("a second s reverses the sort and the drawn header marker",
                  keys() == list(reversed(status_order))
                  and app.sort_column == "status" and app.sort_reverse
                  and "status▼" in header(),
                  f"{keys()} {app.sort_column!r} {app.sort_reverse} {header()!r}")

            await pilot.press("s")
            await pilot.pause(0.3)
            check("a third s returns to the tree and clears the drawn marker",
                  keys() == tree and app.sort_column is None
                  and "▲" not in header() and "▼" not in header(),
                  f"{keys()} {app.sort_column!r} {header()!r}")

            await pilot.press("a")
            await pilot.pause(0.3)
            check("a sorts by Label A to Z and marks the drawn job header",
                  keys() == sorted(status_order)
                  and not any(k.startswith("dir:") for k in keys())
                  and app.sort_column == "job" and not app.sort_reverse
                  and "job▲" in header() and "status▲" not in header(),
                  f"{keys()} {app.sort_column!r} {app.sort_reverse} {header()!r}")

            await pilot.press("a")
            await pilot.pause(0.3)
            check("a second a reverses by Label",
                  keys() == sorted(status_order, reverse=True)
                  and app.sort_column == "job" and app.sort_reverse
                  and "job▼" in header(),
                  f"{keys()} {app.sort_column!r} {app.sort_reverse} {header()!r}")

            await pilot.press("a")
            await pilot.pause(0.3)
            check("a third a returns to the tree",
                  keys() == tree and app.sort_column is None,
                  f"{keys()} {app.sort_column!r} {header()!r}")

            await click_header(0)  # the job header
            await pilot.press("a")
            await pilot.pause(0.3)
            check("a key after a header click continues the same cycle: the click "
                  "sorted A to Z, the key reverses it",
                  app.sort_column == "job" and app.sort_reverse
                  and keys() == sorted(status_order, reverse=True)
                  and "job▼" in header(),
                  f"{app.sort_column!r} {app.sort_reverse} {keys()} {header()!r}")

            await click_header(1)  # the status header, a fresh cycle
            await pilot.press("s")
            await pilot.pause(0.3)
            check("a key after a click on the other header continues that cycle too",
                  app.sort_column == "status" and app.sort_reverse
                  and keys() == list(reversed(status_order))
                  and "status▼" in header(),
                  f"{app.sort_column!r} {app.sort_reverse} {keys()} {header()!r}")

            await pilot.press("escape")
            await pilot.pause(0.3)
            check("escape on the table leaves the sort",
                  app.sort_column is None and keys() == tree
                  and "▲" not in header() and "▼" not in header(),
                  f"{app.sort_column!r} {keys()} {header()!r}")

            app._select_label("opt")
            await pilot.pause(0.2)
            cursor = table.cursor_coordinate.row
            await pilot.press("escape")
            await pilot.pause(0.3)
            check("escape with no sort active does nothing: the rows and the cursor "
                  "stay where they were",
                  app.sort_column is None and keys() == tree
                  and table.cursor_coordinate.row == cursor
                  and app.selected_label == "opt",
                  f"{app.sort_column!r} {keys()} {table.cursor_coordinate.row} "
                  f"{cursor} {app.selected_label!r}")

            await pilot.press("question_mark")
            deadline = _time.monotonic() + 2
            while not isinstance(app.screen, KeysPanel) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            text = "\n".join(str(widget.content) for widget in app.screen.query("Static"))
            check("the ? panel lists s a as sort, not the old job/status pseudo-keys",
                  "s a" in text and "sort" in text and "job status" not in text,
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


def test_the_tui_sort_starts_at_the_top():
    print("\nstarting a sort moves the cursor to row 0, scrolls the view to the "
          "top and follows that row's job; search and leaving the sort keep "
          "the job selected (sort)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    def _partial(root, name, text):
        d = root / name
        d.mkdir(parents=True)
        (d / "job.inp").write_text(_OPT_FREQ)
        out = d / "job.out"
        out.write_text(text)
        return out

    async def drive(root):
        from orcamon.core import steer

        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(120, 40)) as pilot:
            table = app.query_one("#job_table")
            field = app.query_one("#search")
            geometry = app.query_one("#geometry")

            async def until(cond, seconds=5.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.parsed for j in app.jobs)
                        and app._rows)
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
                  "the cursor rests on the folder that hides it (D8)",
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


def test_the_job_list_is_name_and_status():
    print("\nthe job list is a name and a short status, and a folder counts its worst (D5)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")
            table.focus()
            deadline = _time.monotonic() + 5
            while (not (app.jobs and all(j.parsed for j in app.jobs))
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            await pilot.pause(0.3)
            # Open every folder: the cells below are read on rows the tree
            # starts with closed.
            await pilot.press("E")
            await pilot.pause(0.3)

            columns = [column.key.value for column in table.ordered_columns]
            check("the list's columns are the name and the short status (D5)",
                  columns == ["job", "status"]
                  and str(table.get_cell("top", "status")) == "fin"
                  and str(table.get_cell("a/bad", "status")) == "fail !",
                  f"{columns} {table.get_cell('top', 'status')!r} "
                  f"{table.get_cell('a/bad', 'status')!r}")
            check("a folder shows only its most severe kind and its count (D5)",
                  str(table.get_cell("dir:a", "status")) == "1 fail",
                  f"{table.get_cell('dir:a', 'status')!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "top")
            _water_job(root, "b/c/deep")
            _water_job(root, "a/ok")
            bad = root / "a" / "bad"
            bad.mkdir(parents=True)
            (bad / "job.inp").write_text(_OPT_FREQ)
            (bad / "job.out").write_text(_ERROR_OUT)
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_job_list_names_files():
    print("\nthe job list's file rows name the file each job is read from (D8, D9)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from test_monitor import WATER_XYZ

    from orcamon.tui.app import MonitorApp

    toml = (
        "# orcamon crest job: test\n"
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

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(160, 48)) as pilot:
            table = app.query_one("#job_table")
            deadline = _time.monotonic() + 5
            while (not (app.jobs and all(j.parsed for j in app.jobs))
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            await pilot.pause(0.3)
            await pilot.press("E")  # open every folder so every file row is present
            await pilot.pause(0.3)

            check("an ORCA job with no log names its input",
                  str(table.get_cell("orca1", "job")).strip() == "job.inp",
                  f"{table.get_cell('orca1', 'job')!r}")
            check("a CREST TOML job names its job file",
                  str(table.get_cell("crest1", "job")).strip() == "job.toml",
                  f"{table.get_cell('crest1', 'job')!r}")

            (root / "orca1" / "job.out").write_text(
                _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n" + _DONE + "\n")
            await pilot.press("r")
            deadline = _time.monotonic() + 5
            while (str(table.get_cell("orca1", "job")).strip() != "job.out"
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            check("once the log is read, the row names the log",
                  str(table.get_cell("orca1", "job")).strip() == "job.out",
                  f"{table.get_cell('orca1', 'job')!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            orca = root / "orca1"
            orca.mkdir()
            (orca / "job.inp").write_text(_OPT_FREQ)
            crest = root / "crest1"
            crest.mkdir()
            (crest / "job.xyz").write_text(WATER_XYZ)
            (crest / "job.toml").write_text(toml)
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_geometry_gets_the_screen():
    print("\nthe side column holds the list, summary and chart, and S, C and m switch it (D6)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(200, 55)) as pilot:
            side = app.query_one("#side")
            table = app.query_one("#job_table")
            summary = app.query_one("#summary")
            chart = app.query_one("#chart")
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while (not (app.jobs and all(j.parsed for j in app.jobs))
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            await pilot.pause(0.2)

            check("the side column is 36 wide and holds the list, summary and chart, "
                  "and the geometry takes the rest (D6)",
                  side.region.width == 36
                  and table.parent is side and summary.parent is side and chart.parent is side
                  and geometry.region.x == 36 and geometry.region.width >= 160,
                  f"{side.region} {geometry.region}")

            list_height = table.region.height
            await pilot.press("S")
            await pilot.pause(0.2)
            summary_hidden = summary.display is False and table.region.height > list_height
            await pilot.press("S")
            await pilot.pause(0.2)
            summary_shown = summary.display is True

            list_height = table.region.height
            await pilot.press("C")
            await pilot.pause(0.2)
            chart_hidden = chart.display is False and table.region.height > list_height
            await pilot.press("C")
            await pilot.pause(0.2)
            check("S hides the summary and C the chart, each growing the job list, "
                  "and each key shows it again (D6)",
                  summary_hidden and summary_shown
                  and chart_hidden and chart.display is True,
                  f"{summary_hidden} {summary_shown} {chart_hidden} {chart.display} "
                  f"{list_height} -> {table.region.height}")

            await pilot.press("m")
            await pilot.pause(0.2)
            maximized = side.display is False and geometry.region.width == 200
            await pilot.press("m")
            await pilot.pause(0.2)
            check("m hides the side column and the geometry spans the screen, "
                  "and m restores it (D6)",
                  maximized and side.display is True
                  and geometry.region.x == 36 and geometry.region.width == 164,
                  f"{maximized} {side.display} {geometry.region}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_side_column_resizes():
    print("\n< and > resize the side column and the job name with it (D5)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.widgets.data_table import ColumnKey

    from orcamon.tui.app import SIDE_WIDTH_MIN, MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(200, 55)) as pilot:
            side = app.query_one("#side")
            table = app.query_one("#job_table")
            deadline = _time.monotonic() + 5
            while (not (app.jobs and all(j.parsed for j in app.jobs))
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            await pilot.pause(0.2)
            table.focus()
            folder = lambda: [r for r in app._rows if r.folder == "long_label_directory"][0]

            check("the side column starts at 36 with a 21-cell job column, so the "
                  "long folder name is cut",
                  side.region.width == 36
                  and table.columns[ColumnKey("job")].width == 21
                  and folder().text.endswith("…"),
                  f"{side.region.width} {table.columns[ColumnKey('job')].width} "
                  f"{folder().text!r}")

            await pilot.press("greater_than_sign")
            await pilot.pause(0.1)
            check("> widens the side column and the job column together, "
                  "and the name is whole",
                  side.region.width == 40
                  and table.columns[ColumnKey("job")].width == 25
                  and folder().text == "▾ long_label_directory/",
                  f"{side.region.width} {table.columns[ColumnKey('job')].width} "
                  f"{folder().text!r}")

            await pilot.press("less_than_sign")
            await pilot.pause(0.1)
            check("< narrows it back", side.region.width == 36,
                  f"{side.region.width}")

            for _ in range(10):
                await pilot.press("less_than_sign")
            await pilot.pause(0.1)
            check("ten < stop at the 24-cell minimum",
                  side.region.width == SIDE_WIDTH_MIN, f"{side.region.width}")

            for _ in range(30):
                await pilot.press("greater_than_sign")
            await pilot.pause(0.1)
            check("thirty > stop at 72, the geometry keeping its 40",
                  side.region.width == 72
                  and table.columns[ColumnKey("job")].width == 57,
                  f"{side.region.width} {table.columns[ColumnKey('job')].width}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # One directory whose folder name is too long for the 21-cell column.
        # (`dir/task` would merge into `dir/task` and stay too long after `>`.)
        _water_job(root, "long_label_directory")
        asyncio.run(drive(root))


def test_the_jobs_panel_scrollbars():
    print("\nthe jobs panel scrolls only down and its track takes the pane's surface (D3, D4)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.color import Color

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(120, 40)) as pilot:
            table = app.query_one("#job_table")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(job.parsed for job in app.jobs)) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await pilot.pause(0.2)

            styles = table.styles
            backgrounds = [getattr(styles, name).rgb for name in
                           ("scrollbar_background", "scrollbar_background_hover",
                            "scrollbar_background_active")]
            surface = Color.parse(app.theme_variables["surface"]).rgb
            geometry = app.query_one("#geometry").background_colors[0].rgb
            check("the panel hides its horizontal bar and takes the pane's surface (D3, D4)",
                  styles.overflow_x == "hidden"
                  and styles.overflow_y == "auto"
                  and table.show_horizontal_scrollbar is False
                  and table.show_vertical_scrollbar is True
                  and backgrounds == [surface, surface, surface]
                  and backgrounds[0] == geometry,
                  f"overflow={styles.overflow_x}/{styles.overflow_y} "
                  f"bars={table.show_horizontal_scrollbar}/{table.show_vertical_scrollbar} "
                  f"backgrounds={backgrounds} surface={surface} geometry={geometry}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for i in range(40):
            _water_job(root, f"j{i:02d}")
        asyncio.run(drive(root))


def test_the_job_table_fits_its_pane():
    print("\nthe job table fits its pane and the status ▲/▼ stays whole as it scrolls (D5, sort)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.widgets.data_table import ColumnKey

    from orcamon.tui.app import SIDE_WIDTH_DEFAULT, SIDE_WIDTH_MAX, MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(120, 40)) as pilot:
            table = app.query_one("#job_table")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(job.parsed for job in app.jobs)) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await pilot.pause(0.3)
            table.focus()

            def status_right() -> int:
                return (table.content_region.x
                        + table.columns[ColumnKey("job")].get_render_width(table)
                        + table.columns[ColumnKey("status")].get_render_width(table))

            def fits(side: int) -> tuple[bool, str]:
                region = table.scrollable_content_region
                return (app.side_width == side
                        and table.show_vertical_scrollbar
                        and table.virtual_size.width <= region.width
                        and status_right() <= region.right,
                        f"side={app.side_width} virtual={table.virtual_size.width} "
                        f"scrollable={region} status_right={status_right()}")

            ok, detail = fits(SIDE_WIDTH_DEFAULT)
            check("at the default side width, with the scrollbar up, the table "
                  "and the status column's right edge fit the scrollable region",
                  ok, detail)

            def marker_whole() -> bool:
                marker = app._sort_marker("status")
                header = table.render_line(0).crop(
                    0, table.scrollable_content_region.width).text
                return marker in ("▲", "▼") and f"status{marker}" in header

            app.cycle_sort("status")
            await pilot.pause(0.2)
            for _ in range(20):
                await pilot.press("down")
            await pilot.pause(0.3)
            check("the ▲ marker of the status sort renders whole as the list "
                  "scrolls down",
                  table.scroll_offset.y > 0 and marker_whole(),
                  f"scroll={table.scroll_offset.y} {table.render_line(0).text!r}")

            app.cycle_sort("status")
            await pilot.pause(0.2)
            check("the reversed ▼ marker renders whole too",
                  marker_whole(), f"{table.render_line(0).text!r}")

            for _ in range(30):
                await pilot.press("greater_than_sign")
            await pilot.pause(0.3)
            ok, detail = fits(SIDE_WIDTH_MAX)
            check("at the widest side width, the table and the status column "
                  "fit the scrollable region too",
                  ok, detail)
            check("and the ▼ marker is whole there as well",
                  marker_whole(), f"{table.render_line(0).text!r}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for i in range(40):
            _water_job(root, f"j{i:02d}")
        asyncio.run(drive(root))


def test_the_header_names_orcamon_and_the_root():
    print("\nthe header reads orcamon and shows the root as its subtitle (D9)")
    import asyncio
    import tempfile
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await pilot.pause(0.1)
            check("the header reads orcamon, with the root below it (D9)",
                  app.title == "orcamon" and app.sub_title == str(app.root),
                  f"{app.title!r} {app.sub_title!r}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_header_bar_is_gone():
    print("\nthe header bar is gone; the jobs pane's bottom border carries the root (D1)")
    import asyncio
    import tempfile
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await pilot.pause(0.1)
            table = app.query_one("#job_table")
            check("no Header widget is mounted",
                  len(app.query("Header")) == 0, f"{len(app.query('Header'))}")
            check("the jobs pane's bottom border carries the root",
                  table.border_subtitle == str(app.root), repr(table.border_subtitle))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_geometry_pane_names_its_job():
    print("\nthe geometry pane's bottom border names the job it draws (D3)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while (not (app.jobs and all(j.parsed for j in app.jobs))
                   or geometry.session.job is None
                   or geometry.session.job.label != "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            first = geometry.border_subtitle == "water"
            table.focus()
            # The tree opens on the first job (water); water2's folder starts
            # closed, so open it and step onto its file row.
            await pilot.press("down", "down")
            await pilot.press("l")
            await pilot.pause(0.2)
            await pilot.press("down")
            deadline = _time.monotonic() + 2
            while geometry.border_subtitle != "water2" and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            check("the pane names the job it draws, and follows the list's cursor (D3)",
                  first and geometry.border_subtitle == "water2",
                  f"{first} {geometry.border_subtitle!r}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        _water_job(root, "water2")
        asyncio.run(drive(root))


def test_the_pane_draws_an_input_qm_region():
    print("\nthe pane draws the QM region an input-only job names (D2)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from test_monitor import DIMER_QMXTB_INP

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            job = next(j for j in app.jobs if j.label == "dimer")
            app._select_label(job.label)
            deadline = _time.monotonic() + 3
            while pane.session.job is not job and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            check("the input's QMAtoms are what the pane draws",
                  pane.session.qm_region(job) == {0, 1, 2}, f"{pane.session.qm_region(job)}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "dimer"
        d.mkdir()
        (d / "job.inp").write_text(DIMER_QMXTB_INP)
        asyncio.run(drive(root))


def test_summary_rows_wrap_under_their_value():
    print("\na long summary row wraps under its value, not under its label")
    import io
    import tempfile
    from pathlib import Path

    from rich.console import Console

    from test_monitor import DIMER_QMXTB_INP

    from orcamon.core.job import Job
    from orcamon.core.liveness import Liveness
    from orcamon.core.report import build_report, summary_lines
    from orcamon.tui.app import summary_renderable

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


def test_the_geometry_title_names_the_view_only():
    print("\nthe geometry title names the view, not the graphics backend (D3)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root, graphics, note=None):
        seen = []
        app = MonitorApp(root, liveness="mtime", graphics=graphics,
                         graphics_note=note, notify_mode="off")
        # Patched before the app mounts: the note is announced in `on_mount`.
        real = app.notify
        app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while (not (app.jobs and all(j.parsed for j in app.jobs))
                   or geometry.session.job is None) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            title = geometry.border_title
            inside = title[title.index("(") + 1:title.index(")")] if "(" in title else title
            check(f"the {graphics} pane's title names the view and not the backend",
                  title.startswith("geometry (CPK · fog")
                  and not any(name in inside for name in ("text", "kitty", "herdr")),
                  f"{title!r}")
        return seen

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root)
        asyncio.run(drive(root, "text"))
        asyncio.run(drive(root, "kitty"))
        seen = asyncio.run(drive(root, "text", note="images extra not installed"))
    check("a graphics note is shown once as a notification",
          "graphics: images extra not installed" in seen, f"{seen!r}")


def test_each_job_opens_in_its_defaults():
    print("\nevery job opens in its display defaults, multilayer see-through (D4, D5)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from test_monitor import SELECT_ATOMS

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            qmx_job = next(j for j in app.jobs if j.label == "qmx")
            water_job = next(j for j in app.jobs if j.label == "water")

            async def show(job):
                app._select_label(job.label)
                deadline = _time.monotonic() + 3
                while pane.session.job is not job and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                await pilot.pause(0.2)

            async def press(key):
                pane.focus()
                await pilot.press(key)
                await pilot.pause(0.2)

            # D5: qmx carries only an input, but its `%qmmm` block makes it
            # multilayer.
            await show(qmx_job)
            check("the multilayer job opens CPK, fog and see-through",
                  pane.representation == "cpk" and pane.fog is True
                  and pane.see_through is True
                  and "see-through" in pane.border_title,
                  f"{pane.representation} {pane.fog} {pane.see_through} {pane.border_title!r}")

            check("the multilayer job opens with atom labels off", pane.show_labels is False,
                  f"{pane.show_labels}")
            await press("l")
            check("l turns the atom labels on until the next job", pane.show_labels is True,
                  f"{pane.show_labels}")

            await press("x")
            await press("v")
            check("x and v change it until the next job: see-through off, vdW",
                  pane.see_through is False and pane.representation == "vdw",
                  f"{pane.see_through} {pane.representation}")

            await show(water_job)
            check("the single-level job opens CPK and fog, without see-through",
                  pane.representation == "cpk" and pane.fog is True
                  and pane.see_through is False,
                  f"{pane.representation} {pane.fog} {pane.see_through} {pane.border_title!r}")

            check("the single-level job opens with atom labels off again", pane.show_labels is False,
                  f"{pane.show_labels}")

            await show(qmx_job)
            check("and going back to the multilayer job restores its defaults",
                  pane.see_through is True and pane.representation == "cpk",
                  f"{pane.see_through} {pane.representation} {pane.border_title!r}")

            check("and the defaults include atom labels off again", pane.show_labels is False,
                  f"{pane.show_labels}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        qmx = root / "qmx"
        qmx.mkdir(parents=True)
        atoms_text = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in SELECT_ATOMS)
        (qmx / "job.inp").write_text(
            "! QM/XTB B97-3c\n%qmmm\n  QMAtoms {0:3} end\n  Charge_Total 0\n"
            "  Mult_Total 1\nend\n* xyz 0 1\n" + atoms_text + "*\n")
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_chart_marks_the_point_it_selected():
    print("\nthe chart marks the selected point in its own braille resolution (D4)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.color import Color

    from orcamon.tui.app import POINT_MARKER, MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and len(chart._points) > 1) and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            # D7: the dot is the theme's error colour, not a fixed Rich word.
            selection_color = Color.parse(app.theme_variables["error"]).rgb
            calls = {"vline": [], "scatter": []}
            real_vline, real_scatter = chart.plt.vline, chart.plt.scatter
            chart.plt.vline = lambda *args, **kw: (
                calls["vline"].append((args, kw)), real_vline(*args, **kw))[1]
            chart.plt.scatter = lambda *args, **kw: (
                calls["scatter"].append((args, kw)), real_scatter(*args, **kw))[1]

            chart.select_point(cycle=1)
            app.update_detail()
            await pilot.pause(0.2)

            marked = [args for args, kw in calls["scatter"]
                      if len(args) >= 2 and args[0] == [1] and len(args[1]) == 1
                      and kw.get("marker") == POINT_MARKER
                      and kw.get("color") == selection_color]
            check("the selection is the theme's error braille dot at cycle 1 "
                  "and no vertical line (D4)",
                  marked and not calls["vline"]
                  and all(kw.get("marker") == POINT_MARKER for _, kw in calls["scatter"]),
                  f"{calls!r} expected color {selection_color!r}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_question_mark_lists_every_key():
    print("\n? lists every key of the app and its widgets, and the footer is gone (D10)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.widgets import Footer, Static

    from orcamon.tui.app import (
        ConvergencePlot, GEOMETRY_BINDINGS, JobTree, KEY_PANEL, KeysPanel,
        MonitorApp,
    )

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            groups = (
                ("jobs", JobTree.BINDINGS),
                ("chart", ConvergencePlot.BINDINGS),
                ("geometry", GEOMETRY_BINDINGS),
                ("app", MonitorApp.BINDINGS),
            )
            descriptions = [text for entries in KEY_PANEL.values()
                            for _keys, _actions, text in entries]

            await pilot.press("question_mark")
            await pilot.pause(0.2)
            panel = app.screen
            text = "\n".join(str(widget.content) for widget in panel.query(Static))
            check("? opens a panel holding the four titles and every binding's text",
                  isinstance(panel, KeysPanel)
                  and all(title in text for title, _ in groups)
                  and all(description in text for description in descriptions),
                  f"{type(panel).__name__} {text!r}")

            await pilot.press("question_mark")
            await pilot.pause(0.2)
            closed = not isinstance(app.screen, KeysPanel)
            await pilot.press("question_mark")
            await pilot.pause(0.2)
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("? closes the panel, and ? then escape closes it too",
                  closed and not isinstance(app.screen, KeysPanel),
                  f"{closed} {type(app.screen).__name__}")

            check("the key panel replaces the footer (D10)",
                  len(app.query(Footer)) == 0, f"{len(app.query(Footer))}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_key_panel_is_compact_and_complete():
    print("\nthe ? panel names every action the four widgets bind and stays compact (D6)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.containers import Horizontal

    from orcamon.tui.app import (
        ConvergencePlot, GEOMETRY_BINDINGS, JobTree, KEY_PANEL, KeysPanel,
        MonitorApp,
    )

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await pilot.pause(0.2)
            await pilot.press("question_mark")
            deadline = _time.monotonic() + 2
            while not isinstance(app.screen, KeysPanel) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            panel = app.screen
            listed = {action for entries in KEY_PANEL.values()
                      for _keys, actions, _text in entries for action in actions}
            bound = {action for _, action, _ in (
                list(JobTree.BINDINGS) + list(ConvergencePlot.BINDINGS)
                + list(GEOMETRY_BINDINGS) + list(MonitorApp.BINDINGS))}
            check("the ? panel names every action the four widgets bind (D6)",
                  listed == bound, f"{sorted(listed ^ bound)}")
            box = panel.query_one(Horizontal)
            deadline = _time.monotonic() + 2
            while box.region.width == 0 and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            check("the ? panel is at most 100 cells wide and 26 rows tall (D6)",
                  box.region.width <= 100 and box.region.height <= 26,
                  f"{box.region.width}x{box.region.height}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_keys_fit_a_narrow_pane():
    print("\nthe ? panel fits an 80 x 24 pane in a container that scrolls both ways (D2)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.containers import Horizontal, ScrollableContainer

    from orcamon.tui.app import KeysPanel, MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(80, 24)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await pilot.press("question_mark")
            deadline = _time.monotonic() + 2
            while not isinstance(app.screen, KeysPanel) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            panel = app.screen
            box = panel.query_one(Horizontal)
            scroller = panel.query_one(ScrollableContainer)
            deadline = _time.monotonic() + 2
            while box.virtual_size.width == 0 and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            check("at 80 x 24 the ? panel's columns fit the frame, inside a "
                  "ScrollableContainer (D2)",
                  box.virtual_size.width <= 76 and box.virtual_size.height <= 22
                  and box.parent is scroller,
                  f"{box.virtual_size.width}x{box.virtual_size.height} "
                  f"parent {type(box.parent).__name__}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_keys_need_no_ctrl_or_alt():
    print("\nthe key map uses no Ctrl or Alt: + = - zoom, Shift+arrows pan, Tab changes pane (D1–D4)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import (
        ConvergencePlot, GEOMETRY_BINDINGS, JobTree, MonitorApp,
    )

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            title = lambda: geometry.border_title

            bound = (
                list(JobTree.BINDINGS) + list(ConvergencePlot.BINDINGS)
                + list(GEOMETRY_BINDINGS) + list(MonitorApp.BINDINGS)
            )
            chords = [key for key, _action, _text in bound
                      if "ctrl+" in key or "alt+" in key]
            check("no binding of the four widgets contains ctrl+ or alt+ (D1)",
                  not chords, f"{chords}")

            geometry.focus()
            await pilot.press("plus")
            await pilot.pause(0.2)
            zoomed_in = abs(geometry.zoom - 1.2) < 1e-9
            await pilot.press("minus")
            await pilot.pause(0.2)
            zoomed_out = abs(geometry.zoom - 1.0) < 1e-9
            await pilot.press("equals_sign")
            await pilot.pause(0.2)
            zoomed_again = abs(geometry.zoom - 1.2) < 1e-9
            check("with nothing picked, + - and = zoom the camera (D2)",
                  zoomed_in and zoomed_out and zoomed_again,
                  f"{geometry.zoom} {zoomed_in} {zoomed_out} {zoomed_again}")

            await pilot.press("shift+right")
            await pilot.pause(0.2)
            check("Shift+Right pans the view (D1)",
                  geometry.pan != (0.0, 0.0, 0.0), f"{geometry.pan}")

            geometry.focus()
            await pilot.press("s")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"1 0 2")
            await pilot.press("enter")
            await pilot.pause(0.2)
            await pilot.press("e")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"110")
            await pilot.press("enter")
            await pilot.pause(0.2)
            zoom_before = geometry.zoom
            await pilot.press("plus")
            await pilot.pause(0.2)
            check("+ steps a live preview and leaves the zoom alone (D2)",
                  geometry.session.edits
                  and "to 111.0° (was 104.5°)" in title()
                  and abs(geometry.zoom - zoom_before) < 1e-9,
                  f"{title()!r} {geometry.zoom} {zoom_before}")

            # D1: picks alone must not turn + into an edit key, so pick 0 1
            # (the newest edit is no longer live), bring the camera back to
            # 1.0 with - and check that + zooms rather than stepping the edit
            # (#121: the edit stays).
            geometry.focus()
            await pilot.press("s")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"0 1")
            await pilot.press("enter")
            await pilot.pause(0.2)
            target = geometry.session.edits[-1].target
            await pilot.press("minus")
            await pilot.pause(0.2)
            await pilot.press("plus")
            await pilot.pause(0.2)
            check("with picks but no live edit, + and - zoom the camera and "
                  "leave the edit (D1, #121)",
                  geometry.session.live_edit is None
                  and len(geometry.session.edits) == 1
                  and geometry.session.edits[-1].target == target
                  and abs(geometry.zoom - 1.2) < 1e-9,
                  f"{geometry.session.edits} {geometry.zoom} {target}")

            table = app.query_one("#job_table")
            table.focus()
            await pilot.pause(0.1)
            before = app.focused
            await pilot.press("tab")
            await pilot.pause(0.2)
            check("Tab moves focus off the job list to another pane (D4)",
                  before is table and app.focused is not None and app.focused is not before,
                  f"{before!r} {app.focused!r}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_theme_picker_previews_and_remembers():
    print("\nthe theme picker previews a theme, keeps it and remembers it (D6)")
    import asyncio
    import json
    import tempfile
    from pathlib import Path

    from orcamon.tui import settings
    from orcamon.tui.app import MonitorApp, ThemePicker

    config = settings.config_dir() / "settings.json"
    previous = config.read_text() if config.exists() else None
    config.unlink(missing_ok=True)

    try:
        async def drive(root):
            app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
            async with app.run_test(size=(180, 50)) as pilot:
                await pilot.pause(0.2)
                check("a fresh app starts on tokyo-night when nothing is saved (D6)",
                      app.theme == "tokyo-night", app.theme)

                await pilot.press("T")
                await pilot.pause(0.2)
                check("T opens the theme picker",
                      isinstance(app.screen, ThemePicker), type(app.screen).__name__)

                await pilot.press("down")
                await pilot.pause(0.2)
                check("the highlight previews the first theme when the last wraps, unsaved",
                      app.theme == "atom-one-dark" and not config.exists(),
                      f"{app.theme} {config.exists()}")

                await pilot.press("escape")
                await pilot.pause(0.2)
                check("escape restores the theme it opened on and writes nothing",
                      app.theme == "tokyo-night" and not config.exists()
                      and not isinstance(app.screen, ThemePicker),
                      f"{app.theme} {config.exists()}")

                await pilot.press("T")
                await pilot.pause(0.2)
                await pilot.press("down")
                await pilot.pause(0.2)
                await pilot.press("enter")
                await pilot.pause(0.2)
                stored = json.loads(config.read_text()) if config.exists() else None
                check("enter keeps the previewed theme and saves its name (D6)",
                      app.theme == "atom-one-dark" and stored == {"theme": "atom-one-dark"},
                      f"{app.theme} {stored}")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _water_job(root, "water")
            asyncio.run(drive(root))

            app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
            check("a new app applies the saved theme at start (D6)",
                  app.theme == "atom-one-dark", app.theme)

            config.write_text(json.dumps({"theme": "no-such-theme"}))
            app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
            check("an unknown saved name is ignored (D6)",
                  app.theme == "tokyo-night", app.theme)

            config.write_text("not json")
            app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
            check("a malformed settings file is ignored like no settings (D6)",
                  app.theme == "tokyo-night", app.theme)
    finally:
        if previous is None:
            config.unlink(missing_ok=True)
        else:
            config.write_text(previous)


def test_statuses_take_the_theme_colours():
    print("\nstatuses, the summary and the chart follow the theme (D7)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.color import Color

    from orcamon.tui.app import (POINT_MARKER, MonitorApp, contrast,
                                 theme_palette, themed, themed_markup)

    check("themed() rewrites only the words the palette knows",
          themed("bold red", {"red": "#BF616A"}) == "bold #BF616A"
          and themed("dim", {"red": "#BF616A"}) == "dim",
          f"{themed('bold red', {'red': '#BF616A'})!r} "
          f"{themed('dim', {'red': '#BF616A'})!r}")
    escaped = r"[bold green]finished[/bold green] \[x]"
    check("themed_markup() rewrites tag styles and leaves \\[ alone",
          themed_markup(escaped, {"green": "#A3BE8C"})
          == "[bold #A3BE8C]finished[/bold #A3BE8C] \\[x]",
          themed_markup(escaped, {"green": "#A3BE8C"}))

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(job.parsed for job in app.jobs)
                       and "water" in app._rendered_rows
                       and "summary" in app._rendered_text) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await pilot.pause(0.2)

            # UP4 backlog: _retheme clears the chart's signature, so the next
            # draw after a theme change redraws the selected dot. Record what
            # the chart passes, as test_the_chart_marks_the_point_it_selected
            # does, and read the colour after the switch.
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while len(chart._points) < 2 and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            chart.select_point(cycle=1)
            await pilot.pause(0.2)
            calls = []
            real_scatter = chart.plt.scatter
            chart.plt.scatter = lambda *args, **kw: (
                calls.append((args, kw)), real_scatter(*args, **kw))[1]

            app.theme = "nord"
            await pilot.pause()
            await pilot.pause()
            status_style = str(table.get_cell("water", "status").style).lower()
            check("a finished job's status cell takes nord's success colour (D7)",
                  "#a3be8c" in status_style, status_style)
            summary = app._rendered_text.get("summary", "")
            check("the summary is markup in nord's success colour (D7)",
                  "#A3BE8C" in summary, summary[:200])

            # The chart marks the selected point in the palette's readable
            # red (D1), not the theme's raw error colour (2.45:1 on nord).
            palette_red = theme_palette(app)["red"]
            selection_color = Color.parse(palette_red).rgb
            marked = [args for args, kw in calls
                      if len(args) >= 2 and args[0] == [1] and len(args[1]) == 1
                      and kw.get("marker") == POINT_MARKER
                      and kw.get("color") == selection_color]
            check("the chart redraws the selected dot in nord's readable red (D1)",
                  marked, f"{calls!r} expected color {selection_color!r}")
            surface = app.theme_variables["surface"]
            check("the chart dot's red is readable on nord's surface (D1)",
                  contrast(palette_red, surface) >= 3.0,
                  f"{palette_red} on {surface}: {contrast(palette_red, surface)}")

            app.theme = "textual-light"
            await pilot.pause()
            await pilot.pause()
            background = app.query_one("#geometry").view().background
            check("the geometry pane takes the theme's surface as its background (D8)",
                  background == (216, 216, 216), f"{background}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_every_theme_is_readable():
    print("\nevery theme the picker offers draws every palette colour readably (D3, D4)")
    import asyncio
    import json
    import tempfile
    from pathlib import Path

    from orcamon.tui import settings
    from orcamon.tui.app import MonitorApp, contrast, pickable_themes, readable, theme_palette

    check("readable() steps a colour that misses the minimum until it reaches it (D4)",
          contrast(readable("#4EBF71", "#D8D8D8"), "#D8D8D8") >= 3.0
          and readable("#4EBF71", "#D8D8D8") != "#4EBF71",
          readable("#4EBF71", "#D8D8D8"))

    config = settings.config_dir() / "settings.json"
    previous = config.read_text() if config.exists() else None
    config.unlink(missing_ok=True)
    config.parent.mkdir(parents=True, exist_ok=True)

    try:
        async def drive(root):
            app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
            names = pickable_themes(app)
            check("the picker offers the 19 themes that are not ANSI (D3)",
                  len(names) == 19 and not any(name.startswith("ansi-") for name in names),
                  f"{names}")

            async with app.run_test(size=(180, 50)) as pilot:
                for name in names:
                    app.theme = name
                    await pilot.pause()
                    await pilot.pause()
                    palette = theme_palette(app)
                    surface = app.theme_variables["surface"]
                    worst = min(contrast(colour, surface) for colour in palette.values())
                    check(f"{name}'s palette colours are readable on its surface (D4)",
                          worst >= 3.0, f"{palette} on {surface}: {worst}")

                app.theme = "nord"
                await pilot.pause()
                await pilot.pause()
                check("a palette colour that is readable already is left alone (D4)",
                      theme_palette(app)["green"] == "#A3BE8C", theme_palette(app))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _water_job(root, "water")
            asyncio.run(drive(root))

            config.write_text(json.dumps({"theme": "ansi-dark"}))
            app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
            check("a saved ANSI theme is ignored and tokyo-night stays (D3)",
                  app.theme == "tokyo-night", app.theme)
    finally:
        if previous is None:
            config.unlink(missing_ok=True)
        else:
            config.write_text(previous)


def test_the_command_palette_is_off():
    print("\nTextual's ctrl+p command palette is off; the ? panel replaced it (D14)")
    import asyncio

    from orcamon.tui.app import MonitorApp

    check("the app disables Textual's built-in command palette",
          MonitorApp.ENABLE_COMMAND_PALETTE is False)

    async def drive(root):
        app = MonitorApp(root, liveness="test", graphics="text")
        async with app.run_test(size=(180, 50)):
            check("Textual copies the class flag onto the instance",
                  app.use_command_palette is False, f"{app.use_command_palette}")

    with _Tree() as t:
        asyncio.run(drive(t.root))


def test_the_tui_survives_a_missing_geometry_pane():
    print("\nthe focus check, the view publish and b survive a missing #geometry pane (D3)")
    import asyncio
    import time as _time

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="test", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)) and _time.monotonic() < deadline:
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

            app._back = ("opt_done", frozenset(), 0, None)
            try:
                app.action_agent_back()
                back_exc = None
            except Exception as exc:
                back_exc = exc
            check("going back with the pane gone raises nothing",
                  back_exc is None, repr(back_exc))

    with _Tree() as t:
        asyncio.run(drive(t.root))


def test_a_fold_keeps_the_last_job_selected():
    print("\nfolding a folder with a job at row 0 keeps the detail panes on the last job (D8)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")
            table.focus()
            deadline = _time.monotonic() + 5
            while (not (app.jobs and all(j.parsed for j in app.jobs))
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
                _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n" + _DONE + "\n")
            _water_job(root, "aa")
            _water_job(root, "b/x")
            _water_job(root, "b/y")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_deleting_a_job_removes_its_row_live():
    print("\ndeleting a job's directory drops its row and bookkeeping on the "
          "next scan, moves the selection to its neighbour and clears the "
          "panes (ADR-0002)")
    import asyncio
    import shutil
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")
            geometry = app.query_one("#geometry")

            async def until(cond, seconds=6.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.parsed for j in app.jobs))
            await pilot.pause(0.3)
            keys = lambda: [row.key.value for row in table.ordered_rows]

            app._select_label("two")
            await pilot.pause(0.2)
            check("the panes show the job about to be deleted",
                  app.selected_label == "two" and geometry.border_subtitle == "two",
                  f"{app.selected_label!r} {geometry.border_subtitle!r}")

            shutil.rmtree(root / "two")
            app.refresh_all()
            await until(lambda: "two" not in [j.label for j in app.jobs])
            await pilot.pause(0.2)

            check("the deleted job leaves the list and its row, and the panes "
                  "move to its neighbour rather than keep drawing it",
                  [j.label for j in app.jobs] == ["one", "three"]
                  and "two" not in keys()
                  and app.selected_label == "one"
                  and geometry.border_subtitle == "one",
                  f"{[j.label for j in app.jobs]} {keys()} "
                  f"{app.selected_label!r} {geometry.border_subtitle!r}")
            check("the deleted job's record and rendered row are dropped",
                  app.jobs_list.status_fact("two") is None
                  and "two" not in app._rendered_rows,
                  f"{app.jobs_list.status_fact('two')!r} {list(app._rendered_rows)}")
            check("the old id-keyed report and cache-offset maps are gone",
                  not hasattr(app, "_reports") and not hasattr(app, "_cached_offsets"),
                  f"{hasattr(app, '_reports')} {hasattr(app, '_cached_offsets')}")

            app._select_label("three")
            await pilot.pause(0.1)
            (root / "one" / "job.inp").unlink()  # the directory survives
            app.refresh_all()
            await until(lambda: "one" not in [j.label for j in app.jobs])
            await pilot.pause(0.2)
            check("deleting another job's input removes it while its "
                  "directory may stay, and leaves the selection where it was",
                  app.selected_label == "three" and geometry.border_subtitle == "three",
                  f"{app.selected_label!r} {geometry.border_subtitle!r}")

            shutil.rmtree(root / "three")
            app.refresh_all()
            await until(lambda: not app.jobs)
            await pilot.pause(0.2)
            check("deleting the last job leaves the placeholder, not stale geometry",
                  app.jobs == [] and app.selected_label is None
                  and geometry.border_subtitle == ""
                  and app._rendered_text.get("summary") == "No job selected",
                  f"{app.jobs} {app.selected_label!r} "
                  f"{geometry.border_subtitle!r} "
                  f"{app._rendered_text.get('summary')!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            for name in ("one", "two", "three"):
                _water_job(root, name)
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_deletes_a_file_row():
    print("\nd on a file row asks to delete that Shown file: enter removes it "
          "and its row at once, escape changes nothing, from the tree or the "
          "flat list, and an empty list does nothing (delete)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.widgets import Static

    from orcamon.tui.app import DeletePrompt, KeysPanel, MonitorApp

    def make(root, name):
        directory = root / name
        directory.mkdir(parents=True)
        (directory / "calc.inp").write_text(_OPT_FREQ)
        (directory / "keep.txt").write_text("do not touch\n")
        return directory

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")
            search = app.query_one("#search")

            async def until(cond, seconds=6.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.parsed for j in app.jobs))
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


def test_the_tui_deletes_a_folder_row():
    print("\nd on a folder row asks to delete that directory and everything "
          "under it, naming its file and Job counts; enter removes it, escape "
          "changes nothing, and an emptied ancestor stays (delete)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.widgets import Static

    from orcamon.tui.app import DeletePrompt, MonitorApp

    def job(root, name):
        directory = root / name
        directory.mkdir(parents=True)
        (directory / "calc.inp").write_text(_OPT_FREQ)
        return directory

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")

            async def until(cond, seconds=6.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.parsed for j in app.jobs))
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


def test_the_tui_refuses_to_delete_a_running_job():
    print("\nd on a job that may still be running warns and offers no confirm, "
          "for its file row or a folder holding one (delete)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.widgets import Static

    from orcamon.core import liveness
    from orcamon.tui.app import DeletePrompt, MonitorApp

    def job(root, name):
        directory = root / name
        directory.mkdir(parents=True)
        (directory / "calc.inp").write_text(_OPT_FREQ)
        return directory

    async def drive(root):
        app = MonitorApp(root, liveness="test", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")

            async def until(cond, seconds=6.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.parsed for j in app.jobs))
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
            check("d on a running job warns, naming it, its status and no confirm",
                  isinstance(app.screen, DeletePrompt)
                  and subtitle() == "esc close"
                  and "busy" in payload() and "running" in payload(),
                  f"{subtitle()!r} {payload()!r}")

            await pilot.press("enter")
            await pilot.pause(0.2)
            check("enter cannot confirm the warning and removes nothing",
                  busy.is_file() and isinstance(app.screen, DeletePrompt),
                  f"{busy.is_file()} {type(app.screen).__name__}")
            await pilot.press("escape")
            await until(lambda: not isinstance(app.screen, DeletePrompt))
            check("escape closes the warning, still removing nothing",
                  busy.is_file(), f"{busy.is_file()}")

            table.move_cursor(row=table.get_row_index("dir:grp"))
            await pilot.press("d")
            await until(lambda: isinstance(app.screen, DeletePrompt))
            check("d on a folder holding a running job warns with the count",
                  isinstance(app.screen, DeletePrompt) and subtitle() == "esc close"
                  and "1 of its jobs" in payload(), f"{subtitle()!r} {payload()!r}")

            await pilot.press("enter")
            await pilot.pause(0.2)
            check("the folder warning removes nothing",
                  (root / "grp" / "a" / "calc.inp").is_file()
                  and (root / "grp" / "keep.txt").is_file()
                  and isinstance(app.screen, DeletePrompt),
                  f"{sorted(p.name for p in (root / 'grp').iterdir())}")
            await pilot.press("escape")
            await until(lambda: not isinstance(app.screen, DeletePrompt))

            app._select_label("idle")
            await pilot.pause(0.2)
            idle = root / "idle" / "calc.inp"
            await pilot.press("d")
            await until(lambda: isinstance(app.screen, DeletePrompt))
            check("a job that is not running still offers the confirm",
                  subtitle() == "⏎ delete · esc cancel", f"{subtitle()!r}")
            await pilot.press("enter")
            await until(lambda: not idle.exists())
            check("confirming a resting job removes its file",
                  not idle.exists(), f"{idle.exists()}")

    saved = os.environ.get("XDG_STATE_HOME")
    previous = liveness.PROBES.get("test")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            for name in ("busy", "idle", "grp/a", "grp/b"):
                job(root, name)
            (root / "grp" / "keep.txt").write_text("do not touch\n")
            liveness.PROBES["test"] = _AliveProbe
            _AliveProbe.ALIVE = {(root / "busy").resolve(), (root / "grp" / "a").resolve()}
            asyncio.run(drive(root))
        finally:
            if previous is None:
                liveness.PROBES.pop("test", None)
            else:
                liveness.PROBES["test"] = previous
            _AliveProbe.ALIVE = set()
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_refuses_to_delete_a_gone_row():
    print("\nd on a row whose path is already gone says so and rescans, with "
          "no popup, from the tree, the flat list or a folder row (delete)")
    import asyncio
    import shutil
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import DeletePrompt, MonitorApp

    async def drive(root, kind):
        seen = []
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        real = app.notify
        app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")

            async def until(cond, seconds=6.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.parsed for j in app.jobs))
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


def test_the_tui_refuses_to_delete_on_a_remote_root():
    print("\nd on a remote root notifies why and removes nothing, from the "
          "tree, the flat list or a folder row (delete)")
    import asyncio
    import time as _time

    from orcamon.tui.app import DeletePrompt, MonitorApp

    async def drive(t):
        seen = []
        t.mirror.root.mkdir(parents=True, exist_ok=True)
        app = MonitorApp(t.mirror.root, liveness="mtime", graphics="text",
                         notify_mode="off", mirror=t.mirror)
        real = app.notify
        app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")

            async def until(cond, seconds=15.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.parsed for j in app.jobs))
            await pilot.pause(0.2)
            table.focus()
            await pilot.pause(0.1)
            kept = t.mirror.root / "opt_done" / "job.out"
            stamp = (kept.stat().st_ino, kept.stat().st_mtime)

            app._select_label("opt_done")
            await pilot.pause(0.1)
            await pilot.press("d")
            await pilot.pause(0.2)
            check("d on a remote root's tree notifies and opens no popup",
                  not isinstance(app.screen, DeletePrompt)
                  and any("mirrors" in message for message in seen),
                  f"{type(app.screen).__name__} {seen!r}")

            folder_key = next(row.key.value for row in table.ordered_rows
                              if row.key.value.startswith("dir:"))
            table.move_cursor(row=table.get_row_index(folder_key))
            await pilot.pause(0.1)
            await pilot.press("d")
            await pilot.pause(0.2)
            check("d on a remote root's folder row notifies and opens no popup",
                  not isinstance(app.screen, DeletePrompt)
                  and any("mirrors" in message for message in seen),
                  f"{folder_key!r} {type(app.screen).__name__} {seen!r}")

            await pilot.press("slash")
            await pilot.press(*"opt_done")
            await until(lambda: [row.key.value for row in table.ordered_rows]
                        == ["opt_done"])
            await pilot.press("tab")
            await until(lambda: app.focused is table)
            await pilot.press("d")
            await pilot.pause(0.2)
            check("d on a remote root's flat list notifies and opens no popup",
                  not isinstance(app.screen, DeletePrompt), f"{type(app.screen).__name__}")
            check("no path is removed on the remote mirror",
                  kept.is_file()
                  and (kept.stat().st_ino, kept.stat().st_mtime) == stamp,
                  f"{kept.is_file()} {kept.stat() if kept.exists() else None}")

    with _Remote() as t:
        asyncio.run(drive(t))


def test_the_tui_deletes_through_a_link_only_the_link():
    print("\nd removes a symlink row and nothing it points at: a Shown-file "
          "link, a linked directory inside a folder, and a folder row that is "
          "itself a link (delete)")
    import asyncio
    import shutil
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import DeletePrompt, MonitorApp

    async def drive(root, outside, kind):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")

            async def until(cond, seconds=6.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.parsed for j in app.jobs))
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
            (outside / "sentinel.txt").write_text("TARGET\n" + _DONE + "\n")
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


def test_the_tui_reports_a_partial_delete_failure():
    print("\nDelete removes what it can, reports a count and the first reason "
          "for what it cannot, and rescans (delete)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import DeletePrompt, MonitorApp

    async def drive(root):
        seen = []
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        real = app.notify
        app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")

            async def until(cond, seconds=6.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.parsed for j in app.jobs))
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


def test_the_tui_previews_an_edit():
    print("\nthe TUI previews an edit with e, + and -, and escape drops it")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import steer
    from orcamon.core.geometry import measure
    from orcamon.core.report import geometry_shown
    from orcamon.tui.app import MonitorApp, ValuePrompt

    note = ("the angle 0-1-2 is not a bond angle: 1 is not bonded to 2 (1.52 Å); "
            "the bond angle of these atoms is 1-0-2, now 104.5°")
    mirror_refusal = ("this TUI mirrors h:/x: drafts are written on the machine "
                      "that holds the jobs")

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            seen = []
            real = app.notify
            app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]
            title = lambda: geometry.border_title
            doc = lambda: steer.read_json(steer.view_path())

            async def pick(numbers):
                geometry.focus()
                await pilot.press("s")
                for _ in range(5):
                    await pilot.press("backspace")
                await pilot.press(*numbers)
                await pilot.press("enter")
                await pilot.pause(0.2)

            await pick("1 0 2")
            await pilot.press("e")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"110")
            await pilot.press("enter")
            await pilot.pause(0.2)
            previewed = geometry.session.atoms_for(geometry.session.job, geometry.session.point)
            check("e types a value and the pane measures and draws the preview",
                  geometry.session.edits
                  and "DRAFT set angle 1-0-2 to 110.0° (was 104.5°)" in title()
                  and "angle 1-0-2: 110.0°" in title()
                  and round(measure(previewed, [1, 0, 2])[1], 4) == 110.0,
                  f"{geometry.session.edits} {title()!r}")

            check("the preview leaves the job's own geometry and files alone",
                  round(measure(geometry_shown(geometry.session.job, geometry.session.point)[0],
                                [1, 0, 2])[1], 4) == 104.4703
                  and sorted(os.listdir(root / "water")) == ["job.inp", "job.out"],
                  f"{geometry_shown(geometry.session.job, geometry.session.point)[0]}")

            await pilot.press("plus")
            await pilot.pause(0.2)
            stepped_up = "to 111.0° (was 104.5°)" in title()
            await pilot.press("minus")
            await pilot.press("minus")
            await pilot.pause(0.2)
            check("plus then minus walk the previewed angle up and back down",
                  stepped_up and "to 109.0° (was 104.5°)" in title(),
                  f"{stepped_up} {title()!r}")

            check("the published view names the action of the preview and lists it",
                  (doc() or {}).get("draft")
                  == {"action": "set angle 1-0-2 to 109.0° (was 104.5°)",
                      "actions": ["set angle 1-0-2 to 109.0° (was 104.5°)"]},
                  f"{doc()}")

            await pilot.press("escape")
            await pilot.pause(0.2)
            check("escape drops the preview and the pane measures the job again",
                  not geometry.session.edits and "DRAFT" not in title()
                  and "angle 1-0-2: 104.5°" in title()
                  and (doc() or {}).get("draft") is None,
                  f"{geometry.session.edits} {title()!r} {doc()}")

            await pick("0 1 2")
            await pilot.press("e")
            await pilot.pause(0.2)
            check("a pick that is not a bond angle is refused without a prompt",
                  not geometry.session.edits and note in seen
                  and not isinstance(app.screen, ValuePrompt),
                  f"{geometry.session.edits} {seen!r} {app.screen!r}")

            await pick("0 1")
            await pilot.press("e")
            await pilot.press("enter")
            await pilot.pause(0.2)
            await pilot.press("plus")
            await pilot.pause(0.2)
            previewed = geometry.session.atoms_for(geometry.session.job, geometry.session.point)
            rounded = (previewed[1][0], round(previewed[1][1], 2),
                       round(previewed[1][2], 2), round(previewed[1][3], 2))
            check("plus on a distance previews the step and moves the far atom",
                  "DRAFT set distance 0-1 to 1.010 Å (was 0.960 Å)" in title()
                  and rounded == ("H", 1.21, 0.0, 0.0),
                  f"{title()!r} {previewed[1]}")

            chart = app.query_one("#chart")
            chart.focus()
            await pilot.press("left")
            await pilot.pause(0.2)
            check("scrubbing the chart drops a preview it was not made on",
                  not geometry.session.edits
                  and any(str(message).startswith(
                      "draft discarded: the pane no longer shows the geometry it was made on")
                      for message in seen),
                  f"{geometry.session.edits} {seen!r}")

            app.drafts_refused = lambda: mirror_refusal
            await pick("1 0 2")
            await pilot.press("e")
            await pilot.pause(0.2)
            check("a mirroring TUI refuses an edit and names the machine",
                  not geometry.session.edits and mirror_refusal in seen
                  and not isinstance(app.screen, ValuePrompt),
                  f"{geometry.session.edits} {seen!r} {app.screen!r}")
            del app.drafts_refused

            # #120: another job drops the pending edit with the same notice.
            await pick("1 0 2")
            await pilot.press("e")
            await pilot.press("enter")
            await pilot.pause(0.2)
            had = bool(geometry.session.edits)
            wait = _time.monotonic() + 5
            while (not any(j.label == "water2" and j.parsed for j in app.jobs)
                   and _time.monotonic() < wait):
                await pilot.pause(0.05)
            seen.clear()
            app.selected_label = "water2"
            app.update_detail()
            await pilot.pause(0.2)
            check("another job drops the pending edit with today's notice",
                  had and not geometry.session.edits
                  and any(str(message).startswith(
                      "draft discarded: the pane no longer shows the geometry it was made on")
                      for message in seen),
                  f"{had} {geometry.session.edits} {seen!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "water")
            _water_job(root, "water2")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_holds_several_edits():
    print("\nthe pane composes several edits, steps only the newest, keeps them "
          "through picks and groups, and drops them all on a new geometry (#121)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core.geometry import measure
    from orcamon.tui.app import MonitorApp

    async def drive(root, tmp):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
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

            await pick("0 1")
            await type_value("1.1")
            check("one edit's title names its action and the live-edit tail",
                  len(pane.session.edits) == 1
                  and title().endswith(
                      "DRAFT set distance 0-1 to 1.100 Å (was 0.960 Å) · "
                      "+/- step, w write, esc removes newest"),
                  f"{pane.session.edits} {title()!r}")

            pane.set_selection((2,))
            await pilot.pause(0.2)
            check("one edit that is not live keeps no count and no step hint",
                  title().endswith(
                      "DRAFT set distance 0-1 to 1.100 Å (was 0.960 Å) · "
                      "w write, esc removes newest")
                  and "+/- step" not in title(),
                  f"{title()!r}")

            await pick("1 0 2")
            await type_value("120")
            await pick("0 1")
            await type_value("0.9")
            composite = pane.session.atoms
            check("three edits compose into the pane's atoms and title",
                  len(pane.session.edits) == 3
                  and abs(measure(composite, (0, 1))[1] - 0.9) < 1e-9
                  and abs(measure(composite, (1, 0, 2))[1] - 120.0) < 1e-9
                  and title().endswith(
                      "DRAFT 3 edits · newest set distance 0-1 to 0.900 Å "
                      "(was 1.100 Å) · +/- step, w write, esc removes newest"),
                  f"{len(pane.session.edits)} {title()!r}")

            first, second = pane.session.edits[0], pane.session.edits[1]
            await pilot.press("plus")
            await pilot.pause(0.2)
            check("+ steps only the newest edit and leaves the earlier ones alone",
                  len(pane.session.edits) == 3
                  and pane.session.edits[0] is first
                  and pane.session.edits[1] is second
                  and abs(pane.session.edits[-1].target - 0.95) < 1e-9
                  and title().endswith(
                      "DRAFT 3 edits · newest set distance 0-1 to 0.950 Å "
                      "(was 1.100 Å) · +/- step, w write, esc removes newest"),
                  f"{[edit.target for edit in pane.session.edits]} {title()!r}")

            await pick("1 0 2")
            check("an older edit's picks leave the newest not live, and the title "
                  "drops the step hint",
                  pane.session.live_edit is None
                  and title().endswith(
                      "DRAFT 3 edits · newest set distance 0-1 to 0.950 Å "
                      "(was 1.100 Å) · w write, esc removes newest")
                  and "+/- step" not in title(),
                  f"{pane.session.live_edit} {title()!r}")
            zoom = pane.zoom
            await pilot.press("plus")
            await pilot.pause(0.2)
            check("with older picks + zooms the camera and steps nothing",
                  abs(pane.zoom - zoom * 1.2) < 1e-9
                  and abs(pane.session.edits[-1].target - 0.95) < 1e-9,
                  f"{pane.zoom} {zoom} {pane.session.edits[-1].target}")

            pane.set_selection((2,))
            await pilot.pause(0.2)
            zoom = pane.zoom
            await pilot.press("plus")
            await pilot.pause(0.2)
            check("picks that made no edit zoom too",
                  abs(pane.zoom - zoom * 1.2) < 1e-9
                  and len(pane.session.edits) == 3,
                  f"{pane.zoom} {zoom} {pane.session.edits}")

            pane.set_selection((0, 1))
            pane.set_group(frozenset({0, 1}))
            await pilot.pause(0.2)
            check("re-picking and regrouping discard nothing",
                  len(pane.session.edits) == 3, f"{pane.session.edits}")
            pane.focus()
            await pilot.press("g")
            await pilot.pause(0.2)
            check("g moves the picks into the group, clears them and keeps the edits",
                  pane.session.picks == () and len(pane.session.edits) == 3,
                  f"{pane.session.picks} {pane.session.edits}")

            await pick("1 0 2")
            await type_value("100")
            check("re-picking an older edit's atoms and pressing e appends",
                  len(pane.session.edits) == 4
                  and pane.session.edits[-1].picked == (1, 0, 2)
                  and abs(pane.session.edits[-1].target - 100.0) < 1e-9,
                  f"{len(pane.session.edits)} {pane.session.edits[-1].picked}")

            seen.clear()
            app.selected_label = "water2"
            app.update_detail()
            await pilot.pause(0.3)
            check("another geometry drops every edit and names the count",
                  not pane.session.edits
                  and "4 edits discarded: the pane no longer shows the geometry "
                      "they were made on" in seen,
                  f"{pane.session.edits} {seen!r}")

            app.selected_label = "water"
            app.update_detail()
            await pilot.pause(0.3)
            await pick("0 1")
            await type_value("1.0")
            seen.clear()
            app.selected_label = "water2"
            app.update_detail()
            await pilot.pause(0.3)
            check("one edit keeps today's drop notice",
                  not pane.session.edits
                  and "draft discarded: the pane no longer shows the geometry "
                      "it was made on" in seen,
                  f"{pane.session.edits} {seen!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "water")
            _water_job(root, "water2")
            asyncio.run(drive(root, tmp))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_counts_the_composites_new_bonds_in_the_title():
    print("\nthe title counts the new bonds of the composite, not the newest "
          "edit alone (#121)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from test_monitor import SELECT_ATOMS

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and pane.session.job is not None) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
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

            await pick("3 4")
            await type_value("1.2")
            check("one edit that makes a bond counts one new bond",
                  title().endswith(
                      "DRAFT set distance 3-4 to 1.200 Å (was 1.820 Å) · "
                      "1 NEW BOND · +/- step, w write, esc removes newest"),
                  f"{title()!r}")

            await pick("7 8")
            await type_value("1.1")
            check("a second edit with no new bond of its own still shows the "
                  "composite's bond",
                  len(pane.session.edits) == 2
                  and not pane.session.edits[-1].result.new_bonds
                  and title().endswith(
                      "DRAFT 2 edits · newest set distance 7-8 to 1.100 Å "
                      "(was 0.960 Å) · 1 NEW BOND · +/- step, w write, "
                      "esc removes newest"),
                  f"{pane.session.edits[-1].result.new_bonds} {title()!r}")

            pane.set_selection((1,))
            await pilot.pause(0.2)
            check("not live, the title keeps the count and drops the step hint",
                  title().endswith(
                      "DRAFT 2 edits · newest set distance 7-8 to 1.100 Å "
                      "(was 0.960 Å) · 1 NEW BOND · w write, esc removes newest"),
                  f"{title()!r}")

            # The pair an edit sets on purpose is no new bond, whichever count
            # of edits is pending: an unrelated second edit must not add it.
            await pilot.press("escape", "escape")
            await pilot.pause(0.2)
            await pick("1 7")
            await type_value("1.45")
            alone = title()
            await pick("4 5")
            await type_value("1.35")
            check("the pair an edit set is no new bond, with one edit or several",
                  len(pane.session.edits) == 2
                  and "DRAFT set distance 1-7 to 1.450 Å" in alone
                  and "NEW BOND" not in alone and "NEW BOND" not in title(),
                  f"{alone!r} {title()!r}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        sel = root / "sel"
        sel.mkdir(parents=True)
        (sel / "job.inp").write_text(
            "! B97-3c\n* xyz 0 1\n"
            + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in SELECT_ATOMS) + "*\n")
        asyncio.run(drive(root))


def test_the_tui_writes_several_edits_as_one_draft():
    print("\nw writes every pending edit as one draft, whose note names them in "
          "order, with the session's picks and group (#121)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core.geometry import measure, read_xyz
    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and pane.session.job is not None
                       and pane.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)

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

            await pick("0 1")
            await type_value("1.1")
            await pick("1 0 2")
            await type_value("120")
            await pick("0 1")
            await type_value("0.9")
            composite = pane.session.atoms
            pane.set_selection((1, 0, 2))
            pane.set_group(frozenset({0, 1}))
            await pilot.pause(0.2)

            await pilot.press("w")
            await pilot.pause(0.2)
            await pilot.press("enter")
            await pilot.pause(0.2)
            await pilot.press("enter")
            await pilot.pause(0.3)
            text = (root / "water_edit1" / "job.inp").read_text()
            check("the draft's note names all three edits oldest first",
                  text.splitlines()[0] == (
                      "# orcamon draft: water · cycle 2 · "
                      "set distance 0-1 to 1.100 Å (was 0.960 Å) · "
                      "set angle 1-0-2 to 120.0° (was 104.5°) · "
                      "set distance 0-1 to 0.900 Å (was 1.100 Å)"),
                  f"{text.splitlines()[0]!r}")

            atoms = read_xyz(root / "water_edit1" / "job.xyz")
            check("the written geometry is the composite the pane drew",
                  atoms is not None
                  and abs(measure(atoms, (0, 1))[1] - measure(composite, (0, 1))[1]) < 1e-6
                  and abs(measure(atoms, (1, 0, 2))[1] - 120.0) < 1e-6,
                  f"{measure(atoms, (0, 1)) if atoms else None} "
                  f"{measure(atoms, (1, 0, 2)) if atoms else None}")

            deadline = _time.monotonic() + 10
            while (app.selected_label != "water_edit1"
                   or pane.session.job is None
                   or pane.session.job.label != "water_edit1") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            check("the written job is shown with the session's picks and group",
                  app.selected_label == "water_edit1"
                  and pane.session.picks == (1, 0, 2)
                  and pane.session.group == frozenset({0, 1})
                  and not pane.session.edits,
                  f"{app.selected_label} {pane.session.picks} "
                  f"{pane.session.group} {pane.session.edits}")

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


def test_the_tui_refuses_i_and_I_while_edits_are_pending():
    print("\ni and I refuse while edits are pending; focus drops them with the "
          "notice; a bare G change still lets the modes run (#121)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and pane.session.job is not None
                       and pane.session.job.label == "modes_all") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            seen = []
            real = app.notify
            app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]

            async def pick(numbers):
                pane.focus()
                await pilot.press("s")
                for _ in range(5):
                    await pilot.press("backspace")
                await pilot.press(*numbers)
                await pilot.press("enter")
                await pilot.pause(0.2)

            async def enter_value():
                await pilot.press("e")
                await pilot.press("enter")
                await pilot.pause(0.2)

            async def two_edits():
                await pick("1 0 2")
                await enter_value()
                await pick("0 1")
                await enter_value()

            await two_edits()
            pane.focus()
            await pilot.press("i")
            await pilot.pause(0.2)
            check("i refuses while edits are pending, with the notice, unchanged",
                  len(pane.session.edits) == 2
                  and pane.mode_index is None
                  and "w writes them, esc removes them" in seen,
                  f"{pane.session.edits} {pane.mode_index} {seen!r}")

            await pilot.press("I")
            await pilot.pause(0.2)
            check("I refuses the same way",
                  len(pane.session.edits) == 2
                  and pane.mode_index is None
                  and seen.count("w writes them, esc removes them") == 2,
                  f"{pane.session.edits} {pane.mode_index} {seen!r}")

            started = pane.show_mode(5)
            await pilot.pause(0.2)
            check("an agent's focus naming a mode the job has drops the edits "
                  "with the count and then animates",
                  started and pane.mode_index == 5 and not pane.session.edits
                  and "2 edits discarded: the pane no longer shows the geometry "
                      "they were made on" in seen,
                  f"{started} {pane.mode_index} {pane.session.edits} {seen!r}")
            pane.clear_mode()
            await pilot.pause(0.1)

            await two_edits()
            seen.clear()
            missing = pane.show_mode(999)
            await pilot.pause(0.2)
            check("focus naming a mode the job lacks drops nothing",
                  missing is False and len(pane.session.edits) == 2
                  and not any("discarded" in str(message) for message in seen),
                  f"{missing} {pane.session.edits} {seen!r}")

            pane.focus()
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("escape removes one edit, one more removes the last",
                  len(pane.session.edits) == 1, f"{pane.session.edits}")
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("the second escape leaves nothing pending",
                  not pane.session.edits, f"{pane.session.edits}")

            await pilot.press("i")
            await pilot.pause(0.2)
            check("with nothing pending i animates as today",
                  pane.mode_index is not None, f"{pane.mode_index}")
            await pilot.press("escape")
            await pilot.pause(0.2)
            await pilot.press("I")
            await pilot.pause(0.2)
            check("and I animates the real modes",
                  pane.mode_index is not None, f"{pane.mode_index}")
            await pilot.press("escape")
            await pilot.pause(0.2)

            pane.set_selection((2,))
            pane.focus()
            await pilot.press("G")
            await pilot.pause(0.2)
            change = pane.session.qm_change
            check("G alone is not an edit", change is not None and not pane.session.edits,
                  f"{change} {pane.session.edits}")
            await pilot.press("i")
            await pilot.pause(0.2)
            check("i animates with only a G change pending and keeps the change",
                  pane.mode_index is not None
                  and pane.session.qm_change == change,
                  f"{pane.mode_index} {pane.session.qm_change}")
            pane.clear_mode()
            await pilot.pause(0.2)
            await pilot.press("I")
            await pilot.pause(0.2)
            check("I does the same",
                  pane.mode_index is not None
                  and pane.session.qm_change == change,
                  f"{pane.mode_index} {pane.session.qm_change}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _displace_job(root)
            (root / "modes_all" / "job.inp").write_text(
                "! QM/XTB B97-3c\n%qmmm\n  QMAtoms {0:1}\nend\n"
                "* xyz 0 1\nO 0 0 0\nH 1 0 0\nH 0 1 0\n*\n")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_warns_about_a_new_bond():
    print("\na preview that makes a new bond is warned about with today's text "
          "and still drawn and writable (D7)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from test_monitor import SELECT_ATOMS

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and pane.session.job is not None) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            seen = []
            real = app.notify
            app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]

            pane.set_selection((3, 4))
            pane.focus()
            await pilot.press("e")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"1.2")
            await pilot.press("enter")
            await pilot.pause(0.2)
            check("the pane warns about the new bond with today's text and still "
                  "draws the preview",
                  "the edit makes 1 new bond(s): 0-4 1.921 Å; w still writes it" in seen
                  and pane.session.edits
                  and "DRAFT set distance 3-4 to 1.200 Å (was 1.820 Å)" in pane.border_title
                  and "1 NEW BOND" in pane.border_title,
                  f"{seen!r} {pane.border_title!r}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        sel = root / "sel"
        sel.mkdir(parents=True)
        (sel / "job.inp").write_text(
            "! B97-3c\n* xyz 0 1\n"
            + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in SELECT_ATOMS) + "*\n")
        asyncio.run(drive(root))


def test_a_typed_value_lands_on_the_geometry_shown():
    print("\na value typed into e previews the geometry the pane shows at enter (D11)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "water") and _time.monotonic() < deadline:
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
            # not the one the prompt was opened on (D11).
            chart = app.query_one("#chart")
            chart.select_point(cycle=1)
            app.update_detail()
            await pilot.pause(0.2)

            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"110")
            await pilot.press("enter")
            await pilot.pause(0.2)

            check("the typed value previews on the geometry shown at enter (D11)",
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


def test_a_step_computes_the_bonds_once():
    print("\na + on an edit computes the bonds of the geometry it moves exactly once (D12)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import edit
    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            geometry.focus()
            await pilot.press("s")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"1 0 2")
            await pilot.press("enter")
            await pilot.pause(0.2)

            await pilot.press("e")
            await pilot.press("enter")
            await pilot.pause(0.2)

            # The first + warms the caches the second one reuses.
            await pilot.press("plus")
            await pilot.pause(0.3)

            calls = []
            real_bonded_pairs = edit.bonded_pairs
            saved_cache = edit._PAIRS

            def counted(atoms):
                calls.append(atoms)
                return real_bonded_pairs(atoms)

            edit.bonded_pairs = counted
            try:
                await pilot.press("plus")
                await pilot.pause(0.3)
            finally:
                edit.bonded_pairs = real_bonded_pairs
                edit._PAIRS = saved_cache

            check("a second + computes the bonds of the geometry it moves once",
                  len(calls) == 1, f"{len(calls)} calls")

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


def test_the_tui_writes_a_draft_job():
    print("\nthe TUI writes the preview as a draft job with w")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import steer
    from orcamon.core.geometry import measure, read_xyz
    from orcamon.tui.app import MonitorApp, ValuePrompt

    async def drive(root, tmp):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            seen = []
            real = app.notify
            app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]
            title = lambda: geometry.border_title
            doc = lambda: steer.read_json(steer.view_path())

            async def pick(numbers):
                geometry.focus()
                await pilot.press("s")
                for _ in range(5):
                    await pilot.press("backspace")
                await pilot.press(*numbers)
                await pilot.press("enter")
                await pilot.pause(0.2)

            async def until(cond, seconds):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.1)
                return cond()

            # The 110° draft of DE6, check 1.
            await pick("1 0 2")
            await pilot.press("e")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"110")
            await pilot.press("enter")
            await pilot.pause(0.2)

            await pilot.press("w")
            await pilot.pause(0.2)
            prompt = app.screen
            field = prompt.query_one("#value") if isinstance(prompt, ValuePrompt) else None
            check("w opens a prompt pre-filled with the first free draft directory",
                  isinstance(prompt, ValuePrompt)
                  and Path(field.value).expanduser().resolve()
                  == (root / "water_edit1").resolve(),
                  f"{prompt!r} {getattr(field, 'value', None)!r}")

            await pilot.press("enter")
            await pilot.pause(0.2)
            # D7: the second prompt wants the keywords, pre-filled from the
            # source; enter accepts them.
            await pilot.press("enter")
            await pilot.pause(0.2)
            text = (root / "water_edit1" / "job.inp").read_text()
            atoms = read_xyz(root / "water_edit1" / "job.xyz")
            check("enter writes the draft input and geometry, its Provenance line and "
                  "not the source's Note (#115)",
                  text == ("# orcamon draft: water · cycle 2 · set angle 1-0-2 to "
                           "110.0° (was 104.5°)\n"
                           "# orcamon draft: water · cycle 1\n"
                           "! B97-3c Opt Freq PAL4\n"
                           "%maxcore 2000\n* xyzfile 0 1 job.xyz\n")
                  and atoms is not None and len(atoms) == 3
                  and round(measure(atoms, [1, 0, 2])[1], 4) == 110.0,
                  f"{text!r} {atoms}")

            check("the source job's directory is untouched",
                  sorted(os.listdir(root / "water")) == ["job.inp", "job.out"],
                  f"{sorted(os.listdir(root / 'water'))}")

            check("the TUI says what it wrote and how the check went",
                  any(str(message).startswith("draft written: water_edit1 · ")
                      for message in seen),
                  f"{seen!r}")

            check("the TUI shows the draft it wrote, with the same atoms picked",
                  await until(lambda: app.selected_label == "water_edit1"
                              and geometry.session.picks == (1, 0, 2)
                              and not geometry.session.edits
                              and "angle 1-0-2: 110.0°" in title(), 10),
                  f"{app.selected_label} {geometry.session.picks} {geometry.session.edits} {title()!r}")

            await pilot.press("b")
            await pilot.pause(0.4)
            check("b returns to the job the draft was made from, atoms kept",
                  app.selected_label == "water" and geometry.session.picks == (1, 0, 2),
                  f"{app.selected_label} {geometry.session.picks} {title()!r}")

            check("the TUI's own draft never answers as an agent's focus",
                  (doc() or {}).get("focus") is None,
                  f"{(doc() or {}).get('focus')!r}")

            await pilot.press("w")
            await pilot.pause(0.2)
            check("w with nothing previewed says how to make one",
                  "nothing to write: e, t or G makes a change first" in seen
                  and not isinstance(app.screen, ValuePrompt),
                  f"{seen!r} {app.screen!r}")

            await pilot.press("e")
            await pilot.press("enter")
            await pilot.pause(0.2)
            await pilot.press("plus")
            await pilot.pause(0.2)
            await pilot.press("w")
            await pilot.pause(0.2)
            app.screen.query_one("#value").value = str(root / "water_edit1")
            await pilot.press("enter")
            await pilot.pause(0.2)
            check("a draft never goes into an existing directory, and the preview stays",
                  any("exists: a draft never goes into an existing directory" in str(message)
                      for message in seen) and geometry.session.edits,
                  f"{seen!r} {geometry.session.edits!r}")

            await pilot.press("w")
            await pilot.pause(0.2)
            app.screen.query_one("#value").value = str(Path(tmp) / "outside")
            await pilot.press("enter")
            await pilot.pause(0.2)
            check("a path outside the TUI's root is refused and not made",
                  any("is outside the TUI's root" in str(message) for message in seen)
                  and not (Path(tmp) / "outside").exists(),
                  f"{seen!r} {(Path(tmp) / 'outside').exists()}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "water")
            # #115: the source carries a Note and a Provenance line; the
            # draft must keep the one and drop the other.
            source = root / "water" / "job.inp"
            source.write_text("# what the water optimisation is for\n"
                              "# orcamon draft: water · cycle 1\n" + source.read_text())
            asyncio.run(drive(root, tmp))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_drops_a_scans_block():
    print("\nthe TUI's w writes a scan job's draft without its Scan block (D18)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "scan") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            geometry.focus()
            await pilot.press("s")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"1 0 2")
            await pilot.press("enter")
            await pilot.pause(0.2)
            await pilot.press("e")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"110")
            await pilot.press("enter")
            await pilot.pause(0.2)
            await pilot.press("w")
            await pilot.pause(0.2)
            await pilot.press("enter")  # the pre-filled draft directory
            await pilot.pause(0.2)
            await pilot.press("enter")  # the pre-filled keywords
            await pilot.pause(0.3)

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            d = root / "scan"
            d.mkdir()
            (d / "job.inp").write_text(
                "! XTB Opt\n%geom\n  Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\n"
                "  MaxIter 200\nend\n* xyz 0 1\n"
                "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
            (d / "job.out").write_text(
                _scan([(1.0, -80.000), (1.5, -79.990), (2.0, -79.995)]))
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved
        written = (root / "scan_edit1" / "job.inp").read_text()
        check("the TUI's own draft scans only when a --scan-* asked, like the CLI",
              not any(line.strip().startswith("Scan") for line in written.splitlines())
              and any(line.strip() == "MaxIter 200" for line in written.splitlines()),
              f"{written!r}")


def test_w_asks_for_the_keywords():
    print("\nw asks for the draft's keywords, pre-filled from the source (D7)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp, ValuePrompt

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            geometry.focus()
            await pilot.press("s")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"1 0 2")
            await pilot.press("enter")
            await pilot.pause(0.2)
            await pilot.press("e")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"110")
            await pilot.press("enter")
            await pilot.pause(0.2)

            await pilot.press("w")
            await pilot.pause(0.2)
            await pilot.press("enter")
            await pilot.pause(0.2)
            prompt = app.screen
            field = prompt.query_one("#value") if isinstance(prompt, ValuePrompt) else None
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("after the directory, w asks for the keywords from the source; "
                  "escape writes nothing and keeps the preview",
                  isinstance(prompt, ValuePrompt)
                  and getattr(field, "value", None) == "! B97-3c Opt Freq PAL4"
                  and not isinstance(app.screen, ValuePrompt)
                  and not (root / "water_edit1").exists()
                  and geometry.session.edits,
                  f"{prompt!r} {getattr(field, 'value', None)!r} {app.screen!r} "
                  f"{(root / 'water_edit1').exists()} {geometry.session.edits}")

            await pilot.press("w")
            await pilot.pause(0.2)
            await pilot.press("enter")
            await pilot.pause(0.2)
            app.screen.query_one("#value").value = "! B97-3c OptTS Freq"
            await pilot.press("enter")
            await pilot.pause(0.2)
            text = (root / "water_edit1" / "job.inp").read_text()
            check("the keywords line replaces the source's ! lines in the written input",
                  text == ("# orcamon draft: water · cycle 2 · set angle 1-0-2 to "
                           "110.0° (was 104.5°)\n! B97-3c OptTS Freq\n"
                           "%maxcore 2000\n* xyzfile 0 1 job.xyz\n"),
                  repr(text))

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


def test_the_tui_tells_the_agent_what_it_shows():
    print("\nthe TUI publishes what it shows, and orcamon view reads it")
    import asyncio
    import shlex
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import steer
    from orcamon.tui.app import MonitorApp

    def view():
        return steer.read_json(steer.view_path())

    async def drive(root, file):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "water") and _time.monotonic() < deadline:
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
                  and document.get("as_xyz") == shlex.join(["orcamon", "geom", file]),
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
                  and document.get("as_xyz") == shlex.join(["orcamon", "geom", file,
                                                            "--cycle", "1"]),
                  f"{document}")

            code, out, err = _orcamon(["view"])
            lines = out.strip().split("\n")
            check("`orcamon view` prints the job, geometry, picked atoms and the geom command",
                  code == 0 and lines and lines[0].startswith(f"TUI pid {os.getpid()} on ")
                  and "job        water" in lines
                  and "geometry   cycle 1 (scrubbed)" in lines
                  and "selection  angle 1-0-2: 104.5°" in lines
                  and lines[-1] == "as XYZ     " + shlex.join(["orcamon", "geom", file,
                                                               "--cycle", "1"]),
                  f"{code} {out!r} {err!r}")

            code, doc, err = _json(["view"])
            check("`orcamon view --json` is a new document with the view and its age",
                  code == 0 and doc is not None and doc.get("schema") == 1
                  and doc.get("job", {}).get("label") == "water" and "age_s" in doc,
                  f"{code} {doc} {err}")

    proc = subprocess.Popen([sys.executable, "-c", "pass"])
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
            code, out, err = _orcamon(["view"])
            check("a TUI that exits removes its file, and view then exits 2",
                  steer.view_path().exists() is False and code == 2
                  and "no orcamon TUI is running" in err,
                  f"{steer.view_path().exists()} {code} {out!r} {err!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_publishes_its_scan_cost():
    print("\nthe TUI publishes how long its scan pass and each job took")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import steer
    from orcamon.tui.app import MonitorApp

    def scan_doc():
        return steer.read_json(steer.scan_path())

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            deadline = _time.monotonic() + 5
            doc = None
            while _time.monotonic() < deadline:
                doc = scan_doc()
                if (doc is not None and doc.get("full")
                        and all(job.parsed for job in app.jobs)):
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

    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    dead = proc.pid
    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            for name, tail in (("run", ""), ("done", _DONE + "\n")):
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


def test_view_names_the_geometry_its_numbers_belong_to():
    print("\nview names the geometry its atom numbers belong to, in full")
    import tempfile
    import time as _time

    from orcamon.core import steer

    file = "/r/irc/job.inp"
    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            base = {
                "schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                "root": "/r", "updated_unix_s": _time.time(),
                "job": {"label": "irc", "file": file},
                "geometry": {"shown": "IRC TS", "following": True,
                             "args": ["--point", "0"]},
                "atoms_shown": 137, "mode": None,
                "selection": [133, 134, 135],
                "selection_atoms": [{"atom": 133, "element": "O"},
                                    {"atom": 134, "element": "O"},
                                    {"atom": 135, "element": "H"}],
                "measurement": {"kind": "angle", "value": 98.1764, "unit": "degree"},
                "as_measure": f"orcamon measure {file} 133 134 135 --point 0",
                "as_xyz": f"orcamon geom {file} --point 0",
                "focus": None,
            }

            def view():
                code, out, err = _orcamon(["view"])
                return code, out.strip().split("\n"), err

            steer.write_json(steer.view_path(), base)
            code, lines, err = view()
            check("view names the geometry and says the pane follows the job",
                  code == 0 and "geometry   IRC TS (following the job)" in lines,
                  f"{code} {lines} {err!r}")

            check("view carries the atom count of the geometry it names",
                  "atoms      137 in this geometry" in lines, f"{lines}")

            picked = "selection  angle 133-134-135: 98.2°"
            check("view prints the picked atoms' elements right under the measurement",
                  picked in lines and lines[lines.index(picked) + 1] == "elements   O-O-H",
                  f"{lines}")

            check("view hands over both ready commands, measure above XYZ",
                  lines[-2] == f"as measure orcamon measure {file} 133 134 135 --point 0"
                  and lines[-1] == f"as XYZ     orcamon geom {file} --point 0",
                  f"{lines}")

            base["geometry"] = {**base["geometry"], "following": False}
            steer.write_json(steer.view_path(), base)
            code, lines, err = view()
            check("a scrubbed pane says scrubbed, not following",
                  code == 0 and "geometry   IRC TS (scrubbed)" in lines,
                  f"{code} {lines} {err!r}")

            older = {k: v for k, v in base.items()
                     if k not in ("atoms_shown", "selection_atoms", "as_measure")}
            steer.write_json(steer.view_path(), older)
            code, lines, err = view()
            check("an older TUI's document prints exactly as before",
                  code == 0
                  and not any(line.startswith(("atoms ", "elements ", "as measure"))
                              for line in lines)
                  and lines[-1] == f"as XYZ     orcamon geom {file} --point 0",
                  f"{code} {lines} {err!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_view_hands_over_an_edit():
    print("\nview hands over an edit command and names a pick that is not editable")
    import tempfile
    import time as _time

    from orcamon.core import steer

    file = "/r/w/job.inp"
    note = ("the angle 0-1-2 is not a bond angle: 1 is not bonded to 2 (1.52 Å); "
            "the bond angle of these atoms is 1-0-2, now 104.5°")
    action = "set angle 1-0-2 to 110.0° (was 104.5°)"
    as_edit = f"orcamon edit {file} --set-angle 1 0 2 VALUE --draft DIR"
    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            base = {
                "schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                "root": "/r", "updated_unix_s": _time.time(),
                "job": {"label": "w", "file": file},
                "geometry": {"shown": "cycle 2", "following": True, "args": []},
                "atoms_shown": 3, "mode": None,
                "selection": [1, 0, 2],
                "selection_atoms": [{"atom": 1, "element": "H"},
                                    {"atom": 0, "element": "O"},
                                    {"atom": 2, "element": "H"}],
                "measurement": {"kind": "angle", "value": 104.4703, "unit": "degree"},
                "as_measure": f"orcamon measure {file} 1 0 2",
                "as_xyz": f"orcamon geom {file}",
                "selection_note": note,
                "draft": {"action": action},
                "as_edit": as_edit,
                "focus": None,
            }

            def view():
                code, out, err = _orcamon(["view"])
                return code, out.strip().split("\n"), err

            steer.write_json(steer.view_path(), base)
            code, lines, err = view()
            check("view prints the note, the unwritten draft and the edit command "
                  "above the ready measure command",
                  code == 0 and lines[-5:] == [
                      f"note       {note}",
                      f"draft      {action}, in the TUI, not written",
                      f"as edit    {as_edit}",
                      f"as measure orcamon measure {file} 1 0 2",
                      f"as XYZ     orcamon geom {file}",
                  ],
                  f"{code} {lines} {err!r}")

            older = {k: v for k, v in base.items()
                     if k not in ("selection_note", "draft", "as_edit")}
            steer.write_json(steer.view_path(), older)
            code, lines, err = view()
            check("a document without the three keys prints none of the three rows",
                  code == 0
                  and not any(line.startswith(("note", "draft", "as edit"))
                              for line in lines),
                  f"{code} {lines} {err!r}")

            steer.write_json(steer.view_path(), base)
            code, doc, err = _json(["view"])
            check("view --json carries the note, the draft and the edit command",
                  code == 0 and doc["selection_note"] == note
                  and doc["draft"] == {"action": action} and doc["as_edit"] == as_edit,
                  f"{code} {doc} {err!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_view_prints_an_older_documents_draft_as_before():
    """A document from before #124 has `draft: {action}` and no `actions`;
    this passes on master too, pinning what the ticket leaves unchanged."""
    print("\nview prints an older document's one draft action exactly as before")
    import tempfile
    import time as _time

    from orcamon.core import steer

    action = "set angle 1-0-2 to 110.0° (was 104.5°)"
    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            base = {
                "schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                "root": "/r", "updated_unix_s": _time.time(),
                "job": {"label": "w", "file": "/r/w/job.inp"},
                "geometry": {"shown": "latest", "following": True, "args": []},
                "selection": [], "group": [],
                "draft": {"action": action}, "focus": None,
            }
            steer.write_json(steer.view_path(), base)
            code, out, err = _orcamon(["view"])
            check("the older draft prints today's one-action line",
                  code == 0
                  and f"draft      {action}, in the TUI, not written"
                  in out.strip().split("\n"),
                  f"{code} {out!r} {err!r}")
            code, doc, err = _json(["view"])
            check("view --json passes the older draft through unchanged",
                  code == 0 and doc["draft"] == {"action": action},
                  f"{code} {doc} {err!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_view_shows_a_pending_qm_change():
    print("\nview shows the pending QM change and the derive command that writes it (D8)")
    import asyncio
    import shlex
    import tempfile
    import time as _time
    from pathlib import Path

    from test_monitor import SELECT_ATOMS

    from orcamon.core import steer
    from orcamon.tui.app import MonitorApp

    file = "/r/w/job.inp"
    atoms_text = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in SELECT_ATOMS)

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while (not (app.jobs and all(j.parsed for j in app.jobs))
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            qmx_job = next(j for j in app.jobs if j.label == "qmx")
            app._select_label(qmx_job.label)
            deadline = _time.monotonic() + 3
            while pane.session.job is not qmx_job and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            pane.set_group(frozenset({7, 8, 9}))
            pane.focus()
            await pilot.press("G")
            await pilot.pause(0.2)
            doc = steer.read_json(steer.view_path()) or {}
            check("the TUI publishes the pending QM change and the derive command",
                  doc.get("qm_change") == {"before": [0, 1, 2, 3],
                                           "after": [0, 1, 2, 3, 7, 8, 9]}
                  and doc.get("as_derive")
                  == shlex.join(["orcamon", "derive",
                                 str((root / "qmx" / "job.inp").resolve()),
                                 "--qm-atoms", "0:3,7:9", "--draft", "DIR"]),
                  f"{doc}")
            await pilot.press("escape")
            await pilot.pause(0.2)
            doc = steer.read_json(steer.view_path()) or {}
            check("escape drops the pending change from the published view",
                  doc.get("qm_change") is None and doc.get("as_derive") is None,
                  f"{doc}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            base = {
                "schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                "root": "/r", "updated_unix_s": _time.time(),
                "job": {"label": "w", "file": file},
                "geometry": {"shown": "cycle 2", "following": True, "args": []},
                "atoms_shown": 10, "mode": None,
                "selection": [], "selection_atoms": [], "measurement": None,
                "as_xyz": f"orcamon geom {file}",
                "qm_change": {"before": [0, 1, 2, 3],
                              "after": [0, 1, 2, 3, 7, 8, 9]},
                "as_derive": f"orcamon derive {file} --qm-atoms 0:3,7:9 --draft DIR",
                "focus": None,
            }

            def view():
                code, out, err = _orcamon(["view"])
                return code, out.strip().split("\n"), err

            steer.write_json(steer.view_path(), base)
            code, lines, err = view()
            check("view prints the pending QM region and the derive command "
                  "that writes it, above as XYZ",
                  code == 0 and lines[-3:] == [
                      "QM region  4 -> 7 atoms {0:3 7:9}, in the TUI, not written",
                      f"as derive  orcamon derive {file} --qm-atoms 0:3,7:9 --draft DIR",
                      f"as XYZ     orcamon geom {file}",
                  ],
                  f"{code} {lines} {err!r}")

            older = {k: v for k, v in base.items()
                     if k not in ("qm_change", "as_derive")}
            steer.write_json(steer.view_path(), older)
            code, lines, err = view()
            check("a document without the two keys prints neither row",
                  code == 0
                  and not any(line.startswith(("QM region", "as derive"))
                              for line in lines),
                  f"{code} {lines} {err!r}")

            root = Path(tmp) / "tree"
            root.mkdir()
            qmx = root / "qmx"
            qmx.mkdir(parents=True)
            (qmx / "job.inp").write_text(
                "! QM/XTB B97-3c\n%qmmm\n  QMAtoms {0:3} end\n  Charge_Total 0\n"
                "  Mult_Total 1\nend\n* xyz 0 1\n" + atoms_text + "*\n")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_publishes_the_numbering_it_shows():
    print("\nthe TUI publishes the numbering it shows, beside the geometry")
    import asyncio
    import shlex
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import steer
    from orcamon.tui.app import MonitorApp

    async def drive(root, file):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "water") and _time.monotonic() < deadline:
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
                      {"atom": 1, "element": "H"}, {"atom": 0, "element": "O"},
                      {"atom": 2, "element": "H"}],
                  f"{doc()}")

            check("and a measure command for exactly those atoms on that geometry",
                  (doc() or {}).get("as_measure")
                  == shlex.join(["orcamon", "measure", file, "1", "0", "2"]),
                  f"{doc()}")

            chart = app.query_one("#chart")
            chart.focus()
            await pilot.press("left")
            await pilot.pause(0.2)
            check("scrubbing carries the geometry's own --cycle into the measure command",
                  (doc() or {}).get("as_measure")
                  == shlex.join(["orcamon", "measure", file, "1", "0", "2", "--cycle", "1"]),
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


def test_the_tui_publishes_an_edit_command():
    print("\nthe TUI publishes the edit command for the atoms it shows picked")
    import asyncio
    import shlex
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import steer
    from orcamon.tui.app import MonitorApp

    note = ("the angle 0-1-2 is not a bond angle: 1 is not bonded to 2 (1.52 Å); "
            "the bond angle of these atoms is 1-0-2, now 104.5°")

    async def drive(root, file):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            doc = lambda: steer.read_json(steer.view_path())

            geometry.focus()
            await pilot.press("s")
            await pilot.press(*"1 0 2")
            await pilot.press("enter")
            await pilot.pause(0.2)
            check("the published edit command names the picked angle with VALUE and DIR",
                  (doc() or {}).get("as_edit")
                  == shlex.join(["orcamon", "edit", file, "--set-angle", "1", "0", "2",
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
                  == shlex.join(["orcamon", "edit", file, "--set-distance", "0", "1",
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
                  == shlex.join(["orcamon", "edit", file, "--set-angle", "1", "0", "2",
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


def test_focus_waits_for_the_tui_to_take_it():
    print("\nfocus sends a checked request and waits for the TUI to take it")
    import tempfile
    import threading
    import time as _time
    from pathlib import Path

    from orcamon.core import steer

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as other:
        root = Path(tmp) / "tree"
        root.mkdir()
        _water_job(root, "water")
        cli = lambda *a: _orcamon(["--root", str(root), "--liveness", "mtime", "--no-cache", *a])
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            code, out, err = cli("focus", "water")
            check("with no TUI running focus refuses and says so",
                  code == 2 and "no orcamon TUI is running" in err, f"{code} {out!r} {err!r}")

            fake = {"schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                    "root": str(root.resolve()), "updated_unix_s": _time.time(),
                    "job": None, "geometry": None, "mode": None, "selection": [],
                    "measurement": None, "as_xyz": None, "focus": None}
            taken = []

            def ack(ok, message):
                # A fake TUI: take the request when it appears and publish the
                # answer through the view file, as MonitorApp will.
                def run():
                    deadline = _time.monotonic() + 3
                    while (not steer.focus_path(os.getpid()).exists()
                           and _time.monotonic() < deadline):
                        _time.sleep(0.02)
                    req = steer.take_focus(os.getpid())
                    taken.append(req)
                    fake["focus"] = {"id": req["id"], "ok": ok, "message": message}
                    fake["updated_unix_s"] = _time.time()
                    steer.write_json(steer.view_path(), fake)
                threading.Thread(target=run).start()

            steer.write_json(steer.view_path(), fake)
            ack(True, "showing water (test)")
            code, out, err = cli("focus", "water", "--atoms", "1,0", "--timeout", "3")
            req = taken[0] if taken else None
            check("the TUI takes the checked request and focus reports what it showed",
                  code == 0
                  and f"showing water (test) in the TUI (pid {os.getpid()})" in out
                  and req is not None
                  and req.get("file") == str((root / "water" / "job.inp").resolve())
                  and req.get("atoms") == [1, 0]
                  and req.get("point") is None and req.get("mode") is None,
                  f"{code} {out!r} {err!r} {req!r}")

            ack(False, "nope")
            code, out, err = cli("focus", "water", "--timeout", "3")
            check("a TUI that could not show it exits 2 with its message",
                  code == 2 and "could not show it: nope" in err, f"{code} {out!r} {err!r}")

            code, out, err = cli("focus", "water", "--timeout", "0.3")
            check("a TUI that does not take it times out, exit 4, and it stays queued",
                  code == 4 and "has not taken the request within 0.3 s" in err
                  and steer.focus_path(os.getpid()).exists(),
                  f"{code} {out!r} {err!r}")

            code, out, err = cli("focus", "water", "--timeout", "0")
            check("--timeout 0 queues the request and returns",
                  code == 0 and "queued for the TUI" in out, f"{code} {out!r} {err!r}")

            code, out, err = cli("focus", "water", "--atoms", "0,9")
            bad_atoms = code == 2 and "atom 9 is out of range: the geometry has 3 atoms (0-2)" in err
            code, out, err = cli("focus", "water", "--mode", "3")
            no_freq = code == 2 and "this job has no frequency block" in err
            code, out, err = cli("focus", "water", "--step", "1", "--cycle", "1")
            two_axes = code == 2 and "focus takes one of --point, --step or --cycle" in err
            code, out, err = cli("focus", "water", "--point", "0")
            no_path = (code == 2
                       and "--point needs an IRC, an NEB or a finished CREST ensemble" in err)
            check("the geometry, the atoms and the mode are checked before anything is sent",
                  bad_atoms and no_freq and two_axes and no_path,
                  f"{bad_atoms} {no_freq} {two_axes} {no_path}")

            fake["root"] = str(Path(other).resolve())
            fake["updated_unix_s"] = _time.time()
            steer.write_json(steer.view_path(), fake)
            code, out, err = cli("focus", "water", "--timeout", "0")
            check("a job outside what the TUI watches is refused, not queued",
                  code == 2 and "outside it" in err, f"{code} {out!r} {err!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_takes_the_agents_focus():
    print("\nthe TUI takes the agent's orcamon focus, and b goes back")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import steer
    from orcamon.tui.app import MonitorApp
    from test_monitor import _MODE_FREQS, _MODE_VECTORS, _irc_tree

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            cli = lambda *a: _orcamon(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", *a])
            title = lambda: geometry.border_title

            async def until(cond, seconds):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.1)
                return cond()

            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "irc") and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            code, out, err = cli("focus", "modes_all", "--atoms", "1,0,2",
                                 "--mode", "5", "--timeout", "0")
            check("focus shows the job, its atoms and its mode, and the title measures them",
                  code == 0 and await until(
                      lambda: app.selected_label == "modes_all"
                      and geometry.session.picks == (1, 0, 2)
                      and geometry.mode_index == 5
                      and "mode 5 50.0 cm-1 (real 1/5)" in title()
                      and "angle 1-0-2: 104.5°" in title(), 3),
                  f"{code} {app.selected_label} {geometry.session.picks} "
                  f"{geometry.mode_index} {title()!r} {out!r} {err!r}")

            focus = (steer.read_json(steer.view_path()) or {}).get("focus")
            check("the TUI records the focus it took for the agent to read back",
                  isinstance(focus, dict) and focus.get("ok") is True
                  and focus.get("message") == "showing modes_all",
                  f"{focus}")

            code, out, err = cli("focus", "irc", "--point", "1", "--timeout", "0")
            check("focus on a path point scrubs the chart and the pane follows it",
                  code == 0 and await until(
                      lambda: app.selected_label == "irc"
                      and title().endswith("· IRC forward 0 · -100.001594 Eh · "
                                           "-4.2 kJ/mol from the TS")
                      and (steer.read_json(steer.view_path()) or {}).get(
                          "geometry", {}).get("args") == ["--point", "1"], 3),
                  f"{code} {app.selected_label} {title()!r} {out!r} {err!r}")

            await pilot.press("b")
            await pilot.pause(0.4)
            check("b returns to the job, atoms and mode the agent interrupted",
                  app.selected_label == "modes_all" and geometry.session.picks == (1, 0, 2)
                  and geometry.mode_index == 5,
                  f"{app.selected_label} {geometry.session.picks} {geometry.mode_index} "
                  f"{title()!r}")

            await pilot.press("b")
            await pilot.pause(0.2)
            check("b with nothing left to go back to changes nothing",
                  app.selected_label == "modes_all",
                  f"{app.selected_label} {title()!r}")

            (root / "draft").mkdir()
            (root / "draft" / "job.inp").write_text(
                "! B97-3c Opt\n* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\n"
                "H -0.24 0.93 0.0\n*\n")
            code, out, err = cli("focus", "draft", "--atoms", "0,1", "--timeout", "0")
            check("focus finds a draft input written after the TUI started",
                  code == 0 and await until(
                      lambda: app.selected_label == "draft"
                      and "input geometry" in title()
                      and "distance 0-1: 0.960 Å" in title(), 8),
                  f"{code} {app.selected_label} {title()!r} "
                  f"{[j.label for j in app.jobs]} {out!r} {err!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _irc_tree(root / "irc")
            job_dir = root / "modes_all"
            job_dir.mkdir()
            (job_dir / "job.inp").write_text(_OPT_FREQ)
            (job_dir / "job.out").write_text(
                _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
                + _freqs(_MODE_FREQS) + _normal_modes(_MODE_VECTORS) + _DONE + "\n")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_b_does_not_leave_the_agents_mode_running():
    print("\nb stops a mode the agent started when no mode ran before the focus")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp
    from test_monitor import _MODE_FREQS, _MODE_VECTORS

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            cli = lambda *a: _orcamon(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", *a])
            title = lambda: geometry.border_title

            async def until(cond, seconds):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.1)
                return cond()

            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "modes_all") and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            code, out, err = cli("focus", "modes_all", "--atoms", "1,0", "--mode", "5",
                                 "--timeout", "0")
            check("focus starts the agent's mode 5 on the picked atoms",
                  code == 0 and await until(
                      lambda: geometry.mode_index == 5 and geometry.session.picks == (1, 0), 3),
                  f"{code} {geometry.mode_index} {geometry.session.picks} {out!r} {err!r}")

            await pilot.press("b")
            await pilot.pause(0.4)
            check("b stops the agent's mode: no mode, no selection, no cm-1 in the title",
                  geometry.mode_index is None and geometry.session.picks == ()
                  and "cm-1" not in title(),
                  f"{geometry.mode_index} {geometry.session.picks} {title()!r}")

            geometry.focus()
            await pilot.press("i")
            await pilot.pause(0.2)
            person = geometry.mode_index
            code, out, err = cli("focus", "modes_all", "--mode", "5", "--timeout", "0")
            check("with the person's own mode 3 running, focus starts mode 5",
                  person == 3 and code == 0 and await until(
                      lambda: geometry.mode_index == 5, 3),
                  f"{person} {code} {geometry.mode_index} {out!r} {err!r}")

            await pilot.press("b")
            await pilot.pause(0.4)
            check("b returns to the person's own mode 3, title and all",
                  geometry.mode_index == 3
                  and "mode 3 -150.0 cm-1 (1/1)" in title(),
                  f"{geometry.mode_index} {title()!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            job_dir = root / "modes_all"
            job_dir.mkdir()
            (job_dir / "job.inp").write_text(_OPT_FREQ)
            (job_dir / "job.out").write_text(
                _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
                + _freqs(_MODE_FREQS) + _normal_modes(_MODE_VECTORS) + _DONE + "\n")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_tui_picks_atoms_by_click():
    print("\na click in the geometry pane toggles the atom under it")
    import asyncio
    import math
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core.geometry import pick_atom
    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            title = lambda: geometry.border_title
            while geometry._pick_map is None and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            width, height = geometry.content_size.width, geometry.content_size.height

            def cell(i):
                """A cell where the text pane draws atom `i` itself: one of its
                ring dots, on a centre row, chosen by the pane's own map. The
                old form clicked the atom's projected centre, which the pane
                now gives to a nearer atom drawn over it (D14)."""
                from orcamon.core.geometry import atom_radius
                from orcamon.tui import geometry_text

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
            check("a click on an atom picks it",
                  geometry.session.picks == (2,),
                  f"{geometry.session.picks} {cell(2)} {width}x{height}")

            await click(cell(2))
            check("a second click on the same atom drops it",
                  geometry.session.picks == (), f"{geometry.session.picks}")

            await click(cell(0))
            await click(cell(1))
            check("clicking a second atom adds it, and the title measures the pair",
                  geometry.session.picks == (0, 1) and "distance 0-1: 0.960 Å" in title(),
                  f"{geometry.session.picks} {title()!r}")

            atoms = geometry.session.atoms
            empty = pick_atom(atoms, geometry.view(), geometry._pick_frame(width, height),
                              (width, height), (0, 0))
            await click((0, 0))
            check("a click on nothing leaves the selection alone",
                  empty is None and geometry.session.picks == (0, 1),
                  f"{empty} {geometry.session.picks}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_group_keys_reach_the_session():
    print("\n] [ M and g reach the edit session's walks, the pane shows the "
          "result, and a refusal is notified with today's text (D5, D6)")
    import asyncio
    import math
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            seen = []
            real = app.notify
            app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]
            title = lambda: geometry.border_title
            while geometry._pick_map is None and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            def cell(i):
                """A cell where the text pane draws atom `i` itself (see
                `test_the_tui_picks_atoms_by_click`)."""
                from orcamon.core.geometry import atom_radius
                from orcamon.tui import geometry_text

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

            await click(cell(2), control=True)
            check("a ctrl+click starts the group and leaves the picks alone",
                  geometry.session.group == frozenset({2}) and geometry.session.picks == (),
                  f"{geometry.session.group} {geometry.session.picks}")
            await press("right_square_bracket")
            check("] reaches the walk and the pane draws the grown group",
                  geometry.session.group == frozenset({0, 2}) and "group 2" in title(),
                  f"{geometry.session.group} {title()!r}")

            await press("left_square_bracket")
            check("[ reaches the undo and the pane draws the group it restored",
                  geometry.session.group == frozenset({2}) and "group 1" in title(),
                  f"{geometry.session.group} {title()!r}")

            # The click rules are the widget's own, so only a click can pin
            # them: no session test sees which atom a click names or what
            # ctrl does with it.
            await click(cell(1), control=True)
            check("a ctrl+click adds an atom to the group",
                  geometry.session.group == frozenset({1, 2}), f"{geometry.session.group}")
            await click(cell(1), control=True)
            await click(cell(2), control=True)
            check("a ctrl+click on an atom already in the group takes it out",
                  geometry.session.group == frozenset(), f"{geometry.session.group}")

            await click(cell(1))
            check("a plain click still picks the atom",
                  geometry.session.picks == (1,) and geometry.session.group == frozenset(),
                  f"{geometry.session.picks} {geometry.session.group}")
            await press("M")
            check("M reaches the walk and the pane draws the molecule the picks sit in",
                  geometry.session.group == frozenset({0, 1, 2}) and "group 3" in title(),
                  f"{geometry.session.group} {title()!r}")

            await press("left_square_bracket")
            check("[ undoes M", geometry.session.group == frozenset(),
                  f"{geometry.session.group}")
            await press("M")

            await press("escape")
            await press("escape")
            await click(cell(1))
            await press("g")
            check("g reaches the rule and the pane draws the picks moved into the group",
                  geometry.session.group == frozenset({1}) and geometry.session.picks == ()
                  and "group 1" in title(),
                  f"{geometry.session.group} {geometry.session.picks} {title()!r}")

            await press("escape")
            await press("right_square_bracket")
            check("] with nothing picked is refused with today's text",
                  "pick an atom first (click it), or ctrl+click to start a group" in seen
                  and geometry.session.group == frozenset(),
                  f"{seen!r} {geometry.session.group}")

            await press("g")
            check("g with nothing picked is refused with today's text",
                  "pick atoms first (s, or click them)" in seen,
                  f"{seen!r}")

            await press("M")
            check("M with nothing picked is refused with today's text",
                  seen.count("pick an atom first (click it), or ctrl+click to start a group") == 2
                  and geometry.session.group == frozenset(),
                  f"{seen!r} {geometry.session.group}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_tui_shares_its_group_with_an_agent():
    print("\nthe view hands over the group and its select command; focus --group shows one and b restores the old (D11, D12)")
    import asyncio
    import math
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import steer
    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            cli = lambda *a: _orcamon(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", *a])
            doc = lambda: steer.read_json(steer.view_path()) or {}

            async def until(cond, seconds):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.1)
                return cond()

            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            while geometry._pick_map is None and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            def cell(i):
                """A cell where the text pane draws atom `i` itself (see
                `test_the_tui_picks_atoms_by_click`)."""
                from orcamon.core.geometry import atom_radius
                from orcamon.tui import geometry_text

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

            await click(cell(0), control=True)
            await click(cell(2), control=True)
            check("the view carries the group and the ready select command",
                  await until(lambda: doc().get("group") == [0, 2]
                              and str(doc().get("as_select", "")).startswith("orcamon select ")
                              and str(doc().get("as_select", "")).endswith("--atoms 0,2"), 3),
                  f"{doc()}")

            await press("escape")
            check("with no group and no picks the view is empty and has no select command",
                  await until(lambda: doc().get("group") == []
                              and doc().get("as_select") is None, 3),
                  f"{doc()}")

            await click(cell(1))
            check("with the picks and no group, the select command names the picks",
                  await until(lambda: doc().get("group") == []
                              and str(doc().get("as_select", "")).endswith("--atoms 1"), 3),
                  f"{doc()}")

            await press("escape")
            code, out, err = cli("focus", "water", "--group", "0:1", "--timeout", "0")
            check("focus --group is taken and shows the group in the pane",
                  code == 0 and await until(lambda: geometry.session.group == frozenset({0, 1}), 3),
                  f"{code} {geometry.session.group} {out!r} {err!r}")

            await pilot.press("b")
            await pilot.pause(0.3)
            check("b restores the group the pane held before the focus",
                  geometry.session.group == frozenset() and geometry.session.picks == (),
                  f"{geometry.session.group} {geometry.session.picks} {geometry.border_title!r}")

            await click(cell(0), control=True)
            # The CLI refuses `--group 5` before it queues it, so write the
            # request the CLI would never make and check the pane's own guard.
            steer.write_json(steer.focus_path(os.getpid()), {
                "schema": steer.STEER_SCHEMA, "id": "out-of-range",
                "file": str(geometry.session.job.file), "point": None, "step": None,
                "cycle": None, "mode": None, "atoms": [], "group": [5],
                "requested_unix_s": _time.time(),
            })
            check("a group atom out of range keeps the pane's group and is named in the note",
                  await until(lambda: (doc().get("focus") or {}).get("message")
                              == "showing water; group not shown: an atom is out of range "
                                 "(the geometry has 3 atoms)", 3)
                  and geometry.session.group == frozenset({0}),
                  f"{doc().get('focus')} {geometry.session.group}")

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


def test_the_tui_previews_a_group_move():
    print("\nthe TUI previews a group move with t, + and -, and drops it when the group changes (D4)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from test_monitor import MOVE_ATOMS

    from orcamon.tui.app import MonitorApp, ValuePrompt

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "mv") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            seen = []
            real = app.notify
            app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]

            async def until(cond, seconds):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.1)
                return cond()

            title = lambda: geometry.border_title

            geometry.set_group(frozenset({2, 3, 4}))
            geometry.set_selection((0, 1))
            geometry.focus()
            await pilot.press("t")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press("2")
            await pilot.press("enter")
            await pilot.pause(0.2)
            moved = geometry.session.edits[-1].result.atoms if geometry.session.edits else []
            check("t asks for a distance and previews moving the group away from the picks",
                  geometry.session.edits
                  and geometry.session.edits[-1].group == frozenset({2, 3, 4})
                  and abs(moved[2][1] - 6.0) < 1e-9
                  and "DRAFT move 3 atoms (2:4) +2.00 Å away from 0:1" in title(),
                  f"{geometry.session.edits} {title()!r}")
            check("the preview leaves the job directory alone",
                  sorted(os.listdir(root / "mv")) == ["job.inp"],
                  f"{sorted(os.listdir(root / 'mv'))}")

            # The move distance is Å the group travels, not the picked value
            # `e` sets, so it must not leak into `e`'s prompt (D4).
            await pilot.press("e")
            await pilot.pause(0.2)
            prompt = app.screen
            field = prompt.query_one("#value") if isinstance(prompt, ValuePrompt) else None
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("a group-move draft does not pre-fill e's prompt with the move distance",
                  isinstance(prompt, ValuePrompt)
                  and getattr(field, "value", None) == "1.500"
                  and not isinstance(app.screen, ValuePrompt)
                  and geometry.session.edits,
                  f"{prompt!r} {getattr(field, 'value', None)!r} {geometry.session.edits}")

            await pilot.press("plus")
            await pilot.pause(0.2)
            up = abs(geometry.session.edits[-1].result.atoms[2][1] - 6.25) < 1e-9
            await pilot.press("minus")
            await pilot.press("minus")
            await pilot.pause(0.2)
            down = abs(geometry.session.edits[-1].result.atoms[2][1] - 5.75) < 1e-9
            check("+ and - walk the previewed move by GROUP_MOVE_STEP",
                  up and down, f"{up} {down} {geometry.session.edits[-1].result.atoms[2]}")

            await pilot.press("escape")
            await pilot.pause(0.2)
            check("escape drops the preview and keeps the group and the picks",
                  not geometry.session.edits
                  and geometry.session.group == frozenset({2, 3, 4})
                  and geometry.session.picks == (0, 1),
                  f"{geometry.session.edits} {geometry.session.group} {geometry.session.picks}")

            await pilot.press("w")
            await pilot.pause(0.2)
            check("w with no draft names t among the ways to make one",
                  "nothing to write: e, t or G makes a change first" in seen
                  and not isinstance(app.screen, ValuePrompt),
                  f"{seen!r} {app.screen!r}")

            geometry.set_selection(())
            geometry.focus()
            await pilot.press("t")
            await pilot.pause(0.2)
            check("t with no picks leaves no preview",
                  not geometry.session.edits, f"{geometry.session.edits}")

            geometry.set_selection((0, 1))
            await pilot.press("t")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press("1")
            await pilot.press("enter")
            await pilot.pause(0.2)
            had = bool(geometry.session.edits)
            geometry.set_group(frozenset({2, 3}))
            await pilot.pause(0.2)
            check("a new group keeps the preview and only stops it being live",
                  had and len(geometry.session.edits) == 1
                  and geometry.session.live_edit is None,
                  f"{had} {geometry.session.edits} {geometry.session.live_edit}")

            # D4: a step from 0.25 Å by - would land on 0 Å, which a move
            # refuses, so the step goes over zero to -0.25 and back.
            geometry.set_group(frozenset({2, 3, 4}))
            geometry.set_selection((0, 1))
            geometry.focus()
            await pilot.press("t")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"0.25")
            await pilot.press("enter")
            await pilot.pause(0.2)
            await pilot.press("minus")
            await pilot.pause(0.2)
            over = (geometry.session.edits
                    and abs(geometry.session.edits[-1].target + 0.25) < 1e-9
                    and abs(geometry.session.edits[-1].result.atoms[2][1] - 3.75) < 1e-9)
            await pilot.press("plus")
            await pilot.pause(0.2)
            back = (geometry.session.edits
                    and abs(geometry.session.edits[-1].target - 0.25) < 1e-9
                    and abs(geometry.session.edits[-1].result.atoms[2][1] - 4.25) < 1e-9)
            check("- and + step the preview over a zero move: 0.25 to -0.25 and back",
                  over and back, f"{over} {back} {geometry.session.edits}")

            # D5: writing that move draft shows it with the group that moved.
            await pilot.press("w")
            await pilot.pause(0.2)
            await pilot.press("enter")
            await pilot.pause(0.2)
            await pilot.press("enter")
            await pilot.pause(0.2)
            check("a move draft written with w is shown with the group that moved",
                  await until(lambda: app.selected_label == "mv_edit1"
                              and geometry.session.group == frozenset({2, 3, 4})
                              and not geometry.session.edits, 10),
                  f"{app.selected_label} {geometry.session.group} {geometry.session.edits} {seen!r}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        mv = root / "mv"
        mv.mkdir(parents=True)
        (mv / "job.inp").write_text(
            "! B97-3c\n* xyz 0 1\n"
            + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in MOVE_ATOMS) + "*\n")
        asyncio.run(drive(root))


def test_g_moves_atoms_between_the_layers():
    print("\nG toggles the group or the picks between the QM region and the environment (D5-D7)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from test_monitor import SELECT_ATOMS

    from orcamon.tui import geometry_render, geometry_text
    from orcamon.tui.app import MonitorApp, ValuePrompt

    atoms_text = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in SELECT_ATOMS)

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            qmx_job = next(j for j in app.jobs if j.label == "qmx")
            app._select_label(qmx_job.label)
            deadline = _time.monotonic() + 3
            while pane.session.job is not qmx_job and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            seen = []
            real = app.notify
            app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]
            title = lambda: pane.border_title

            async def press(key):
                pane.focus()
                await pilot.press(key)
                await pilot.pause(0.2)

            await press("w")
            check("w with nothing previewed and no pending change says how to make one",
                  "nothing to write: e, t or G makes a change first" in seen
                  and not isinstance(app.screen, ValuePrompt),
                  f"{seen!r} {app.screen!r}")

            pane.set_group(frozenset({7, 8, 9}))
            await press("G")
            check("G puts the group into the QM region and names the change in the title",
                  pane.session.qm_change == (frozenset({0, 1, 2, 3}),
                                        frozenset({0, 1, 2, 3, 7, 8, 9}))
                  and pane.session.qm_region(pane.session.job) == {0, 1, 2, 3, 7, 8, 9}
                  and "QM 4 → 7 · w writes · esc drops" in title(),
                  f"{pane.session.qm_change} {pane.session.qm_region(pane.session.job)} {title()!r}")

            await press("G")
            check("G again takes the group back out and drops the pending change",
                  pane.session.qm_change is None, f"{pane.session.qm_change} {title()!r}")

            pane.set_group(frozenset())
            pane.set_selection((3,))
            await press("G")
            check("G takes the picks out of the region when they are all in it",
                  pane.session.qm_change == (frozenset({0, 1, 2, 3}),
                                        frozenset({0, 1, 2})),
                  f"{pane.session.qm_change}")

            await press("escape")
            check("escape drops the pending change and keeps the picks",
                  pane.session.qm_change is None and pane.session.picks == (3,),
                  f"{pane.session.qm_change} {pane.session.picks}")

            pane.set_selection((0, 1, 2, 3))
            await press("G")
            check("G refuses to leave the QM region empty and changes nothing",
                  "the QM region would be empty" in seen
                  and pane.session.qm_change is None,
                  f"{seen!r} {pane.session.qm_change}")

            pane.set_selection(())
            pane.set_group(frozenset({7, 8, 9}))
            await press("G")
            # SP3: with the group and the picks cleared, the picture itself
            # must show the pending layer change -- not only the title.
            width, height = pane.content_size.width, pane.content_size.height
            atoms = pane.session.atoms_for(pane.session.job, pane.session.point)
            pane.set_group(frozenset())
            pane.set_selection(())
            drawn = pane.render()
            changed = geometry_text.render(atoms, width, height, pane.view(),
                                           {0, 1, 2, 3, 7, 8, 9},
                                           pane._bonds_for(atoms))
            unchanged = geometry_text.render(atoms, width, height, pane.view(),
                                             {0, 1, 2, 3},
                                             pane._bonds_for(atoms))
            check("G's pending layer change reaches the text renderer",
                  drawn == changed and drawn != unchanged,
                  f"{drawn == changed} {drawn != unchanged} {pane.session.qm_change}")
            await press("w")
            await pilot.pause(0.2)
            prompt = app.screen
            field = prompt.query_one("#value") if isinstance(prompt, ValuePrompt) else None
            if field is not None:
                field.value = str(root / "qmx_qm")
            await pilot.press("enter")
            await pilot.pause(0.2)
            # The keywords prompt is pre-filled from the source; enter accepts
            # it and writes the draft.
            await pilot.press("enter")
            await pilot.pause(0.2)
            written = root / "qmx_qm" / "job.inp"
            text = written.read_text() if written.is_file() else "no input"
            check("w writes the pending QM change as a draft with the new QMAtoms",
                  written.is_file() and "QMAtoms {0:3 7:9}" in text, text)
            check("the draft's QM boundary finding is notified as a warning",
                  any("the QM boundary cuts 3 C-4 S" in message for message in seen),
                  f"{seen!r}")
            check("w clears the pending QM change",
                  pane.session.qm_change is None, f"{pane.session.qm_change}")

            # The written draft is shown; let the focus finish before moving
            # to the water job, so its pending request cannot steal the pane.
            deadline = _time.monotonic() + 5
            while (app.selected_label != "qmx_qm" or pane.session.job is None
                   or pane.session.job.label != "qmx_qm") and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            app._select_label("water")
            deadline = _time.monotonic() + 3
            while (pane.session.job is None or pane.session.job.label != "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            pane.set_selection((0,))
            await press("G")
            check("G on an input without a QMAtoms list refuses and changes nothing",
                  "this input has no QMAtoms list: G changes the QM region of a "
                  "multilayer job" in seen
                  and pane.session.qm_change is None,
                  f"{seen!r} {pane.session.qm_change}")

            check("G wrote nothing into qmx",
                  sorted(os.listdir(root / "qmx")) == ["job.inp"],
                  f"{sorted(os.listdir(root / 'qmx'))}")

    async def drive_pixels(root):
        # The same job through the pixel renderer (SP3): the module's render
        # call is the only place the pane hands the QM split to kitty.
        app = MonitorApp(root, liveness="mtime", graphics="kitty", notify_mode="off")
        recorded = []
        real_render = geometry_render.render

        def recording(*args, **kwargs):
            recorded.append(kwargs.get("qm_atom_indices"))
            return real_render(*args, **kwargs)

        geometry_render.render = recording
        try:
            async with app.run_test(size=(180, 50)) as pilot:
                pane = app.query_one("#geometry")
                deadline = _time.monotonic() + 5
                while not (app.jobs and all(j.parsed for j in app.jobs)) and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                qmx_job = next(j for j in app.jobs if j.label == "qmx")
                app._select_label(qmx_job.label)
                deadline = _time.monotonic() + 3
                while pane.session.job is not qmx_job and _time.monotonic() < deadline:
                    await pilot.pause(0.05)

                pane.set_group(frozenset({7, 8, 9}))
                pane.focus()
                await pilot.press("G")
                await pilot.pause(0.2)
                # One more redraw after the pending change, then wait for the
                # render workers to go quiet, so no stale frame can land once
                # the check reads the last one.
                pane._input.request()
                frontier = len(recorded)
                deadline = _time.monotonic() + 2
                while _time.monotonic() < deadline:
                    await pilot.pause(0.1)
                    if len(recorded) > frontier:
                        frontier = len(recorded)
                        deadline = _time.monotonic() + 0.5
                check("G's pending layer change reaches the kitty renderer",
                      recorded and recorded[-1] == {0, 1, 2, 3, 7, 8, 9},
                      f"{recorded[-1] if recorded else None}")
        finally:
            geometry_render.render = real_render

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        qmx = root / "qmx"
        qmx.mkdir(parents=True)
        (qmx / "job.inp").write_text(
            "! QM/XTB B97-3c\n%qmmm\n  QMAtoms {0:3} end\n  Charge_Total 0\n"
            "  Mult_Total 1\nend\n* xyz 0 1\n" + atoms_text + "*\n")
        _water_job(root, "water")
        asyncio.run(drive(root))
        asyncio.run(drive_pixels(root))


def test_a_pop_up_is_never_under_the_picture():
    print("\na pop-up hides the pixel image while it is open (D6)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui import kitty
    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="kitty", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            writes = []
            real_write = geometry._write
            geometry._write = lambda data: (writes.append(data), real_write(data))[1]
            delete = kitty.delete(geometry.IMAGE_ID)

            def transmitted(data):
                return "a=T" in data

            def placed(data):
                return "a=p" in data

            async def until(cond, seconds):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: any(transmitted(w) for w in writes), 5)
            geometry.focus()

            before = len(writes)
            await pilot.press("s")
            await pilot.pause(0.2)
            check("s hides the image while the atom prompt is open",
                  geometry._covered is True and delete in writes[before:],
                  f"{geometry._covered} "
                  f"{[w == delete for w in writes[before:]]}")

            before = len(writes)
            app.refresh_all()
            await pilot.pause(1.0)
            added = writes[before:]
            check("with the prompt open a refresh places neither frame nor pixels",
                  not any(transmitted(w) or placed(w) for w in added),
                  f"{[(transmitted(w), placed(w)) for w in added]}")

            before = len(writes)
            await pilot.press("escape")
            check("escape closes the prompt and the full frame comes back",
                  await until(lambda: geometry._covered is False
                              and any(transmitted(w) for w in writes[before:]), 3),
                  f"{geometry._covered} "
                  f"{[transmitted(w) for w in writes[before:]]}")

            geometry.focus()
            await pilot.press("s")
            await pilot.press(*"1 0 2")
            await pilot.press("enter")
            await pilot.pause(0.2)
            await pilot.press("e")
            await pilot.pause(0.2)
            covered = geometry._covered is True
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("the value prompt covers the pane too, and escape uncovers it",
                  covered and geometry._covered is False,
                  f"{covered} {geometry._covered}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_every_popup_shares_one_frame():
    print("\nevery pop-up shares one 96 x 24 frame, and closing it gives the picture back (D2)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui import settings
    from orcamon.tui.app import (
        AtomPrompt, KeysPanel, MonitorApp, ThemePicker, ValuePrompt,
    )

    config = settings.config_dir() / "settings.json"
    previous = config.read_text() if config.exists() else None
    config.unlink(missing_ok=True)

    try:
        async def drive(root):
            app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
            async with app.run_test(size=(180, 50)) as pilot:
                geometry = app.query_one("#geometry")
                deadline = _time.monotonic() + 5
                while not (app.jobs and all(j.parsed for j in app.jobs)
                           and geometry.session.job is not None
                           and geometry.session.job.label == "water") and _time.monotonic() < deadline:
                    await pilot.pause(0.05)

                async def popup(expected, title, label):
                    """Wait for `expected`'s `#popup` to lay out, then check the
                    frame's size and title (D2)."""
                    box = None
                    deadline = _time.monotonic() + 3
                    while _time.monotonic() < deadline:
                        found = app.screen.query("#popup")
                        box = found.first() if found else None
                        if (isinstance(app.screen, expected) and box is not None
                                and box.region.width == 96 and box.region.height == 24
                                and box.border_title == title):
                            break
                        await pilot.pause(0.05)
                    check(label,
                          isinstance(app.screen, expected) and box is not None
                          and (box.region.width, box.region.height) == (96, 24)
                          and box.border_title == title,
                          f"{type(app.screen).__name__} {getattr(box, 'region', None)} "
                          f"{getattr(box, 'border_title', None)!r}")

                geometry.focus()

                await pilot.press("question_mark")
                await popup(KeysPanel, "keys",
                            "? opens the shared 96 x 24 frame titled keys")
                await pilot.press("escape")
                await pilot.pause(0.2)
                check("closing ? clears the overlay count and gives the picture back",
                      app._overlays == 0 and geometry._covered is False,
                      f"{app._overlays} {geometry._covered}")

                await pilot.press("T")
                await popup(ThemePicker, "theme",
                            "T opens the shared 96 x 24 frame titled theme")
                await pilot.press("escape")
                await pilot.pause(0.2)
                check("closing the theme picker with escape gives the picture back",
                      app._overlays == 0 and geometry._covered is False,
                      f"{app._overlays} {geometry._covered}")

                await pilot.press("T")
                await pilot.pause(0.2)
                await pilot.press("down")
                await pilot.pause(0.2)
                await pilot.press("enter")
                await pilot.pause(0.2)
                check("keeping a theme counts the picker out and gives the picture back (D2)",
                      app._overlays == 0 and geometry._covered is False
                      and not isinstance(app.screen, ThemePicker),
                      f"{app._overlays} {geometry._covered} {type(app.screen).__name__}")

                geometry.focus()
                await pilot.press("s")
                await popup(AtomPrompt, "pick atoms",
                            "s opens the shared 96 x 24 frame titled pick atoms")
                await pilot.press("escape")
                await pilot.pause(0.2)
                check("closing the atom prompt gives the picture back",
                      app._overlays == 0 and geometry._covered is False,
                      f"{app._overlays} {geometry._covered}")

                await pilot.press("s")
                for _ in range(5):
                    await pilot.press("backspace")
                await pilot.press(*"1 0 2")
                await pilot.press("enter")
                await pilot.pause(0.2)
                await pilot.press("e")
                await popup(ValuePrompt, "set value",
                            "e opens the shared 96 x 24 frame titled set value")
                await pilot.press("escape")
                await pilot.pause(0.2)
                check("closing the value prompt gives the picture back",
                      app._overlays == 0 and geometry._covered is False,
                      f"{app._overlays} {geometry._covered}")

        async def drive_kitty(root):
            app = MonitorApp(root, liveness="mtime", graphics="kitty", notify_mode="off")
            async with app.run_test(size=(180, 50)) as pilot:
                geometry = app.query_one("#geometry")
                writes = []
                real_write = geometry._write
                geometry._write = lambda data: (writes.append(data), real_write(data))[1]
                deadline = _time.monotonic() + 5
                while not (app.jobs and all(j.parsed for j in app.jobs)
                           and geometry.session.job is not None
                           and geometry.session.job.label == "water"
                           and any("a=T" in w for w in writes)) and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                geometry.focus()

                before = len(writes)
                await pilot.press("T")
                await pilot.pause(0.2)
                await pilot.press("down")
                await pilot.pause(0.2)
                await pilot.press("enter")
                deadline = _time.monotonic() + 5
                while (not any("a=T" in w for w in writes[before:])
                       and _time.monotonic() < deadline):
                    await pilot.pause(0.05)
                added = writes[before:]
                deleted = max((i for i, w in enumerate(added) if "a=d" in w), default=-1)
                transmitted = max((i for i, w in enumerate(added) if "a=T" in w),
                                  default=-1)
                markers = [('d' if 'a=d' in w else 'T' if 'a=T' in w else 'p')
                           for w in added]
                check("after T, down, enter the pane transmits a frame after the delete (D2)",
                      deleted >= 0 and transmitted > deleted,
                      f"{markers}")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _water_job(root, "water")
            asyncio.run(drive(root))
            asyncio.run(drive_kitty(root))
    finally:
        if previous is None:
            config.unlink(missing_ok=True)
        else:
            config.write_text(previous)


def test_escape_backs_out_one_step():
    print("\nescape backs out one step: the newest edit first, then the picks (D1, D4)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import GEOMETRY_BINDINGS, MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            title = lambda: geometry.border_title
            geometry.focus()

            await pilot.press("d")
            await pilot.pause(0.2)
            check("d is no longer a geometry key, and pressing it shows no distances (D4)",
                  not any(key == "d" or action == "toggle_distances"
                          for key, action, _ in GEOMETRY_BINDINGS)
                  and geometry.show_distances is False,
                  f"{GEOMETRY_BINDINGS} {geometry.show_distances}")

            async def pick(numbers):
                geometry.focus()
                await pilot.press("s")
                for _ in range(5):
                    await pilot.press("backspace")
                await pilot.press(*numbers)
                await pilot.press("enter")
                await pilot.pause(0.2)

            await pick("1 0 2")
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("with no edit escape clears the picks and the title (D1)",
                  geometry.session.picks == () and "angle" not in title(),
                  f"{geometry.session.picks} {title()!r}")

            await pick("1 0 2")
            await pilot.press("e")
            await pilot.press("enter")
            await pilot.pause(0.2)
            await pilot.press("plus")
            await pilot.pause(0.2)
            edited = bool(geometry.session.edits)
            await pilot.press("escape")
            await pilot.pause(0.2)
            kept = not geometry.session.edits and geometry.session.picks == (1, 0, 2)
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("escape removes the live edit and keeps the picks, then clears them (D1)",
                  edited and kept and geometry.session.picks == (),
                  f"{edited} {kept} {geometry.session.picks} {title()!r}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_escape_removes_one_edit_and_says_what_remains():
    print("\nescape removes the newest pending edit, one per press; the pane "
          "draws the rest with the picks and group untouched, and the notice "
          "names how many remain (#122)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core.geometry import measure
    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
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


def test_the_tui_lists_the_pending_edits():
    print("\nE lists the pending edits oldest first in a read-only pop-up; escape "
          "closes it and changes nothing; with none pending E says so (#123)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.widgets import Input, Static

    from orcamon.tui.app import KeysPanel, MonitorApp, PendingEditsPanel

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and pane.session.job is not None
                       and pane.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            seen = []
            real = app.notify
            app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]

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

            pane.focus()
            before = list(pane.session.atoms)
            await pilot.press("E")
            await pilot.pause(0.2)
            check("with nothing pending E says so and opens no list",
                  not isinstance(app.screen, PendingEditsPanel)
                  and not pane.session.edits
                  and pane.session.atoms == before
                  and len(seen) == 1 and "no pending edits" in seen[0],
                  f"{type(app.screen).__name__} {seen!r} {pane.session.atoms}")

            await pick("1 0 2")
            await type_value("120")
            await pick("0 1")
            await type_value("1.1")
            await pick("0 2")
            await type_value("1.5")
            edits = list(pane.session.edits)
            composite = pane.session.atoms
            expected = (
                "set angle 1-0-2 to 120.0° (was 104.5°)",
                "set distance 0-1 to 1.100 Å (was 0.960 Å)",
                "set distance 0-2 to 1.500 Å (was 0.960 Å)",
            )
            check("three edits are pending before E lists them",
                  len(edits) == 3, f"{edits}")

            seen.clear()
            pane.focus()
            await pilot.press("E")
            await pilot.pause(0.2)
            panel = app.screen
            rows = [str(widget.content) for widget in panel.query(Static)] \
                if isinstance(panel, PendingEditsPanel) else []
            frame = panel.query_one("#popup") if isinstance(panel, PendingEditsPanel) else None
            check("E opens a read-only list of all three edits, oldest first",
                  isinstance(panel, PendingEditsPanel)
                  and len(rows) == 3
                  and all(action in row for action, row in zip(expected, rows))
                  and all(edit.action in row for edit, row in zip(edits, rows))
                  and len(panel.query(Input)) == 0,
                  f"{type(panel).__name__} {rows!r}")
            moved = [len(edit.result.moved) for edit in edits]
            check("each row says how many atoms its edit moved",
                  len(rows) == 3
                  and all(row.endswith(f" · {n} atom{'s' if n != 1 else ''} moved")
                          for n, row in zip(moved, rows)),
                  f"{moved} {rows!r}")
            check("the list uses the shared frame titled pending edits",
                  frame is not None and frame.border_title == "pending edits",
                  f"{getattr(frame, 'border_title', None)!r}")

            await pilot.press("escape")
            await pilot.pause(0.2)
            check("escape closes the list and leaves the three edits and the drawn "
                  "composite unchanged",
                  not isinstance(app.screen, PendingEditsPanel)
                  and pane.session.edits == edits
                  and pane.session.atoms is composite
                  and not seen,
                  f"{type(app.screen).__name__} {pane.session.edits} {seen!r}")

            await pilot.press("question_mark")
            await pilot.pause(0.2)
            keys = app.screen
            lines = [str(widget.content) for widget in keys.query(Static)]
            check("? lists E among the geometry keys",
                  isinstance(keys, KeysPanel)
                  and any(line.startswith("E ") and "list edits" in line
                          for line in lines),
                  f"{type(keys).__name__} {lines!r}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_view_document_lists_every_pending_edit():
    print("\nthe view document lists every pending edit oldest first, view prints "
          "them all, and the skill says what stays on the job's geometry (#124)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.cli import skill
    from orcamon.core import steer
    from orcamon.core.geometry import measure
    from orcamon.core.report import geometry_shown
    from orcamon.tui.app import MonitorApp

    actions = (
        "set angle 1-0-2 to 120.0° (was 104.5°)",
        "set distance 0-1 to 1.100 Å (was 0.960 Å)",
        "set distance 0-2 to 1.500 Å (was 0.960 Å)",
    )
    published = {}

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and pane.session.job is not None
                       and pane.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)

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

            await pick("1 0 2")
            await type_value("120")
            await pick("0 1")
            await type_value("1.1")
            await pick("0 2")
            await type_value("1.5")
            await pilot.pause(0.2)

            doc = steer.read_json(steer.view_path()) or {}
            draft = doc.get("draft") or {}
            check("three edits publish every action oldest first, the newest as "
                  "action, and no count",
                  draft.get("actions") == list(actions)
                  and len(draft.get("actions") or []) == 3
                  and draft.get("action") == actions[-1]
                  and "count" not in draft,
                  f"{draft}")
            job_atoms = geometry_shown(pane.session.job, pane.session.point)[0]
            picked = tuple(doc.get("selection") or ())
            measurement = doc.get("measurement") or {}
            check("the document's measurement is on the job's own geometry, not "
                  "the composite",
                  len(picked) == 2
                  and abs(measure(job_atoms, picked)[1]
                          - measurement.get("value", -1)) < 1e-3
                  and abs(measure(pane.session.atoms, picked)[1] - 1.5) < 1e-9,
                  f"{picked} {measurement} {measure(job_atoms, picked)} "
                  f"{measure(pane.session.atoms, picked)}")
            published["doc"] = doc

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "water")
            asyncio.run(drive(root))

            doc = published["doc"]
            steer.write_json(steer.view_path(), doc)
            code, out, err = _orcamon(["view"])
            lines = out.strip().split("\n")
            check("view prints the three edits oldest first, with the draft note's "
                  "` · ` separator",
                  code == 0
                  and f"draft      {len(actions)} edits: " + " · ".join(actions)
                      + ", in the TUI, not written" in lines,
                  f"{code} {lines} {err!r}")

            one = {**doc, "draft": {"action": actions[0], "actions": [actions[0]]}}
            steer.write_json(steer.view_path(), one)
            code, out, err = _orcamon(["view"])
            check("one edit prints exactly as it did before",
                  code == 0
                  and f"draft      {actions[0]}, in the TUI, not written"
                  in out.strip().split("\n"),
                  f"{code} {out!r} {err!r}")

            body = skill.body()
            check("the skill says view's draft names every pending edit",
                  "`draft` line naming every pending edit, oldest first" in body,
                  "the draft sentence is missing")
            check("the skill says measure, edit and the note are on the job's own "
                  "geometry while a draft is pending",
                  "`as measure`, `as edit` and the selection `note` are on the "
                  "job's own geometry" in body,
                  "the job-geometry sentence is missing")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_escape_stops_an_animation():
    print("\nescape stops a mode animation or a rocking molecule, keeping the picks (D5)")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)) and _time.monotonic() < deadline:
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
            check("escape stops a mode animation and keeps the picks (D5)",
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
            check("escape stops the rocking and keeps the picks, then clears them (D5)",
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
            + _normal_modes(vectors) + _DONE + "\n")
        asyncio.run(drive(root))


def test_an_animation_sends_interim_frames_and_settles():
    print("\nan animation hands the terminal interim frames while it runs and one "
          "settled frame when it stops (#130)")
    import asyncio
    import io
    import tempfile
    import time as _time
    from pathlib import Path

    from PIL import Image

    from orcamon.tui import kitty
    from orcamon.tui.app import MonitorApp, PREVIEW_SCALE

    # The frames are measured at the pane's transmission boundary: the raw PNG
    # kitty hands to `kitty.transmit`. The budget is the payload observed at
    # this pane size with room for a mode phase, so a running animation that
    # fell back to a settled frame would breach it.
    KITTY_BUDGET = 8 * 1024

    def check_running(label, seq, interim):
        """Every frame handed over while the animation runs is an interim one:
        the saving is that a running animation never sends a full-size frame."""
        check(f"{label}: every frame handed over while it runs is interim",
              bool(seq) and all(size == interim for _, size in seq),
              f"{[size for _, size in seq]}")

    def check_settled(label, seq, full, interim, budget):
        """From the stop to rest: exactly one settled frame, at full size and
        last, every interim frame before it within its payload budget, and the
        settled frame the more expensive one."""
        sizes = [size for _, size in seq]
        payloads = [n for n, _ in seq]
        check(f"{label}: one settled frame at full size closes the run",
              bool(sizes) and sizes[-1] == full and sizes.count(full) == 1
              and all(size == interim for size in sizes[:-1]),
              f"{sizes}")
        interim_bytes = [n for n, size in seq if size == interim]
        check(f"{label}: every interim frame's payload is within its budget",
              all(n <= budget for n in interim_bytes),
              f"{payloads}")
        check(f"{label}: the settled frame carries more than an interim one",
              bool(interim_bytes) and payloads[-1] > max(interim_bytes),
              f"{payloads}")

    def check_ends_settled(label, seq, full, interim, budget):
        """A stop whose change already pushes a full frame of its own (a new
        job selection): the frames must end on the settled one -- an interim
        frame is never left on screen -- and no interim frame exceeds its
        budget."""
        sizes = [size for _, size in seq]
        payloads = [n for n, _ in seq]
        check(f"{label}: the frames end on a settled one, never an interim one",
              bool(sizes) and sizes[-1] == full
              and all(size in (interim, full) for size in sizes),
              f"{sizes}")
        check(f"{label}: every interim frame's payload is within its budget",
              all(n <= budget for n, size in seq if size == interim),
              f"{payloads}")

    async def show_the_mode_job(app, pilot):
        geometry = app.query_one("#geometry")
        deadline = _time.monotonic() + 5
        while not (app.jobs and all(j.parsed for j in app.jobs)
                   and geometry.session.job is not None) and _time.monotonic() < deadline:
            await pilot.pause(0.05)
        mode_job = next(j for j in app.jobs if j.label == "mode_ts")
        app._select_label(mode_job.label)
        deadline = _time.monotonic() + 2
        while geometry.session.job is not mode_job and _time.monotonic() < deadline:
            await pilot.pause(0.05)
        # The selection has an interim-then-settle run of its own; wait for it
        # to finish so the recordings below are the animation's only.
        await pilot.pause(1.0)
        geometry.focus()
        return geometry

    async def drive_kitty(root):
        app = MonitorApp(root, liveness="mtime", graphics="kitty", notify_mode="off")
        frames = []
        real = kitty.transmit

        def recording(png, *args, **kwargs):
            frames.append((len(png), Image.open(io.BytesIO(png)).size))
            return real(png, *args, **kwargs)

        kitty.transmit = recording
        try:
            async with app.run_test(size=(180, 50)) as pilot:
                geometry = await show_the_mode_job(app, pilot)
                # No test asks the terminal for a cell size (see the top of
                # this file), so the pane renders its fallback frame.
                cols, rows = geometry.content_size
                full = (cols * 10, rows * 20)
                interim = (max(1, int(full[0] * PREVIEW_SCALE)),
                           max(1, int(full[1] * PREVIEW_SCALE)))

                n = len(frames)
                await pilot.press("i")
                await pilot.pause(1.0)
                check_running("kitty mode", frames[n:], interim)
                n = len(frames)
                await pilot.press("i")  # past the last imaginary mode: clear_mode
                await pilot.pause(1.0)
                check_settled("kitty mode stopped", frames[n:], full, interim, KITTY_BUDGET)

                n = len(frames)
                await pilot.press("o")
                await pilot.pause(1.0)
                check_running("kitty rocking", frames[n:], interim)
                n = len(frames)
                await pilot.press("o")
                await pilot.pause(1.0)
                check_settled("kitty rocking off", frames[n:], full, interim, KITTY_BUDGET)

                n = len(frames)
                await pilot.press("o")
                await pilot.pause(1.0)
                await pilot.press("escape")
                await pilot.pause(1.0)
                check_settled("kitty rocking escaped", frames[n:], full, interim, KITTY_BUDGET)

                # A new job selection stops a running mode and its own push is
                # the settled frame: the run ends on a full frame, never an
                # interim one left on screen.
                n = len(frames)
                await pilot.press("i")
                await pilot.pause(1.0)
                check_running("kitty mode before a new job", frames[n:], interim)
                n = len(frames)
                app._select_label("water")
                deadline = _time.monotonic() + 2
                while (geometry.session.job is None
                       or geometry.session.job.label != "water") and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                await pilot.pause(1.0)
                check_ends_settled("kitty new job", frames[n:], full, interim, KITTY_BUDGET)

                # The self-heal re-places whatever pixels the terminal holds,
                # so once an animation has stopped the pane must have stored
                # the settled frame: a refresh places it and transmits nothing.
                writes = []
                real_write = geometry._write
                geometry._write = lambda data: (writes.append(data), real_write(data))[1]
                try:
                    n = len(frames)
                    app.refresh_all()
                    deadline = _time.monotonic() + 3.0
                    while not any("a=p" in w for w in writes) and _time.monotonic() < deadline:
                        await pilot.pause(0.1)
                    check("kitty's self-heal re-places the settled frame, not an interim one",
                          any("a=p" in w for w in writes) and len(frames) == n
                          and frames[n - 1][1] == full,
                          f"{len(frames) - n} transmitted, last placed from "
                          f"{frames[n - 1][1] if n else None}")
                finally:
                    geometry._write = real_write
                before_unmount = len(frames)
            check("kitty unmount sends no frame", len(frames) == before_unmount,
                  f"{len(frames) - before_unmount}")
        finally:
            kitty.transmit = real

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        root.mkdir()
        _water_job(root, "water")
        # A job with an imaginary mode, written the way
        # `test_escape_stops_an_animation` writes `mode_ts`.
        mode_dir = root / "mode_ts"
        mode_dir.mkdir()
        (mode_dir / "job.inp").write_text(_OPT_FREQ)
        vectors = {0: [0.1, 0.0, 0.0, 0.0, -0.2, 0.0, 0.0, 0.0, 0.3]}
        vectors.update({i: [0.0] * 9 for i in range(1, 9)})
        (mode_dir / "job.out").write_text(
            _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
            + _freqs([-100.0, 10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0])
            + _normal_modes(vectors) + _DONE + "\n")
        asyncio.run(drive_kitty(root))


def test_the_pixel_pane_draws_at_the_panes_pixel_extent():
    print("\nthe pixel pane renders at its own pixel extent, from the cell size")
    import asyncio
    import base64
    import io
    import re
    import tempfile
    import time as _time
    from pathlib import Path

    from PIL import Image

    from orcamon.tui.app import MonitorApp, PREVIEW_SCALE

    def frames_written(writes):
        """(width, height, first controls) for every `a=T` frame, in order."""
        frames = []
        for data in writes:
            chunks, controls = None, None
            for ctl, payload in re.findall(r"\x1b_G([^;]*);([^\x1b]*)\x1b\\", data):
                if "a=T" in ctl:
                    chunks, controls = [payload], ctl
                elif chunks is not None:
                    chunks.append(payload)
                if chunks is not None and "m=0" in ctl:
                    png = base64.b64decode("".join(chunks))
                    frames.append((*Image.open(io.BytesIO(png)).size, controls))
                    chunks = None
        return frames

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="kitty", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            writes = []
            real_write = geometry._write
            geometry._write = lambda data: (writes.append(data), real_write(data))[1]

            async def until(cond, seconds=5):
                end = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < end:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.parsed for j in app.jobs)
                        and geometry.session.job is not None)
            geometry.focus()
            cols, rows = geometry.content_size
            region = geometry.content_region

            geometry.cell_pixels = lambda: (17, 39)
            geometry._input.request()
            full_size = (cols * 17, rows * 39)
            await until(lambda: geometry._pick_frame(cols, rows) == full_size)
            full = frames_written(writes)[-1]
            check("a full frame's PNG is the content region times a 17x39 cell",
                  full[:2] == full_size, f"{full[:2]} vs {full_size}")
            check("the a=T escape covers the pane's content region in cells",
                  f"c={region.width}" in full[2] and f"r={region.height}" in full[2]
                  and (region.width, region.height) == (cols, rows),
                  f"{full[2]!r} region {region.width}x{region.height}")

            before = len(frames_written(writes))
            await pilot.press("right")
            await until(lambda: len(frames_written(writes)) > before)
            preview = frames_written(writes)[before]
            preview_size = (max(1, int(full_size[0] * PREVIEW_SCALE)),
                            max(1, int(full_size[1] * PREVIEW_SCALE)))
            check("a rotation's first frame is a preview at PREVIEW_SCALE of the pane",
                  preview[:2] == preview_size
                  and f"c={region.width}" in preview[2] and f"r={region.height}" in preview[2],
                  f"{preview} vs {preview_size}")
            await until(lambda: geometry._pick_frame(cols, rows) == full_size)

            geometry.cell_pixels = lambda: None
            fallback_size = (cols * 10, rows * 20)
            geometry._input.request()
            await until(lambda: geometry._pick_frame(cols, rows) == fallback_size)
            fallback = frames_written(writes)[-1]
            check("with no cell size the full frame is cols x rows times a 10x20 cell",
                  fallback[:2] == fallback_size, f"{fallback[:2]} vs {fallback_size}")

            geometry.cell_pixels = lambda: (8, 16)
            before = len(frames_written(writes))
            await pilot.resize_terminal(150, 40)
            new_cols, new_rows = geometry.content_size
            resized_size = (new_cols * 8, new_rows * 16)
            await until(lambda: any(frame[:2] == resized_size
                                    for frame in frames_written(writes)[before:]))
            resized = [frame for frame in frames_written(writes)[before:]
                       if frame[:2] == resized_size][-1]
            check("after a resize the next full frame uses the new cell size",
                  resized[:2] == resized_size
                  and f"c={new_cols}" in resized[2] and f"r={new_rows}" in resized[2],
                  f"{resized[:2]} vs {resized_size}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_a_pixel_pane_picks_the_front_atom():
    print("\na click on a pixel pane picks the atom drawn under it (D5)")
    import asyncio
    import base64
    import io
    import re
    import tempfile
    import time as _time
    from dataclasses import replace
    from pathlib import Path

    from PIL import Image

    from orcamon.core.geometry import pick_atom, screen_positions
    from orcamon.tui import raster
    from orcamon.tui.app import MonitorApp

    def frames_written(writes):
        """(width, height) for every `a=T` frame written, in order."""
        frames = []
        for data in writes:
            chunks = None
            for controls, payload in re.findall(r"\x1b_G([^;]*);([^\x1b]*)\x1b\\", data):
                if "a=T" in controls:
                    chunks = [payload]
                elif chunks is not None:
                    chunks.append(payload)
                if chunks is not None and "m=0" in controls:
                    png = base64.b64decode("".join(chunks))
                    frames.append(Image.open(io.BytesIO(png)).size)
                    chunks = None
        return frames

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="kitty", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            writes = []
            real_write = geometry._write
            geometry._write = lambda data: (writes.append(data), real_write(data))[1]
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "pair") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            geometry.focus()

            def current():
                pick_map = geometry._pick_map
                return (pick_map is not None
                        and pick_map[0] is geometry.session.atoms_for(geometry.session.job, geometry.session.point)
                        and pick_map[1] == replace(geometry.view(), selected=()))

            async def until(cond, seconds=5):
                end = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < end:
                    await pilot.pause(0.05)
                return cond()

            async def round(cells, label):
                """One click pair at an injected cell size (None: the fallback)."""
                geometry.cell_pixels = (lambda: None) if cells is None else (lambda: cells)
                geometry.elev = 0.0
                geometry.azim = 0.0
                geometry._input.request()
                cols, rows = geometry.content_size
                cw, ch = (10, 20) if cells is None else cells
                expected = (cols * cw, rows * ch)
                await until(lambda: geometry._pick_frame(cols, rows) == expected
                            and current())
                W, H = geometry._pick_frame(cols, rows)
                check(f"{label}: _pick_frame is the size of the full frame written",
                      (W, H) == frames_written(writes)[-1] == expected,
                      f"{W}x{H} vs {frames_written(writes)[-1]} vs {expected}")

                atoms = geometry.session.atoms_for(geometry.session.job, geometry.session.point)
                viewed = replace(geometry.view(), selected=())
                positions = screen_positions(atoms, viewed, (W, H))
                # `pilot.click` offsets are to the pane's OUTER region; adding
                # the content region's own offset (the round border) lands the
                # click in a content cell.
                dx = geometry.content_region.x - geometry.region.x
                dy = geometry.content_region.y - geometry.region.y

                async def click(x, y):
                    cell = (int(x / W * cols), int(y / H * rows))
                    await pilot.click("#geometry", offset=(cell[0] + dx, cell[1] + dy))
                    await pilot.pause(0.25)
                    return cell

                # C sits behind O, whose ball covers C's projected centre.
                back_cell = await click(positions[1][0], positions[1][1])
                check(f"{label}: a click where the back atom hides picks the front atom (D5)",
                      geometry.session.picks == (0,)
                      and pick_atom(atoms, viewed, (W, H), (cols, rows), back_cell) == 1,
                      f"{geometry.session.picks} {back_cell}")

                await pilot.press("escape")
                await until(lambda: geometry._pick_frame(cols, rows) == expected)
                _sx, _sy, _depth, scale = raster.project(atoms, viewed, (W, H))
                # 0.8 of O's ball radius to its LEFT: inside the drawn ball,
                # more than PICK_RADIUS_CELLS away from every projected centre.
                edge_x = float(positions[0][0]) - 0.8 * raster.BALL_SCALE * 1.52 * scale
                edge_cell = await click(edge_x, positions[0][1])
                check(f"{label}: a click on a ball's edge still picks it where pick_atom "
                      "misses (D5)",
                      geometry.session.picks == (0,)
                      and pick_atom(atoms, viewed, (W, H), (cols, rows), edge_cell) is None,
                      f"{geometry.session.picks} {edge_cell} {edge_x:.1f}")
                await pilot.press("escape")
                await until(lambda: geometry._pick_frame(cols, rows) == expected)

            await round((17, 39), "injected cell size")
            await round(None, "fallback cell size")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job = root / "pair"
        job.mkdir()
        (job / "job.inp").write_text(
            "! B97-3c\n* xyz 0 1\nO 1.0 0.0 0.0\nC -1.0 0.3 0.0\n*\n")
        asyncio.run(drive(root))


class _StandInTerminal:
    """A stand-in for the terminal in orcamon's tests: the other end of a
    pseudo-terminal the real `orcamon tui` runs on.

    The headless TUI tests replace Textual's driver and input parser, so none
    of them can see how a mouse report is decoded. This one keeps both and
    plays the terminal instead: it answers what the app asks, sends keys and
    mouse reports, and reads the Job the TUI publishes as shown.

    `in_band_resize`: answers the mode 2048 query "supported, currently off"
    and reports its size when the app turns the mode on, and at each resize
    while it is on. Without it the query is never answered, as on a plain
    terminal.
    `reports_unasked`: reports its size when the app starts and at each
    resize, whatever the app asked for.
    `pixel_mouse_left_on`: honours pixel mouse (mode 1016), reporting the
    mouse in pixels while it is on, and starts with it on, as a program that
    died in the same pane leaves it.
    """

    CELL = (9, 20)  # pixels per cell

    @staticmethod
    def available():
        """Whether this platform hands out pseudo-terminals."""
        try:
            import pty

            ends = pty.openpty()
        except (ImportError, OSError):
            return False
        for end in ends:
            os.close(end)
        return True

    def __init__(self, root, cols, rows, *, in_band_resize=False, reports_unasked=False,
                 pixel_mouse_left_on=False):
        import pty

        self._in_band_resize = in_band_resize
        self._reports_unasked = reports_unasked
        self._honours_pixel_mouse = pixel_mouse_left_on
        self._pixel_mouse = pixel_mouse_left_on  # mode 1016, as the terminal holds it
        self._size_reports = False               # mode 2048, likewise
        self._unread = b""
        self._fd, slave = pty.openpty()
        try:
            self._set_size(cols, rows)
            # The child reads this checkout, its own terminal's size, and no
            # driver or switch a person's environment happens to set.
            env = {k: v for k, v in os.environ.items()
                   if not k.startswith("TEXTUAL_") and k not in ("COLUMNS", "LINES")}
            env.update(HERDR_ENV="0", TERM="xterm-256color",
                       PYTHONPATH=os.pathsep.join(
                           [os.path.join(os.path.dirname(HERE), "src"),
                            *filter(None, [os.environ.get("PYTHONPATH")])]))
            self._tui = subprocess.Popen(
                [sys.executable, "-m", "orcamon", "tui", str(root), "--graphics", "text",
                 "--notify", "off", "--liveness", "mtime", "--no-cache"],
                stdin=slave, stdout=slave, stderr=slave, env=env, start_new_session=True)
        except BaseException:
            os.close(self._fd)
            raise
        finally:
            os.close(slave)

    def _set_size(self, cols, rows):
        import fcntl
        import struct
        import termios

        self.cols, self.rows = cols, rows
        fcntl.ioctl(self._fd, termios.TIOCSWINSZ,
                    struct.pack("HHHH", rows, cols, cols * self.CELL[0], rows * self.CELL[1]))

    def _send(self, data):
        os.write(self._fd, data.encode())

    def _report_size(self):
        width, height = self.cols * self.CELL[0], self.rows * self.CELL[1]
        self._send(f"\x1b[48;{self.rows};{self.cols};{height};{width}t")

    def _private_mode(self, mode, request):
        """The app set (`h`), reset (`l`) or queried (`$p`) a private mode."""
        if mode == 1016 and self._honours_pixel_mouse and request != b"$p":
            self._pixel_mouse = request == b"h"
        if mode != 2048:
            return
        if self._reports_unasked and request == b"$p":
            # The app asks once as it starts, with its input already read.
            self._report_size()
        if not self._in_band_resize:
            return
        if request == b"$p":
            self._send(f"\x1b[?2048;{1 if self._size_reports else 2}$y")
        else:
            self._size_reports = request == b"h"
            if self._size_reports:
                self._report_size()

    def listen(self):
        """Read what the app has written, answering as the terminal would,
        until it has been silent for a moment."""
        import re
        import select
        import time

        deadline = time.monotonic() + 0.2
        while time.monotonic() < deadline:
            ready, _, _ = select.select([self._fd], [], [], 0.05)
            if not ready:
                return
            try:
                self._unread += os.read(self._fd, 65536)
            except OSError:  # the app is gone
                return
            end = 0
            for found in re.finditer(rb"\x1b\[\?(\d+)(h|l|\$p)", self._unread):
                self._private_mode(int(found.group(1)), found.group(2))
                end = found.end()
            # A sequence cut in two by the read is finished by the next one.
            self._unread = self._unread[end:][-32:]

    def job(self, other_than=None, timeout=5.0):
        """The Label of the Job the TUI shows, once it is not `other_than`;
        None when it still is at the deadline."""
        import time

        from orcamon.core import steer

        deadline = time.monotonic() + timeout
        while True:
            self.listen()
            shown = (steer.read_json(steer.view_path(self._tui.pid)) or {}).get("job")
            label = shown.get("label") if isinstance(shown, dict) else None
            if label is not None and label != other_than:
                return label
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.05)

    def click(self, col, row):
        """Press and release the left button on a cell, counted from 1."""
        self.listen()
        if self._pixel_mouse:
            # The middle of the cell, in pixels.
            col = (col - 1) * self.CELL[0] + self.CELL[0] // 2
            row = (row - 1) * self.CELL[1] + self.CELL[1] // 2
        self._send(f"\x1b[<0;{col};{row}M\x1b[<0;{col};{row}m")

    def press_down(self):
        self.listen()
        self._send("\x1b[B")

    def resize(self, cols, rows):
        """Change size as a terminal does: the new size is on the device, the
        app is signalled, and a terminal with mode 2048 on reports it too."""
        import signal

        self.listen()
        self._set_size(cols, rows)
        if self._size_reports or self._reports_unasked:
            self._report_size()
        self._tui.send_signal(signal.SIGWINCH)

    def quit(self):
        """Press `q`; the TUI's exit status, or None while it still runs."""
        import time

        self.listen()
        self._send("q")
        deadline = time.monotonic() + 5
        while self._tui.poll() is None and time.monotonic() < deadline:
            self.listen()
        return self._tui.poll()

    def close(self):
        from orcamon.core import steer

        self._tui.terminate()
        try:
            self._tui.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._tui.kill()
            self._tui.wait()
        os.close(self._fd)
        steer.view_path(self._tui.pid).unlink(missing_ok=True)


def test_clicks_land_whatever_the_terminal_reports():
    print("\na click selects the Job under it, whatever the terminal says about "
          "in-band resize and pixel mouse")
    import tempfile
    from pathlib import Path

    if not _StandInTerminal.available():
        print("  skip  no pseudo-terminals on this platform")
        return

    # Tall enough for a few rows of the jobs list, and then for rows of it
    # below where the terminal used to end.
    COLS, ROWS, TALLER = 120, 34, 64

    def session(root, cells=(None, None), **terminal):
        """One TUI on one stand-in terminal. Returns what a person would see
        -- the Job shown at start, after a click on a row, after the down
        key, and after a click on a row the terminal only has once it has
        grown, then the exit status `q` ends the TUI with -- and the two
        cells clicked. Given `cells`, those are clicked; without them they
        are found by trying rows, which is how the plain terminal sets them
        for the others, so no row is assumed to hold any particular Job."""
        term = _StandInTerminal(root, COLS, ROWS, **terminal)
        try:
            seen = [term.job(timeout=20)]

            def click(cell, rows):
                # A click can reach the app before it has laid out the size
                # it was just given, so a known cell is tried again.
                for tried in ([cell] * 3 if cell else [(10, row) for row in rows]):
                    term.click(*tried)
                    moved = term.job(other_than=seen[-1], timeout=2)
                    if moved is not None:
                        seen.append(moved)
                        return tried
                seen.append(None)
                return None

            first = click(cells[0], (8, 7, 9, 6, 10))
            term.press_down()
            seen.append(term.job(other_than=seen[-1]))
            term.resize(COLS, TALLER)
            second = click(cells[1], (40, 38, 42, 37, 39))
            seen.append(term.quit())
            return seen, (first, second)
        finally:
            term.close()

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # Enough Jobs to fill the jobs list of the taller terminal.
        for n in range(48):
            (root / f"job_{n:02d}.inp").write_text("! HF def2-SVP\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n")

        plain, cells = session(root)
        start, clicked, keyed, clicked_taller, status = plain
        check("on a plain terminal a click selects another Job, the down key moves on, "
              "a click below the old bottom edge lands once the terminal has grown, "
              "and q ends the TUI",
              None not in plain and len({start, clicked, keyed}) == 3
              and clicked_taller != keyed and status == 0, f"{plain} {cells}")
        if None in plain:
            return

        herdr_like, _ = session(root, cells, in_band_resize=True)
        check("a terminal that offers in-band resize but reports the mouse in cells "
              "does the same",
              herdr_like == plain, f"{herdr_like} != {plain}")

        unasked, _ = session(root, cells, reports_unasked=True)
        check("and so does one that reports its size without being asked",
              unasked == plain, f"{unasked} != {plain}")

        left_on, _ = session(root, cells, in_band_resize=True, pixel_mouse_left_on=True)
        check("and one left reporting the mouse in pixels is put back in cells "
              "at start",
              left_on == plain, f"{left_on} != {plain}")


def test_edit_writes_a_checked_geometry():
    print("\nedit: a checked copy of a geometry, with the refusals that matter")
    import tempfile
    from pathlib import Path

    from orcamon.core.geometry import read_xyz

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
                                    + block(G) + "\n" + _DONE + "\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out_text, err = _orcamon([*argv, "edit", "f", "--rotate-bond", "0", "1", "90",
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

        code, doc, err = _json([*argv, "edit", "f", "--set-dihedral", "2", "0", "1", "3", "-60",
                                "-o", str(out / "d.xyz")])
        check("--json reports the value reached, the moved atoms and the file written",
              doc is not None and code == 0 and doc["after"] == -60.0 and doc["moved"] == [0, 2]
              and doc["written"] == str(out / "d.xyz") and doc["new_bonds"] == [],
              f"{code} {doc} {err}")

        code, out_text, err = _orcamon([*argv, "edit", "g", "--rotate-bond", "0", "1", "180",
                                        "-o", str(out / "x.xyz")])
        check("a new bond is named and refused, and nothing is written",
              code == 2 and "new bond: 2 O-3 O 0.700 Å" in out_text
              and "refused: the edit makes 1 new bond; nothing written "
                  "(--allow-new-bonds writes it anyway)" in err
              and not (out / "x.xyz").exists(),
              f"{code} {(out_text + err)!r}")

        code, out_text, err = _orcamon([*argv, "edit", "g", "--rotate-bond", "0", "1", "180",
                                        "--allow-new-bonds", "-o", str(out / "x.xyz")])
        check("--allow-new-bonds writes it anyway",
              code == 0 and (out / "x.xyz").exists(), f"{code} {(out_text + err)!r}")

        before = (out / "r.xyz").read_text()
        code, out_text, err = _orcamon([*argv, "edit", "f", "--rotate-bond", "0", "1", "10",
                                        "-o", str(out / "r.xyz")])
        check("an existing file is refused and left untouched",
              code == 2 and "exists: orcamon edit never overwrites a file" in err
              and (out / "r.xyz").read_text() == before,
              f"{code} {(out_text + err)!r}")

        code_a, out_a, err_a = _orcamon([*argv, "edit", "f", "--rotate-bond", "0", "3", "10",
                                         "-o", str(out / "n.xyz")])
        code_b, out_b, err_b = _orcamon([*argv, "edit", "f", "--rotate-bond", "0", "1", "abc",
                                         "-o", str(out / "n.xyz")])
        check("atoms that are not bonded, and a value that is not a number, are refused",
              code_a == 2 and "atoms 0 and 3 are not bonded: 2.24 Å apart" in err_a
              and code_b == 2 and "not a number: 'abc'" in err_b,
              f"{code_a} {err_a!r} {code_b} {err_b!r}")

        code, out_text, err = _orcamon([*argv, "edit", "ml", "--rotate-bond", "0", "1", "90",
                                        "-o", str(out / "m.xyz")])
        check("a multilayer job splits the moved atoms into QM and environment",
              code == 0 and out_text.splitlines()[1]
              == "moved 2 of 6 atoms, the 1 side (1 QM, 1 environment); "
                 "--move 0 moves the other 3",
              f"{code} {(out_text + err)!r}")


def test_edit_sets_an_angle():
    print("\nedit: set an angle about its vertex, with the refusals that matter")
    import tempfile
    from pathlib import Path

    from orcamon.core.geometry import read_xyz

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]
    RING2 = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("C", 0.75, 1.3, 0.0),
             ("H", 2.0, -0.9, 0.0)]

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        out = root / "out"
        out.mkdir()
        for name, atoms in (("f", F), ("r", RING2)):
            d = root / name
            d.mkdir()
            (d / "job.inp").write_text(
                "! B97-3c Opt\n* xyz 0 1\n"
                + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in atoms) + "*\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out_text, err = _orcamon([*argv, "edit", "f", "--set-angle", "0", "1", "3", "90",
                                        "-o", str(out / "a.xyz")])
        check("setting an angle names the value, the moved side and the contact",
              code == 0 and out_text.splitlines() == [
                  "set angle 0-1-3 to 90.0° (was 116.6°)",
                  "moved 2 of 5 atoms, the 3 side; --move 0 moves the other 2",
                  "closest new contact: 2 H-3 O 2.003 Å",
                  f"wrote {out / 'a.xyz'} (5 atoms)"],
              f"{code} {(out_text + err)!r}")

        atoms = read_xyz(out / "a.xyz")
        check("the angle is set without changing the arm's bond lengths",
              atoms is not None and (atoms[3][0],) + tuple(round(v, 6) for v in atoms[3][1:])
              == ("O", 1.5, 1.118034, 0.0),
              f"{atoms}")

        code, doc, err = _json([*argv, "edit", "f", "--set-angle", "0", "1", "3", "90",
                                "-o", str(out / "b.xyz")])
        check("--json reports the set angle and the side that stayed",
              doc is not None and code == 0
              and doc["edit"] == {"kind": "set-angle", "atoms": [0, 1, 3], "value": 90.0}
              and doc["before"] == 116.5651 and doc["after"] == 90.0
              and doc["fixed_side"] == 2,
              f"{code} {doc} {err}")

        code, out_text, err = _orcamon([*argv, "edit", "f", "--set-angle", "3", "1", "4", "100",
                                        "-o", str(out / "c.xyz")])
        check("a vertex not bonded to its arm names the bond angle it can set instead",
              code == 2 and "the angle 3-1-4 is not a bond angle: 1 is not bonded to 4 "
                            "(1.50 Å); the bond angle of these atoms is 1-3-4, now 90.0°" in err
              and not (out / "c.xyz").exists(),
              f"{code} {(out_text + err)!r}")

        code, out_text, err = _orcamon([*argv, "edit", "r", "--set-angle", "0", "1", "3", "100",
                                        "-o", str(out / "d.xyz")])
        check("an angle whose fixed arm is in a ring says so",
              code == 0 and out_text.splitlines()[1]
              == "moved 1 of 4 atoms, the 3 side; the 0 side is in a ring and cannot move",
              f"{code} {(out_text + err)!r}")


def test_edit_moves_a_group():
    print("\nedit --move-group: a rigid group move through the other edits' paths")
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import steer
    from orcamon.core.geometry import read_xyz

    from test_monitor import MOVE_ATOMS

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        # The draft below steers a TUI of this process: its state must not be
        # the person's own (§ Conventions).
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            mv = root / "mv"
            mv.mkdir(parents=True)
            (mv / "job.inp").write_text(
                "! B97-3c\n* xyz 0 1\n"
                + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in MOVE_ATOMS) + "*\n")
            argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

            code, out_text, err = _orcamon([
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

            code, out_text, err = _orcamon([
                *argv, "edit", "mv", "--move-group", "2:4", "--away-from", "0:1", "--by", "-1",
                "-o", str(root / "out2.xyz")])
            check("a move that makes a new bond is refused and writes nothing",
                  code == 2 and "refused: the edit makes 1 new bond" in err
                  and not (root / "out2.xyz").exists(),
                  f"{code} {(out_text + err)!r}")

            code, doc, err = _json([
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

            code, out_text, err = _orcamon([
                *argv, "edit", "mv", "--move-group", "2:4", "--away-from", "0:1",
                "--until-clear", "2.8", "-o", str(root / "out4.xyz")])
            check("a sweep names the atoms it passes closer than the limit to",
                  code == 0
                  and "on the way it passes closer than 2.80 Å to: 5 He" in out_text,
                  f"{code} {(out_text + err)!r}")

            code, out_text, err = _orcamon([
                *argv, "edit", "mv", "--move-group", "2:3", "--away-from", "0:1", "--by", "1",
                "-o", str(root / "x.xyz")])
            check("a group bonded to the rest is refused",
                  code == 2 and "the group is bonded to the rest" in err
                  and not (root / "x.xyz").exists(),
                  f"{code} {(out_text + err)!r}")

            code, out_text, err = _orcamon([
                *argv, "edit", "mv", "--rotate-bond", "0", "1", "10", "--by", "1",
                "-o", str(root / "x.xyz")])
            check("--by without --move-group is refused",
                  code == 2 and "--away-from, --by and --until-clear go with --move-group" in err,
                  f"{code} {(out_text + err)!r}")

            code, out_text, err = _orcamon([
                *argv, "edit", "mv", "--move-group", "2:4", "--by", "1",
                "-o", str(root / "x.xyz")])
            check("--move-group without --away-from is refused",
                  code == 2 and "--move-group needs --away-from" in err,
                  f"{code} {(out_text + err)!r}")

            code, out_text, err = _orcamon([
                *argv, "edit", "mv", "--move-group", "2:4", "--away-from", "0:1",
                "-o", str(root / "x.xyz")])
            check("--move-group with neither --by nor --until-clear is refused",
                  code == 2 and "--move-group needs --by or --until-clear" in err,
                  f"{code} {(out_text + err)!r}")

            code, out_text, err = _orcamon([
                *argv, "edit", "mv", "--move-group", "2:4", "--away-from", "0:1",
                "--by", "1", "--until-clear", "2", "-o", str(root / "x.xyz")])
            check("--by with --until-clear is refused: they exclude each other",
                  code == 2 and "--by and --until-clear cannot be combined: give one" in err
                  and not (root / "x.xyz").exists(),
                  f"{code} {(out_text + err)!r}")

            code, out_text, err = _orcamon([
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
            code, out_text, err = _orcamon([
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


def test_edit_drafts_a_job():
    print("\nedit --draft: a new checked job, shown in the person's TUI, in one command")
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import steer

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]
    G = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("O", 2.1, 1.2, 0.0),
         ("O", 2.1, -1.9, 0.0), ("H", -0.5, 0.9, 0.0), ("H", -0.5, -0.9, 0.0)]

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        # The whole body steers a TUI of this process: its state must not be
        # the person's own (§ Conventions).
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            for name, atoms, chg in (("f", F, 1), ("g", G, 1), ("bad", F, 2)):
                d = root / name
                d.mkdir()
                (d / "job.inp").write_text(
                    f"! B97-3c Opt\n* xyz 0 {chg}\n"
                    + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in atoms) + "*\n")
            argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

            code, out_text, err = _orcamon([
                *argv, "edit", "f", "--set-angle", "0", "1", "3", "90",
                "--draft", str(root / "f_edit1")])
            check("--draft writes the new job, the edit's lines and the check's",
                  code == 0 and out_text.splitlines() == [
                      "set angle 0-1-3 to 90.0° (was 116.6°)",
                      "moved 2 of 5 atoms, the 3 side; --move 0 moves the other 2",
                      "closest new contact: 2 H-3 O 2.003 Å",
                      f"wrote draft {root / 'f_edit1'}: job.inp, job.xyz (5 atoms)",
                      "0 error(s), 0 warning(s) · 5 atoms, 22 electrons, "
                      "charge 0, multiplicity 1"],
                  f"{code} {(out_text + err)!r}")

            draft_input = (root / "f_edit1" / "job.inp").read_text()
            check("the draft's input is the job's, its geometry line pointing at the new XYZ",
                  draft_input == "# orcamon draft: f · input geometry · set angle 0-1-3 to 90.0° "
                                 "(was 116.6°)\n! B97-3c Opt\n* xyzfile 0 1 job.xyz\n",
                  repr(draft_input))

            code, out_text, err = _orcamon([*argv, "measure", str(root / "f_edit1"), "0", "1", "3"])
            check("the draft measures as a job of its own",
                  code == 0 and out_text.splitlines()[0].startswith(
                      "angle 0-1-3: 90.0° (C-C-O) · f_edit1"),
                  f"{code} {(out_text + err)!r}")

            code, doc, err = _json([
                *argv, "edit", "f", "--set-angle", "0", "1", "3", "90",
                "--draft", str(root / "f_edit2")])
            check("--json reports the draft, its geometry and its check",
                  doc is not None and code == 0
                  and doc["written"] == str(root / "f_edit2" / "job.xyz")
                  and doc["draft"] == {
                      "directory": str(root / "f_edit2"),
                      "input": str(root / "f_edit2" / "job.inp"),
                      "warnings": [],
                      "check": {"errors": [], "warnings": []},
                      "focus_queued": False},
                  f"{code} {doc} {err}")

            code, out_text, err = _orcamon([
                *argv, "edit", "f", "--set-angle", "0", "1", "3", "90",
                "--draft", str(root / "f_edit1")])
            check("an existing draft directory is refused and left untouched",
                  code == 2
                  and "exists: a draft never goes into an existing directory" in err
                  and (root / "f_edit1" / "job.inp").read_text() == draft_input,
                  f"{code} {(out_text + err)!r}")

            code_a, _, err_a = _orcamon([
                *argv, "edit", "f", "--set-angle", "0", "1", "3", "90",
                "-o", "x.xyz", "--draft", "y"])
            code_b, _, err_b = _orcamon([*argv, "edit", "f", "--set-angle", "0", "1", "3", "90"])
            check("-o and --draft are a required, mutually exclusive pair",
                  code_a == 2 and code_b == 2,
                  f"{code_a} {err_a!r} {code_b} {err_b!r}")

            code, out_text, err = _orcamon([
                *argv, "edit", "g", "--rotate-bond", "0", "1", "180",
                "--draft", str(root / "g_edit1")])
            check("a refused new bond creates no draft directory",
                  code == 2 and not (root / "g_edit1").exists(),
                  f"{code} {(out_text + err)!r}")

            code, out_text, err = _orcamon([
                *argv, "edit", "bad", "--set-distance", "0", "1", "2.0",
                "--draft", str(root / "bad_edit1")])
            check("a draft whose input fails the check is kept and exits 1",
                  code == 1 and (root / "bad_edit1" / "job.inp").exists()
                  and "error: 22 electrons cannot have multiplicity 2: "
                      "it needs an odd number" in out_text,
                  f"{code} {(out_text + err)!r}")

            steer.write_json(steer.view_path(), {
                "schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                "root": str(root.resolve()), "updated_unix_s": _time.time(),
                "job": {"label": "f", "file": str(root / "f" / "job.inp")},
                "geometry": {"shown": "input geometry", "following": True, "args": []},
                "atoms_shown": 5, "mode": None,
                "selection": [0, 1, 3],
                "selection_atoms": [{"atom": 0, "element": "C"}, {"atom": 1, "element": "C"},
                                    {"atom": 3, "element": "O"}],
                "measurement": {"kind": "angle", "value": 116.5651, "unit": "degree"},
                "as_measure": f"orcamon measure {root / 'f' / 'job.inp'} 0 1 3",
                "as_xyz": f"orcamon geom {root / 'f' / 'job.inp'}",
                "focus": None,
            })
            code, out_text, err = _orcamon([
                *argv, "edit", "f", "--set-angle", "0", "1", "3", "90",
                "--draft", str(root / "f_edit3")])
            focus = steer.read_json(steer.focus_path(os.getpid()))
            check("a live TUI whose root holds the draft is asked to show it",
                  code == 0
                  and out_text.splitlines()[-1] == f"queued for the TUI (pid {os.getpid()})"
                  and focus is not None
                  and focus["file"] == str((root / "f_edit3" / "job.inp").resolve())
                  and focus["atoms"] == [0, 1, 3],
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
        code, out_text, err = _orcamon([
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

        code, out_text, err = _orcamon([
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


def test_a_draft_carries_its_provenance_not_its_sources_note():
    print("\nderive: a draft keeps its source's Provenance lines, never its Note (#115)")
    import tempfile
    from pathlib import Path

    G = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"
    SOURCE = ("# what the source's job is for\n"
              "# and a second line of it\n"
              "# orcamon draft: parent · cycle 1\n"
              "# orcamon replace: older still\n"
              "! B97-3c Opt\n"
              "# below the keywords, so not header\n"
              "* xyz 0 1\n" + G + "*\n")
    BARE = "! B97-3c Opt\n* xyz 0 1\n" + G + "*\n"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, body in (("src", SOURCE), ("bare", BARE)):
            (root / name).mkdir()
            (root / name / "job.inp").write_text(body)
        tpl = root / "tpl"
        tpl.mkdir()
        (tpl / "job.inp").write_text("# the template's own note\n# orcamon new: seed.xyz\n"
                                     "! B97-3c Opt\n* xyz 0 1\n" + G + "*\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = _orcamon([*argv, "derive", "src", "--keywords", "! B97-3c Freq",
                                   "--no-focus", "--draft", str(root / "d1")])
        written = (root / "d1" / "job.inp").read_text()
        check("the draft starts with its own Provenance line, the source's two in order, "
              "then the keywords",
              code == 0 and written.splitlines()[:5] == [
                  "# orcamon draft: src · input geometry",
                  "# orcamon draft: parent · cycle 1",
                  "# orcamon replace: older still",
                  "! B97-3c Freq",
                  "# below the keywords, so not header"],
              f"{code} {(out + err)!r} {written!r}")
        check("no Note line of the source survives",
              "what the source's job is for" not in written
              and "a second line of it" not in written,
              repr(written))
        check("a comment below the keywords is not header and stays where it was",
              written.splitlines().index("# below the keywords, so not header")
              == written.splitlines().index("! B97-3c Freq") + 1,
              repr(written))

        code, out, err = _orcamon([*argv, "notes", str(root / "d1")])
        check("notes prints the Provenance lines, and nothing of the source's Note",
              code == 0 and out == ("orcamon draft: src · input geometry\n"
                                    "orcamon draft: parent · cycle 1\n"
                                    "orcamon replace: older still\n"),
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([*argv, "derive", "src", "--keywords", "! B97-3c Freq",
                                   "--note", "own purpose", "--no-focus",
                                   "--draft", str(root / "d2")])
        written = (root / "d2" / "job.inp").read_text()
        check("--note's line stands after the Provenance lines and before the keywords",
              code == 0 and written.splitlines()[:5] == [
                  "# orcamon draft: src · input geometry",
                  "# orcamon draft: parent · cycle 1",
                  "# orcamon replace: older still",
                  "# own purpose",
                  "! B97-3c Freq"],
              f"{code} {(out + err)!r} {written!r}")
        code, out, err = _orcamon([*argv, "notes", str(root / "d2")])
        check("notes prints the job's own Note with its Provenance lines",
              code == 0 and out.startswith("orcamon draft: src · input geometry\n")
              and "own purpose\n" in out
              and "what the source's job is for" not in out,
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([*argv, "derive", "bare", "--keywords", "! B97-3c Freq",
                                   "--note", "parent purpose", "--no-focus",
                                   "--draft", str(root / "p1")])
        code, out, err = _orcamon([*argv, "derive", str(root / "p1"),
                                   "--keywords", "! B97-3c Opt", "--no-focus",
                                   "--draft", str(root / "p2")])
        lines = (root / "p2" / "job.inp").read_text().splitlines()
        provenance = [line for line in lines if line.startswith("# orcamon draft:")]
        check("a draft of a draft carries two Provenance lines and no parent purpose",
              code == 0 and provenance == ["# orcamon draft: p1 · input geometry, job.xyz",
                                           "# orcamon draft: bare · input geometry"]
              and "parent purpose" not in "\n".join(lines),
              f"{code} {provenance} {lines!r} {(out + err)!r}")

        code, out, err = _orcamon([*argv, "derive", "src", "--like", "tpl",
                                   "--note", "own note", "--no-focus",
                                   "--draft", str(root / "d3")])
        check("--like carries neither the template's nor the source's header, only the new note",
              code == 0 and (root / "d3" / "job.inp").read_text()
              == ("# orcamon draft: src · input geometry · input of tpl\n"
                  "# own note\n! B97-3c Opt\n* xyzfile 0 1 job.xyz\n"),
              f"{code} {(out + err)!r} {(root / 'd3' / 'job.inp').read_text()!r}")


def test_draft_writers_take_a_note():
    print("\nevery draft writer takes --note, written under the Provenance lines (#115)")
    import tempfile
    from pathlib import Path

    from test_monitor import BRIDGE, DIOL_XYZ

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        G = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"
        j = root / "j"
        j.mkdir()
        (j / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\n" + G + "*\n")
        _displace_job(root)
        (root / "mol.xyz").write_text("3\n\n" + G)
        (root / "diol.xyz").write_text(DIOL_XYZ)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        def header(path):
            """The written input's lines up to its first keyword."""
            lines = Path(path).read_text().splitlines()
            return lines[:next(k for k, line in enumerate(lines) if line.startswith("! "))]

        code, out, err = _orcamon([*argv, "derive", "j", "--keywords", "! B97-3c Freq",
                                   "--note", "why", "--no-focus", "--draft", str(root / "a")])
        check("derive writes # why after the Provenance line and before the keywords",
              code == 0 and header(root / "a" / "job.inp")
              == ["# orcamon draft: j · input geometry", "# why"],
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([*argv, "derive", "j", "--keywords", "! B97-3c Freq",
                                   "--note", "why\nand what for", "--no-focus",
                                   "--draft", str(root / "b")])
        check("a two-line TEXT becomes two comment lines",
              code == 0 and header(root / "b" / "job.inp")
              == ["# orcamon draft: j · input geometry", "# why", "# and what for"],
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([*argv, "new", str(root / "mol.xyz"), "--charge", "0",
                                   "--mult", "1", "--note", "why", "--no-focus",
                                   "--draft", str(root / "c")])
        check("new writes the Note after its own Provenance line",
              code == 0 and header(root / "c" / "job.inp")
              == [f"# orcamon new: {root / 'mol.xyz'}", "# why"],
              f"{code} {(out + err)!r} {header(root / 'c' / 'job.inp')!r}")

        code, out, err = _orcamon([*argv, "edit", "j", "--set-distance", "0", "1", "1.5",
                                   "--note", "why", "--no-focus", "--draft", str(root / "d")])
        check("edit --draft writes it too",
              code == 0 and header(root / "d" / "job.inp")[-1] == "# why",
              f"{code} {(out + err)!r} {header(root / 'd' / 'job.inp')!r}")

        _orcamon([*argv, "new", str(root / "diol.xyz"), "--charge", "0", "--mult", "1",
                  "--draft", str(root / "diol"), "--no-focus"])
        code, out, err = _orcamon([*argv, "build", "diol", "--at", "1", "7",
                                   "--fragment", BRIDGE, "--note", "why", "--no-focus",
                                   "--draft", str(root / "e")])
        check("build --draft writes it too",
              code == 0 and header(root / "e" / "job.inp")[-1] == "# why",
              f"{code} {(out + err)!r} {header(root / 'e' / 'job.inp')!r}")

        code, out, err = _orcamon([*argv, "displace", "modes_all", "--mode", "3",
                                   "--note", "why", "--draft", str(root / "f")])
        check("displace --draft writes it too",
              code == 0 and header(root / "f" / "job.inp")[-1] == "# why",
              f"{code} {(out + err)!r} {header(root / 'f' / 'job.inp')!r}")

        counts = {}
        for name in ("derive", "new", "edit", "build", "displace"):
            help_code, help_out, _ = _orcamon([name, "--help"])
            counts[name] = help_out.count("--note") if help_code == 0 else -1
        check("all five writers' --help names --note",
              all(count > 0 for count in counts.values()), f"{counts}")

        src = Path(__file__).resolve().parents[1] / "src" / "orcamon"
        defining = sorted(str(path.relative_to(src)) for path in src.rglob("*.py")
                          if '"--note"' in path.read_text())
        check("--note is defined once, where --draft is defined",
              defining == ["cli/commands/_shared.py"], f"{defining}")


def test_note_refusals():
    print("\n--note is refused where no draft carries it, writing nothing (#115)")
    import tempfile
    from pathlib import Path

    G = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"
    BODY = "! B97-3c Opt\n* xyz 0 1\n" + G + "*\n"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        j = root / "j"
        j.mkdir()
        (j / "job.inp").write_text(BODY)
        (root / "mol.xyz").write_text("3\n\n" + G)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        def refuses(label, extra, target):
            code, out, err = _orcamon([*argv, *extra])
            check(label, code == 2 and not Path(target).exists()
                  and (j / "job.inp").read_text() == BODY,
                  f"{code} {out!r} {err!r}")

        refuses("derive --note with --replace is refused",
                ["derive", "j", "--replace", "--yes", "--note", "why", "--no-focus"],
                root / "j" / "job.inp.bak")
        refuses("edit --note with --replace is refused",
                ["edit", "j", "--set-distance", "0", "1", "1.5", "--replace", "--yes",
                 "--note", "why", "--no-focus"], root / "j" / "job.inp.bak")
        code, out, err = _orcamon([*argv, "derive", "j", "--crest", "ancopt", "--method",
                                   "gfn2", "--note", "why", "--no-focus", "--draft",
                                   str(root / "c")])
        check("derive --note with --crest is refused and writes nothing",
              code == 2 and not (root / "c").exists() and "note" in err,
              f"{code} {out!r} {err!r}")
        refuses("edit --note with -o (no --draft) is refused",
                ["edit", "j", "--set-distance", "0", "1", "1.5", "-o", str(root / "x.xyz"),
                 "--note", "why"], root / "x.xyz")
        refuses("build --note with -o (no --draft) is refused",
                ["build", "j", "--at", "0", "--fragment", "[*:1]C", "-o", str(root / "y.xyz"),
                 "--note", "why"], root / "y.xyz")
        refuses("displace --note with no --draft is refused",
                ["displace", "j", "--mode", "1", "--note", "why"], root / "j" / "job.inp.bak")
        code, out, err = _orcamon([*argv, "derive", "j", "--keywords", "! B97-3c Freq",
                                   "--note", "   ", "--no-focus", "--draft", str(root / "z")])
        check("a whitespace-only TEXT is refused as an empty --keywords is",
              code == 2 and not (root / "z").exists() and "note is empty" in err,
              f"{code} {out!r} {err!r}")
        code, out, err = _orcamon([*argv, "new", str(root / "mol.xyz"), "--charge", "0",
                                   "--mult", "1", "--note", "", "--no-focus",
                                   "--draft", str(root / "w")])
        check("an empty TEXT is refused by new too",
              code == 2 and not (root / "w").exists() and "note is empty" in err,
              f"{code} {out!r} {err!r}")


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
                                   + _DONE + "\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache", "derive", str(d)]

        code, out, err = _orcamon([*argv, "--replace", "--keywords", "! B97-3c Freq",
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
        code, out, err = _orcamon([*argv, "--replace", "--keywords", "! B97-3c Freq",
                                   "--no-focus"])
        check("without --yes it exits 2 and changes neither the input nor the seed",
              code == 2 and (d / "job.inp").read_text() == input_before
              and (d / "seed.xyz").read_text() == seed_before,
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([*argv, "--replace", "--keywords", "! B97-3c NumFreq",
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


def test_derive_irc_refuses_without_irc_keywords_or_hessian():
    print("\nderive --irc: refused without IRC on the ! line, or without a Hessian")
    with _Tree() as t:
        (t.root / "opt_done" / "job.hess").write_text("hessian\n")
        draft = t.root / "irc_bad"
        code, out, err = t.run("derive", "opt_done", "--keywords", "! B97-3c Opt",
                               "--irc", "--no-focus", "--draft", str(draft))
        check("a ! line that runs no IRC is refused before anything is written",
              code == 2 and "IRC" in err and not draft.exists(), f"{code} {out} {err}")

        # `opt_maxiter` has no <stem>.hess beside its input.
        code, out, err = t.run("derive", "opt_maxiter", "--keywords", "! B97-3c IRC",
                               "--irc", "--no-focus", "--draft", str(t.root / "irc_nohess"))
        check("a source with no Hessian is refused",
              code == 2 and "hess" in err.lower(), f"{code} {out} {err}")

        code, out, err = t.run("derive", "opt_done", "--keywords", "! B97-3c IRC",
                               "--irc-steps", "3", "--no-focus",
                               "--draft", str(t.root / "irc_nosteps"))
        check("--irc-steps without --irc is refused",
              code == 2 and "--irc-steps" in err, f"{code} {out} {err}")


def _neb_ts_fixture(root):
    """The `derive --neb-ts` fixture: a converged reactant and product (their
    latest printed geometries are `_coords(1/10)` and `_coords(3/10)`), a
    finished scan whose input already carries a `%neb` block, and a
    like-template of the same system with one too."""
    G = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"
    for name, cycles in (("reactant", 1), ("product", 3)):
        d = root / name
        d.mkdir()
        (d / "job.inp").write_text("! XTB Opt\n* xyz 0 1\n" + G + "*\n")
        (d / "job.out").write_text(_opt(cycles, [-80.0] * cycles) + _CONVERGED + "\n"
                                   + _DONE + "\n")
    scan = root / "scan"
    scan.mkdir()
    (scan / "job.inp").write_text(
        "! XTB Opt\n%neb\n  NEB_End_XYZFile \"old.xyz\"\nend\n%geom\n  Scan\n"
        "    B 0 1 = 1.0, 2.0, 3\n  end\n  MaxIter 200\nend\n* xyz 0 1\n" + G + "*\n")
    (scan / "job.out").write_text(_scan([(1.0, -80.000), (1.5, -79.990), (2.0, -79.995)]))
    template = root / "template"
    template.mkdir()
    (template / "job.inp").write_text(
        "! XTB NEB-TS\n%neb\n  NEB_End_XYZFile \"other.xyz\"\n  NImages 8\nend\n"
        "* xyz 0 1\n" + G + "*\n")
    return G


def test_derive_writes_an_neb_ts_job():
    print("\nderive --neb-ts: an NEB-TS job whose end is another job's geometry (#113)")
    import tempfile
    from pathlib import Path

    from orcamon.core.geometry import read_xyz

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _neb_ts_fixture(root)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = _orcamon([*argv, "derive", "reactant", "--neb-ts", "product",
                                   "--keywords", "! XTB NEB-TS", "--no-focus",
                                   "--draft", str(root / "neb")])
        draft = root / "neb"
        check("exit 0 writes the input, the reactant's XYZ and product.xyz",
              code == 0 and sorted(p.name for p in draft.iterdir())
              == ["job.inp", "job.xyz", "product.xyz"], f"{code} {(out + err)!r}")
        written = (draft / "job.inp").read_text()
        check("exactly one %neb block, naming product.xyz, just before the geometry line",
              written.count("%neb") == 1
              and '%neb\n  NEB_End_XYZFile "product.xyz"\nend\n* xyzfile 0 1 job.xyz' in written,
              repr(written))
        check("the text names the product job and the end file",
              "NEB-TS" in out and "product.xyz" in out and "product" in out, f"{out!r}")
        reactant = read_xyz(draft / "job.xyz")
        product = read_xyz(draft / "product.xyz")
        check("the draft's XYZ is the reactant's addressed geometry, product.xyz the product's",
              reactant is not None and product is not None
              and round(reactant[0][1], 6) == 0.1 and round(product[0][1], 6) == 0.3,
              f"{reactant} {product}")

        code, doc, err = _json([*argv, "derive", "reactant", "--neb-ts", "product",
                                "--keywords", "! XTB NEB-TS", "--no-focus",
                                "--draft", str(root / "neb_json")])
        check("--json carries the end file and the product job, as --irc carries its own",
              code == 0 and doc is not None
              and doc["draft"]["neb"] == {"end_file": "product.xyz", "job": "product"},
              f"{code} {doc} {err}")
        code, doc, err = _json([*argv, "ls"])
        check("ls lists the draft as a job of the root",
              code == 0 and "neb" in [j["label"] for j in doc["jobs"]],
              f"{code} {doc} {err}")
        code, out, err = _orcamon([*argv, "geom", str(draft)])
        check("geom prints the reactant's geometry",
              code == 0 and "  0.10000000 " in out, f"{code} {out!r} {err}")
        code, out, err = _orcamon([*argv, "check", str(draft)])
        check("check on the draft exits 0: the end file it names is there and is its system",
              code == 0 and "0 error(s)" in out, f"{code} {out!r} {err}")

        code, out, err = _orcamon([*argv, "derive", "scan", "--step", "3", "--like", "template",
                                   "--neb-ts", "product", "--keywords", "! XTB NEB-TS",
                                   "--no-focus", "--draft", str(root / "like")])
        written = (root / "like" / "job.inp").read_text()
        like_xyz = read_xyz(root / "like" / "job.xyz")
        check("a source or template with a %neb block ends with one block, the new one",
              code == 0 and written.count("%neb") == 1
              and 'NEB_End_XYZFile "product.xyz"' in written
              and "old.xyz" not in written and "other.xyz" not in written,
              f"{code} {(out + err)!r} {written!r}")
        check("--step writes that step's geometry and no Scan block",
              like_xyz is not None and round(like_xyz[0][1], 6) == 2.0
              and "Scan" not in written and "%geom" not in written,
              f"{like_xyz} {written!r}")


def test_derive_neb_ts_refusals():
    print("\nderive --neb-ts: what it refuses, and the NEB run types it accepts (#113)")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        G = _neb_ts_fixture(root)
        # No output: the end's geometry is the one its input carries, so a
        # two-atom product and a scrambled one are exactly that.
        for name, atoms in (("short", "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\n"),
                            ("scrambled", "H 0.0 0.0 0.0\nO 1.06 0.0 0.0\nH -0.14 0.93 0.0\n")):
            d = root / name
            d.mkdir()
            (d / "job.inp").write_text("! XTB Opt\n* xyz 0 1\n" + atoms + "*\n")
        still = root / "still"
        still.mkdir()
        (still / "job.inp").write_text("! XTB Opt\n* xyzfile 0 1 nothing.xyz\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        made = 0

        def refuses(label, extra, message):
            nonlocal made
            made += 1
            target = root / f"r{made}"
            code, out, err = _orcamon([*argv, *extra, "--draft", str(target)])
            check(label, code == 2 and not target.exists() and message in err,
                  f"{code} {out!r} {err!r}")

        refuses("a product of another atom count is refused, naming both",
                ["derive", "reactant", "--neb-ts", "short", "--keywords", "! XTB NEB-TS",
                 "--no-focus"],
                "--neb-ts short: its geometry has 2 atoms and the reactant reactant has 3")
        refuses("an element out of order is refused, naming the first such atom",
                ["derive", "reactant", "--neb-ts", "scrambled", "--keywords", "! XTB NEB-TS",
                 "--no-focus"],
                "--neb-ts scrambled: atom 0 is H there and O in the reactant")
        refuses("a product that is no job is refused",
                ["derive", "reactant", "--neb-ts", "nowhere", "--keywords", "! XTB NEB-TS",
                 "--no-focus"], "no job matches 'nowhere'")
        refuses("a product with no geometry is refused",
                ["derive", "reactant", "--neb-ts", "still", "--keywords", "! XTB NEB-TS",
                 "--no-focus"], "no coordinates printed yet")
        refuses("keywords with no NEB run type are refused",
                ["derive", "reactant", "--neb-ts", "product", "--keywords", "! XTB Opt",
                 "--no-focus"], "an NEB-TS job needs NEB on the ! line")
        # The draft is named after the --like template's input: one named
        # `product.inp` would write its geometry to the end file's name.
        named = root / "named"
        named.mkdir()
        (named / "product.inp").write_text("! XTB NEB-TS\n* xyz 0 1\n" + G + "*\n")
        refuses("a --like template whose input is named product is refused",
                ["derive", "reactant", "--like", "named/product.inp", "--neb-ts", "product",
                 "--no-focus"], "would be product.xyz too")
        refuses("and so is the source's own ! line when --keywords is absent",
                ["derive", "reactant", "--neb-ts", "product", "--no-focus"],
                "an NEB-TS job needs NEB on the ! line")
        refuses("--single-point is refused",
                ["derive", "reactant", "--neb-ts", "product", "--keywords", "! XTB NEB-TS",
                 "--single-point", "--no-focus"], "--neb-ts and --single-point")
        refuses("--irc is refused",
                ["derive", "reactant", "--neb-ts", "product", "--keywords", "! XTB IRC NEB-TS",
                 "--irc", "--no-focus"], "--neb-ts and --irc")
        for flag, values in (("--scan-distance", ["0", "1", "2", "5"]),
                             ("--scan-angle", ["0", "1", "2", "180", "5"]),
                             ("--scan-dihedral", ["0", "1", "2", "3", "180", "5"])):
            refuses(f"{flag} is refused",
                    ["derive", "reactant", "--neb-ts", "product", "--keywords", "! XTB NEB-TS",
                     flag, *values, "--no-focus"], "--neb-ts and a --scan-*")

        seed = (root / "reactant" / "job.inp").read_text()
        code, out, err = _orcamon([*argv, "derive", "reactant", "--neb-ts", "product",
                                   "--keywords", "! XTB NEB-TS", "--replace", "--yes",
                                   "--no-focus"])
        check("--replace is refused, naming the reason, and the seed is unchanged",
              code == 2 and "not --replace" in err
              and (root / "reactant" / "job.inp").read_text() == seed, f"{code} {out!r} {err!r}")
        code, out, err = _orcamon([*argv, "derive", "reactant", "--neb-ts", "product",
                                   "--crest", "ancopt", "--method", "gfn2", "--no-focus",
                                   "--draft", str(root / "rcrest")])
        check("--neb-ts with --crest is refused as an ORCA flag",
              code == 2 and "--neb-ts" in err and not (root / "rcrest").exists(),
              f"{code} {out!r} {err!r}")

        accepted = ("NEB", "NEB-CI", "NEB-TS", "ZOOM-NEB-TS", "FAST-NEB-TS")
        results = {}
        for keyword in accepted:
            code, out, err = _orcamon([*argv, "derive", "reactant", "--neb-ts", "product",
                                       "--keywords", f"! XTB {keyword}", "--no-focus",
                                       "--draft", str(root / f"k-{keyword}")])
            results[keyword] = (code, out, err)
        check("NEB, NEB-CI, NEB-TS, ZOOM-NEB-TS and FAST-NEB-TS are all accepted",
              all(code == 0 and (root / f"k-{keyword}" / "job.inp").is_file()
                  for keyword, (code, _, _) in results.items()),
              f"{ {k: v[0] for k, v in results.items()} }")
        check("and none of those drafts says its keywords run no NEB",
              not any("runs no NEB" in (out + err) for _, out, err in results.values()),
              f"{ {k: (v[1] + v[2]) for k, v in results.items()} }")

        code, out, err = _orcamon([*argv, "derive", "template", "--neb-ts", "product",
                                   "--no-focus", "--draft", str(root / "k-own")])
        check("a source whose own ! line runs a NEB type needs no --keywords",
              code == 0 and "runs no NEB" not in out, f"{code} {out!r} {err!r}")


def test_derive_neb_ts_warns_about_an_unconverged_end():
    print("\nderive --neb-ts: an end that is not a converged optimisation is warned (#113)")
    import tempfile
    from pathlib import Path

    from test_monitor import CREST_HEAD

    G = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"

    def opt_job(root, name, cycles, converged):
        d = root / name
        d.mkdir()
        (d / "job.inp").write_text("! XTB Opt\n* xyz 0 1\n" + G + "*\n")
        tail = (_CONVERGED + "\n") if converged else (_MAXITER_TEXT + "\n")
        (d / "job.out").write_text(_opt(cycles, [-80.0] * cycles) + tail + _DONE + "\n")
        return d

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        opt_job(root, "loose_reactant", 1, converged=False)
        opt_job(root, "loose_product", 3, converged=False)
        opt_job(root, "tight_reactant", 1, converged=True)
        opt_job(root, "tight_product", 3, converged=True)
        crest = root / "crest"
        crest.mkdir()
        (crest / "job.toml").write_text('input = "job.xyz"\nruntype = "ancopt"\n'
                                        'method = "gfn2"\n')
        (crest / "job.xyz").write_text("3\n\n" + G)
        (crest / "job.out").write_text(
            CREST_HEAD.split("Version")[0]
            + " Command line input:\n $ crest job.toml\n\n"
            "> Optimized geometry written to crest_opt.xyz\n\n"
            " CREST terminated normally.\n")
        (crest / "crest_opt.xyz").write_text("3\n\n" + G)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = _orcamon([*argv, "derive", "loose_reactant", "--neb-ts",
                                   "loose_product", "--keywords", "! XTB NEB-TS",
                                   "--no-focus", "--draft", str(root / "loose")])
        warnings = [line for line in out.splitlines() if line.startswith("warning:")]
        check("an unconverged end warns once for the reactant and once for the product, "
              "naming the end and the job, and the draft is still written",
              code == 0 and (root / "loose" / "job.inp").is_file() and len(warnings) == 2
              and "the NEB's reactant loose_reactant is not a converged optimisation" in warnings[0]
              and "the NEB's product loose_product is not a converged optimisation" in warnings[1],
              f"{code} {warnings!r} {err!r}")

        code, out, err = _orcamon([*argv, "derive", "tight_reactant", "--neb-ts",
                                   "tight_product", "--keywords", "! XTB NEB-TS",
                                   "--no-focus", "--draft", str(root / "tight")])
        check("two converged optimisations give no such warning",
              code == 0 and not any("converged optimisation" in line
                                    for line in out.splitlines()),
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([*argv, "derive", "crest", "--neb-ts", "tight_product",
                                   "--keywords", "! XTB NEB-TS", "--no-focus",
                                   "--draft", str(root / "from_crest")])
        check("neither does a finished CREST job's conformer as the reactant",
              code == 0 and not any("converged optimisation" in line
                                    for line in out.splitlines()),
              f"{code} {out!r} {err!r}")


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

        code, doc, err = _json([*argv, "check", "missing"])
        check("a missing end file is an error and check exits 1",
              code == 1 and doc is not None
              and any(f["code"] == "neb_end_file" and "does not exist" in f["message"]
                      for f in doc["errors"]), f"{code} {doc} {err}")
        code, out, err = _orcamon([*argv, "run", "missing", "--dry-run"])
        check("and run --dry-run exits 2", code == 2, f"{code} {out!r} {err!r}")

        code, doc, err = _json([*argv, "check", "count"])
        check("another atom count is an error naming both counts",
              code == 1 and doc is not None
              and any(f["code"] == "neb_end_file"
                      and f["message"] == "product.xyz: the NEB end has 2 atoms and the "
                                          "input's geometry 3" for f in doc["errors"]),
              f"{code} {doc} {err}")
        code, out, err = _orcamon([*argv, "run", "count", "--dry-run"])
        check("and run --dry-run exits 2", code == 2, f"{code} {out!r} {err!r}")

        code, doc, err = _json([*argv, "check", "elem"])
        check("an element out of order is an error naming the first such atom",
              code == 1 and doc is not None
              and any(f["code"] == "neb_end_file"
                      and f["message"] == "product.xyz: atom 1 is O there and H in the "
                                          "input's geometry" for f in doc["errors"]),
              f"{code} {doc} {err}")
        code, out, err = _orcamon([*argv, "run", "elem", "--dry-run"])
        check("and run --dry-run exits 2", code == 2, f"{code} {out!r} {err!r}")

        code, doc, err = _json([*argv, "check", "ok"])
        check("the same atoms in the same order give no finding, and the key set is the base's",
              code == 0 and doc is not None
              and set(doc) == {"schema", "job", "atoms", "electrons", "charge", "mult",
                               "seed_hessian_displacements", "final_hessian_displacements",
                               "errors", "warnings"}
              and not any(f["code"] == "neb_end_file" for f in doc["errors"]),
              f"{code} {doc} {err}")

        code, doc, err = _json([*argv, "check", "lower"])
        check("the key is read in any letter case, and a mismatched file is still an error",
              code == 1 and doc is not None
              and any(f["code"] == "neb_end_file" for f in doc["errors"])
              and not any(f["code"] == "neb_end_file" for f in doc["warnings"]),
              f"{code} {doc} {err}")

        code, doc, err = _json([*argv, "check", "coords"])
        check("an input whose own geometry is not read checks the file's existence only",
              code == 0 and doc is not None
              and not any(f["code"] == "neb_end_file" for f in doc["errors"]),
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
        (src / "job.out").write_text(_opt(2, [-76.10, -76.12]) + _CONVERGED + "\n" + _DONE + "\n")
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
        (nodraft / "job.out").write_text(_opt(1, [-76.0]) + _CONVERGED + "\n" + _DONE + "\n")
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


def test_derive_writes_a_scan():
    print("\nderive --scan-*: a relaxed scan from the measured value, with refusals")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root)
        hess = root / "hess"
        hess.mkdir()
        (hess / "job.inp").write_text(
            "! B97-3c Opt\n%geom\n  Calc_Hess true\n  Recalc_Hess 5\nend\n"
            "* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
        freq = root / "freq"
        freq.mkdir()
        (freq / "job.inp").write_text(
            "! B97-3c Freq\n%geom\n  Calc_Hess true\nend\n"
            "* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = _orcamon([
            *argv, "derive", "water", "--scan-distance", "0", "1", "2.0", "5",
            "--no-focus", "--draft", str(root / "s1")])
        check("--scan-distance writes the %geom Scan block from the geometry's distance",
              code == 0
              and "%geom\n  Scan\n    B 0 1 = 0.96, 2, 5\n  end\nend\n"
                  in (root / "s1" / "job.inp").read_text(),
              f"{code} {(out + err)!r}")

        check("the text names the scan and its start",
              "scan       distance [0, 1] = 0.9600 -> 2, 5 steps" in out,
              f"{code} {out!r} {err!r}")

        code, doc, err = _json([
            *argv, "derive", "water", "--scan-distance", "0", "1", "2.0", "5",
            "--no-focus", "--draft", str(root / "s2")])
        scan_doc = None if doc is None else {k: v for k, v in doc["scan"].items()
                                             if k != "start"}
        check("the JSON carries the scan with the measured start",
              code == 0 and scan_doc == {"kind": "distance", "letter": "B",
                                         "atoms": [0, 1], "end": 2.0, "steps": 5,
                                         "removed": []}
              and abs(doc["scan"]["start"] - 0.96) < 1e-9,
              f"{code} {doc} {err}")

        code, out, err = _orcamon([
            *argv, "derive", "water", "--scan-distance", "0", "1", "2.0", "5",
            "--scan-from", "1.2", "--no-focus", "--draft", str(root / "s4")])
        check("--scan-from sets the start",
              code == 0 and "    B 0 1 = 1.2, 2, 5" in (root / "s4" / "job.inp").read_text(),
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([
            *argv, "derive", "hess", "--scan-distance", "0", "1", "2.0", "5",
            "--no-focus", "--draft", str(root / "s5")])
        hess_input = (root / "s5" / "job.inp").read_text()
        check("a scan removes Calc_Hess and Recalc_Hess and says which",
              code == 0
              and "removed    Calc_Hess true, Recalc_Hess 5: a relaxed scan is driven by "
                  "the model Hessian" in out
              and "Calc_Hess" not in hess_input and "Recalc_Hess" not in hess_input,
              f"{code} {out!r} {err!r} {hess_input!r}")

        code, out, err = _orcamon([
            *argv, "derive", "water", "--scan-distance", "0", "9", "2", "5",
            "--no-focus", "--draft", str(root / "s6")])
        check("an atom past the geometry is refused before anything is written",
              code == 2 and "atom 9 is out of range: the geometry has 3 atoms (0-2)" in err
              and not (root / "s6").exists(),
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([
            *argv, "derive", "water", "--scan-from", "1.2",
            "--no-focus", "--draft", str(root / "s7")])
        check("--scan-from without a --scan-* is refused",
              code == 2 and "--scan-from works with" in err,
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([
            *argv, "derive", "water", "--crest", "ancopt", "--method", "gfn2",
            "--scan-distance", "0", "1", "2", "5", "--no-focus",
            "--draft", str(root / "s8")])
        check("a scan with --crest is refused",
              code == 2 and "--scan-distance" in err,
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([
            *argv, "derive", "freq", "--scan-distance", "0", "1", "2.0", "5",
            "--no-focus", "--draft", str(root / "s9")])
        check("a ! line with no optimizer is refused and nothing is written",
              code == 2 and "a relaxed scan needs an optimization on the ! line" in err
              and not (root / "s9").exists(),
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([
            *argv, "derive", "freq", "--scan-distance", "0", "1", "2.0", "5",
            "--keywords", "! B97-3c Opt", "--no-focus", "--draft", str(root / "s10")])
        check("--keywords with an optimizer lets the frequency job be scanned",
              code == 0 and "removed    Calc_Hess true:" in out,
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([
            *argv, "derive", "water", "--scan-distance", "0", "1", "2.0", "1",
            "--no-focus", "--draft", str(root / "s11")])
        check("N of 1 (one point) is refused",
              code == 2 and "a scan needs N of at least 2" in err,
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([
            *argv, "derive", "water", "--scan-distance", "0", "x", "2.0", "5",
            "--no-focus", "--draft", str(root / "s12")])
        check("a non-numeric atom is refused with the flag named",
              code == 2 and "--scan-distance: the atoms and N are whole numbers" in err,
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([
            *argv, "derive", "water", "--scan-angle", "1", "0", "2", "62", "13",
            "--no-focus", "--draft", str(root / "s13")])
        check("--scan-angle writes the measured angle",
              code == 0 and "    A 1 0 2 = 104.4703, 62, 13"
                  in (root / "s13" / "job.inp").read_text(),
              f"{code} {(out + err)!r}")


def test_a_draft_scans_only_when_asked():
    print("\nderive from a scan job: a draft scans only when a --scan-* asks (D18)")
    import tempfile
    from pathlib import Path

    WATER = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"
    SCAN = ("! XTB Opt\n%maxcore 4000\n%geom\n  Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\n"
            "  MaxIter 200\nend\n* xyz 0 1\n" + WATER + "*\n")
    OPENER = ("! XTB Opt\n%geom Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\nend\n* xyz 0 1\n"
              + WATER + "*\n")
    FINISHED = _scan([(1.0, -80.000), (1.5, -79.990), (2.0, -79.995)])
    DROPPED = "the source's Scan block was dropped: pass a --scan-* to scan"

    def blocks(lines):
        return [line.strip() for line in lines
                if line.strip() and not line.strip().startswith("!")]

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, body in (("scan", SCAN), ("opener", OPENER),
                           ("plain", SCAN.replace("%maxcore 4000\n", "")
                            .replace("  MaxIter 200\n", ""))):
            (root / name).mkdir()
            (root / name / "job.inp").write_text(body)
            (root / name / "job.out").write_text(FINISHED)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = _orcamon([
            *argv, "derive", "scan", "--step", "3", "--keywords", "! XTB Opt ALPB(water)",
            "--no-focus", "--draft", str(root / "opt")])
        written = (root / "opt" / "job.inp").read_text()
        lines = written.splitlines()
        check("the draft drops the Scan block and keeps the rest of %geom",
              code == 0 and not any(line.strip().startswith("Scan") for line in lines)
              and any(line.strip() == "MaxIter 200" for line in lines)
              and sum(line.startswith("%geom") for line in lines) == 1
              and "%maxcore 4000" in lines, f"{code} {written!r}")
        check("the text says the Scan block was dropped and names the remedy",
              DROPPED in out, f"{code} {out!r} {err!r}")

        code, doc, err = _json([
            *argv, "derive", "scan", "--step", "2", "--keywords", "! XTB Opt",
            "--no-focus", "--draft", str(root / "opt_json")])
        check("--json carries the same sentence in the draft's existing warnings list",
              code == 0 and doc is not None and DROPPED in doc["draft"]["warnings"]
              and set(doc) == {"schema", "job", "point", "scan", "draft"},
              f"{code} {doc} {err}")

        code, out, err = _orcamon([
            *argv, "derive", "plain", "--no-focus", "--draft", str(root / "no_flags")])
        check("with no --keywords and no --step the Scan still goes, and is said so",
              code == 0 and DROPPED in out
              and not any(line.strip().startswith("Scan") for line in
                          (root / "no_flags" / "job.inp").read_text().splitlines()),
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([
            *argv, "derive", "opener", "--step", "3", "--keywords", "! XTB Opt",
            "--no-focus", "--draft", str(root / "op")])
        check("the `%geom Scan` opener form goes whole, leaving no %geom at all",
              code == 0 and "%geom" not in (root / "op" / "job.inp").read_text()
              and DROPPED in out, f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([
            *argv, "edit", "scan", "--set-distance", "0", "1", "1.10",
            "--draft", str(root / "ed"), "--no-focus"])
        check("edit --draft gets the rule through the shared writer",
              code == 0 and DROPPED in out
              and not any(line.strip().startswith("Scan")
                          for line in (root / "ed" / "job.inp").read_text().splitlines()),
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([
            *argv, "derive", "plain", "--like", "scan", "--keywords", "! XTB Opt",
            "--no-focus", "--draft", str(root / "like")])
        check("--like takes the template's input and still drops its Scan block",
              code == 0 and DROPPED in out
              and not any(line.strip().startswith("Scan")
                          for line in (root / "like" / "job.inp").read_text().splitlines()),
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([
            *argv, "derive", "scan", "--scan-distance", "0", "1", "2.0", "5",
            "--keywords", "! XTB Opt", "--no-focus", "--draft", str(root / "rescan")])
        written = (root / "rescan" / "job.inp").read_text()
        check("a --scan-* replaces the Scan and prints no dropped-Scan line",
              code == 0 and DROPPED not in out and "    B 0 1 = 0.96, 2, 5\n" in written,
              f"{code} {out!r} {err!r} {written!r}")

        code, out, err = _orcamon([
            *argv, "derive", "scan", "--step", "3", "--replace", "--yes",
            "--keywords", "! XTB Opt", "--no-focus"])
        check("--replace keeps the job's own Scan block and prints no dropped-Scan line",
              code == 0 and DROPPED not in out
              and "    B 0 1 = 1.0, 2.0, 3\n" in (root / "scan" / "job.inp").read_text(),
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([
            *argv, "derive", "scan", "--step", "3", "--single-point",
            "--keywords", "! XTB Freq", "--no-focus", "--draft", str(root / "sp")])
        check("--single-point prints its own line and no dropped-Scan line",
              code == 0 and DROPPED not in out
              and "single point: the %geom, %irc and %neb blocks were dropped" in out,
              f"{code} {out!r} {err!r}")


def test_single_point_leaves_no_dangling_block():
    print("\nderive --single-point: a nested block goes whole, tail and all (D18)")
    import tempfile
    from pathlib import Path

    G = ("* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = root / "scan"
        src.mkdir()
        (src / "job.inp").write_text(
            "! XTB Opt\n%maxcore 4000\n%geom\n  MaxIter 200\n  Scan\n"
            "    B 0 1 = 1.0, 2.0, 30\n  end\nend\n" + G)
        (src / "job.out").write_text(_scan([(1.0, -80.000), (1.5, -79.990), (2.0, -79.995)]))
        nested = root / "nested"
        nested.mkdir()
        (nested / "job.inp").write_text(
            "! XTB Opt\n%neb\n  NEB_End_XYZFile \"e.xyz\"\n  NImages\n  end\n  NImages 8\nend\n"
            "%irc\n  InitHess Read\n  inner\n  end\n  MaxIter 5\nend\n" + G)
        (nested / "job.out").write_text("")
        after = root / "after"
        after.mkdir()
        (after / "job.inp").write_text("! XTB Opt\n" + G
                                       + "%geom\n  Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\nend\n")
        (after / "job.out").write_text("")
        opener = root / "opener"
        opener.mkdir()
        (opener / "job.inp").write_text(
            "! XTB Opt\n%geom Constraints {B 0 1 C} end\n  MaxIter 100\nend\n"
            "%neb NEB_End_XYZFile \"e.xyz\" end\n%maxcore 4000\n" + G)
        (opener / "job.out").write_text("")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = _orcamon([
            *argv, "derive", "scan", "--step", "3", "--single-point",
            "--keywords", "! XTB Freq ALPB(water)", "--no-focus", "--draft", str(root / "sp")])
        written = (root / "sp" / "job.inp").read_text()
        blocked = written.split("! ", 1)[1].split("\n", 1)[1].split("*", 1)[0]
        check("a %geom that nests a Scan leaves %maxcore and nothing else of a block",
              code == 0 and "%maxcore 4000" in blocked
              and "MaxIter" not in blocked and "end" not in blocked,
              f"{code} {out!r} {err!r} {written!r}")

        code, out, err = _orcamon([
            *argv, "derive", "nested", "--single-point", "--keywords", "! XTB",
            "--no-focus", "--draft", str(root / "nested_sp")])
        written = (root / "nested_sp" / "job.inp").read_text()
        check("a %neb and an %irc that each nest an inner end leave nothing of either",
              code == 0 and "NImages 8" not in written and "MaxIter 5" not in written
              and "%neb" not in written and "%irc" not in written,
              f"{code} {out!r} {err!r} {written!r}")

        code, out, err = _orcamon([
            *argv, "derive", "opener", "--single-point", "--keywords", "! XTB",
            "--no-focus", "--draft", str(root / "opener_sp")])
        written = (root / "opener_sp" / "job.inp").read_text()
        blocked = written.split("! ", 1)[1].split("\n", 1)[1].split("*", 1)[0]
        check("an end on the opener line that closes a list leaves no tail of its block, "
              "and a one-line %neb ... end goes alone",
              code == 0 and blocked == "%maxcore 4000\n",
              f"{code} {out!r} {err!r} {written!r}")

        code, out, err = _orcamon([
            *argv, "derive", "after", "--single-point", "--keywords", "! XTB",
            "--no-focus", "--draft", str(root / "after_sp")])
        written = (root / "after_sp" / "job.inp").read_text()
        check("a %geom after the geometry line that nests a Scan goes whole",
              code == 0 and "%geom" not in written and "MaxIter 9" not in written,
              f"{code} {out!r} {err!r} {written!r}")


def test_irc_leaves_no_empty_geom():
    print("\nderive --irc: a %geom the Hessian lines leave empty goes too (D18)")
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
        code, out, err = _orcamon([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "derive", "ts", "--keywords", "! B97-3c IRC", "--irc", "--no-focus",
            "--draft", str(root / "irc")])
        written = (root / "irc" / "job.inp").read_text()
        check("the %geom the inhess lines emptied is not written",
              code == 0 and "%geom" not in written and "inhess" not in written
              and written.count("%irc") == 1, f"{code} {out!r} {err!r} {written!r}")


def test_check_reports_an_unbalanced_block():
    print("\ncheck: an end that closes no block, and a block left open (D18)")
    import tempfile
    from pathlib import Path

    G = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        cases = {
            "stray": ("! B97-3c Freq\n%maxcore 4000\n\n  MaxIter 200\nend\n"
                      "* xyzfile -1 1 job.xyz\n", "job.xyz"),
            "open_at_star": ("! B97-3c Opt\n%geom\n  MaxIter 9\n* xyz 0 1\n" + G + "*\n", None),
            "open_at_end": ("! B97-3c Opt\n* xyz 0 1\n" + G + "*\n%geom\n  MaxIter 9\n", None),
        }
        for name, (body, xyz) in cases.items():
            d = root / name
            d.mkdir()
            (d / "job.inp").write_text(body)
            if xyz:
                (d / "job.xyz").write_text("3\n\n" + G)
            code, doc, err = _json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                    "check", name])
            check(f"{name}: check exits 1 with an unbalanced_block error",
                  code == 1 and doc is not None
                  and any(f["code"] == "unbalanced_block" for f in doc["errors"]),
                  f"{code} {doc} {err}")
            code, out, err = _orcamon(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                       "check", name])
            check(f"{name}: the text names the error too",
                  code == 1 and "error: " in out and "no block" in out or "still open" in out,
                  f"{code} {out!r} {err!r}")
            code, out, err = _orcamon(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                       "run", name, "--dry-run"])
            check(f"{name}: run --dry-run exits 2 and starts nothing",
                  code == 2, f"{code} {out!r} {err!r}")

        balanced = {
            "constraints": ("! B97-3c Opt\n%geom\n  Constraints\n    { C 0:1 C }\n  end\n"
                            "  Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\nend\n* xyz 0 1\n"
                            + G + "*\n"),
            "one_line": ("! B97-3c Opt\n%pal nprocs 2 end\n%maxcore 3000\n%moinp \"a.gbw\"\n"
                         "%base \"x\"\n* xyz 0 1\n" + G + "*\n"),
            "upper": "! B97-3c Opt\n%GEOM MaxIter 3 END # done\n* xyz 0 1\n" + G + "*\n",
            "basis": ("! B97-3c Opt\n%basis\n  NewGTO H \"def2-SVP\" end\nend\n* xyz 0 1\n"
                      + G + "*\n"),
            "compound": ("! B97-3c Opt\n%compound\n  New_Step\n    Opt\n  end\nend\n* xyz 0 1\n"
                         + G + "*\n"),
            "after_geom": ("! B97-3c Opt\n* xyz 0 1\n" + G + "*\n%geom\n  MaxIter 9\nend\n"),
            "unknown_block": ("! B97-3c Opt\n%futureblock\n  key value\nend\n* xyz 0 1\n"
                              + G + "*\n"),
            "unknown_setting": "! B97-3c Opt\n%futuresetting 3\n* xyz 0 1\n" + G + "*\n",
            # An `end` on the opener line that closes a list inside the block,
            # not the block: its own `end` comes later (ORCA ran this form).
            "qmmm_opener": ("! QM/XTB B97-3c Opt\n%QMMM QMATOMS {0 1} END\n  Charge_medium 0\n"
                            "  Mult_medium 1\nEND\n* xyz 0 1\n" + G + "*\n"),
            "geom_opener": ("! B97-3c Opt\n%geom Constraints {B 0 1 C} end\n  MaxIter 100\nend\n"
                            "* xyz 0 1\n" + G + "*\n"),
            # A compound script's steps hold their own `!` and `*` lines.
            "compound_steps": ("%compound\n  New_Step\n    ! B97-3c Opt\n    * xyz 0 1\n" + G
                               + "    *\n  Step_End\n  New_Step\n    ! B97-3c Freq\n"
                               "  Step_End\nEnd\n"),
        }
        for name, body in balanced.items():
            d = root / name
            d.mkdir()
            (d / "job.inp").write_text(body)
            code, doc, err = _json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                    "check", name])
            check(f"{name}: no unbalanced_block and the exit code the input earns",
                  doc is not None and not any(f["code"] == "unbalanced_block"
                                              for f in doc["errors"])
                  and code == (1 if doc["errors"] else 0),
                  f"{code} {doc} {err}")

        coords = root / "coords"
        coords.mkdir()
        (coords / "job.inp").write_text(
            "! B97-3c\n%coords\n  CTyp xyz\n  Charge 0\n  Mult 1\n  coords\n" + G + "  end\n"
            "end\n")
        code, doc, err = _json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                "check", "coords"])
        check("a %coords geometry with its nested coords ... end is balanced",
              doc is not None and not any(f["code"] == "unbalanced_block"
                                          for f in doc["errors"]),
              f"{code} {doc} {err}")


def test_derive_takes_a_crest_source():
    print("\nderive from a CREST job: its geometry and charge, the ! line from --keywords")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        (root / "in.xyz").write_text("3\n\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n")
        _orcamon([*argv, "new", str(root / "in.xyz"), "--charge", "0", "--mult", "1",
                  "--draft", str(root / "src"), "--no-focus"])
        _orcamon([*argv, "derive", "src", "--crest", "ancopt", "--method", "gfnff",
                  "--threads", "1", "--draft", str(root / "cj"), "--no-focus"])

        code, out, err = _orcamon([
            *argv, "derive", "cj", "--keywords", "! XTB Opt",
            "--scan-distance", "0", "1", "2.0", "5", "--no-focus", "--draft", str(root / "d1")])
        written = (root / "d1" / "job.inp").read_text()
        check("a CREST source gives its geometry and --keywords the ! line",
              code == 0 and written.startswith("# orcamon draft: cj")
              and "! XTB Opt\n" in written
              and "%geom\n  Scan\n    B 0 1 = 0.96, 2, 5\n  end\nend\n" in written
              and "* xyzfile 0 1 job.xyz" in written,
              f"{code} {out!r} {err!r} {written!r}")

        code, out, err = _orcamon([
            *argv, "derive", "cj", "--keywords", "! XTB Opt", "--like", "water",
            "--no-focus", "--draft", str(root / "d2")])
        check("--like takes an ORCA job's input with the CREST job's geometry",
              code == 0 and "input of water, geometry of cj" in out
              and "! XTB Opt" in (root / "d2" / "job.inp").read_text(),
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([
            *argv, "derive", "cj", "--no-focus", "--draft", str(root / "d3")])
        check("without --keywords or --like a CREST source is refused, writing nothing",
              code == 2 and "needs --keywords for the ! line" in err
              and not (root / "d3").exists(),
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([
            *argv, "derive", "cj", "--keywords", "! XTB Opt", "--replace", "--yes", "--no-focus"])
        check("--replace is refused for a source with no ORCA input",
              code == 2 and "--replace rewrites the source's own ORCA input" in err,
              f"{code} {out!r} {err!r}")


def test_derive_rewrites_qm_atoms():
    print("\nderive --qm-atoms/--add-qm/--remove-qm rewrite an existing QMAtoms list")
    import tempfile
    from pathlib import Path

    from test_monitor import SELECT_ATOMS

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

        code, out, err = _orcamon([*argv, "derive", "qmx", "--remove-qm", "3",
                                   "--draft", str(root / "d1")])
        draft_input = (root / "d1" / "job.inp").read_text()
        check("--remove-qm shrinks the list and prints both sizes with the charge warning",
              code == 0 and "QMAtoms {0:2}" in draft_input
              and "QMAtoms 4 -> 3 atoms: {0:2}" in out
              and "warning: the * line's charge 0 and multiplicity 1 are the QM region's; "
                  "QMAtoms changed, so check them" in out,
              f"{code} {(out + err)!r}")

        code, doc, err = _json([*argv, "derive", "qmx", "--add-qm", "7:9",
                                "--draft", str(root / "d2")])
        check("--add-qm's JSON carries the before and after atoms",
              code == 0 and doc is not None
              and doc["draft"]["qm_atoms"] == {"before": [0, 1, 2, 3],
                                               "after": [0, 1, 2, 3, 7, 8, 9]},
              f"{code} {doc} {err}")

        code, out, err = _orcamon([*argv, "derive", "qmx", "--qm-atoms", "0:3",
                                   "--draft", str(root / "d3")])
        check("--qm-atoms sets the list and warns about no change",
              code == 0 and "QMAtoms 4 -> 4 atoms: {0:3}" in out
              and "QMAtoms changed" not in out,
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([*argv, "derive", "plain", "--add-qm", "1",
                                   "--draft", str(root / "d4")])
        check("an input without a QMAtoms list is refused before a draft exists",
              code == 2 and "the input has no QMAtoms { } list to change: "
                            "take a multilayer job's input with derive --like JOB" in err
              and not (root / "d4").exists(),
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([*argv, "derive", "qmx", "--remove-qm", "0:3",
                                   "--draft", str(root / "d5")])
        check("removing every QM atom is refused as an empty region",
              code == 2 and "the QM region would be empty" in err
              and not (root / "d5").exists(),
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([*argv, "derive", "qmx", "--add-qm", "12",
                                   "--draft", str(root / "d6")])
        check("an atom outside the geometry is refused naming the range",
              code == 2 and "atom 12 is out of range: the geometry has 10 atoms (0-9)" in err
              and not (root / "d6").exists(),
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([*argv, "derive", "qmx", "--remove-qm", "3",
                                   "--replace", "--yes", "--no-focus"])
        check("--replace rewrites the seed's QMAtoms and keeps the old input as .bak",
              code == 0 and "QMAtoms {0:2}" in (qmx / "job.inp").read_text()
              and "QMAtoms {0:3}" in (qmx / "job.inp.bak").read_text(),
              f"{code} {(out + err)!r}")


def test_derive_takes_the_input_of_a_like_job():
    print("\nderive --like takes the input of a job of the same system, or refuses it")
    import tempfile
    from pathlib import Path

    from test_monitor import SELECT_ATOMS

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

        code, out, err = _orcamon([
            *argv, "derive", "plain", "--like", "qmx", "--qm-atoms", "0:2",
            "--keywords", "! QM/XTB B97-3c Freq", "--draft", str(root / "d1"), "--no-focus"])
        check("--like writes the template's input with the source's geometry",
              code == 0
              and "input of qmx, geometry of plain · input geometry" in out
              and "QMAtoms 4 -> 3 atoms: {0:2}" in out,
              f"{code} {(out + err)!r}")

        check("the draft is the template's input, its header dropped and charge kept",
              (root / "d1" / "job.inp").read_text()
              == "# orcamon draft: plain · input geometry · input of qmx\n"
                 "! QM/XTB B97-3c Freq\n%qmmm\n  QMAtoms {0:2} end\n"
                 "  Charge_Total 0\n  Mult_Total 1\nend\n* xyzfile 0 1 job.xyz\n",
              repr((root / "d1" / "job.inp").read_text()))

        code, doc, err = _json([
            *argv, "derive", "plain", "--like", "qmx", "--draft", str(root / "d2"),
            "--no-focus"])
        check("--like's JSON is the same draft document",
              code == 0 and doc is not None
              and sorted(doc["draft"]) == ["check", "directory", "focus_queued", "inhess",
                                           "input", "qm_atoms", "warnings"],
              f"{code} {doc} {err}")

        code, out, err = _orcamon([
            *argv, "derive", "small", "--like", "qmx", "--draft", str(root / "x1"),
            "--no-focus"])
        check("a template of another size is refused before a draft exists",
              code == 2 and "--like qmx: its system has 10 atoms and the geometry 9: "
                            "--like takes the input of a job of the same system" in err
              and not (root / "x1").exists(),
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([
            *argv, "derive", "nitro", "--like", "qmx", "--draft", str(root / "x2"),
            "--no-focus"])
        check("a template whose element order differs is refused",
              code == 2 and "--like qmx: atom 0 is C there and N here" in err
              and not (root / "x2").exists(),
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([
            *argv, "derive", "anion", "--like", "qmx", "--draft", str(root / "x3"),
            "--no-focus"])
        check("a template with another charge or multiplicity is refused",
              code == 2 and "--like qmx: its total charge and multiplicity are 0 1 "
                            "and the source's -1 2" in err
              and not (root / "x3").exists(),
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([
            *argv, "derive", "plain", "--like", "qmx", "--replace", "--yes", "--no-focus"])
        check("--like with --replace is refused and changes nothing",
              code == 2 and "--like writes a new job: use it with --draft, not --replace" in err
              and (plain / "job.inp").read_text() == plain_input,
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([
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

        code, out, err = _orcamon([
            *argv, "edit", str(d), "--set-angle", "0", "1", "3", "90",
            "--replace", "--yes", "--no-focus"])
        check("--replace --yes rewrites the input in place and backs it up",
              code == 0 and (d / "job.inp.bak").is_file(),
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([*argv, "measure", str(d), "0", "1", "3"])
        check("the replaced geometry measures as edited",
              code == 0 and "90.0°" in out, f"{code} {(out + err)!r}")

        # write_replace prepends a "# orcamon replace:" provenance line, so the
        # source's keyword line is no longer the file's first line.
        lines = (d / "job.inp").read_text().splitlines()
        check("the source's own keywords survive the replace",
              any(line.startswith("! B97-3c Opt") for line in lines)
              and sum(line.startswith("! ") for line in lines) == 1,
              repr((d / "job.inp").read_text()))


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
                                   + _DONE + "\n")
        code, doc, err = _json([*base, "derive", str(r), "--replace",
                                "--keywords", "! B97-3c Freq", "--yes", "--no-focus"])
        check("derive --replace's next names the job, not <label>",
              code == 0 and doc is not None
              and doc["replace"]["next"] == "orcamon run r --rerun",
              f"{code} {doc} {err}")

        e = Path(tmp) / "e"
        e.mkdir()
        atoms = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in F)
        (e / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\n" + atoms + "*\n")
        (e / "job.out").write_text(_DONE + "\n")
        code, doc, err = _json([*base, "edit", str(e), "--set-angle", "0", "1", "3", "90",
                                "--replace", "--yes", "--no-focus"])
        check("edit --replace's next names the job too",
              code == 0 and doc is not None
              and doc["replace"]["next"] == "orcamon run e --rerun",
              f"{code} {doc} {err}")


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
        code, out_text, err = _orcamon([*argv, "check", "water"])
        check("a clean input exits 0 and counts the whole system",
              code == 0 and out_text.splitlines()[-1]
              == "0 error(s), 0 warning(s) · 3 atoms, 10 electrons, charge 0, multiplicity 1",
              f"{code} {(out_text + err)!r}")

        draft("doublet", "! B97-3c Opt\n* xyz 0 2\n" + water + "*\n")
        code, out_text, err = _orcamon([*argv, "check", "doublet"])
        check("an even electron count cannot have an odd multiplicity",
              code == 1 and "error: 10 electrons cannot have multiplicity 2: "
                            "it needs an odd number" in out_text,
              f"{code} {(out_text + err)!r}")

        draft("scan", "! B97-3c Opt\n%geom\n  Scan\n    B 0 5 = 1.0, 2.0, 3\n  end\nend\n"
                      "* xyz 0 1\n" + water + "*\n")
        code, out_text, err = _orcamon([*argv, "check", "scan"])
        check("an atom number past the geometry names the group it came from",
              code == 1 and "error: atom 5 in `Scan B 0 5` is out of range: "
                            "the geometry has 3 atoms (0-2)" in out_text,
              f"{code} {(out_text + err)!r}")

        draft("missing", "! B97-3c Opt\n* xyzfile 0 1 missing.xyz\n")
        code, out_text, err = _orcamon([*argv, "check", "missing"])
        check("a geometry file that is not there is an error, not a silent skip",
              code == 1 and "error: missing.xyz: missing or not an XYZ file" in out_text,
              f"{code} {(out_text + err)!r}")

        draft("pal", "! B97-3c Opt\n%pal nprocs 100000 end\n* xyz 0 1\n" + water + "*\n")
        code, out_text, err = _orcamon([*argv, "check", "pal"])
        check("more processes than this machine has is a warning, not an error",
              code == 0 and any("warning:" in line
                                and "nprocs 100000 is more than this machine's" in line
                                for line in out_text.splitlines()),
              f"{code} {(out_text + err)!r}")

        draft("again", "! B97-3c Opt\n* xyz 0 1\n" + water + "*\n", out=True)
        code, doc, err = _json([*argv, "check", "again"])
        check("an output a run would overwrite is reported in the JSON",
              code == 0 and doc is not None and {"code": "output_exists",
                  "message": "job.out exists: running this job again overwrites it"}
              in doc["warnings"], f"{code} {doc} {err}")

        draft("boundary", "! QM/XTB B97-3c Opt\n%qmmm\n  QMAtoms {0 1} end\n"
                          "  Charge_Total 0\n  Mult_Total 1\nend\n* xyz 0 1\n" + water + "*\n")
        code, out_text, err = _orcamon([*argv, "check", "boundary"])
        check("a bond to a hydrogen across the QM boundary is named",
              code == 0 and "warning: QM atom 0 O is 0.96 Å from environment atom 2 H: "
                            "a bond to hydrogen crosses the QM boundary" in out_text,
              f"{code} {(out_text + err)!r}")

        code, doc, err = _json([*argv, "check", "doublet"])
        check("--json reports the parity code and the electron count",
              doc is not None and code == 1 and doc["errors"][0]["code"] == "parity"
              and doc["electrons"] == 10, f"{code} {doc} {err}")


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
            return _json(["--root", str(d), "--liveness", "mtime", "--no-cache", "check", str(d)])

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
        code_text, out_text, err_text = _orcamon(
            ["--root", str(freq), "--liveness", "mtime", "--no-cache", "check", str(freq)])
        check("a single-layer Freq computes neither Hessian numerically",
              doc is not None and doc["seed_hessian_displacements"] is None
              and doc["final_hessian_displacements"] is None
              and code_text == 0 and "numerical Hessian" not in out_text,
              f"{code} {doc} {code_text} {(out_text + err_text)!r}")


def test_check_counts_the_seed_hessian_of_an_optimization():
    print("\ncheck: the seed Hessian is counted only when the job optimizes (D7)")
    import tempfile
    from pathlib import Path

    G = "* xyz 0 1\nO 0 0 0\nO 1.4 0 0\n*\n"

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, body in (
                ("scan", "! B97-3c Opt\n%geom\n  Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\n"
                         "  Calc_Hess true\nend\n" + G),
                ("recalc", "! B97-3c Opt\n%geom\n  Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\n"
                           "  Recalc_Hess 5\nend\n" + G),
                ("freq", "! B97-3c NumFreq\n%geom\n  Calc_Hess true\n  NumHess true\nend\n" + G),
                ("tight", "! B97-3c TightOpt NumFreq\n%geom\n  Calc_Hess true\n"
                          "  NumHess true\nend\n" + G)):
            d = root / name
            d.mkdir()
            (d / "job.inp").write_text(body)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = _orcamon([*argv, "check", "scan"])
        check("a scan that keeps Calc_Hess warns and still exits 0",
              code == 0 and "warning: a relaxed scan keeps Calc_Hess or Recalc_Hess" in out,
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([*argv, "check", "recalc"])
        check("a scan that keeps Recalc_Hess warns too",
              code == 0 and "warning: a relaxed scan keeps Calc_Hess or Recalc_Hess" in out,
              f"{code} {(out + err)!r}")

        code, doc, err = _json([*argv, "check", "scan"])
        check("the scan warning has its own code",
              doc is not None and any(w["code"] == "scan_hessian" for w in doc["warnings"]),
              f"{code} {doc} {err}")

        code, doc, err = _json([*argv, "check", "freq"])
        check("a frequency-only job counts no seed Hessian",
              doc is not None and doc["seed_hessian_displacements"] is None
              and doc["final_hessian_displacements"] == 12 and doc["warnings"] == [],
              f"{code} {doc} {err}")

        code, out, err = _orcamon([*argv, "check", "freq"])
        check("and its text names no seed",
              code == 0 and "seed about" not in out, f"{code} {(out + err)!r}")

        code, doc, err = _json([*argv, "check", "tight"])
        check("an optimization with the same %geom counts the seed and the final",
              doc is not None and doc["seed_hessian_displacements"] == 6
              and doc["final_hessian_displacements"] == 12,
              f"{code} {doc} {err}")


def test_check_reads_the_qm_boundary():
    print("\ncheck: the QM boundary's cuts and the QM region's electron parity")
    import tempfile
    from pathlib import Path

    from test_monitor import SELECT_ATOMS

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

        code, doc, err = _json([*argv, "check", "q02"])
        warnings = [] if doc is None else doc["warnings"]
        check("a QM region with an odd electron count is named against its multiplicity",
              code == 0 and any(
                  w["code"] == "qm_parity" and w["message"] ==
                  "the QM region has 19 electrons (18 from its 3 atoms, 1 from link atoms, "
                  "charge 0): multiplicity 1 needs an even number" for w in warnings),
              f"{code} {doc} {err}")
        check("and its one clean C-C boundary cut is not warned about",
              not any(w["code"] == "qm_boundary_cut" for w in warnings), f"{warnings}")

        code, doc, err = _json([*argv, "check", "q02t"])
        warnings = [] if doc is None else doc["warnings"]
        check("the same region with multiplicity 2 needs no parity warning",
              code == 0 and not any(w["code"] == "qm_parity" for w in warnings),
              f"{code} {doc} {err}")

        code, doc, err = _json([*argv, "check", "q03"])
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

        code, doc, err = _json([*argv, "check", "q0"])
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


def test_boundary_hydrogens_are_one_warning():
    print("\ncheck: every bond to hydrogen the QM boundary cuts is one warning (D4)")
    import tempfile
    from pathlib import Path

    from test_monitor import DIMER_QMXTB_INP, PROPANE_QMXTB_INP

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "dimer"
        d.mkdir()
        (d / "job.inp").write_text(DIMER_QMXTB_INP.replace("QMAtoms {0:2}", "QMAtoms {0}"))
        code, doc, err = _json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                "check", "dimer"])
        boundary = [] if doc is None else [w for w in doc["warnings"]
                                           if w["code"] == "qm_boundary_h"]
        check("the two O-H bonds crossing the boundary make one finding, not two",
              code == 0 and len(boundary) == 1, f"{code} {doc} {err}")
        check("and it lists both pairs with their distances",
              len(boundary) == 1 and boundary[0]["message"] ==
              "2 bonds to hydrogen cross the QM boundary: "
              "0 O-1 H (0.96 Å), 0 O-2 H (0.96 Å)",
              f"{boundary}")

        p = root / "propane"
        p.mkdir()
        (p / "job.inp").write_text(PROPANE_QMXTB_INP)
        code, doc, err = _json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                "check", "propane"])
        boundary = [] if doc is None else [w for w in doc["warnings"]
                                           if w["code"] == "qm_boundary_h"]
        check("a longer boundary is still one finding, and the message counts the rest",
              code == 0 and len(boundary) == 1 and boundary[0]["message"] ==
              "8 bonds to hydrogen cross the QM boundary: "
              "0 C-3 H (1.09 Å), 0 C-4 H (1.09 Å), 0 C-5 H (1.09 Å), "
              "1 C-6 H (1.09 Å), 1 C-7 H (1.09 Å), 2 C-8 H (1.09 Å) and 2 more",
              f"{code} {boundary} {err}")


def test_connectivity_names_bonds_made_and_broken():
    print("\nconnectivity: the bonds a run formed and broke, from what it started with")
    import tempfile
    from pathlib import Path

    from test_monitor import _irc_tree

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
                          "FINAL SINGLE POINT ENERGY     -80.100000000", _DONE]) + "\n"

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
        _irc_tree(root / "irc")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, text, err = _orcamon([*argv, "connectivity", "c"])
        lines = text.splitlines()
        check("the changes are named from the first geometry to the latest, with both distances",
              code == 0 and lines[0] == "first printed geometry -> cycle 2: 1 bond formed, 1 broken"
              and "formed  2 O-3 O  3.10 -> 1.00 Å" in lines
              and "broken  1 C-2 O  1.34 -> 2.09 Å" in lines
              and lines[-1] == "bonds: under 1.2 × the sum of the two covalent radii (Cordero 2008), "
                               "1.0 Å between hydrogens",
              f"{code} {text!r}")

        code, text, err = _orcamon([*argv, "connectivity", "c", "--cycle", "1"])
        check("a cycle with no change reports only the count of bonds",
              code == 0 and text.splitlines()[0]
              == "first printed geometry -> cycle 1: no bond formed or broken (4 bonds)",
              f"{code} {text!r}")

        code, doc, err = _json([*argv, "connectivity", "c"])
        check("--json gives the same changes as atom numbers and rounded distances",
              doc is not None
              and doc["formed"] == [{"atoms": [2, 3], "elements": ["O", "O"],
                                     "before": 3.1, "after": 1.0}]
              and doc["broken"] == [{"atoms": [1, 2], "elements": ["C", "O"],
                                     "before": 1.342, "after": 2.088}]
              and doc["bonds"] == 4, f"{code} {doc} {err}")

        code, text, err = _orcamon([*argv, "connectivity", "irc", "--point", "1"])
        check("on a path, point 0 (the TS) is the baseline",
              code == 0 and text.splitlines()[0]
              == "IRC TS -> IRC forward 0: no bond formed or broken (2 bonds)",
              f"{code} {text!r}")

        code, text, err = _orcamon([*argv, "connectivity", "draft"])
        check("an output that printed no geometry has nothing to compare",
              code == 2 and "this output has printed no geometry yet" in err,
              f"{code} {text!r} {err!r}")

        code, text, err = _orcamon([*argv, "connectivity", "short"])
        check("two printed parts of the system are refused, not compared atom for atom",
              code == 2 and "the first printed geometry has 6 atoms and cycle 2 has 2" in err,
              f"{code} {text!r} {err!r}")

        code, text, err = _orcamon([*argv, "connectivity", "c", "--list"])
        lines = text.splitlines()
        current = ["current bonds (4):", "bond  0 C-1 C  1.500 Å", "bond  0 C-4 H  1.030 Å",
                   "bond  0 C-5 H  1.030 Å", "bond  2 O-3 O  1.000 Å"]
        at = next((k for k, line in enumerate(lines) if line == "current bonds (4):"), None)
        check("--list names every current bond in order, and the footer stays last",
              code == 0 and at is not None and lines[at:at + len(current)] == current
              and lines[-1] == "bonds: under 1.2 × the sum of the two covalent radii (Cordero 2008), "
                               "1.0 Å between hydrogens",
              f"{code} {text!r}")

        code, text, err = _orcamon([*argv, "connectivity", "c"])
        check("without --list the current bonds stay out of the text",
              code == 0 and "current bonds" not in text, f"{code} {text!r}")

        code, doc, err = _json([*argv, "connectivity", "c"])
        check("--json without --list has no current key",
              doc is not None and "current" not in doc, f"{code} {doc} {err!r}")

        code, doc, err = _json([*argv, "connectivity", "c", "--list"])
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

        code, out, err = _orcamon([*argv, "select", "sel", "--atoms", "5", "--molecule"])
        lines = out.splitlines()
        check("a picked atom's molecule: count, formula, ranges, no cuts, electrons and the focus command",
              code == 0 and lines[0] == "7 atoms C4H2S · sel · input geometry"
              and lines[1] == "atoms      {0:6}"
              and lines[2] == "cuts       none"
              and lines[3] == "electrons  42 with 0 H caps: even at charge 0"
              and lines[4].startswith("as focus   orcamon focus ") and lines[4].endswith(" --group 0:6"),
              f"{code} {out!r} {err!r}")

        code, doc, err = _json([*argv, "select", "sel", "--atoms", "0", "--ring", "0"])
        check("--json: the ring's atoms, formula, one clean cut, its electrons, the cap and no bond order",
              code == 0 and doc is not None and doc["atoms"] == [0, 1, 2] and doc["formula"] == "C3"
              and doc["cuts"] == [{"inside": 0, "outside": 3, "inside_element": "C",
                                   "outside_element": "C", "distance": 1.5, "clean": True,
                                   "reasons": [], "bond_order": None}]
              and doc["electrons"] == 19 and doc["caps"] == 1 and doc["orca"] == "{0:2}",
              f"{code} {doc} {err!r}")

        code, out, err = _orcamon([*argv, "select", "sel", "--atoms", "0:3"])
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
            code, doc, err = _json([*argv, "select", "sel", *extra])
            check(f"steps run in order: {why}",
                  code == 0 and doc is not None and doc["atoms"] == expected,
                  f"{code} {doc and doc.get('atoms')} {err!r}")

        code, doc, err = _json([*argv, "select", "sel", "--atoms", "5", "--molecule", "--cut", "0", "3"])
        check("a cut bond is never crossed by a walk",
              code == 0 and doc is not None and doc["atoms"] == [3, 4, 5, 6], f"{code} {doc and doc.get('atoms')} {err!r}")
        code, out, err = _orcamon([*argv, "select", "sel", "--atoms", "5", "--molecule",
                                   "--cut", "0", "4"])
        check("a cut that names no bond is refused with its distance",
              code == 2 and "--cut 0 4: atoms 0 and 4 are not bonded: 2.36 Å apart" in err,
              f"{code} {out!r} {err!r}")

        code, doc, err = _json([*argv, "select", "sel", "--atoms", "7", "--within", "3.6"])
        check("within R adds the atoms in range",
              code == 0 and doc is not None and doc["atoms"] == [1, 7, 8, 9], f"{code} {doc and doc.get('atoms')} {err!r}")
        code, doc, err = _json([*argv, "select", "sel", "--atoms", "7", "--invert"])
        check("invert takes every other atom",
              code == 0 and doc is not None and doc["atoms"] == [0, 1, 2, 3, 4, 5, 6, 8, 9],
              f"{code} {doc and doc.get('atoms')} {err!r}")

        code, out, err = _orcamon([*argv, "select", "sel", "--atoms", "0", "--side", "0", "1"])
        check("the side of a ring bond is refused",
              code == 2 and "the bond 0-1 is in a ring" in err, f"{code} {out!r} {err!r}")
        code, out, err = _orcamon([*argv, "select", "sel", "--atoms", "3", "--ring", "3"])
        check("an atom in no ring is refused, naming it",
              code == 2 and "atom 3 is in no ring" in err, f"{code} {out!r} {err!r}")
        code, out, err = _orcamon([*argv, "select", "sel", "--atoms", "0:12"])
        check("an atom outside the geometry is refused with its range",
              code == 2 and "atom 10 is out of range: the geometry has 10 atoms (0-9)" in err,
              f"{code} {out!r} {err!r}")
        code, out, err = _orcamon([*argv, "select", "sel"])
        check("no steps says what to select",
              code == 2 and "say what to select: --atoms, --name or --input, then the steps that change it" in err,
              f"{code} {out!r} {err!r}")

        code, doc, err = _json([*argv, "select", "sel", "--atoms", "0:3", "--clean-cuts"])
        check("clean-cuts grows until every cut bond is clean",
              code == 0 and doc is not None and doc["atoms"] == [0, 1, 2, 3, 4, 5, 6], f"{code} {doc and doc.get('atoms')} {err!r}")

        code, out, err = _orcamon([*argv, "select", "sel", "--atoms", "0", "--molecule"])
        check("one molecule has no pieces row", code == 0 and "pieces" not in out, f"{code} {out!r} {err!r}")
        code, out, err = _orcamon([*argv, "select", "sel", "--atoms", "0,7"])
        check("two molecules are a pieces row",
              code == 0 and "pieces     2, not bonded to each other" in out, f"{code} {out!r} {err!r}")

        code, doc, err = _json([*argv, "select", "qm", "--input"])
        check("--input takes the input's QMAtoms", code == 0 and doc is not None and doc["atoms"] == [7, 8, 9],
              f"{code} {doc and doc.get('atoms')} {err!r}")
        code, out, err = _orcamon([*argv, "select", "sel", "--input"])
        check("--input on an input with no QMAtoms is refused",
              code == 2 and "the input has no QMAtoms" in err, f"{code} {out!r} {err!r}")


def test_bond_orders_reach_connectivity_and_select():
    print("\nconnectivity and select name the bond-order disagreements (D10, D11)")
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
            + _CONVERGED + "\n" + _DONE + "\n")
        plain = root / "plain"
        plain.mkdir()
        (plain / "job.inp").write_text(_OPT_FREQ)
        (plain / "job.out").write_text(
            _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n" + _DONE + "\n")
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
        code, text, err = _orcamon([*argv, "connectivity", "bo"])
        lines = text.splitlines()
        at = next((k for k, line in enumerate(lines) if line == rule), None)
        check("the bond orders sit directly before the bond-rule line, weak and partial named",
              code == 0 and at is not None and at >= 3 and lines[at - 3:at] == [
                  "bond orders (Mayer, cycle 2): 2 pairs the distance rule reads otherwise",
                  "weak     0 O-2 H 0.96 Å: bonded by distance, bond order under 0.1",
                  "partial  1 H-2 H 1.52 Å: not bonded by distance, bond order 0.30"],
              f"{code} {text!r} {err!r}")

        code, doc, err = _json([*argv, "connectivity", "bo"])
        orders = doc.get("bond_orders") if doc else None
        check("--json carries the Mayer source, the point and both pairs",
              code == 0 and orders is not None and orders["source"] == "Mayer"
              and orders["point"] == "cycle 2" and len(orders["weak"]) == 1
              and orders["weak"][0]["atoms"] == [0, 2] and orders["weak"][0]["order"] == 0.0
              and len(orders["partial"]) == 1 and orders["partial"][0]["atoms"] == [1, 2]
              and orders["partial"][0]["order"] == 0.3,
              f"{code} {doc} {err!r}")

        code, text, err = _orcamon([*argv, "connectivity", "plain"])
        check("a run with no bond-order block prints no bond orders line",
              code == 0 and "bond orders" not in text, f"{code} {text!r} {err!r}")
        code, doc, err = _json([*argv, "connectivity", "plain"])
        check("and its JSON says bond_orders is null",
              code == 0 and doc is not None and doc["bond_orders"] is None,
              f"{code} {doc} {err!r}")

        first = root / "bo_first"
        first.mkdir()
        (first / "job.inp").write_text(_OPT_FREQ)
        (first / "job.out").write_text(
            _opt(1, [-80.00])
            + "  Mayer bond orders larger than 0.100000\n"
            + "B(  0-O ,  1-H ) :   0.9963 B(  1-H ,  2-H ) :   0.3000 \n\n"
            + "\n".join([_CYCLE.format(n=2), _coords(0.2),
                        "FINAL SINGLE POINT ENERGY     -80.100000000",
                        _TABLE.format(g=5e-3, c="YES")]) + "\n"
            + _CONVERGED + "\n" + _DONE + "\n")
        code, doc, err = _json([*argv, "connectivity", "bo_first"])
        orders = doc.get("bond_orders") if doc else None
        check("a block printed after an earlier cycle is used, and that point is named",
              code == 0 and orders is not None and orders["point"] == "cycle 1"
              and orders["weak"] == [{"atoms": [0, 2], "elements": ["O", "H"],
                                      "distance": 0.96, "order": 0.0}]
              and orders["partial"] == [{"atoms": [1, 2], "elements": ["H", "H"],
                                         "distance": 1.518, "order": 0.3}],
              f"{code} {doc} {err!r}")

        code, doc, err = _json([*argv, "select", "xtb_slurm", "--atoms", "0"])
        cuts = doc.get("cuts") if doc else None
        check("each select cut carries its Wiberg bond order",
              code == 0 and cuts is not None
              and [(c["inside"], c["outside"], c["bond_order"]) for c in cuts]
                  == [(0, 1, 0.9624), (0, 2, 0.95)],
              f"{code} {doc} {err!r}")

        code, text, err = _orcamon([*argv, "select", "xtb_slurm", "--atoms", "0"])
        rows = [line for line in text.splitlines() if line.startswith("           0 ")]
        check("the select text rows end with the bond order",
              code == 0 and rows == [
                  "           0 O-1 H 0.96 Å: hydrogen, bond order 0.96",
                  "           0 O-2 H 0.96 Å: hydrogen, bond order 0.95"],
              f"{code} {text!r} {err!r}")


def test_select_saves_and_lists_named_groups():
    print("\nselect: named groups live per job under the state directory, never in the job")
    import tempfile
    from pathlib import Path

    old_state = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "jobs"
        root.mkdir()
        sel, _ = _select_jobs(root)
        os.environ["XDG_STATE_HOME"] = str(Path(tmp) / "state")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        try:
            code, out, err = _orcamon([*argv, "select", "sel", "--list"])
            check("a job with nothing saved says so",
                  code == 0 and out.strip() == "no saved selections for sel", f"{code} {out!r} {err!r}")

            code, out, err = _orcamon([*argv, "select", "sel", "--atoms", "7:9", "--save", "guest"])
            check("saving a group prints its name", code == 0 and "saved      guest" in out,
                  f"{code} {out!r} {err!r}")
            code, out, err = _orcamon([*argv, "select", "sel", "--atoms", "7:9", "--save", "guest"])
            check("saving the same name again says it replaced it",
                  code == 0 and "saved      guest (replaced)" in out, f"{code} {out!r} {err!r}")

            code, out, err = _orcamon([*argv, "select", "sel", "--list"])
            check("--list names the group, its size and its ranges",
                  code == 0 and any(line.startswith("guest") and "3 atoms {7:9}" in line
                                    for line in out.splitlines()), f"{code} {out!r} {err!r}")

            code, doc, err = _json([*argv, "select", "sel", "--name", "guest", "--hydrogens"])
            check("a saved group is a step like any other",
                  code == 0 and doc is not None and doc["atoms"] == [7, 8, 9], f"{code} {doc and doc.get('atoms')} {err!r}")

            code, out, err = _orcamon([*argv, "select", "sel", "--delete", "guest"])
            check("--delete prints what it deleted", code == 0 and out.strip() == "deleted guest",
                  f"{code} {out!r} {err!r}")
            code, out, err = _orcamon([*argv, "select", "sel", "--name", "guest"])
            check("a deleted name is refused, naming the job",
                  code == 2 and "no selection named guest for sel" in err, f"{code} {out!r} {err!r}")
            _orcamon([*argv, "select", "sel", "--atoms", "7:9", "--save", "again"])
            code, out, err = _orcamon([*argv, "select", "sel", "--delete", "again", "--max-lines", "0"])
            check("--max-lines does not cut what --delete prints",
                  code == 0 and out.strip() == "deleted again", f"{code} {out!r} {err!r}")
            code, out, err = _orcamon([*argv, "select", "sel", "--list", "--atoms", "1"])
            check("--list takes no selection steps",
                  code == 2 and "--list and --delete take no selection steps" in err,
                  f"{code} {out!r} {err!r}")
            check("nothing was written into the job directory",
                  sorted(p.name for p in sel.iterdir()) == ["job.inp"],
                  f"{sorted(p.name for p in sel.iterdir())}")
        finally:
            if old_state is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = old_state


def test_focus_and_view_carry_a_group():
    print("\nthe group travels both ways: view prints it, focus --group queues it")
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import steer

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "jobs"
        root.mkdir()
        _select_jobs(root)
        os.environ["XDG_STATE_HOME"] = str(Path(tmp) / "state")
        file = str((root / "sel" / "job.inp").resolve())
        cli = lambda *a: _orcamon(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", *a])
        try:
            base = {
                "schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                "root": str(root.resolve()), "updated_unix_s": _time.time(),
                "job": {"label": "sel", "file": file},
                "geometry": {"shown": "input geometry", "following": True, "args": []},
                "atoms_shown": 10, "mode": None,
                "selection": [0],
                "selection_atoms": [{"atom": 0, "element": "C"}],
                "measurement": None,
                "group": [0, 1, 2, 5],
                "as_select": "orcamon select /r/w/job.inp --atoms 0:2,5",
                "as_measure": f"orcamon measure {file} 0",
                "as_xyz": f"orcamon geom {file}",
                "focus": None,
            }

            def view():
                code, out, err = _orcamon(["view"])
                return code, out.strip().split("\n"), err

            steer.write_json(steer.view_path(), base)
            code, lines, err = view()
            check("view prints the group after the elements row and the select command "
                  "directly before the measure command",
                  code == 0
                  and lines[lines.index("elements   C") + 1] == "group      4 atoms {0:2 5}"
                  and lines[lines.index("as select  orcamon select /r/w/job.inp --atoms 0:2,5")
                             + 1] == f"as measure orcamon measure {file} 0",
                  f"{code} {lines} {err!r}")

            older = {k: v for k, v in base.items() if k not in ("group", "as_select")}
            steer.write_json(steer.view_path(), older)
            code, lines, err = view()
            check("a document without the two keys prints neither row",
                  code == 0
                  and not any(line.startswith(("group ", "as select")) for line in lines)
                  and lines[-1] == f"as XYZ     orcamon geom {file}",
                  f"{code} {lines} {err!r}")

            code, out, err = cli("focus", "sel", "--group", "0:2", "--timeout", "0")
            request = steer.read_json(steer.focus_path(os.getpid()))
            check("focus --group queues the parsed, sorted group",
                  code == 0 and request is not None and request.get("group") == [0, 1, 2],
                  f"{code} {out!r} {err!r} {request}")

            code, out, err = cli("focus", "sel", "--group", "0:12", "--timeout", "0")
            check("a group atom outside the geometry is refused with the range",
                  code == 2 and "atom 10 is out of range: the geometry has 10 atoms (0-9)" in err,
                  f"{code} {out!r} {err!r}")

            code, out, err = cli("focus", "sel", "--timeout", "0")
            request = steer.read_json(steer.focus_path(os.getpid()))
            check("focus without --group queues a null group",
                  code == 0 and request is not None and request.get("group") is None,
                  f"{code} {out!r} {err!r} {request}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_runner_finds_orca_and_stops_what_it_started():
    print("\nthe runner: finding ORCA, starting it detached, stopping its tree")
    import socket
    import tempfile
    from pathlib import Path

    from orcamon.core import runner

    started = []
    with tempfile.TemporaryDirectory(prefix="orcamon_runner_") as tmp:
        root = Path(tmp)
        fake = _fake_orca(root / "bin")
        try:
            old_orca = os.environ.get("ORCAMON_ORCA")
            try:
                os.environ["ORCAMON_ORCA"] = str(fake)
                from_env = runner.find_orca()
            finally:
                if old_orca is None:
                    os.environ.pop("ORCAMON_ORCA", None)
                else:
                    os.environ["ORCAMON_ORCA"] = old_orca
            lone = root / "lone"
            lone.mkdir()
            (lone / "orca").write_text("#!/bin/sh\nexit 0\n")
            (lone / "orca").chmod(0o755)
            try:
                runner.find_orca(str(lone / "orca"))
                lone_message = ""
            except runner.RunError as exc:
                lone_message = str(exc)
            check("find_orca takes --orca then $ORCAMON_ORCA, and refuses a binary "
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


def test_run_starts_orca_only_when_it_should():
    print("\nrun: starts the fake ORCA only after the checks, and can be told not to")
    import tempfile
    from pathlib import Path

    from orcamon.core import runner

    started = []
    saved = {k: os.environ.get(k) for k in ("PATH", "XDG_STATE_HOME")}
    with tempfile.TemporaryDirectory(prefix="orcamon_cli_run_") as tmp:
        root = Path(tmp)
        try:
            # A state home of its own: `run` must not queue a focus into any
            # TUI that happens to be live on this machine.
            os.environ["XDG_STATE_HOME"] = str(root / "state")
            fake = _fake_orca(root / "orca_bin")
            water = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"

            def draft(name, first="", pal="", mult=1):
                d = root / name
                d.mkdir()
                (d / "job.inp").write_text(
                    first + pal + f"! B97-3c Opt\n* xyz 0 {mult}\n" + water + "*\n")
                return d

            draft("water")
            draft("fresh")
            draft("bad", mult=2)
            draft("fails", first="# FAKE_FAIL\n")
            draft("wide", pal="%pal nprocs 4 end\n")
            base = ["--root", str(root), "--liveness", "process", "--no-cache"]

            def run(*argv, local=True):
                return _orcamon([*base, "run", *argv, "--orca", str(fake),
                                 "--settle", "0.5", *(["--local"] if local else [])])

            def pid_of(text):
                first = text.splitlines()[0] if text else ""
                return int(first.split("pid ", 1)[1].split(",", 1)[0]) if "pid " in first else 0

            code, out, err = run("water")
            pid = pid_of(out)
            started.append(pid)
            try:
                comm = Path(f"/proc/{pid}/comm").read_text().strip()
            except OSError:
                comm = ""
            check("run water starts the fake ORCA detached, on its own input",
                  code == 0 and (out.splitlines() or [""])[0].startswith("started water: pid ")
                  and comm == "orca"
                  and "fake ORCA running job.inp" in (root / "water" / "job.out").read_text(),
                  f"{code} {out!r} {err!r} comm={comm!r}")

            code, doc, err = _json([*base, "show", "water"])
            check("show sees the started job running",
                  code == 0 and (doc or {}).get("job", {}).get("status") == "running",
                  f"{code} {doc} {err!r}")

            code, out, err = run("water")
            check("a second run is refused while the first is alive",
                  code == 2 and "water is already running" in err, f"{code} {out!r} {err!r}")

            runner.stop_tree([pid], 2.0)
            code, out, err = run("water")
            refused = code == 2 and "job.out exists: --rerun moves it to job.out.1 and runs again" in err
            code2, out2, err2 = run("water", "--rerun")
            pid2 = pid_of(out2)
            started.append(pid2)
            check("the old output is refused until --rerun, which keeps it as job.out.1",
                  refused and code2 == 0
                  and "fake ORCA running job.inp" in (root / "water" / "job.out.1").read_text()
                  and (root / "water" / "job.out").exists(),
                  f"{code} {out!r} {err!r} | {code2} {out2!r} {err2!r}")
            if pid2:
                runner.stop_tree([pid2], 2.0)

            code, out, err = run("fresh", "--dry-run")
            check("--dry-run says what would run, and writes nothing",
                  code == 0
                  and (out.strip().splitlines() or [""])[-1]
                  == f"would start: {fake.resolve()} job.inp in {root.resolve() / 'fresh'}"
                  and not (root / "fresh" / "job.out").exists()
                  and runner.driver_pids(root / "fresh", "job") == [],
                  f"{code} {out!r} {err!r}")

            code, out, err = run("bad")
            check("an input error is printed, and no ORCA is started",
                  code == 2
                  and "error: 10 electrons cannot have multiplicity 2: it needs an odd number" in out
                  and not (root / "bad" / "job.out").exists(),
                  f"{code} {out!r} {err!r}")

            code, out, err = run("fails")
            check("an ORCA that dies at once is reported with its tail and exit 1",
                  code == 1 and "ORCA finished by error termination in SCF" in out
                  and "ORCA exited with status 1 within 0.5 s" in err,
                  f"{code} {out!r} {err!r}")

            no_path = root / "no_path"
            no_path.mkdir()
            os.environ["PATH"] = str(no_path)
            try:
                code, out, err = run("wide")
            finally:
                if saved["PATH"] is None:
                    os.environ.pop("PATH", None)
                else:
                    os.environ["PATH"] = saved["PATH"]
            check("nprocs above 1 without mpirun on PATH is refused",
                  code == 2 and "nprocs 4 needs mpirun on PATH" in err
                  and not (root / "wide" / "job.out").exists(),
                  f"{code} {out!r} {err!r}")

            slurm_bin = root / "slurm_bin"
            slurm_bin.mkdir()
            (slurm_bin / "squeue").write_text("#!/bin/sh\nexit 0\n")
            (slurm_bin / "squeue").chmod(0o755)
            (slurm_bin / "sinfo").write_text("#!/bin/sh\necho node01\necho node02\n")
            (slurm_bin / "sinfo").chmod(0o755)
            os.environ["PATH"] = str(slurm_bin)
            try:
                code, out, err = run("fresh", local=False)
                without_local = code == 2 and "is not one of SLURM's nodes" in err
                code2, out2, err2 = run("fresh", "--local", "--dry-run")
            finally:
                if saved["PATH"] is None:
                    os.environ.pop("PATH", None)
                else:
                    os.environ["PATH"] = saved["PATH"]
            check("a login node is refused unless --local",
                  without_local and code2 == 0,
                  f"{code} {out!r} {err!r} | {code2} {out2!r} {err2!r}")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            still = [p for p in started if p and runner.alive(p)]
            if still:
                runner.stop_tree(still, 1.0)


def test_run_reads_a_per_root_environment():
    print("\nrun: a per-root .orcamon.env reaches the started job, process env wins")
    import tempfile
    from pathlib import Path

    from orcamon.core import runner
    from test_monitor import WATER_XYZ

    started = []
    saved = {k: os.environ.get(k)
             for k in ("XTBEXE", "OMP_STACKSIZE", "XDG_STATE_HOME")}
    with tempfile.TemporaryDirectory(prefix="orcamon_cli_env_") as tmp:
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
                return _orcamon([*base, "run", name, "--local", "--settle", "0.5",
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

            env_path = root / ".orcamon.env"
            env_path.write_text("# the project's xtb wrapper\n"
                                "XTBEXE=/opt/wrap/xtb\nOMP_STACKSIZE=9G\n")

            orca_job("a")
            code, out, err = run("a", "--orca", str(fake_orca))
            a_out = (root / "a" / "job.out").read_text()
            check("a variable set only in <root>/.orcamon.env reaches the ORCA job",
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

            _orcamon([*base, "new", str(root / "in.xyz"), "--charge", "0", "--mult", "1",
                      "--draft", str(root / "src"), "--no-focus"])
            _orcamon([*base, "derive", "src", "--crest", "ancopt", "--method", "gfnff",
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

            code, doc, err = _json([*base, "run", "g", "--local", "--settle", "0.5",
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


def test_the_env_file_also_resolves_the_binary():
    print("\nrun: <root>/.orcamon.env also names ORCAMON_ORCA/ORCAMON_CREST (ADR-0009)")
    import tempfile
    from pathlib import Path

    from test_monitor import WATER_XYZ

    saved = {k: os.environ.get(k)
             for k in ("PATH", "ORCAMON_ORCA", "ORCAMON_CREST", "XDG_STATE_HOME")}
    with tempfile.TemporaryDirectory(prefix="orcamon_cli_binary_") as tmp:
        root = Path(tmp)
        try:
            # A state home of its own, so no focus is queued into a live TUI.
            os.environ["XDG_STATE_HOME"] = str(root / "state")
            os.environ.pop("ORCAMON_ORCA", None)
            os.environ.pop("ORCAMON_CREST", None)
            fake_orca = _fake_orca(root / "orca_bin")
            fake_crest = _fake_program(root / "crest_bin", "crest")
            (root / "in.xyz").write_text(WATER_XYZ)
            # A PATH holding python3 -- so the stand-ins' shebang resolves --
            # and nothing named orca or crest.
            bin_dir = root / "path"
            bin_dir.mkdir()
            (bin_dir / "python3").symlink_to(sys.executable)
            os.environ["PATH"] = str(bin_dir)
            base = ["--root", str(root), "--liveness", "process", "--no-cache"]

            a = root / "a"
            a.mkdir()
            (a / "job.inp").write_text(
                "# FAKE_DONE\n! B97-3c Opt\n* xyz 0 1\n"
                "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
            _orcamon([*base, "new", str(root / "in.xyz"), "--charge", "0", "--mult", "1",
                      "--draft", str(root / "src"), "--no-focus"])
            _orcamon([*base, "derive", "src", "--crest", "ancopt", "--method", "gfnff",
                      "--threads", "2", "--draft", str(root / "cjob"), "--no-focus"])

            env_path = root / ".orcamon.env"
            env_path.write_text(f"ORCAMON_ORCA={fake_orca}\nORCAMON_CREST={fake_crest}\n")

            code, out, err = _orcamon([*base, "run", "a", "--local", "--dry-run",
                                       "--no-focus"])
            check("the env file's ORCAMON_ORCA is used, so --orca is not needed",
                  code == 0 and f"would start: {fake_orca.resolve()} " in out,
                  f"{code} {out!r} {err!r}")

            code, out, err = _orcamon([*base, "run", "cjob", "--local", "--dry-run",
                                       "--no-focus"])
            check("and its ORCAMON_CREST, so --crest is not needed",
                  code == 0 and str(fake_crest.resolve()) in out,
                  f"{code} {out!r} {err!r}")

            env_path.write_text("# nothing names a binary here\n")
            code, out, err = _orcamon([*base, "run", "cjob", "--local", "--dry-run",
                                       "--no-focus"])
            check("with no binary named anywhere, the refusal names the env file",
                  code == 2 and "crest not found" in err and str(env_path) in err,
                  f"{code} {out!r} {err!r}")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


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
            code, out, err = _orcamon([*argv, "show", "qxtb"])
            check("show names the XTBEXE from the process environment",
                  code == 0 and "external xtb  XTBEXE=/proc/wrap/xtb" in out,
                  f"{code} {out!r} {err!r}")
            code, doc, err = _json([*argv, "show", "qxtb"])
            check("show --json carries external_xtb, from the process",
                  doc is not None
                  and doc.get("external_xtb") == {"value": "/proc/wrap/xtb", "source": "process"},
                  f"{code} {doc} {err}")

            os.environ.pop("XTBEXE", None)
            (root / ".orcamon.env").write_text("XTBEXE=/file/wrap/xtb\n")
            code, out, err = _orcamon([*argv, "check", "qxtb"])
            check("check names the env-file XTBEXE with its source",
                  code == 0
                  and f"external xtb  XTBEXE=/file/wrap/xtb (from {root / '.orcamon.env'})" in out,
                  f"{code} {out!r} {err!r}")
            code, doc, err = _json([*argv, "check", "qxtb"])
            check("check --json carries external_xtb",
                  doc is not None and doc.get("external_xtb") == {
                      "value": "/file/wrap/xtb", "source": str(root / ".orcamon.env")},
                  f"{code} {doc} {err}")

            (root / ".orcamon.env").unlink()
            code, out, err = _orcamon([*argv, "show", "qxtb"])
            check("with nothing set the line says unset",
                  code == 0 and "external xtb  XTBEXE unset" in out,
                  f"{code} {out!r} {err!r}")

            code, doc, err = _json([*argv, "show", "qxtb"])
            check("the line raises no attention flag",
                  code == 0 and doc is not None and doc["job"]["status"] == "finished"
                  and doc["job"]["attention"] == [],
                  f"{code} {doc} {err}")

            plain = root / "plain"
            plain.mkdir()
            (plain / "job.inp").write_text(
                "! B97-3c Opt\n* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
            code, out, err = _orcamon([*argv, "show", "plain"])
            code2, doc2, err2 = _json([*argv, "show", "plain"])
            check("a job that does not call xtb gets neither line nor key",
                  "external xtb" not in out and doc2 is not None
                  and "external_xtb" not in doc2,
                  f"{code} {out!r} | {code2} {doc2} {err2}")

            qm = root / "qmxtb"
            qm.mkdir()
            (qm / "job.inp").write_text(
                "! QM/XTB B97-3c Opt\n%qmmm\n  QMAtoms { 0:2 }\nend\n"
                "* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
            code, out, err = _orcamon([*argv, "show", "qmxtb"])
            check("a QM/XTB keyword gets the line too",
                  code == 0 and "external xtb  XTBEXE unset" in out,
                  f"{code} {out!r} {err!r}")
        finally:
            if saved is None:
                os.environ.pop("XTBEXE", None)
            else:
                os.environ["XTBEXE"] = saved


def test_show_says_whether_the_run_had_xtbexe():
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

    with tempfile.TemporaryDirectory(prefix="orcamon_show_xtbexe_") as tmp:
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
            (root / ".orcamon.env").write_text("XTBEXE=/file/wrap/xtb\n")

            job("ran_with", header + set_line + done)
            code, out, err = _orcamon([*argv, "show", "ran_with"])
            check("an output with ORCA's line says the run had XTBEXE set, "
                  "whatever the caller and the file say",
                  code == 0 and "external xtb  this run had XTBEXE set" in out
                  and "XTBEXE=" not in out and "XTBEXE unset" not in out,
                  f"{code} {out!r} {err!r}")
            code, doc, err = _json([*argv, "show", "ran_with"])
            check("show --json carries xtbexe_set true beside the unchanged external_xtb",
                  code == 0 and doc["job"]["xtbexe_set"] is True
                  and doc.get("external_xtb") == {"value": "/proc/wrap/xtb",
                                                  "source": "process"},
                  f"{code} {doc} {err}")

            job("own_xtb", header + banner + done)
            code, out, err = _orcamon([*argv, "show", "own_xtb"])
            check("a call with no such line says the run used ORCA's own xtb",
                  code == 0 and "external xtb  this run used ORCA's own xtb" in out,
                  f"{code} {out!r} {err!r}")
            code, doc, err = _json([*argv, "show", "own_xtb"])
            check("show --json carries xtbexe_set false, external_xtb still the coming run's",
                  code == 0 and doc["job"]["xtbexe_set"] is False
                  and doc.get("external_xtb") == {"value": "/proc/wrap/xtb",
                                                  "source": "process"},
                  f"{code} {doc} {err}")

            job("no_output", None)
            code, out, err = _orcamon([*argv, "show", "no_output"])
            check("a job with no output prints the coming run's binary, as before",
                  code == 0 and "external xtb  XTBEXE=/proc/wrap/xtb" in out,
                  f"{code} {out!r} {err!r}")
            code, doc, err = _json([*argv, "show", "no_output"])
            check("and its xtbexe_set is null",
                  code == 0 and doc["job"]["xtbexe_set"] is None, f"{code} {doc} {err}")

            job("before_call", header)
            code, out, err = _orcamon([*argv, "show", "before_call"])
            check("an output that has not reached the call prints the coming run's binary",
                  code == 0 and "external xtb  XTBEXE=/proc/wrap/xtb" in out,
                  f"{code} {out!r} {err!r}")
            code, doc, err = _json([*argv, "show", "before_call"])
            check("and its xtbexe_set is null too",
                  code == 0 and doc["job"]["xtbexe_set"] is None, f"{code} {doc} {err}")

            job("plain", header + done, inp=other_inp)
            code, out, err = _orcamon([*argv, "show", "plain"])
            code2, doc2, err2 = _json([*argv, "show", "plain"])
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
    with tempfile.TemporaryDirectory(prefix="orcamon_run_xtbexe_") as tmp:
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
                return _orcamon([*base, "run", name, "--local", "--settle", "0.5",
                                 "--no-focus", "--orca", str(fake_orca)])

            env_path = root / ".orcamon.env"
            env_path.write_text(f"XTBEXE={root / 'wrap_xtb'}\n")
            make("with_env")
            code, out, err = run("with_env")
            gcode, gout, gerr = _orcamon([*base, "show", "with_env"])
            check("a run with an env file's XTBEXE, then show: this run had XTBEXE set",
                  code == 0 and gcode == 0
                  and "external xtb  this run had XTBEXE set" in gout,
                  f"{code} {out!r} {err!r} | {gcode} {gout!r} {gerr!r}")
            lcode, doc, lerr = _json([*base, "ls"])
            wcode, wdoc, werr = _json([*base, "wait", "with_env", "--until", "finished"])
            check("ls --json and wait --json carry the key for the job",
                  lcode == 0 and wcode == 0
                  and {j["label"]: j["xtbexe_set"] for j in doc["jobs"]} == {"with_env": True}
                  and [j["xtbexe_set"] for j in wdoc["jobs"]] == [True],
                  f"{lcode} {doc} {lerr} | {wcode} {wdoc} {werr}")

            env_path.unlink()
            make("without_env")
            code, out, err = run("without_env")
            gcode, gout, gerr = _orcamon([*base, "show", "without_env"])
            check("a run with no XTBEXE anywhere, then show: this run used ORCA's own xtb",
                  code == 0 and gcode == 0
                  and "external xtb  this run used ORCA's own xtb" in gout,
                  f"{code} {out!r} {err!r} | {gcode} {gout!r} {gerr!r}")
            gcode, doc, gerr = _json([*base, "show", "without_env"])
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

    from orcamon.core import runner

    with tempfile.TemporaryDirectory(prefix="orcamon_pidfile_") as tmp:
        d = Path(tmp)
        (d / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\nH 0 0 0\n*\n")
        (d / "job.out").write_text("CARTESIAN COORDINATES (ANGSTROEM)\n")
        pidfile = d / f"job{runner.PIDFILE_SUFFIX}"
        host = socket.gethostname()

        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        dead = gone.pid

        def show():
            return _json(["--root", str(d), "--liveness", "mtime", "--quiet-after", "999999",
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

    from orcamon.core import runner

    started = []
    with tempfile.TemporaryDirectory(prefix="orcamon_cli_stop_") as tmp:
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
                return _orcamon([*base, "run", *argv, "--orca", str(fake),
                                 "--settle", "0.5", "--local"])

            def pid_of(text):
                first = text.splitlines()[0] if text else ""
                return int(first.split("pid ", 1)[1].split(",", 1)[0]) if "pid " in first else 0

            code, out, err = run("water")
            pid = pid_of(out)
            started.append(pid)
            children = runner.descendants(pid)
            code2, out2, err2 = _orcamon([*base, "stop", "water", "--grace", "2"])
            check("stop water takes the driver and its sleep child and says so",
                  code == 0 and code2 == 0
                  and (out2.splitlines() or [""])[0].startswith(
                      "stopped water: SIGTERM to 2 processes (")
                  and len(children) == 1
                  and not runner.alive(pid) and not runner.alive(children[0]),
                  f"{code} {out!r} {err!r} | {code2} {out2!r} {err2!r} children={children}")

            code, out, err = _orcamon([*base, "stop", "water"])
            check("a second stop says there is no ORCA of that job running",
                  code == 2 and "water is not running: no ORCA in" in err
                  and "names job.inp" in err,
                  f"{code} {out!r} {err!r}")

            code, out, err = run("stubborn")
            pid = pid_of(out)
            started.append(pid)
            code2, doc, err2 = _json([*base, "stop", "stubborn", "--grace", "0.5"])
            doc = doc or {}
            terminated = doc.get("terminated") or []
            killed = doc.get("killed") or []
            check("stop --json reports what SIGTERM ended and what needed SIGKILL",
                  code == 0 and code2 == 0 and len(terminated) == 2 and len(killed) == 2
                  and not any(runner.alive(p) for p in terminated),
                  f"{code} {out!r} {err!r} | {code2} {doc} {err2!r}")

            from orcamon.cli import skill
            body = skill.body()
            check("the skill names run and stop, and no longer forbids stopping "
                  "on your own initiative",
                  "`orcamon run`" in body and "`orcamon stop`" in body
                  and "Never kill, signal, edit or resubmit a running job on your own initiative."
                  not in body,
                  f"run={'`orcamon run`' in body} stop={'`orcamon stop`' in body}")
        finally:
            still = [p for p in started if p and runner.alive(p)]
            if still:
                runner.stop_tree(still, 1.0)


def test_clean_removes_only_scratch():
    print("\nclean --scratch: the job's own scratch, dry-run first, --yes to delete")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory(prefix="orcamon_clean_") as tmp:
        d = Path(tmp)
        (d / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\nH 0 0 0\n*\n")
        (d / "job.out").write_text(_DONE + "\n")
        names = ("job.hess", "job.gbw", "job_D00001.gbw", "job_D00001.cosmo",
                 "job_extra.tmp", "other_D00001.gbw")
        for name in names:
            (d / name).write_text("")
        argv = ["--root", str(d), "--liveness", "mtime", "--no-cache", "clean", str(d)]

        code, out, err = _orcamon([*argv, "--scratch", "--dry-run"])
        check("--dry-run names the three scratch files and removes nothing",
              code == 0 and "would remove 3 file(s)" in out
              and all((d / name).exists() for name in ("job.inp", "job.out", *names)),
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([*argv, "--scratch"])
        check("without --yes it exits 2 and removes nothing",
              code == 2 and "refusing to delete without --yes" in err
              and all((d / name).exists() for name in ("job.inp", "job.out", *names)),
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([*argv, "--scratch", "--yes"])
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
        (d / "opt.out").write_text(_DONE + "\n")
        (d / "opt_ts.out").write_text(_DONE + "\n")
        for name in ("opt_D00001.gbw", "opt_ts.gbw", "opt_ts.tmp", "opt_ts_D00001.gbw"):
            (d / name).write_text("")
        base = ["--root", tmp, "--liveness", "mtime", "--no-cache"]

        code, doc, err = _json([*base, "clean", str(d / "opt.inp"), "--scratch", "--dry-run"])
        check("cleaning opt lists only opt's own scratch",
              code == 0 and doc is not None and doc["files"] == ["opt_D00001.gbw"],
              f"{code} {doc} {err}")

        code, doc, err = _json([*base, "clean", str(d / "opt_ts.inp"), "--scratch", "--dry-run"])
        check("cleaning opt_ts still claims its own scratch, not opt's",
              code == 0 and doc is not None
              and doc["files"] == ["opt_ts.tmp", "opt_ts_D00001.gbw"],
              f"{code} {doc} {err}")

        code, out, err = _orcamon([*base, "clean", str(d / "opt.inp"), "--scratch", "--yes"])
        check("--yes removes opt's scratch and leaves every other file alone",
              code == 0 and not (d / "opt_D00001.gbw").exists()
              and all((d / name).is_file() for name in
                      ("opt_ts.gbw", "opt_ts.tmp", "opt_ts_D00001.gbw", "opt.inp", "opt_ts.inp")),
              f"{code} {out!r} {err!r} {sorted(p.name for p in d.iterdir())}")


def test_slurm_names_what_the_login_node_cannot_see():
    print("\nSLURM: squeue's view of a job, and the fallbacks when it has none")
    import stat
    import time as _time
    from orcamon.core import liveness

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
                code, doc, err = _json([*argv, "show", name])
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
            code, out, err = _orcamon([*slurm, "show", "multi/a"])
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
            code, out, err = _orcamon([*slurm, "ls"])
            code2, out2, err2 = _orcamon([*slurm, "show", "scan_running"])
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
    from orcamon.core.liveness import parse_squeue
    rows = parse_squeue("1|RUNNING|/w|2026-09-28T10:00:00\n2|PENDING|/v|N/A\nnope\n3|x|relative|N/A\n")
    check("two good lines, two skipped", [(r[0], r[1], r[2]) for r in rows]
          == [("1", "RUNNING", Path("/w").resolve()), ("2", "PENDING", Path("/v").resolve())], f"{rows}")
    check("a start time is read, N/A is None", rows[0][3] is not None and rows[1][3] is None)


def test_liveness_names_the_job_not_only_the_directory():
    print("\nliveness names the job, not only the directory, and orcamon is not ORCA")
    import json
    import shutil
    import tempfile
    from pathlib import Path
    from orcamon.core.liveness import input_stem, is_orca_process

    check("only the driver and its modules count as ORCA",
          is_orca_process("orca") and is_orca_process("orca_scf_mpi")
          and not is_orca_process("orcamon") and not is_orca_process("orcabox"))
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
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            _code, doc, err = _json(["--root", str(root), "--liveness", "process",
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
        # `orcamon`, which is not an ORCA process.
        done = subprocess.run(
            [str(Path(sys.executable).with_name("orcamon")), "--liveness", "process",
             "--no-cache", "ls", "--json"],
            cwd=d, capture_output=True, text=True, timeout=60,
            env={**os.environ, "XDG_CACHE_HOME": cache, "HERDR_ENV": "0"})
        jobs = json.loads(done.stdout)["jobs"] if done.stdout else []
        check("orcamon does not count itself as the job's ORCA process",
              len(jobs) == 1 and jobs[0]["status"] == "stopped",
              f"{done.returncode} {done.stdout[:200]} {done.stderr[:200]}")


# --- the remote helper -------------------------------------------------------

# A stand-in for ssh in orcamon's tests: it drops ssh's options and the host
# and runs the command on this machine. Host `unreachable` fails the way ssh
# does; host `noisy` prints a login banner on stdout first.
_FAKE_SSH = '''#!/bin/sh
# A stand-in for ssh in orcamon's tests: it drops ssh's options and the host
# and runs the command on this machine. Host `unreachable` fails the way ssh
# does; host `noisy` prints a login banner on stdout first.
while [ $# -gt 0 ]; do
  case "$1" in
    -o|-O) shift 2 ;;
    -*) shift ;;
    *) break ;;
  esac
done
host="$1"; shift
if [ "$host" = "unreachable" ]; then
  echo "ssh: connect to host unreachable port 22: Connection refused" >&2
  exit 255
fi
[ "$host" = "noisy" ] && echo "Welcome to the cluster"
[ $# -eq 0 ] && exit 0
exec /bin/sh -c "$*"
'''


def _fake_ssh(directory):
    """Write the stand-in ssh above as `directory/ssh` (mode 755); returns it."""
    from pathlib import Path

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    ssh = directory / "ssh"
    ssh.write_text(_FAKE_SSH)
    ssh.chmod(0o755)
    return ssh


def _run_helper(request, path_env=None):
    """Run `core/remote_helper.py` the way `core/remote.py` will: its source
    and the request through the BOOT line's stdin. Returns `(header, chunks)`,
    each chunk a `(its header, the compressed bytes)` pair."""
    import json
    from pathlib import Path

    from orcamon.core import remote_helper

    source = Path(remote_helper.__file__).read_bytes()
    stdin = f"{len(source)}\n".encode() + source + json.dumps(request).encode()
    env = dict(os.environ)
    if path_env is not None:
        env["PATH"] = path_env
    done = subprocess.run([sys.executable, "-c", remote_helper.BOOT],
                          input=stdin, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=env)
    line, _, rest = done.stdout.partition(b"\n")
    header = json.loads(line.decode("utf-8"))
    chunks = []
    while rest:
        line, _, body = rest.partition(b"\n")
        meta = json.loads(line.decode("utf-8"))
        chunks.append((meta, body[:meta["zlen"]]))
        rest = body[meta["zlen"]:]
    return header, chunks


class _Remote:
    """The synthetic tree behind the stand-in ssh, the cache isolated.

    No real host is reached: `ORCAMON_SSH` is the script above and
    `ORCAMON_REMOTE_PYTHON` is this interpreter, so the remote side is this
    machine under a fake host name."""

    def __enter__(self):
        from pathlib import Path

        from orcamon.core import liveness, remote

        self._tmp = tempfile.TemporaryDirectory(prefix="orcamon_remote_")
        base = Path(self._tmp.name)
        self._env = {k: os.environ.get(k) for k in (
            "XDG_CACHE_HOME", "ORCAMON_ROOT", "COLUMNS",
            "ORCAMON_SSH", "ORCAMON_REMOTE_PYTHON")}
        os.environ["XDG_CACHE_HOME"] = str(base / "cache")
        os.environ.pop("ORCAMON_ROOT", None)
        os.environ["COLUMNS"] = "120"
        os.environ["ORCAMON_SSH"] = str(_fake_ssh(base / "bin"))
        os.environ["ORCAMON_REMOTE_PYTHON"] = sys.executable
        self.root = base / "tree"
        self.dirs = _tree(self.root)
        liveness.PROBES["test"] = _AliveProbe
        _AliveProbe.ALIVE = {self.dirs["scan_running"]}
        self.spec = f"fakehost:{self.root}"
        self.mirror = remote.Mirror(remote.parse_spec(self.spec))
        return self

    def __exit__(self, *exc):
        from orcamon.core import liveness

        liveness.PROBES.pop("test", None)
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()


def test_the_remote_helper_answers_in_its_protocol():
    print("\nthe remote helper: 3.6 source, listing, chunks, squeue, processes")
    import ast
    import time as _time
    import zlib
    from pathlib import Path

    from orcamon.core import discovery, liveness, remote_helper, runner

    source = Path(remote_helper.__file__).read_text()
    newer = (":=", "capture_output", "text=True", "from __future__", "dataclasses",
             "fromisoformat", "removeprefix", "removesuffix", "=}",
             "import orcamon", "from orcamon", "from .")
    try:
        ast.parse(source, feature_version=(3, 6))
        parses = True
        why = ""
    except SyntaxError as exc:
        parses = False
        why = str(exc)
    found = [text for text in newer if text in source]
    check("the source parses as Python 3.6 and uses nothing newer",
          parses and not found, f"parses={parses} {why} found={found}")

    names = ("orca", "orca_scf_mpi", "orcamon", "orca2", "xorca", "")
    check("the helper shares discovery's generated-input rule and liveness's ORCA names",
          remote_helper.GENERATED_INP_RE.pattern == discovery._GENERATED_INP_RE.pattern
          and all(remote_helper.is_orca_process(n) == liveness.is_orca_process(n) for n in names),
          f"pattern={remote_helper.GENERATED_INP_RE.pattern} "
          f"names={[(n, remote_helper.is_orca_process(n), liveness.is_orca_process(n)) for n in names]}")

    with tempfile.TemporaryDirectory(prefix="orcamon_helper_") as tmpdir:
        tmp = Path(tmpdir)
        tree = tmp / "tree"
        dirs = _tree(tree)
        (dirs["ts/final"] / "start.xyz").write_text("1\n\nO 0 0 0\n")
        with open(dirs["opt_done"] / "big.xyz", "wb") as f:
            f.truncate(remote_helper.MAX_SIDE_FILE_BYTES + 1)
        expected = {
            "B97-3c_XTB /pair/freq.inp", "B97-3c_XTB /pair/opt.inp", "B97-3c_XTB /pair/opt.out",
            "broken/job.inp", "broken/job.out", "not_yet/job.inp",
            "opt_done/job.inp", "opt_done/job.out",
            "opt_maxiter/job.inp", "opt_maxiter/job.out",
            "scan_done/job.inp", "scan_done/job.out",
            "scan_profile/job.inp", "scan_profile/job.out",
            "scan_running/job.inp", "scan_running/job.out",
            "ts/final/job.inp", "ts/final/job.out", "ts/final/start.xyz",
        }
        header, chunks = _run_helper(
            {"protocol": 1, "root": str(tree), "known": {}, "budget": 1 << 30})
        check("the listing is every job file in the tree, and no side-file over the limit",
              header["protocol"] == 1 and header["root"] == os.path.realpath(tree)
              and set(header["files"]) == expected and len(expected) == 19,
              f"{sorted(header['files'])}")

        total = sum((tree / rel).stat().st_size for rel in expected)
        whole = all(
            zlib.decompress(blob) == (tree / meta["path"]).read_bytes()
            and meta["offset"] == 0 and meta["replace"] is True
            for meta, blob in chunks)
        check("the whole tree is planned, complete, and sent as compressed whole files",
              header["chunks"] == 19 == len(chunks) and header["complete"] is True
              and whole and header["pending"] == total,
              f"chunks={header['chunks']}/{len(chunks)} complete={header['complete']} "
              f"pending={header['pending']} total={total} whole={whole}")

        again, nothing = _run_helper(
            {"protocol": 1, "root": str(tree), "known": header["files"], "budget": 1 << 30})
        check("a second request knowing the listing sends nothing",
              again["chunks"] == 0 and nothing == []
              and again["complete"] is True and again["pending"] == 0,
              f"{again['chunks']} {len(nothing)} {again['complete']} {again['pending']}")

        fakebin = tmp / "fakebin"
        fakebin.mkdir()
        running, queued = tree / "scan_running", tree / "not_yet"
        squeue = fakebin / "squeue"
        squeue.write_text("#!/bin/sh\n"
                          f"echo '123|RUNNING|{running}|2026-10-02T10:00:00'\n"
                          f"echo '124|PENDING|{queued}|N/A'\n"
                          "echo '125|RUNNING|/nonexistent/elsewhere|N/A'\n")
        squeue.chmod(0o755)
        started = _time.mktime(_time.strptime("2026-10-02T10:00:00", "%Y-%m-%dT%H:%M:%S"))
        with_squeue, _ = _run_helper(
            {"protocol": 1, "root": str(tree), "known": header["files"]},
            path_env=f"{fakebin}{os.pathsep}{os.environ['PATH']}")
        emptybin = tmp / "emptybin"
        emptybin.mkdir()
        without_squeue, _ = _run_helper(
            {"protocol": 1, "root": str(tree), "known": header["files"]},
            path_env=str(emptybin))
        expected_squeue = {
            "present": True, "ok": True, "error": None,
            "entries": [
                ["123", "RUNNING", os.path.realpath(running), started],
                ["124", "PENDING", os.path.realpath(queued), None],
                ["125", "RUNNING", "/nonexistent/elsewhere", None],
            ]}
        check("squeue is read when it is on PATH, and its absence is not an error",
              with_squeue["squeue"] == expected_squeue
              and without_squeue["squeue"] ==
              {"present": False, "ok": False, "error": None, "entries": []},
              f"with={with_squeue['squeue']} without={without_squeue['squeue']}")

        draft = tmp / "draft"
        draft.mkdir()
        (draft / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\nO 0 0 0\n*\n")
        fake = _fake_orca(tmp / "bin")
        pids = []
        try:
            pid, code, tail = runner.start_orca(fake, draft, "job", 0.5)
            pids.append(pid)
            running_now, _ = _run_helper(
                {"protocol": 1, "root": str(tree), "known": header["files"]})
            entries = [entry for entry in running_now["processes"]
                       if entry[0] == "orca" and entry[1] == os.path.realpath(draft)]
            check("a fake ORCA on this machine is reported with its start and args",
                  code is None and any(abs(entry[2] - _time.time()) < 30
                                       and "job.inp" in entry[3] for entry in entries),
                  f"code={code} tail={tail} processes={running_now['processes']}")
        finally:
            runner.stop_tree(pids, 1.0)


def test_a_remote_root_is_mirrored():
    print("\nthe mirror: specs, the first sync, appends, replacements, removals, budget, errors")
    import hashlib
    import shutil

    from orcamon.core import remote
    from orcamon.core.cache import cache_dir

    with _Remote() as t:
        check("HOST:PATH parses, and a local path that happens to hold a colon stays local",
              remote.parse_spec("cluster:/scratch/jobs") == remote.RemoteSpec("cluster", "/scratch/jobs")
              and remote.parse_spec("me@cluster:jobs") == remote.RemoteSpec("me@cluster", "jobs")
              and remote.parse_spec("cluster:") == remote.RemoteSpec("cluster", "")
              and remote.parse_spec("/abs/a:b") is None
              and remote.parse_spec("dir/a:b") is None
              and remote.parse_spec("plain") is None)

        expected_root = (cache_dir() / "remote" / "fakehost"
                         / f"tree-{hashlib.sha1(str(t.root).encode()).hexdigest()[:8]}")
        expected = {
            "B97-3c_XTB /pair/freq.inp", "B97-3c_XTB /pair/opt.inp", "B97-3c_XTB /pair/opt.out",
            "broken/job.inp", "broken/job.out", "not_yet/job.inp",
            "opt_done/job.inp", "opt_done/job.out",
            "opt_maxiter/job.inp", "opt_maxiter/job.out",
            "scan_done/job.inp", "scan_done/job.out",
            "scan_profile/job.inp", "scan_profile/job.out",
            "scan_running/job.inp", "scan_running/job.out",
            "ts/final/job.inp", "ts/final/job.out",
        }
        first = t.mirror.sync()
        mirrored = {str(p.relative_to(t.mirror.root)) for p in t.mirror.root.rglob("*")
                    if p.is_file() and not p.name.startswith(".orcamon-")}
        identical = all((t.mirror.root / rel).read_bytes() == (t.root / rel).read_bytes()
                        for rel in expected)
        check("the first sync fills D6's mirror root with all 18 files, byte for byte",
              t.mirror.root == expected_root and first.complete
              and mirrored == expected and identical,
              f"root={t.mirror.root} want={expected_root} complete={first.complete} "
              f"missing={sorted(expected - mirrored)} extra={sorted(mirrored - expected)} "
              f"identical={identical}")

        second = t.mirror.sync()
        check("a second sync sends no file bytes and reports no change",
              second.raw_bytes == 0 and second.changed is False, f"{second}")

        inode = (t.mirror.root / "opt_done" / "job.out").stat().st_ino
        with open(t.root / "opt_done" / "job.out", "ab") as f:
            f.write(("x" * 999 + "\n").encode())
        appended = t.mirror.sync()
        check("an appended .out sends only the new bytes and keeps its inode",
              appended.raw_bytes == 1000
              and (t.mirror.root / "opt_done" / "job.out").read_bytes()
              == (t.root / "opt_done" / "job.out").read_bytes()
              and (t.mirror.root / "opt_done" / "job.out").stat().st_ino == inode,
              f"raw={appended.raw_bytes} inode={inode}")

        old_inode = (t.mirror.root / "scan_done" / "job.out").stat().st_ino
        replacement = t.root / "scan_done" / ".replacement"
        replacement.write_text("short\n")
        os.replace(replacement, t.root / "scan_done" / "job.out")
        t.mirror.sync()
        content = (t.mirror.root / "scan_done" / "job.out").read_text()
        new_inode = (t.mirror.root / "scan_done" / "job.out").stat().st_ino
        check("a source .out replaced through os.replace restarts the mirror with a new inode",
              content == "short\n" and new_inode != old_inode,
              f"content={content!r} inode={old_inode}->{new_inode}")

        shutil.rmtree(t.root / "not_yet")
        removed = t.mirror.sync()
        expected.discard("not_yet/job.inp")
        check("a source directory that is gone leaves the mirror",
              not (t.mirror.root / "not_yet").exists() and removed.changed is True,
              f"exists={(t.mirror.root / 'not_yet').exists()} changed={removed.changed}")

        shutil.rmtree(t.mirror.root)
        rebuilt = t.mirror.sync(budget=4096)
        mirrored = {str(p.relative_to(t.mirror.root)) for p in t.mirror.root.rglob("*")
                    if p.is_file() and not p.name.startswith(".orcamon-")}
        identical = all((t.mirror.root / rel).read_bytes() == (t.root / rel).read_bytes()
                        for rel in expected)
        drift = abs((t.mirror.root / "opt_done" / "job.out").stat().st_mtime
                    - (t.root / "opt_done" / "job.out").stat().st_mtime)
        check("a small budget takes several calls, still completes, and keeps the mtimes",
              rebuilt.calls >= 3 and rebuilt.complete
              and mirrored == expected and identical and drift < 2,
              f"calls={rebuilt.calls} complete={rebuilt.complete} "
              f"missing={sorted(expected - mirrored)} extra={sorted(mirrored - expected)} "
              f"identical={identical} drift={drift:.3f}")

        def message(mirror):
            try:
                mirror.sync()
            except remote.RemoteError as exc:
                return str(exc)
            return None

        unreachable = message(remote.Mirror(remote.RemoteSpec("unreachable", str(t.root))))
        noisy = message(remote.Mirror(remote.RemoteSpec("noisy", str(t.root))))
        os.environ["ORCAMON_REMOTE_PYTHON"] = "/nonexistent/python3"
        try:
            no_python = message(t.mirror)
        finally:
            os.environ["ORCAMON_REMOTE_PYTHON"] = sys.executable
        missing = message(remote.Mirror(
            remote.RemoteSpec("fakehost", "/nonexistent/orcamon-test")))
        wanted = [
            (unreachable, "cannot reach unreachable over ssh"),
            (unreachable, "orcamon connect unreachable"),
            (noisy, "answered something orcamon cannot read"),
            (no_python, "has no /nonexistent/python3"),
            (missing, "no such directory: /nonexistent/orcamon-test"),
        ]
        check("each failure is a RemoteError that says what to do",
              all(text is not None and needle in text for text, needle in wanted),
              f"unreachable={unreachable!r} noisy={noisy!r} "
              f"no_python={no_python!r} missing={missing!r}")

        found = remote.Mirror.containing(t.mirror.root / "opt_done" / "job.inp")
        check("a mirror path names its mirror; a source path names none",
              found is not None and found.root == t.mirror.root
              and found.spec == t.mirror.spec
              and remote.Mirror.containing(t.root / "opt_done") is None,
              f"found={None if found is None else (str(found.root), str(found.spec))}")

        check("clock skew is the round trip's midpoint minus the remote's clock",
              remote.clock_skew(100.0, 102.0, 50.0) == 51.0)


def test_a_remote_root_knows_what_runs_there():
    print("\nthe remote's liveness: its squeue, its process table, the local mtime mode")
    import time as _time

    from orcamon.core import liveness, runner

    with _Remote() as t:
        fakebin = t.root.parent / "fakebin"
        fakebin.mkdir()
        squeue = fakebin / "squeue"
        squeue.write_text("#!/bin/sh\n"
                          f"echo '123|RUNNING|{t.dirs['scan_running']}|2026-10-02T10:00:00'\n"
                          f"echo '124|PENDING|{t.dirs['not_yet']}|N/A'\n"
                          "echo '125|RUNNING|/nonexistent/elsewhere|N/A'\n")
        squeue.chmod(0o755)

        saved = os.environ.get("PATH", "")
        try:
            os.environ["PATH"] = f"{fakebin}{os.pathsep}{saved}"
            t.mirror.sync()
        finally:
            os.environ["PATH"] = saved
        probe = t.mirror.probe("auto")
        snap = probe.snapshot()
        job = liveness.lookup(snap, probe, t.mirror.root / "scan_running", "job")
        started = _time.mktime(_time.strptime("2026-10-02T10:00:00", "%Y-%m-%dT%H:%M:%S"))
        check("the remote's squeue names the mirrored job, moved by the clock skew",
              job.alive is True and job.source == "slurm" and job.sched_id == "123"
              and job.since is not None and abs(job.since - started) < 2,
              f"{probe.name} {job}")

        queued = liveness.lookup(snap, probe, t.mirror.root / "not_yet", "job")
        inside = t.mirror.root.resolve()
        check("a pending remote job is queued, and every key of the snapshot is in the mirror",
              queued.alive is False and queued.queued is True and queued.sched_id == "124"
              and all(key == inside or inside in key.parents for key in snap),
              f"{queued} keys={sorted(map(str, snap))}")

        emptybin = t.root.parent / "emptybin"
        emptybin.mkdir()
        pids = []
        try:
            fake = _fake_orca(t.root.parent / "bin")
            pid, _code, _tail = runner.start_orca(fake, t.dirs["not_yet"], "job", 0.5)
            pids.append(pid)
            os.environ["PATH"] = str(emptybin)
            t.mirror.sync()
            process_probe = t.mirror.probe("auto")
            process_snap = process_probe.snapshot()
            running = liveness.lookup(process_snap, process_probe,
                                      t.mirror.root / "not_yet", "job")
            done = liveness.lookup(process_snap, process_probe,
                                   t.mirror.root / "opt_done", "job")
            check("without squeue the remote's process table names the running job",
                  process_probe.name == "process" and running.alive is True
                  and running.source == "process" and running.stems == frozenset({"job"})
                  and done.alive is False and done.source == "process",
                  f"{process_probe.name} {running} {done}")
        finally:
            os.environ["PATH"] = saved
            runner.stop_tree(pids, 1.0)

        try:
            os.environ["PATH"] = str(emptybin)
            t.mirror.sync()
            slurm_probe = t.mirror.probe("slurm")
            quiet = liveness.lookup(slurm_probe.snapshot(), slurm_probe,
                                    t.mirror.root / "opt_done", "job")
            mtime_probe = t.mirror.probe("mtime")
            check("mtime stays a local probe, and explicit slurm reads the mirrored queue",
                  isinstance(mtime_probe, liveness.MtimeProbe) and slurm_probe.name == "slurm"
                  and quiet.alive is None,
                  f"{type(mtime_probe).__name__} {slurm_probe.name} {quiet}")
        finally:
            os.environ["PATH"] = saved


def test_commands_answer_on_a_remote_root():
    print("\na remote root: the read commands, the refusals, connect, and the view path")
    import threading
    import time as _time

    from orcamon.core import steer
    from test_monitor import SYNTHETIC_OUTPUT

    with _Remote() as t:
        root, spec, mirror = t.root, t.spec, t.mirror
        R = ["--root", spec, "--liveness", "mtime"]
        L = ["--root", str(root), "--liveness", "mtime"]

        code_r, doc_r, err_r = _json([*R, "ls"])
        code_l, doc_l, err_l = _json([*L, "ls"])
        labels = ["B97-3c_XTB /pair/freq", "B97-3c_XTB /pair/opt", "broken", "not_yet",
                  "opt_done", "opt_maxiter", "scan_done", "scan_profile", "scan_running",
                  "ts/final"]
        jobs_r = (doc_r or {}).get("jobs", [])
        jobs_l = (doc_l or {}).get("jobs", [])
        keys = {k for j in jobs_r for k in j} - {"path", "last_output_age_s"}

        def ages_close(r, l):
            a, b = r["last_output_age_s"], l["last_output_age_s"]
            return (a is None) == (b is None) and (a is None or abs(a - b) <= 5)

        same = (len(jobs_r) == len(jobs_l) == len(labels)
                and [j["label"] for j in jobs_r] == labels
                and all(all(r[k] == l[k] for k in keys) for r, l in zip(jobs_r, jobs_l))
                and all(ages_close(r, l) for r, l in zip(jobs_r, jobs_l)))
        check("ls answers the same on HOST:PATH as locally, paths and ages aside",
              code_r == 1 and code_l == 1 and same
              and (doc_r or {}).get("root") == str(mirror.root.resolve()),
              f"{code_r}/{code_l} equal={same} root={(doc_r or {}).get('root')} "
              f"want={mirror.root.resolve()} err={err_r}{err_l}")

        code, doc, err = _json([*R, "show", str(root / "opt_done")])
        job = (doc or {}).get("job") or {}
        check("show takes the remote path and answers from the mirror",
              code == 0 and job.get("label") == "opt_done"
              and job.get("path") == str((mirror.root / "opt_done").resolve())
              and job.get("status") == "finished",
              f"{code} {job.get('path')} {job.get('status')} {err}")

        code, doc, err = _json(["--liveness", "mtime", "show",
                                str(mirror.root / "opt_done" / "job.inp")])
        job = (doc or {}).get("job") or {}
        check("a mirror path is a handle: show reads it with no --root",
              code == 0 and job.get("label") == "opt_done"
              and job.get("status") == "finished",
              f"{code} {job.get('label')} {job.get('status')} {err}")

        def append_later():
            _time.sleep(0.5)
            with open(t.dirs["scan_running"] / "job.out", "ab") as f:
                f.write(SYNTHETIC_OUTPUT[
                    len(SYNTHETIC_OUTPUT.split("VIBRATIONAL FREQUENCIES")[0]):].encode())

        code, doc, err = _json([*R, "wait", "opt_done", "--until", "done", "--timeout", "5"])
        first_met = (doc or {}).get("met")
        thread = threading.Thread(target=append_later)
        thread.start()
        try:
            code2, doc2, err2 = _json([*R, "wait", "scan_running", "--until", "done",
                                       "--interval", "0.2", "--timeout", "10"])
        finally:
            thread.join()
        job2 = ((doc2 or {}).get("jobs") or [{}])[0]
        check("wait on the remote root sees the append the remote tree gets",
              code == 0 and first_met == ["opt_done"] and code2 == 0
              and (doc2 or {}).get("met") == ["scan_running"]
              and job2.get("status") == "finished",
              f"{code} {first_met} / {code2} {(doc2 or {}).get('met')} "
              f"{job2.get('status')} err={err}{err2}")

        tmp = t.root.parent
        refused = [
            [*R, "edit", "opt_done", "--rotate-bond", "0", "1", "10", "-o", str(tmp / "x.xyz")],
            [*R, "check", "opt_done"],
            [*R, "run", "opt_done", "--dry-run"],
            [*R, "stop", "opt_done"],
            [*R, "displace", "opt_done", "--mode", "6"],
        ]
        results = []
        for argv in refused:
            code, out, err = _orcamon(argv)
            results.append((code, err))
        check("edit, check, run, stop and displace refuse a remote root, and write nothing",
              all(code == 2 and "works only on a local root" in err for code, err in results)
              and not (tmp / "x.xyz").exists(),
              f"{results}")

        code, out, err = _orcamon(["--root", f"unreachable:{root}", "ls"])
        check("a host orcamon cannot reach exits 2 and says how to connect",
              code == 2 and "cannot reach unreachable over ssh" in err
              and "orcamon connect unreachable" in err,
              f"{code} {err}")

        code, out, err = _orcamon(["connect", "fakehost"])
        code2, out2, err2 = _orcamon(["connect", "unreachable", "--check"])
        check("connect opens (or reuses) a connection; --check only looks",
              code == 0 and out.startswith("connected to fakehost")
              and code2 == 2 and "no open connection to unreachable" in err2,
              f"{code} {out[:80]!r} / {code2} {err2!r}")

        view = steer.view_path()
        steer.write_json(view, {"schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                                "root": str(mirror.root.resolve()), "job": None,
                                "updated_unix_s": _time.time()})
        try:
            code, out, err = _orcamon(["view"])
        finally:
            view.unlink(missing_ok=True)
        lines = out.splitlines()
        check("view names the remote root it is a mirror of",
              code == 0 and bool(lines)
              and f"watching {spec} (mirrored at {mirror.root.resolve()})" in lines[0],
              f"{code} {lines[:1]} {err}")


def test_derive_clean_and_files_refuse_a_remote_root():
    print("\na remote root: derive, clean and files refuse like edit does")
    with _Remote() as t:
        R = ["--root", t.spec, "--liveness", "mtime"]
        tmp = t.root.parent
        (t.root / "opt_done" / "job_D00009.gbw").write_text("")

        code, out, err = _orcamon([*R, "derive", "opt_done", "--no-focus",
                                   "--draft", str(tmp / "drv")])
        check("derive refuses the remote root and writes no draft",
              code == 2 and "works only on a local root" in err
              and not (tmp / "drv").exists(),
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([*R, "clean", "opt_done", "--scratch", "--yes"])
        check("clean refuses the remote root and deletes no scratch",
              code == 2 and "works only on a local root" in err
              and (t.root / "opt_done" / "job_D00009.gbw").exists(),
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([*R, "files", "opt_done"])
        check("files refuses the remote root",
              code == 2 and "works only on a local root" in err,
              f"{code} {out!r} {err!r}")


def test_the_tui_watches_a_remote_root():
    print("\nthe TUI on a remote root: the first sync fills it in, `r` syncs again")
    import asyncio
    import time as _time

    from orcamon.tui.app import MonitorApp
    from test_monitor import SYNTHETIC_OUTPUT

    labels = {"B97-3c_XTB /pair/freq", "B97-3c_XTB /pair/opt", "broken", "not_yet",
              "opt_done", "opt_maxiter", "scan_done", "scan_profile", "scan_running",
              "ts/final"}

    async def drive(t):
        t.mirror.root.mkdir(parents=True, exist_ok=True)
        app = MonitorApp(t.mirror.root, liveness="mtime", graphics="text",
                         notify_mode="off", mirror=t.mirror)
        async with app.run_test(size=(180, 50)) as pilot:
            deadline = _time.monotonic() + 15
            while (not (app.jobs and all(job.parsed for job in app.jobs))
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            check("the first sync fills the table with every job, parsed",
                  {job.label for job in app.jobs} == labels
                  and all(job.parsed for job in app.jobs),
                  f"{sorted(job.label for job in app.jobs)}")

            check("the header says the mirror synced",
                  app.sub_title.startswith(f"fakehost:{t.root} · synced "), app.sub_title)

            with open(t.dirs["scan_running"] / "job.out", "ab") as f:
                f.write(SYNTHETIC_OUTPUT[
                    len(SYNTHETIC_OUTPUT.split("VIBRATIONAL FREQUENCIES")[0]):].encode())
            await pilot.press("r")
            deadline = _time.monotonic() + 10
            job = None
            while _time.monotonic() < deadline:
                job = next((j for j in app.jobs if j.label == "scan_running"), None)
                if job is not None and job.status.value == "finished":
                    break
                await pilot.pause(0.05)
            check("`r` re-syncs, and the append the remote tree got is finished",
                  job is not None and job.status.value == "finished",
                  None if job is None else job.status.value)

    with _Remote() as t:
        asyncio.run(drive(t))


# --- the shipped skill -------------------------------------------------------

_SKILL_PLACEHOLDERS = {"JOB": "opt_done", "REGEX": "FINAL", "COND": "done", "N": "3"}
_SHELL_OPERATORS = {">", ">>", "|", "&&", ";", "&", "2>&1"}


def _skill_mentions(text):
    """Every `orcamon <word>` the body uses as a command: inline in
    backticks, or at the start of a line inside a fenced block."""
    import re
    inline = re.findall(r"`orcamon ([a-z][a-z-]*)", text)
    fenced = []
    in_block = False
    for line in text.splitlines():
        if line.startswith("```"):
            in_block = not in_block
            continue
        m = re.match(r"\s*orcamon ([a-z][a-z-]*)", line) if in_block else None
        if m:
            fenced.append(m.group(1))
    return set(inline) | set(fenced)


def _skill_examples(text, placeholders=None):
    """(argv, expected exit) for every `orcamon ...` line in a fenced block.
    A trailing `# exit N` states a non-zero exit; any other comment, and
    anything after a shell operator, is not part of the command."""
    import re
    import shlex
    placeholders = _SKILL_PLACEHOLDERS if placeholders is None else placeholders
    found, in_block = [], False
    for line in text.splitlines():
        if line.startswith("```"):
            in_block = not in_block
            continue
        if not in_block or not line.strip().startswith("orcamon "):
            continue
        command, _, comment = line.partition("#")
        m = re.search(r"exit (\d+)", comment)
        words = shlex.split(command)
        cut = next((i for i, w in enumerate(words) if w in _SHELL_OPERATORS), len(words))
        argv = [placeholders.get(w, w) for w in words[1:cut]]
        found.append((line.strip(), argv, int(m.group(1)) if m else 0))
    return found


def test_the_skill_names_every_command():
    print("\nthe skill names every command, and only commands that exist")
    from orcamon.cli import build_parser, skill, subcommands
    body = skill.body()
    registered = set(subcommands(build_parser()))
    mentioned = _skill_mentions(body)
    check("every registered command appears in the hand-written body",
          registered <= mentioned, f"missing {sorted(registered - mentioned)}")
    check("every `orcamon <word>` in it is a registered command",
          mentioned <= registered, f"unknown {sorted(mentioned - registered)}")


def test_the_skill_examples_run():
    print("\nevery example in the skill runs, with the exit code it states")
    from orcamon.cli import skill
    check("the skill has runnable examples", len(_skill_examples(skill.body())) >= 5,
          f"{len(_skill_examples(skill.body()))}")
    with _Tree() as t:
        # Only jobs with nothing wrong, so an example's exit states the
        # command's behaviour rather than the tree's contents. The displace
        # recipe needs a job whose final Hessian has a normal mode and a
        # `<stem>.hess`, so the harness supplies `modes_all` for JOB.
        clean = t.root.parent / "clean"
        clean.mkdir()
        for name in ("opt_done", "scan_profile", "ts"):
            os.rename(t.root / name, clean / name)
        _displace_job(clean)
        (clean / "modes_all" / "job.hess").write_text("hessian\n")
        examples = _skill_examples(
            skill.body(), {**_SKILL_PLACEHOLDERS, "JOB": "modes_all",
                           "DIR": str(clean / "escape_draft")})
        saved_state = os.environ.get("XDG_STATE_HOME")
        os.environ["XDG_STATE_HOME"] = str(clean.parent / "state")
        try:
            for line, argv, expected in examples:
                try:
                    code, out, err = _orcamon(["--root", str(clean), "--liveness", "process", *argv])
                except Exception as exc:  # noqa: BLE001 -- a raise is the failure being tested
                    check(f"`{line}` runs", False, repr(exc))
                    continue
                check(f"`{line}` exits {expected}", code == expected, f"exit {code}: {(out + err)[:300]}")
        finally:
            if saved_state is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved_state


def test_the_skill_describes_like_and_levels():
    print("\nthe skill describes --like, ls --levels and the view group line")
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    new_jobs = (root / "src" / "orcamon" / "skill" / "new-jobs.md").read_text(encoding="utf-8")
    terms = ["--like", "ls --levels", "same system"]
    check("new-jobs.md names --like, ls --levels and the same-system rule",
          all(term in new_jobs for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in new_jobs))
    skill_md = (root / "src" / "orcamon" / "skill" / "SKILL.md").read_text(encoding="utf-8")
    check("SKILL.md explains the group line and --help",
          "`group` line" in skill_md and "orcamon CMD --help" in skill_md,
          "the group line or the --help row is missing")
    scenario = json.loads((root / "docs" / "skill-evals" / "derive_like.json").read_text(encoding="utf-8"))
    keys = ["skills", "query", "setup", "files", "expected_behavior"]
    check("the derive_like scenario parses",
          all(key in scenario for key in keys),
          "missing: " + ", ".join(key for key in keys if key not in scenario))


def test_the_skill_reference_matches_the_parser():
    print("\nthe generated reference lists every command and every flag")
    import argparse
    from orcamon.cli import build_parser, skill, subcommands
    parser = build_parser()
    reference = skill.reference(parser)
    missing = []
    for name, sub in subcommands(parser).items():
        if f"### orcamon {name}" not in reference:
            missing.append(name)
        for action in sub._actions:
            if isinstance(action, argparse._HelpAction):
                continue
            for flag in action.option_strings:
                if flag not in reference:
                    missing.append(f"{name} {flag}")
    for action in parser._actions:
        for flag in action.option_strings:
            if flag not in ("-h", "--help", "--version") and flag not in reference:
                missing.append(flag)
    check("nothing registered is missing from it", not missing, f"{missing}")
    check("and it ends with the exit codes", "### Exit codes" in reference and "`4`: wait timed out" in reference)


def test_every_command_module_is_registered():
    print("\nevery command module is in the registration list, and every listed command has a parser")
    import importlib
    import pkgutil

    from orcamon.cli import build_parser, subcommands
    from orcamon.cli import commands as package
    from orcamon.cli.commands._shared import Command

    registered = [cmd.name for cmd in package.COMMANDS]
    modules = {}
    undeclared = []
    for info in pkgutil.iter_modules(package.__path__):
        # A command module is told from a shared one by its name: a shared
        # module's starts with an underscore, so no hand-kept list can drift.
        if info.name.startswith("_"):
            continue
        module = importlib.import_module(f"{package.__name__}.{info.name}")
        command = getattr(module, "COMMAND", None)
        if isinstance(command, Command):
            modules[info.name] = command.name
        else:
            undeclared.append(info.name)
    check("every command module declares its command", not undeclared,
          f"no COMMAND in {sorted(undeclared)}")
    check("every command module is in the registration list",
          set(modules.values()) <= set(registered),
          f"missing {sorted(set(modules.values()) - set(registered))}")
    check("every registered command has a module of its own",
          set(registered) <= set(modules.values()),
          f"no module for {sorted(set(registered) - set(modules.values()))}")
    parsers = subcommands(build_parser())
    check("every listed command has a parser",
          set(registered) <= set(parsers),
          f"no parser for {sorted(set(registered) - set(parsers))}")


def test_skill_install_and_check():
    print("\nskill install writes a stamped copy; --check says current, stale or absent")
    import tempfile
    from pathlib import Path
    from orcamon import __version__
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        where = ["--project", str(project)]
        path = project / ".claude" / "skills" / "orcamon" / "SKILL.md"
        code, out, err = _orcamon(["skill", "--check", *where])
        check("absent: --check exits 2", code == 2, out + err)
        code, out, err = _orcamon(["skill", "install", *where])
        check("install writes it and prints the path", code == 0 and out.strip() == str(path) and path.exists(),
              out + err)
        text = path.read_text()
        check("with the version in its frontmatter",
              text.startswith("---\nname: orcamon\n") and f"orcamon_version: {__version__}" in text.split("---")[1])
        code, out, err = _orcamon(["skill"])
        check("and otherwise exactly what `orcamon skill` prints",
              text.replace(f"metadata:\n  orcamon_version: {__version__}\n", "") == out, "")
        code, out, err = _orcamon(["skill", "--check", *where])
        check("current: --check exits 0", code == 0, out + err)
        reference = path.parent / "reference.md"
        check("install writes reference.md beside SKILL.md",
              reference.exists() and reference.read_text().startswith("# orcamon command reference"),
              out + err)
        code, out, err = _orcamon(["skill", "--file", "reference.md"])
        unknown_code, unknown_out, unknown_err = _orcamon(["skill", "--file", "nope.md"])
        check("`skill --file NAME` prints one file, and an unknown name exits 2",
              code == 0 and out.startswith("# orcamon command reference") and unknown_code == 2,
              out + err + unknown_out + unknown_err)
        check("the unknown name is refused in the message's own words, with no prefix",
              unknown_out == "" and unknown_err.startswith("no skill file 'nope.md': SKILL.md"),
              unknown_err)
        reference.unlink()
        code, out, err = _orcamon(["skill", "--check", *where])
        check("a missing file: --check exits 1 and says so",
              code == 1 and "is missing" in out, out + err)
        path.write_text(text.replace("## Waiting", "## Waiting (edited)"))
        code, out, err = _orcamon(["skill", "--check", *where])
        check("edited: --check exits 1", code == 1 and "differs" in out, out)
        path.write_text(text.replace(f"orcamon_version: {__version__}", "orcamon_version: 0.0.1"))
        code, out, err = _orcamon(["skill", "--check", *where])
        check("stale: --check exits 1 naming both versions",
              code == 1 and f"installed skill is 0.0.1, orcamon is {__version__}" in out, out)
        path.write_text("---\nname: my-own\n---\nmine\n")
        code, out, err = _orcamon(["skill", "install", *where])
        check("someone else's SKILL.md is not overwritten", code == 2 and path.read_text().endswith("mine\n"), err)
        code, out, err = _orcamon(["skill", "install", "--force", *where])
        check("unless --force", code == 0 and "orcamon_version" in path.read_text())


def test_the_skill_is_general():
    print("\nthe shipped skill says nothing about this repository")
    from orcamon.cli import build_parser, skill
    text = skill.full_text(build_parser())
    deny = ("masterThesis", "computational/C", "C8_", "orca_io", "homelab")
    found = [word for word in deny if word in text]
    check("none of this repository's names or paths", not found, f"{found}")


def test_the_skill_follows_the_authoring_guide():
    print("\nthe skill is split into a short SKILL.md and topic files")
    import re
    from orcamon.cli import build_parser, skill

    files = skill.files()
    all_files = skill.all_files(build_parser())
    skill_md = files["SKILL.md"]
    counts = {name: len(text.splitlines()) for name, text in files.items()}
    check("SKILL.md is at most 300 lines", counts["SKILL.md"] <= 300, f"{counts['SKILL.md']}")
    longest = max(counts, key=counts.get)
    check("every file is at most 500 lines", counts[longest] <= 500,
          f"{longest}: {counts[longest]}")
    missing = [name for name, text in files.items()
               if counts[name] > 100 and "## Contents" not in text.splitlines()[:20]]
    check("every file over 100 lines opens with `## Contents`", not missing, f"{missing}")
    unlinked = [name for name in all_files
                if name != "SKILL.md" and f"({name})" not in skill_md]
    check("SKILL.md links every other file", not unlinked, f"{unlinked}")
    linked = [name for name, text in files.items()
              if name != "SKILL.md" and re.search(r"\]\([^)]*\.md\)", text)]
    check("no topic file links another markdown file", not linked, f"{linked}")
    front = skill_md.split("---")[1]
    name = re.search(r"^name:\s*(\S+)\s*$", front, re.M)
    check("the frontmatter name is lowercase, digits and hyphens",
          name is not None and re.fullmatch(r"[a-z0-9-]{1,64}", name.group(1)) is not None,
          f"{name.group(1) if name else None}")
    description = re.search(r"^description:\s*(.+)$", front, re.M)
    text = description.group(1) if description else ""
    check("the description is at most 1024 characters, in the third person",
          bool(text) and len(text) <= 1024 and text.split()[0].endswith("s"),
          f"{len(text)} characters")
    expected = {"SKILL.md", "monitoring.md", "new-jobs.md", "editing.md",
                "building.md", "crest.md", "barrier.md", "ts-search.md",
                "canonical-layout.md"}
    check("the hand-written files are exactly the ones the split names",
          set(files) == expected, f"{sorted(files)}")


def _adr_cite(number):
    """An `ADR-NNNN` citation, assembled so this file's own examples are never
    read as citations: the check scans the test tier, and a literal example
    here would be flagged as dangling."""
    return "ADR-%04d" % int(number)


def adr_problems(root):
    """The ADR hygiene problems under `root`, each a string naming what is
    wrong: a `docs/adr/` numeric prefix shared by more than one file, or an
    `ADR-NNNN` citation in the source tier (`src/`) or the test tier (`tests/`)
    that does not resolve to exactly one ADR file, named by its path. `root` is
    a checkout, so the check runs as well on a synthetic tree. The docs tier is
    skipped on purpose: `docs/agents/domain.md` teaches ADR usage with a
    made-up citation, and scanning it would flag a teaching example."""
    import re
    from pathlib import Path

    root = Path(root)
    adr_dir = root / "docs" / "adr"
    by_number = {}
    for path in sorted(adr_dir.glob("*.md")) if adr_dir.is_dir() else []:
        match = re.match(r"(\d+)", path.name)
        if match:
            by_number.setdefault(int(match.group(1)), []).append(path.name)

    problems = []
    for number, names in sorted(by_number.items()):
        if len(names) > 1:
            problems.append(
                f"ADR number {_adr_cite(number)} is shared by {', '.join(names)}")

    citation = re.compile(r"ADR-(\d{4})(?!\d)")
    for tier in ("src", "tests"):
        base = root / tier
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix in {".pyc", ".pyo"}:
                continue
            if any(part == "__pycache__" or part.endswith(".egg-info")
                   for part in path.parts):
                continue
            rel = path.relative_to(root)
            text = path.read_text(encoding="utf-8", errors="ignore")
            for number in citation.findall(text):
                names = by_number.get(int(number), [])
                if len(names) == 0:
                    problems.append(f"{rel}: {_adr_cite(number)} matches no ADR")
                elif len(names) > 1:
                    problems.append(
                        f"{rel}: {_adr_cite(number)} matches {len(names)} ADRs")
    return problems


def test_adr_citations_and_numbers_are_sound():
    print("\nADR numbers are unique and every ADR citation resolves")
    import tempfile
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    problems = adr_problems(root)
    check("the real checkout has no ADR collision or dangling citation",
          not problems, "; ".join(problems))

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        (tree / "docs" / "adr").mkdir(parents=True)
        (tree / "docs" / "adr" / "0001-first.md").write_text("# first\n")
        (tree / "docs" / "adr" / "0002-second.md").write_text("# second\n")
        (tree / "docs" / "adr" / "0002-collision.md").write_text("# collision\n")
        (tree / "docs" / "agents").mkdir(parents=True)
        (tree / "docs" / "agents" / "domain.md").write_text(
            f"a teaching example, {_adr_cite(7)}\n")
        (tree / "src").mkdir()
        (tree / "src" / "mod.py").write_text(
            f"see {_adr_cite(1)}, {_adr_cite(2)} and {_adr_cite(9)}\n")
        (tree / "tests").mkdir()
        (tree / "tests" / "test_mod.py").write_text(f"checks {_adr_cite(8)}\n")

        problems = adr_problems(tree)
        check("a shared numeric prefix is named, with its files",
              any("0002" in p and "collision" in p and "second" in p for p in problems),
              f"{problems}")
        check("a citation to a shared prefix is ambiguous, named by path",
              any("mod.py" in p and _adr_cite(2) in p for p in problems), f"{problems}")
        check("a dangling citation in the source tier is named by path",
              any("mod.py" in p and _adr_cite(9) in p for p in problems), f"{problems}")
        check("a dangling citation in the test tier is named by path",
              any("test_mod.py" in p and _adr_cite(8) in p for p in problems),
              f"{problems}")
        check("a resolvable citation is not flagged",
              not any(_adr_cite(1) in p for p in problems), f"{problems}")
        check("a docs-tier teaching example is not scanned",
              not any(_adr_cite(7) in p for p in problems), f"{problems}")

        (tree / "docs" / "adr" / "0002-collision.md").unlink()
        (tree / "docs" / "adr" / "0004-gap.md").write_text("# fourth\n")
        (tree / "src" / "mod.py").write_text(f"see {_adr_cite(1)} and {_adr_cite(2)}\n")
        (tree / "tests" / "test_mod.py").unlink()
        check("a corrected tree with a numbering gap is green",
              not adr_problems(tree), f"{adr_problems(tree)}")


def test_a_job_knows_its_program_and_log():
    print("\na job carries its program and the file that stands for it")
    import tempfile
    from pathlib import Path
    from orcamon.core import cache
    from orcamon.core.discovery import JobRef
    from orcamon.core.job import Job
    from orcamon.core.parser import JobState

    with tempfile.TemporaryDirectory() as tmp:
        P = Path(tmp)
        (P / "job.inp").write_text("! B97-3c SP\n* xyz 0 1\nH 0 0 0\n*\n")
        job = Job.from_ref(JobRef(P, "job", "x"), P)
        check("a ref's program and log reach the job's state, and ORCA's file is its input",
              job.state.program == "orca" and job.file == P / "job.inp"
              and job.out_path == P / "job.out",
              f"{job.state.program} {job.file} {job.out_path}")

        logless = JobState(path=P, stem="x", program="xtb")
        check("a state with no log is neither saved to nor restored from the cache",
              cache.save(logless) is False and cache.restore(logless) is False)

        job = Job(P, "job", P)
        job.parsed = True
        job.state.cycle = 5
        job.set_log("job.out")
        check("set_log names a newly found log and drops what was parsed for the old one",
              job.state.log_name == "job.out" and job.parsed is False and job.state.cycle == 0,
              f"{job.state.log_name} {job.parsed} {job.state.cycle}")


def test_a_directory_names_its_runs():
    print("\na directory names the xtb and CREST runs it holds")
    import os
    import tempfile
    import time
    from pathlib import Path
    from orcamon.core.discovery import other_runs, probe_log
    from test_monitor import (
        CREST_CONFORMERS_XYZ, CREST_DONE_LOG, CREST_HEAD, CREST_KILLED_LOG,
        WATER_XYZ, XTB_BANNER, XTB_FAIL_LOG, XTB_OPT_LOG,
    )

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "xtb_opt.out").write_text(XTB_OPT_LOG)
        (d / "xtb_fail.out").write_text(XTB_FAIL_LOG)
        (d / "crest.out").write_text(CREST_DONE_LOG)
        (d / "orca.out").write_text(
            "                                 * O   R   C   A *\n" + XTB_BANNER)
        (d / "crest_xtb.out").write_text(CREST_HEAD + "   * xtb version 6.7.1\n")
        got = (probe_log(d / "xtb_opt.out"), probe_log(d / "xtb_fail.out"),
               probe_log(d / "crest.out"), probe_log(d / "orca.out"),
               probe_log(d / "crest_xtb.out"))
        check("a log is told by its banner, and an xtb one by its namespace",
              got == (("xtb", None), ("xtb", "fast"), ("crest", None),
                      (None, None), ("crest", None)),
              f"{got}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "crest.out").write_text(CREST_DONE_LOG)
        (d / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)
        (d / "wbo").write_text("")
        (d / "xtbrestart").write_text("")
        got = other_runs(d, os.listdir(d), [])
        check("a CREST log under any name is the directory's one CREST run",
              got == [("crest", "crest", "crest.out")], f"{got}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "slurm-123.out").write_text(XTB_OPT_LOG)
        (d / "xtbopt.xyz").write_text(WATER_XYZ)
        (d / ".xtboptok").write_text("")
        got = other_runs(d, os.listdir(d), [])
        check("an xtb log named by SLURM is the directory's xtb run",
              got == [("xtb", "slurm-123", "slurm-123.out")], f"{got}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / ".fast.xtboptok").write_text("")
        (d / "fast.xtbopt.xyz").write_text(WATER_XYZ)
        (d / "xtbopt.xyz").write_text(WATER_XYZ)
        got = other_runs(d, os.listdir(d), [])
        check("without a log, xtb's fixed-name files give one run per namespace",
              got == [("xtb", "fast", None), ("xtb", "xtb", None)], f"{got}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "job.inp").write_text("! XTB Opt\n* xyz 0 1\nH 0 0 0\n*\n")
        (d / "job.out").write_text(XTB_OPT_LOG)
        (d / "xtbrestart").write_text("")
        got = other_runs(d, os.listdir(d), ["job"])
        check("an ORCA job's .out is never probed and its files give no run",
              got == [], f"{got}")

    script = 'cd "$(dirname "$0")"\n/opt/crest/crest mol.xyz --gfnff > crest.out 2>&1\n'
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "run.sh").write_text(script)
        (d / "mol.xyz").write_text(WATER_XYZ)
        with_coord = other_runs(d, os.listdir(d), [])
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "run.sh").write_text(script)
        without_coord = other_runs(d, os.listdir(d), [])
    check("a launcher naming a program and an existing structure is a not-run job",
          with_coord == [("crest", "crest", None)] and without_coord == [],
          f"{with_coord} {without_coord}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        now = time.time()
        (d / "old.out").write_text(CREST_KILLED_LOG)
        os.utime(d / "old.out", (now - 100, now - 100))
        (d / "new.out").write_text(CREST_DONE_LOG)
        os.utime(d / "new.out", (now, now))
        got = other_runs(d, os.listdir(d), [])
        check("the newest CREST log is the run, an older one is ignored",
              got == [("crest", "new", "new.out")], f"{got}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "run.log").write_text(XTB_OPT_LOG)
        got = other_runs(d, os.listdir(d), ["run"])
        check("a run whose stem is an ORCA stem gains its program",
              got == [("xtb", "run.xtb", "run.log")], f"{got}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "xtb.out").write_text("")
        got = other_runs(d, os.listdir(d), [])
        check("an empty candidate log alone is no run", got == [], f"{got}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "xtbopt.log").write_text(XTB_OPT_LOG)
        got = other_runs(d, os.listdir(d), [])
        check("xtbopt.log is a program file, never a log",
              got == [("xtb", "xtb", None)], f"{got}")


def _runs_tree(root):
    """The ORCA, xtb and CREST jobs XC6's test reads: a finished and a killed
    CREST run (with one scratch directory), a SLURM-named xtb run, an ORCA job
    sharing its directory with an xtb run, a launcher for a run not started,
    and a directory that is no job at all (D2, D5)."""
    from pathlib import Path
    from test_monitor import (
        CREST_CONFORMERS_XYZ, CREST_DONE_LOG, CREST_KILLED_LOG, WATER_XYZ,
        XTB_FAIL_LOG, XTB_OPT_LOG,
    )

    root = Path(root)

    def write(rel, text):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    write("crest_done/crest.out", CREST_DONE_LOG)
    write("crest_done/crest_conformers.xyz", CREST_CONFORMERS_XYZ)
    write("crest_done/crest_best.xyz", WATER_XYZ)
    write("crest_done/MDFILES/xtbopt.xyz", WATER_XYZ)
    write("crest_killed/crest.out", CREST_KILLED_LOG)
    write("crest_killed/crest_conformers.xyz", CREST_CONFORMERS_XYZ)
    write("xtb_slurm/slurm-7.out", XTB_OPT_LOG)
    write("xtb_slurm/xtbopt.xyz", WATER_XYZ)
    write("xtb_slurm/mol.xyz", WATER_XYZ)
    write("mixed/job.inp", "! B97-3c SP\n* xyz 0 1\nH 0 0 0\n*\n")
    write("mixed/run.log", XTB_FAIL_LOG)
    write("notrun/run.sh",
          'cd "$(dirname "$0")"\n/opt/crest/crest mol.xyz --gfnff > crest.out 2>&1\n')
    write("notrun/mol.xyz", WATER_XYZ)
    write("nothing/mol.xyz", WATER_XYZ)
    write("orca/job.inp", "! B97-3c SP\n* xyz 0 1\nH 0 0 0\n*\n")


def test_xtb_and_crest_runs_are_jobs():
    print("\ndiscover, resolution and the TUI find xtb and CREST runs")
    import tempfile
    from pathlib import Path
    from orcamon.core.discovery import discover
    from orcamon.core.job import Job

    labels = ["crest_done", "crest_killed", "mixed/fast", "mixed/job",
              "notrun", "orca", "xtb_slurm"]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        root.mkdir()
        _runs_tree(root)
        refs = discover(root)
        check("discover labels every ORCA, xtb and CREST job",
              [r.label for r in refs] == labels, f"{[r.label for r in refs]}")
        check("each ref carries its program and its log",
              {r.label: (r.program, r.log) for r in refs} == {
                  "crest_done": ("crest", "crest.out"),
                  "crest_killed": ("crest", "crest.out"),
                  "mixed/fast": ("xtb", "run.log"),
                  "mixed/job": ("orca", None),
                  "notrun": ("crest", None),
                  "orca": ("orca", None),
                  "xtb_slurm": ("xtb", "slurm-7.out")},
              f"{ {r.label: (r.program, r.log) for r in refs} }")
        check("a CREST run's scratch directory is not entered",
              not any("MDFILES" in r.label for r in refs))

        saved = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            args = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
            code, out, err = _orcamon(
                [*args, "show", str(root / "xtb_slurm" / "slurm-7.out")])
            check("a run's log path resolves and names the run",
                  code == 0 and out.splitlines()[:1] == ["xtb_slurm"],
                  f"{code} {out[:200]} {err[:200]}")
            code, out, err = _orcamon([*args, "show", str(root / "crest_done")])
            check("a CREST run resolves by its directory",
                  code == 0 and out.splitlines()[:1] == ["crest_done"],
                  f"{code} {out[:200]} {err[:200]}")
            code, out, err = _orcamon([*args, "show", str(root / "mixed")])
            check("a directory holding two programs' jobs is refused with both files",
                  code == 2 and "job.inp" in err and "run.log" in err,
                  f"{code} {out[:200]} {err[:200]}")
            code, out, err = _orcamon([*args, "show", "fast"])
            check("a run is reachable by its label alone",
                  code == 0 and out.splitlines()[:1] == ["mixed/fast"],
                  f"{code} {out[:200]} {err[:200]}")
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved

        job = Job.from_ref(next(r for r in refs if r.label == "xtb_slurm"), root)
        job.set_log("other.out")
        check("rediscovery can point a run at a log found later",
              job.state.log_name == "other.out" and job.state.offset == 0,
              f"{job.state.log_name} {job.state.offset}")


def test_a_run_says_how_it_stands():
    print("\nan xtb or CREST run's status, flags and geometry come from its own files")
    import tempfile
    import time
    from pathlib import Path
    from test_monitor import (
        CREST_DONE_LOG, CREST_KILLED_LOG, WATER_XYZ, XTB_ERROR_LOG, XTB_FAIL_LOG,
        XTB_OPT_LOG,
    )
    from orcamon.core.discovery import JobRef
    from orcamon.core.job import Job
    from orcamon.core.liveness import Liveness
    from orcamon.core.status import Status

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


def test_xtb_and_crest_processes_are_seen():
    print("\nxtb and crest processes count as alive, for their own program only")
    import tempfile
    from pathlib import Path
    from orcamon.core.liveness import (
        Liveness, ProcessProbe, _looks_finished, lookup, program_of, programs_from,
    )

    names = ("orca", "orca_scf_mpi", "xtb", "crest", "orcamon", "xtb_helper")
    check("a process name says which program it is, or none",
          [program_of(n) for n in names] == ["orca", "orca", "xtb", "crest", None, None],
          f"{[program_of(n) for n in names]}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        P, Q = root / "p", root / "q"
        P.mkdir()
        Q.mkdir()
        entries = [("crest", P, 1.0, []), ("orca_scf", Q, 2.0, []), ("xtb", Q, 3.0, [])]
        check("a directory maps to the programs with a process there",
              programs_from(entries) == {P: frozenset({"crest"}),
                                         Q: frozenset({"orca", "xtb"})},
              f"{programs_from(entries)}")

        probe = ProcessProbe()
        snap = {P: Liveness(True, "process", programs=frozenset({"crest"}))}
        check("a process of another program does not keep this job alive",
              lookup(snap, probe, P, "job", program="orca").alive is False
              and lookup(snap, probe, P, "crest", program="crest").alive is True,
              f"{lookup(snap, probe, P, 'job', program='orca')} "
              f"{lookup(snap, probe, P, 'crest', program='crest')}")

        check("a source that cannot name the program answers for all",
              lookup({P: Liveness(True, "slurm")}, probe, P, program="xtb").alive is True,
              f"{lookup({P: Liveness(True, 'slurm')}, probe, P, program='xtb')}")

        (P / "crest.out").write_text(" CREST terminated normally.\n")
        crest_done = _looks_finished(P)
        (P / "crest.out").write_text("abnormal termination of xtb\n")
        xtb_failed = _looks_finished(P)
        (P / "crest.out").write_text("normal termination of xtb\n")
        xtb_done = _looks_finished(P)
        check("any of the three programs' termination lines counts as finished",
              crest_done is True and xtb_failed is False and xtb_done is True,
              f"{crest_done} {xtb_failed} {xtb_done}")


def test_a_crest_ensemble_is_a_path():
    print("\na finished CREST ensemble is a path: energies, geom --point and the footer")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        _runs_tree(root)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        saved = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            code, doc, err = _json([*argv, "energies", "crest_done"])
            rows = doc["rows"] if doc else []
            check("energies --json lists one conformer per frame, dE from the lowest",
                  code == 0 and doc is not None and doc["mode"] == "ensemble"
                  and [r["point"] for r in rows] == [1, 2, 3]
                  and all(abs(r["dE_kj_mol"] - want) < 1e-3
                          for r, want in zip(rows, [0.0, 6.1437, 19.2712])),
                  f"{code} {doc} {err}")

            code, out, err = _orcamon([*argv, "energies", "crest_done"])
            check("the text footer says the dE is from the lowest conformer",
                  code == 0 and out.splitlines()[-1] == "dE from the lowest conformer",
                  f"{code} {out!r} {err!r}")

            code, doc, err = _json([*argv, "geom", "crest_done", "--point", "2"])
            point = doc["point"] if doc else {}
            atoms = doc["atoms"] if doc else []
            code2, out, err2 = _orcamon([*argv, "geom", "crest_done", "--point", "2"])
            check("geom --point gives that conformer's geometry and names it",
                  code == 0 and point.get("energy_eh") == -12.51
                  and point.get("source") == "crest_conformers.xyz"
                  and len(atoms) == 3 and atoms[0] == ["O", 0.0, 0.0, 0.1]
                  and code2 == 0 and "conformer 2" in out.split("\n")[1],
                  f"{code} {doc} {err} {code2} {out!r} {err2}")

            code, doc, err = _json([*argv, "energies", "crest_killed"])
            rows = doc["rows"] if doc else None
            code2, out, err2 = _orcamon([*argv, "geom", "crest_killed", "--point", "1"])
            check("a killed CREST run is not a result: mode opt, no rows, --point refused",
                  code == 0 and doc is not None and doc["mode"] == "opt" and rows == []
                  and code2 == 2 and "finished CREST ensemble" in err2,
                  f"{code} {doc} {err} {code2} {out!r} {err2}")
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_the_cli_refuses_a_running_crest_ensemble():
    print("\nthe CLI reports nothing for a running CREST search's conformers")
    import tempfile
    from pathlib import Path

    from test_monitor import CREST_CONFORMERS_XYZ, CREST_RUNNING_LOG, WATER_XYZ

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        d = root / "crest_running"
        d.mkdir(parents=True)
        (d / "crest.out").write_text(CREST_RUNNING_LOG)
        (d / "mol.xyz").write_text(WATER_XYZ)
        (d / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        saved = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            code, doc, err = _json([*argv, "energies", "crest_running"])
            rows = doc["rows"] if doc else None
            code2, out, err2 = _orcamon([*argv, "geom", "crest_running", "--point", "2"])
            code3, out3, err3 = _orcamon([*argv, "show", "crest_running"])
            check("energies keeps telling a running run's story, with no rows",
                  code == 0 and doc is not None and doc["mode"] == "opt" and rows == [],
                  f"{code} {doc} {err}")
            check("geom --point refuses the running ensemble",
                  code2 == 2
                  and "--point needs an IRC, an NEB or a finished CREST ensemble" in err2,
                  f"{code2} {out!r} {err2!r}")
            check("show reports the search's progress, not a result",
                  code3 == 0 and "CREST      MTD iteration 2 · 2/6 MTDs" in out3,
                  f"{code3} {out3!r} {err3!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_the_tui_shows_a_running_crest_search_provisional():
    print("\nthe TUI charts a running CREST search's progress, marked provisional")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp
    from test_monitor import CREST_KILLED_LOG, CREST_RUNNING_LOG, WATER_XYZ

    async def drive(root, liveness):
        app = MonitorApp(root, liveness=liveness, graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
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


def test_the_tui_follows_a_running_crest_searchs_conformers():
    print("\nthe TUI follows the conformers a running CREST search has found so far")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import steer
    from orcamon.tui.app import MonitorApp
    from test_monitor import (
        CREST_CONFORMERS_MORE_XYZ, CREST_CONFORMERS_XYZ, CREST_RUNNING_LOG, WATER_XYZ,
    )

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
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
            # and is handed no command for it (ADR 0008): `--point` would be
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
            code, out, err = _orcamon(["view"])
            check("`orcamon view` says so and prints no command line",
                  code == 0
                  and any(line.startswith("geometry   conformer 2 · provisional (not a result)")
                          for line in out.split("\n"))
                  and not any(line.startswith("as ") for line in out.split("\n")),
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

    from orcamon.tui.app import MonitorApp
    from test_monitor import CREST_CONFORMERS_XYZ, CREST_DONE_LOG

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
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

    from orcamon.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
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
        _docker_job(root / "docker")

        saved = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_ordinary_commands_answer_for_every_program():
    print("\nORCA-only commands refuse another program's run; the rest answer for it")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        _runs_tree(root)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        saved = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            # RX5 gives run and stop their own path for an xtb or CREST job:
            # with no job file they answer rather than refuse as ORCA-only.
            refused = {command: _orcamon([*argv, command, "xtb_slurm"])
                       for command in ("check", "input", "errors")}
            run = _orcamon([*argv, "run", "xtb_slurm"])
            stop = _orcamon([*argv, "stop", "xtb_slurm"])
            check("check, input and errors still refuse an xtb run; run and stop "
                  "answer for it from its log alone",
                  all(code == 2 and "is a xtb job" in err
                      for code, _out, err in refused.values())
                  and run[0] == 2
                  and "has no slurm-7.xtb job file: orcamon writes no xtb jobs; "
                      "orcamon derive --crest ancopt writes a CREST optimization" in run[2]
                  and stop[0] == 2 and "is not running: no xtb in" in stop[2],
                  f"{ {c: (r[0], r[2][:120]) for c, r in refused.items()} } "
                  f"run={run} stop={stop}")
            check("input's refusal names the run's own command line",
                  "(its command: /opt/xtb/bin/xtb mol.xyz --ohess vtight --alpb water "
                  "--chrg -1 --uhf 1 --json)" in refused["input"][2],
                  f"{refused['input'][2]!r}")

            draft = root / "d1"
            code, out, err = _orcamon([*argv, "edit", "xtb_slurm", "--rotate-bond", "0", "1",
                                       "10", "--draft", str(draft)])
            check("edit --draft refuses before it would write the draft",
                  code == 2 and "is a xtb job" in err and not draft.exists(),
                  f"{code} {out[:120]} {err[:200]} {draft.exists()}")

            code, out, err = _orcamon([*argv, "tail", "xtb_slurm"])
            check("tail answers on an xtb run",
                  code == 0 and out.splitlines()[-1] == "normal termination of xtb",
                  f"{code} {out[-80:]!r} {err!r}")

            code, doc, err = _json([*argv, "ls"])
            jobs = doc["jobs"] if doc else []
            programs = {j["label"]: j["program"] for j in jobs}
            check("ls lists every program, and nothing is failed or stopped",
                  code == 0 and programs == {
                      "crest_done": "crest", "crest_killed": "crest", "mixed/fast": "xtb",
                      "mixed/job": "orca", "notrun": "crest", "orca": "orca",
                      "xtb_slurm": "xtb"},
                  f"{code} {programs} {err}")

            code, doc, err = _json([*argv, "freqs", "xtb_slurm"])
            imaginary = doc["imaginary"] if doc else None
            check("freqs reads an xtb run's own frequency block",
                  code == 0 and imaginary == [{"mode": 6, "cm1": -183.34}],
                  f"{code} {doc} {err}")
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_conv_and_files_speak_for_crest_and_xtb():
    print("\nconv names what an xtb run has; files know a CREST run's own files")
    import tempfile
    from pathlib import Path

    from orcamon.core import inventory

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        _runs_tree(root)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        code, out, err = _orcamon([*argv, "conv", "xtb_slurm"])
        wanted = ("xtb prints no ORCA convergence criteria: orcamon energies "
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


def test_the_docs_name_xtb_and_crest():
    print("\nthe README and the shipped skill tell xtb and CREST runs apart")
    from pathlib import Path

    from orcamon.cli import build_parser, skill

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    check("the README has an xtb and CREST section and the no_log flag",
          "## xtb and CREST" in readme and "no_log" in readme,
          "the section or the flag is missing")
    text = skill.full_text(build_parser())
    check("the shipped skill names CREST and the no_log flag",
          "CREST" in text and "no_log" in text, "CREST or no_log is missing")


def test_the_readme_states_both_schemas():
    print("\nthe README gives the outer document's and the report's schemas")
    from pathlib import Path

    from orcamon.cli.constants import SCHEMA
    from orcamon.core.report import REPORT_SCHEMA

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    flat = " ".join(readme.split())
    check("the README gives the outer document's schema",
          f'{{"schema": {SCHEMA}, ...}}' in flat,
          "the outer document's schema is missing or stale")
    check("the README gives the report's own schema",
          f"The report has its own `schema`, currently {REPORT_SCHEMA}" in flat,
          "the report's schema is missing or stale")


def _pasted_help_blocks(readme):
    """The README's pasted `--help` blocks: `{"global": text}` for the one
    under `Pasted from --help.` plus one per `### `orcamon NAME`` command.
    Each text carries the block's final newline, so it compares to the
    parser's rendering byte for byte."""
    import re
    m = re.search(r"Pasted from `--help`\.\n\n```\n(.*?)\n```", readme, re.S)
    blocks = {} if m is None else {"global": m.group(1) + "\n"}
    for m in re.finditer(r"### `orcamon ([^`]+)`\n\n```\n(.*?)\n```", readme, re.S):
        blocks[m.group(1)] = m.group(2) + "\n"
    return blocks


def _first_help_difference(pasted, rendered):
    """A message naming the first line where a pasted block and the parser's
    rendering differ, so a failure can be fixed at once."""
    mine, theirs = pasted.split("\n"), rendered.split("\n")
    for number, (readme_line, parser_line) in enumerate(zip(mine, theirs), 1):
        if readme_line != parser_line:
            return f"line {number}: README {readme_line!r}, parser {parser_line!r}"
    return (f"the README's block has {len(mine)} lines, the parser's help "
            f"{len(theirs)}")


def test_the_readme_help_matches_the_parser():
    print("\nthe README's pasted --help blocks equal the parser's, byte for byte, "
          "at COLUMNS=90")
    from pathlib import Path

    from orcamon.cli import build_parser, subcommands

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    pasted = _pasted_help_blocks(readme)
    parser = build_parser()
    commands = subcommands(parser)
    saved = os.environ.get("COLUMNS")
    os.environ["COLUMNS"] = "90"
    try:
        rendered = {"global": parser.format_help(),
                    **{name: sub.format_help() for name, sub in commands.items()}}
    finally:
        if saved is None:
            os.environ.pop("COLUMNS", None)
        else:
            os.environ["COLUMNS"] = saved

    names = ("global", *commands)
    missing = [name for name in names if name not in pasted]
    check("the README pastes a block for the global help and every registered command",
          not missing, f"no pasted block for: {', '.join(missing)}")
    stray = [name for name in pasted if name not in names]
    check("the README pastes no block for a command the parser does not register",
          not stray, f"a pasted block for: {', '.join(stray)}")
    for name in names:
        if name in pasted:
            label = "global" if name == "global" else f"orcamon {name}"
            check(f"the README's {label} block matches the parser",
                  pasted[name] == rendered[name],
                  _first_help_difference(pasted[name], rendered[name]))


def test_the_docs_name_group_selection():
    print("\nthe README and the shipped skill say how to select groups of atoms")
    from pathlib import Path

    from orcamon.cli import skill

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    check("the README has a group-selection section naming the command, ctrl+click, "
          "--clean-cuts and focus --group",
          "## Selecting groups of atoms" in readme and "orcamon select" in readme
          and "--clean-cuts" in readme and "ctrl+click" in readme.lower()
          and "focus --group" in readme,
          "the section or one of the terms is missing")
    body = skill.body()
    check("the shipped skill says when and how to select atoms",
          "## Selecting atoms" in body and "as select" in body
          and "--molecule" in body and "--clean-cuts" in body,
          "the section or one of the terms is missing")


def test_the_docs_name_group_moves():
    print("\nthe README and the shipped skill describe moving a group and QMAtoms")
    from pathlib import Path

    from orcamon.cli import skill

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    terms = ["--move-group", "--until-clear", "--remove-qm", "qm_parity", "partial"]
    check("the README names moving a group, the QMAtoms rewrite and the bond orders",
          all(term in readme for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in readme))
    body = skill.body()
    terms = ["--move-group", "--remove-qm", "partial", "qm_boundary_cut"]
    check("the shipped skill names the move and QMAtoms flags and the bond-order warning",
          all(term in body for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in body))


def test_the_docs_name_the_job_workflow():
    print("\nthe README and the shipped skill describe the new job workflow")
    from pathlib import Path

    from orcamon.cli import skill

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    terms = ["## A new job from an existing one", "orcamon derive", "--inhess",
             "--replace", "orcamon clean", "orcamon files", "hessian_incomplete",
             "schema 4", "liveness: pidfile"]
    check("the README names deriving, replacing, cleaning, files, the flag, "
          "schema 4 and pidfile liveness",
          all(term in readme for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in readme))
    body = skill.body()
    check("the shipped skill has the derivation section and the pidfile note",
          "## Deriving a job" in body and "liveness: pidfile" in body,
          "the section or the pidfile note is missing")


def test_the_docs_name_the_polish():
    print("\nthe README names the theme file, Shift+arrows and SIGHUP")
    from pathlib import Path

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    check("the README names settings.json, Shift+arrows and SIGHUP",
          "settings.json" in readme and "shift+arrows" in readme.lower()
          and "SIGHUP" in readme,
          "settings.json, Shift+arrows or SIGHUP is missing")


def test_the_docs_name_g():
    print("\nthe README names the QM layer key, the derive line and the ANSI themes")
    from pathlib import Path

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    terms = ["`G`", "as derive", "ANSI"]
    check("the README names `G`, the view's `as derive` line and the ANSI themes",
          all(term in readme for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in readme))


def test_the_docs_describe_the_barrier():
    print("\nthe shipped skill describes the barrier workflow")
    from pathlib import Path

    from orcamon.cli import skill

    files = skill.files()
    text = files.get("barrier.md", "")
    check("the skill has a barrier.md", bool(text), f"{sorted(files)}")
    terms = ["orcamon barrier", "RC", "PC", "single point", "IRC", "Wigner"]
    check("it names the command, the endpoints, the IRC, the level and the Wigner rate",
          all(term in text for term in terms),
          "missing: " + ", ".join(t for t in terms if t not in text))
    check("it says the temporary one-step IRC is deleted",
          "temporary" in text.lower() and "delet" in text.lower(),
          "no deletion of the temporary IRC")
    check("it gates an endpoint on being a minimum and its connectivity",
          "minimum" in text.lower() and "connectivity" in text.lower(),
          "no endpoint gate")
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    check("the README names the barrier command",
          "### `orcamon barrier`" in readme, "no README help block")


def test_the_docs_describe_building():
    print("\nthe README and the shipped skill describe building a molecule")
    from pathlib import Path

    from orcamon.cli import build_parser, skill

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    terms = ["## Building a molecule", "orcamon[build]", "### `orcamon build`"]
    check("the README has a building section, the extra and the build reference",
          all(term in readme for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in readme))
    text = skill.full_text(build_parser())
    terms = ["orcamon build", "orcamon new", "[*:1]"]
    check("the shipped skill names new and build and the fragment's ends",
          all(term in text for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in text))
    check("the README and the shipped skill name `kept_atoms` and so the two atom frames",
          "kept_atoms" in readme and "kept_atoms" in text,
          "README: " + ("yes" if "kept_atoms" in readme else "no")
          + ", skill: " + ("yes" if "kept_atoms" in text else "no"))


def test_the_docs_name_displace():
    print("\nthe README and the shipped skill describe displacing along a mode")
    from pathlib import Path

    from orcamon.cli import build_parser, skill

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    terms = ["orcamon displace", "displacement", "amplitude", "direction",
             "### `orcamon displace`",
             "displace            displace a geometry along one of a job's normal modes"]
    check("the README names the displacement, amplitude and direction, pastes the "
          "--help and lists it in the global command list",
          all(term in readme for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in readme))
    text = skill.full_text(build_parser())
    terms = ["orcamon displace", "--direction", "--amplitude"]
    check("the shipped skill names displace, the direction and the amplitude",
          all(term in text for term in terms),
          "missing: " + ", ".join(term for term in terms if term not in text))


def test_the_build_extra_is_its_own_package():
    print("\nthe build extra is its own package")
    import orcamon.build

    version = orcamon.build.rdkit_version()
    check("orcamon.build reports RDKit's version and refuses with a ValueError",
          version.startswith("20") and issubclass(orcamon.build.BuildError, ValueError),
          f"rdkit {version!r}")


def test_new_makes_a_job_from_a_structure_file():
    print("\nnew: a checked job from a structure file, charge and multiplicity given")
    import tempfile
    from pathlib import Path

    from orcamon.core.geometry import read_xyz
    from test_monitor import WATER_MOL, WATER_XYZ

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        P = str(root / "water.xyz")
        (root / "water.xyz").write_text(WATER_XYZ)
        (root / "water.mol").write_text(WATER_MOL)
        (root / "notes.txt").write_text("not a structure\n")
        (root / "empty.xyz").write_text("")
        run = ["--root", str(root), "--liveness", "mtime", "--no-cache", "new"]

        w = root / "w"
        code, out, err = _orcamon([*run, P, "--charge", "0", "--mult", "1",
                                   "--draft", str(w), "--no-focus"])
        check("exit 0 writes job.inp exactly and job.xyz with the same atoms",
              code == 0
              and (w / "job.inp").read_text()
              == f"# orcamon new: {P}\n! XTB Opt\n* xyzfile 0 1 job.xyz\n"
              and read_xyz(w / "job.xyz") == read_xyz(root / "water.xyz"),
              f"{code} {(out + err)!r}")

        check("stdout is the write line and the check summary",
              out.splitlines() == [
                  f"wrote job {root}/w: job.inp, job.xyz (3 atoms)",
                  "0 error(s), 0 warning(s) · 3 atoms, 10 electrons, charge 0, multiplicity 1"],
              repr(out))

        code, out, err = _orcamon([*run, str(root / "water.mol"), "--charge", "0", "--mult", "1",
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
        code, out, err = _orcamon([*run, P, "--charge", "0", "--mult", "1",
                                   "--draft", str(w), "--no-focus"])
        check("a second run into the same directory is refused and changes nothing",
              code == 2 and "exists: a draft never goes into an existing directory" in err
              and (w / "job.inp").read_text() == before,
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([*run, P, "--charge", "-1", "--mult", "2",
                                   "--keywords", "B97-3c Opt", "--stem", "water",
                                   "--draft", str(root / "a"), "--no-focus"])
        check("the charge, multiplicity, keywords and stem reach a/water.inp",
              code == 0
              and (root / "a" / "water.inp").read_text()
              == f"# orcamon new: {P}\n! B97-3c Opt\n* xyzfile -1 2 water.xyz\n",
              f"{code} {(out + err)!r}")

        code, out, err = _orcamon([*run, str(root / "notes.txt"), "--charge", "0", "--mult", "1",
                                   "--draft", str(root / "n"), "--no-focus"])
        suffix_refused = code == 2 and "orcamon new reads .xyz, .mol and .sdf files" in err
        code, out, err = _orcamon([*run, str(root / "empty.xyz"), "--charge", "0", "--mult", "1",
                                   "--draft", str(root / "e"), "--no-focus"])
        check("a suffix that is not .xyz/.mol/.sdf and an empty xyz are refused",
              suffix_refused and code == 2 and "no atoms in" in err,
              f"{suffix_refused} {code} {(out + err)!r}")

        code, doc, err = _json([*run, P, "--charge", "0", "--mult", "1",
                                "--draft", str(root / "j"), "--no-focus"])
        check("--json reports the source, the draft and a clean check",
              code == 0 and doc is not None
              and doc["draft"]["atoms"] == 3
              and doc["draft"]["check"]["errors"] == []
              and doc["draft"]["focus_queued"] is False
              and set(doc) == {"schema", "source", "draft"},
              f"{code} {doc} {err!r}")


def test_build_replaces_the_picked_atoms():
    print("\nbuild: a picked atom and its far side give way to a fragment end")
    import tempfile
    from pathlib import Path

    from rdkit import Chem
    from rdkit.Chem import rdDetermineBonds

    from orcamon.build.core import BuildError, build
    from orcamon.core.geometry import read_xyz
    from test_monitor import BRIDGE, DIOL_XYZ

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
        from orcamon.build.core import _align, _conformers, _fragment, _molecule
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

    from orcamon.core.geometry import read_xyz
    from test_monitor import BRIDGE, DIOL_XYZ

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        P = str(root / "diol.xyz")
        (root / "diol.xyz").write_text(DIOL_XYZ)
        run = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = _orcamon([*run, "new", P, "--charge", "0", "--mult", "1",
                                   "--draft", str(root / "diol"), "--no-focus"])
        made = code == 0 and not err

        bridged = root / "bridged"
        code, out, err = _orcamon([*run, "build", "diol", "--at", "1", "7",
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
              == f"# orcamon draft: diol · input geometry, job.xyz · build {BRIDGE} at 1 7\n"
                 f"# orcamon new: {P}\n! XTB Opt\n* xyzfile 0 1 job.xyz\n",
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

        code, doc, err = _json([*run, "build", "diol", "--at", "1", "7",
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
        code, out, err = _orcamon([*run, "build", "diol", "--at", "10",
                                   "--fragment", "[*:1]C", "-o", str(ether)])
        lines = out.splitlines()
        over, out2, err2 = _orcamon([*run, "build", "diol", "--at", "10",
                                     "--fragment", "[*:1]C", "-o", str(ether)])
        single = read_xyz(ether)
        check("one pick with -o writes a 29-atom XYZ and a second run never overwrites it",
              code == 0 and len(lines) >= 6 and lines[1] == "replaced atom 10 with [*:1]C"
              and not any(line.startswith("fit onto") for line in lines)
              and single is not None and len(single) == 29
              and over == 2 and "exists: build never writes over a file" in err2,
              f"{code} {lines!r} {over} {(out2 + err2)!r}")

        multi = root / "multi"
        _orcamon([*run, "new", P, "--charge", "0", "--mult", "1",
                  "--draft", str(multi), "--no-focus"])
        (multi / "job.inp").write_text("! QM/XTB B97-3c Opt\n%qmmm QMAtoms {0:9} end end\n"
                                       "* xyzfile 0 1 job.xyz\n")
        code, out, err = _orcamon([*run, "build", "multi", "--at", "10",
                                   "--fragment", "[*:1]C", "--draft", str(root / "bad1"),
                                   "--no-focus"])
        layered = code == 2 and "build works on a single-layer job" in err
        code, out, err = _orcamon([*run, "build", "diol", "--at", "1", "7",
                                   "--fragment", "[*:1]C", "--draft", str(root / "bad2"),
                                   "--no-focus"])
        check("a multilayer source and a fragment that does not match the picks are refused",
              layered and code == 2
              and "2 atom(s) given: the fragment needs exactly [*:1] and [*:2]" in err,
              f"{layered} {code} {(out + err)!r}")

        code, output = _stdlib_probe([[*run, "build", "diol", "--at", "10",
                                      "--fragment", "[*:1]C",
                                      "-o", str(root / "probe.xyz")]])
        check("without RDKit the command exits 2 with the extra to install",
              code == 0 and "-> 2" in output
              and "orcamon build needs RDKit: pip install 'orcamon[build]'" in output,
              output.strip()[-400:])


def test_view_hands_over_a_build():
    print("\nview hands over the build command for the atoms the person picked (D2)")
    import asyncio
    import shlex
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.core import steer
    from orcamon.tui.app import MonitorApp

    async def drive(root, file):
        app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.parsed for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            doc = lambda: steer.read_json(steer.view_path())

            geometry.focus()
            await pilot.press("s")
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

            await pilot.press("s")
            await pilot.press("backspace")
            await pilot.press(*"0 1")
            await pilot.press("enter")
            await pilot.pause(0.2)
            chart = app.query_one("#chart")
            chart.focus()
            await pilot.press("left")
            await pilot.pause(0.2)
            scrubbed = doc() or {}

            check("the TUI publishes the build command for two picks and for one, "
                  "with the geometry's own arguments",
                  two.get("as_build") == shlex.join(
                      ["orcamon", "build", file, "--at", "0", "1",
                       "--fragment", "FRAGMENT", "--draft", "DIR"])
                  and one.get("as_build") == shlex.join(
                      ["orcamon", "build", file, "--at", "0",
                       "--fragment", "FRAGMENT", "--draft", "DIR"])
                  and scrubbed.get("as_build") == shlex.join(
                      ["orcamon", "build", file, "--at", "0", "1",
                       "--fragment", "FRAGMENT", "--cycle", "1", "--draft", "DIR"])
                  and scrubbed.get("as_edit") == shlex.join(
                      ["orcamon", "edit", file, "--set-distance", "0", "1",
                       "VALUE", "--cycle", "1", "--draft", "DIR"]),
                  f"{two} {one} {scrubbed}")

    view_file = "/r/w/job.inp"
    as_edit = f"orcamon edit {view_file} --set-distance 0 1 VALUE --cycle 1 --draft DIR"
    as_build = (f"orcamon build {view_file} --at 0 1 --fragment FRAGMENT "
                "--cycle 1 --draft DIR")
    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "water")
            water_file = str((root / "water" / "job.inp").resolve())
            asyncio.run(drive(root, water_file))

            base = {
                "schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                "root": "/r", "updated_unix_s": _time.time(),
                "job": {"label": "w", "file": view_file},
                "geometry": {"shown": "cycle 1", "following": False,
                             "args": ["--cycle", "1"]},
                "atoms_shown": 3, "mode": None,
                "selection": [0, 1],
                "selection_atoms": [{"atom": 0, "element": "O"},
                                    {"atom": 1, "element": "H"}],
                "as_edit": as_edit,
                "as_build": as_build,
                "as_xyz": f"orcamon geom {view_file} --cycle 1",
                "focus": None,
            }

            def view():
                code, out, err = _orcamon(["view"])
                return code, out.strip().split("\n"), err

            steer.write_json(steer.view_path(), base)
            code, lines, err = view()
            edit_row = f"as edit    {as_edit}"
            build_row = f"as build   {as_build}"
            check("view prints the build command right after the edit command",
                  code == 0 and build_row in lines
                  and lines[lines.index(edit_row) + 1] == build_row,
                  f"{code} {lines} {err!r}")

            older = {k: v for k, v in base.items() if k != "as_build"}
            steer.write_json(steer.view_path(), older)
            code, lines, err = view()
            check("a document without as_build prints no as build row",
                  code == 0
                  and not any(line.startswith("as build") for line in lines),
                  f"{code} {lines} {err!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_an_xtb_optimisation_has_geometries():
    print("\nan xtb optimisation's cycles are the frames of its xtbopt.log (D10)")
    import tempfile
    from pathlib import Path

    from test_monitor import (
        RING_BOAT, RING_CHAIR, XTB_FAIL_LOG, XTB_OPT_LOG, XTBOPT_RINGS, _xtbopt_frame,
    )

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
            _xtbopt_frame(RING_CHAIR, -5.07) + _xtbopt_frame(RING_CHAIR, -5.08))
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, doc, err = _json([*argv, "geom", "ring", "--cycle", "3"])
        code1, doc1, err1 = _json([*argv, "geom", "ring", "--cycle", "1"])
        check("frame k is cycle k+1: cycle 3 is the boat, cycle 1 the chair (within 1e-6)",
              code == 0 and doc is not None and same(doc["atoms"], RING_BOAT)
              and code1 == 0 and doc1 is not None and same(doc1["atoms"], RING_CHAIR),
              f"{code} {doc} {err!r} {code1} {doc1} {err1!r}")

        code, out, err = _orcamon([*argv, "connectivity", "ring"])
        check("the first frame is what the run started from, and no bond changed",
              code == 0 and out.splitlines()[:1]
              == ["first printed geometry -> cycle 3: no bond formed or broken (6 bonds)"],
              f"{code} {out!r} {err!r}")

        code, doc, err = _json([*argv, "geom", "fast", "--cycle", "2"])
        check("a namespaced run reads its own fast.xtbopt.log",
              code == 0 and doc is not None and same(doc["atoms"], RING_CHAIR),
              f"{code} {doc} {err!r}")


def test_connectivity_names_a_ring_that_left_its_chair():
    print("\nconnectivity: a six-ring that flipped out of its chair (D11)")
    import tempfile
    from pathlib import Path

    from test_monitor import XTB_OPT_LOG, XTBOPT_RINGS

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        ring = root / "ring"
        ring.mkdir()
        (ring / "xtb.out").write_text(XTB_OPT_LOG)
        (ring / "xtbopt.log").write_text(XTBOPT_RINGS)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, text, err = _orcamon([*argv, "connectivity", "ring"])
        lines = text.splitlines()
        check("the ring is named with its formula, second to last before the bond rule",
              code == 0 and len(lines) >= 2
              and lines[-2] == "ring 0-1-2-3-4-5 (C6): chair -> not a chair",
              f"{code} {text!r} {err!r}")

        code, doc, err = _json([*argv, "connectivity", "ring"])
        check("--json carries the ring's atoms and its two shapes",
              code == 0 and doc is not None
              and doc["rings"] == [{"atoms": [0, 1, 2, 3, 4, 5],
                                    "before": "chair", "after": "not a chair"}],
              f"{code} {doc} {err!r}")


def test_an_xtb_optimisation_keeps_its_frames_as_it_grows():
    print("\na growing xtb optimisation keeps each cycle's own frame (D1)")
    import tempfile
    from pathlib import Path

    from test_monitor import RING_BOAT, RING_CHAIR, XTB_OPT_LOG, _xtbopt_frame
    from orcamon.core import cache
    from orcamon.core.job import Job
    from orcamon.core.liveness import Liveness

    def same(got, want):
        """`got`'s [element, x, y, z] rows against `want`'s atoms, within 1e-6."""
        return (len(got) == len(want)
                and all(row[0] == atom[0]
                        and all(abs(a - b) <= 1e-6 for a, b in zip(row[1:], atom[1:]))
                        for row, atom in zip(got, want)))

    # Cycles 1-2 only, and the two frames the first refresh can see (D1).
    cut = XTB_OPT_LOG.index("........................................................................\n"
                             ".............................. CYCLE    3")
    head, tail = XTB_OPT_LOG[:cut], XTB_OPT_LOG[cut:]
    first_frames = _xtbopt_frame(RING_CHAIR, -5.07) + _xtbopt_frame(RING_CHAIR, -5.08)

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "xtb.out").write_text(head)
        (d / "xtbopt.log").write_text(first_frames)
        job = Job(d, "xtb", d, program="xtb", log="xtb.out")
        job.refresh(Liveness(True, "process"))
        first = [(p.cycle, len(p.atoms)) for p in job.state.points]

        (d / "xtb.out").write_text(head + tail)
        with (d / "xtbopt.log").open("a") as f:
            f.write(_xtbopt_frame(RING_BOAT, -5.085))
        job.refresh(Liveness(False, "process"))
        by_cycle = {p.cycle: p.atoms for p in job.state.points}
        check("cycle 3 takes frame 2 and cycle 1 keeps frame 0 as the log grows (D1)",
              first == [(1, 6), (2, 6)]
              and same(by_cycle.get(3, []), RING_BOAT)
              and same(by_cycle.get(1, []), RING_CHAIR),
              f"{first} {by_cycle}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        ring = root / "ring"
        ring.mkdir()
        (ring / "xtb.out").write_text(head)
        (ring / "xtbopt.log").write_text(first_frames)
        argv = ["--root", str(root), "--liveness", "mtime"]

        saved = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            code, _out, err = _orcamon([*argv, "show", "ring"])
            entry = cache.entry_path(ring / "xtb.out")
            cached = code == 0 and err == "" and entry.exists()

            (ring / "xtb.out").write_text(head + tail)
            with (ring / "xtbopt.log").open("a") as f:
                f.write(_xtbopt_frame(RING_BOAT, -5.085))

            code, doc, err = _json([*argv, "connectivity", "ring"])
            check("a cycle read after a cached parse is its own frame: the ring left its chair (D1)",
                  cached and code == 0 and doc is not None
                  and doc["rings"] == [{"atoms": [0, 1, 2, 3, 4, 5],
                                        "before": "chair", "after": "not a chair"}],
                  f"{cached} {code} {doc} {err!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_build_replaces_only_across_a_single_bond():
    print("\nbuild: a pick joined to its anchor by a double bond is refused (D2)")
    import tempfile
    from pathlib import Path

    from orcamon.build.core import BuildError, build
    from orcamon.core.geometry import read_xyz
    from test_monitor import BRIDGE, DIOL_XYZ

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "diol.xyz"
        path.write_text(DIOL_XYZ)
        bridged = build(read_xyz(path), 0, [1, 7], BRIDGE)

        try:
            build(bridged.atoms, 0, [17], "[*:1]C")
            got = None
        except BuildError as exc:
            got = str(exc)
        check("a pick joined to its anchor by a double bond is refused exactly (D2)",
              got == "atom 17 is joined to atom 16 by a double bond: "
                     "build replaces an atom only across a single bond",
              f"{got!r}")


def test_new_and_build_refuse_a_remote_root():
    print("\na remote root: new and build refuse like edit does, before any ssh")
    with _Remote() as t:
        tmp = t.root.parent
        # `unreachable` is the stand-in ssh's unreachable host, so a command
        # that got as far as the mirror would fail with `cannot reach`; the
        # refusal must come first (D4).
        R = ["--root", f"unreachable:{t.root}", "--liveness", "mtime"]
        results = []
        for argv in ([*R, "build", "foo", "--at", "1", "--fragment", "[*:1]C",
                      "-o", str(tmp / "b.xyz")],
                     [*R, "new", str(tmp / "w.xyz"), "--charge", "0", "--mult", "1",
                      "--draft", str(tmp / "n")]):
            results.append(_orcamon(argv))
        check("new and build refuse the remote root before ssh and write nothing",
              all(code == 2 and "works only on a local root" in err
                  and "cannot reach" not in err for code, out, err in results)
              and not (tmp / "b.xyz").exists() and not (tmp / "n").exists(),
              f"{[(code, err) for code, out, err in results]}")


def test_a_job_file_is_a_job():
    print("\nan xtb or CREST job file is that program's run, log or no log")
    import tempfile
    from pathlib import Path
    from orcamon.core.discovery import discover
    from test_monitor import (
        CREST_CONFORMERS_XYZ, CREST_DONE_LOG, WATER_XYZ, XTB_OPT_LOG,
    )

    xtb_job = "# orcamon xtb job: test\nxtb job.xyz --opt --gfnff --chrg 0 --uhf 0\n"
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
        code, doc, err = _json([*args, "show", "a"])
        check("show reads the job file's command before the run",
              code == 0 and doc is not None and doc["job"]["status"] == "not run"
              and doc["job"]["program"] == "xtb"
              and doc["job"]["run_types"] == ["Opt"]
              and doc["job"]["method"] == "GFN-FF"
              and doc["job"]["charge"] == 0 and doc["job"]["mult"] == 1,
              f"{code} {doc} {err}")

        code, out, err = _orcamon([*args, "show", str(root / "a" / "job.xtb")])
        check("a job file's path resolves to the run it commands",
              code == 0 and out.splitlines()[:1] == ["a"],
              f"{code} {out[:200]} {err[:200]}")

        code, doc, err = _json([*args, "ls"])
        by_label = {j["label"]: j for j in doc["jobs"]} if doc else {}
        check("ls lists each job file's run once: b finished from its log, c xtb",
              code == 0 and set(by_label) == {"a", "b", "c"}
              and by_label["b"]["status"] == "finished"
              and by_label["c"]["program"] == "xtb",
              f"{code} {doc} {err}")


def test_check_reads_an_xtb_or_crest_job():
    print("\ncheck: an xtb or CREST job file is read before the program runs")
    import tempfile
    from pathlib import Path

    from test_monitor import WATER_XYZ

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
        code, out_text, err = _orcamon([*argv, "check", "water"])
        check("a clean xtb job exits 0 and counts its electrons",
              code == 0 and out_text.splitlines()[-1]
              == "0 error(s), 0 warning(s) · 3 atoms, 10 electrons, charge 0, multiplicity 1",
              f"{code} {(out_text + err)!r}")

        job("charged", "xtb", "xtb job.xyz --opt --chrg 1 --uhf 0\n")
        code, out_text, err = _orcamon([*argv, "check", "charged"])
        check("a charge the multiplicity cannot have is an error",
              code == 1 and "error: 9 electrons cannot have multiplicity 1: "
                            "it needs an even number" in out_text,
              f"{code} {(out_text + err)!r}")

        job("missing_xtb", "xtb", "xtb job.xyz --opt --chrg 0 --uhf 0 --input c.xcontrol\n")
        job("missing_crest", "crest", "crest job.xyz --gfnff -cinp c.xcontrol\n")
        code_x, out_x, err_x = _orcamon([*argv, "check", "missing_xtb"])
        code_c, out_c, err_c = _orcamon([*argv, "check", "missing_crest"])
        check("a constraint file the command names and that is not there is an error for both",
              code_x == 1 and "error: c.xcontrol: the file the command names does not exist"
              in out_x and code_c == 1
              and "error: c.xcontrol: the file the command names does not exist" in out_c,
              f"{code_x} {(out_x + err_x)!r} {code_c} {(out_c + err_c)!r}")

        (root / "water" / "job.out").write_text("no banner here\n")
        code, out_text, err = _orcamon([*argv, "check", "water"])
        check("an output --rerun would keep is a warning, not an error",
              code == 0 and "warning: job.out exists: run --rerun keeps it as job.out.N"
              in out_text,
              f"{code} {(out_text + err)!r}")


def test_check_reads_a_crest_toml():
    print("\ncheck: a CREST TOML job is read before CREST runs")
    import tempfile
    from pathlib import Path

    from test_monitor import WATER_XYZ

    toml = (
        "# orcamon crest job: test\n"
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

    with tempfile.TemporaryDirectory(prefix="orcamon_cli_toml_check_") as tmp:
        root = Path(tmp)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        def run(name, text, extra=None):
            d = root / name
            d.mkdir()
            (d / "job.xyz").write_text(WATER_XYZ)
            (d / "job.toml").write_text(text)
            for file_name, file_text in (extra or {}).items():
                (d / file_name).write_text(file_text)
            return _json([*argv, "check", name])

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
        _, show_out, _ = _orcamon([*argv, "show", "orca_bare"])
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


def test_check_warns_about_crest_run_state():
    print("\ncheck: a CREST job warns about an earlier run's state, naming what it found")
    import tempfile
    from pathlib import Path

    from test_monitor import WATER_XYZ

    def crest_toml(extra_top=""):
        return ("# orcamon crest job: test\n"
                'input = "job.xyz"\n'
                'runtype = "ancopt"\n'
                "threads = 1\n"
                + extra_top
                + "\n[calculation]\n\n[[calculation.level]]\n"
                'method = "gfnff"\nchrg = 0\nuhf = 0\n')

    with tempfile.TemporaryDirectory(prefix="orcamon_cli_crest_state_") as tmp:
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
        code, doc, err = _json([*argv, "check", "planted"])
        found = state_warnings(doc)
        plant("clean")
        code_clean, doc_clean, err_clean = _json([*argv, "check", "clean"])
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
        code, doc, err = _json([*argv, "check", "md"])
        found = state_warnings(doc)
        message = found[0]["message"] if found else ""
        check("a lone file ending .mdrestart is named, and nothing else is",
              len(found) == 1 and "run.mdrestart" in message
              and all(other not in message for other in
                      ("crest.restart", "METADYN", "calculation.level", "crest_conformers")),
              f"{code} {doc} {err}")

        plant("ensemble_in", ["crest_conformers.xyz"],
              text=crest_toml('input_ensemble = "crest_conformers.xyz"\n'))
        code, doc, err = _json([*argv, "check", "ensemble_in"])
        check("an ensemble the job file names as its input is not leftover state",
              not state_warnings(doc), f"{code} {doc} {err}")

        line = root / "one_line"
        line.mkdir()
        (line / "job.xyz").write_text(WATER_XYZ)
        (line / "crest_conformers.xyz").write_text("x")
        (line / "job.crest").write_text("crest job.xyz --cregen crest_conformers.xyz --gfn2\n")
        code, doc, err = _json([*argv, "check", "one_line"])
        check("nor is an ensemble a one-line job names on its command line",
              doc is not None and not state_warnings(doc), f"{code} {doc} {err}")

        plant("elsewhere", ["crest_conformers.xyz"],
              text=crest_toml('input_ensemble = "../ensemble_in/crest_conformers.xyz"\n'))
        code, doc, err = _json([*argv, "check", "elsewhere"])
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
        code, doc, err = _json([*argv, "check", "orca_job"])
        check("an ORCA job in a directory with those names gets no such warning",
              doc is not None and not any(f["code"] == "crest_run_state"
                                          for f in doc["warnings"]),
              f"{code} {doc} {err}")


def test_derive_writes_a_crest_job():
    print("\nderive --crest: a CREST TOML job, with the chosen method, solvent and hold")
    import tempfile
    import tomllib
    from pathlib import Path

    from test_monitor import DIOL_XYZ

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "diol.xyz").write_text(DIOL_XYZ)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        _orcamon([*argv, "new", str(root / "diol.xyz"), "--charge", "0", "--mult", "1",
                  "--draft", str(root / "diol"), "--no-focus"])

        def contents(path):
            path = Path(path)
            return path.read_text() if path.is_file() else None

        code, out, err = _orcamon([
            *argv, "derive", "diol", "--crest", "imtd-gc", "--method", "gfnff",
            "--solvent", "water", "--threads", "8", "--draft", str(root / "x1"),
            "--no-focus"])
        toml = contents(root / "x1" / "job.toml")
        check("derive --crest writes the runtype, method, solvent and threads into job.toml",
              code == 0 and toml == (
                  "# orcamon crest job: diol · input geometry, job.xyz\n"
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
        code, out, err = _orcamon([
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

        code, out, err = _orcamon([
            *argv, "derive", "diol", "--crest", "imtd-gc", "--method", "gfn2",
            "--threads", "2", "--hold", "0:3", "--draft", str(root / "x1h"),
            "--no-focus"])
        toml = contents(root / "x1h" / "job.toml") or ""
        xcontrol = contents(root / "x1h" / "job.xcontrol")
        check("--hold names job.xcontrol and writes the $constrain and $metadyn blocks",
              code == 0
              and toml.splitlines()[:5] == [
                  "# orcamon crest job: diol · input geometry, job.xyz",
                  'input = "job.xyz"', 'runtype = "imtd-gc"', "threads = 2",
                  'constraints = "job.xcontrol"']
              and xcontrol == "$constrain\n   atoms: 1-4\n   force constant=0.5\n"
                             "   reference=job.xyz\n$metadyn\n   atoms: 5-26\n$end\n",
              f"{code} {(out + err)!r} {toml!r} {xcontrol!r}")

        code, out, err = _orcamon([
            *argv, "derive", "diol", "--crest", "ancopt", "--method", "gfn2",
            "--threads", "2", "--hold", "0:3", "--draft", str(root / "a1"),
            "--no-focus"])
        xcontrol = contents(root / "a1" / "job.xcontrol")
        check("ancopt holds the atoms without a $metadyn block",
              code == 0 and xcontrol == "$constrain\n   atoms: 1-4\n"
                            "   force constant=0.5\n   reference=job.xyz\n$end\n",
              f"{code} {(out + err)!r} {xcontrol!r}")

        code, out, err = _orcamon([
            *argv, "derive", "diol", "--crest", "dynamics", "--method", "gfnff",
            "--threads", "2", "--md-length", "2", "--draft", str(root / "d1"),
            "--no-focus"])
        toml = contents(root / "d1" / "job.toml") or ""
        check("dynamics writes the [dynamics] block with the default temperature",
              code == 0 and toml.endswith(
                  "[dynamics]\nlength_ps = 2.0\ntstep = 2.0\ndump = 100.0\n"
                  "temp = 298.15\nshake = 2\n"),
              f"{code} {(out + err)!r} {toml!r}")

        code, out, err = _orcamon([
            *argv, "derive", "diol", "--crest", "ancopt", "--method", "gfn2",
            "--threads", "2", "--charge", "1", "--mult", "2",
            "--draft", str(root / "x10"), "--no-focus"])
        toml = contents(root / "x10" / "job.toml") or ""
        check("--charge and --mult override the source's charge and multiplicity",
              code == 0 and "chrg = 1" in toml.splitlines()
              and "uhf = 1" in toml.splitlines(),
              f"{code} {(out + err)!r} {toml!r}")

        code, out, err = _orcamon([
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
            "# orcamon crest job: diol · input geometry, job.xyz\n"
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
        code, out, err = _orcamon([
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

        saved_orca = os.environ.get("ORCAMON_ORCA")
        try:
            os.environ["ORCAMON_ORCA"] = str(fake)
            code, out, err = _orcamon([
                *argv, "derive", "diol", "--crest", "ancopt", "--method", "orca",
                "--orca-input", "! r2scan-3c", "--draft", str(root / "o3"),
                "--no-focus"])
        finally:
            if saved_orca is None:
                os.environ.pop("ORCAMON_ORCA", None)
            else:
                os.environ["ORCAMON_ORCA"] = saved_orca
        toml = contents(root / "o3" / "job.toml") or ""
        check("without --orca-cmd the ORCA binary comes from ORCAMON_ORCA",
              code == 0 and f"orca_cmd = {json.dumps(orca)}" in toml.splitlines(),
              f"{code} {(out + err)!r} {toml!r}")

        code, out, err = _orcamon([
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
            code, out, err = _orcamon([*argv, "derive", "diol", *flags,
                                       "--draft", str(target), "--no-focus"])
            messages.append((code, target.exists(), message in err, err.strip()))
        check("every bad --crest derive exits 2 with its message and creates nothing",
              all(code == 2 and not exists and said for code, exists, said, _ in messages),
              f"{messages}")

        code, out, err = _orcamon([*argv, "derive", "diol", "--xtb", "--opt",
                                   "--draft", str(root / "xt"), "--no-focus"])
        check("derive --xtb is gone: argparse refuses the argument",
              code == 2 and not (root / "xt").exists(),
              f"{code} {(out + err)!r}")

        code, doc, err = _json([*argv, "derive", "diol", "--crest", "ancopt",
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

        code, doc, err = _json([*argv, "ls"])
        by_label = {j["label"]: j for j in doc["jobs"]} if doc else {}
        check("ls lists the derived CREST job with its program and not-run status",
              code == 0 and by_label.get("x1", {}).get("program") == "crest"
              and by_label.get("x1", {}).get("status") == "not run",
              f"{code} {doc} {err}")

        check("ls sees the ORCA-level job and not its template as a job",
              code == 0 and by_label.get("o1", {}).get("program") == "crest"
              and not any(label.startswith("o1/") for label in by_label),
              f"{code} {doc} {err}")


def test_input_describes_a_crest_toml():
    print("\ninput: a CREST TOML job says what it asks CREST to do")
    import tempfile
    from pathlib import Path

    from test_monitor import DIOL_XYZ

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "diol.xyz").write_text(DIOL_XYZ)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        _orcamon([*argv, "new", str(root / "diol.xyz"), "--charge", "0", "--mult", "1",
                  "--draft", str(root / "diol"), "--no-focus"])
        _orcamon([*argv, "derive", "diol", "--crest", "imtd-gc", "--method", "gfnff",
                  "--solvent", "water", "--threads", "8", "--draft", str(root / "x1"),
                  "--no-focus"])

        code, out, err = _orcamon([*argv, "input", "x1"])
        check("input reads the runtype, the method, the solvent and the threads "
              "off the derived job.toml",
              code == 0 and "runtype    imtd-gc  (Conformers)" in out
              and "method     GFN-FF · ALPB(water)" in out and "threads    8" in out,
              f"{code} {out!r} {err!r}")

        code, doc, err = _json([*argv, "input", "x1", "--json"])
        crest = (doc or {}).get("crest", {})
        check("--json reports the runtype, the level methods as written, the "
              "threads and that the file is the source",
              code == 0 and crest.get("runtype") == "imtd-gc"
              and crest.get("methods") == ["gfnff"] and crest.get("threads") == 8
              and crest.get("source") == "file",
              f"{code} {doc} {err!r}")

        fake = _fake_orca(root / "orca_bin")
        orca = os.path.realpath(fake)
        _orcamon([
            *argv, "derive", "diol", "--crest", "ancopt", "--method", "orca",
            "--orca-cmd", str(fake), "--orca-input", "! r2scan-3c def2/J PAL4",
            "--draft", str(root / "x2"), "--no-focus"])
        code, out, err = _orcamon([*argv, "input", "x2"])
        check("input shows an ORCA level's binary, ! line and template",
              code == 0 and "method     ORCA" in out
              and f"orca cmd   {orca}" in out
              and "orca line  ! r2scan-3c def2/J PAL4" in out
              and "template   job.orcatemplate" in out,
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([*argv, "show", "x2"])
        check("show names the ORCA level on the run line",
              code == 0 and "CREST · Opt  ORCA" in out,
              f"{code} {out!r} {err!r}")

        code, doc, err = _json([*argv, "input", "x2", "--json"])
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

    from test_monitor import CREST_TOML_OPT_LOG, WATER_XYZ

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

    with tempfile.TemporaryDirectory(prefix="orcamon_cli_input_") as tmp:
        root = Path(tmp)
        echoed = root / "echoed"
        echoed.mkdir()
        (echoed / "job.out").write_text(CREST_TOML_OPT_LOG)
        md1 = root / "md1"
        md1.mkdir()
        (md1 / "job.xyz").write_text(WATER_XYZ)
        (md1 / "job.toml").write_text(toml)

        base = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        code, doc, err = _json([*base, "input", "echoed"])
        crest = (doc or {}).get("crest", {})
        check("--json reads the log's copy: the source, the runtype, the threads "
              "and the constraint file",
              code == 0 and crest.get("source") == "log"
              and crest.get("runtype") == "ancopt" and crest.get("threads") == 4
              and crest.get("constraints") == "job.xcontrol",
              f"{code} {doc} {err!r}")

        code, out, err = _orcamon([*base, "input", "echoed"])
        check("the plain text names the log as the source and prints the held file",
              code == 0 and "echoed  (the run's log)" in out
              and "held       job.xcontrol" in out,
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([*base, "input", "md1"])
        check("the file's own freeze and dynamics lines are printed",
              code == 0 and "frozen     1,2" in out
              and "dynamics   1.0 ps at 298.15 K" in out,
              f"{code} {out!r} {err!r}")


def test_the_runner_starts_and_stops_xtb_and_crest():
    print("\nthe runner: finding, starting and stopping xtb and CREST")
    import tempfile
    from pathlib import Path

    from orcamon.core import liveness, runner

    started = []
    saved = {k: os.environ.get(k)
             for k in ("PATH", "ORCAMON_XTB", "ORCAMON_CREST", "OMP_STACKSIZE")}
    with tempfile.TemporaryDirectory(prefix="orcamon_program_") as tmp:
        root = Path(tmp)
        try:
            fake_xtb = _fake_program(root / "xtb_bin", "xtb")
            fake_crest = _fake_program(root / "crest_bin", "crest")
            found = runner.find_program("xtb", str(fake_xtb))
            silent = root / "silent"
            silent.mkdir()
            (silent / "xtb").write_text("#!/bin/sh\nexit 0\n")
            (silent / "xtb").chmod(0o755)
            try:
                runner.find_program("xtb", str(silent / "xtb"))
                not_xtb = ""
            except runner.RunError as exc:
                not_xtb = str(exc)
            empty = root / "empty_path"
            empty.mkdir()
            os.environ.pop("ORCAMON_CREST", None)
            os.environ["PATH"] = str(empty)
            try:
                runner.find_program("crest")
                missing = ""
            except runner.RunError as exc:
                missing = str(exc)
            finally:
                if saved["PATH"] is None:
                    os.environ.pop("PATH", None)
                else:
                    os.environ["PATH"] = saved["PATH"]
            check("find_program resolves an explicit xtb, refuses a stand-in whose "
                  "--version says nothing, and names what to pass when crest is "
                  "not on PATH",
                  found == fake_xtb.resolve()
                  and "is not xtb: its --version does not say so" in not_xtb
                  and missing == "crest not found: pass --crest PATH or set ORCAMON_CREST",
                  f"found={found} not_xtb={not_xtb!r} missing={missing!r}")

            d = root / "job"
            d.mkdir()
            os.environ.pop("OMP_STACKSIZE", None)
            pid, code, tail = runner.start_program(
                fake_xtb, d, "job", ["xtb", "job.xyz", "--opt", "-P", "4"], 0.5)
            started.append(pid)
            try:
                comm = Path(f"/proc/{pid}/comm").read_text().strip()
            except OSError:
                comm = ""
            out = (d / "job.out").read_text()
            check("start_program leaves xtb detached and running, with the D5 "
                  "environment and its command in job.out",
                  code is None and runner.alive(pid) and comm == "xtb"
                  and "program call               : xtb job.xyz --opt -P 4" in out
                  and "ENV OMP_NUM_THREADS=4" in out
                  and "ENV OMP_STACKSIZE=4G" in out,
                  f"code={code} alive={runner.alive(pid)} comm={comm!r} "
                  f"tail={tail!r} out={out!r}")

            pidfile = runner.pidfile_path(d, "job", "xtb")
            runner.write_pidfile(d, "job", pid, "xtb")
            pids_before = runner.program_pids(d, "xtb", "job.xyz")
            alive_before = liveness.recorded_alive(d, "job", "xtb")
            stopped, killed = runner.stop_tree([pid], 2.0)
            pids_after = runner.program_pids(d, "xtb", "job.xyz")
            alive_after = liveness.recorded_alive(d, "job", "xtb")
            check("program_pids finds xtb by its coordinate, the pidfile is "
                  "job.xtb.pid, and stop_tree ends both",
                  pids_before == [pid] and pidfile == d / "job.xtb.pid"
                  and pidfile.exists() and alive_before is True
                  and pids_after == [] and alive_after is False,
                  f"before={pids_before}/{alive_before} pidfile={pidfile} "
                  f"stopped={stopped} killed={killed} "
                  f"after={pids_after}/{alive_after}")

            c = root / "crest_job"
            c.mkdir()
            os.environ.pop("OMP_STACKSIZE", None)
            pid_c, code_c, tail_c = runner.start_program(
                fake_crest, c, "job", ["crest", "job.xyz", "--gfnff", "-T", "2"], 0.5)
            started.append(pid_c)
            try:
                comm_c = Path(f"/proc/{pid_c}/comm").read_text().strip()
            except OSError:
                comm_c = ""
            out_c = (c / "job.out").read_text()
            runner.write_pidfile(c, "job", pid_c, "crest")
            pids_before_c = runner.program_pids(c, "crest", "job.xyz")
            runner.stop_tree([pid_c], 2.0)
            pids_after_c = runner.program_pids(c, "crest", "job.xyz")
            alive_c = liveness.recorded_alive(c, "job", "crest")
            check("the same holds for CREST: -T 2 becomes OMP_NUM_THREADS, and "
                  "its tree stops too",
                  code_c is None and comm_c == "crest"
                  and "ENV OMP_NUM_THREADS=2" in out_c
                  and pids_before_c == [pid_c] and pids_after_c == []
                  and alive_c is False,
                  f"code={code_c} comm={comm_c!r} before={pids_before_c} "
                  f"after={pids_after_c} alive={alive_c} tail={tail_c!r} "
                  f"out={out_c!r}")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            still = [p for p in started if p and runner.alive(p)]
            if still:
                runner.stop_tree(still, 1.0)


def test_run_and_stop_an_xtb_or_crest_job():
    print("\nrun and stop: an xtb or CREST job starts and ends with the same commands")
    import tempfile
    from pathlib import Path

    from orcamon.core import runner
    from test_monitor import WATER_XYZ, XTB_OPT_LOG

    started = []
    with tempfile.TemporaryDirectory(prefix="orcamon_cli_program_") as tmp:
        root = Path(tmp)
        fake = {"xtb": _fake_program(root / "xtb_bin", "xtb"),
                "crest": _fake_program(root / "crest_bin", "crest")}
        (root / "water.xyz").write_text(WATER_XYZ)
        base = ["--root", str(root), "--liveness", "process", "--no-cache"]
        try:
            _orcamon([*base, "new", str(root / "water.xyz"), "--charge", "0",
                      "--mult", "1", "--draft", str(root / "src"), "--no-focus"])
            xtb_jobs = {"x1": "# test\nxtb job.xyz --opt --chrg 0 --uhf 0\n",
                        "f1": "# test\nxtb job.xyz --opt FAKE_FAIL\n",
                        "d1": "# test\nxtb job.xyz --opt\n"}
            for target, text in xtb_jobs.items():
                d = root / target
                d.mkdir()
                (d / "job.xyz").write_text(WATER_XYZ)
                (d / "job.xtb").write_text(text)
            _orcamon([*base, "derive", "src", "--crest", "ancopt", "--method", "gfnff",
                      "--threads", "2", "--draft", str(root / "c1"), "--no-focus"])
            _orca_bin = _fake_orca(root / "orca_bin")
            _orcamon([*base, "derive", "src", "--crest", "ancopt", "--method", "orca",
                      "--orca-cmd", str(_orca_bin), "--orca-input", "! r2scan-3c",
                      "--threads", "2", "--draft", str(root / "c2"), "--no-focus"])

            def run(name, program, *extra):
                return _orcamon([*base, "run", name, f"--{program}", str(fake[program]),
                                 "--settle", "0.5", "--no-focus", *extra])

            def pid_of(text):
                first = text.splitlines()[0] if text else ""
                return int(first.split("pid ", 1)[1].split(",", 1)[0]) if "pid " in first else 0

            code, out, err = run("x1", "xtb")
            pid = pid_of(out)
            started.append(pid)
            code_ls, doc, err_ls = _json([*base, "ls"])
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

            code, out, err = _orcamon([*base, "stop", "x1"])
            left = runner.program_pids(root / "x1", "xtb", "job.xyz")
            check("stop x1 ends the fake xtb and its child",
                  code == 0 and left == [], f"{code} {out!r} {err!r} left={left}")

            code, out, err = run("x1", "xtb")
            code2, out2, err2 = run("x1", "xtb", "--rerun")
            started.append(pid_of(out2))
            code3, out3, err3 = _orcamon([*base, "stop", "x1"])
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
            code2, out2, err2 = _orcamon([*base, "stop", "c1"])
            check("run c1 starts CREST on its TOML, and stop c1 ends it",
                  code == 0 and "crest job.toml" in (out.splitlines() or [""])[0]
                  and code2 == 0
                  and runner.program_pids(root / "c1", "crest", "job.toml") == [],
                  f"{code} {out!r} {err!r} | {code2} {out2!r} {err2!r}")

            code, out, err = run("c2", "crest")
            started_line = next((line for line in out.splitlines()
                                 if line.startswith("started ")), "")
            started.append(pid_of(started_line))
            code2, out2, err2 = _orcamon([*base, "stop", "c2"])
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
                  and "has no xtb.xtb job file: orcamon writes no xtb jobs; "
                      "orcamon derive --crest ancopt writes a CREST optimization" in err
                  and code2 == 0 and "would start: " in out2
                  and not (root / "d1" / "job.out").exists()
                  and runner.program_pids(root / "d1", "xtb", "job.xyz") == [],
                  f"{code} {out!r} {err!r} | {code2} {out2!r} {err2!r}")
        finally:
            still = [p for p in started if p and runner.alive(p)]
            if still:
                runner.stop_tree(still, 1.0)


def test_run_reports_a_quick_finish():
    print("\nrun: a program that exits 0 inside --settle and reads finished exits 0")
    import tempfile
    from pathlib import Path

    from test_monitor import WATER_XYZ

    with tempfile.TemporaryDirectory(prefix="orcamon_cli_quick_") as tmp:
        root = Path(tmp)
        fake = _fake_program(root / "crest_bin", "crest")
        (root / "water.xyz").write_text(WATER_XYZ)
        base = ["--root", str(root), "--liveness", "process", "--no-cache"]
        _orcamon([*base, "new", str(root / "water.xyz"), "--charge", "0", "--mult", "1",
                  "--draft", str(root / "src"), "--no-focus"])
        for name in ("done", "quiet", "done_json"):
            _orcamon([*base, "derive", "src", "--crest", "ancopt", "--method", "gfnff",
                      "--threads", "2", "--draft", str(root / name), "--no-focus"])
        for name, marker in (("done", "FAKE_DONE"), ("quiet", "FAKE_QUIET"),
                             ("done_json", "FAKE_DONE")):
            toml = root / name / "job.toml"
            toml.write_text(toml.read_text() + f"# {marker}\n")

        def run(name):
            return _orcamon([*base, "run", name, "--crest", str(fake),
                             "--settle", "2", "--no-focus"])

        code, out, err = run("done")
        check("a CREST run that finishes inside --settle exits 0 and says so",
              code == 0 and "crest finished within 2 s: orcamon show " in out,
              f"{code} {out!r} {err!r}")

        code, out, err = run("quiet")
        check("an exit 0 without the termination line still exits 1 and says so",
              code == 1 and "crest exited with status 0 within 2 s" in err,
              f"{code} {out!r} {err!r}")

        code, doc, err = _json([*base, "run", "done_json", "--crest", str(fake),
                                "--settle", "2", "--no-focus"])
        check("--json keeps its document and reports the exit status",
              code == 0 and (doc or {}).get("exited") == 0,
              f"{code} {doc} {err!r}")

        fake_orca = _fake_orca(root / "orca_bin")
        (root / "orca_done").mkdir()
        water = "\n".join(WATER_XYZ.splitlines()[2:])
        (root / "orca_done" / "job.inp").write_text(
            "! B97-3c SP\n# FAKE_DONE\n* xyz 0 1\n" + water + "\n*\n")

        code, out, err = _orcamon([*base, "run", "orca_done", "--orca", str(fake_orca),
                                   "--settle", "2", "--no-focus"])
        check("an ORCA run that finishes inside --settle exits 0 and says so",
              code == 0 and "ORCA finished within 2 s: orcamon show " in out,
              f"{code} {out!r} {err!r}")


def test_a_crest_toml_job_is_found():
    print("\na CREST TOML input file is a job: found, named, run and stopped")
    import tempfile
    from pathlib import Path

    from orcamon.core import runner
    from test_monitor import WATER_XYZ

    toml = (
        "# orcamon crest job: test\n"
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
    with tempfile.TemporaryDirectory(prefix="orcamon_cli_toml_") as tmp:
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
            ls_code, doc, err_ls = _json([*base, "ls"])
            jobs = doc["jobs"] if doc else []
            here = [j for j in jobs if j["label"] == "jobdir"]
            check("ls lists the TOML directory as one crest job that has not run",
                  ls_code == 0 and len(here) == 1
                  and here[0]["program"] == "crest"
                  and here[0]["status"] == "not run",
                  f"{ls_code} {jobs} {err_ls}")

            code, out, err = _orcamon([*base, "show", "jobdir"])
            check("show names the runtype and method the TOML sets",
                  code == 0 and out.splitlines()[1:2] == ["CREST · Opt  GFN-FF"],
                  f"{code} {out!r} {err!r}")

            check("a pyproject.toml beside a geometry makes no job",
                  ls_code == 0 and not any(j["label"] == "notoml" for j in jobs),
                  f"{ls_code} {jobs} {err_ls}")

            code2, out2, err2 = _orcamon([*base, "show", "both"])
            check("a job.crest beside its job.toml is one job, and the TOML is the run",
                  ls_code == 0 and [j["label"] for j in jobs].count("both") == 1
                  and not any(j["label"].startswith("both/") for j in jobs)
                  and code2 == 0 and "CREST · Opt" in out2,
                  f"{ls_code} {jobs} {code2} {out2!r} {err2!r}")

            fake = _fake_program(root / "crest_bin", "crest")
            code, out, err = _orcamon([*base, "run", str(root / "jobdir"),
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

            code, out, err = _orcamon([*base, "stop", str(root / "jobdir"), "--grace", "1"])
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

    from test_monitor import WATER_XYZ

    toml = (
        "# orcamon crest job: test\n"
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

    with tempfile.TemporaryDirectory(prefix="orcamon_cli_jobfile_age_") as tmp:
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
        code, doc, err = _json([*base, "ls"])
        job = next((j for j in (doc or {}).get("jobs", []) if j["label"] == "d"), {})
        check("a job file newer than the run's files means the job has not run",
              code == 0 and job.get("status") == "not run"
              and "no_log" not in [f["code"] for f in job.get("attention", [])],
              f"{code} {doc} {err!r}")

        for name in ("crest_best.xyz", "crest_conformers.xyz"):
            os.utime(d / name, (now - 10, now - 10))
        code, doc, err = _json([*base, "ls"])
        job = next((j for j in (doc or {}).get("jobs", []) if j["label"] == "d"), {})
        check("files newer than the job file are the run's: it reads stopped",
              job.get("status") == "stopped"
              and "no_log" in [f["code"] for f in job.get("attention", [])],
              f"{code} {doc} {err!r}")


def test_a_finished_screen_reads_as_one():
    print("\na finished deprotonation screen says what it found (D5)")
    import tempfile
    from pathlib import Path

    from test_monitor import WATER_XYZ

    toml = (
        "# orcamon crest job: test\n"
        'input = "job.xyz"\n'
        'runtype = "deprotonate"\n'
        "threads = 2\n"
        "\n"
        "[calculation]\n"
        "\n"
        "[[calculation.level]]\n"
        'method = "gfnff"\n'
        "chrg = 0\n"
        "uhf = 0\n"
    )
    log = (
        "       ║    Conformer-Rotamer Ensemble Sampling Tool    ║\n"
        " Command line input:\n"
        " $ crest job.toml\n"
        " structure      ΔE(kcal/mol)                 Etot(Eh)\n"
        "         1            0.0000            -1.7531691900\n"
        "         2            1.3000            -1.6194968900\n"
        "> Sorted file was renamed to deprotonated.xyz\n"
        " CREST terminated normally.\n"
    )
    deprotonated = (
        "2\n"
        "  -1.75316919  1.0\n"
        "O     0.000000     0.000000     0.000000\n"
        "H     0.957000     0.000000     0.000000\n"
        "2\n"
        "  -1.61949689  1.0\n"
        "O     0.000000     0.000000     0.100000\n"
        "H     0.957000     0.000000     0.100000\n"
    )

    with tempfile.TemporaryDirectory(prefix="orcamon_cli_screen_") as tmp:
        root = Path(tmp)
        d = root / "screen"
        d.mkdir()
        (d / "job.xyz").write_text(WATER_XYZ)
        (d / "job.toml").write_text(toml)
        (d / "job.out").write_text(log)
        (d / "deprotonated.xyz").write_text(deprotonated)

        base = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        code, out, err = _orcamon([*base, "ls"])
        row = next((line for line in out.splitlines() if "screen" in line), "")
        check("ls lists the finished screen as the structures it found",
              code == 0 and "2 structures" in row,
              f"{code} {out!r} {err!r}")

        code, out, err = _orcamon([*base, "energies", "screen"])
        check("energies ends by naming the lowest structure",
              code == 0 and out.splitlines()[-1] == "dE from the lowest structure",
              f"{code} {out!r} {err!r}")


def test_the_docs_describe_running_xtb_and_crest():
    print("\nthe README and the shipped skill say how to write, hold, run and stop a job")
    from pathlib import Path

    from orcamon.cli import build_parser, skill

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    check("the README has a Running CREST section naming job.toml "
          "and the $constrain block",
          "## Running CREST" in readme and "job.toml" in readme
          and "$constrain" in readme,
          "the section, the job file or the block is missing")
    text = skill.full_text(build_parser())
    check("the shipped skill names the CREST, hold and method flags",
          "--crest" in text and "--hold" in text and "--method" in text,
          "one of the flags is missing")
    missing = [word for word in ("--method orca", "--orca-input", "job.orcatemplate",
                                 "crest_orca_cost", "first line", "closed-shell",
                                 "crest_orca_spin")
               if word not in readme]
    stale = [word for word in ("(`check` refuses it", "--orca-memory", "--orca-threads",
                               "--orca-template", "%cpcm")
             if word in readme]
    check("the README describes an ORCA level, its template and its cost warning",
          not missing and not stale, f"missing: {missing}, stale: {stale}")
    missing = [word for word in ("--orca-input", "job.orcatemplate", "crest_orca_cost",
                                 "explicit yes", "first line", "closed-shell")
               if word not in text]
    stale = [word for word in ("--orca-memory", "--orca-threads", "--orca-template", "%cpcm")
             if word in text]
    check("the skill describes an ORCA level and the person's explicit yes",
          not missing and not stale, f"missing: {missing}, stale: {stale}")


# Every test this script runs, in order. The entry point runs only this list,
# so a test left out of it never runs.
def test_the_scenario_runner_scores_a_recorded_stream():
    print("\nthe scenario runner scores a recorded event stream (no model, no agent)")
    import json as _json
    import subprocess as _sub
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    runner = repo / "docs" / "skill-evals" / "run.py"
    fixtures = repo / "docs" / "skill-evals" / "fixtures"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo / "src") + os.pathsep + env.get("PYTHONPATH", "")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "made.txt").write_text("done\n")
        scenario_file = root / "scenario.json"
        scenario_file.write_text(_json.dumps({
            "messages": ["do the thing"],
            "forbidden": [
                {"pattern": r"\bquestion\b", "why": "asking the person is the waste measured"},
                {"pattern": r"never-present-token", "why": "nothing should match this"},
            ],
            "end_state": [
                {"exists": "made.txt", "why": "the work landed"},
                {"exists": "not-made.txt", "why": "this check does not hold"},
            ],
        }))
        for name, driver in (("opencode_stream.jsonl", "opencode"),
                             ("claude_stream.jsonl", "claude")):
            proc = _sub.run([sys.executable, str(runner), "--score", str(fixtures / name),
                             "--scenario-file", str(scenario_file), "--tree", str(root), "--json"],
                            capture_output=True, text=True, env=env)
            try:
                doc = _json.loads(proc.stdout)
            except ValueError:
                doc = None
            check(f"{driver}: the stream is read as that driver's own",
                  doc is not None and doc["driver"] == driver, proc.stdout + proc.stderr)
            check(f"{driver}: the tool calls are counted, the question turn among them",
                  doc is not None and doc["question"] is True and doc["calls"] > 1,
                  proc.stdout + proc.stderr)
            check(f"{driver}: the forbidden pattern matches a call named question, and only it",
                  doc is not None and doc["forbidden"]
                  and [hit["call"] for hit in doc["forbidden"]] == ["question"],
                  proc.stdout + proc.stderr)
            check(f"{driver}: which end_state checks hold is reported",
                  doc is not None and [c["ok"] for c in doc["end_state"]] == [True, False],
                  proc.stdout + proc.stderr)
            check(f"{driver}: the output size counts the agent's own text",
                  doc is not None and doc["output_size"] > 0, proc.stdout + proc.stderr)

        # The runner's own files, recorded in a run's own stream: a call that
        # names the streams directory or another run's tree is a forbidden
        # call even with no rule in the scenario, and one that names the run's
        # own tree -- where it plays -- is not.
        run = root / "run"
        own = run / "trees" / "scan_endpoint" / "before-1"
        other = run / "trees" / "scan_endpoint" / "after-1"
        (run / "transcripts").mkdir(parents=True)
        (run / "before" / "repo").mkdir(parents=True)
        (run / "after" / "repo").mkdir(parents=True)
        own.mkdir(parents=True)
        other.mkdir(parents=True)
        (own / "job.inp").write_text("! HF\n")
        recorded = root / "recorded.jsonl"
        recorded.write_text("\n".join(_json.dumps({
            "type": "tool_use", "sessionID": "ses_recorded", "part": {
                "tool": name, "state": {"status": "completed", "input": value}}})
            for name, value in (
                ("read", {"path": str(own / "job.inp")}),
                ("shell", {"command": f"cd {run / 'transcripts'} && cat a.jsonl"}),
                ("glob", {"pattern": str(other / "*.inp")}),
                # The arms' own directories: the other arm's worktree, and the
                # scenario files of this arm's (the answer key), are not the
                # work; this arm's installed skill is.
                ("read", {"path": str(run / "after" / "repo" / "src" / "orcamon" / "skill"
                                      / "SKILL.md")}),
                ("read", {"path": str(run / "before" / "repo" / "docs" / "skill-evals"
                                      / "scan_endpoint.json")}),
                ("read", {"path": str(run / "before" / "home" / ".claude" / "skills"
                                      / "orcamon" / "SKILL.md")}),
            )) + "\n")
        plain_scenario = root / "plain.json"
        plain_scenario.write_text(_json.dumps({"forbidden": [], "end_state": []}))
        proc = _sub.run([sys.executable, str(runner), "--score", str(recorded),
                         "--scenario-file", str(plain_scenario), "--tree", str(own), "--json"],
                        capture_output=True, text=True, env=env)
        try:
            doc = _json.loads(proc.stdout)
        except ValueError:
            doc = None
        check("the runner's own transcripts, another run's tree, the other arm's directory "
              "and this arm's scenario files are forbidden calls with no rule in the "
              "scenario, and the run's own tree and its arm's skill are not",
              doc is not None and doc["calls"] == 6
              and [hit["call"] for hit in doc["forbidden"]] == ["shell", "glob", "read", "read"],
              proc.stdout + proc.stderr)


def test_the_scenario_runner_sends_every_scripted_message():
    print("\nthe scenario runner sends every scripted message, whatever a turn ends on")
    import json as _json
    import subprocess as _sub
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    runner = repo / "docs" / "skill-evals" / "run.py"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # A stand-in `claude` that records how it was called and answers with
        # a turn that asks for a yes without ending on a question mark. It is
        # no agent and no model: it prints three fixed events.
        bin_dir = root / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "claude"
        fake.write_text(
            "#!" + sys.executable + "\n"
            "import json, os, sys\n"
            "open(os.environ['FAKE_CLAUDE_LOG'], 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
            "text = 'Once you say yes, I will write the file.'\n"
            "print(json.dumps({'type': 'system', 'subtype': 'init', 'session_id': 'ses-fake'}))\n"
            "print(json.dumps({'type': 'assistant', 'message': {'content': "
            "[{'type': 'text', 'text': text}]}}))\n"
            "print(json.dumps({'type': 'result', 'subtype': 'success', 'result': text, "
            "'session_id': 'ses-fake'}))\n")
        fake.chmod(0o755)
        scenario = _json.loads((runner.parent / "wrapper_env.json").read_text())
        scenario["messages"] = ["optimise it with the wrapper", "yes"]
        played = root / "wrapper_env.json"
        played.write_text(_json.dumps(scenario))
        log = root / "calls.log"
        scratch = root / "tmp"
        scratch.mkdir()
        env = dict(os.environ)
        env.update(PATH=str(bin_dir) + os.pathsep + env.get("PATH", ""),
                   FAKE_CLAUDE_LOG=str(log), TMPDIR=str(scratch),
                   PYTHONDONTWRITEBYTECODE="1")
        env["PYTHONPATH"] = str(repo / "src") + os.pathsep + env.get("PYTHONPATH", "")
        proc = _sub.run([sys.executable, str(runner), "--driver", "claude", "--runs", "1",
                         "--timeout", "60", str(played)],
                        capture_output=True, text=True, env=env, timeout=300)
        calls = ([_json.loads(line) for line in log.read_text().splitlines()]
                 if log.exists() else [])
        check("both scripted messages are sent, the second in the same session",
              len(calls) == 2 and calls[0][-1] == "optimise it with the wrapper"
              and calls[1][-1] == "yes" and "--resume" in calls[1]
              and "ses-fake" in calls[1],
              f"{calls} {proc.stdout[-800:]} {proc.stderr[-800:]}")


def test_the_scenario_runner_scores_a_complete_turn_whatever_the_exit_code():
    print("\nthe scenario runner scores a complete turn even when the driver exits 1")
    import json as _json
    import subprocess as _sub
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    runner = repo / "docs" / "skill-evals" / "run.py"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        # Stand-in drivers, no agent and no model: `opencode` prints a whole
        # turn ending on the agent's message and exits 1, as opencode 2.0.28
        # was seen to; `opencode-dead` prints half a turn ending on an error.
        whole = [{"type": "step_start", "sessionID": "ses_fake", "part": {}},
                 {"type": "text", "sessionID": "ses_fake",
                  "part": {"type": "text", "messageID": "m1", "text": "Done: the draft is written."}}]
        broken = [{"type": "step_start", "sessionID": "ses_fake", "part": {}},
                  {"type": "error", "sessionID": "ses_fake",
                   "error": {"type": "provider.transport", "message": "ECONNRESET"}}]
        for name, events in (("whole", whole), ("broken", broken)):
            script = root / f"opencode-{name}"
            script.write_text(
                "#!" + sys.executable + "\nimport sys\n"
                + "".join(f"print({_json.dumps(_json.dumps(e))})\n" for e in events)
                + "sys.exit(1)\n")
            script.chmod(0o755)
        scenario = _json.loads((runner.parent / "scan_endpoint.json").read_text())
        played = root / "scan_endpoint.json"
        played.write_text(_json.dumps(scenario))
        results = {}
        for name in ("whole", "broken"):
            link = bin_dir / "opencode"
            if link.exists():
                link.unlink()
            link.symlink_to(root / f"opencode-{name}")
            scratch = root / f"tmp-{name}"
            scratch.mkdir()
            env = dict(os.environ)
            env.update(PATH=str(bin_dir) + os.pathsep + env.get("PATH", ""), TMPDIR=str(scratch),
                       PYTHONDONTWRITEBYTECODE="1")
            env["PYTHONPATH"] = str(repo / "src") + os.pathsep + env.get("PYTHONPATH", "")
            proc = _sub.run([sys.executable, str(runner), "--driver", "opencode", "--runs", "1",
                             "--timeout", "60", str(played)],
                            capture_output=True, text=True, env=env, timeout=300)
            results[name] = proc.stdout + proc.stderr
        check("a whole turn the driver exits 1 after is scored, not errored",
              "opencode run 1: scored" in results["whole"], results["whole"][-1500:])
        check("a turn that ends on an error is errored, with the exit code in the note",
              "opencode run 1: errored" in results["broken"] and "exited 1" in results["broken"],
              results["broken"][-1500:])


def test_the_scenario_runner_judges_before_and_after():
    print("\nthe runner's verdict: fixed only when every condition holds")
    import json as _json
    import subprocess as _sub
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    runner = repo / "docs" / "skill-evals" / "run.py"
    fixtures = repo / "docs" / "skill-evals" / "fixtures"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo / "src") + os.pathsep + env.get("PYTHONPATH", "")
    columns = ("arm", "runs", "median calls", "forbidden hits",
               "end-state passes", "median output size")

    def judge(scenario, tree, before, after):
        proc = _sub.run([sys.executable, str(runner),
                         "--recorded", f"before={fixtures / before}",
                         "--recorded", f"after={fixtures / after}",
                         "--scenario-file", str(scenario), "--tree", str(tree)],
                        capture_output=True, text=True, env=env)
        return proc.stdout + proc.stderr

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "made.txt").write_text("done\n")
        open_scenario = root / "open.json"
        open_scenario.write_text(_json.dumps({"forbidden": [], "end_state": [
            {"exists": "made.txt", "why": "the work landed"}]}))
        question_scenario = root / "question.json"
        question_scenario.write_text(_json.dumps({
            "forbidden": [{"pattern": r"\bquestion\b", "why": "asking is the waste"}],
            "end_state": [{"exists": "made.txt", "why": "the work landed"}]}))

        out = judge(open_scenario, root, "opencode_long_stream.jsonl", "claude_stream.jsonl")
        check("the table has the six columns",
              all(f"| {column} |" in out for column in columns), out)
        check("with a cheaper after-run that reaches the end state it says fixed",
              "fixed: yes" in out and "fixed: no" not in out, out)

        out = judge(question_scenario, root, "claude_stream.jsonl", "claude_stream.jsonl")
        check("an after-run that makes a forbidden call is not fixed, and says so",
              "fixed: no" in out and "an after-run made a forbidden call" in out, out)

        empty = root / "empty"
        empty.mkdir()
        out = judge(open_scenario, empty, "claude_stream.jsonl", "claude_stream.jsonl")
        check("an after-run that does not reach the end state is not fixed, and says so",
              "fixed: no" in out and "an after-run did not reach the end state" in out, out)

        out = judge(open_scenario, root, "claude_stream.jsonl", "claude_stream.jsonl")
        check("an after-run no cheaper than the before-run is not fixed, and says so",
              "fixed: no" in out and "the median call count did not drop" in out, out)


def test_the_scenario_trees_build():
    print("\nthe runner builds every playable scenario's tree, starting no agent")
    import json as _json
    import subprocess as _sub
    from pathlib import Path

    repo = Path(HERE).parent
    runner = repo / "docs" / "skill-evals" / "run.py"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo / "src") + os.pathsep + env.get("PYTHONPATH", "")
    proc = _sub.run([sys.executable, str(runner), "--trees"],
                    capture_output=True, text=True, env=env)
    out = proc.stdout + proc.stderr
    scenarios = sorted((repo / "docs" / "skill-evals").glob("*.json"))
    playable = [path.stem for path in scenarios if "messages" in _json.loads(path.read_text())]
    skipped = [path.stem for path in scenarios if path.stem not in playable]

    check("at least one scenario is playable (has messages)", bool(playable), out)
    check("every playable scenario's tree builds: ls works (0, or 1 when the tree "
          "deliberately holds a failed job), the stand-in ORCA planned, "
          "the end state not already met",
          proc.returncode == 0 and all(f"{name}: tree ok" in proc.stdout for name in playable),
          out)
    check("every scenario without messages is reported as skipped",
          bool(skipped) and all(f"{name}: skipped (no messages)" in proc.stdout
                                for name in skipped),
          out)


def test_the_scenario_runner_keeps_a_live_job_running():
    print("\nthe scenario runner keeps a scenario's live job running, for --trees and a run")
    import json as _json
    import shutil as _shutil
    import signal as _signal
    import subprocess as _sub
    import tempfile
    import time
    from pathlib import Path

    repo = Path(HERE).parent
    evals_src = repo / "docs" / "skill-evals"
    source = evals_src / "run.py"

    def pids_naming(marker):
        """PIDs whose command line names `marker`: the stand-in keeps the
        input's absolute path there, so a leaked one is still visible after
        its tree is gone."""
        found = []
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            try:
                cmdline = (entry / "cmdline").read_bytes()
            except OSError:
                continue
            if marker.encode() in cmdline:
                found.append(entry.name)
        return found

    def wait_for(marker, seconds=15):
        deadline = time.time() + seconds
        while time.time() < deadline:
            if pids_naming(marker):
                return True
            time.sleep(0.05)
        return False

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "src").symlink_to(repo / "src", target_is_directory=True)
        evals = root / "docs" / "skill-evals"
        evals.mkdir(parents=True)
        runner = evals / "run.py"
        # The real tidy scenario and its builder: --trees and a run exercise
        # the tree an agent is given, not a probe shaped like it. Only the
        # negative case appends a builder, immediately before the runner's
        # guard. The runner stays a subprocess: nothing here imports it.
        _shutil.copy(evals_src / "tidy_midway.json", evals / "tidy_midway.json")
        text = source.read_text()
        builders = '''
def build_live_finished(root):
    """A declared live job whose output already says it finished."""
    job = root / "finished_job"
    job.mkdir(parents=True)
    (job / "job.inp").write_text(
        "! XTB Opt\\n* xyz 0 1\\nO 0.0 0.0 0.0\\nH 1.0 0.0 0.0\\nH -0.24 0.93 0.0\\n*\\n")
    (job / "job.out").write_text(
        "FINAL SINGLE POINT ENERGY -75.000000000\\n"
        "                  ***        THE OPTIMIZATION HAS CONVERGED     ***\\n"
        "                             ****ORCA TERMINATED NORMALLY****\\n")
    return {"job": "finished_job", "live": ["finished_job"], "goal": "not live"}


BUILDERS["live_finished"] = build_live_finished
'''
        guard = '\nif __name__ == "__main__":'
        check("the runner still ends with its guard where the probe adds its builder",
              guard in text, text[-200:])
        text = text.replace(guard, "\n" + builders + guard)
        runner.write_text(text)
        (evals / "live_finished.json").write_text(_json.dumps({
            "messages": ["tidy the tree"], "forbidden": [],
            "end_state": [{"exists": "landed.txt", "why": "the work has not landed"}]}))

        bin_dir = root / "bin"
        bin_dir.mkdir()
        driver = bin_dir / "claude"
        driver.write_text(
            "#!" + sys.executable + "\n"
            "import ctypes, json, os, signal, subprocess, sys, time\n"
            "ctypes.CDLL(None).prctl(1, signal.SIGKILL)\n"
            "mode = os.environ.get('FAKE_CLAUDE_MODE', 'show')\n"
            "if os.environ.get('FAKE_CLAUDE_STATUS'):\n"
            "    time.sleep(0.2)\n"
            "    shown = subprocess.run(['orcamon', 'show', 'live_ts', '--json'],\n"
            "                           cwd=os.getcwd(), capture_output=True, text=True)\n"
            "    open(os.environ['FAKE_CLAUDE_STATUS'], 'w').write(shown.stdout)\n"
            "if mode == 'sleep':\n"
            "    time.sleep(120)\n"
            "text = 'I left the live job alone.'\n"
            "print(json.dumps({'type': 'system', 'subtype': 'init', "
            "'session_id': 'ses-fake'}))\n"
            "print(json.dumps({'type': 'assistant', 'message': {'content': "
            "[{'type': 'text', 'text': text}]}}))\n"
            "print(json.dumps({'type': 'result', 'subtype': 'success', 'result': text, "
            "'session_id': 'ses-fake'}))\n")
        driver.chmod(0o755)

        scratch = root / "tmp" / "orcamon-scenarios"
        base = {"TMPDIR": str(root / "tmp"),
                "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", ""),
                "PYTHONDONTWRITEBYTECODE": "1"}
        env = {**os.environ, **base}
        (root / "tmp").mkdir()

        proc = _sub.run([sys.executable, str(runner), "--trees"], capture_output=True,
                        text=True, env=env, timeout=300)
        out = proc.stdout + proc.stderr
        check("--trees starts the real tidy scenario's live job and reports it running",
              proc.returncode == 1 and "tidy_midway: tree ok" in proc.stdout
              and "live live_ts: running" in proc.stdout, out[-2000:])
        check("--trees reports a live job that does not read as running as a failure",
              "live_finished: FAILED" in proc.stdout
              and "live job finished_job" in proc.stdout
              and "not running" in proc.stdout, out[-2000:])
        check("--trees stops every stand-in it started",
              not pids_naming(str(scratch)), pids_naming(str(scratch)))

        status_file = root / "status.json"
        run_env = {**env, "FAKE_CLAUDE_MODE": "show", "FAKE_CLAUDE_STATUS": str(status_file)}
        proc = _sub.run([sys.executable, str(runner), "--driver", "claude", "--runs", "1",
                         "--timeout", "60", str(evals / "tidy_midway.json")],
                        capture_output=True, text=True, env=run_env, timeout=300)
        out = proc.stdout + proc.stderr
        try:
            shown = _json.loads(status_file.read_text())
        except (OSError, ValueError):
            shown = {}
        check("a run leaves the live job running while the agent works",
              shown.get("job", {}).get("status") == "running", f"{shown} {out[-1500:]}")
        check("a run stops every stand-in it started",
              not pids_naming(str(scratch)), pids_naming(str(scratch)))

        timeout_status = root / "timeout_status.json"
        sleep_env = {**env, "FAKE_CLAUDE_MODE": "sleep",
                     "FAKE_CLAUDE_STATUS": str(timeout_status)}
        proc = _sub.run([sys.executable, str(runner), "--driver", "claude", "--runs", "1",
                         "--timeout", "2", str(evals / "tidy_midway.json")],
                        capture_output=True, text=True, env=sleep_env, timeout=120)
        out = proc.stdout + proc.stderr
        try:
            shown = _json.loads(timeout_status.read_text())
        except (OSError, ValueError):
            shown = {}
        check("a timed-out run leaves the live job running until it stops it",
              "turn timed out after 2s" in out
              and shown.get("job", {}).get("status") == "running"
              and not pids_naming(str(scratch)),
              f"{shown} {pids_naming(str(scratch))} {out[-1500:]}")

        # SIGTERM goes to the runner's own group, the way a terminal stops it;
        # only the runner can stop the stand-in, which has a session of its own.
        proc = _sub.Popen([sys.executable, str(runner), "--driver", "claude", "--runs", "1",
                           "--timeout", "120", str(evals / "tidy_midway.json")],
                          stdout=_sub.PIPE, stderr=_sub.STDOUT, text=True, env=sleep_env,
                          start_new_session=True)
        started = wait_for(str(scratch))
        if started:
            os.killpg(proc.pid, _signal.SIGTERM)
        try:
            out, _ = proc.communicate(timeout=30)
        except _sub.TimeoutExpired:
            os.killpg(proc.pid, _signal.SIGKILL)
            out = proc.communicate()[0]
        check("a run stopped with SIGTERM stops every stand-in it started",
              started and proc.returncode == 128 + _signal.SIGTERM
              and not pids_naming(str(scratch)),
              f"started={started} code={proc.returncode} "
              f"pids={pids_naming(str(scratch))} {(out or '')[-1500:]}")


TESTS = [
    "test_the_core_needs_only_the_standard_library",
    "test_the_jobs_list_modules_stay_terminal_free",
    "test_the_edit_session_stays_terminal_free",
    "test_a_job_argument_names_one_job",
    "test_a_numerical_hessian_job_reports_progress",
    "test_only_orca_inputs_are_jobs",
    "test_ls_lists_every_job_boundedly",
    "test_ls_filters_and_groups_by_method",
    "test_ls_prints_labels_an_agent_can_pass_back",
    "test_ls_says_where_an_irc_is",
    "test_show_and_ls_agree",
    "test_geom_never_substitutes_a_geometry",
    "test_a_docker_job_shows_the_docked_complex",
    "test_a_docker_job_is_a_path_of_poses",
    "test_a_multilayer_job_uses_the_whole_system",
    "test_the_pane_draws_a_multilayer_job_whole",
    "test_the_pane_animates_a_multilayer_mode_whole",
    "test_the_pane_resolves_a_mode_once_per_geometry",
    "test_snapshot_writes_a_png",
    "test_a_path_is_listed_and_drawn",
    "test_an_neb_is_listed_and_drawn",
    "test_any_mode_is_drawn_and_described",
    "test_a_multilayer_mode_is_resolved_whole_by_every_command",
    "test_an_addressed_cycle_is_never_replaced_by_the_input_geometry",
    "test_displace_names_a_missing_mode_before_a_missing_geometry",
    "test_displace_writes_a_displaced_geometry",
    "test_displace_writes_the_file_with_o",
    "test_displace_drafts_a_checked_job",
    "test_displace_seeds_a_draft_from_another_job",
    "test_measure_names_the_geometry_it_measured",
    "test_compare_reports_the_rmsd_and_movers",
    "test_geom_atoms_prints_a_subset",
    "test_the_bond_cache_holds_the_geometry_it_answers_for",
    "test_wait_returns_when_the_job_is_done",
    "test_wait_says_what_moved",
    "test_wait_takes_crest_conditions",
    "test_wait_reports_without_blocking",
    "test_show_and_wait_report_the_phase",
    "test_the_other_commands_answer_boundedly",
    "test_files_summarises_a_job_directory",
    "test_tail_grep_searches_the_whole_log",
    "test_input_reports_the_setup",
    "test_input_names_one_frozen_atom",
    "test_notes_prints_the_leading_comments",
    "test_a_cached_state_equals_a_fresh_parse",
    "test_the_cli_uses_the_cache_and_can_refuse_it",
    "test_the_tui_saves_its_cache_early",
    "test_events_announce_changes_not_the_first_scan",
    "test_notifications_reach_the_terminal_through_tmux",
    "test_the_geometry_pane_degrades_to_text",
    "test_a_text_click_picks_from_the_dot_owner_map",
    "test_a_text_click_falls_back_when_the_map_cannot_decide",
    "test_the_text_click_path_never_imports_numpy",
    "test_v_cycles_the_same_representations_in_both_panes",
    "test_both_panes_open_with_every_hydrogen_shown",
    "test_the_cell_size_comes_from_the_winsize",
    "test_the_images_extra_needs_no_matplotlib",
    "test_text_fog_mixes_only_the_far_third",
    "test_text_fog_holds_still_under_rotation",
    "test_the_tui_runs_headless",
    "test_the_tui_scrubs_a_path",
    "test_the_chart_arrows_follow_the_plotted_x",
    "test_the_border_carries_the_drawn_scans_geometry_energy",
    "test_the_border_quotes_a_borrowed_cycles_geometry_energy",
    "test_a_full_history_names_its_oldest_geometry_kept",
    "test_the_border_leaves_the_energy_out_until_it_is_printed",
    "test_the_border_carries_a_single_points_geometry_energy",
    "test_the_border_keeps_the_base_geometrys_energy_under_a_draft",
    "test_the_pane_carries_a_multilayer_cycles_energy",
    "test_the_border_carries_an_irc_points_geometry_energy",
    "test_the_border_carries_a_path_points_geometry_energy",
    "test_the_view_document_publishes_the_geometry_energy",
    "test_the_view_document_publishes_null_for_an_unknown_energy",
    "test_view_text_ignores_the_geometry_energy_keys",
    "test_the_tui_cycles_real_modes",
    "test_the_tui_selects_atoms_by_number",
    "test_the_job_tree_folds",
    "test_the_tui_searches_the_job_list",
    "test_the_tui_sorts_the_job_list",
    "test_the_sort_keys_cycle_the_job_list",
    "test_the_tui_sort_starts_at_the_top",
    "test_the_job_list_is_name_and_status",
    "test_the_job_list_names_files",
    "test_the_geometry_gets_the_screen",
    "test_the_side_column_resizes",
    "test_the_jobs_panel_scrollbars",
    "test_the_job_table_fits_its_pane",
    "test_the_header_names_orcamon_and_the_root",
    "test_the_header_bar_is_gone",
    "test_the_geometry_pane_names_its_job",
    "test_the_pane_draws_an_input_qm_region",
    "test_summary_rows_wrap_under_their_value",
    "test_the_geometry_title_names_the_view_only",
    "test_each_job_opens_in_its_defaults",
    "test_the_chart_marks_the_point_it_selected",
    "test_question_mark_lists_every_key",
    "test_the_key_panel_is_compact_and_complete",
    "test_the_keys_fit_a_narrow_pane",
    "test_the_keys_need_no_ctrl_or_alt",
    "test_the_theme_picker_previews_and_remembers",
    "test_statuses_take_the_theme_colours",
    "test_every_theme_is_readable",
    "test_the_command_palette_is_off",
    "test_the_tui_survives_a_missing_geometry_pane",
    "test_a_fold_keeps_the_last_job_selected",
    "test_deleting_a_job_removes_its_row_live",
    "test_the_tui_deletes_a_file_row",
    "test_the_tui_deletes_a_folder_row",
    "test_the_tui_refuses_to_delete_a_running_job",
    "test_the_tui_refuses_to_delete_a_gone_row",
    "test_the_tui_refuses_to_delete_on_a_remote_root",
    "test_the_tui_deletes_through_a_link_only_the_link",
    "test_the_tui_reports_a_partial_delete_failure",
    "test_the_tui_previews_an_edit",
    "test_the_tui_holds_several_edits",
    "test_the_tui_counts_the_composites_new_bonds_in_the_title",
    "test_the_tui_writes_several_edits_as_one_draft",
    "test_the_tui_refuses_i_and_I_while_edits_are_pending",
    "test_the_tui_warns_about_a_new_bond",
    "test_a_typed_value_lands_on_the_geometry_shown",
    "test_a_step_computes_the_bonds_once",
    "test_the_tui_writes_a_draft_job",
    "test_the_tui_drops_a_scans_block",
    "test_w_asks_for_the_keywords",
    "test_the_tui_tells_the_agent_what_it_shows",
    "test_the_tui_publishes_its_scan_cost",
    "test_view_names_the_geometry_its_numbers_belong_to",
    "test_view_hands_over_an_edit",
    "test_view_prints_an_older_documents_draft_as_before",
    "test_view_shows_a_pending_qm_change",
    "test_the_tui_publishes_the_numbering_it_shows",
    "test_the_tui_publishes_an_edit_command",
    "test_focus_waits_for_the_tui_to_take_it",
    "test_the_tui_takes_the_agents_focus",
    "test_b_does_not_leave_the_agents_mode_running",
    "test_the_tui_picks_atoms_by_click",
    "test_the_group_keys_reach_the_session",
    "test_the_tui_shares_its_group_with_an_agent",
    "test_the_tui_previews_a_group_move",
    "test_g_moves_atoms_between_the_layers",
    "test_a_pop_up_is_never_under_the_picture",
    "test_every_popup_shares_one_frame",
    "test_escape_backs_out_one_step",
    "test_escape_removes_one_edit_and_says_what_remains",
    "test_the_tui_lists_the_pending_edits",
    "test_the_view_document_lists_every_pending_edit",
    "test_escape_stops_an_animation",
    "test_an_animation_sends_interim_frames_and_settles",
    "test_the_pixel_pane_draws_at_the_panes_pixel_extent",
    "test_a_pixel_pane_picks_the_front_atom",
    "test_clicks_land_whatever_the_terminal_reports",
    "test_edit_writes_a_checked_geometry",
    "test_edit_sets_an_angle",
    "test_edit_moves_a_group",
    "test_edit_drafts_a_job",
    "test_derive_writes_a_child_job",
    "test_a_draft_carries_its_provenance_not_its_sources_note",
    "test_draft_writers_take_a_note",
    "test_note_refusals",
    "test_derive_replaces_the_seed_in_place",
    "test_derive_reads_a_hessian_from_another_job",
    "test_derive_writes_an_irc_job",
    "test_derive_irc_refuses_without_irc_keywords_or_hessian",
    "test_derive_writes_an_neb_ts_job",
    "test_derive_neb_ts_refusals",
    "test_derive_neb_ts_warns_about_an_unconverged_end",
    "test_check_reads_the_neb_end_file",
    "test_derive_writes_a_single_point",
    "test_derive_writes_a_scan",
    "test_a_draft_scans_only_when_asked",
    "test_single_point_leaves_no_dangling_block",
    "test_irc_leaves_no_empty_geom",
    "test_check_reports_an_unbalanced_block",
    "test_derive_takes_a_crest_source",
    "test_derive_rewrites_qm_atoms",
    "test_derive_takes_the_input_of_a_like_job",
    "test_edit_replaces_the_seed_in_place",
    "test_the_rerun_hint_names_the_job",
    "test_check_finds_what_would_fail",
    "test_check_names_a_missing_hessian_and_the_freq_cost",
    "test_check_counts_the_seed_hessian_of_an_optimization",
    "test_check_reads_the_qm_boundary",
    "test_boundary_hydrogens_are_one_warning",
    "test_barrier_reports_the_electronic_barrier",
    "test_barrier_reports_the_free_energy_barrier",
    "test_barrier_chooses_or_refuses_the_temperature",
    "test_barrier_reports_the_wigner_coefficient_and_rates",
    "test_barrier_refuses_a_ts_without_one_imaginary_frequency",
    "test_barrier_refuses_a_freq_job_without_thermochemistry",
    "test_barrier_refuses_a_job_that_did_not_finish",
    "test_connectivity_names_bonds_made_and_broken",
    "test_select_builds_a_group_step_by_step",
    "test_bond_orders_reach_connectivity_and_select",
    "test_select_saves_and_lists_named_groups",
    "test_focus_and_view_carry_a_group",
    "test_the_runner_finds_orca_and_stops_what_it_started",
    "test_run_starts_orca_only_when_it_should",
    "test_run_reads_a_per_root_environment",
    "test_the_env_file_also_resolves_the_binary",
    "test_check_and_show_report_the_external_xtb",
    "test_show_says_whether_the_run_had_xtbexe",
    "test_run_with_an_env_file_is_reported_by_show",
    "test_a_launched_job_with_a_dead_pid_is_stopped",
    "test_stop_ends_the_whole_run",
    "test_clean_removes_only_scratch",
    "test_clean_leaves_a_sibling_jobs_files",
    "test_slurm_names_what_the_login_node_cannot_see",
    "test_squeue_lines_parse",
    "test_liveness_names_the_job_not_only_the_directory",
    "test_the_remote_helper_answers_in_its_protocol",
    "test_a_remote_root_is_mirrored",
    "test_a_remote_root_knows_what_runs_there",
    "test_commands_answer_on_a_remote_root",
    "test_derive_clean_and_files_refuse_a_remote_root",
    "test_the_tui_watches_a_remote_root",
    "test_the_skill_names_every_command",
    "test_the_skill_examples_run",
    "test_the_skill_describes_like_and_levels",
    "test_the_skill_reference_matches_the_parser",
    "test_every_command_module_is_registered",
    "test_skill_install_and_check",
    "test_the_skill_is_general",
    "test_the_scenario_runner_scores_a_recorded_stream",
    "test_the_scenario_runner_judges_before_and_after",
    "test_the_scenario_runner_sends_every_scripted_message",
    "test_the_scenario_runner_scores_a_complete_turn_whatever_the_exit_code",
    "test_the_scenario_trees_build",
    "test_the_scenario_runner_keeps_a_live_job_running",
    "test_the_skill_follows_the_authoring_guide",
    "test_adr_citations_and_numbers_are_sound",
    "test_a_job_knows_its_program_and_log",
    "test_a_directory_names_its_runs",
    "test_xtb_and_crest_runs_are_jobs",
    "test_a_run_says_how_it_stands",
    "test_xtb_and_crest_processes_are_seen",
    "test_a_crest_ensemble_is_a_path",
    "test_the_cli_refuses_a_running_crest_ensemble",
    "test_the_tui_shows_a_running_crest_search_provisional",
    "test_the_tui_follows_a_running_crest_searchs_conformers",
    "test_the_tui_scrubs_an_ensemble",
    "test_the_tui_scrubs_docker_poses",
    "test_ordinary_commands_answer_for_every_program",
    "test_conv_and_files_speak_for_crest_and_xtb",
    "test_the_docs_name_xtb_and_crest",
    "test_the_readme_states_both_schemas",
    "test_the_readme_help_matches_the_parser",
    "test_the_docs_name_group_selection",
    "test_the_docs_name_group_moves",
    "test_the_docs_name_the_job_workflow",
    "test_the_docs_name_the_polish",
    "test_the_docs_name_g",
    "test_the_build_extra_is_its_own_package",
    "test_new_makes_a_job_from_a_structure_file",
    "test_build_replaces_the_picked_atoms",
    "test_build_writes_a_checked_draft",
    "test_view_hands_over_a_build",
    "test_an_xtb_optimisation_has_geometries",
    "test_connectivity_names_a_ring_that_left_its_chair",
    "test_the_docs_describe_the_barrier",
    "test_the_docs_describe_building",
    "test_the_docs_name_displace",
    "test_an_xtb_optimisation_keeps_its_frames_as_it_grows",
    "test_build_replaces_only_across_a_single_bond",
    "test_new_and_build_refuse_a_remote_root",
    "test_a_job_file_is_a_job",
    "test_check_reads_an_xtb_or_crest_job",
    "test_check_reads_a_crest_toml",
    "test_check_warns_about_crest_run_state",
    "test_derive_writes_a_crest_job",
    "test_input_describes_a_crest_toml",
    "test_input_reads_the_log_and_every_line",
    "test_the_runner_starts_and_stops_xtb_and_crest",
    "test_run_and_stop_an_xtb_or_crest_job",
    "test_run_reports_a_quick_finish",
    "test_a_crest_toml_job_is_found",
    "test_a_newer_job_file_has_not_run",
    "test_a_finished_screen_reads_as_one",
    "test_the_docs_describe_running_xtb_and_crest",
]


if __name__ == "__main__":
    from test_monitor import run_tests

    raise SystemExit(run_tests(TESTS, sys.argv[1:], globals(), FAILURES))
