"""`orcamon barrier`: the reaction's barrier from finished jobs. Its arguments
and handler live here; the barrier is `core.reads.read_barrier`, which the chain
reads in-process."""
from __future__ import annotations

import argparse

from ...core.reads import BarrierRequest, read_barrier
from ..constants import EXIT_OK
from ._shared import Command, Result, load_job, output, read_common

NAME = "barrier"
HELP = "the reaction's barrier between two endpoints and their transition state"
EXAMPLE = "orcamon barrier ts rc pc"

_ROLES = ("ts", "rc", "pc")


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("ts", metavar="TS", help="the transition-state job (a finished single point)")
    p.add_argument("rc", metavar="RC", help="the reactant-complex job (a finished single point)")
    p.add_argument("pc", metavar="PC", help="the product-complex job (a finished single point)")
    p.add_argument("--ts-freq", metavar="JOB",
                   help="the transition state's geometry-tier Freq job; give all three "
                        "--*-freq for the free-energy barrier")
    p.add_argument("--rc-freq", metavar="JOB", help="the reactant complex's geometry-tier Freq job")
    p.add_argument("--pc-freq", metavar="JOB", help="the product complex's geometry-tier Freq job")
    p.add_argument("--temperature", type=float, metavar="K",
                   help="the temperature for the free-energy barrier when a frequency job "
                        "computed several (default: their one common temperature)")
    output(p)


def _read(args) -> BarrierRequest:
    opts = read_common(args)
    jobs = {role: load_job(opts, getattr(args, role)) for role in _ROLES}
    freq_jobs = {role: (None if getattr(args, f"{role}_freq") is None
                        else load_job(opts, getattr(args, f"{role}_freq")))
                 for role in _ROLES}
    return BarrierRequest(jobs=jobs, freq_jobs=freq_jobs, temperature=args.temperature)


def _render(answer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=EXIT_OK)


def handler(args: argparse.Namespace) -> Result:
    """The reaction's barrier between a transition state and its two endpoint
    complexes, from finished jobs."""
    return _render(read_barrier(_read(args)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler)
