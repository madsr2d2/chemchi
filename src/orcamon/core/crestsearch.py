"""Whether a finished conformer search is the one a plan would derive now.

A CREST search carries no record of its own: what it is can only be read from
its own inputs -- `job.toml` (runtype, both levels, the `[dynamics]` active
level, the quick-mode flag and any constraints file), `job.xyz` (the geometry
CREST was given) and the first `Version` line of `job.out`. This module turns
that folder into an identity, builds the identity a plan would derive now, and
compares the two. It is pure: no process starts and nothing is written.

The comparison is the one decision the plan makes about a search. `compare`
answers `reuse` or `refuse` with the one field that differs and both values;
`recorded` answers `None` and the missing or unreadable file when the search
cannot be verified. Threads, focus and the job's own comment line are never
part of the identity, so moving the folder or changing machine keeps matching;
the CREST version is reported (`version`) and never compared.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path

from . import cresttoml
from .geometry import read_xyz_frames

# What `chain.DeriveCrest` derives: its defaults are these constants, so the
# identity a plan compares against cannot drift from the line it prints.
RUNTYPE = "imtd-gc"
OPT_METHOD = "gfn2"
DYNAMICS_METHOD = "gfnff"
QUICK = "--quick"
ACTIVE = (2,)
TOLERANCE = 0.001

CONSENT_FILE = "consent.json"
CONSENT_SCHEMA = 1


@dataclass(frozen=True)
class Decision:
    """The comparison's answer: `reuse`, or `refuse` naming the field and the
    recorded and current values."""
    kind: str
    field: str = ""
    recorded: str = ""
    current: str = ""


def expected(elements: list, atoms: list, charge: int, mult: int, solvent: str | None,  # noqa: PLR0913
             runtype: str = RUNTYPE, method: str = OPT_METHOD,
             dynamics_method: str = DYNAMICS_METHOD, quick: str | None = QUICK,
             active: set | tuple = ACTIVE,
             constraints: str | None = None) -> dict:
    """The identity a plan would derive now from `elements` and `atoms` (each
    an `(x, y, z)` triple) at the given charge, multiplicity and solvent.

    Both levels carry the same charge, multiplicity and solvent, as
    `derive --crest --md-method` writes them; the second is the dynamics
    level and `[dynamics] active = [2]` names it. Coordinates are kept as
    given: `compare` holds them to `TOLERANCE`, and only `digest` rounds."""
    return {
        "elements": [str(element) for element in elements],
        "atoms": [[float(value) for value in atom] for atom in atoms],
        "runtype": str(runtype).lower(),
        "levels": [
            {"method": str(method).lower(), "charge": int(charge),
             "multiplicity": int(mult), "solvent": solvent},
            {"method": str(dynamics_method).lower(), "charge": int(charge),
             "multiplicity": int(mult), "solvent": solvent},
        ],
        "active": list(active) if active is not None else None,
        "quick": quick,
        "constraints": constraints,
    }


def _level(doc: dict, number: int) -> dict:
    """`number`'s level as identity holds it, or {} when the file has none."""
    levels = cresttoml.levels(doc)
    if number >= len(levels):
        return {}
    level = levels[number]
    solvent = None
    for key in ("alpb", "gbsa"):
        if key in level and isinstance(level[key], str):
            solvent = level[key]
            break
    charge = level.get("chrg", level.get("charge"))
    uhf = level.get("uhf")
    return {
        "method": str(level.get("method", "")).lower() or None,
        "charge": int(charge) if isinstance(charge, int) else 0,
        "multiplicity": uhf + 1 if isinstance(uhf, int) else 1,
        "solvent": solvent,
    }


