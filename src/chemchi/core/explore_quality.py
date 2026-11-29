"""Quality flags on a verified saddle: what its IRC and its full OptTS say
beyond the verified/unverified verdict.

A saddle is verified once its two IRC ends minimise to different species,
and that verdict stays as it is. An IRC that stopped at MaxIter, or barely
moved off the TS before its ends were handed to xtb, runs once more at tight
thresholds before the verdict; the flags read the IRC that stands, so one
that stalled again still says so. The OptTS can also have converged on
ORCA's relaxed rule. Each such fact is a flag carried on the reaction edge,
so `pot frontier` and `pot species` show it on the species it leads to.
"""
from __future__ import annotations

from pathlib import Path

from .units import EH_TO_KJ_PER_MOL

# Flag codes, in the order they are reported; part of the JSON contract.
QUALITY_CODES = ("irc_not_converged", "irc_short", "ts_relaxed")

# A direction whose path descends less than this below the TS (about
# 1 kcal/mol) left the saddle region only by the xtb minimisation of its end,
# so the IRC itself does not show which minima the TS joins.
IRC_SHORT_KJ = 4.0

_DIRECTIONS = ("forward", "backward")


def _parsed(out: Path):
    """The one ORCA parser's state for `out`, or None when it cannot be read."""
    from .parser import JobState, Parser

    try:
        text = out.read_text(errors="replace")
    except OSError:
        return None
    parser = Parser(state=JobState(path=out.parent, stem=out.stem))
    parser.feed_text(text if text.endswith("\n") else text + "\n")
    return parser.state


def _irc_flags(out: Path, ts_energy: float | None) -> list[dict]:
    state = _parsed(out)
    if state is None:
        return []
    irc = state.irc
    flags: list[dict] = []
    if irc.maxiter:
        flags.append({"code": "irc_not_converged",
                      "message": f"IRC {' and '.join(irc.maxiter)} hit MaxIter "
                                 "before a minimum"})
    energies = [row.energy for rows in irc.rows.values() for row in rows]
    if ts_energy is not None:
        energies.append(ts_energy)
    if not energies:
        return flags
    top = max(energies)
    short: list[str] = []
    for direction in _DIRECTIONS:
        rows = irc.rows.get(direction) or []
        if not rows:
            short.append(f"{direction} printed no points")
            continue
        descent = (top - min(row.energy for row in rows)) * EH_TO_KJ_PER_MOL
        if descent < IRC_SHORT_KJ:
            short.append(f"{direction} descended {descent:.1f} kJ/mol "
                         f"in {len(rows)} points")
    if short:
        flags.append({"code": "irc_short", "message": "IRC " + "; ".join(short)})
    return flags


def irc_stalled(out: Path, ts_energy: float | None) -> bool:
    """Whether the IRC output `out` hit MaxIter or left a direction short of
    `IRC_SHORT_KJ` below the TS: what `irc_not_converged` and `irc_short`
    flag, which the route answers with one retry at tight thresholds."""
    return bool(_irc_flags(Path(out), ts_energy))


def _optts_flags(out: Path) -> list[dict]:
    state = _parsed(out)
    if state is None or not state.opt_converged or not state.opt_converged_reason:
        return []
    return [{"code": "ts_relaxed",
             "message": "OptTS converged on ORCA's relaxed rule: "
                        f"{state.opt_converged_reason}"}]


def saddle_quality(tree: Path | str, record: dict) -> list[dict]:
    """The quality flags of one saddle record, read from its full OptTS
    (`job`) and the IRC beside it; [] when neither output is there."""
    job = record.get("job")
    if not job:
        return []
    full = Path(tree) / job
    energy = record.get("energy_eh")
    ts_energy = float(energy) if isinstance(energy, (int, float)) else None
    flags = _irc_flags(full.parent / "irc" / "job.out", ts_energy)
    flags.extend(_optts_flags(full / "job.out"))
    return sorted(flags, key=lambda flag: QUALITY_CODES.index(flag["code"]))
