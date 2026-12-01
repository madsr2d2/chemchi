"""The ranked saddles: one projection of a route's kept saddles.

The projection ranks the verified First-step saddles once per grid by their
`E(TS) - reference` height and sorts every other saddle into the array that
names why it has no rank. Every saddle, ranked or not, takes one provisional
`ts-NN` number from 0 in one order by height above the step's reference, the
numbers a prune names its folders by. It is pure: it reads the classified
entries it is given, so `pot status` and the species summary build the same
document from the same records. Nothing writes it to disk.
"""
from __future__ import annotations

import math

from .pot_shared import PotStepError

# The arrays of saddles that carry no rank, in the order the index lists them,
# and the class each takes its saddles from. A saddle is in the first array
# its record qualifies for, as `classify` orders them.
EXCLUDED = (("later_step", "later"), ("not_connected", "not connected"),
            ("unverified", "unverified"), ("h_atom_lost", "h_atom_lost"),
            ("no_change", "no_change"), ("no_height", "no_height"))


def ts_name(number: int) -> str:
    """A ranked saddle's name from its 0-based number: `ts-00`, `ts-01`. A
    pruned step names each kept saddle's folder the same way."""
    return f"ts-{number:02d}"


class RankError(PotStepError):
    """A saddle record the ranking cannot place: named, so the person can fix
    it, never a dropped row."""


def _finite(value) -> float | None:
    """The number as a float when it is one and finite, else None: a
    nonfinite value is a null in the index and never wins a rank."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def classify(record: dict, marks: dict, state: str | None) -> str:
    """The class of one saddle: `unverified` (not verified, or no recorded
    reaction or IRC ends), `h_atom_lost`, `no_change`, then its connection
    state, `first`, `later` or `not connected`. A verified record that names
    its IRC ends but whose ends cannot be read is an error, never a class:
    a row is not dropped for a file that went missing."""
    scan = record.get("scan")
    ends = record.get("ends") or {}
    if (not record.get("verified") or record.get("reaction") is None
            or not ends.get("rc") or not ends.get("pc")):
        return "unverified"
    if marks.get("reaction") is None:
        raise RankError(f"scan {scan}: the saddle is verified but its IRC ends "
                        f"{ends['rc']} and {ends['pc']} cannot be read")
    if marks.get("h_atom_lost"):
        return "h_atom_lost"
    if marks.get("no_change"):
        return "no_change"
    return state if state in ("first", "later") else "not connected"


def entry(record: dict, marks: dict, state: str | None) -> dict:
    """One saddle as the projection takes it: its class and the fields the
    index prints. The barrier is the IRC-local one status prints, read from the IRC
    end the partners are at, and the height is the record's own."""
    return {
        "scan": record.get("scan"),
        "class": classify(record, marks, state),
        "height_kj": record.get("height_kj"),
        "barrier_kj": marks.get("barrier_kj", record.get("barrier_kj")),
        "energy_eh": record.get("energy_eh"),
        "candidate": record.get("candidate"),
        "verified": bool(record.get("verified")),
        "job": record.get("job"),
        "flags": list(record.get("flags") or []),
    }


def entries(records: list, marks: dict, states: dict) -> list:
    """`entry` of every record, by its scan's marks and connection state."""
    return [entry(record, marks.get(record.get("scan")) or {},
                  states.get(record.get("scan"))) for record in records]


def _row(item: dict) -> dict:
    return {"scan": item["scan"], "height_kj": _finite(item["height_kj"]),
            "barrier_kj": _finite(item["barrier_kj"]),
            "candidate": item["candidate"], "verified": item["verified"],
            "job": item["job"]}


# The classes whose height is not one above the step's reference: their start
# is not the separated partners, so their IRC barrier is their only barrier.
_NO_REFERENCE_HEIGHT = ("later", "not connected")


def _once_per_scan(items: list) -> list:
    """The items with a repeated scan kept once. Two different items for one
    scan are a data error, not an order-dependent choice."""
    seen: dict = {}
    for item in items:
        held = seen.setdefault(item["scan"], item)
        if held != item:
            raise RankError(f"scan {item['scan']}: two saddle records disagree "
                            "about it, so no rank can be chosen")
    return list(seen.values())


def _order(item: dict) -> tuple:
    """The number order: the height above the step's reference, then the
    IRC-local barrier status prints, then the TS energy, each with a finite
    number before a null, then the scan name. A saddle with no such height (a
    Later step, a Not connected saddle, a null height) comes after every one
    with a height, by the same barrier, energy and name. Full precision, no
    rounding; zero and negative values are values."""
    key: list = []
    for field in ("height_kj", "barrier_kj", "energy_eh"):
        value = (None if field == "height_kj"
                 and item["class"] in _NO_REFERENCE_HEIGHT
                 else _finite(item[field]))
        key += [value is None, 0.0 if value is None else value]
    return (*key, item["scan"])


def project(items: list) -> dict:
    """The index document of classified `entries`: the First-step saddles with
    a finite height in `ranked`, every other saddle in the array its class
    names, each row with its quality flags and its provisional `ts` number
    from 0 in `_order`, each array in number order."""
    items = sorted(_once_per_scan(items), key=_order)
    numbers = {item["scan"]: number for number, item in enumerate(items)}
    ranked: list = []
    rest: dict = {name: [] for name, _class in EXCLUDED}
    for item in items:
        if item["class"] == "first":
            if _finite(item["height_kj"]) is None:
                rest["no_height"].append(item)
            else:
                ranked.append(item)
            continue
        rest[next(name for name, kind in EXCLUDED
                  if kind == item["class"])].append(item)
    index: dict = {"ranked": [_numbered(item, numbers) for item in ranked]}
    for name, _kind in EXCLUDED:
        index[name] = [_numbered(item, numbers) for item in rest[name]]
    return index


def _numbered(item: dict, numbers: dict) -> dict:
    return {**_row(item), "ts": numbers[item["scan"]],
            "flags": list(item.get("flags") or [])}
