"""The wavefunction summary `show` prints for an unrestricted ORCA job: the
SCF stability verdict and what a restart changed the energy by, `<S**2>`
against its ideal value, and the atoms that carry the most spin.

The parser reads the facts into `JobState.wavefunction`; this module decides
which jobs the summary is for and renders it. The last analysis is the
verdict on the final wavefunction; the energy change is the energy the last
analysis judged less the one the first judged, which is what a restart after
an instability gained.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from .parser import WavefunctionFacts
from .units import EH_TO_KJ_PER_MOL

if TYPE_CHECKING:
    from .job import Job

# The spin populations the summary names, largest first.
TOP_SPIN_ATOMS = 5

# The spin population blocks, as their key and the name the text gives.
SPIN_KINDS = (("mulliken", "Mulliken"), ("loewdin", "Loewdin"))

_UNRESTRICTED = frozenset({"uhf", "uks"})
# An uncommented `STABPerform true` setting.
_STAB_SETTING_RE = re.compile(r"^[ \t]*STABPerform[ \t]+true\b", re.IGNORECASE | re.MULTILINE)


def is_open_shell_candidate(job: Job) -> bool:
    """Whether `job`'s input is one the summary is for: unrestricted, not a
    singlet, or asking for the stability analysis."""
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


def is_empty(facts: WavefunctionFacts) -> bool:
    """Whether the output printed none of the summary's facts."""
    return not facts.analyses and facts.s2 is None and not any(facts.spin.values())


def energy_change_kj(facts: WavefunctionFacts) -> float | None:
    """What the restarts changed the SCF energy by, kJ/mol; None with one
    analysis or an energy the output did not print."""
    if len(facts.analyses) < 2:
        return None
    first, last = facts.analyses[0].energy_eh, facts.analyses[-1].energy_eh
    if first is None or last is None:
        return None
    return (last - first) * EH_TO_KJ_PER_MOL


def _top(rows: list[tuple[int, str, float]]) -> list[tuple[int, str, float]]:
    return sorted(rows, key=lambda row: (-abs(row[2]), row[0]))[:TOP_SPIN_ATOMS]


def document(facts: WavefunctionFacts) -> dict:
    """The facts as `show --json`'s `wavefunction` key holds them."""
    stability = None
    if facts.analyses:
        last = facts.analyses[-1]
        change = energy_change_kj(facts)
        stability = {"stable": last.stable,
                     "restarted": len(facts.analyses) > 1,
                     "lowest_eigenvalue_eh": last.lowest_eh,
                     "energy_change_kj": None if change is None else round(change, 3)}
    s2 = None if facts.s2 is None else {"expectation": round(facts.s2, 4),
                                        "ideal": facts.s2_ideal}
    spin = {kind: [{"atom": atom, "element": element, "spin": value}
                   for atom, element, value in _top(rows)]
            for kind, rows in facts.spin.items() if rows}
    return {"stability": stability, "s2": s2, "spin": spin}


def _verdict(stable: bool | None) -> str:
    return {True: "stable", False: "unstable", None: "not finished"}[stable]


def lines(facts: WavefunctionFacts) -> list[str]:
    """The summary as text: at most one line each for the stability analysis,
    `<S**2>` and each kind of spin population."""
    out = []
    if facts.analyses:
        first, last = facts.analyses[0], facts.analyses[-1]
        text = _verdict(last.stable)
        if len(facts.analyses) > 1:
            text = f"{_verdict(first.stable)} -> {text} after restart"
        change = energy_change_kj(facts)
        if change is not None:
            text += f", energy {change:+.1f} kJ/mol"
        if last.lowest_eh is not None:
            text += f" · lowest eigenvalue {last.lowest_eh:.4f} Eh"
        out.append(f"stability  {text}")
    if facts.s2 is not None:
        ideal = "" if facts.s2_ideal is None else f" (ideal {facts.s2_ideal:.4f})"
        out.append(f"<S**2> {facts.s2:.4f}{ideal}")
    for kind, name in SPIN_KINDS:
        rows = facts.spin.get(kind)
        if rows:
            out.append(f"spin ({name})  " + ", ".join(
                f"{element}{atom} {value:+.3f}" for atom, element, value in _top(rows)))
    return out
