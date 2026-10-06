"""A CREST job read off CREST's own TOML input file.

A CREST job is CREST's own TOML input file: the coordinate file, the runtype,
the threads and, per `[[calculation.level]]`, the method, charge,
multiplicity and solvent. CREST copies that file into its own log, so the
same reader works on the echoed copy there once a run has a log (D6, D11).
This module turns the document into the `JobInput` the summary, `show` and
the flags already use; where the file lives and how it is found belong to
`commandjob` and `discovery`.
"""
from __future__ import annotations

import tomllib
from pathlib import Path

from .orca_input import JobInput

# Every runtype name CREST's own parser accepts, mapped to the label orcamon
# shows. Aliases share a label; an unmapped name is shown as written.
RUNTYPE_LABELS = {
    "none": "None",
    "playground": "Test",
    "test": "Test",
    "singlepoint": "SP",
    "sp": "SP",
    "numgrad": "Gradient",
    "ancopt": "Opt",
    "optimize": "Opt",
    "ohess": "Opt",
    "ancopt_ensemble": "Ensemble opt",
    "optimize_ensemble": "Ensemble opt",
    "mdopt": "Ensemble opt",
    "screen_ensemble": "Ensemble screen",
    "screen": "Ensemble screen",
    "ensemble_singlepoints": "Ensemble SP",
    "ensemblesp": "Ensemble SP",
    "mdsp": "Ensemble SP",
    "md": "MD",
    "mtd": "MD",
    "metadynamics": "MD",
    "dynamics": "MD",
    "scan": "Scan",
    "search_1": "Search",
    "mecp": "MECP",
    "mecp_search": "MECP",
    "imtd-gc": "Conformers",
    "nci-mtd": "NCI",
    "nci": "NCI",
    "entropy": "Entropy",
    "imtd-smtd": "Entropy",
    "numhess": "Freq",
    "numerical hessian": "Freq",
    "rigidconf": "Rigid conformers",
    "protonate": "Protonate",
    "deprotonate": "Deprotonate",
    "tautomerize": "Tautomerize",
}

# CREST runs iMTD-GC when the TOML names no runtype.
DEFAULT_RUNTYPE = "imtd-gc"

# The runtypes `derive --crest` writes (D8): CREST's own methods, plus the
# optimization that replaced orcamon's xtb jobs.
RUNTYPES_WRITTEN = (
    "imtd-gc", "nci-mtd", "entropy", "protonate", "deprotonate",
    "tautomerize", "ancopt", "dynamics",
)
# The runtypes that take a `$metadyn` block with `--hold` (D10).
MTD_RUNTYPES = ("imtd-gc", "nci-mtd", "entropy")

METHOD_NAMES = {
    "gfn2": "GFN2-xTB", "gfn1": "GFN1-xTB", "gfn0": "GFN0-xTB", "gfnff": "GFN-FF",
}
SOLVENT_NAMES = {"alpb": "ALPB", "gbsa": "GBSA"}

# The file a runtype's structures land in, keyed by the label orcamon shows.
ENSEMBLE_FILES = {
    "Conformers": "crest_conformers.xyz",
    "NCI": "crest_conformers.xyz",
    "Entropy": "crest_conformers.xyz",
    "Protonate": "protonated.xyz",
    "Deprotonate": "deprotonated.xyz",
    "Tautomerize": "tautomers.xyz",
}

# A CREST TOML is small; anything larger is not probed.
PROBE_BYTES = 64 * 1024


def parse(text: str) -> dict | None:
    """The TOML document a CREST job file holds, or None when it is not one.

    A job file needs a string `input` and either a `runtype` or a
    `calculation` table; anything else -- a `pyproject.toml`, a file with no
    runtype at all, invalid TOML -- is not a job."""
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None
    if not isinstance(doc.get("input"), str):
        return None
    if "runtype" not in doc and "calculation" not in doc:
        return None
    return doc


def read(path: Path) -> dict | None:
    """`parse` of a file's text, or None when it is missing, unreadable or
    larger than `PROBE_BYTES`."""
    try:
        if path.stat().st_size > PROBE_BYTES:
            return None
        text = path.read_text(errors="replace")
    except OSError:
        return None
    return parse(text)


def levels(doc: dict) -> list[dict]:
    """The `[[calculation.level]]` tables, or [] when there are none."""
    calculation = doc.get("calculation")
    level = calculation.get("level") if isinstance(calculation, dict) else None
    if isinstance(level, list) and all(isinstance(item, dict) for item in level):
        return level
    return []


def runtype(doc: dict) -> str:
    """The document's runtype, lower-cased, defaulting to iMTD-GC."""
    return str(doc.get("runtype", DEFAULT_RUNTYPE)).lower()


def toml_input(doc: dict, log_charge: int | None = None) -> JobInput:
    """The `JobInput` a CREST TOML describes (D6).

    The method, solvent, charge and multiplicity come from the first
    `[[calculation.level]]`; a level-less file runs CREST's default, GFN2-xTB.
    `log_charge` fills in the charge only when the TOML does not name one."""
    tables = levels(doc)

    names = []
    for level in tables:
        method = level.get("method")
        if method is None:
            continue
        method = str(method)
        names.append(METHOD_NAMES.get(method.lower(), method))
    keywords = names or ["GFN2-xTB"]

    solvent = next(((key, level[key]) for level in tables
                    for key in ("alpb", "gbsa") if key in level), None)
    if solvent is not None:
        keywords.append(f"{SOLVENT_NAMES[solvent[0]]}({solvent[1]})")

    first = tables[0] if tables else {}
    charge = first.get("chrg", first.get("charge"))
    if not isinstance(charge, int):
        charge = log_charge if isinstance(log_charge, int) else 0

    uhf = first.get("uhf")
    threads = doc.get("threads")
    return JobInput(
        keywords=keywords,
        run_types=[RUNTYPE_LABELS.get(runtype(doc), runtype(doc))],
        charge=charge,
        mult=uhf + 1 if isinstance(uhf, int) else 1,
        nprocs=threads if isinstance(threads, int) else None,
        coords_file=doc["input"],
    )
