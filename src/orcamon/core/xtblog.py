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
(D6)."""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field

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
