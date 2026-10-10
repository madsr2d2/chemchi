"""`orcamon` -- the command line. Standard library only.

    orcamon [ROOT]                 the TUI (needs the `tui` extra)
    orcamon tui [ROOT]             the same
    orcamon HOST:PATH              the TUI on a directory of another machine,
                                   mirrored over ssh (--root takes it too)
    orcamon <command> [args]       one bounded answer about a job, for agents,
                                   scripts and people in a shell

Every command takes `--json` and prints one JSON document; without it, plain
text of at most `--max-lines` lines. Exit status: 0 success, 1 the job (or,
for `ls`, any listed job) is failed or stopped, or (check) the input has an
error, or (run) ORCA exited at once, 2 usage error, no such job or no running
TUI, 4 `wait` timed out or `focus` not taken, 130 interrupted.
"""
from __future__ import annotations

import argparse
import os
import sys

from ..core import cresttoml, liveness
from ..core.geometry import REPRESENTATIONS
from ..core.status import QUIET_AFTER_S
from . import commands, skill

TUI_MISSING = "the TUI needs the tui extra: uv tool install 'orcamon[tui]'"

EXIT_OK, EXIT_JOB_BAD, EXIT_USAGE, EXIT_TIMEOUT, EXIT_INTERRUPTED = 0, 1, 2, 4, 130
EXIT_CODES = (
    (EXIT_OK, "success; for show and wait, the job is not failed or stopped"),
    (EXIT_JOB_BAD, "the command worked and the job (for ls: any listed job) is failed or stopped, "
                   "or (check) the input has an error, or (run) ORCA exited at once"),
    (EXIT_USAGE, "usage error, a job not found or ambiguous, or (view, focus) no TUI running"),
    (EXIT_TIMEOUT, "wait timed out, or focus was not taken by the TUI in time"),
    (EXIT_INTERRUPTED, "interrupted (Ctrl-C)"),
)

DEFAULT_MAX_LINES = 60

# The `--point` help every command that names a path point shares: an IRC or
# NEB path point, a position in a finished CREST ensemble, or an ORCA-DOCKER
# pose (D10).
POINT_HELP = ("a point on an IRC or NEB path, a CREST ensemble or an ORCA-DOCKER pose set: "
              "the signed IRC point (0 is the TS, negative is backward), the NEB image, the "
              "conformer (1 is the lowest), or the DOCKER structure number")


_Formatter = argparse.RawDescriptionHelpFormatter

# Options (on the main parser and every subcommand) that take a value, so
# that value is not mistaken for the first positional word.
_VALUED_OPTIONS = {"--root", "--liveness", "--quiet-after"}


class _Step(argparse.Action):
    """One selection step: record `(dest, value)` in the order the command
    line gives it, so `select` can apply its steps in that order (D10)."""

    def __call__(self, parser, namespace, values, option_string=None):
        steps = list(getattr(namespace, "steps", None) or [])
        steps.append((self.dest, values))
        setattr(namespace, "steps", steps)


def _common(parser: argparse.ArgumentParser, suppress: bool) -> None:
    """Options every command accepts, before or after its name. The copy on
    each subcommand defaults to SUPPRESS, so an option given before the
    command is not overwritten by the subcommand's default."""
    d = (lambda v: argparse.SUPPRESS) if suppress else (lambda v: v)
    parser.add_argument("--root", default=d(os.environ.get("ORCAMON_ROOT", ".")), metavar="DIR",
                        help="where jobs are looked for (default: $ORCAMON_ROOT or .)")
    parser.add_argument("--liveness", choices=("auto", *liveness.PROBES), default=d("auto"),
                        help="how a job is known to be running (default: auto)")
    parser.add_argument("--quiet-after", type=float, default=d(QUIET_AFTER_S), metavar="S",
                        help=f"seconds without output before a job of unknown liveness "
                             f"is called quiet (default: {QUIET_AFTER_S:g})")
    parser.add_argument("--no-cache", action="store_true", default=d(False),
                        help="parse every output from scratch; neither read nor write the state cache")


def _output(parser: argparse.ArgumentParser, lines: bool = True) -> None:
    parser.add_argument("--json", action="store_true", help="print one JSON document instead of text")
    if lines:
        parser.add_argument("--max-lines", type=int, default=DEFAULT_MAX_LINES, metavar="N",
                            help="cap on text output lines (default: %(default)s)")


