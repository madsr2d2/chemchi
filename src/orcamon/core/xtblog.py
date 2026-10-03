"""The xtb log parser: what an xtb run's own log says about it.

An xtb run is a job like any other, but its log speaks its own language:
`* O   R   C   A *` is nowhere in it, and none of the ORCA markers
`parser.JobState` looks for ever appear. This state reads xtb's own lines
instead -- the `Calculation Setup` block, the CYCLE banners with their
`* total energy` rows, `optimized geometry written to:`, `projected
vibrational frequencies` and the `TOTAL ENERGY` and termination lines at the
end -- into the same fields the ORCA parser fills, so status, report, cache
and TUI work on it unchanged (D3).

The run's outcome is its own termination line, never the `.xtboptok` file:
xtb writes that marker even after an optimization that FAILED to converge
(D6). What the run IS -- Hamiltonian, solvent, run types, charge,
multiplicity, threads and coordinate file -- is read back off the command
line into the existing `JobInput` (D7), so `show`, the summary and the flags
use their existing code."""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path

from .orca_input import JobInput
from .parser import JobState

_COMMAND_RE = re.compile(r"^\s*program call\s*:\s*(.+?)\s*$")
_COORDINATE_RE = re.compile(r"^\s*coordinate file\s*:\s*(\S+)\s*$")
_THREADS_RE = re.compile(r"^\s*omp threads\s*:\s*(\d+)\s*$")
_CHARGE_RE = re.compile(r"^\s*:\s*net charge\s+(-?\d+)\s*:\s*$")
_UHF_RE = re.compile(r"^\s*:\s*unpaired electrons\s+(\d+)\s*:\s*$")
_MAX_CYCLES_RE = re.compile(r"^\s*:\s*max\. optcycles\s+(\d+)\s*:\s*$")
_CYCLE_RE = re.compile(r"^\.+\s+CYCLE\s+(\d+)\s+\.+\s*$")
_CYCLE_ENERGY_RE = re.compile(r"^\s*\*\s+total energy\s*:\s*(-?\d+\.\d+)\s+Eh\b")
_CONVERGED_RE = re.compile(r"GEOMETRY OPTIMIZATION CONVERGED AFTER\s+\d+\s+ITERATIONS")
_MAXITER_RE = re.compile(r"FAILED TO CONVERGE GEOMETRY OPTIMIZATION")
_RESULT_FILE_RE = re.compile(r"^optimized geometry written to:\s*(\S+)\s*$")
_FREQ_HEADER_RE = re.compile(r"^\s*projected vibrational frequencies")
_FREQ_ROW_RE = re.compile(r"^eigval\s*:\s*(.*)$")
_TOTAL_ENERGY_RE = re.compile(r"^\s*\|\s*TOTAL ENERGY\s+(-?\d+\.\d+)\s+Eh\s*\|")
_TIMING_HEADER_RE = re.compile(r"^\s*total:\s*$")
_WALL_TIME_RE = re.compile(
    r"^\s*\*\s+wall-time:\s+(\d+)\s+d,\s+(\d+)\s+h,"
    r"\s+(\d+)\s+min,\s+(\d+(?:\.\d+)?)\s+sec"
)
# Both termination lines carry "termination of xtb"; 'abnormal termination of
# xtb' even CONTAINS the success sentence, so only the anchored forms tell
# them apart.
_NORMAL_END_RE = re.compile(r"^\s*normal termination of xtb\s*$")
_ABNORMAL_END_RE = re.compile(r"^\s*abnormal termination of xtb\s*$")
_ERROR_RE = re.compile(r"^\[ERROR\]")
# A fatal error prints [ERROR] and then numbered lines naming its cause; the
# next line that is not one of them ends the error block.
_ERROR_DETAIL_RE = re.compile(r"^-\d+-\s")
# `.CHRG` and `.UHF` hold one integer each; no more than that is promised
# about their format (D7).
_INTEGER_RE = re.compile(r"-?\d+")


def _tokens(command: str) -> list[str]:
    """A command line as argv. Falls back to plain whitespace splitting when
    shlex refuses it -- xtb echoes what it was called with, and a quote the
    caller left unbalanced is no reason to lose the whole line."""
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


