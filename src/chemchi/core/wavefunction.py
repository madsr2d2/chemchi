"""What an unrestricted ORCA output says about its wavefunction: the SCF
stability analysis, `<S**2>` against its ideal value, and the atoms that carry
the most spin -- the summary `show` prints for a radical or a stability check.

The facts are read from the output on demand, not by the streaming parser:
only `show` asks for them, and only for a job whose input is unrestricted, has
another multiplicity than a singlet, or asks for the stability analysis, so
the cached record of every job stays as it is. The last block of each kind
wins, as it describes the final wavefunction; the energy change is the SCF
energy before the last analysis less the one before the first, which is what
a restart after an instability gained.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from .units import EH_TO_KJ_PER_MOL

if TYPE_CHECKING:
    from .job import Job

# The spin populations `lines` names, largest first.
TOP_SPIN_ATOMS = 5

_STABILITY_HEADER = "WAVEFUNCTION STABILITY ANALYSIS"
_EIGENVALUE_RE = re.compile(r"^\s*E\(\s*\d+\)\s*=\s*(-?\d+\.\d+)\s*Eh")
_VERDICT_RE = re.compile(r"stability analysis (?:shows|indicates) that the wavefunction is "
                         r"(stable|unstable)")
_FINAL_INTEGRATION_RE = re.compile(r"^Total energy after final integration\s*:\s*(-?\d+\.\d+)")
_ITERATION_RE = re.compile(r"^\s*\d+\s+(-\d+\.\d+)\s+-?\d\.\d+e[+-]\d+\s")
_S2_RE = re.compile(r"^Expectation value of <S\*\*2>\s*:\s*(-?\d+\.\d+)")
_S2_IDEAL_RE = re.compile(r"^Ideal value S\*\(S\+1\) for S=\S+\s*:\s*(-?\d+\.\d+)")
_SPIN_HEADER_RE = re.compile(r"^(MULLIKEN|LOEWDIN) ATOMIC CHARGES AND SPIN POPULATIONS")
_SPIN_ROW_RE = re.compile(r"^\s*(\d+)\s+([A-Za-z]{1,2})\s*:\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)")
_UNRESTRICTED = frozenset({"uhf", "uks"})
# An uncommented `STABPerform true` setting.
_STAB_SETTING_RE = re.compile(r"^[ \t]*STABPerform[ \t]+true\b", re.IGNORECASE | re.MULTILINE)


@dataclass
class Analysis:
    """One stability analysis: its verdict, its lowest eigenvalue in Eh, and
    the SCF energy it analysed."""
    stable: bool | None = None
    lowest: float | None = None
    energy: float | None = None


@dataclass
class Wavefunction:
    """The stability analyses in order, `<S**2>` with its ideal value, and the
    spin populations of the last Mulliken and Loewdin blocks as
    `(atom, element, spin)`."""
    analyses: list[Analysis] = field(default_factory=list)
    s2: float | None = None
    s2_ideal: float | None = None
    spin: dict[str, list[tuple[int, str, float]]] = field(default_factory=dict)

    def empty(self) -> bool:
        return not self.analyses and self.s2 is None and not self.spin

    def energy_change_kj(self) -> float | None:
        """What the restarts changed the SCF energy by, kJ/mol; None with one
        analysis or an energy not read."""
        if len(self.analyses) < 2:
            return None
        first, last = self.analyses[0].energy, self.analyses[-1].energy
        if first is None or last is None:
            return None
        return (last - first) * EH_TO_KJ_PER_MOL


def is_open_shell_candidate(job: Job) -> bool:
    """Whether `job` is one whose wavefunction summary is worth reading: an
    ORCA input that is unrestricted, not a singlet, or asks for the stability
    analysis."""
    inp = job.input
    if inp is None:
        return False
    if any(keyword.lower() in _UNRESTRICTED for keyword in inp.keywords):
        return True
    if inp.mult is not None and inp.mult != 1:
        return True
    try:
        text = job.inp_path.read_text(errors="replace")
    except OSError:
        return False
    return _STAB_SETTING_RE.search(text) is not None


class _Reader:
    """The read of one output, line by line: the facts so far, the SCF
    energy last printed, the stability analysis and the spin block open."""

    def __init__(self) -> None:
        self.found = Wavefunction()
        self.energy: float | None = None
        self.analysis: Analysis | None = None
        self.block: list | None = None

    def feed(self, line: str) -> None:
        if self.block is not None:
            if self._spin_row(line):
                return
            self.block = None
        if not self._stability(line):
            self._fact(line)

    def _spin_row(self, line: str) -> bool:
        """Add `line`'s row to the open spin block; False when it ended."""
        assert self.block is not None
        m = _SPIN_ROW_RE.match(line)
        if m is None:
            return not self.block and not line.strip(" -\n")
        self.block.append((int(m.group(1)), m.group(2).capitalize(), float(m.group(4))))
        return True

    def _stability(self, line: str) -> bool:
        """Read a stability analysis's header, eigenvalue or verdict."""
        if _STABILITY_HEADER in line:
            self.analysis = Analysis(energy=self.energy)
            self.found.analyses.append(self.analysis)
            return True
        if self.analysis is None:
            return False
        if m := _EIGENVALUE_RE.match(line):
            value = float(m.group(1))
            lowest = self.analysis.lowest
            self.analysis.lowest = value if lowest is None else min(lowest, value)
            return True
        if m := _VERDICT_RE.search(line):
            self.analysis.stable = m.group(1) == "stable"
            self.analysis = None
            return True
        return False

    def _fact(self, line: str) -> None:
        """Read an SCF energy, `<S**2>`, its ideal value or a spin header."""
        if m := _FINAL_INTEGRATION_RE.match(line) or _ITERATION_RE.match(line):
            self.energy = float(m.group(1))
        elif m := _S2_RE.match(line):
            self.found.s2 = float(m.group(1))
        elif m := _S2_IDEAL_RE.match(line):
            self.found.s2_ideal = float(m.group(1))
        elif m := _SPIN_HEADER_RE.match(line):
            self.block = self.found.spin.setdefault(m.group(1).lower(), [])
            self.block.clear()


