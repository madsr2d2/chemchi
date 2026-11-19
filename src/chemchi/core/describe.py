"""The charge and multiplicity `chemchi describe` reads a structure at, and
the plain-data half of its reference comparison.

The resolver follows one priority order: an explicit flag, then the job's own
input (the total layer of a multilayer job), then a CREST runtype's inference
for a product point, then a refusal. A `.xyz` file has no job to ask, so its
charge must be a flag; nothing is silently read at charge 0.

The inference reads the CREST job's own runtype, never its folder name: a TOML
`runtype` or the command line's `--protonate`/`--deprotonate`/`--tautomerize`
flag. A tautomerize product keeps the input charge; a charged tautomerize run
gets a warning, because CREST 3.0.2 runs tautomerize at charge 0.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import logtext
from .errors import UsageError
from .geometry import ATOMIC_NUMBERS
from .job import Job
from .parser import Program

CHARGE_FLAG = "flag"
CHARGE_INPUT = "job input"
CHARGE_RUNTYPE = "inferred from runtype"

MULT_FLAG = "flag"
MULT_INPUT = "job input"
MULT_ASSUMED = "assumed"

# The runtypes whose product's charge the input charge moves, and the
# runtypes that keep it.
CREST_PROTOMERS = {"protonate": 1, "deprotonate": -1}
CREST_TAUTOMERIZE = "tautomerize"


def crest_runtype(job: Job | None) -> str | None:
    """The CREST runtype a job names, lower-cased, from its input or the
    command line its log echoes; None for a job that names none."""
    if job is None or job.state.program != Program.CREST:
        return None
    names = [str(name).lower() for name in (job.input.run_types if job.input else [])]
    for name in (*CREST_PROTOMERS, CREST_TAUTOMERIZE):
        if name in names:
            return name
    if job.state.command_line is not None:
        for token in logtext.tokens(job.state.command_line)[1:]:
            flag = logtext.flag_name(token)
            if flag is not None and flag in (*CREST_PROTOMERS, CREST_TAUTOMERIZE):
                return flag
    return None


def electron_count(atoms: list, charge: int) -> int:
    """The structure's electron count: every atom's atomic number less the
    charge. An element outside the periodic table is a `UsageError`, because
    the multiplicity cannot be assumed without its number."""
    total = -charge
    for index, atom in enumerate(atoms):
        number = ATOMIC_NUMBERS.get(atom[0])
        if number is None:
            raise UsageError(f"atom {index} {atom[0]!r} is not in the periodic "
                             "table: the multiplicity cannot be assumed; pass --mult")
        total += number
    return total


@dataclass(frozen=True)
class ChargeFlags:
    """What the command line says about the charge and multiplicity, and
    whether the geometry is a CREST product point."""
    charge: int | None = None
    mult: int | None = None
    product: bool = False


def resolve_charge(job: Job | None, atoms: list, flags: ChargeFlags,
                   warnings: list[str], *,
                   role: str = "target") -> tuple[int, int, str, str]:
    """`(charge, mult, charge_source, mult_source)` for the structure.

    `flags.product` says the geometry is a CREST product point, where a
    protonate or deprotonate run moves the input charge by one; a job's input
    geometry is read at its input charge. A charge the input does not state,
    and no flag, is refused rather than read as 0; `role` says whether the
    structure is the target or the reference, so the refusal names the flag
    that would supply its charge."""
    input_charge, input_mult = job.charge_and_mult() if job is not None else (None, None)
    runtype = crest_runtype(job)

    if flags.charge is not None:
        resolved, charge_source = flags.charge, CHARGE_FLAG
    elif input_charge is not None:
        if flags.product and runtype in CREST_PROTOMERS:
            resolved = input_charge + CREST_PROTOMERS[runtype]
            charge_source = CHARGE_RUNTYPE
        else:
            resolved, charge_source = input_charge, CHARGE_INPUT
    else:
        reference = role == "reference"
        subject = "the reference structure" if reference else "the target structure"
        flag = "--ref-charge" if reference else "--charge"
        where = (f"{subject} has no charge" if job is None
                 else f"{'the reference ' if reference else ''}{job.label} "
                      "has no input charge")
        raise UsageError(f"{where}: pass {flag}")

    if runtype == CREST_TAUTOMERIZE and input_charge not in (None, 0):
        warnings.append(f"CREST 3.0.2 runs tautomerize at charge 0, not "
                        f"{input_charge}: the input charge is kept, as a tautomer's "
                        "should be")

    if flags.mult is not None:
        resolved_mult, mult_source = flags.mult, MULT_FLAG
    elif input_mult is not None:
        resolved_mult, mult_source = input_mult, MULT_INPUT
    else:
        resolved_mult = 1 if electron_count(atoms, resolved) % 2 == 0 else 2
        mult_source = MULT_ASSUMED
    return resolved, resolved_mult, charge_source, mult_source