@dataclass
class XtbState(JobState):
    """One xtb run's parsed log (D3).

    The fields xtb alone names -- its command line, coordinate file,
    namespace, thread count and the charge and multiplicity it ran with --
    sit beside the `JobState` fields every program shares."""

    program: str = "xtb"
    command_line: str | None = None
    coordinate_file: str | None = None
    namespace: str | None = None
    omp_threads: int | None = None
    log_charge: int | None = None
    log_uhf: int | None = None
    _in_freqs: bool = False
    _freq_values: list = field(default_factory=list)
    _in_error: bool = False
    _after_total: bool = False

    def feed_text(self, text: str) -> None:
        """Every complete line of `text`, in order.

        An xtb log is small, so there is no fast path: `JobState.feed_text`'s
        marker prefilters know ORCA's literals, not xtb's, and would skip
        nearly every line this parser needs."""
        for line in text.split("\n")[:-1]:
            self.feed_line(line)

    def _in_block(self) -> bool:
        return self._in_freqs

    def _process(self, line: str) -> None:
        # An open error block owns the numbered lines right after its
        # [ERROR] line: they are part of the same failure and are not read
        # as anything else. Any other line closes the block, then is
        # processed normally.
        if self._in_error:
            if _ERROR_DETAIL_RE.match(line):
                self.crash_lines.append(line.strip())
                return
            self._in_error = False

        # The xtb table's rows, in its order.
        m = _COMMAND_RE.match(line)
        if m:
            self.command_line = m.group(1)
            tokens = _tokens(m.group(1))
            if "--namespace" in tokens:
                at = tokens.index("--namespace")
                if at + 1 < len(tokens):
                    self.namespace = tokens[at + 1]

        m = _COORDINATE_RE.match(line)
        if m:
            self.coordinate_file = m.group(1)

        m = _THREADS_RE.match(line)
        if m:
            self.omp_threads = int(m.group(1))

        m = _CHARGE_RE.match(line)
        if m:
            self.log_charge = int(m.group(1))

        m = _UHF_RE.match(line)
        if m:
            self.log_uhf = int(m.group(1))

        m = _MAX_CYCLES_RE.match(line)
        if m:
            self.max_cycles = int(m.group(1))

        m = _CYCLE_RE.match(line)
        if m:
            self.cycle = int(m.group(1))

        m = _CYCLE_ENERGY_RE.match(line)
        if m and self.cycle > 0:
            self.current_point().energy = float(m.group(1))

        if _CONVERGED_RE.search(line):
            self.opt_converged = True

        if _MAXITER_RE.search(line):
            self.opt_maxiter_reached = True

        m = _RESULT_FILE_RE.match(line)
        if m:
            name = m.group(1)
            # xtb always names the un-namespaced file, even when it wrote a
            # namespaced one; put the namespace back (D4).
            self.result_geometry_file = f"{self.namespace}.{name}" if self.namespace else name

        if _FREQ_HEADER_RE.match(line):
            self._in_freqs = True
            self._freq_values = []
        elif self._in_freqs:
            m = _FREQ_ROW_RE.match(line)
            if m:
                self._freq_values.extend(float(tok) for tok in m.group(1).split())
            elif self._freq_values:
                # The first line after at least one row that is not a row
                # ends the block; the line itself is still processed below.
                self._finish_freqs()

        m = _TOTAL_ENERGY_RE.match(line)
        if m:
            self.final_energy = float(m.group(1))
            self.final_energy_label = None
            if self.cycle == 0:
                self.current_point().energy = self.final_energy

        if _TIMING_HEADER_RE.match(line):
            self._after_total = True

        if self._after_total:
            m = _WALL_TIME_RE.match(line)
            if m:
                # The FIRST wall-time after a 'total:' is the run's; the
                # cpu-time and SCF lines that follow are not.
                if self.wall_time_s is None:
                    d, h, mi, s = m.groups()
                    self.wall_time_s = (
                        int(d) * 86400 + int(h) * 3600 + int(mi) * 60 + float(s)
                    )
                self._after_total = False

        if _NORMAL_END_RE.match(line):
            self.normal_completion = True

        if _ABNORMAL_END_RE.match(line):
            self.crashed_marker = True
            self.crash_lines.append(line.strip())

        if _ERROR_RE.match(line):
            self.crashed_marker = True
            self.crash_lines.append(line.strip())
            self._in_error = True

    def _finish_freqs(self) -> None:
        """Close the projected-frequency block and keep its values. An xtb
        frequency block is only printed for the run's final Hessian, so it is
        always final (unlike ORCA's per-Hessian blocks)."""
        self._in_freqs = False
        self.frequencies = list(self._freq_values)
        self.imaginary_freqs = [v for v in self._freq_values if v < 0]
        self.freqs_final = True
        self.freq_cycle = None