def read(path: Path) -> Wavefunction | None:
    """The wavefunction facts of the ORCA output at `path`, or None when it
    holds none or cannot be read."""
    reader = _Reader()
    try:
        with path.open(errors="replace") as handle:
            for line in handle:
                reader.feed(line)
    except OSError:
        return None
    found = reader.found
    found.spin = {kind: rows for kind, rows in found.spin.items() if rows}
    return None if found.empty() else found


def _top(rows: list[tuple[int, str, float]]) -> list[tuple[int, str, float]]:
    return sorted(rows, key=lambda row: (-abs(row[2]), row[0]))[:TOP_SPIN_ATOMS]


def document(found: Wavefunction) -> dict:
    """The facts as `show --json`'s `wavefunction` key holds them."""
    stability = None
    if found.analyses:
        last = found.analyses[-1]
        change = found.energy_change_kj()
        stability = {"stable": last.stable,
                     "restarted": len(found.analyses) > 1,
                     "lowest_eigenvalue_eh": last.lowest,
                     "energy_change_kj": None if change is None else round(change, 3)}
    s2 = None if found.s2 is None else {"expectation": round(found.s2, 4),
                                        "ideal": found.s2_ideal}
    spin = {kind: [{"atom": atom, "element": element, "spin": spin}
                   for atom, element, spin in _top(rows)]
            for kind, rows in found.spin.items()}
    return {"stability": stability, "s2": s2, "spin": spin}


def _verdict(stable: bool | None) -> str:
    return {True: "stable", False: "unstable", None: "not finished"}[stable]


def lines(found: Wavefunction) -> list[str]:
    """The summary as text: at most one line each for the stability analysis,
    `<S**2>` and each kind of spin population."""
    out = []
    if found.analyses:
        first, last = found.analyses[0], found.analyses[-1]
        text = _verdict(last.stable)
        if len(found.analyses) > 1:
            text = f"{_verdict(first.stable)} -> {text} after restart"
        change = found.energy_change_kj()
        if change is not None:
            text += f", energy {change:+.1f} kJ/mol"
        if last.lowest is not None:
            text += f" · lowest eigenvalue {last.lowest:.4f} Eh"
        out.append(f"stability  {text}")
    if found.s2 is not None:
        ideal = "" if found.s2_ideal is None else f" (ideal {found.s2_ideal:.4f})"
        out.append(f"<S**2> {found.s2:.4f}{ideal}")
    for kind, name in (("mulliken", "Mulliken"), ("loewdin", "Loewdin")):
        rows = found.spin.get(kind)
        if rows:
            out.append(f"spin ({name})  " + ", ".join(
                f"{element}{atom} {spin:+.3f}" for atom, element, spin in _top(rows)))
    return out
