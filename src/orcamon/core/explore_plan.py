"""The exploration's planning tier: the binaries it runs, the conformer
searches it derives, resumes and verifies, the start pool it builds, the
reference it makes and the scans it plans into `plan.json`.

It starts no ORCA job; a one-molecule plan's pool is its conformers, a
two-partner plan's is its xtb docking (ADR 0027).
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import bondset, chain, crestsearch, cresttoml, liveness
from . import explore_planning as explanning
from . import explore_records as exrecords
from . import explore_route as exroute
from . import explore_shared as exshared
from . import explore_status as exstatus
from . import explore_kept as exkept, explore_pools as expools
from . import pool, runner
from .chain import XTB_DOCK_BUILD
from .explore_screen import SCREEN_TIMEOUT_S, optimise, partner_forms
from . import consent
from .candidates import Candidates, as_candidates
from .explore_document import Missing
from .explore_records import (Plan, Reference, as_plan, read_set,
                              write_candidates)
from .explore_session import ExploreRequest, cores, environment
from .explore_shared import DEFAULT_CEILING, ExploreError
from .explore_summary import render_summary, write_on_stop


def _plan_binaries(options: ExploreRequest, crest: bool = True) -> dict:
    """The xtb and, when the plan runs a search, CREST a planning tier runs.
    It starts no ORCA job, so an ORCA need not be installed for `--plan`;
    a rigid molecule resolves xtb only, so a host without CREST can
    plan it."""
    env_path, env = environment(options)
    found: dict[str, Path | None]
    try:
        found = {"xtb": runner.find_program("xtb", explicit=options.xtb, env=env,
                                            env_file=env_path)}
        found["CREST"] = (runner.find_program("crest", explicit=options.crest,
                                              env=env, env_file=env_path)
                          if crest else None)
        return found
    except (runner.RunError, OSError) as exc:
        wanted = "xtb and CREST" if crest else "xtb"
        raise ExploreError(f"explore --plan needs {wanted} ({exc})") from None


def _plan_arm(options: ExploreRequest, binaries: dict):
    """The arm a planning tier runs with: xtb and CREST named, and no ORCA,
    since no ORCA job is started."""
    env = exroute.step_environment()
    env["ORCAMON_XTB"] = str(binaries["xtb"])
    if binaries.get("CREST") is not None:
        env["ORCAMON_CREST"] = str(binaries["CREST"])
    _env_path, resolved = environment(options)
    env["XTBEXE"] = resolved.get("XTBEXE") or str(binaries["xtb"])
    return exroute.Arm(None, env)


def route_binaries(options: ExploreRequest, crest: bool = True) -> dict:
    """The ORCA, xtb and, when the chain runs a search, CREST a chain tier
    runs, by flag or by the person's own variables, as `run` resolves them. A
    one-molecule route starts no search, so it needs no CREST."""
    env_path, env = environment(options)
    found: dict[str, Path | None]
    try:
        found = {
            "ORCA": runner.find_orca(options.orca, env=env, env_file=env_path),
            "xtb": runner.find_program("xtb", explicit=options.xtb, env=env,
                                       env_file=env_path),
        }
        found["CREST"] = (runner.find_program("crest", explicit=options.crest,
                                              env=env, env_file=env_path)
                          if crest else None)
        return found
    except (runner.RunError, OSError) as exc:
        wanted = "ORCA, xtb and CREST" if crest else "ORCA and xtb"
        raise ExploreError(f"an exploration's chain needs {wanted} ({exc})") from None


def route_arm(options: ExploreRequest, binaries: dict):
    """The chain's arm: an environment naming the binaries the chain's steps
    run. `XTBEXE` is resolved in `run`'s order -- the process, else the root's
    `.orcamon.env`, else the xtb binary -- so a project's wrapper reaches an
    ORCA job's xtb."""
    env = exroute.step_environment()
    env["ORCAMON_ORCA"] = str(binaries["ORCA"])
    env["ORCAMON_XTB"] = str(binaries["xtb"])
    if binaries.get("CREST") is not None:
        env["ORCAMON_CREST"] = str(binaries["CREST"])
    _env_path, resolved = environment(options)
    env["XTBEXE"] = resolved.get("XTBEXE") or str(binaries["xtb"])
    return exroute.Arm(None, env)


def _plan_crew(document: Candidates | dict, view, cores: int,
               conformers: int = chain.DEFAULT_CONFORMERS,
               supplied=()) -> chain.Plan:
    """A chain plan for the folder's partner steps, dock and CREST: the CREST
    lines and the docking's host, guest and their chosen conformers need no
    Candidate, only the partners and the run. `supplied` names the partners
    whose Start pool is a finished search the folder holds."""
    document = as_candidates(document)
    candidate = (document.candidates[0] if document.candidates
                 else {"rank": 0, "changes": []})
    return chain.Plan(
        explanning.run_for(document, candidate),
        explanning.entry_for(document, candidate),
        explanning.drafts_for(view.reader.arm, view.reader.tree, document),
        view, cores, timeout=exshared.plan_timeout,
        dock=explanning.docking_name(document, candidate), set_path="set.json",
        jobs=explanning.partner_jobs(document),
        conformers=conformers, supplied=supplied)


def _named_crew(document: Candidates | dict, drafts: dict,
                supplied) -> chain.Plan:
    """A chain plan that only names the partners' jobs, from drafts already
    read and no tree: the docking's upstream jobs, before anything is probed."""
    document = as_candidates(document)
    candidate = (document.candidates[0] if document.candidates
                 else {"rank": 0, "changes": []})
    return chain.Plan(
        explanning.run_for(document, candidate),
        explanning.entry_for(document, candidate), drafts, None, 1,
        dock=explanning.docking_name(document, candidate),
        jobs=explanning.partner_jobs(document), supplied=supplied)


def _crest_names(plan: chain.Plan | _OneCrestPlan) -> list[str]:
    """The partners whose search the plan decides: a rigid partner has no
    CREST search at all, a supplied partner's conformers were copied from a
    finished search, and a one-molecule plan has only A."""
    return [name for name in ("A", "B")
            if name in plan.drafts and not plan.drafts[name].rigid
            and name not in plan.supplied]


class _OneCrestPlan:
    """What a one-molecule plan gives the conformer search's decisions: its
    one draft, its solvent, its cores and its partner job. The two-partner
    plan's `chain.Plan` carries a B as well."""

    def __init__(self, draft, solvent, cores: int, job: str = "partners/A"):
        self.drafts = {"A": draft}
        self.solvent = solvent
        self.cores = cores
        self.jobs = {"A": job}
        self.supplied: set = set()

    def job(self, name: str) -> str:
        return self.jobs[name]

    def timeout(self, name: str) -> str:
        return exshared.plan_timeout(name)


def _crest_identity(plan: chain.Plan | _OneCrestPlan, name: str) -> dict:
    """The conformer search a plan would derive now for partner `name`: the
    partner's latest geometry, its charge and multiplicity, and what
    `chain.DeriveCrest` would write for the plan's solvent."""
    draft = plan.drafts[name]
    if draft.charge is None or draft.mult is None:
        # A partner without an ORCA input (a standalone xtb job) has no charge
        # or multiplicity to read, and a search needs both.
        raise ExploreError(f"explore --plan: {plan.job(name)}: the partner's "
                         "charge and multiplicity are not known; a conformer "
                         "search needs both")
    return crestsearch.expected(
        [atom[0] for atom in draft.atoms],
        [atom[1:] for atom in draft.atoms],
        draft.charge, draft.mult, plan.solvent)


def _crest_settings(name: str, identity: dict) -> str:
    """A search's settings, for the line that asks before it runs: its atom
    count, both levels, its solvent and its quick-mode flag."""
    count = len(identity.get("elements") or [])
    levels = "/".join(level.get("method") or "?"
                      for level in identity.get("levels") or [])
    solvent = (identity.get("levels") or [{}])[0].get("solvent") or "none"
    return (f"crest/{name} ({count} atoms · {levels} · solvent {solvent} · "
            f"{identity.get('quick') or 'none'})")