# The method flags xtb accepts, spelled as xtb writes them. `--gfn 0/1/2`
# carries its number as the next token, so it is read separately.
_SOLVENT_NAMES = {
    "--alpb": "ALPB", "--gbsa": "GBSA", "--cosmo": "COSMO", "--cpcmx": "CPCMX",
}
_RUN_TYPE_FLAGS = {
    "--opt": ("Opt",),
    "--ohess": ("Opt", "Freq"),
    "--hess": ("Freq",),
    "--md": ("MD",),
    "--omd": ("Opt", "MD"),
    "--grad": ("EnGrad",),
    "--metaopt": ("Opt",),
}
# A level after --opt/--ohess/--omd adds its own run type after that flag's;
# `normal` is xtb's default and adds nothing (D7).
_OPT_LEVELS = {
    "crude": "CrudeOpt",
    "sloppy": "SloppyOpt",
    "loose": "LooseOpt",
    "lax": "LaxOpt",
    "normal": None,
    "tight": "TightOpt",
    "vtight": "VeryTightOpt",
    "extreme": "ExtremeOpt",
}


def _value_after(tokens: list[str], *flags: str) -> str | None:
    """The token right after the first occurrence of one of `flags`, or None.

    xtb writes each option's value as the next argument, so the value of a
    flag is simply the token that follows it."""
    for at, token in enumerate(tokens):
        if token in flags and at + 1 < len(tokens):
            return tokens[at + 1]
    return None


def _int_value_after(tokens: list[str], *flags: str) -> int | None:
    """The integer value of the first of `flags`, or None when the flag or a
    parseable number after it is absent."""
    value = _value_after(tokens, *flags)
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _file_int(path: Path) -> int | None:
    """The first integer in `path`, or None when the file is missing,
    unreadable or holds no number. `.CHRG`/`.UHF` are a last resort (D7),
    so a failure to read one is not an error."""
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return None
    m = _INTEGER_RE.search(text)
    return int(m.group(0)) if m else None


def _method(tokens: list[str]) -> str:
    """The Hamiltonian xtb was called with, in command order.

    `--gfn 0/1/2` names its number in the next token; any other spelling of
    `--gfn`, or no method flag at all, is xtb's default GFN2-xTB (D7)."""
    for at, token in enumerate(tokens):
        if token in ("--gfnff", "--gff"):
            return "GFN-FF"
        if token == "--gfn" and at + 1 < len(tokens) and tokens[at + 1] in ("0", "1", "2"):
            return f"GFN{tokens[at + 1]}-xTB"
        if token == "--ptb":
            return "PTB"
    return "GFN2-xTB"


def _solvent(tokens: list[str]) -> str | None:
    """The implicit-solvation flag and its solvent, as `NAME(solvent)`.

    A flag with no value (the next token is another flag) names no solvent."""
    for at, token in enumerate(tokens):
        name = _SOLVENT_NAMES.get(token)
        if name is not None and at + 1 < len(tokens) and not tokens[at + 1].startswith("-"):
            return f"{name}({tokens[at + 1]})"
    return None


def _run_types(tokens: list[str]) -> list[str]:
    """Every run type the command's flags ask for, in command order.

    A level after --opt/--ohess/--omd adds its own type last for that flag
    (D7); `normal` is the default and adds nothing."""
    types: list[str] = []
    for at, token in enumerate(tokens):
        base = _RUN_TYPE_FLAGS.get(token)
        if base is None:
            continue
        types.extend(base)
        if token in ("--opt", "--ohess", "--omd") and at + 1 < len(tokens):
            level = _OPT_LEVELS.get(tokens[at + 1])
            if level is not None:
                types.append(level)
    return types


def xtb_input(state: XtbState) -> JobInput | None:
    """What an xtb run is, read from the command line in its own log (D7).

    The log's net-charge and unpaired-electron lines are what xtb actually
    ran with and come first; the command line fills what they do not say,
    and xtb's `.CHRG`/`.UHF` files are the last resort. None means the log
    names no command, so the run has no identity to read."""
    if state.command_line is None:
        return None
    tokens = _tokens(state.command_line)
    if not tokens:
        return None

    charge = state.log_charge
    if charge is None:
        charge = _int_value_after(tokens, "--chrg", "-c")
    if charge is None:
        charge = _file_int(state.path / ".CHRG")
    if charge is None:
        charge = 0

    unpaired = state.log_uhf
    if unpaired is None:
        unpaired = _int_value_after(tokens, "--uhf", "-u")
    if unpaired is None:
        unpaired = _file_int(state.path / ".UHF")
    if unpaired is None:
        unpaired = 0

    nprocs = state.omp_threads
    if nprocs is None:
        nprocs = _int_value_after(tokens, "-P", "--parallel")

    # The first non-flag token is the coordinate file xtb was pointed at.
    coords_file = state.coordinate_file
    if coords_file is None and len(tokens) > 1 and not tokens[1].startswith("-"):
        coords_file = tokens[1]

    method = _method(tokens)
    solvent = _solvent(tokens)
    return JobInput(
        keywords=[method] + ([solvent] if solvent else []),
        run_types=_run_types(tokens),
        charge=charge,
        mult=unpaired + 1,
        nprocs=nprocs,
        coords_file=coords_file,
    )
