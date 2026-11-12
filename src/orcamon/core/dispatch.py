"""Which parser a job's log gets: the ORCA parser in `parser`, or the one beside
the xtb or CREST log reader. It sits above all three because each of those
modules builds on `parser` (ADR 0054)."""
from __future__ import annotations

from pathlib import Path

from .crestlog import CrestParser, CrestState
from .parser import JobState, Parser, Program
from .xtblog import XtbParser, XtbState


def new_parser(job_dir: Path, stem: str = "job",
               program: str = Program.ORCA, log_name: str | None = None,
               job_stem: str | None = None) -> Parser:
    """The parser for one job, holding its fresh record and its own parse
    state. `program` is one of `Program` or its value."""
    if program == Program.XTB:
        parser: Parser = XtbParser(state=XtbState(path=job_dir, stem=stem,
                                                  job_stem=job_stem))
    elif program == Program.CREST:
        parser = CrestParser(state=CrestState(path=job_dir, stem=stem,
                                              job_stem=job_stem))
    elif program == Program.ORCA:
        parser = Parser(state=JobState(path=job_dir, stem=stem,
                                       job_stem=job_stem))
    else:
        raise ValueError(f"unknown program {program!r}")
    parser.state.log_name = log_name
    return parser