def _crest_consent(name: str, identity: dict) -> str:
    """The one line a first search (or a refresh) waits behind: its settings
    and the flag that accepts them. No wall-clock estimate is claimed."""
    return (f"explore --plan: {_crest_settings(name, identity)} needs consent: "
            f"pass --crest-ok {name} to run it")


def _crest_mismatch(job: str, name: str, decision) -> str:
    """The one-line refusal a differing field makes: the field, the recorded
    value and the current one, and the flag that re-runs the search."""
    return (f"explore --plan: {job} was derived for {decision.field} "
            f"{decision.recorded}; this plan would use {decision.current} "
            f"(--refresh-crest {name} runs it again)")


def _crest_unverified(job: str, name: str, reason: str | None) -> str:
    """The one-line refusal a search that cannot be verified makes: the
    missing or unreadable file and the flag that re-runs it."""
    return (f"explore --plan: {job} is unverified: {reason} "
            f"(--refresh-crest {name} runs it again)")


def _free_crest_archive(folder: Path, job: str) -> str:
    """The next free `crest/<name>.<n>` beside `job`."""
    number = 1
    while (folder / f"{job}.{number}").exists():
        number += 1
    return f"{job}.{number}"


def _crest_flag_names(values, flag: str,
                      allowed: tuple = ("A", "B")) -> set:
    """The A/B names a repeatable CREST flag covers; `all` covers every name
    the folder has. A name the folder has no search for is a usage error: a
    one-molecule folder has only A."""
    names: set = set()
    for value in values or []:
        for part in str(value).split(","):
            part = part.strip().lower()
            if not part:
                continue
            if part == "all":
                names.update(allowed)
            elif part in ("a", "b"):
                name = part.upper()
                if name not in allowed:
                    raise ExploreError(
                        f"explore --plan: {flag} {name} is not this folder's "
                        f"search: it has only {', '.join(allowed)}")
                names.add(name)
            else:
                raise ExploreError(f"explore --plan: {flag} {part!r} is not "
                                 "A, B or all")
    return names


def _requested(value: int | Missing | None) -> int | None:
    """A request's recorded count, None when the file left the key out (its
    `MISSING` sentinel) or the folder has no request."""
    return value if isinstance(value, int) else None


def _how_ceiling(options: ExploreRequest, document: Candidates) -> str | None:
    """How the ceiling this plan applies came to be: supplied when
    `--ceiling` names it, a default when neither the flag nor the folder
    holds one, and None when it is the folder's own recorded ceiling (its
    provenance stands). Read before `mark` records the value."""
    if options.ceiling is not None:
        return consent.SUPPLIED
    return consent.DEFAULT if document.ceiling is None else None


def _accepted_searches(plan: chain.Plan | _OneCrestPlan, folder: Path) -> list[str]:
    """The partners whose conformer search has a recorded acceptance for the
    identity this plan would derive now, in A, B order. A rigid partner and a
    supplied pool have no search to accept, and a missing, malformed or
    stale-identity entry is not an acceptance (ADR 0059)."""
    return [name for name in _crest_names(plan)
            if crestsearch.consent_matches(
                folder, name, crestsearch.digest(_crest_identity(plan, name)))]


def _record_consent(document: Candidates, how: dict,
                    accepted: list[str]) -> None:
    """Record what this plan knows of its inputs' provenance, `how` naming
    each of ceiling, poses and conformers as SUPPLIED, DEFAULT or None for no
    new evidence, and `accepted` the partners whose conformer search is
    accepted. A document with no block is migrated either way (ADR 0059)."""
    consent.migrate(document)
    consent.accept(document, accepted)
    for name, kind in how.items():
        if kind is not None:
            consent.note(document, name, kind)


def _crest_floor(old_plan: Plan | dict | None, name: str, flag: int | None) -> int | None:
    """The floor a search is held to now: the flag when given, else the floor
    its `plan.json` entry recorded, so a resume applies the same standard."""
    stored = as_plan(old_plan)
    if flag is not None:
        return flag
    entry = ((stored.crest if stored else {}) or {}).get(name)
    floor = entry.get("floor") if isinstance(entry, dict) else None
    return floor if isinstance(floor, int) else None


def _crest_floor_refusal(job: str, name: str, conformers, floor: int) -> str:
    """The one-line refusal a reused search below the declared floor makes:
    what it found, the floor, and the flag that re-runs it."""
    found = (f"{conformers} conformers" if conformers is not None
             else "no conformer count")
    return (f"explore --plan: {job} holds {found}, below the declared floor "
            f"{floor} (--refresh-crest {name} runs it again)")


def _plan_crest(options: ExploreRequest, plan: chain.Plan | _OneCrestPlan,  # noqa: PLR0913
                folder: Path, view, preexisting: set,
                old_plan: Plan | None) -> tuple:
    """The conformer searches the plan decides, from each search's own files.

    A search absent from the tree is derived, run and waited for. One whose
    `job.toml`, `job.xyz` and settings are the plan's is reused when it
    finished, and resumed (not derived again) when it did not. One that
    differs, or whose own files cannot be verified, is a one-line refusal
    naming the field or file and both values or `--refresh-crest <name>`;
    nothing starts and nothing is written. `--refresh-crest <name>` moves the
    old search to the next free `crest/<name>.<n>` and derives a fresh one.
    It writes nothing itself: a refusal of the second search must leave the
    first one's consent unwritten too, so the consents to
    record come back to the caller, which writes them once every search is
    decided. Returns `(steps, report lines, plan.json records, searches
    to read after the wait, consents to write)`."""
    lines: list = []
    reports: list = []
    records: dict = {}
    pending: list = []
    consents: list = []
    allowed = ("A",) if len(plan.drafts) == 1 else ("A", "B")
    refresh = _crest_flag_names(options.refresh_crest, "--refresh-crest", allowed)
    accepted = _crest_flag_names(options.crest_ok, "--crest-ok", allowed)
    for name in _crest_names(plan):
        job = f"crest/{name}"
        identity = _crest_identity(plan, name)
        identity_digest = crestsearch.digest(identity)
        floor = _crest_floor(old_plan, name, options.crest_floor)
        exists = (folder / job).is_dir()
        if exists and name in refresh:
            # A refresh asks again, however old the consent: the flag is the
            # acceptance, and nothing moves without it.
            if name not in accepted:
                raise ExploreError(_crest_consent(name, identity))
            archive = _free_crest_archive(folder, job)
            lines.append(chain.Move(job, archive))
            reports.append(f"{job}: archived as {archive}")
            consents.append((name, identity_digest))
            # The draft this run's tree held is gone: the new derive must
            # write one, not be skipped as an interrupted draft.
            preexisting.discard(job)
            exists = False
        if exists:
            recorded, reason = crestsearch.recorded(folder / job)
            if recorded is None:
                raise ExploreError(_crest_unverified(job, name, reason))
            decision = crestsearch.compare(recorded, identity)
            if decision.kind == "refuse":
                raise ExploreError(_crest_mismatch(job, name, decision))
            if view.finished(job):
                record = exstatus.crest_record(name, identity, view.reader,
                                              folder, "reused", floor)
                if floor is not None and (
                        record["conformers"] is None
                        or record["conformers"] < floor):
                    raise ExploreError(_crest_floor_refusal(
                        job, name, record["conformers"], floor))
                records[name] = record
                reports.append(exstatus.crest_line(name, record))
                continue
            # The search is this one and has not finished: resume it, never
            # derive it again, and ask nothing new.
            lines += [chain.Run(job),
                      chain.Wait(job, plan.timeout('CREST_TIMEOUT'))]
            pending.append((name, identity, floor))
            continue
        # A first derive asks; a consent recorded for this identity answers
        # a resume that was cut between consent and the search folder.
        if name not in accepted and not crestsearch.consent_matches(
                folder, name, identity_digest):
            raise ExploreError(_crest_consent(name, identity))
        consents.append((name, identity_digest))
        lines += [chain.Mkdir("crest"),
                  chain.DeriveCrest(name, plan.solvent, plan.cores,
                                    source=plan.job(name)),
                  chain.Run(job),
                  chain.Wait(job, plan.timeout('CREST_TIMEOUT'))]
        pending.append((name, identity, floor))
    return lines, reports, records, pending, consents


