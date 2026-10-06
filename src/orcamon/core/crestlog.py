"""The CREST log parser: what a CREST run's own log says about it.

A CREST run is a job like any other, but its log speaks its own language:
`* O   R   C   A *` is nowhere in it, and progress is metadynamics iterations
and stages, not ORCA's optimization cycles. This state reads CREST's own
lines instead -- the `Command line input:` block, the `Meta-Dynamics
Iteration N` banners and their `*MTD N completed successfully` rows, the
stage headers, the `E lowest` rows and the final `CREST terminated normally.`
line -- into the same fields the ORCA parser fills, so status, report, cache
and TUI work on it unchanged (D3).

The run's outcome is its own termination line, never the fixed-name files:
a killed run leaves `crest_conformers.xyz` from an earlier stage, and only
`CREST terminated normally.` makes that ensemble a result (D6). What the run
IS -- method, solvent, run types, charge, multiplicity, threads and
coordinate file -- is read back off the command line into the existing
`JobInput` (D7), so `show`, the summary and the flags use their existing
code."""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from pathlib import Path

from . import cresttoml
from .orca_input import JobInput
from .parser import JobState

_COMMAND_HEADER_RE = re.compile(r"^\s*Command line input:\s*$")
_COMMAND_RE = re.compile(r"^\s*\$\s+(.+?)\s*$")
_CHARGE_RE = re.compile(r"^\s*:\s+Molecular charge\s*:\s*(-?\d+)\s*$")
_MTD_TOTAL_RE = re.compile(r"\(\s*(\d+)\s+MTDs\)")
_ITERATION_RE = re.compile(r"^\s*Meta-Dynamics Iteration\s+(\d+)\s*$")
_MTD_DONE_RE = re.compile(r"^\*MTD\s+\d+\s+completed successfully")
# The stage headers, matched as substrings of the stripped line: CREST wraps
# each in a banner of dashes or equals signs, and the decorations differ from
# stage to stage.
_STAGES = (
    ("Initial Geometry Optimization", "initial optimization"),
    ("Multilevel Ensemble Optimization", "ensemble optimization"),
    ("Final Geometry Optimization", "final optimization"),
    ("Final Ensemble Information", "final ensemble"),
)
_LOWEST_ENERGY_RE = re.compile(r"^\s*(?:CREGEN>\s*)?E lowest\s*:\s*(-?\d+\.\d+)\s*$")
_CONFORMERS_RE = re.compile(r"number of unique conformers for further calc\s+(\d+)")
_RUNTIME_RE = re.compile(
    r"CREST runtime \(total\)\s+(\d+)\s+d,\s+(\d+)\s+h,"
    r"\s+(\d+)\s+min,\s+(\d+(?:\.\d+)?)\s+sec"
)
_SUCCESS_RE = re.compile(r"^\s*CREST terminated normally\.\s*$")
# CREST spells it "recieved"; both spellings are accepted. The message names
# the signal it caught, which is how an interrupted run is told from one that
# ran to the end by itself.
_INTERRUPT_RE = re.compile(r"rec(?:ie|ei)ved SIG(?:INT|TERM|QUIT)\b")
_FAILURE_RE = re.compile(
    r"CREST terminated (?:abnormally|due to|with)|Program received signal"
    r"|Safety termination of CREST|Error termination"
)
# `.CHRG` and `.UHF` hold one integer each; no more than that is promised
# about their format (D7).
_INTEGER_RE = re.compile(r"-?\d+")


