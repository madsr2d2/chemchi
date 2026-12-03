"""Quality flags on a verified saddle: what its IRC and its full OptTS say
beyond the verified/unverified verdict.

A saddle is verified once its two IRC ends minimise to different species,
and that verdict stays as it is. The route's IRC stops at a step cap, as its
ends are minimised anyway; one that barely moved off the TS before its ends
were handed to xtb runs once more at tight thresholds before the verdict.
The flags read the IRC that stands: a retry that is still short, or that
ran out of cycles before a minimum, says so. The OptTS can also have
converged on ORCA's relaxed rule. Each such fact is a flag carried on the
reaction edge, so `pot frontier` and `pot species` show it on the species it
leads to.
"""
from __future__ import annotations

import re
from pathlib import Path

from .pot_records import grid_files, grid_folder
from .units import EH_TO_KJ_PER_MOL

# Flag codes, in the order they are reported; part of the JSON contract.
QUALITY_CODES = ("irc_not_converged", "irc_short", "ts_relaxed")

# A direction whose path descends less than this below the TS (about
# 1 kcal/mol) left the saddle region only by the xtb minimisation of its end,
# so the IRC itself does not show which minima the TS joins.
IRC_SHORT_KJ = 4.0

_DIRECTIONS = ("forward", "backward")
_DIRECTION_RE = re.compile(r"^\s*Direction\s+(Forward|Backward|Both)\b",
                           re.IGNORECASE | re.MULTILINE)


def irc_directions(inp: Path) -> tuple[str, ...]:
    """The IRC directions requested by `inp`, or both when absent/unreadable."""
    try:
        text = Path(inp).read_text(errors="replace")
    except OSError:
        return _DIRECTIONS
    match = _DIRECTION_RE.search(text)
    if not match:
        return _DIRECTIONS
    kind = match.group(1).lower()
    if kind == "forward":
        return ("forward",)
    if kind == "backward":
        return ("backward",)
    return _DIRECTIONS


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


def _top_energy(irc, ts_energy: float | None) -> float | None:
    energies = [row.energy for rows in irc.rows.values() for row in rows]
    if ts_energy is not None:
        energies.append(ts_energy)
    return max(energies) if energies else None


def _direction_short(irc, direction: str, top: float) -> str | None:
    """One direction's short-IRC reason, or None when it descended at least
    IRC_SHORT_KJ below `top`."""
    rows = irc.rows.get(direction) or []
    if not rows:
        return f"{direction} printed no points"
    descent = (top - min(row.energy for row in rows)) * EH_TO_KJ_PER_MOL
    if descent < IRC_SHORT_KJ:
        return f"{direction} descended {descent:.1f} kJ/mol in {len(rows)} points"
    return None


def _short_map(irc, ts_energy: float | None,
               requested: tuple[str, ...] = _DIRECTIONS,
               prev_irc=None) -> dict[str, str]:
    """Each direction that printed no points or descended less than
    IRC_SHORT_KJ below the TS, mapped to its description. A single-direction
    retry checks its own direction in `irc` and the kept direction in
    `prev_irc`."""
    top = _top_energy(irc, ts_energy)
    prev_top = _top_energy(prev_irc, ts_energy) if prev_irc is not None else None
    if top is None and prev_top is None:
        return {}
    short: dict[str, str] = {}
    for direction in _DIRECTIONS:
        if direction in requested or prev_irc is None:
            if top is None:
                continue
            reason = _direction_short(irc, direction, top)
        else:
            if prev_top is None:
                continue
            reason = _direction_short(prev_irc, direction, prev_top)
        if reason is not None:
            short[direction] = reason
    return short