def _crest_progress(line: str) -> None:
    """One chunk's progress line, printed as the chunk ends, on the channel
    the route tier's progress uses: a line kept for the final report reached
    the person only after the whole plan ended, and never when the search
    later died."""
    print(line, file=sys.stderr, flush=True)


def _finish_crest(pending: list, records: dict, reports: list, folder: Path,
                  view) -> None:
    """Read each search the plan ran or resumed once it has finished: its
    conformer count, lowest energy, spread and version go into the plan's
    record and the reuse line's shape. A search below its declared floor is
    marked and the plan goes on: the hours are already spent."""
    for name, identity, floor in pending:
        job = f"crest/{name}"
        if not view.finished(job):
            continue
        record = exstatus.crest_record(name, identity, view.reader, folder,
                                      "ran", floor)
        if floor is not None and (record["conformers"] is None
                                  or record["conformers"] < floor):
            record["state"] = "below_floor"
        records[name] = record
        reports.append(exstatus.crest_line(name, record))


def _plan_dock_steps(plan: chain.Plan, poses: int | None = None) -> list:
    """The xtb docking jobs: a dock line for the conformer pairs the folder
    does not hold yet, then a run and a wait for each `a<N>-b<M>` job that has
    not finished. A finished job docks nothing again, and a raised
    `--conformers` adds only the new ones."""
    folder = plan.tree
    if folder is None:  # a tier's plan always has a view's tree
        raise ExploreError("explore: the plan has no tree")
    base = folder / plan.dock
    lines: list = []
    # The lowest pair always docks, even for rigid partners; the other chosen
    # conformers of either partner join it.
    pairs = plan.pairs()
    missing = [name for name in (pool.pair_name(a, b) for a, b in pairs)
               if not (base / name / "job.xtb").is_file()]
    if missing:
        lines.append(chain.Dock(
            plan.dock_job("A"), plan.dock_job("B"), plan.dock,
            a_points=tuple(a for a, b in pairs if b == 1 and a != 1),
            b_points=tuple(b for a, b in pairs if a == 1 and b != 1),
            solvent=plan.solvent, poses=poses, add=base.exists()))
    for job in _dock_jobs(folder, plan.dock):
        if _xtb_dock_finished(job):
            continue
        name = str(job.relative_to(folder))
        lines.append(chain.Run(name))
        lines.append(chain.Wait(name, plan.timeout('DOCK_TIMEOUT')))
    return lines


def _xtb_dock_finished(job: Path) -> bool:
    try:
        text = (job / "job.out").read_text(errors="replace")
    except OSError:
        return False
    return any(line.strip() == "normal termination of xtb"
               for line in text.splitlines())


def _docked_nfinal(folder: Path, dock: str) -> int | None:
    """The `--nfinal` a finished docking's own job line asks for, or None."""
    for job in _dock_jobs(folder, dock):
        if not _xtb_dock_finished(job):
            continue
        try:
            argv = shlex.split((job / "job.xtb").read_text().strip()
                               .splitlines()[-1])
        except (OSError, IndexError, ValueError):
            continue
        if "--nfinal" in argv:
            try:
                return int(argv[argv.index("--nfinal") + 1])
            except (IndexError, ValueError):
                continue
    return None


def _dock_partners(plan: chain.Plan) -> dict:
    """The two upstream jobs the docking's `a<N>-b<M>` jobs are made from, as
    the request records them: each partner's dock job, relative to the
    Reaction folder and normalised."""
    return {name: os.path.normpath(plan.dock_job(name)) for name in ("A", "B")}


def _verify_dock_partners(folder: Path, plan: chain.Plan,
                          request: exrecords.Request | None) -> None:
    """Refuse to reuse docking work the request does not record as made from
    these two partners' jobs: a folder with `a<N>-b<M>` jobs and no recorded
    partners, or other ones, is not adopted (ADR 0060)."""
    if not _dock_jobs(folder, plan.dock):
        return
    recorded = request.partners if request else None
    expected = _dock_partners(plan)
    if recorded == expected:
        return
    held = ("records no partners" if not isinstance(recorded, dict)
            else f"was made from {recorded}")
    raise ExploreError(
        f"explore --plan: {plan.dock}/request.json {held}, not from "
        f"{expected}: its a<N>-b<M> jobs are not reused; rerun the plan in a "
        "fresh folder")


def _above_ranks(document: Candidates | dict, ceiling,
                  reference: Reference | dict | None) -> set:
    document = as_candidates(document)
    if ceiling is None:
        return set()
    found = set()
    for candidate in document.candidates:
        value = exkept.candidate_reaction_energy(document, candidate,
                                                  reference)
        if value is not None and value > ceiling:
            found.add(candidate["rank"])
    return found


def _plan_pose_count(held: Plan | None, poses) -> int:
    return len(held.poses if held else poses)


def _nested_line(bound: int) -> str:
    """The plan's Nested-fallback bound, as the consent line prints it."""
    if not bound:
        return "nested: none"
    return (f"nested: up to {bound} extra scans (3 per Candidate "
            "shortlisted pose) if the first pass has no hit")


def _dock_jobs(folder: Path, dock: str) -> list[Path]:
    """Every written `a<N>-b<M>` docking job under `folder/dock`."""
    base = folder / dock
    return [job for job in sorted(base.glob("a*-b*"))
            if job.is_dir() and pool.PAIR_JOB.fullmatch(job.name)
            and (job / "job.xtb").is_file()]


def _running_dock_jobs(folder: Path, jobs: list) -> list:
    """The docking jobs a plan must not rewrite or start: those with a live
    program in their own folder when it begins. The
    process table answers, not a fresh output: a mode that cannot see
    processes would call an abandoned job running."""
    snapshot = liveness.ProcessProbe().snapshot()
    running = []
    for job in jobs:
        entry = snapshot.get(job.resolve())
        if entry is not None and entry.alive:
            running.append(str(job.relative_to(folder)))
    return running


def _write_member_xyz(path: Path, atoms, comment: str) -> None:
    path.write_text(exroute.scan_xyz(atoms, comment))


