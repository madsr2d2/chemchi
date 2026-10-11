"""The commands not yet moved to a module of their own.

Transitional: this module ends the work empty of commands, and is deleted by
the ticket that writes down how a command is added. Until then it holds the
handlers still in the old shape (returning an exit code) and the old parser
blocks, so `orcamon --help` and every output stay exactly as they were.
"""
from __future__ import annotations

import re
import signal
import sys
import time
from collections import deque
from pathlib import Path

from ...core import (cache, commandjob, cresttoml, remote)
from ...core.job import Job
from ...core.liveness import lookup
from ...core.orca_input import (leading_notes)
from ...core.parser import _CRASH_RE, _QM2_ERROR_RE, READ_CHUNK_BYTES
from ...core.report import (JobReport, build_report, render_plain)
from ...core.resolve import ResolveError, resolve
from ...core.status import Status
from .. import skill
from ..constants import (EXIT_JOB_BAD, EXIT_OK, EXIT_TIMEOUT, TAIL_CAP)
from ._shared import (
    BAD, Formatter, Out, UsageError, _job_exit, _orca_only,
    _probe, _progress, _root, _with_job,
)
from ._shared import emit_json as _emit_json, error as _error
from ._shared import common as _common, job_argument as _job, output as _output

ERRORS_SHOWN = 20
ENERGIES_DEFAULT_LAST = 50

REMOTE_REFUSED = frozenset({"edit", "check", "run", "stop", "derive", "clean",
                            "new", "build", "displace"})


# --- input ------------------------------------------------------------------

def _crest_input(args, job: Job, doc: dict, source: str, name: str | None = None) -> int:
    """`input` for a CREST TOML job (D11).

    The runtype, the `[[calculation.level]]` methods and solvent, the spin,
    the threads and the coordinate file come from CREST's own file, or from
    the copy CREST echoed into its log when the run has one (D11). `source`
    says which of the two this is, and `name` the file's own name."""
    rt = cresttoml.runtype(doc)
    label = cresttoml.RUNTYPE_LABELS.get(rt, rt)
    tables = cresttoml.levels(doc)
    methods = [str(level["method"]) for level in tables if level.get("method") is not None]
    inp = cresttoml.toml_input(doc)
    solvent = next((f"{key} {level[key]}" for level in tables
                    for key in ("alpb", "gbsa") if key in level), None)
    ensemble = doc.get("input_ensemble", doc.get("ensemble_input"))
    constraints = doc.get("constraints")
    freeze = doc.get("freeze")
    threads = doc.get("threads")
    threads = threads if isinstance(threads, int) else None
    dynamics = doc.get("dynamics")
    dynamics = dynamics if isinstance(dynamics, dict) else {}

    if args.json:
        _emit_json({"job": job.label, "crest": {
            "runtype": rt, "label": label, "methods": methods,
            "charge": inp.charge, "uhf": inp.mult - 1, "solvent": solvent,
            "threads": threads, "input": doc["input"],
            "input_ensemble": ensemble, "constraints": constraints,
            "freeze": freeze, "source": source,
        }})
        return _job_exit(job)

    from ...core.orca_input import describe_spin
    out = Out(args.max_lines)
    origin = name if name is not None else "the run's log"
    out(f"{job.label}  ({origin})")
    out(f"runtype    {rt}  ({label})")
    out(f"method     {' · '.join(inp.keywords)}")
    level = cresttoml.orca_level(doc)
    if level is not None:
        cmd = level.get("orca_cmd")
        if isinstance(cmd, str) and cmd:
            out(f"orca cmd   {cmd}")
        else:
            out("orca cmd   orca, from PATH (no orca_cmd)")
        line = cresttoml.orca_line(job.state.path, level)
        out(f"orca line  {line}" if line is not None else "orca line  not read")
        template = level.get("orca_template")
        if isinstance(template, str):
            out(f"template   {template}")
    out(f"spin       {describe_spin(inp.charge, inp.mult)}")
    if threads is not None:
        out(f"threads    {threads}")
    out(f"input      {doc['input']}")
    if ensemble is not None:
        out(f"ensemble   {ensemble}")
    if constraints is not None:
        out(f"held       {constraints}")
    if freeze is not None:
        out(f"frozen     {freeze}")
    if "length_ps" in dynamics and "temp" in dynamics:
        out(f"dynamics   {dynamics['length_ps']} ps at {dynamics['temp']} K")
    out.flush()
    return _job_exit(job)