@dataclass
class CrestState(JobState):
    """One CREST run's parsed log (D3).

    The fields CREST alone names -- its command line, the charge it ran with,
    its metadynamics stage and iteration, the MTDs done of the total it
    announced, the final conformer count and whether it was interrupted --
    sit beside the `JobState` fields every program shares."""

    program: str = "crest"
    command_line: str | None = None
    log_charge: int | None = None
    stage: str | None = None
    iteration: int | None = None
    mtd_total: int | None = None
    mtd_done: int = 0
    conformer_count: int | None = None
    interrupted: bool = False
    _expect_command: bool = False

    def feed_text(self, text: str) -> None:
        """Every complete line of `text`, in order.

        A CREST log is small, so there is no fast path: `JobState.feed_text`'s
        marker prefilters know ORCA's literals, not CREST's, and would skip
        nearly every line this parser needs."""
        for line in text.split("\n")[:-1]:
            self.feed_line(line)

    def _in_block(self) -> bool:
        return False

    def _process(self, line: str) -> None:
        # The line after "Command line input:" is the command that was run.
        # Blank lines in between are stepped over; the first non-blank line
        # either matches or is not the command, and clears the flag either way.
        if self._expect_command and line.strip():
            self._expect_command = False
            m = _COMMAND_RE.match(line)
            if m:
                self.command_line = m.group(1)
                return

        # The CREST table's rows, in its order.
        if _COMMAND_HEADER_RE.match(line):
            self._expect_command = True

        m = _CHARGE_RE.match(line)
        if m:
            self.log_charge = int(m.group(1))

        m = _MTD_TOTAL_RE.search(line)
        if m:
            self.mtd_total = int(m.group(1))

        m = _ITERATION_RE.match(line)
        if m:
            self.iteration = int(m.group(1))
            self.stage = f"MTD iteration {self.iteration}"
            self.mtd_done = 0

        if _MTD_DONE_RE.match(line):
            self.mtd_done += 1

        stripped = line.strip()
        for marker, stage in _STAGES:
            if marker in stripped:
                self.stage = stage

        m = _LOWEST_ENERGY_RE.match(line)
        if m:
            # Several stages print an `E lowest`; the last one -- the final
            # ensemble's -- is the run's result.
            self.final_energy = float(m.group(1))
            self.final_energy_label = "lowest conformer"

        m = _CONFORMERS_RE.search(line)
        if m:
            self.conformer_count = int(m.group(1))

        m = _RUNTIME_RE.search(line)
        if m:
            d, h, mi, s = m.groups()
            self.wall_time_s = int(d) * 86400 + int(h) * 3600 + int(mi) * 60 + float(s)

        if _SUCCESS_RE.match(line):
            self.normal_completion = True
            self.result_geometry_file = "crest_best.xyz"

        # The interrupt is tested before the failure on the same line: a
        # SIGSEGV prints its crash line first and the SIGTERM it caused
        # afterwards (both keep interrupted), while a SIGINT caught by CREST
        # makes the `CREST terminated abnormally.` that follows a STOP, not a
        # crash.
        if _INTERRUPT_RE.search(line):
            self.interrupted = True

        if not self.interrupted and _FAILURE_RE.search(line):
            self.crashed_marker = True
            self.crash_lines.append(line.strip())


def crest_progress(state: CrestState) -> str | None:
    """How far a CREST run has come, in one line, or None before any stage.

    A metadynamics iteration knows its completed MTDs against the total CREST
    announced; a stage without that count is its name alone."""
    if state.stage is None:
        return None
    if state.stage.startswith("MTD iteration"):
        if state.mtd_total is None:
            return f"{state.stage} · {state.mtd_done} MTDs done"
        return f"{state.stage} · {state.mtd_done}/{state.mtd_total} MTDs"
    return state.stage


# The method flags CREST accepts, by their normalized names (without the
# leading dash or dashes). The default when none is given is GFN2-xTB (D7).
_METHOD_FLAGS = {
    "gfnff": "GFN-FF",
    "gfn2": "GFN2-xTB",
    "gfn1": "GFN1-xTB",
    "gfn0": "GFN0-xTB",
    "gfn2//gfnff": "GFN2-xTB//GFN-FF",
}
_SOLVENT_NAMES = {"alpb": "ALPB", "gbsa": "GBSA"}
_RUN_TYPE_FLAGS = {
    "nci": "NCI",
    "quick": "Quick",
    "squick": "SQuick",
    "mquick": "MQuick",
    "entropy": "Entropy",
    "cregen": "CREGEN",
    "protonate": "Protonate",
    "deprotonate": "Deprotonate",
    "tautomerize": "Tautomerize",
    "qcg": "QCG",
}