def _optimise_member(binary, member: Path, charge: int, mult: int,  # noqa: PLR0913
                     solvent: str | None, env: dict) -> None:
    """One rigid-pool member's GFN2 optimisation in its own folder, leaving
    `job.xtb`, `job.out` and xtb's `xtbopt.xyz`."""
    command = [str(binary), "job.xyz", "--gfn", "2", "--opt",
               "--namespace", "job",
               "--chrg", str(charge), "--uhf", str(max(0, mult - 1))]
    if solvent:
        command += ["--alpb", solvent]
    (member / "job.xtb").write_text(" ".join(command) + "\n")
    try:
        done = subprocess.run(command, cwd=member, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True,
                              timeout=SCREEN_TIMEOUT_S, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ExploreError(f"explore --plan: {member.relative_to(member.parents[1])}: "
                         f"the member could not be optimised ({exc})") from None
    (member / "job.out").write_text(done.stdout + done.stderr)


def _build_conf_pool(folder: Path, draft, binaries: dict, env: dict,  # noqa: PLR0913
                     solvent: str | None, started: set | None = None) -> None:
    """Build a rigid molecule's `conf/` ensemble from its job geometry: ten
    ETKDG conformers in the job's atom order, each optimised at GFN2. A
    changed molecule or solvent rebuilds it; an unchanged one is reused. The
    molecule is its elements in order and its bond graph, as well as its
    charge, multiplicity, solvent and count, so a same-size isomer rebuilds
    the ensemble."""
    from ..build import ensemble

    if draft.charge is None or draft.mult is None:
        raise ExploreError(f"explore --plan: partners/{draft.name}: the charge and "
                         "multiplicity are not known; the conf ensemble needs both")
    identity = {"schema": 1, "atoms": len(draft.atoms),
                "elements": [atom[0] for atom in draft.atoms],
                "bonds": [list(pair) for pair in draft.bonds],
                "charge": int(draft.charge), "mult": int(draft.mult),
                "solvent": solvent, "count": ensemble.CONFORMERS}
    directory = folder / "conf"
    if directory.is_dir():
        try:
            held = json.loads((directory / "ensemble.json").read_text())
        except (OSError, ValueError):
            held = None
        members = [path for path in directory.iterdir()
                   if path.is_dir() and path.name.isdigit()]
        if held == identity and len(members) == ensemble.CONFORMERS:
            return
        shutil.rmtree(directory)
    directory.mkdir()
    frames = ensemble.conformers(draft.atoms, draft.bonds,
                                 charge=int(draft.charge),
                                 count=ensemble.CONFORMERS)
    run_env = {**env, "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
               "OMP_STACKSIZE": "1G"}
    for number, atoms in enumerate(frames, 1):
        member = directory / str(number)
        member.mkdir()
        _write_member_xyz(member / "job.xyz", atoms,
                          "the member's job geometry")
        if started is not None:
            started.add(str(member.relative_to(folder)))
        _optimise_member(binaries["xtb"], member, int(draft.charge),
                         int(draft.mult), solvent, run_env)
    (directory / "ensemble.json").write_text(
        json.dumps(identity, indent=1) + "\n")


def _one_crest_flags(options: ExploreRequest) -> None:
    """A one-molecule folder has one search, A: a B-named consent or refresh
    is a usage error naming A."""
    _crest_flag_names(options.crest_ok, "--crest-ok", ("A",))
    _crest_flag_names(options.refresh_crest, "--refresh-crest", ("A",))


def _pool_specs(values, partners: int) -> dict:
    """The finished searches a `--pool` run names, by partner: `--pool DIR`
    for a one-molecule plan, and `--pool A=DIR` or `--pool B=DIR`,
    repeatable, for a two-partner one. A bare directory on a pair names no
    partner and is refused with the form it takes (ADR 0028)."""
    found: dict = {}
    for value in values or []:
        text = str(value)
        name, sep, directory = text.partition("=")
        if sep and name.strip().upper() in ("A", "B"):
            name, directory = name.strip().upper(), directory.strip()
            if not directory:
                raise ExploreError(f"explore --plan: --pool {text}: {name}= "
                                 "needs a finished search's directory")
            if partners == 1 and name != "A":
                raise ExploreError("explore --plan: --pool B= names no partner: "
                                 "a one-molecule plan has only A")
        elif partners == 1:
            name, directory = "A", text
        else:
            raise ExploreError(
                "explore --plan: --pool DIR names no partner: a two-partner "
                "plan takes PARTNER=DIR (--pool A=DIR or --pool B=DIR)")
        if name in found:
            raise ExploreError(f"explore --plan: --pool names {name} twice: "
                             "give one finished search per partner")
        found[name] = directory
    return found


def _kept_supplied(folder: Path, old_plan) -> set:
    """The supplied pools an earlier two-partner plan copied in, which a
    replan without `--pool` keeps."""
    pool = (old_plan.pool if old_plan else {}) or {}
    return {name for name in ("A", "B")
            if isinstance(pool.get(name), dict)
            and pool[name].get("source") == "supplied"
            and (folder / "pool" / name / "conformers.xyz").is_file()}


def _pool_differs(folder: Path, name: str | None,
                  search: _SuppliedSearch) -> bool:
    """Whether the search this call names is a different one from the pool the
    folder holds, for partner `name` or the folder's own: its conformers'
    digest decides."""
    directory = folder / "pool" / name if name else folder / "pool"
    previous = exrecords.read_provenance(directory)
    return previous is None or previous.sha256 != search.digest


@dataclass
class _PlanState:
    """What a planning tier and its shared wrapper exchange: the arm and
    environments, the view, the jobs this run started, and the
    things the wrapper needs when a stop or an interrupt ends the tier."""
    started: set = field(default_factory=set)
    notes: list = field(default_factory=list)
    kept: list = field(default_factory=list)
    reference: Reference | None = None
    stopped: str | None = None
    arm: exroute.Arm | None = None
    env: dict | None = None
    job_env: dict | None = None
    view: chain.View | None = None
    binaries: dict = field(default_factory=dict)
    draft: chain.Draft | None = None
    pools: dict = field(default_factory=dict)
    changed_pool: bool = False


def _opened(state: _PlanState) -> tuple:
    """The arm, its two environments and the view `_plan_session` fills in
    before its body runs."""
    if (state.arm is None or state.env is None or state.job_env is None
            or state.view is None):
        raise ExploreError("explore: the plan session did not open")
    return state.arm, state.env, state.job_env, state.view


@contextlib.contextmanager
def _plan_session(options: ExploreRequest, folder: Path, cores: int,
                  document: Candidates | dict,
                  prepare):
    """The wrapper every `--plan` runs in: one arm, one
    view, the SIGTERM/Ctrl-C handler, and one place where a refused run, a
    timeout, a person's stop and an interrupt are handled. `prepare(state)`
    resolves the binaries the tier needs and may read the drafts to
    decide them; `body` is the code between the `with`'s colon.

    A stop is kept as a note and the table is rewritten from what finished;
    a timeout stops the jobs the run started and is a usage error; an
    interrupt stops them and ends the command through `KeyboardInterrupt`,
    so the caller sees 130."""
    state = _PlanState()
    with exroute.interrupt_signals():
        binaries = prepare(state)
        state.binaries = binaries
        state.arm = _plan_arm(options, binaries)
        state.env = state.arm.check_env(folder)
        state.job_env = {**state.env, "OMP_NUM_THREADS": str(cores),
                         "MKL_NUM_THREADS": str(cores),
                         "OMP_STACKSIZE": "1G"}
        state.view = chain.View(chain.Reader(state.arm, folder))
        try:
            try:
                yield state
            finally:
                state.view = None
        except exshared.Refused as stop:
            raise ExploreError(f"explore --plan: {stop}") from None
        except exshared.TimedOut as stop:
            # The jobs this run started are stopped through `orcamon stop`.
            exroute.stop_jobs(state.arm, folder, state.job_env or {},
                              state.started)
            raise ExploreError(f"explore --plan: {stop}") from None
        except exshared.Stopped as stop:
            state.notes.append(str(stop))
            state.stopped = str(stop)
            render_summary(state.arm, folder, document, cores,
                            chosen=state.kept, reference=state.reference)
        except KeyboardInterrupt:
            exroute.stop_jobs(state.arm, folder, state.job_env or {},
                              state.started)
            write_on_stop(lambda: render_summary(
                state.arm, folder, document, cores, chosen=state.kept,
                reference=state.reference))
            raise


def _plan_one(options: ExploreRequest, document: Candidates | dict, path: Path) -> tuple:  # noqa: C901, PLR0912, PLR0915
    """A one-molecule plan: its Start pool is its conformers. A rigid
    molecule's pool is the `conf/` ETKDG ensemble; a flexible one's is its
    one `crest/A` search, read directly; a run given `--pool` uses the
    finished search it names, copied in as a supplied pool. The reference is
    that pool's lowest member, and no docking runs (ADR 0027)."""
    document = as_candidates(document)
    folder = path.parent
    if not any(candidate["screen"] is not None
               for candidate in document.candidates):
        raise ExploreError("explore --plan needs the product screen: run "
                         "--screen --solvent NAME first")
    _one_crest_flags(options)
    core_count = cores(options)
    # The starts are the ones stored by an earlier plan when this call names
    # none, as the two-partner plan keeps them.
    starts = pool.starts(document, options.starts)
    old_plan = exrecords.read_plan(folder)
    named = _pool_specs(options.pool, 1)
    # A supplied pool is this call's when it names one, and the folder's when
    # an earlier plan copied one in.
    supplied = bool(
        named
        or (((old_plan.pool if old_plan else {}) or {}).get("source") == "supplied"
            and (folder / "pool" / "conformers.xyz").is_file()))
    if supplied and (options.crest_ok or options.refresh_crest
                     or options.crest_floor is not None):
        raise ExploreError("explore --plan: a supplied pool runs no conformer "
                         "search, so --crest-ok, --crest-floor and "
                         "--refresh-crest name nothing")
    # A replan keeps the charged-Candidate consent an earlier plan or a
    # stopped one stored, as the two-partner plan does.
    request = exrecords.read_request(folder)
    charged_concerted = bool(options.charged_concerted
                             or (request.charged_concerted if request else False)
                             or (old_plan.charged_concerted if old_plan else False))
    notes: list = []
    kept: list = []
    skipped: list = []
    crossed: list = []
    crest_reports: list = []
    crest_records: dict = {}
    pool_source = "conf"
    ceiling = None
    reference = None
    merged: list = []
    fresh = 0
    poses: list = []
    bound = 0

    def prepare(state):
        reader_arm = exroute.Arm(None, exroute.step_environment())
        try:
            drafts = explanning.drafts_for(reader_arm, folder, document)
        except exshared.ExploreError as exc:
            raise ExploreError(str(exc)) from None
        draft = drafts.get("A")
        if draft is None:
            raise ExploreError("explore --plan: the document names no partner A")
        state.draft = draft
        return _plan_binaries(options, crest=not draft.rigid and not supplied)

    # The request is the plan's first step, before any job.
    exrecords.write_one_request(folder, charged_concerted)
    with _plan_session(options, folder, core_count, document, prepare) as state:
        notes = state.notes
        draft = state.draft
        if draft is None:  # `prepare` stored partner A's draft
            raise ExploreError("explore --plan: the document names no partner A")
        arm, env, job_env, view = _opened(state)
        changed_pool = False
        if supplied:
            if named:
                search = _read_supplied_search(named["A"], draft)
                changed_pool = _pool_differs(folder, None, search)
                _copy_supplied_pool(folder, None, search, draft)
            pool_source = "supplied"
            poses = expools.supplied_pool(folder / "pool")
            if not poses:
                raise ExploreError("explore --plan: the supplied pool holds no "
                                 "frame that states an energy")
        elif draft.rigid:
            _build_conf_pool(folder, draft, state.binaries, job_env,
                             document.solvent, state.started)
            poses = expools.conf_pool(folder / "conf")
            if not poses:
                raise ExploreError("explore --plan: the conf ensemble holds no "
                                 "member whose optimisation kept its bonds")
        else:
            pool_source = "crest/A"
            poses = _one_crest_pool(options, document, folder, view, arm,
                                    job_env, draft, core_count, notes,
                                    crest_reports, crest_records,
                                    state.started)
        old_reference = exrecords.read_reference(folder)
        if changed_pool:
            # A different supplied pool is a different zero: the reference is
            # rewritten from it, as a first plan writes it.
            old_reference = None
        how_ceiling = _how_ceiling(options, document)
        ceiling = (options.ceiling if options.ceiling is not None
                   else (document.ceiling
                         if document.ceiling is not None
                         else DEFAULT_CEILING))
        before = _above_ranks(document, ceiling, old_reference)
        reference = old_reference
        if reference is None:
            lowest = min(poses, key=lambda pose: pose.energy_eh)
            if pool_source == "supplied":
                job, source = "pool", "supplied"
            elif draft.rigid:
                job, source = "conf", "conf"
            else:
                job, source = "crest/A", "crest"
            reference = exrecords.write_reference(
                folder, exrecords.reference_record(document, [{
                    "label": "A", "job": job, "source": source,
                    "energy_eh": lowest.energy_eh}]))
        state.reference = reference
        explanning.mark(document, ceiling, reference)
        # `--poses` and `--conformers` are option provenance: a one-molecule
        # plan applies neither, and no default is recorded for them.
        _record_consent(document, {
            "ceiling": how_ceiling,
            "poses": (consent.SUPPLIED if options.poses is not None else None),
            "conformers": (consent.SUPPLIED if options.conformers is not None
                           else None)},
            _accepted_searches(_OneCrestPlan(draft, document.solvent, core_count),
                               folder) if pool_source == "crest/A" else [])
        write_candidates(path, document)
        crossed = sorted(_above_ranks(document, ceiling, reference) - before)
        kept = exkept.chosen(document, ceiling,
                              bool(document.open_shell), reference)
        state.kept = kept
        sets = {}
        for candidate in kept:
            refused = exroute.write_set(arm, folder, env, view,
                                        document, candidate)
            if refused:
                notes.append(f"c{candidate['rank']}: {refused}")
                continue
            try:
                sets[candidate["rank"]] = read_set(
                    folder / f"c{candidate['rank']}" / "set.json")
            except (OSError, bondset.SetFileError) as exc:
                notes.append(f"c{candidate['rank']}: {exc}")
        scans, skipped = explanning.plan_scans(
            document, sets, poses, starts, charged_concerted, tree=folder)
        bound = explanning.nested_bound(document, sets, poses, starts)
        old = exrecords.read_plan(folder)
        merged, fresh = explanning.merged_scans(
            old.scans if old else [], scans)
        exrecords.write_plan(folder, {
            "schema": exshared.PLAN_SCHEMA,
            "solvent": document.solvent,
            "ceiling": ceiling,
            "starts": starts,
            "pool": {"source": pool_source},
            "poses": exrecords.pose_entries(poses),
            "scans": merged,
            "charged_skipped": skipped,
            "charged_concerted": charged_concerted,
            "conformers": len(poses),
            "crest": crest_records,
            "nested_bound": bound,
        })
        render_summary(arm, folder, document, core_count, chosen=kept,
                        reference=reference)
    stopped = state.stopped
    kept_plan = exrecords.read_plan(folder)
    if stopped is not None:
        merged = (kept_plan.scans if kept_plan else []) or merged
        fresh = 0
        poses = (kept_plan.poses if kept_plan else []) or poses
    record = exkept.pool_record(folder, pool_source)
    bound = (kept_plan.nested_bound if kept_plan else bound)
    one_bond = sum(1 for scan in merged if scan["kind"] == "one-bond")
    concerted = sum(1 for scan in merged if scan["kind"] == "concerted")
    proton = sum(1 for scan in merged if scan["kind"] == "proton-transfer")
    pool_lines = (list(crest_reports) if pool_source == "crest/A"
                  else [explanning.pool_line(record)])
    lines = [*pool_lines,
             consent.line(consent.report(document)),
             f"plan: {len(merged)} scans ({one_bond} one-bond, {concerted} "
             f"concerted, {proton} proton-transfer) · "
             f"{_plan_pose_count(kept_plan, poses)} poses "
             f"· {len(kept)} Candidates",
             f"new scans: {fresh}",
             _nested_line(bound)]
    if skipped:
        lines.append("charged, no concerted/nested scan: "
                     + ", ".join(f"c{rank}" for rank in skipped)
                     + " (--charged-concerted includes them)")
    if crossed:
        lines.append("crossed the ceiling with the reference: "
                     + ", ".join(f"c{rank}" for rank in crossed))
    lines += [f"note: {note}" for note in notes]
    extra = {"ceiling": ceiling, "starts": starts,
             "poses": _plan_pose_count(kept_plan, poses),
             "pose_labels": [entry.get("label") for entry in
                             ((kept_plan.poses if kept_plan else []))],
             "scans": merged, "new_scans": fresh,
             "charged_skipped": skipped,
             "charged_concerted": charged_concerted,
             "crossed_ceiling": crossed, "notes": notes,
             "pool": record, "crest": crest_records,
             "nested_bound": bound, "consent": consent.report(document)}
    if stopped is not None:
        extra["stopped"] = stopped
    return lines, extra


def _composition(elements) -> str:
    """A molecule's formula, as `C70H63O1`: the elements in first-seen order
    with their counts, for the refusal that names two different molecules."""
    counts: dict = {}
    for element in elements:
        counts[element] = counts.get(element, 0) + 1
    return "".join(f"{element}{count}" for element, count in counts.items())


def _xyz_frames(text: str) -> list:
    """A concatenated xyz file's frames, each its comment and its atom rows in
    the file's own order, so a supplied pool keeps every row it was given."""
    lines = text.splitlines()
    frames: list = []
    index = 0
    while index < len(lines):
        if not lines[index].strip():
            index += 1
            continue
        try:
            count = int(lines[index].strip())
        except ValueError:
            raise ValueError(f"line {index + 1} is not an atom count") from None
        comment = lines[index + 1] if index + 1 < len(lines) else ""
        rows = lines[index + 2:index + 2 + count]
        if len(rows) != count:
            raise ValueError(f"frame {len(frames) + 1} is short of {count} "
                             "atoms")
        frames.append((comment, rows))
        index += 2 + count
    return frames


def _row_atoms(rows) -> list:
    atoms = []
    for row in rows:
        parts = row.split()
        atoms.append((parts[0], float(parts[1]), float(parts[2]),
                      float(parts[3])))
    return atoms


@dataclass
class _SuppliedSearch:
    """A finished search read as a pool: its frames renumbered into the
    molecule's own atom order, and what its own inputs say it is."""
    given: str
    source: Path
    text: str
    digest: str
    conformers: int
    lowest: float
    renumbered: bool
    identity: dict | None
    identity_reason: str | None
    document: dict
    crest_version: str | None


def _read_supplied_search(given: str, draft) -> _SuppliedSearch:  # noqa: C901
    """Read the finished search `given` names as `draft`'s pool: its frames,
    checked against the molecule's elements and bond graph and renumbered into
    the molecule's own atom order when the search wrote another one. A search
    of another molecule, of no frame, or with no energy in any frame is
    refused; nothing is written (ADR 0028)."""
    from . import graph as graphs
    from .geometry import bonds

    source = Path(given).expanduser()
    if not source.is_absolute():
        source = Path.cwd() / source
    frames_path = source / "crest_conformers.xyz"
    if not frames_path.is_file():
        raise ExploreError(f"explore --plan: {source} holds no crest_conformers.xyz: "
                         "--pool takes a finished conformer search")
    try:
        raw = frames_path.read_text()
        frames = _xyz_frames(raw)
        atoms = [_row_atoms(rows) for _comment, rows in frames]
    except (OSError, ValueError, IndexError) as exc:
        raise ExploreError(f"explore --plan: {frames_path} cannot be read "
                         f"({exc})") from None
    if not frames:
        raise ExploreError(f"explore --plan: {frames_path} holds no conformer")
    wanted = [atom[0] for atom in draft.atoms]
    observed = [atom[0] for atom in atoms[0]]
    if sorted(observed) != sorted(wanted):
        raise ExploreError(
            f"explore --plan: {frames_path}: the search is of another "
            f"molecule: its frame holds {len(observed)} atoms "
            f"({_composition(observed)}) and this molecule holds "
            f"{len(wanted)} atoms ({_composition(wanted)})")
    plan_graph = graphs.graph(
        wanted, [(i, j, "") for i, j in bonds(draft.atoms)])
    frame_graph = graphs.graph(
        observed, [(i, j, "") for i, j in bonds(atoms[0])])
    mapping = (list(range(len(plan_graph)))
               if graphs.identity_isomorphism(plan_graph, frame_graph)
               else next(iter(graphs.mappings(plan_graph, frame_graph)), None))
    if mapping is None:
        raise ExploreError(
            f"explore --plan: {frames_path}: the search's bond graph is not "
            "this molecule's, so its conformers cannot start a scan")
    energies = []
    for comment, _rows in frames:
        try:
            energies.append(float(str(comment).split()[0]))
        except (ValueError, IndexError):
            continue
    if not energies:
        raise ExploreError(f"explore --plan: {frames_path}: no frame states an "
                         "energy")
    written = []
    for comment, rows in frames:
        order = rows if mapping == list(range(len(mapping))) else [
            rows[mapping[index]] for index in range(len(mapping))]
        written.append(f"{len(order)}\n{comment}\n" + "\n".join(order) + "\n")
    text = "".join(written)
    identity, reason = crestsearch.recorded(source)
    # A search whose whole identity cannot be read still says what `job.toml`
    # names for its runtype and constraints: the line claims that much, and
    # the record says the identity itself was unreadable.
    return _SuppliedSearch(
        given=given, source=source, text=text,
        digest=hashlib.sha256(text.encode()).hexdigest(),
        conformers=len(energies), lowest=min(energies),
        renumbered=mapping != list(range(len(mapping))),
        identity=identity, identity_reason=reason,
        document=cresttoml.read(source / "job.toml") or {},
        crest_version=crestsearch.version(source))


def _copy_supplied_pool(folder: Path, name: str | None,
                        search: _SuppliedSearch, draft) -> None:
    """Copy a read search into `folder/pool/` as the folder's supplied pool,
    or into `folder/pool/<name>/` as one partner's, and record where it came
    from in its `provenance.json`: the search's path, frame count, lowest
    energy, the file's digest, the identity its own inputs carry (or the
    reason they cannot be read) and the note that it is not the plan's own
    search. It also records the molecule's own charge and multiplicity, which
    a pool has no job input for the docking to read."""
    directory = folder / "pool" / name if name else folder / "pool"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "conformers.xyz").write_text(search.text)
    identity = search.identity
    document = search.document
    exrecords.write_provenance(directory, exrecords.Provenance(
        schema=1,
        source=str(search.source),
        given=search.given,
        conformers=search.conformers,
        lowest_eh=search.lowest,
        sha256=search.digest,
        renumbered=search.renumbered,
        identity="read" if identity is not None else "unreadable",
        identity_reason=search.identity_reason,
        runtype=(identity or {}).get("runtype") or (
            cresttoml.runtype(document) if document else None),
        levels=(identity or {}).get("levels") or (
            cresttoml.levels(document) or None),
        quick=(identity or {}).get("quick"),
        constraints=(identity or {}).get("constraints") or (
            document.get("constraints") if document else None),
        crest_version=search.crest_version,
        note="supplied; not the plan's own search",
        charge=draft.charge, mult=draft.mult))