@_with_job
def cmd_input(args, job: Job) -> int:
    if job.state.program == "crest":
        doc = (cresttoml.parse(job.state.toml_text)
               if job.state.toml_text is not None else None)
        if doc is not None:
            return _crest_input(args, job, doc, "log")
        path = commandjob.job_file(job.state.path, job.state.stem, job.state.program)
        if path.suffix == ".toml":
            doc = cresttoml.read(path)
            if doc is not None:
                return _crest_input(args, job, doc, "file", path.name)
    _orca_only(job, "input")
    inp = job.input
    if inp is None:
        raise UsageError(f"no readable input: {job.inp_path}")
    layers = {name: {"charge": c, "mult": m} for name, (c, m) in inp.layers.items()}
    doc = {
        "run_types": inp.run_types, "method": inp.method, "keywords": inp.keywords,
        "charge": inp.charge, "mult": inp.mult, "multilayer": inp.multilayer, "layers": layers,
        "nprocs": inp.nprocs, "maxcore_mb": inp.maxcore_mb,
        "coords": inp.coords_kind, "coords_file": inp.coords_file,
        "solvation": inp.solvation,
        "regions": {name: atoms for name, atoms in inp.region_groups},
        "constraints": inp.constraints,
        "hessian": inp.initial_hessian,
        "basis_reported": job.state.basis,
    }
    if args.json:
        _emit_json({"job": job.label, "input": doc})
        return _job_exit(job)
    from ...core.orca_input import describe_spin
    out = Out(args.max_lines)
    out(f"{job.label}  ({job.inp_path.name})")
    out(f"run types  {' '.join(inp.run_types) or 'SP (none named)'}")
    out(f"method     {inp.method or '-'}")
    out(f"spin       {describe_spin(inp.charge, inp.mult)}" + ("   (the QM region)" if inp.multilayer else ""))
    if inp.multilayer:
        for name, (c, m) in inp.layers.items():
            out(f"  {name:<8} {describe_spin(c, m)}")
        if "total" not in inp.layers:
            out("  total    not set")
    if inp.solvation:
        model, solvent = inp.solvation["model"], inp.solvation["solvent"]
        out(f"solvation  {model}({solvent})" if solvent else f"solvation  {model}")
    if inp.region_groups:
        out("regions    " + " · ".join(
            f"{name} {len(atoms)}" for name, atoms in inp.region_groups))
    if inp.constraints:
        for atoms in inp.constraints:
            out(f"frozen     {len(atoms)} atom{'' if len(atoms) == 1 else 's'}: "
                f"{','.join(str(a) for a in atoms)}")
    if inp.initial_hessian:
        hess = inp.initial_hessian
        if hess["kind"] == "inhess":
            line = f"hessian    inhess {hess['mode']}"
            if hess["file"]:
                line += f' "{hess["file"]}"'
            out(line)
        else:
            out(f"hessian    Calc_Hess {'true' if hess['value'] else 'false'}")
    coords = inp.coords_kind or "-"
    if inp.coords_file:
        coords += f" {inp.coords_file}"
    out(f"coords     {coords}")
    if inp.nprocs or inp.maxcore_mb:
        out(f"resources  {inp.nprocs or '?'} procs, {inp.maxcore_mb or '?'} MB/core")
    if job.state.basis:
        out(f"basis      {job.state.basis}   (as ORCA reported it)")
    out.flush()
    return _job_exit(job)


@_with_job
def cmd_notes(args, job: Job) -> int:
    """The input's own leading comment block (D3): what its author wrote
    about the job (mechanism, atom roles, seed lineage) before its first
    keyword."""
    _orca_only(job, "notes")
    try:
        text = job.inp_path.read_text(errors="replace")
    except OSError:
        raise UsageError(f"no readable input: {job.inp_path}") from None
    notes = leading_notes(text)
    if args.json:
        _emit_json({"job": job.label, "input": job.inp_path.name, "notes": notes})
        return _job_exit(job)
    out = Out(args.max_lines)
    out(notes if notes else f"{job.inp_path.name}: no leading notes")
    out.flush()
    return _job_exit(job)


# --- errors -----------------------------------------------------------------


_ERRORS_RE = re.compile(f"{_CRASH_RE.pattern}|{_QM2_ERROR_RE.pattern}")