def _tokens(command: str) -> list[str]:
    """A command line as argv. Falls back to plain whitespace splitting when
    shlex refuses it -- CREST echoes what it was called with, and a quote the
    caller left unbalanced is no reason to lose the whole line."""
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def _flag(token: str) -> str | None:
    """A flag's normalized name, or None for a token that is not a flag.

    CREST accepts one dash or two for the same option, so the dashes are
    stripped and the rest lower-cased before any lookup (D7)."""
    return token.lstrip("-").lower() if token.startswith("-") else None


def _value_after(tokens: list[str], *names: str) -> str | None:
    """The token right after the first flag of the given normalized names, or
    None. CREST writes each option's value as the next argument."""
    for at, token in enumerate(tokens):
        if _flag(token) in names and at + 1 < len(tokens):
            return tokens[at + 1]
    return None


def _int_value_after(tokens: list[str], *names: str) -> int | None:
    """The integer value of the first flag of `names`, or None when the flag
    or a parseable number after it is absent."""
    value = _value_after(tokens, *names)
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
    """The method CREST was called with, in command order.

    The first method flag wins; no method flag at all is CREST's default
    GFN2-xTB (D7)."""
    for token in tokens:
        name = _flag(token)
        if name in _METHOD_FLAGS:
            return _METHOD_FLAGS[name]
    return "GFN2-xTB"


def _solvent(tokens: list[str]) -> str | None:
    """The implicit-solvation flag and its solvent, as `NAME(solvent)`.

    A flag with no value (the next token is another flag) names no solvent."""
    for at, token in enumerate(tokens):
        name = _flag(token)
        if name in _SOLVENT_NAMES and at + 1 < len(tokens) and not tokens[at + 1].startswith("-"):
            return f"{_SOLVENT_NAMES[name]}({tokens[at + 1]})"
    return None


def _run_types(tokens: list[str]) -> list[str]:
    """Every run type the command's flags ask for, in command order, always
    starting from Conformers: every CREST run samples conformers (D7)."""
    types = ["Conformers"]
    for token in tokens:
        mapped = _RUN_TYPE_FLAGS.get(_flag(token))
        if mapped is not None:
            types.append(mapped)
    return types


def crest_input(state: CrestState) -> JobInput | None:
    """What a CREST run is, read from the command line in its own log (D7).

    The log's molecular-charge line is what CREST actually ran with and comes
    first; the command line fills what it does not say, and CREST's
    `.CHRG`/`.UHF` files are the last resort. None means the log names no
    command, so the run has no identity to read."""
    if state.command_line is None:
        return None
    tokens = _tokens(state.command_line)
    if not tokens:
        return None

    # A TOML-driven run says what it is in its input file (D6, D11); a token
    # that names a TOML but has no readable document is no identity at all,
    # which is better than a wrong one.
    if len(tokens) > 1 and tokens[1].endswith(".toml"):
        doc = cresttoml.read(state.path / Path(tokens[1]).name)
        if doc is None:
            return None
        return cresttoml.toml_input(doc, state.log_charge)

    charge = state.log_charge
    if charge is None:
        charge = _int_value_after(tokens, "chrg")
    if charge is None:
        charge = _file_int(state.path / ".CHRG")
    if charge is None:
        charge = 0

    unpaired = _int_value_after(tokens, "uhf")
    if unpaired is None:
        unpaired = _file_int(state.path / ".UHF")
    if unpaired is None:
        unpaired = 0

    nprocs = _int_value_after(tokens, "t")

    # The first non-flag token is the structure CREST was pointed at.
    coords_file = tokens[1] if len(tokens) > 1 and not tokens[1].startswith("-") else None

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