def _one_crest_pool(options: ExploreRequest, document: Candidates | dict, folder: Path, view, arm,  # noqa: PLR0913
                    job_env: dict, draft, cores: int, notes: list,
                    reports: list, records: dict, started: set) -> list:
    """A flexible one-molecule pool: run or reuse its one `crest/A` search
    through's identity, consent and floor, then read its conformers
    directly. The jobs it starts go into `started`, so the shared plan
    wrapper can stop them on a timeout or an interrupt."""
    document = as_candidates(document)
    one_plan = _OneCrestPlan(draft, document.solvent, cores)
    preexisting = exroute.preexisting_jobs(folder)
    old_plan = exrecords.read_plan(folder)
    (crest_steps, found_reports, found_records, pending,
     consents) = _plan_crest(options, one_plan, folder, view, preexisting,
                             old_plan)
    reports.extend(found_reports)
    records.update(found_records)
    for name, identity_digest in consents:
        crestsearch.write_consent(folder, name, identity_digest)
    if crest_steps:
        failure = exroute.drive(arm, folder, job_env, view, crest_steps,
                                preexisting, on_start=started.add,
                                chunked={"crest/A"},
                                on_chunk=_crest_progress)
        if failure is not None:
            notes.append(f"crest: {failure.reason}")
    if not view.finished("crest/A"):
        detail = "; ".join(notes)
        raise ExploreError("explore --plan: CREST did not finish for crest/A"
                         + (f": {detail}" if detail else ""))
    _finish_crest(pending, records, reports, folder, view)
    poses = expools.crest_pool(folder / "crest" / "A")
    if not poses:
        raise ExploreError("explore --plan: crest/A holds no conformer")
    return poses