def scan_errors(path: Path, context: int, keep: int = ERRORS_SHOWN) -> tuple[list[dict], int, int]:
    """Every crash-marker and QM2-error line in the file, read in bounded
    chunks with a ring buffer for the lines before each match. Returns the
    first `keep` crash matches followed by QM2 matches up to `keep` in all,
    the crash count and the QM2-error count. Memory stays bounded on an
    85 MB output: one chunk, `context` lines behind, the kept matches."""
    before: deque = deque(maxlen=max(0, context))
    crashes: list[dict] = []
    qm2: list[dict] = []
    open_after: list[dict] = []
    n_crash = n_qm2 = 0
    line_no = 0

    def take(line: str) -> None:
        nonlocal n_crash, n_qm2
        for m in open_after:
            m["after"].append(line)
        open_after[:] = [m for m in open_after if len(m["after"]) < context]
        if _ERRORS_RE.search(line):
            kind = "crash" if _CRASH_RE.search(line) else "qm2"
            match = {"line": line_no, "kind": kind, "text": line, "before": list(before), "after": []}
            if kind == "crash":
                n_crash += 1
                target = crashes
            else:
                n_qm2 += 1
                target = qm2
            if len(target) < keep:
                target.append(match)
                if context:
                    open_after.append(match)
        before.append(line)

    with open(path, "rb") as f:
        carry = b""
        while True:
            block = f.read(READ_CHUNK_BYTES)
            if not block:
                break
            data = carry + block
            cut = data.rfind(b"\n")
            if cut == -1:
                carry = data
                continue
            text = data[: cut + 1].decode("utf-8", errors="replace")
            carry = data[cut + 1 :]
            lines = text.split("\n")[:-1]
            if not open_after and not _ERRORS_RE.search(text):
                # Nothing here: only the ring buffer needs the chunk's end.
                line_no += len(lines)
                before.extend(lines[-context:] if context else [])
                continue
            for line in lines:
                line_no += 1
                take(line)
        if carry:
            line_no += 1
            take(carry.decode("utf-8", errors="replace"))
    shown = crashes + qm2[: max(0, keep - len(crashes))]
    return shown, n_crash, n_qm2


@_with_job
def cmd_errors(args, job: Job) -> int:
    _orca_only(job, "errors")
    if job.out_path is None:
        raise UsageError(f"no log found for {job.label}")
    if not job.out_path.exists():
        raise UsageError(f"no output yet: {job.out_path}")
    matches, n_crash, n_qm2 = scan_errors(job.out_path, max(0, args.context))
    if args.json:
        _emit_json({"job": job.label, "crash_count": n_crash, "qm2_error_count": n_qm2, "matches": matches})
        return _job_exit(job)
    out = Out(args.max_lines)
    out(f"{n_crash} error line{'s' if n_crash != 1 else ''}, {n_qm2} QM2 error{'s' if n_qm2 != 1 else ''}"
        f" in {job.out_path.name}")
    for m in matches:
        out(f"--- line {m['line']} ({m['kind']})")
        for line in m["before"]:
            out(f"  {line}")
        out(f"> {m['text']}")
        for line in m["after"]:
            out(f"  {line}")
    hidden = n_crash + n_qm2 - len(matches)
    if hidden > 0:
        out(f"({hidden} further matches not shown)")
    out.flush()
    return _job_exit(job)


# --- tail -------------------------------------------------------------------


def last_lines(path: Path, n: int, block: int = 65536) -> list[str]:
    """The last `n` complete-or-not lines of a file, read backwards in blocks
    so an 85 MB output costs a few reads."""
    with open(path, "rb") as f:
        f.seek(0, 2)
        end = f.tell()
        data = b""
        pos = end
        while pos > 0 and data.count(b"\n") <= n:
            step = min(block, pos)
            pos -= step
            f.seek(pos)
            data = f.read(step) + data
    lines = data.decode("utf-8", errors="replace").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines[-n:] if n else []


def grep_lines(path: Path, rx: "re.Pattern[str]", keep: int) -> list[str]:
    """Every line of `path` matching `rx`, streamed in bounded chunks, the
    last `keep` of them. Bounded memory: one chunk plus the kept lines."""
    kept: deque = deque(maxlen=keep)
    with open(path, "rb") as f:
        carry = b""
        while True:
            block = f.read(READ_CHUNK_BYTES)
            if not block:
                break
            data = carry + block
            cut = data.rfind(b"\n")
            if cut == -1:
                carry = data
                continue
            text = data[: cut + 1].decode("utf-8", errors="replace")
            carry = data[cut + 1 :]
            for line in text.split("\n")[:-1]:
                if rx.search(line):
                    kept.append(line)
        if carry:
            line = carry.decode("utf-8", errors="replace")
            if rx.search(line):
                kept.append(line)
    return list(kept)


