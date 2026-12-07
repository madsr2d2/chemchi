"""The exploration's planning tier: the binaries it runs, the conformer
searches it derives, resumes and verifies, the start pool it builds, the
reference it makes and the grids it plans into the step's plan.

It starts no ORCA job; a one-molecule plan's pool is its conformers, and a
two-partner plan builds each Candidate's Aligned ECs from the partners'
conformers and docks nothing.
"""
from __future__ import annotations

import contextlib
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import chain, crestsearch, cresttoml
from . import pot_manifest as pmanifest
from . import pot_records as exrecords
from . import pot_runtime as exruntime
from . import pot_shared as exshared
from . import pot_status as exstatus
from . import pot_descriptors as exdescriptors
from . import pot_drivers as exdrivers
from . import pot_priority as expriority
from . import pot_grid as exgrid, pot_pools as expools
from . import pot_aligned as explaligned
from . import pool, runner
from .pot_optimise import SPECIES_TIMEOUT_S, optimise, partner_forms
from . import consent
from .candidates import Candidates, as_candidates
from .pot_records import (Plan, Reference, as_plan, write_candidates)
from .pot_runtime import (PotStepRequest, cores, environment,
                              plan_solvent)
from .pot_shared import DEFAULT_CEILING, POOLS, PotStepError, pool_job
from .pot_folder import ReactionFolder, write_on_stop
from .geometry import bonds, read_xyz
from .orca_input import parse_input


def route_binaries(options: PotStepRequest, crest: bool = True, *,
                   orca: bool = True) -> dict:
    """The ORCA (when `orca` is true), xtb and, when the tier runs a search,
    CREST a tier runs, by flag or by the person's own variables, as `run`
    resolves them. Planning tiers pass `orca=False` since they start no ORCA
    job."""
    env_path, env = environment(options)
    found: dict[str, Path | None] = {}
    try:
        if orca:
            found["ORCA"] = runner.find_orca(options.orca, env=env,
                                             env_file=env_path)
        found["xtb"] = runner.find_program("xtb", explicit=options.xtb,
                                           env=env, env_file=env_path)
        found["CREST"] = (runner.find_program("crest", explicit=options.crest,
                                              env=env, env_file=env_path)
                          if crest else None)
        return found
    except (runner.RunError, OSError) as exc:
        if orca:
            wanted = "ORCA, xtb and CREST" if crest else "ORCA and xtb"
            raise PotStepError(f"an exploration's chain needs {wanted} ({exc})") from None
        wanted = "xtb and CREST" if crest else "xtb"
        raise PotStepError(f"pot ts needs {wanted} ({exc})") from None


def route_arm(options: PotStepRequest, binaries: dict):
    """The tier's arm: an environment naming the resolved binaries. `XTBEXE`
    is resolved in `run`'s order -- the process, else the root's
    `.chemchi.env`, else the xtb binary -- so a project's wrapper reaches an
    ORCA job's xtb."""
    env = exruntime.step_environment()
    if binaries.get("ORCA") is not None:
        env["CHEMCHI_ORCA"] = str(binaries["ORCA"])
    env["CHEMCHI_XTB"] = str(binaries["xtb"])
    if binaries.get("CREST") is not None:
        env["CHEMCHI_CREST"] = str(binaries["CREST"])
    _env_path, resolved = environment(options)
    env["XTBEXE"] = resolved.get("XTBEXE") or str(binaries["xtb"])
    return exruntime.Arm(None, env)


def drafts_for(arm: chain.ArmLike, tree: Path | str,
               document: Candidates | dict) -> dict:
    """The partner drafts the CREST tier reads, taken from the jobs the
    Reaction folder already holds: A and B for two partners, A alone for one
    molecule."""
    document = as_candidates(document)
    reader = chain.Reader(arm, tree)
    jobs = exrecords.partner_jobs(document)
    found = {}
    for name, partner in zip(("A", "B"), document.partners):
        job = jobs[name]
        shown = reader.geom(job) or {}
        atoms = [(atom[0], atom[1], atom[2], atom[3])
                 for atom in shown.get("atoms") or []]
        if not atoms:
            raise PotStepError(f"{job}: the partner's geometry cannot be read")
        data = (reader.input(job) or {}).get("input") or {}
        reactivity = reader.reactivity(job) or {}
        rigid = bool((reactivity.get("flexibility") or {}).get("rigid", True))
        found[name] = chain.Draft(name, partner.get("smiles") or "",
                                  data.get("charge"), data.get("mult"), atoms,
                                  bonds(atoms), rigid)
    return found


# The gridless starts and the notes a plan's text names one by one; the rest
# are counted, and `--json` lists them all.
PLAN_TAIL_SHOWN = 5


def plan_tail_lines(no_grid: list[str], notes: list[str]) -> list[str]:
    """The end of a plan's text: one line naming the starts that got no grid,
    and one line per note, each at most `PLAN_TAIL_SHOWN` named and the rest
    counted, so the plan stays a few lines however many Candidates it holds."""
    lines = []
    if no_grid:
        more = len(no_grid) - PLAN_TAIL_SHOWN
        lines.append("no grid: " + ", ".join(no_grid[:PLAN_TAIL_SHOWN])
                     + (f" and {more} more" if more > 0 else ""))
    lines += [f"note: {note}" for note in notes[:PLAN_TAIL_SHOWN]]
    if len(notes) > PLAN_TAIL_SHOWN:
        lines.append(f"note: {len(notes) - PLAN_TAIL_SHOWN} more in --json's notes")
    return lines


def _candidate_sets(folder: Path, document: Candidates, kept: list,
                    notes: list) -> dict:
    """Each kept Candidate's set by rank: the step's partners with the
    Candidate's changes."""
    return {candidate["rank"]: exrecords.candidate_set(document, candidate)
            for candidate in kept}


def _plan_crew(document: Candidates | dict, view, cores: int,
               supplied=()) -> chain.Plan:
    """The CREST tier's plan: the partners' drafts and jobs and the run's
    solvent; it needs no Candidate. `supplied` names the partners whose
    conformers are a finished search the folder holds."""
    document = as_candidates(document)
    return chain.Plan(
        document.solvent,
        drafts_for(view.reader.arm, view.reader.tree, document),
        view, cores, timeout=exshared.plan_timeout,
        jobs=exrecords.partner_jobs(document), supplied=supplied)


def _crest_names(plan: chain.Plan) -> list[str]:
    """The partners whose search the plan decides: a rigid partner has no
    CREST search at all, and a supplied partner's conformers were copied from
    a finished search."""
    return [name for name in ("A", "B")
            if name in plan.drafts and not plan.drafts[name].rigid
            and name not in plan.supplied]