def _irc_flags(out: Path, ts_energy: float | None, retried: bool,
               prev_out: Path | None = None) -> list[dict]:
    """The flags of the IRC that stands in `out`. Its step cap is the
    route's design, so MaxIter is a fault only on a tight retry (`retried`)
    whose direction is still short of IRC_SHORT_KJ."""
    state = _parsed(out)
    if state is None:
        return []
    irc = state.irc
    prev_state = _parsed(prev_out) if retried and prev_out is not None else None
    requested = irc_directions(out.parent / "job.inp") if retried else _DIRECTIONS
    short_by_dir = _short_map(
        irc, ts_energy, requested=requested,
        prev_irc=prev_state.irc if prev_state is not None else None)
    flags: list[dict] = []
    stalled = [direction for direction in irc.maxiter
               if direction in short_by_dir]
    if retried and stalled:
        flags.append({"code": "irc_not_converged",
                      "message": f"IRC {' and '.join(stalled)} hit MaxIter "
                                 "on its tight retry before a minimum"})
    if short_by_dir:
        reasons = [short_by_dir[d] for d in _DIRECTIONS if d in short_by_dir]
        flags.append({"code": "irc_short", "message": "IRC " + "; ".join(reasons)})
    return flags


def short_irc_directions(out: Path, ts_energy: float | None) -> list[str]:
    """The directions of `out` that fell short of IRC_SHORT_KJ below the TS
    (or printed no points): what `irc_short` flags, and what the route answers
    with one retry at tight thresholds."""
    state = _parsed(Path(out))
    if state is None:
        return []
    short_by_dir = _short_map(state.irc, ts_energy)
    return [d for d in _DIRECTIONS if d in short_by_dir]


def irc_descended(out: Path, ts_energy: float | None,
                  directions: tuple[str, ...], threshold_kj: float) -> bool:
    """Whether every direction in `directions` has printed points in `out` and
    descended at least `threshold_kj` below the TS."""
    state = _parsed(Path(out))
    if state is None:
        return False
    irc = state.irc
    top = _top_energy(irc, ts_energy)
    if top is None:
        return False
    for direction in directions:
        rows = irc.rows.get(direction) or []
        if not rows:
            return False
        descent = (top - min(row.energy for row in rows)) * EH_TO_KJ_PER_MOL
        if descent < threshold_kj:
            return False
    return True


_XTB_KEYWORDS = frozenset({"xtb", "xtb2", "gfn2-xtb"})


def _is_gfn2_xtb(out: Path, state) -> bool:
    """Whether the ORCA job at `out` ran pure GFN2-xTB (not DFT or QM/XTB)."""
    from . import orca_input

    inp = out.with_suffix(".inp")
    if inp.is_file():
        parsed = orca_input.read_input(inp)
        if parsed is not None and parsed.keywords:
            lower = {k.lower() for k in parsed.keywords}
            return (bool(lower & _XTB_KEYWORDS)
                    and not any(k.startswith("qm/") for k in lower))
    return (state.orca.xtbexe_set is not None
            and state.orca.qm_atom_indices is None
            and state.orca.basis is None)


def _optts_flags(out: Path) -> list[dict]:
    state = _parsed(out)
    if state is None or not state.opt_converged or not state.opt_converged_reason:
        return []
    if (state.opt_converged_reason == "gradient overachieved"
            and _is_gfn2_xtb(out, state)):
        return []
    return [{"code": "ts_relaxed",
             "message": "OptTS converged on ORCA's relaxed rule: "
                        f"{state.opt_converged_reason}"}]


def saddle_quality(tree: Path | str, record: dict) -> list[dict]:
    """The quality flags of one saddle record, read from its full OptTS
    (`job`) and the IRC beside it; [] when neither output is there. A pruned
    step deleted the IRC's tight retry, so its saddles' flags are the ones
    the prune read and folded into the grid's record."""
    scan = record.get("scan")
    files = grid_files(grid_folder(tree, scan)) if scan else None
    if files is not None and isinstance(files.get("quality"), list):
        return list(files["quality"])
    job = record.get("job")
    if not job:
        return []
    full = Path(tree) / job
    energy = record.get("energy_eh")
    ts_energy = float(energy) if isinstance(energy, (int, float)) else None
    prev = full.parent / "irc-short"
    retried = prev.is_dir()
    flags = _irc_flags(full.parent / "irc" / "job.out", ts_energy,
                       retried=retried,
                       prev_out=prev / "job.out" if retried else None)
    flags.extend(_optts_flags(full / "job.out"))
    return sorted(flags, key=lambda flag: QUALITY_CODES.index(flag["code"]))