@_with_job
def cmd_tail(args, job: Job) -> int:
    if job.out_path is None:
        raise UsageError(f"no log found for {job.label}")
    if not job.out_path.exists():
        raise UsageError(f"no output yet: {job.out_path}")
    n = max(0, min(args.n, TAIL_CAP))
    if args.grep:
        try:
            rx = re.compile(args.grep)
        except re.error as exc:
            raise UsageError(f"bad --grep pattern: {exc}") from None
        lines = grep_lines(job.out_path, rx, n) if n else []
    else:
        lines = last_lines(job.out_path, n)
    if args.json:
        _emit_json({"job": job.label, "lines": lines})
    elif lines:
        sys.stdout.write("\n".join(lines) + "\n")
    return _job_exit(job)


# --- wait -------------------------------------------------------------------


_COND_RE = re.compile(r"^(done|finished|change|attention|(cycle|step)>=(\d+))$")


def _condition(text: str):
    """COND -> a predicate over (job, report, first report seen)."""
    m = _COND_RE.match(text.replace(" ", ""))
    if not m:
        raise UsageError(f"bad --until {text!r}: done, finished, change, attention, cycle>=N or step>=N")
    name = m.group(1)
    done = {Status.FINISHED.value, Status.FAILED.value, Status.STOPPED.value}
    if name == "done":
        return lambda r, first: r.status in done
    if name == "finished":
        return lambda r, first: r.status == Status.FINISHED.value
    if name == "change":
        return lambda r, first: (r.status != first.status
                                 or bool(set(r.flag_codes) - set(first.flag_codes)))
    if name == "attention":
        return lambda r, first: bool(r.attention)
    n = int(m.group(3))
    if m.group(2) == "cycle":
        return lambda r, first: (r.cycle or 0) >= n
    return lambda r, first: (r.scan_step or 0) >= n


def cmd_wait(args) -> int:
    try:
        met = _condition(args.until)
    except UsageError as exc:
        return _error(str(exc))
    root = _root(args)
    try:
        refs = [resolve(a, root) for a in args.job]
    except ResolveError as exc:
        return _error(str(exc))

    probe = _probe(args)
    jobs = [Job.from_ref(ref, root) for ref in refs]
    use_cache = not args.no_cache
    if use_cache:
        for job in jobs:
            cache.restore(job.state)
    first: dict[int, JobReport] = {}
    deadline = time.monotonic() + max(0.0, args.timeout)
    mirror = getattr(args, "mirror", None)
    sync_failed = False

    def poll() -> tuple[list[JobReport], list[int]]:
        # One liveness snapshot per poll; each Job is kept across polls, so a
        # poll reads only the bytes appended since the last. A remote root is
        # synced on every poll, so a wait sees the append it is waiting for.
        nonlocal sync_failed
        if mirror is not None:
            try:
                mirror.sync()
            except remote.RemoteError as exc:
                if not sync_failed:
                    print(f"orcamon: sync failed ({exc}); retrying", file=sys.stderr)
                    sync_failed = True
        snapshot = probe.snapshot([job.state.path for job in jobs])
        now = time.time()
        reports = []
        for i, job in enumerate(jobs):
            job.refresh(lookup(snapshot, probe, job.state.path, job.state.stem,
                               program=job.state.program), now=now,
                        quiet_after=args.quiet_after)
            r = build_report(job, now=now)
            first.setdefault(i, r)
            reports.append(r)
        return reports, [i for i, r in enumerate(reports) if met(r, first[i])]

    previous = _on_sigterm_interrupt()
    try:
        while True:
            reports, hits = poll()
            if (args.all_jobs and len(hits) == len(jobs)) or (not args.all_jobs and hits):
                return _wait_done(args, jobs, reports, hits, use_cache)
            left = deadline - time.monotonic()
            if left <= 0:
                return _wait_timeout(args, jobs, reports, use_cache,
                                     [first[i] for i in range(len(jobs))])
            # The last sleep is cut short so the final poll lands on the
            # deadline rather than an interval past it.
            time.sleep(min(max(0.01, args.interval), left))
    finally:
        _restore_sigterm(previous)


def _raise_interrupt(signum, frame):
    raise KeyboardInterrupt


def _on_sigterm_interrupt():
    """SIGTERM (a tool's own timeout, `timeout(1)`) ends a wait the way
    Ctrl-C does -- exit 130, no traceback. Only the main thread may set a
    handler; elsewhere (a test's thread) this is a no-op."""
    try:
        return signal.signal(signal.SIGTERM, _raise_interrupt)
    except ValueError:
        return None


