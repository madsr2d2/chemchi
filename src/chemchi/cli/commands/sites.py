"""`chemchi sites`: a job's candidate reacting atoms, by role and Fukui index.
Everything about this command lives here.

The job may be a draft that never ran. The work -- the roles, the bonds, the
GFN2 condensed Fukui index and the flexibility -- is `core.reads`, because the
chain reads it in-process; this module reads the flags into the request and
renders its answer. The request carries the process's environment and a loader
for a provenance lineage, so the core reads no process state of its own.

RDKit is imported from `build/` only when the work runs, so the CLI starts
without loading it.
"""
from __future__ import annotations

import argparse

import glob
import os

from ...core.job import Job
from ...core.reads import PAIR_CAP, PAIR_CUTOFF_A, SitesRequest, read_sites
from ..constants import EXIT_OK
from ._shared import Kind, Command, Result, geometry_address, job_argument, load_job, output
from ._shared import read_address, read_common

NAME = "sites"
HELP = "the candidate reacting atoms of a job, by role and Fukui index"
EXAMPLE = "chemchi sites partners/benzyl-alcohol"


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    address = p.add_mutually_exclusive_group()
    geometry_address(address, order=("point", "step"),
                     help_map={"step": "scan step (its last cycle)"})
    p.add_argument("--no-fukui", action="store_true",
                   help="skip the xtb Fukui calculation: list the roles, ordered by atom number")
    p.add_argument("--pairs", action="store_true",
                   help=f"also list candidate forming pairs within {PAIR_CUTOFF_A:g} Å "
                        f"(at most {PAIR_CAP} per group), with each pair's distance and "
                        "the ring a formed bond would close")
    p.add_argument("--xtb", metavar="PATH",
                   help="the xtb binary (default: $CHEMCHI_XTB, or the env file, "
                        "else xtb on PATH)")
    output(p, lines=False)


def _read(args, job: Job) -> SitesRequest:
    opts = read_common(args)

    def load(ref: str, exclude: tuple[str, ...]) -> Job:
        return load_job(opts, ref, exclude=tuple(glob.escape(name) for name in exclude))

    return SitesRequest(job=job, root=opts.root, environment=dict(os.environ),
                        load=load, where=read_address(args), no_fukui=args.no_fukui,
                        pairs=args.pairs, xtb=args.xtb)


def _render(answer) -> Result:
    return Result(doc=answer.document, lines=answer.lines,
                  kind=Kind.UNCAPPED if answer.uncapped else Kind.CAPPED, code=EXIT_OK)


def handler(args: argparse.Namespace, job: Job) -> Result:
    """List a job's candidate reacting atoms: its roles from the one pattern
    table, each role's GFN2 Fukui index, and its flexibility. The job may be a
    draft that never ran."""
    return _render(read_sites(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True,
                  remote_refused=True)
