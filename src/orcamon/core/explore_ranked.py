"""The ranked saddles: one projection of a route's kept saddles, and the
`ts/` folder that shows it as a filesystem view (ADR 0061).

The projection ranks the verified First-step saddles once per scan by their
stored `E(TS) - reference` height, and sorts every other saddle into the
array that names why it has no rank. It is pure: it reads the classified
entries it is given, so `--status` and the table writer build the same
document from the same records. The view is that document as `ts/index.json`
beside one relative symlink `ts/<N>` per ranked saddle, to the stable scan
folder `../scans/<scan>`; a scan folder is never renamed or written.
"""
from __future__ import annotations

import json
import math
import os
import re
import stat
from pathlib import Path

from .explore_shared import ExploreError

INDEX_SCHEMA = 1
VIEW_DIR = "ts"
INDEX_FILE = "index.json"
# The one name a half-written index has: a crash leaves it, a rebuild removes
# it, and no other file in `ts/` is ever removed as a leftover.
TEMP_FILE = ".index.json.partial"

# The arrays of saddles that carry no rank, in the order the index lists them,
# and the class each takes its saddles from. A saddle is in the first array
# its record qualifies for, as `classify` orders them.
EXCLUDED = (("later_step", "later"), ("not_connected", "not connected"),
            ("unverified", "unverified"), ("h_atom_lost", "h_atom_lost"),
            ("no_change", "no_change"), ("no_height", "no_height"))

_NUMBER = re.compile(r"[1-9][0-9]*")
_TARGET = re.compile(r"\.\./scans/[^/]+")


class RankError(ExploreError):
    """A saddle record the ranked view cannot place, or a `ts/` folder that is
    not this view's: named, so the person can fix it, never a dropped row."""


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
    index prints. The barrier is the one the table shows, read from the IRC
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
    """The rank order: stored height, then the barrier the table shows, then
    the TS energy, each with a finite number before a null, then the scan
    name. Full precision, no rounding; zero and negative values are values."""
    key: list = []
    for field in ("height_kj", "barrier_kj", "energy_eh"):
        value = _finite(item[field])
        key += [value is None, 0.0 if value is None else value]
    return (*key, item["scan"])


def project(items: list) -> dict:
    """The index document of classified `entries`: the First-step saddles with
    a finite height ranked in `ranked` with their `ts` number from 1, every
    other saddle in the array its class names, each array by scan name."""
    items = _once_per_scan(items)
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
    ranked.sort(key=_order)
    index: dict = {"schema": INDEX_SCHEMA,
                   "ranked": [{**_row(item), "ts": number}
                              for number, item in enumerate(ranked, 1)]}
    for name, _kind in EXCLUDED:
        index[name] = [_row(item) for item in
                       sorted(rest[name], key=lambda item: item["scan"])]
    return index


# --------------------------------------------------------------------------
# The view: ts/index.json and ts/<N> -> ../scans/<scan>
# --------------------------------------------------------------------------
def _refuse(name: str, why: str) -> RankError:
    return RankError(f"{VIEW_DIR}/{name}: {why}; the ranked view does not touch "
                     "what it did not write, so move it away or remove it")


def _managed_links(ts: Path) -> dict:
    """The rank links `ts/` holds, `{number: target}`, after validating that
    everything in it is the view's own: `index.json` of a supported schema as a
    regular file, a half-written index under the managed name, and numeric
    links whose target is the generated `../scans/<scan>`. Anything else
    raises with its name, and nothing has been changed."""
    try:
        status = os.lstat(ts)
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise _refuse("", f"cannot be read ({exc.strerror})") from None
    if not stat.S_ISDIR(status.st_mode):
        raise _refuse("", "is not a plain directory")
    links: dict = {}
    with os.scandir(ts) as found:
        for item in sorted(found, key=lambda one: one.name):
            link = _validate_entry(item)
            if link is not None:
                links[item.name] = link
    return links


def _validate_entry(item: os.DirEntry) -> str | None:
    """One entry of `ts/`: its target when it is a rank link, None for the
    index and its managed temporary name; anything else raises."""
    if item.name == INDEX_FILE:
        _validate_index(Path(item.path), item)
    elif item.name == TEMP_FILE:
        if not item.is_file(follow_symlinks=False):
            raise _refuse(item.name, "is not a plain file")
    elif _NUMBER.fullmatch(item.name):
        if not item.is_symlink():
            raise _refuse(item.name, "is a real file or directory, not a rank "
                          "link")
        target = os.readlink(item.path)
        if not _TARGET.fullmatch(target):
            raise _refuse(item.name, f"links to {target}, not to a scan "
                          "folder as the view writes it")
        return target
    else:
        raise _refuse(item.name, "is not a file of the ranked view")
    return None


def _validate_index(path: Path, item: os.DirEntry) -> None:
    if not item.is_file(follow_symlinks=False):
        raise _refuse(INDEX_FILE, "is not a plain file")
    try:
        document = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise _refuse(INDEX_FILE, f"cannot be read as an index ({exc})") from None
    if not isinstance(document, dict) or document.get("schema") != INDEX_SCHEMA:
        raise _refuse(INDEX_FILE, "is not an index of schema "
                      f"{INDEX_SCHEMA}")


def _invalidate(ts: Path) -> None:
    """Remove the index, and a half-written one, before any link changes: a
    present index then always describes a completed generation."""
    for name in (INDEX_FILE, TEMP_FILE):
        try:
            os.unlink(ts / name)
        except FileNotFoundError:
            pass


def _remove_stale(ts: Path, held: dict, wanted: dict) -> None:
    """Remove each managed link the new generation does not want as it is."""
    for number, target in held.items():
        if wanted.get(number) != target:
            os.unlink(ts / number)


def _create_links(ts: Path, held: dict, wanted: dict) -> None:
    for number, target in wanted.items():
        if held.get(number) != target:
            os.symlink(target, ts / number)


def _install(ts: Path, index: dict) -> None:
    """Write the index under its managed temporary name and rename it into
    place, so no reader sees half of it."""
    temp = ts / TEMP_FILE
    temp.write_text(json.dumps(index, indent=1, allow_nan=False) + "\n")
    os.replace(temp, ts / INDEX_FILE)


def rebuild_view(folder: Path | str, index: dict) -> None:
    """Make `folder/ts/` show `index`. Everything is validated first; then the
    old index is removed, the stale links are removed, the new ones made and
    the complete index installed last. During a rebuild there may be no index;
    a present one describes a completed generation. A write that fails raises
    `RankError` naming the folder, and the next rebuild repairs the partial
    output the view itself made, and only that."""
    ts = Path(folder) / VIEW_DIR
    held = _managed_links(ts)
    wanted = {str(row["ts"]): f"../scans/{row['scan']}"
              for row in index["ranked"]}
    try:
        ts.mkdir(exist_ok=True)
        _invalidate(ts)
        _remove_stale(ts, held, wanted)
        _create_links(ts, held, wanted)
        _install(ts, index)
    except OSError as exc:
        raise RankError(f"{VIEW_DIR}/: the ranked view could not be written "
                        f"({exc.strerror or exc}): {exc.filename or ts}") from None