def recorded(folder: Path) -> tuple[dict | None, str | None]:
    """The identity a search folder's own files state, or `(None, reason)`
    when it cannot be verified: a missing or unreadable `job.toml` or
    `job.xyz`, or a TOML that does not read `job.xyz`."""
    folder = Path(folder)
    toml_path = folder / "job.toml"
    if not toml_path.is_file():
        return None, "job.toml is missing"
    try:
        text = toml_path.read_text(errors="replace")
    except OSError:
        return None, "job.toml cannot be read"
    doc = cresttoml.parse(text)
    if doc is None:
        return None, "job.toml cannot be read"
    if doc.get("input") != "job.xyz":
        return None, "job.toml does not read job.xyz"
    flags, problem = cresttoml.flags(text)
    if problem:
        return None, "job.toml's quick-mode flag cannot be read"
    xyz_path = folder / "job.xyz"
    if not xyz_path.is_file():
        return None, "job.xyz is missing"
    frames = read_xyz_frames(xyz_path)
    if not frames:
        return None, "job.xyz cannot be read"
    atoms = frames[0][1]
    if not atoms:
        return None, "job.xyz cannot be read"
    dynamics = doc.get("dynamics")
    active = dynamics.get("active") if isinstance(dynamics, dict) else None
    constraints = doc.get("constraints")
    levels = [cresttoml.levels(doc)[number] if number < len(cresttoml.levels(doc))
              else None for number in range(2)]
    identity = {
        "elements": [atom[0] for atom in atoms],
        "atoms": [[float(atom[index]) for index in (1, 2, 3)]
                  for atom in atoms],
        "runtype": cresttoml.runtype(doc),
        "levels": [identity_level(level) for level in levels],
        "active": list(active) if isinstance(active, list) else active,
        "quick": flags[0] if flags else None,
        "constraints": constraints if isinstance(constraints, str) else None,
    }
    return identity, None


def identity_level(level: dict | None) -> dict:
    """One parsed level as identity holds it; a missing level reads as an
    empty one, so a search with one level is refused for its dynamics level."""
    if not isinstance(level, dict):
        return {"method": None, "charge": 0, "multiplicity": 1, "solvent": None}
    return _level({"calculation": {"level": [level]}}, 0)