def _crest_identity(plan: chain.Plan, name: str) -> dict:
    """The conformer search a plan would derive now for partner `name`: the
    partner's latest geometry, its charge and multiplicity, and what
    `chain.DeriveCrest` would write for the plan's solvent."""
    draft = plan.drafts[name]
    if draft.charge is None or draft.mult is None:
        # A partner without an ORCA input (a standalone xtb job) has no charge
        # or multiplicity to read, and a search needs both.
        raise PotStepError(f"pot ts: {plan.job(name)}: the partner's "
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
    return (f"{pool_job(name)} ({count} atoms · {levels} · solvent {solvent} · "
            f"{identity.get('quick') or 'none'})")


def _crest_consent(name: str, identity: dict) -> str:
    """The one line a first search (or a refresh) waits behind: its settings
    and the flag that accepts them. No wall-clock estimate is claimed."""
    return (f"pot ts: {_crest_settings(name, identity)} needs consent: "
            f"pass --crest-ok {name} to run it")


def _crest_mismatch(job: str, name: str, decision) -> str:
    """The one-line refusal a differing field makes: the field, the recorded
    value and the current one, and the flag that re-runs the search."""
    return (f"pot ts: {job} was derived for {decision.field} "
            f"{decision.recorded}; this plan would use {decision.current} "
            f"(--refresh-crest {name} runs it again)")


def _crest_unverified(job: str, name: str, reason: str | None) -> str:
    """The one-line refusal a search that cannot be verified makes: the
    missing or unreadable file and the flag that re-runs it."""
    return (f"pot ts: {job} is unverified: {reason} "
            f"(--refresh-crest {name} runs it again)")


def _free_archive(folder: Path, job: str) -> str:
    """The next free `pools/<name>.<n>` beside `job`."""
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
                    raise PotStepError(
                        f"pot ts: {flag} {name} is not this folder's "
                        f"search: it has only {', '.join(allowed)}")
                names.add(name)
            else:
                raise PotStepError(f"pot ts: {flag} {part!r} is not "
                                 "A, B or all")
    return names


def _how_ceiling(options: PotStepRequest,
                 prior: float | None = None) -> str | None:
    """How the ceiling this plan applies came to be: supplied when `--ceiling`
    names it, None when carried over from an earlier plan, else the
    implementation's default."""
    if options.ceiling is not None:
        return consent.SUPPLIED
    return None if prior is not None else consent.DEFAULT


def _accepted_searches(plan: chain.Plan, folder: Path) -> list[str]:
    """The partners whose conformer search has a recorded acceptance for the
    identity this plan would derive now, in A, B order. A rigid partner and a
    supplied pool have no search to accept, and a missing, malformed or
    stale-identity entry is not an acceptance."""
    return [name for name in _crest_names(plan)
            if crestsearch.consent_matches(
                folder, name, crestsearch.digest(_crest_identity(plan, name)))]


def _record_consent(document: Candidates, how: dict,
                    accepted: list[str]) -> None:
    """Record what this plan knows of its inputs' provenance, `how` naming
    each of ceiling and solvent as SUPPLIED, DEFAULT or None for no
    new evidence, and `accepted` the partners whose conformer search is
    accepted."""
    consent.accept(document, accepted)
    for name, kind in how.items():
        if kind is not None:
            consent.note(document, name, kind)


def _crest_floor(old_plan: Plan | dict | None, name: str, flag: int | None) -> int | None:
    """The floor a search is held to now: the flag when given, else the floor
    its plan entry recorded, so a resume applies the same standard."""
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
    return (f"pot ts: {job} holds {found}, below the declared floor "
            f"{floor} (--refresh-crest {name} runs it again)")


def _hold_to_floor(job: str, name: str, record: dict,
                   floor: int | None) -> None:
    """Refuse a reused search below the declared floor."""
    if floor is not None and (record["conformers"] is None
                              or record["conformers"] < floor):
        raise PotStepError(_crest_floor_refusal(
            job, name, record["conformers"], floor))


def _plan_crest(options: PotStepRequest, plan: chain.Plan,  # noqa: PLR0913
                folder: Path, view, preexisting: set,
                old_plan: Plan | None, foreign: dict) -> tuple:
    """The conformer searches the plan decides, from each search's own files.

    A search absent from the tree is derived, run and waited for. One whose
    `job.toml`, `job.xyz` and settings are the plan's is reused when it
    finished, and resumed (not derived again) when it did not. One that
    differs, or whose own files cannot be verified, is a one-line refusal
    naming the field or file and both values or `--refresh-crest <name>`;
    nothing starts and nothing is written. `--refresh-crest <name>` moves the
    old search to the next free `pools/<name>.<n>` and derives a fresh one,
    and a folder in `foreign`, which holds a pool of another source, moves to
    the free name `foreign` gives it the same way. It writes nothing itself: a refusal of the second search must leave the
    first one's consent unwritten too, so the consents to
    record come back to the caller, which writes them once every search is
    decided. Returns `(steps, report lines, plan records, searches
    to read after the wait, consents to write)`."""
    lines: list = []
    reports: list = []
    records: dict = {}
    pending: list = []
    consents: list = []
    allowed = tuple(sorted(plan.drafts))
    refresh = _crest_flag_names(options.refresh_crest, "--refresh-crest", allowed)
    accepted = _crest_flag_names(options.crest_ok, "--crest-ok", allowed)
    for name in _crest_names(plan):
        job = pool_job(name)
        identity = _crest_identity(plan, name)
        identity_digest = crestsearch.digest(identity)
        floor = _crest_floor(old_plan, name, options.crest_floor)
        exists = (folder / job).is_dir()
        archive = foreign.get(name) if exists else None
        if exists and archive is None and name in refresh:
            # A refresh asks again, however old the consent: the flag is the
            # acceptance, and nothing moves without it.
            if name not in accepted:
                raise PotStepError(_crest_consent(name, identity))
            archive = _free_archive(folder, job)
        if archive is not None:
            lines.append(chain.Move(job, archive))
            reports.append(f"{job}: archived as {archive}")
            # The draft this run's tree held is gone: the new derive must
            # write one, not be skipped as an interrupted draft.
            preexisting.discard(job)
            exists = False
        if exists:
            recorded, reason = crestsearch.recorded(folder / job)
            if recorded is None:
                raise PotStepError(_crest_unverified(job, name, reason))
            decision = crestsearch.compare(recorded, identity)
            if decision.kind == "refuse":
                raise PotStepError(_crest_mismatch(job, name, decision))
            if view.finished(job):
                record = exstatus.crest_record(name, identity, view.reader,
                                              folder, "reused", floor)
                _hold_to_floor(job, name, record, floor)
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
            raise PotStepError(_crest_consent(name, identity))
        consents.append((name, identity_digest))
        lines += [chain.Mkdir(POOLS),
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
        job = pool_job(name)
        if not view.finished(job):
            continue
        record = exstatus.crest_record(name, identity, view.reader, folder,
                                      "ran", floor)
        if floor is not None and (record["conformers"] is None
                                  or record["conformers"] < floor):
            record["state"] = "below_floor"
        records[name] = record
        reports.append(exstatus.crest_line(name, record))


def _gridded(options: PotStepRequest, folder: Path, document: Candidates,
             state: _PlanState, notes: list) -> tuple[list, dict, dict, dict, dict | None]:
    """The Candidates this plan grids, what the `driver sets` line says, and
    the partner bond orders, shared-Driver mapping and optional GFN2-xTB
    descriptors used to order them: one Candidate per Driver set (ADR 0071),
    or every Candidate with `--every-candidate`. In gas phase, solvent-only
    zwitterionic Candidates are skipped before gridding."""
    total = len(document.candidates)
    eligible, skipped = exdrivers.eligible_candidates(document)
    if skipped:
        notes.append(
            f"gas phase: skipped {skipped} zwitterionic Candidate"
            f"{'s' if skipped != 1 else ''} (kept with --solvent)")
    if options.every_candidate:
        return (eligible,
                {"candidates": total, "gridded": len(eligible),
                 "same_drivers": 0, "images": 0, "every_candidate": True},
                {}, {}, None)
    xtb_bin = state.binaries.get("xtb")
    xtb_env = (exdescriptors.XtbEnv(
        binary=Path(xtb_bin), env=dict(state.env or {}))
        if xtb_bin else None)
    descriptors = (exdescriptors.partner_descriptors(
        folder, document, document.solvent, xtb_env)
        if xtb_env is not None else None)
    if descriptors is not None:
        orders = {
            label: dict(wbo)
            for label, desc in descriptors.items()
            if isinstance((wbo := desc.get("wbo")), dict)
        }
    else:
        orders, order_notes = exdrivers.bond_orders(
            state.binaries["xtb"], folder, document, document.solvent, state.env or {})
        notes.extend(order_notes)
    unpruned, pruned_count = exdrivers.unpruned_candidates(document, eligible)
    kept, shared = exdrivers.gridded(document, orders)
    if pruned_count:
        notes.append(
            f"pruned {pruned_count} aromatic-ring or multi-C-C Candidate"
            f"{'s' if pruned_count != 1 else ''} (--every-candidate grids each)")
    return (kept,
            {"candidates": total, "gridded": len(kept),
             "same_drivers": len(shared),
             "images": len(unpruned) - len(kept) - len(shared),
             "every_candidate": False},
            orders, shared, descriptors)


def _driver_line(info: dict | None) -> list:
    if not info:
        return []
    if info["every_candidate"]:
        return [f"driver sets: every Candidate gridded ({info['candidates']}, "
                "--every-candidate)"]
    return [f"driver sets: {info['gridded']} of {info['candidates']} Candidates "
            f"gridded \u00b7 {info['same_drivers']} share a gridded Candidate's "
            f"Drivers \u00b7 {info['images']} symmetry images "
            "(--every-candidate grids each)"]


def _ceiling_line(ceiling: float | None, reference: Reference | None) -> str:
    """The plan's line naming what the Energy ceiling judges: a TS guess's
    barrier against the step's reference, not a product's energy, with the
    reference energy itself, its level and solvent when the record holds
    them."""
    if ceiling is None:
        return "ceiling: none (the mapped reaction has no filter)"
    detail = ""
    if reference is not None and reference.energy_eh is not None:
        medium = (f"alpb {reference.solvent}"
                  if reference.solvent not in (None, "none") else "gas phase")
        level = f"{reference.level} " if reference.level else ""
        detail = f"{reference.energy_eh:.6f} Eh, {level}{medium}; "
    return (f"ceiling: {ceiling:g} kJ/mol against the reference "
            f"({detail}a TS guess's barrier)")


def _write_member_xyz(path: Path, atoms, comment: str) -> None:
    path.write_text(exshared.scan_xyz(atoms, comment))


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
                              timeout=SPECIES_TIMEOUT_S, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PotStepError(f"pot ts: {member.relative_to(member.parents[1])}: "
                         f"the member could not be optimised ({exc})") from None
    (member / "job.out").write_text(done.stdout + done.stderr)


def _etkdg_inputs(draft, solvent: str | None) -> dict:
    """What a rigid molecule's ETKDG ensemble is built from: its elements in
    order and its bond graph, its charge, multiplicity, solvent and count, so
    a same-size isomer is another ensemble."""
    from ..build import ensemble

    if draft.charge is None or draft.mult is None:
        raise PotStepError(f"pot ts: partners/{draft.name}: the charge and "
                         "multiplicity are not known; the ETKDG ensemble needs both")
    return {"atoms": len(draft.atoms),
            "elements": [atom[0] for atom in draft.atoms],
            "bonds": [list(pair) for pair in draft.bonds],
            "charge": int(draft.charge), "mult": int(draft.mult),
            "solvent": solvent, "count": ensemble.CONFORMERS}


def _build_etkdg_pool(folder: Path, draft, binaries: dict, env: dict,  # noqa: PLR0913
                      solvent: str | None, started: set | None = None) -> None:
    """Build a rigid molecule's ETKDG pool in `pools/<name>/` from its job
    geometry: ten ETKDG conformers in the job's atom order, each optimised at
    GFN2, the members that kept their bonds written to `conformers.xyz` and
    the pool recorded. A pool recorded from the same inputs is reused; other
    inputs rebuild it."""
    from ..build import ensemble

    inputs = _etkdg_inputs(draft, solvent)
    name = draft.name
    directory = folder / pool_job(name)
    if directory.is_dir():
        held = exrecords.read_pool_record(folder, name)
        members = [path for path in directory.iterdir()
                   if path.is_dir() and path.name.isdigit()]
        if (held is not None and held.source == "etkdg"
                and held.inputs == inputs
                and len(members) == ensemble.CONFORMERS
                and (directory / exrecords.CONFORMERS).is_file()):
            return
        for member in members:
            shutil.rmtree(member)
        (directory / exrecords.CONFORMERS).unlink(missing_ok=True)
    directory.mkdir(parents=True, exist_ok=True)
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
    (directory / exrecords.CONFORMERS).write_text("".join(
        exshared.scan_xyz(atoms, f"{energy!r} member {number}")
        for number, atoms, energy in expools.etkdg_members(directory)))
    expools.settle_pool(folder, name, "etkdg", inputs,
                        int(draft.charge), int(draft.mult))


def _pool_specs(values, partners: int) -> dict:
    """The finished searches a `--pool` run names, by partner: `--pool DIR`
    for a one-molecule plan, and `--pool A=DIR` or `--pool B=DIR`,
    repeatable, for a two-partner one. A bare directory on a pair names no
    partner and is refused with the form it takes."""
    found: dict = {}
    for value in values or []:
        text = str(value)
        name, sep, directory = text.partition("=")
        if sep and name.strip().upper() in ("A", "B"):
            name, directory = name.strip().upper(), directory.strip()
            if not directory:
                raise PotStepError(f"pot ts: --pool {text}: {name}= "
                                 "needs a finished search's directory")
            if partners == 1 and name != "A":
                raise PotStepError("pot ts: --pool B= names no partner: "
                                 "a one-molecule plan has only A")
        elif partners == 1:
            name, directory = "A", text
        else:
            raise PotStepError(
                "pot ts: --pool DIR names no partner: a two-partner "
                "plan takes PARTNER=DIR (--pool A=DIR or --pool B=DIR)")
        if name in found:
            raise PotStepError(f"pot ts: --pool names {name} twice: "
                             "give one finished search per partner")
        found[name] = directory
    return found


def _kept_supplied(folder: Path, names, refresh: set | None = None) -> set:
    """The supplied pools an earlier plan copied in, which a replan without
    `--pool` keeps unless `--refresh-crest` asks to replace an auto-reused
    pool."""
    found = set()
    for name in names:
        record = exrecords.read_pool_record(folder, name)
        if (record is None or record.source != "supplied"
                or not (folder / pool_job(name) / exrecords.CONFORMERS).is_file()):
            continue
        if refresh and name in refresh and (record.inputs or {}).get("reused_from"):
            continue
        found.add(name)
    return found


def _enclosing_pot(folder: Path) -> Path | None:
    """The enclosing pot directory holding `pot.json`, or None."""
    here = folder.resolve()
    for candidate in (here, *here.parents):
        if pmanifest.resolve_manifest_path(candidate) is not None:
            return candidate
    return None


def _canonical_smiles(text: str | None) -> str | None:
    from ..build import frontier as bfrontier

    return bfrontier.canonical_smiles(text)


def _sibling_partner_smiles(sibling_dir: Path, label: str) -> str | None:
    """Canonical SMILES for partner `label` in `sibling_dir`, or None."""
    partners = exrecords.read_partners(sibling_dir)
    partner = next((p for p in partners if p.get("label") == label), None)
    if partner is None:
        index = 0 if label == "A" else 1
        partner = partners[index] if index < len(partners) else None
    if not isinstance(partner, dict):
        return None
    return _canonical_smiles(partner.get("smiles"))


def _crest_pool_matches(sibling_dir: Path, label: str, target_smiles: str | None,
                        target_identity: dict) -> bool:
    """Whether `sibling_dir/pools/<label>` is a completed CREST pool matching
    the target partner's identity, solvent, charge, multiplicity and quick
    mode."""
    pool_dir = sibling_dir / pool_job(label)
    if not pool_dir.is_dir() or not (pool_dir / "crest_conformers.xyz").is_file():
        return False
    record = exrecords.read_pool_record(sibling_dir, label)
    if record is not None and record.source != "crest":
        return False
    recorded, _reason = crestsearch.recorded(pool_dir)
    if recorded is None:
        return False
    levels = recorded.get("levels") or []
    level0 = levels[0] if levels else {}
    target_level0 = target_identity["levels"][0]
    if (recorded.get("runtype") != target_identity["runtype"]
            or recorded.get("quick") != target_identity["quick"]
            or recorded.get("constraints") != target_identity["constraints"]
            or level0.get("method") != target_level0["method"]
            or level0.get("charge") != target_level0["charge"]
            or level0.get("multiplicity") != target_level0["multiplicity"]
            or (level0.get("solvent") or None) != (target_level0.get("solvent") or None)):
        return False
    sib_smiles = _sibling_partner_smiles(sibling_dir, label)
    if target_smiles is not None and sib_smiles is not None:
        return sib_smiles == target_smiles
    return crestsearch.digest(recorded) == crestsearch.digest(target_identity)


def _find_sibling_pool(pot_dir: Path, folder: Path, draft,
                       solvent: str | None) -> tuple[str, _SuppliedSearch] | None:
    """Find a completed CREST pool in a sibling step of `pot_dir` matching
    `draft` and `solvent`, returning `(reused_from, search)` or None."""
    if draft.rigid or draft.charge is None or draft.mult is None:
        return None
    target_smiles = _canonical_smiles(draft.smiles)
    target_identity = crestsearch.expected(
        [atom[0] for atom in draft.atoms],
        [atom[1:] for atom in draft.atoms],
        draft.charge, draft.mult, solvent)
    here = folder.resolve()
    for rel in pmanifest.discover_steps(pot_dir):
        sibling_dir = (pot_dir / rel).resolve()
        if sibling_dir == here:
            continue
        for label in ("A", "B"):
            if not _crest_pool_matches(sibling_dir, label, target_smiles,
                                       target_identity):
                continue
            try:
                search = _read_supplied_search(
                    str(sibling_dir / pool_job(label)), draft)
            except PotStepError:
                continue
            return f"{rel}/pools/{label}", search
    return None


def _pool_sources(drafts: dict, supplied: set) -> dict:
    """Each partner's pool source: a supplied search, its own CREST search
    when it is flexible, an ETKDG ensemble when it is a rigid molecule alone,
    and `rigid` for a rigid partner of a pair, whose own draft is its pose and
    which holds no pool."""
    alone = len(drafts) == 1
    return {name: ("supplied" if name in supplied
                   else "crest" if not draft.rigid
                   else "etkdg" if alone else "rigid")
            for name, draft in sorted(drafts.items())}


def _held_source(directory: Path, record) -> str | None:
    """The pool source a partner's folder holds now: its record's, else what
    its files show (a search's `job.toml`, ETKDG members `<N>/`, a supplied
    `conformers.xyz`), else None for an absent or empty folder."""
    if record is not None:
        return record.source
    if not directory.is_dir():
        return None
    if (directory / "job.toml").is_file():
        return "crest"
    if any(path.is_dir() and path.name.isdigit() for path in directory.iterdir()):
        return "etkdg"
    if (directory / exrecords.CONFORMERS).is_file():
        return "supplied"
    return None


def _foreign_pools(folder: Path, sources: dict) -> dict:
    """The partners whose folder holds a pool of another source than this
    plan's, each with the free `pools/<name>.<n>` it moves to, so a pool
    folder holds one source."""
    found = {}
    for name, source in sources.items():
        if source == "rigid":
            continue
        held = _held_source(folder / pool_job(name),
                            exrecords.read_pool_record(folder, name))
        if held is not None and held != source:
            found[name] = _free_archive(folder, pool_job(name))
    return found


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
    arm: exruntime.Arm | None = None
    env: dict | None = None
    job_env: dict | None = None
    view: chain.View | None = None
    binaries: dict = field(default_factory=dict)
    pools: dict = field(default_factory=dict)
    reused_from: dict[str, str] = field(default_factory=dict)
    supplied: set = field(default_factory=set)


def _opened(state: _PlanState) -> tuple:
    """The arm, its two environments and the view `_plan_session` fills in
    before its body runs."""
    if (state.arm is None or state.env is None or state.job_env is None
            or state.view is None):
        raise PotStepError("explore: the plan session did not open")
    return state.arm, state.env, state.job_env, state.view


@contextlib.contextmanager
def _plan_session(options: PotStepRequest, folder: Path, cores: int,
                  document: Candidates | dict,
                  prepare):
    """The wrapper every plan runs in: one arm, one
    view, the SIGTERM/Ctrl-C handler, and one place where a refused run, a
    timeout, a person's stop and an interrupt are handled. `prepare(state)`
    resolves the binaries the tier needs and may read the drafts to
    decide them; `body` is the code between the `with`'s colon.

    A stop is kept as a note and the species summary is rewritten from what finished;
    a timeout stops the jobs the run started and is a usage error; an
    interrupt stops them and ends the command through `KeyboardInterrupt`,
    so the caller sees 130."""
    state = _PlanState()
    with exruntime.interrupt_signals():
        binaries = prepare(state)
        state.binaries = binaries
        state.arm = route_arm(options, binaries)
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
            raise PotStepError(f"pot ts: {stop}") from None
        except exshared.TimedOut as stop:
            # The jobs this run started are stopped through `chemchi stop`.
            exruntime.stop_jobs(state.arm, folder, state.job_env or {},
                              state.started)
            raise PotStepError(f"pot ts: {stop}") from None
        except exshared.Stopped as stop:
            state.notes.append(str(stop))
            state.stopped = str(stop)
            ReactionFolder.open(folder, document).write_species()
        except KeyboardInterrupt:
            exruntime.stop_jobs(state.arm, folder, state.job_env or {},
                              state.started)
            write_on_stop(lambda: ReactionFolder.open(
                folder, document).write_species())
            raise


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
    source: Path
    text: str
    renumbered: bool
    identity: dict | None
    identity_reason: str | None
    document: dict
    crest_version: str | None


def _states_energy(comment: str) -> bool:
    """Whether a frame's comment states its energy first."""
    try:
        float(str(comment).split()[0])
    except (ValueError, IndexError):
        return False
    return True


def _read_supplied_search(given: str, draft) -> _SuppliedSearch:
    """Read the finished search `given` names as `draft`'s pool: its frames,
    checked against the molecule's elements and bond graph and renumbered into
    the molecule's own atom order when the search wrote another one. A search
    of another molecule, of no frame, or with no energy in any frame is
    refused; nothing is written."""
    from . import graph as graphs

    source = Path(given).expanduser()
    if not source.is_absolute():
        source = Path.cwd() / source
    frames_path = source / "crest_conformers.xyz"
    if not frames_path.is_file():
        raise PotStepError(f"pot ts: {source} holds no crest_conformers.xyz: "
                         "--pool takes a finished conformer search")
    try:
        raw = frames_path.read_text()
        frames = _xyz_frames(raw)
        atoms = [_row_atoms(rows) for _comment, rows in frames]
    except (OSError, ValueError, IndexError) as exc:
        raise PotStepError(f"pot ts: {frames_path} cannot be read "
                         f"({exc})") from None
    if not frames:
        raise PotStepError(f"pot ts: {frames_path} holds no conformer")
    wanted = [atom[0] for atom in draft.atoms]
    observed = [atom[0] for atom in atoms[0]]
    if sorted(observed) != sorted(wanted):
        raise PotStepError(
            f"pot ts: {frames_path}: the search is of another "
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
        raise PotStepError(
            f"pot ts: {frames_path}: the search's bond graph is not "
            "this molecule's, so its conformers cannot start a scan")
    if not any(_states_energy(comment) for comment, _rows in frames):
        raise PotStepError(f"pot ts: {frames_path}: no frame states an "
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
        source=source, text=text,
        renumbered=mapping != list(range(len(mapping))),
        identity=identity, identity_reason=reason,
        document=cresttoml.read(source / "job.toml") or {},
        crest_version=crestsearch.version(source))


def _copy_supplied_pool(folder: Path, name: str,
                        search: _SuppliedSearch, draft,
                        reused_from: str | None = None) -> None:
    """Copy a read search into `folder/pools/<name>/conformers.xyz` as that
    partner's supplied pool, and record it in the step's `pools` section. Its
    inputs are the search's path relative to the pool, whether its frames were
    renumbered, and the identity its own inputs carry (or the reason they
    cannot be read): its runtype, levels, quick flag, constraints and CREST
    version. The record also carries the molecule's own charge and
    multiplicity, which a pool has no job input to read."""
    directory = folder / pool_job(name)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / exrecords.CONFORMERS).write_text(search.text)
    identity = search.identity or {}
    document = search.document
    inputs: dict = {
        "from": exrecords.stored_source(directory, search.source),
        "renumbered": search.renumbered,
        "identity": "read" if search.identity is not None else "unreadable",
        "identity_reason": search.identity_reason,
        "runtype": identity.get("runtype") or (
            cresttoml.runtype(document) if document else None),
        "levels": identity.get("levels") or (
            cresttoml.levels(document) or None),
        "quick": identity.get("quick"),
        "constraints": identity.get("constraints") or (
            document.get("constraints") if document else None),
        "crest_version": search.crest_version,
    }
    if reused_from is not None:
        inputs["reused_from"] = reused_from
    expools.settle_pool(folder, name, "supplied", inputs,
                        draft.charge, draft.mult)


def run_plan(options: PotStepRequest, document: Candidates | dict, path: Path) -> tuple:
    """The plan tier, holding the folder's route record while it runs, so a
    second writing tier refuses during CREST and the docking too."""
    with exruntime.folder_lock(path.parent, "plan"):
        return _plan_steps(options, document, path)


@dataclass
class _PlanResult:
    """What one plan settled, for its lines and its `--json`: each partner's
    pool source, the searches it decided, the reference and ceiling, the
    Candidates it gridded, its starts (a lone molecule's pool members as
    `poses`, a pair's Aligned ECs as `aligned`) and its grids."""
    alone: bool
    sources: dict = field(default_factory=dict)
    crest_reports: list = field(default_factory=list)
    crest_records: dict = field(default_factory=dict)
    reference: Reference | None = None
    ceiling: float | None = None
    kept: list = field(default_factory=list)
    driver_info: dict | None = None
    poses: list = field(default_factory=list)
    aligned: list = field(default_factory=list)
    no_grid: list = field(default_factory=list)
    merged: list = field(default_factory=list)
    fresh: int = 0


def _refuse_supplied_flags(options: PotStepRequest, supplied: set,
                           names: tuple) -> None:
    """A conformer-search flag that names a supplied pool is refused: a
    supplied pool runs no search."""
    for flag, values in (("--crest-ok", options.crest_ok),
                         ("--refresh-crest", options.refresh_crest)):
        refuse = _crest_flag_names(values, flag, names) & supplied
        if refuse:
            raise PotStepError(
                f"pot ts: {flag} {', '.join(sorted(refuse))} names a "
                "supplied pool, which runs no conformer search")


def _auto_reuse_sibling_pools(state: _PlanState, folder: Path, drafts: dict,  # noqa: PLR0913
                              supplied: set, refresh: set,
                              solvent: str | None) -> None:
    """Populate `state.pools` and `state.reused_from` from matching completed
    CREST pools in sibling steps of the enclosing pot."""
    pot_dir = _enclosing_pot(folder)
    if pot_dir is None:
        return
    for name in sorted(drafts):
        if name in supplied or name in refresh:
            continue
        if (folder / pool_job(name) / "job.toml").is_file():
            continue
        found = _find_sibling_pool(pot_dir, folder, drafts[name], solvent)
        if found is not None:
            reused_from, search = found
            state.pools[name] = search
            state.reused_from[name] = reused_from


def _prepare_pools(options: PotStepRequest, folder: Path,  # noqa: PLR0913
                   document: Candidates, supplied: set, named: dict,
                   refresh: set):
    """The plan session's `prepare`: read the partners' drafts, refuse a
    supplied pool no partner can take, read each supplied search (and any
    matching sibling-step CREST pool inside the pot) before anything is
    decided, and resolve the binaries the pools need."""
    def prepare(state):
        reader_arm = exruntime.Arm(None, exruntime.step_environment())
        try:
            drafts = drafts_for(reader_arm, folder, document)
        except exshared.PotStepError as exc:
            raise PotStepError(str(exc)) from None
        for name in sorted(supplied):
            if name not in drafts:
                raise PotStepError(
                    f"pot ts: the document names no partner {name}")
            if len(drafts) > 1 and drafts[name].rigid:
                raise PotStepError(
                    f"pot ts: {name} is rigid, and its own draft is "
                    "already its pose: --pool supplies a conformer search")
        state.pools = {name: _read_supplied_search(named[name], drafts[name])
                       for name in sorted(named)}
        _auto_reuse_sibling_pools(state, folder, drafts, supplied, refresh,
                                  document.solvent)
        sources = _pool_sources(drafts, supplied | set(state.pools))
        return route_binaries(options, crest="crest" in sources.values(),
                              orca=False)
    return prepare


def _drive_searches(state: _PlanState, folder: Path, plan: chain.Plan,
                    steps: list, preexisting: set) -> None:
    """Run the conformer searches the plan decided and wait for them; a
    search that did not finish is a refusal naming it."""
    arm, _env, job_env, view = _opened(state)
    names = _crest_names(plan)
    if steps:
        failure = exruntime.drive(arm, folder, job_env, view, steps,
                                  preexisting, on_start=state.started.add,
                                  chunked={pool_job(name) for name in names},
                                  on_chunk=_crest_progress)
        if failure is not None:
            state.notes.append(f"crest: {failure.reason}")
    unfinished = [pool_job(name) for name in names
                  if not view.finished(pool_job(name))]
    if unfinished:
        detail = "; ".join(state.notes)
        raise PotStepError("pot ts: CREST did not finish for "
                           + ", ".join(unfinished)
                           + (f": {detail}" if detail else ""))


def _settle_pools(options: PotStepRequest, document: Candidates, folder: Path,
                  state: _PlanState, result: _PlanResult) -> chain.Plan:
    """Every partner's pool, one source per folder: a supplied search copied
    in, its own CREST search derived, resumed or reused, or a lone rigid
    molecule's ETKDG ensemble; a folder holding another source moves aside
    first. Each pool is recorded in the step's `pools` section once it
    stands. Nothing is written before every search is decided."""
    _arm, _env, job_env, view = _opened(state)
    supplied = set(state.pools) | set(state.supplied)
    try:
        plan = _plan_crew(document, view, cores(options), supplied)
    except exshared.PotStepError as exc:
        raise PotStepError(str(exc)) from None
    result.sources = _pool_sources(plan.drafts, supplied)
    if (options.crest_floor is not None and supplied
            and not _crest_names(plan)):
        raise PotStepError(
            "pot ts: --crest-floor names no conformer search: "
            "every flexible partner's pool is supplied")
    foreign = _foreign_pools(folder, result.sources)
    preexisting = exruntime.preexisting_jobs(folder)
    (steps, result.crest_reports, result.crest_records, pending,
     consents) = _plan_crest(options, plan, folder, view, preexisting,
                             exrecords.read_plan(folder), foreign)
    for name, archive in foreign.items():
        exrecords.write_pool_record(folder, name, None)
        if result.sources[name] != "crest":
            shutil.move(folder / pool_job(name), folder / archive)
    for name, search in state.pools.items():
        _copy_supplied_pool(folder, name, search, plan.drafts[name],
                            reused_from=state.reused_from.get(name))
    for name, identity_digest in consents:
        crestsearch.write_consent(folder, name, identity_digest)
    for name, source in result.sources.items():
        if source == "etkdg":
            _build_etkdg_pool(folder, plan.drafts[name], state.binaries,
                              job_env, document.solvent, state.started)
    _drive_searches(state, folder, plan, steps, preexisting)
    _finish_crest(pending, result.crest_records, result.crest_reports,
                  folder, view)
    _record_searches(folder, plan)
    if result.alone and not expools.pool_poses(folder, "A"):
        raise PotStepError(f"pot ts: {pool_job('A')} holds no conformer "
                           "that states an energy")
    return plan


def _record_searches(folder: Path, plan: chain.Plan) -> None:
    """Record each finished search of the plan's own as its partner's pool:
    its inputs are the identity the search was derived for."""
    for name in _crest_names(plan):
        draft = plan.drafts[name]
        expools.settle_pool(folder, name, "crest", {
            "search": crestsearch.digest(_crest_identity(plan, name))},
            draft.charge, draft.mult)


def _settle_reference(folder: Path, document: Candidates, state: _PlanState,
                      sources: dict) -> Reference | None:
    """The step's reference: the one it holds while every pool it was read
    from is unchanged, else measured again. One that cannot be measured yet
    is a note, and every grid record is measured from the reference that
    stands."""
    _arm, env, _job_env, _view = _opened(state)
    reference = exrecords.stored_reference(folder)
    if not exrecords.reference_is_current(
            reference, _partner_identities(folder, document, sources),
            document.solvent):
        # A pool that is not the one the reference was read from, or another
        # solvent, is a different zero: the reference is measured again.
        reference = None
    if reference is None:
        try:
            reference = _make_reference(folder, document, state.binaries,
                                        env, sources)
        except _ReferenceNotReady as exc:
            state.notes.append(f"reference: {' '.join(str(exc).split())}")
    state.reference = reference
    exrecords.remeasure_grids(folder, reference)
    return reference


def _plan_pool_entry(folder: Path, name: str, source: str,
                     reused_from: dict[str, str]) -> dict:
    entry: dict[str, object] = {"source": source}
    if source == "supplied":
        origin = reused_from.get(name)
        if origin is None:
            record = exrecords.read_pool_record(folder, name)
            if record is not None:
                origin = (record.inputs or {}).get("reused_from")
        if origin is not None:
            entry["reused_from"] = origin
    return entry


def _plan_steps(options: PotStepRequest, document: Candidates | dict, path: Path) -> tuple:
    """The planning tier, one path for one molecule and for two partners:
    each partner's pool, the reference, the ceiling, the kept Candidates and
    their starts -- a lone molecule's are its pool members, a pair's each
    Candidate's Aligned ECs -- and the Coordinate grids planned from them. It
    starts no ORCA job, runs no docking and writes the step's plan.

    A stored `starts` is the plan's when no `--starts` is given. A person's
    stop still exits as a stop and rewrites `species.json` from what finished."""
    document = as_candidates(document)
    folder = path.parent
    names = ("A",) if len(document.partners) == 1 else ("A", "B")
    named = _pool_specs(options.pool, len(names))
    core_count = cores(options)
    starts = pool.starts(document, options.starts)
    old_plan = exrecords.read_plan(folder)
    solvent_name, solvent_how = plan_solvent(options, document, old_plan)
    document.solvent = solvent_name
    refresh = _crest_flag_names(options.refresh_crest, "--refresh-crest", names)
    # A supplied partner's search is not this plan's to run, whether this
    # call names it or an earlier plan copied it in.
    supplied = set(named) | _kept_supplied(folder, names, refresh=refresh)
    _refuse_supplied_flags(options, supplied, names)
    result = _PlanResult(alone=len(names) == 1)
    prepare = _prepare_pools(options, folder, document, supplied, named,
                             refresh)
    with _plan_session(options, folder, core_count, document,
                       prepare) as state:
        state.supplied = supplied
        notes = state.notes
        plan = _settle_pools(options, document, folder, state, result)
        reference = _settle_reference(folder, document, state, result.sources)
        result.reference = reference
        mapped = exrecords.one_consent(document)
        prior_ceiling = (old_plan.ceiling if old_plan is not None
                         and old_plan.ceiling is not None else None)
        result.ceiling = None if mapped else (
            options.ceiling if options.ceiling is not None
            else (prior_ceiling if prior_ceiling is not None
                  else DEFAULT_CEILING))
        document.ceiling = result.ceiling
        _record_consent(document, {
            "ceiling": None if mapped else _how_ceiling(options, prior_ceiling),
            "solvent": solvent_how},
            _accepted_searches(plan, folder))
        write_candidates(folder, document)
        result.kept, result.driver_info, orders, shared, descriptors = _gridded(
            options, folder, document, state, notes)
        state.kept = result.kept
        sets = _candidate_sets(folder, document, result.kept, notes)
        if result.alone:
            poses = expools.pool_poses(folder, "A")
            grids, result.no_grid = exgrid.plan_grids(document, sets, poses,
                                                      starts)
            result.poses = exrecords.pose_entries(poses)
        else:
            built, start_notes = _build_aligned(
                document, plan, result.kept, sets, folder, state, core_count,
                starts)
            notes.extend(start_notes)
            grids, result.no_grid = exgrid.plan_start_grids(document, built)
            result.aligned = [start.entry() for start in built]
        old = exrecords.read_plan(folder)
        result.merged, result.fresh = exgrid.replanned_grids(
            old.grids if old else [], grids)
        if not options.every_candidate:
            sites = {} if descriptors is not None else expriority.partner_sites(
                folder, document)
            result.merged = expriority.order_grids(
                document, result.merged,
                expriority.PriorityContext(orders, shared, sites,
                                           result.aligned, reference,
                                           descriptors))
        exrecords.write_plan(folder, {
            "candidates": exrecords.candidate_signatures(document),
            "solvent": document.solvent,
            "ceiling": result.ceiling,
            "starts": starts,
            "pool": {name: _plan_pool_entry(folder, name, source,
                                            state.reused_from)
                     for name, source in result.sources.items()},
            "poses": result.poses,
            "aligned": result.aligned,
            "grids": result.merged,
            "conformers": len(result.poses) if result.alone else None,
            "crest": result.crest_records,
        })
        ReactionFolder.open(folder, document).write_species()
    return _plan_report(folder, document, result, state, starts)


def _plan_report(folder: Path, document: Candidates, result: _PlanResult,
                 state: _PlanState, starts: int) -> tuple:
    """A plan's lines and its `--json`: the pool and search lines, the
    consent, the ceiling, the starts and the grids. A stopped plan reports
    the plan the folder kept."""
    kept_plan = exrecords.read_plan(folder)
    if state.stopped is not None and kept_plan is not None:
        result.merged = kept_plan.grids or result.merged
        result.fresh = 0
        result.poses = kept_plan.poses or result.poses
        result.aligned = kept_plan.aligned or []
    summaries = {name: expools.pool_summary(folder, name, source)
                 for name, source in result.sources.items()}
    worst = exgrid.worst_case_points(result.merged)
    pool_lines = [expools.pool_line(summary, name)
                  for name, summary in summaries.items()
                  if summary["source"] in ("etkdg", "supplied")]
    ceiling_line = _ceiling_line(result.ceiling, result.reference
                                 or exrecords.read_reference(folder))
    strained = sum(1 for entry in result.aligned if entry.get("strained"))
    if result.alone:
        start_lines = []
        held = f"{len(result.poses)} poses"
        gridless = [f"c{rank} pose {number}" for rank, number in result.no_grid]
    else:
        start_lines = [f"aligned: {len(result.aligned)} starts · "
                       f"{strained} strained"]
        held = f"{len(result.aligned)} starts"
        gridless = [f"c{rank} start {name}" for rank, name in result.no_grid]
    lines = [*pool_lines, *result.crest_reports,
             consent.line(consent.report(document))
             + f"; worst-case points {worst}",
             ceiling_line,
             *start_lines,
             f"grids: {len(result.merged)} · worst-case points {worst}",
             f"plan: {len(result.merged)} grids · {held} "
             f"· {len(result.kept)} Candidates",
             *_driver_line(result.driver_info),
             f"new grids: {result.fresh}"]
    lines += plan_tail_lines(gridless, state.notes)
    extra: dict = {"ceiling": result.ceiling, "starts": starts,
             "grids": result.merged, "new_grids": result.fresh,
             "worst_case_points": worst,
             "notes": state.notes,
             "pool": summaries,
             "crest": result.crest_records,
             "driver_sets": result.driver_info,
             "consent": consent.report(document)}
    if result.alone:
        extra["poses"] = len(result.poses)
        extra["pose_labels"] = [entry.get("label") for entry in result.poses]
    else:
        extra["aligned"] = len(result.aligned)
        extra["strained"] = strained
    if state.stopped is not None:
        extra["stopped"] = state.stopped
    return lines, extra


def _build_aligned(document, plan: chain.Plan, kept: list, sets: dict,  # noqa: PLR0913
                   folder: Path, state: _PlanState, core_count: int,
                   starts: int) -> tuple[list, list]:
    """Every kept Candidate's Aligned ECs: the conformers of each partner, the
    pairs each Candidate takes, then every start built over the run's
    workers. Returns the starts and one note for each Candidate or start that
    gave none."""
    notes: list = []
    arm, env, job_env, _view = _opened(state)
    xtb = explaligned.Xtb(state.binaries["xtb"], document.solvent, job_env)
    conformers = {}
    for name in ("A", "B"):
        conformers[name], found_notes = explaligned.partner_conformers(
            name, plan.drafts[name], folder, xtb)
        notes.extend(found_notes)
    pairs = explaligned.choose_pairs(conformers["A"], conformers["B"], starts)
    symmetry = explaligned.Symmetry(document)
    tasks = []
    for candidate in kept:
        if candidate["rank"] not in sets:
            continue
        if not explaligned.docking_pairs(symmetry, candidate["changes"]):
            notes.append(f"c{candidate['rank']}: the set forms no bond "
                         "between the partners, so it has no Aligned EC")
            continue
        for first, second in pairs:
            tasks.append(explaligned.Task(candidate["rank"],
                                          candidate["changes"], first, second))
    charge, mult = exruntime.pair_charge_mult(arm, folder, document)
    context = explaligned.BuildContext(
        folder=folder, xtb=xtb.path, env=env,
        solvent=document.solvent, charge=charge, mult=mult,
        symmetry=symmetry,
        atoms_a=len(document.partners[0]["elements"]),
        started=state.started)
    built, failures = explaligned.build_starts(context, tasks, core_count)
    if tasks and not built:
        detail = "; ".join(failures)
        raise PotStepError("pot ts: no Aligned EC could be built"
                           + (f": {detail}" if detail else ""))
    return built, [*notes, *failures]


class _ReferenceNotReady(Exception):
    """The reference cannot be made now: an unfinished CREST job, an xtb
    failure, or a partner with no SMILES. No file is written and the next
    call tries again."""


def _draft_partner_form(item: dict, partner_dir: Path | None, chemistry):
    """Fallback single form from a partner's drafted `job.xyz`/`job.inp` when
    it carries no embeddable SMILES (e.g. a docked multi-fragment adduct)."""
    if partner_dir is None:
        return None
    inp = partner_dir / "job.inp"
    try:
        parsed = (parse_input(inp.read_text(encoding="utf-8", errors="replace"))
                  if inp.is_file() else None)
        charge = parsed.charge if parsed and parsed.charge is not None else 0
        mult = parsed.mult if parsed and parsed.mult is not None else 1
        if parsed and parsed.coords_atoms:
            atoms: list | None = list(parsed.coords_atoms)
        else:
            xyz = partner_dir / ((parsed and parsed.coords_file) or "job.xyz")
            atoms = read_xyz(xyz) if xyz.is_file() else None
    except (OSError, ValueError):
        return None
    if not atoms:
        return None
    return chemistry.Species(
        item.get("smiles") or item["label"], charge, max(0, mult - 1),
        list(atoms), set(bonds(atoms)))


def _rigid_energy(item: dict, binaries: dict, solvent: str | None,
                 env: dict, partner_dir: Path | None = None) -> float:
    """A rigid partner's own energy: its lowest converged xtb optimisation,
    run in a temporary folder. Falls back to the partner's drafted geometry
    when it carries no embeddable SMILES."""
    from ..build import species as chemistry

    try:
        forms = partner_forms(item, chemistry)
    except PotStepError as exc:
        fallback = _draft_partner_form(item, partner_dir, chemistry)
        if fallback is None:
            raise _ReferenceNotReady(str(exc)) from None
        forms = [fallback]
    results = [optimise(binaries["xtb"], found, solvent, env)
               for found in forms]
    kept = [result for result in results
            if result is not None and result["converged"]
            and result["energy"] is not None]
    if not kept:
        # An xtb cut at its cycle limit still prints a total energy; it must
        # not become the run's zero.
        if all(result is not None and result["energy"] is not None
               for result in results):
            raise _ReferenceNotReady(f"partner {item['label']} did not converge")
        raise _ReferenceNotReady(f"partner {item['label']} could not be optimised")
    return min(result["energy"] for result in kept)


def _make_reference(folder: Path, document: Candidates | dict, binaries: dict,
                    env: dict, sources: dict) -> Reference:
    """Make the step's reference from each partner's own energy: its pool's
    lowest frame, read from the pool record whatever the pool's source, and
    for a rigid partner of a pair, which holds no pool, its own xtb
    optimisation."""
    document = as_candidates(document)
    jobs = exrecords.partner_jobs(document)
    identities = _partner_identities(folder, document, sources)
    partners = []
    for position, item in enumerate(document.partners):
        name = "A" if position == 0 else "B"
        label = item["label"]
        if sources.get(name) == "rigid":
            partners.append({"label": label, "job": jobs[name],
                             "source": "xtb", "identity": identities.get(label),
                             "energy_eh": _rigid_energy(
                                 item, binaries, document.solvent, env,
                                 folder / jobs[name])})
            continue
        record = exrecords.read_pool_record(folder, name)
        if record is None or record.lowest_eh is None:
            raise _ReferenceNotReady(
                f"{pool_job(name)} holds no conformer that states an energy")
        partners.append({"label": label, "job": pool_job(name),
                         "source": record.source, "identity": record.identity,
                         "energy_eh": record.lowest_eh})
    return exrecords.write_reference(
        folder, exrecords.reference_record(document, partners))


def _partner_identities(folder: Path, document: Candidates | dict,
                        sources: dict) -> dict:
    """Each partner's pool identity, by label, as the reference records it:
    its pool record's, and for a rigid partner of a pair its own molecule's,
    whose energy is its own optimisation."""
    document = as_candidates(document)
    found: dict = {}
    for position, item in enumerate(document.partners):
        name = "A" if position == 0 else "B"
        if sources.get(name) == "rigid":
            found[item["label"]] = expools.text_identity(
                json.dumps(item, sort_keys=True))
        else:
            record = exrecords.read_pool_record(folder, name)
            found[item["label"]] = record.identity if record else None
    return found