def _restore_sigterm(previous) -> None:
    if previous is not None:
        try:
            signal.signal(signal.SIGTERM, previous)
        except ValueError:
            pass


def _save_all(jobs, use_cache) -> None:
    if use_cache:
        for job in jobs:
            cache.save(job.state)


def _wait_done(args, jobs, reports, hits, use_cache) -> int:
    _save_all(jobs, use_cache)
    code = EXIT_JOB_BAD if any(reports[i].status in BAD for i in hits) else EXIT_OK
    if args.json:
        _emit_json({"until": args.until, "met": [jobs[i].label for i in hits],
                    "jobs": [reports[i].to_dict() for i in hits]})
        return code
    out = Out(args.max_lines)
    for i in hits:
        out(f"{jobs[i].label}: met --until {args.until} ({reports[i].status})")
    for i in hits:
        out("")
        out(render_plain(reports[i]))
    out.flush()
    return code


def _wait_moved(first: JobReport, last: JobReport) -> str:
    """What moved between the first and the last poll of a wait: the
    progress `ls` shows, and a numerical Hessian's gradient count."""
    parts = []
    before, after = _progress(first), _progress(last)
    if before != after:
        parts.append(f"{before} -> {after}")
    if last.hessian_total is not None and (first.hessian_done or 0) != (last.hessian_done or 0):
        parts.append(f"Hessian {first.hessian_done or 0} -> {last.hessian_done or 0}/"
                     f"{last.hessian_total} gradients")
    return "; ".join(parts) or "no new cycle, step or Hessian gradient"


def _wait_timeout(args, jobs, reports, use_cache, firsts) -> int:
    _save_all(jobs, use_cache)
    if args.json:
        _emit_json({"until": args.until, "met": [], "timed_out": True,
                    "jobs": [r.to_dict() for r in reports]})
        return EXIT_TIMEOUT
    out = Out(args.max_lines)
    out(f"timed out after {args.timeout:g} s waiting for --until {args.until}")
    for first, r in zip(firsts, reports):
        out(f"  {r.status:<9} {_progress(r):<14} {r.label}"
            + (f" · phase {r.phase}" if r.phase else ""))
        out(f"    during the wait: {_wait_moved(first, r)}")
    out.flush()
    return EXIT_TIMEOUT



def add_commands(sub) -> None:
    """The parser blocks of the commands not yet moved, in today's order."""
    def add(name, help_, example, func):
        p = sub.add_parser(name, help=help_, description=f"{help_}\n\nexample: {example}",
                           formatter_class=Formatter)
        _common(p, suppress=True)
        p.set_defaults(func=func, example=example)
        return p

    p = add("input", "what the input asks for: run types, method, charge and multiplicity", "orcamon input opt/ts", cmd_input)
    _job(p)
    _output(p)

    p = add("notes", "the input's own leading comments: what its author wrote about the job",
            "orcamon notes opt/ts", cmd_notes)
    _job(p)
    _output(p)

    p = add("errors", "ORCA error and QM2-error lines with context", "orcamon errors opt/ts --context 5", cmd_errors)
    _job(p)
    p.add_argument("--context", type=int, default=3, metavar="N", help="lines around each match (default: %(default)s)")
    _output(p)

    p = add("tail", "the last lines of the output, optionally filtered", "orcamon tail opt/ts --grep 'FINAL SINGLE'", cmd_tail)
    _job(p)
    p.add_argument("-n", type=int, default=40, metavar="N", dest="n",
                   help=f"lines (default: %(default)s, at most {TAIL_CAP})")
    p.add_argument("--grep", metavar="REGEX",
                   help="only lines matching REGEX; the whole output is searched")
    _output(p, lines=False)

    p = add("wait", "block until a job meets a condition, then show it", "orcamon wait opt/ts --until done", cmd_wait)
    _job(p, many=True)
    p.add_argument("--until", required=True, metavar="COND",
                   help="done | finished | change | attention | cycle>=N | step>=N")
    p.add_argument("--all", action="store_true", dest="all_jobs", help="wait for every JOB, not the first")
    p.add_argument("--interval", type=float, default=15.0, metavar="S", help="seconds between polls (default: %(default)s)")
    p.add_argument("--timeout", type=float, default=540.0, metavar="S",
                   help="give up after S seconds, exit 4 (default: %(default)s, under a 10-minute tool ceiling)")
    _output(p)

    skill.add_parser(add)