def digest(identity: dict) -> str:
    """The SHA-256 over the identity's canonical JSON: no path is in it, so a
    copied folder keeps matching (story 19). Coordinates are rounded to
    0.001 A here, and only here, so the digest is stable while `compare` holds
    the true values to the tolerance."""
    rounded = {**identity,
               "atoms": [[round(float(value), 3) for value in atom]
                         for atom in identity.get("atoms") or []]}
    text = json.dumps(rounded, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _value(value) -> str:
    if value is None:
        return "none"
    if isinstance(value, list):
        return "[" + ", ".join(str(item) for item in value) + "]"
    return str(value)


def _coordinate(atom) -> str:
    return "(" + ", ".join(f"{float(value):.3f}" for value in atom) + ")"


def compare(recorded_identity: dict, wanted: dict) -> Decision:  # noqa: C901, PLR0912
    """The one decision: `reuse` when the search's identity is the one the
    plan would derive now, else `refuse` naming the first field that differs
    and both values. A coordinate within `TOLERANCE` of the wanted one is the
    same coordinate."""
    recorded_elements = recorded_identity.get("elements") or []
    wanted_elements = wanted["elements"]
    for index, (one, other) in enumerate(zip(recorded_elements,
                                             wanted_elements)):
        if one != other:
            return Decision("refuse", "element order",
                            f"element {index + 1} is {one}",
                            f"element {index + 1} is {other}")
    if len(recorded_elements) != len(wanted_elements):
        return Decision("refuse", "element order",
                        f"{len(recorded_elements)} atoms",
                        f"{len(wanted_elements)} atoms")
    recorded_atoms = recorded_identity.get("atoms") or []
    wanted_atoms = wanted["atoms"]
    if len(recorded_atoms) != len(wanted_atoms):
        return Decision("refuse", "coordinates",
                        f"{len(recorded_atoms)} atoms",
                        f"{len(wanted_atoms)} atoms")
    for index, (one, other) in enumerate(zip(recorded_atoms, wanted_atoms)):
        if any(abs(float(a) - float(b)) > TOLERANCE
               for a, b in zip(one, other)):
            return Decision("refuse", "coordinates",
                            f"atom {index + 1} at {_coordinate(one)}",
                            f"atom {index + 1} at {_coordinate(other)}")
    if recorded_identity.get("runtype") != wanted["runtype"]:
        return Decision("refuse", "runtype",
                        _value(recorded_identity.get("runtype")),
                        _value(wanted["runtype"]))
    recorded_levels = recorded_identity.get("levels") or []
    wanted_levels = wanted["levels"]
    if len(recorded_levels) < 1:
        return Decision("refuse", "optimisation level", "none",
                        _value(wanted_levels[0]["method"]))
    if len(recorded_levels) < 2:
        return Decision("refuse", "dynamics level", "none",
                        _value(wanted_levels[1]["method"]))
    if len(recorded_levels) > 2:
        return Decision("refuse", "levels", f"{len(recorded_levels)} levels",
                        f"{len(wanted_levels)} levels")
    for position, field in ((0, "optimisation level"), (1, "dynamics level")):
        one, other = recorded_levels[position], wanted_levels[position]
        if one.get("method") != other["method"]:
            return Decision("refuse", field, _value(one.get("method")),
                            _value(other["method"]))
    for position, field in ((0, "charge"), (1, "charge")):
        one, other = recorded_levels[position], wanted_levels[position]
        if one.get("charge") != other["charge"]:
            return Decision("refuse", field, _value(one.get("charge")),
                            _value(other["charge"]))
    for position in (0, 1):
        one, other = recorded_levels[position], wanted_levels[position]
        if one.get("multiplicity") != other["multiplicity"]:
            return Decision("refuse", "multiplicity",
                            _value(one.get("multiplicity")),
                            _value(other["multiplicity"]))
    for position in (0, 1):
        one, other = recorded_levels[position], wanted_levels[position]
        if one.get("solvent") != other["solvent"]:
            return Decision("refuse", "solvent", _value(one.get("solvent")),
                            _value(other["solvent"]))
    if list(recorded_identity.get("active") or []) != list(wanted["active"] or []):
        return Decision("refuse", "dynamics level",
                        _value(recorded_identity.get("active")),
                        _value(wanted["active"]))
    if recorded_identity.get("quick") != wanted["quick"]:
        return Decision("refuse", "quick mode",
                        _value(recorded_identity.get("quick")),
                        _value(wanted["quick"]))
    if recorded_identity.get("constraints") != wanted["constraints"]:
        return Decision("refuse", "constraints file",
                        _value(recorded_identity.get("constraints")),
                        _value(wanted["constraints"]))
    return Decision("reuse")


def version(folder: Path) -> str | None:
    """The first `Version …` line of a search's `job.out`, or None. It is
    reported in the reuse and status lines and never compared."""
    try:
        text = (Path(folder) / "job.out").read_text(errors="replace")
    except OSError:
        return None
    found = re.search(r"^\s*Version\s+(\S+)", text, re.MULTILINE)
    return found.group(1) if found else None


def accepted_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def consent_path(tree: Path | str) -> Path:
    return Path(tree) / "crest" / CONSENT_FILE


def read_consent(tree: Path | str) -> dict:
    """The folder's `crest/consent.json` as a dict, or {} when it holds none
    or cannot be read."""
    try:
        document = json.loads(consent_path(tree).read_text())
    except (OSError, ValueError):
        return {}
    return document if isinstance(document, dict) else {}


def consent_matches(tree: Path | str, name: str, identity_digest: str) -> bool:
    """Whether `name`'s recorded consent is for this identity."""
    entry = read_consent(tree).get(name)
    return (isinstance(entry, dict)
            and entry.get("digest") == identity_digest)


def write_consent(tree: Path | str, name: str, identity_digest: str) -> None:
    """Record `name`'s consent for this identity, keeping every other entry."""
    path = consent_path(tree)
    path.parent.mkdir(parents=True, exist_ok=True)
    document = read_consent(tree)
    document[name] = {"digest": identity_digest, "accepted": accepted_now()}
    path.write_text(json.dumps(document, indent=1) + "\n")