def run_plan(options: ExploreRequest, document: Candidates | dict, path: Path) -> tuple:
    """The plan tier, holding the folder's route record while it runs, so a
    second writing tier refuses during CREST and the docking too."""
    exroute.write_route_pid(path.parent, kind="plan")
    try:
        return _plan_steps(options, document, path)
    finally:
        exroute.clear_route_pid(path.parent)


def _plan_steps(options: ExploreRequest, document: Candidates | dict, path: Path) -> tuple:  # noqa: C901, PLR0912, PLR0915
    """The planning tier: CREST on the partners, the reference, the ceiling
    re-marked with it, and the xtb docking, then each kept Candidate's scans.
    It starts no ORCA job and writes `plan.json`.

    A stored `starts` is the plan's when no `--starts` is given, `--poses`
    cannot differ from a finished docking, and a docking that does not finish
    stops the plan with a non-zero exit and no `plan.json` (-22, 36 and 39). A
    person's stop still exits as a stop and rewrites
    `explore.md` from what finished."""
    document = as_candidates(document)
    folder = path.parent
    if len(document.partners) == 1:
        return _plan_one(options, document, path)
    named = _pool_specs(options.pool, 2)
    if not any(candidate["screen"] is not None
               for candidate in document.candidates):
        raise ExploreError("explore --plan needs the product screen: run "
                         "--screen --solvent NAME first")
    core_count = cores(options)
    notes: list = []
    starts = options.starts if options.starts is not None else int(
        document.starts or 2)
    starts = max(1, starts)
    old_plan = exrecords.read_plan(folder)
    # A supplied partner's search is not this plan's to run, whether this
    # call names it or an earlier plan copied it in.
    supplied = set(named) | _kept_supplied(folder, old_plan)
    for flag, values in (("--crest-ok", options.crest_ok),
                         ("--refresh-crest", options.refresh_crest)):
        refuse = _crest_flag_names(values, flag, ("A", "B")) & supplied
        if refuse:
            raise ExploreError(
                f"explore --plan: {flag} {', '.join(sorted(refuse))} names a "
                "supplied pool, which runs no conformer search")
    dock = (explanning.docking_name(document, document.candidates[0])
            if document.candidates else "dock")
    request = exrecords.read_request(folder / dock)
    stored_conformers = (_requested(request.conformers if request else None)
                         or (old_plan.conformers if old_plan else None))
    conformers = (options.conformers if options.conformers is not None
                  else stored_conformers or chain.DEFAULT_CONFORMERS)
    charged_concerted = bool(options.charged_concerted
                             or (request.charged_concerted if request else False)
                             or (old_plan.charged_concerted if old_plan else False))
    dock_jobs = _dock_jobs(folder, dock)
    any_dock_finished = any(_xtb_dock_finished(job) for job in dock_jobs)
    docked = _docked_nfinal(folder, dock)
    if options.poses is not None and docked is not None and docked != options.poses:
        raise ExploreError(f"explore --plan: --poses {options.poses} differs from "
                         f"the finished docking's --nfinal {docked}; the "
                         "docking is not redone")
    stored_poses = _requested(request.poses if request else None) or docked
    dock_poses = (options.poses if options.poses is not None
                  else stored_poses or 15)
    lower_cap = (options.conformers is not None and stored_conformers is not None
                 and options.conformers < stored_conformers)
    if lower_cap and any_dock_finished:
        # A lower cap rewrites only a docking where no job finished: anything
        # partly or fully finished holds poses a plan may rest on.
        raise ExploreError(
            f"explore --plan: --conformers {options.conformers} is below the "
            f"docking's --conformers {stored_conformers} and it has finished "
            "jobs; the docking is not redone")
    # Nothing finished is reused when --poses or a lower cap rewrites an
    # unfinished docking: its jobs are made again at N.
    rewrite_dock = ((options.poses is not None and docked is None)
                    or (lower_cap and not any_dock_finished))
    merged: list = []
    fresh = 0
    poses: list = []
    bound = 0
    kept: list = []
    skipped: list = []
    crossed: list = []
    ceiling, reference = None, None
    crest_reports: list = []
    crest_records: dict = {}
    partner_pools: dict = {}

    def prepare(state):
        reader_arm = exroute.Arm(None, exroute.step_environment())
        try:
            drafts = explanning.drafts_for(reader_arm, folder, document)
        except exshared.ExploreError as exc:
            raise ExploreError(str(exc)) from None
        for name in sorted(supplied):
            if name not in drafts:
                raise ExploreError(
                    f"explore --plan: the document names no partner {name}")
            if drafts[name].rigid:
                raise ExploreError(
                    f"explore --plan: {name} is rigid, and its own draft is "
                    "already its pose: --pool supplies a conformer search")
        derived = [name for name in ("A", "B")
                   if name in drafts and not drafts[name].rigid
                   and name not in supplied]
        # A supplied search is read before any search is decided: a refusal
        # of it leaves the folder as it was.
        state.pools = {name: _read_supplied_search(named[name], drafts[name])
                       for name in sorted(named)}
        state.changed_pool = any(_pool_differs(folder, name, search)
                                 for name, search in state.pools.items())
        # Before a binary is probed or anything is written: the plan reuses
        # the folder's docking only if it was made from these partners.
        if not (rewrite_dock or state.changed_pool):
            _verify_dock_partners(folder, _named_crew(
                document, drafts, supplied), request)
        return _plan_binaries(options, crest=bool(derived))

    with _plan_session(options, folder, core_count, document,
                       prepare) as state:
        arm, env, job_env = state.arm, state.env, state.job_env
        view = state.view
        notes = state.notes
        started = state.started
        changed_pool = state.changed_pool
        rewrite_dock = rewrite_dock or changed_pool
        if rewrite_dock:
            running = _running_dock_jobs(
                folder, _dock_jobs(folder, dock))
            if running:
                raise ExploreError(
                    "explore --plan: the docking is running ("
                    + ", ".join(running)
                    + "); the docking is not redone")
        try:
            plan = _plan_crew(document, view, core_count, conformers, supplied)
        except exshared.ExploreError as exc:
            raise ExploreError(str(exc)) from None
        # Each partner's own pool: a supplied search the folder copied in, a
        # search this plan derives, or a rigid partner's own draft.
        partner_pools = {
            name: {"source": ("supplied" if name in supplied
                              else "rigid" if plan.drafts[name].rigid
                              else "derived")}
            for name in ("A", "B") if name in plan.drafts}
        if (options.crest_floor is not None and supplied
                and not _crest_names(plan)):
            raise ExploreError(
                "explore --plan: --crest-floor names no conformer search: "
                "every flexible partner's pool is supplied")
        # The request is the plan's first step, before CREST:
        # a plan stopped in the long search still resumes with
        # the cap it was asked for.
        preexisting = exroute.preexisting_jobs(folder)
        (crest_steps, crest_reports, crest_records,
         crest_pending, crest_consents) = _plan_crest(
            options, plan, folder, view, preexisting, old_plan)
        # Every search is decided: only now does the plan
        # write or delete anything.
        if rewrite_dock and (folder / dock).exists():
            shutil.rmtree(folder / dock)
        for name, search in state.pools.items():
            _copy_supplied_pool(folder, name, search, plan.drafts[name])
        for name, identity_digest in crest_consents:
            crestsearch.write_consent(folder, name,
                                      identity_digest)
        exrecords.write_request(folder / plan.dock, conformers,
                              dock_poses, charged_concerted,
                              _dock_partners(plan))
        if crest_steps:
            failure = exroute.drive(arm, folder, job_env, view,
                                    crest_steps, preexisting,
                                    on_start=started.add,
                                    chunked={f"crest/{name}"
                                             for name in
                                             _crest_names(plan)},
                                    on_chunk=_crest_progress)
            if failure is not None:
                notes.append(f"crest: {failure.reason}")
        unfinished = [
            f"crest/{name}" for name in _crest_names(plan)
            if not view.finished(f"crest/{name}")]
        if unfinished:
            detail = "; ".join(notes)
            raise ExploreError(
                "explore --plan: CREST did not finish for "
                + ", ".join(unfinished)
                + (f": {detail}" if detail else ""))
        _finish_crest(crest_pending, crest_records,
                      crest_reports, folder, view)
        old_reference = exrecords.read_reference(folder)
        if changed_pool:
            # A different supplied pool is a different zero: the reference is
            # rewritten from it, as a first plan writes it.
            old_reference = None
        reference = state.reference = old_reference
        if reference is None:
            try:
                reference = _make_reference(
                    arm, folder, document, state.binaries, env, supplied)
            except _ReferenceNotReady as exc:
                notes.append(f"reference: "
                             f"{' '.join(str(exc).split())}")
        state.reference = reference
        mapped = exkept.one_consent(document)
        how_ceiling = None if mapped else _how_ceiling(options, document)
        ceiling = None if mapped else (
            options.ceiling if options.ceiling is not None
            else (document.ceiling
                  if document.ceiling is not None
                  else DEFAULT_CEILING))
        before = _above_ranks(document, ceiling,
                              old_reference)
        if ceiling is not None:
            explanning.mark(document, ceiling, reference)
        _record_consent(document, {
            "ceiling": how_ceiling,
            "poses": (consent.SUPPLIED if options.poses is not None
                      else None if stored_poses else consent.DEFAULT),
            "conformers": (consent.SUPPLIED if options.conformers is not None
                           else None if stored_conformers
                           else consent.DEFAULT)},
            _accepted_searches(plan, folder))
        write_candidates(path, document)
        crossed = sorted(_above_ranks(
            document, ceiling, reference) - before)
        dock_failures = []
        for _step in range(2):
            lines = _plan_dock_steps(plan, dock_poses)
            if not lines:
                break
            failure = exroute.drive(
                arm, folder, job_env, view, lines, preexisting,
                on_start=started.add)
            if failure is not None:
                dock_failures.append(failure)
                notes.append(f"dock: {failure.reason}")
                break
        jobs = _dock_jobs(folder, plan.dock)
        unfinished_jobs = [job for job in jobs
                           if not _xtb_dock_finished(job)]
        if not jobs or unfinished_jobs:
            names = (", ".join(str(job.relative_to(folder))
                               for job in unfinished_jobs)
                     or plan.dock)
            if any(failure.kind == "killed"
                   for failure in dock_failures):
                notes.append(f"the docking needs {XTB_DOCK_BUILD}")
            detail = "; ".join(notes)
            raise ExploreError(
                f"explore --plan: the docking did not finish "
                f"({names})" + (f": {detail}" if detail
                                else ""))
        kept = state.kept = exkept.chosen(
            document, ceiling, bool(document.open_shell),
            reference)
        sets = {}
        for candidate in kept:
            refused = exroute.write_set(arm, folder, env, view,
                                        document, candidate)
            if refused:
                notes.append(f"c{candidate['rank']}: "
                             f"{refused}")
                continue
            try:
                sets[candidate["rank"]] = read_set(
                    folder / f"c{candidate['rank']}"
                    / "set.json")
            except (OSError, bondset.SetFileError) as exc:
                notes.append(f"c{candidate['rank']}: {exc}")
        poses = expools.dock_pool(folder / plan.dock)
        scans, skipped = explanning.plan_scans(
            document, sets, poses, starts, charged_concerted)
        bound = explanning.nested_bound(document, sets, poses, starts)
        old = exrecords.read_plan(folder)
        merged, fresh = explanning.merged_scans(
            old.scans if old else [], scans)
        exrecords.write_plan(folder, {
            "schema": exshared.PLAN_SCHEMA,
            "solvent": document.solvent,
            "ceiling": ceiling,
            "starts": starts,
            "pool": partner_pools,
            "poses": exrecords.pose_entries(poses),
            "scans": merged,
            "charged_skipped": skipped,
            "charged_concerted": charged_concerted,
            "conformers": conformers,
            "crest": crest_records,
            "nested_bound": bound,
        })
        render_summary(arm, folder, document, core_count,
                        chosen=kept, reference=reference)
    stopped = state.stopped
    kept_plan = exrecords.read_plan(folder)
    if stopped is not None:
        merged = (kept_plan.scans if kept_plan else []) or merged
        fresh = 0
        poses = (kept_plan.poses if kept_plan else []) or poses
    bound = (kept_plan.nested_bound if kept_plan else bound)
    records = {name: exkept.pool_record(folder, entry["source"], name=name)
               for name, entry in partner_pools.items()}
    one_bond = sum(1 for scan in merged if scan["kind"] == "one-bond")
    concerted = sum(1 for scan in merged if scan["kind"] == "concerted")
    proton = sum(1 for scan in merged if scan["kind"] == "proton-transfer")
    pool_lines = [explanning.pool_line(records[name], name)
                  for name in ("A", "B") if name in supplied]
    lines = [*pool_lines, *crest_reports,
             consent.line(consent.report(document)),
             f"plan: {len(merged)} scans ({one_bond} one-bond, {concerted} "
             f"concerted, {proton} proton-transfer) \u00b7 "
             f"{_plan_pose_count(kept_plan, poses)} poses "
             f"\u00b7 {len(kept)} Candidates",
             f"new scans: {fresh}",
             _nested_line(bound)]
    if skipped:
        lines.append("charged, no concerted/nested scan: "
                     + ", ".join(f"c{rank}" for rank in skipped)
                     + " (--charged-concerted includes them)")
    if crossed:
        lines.append("crossed the ceiling with the reference: "
                     + ", ".join(f"c{rank}" for rank in crossed))
    lines += [f"note: {note}" for note in notes]
    extra = {"ceiling": ceiling, "starts": starts,
             "poses": _plan_pose_count(kept_plan, poses),
             "pose_labels": [entry.get("label") for entry in
                             ((kept_plan.poses if kept_plan else []))],
             "scans": merged, "new_scans": fresh,
             "charged_skipped": skipped,
             "charged_concerted": charged_concerted,
             "crossed_ceiling": crossed, "notes": notes,
             "pool": records,
             "crest": crest_records,
             "nested_bound": bound, "consent": consent.report(document)}
    if stopped is not None:
        extra["stopped"] = stopped
    return lines, extra