def _job(parser: argparse.ArgumentParser, many: bool = False) -> None:
    parser.add_argument("job", nargs="+" if many else None, metavar="JOB",
                        help="a job directory, a .inp/.out file, or (part of) a job's label")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="orcamon", description=__doc__, formatter_class=_Formatter,
    )
    parser.add_argument("--version", action="version", version=f"orcamon {commands.__version__}")
    _common(parser, suppress=False)
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    def add(name, help_, example, func):
        p = sub.add_parser(name, help=help_, description=f"{help_}\n\nexample: {example}",
                           formatter_class=_Formatter)
        _common(p, suppress=True)
        p.set_defaults(func=func, example=example)
        return p

    p = add("tui", "the terminal UI: every job under ROOT, live", "orcamon tui runs/", commands.cmd_tui)
    p.add_argument("tui_root", nargs="?", metavar="ROOT",
                   help="directory to watch, or HOST:PATH on another machine (default: --root)")
    p.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                   help="skip jobs and directories matching GLOB (repeatable)")
    commands.add_tui_options(p)

    p = add("ls", "list every job under the root with its status and flags", "orcamon ls --attention", commands.cmd_ls)
    p.add_argument("--status", metavar="S[,S]", help="only jobs with these statuses")
    p.add_argument("--attention", action="store_true", help="only jobs with attention flags")
    p.add_argument("--since", metavar="DUR", help="only jobs whose output changed within DUR (30m, 2h, 1d)")
    p.add_argument("--sort", choices=("path", "age", "status"), default="path", help="row order (default: path)")
    p.add_argument("--method", metavar="TEXT", help="only jobs whose method contains TEXT, case ignored (e.g. QM/XTB)")
    p.add_argument("--levels", action="store_true", help="one line per method instead of per job, newest first: its job count and newest job (--sort does not apply)")
    p.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                   help="skip jobs and directories matching GLOB (repeatable)")
    _output(p)

    p = add("show", "one job's summary: identity, status, criteria, energy, flags", "orcamon show opt/ts", commands.cmd_show)
    _job(p)
    _output(p)

    p = add("files", "a job directory's files grouped by kind: counts and bytes",
            "orcamon files opt/ts", commands.cmd_files)
    _job(p)
    _output(p)

    p = add("conv", "the geometry convergence table, one row per cycle", "orcamon conv opt/ts --last 20", commands.cmd_conv)
    _job(p)
    p.add_argument("--last", type=int, default=10, metavar="N", help="cycles to show (default: %(default)s)")
    _output(p)

    p = add("energies", "the energy of every geometry, or of every scan step", "orcamon energies scan", commands.cmd_energies)
    _job(p)
    p.add_argument("--last", type=int, metavar="N",
                   help="rows to show (default: 50 for an optimization, every step for a scan)")
    _output(p)

    p = add("barrier", "the reaction's barrier between two endpoints and their transition state",
            "orcamon barrier ts rc pc", commands.cmd_barrier)
    p.add_argument("ts", metavar="TS", help="the transition-state job (a finished single point)")
    p.add_argument("rc", metavar="RC", help="the reactant-complex job (a finished single point)")
    p.add_argument("pc", metavar="PC", help="the product-complex job (a finished single point)")
    p.add_argument("--ts-freq", metavar="JOB",
                   help="the transition state's geometry-tier Freq job; give all three "
                        "--*-freq for the free-energy barrier")
    p.add_argument("--rc-freq", metavar="JOB", help="the reactant complex's geometry-tier Freq job")
    p.add_argument("--pc-freq", metavar="JOB", help="the product complex's geometry-tier Freq job")
    p.add_argument("--temperature", type=float, metavar="K",
                   help="the temperature for the free-energy barrier when a frequency job "
                        "computed several (default: their one common temperature)")
    _output(p)

    p = add("geom", "a geometry as XYZ: the latest, or a given cycle or scan step", "orcamon geom opt/ts --cycle 12 > ts12.xyz", commands.cmd_geom)
    _job(p)
    p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
    p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    p.add_argument("--region", choices=("all", "qm"), default="all",
                   help="qm: only a multilayer job's high-level (QM1) atoms (default: all)")
    p.add_argument("--atoms", metavar="SPEC",
                   help="only these atoms, by ORCA's 0-based numbers and inclusive ranges "
                        "(e.g. 0:12,15); with --region qm, those of them in the QM region")
    _output(p, lines=False)

    p = add("measure", "the distance, angle or dihedral between 2 to 4 atoms of a geometry",
            "orcamon measure opt/ts 12 15", commands.cmd_measure)
    _job(p)
    p.add_argument("atoms", nargs="*", type=int, metavar="ATOM",
                   help="ORCA's atom numbers, 0-based as the TUI labels them: 2 give a distance, "
                        "3 an angle, 4 a dihedral")
    p.add_argument("--group", action="append", default=[], metavar="SPEC",
                   help="one measurement of 2 to 4 comma-separated atoms instead of ATOM; "
                        "repeat it to measure several at once")
    p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
    p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    _output(p, lines=False)

    p = add("compare", "compare two geometries: the RMSD and the atoms that moved most",
            "orcamon compare opt/ts opt/product", commands.cmd_compare)
    p.add_argument("a", metavar="A", help="the first job")
    p.add_argument("b", metavar="B", help="the second job")
    p.add_argument("--a-cycle", type=int, metavar="C", help="optimization cycle of A")
    p.add_argument("--a-step", type=int, metavar="S", help="scan step of A (its last cycle unless --a-cycle)")
    p.add_argument("--a-point", type=int, metavar="N", help=f"a path point of A: {POINT_HELP}")
    p.add_argument("--b-cycle", type=int, metavar="C", help="optimization cycle of B")
    p.add_argument("--b-step", type=int, metavar="S", help="scan step of B (its last cycle unless --b-cycle)")
    p.add_argument("--b-point", type=int, metavar="N", help=f"a path point of B: {POINT_HELP}")
    p.add_argument("--top", type=int, default=8, metavar="K",
                   help="show at most K moved atoms (default: %(default)s)")
    _output(p)

    p = add("select", "a group of atoms found by walking the bonds: a molecule, one side of a bond, a ring, or everything near",
            "orcamon select opt/ts --atoms 42 --molecule", commands.cmd_select)
    _job(p)
    p.set_defaults(steps=[])
    p.add_argument("--atoms", action=_Step, metavar="SPEC",
                   help="add these atoms: ORCA's 0-based numbers and inclusive ranges, e.g. 0:12,15")
    p.add_argument("--name", action=_Step, metavar="NAME", help="add a saved selection")
    p.add_argument("--input", action=_Step, nargs=0, help="add the input's QMAtoms")
    p.add_argument("--subtract", action=_Step, metavar="SPEC", help="remove these atoms")
    p.add_argument("--molecule", action=_Step, nargs=0,
                   help="add every atom bonded to a selected one, through any path")
    p.add_argument("--grow", action=_Step, type=int, metavar="N", help="add the atoms within N bonds")
    p.add_argument("--shrink", action=_Step, type=int, metavar="N",
                   help="remove the outer layer N times")
    p.add_argument("--side", action=_Step, nargs=2, type=int, metavar=("I", "J"),
                   help="add J's side of the bond I-J")
    p.add_argument("--ring", action=_Step, type=int, metavar="ATOM",
                   help="add the smallest ring through ATOM")
    p.add_argument("--ring-system", action=_Step, type=int, metavar="ATOM",
                   help="add ATOM's fused ring system")
    p.add_argument("--within", action=_Step, type=float, metavar="R",
                   help="add every atom within R Å of a selected one")
    p.add_argument("--within-molecules", action=_Step, type=float, metavar="R",
                   help="add every molecule with an atom within R Å of a selected one")
    p.add_argument("--hydrogens", action=_Step, nargs=0,
                   help="add the hydrogens bonded to selected atoms")
    p.add_argument("--clean-cuts", action=_Step, nargs=0,
                   help="grow until every cut bond is a single C-C bond outside a ring of up "
                        "to 8 atoms")
    p.add_argument("--invert", action=_Step, nargs=0, help="select every other atom")
    p.add_argument("--cut", action="append", nargs=2, type=int, dest="cuts", default=[],
                   metavar=("I", "J"), help="never cross the bond I-J (repeatable)")
    p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
    p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    p.add_argument("--save", metavar="NAME", help="save the result under NAME for this job")
    p.add_argument("--list", action="store_true", help="list this job's saved selections")
    p.add_argument("--delete", metavar="NAME", help="delete the saved selection NAME")
    _output(p)

    p = add("edit", "write a changed copy of a geometry: rotate a bond, set a distance, an angle "
                    "or a dihedral, or move a group",
            "orcamon edit opt/ts --rotate-bond 12 15 60 -o rotated.xyz", commands.cmd_edit)
    _job(p)
    what = p.add_mutually_exclusive_group(required=True)
    what.add_argument("--rotate-bond", nargs=3, metavar=("I", "J", "DEG"),
                      help="turn the bond I-J: every dihedral across it grows by DEG degrees")
    what.add_argument("--set-dihedral", nargs=5, metavar=("A", "B", "C", "D", "DEG"),
                      help="turn the bond B-C until the dihedral A-B-C-D is DEG degrees")
    what.add_argument("--set-angle", nargs=4, metavar=("A", "B", "C", "DEG"),
                      help="turn one arm of the angle A-B-C about the vertex B until the angle is DEG degrees")
    what.add_argument("--set-distance", nargs=3, metavar=("I", "J", "ANGSTROM"),
                      help="move one side along I-J until they are ANGSTROM apart")
    what.add_argument("--move-group", metavar="SPEC",
                      help="move these atoms as one rigid body: ORCA's 0-based numbers and "
                           "inclusive ranges, e.g. 12:30")
    p.add_argument("--away-from", metavar="SPEC",
                   help="with --move-group: the atoms whose centre the group moves away from "
                        "(a group, or one atom)")
    p.add_argument("--by", type=float, metavar="ANGSTROM",
                   help="with --move-group: how far to move; negative moves toward")
    p.add_argument("--until-clear", type=float, metavar="ANGSTROM",
                   help="with --move-group: move until no atom of the group is closer than "
                        "this to the rest")
    out = p.add_mutually_exclusive_group(required=True)
    out.add_argument("-o", "--output", metavar="FILE",
                     help="the XYZ file to write; an existing file is refused")
    out.add_argument("--draft", metavar="DIR",
                     help="write a new job instead: DIR/<stem>.inp (the job's input, its geometry "
                          "line pointing at the new XYZ) and DIR/<stem>.xyz; check it and show it "
                          "in the TUI")
    out.add_argument("--replace", action="store_true",
                     help="replace the source job's geometry in place (needs --yes)")
    p.add_argument("--no-focus", action="store_true",
                   help="with --draft: do not show the draft in the person's TUI")
    p.add_argument("--yes", action="store_true",
                   help="with --replace: confirm the overwrite")
    p.add_argument("--move", type=int, metavar="ATOM",
                   help="move the side of this atom: one of the edited bond's, "
                        "or an angle's outer atom (default: the smaller side)")
    p.add_argument("--allow-new-bonds", action="store_true",
                   help="write the file even when the edit makes a new bond")
    p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
    p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    _output(p, lines=False)

    p = add("derive", "write a new job from one of a job's geometries, optionally with new keywords",
            "orcamon derive opt/ts --keywords '! B97-3c Opt' --draft opt/ts_step2", commands.cmd_derive)
    _job(p)
    out = p.add_mutually_exclusive_group(required=True)
    out.add_argument("--draft", metavar="DIR",
                     help="the new job directory; it must not exist")
    out.add_argument("--replace", action="store_true",
                     help="overwrite the source job's seed in place instead of making a "
                          "new directory; needs --yes")
    p.add_argument("--yes", action="store_true",
                   help="with --replace: confirm the overwrite")
    p.add_argument("--crest", choices=cresttoml.RUNTYPES_WRITTEN,
                   help="write a CREST input file (job.toml) instead of an ORCA job: "
                        "the CREST runtype")
    p.add_argument("--hold", metavar="SPEC",
                   help="with --crest: hold these atoms' shape with a $constrain block "
                        "(ORCA 0-based ranges)")
    p.add_argument("--hold-force", type=float, metavar="K",
                   help="the $constrain force constant, Eh/bohr² (default: 0.5)")
    p.add_argument("--method", choices=("gfn2", "gfn1", "gfn0", "gfnff", "orca"),
                   help="with --crest: the GFN method, or orca for a level that calls ORCA, "
                        "as the person chooses (required)")
    p.add_argument("--solvent", metavar="NAME",
                   help="with --crest: ALPB implicit solvent, e.g. water; omit for none")
    p.add_argument("--threads", type=int, metavar="N",
                   help="with --crest: CREST's threads (default: this machine's CPUs)")
    p.add_argument("--charge", type=int, metavar="C",
                   help="with --crest: override the source's charge")
    p.add_argument("--mult", type=int, metavar="M",
                   help="with --crest: override the source's multiplicity")
    p.add_argument("--md-length", type=float, metavar="PS",
                   help="with --crest dynamics: the simulation length in ps (required)")
    p.add_argument("--md-temp", type=float, metavar="K",
                   help="with --crest dynamics: the temperature in K (default: 298.15)")
    p.add_argument("--orca-cmd", metavar="PATH",
                   help="with --method orca: the ORCA binary "
                        "(default: $ORCAMON_ORCA, else orca on PATH)")
    p.add_argument("--orca-input", metavar="LINE",
                   help="with --method orca: the ORCA ! line, written to "
                        "job.orcatemplate; put PALn and CPCM(...) on it")
    p.add_argument("--keywords", metavar="LINE",
                   help="replace the source's ! lines with this one (e.g. \"! B97-3c Freq\"); "
                        "omit to keep the source's")
    p.add_argument("--like", metavar="JOB",
                   help="take the new job's input from JOB, a job of the same system "
                        "(e.g. a multilayer one), and its geometry from the source")
    p.add_argument("--inhess", metavar="JOB",
                   help="read JOB's <stem>.hess as the initial Hessian (inhess Read); "
                        "replaces the input's Calc_Hess and inhess lines")
    scan = p.add_mutually_exclusive_group()
    scan.add_argument("--scan-distance", nargs=4, metavar=("I", "J", "END", "N"),
                      help="write a relaxed scan of the distance I-J from the geometry's value "
                           "(or --scan-from) to END angstrom, N points with both ends; removes "
                           "Calc_Hess and Recalc_Hess")
    scan.add_argument("--scan-angle", nargs=5, metavar=("A", "B", "C", "END", "N"),
                      help="the same for the angle A-B-C, END in degrees")
    scan.add_argument("--scan-dihedral", nargs=6, metavar=("A", "B", "C", "D", "END", "N"),
                      help="the same for the dihedral A-B-C-D, END in degrees")
    p.add_argument("--scan-from", type=float, metavar="VALUE",
                   help="with a --scan-*: the start value (default: the value in the chosen "
                        "geometry)")
    p.add_argument("--irc", action="store_true",
                   help="write an %%irc block: an IRC that runs --irc-steps steps each "
                        "direction from the source's Hessian")
    p.add_argument("--irc-steps", type=int, metavar="N",
                   help="with --irc: the steps each direction (default: 1)")
    p.add_argument("--irc-step-size", type=float, metavar="X",
                   help="with --irc: the initial displacement, ORCA's DE_Init_Displ "
                        "(default: 0.1)")
    p.add_argument("--single-point", action="store_true",
                   help="write a single point: drop the source's %%geom, %%irc and %%neb "
                        "blocks, keeping the multilayer layer and the charge/multiplicity")
    qm = p.add_mutually_exclusive_group()
    qm.add_argument("--qm-atoms", metavar="SPEC",
                    help="set the input's QMAtoms to these atoms")
    qm.add_argument("--add-qm", metavar="SPEC",
                    help="add these atoms to QMAtoms")
    qm.add_argument("--remove-qm", metavar="SPEC",
                    help="remove these atoms from QMAtoms (in QM/XTB: put them in the "
                         "xtb layer)")
    p.add_argument("--no-focus", action="store_true",
                   help="do not show the new job in the person's TUI")
    p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
    p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    _output(p, lines=False)

    p = add("new", "write a new job from a structure file (.xyz, .mol, .sdf), checked and not run",
            "orcamon new mol.xyz --charge 0 --mult 1 --draft mol", commands.cmd_new)
    p.add_argument("file", metavar="FILE",
                   help="a structure file: an .xyz, or a V2000 .mol/.sdf (its first record)")
    p.add_argument("--charge", type=int, required=True, metavar="C",
                   help="the system's total charge (required: orcamon does not guess it)")
    p.add_argument("--mult", type=int, required=True, metavar="M",
                   help="the multiplicity (required: orcamon does not guess it)")
    p.add_argument("--draft", metavar="DIR", required=True,
                   help="the new job directory; it must not exist")
    p.add_argument("--keywords", metavar="LINE", default="! XTB Opt",
                   help='the input\'s keywords line (default: "%(default)s")')
    p.add_argument("--stem", metavar="STEM", default="job",
                   help="the files' stem (default: %(default)s)")
    p.add_argument("--no-focus", action="store_true",
                   help="do not show the new job in the person's TUI")
    _output(p, lines=False)

    p = add("build", "replace picked atoms (and what lies beyond them) with a fragment: "
                     "a substituent or a bridge",
            "orcamon build opt/ts --at 12 30 --fragment '[*:1]CC[*:2]' --draft opt/ts_bridged",
            commands.cmd_build)
    _job(p)
    p.add_argument("--at", nargs="+", type=int, required=True, metavar="ATOM",
                   help="one or two atoms to replace, ORCA's 0-based numbers")
    p.add_argument("--fragment", required=True, metavar="SMILES",
                   help="the fragment, with [*:1] (and [*:2]) where it bonds")
    out = p.add_mutually_exclusive_group(required=True)
    out.add_argument("-o", "--output", metavar="FILE",
                     help="the XYZ file to write; an existing file is refused")
    out.add_argument("--draft", metavar="DIR",
                     help="write a new job instead: DIR/<stem>.inp (the job's input, its geometry "
                          "line pointing at the new XYZ) and DIR/<stem>.xyz; check it and show it "
                          "in the TUI")
    p.add_argument("--no-focus", action="store_true",
                   help="with --draft: do not show the draft in the person's TUI")
    p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
    p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    _output(p, lines=False)

    p = add("displace", "displace a geometry along one of a job's normal modes and write it as XYZ",
            "orcamon displace opt/ts --mode 6 --direction - --amplitude 0.5 > react.xyz",
            commands.cmd_displace)
    _job(p)
    p.add_argument("--mode", type=int, required=True, metavar="N",
                   help="the normal mode to displace along, imaginary or real: ORCA's mode "
                        "number (the one `orcamon freqs` prints)")
    p.add_argument("--direction", choices=("+", "-"), default="+",
                   help="which way along the mode to move (default: %(default)s)")
    p.add_argument("--amplitude", type=float, default=0.5, metavar="ANGSTROM",
                   help="how far the largest-moving atom travels (default: %(default)s)")
    p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
    p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    p.add_argument("--keywords", metavar="LINE",
                   help="replace the draft's ! lines with this one (e.g. \"! B97-3c Opt\"); "
                        "omit to keep the source's. The written line must run an optimizer")
    p.add_argument("--inhess", metavar="JOB",
                   help="with --draft: seed the draft's optimisation from JOB's <stem>.hess "
                        "(inhess Read); replaces the input's Calc_Hess and inhess lines")
    out = p.add_mutually_exclusive_group()
    out.add_argument("-o", "--output", metavar="FILE",
                     help="write the displaced XYZ to FILE instead of stdout; "
                          "an existing file is refused")
    out.add_argument("--draft", metavar="DIR",
                     help="write a new job instead: DIR/<stem>.inp and DIR/<stem>.xyz from "
                          "the displaced geometry; check it and show it in the TUI")
    p.add_argument("--no-focus", action="store_true",
                   help="with --draft: do not show the draft in the person's TUI")
    _output(p, lines=False)

    p = add("check", "what in a job's input would fail or mislead before it runs",
            "orcamon check opt/ts", commands.cmd_check)
    _job(p)
    _output(p)

    p = add("connectivity", "the bonds a run formed and broke",
            "orcamon connectivity opt/ts", commands.cmd_connectivity)
    _job(p)
    p.add_argument("--list", action="store_true",
                   help="also list every bond of the geometry compared, with its distance")
    p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
    p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    _output(p)

    p = add("run", "start ORCA on a job on this machine, after checking it",
            "orcamon run opt/ts", commands.cmd_run)
    _job(p)
    p.add_argument("--orca", metavar="PATH",
                   help="the ORCA binary (default: $ORCAMON_ORCA, else orca on PATH)")
    p.add_argument("--xtb", metavar="PATH",
                   help="the xtb binary (default: $ORCAMON_XTB, else xtb on PATH)")
    p.add_argument("--crest", metavar="PATH",
                   help="the CREST binary (default: $ORCAMON_CREST, else crest on PATH)")
    p.add_argument("--rerun", action="store_true",
                   help="run a job that has an output: the old one is kept as <stem>.out.N")
    p.add_argument("--local", action="store_true",
                   help="run here even where SLURM says this is not one of its nodes")
    p.add_argument("--dry-run", action="store_true",
                   help="check everything and say what would run; start nothing")
    p.add_argument("--settle", type=float, default=3.0, metavar="S",
                   help="seconds to watch for ORCA exiting at once (default: %(default)s)")
    p.add_argument("--env-file", metavar="FILE",
                   help="a KEY=VALUE environment file the job inherits (default: "
                        "<root>/.orcamon.env); the process environment wins on a clash")
    p.add_argument("--no-focus", action="store_true",
                   help="do not show the started job in the person's TUI")
    _output(p, lines=False)

    p = add("stop", "stop a job's ORCA run on this machine: its whole process tree",
            "orcamon stop opt/ts", commands.cmd_stop)
    _job(p)
    p.add_argument("--grace", type=float, default=10.0, metavar="S",
                   help="seconds between SIGTERM and SIGKILL (default: %(default)s)")
    _output(p, lines=False)

    p = add("clean", "delete a job's own scratch files (displaced-gradient, cosmo, gbw, tmp); "
                     "its input, output, Hessian, geometry and final .gbw stay",
            "orcamon clean opt/ts --scratch --dry-run", commands.cmd_clean)
    _job(p)
    p.add_argument("--scratch", action="store_true",
                   help="the job's scratch: <stem>_D*, <stem>*.cosmo, <stem>*.gbw* except <stem>.gbw, "
                        "<stem>*.tmp (required)")
    p.add_argument("--dry-run", action="store_true", help="say what would be removed; remove nothing")
    p.add_argument("--yes", action="store_true", help="confirm the deletion")
    _output(p, lines=False)

    p = add("connect", "open the ssh connection a remote root uses, typing a password or second factor if asked",
            "orcamon connect cluster", commands.cmd_connect)
    p.add_argument("host", metavar="HOST")
    p.add_argument("--check", action="store_true", help="only say whether the connection is open")

    p = add("view", "what the person's orcamon TUI shows: job, geometry, picked atoms",
            "orcamon view --json", commands.cmd_view)
    _output(p)

    p = add("focus", "show a job in the person's orcamon TUI: a geometry, picked atoms, a mode",
            "orcamon focus opt/ts --atoms 12,15", commands.cmd_focus)
    _job(p)
    p.add_argument("--atoms", metavar="I,J,…",
                   help="atoms to ring and measure: ORCA's 0-based numbers, comma-separated, up to 4")
    p.add_argument("--group", metavar="SPEC",
                   help="a group to highlight: ORCA's 0-based numbers and inclusive ranges, "
                        "e.g. 0:12,15")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
    p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
    p.add_argument("--mode", type=int, metavar="N", help="animate this normal mode (ORCA's mode number)")
    p.add_argument("--timeout", type=float, default=5.0, metavar="S",
                   help="seconds to wait for the TUI to take it; 0 queues it and returns "
                        "(default: %(default)s)")
    _output(p, lines=False)

    p = add("snapshot", "render a job's geometry to a PNG (needs the images extra)",
            "orcamon snapshot opt/ts -o ts.png", commands.cmd_snapshot)
    _job(p)
    p.add_argument("-o", "--output", required=True, metavar="FILE", help="where to write the PNG")
    p.add_argument("--representation", choices=REPRESENTATIONS, default="cpk",
                   help="how to draw the high-level region (default: %(default)s)")
    p.add_argument("--size", default="900x750", metavar="WxH",
                   help="image size in pixels (default: %(default)s)")
    p.add_argument("--elev", type=float, default=20, metavar="DEG",
                   help="elevation angle (default: %(default)s)")
    p.add_argument("--azim", type=float, default=-60, metavar="DEG",
                   help="azimuth angle (default: %(default)s)")
    p.add_argument("--no-labels", action="store_true", help="omit the atom index labels")
    p.add_argument("--no-fog", action="store_true", help="do not fade distant atoms")
    p.add_argument("--see-through", action="store_true",
                   help="show the QM region through the environment where the environment covers it")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    p.add_argument("--mode", type=int, metavar="N",
                   help="animate a normal mode, imaginary or real: ORCA's mode number "
                        "(the one `orcamon freqs` prints)")
    p.add_argument("--phase", type=float, default=90.0, metavar="DEG",
                   help="where in the oscillation to draw, 0-360 degrees (default: %(default)s)")
    p.add_argument("--distances", action="store_true", help="label the QM-QM bond distances")

    p = add("freqs", "imaginary and lowest real vibrational frequencies, or the atoms one mode moves",
            "orcamon freqs opt/ts", commands.cmd_freqs)
    _job(p)
    p.add_argument("--lowest", type=int, default=6, metavar="K", help="real modes to list (default: %(default)s)")
    p.add_argument("--mode", type=int, metavar="N",
                   help="describe one mode, imaginary or real: the atoms it moves most, "
                        "by ORCA's atom number")
    p.add_argument("--top", type=int, default=None, metavar="K",
                   help="atoms to list with --mode (default: 8)")
    _output(p)

    p = add("input", "what the input asks for: run types, method, charge and multiplicity", "orcamon input opt/ts", commands.cmd_input)
    _job(p)
    _output(p)

    p = add("notes", "the input's own leading comments: what its author wrote about the job",
            "orcamon notes opt/ts", commands.cmd_notes)
    _job(p)
    _output(p)

    p = add("errors", "ORCA error and QM2-error lines with context", "orcamon errors opt/ts --context 5", commands.cmd_errors)
    _job(p)
    p.add_argument("--context", type=int, default=3, metavar="N", help="lines around each match (default: %(default)s)")
    _output(p)

    p = add("tail", "the last lines of the output, optionally filtered", "orcamon tail opt/ts --grep 'FINAL SINGLE'", commands.cmd_tail)
    _job(p)
    p.add_argument("-n", type=int, default=40, metavar="N", dest="n",
                   help=f"lines (default: %(default)s, at most {commands.TAIL_CAP})")
    p.add_argument("--grep", metavar="REGEX",
                   help="only lines matching REGEX; the whole output is searched")
    _output(p, lines=False)

    p = add("wait", "block until a job meets a condition, then show it", "orcamon wait opt/ts --until done", commands.cmd_wait)
    _job(p, many=True)
    p.add_argument("--until", required=True, metavar="COND",
                   help="done | finished | change | attention | cycle>=N | step>=N")
    p.add_argument("--all", action="store_true", dest="all_jobs", help="wait for every JOB, not the first")
    p.add_argument("--interval", type=float, default=15.0, metavar="S", help="seconds between polls (default: %(default)s)")
    p.add_argument("--timeout", type=float, default=540.0, metavar="S",
                   help="give up after S seconds, exit 4 (default: %(default)s, under a 10-minute tool ceiling)")
    _output(p)

    skill.add_parser(add)
    return parser


def subcommands(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    """Subcommand name -> its parser, in registration order."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


def _first_positional(argv: list[str]) -> int | None:
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--":
            return i + 1 if i + 1 < len(argv) else None
        if a in _VALUED_OPTIONS:
            i += 2
            continue
        if not a.startswith("-"):
            return i
        i += 1
    return None


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    known = set(subcommands(parser))
    # `orcamon [ROOT]` is the TUI: a first positional word that is not a
    # command is a root.
    first = _first_positional(argv)
    if first is None and not any(a in ("-h", "--help", "--version") for a in argv):
        argv = [*argv, "tui"]
    elif first is not None and argv[first] not in known:
        argv = [*argv[:first], "tui", *argv[first:]]
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    try:
        code = commands.attach_remote(args)
        if code is not None:
            return code
        return args.func(args)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return EXIT_INTERRUPTED
    except BrokenPipeError:
        # `orcamon tail ... | head`: the reader left, which is not an error.
        try:
            sys.stdout = open(os.devnull, "w")
        except OSError:
            pass
        return EXIT_OK
