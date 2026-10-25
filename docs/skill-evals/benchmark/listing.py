"""Reading and listing the benchmark's reaction set.

The set is converted once from TS-tools' `data/reactions_am.txt` by
`convert.py`; this module reads the converted file with the standard library
alone, as the rest of the runner does.
"""
from __future__ import annotations

import json
from pathlib import Path

# The set `convert.py` writes, beside it.
SET_FILE = Path(__file__).with_name("reactions.json")

IN_SCOPE = "in"
OUT_OF_SCOPE = "out"


class SetError(Exception):
    """The set file is not one the converter writes."""


def load_set(path=None) -> dict:
    """The set, from `path` (a `--set` test file) or the committed one."""
    where = Path(path) if path else SET_FILE
    try:
        document = json.loads(where.read_text())
    except OSError as exc:
        raise SetError(f"cannot read the set {where}: {exc}") from None
    except ValueError as exc:
        raise SetError(f"{where} is not JSON: {exc}") from None
    if not isinstance(document, dict) or not isinstance(document.get("entries"), list):
        raise SetError(f"{where} holds no entries list")
    for entry in document["entries"]:
        for key in ("id", "scope", "smiles", "pair_key", "charge", "multiplicity",
                    "atoms", "bonds", "forming_bonds"):
            if key not in entry:
                raise SetError(f"{where}: entry {entry.get('id', '?')} has no {key!r}")
    return document


def bond_counts(entry: dict) -> tuple:
    """(formed, broken) among the entry's reference bonds."""
    formed = sum(1 for bond in entry["bonds"] if bond["state"] == "formed")
    broken = sum(1 for bond in entry["bonds"] if bond["state"] == "broken")
    return formed, broken


def in_scope(entry: dict) -> bool:
    return entry["scope"] == IN_SCOPE


def pair_keys(document: dict) -> list:
    """The distinct reactant pairs of the in-scope entries, in first-seen
    order."""
    seen = []
    for entry in document["entries"]:
        if in_scope(entry) and entry["pair_key"] not in seen:
            seen.append(entry["pair_key"])
    return seen


def summary(document: dict) -> dict:
    entries = document["entries"]
    inside = sum(1 for entry in entries if in_scope(entry))
    return {
        "entries": len(entries),
        "in_scope": inside,
        "out_of_scope": len(entries) - inside,
        "reactant_pairs": len(pair_keys(document)),
    }


def listed(document: dict) -> dict:
    """The listing's JSON: the summary, the provenance, and every entry with
    its formed and broken bond counts beside the reference graph."""
    out = []
    for entry in document["entries"]:
        formed, broken = bond_counts(entry)
        out.append({**entry, "formed": formed, "broken": broken})
    return {
        "summary": summary(document),
        "source": document.get("source"),
        "notice": document.get("notice"),
        "entries": out,
    }


def render_text(document: dict) -> str:
    counts = summary(document)
    lines = [f"{counts['entries']} entries: {counts['in_scope']} in scope, "
             f"{counts['out_of_scope']} out of scope; "
             f"{counts['reactant_pairs']} reactant pairs"]
    for entry in document["entries"]:
        formed, broken = bond_counts(entry)
        scope = "in " if in_scope(entry) else f"out ({entry['reason']})"
        lines.append(f"{entry['id']:<6}{scope:<28}formed {formed}  broken {broken}  "
                     f"{entry['pair_key']}")
    return "\n".join(lines)