class _ReferenceNotReady(Exception):
    """The reference cannot be made now: an unfinished CREST job, an xtb
    failure, or a partner with no SMILES. No file is written and the next
    call tries again."""


def _make_reference(arm, folder: Path, document: Candidates | dict, binaries: dict,  # noqa: PLR0913
                    env: dict, supplied=()) -> Reference:
    """Make `reference.json` from each partner's own energy: a flexible
    partner's lowest CREST conformer, read directly, and a rigid partner's
    internal xtb optimisation in a temporary folder, as the screen does. A
    supplied partner's is its copied pool's lowest frame (ADR 0028)."""
    from ..build import screen as chemistry

    document = as_candidates(document)
    reader = chain.Reader(arm, folder)
    drafts = explanning.drafts_for(arm, folder, document)
    jobs = explanning.partner_jobs(document)
    partners = []
    for position, item in enumerate(document.partners):
        name = "A" if position == 0 else "B"
        if drafts[name].rigid:
            try:
                forms = partner_forms(item, chemistry)
            except ExploreError as exc:
                raise _ReferenceNotReady(str(exc)) from None
            results = [optimise(binaries["xtb"], found,
                                 document.solvent, env)
                       for found in forms]
            kept = [result for result in results
                    if result is not None and result["converged"]
                    and result["energy"] is not None]
            if not kept:
                # An xtb cut at its cycle limit still prints a total
                # energy; it must not become the run's zero.
                if all(result is not None and result["energy"] is not None
                       for result in results):
                    raise _ReferenceNotReady(
                        f"partner {item['label']} did not converge")
                raise _ReferenceNotReady(
                    f"partner {item['label']} could not be optimised")
            partners.append({"label": item["label"], "job": jobs[name],
                             "source": "xtb",
                             "energy_eh": min(result["energy"]
                                              for result in kept)})
        else:
            if name in supplied:
                poses = expools.supplied_pool(folder / "pool" / name)
                if not poses:
                    raise _ReferenceNotReady(
                        f"pool/{name} holds no frame that states an energy")
                partners.append({"label": item["label"], "job": f"pool/{name}",
                                 "source": "supplied",
                                 "energy_eh": min(pose.energy_eh
                                                  for pose in poses)})
                continue
            crest = f"crest/{name}"
            if not chain.View(reader).finished(crest):
                raise _ReferenceNotReady(
                    f"{crest} is not finished, so its lowest conformer is "
                    "not there")
            energy = exstatus.crest_lowest(reader, crest)
            if energy is None:
                raise _ReferenceNotReady(f"{crest} has no lowest conformer")
            partners.append({"label": item["label"], "job": crest,
                             "source": "crest", "energy_eh": energy})
    return exrecords.write_reference(
        folder, exrecords.reference_record(document, partners))
