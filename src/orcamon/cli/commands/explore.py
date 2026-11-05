"""`orcamon explore`: one tier of a Reaction folder's exploration, or where
the folder stands.

A Reaction folder is the folder `orcamon propose --enumerate` wrote its
`candidates.json` into. This command runs one tier per call and never a tier
it was not asked for; the tiers' own jobs are its state, so a call resumes
what a cut one left.

`--screen` runs the product screen: every distinct product molecule is
optimised with GFN2 in a temporary folder (no job is written), and each
Candidate records whether it held its bond graph, its reaction energy and
whether it has unpaired electrons. `--status` prints the folder's counts.

The screen's molecules are embedded by `build/screen.py` (RDKit); the CLI is
standard library at module level.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from ...core import bondset, candidates, chain, explore, runner
from ...core.geometry import read_xyz
from ...core.units import EH_TO_KJ_PER_MOL
from ..constants import EXIT_OK
from ._shared import (
    Command, Result, UsageError, _root_environment, output, read_common,
)

NAME = "explore"
HELP = "run one tier of a Reaction folder's exploration, or report where it stands"
EXAMPLE = "orcamon explore reaction --screen --solvent water"

# The time estimate's defaults, from the measured TS-tools line (#285's gates):
# the benchmark's 4 h 12 min over 59 entries for each later tier.
PUSH_MINUTES = 1.0
# A chosen start's TS search: NEB-TS, its gate, the IRC, its two ends, the
# fallback where one runs, and orcamon's own reads between them. Measured at
# 3.6 minutes a start on 8 cores, 25 Candidates at one start each.
# `measured_minutes` takes its default per `DEFAULT_ECS` starts.
TS_MINUTES = 3.5 * explore.DEFAULT_ECS

# The Energy ceiling's counts the screen prints, in kJ/mol, and its default:
# `core.explore` holds both for the funnel too (#335, #337).
CEILINGS = explore.CEILINGS
DEFAULT_CEILING = explore.DEFAULT_CEILING

# How long one xtb optimisation may take before the species counts as
# unscreened. The screen is analysis, not a job: nothing survives the call.
SCREEN_TIMEOUT_S = 900.0

# `explore --status --json` has its own schema, apart from the outer one every
# command carries: 2 added `candidates`, one row per Candidate; 3 reads every
# energy, the ceiling and the push peaks, in kJ/mol; 4 names the route's plan,
# scans, saddles, funnel and reactions, and pins the route row keys.
STATUS_SCHEMA = 4


def add_arguments(p) -> None:
    p.add_argument("folder", metavar="REACTION_FOLDER",
                   help="the folder holding candidates.json")
    tier = p.add_mutually_exclusive_group(required=True)
    tier.add_argument("--screen", action="store_true",
                      help="run the product screen: optimise every product in the "
                           "run's solvent and record what held")
    tier.add_argument("--status", action="store_true",
                      help="print where the folder stands and each Candidate's stage")
    tier.add_argument("--plan", action="store_true",
                      help="run CREST, the reference and the docking, then plan the "
                           "scans; starts no ORCA job")
    tier.add_argument("--push", action="store_true",
                      help="dock the Start pool and push every Candidate under the "
                           "ceiling to its Target complex")
    tier.add_argument("--ts", action="store_true",
                      help="run NEB-TS, its gate, the IRC and the push fallback for "
                           "every Candidate under the ceiling, lowest push top "
                           "first, then write explore.md")
    p.add_argument("--solvent", metavar="NAME",
                   help="for the first --screen: an ALPB solvent, or 'none' for gas "
                        "phase; later tiers read it from candidates.json")
    p.add_argument("--open-shell", action="store_true",
                   help="with --screen: let Candidates whose product has unpaired "
                        "electrons run")
    p.add_argument("--ceiling", type=float, metavar="KJ",
                   help="with --push or --ts: the Energy ceiling in kJ/mol (default: "
                        "250, or the ceiling candidates.json already holds)")
    p.add_argument("--starts", type=int, metavar="N",
                   help="how many of a Candidate's closest poses the plan scans and "
                        "the TS search takes (default: 2), stored in candidates.json")
    p.add_argument("--charged-concerted", action="store_true",
                   help="with --plan: give a charged Candidate a concerted scan too")
    p.add_argument("--no-irc", action="store_true",
                   help="with --ts: run both OptTS stages and stop at the merge, "
                        "marking its saddles unverified")
    p.add_argument("--orca", metavar="PATH",
                   help="the ORCA binary (default: $ORCAMON_ORCA, or the env "
                        "file, else orca on PATH)")
    p.add_argument("--xtb", metavar="PATH",
                   help="the xtb binary (default: $ORCAMON_XTB, or the env file, "
                        "else xtb on PATH)")
    p.add_argument("--crest", metavar="PATH",
                   help="the CREST binary (default: $ORCAMON_CREST, or the env "
                        "file, else crest on PATH)")
    p.add_argument("--cores", type=int, metavar="N",
                   help="physical cores to divide between the single-core xtb "
                        "processes (default: the machine's)")
    output(p)


@dataclass(frozen=True)
class _Flags:
    """What `explore`'s command line asks for, as plain values."""
    opts: object
    folder: str
    screen: bool
    status: bool
    plan: bool
    push: bool
    ts: bool
    charged_concerted: bool
    no_irc: bool
    solvent: str | None
    open_shell: bool
    ceiling: float | None
    starts: int | None
    orca: str | None
    xtb: str | None
    crest: str | None
    cores: int | None


def _read(args) -> _Flags:
    return _Flags(opts=read_common(args), folder=args.folder, screen=args.screen,
                  status=args.status, plan=args.plan, push=args.push, ts=args.ts,
                  charged_concerted=args.charged_concerted,
                  no_irc=args.no_irc,
                  solvent=args.solvent, open_shell=args.open_shell,
                  ceiling=args.ceiling, starts=args.starts,
                  orca=args.orca, xtb=args.xtb, crest=args.crest,
                  cores=args.cores)


def _document(flags: _Flags) -> dict:
    """The folder's Candidates document, or a usage error naming the file."""
    path = Path(flags.folder) / "candidates.json"
    try:
        return candidates.read(path)
    except candidates.CandidatesFileError as exc:
        raise UsageError(str(exc)) from None


def _cores(flags: _Flags) -> int:
    if flags.cores is not None:
        if flags.cores < 1:
            raise UsageError("--cores takes at least 1")
        return flags.cores
    from ...core.chain import physical_cores

    return physical_cores()


def _solvent(flags: _Flags, document: dict) -> str | None:
    """The run's ALPB solvent, None for gas phase. The first screen must name
    it; a later screen reads it from the document and refuses a different
    one."""
    def named(value: str | None):
        if value is None:
            return None
        name = value.strip()
        return None if name.lower() in ("none", "gas", "gas-phase",
                                        "gasphase") else name

    screened = document["solvent"] is not None or document["open_shell"] is not None
    if not screened:
        if flags.solvent is None:
            raise UsageError("explore --screen needs the solvent: --solvent NAME "
                             "(ALPB) or --solvent none (gas phase)")
        return named(flags.solvent)
    if flags.solvent is not None and named(flags.solvent) != document["solvent"]:
        raise UsageError(f"explore --screen: this folder's solvent is "
                         f"{document['solvent'] or 'none'}: later tiers read it "
                         "from candidates.json")
    return document["solvent"]


def _xtb(flags: _Flags):
    env_path, env = _root_environment(flags.opts)
    try:
        return runner.find_program("xtb", explicit=flags.xtb, env=env,
                                   env_file=env_path)
    except (runner.RunError, OSError) as exc:
        raise UsageError(f"xtb is not available ({exc})") from None


def _key(product: dict) -> str:
    return f"{product['smiles']}|{product['charge']}|{product['unpaired']}"


def _xyz_text(species, key: str) -> str:
    return (f"{len(species.atoms)}\n{key}\n"
            + "".join(f"{element} {x:.8f} {y:.8f} {z:.8f}\n"
                      for element, x, y, z in species.atoms))


def _energy(text: str) -> float | None:
    """The last TOTAL ENERGY line's Hartree value, or None."""
    found = None
    for line in text.splitlines():
        if "TOTAL ENERGY" in line and "Eh" in line:
            parts = line.split()
            try:
                found = float(parts[3])
            except (IndexError, ValueError):
                continue
    return found


def _optimise(binary, species, solvent: str | None, env: dict) -> dict:
    """One species' GFN2 optimisation in a throwaway folder: its final energy,
    whether the optimisation converged, and the bond graph it ended with."""
    from ...build import screen as chemistry

    with tempfile.TemporaryDirectory(prefix="orcamon_screen_") as scratch:
        path = Path(scratch) / "species.xyz"
        path.write_text(_xyz_text(species, _key({"smiles": species.smiles,
                                                 "charge": species.charge,
                                                 "unpaired": species.unpaired})))
        command = [str(binary), path.name, "--gfn", "2", "--opt",
                   "--chrg", str(species.charge), "--uhf", str(species.unpaired)]
        if solvent:
            command += ["--alpb", solvent]
        run_env = {**env, "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
                   "OMP_STACKSIZE": "1G"}
        try:
            done = subprocess.run(command, cwd=scratch, stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True,
                                  timeout=SCREEN_TIMEOUT_S, env=run_env)
        except (OSError, subprocess.TimeoutExpired):
            return {"energy": None, "converged": False, "bonds": None}
        optimised = Path(scratch) / "xtbopt.xyz"
        observed = None
        if optimised.is_file():
            try:
                observed = chemistry.geometry_bonds(read_xyz(optimised))
            except (OSError, ValueError):
                observed = None
        converged = (len(species.atoms) == 1
                     or "GEOMETRY OPTIMIZATION CONVERGED" in done.stdout)
        return {"energy": _energy(done.stdout), "converged": converged,
                "bonds": observed}


def _partner_species(item: dict, chemistry):
    smiles = item.get("smiles")
    if not smiles:
        raise UsageError(f"partner {item['label']} has no SMILES on its lineage: "
                         "the screen cannot optimise it")
    # A partner goes to xtb at the charge and unpaired electrons its SMILES
    # states, as a product does: an anion screened neutral shifts every
    # reaction energy of the pair.
    state = chemistry.stated_state(smiles)
    found = chemistry.species(smiles, *state) if state is not None else None
    if found is None:
        raise UsageError(f"partner {item['label']} ({smiles}) could not be embedded: "
                         "the screen cannot optimise it")
    return found


def _kept(document: dict, ceiling: float, allow_open_shell: bool,
          reference: dict | None = None) -> list:
    """The Candidates a ceiling keeps; the package's one rule."""
    return explore.kept(document, ceiling, allow_open_shell, reference)


def _push_count(document: dict, reference: dict | None = None) -> int:
    """The Candidates a push at the default ceiling would run; a mapped
    document's one Candidate runs whatever its energy."""
    return len(explore.chosen(document, DEFAULT_CEILING,
                              bool(document["open_shell"]), reference))


def _screen_lines(document: dict, reference: dict | None = None) -> list:
    results = [candidate["screen"] for candidate in document["candidates"]
               if candidate["screen"] is not None]
    stable = sum(1 for result in results if result["stable"])
    unstable = len(results) - stable
    open_shell = sum(1 for result in results if result["open_shell"])
    lines = [f"candidates: {len(document['candidates'])} \u00b7 stable: {stable} \u00b7 "
             f"unstable: {unstable} \u00b7 open-shell: {open_shell}"]
    if explore.one_consent(document):
        lines.append("ceiling: none (the mapped reaction's Candidate)")
    else:
        counts = " \u00b7 ".join(f"+{ceiling}: "
                                 f"{len(_kept(document, ceiling, True, reference))}"
                                 for ceiling in CEILINGS)
        lines.append(f"ceiling {counts}")
    pushed = _push_count(document, reference)
    starts = max(explore.pool.SHORTLIST, explore.starts_count(document))
    minutes = pushed * starts * PUSH_MINUTES / explore.DEFAULT_ECS
    lines.append(f"push: {pushed} Candidates, about {minutes:g} min")
    return lines


def _ts_text(row: dict) -> str:
    """A status row's TS: its job and every imaginary mode it holds (#336)."""
    if not row["ts"]:
        return "no TS"
    if not row.get("imaginary_modes"):
        return row["ts"]
    modes = ", ".join(f"{mode:.2f}" for mode in row["imaginary_modes"])
    return f"{row['ts']} ({modes} cm-1)"


def _status_lines(document: dict, counts: dict) -> list:
    lines = [f"candidates: {len(counts['candidates'])}"]
    if counts.get("plan"):
        plan = counts["plan"]
        lines.append(f"plan: {plan['scans']} scans \u00b7 {plan['poses']} poses "
                     f"\u00b7 {plan['starts']} starts")
        lines.append(f"saddles: {len(counts.get('saddles') or [])} \u00b7 "
                     f"reactions: {counts.get('reactions', 0)}")
        funnel = counts.get("funnel") or {}
        if funnel:
            lines.append(
                f"Candidates {funnel['candidates']} \u2192 stable "
                f"{funnel['stable']} \u2192 under the ceiling "
                f"{funnel['under_ceiling']} \u2192 poses {funnel['poses']} "
                f"\u2192 scans {funnel['scans']} \u2192 TS guesses "
                f"{funnel['guesses']} \u2192 gate passed "
                f"{funnel['gate_passed']} \u2192 distinct saddles "
                f"{funnel['saddles']} \u2192 verified {funnel['verified']}")
        for row in counts["candidates"]:
            lines.append(
                f"c{row['rank']}  {row['stage']}  {row['scans']} scans  "
                f"{row['guesses']} guesses  {row['saddles']} saddles  "
                f"{_ts_text(row)}")
        return lines
    if not counts["screened"]:
        lines.append("screen: not run")
    else:
        lines.append(f"screen: {counts['stable']} stable, {counts['unstable']} unstable, "
                     f"{counts['open_shell']} open-shell")
        if explore.one_consent(document):
            lines.append("ceiling: none (the mapped reaction's Candidate)")
        elif document["ceiling"] is None:
            lines.append("ceiling: not chosen")
        else:
            lines.append(f"ceiling: "
                         f"{document['ceiling']:g} kJ/mol")
        lines.append(f"push: {counts['pushed']} pushed, {counts['reached']} reached "
                     f"the product")
        if counts["neb"] or counts["ts"]:
            lines.append(f"ts: {counts['neb']} NEB-TS, {counts['ts']} TSs found")
        else:
            lines.append("ts: not run")
    for row in counts["candidates"]:
        peaks = " \u00b7 ".join(f"{ec} {value:+.1f}"
                                for ec, value in row["push_peaks"].items())
        lines.append(
            f"c{row['rank']}  {row['stage']}  "
            f"{'reached the product' if row['reached'] else 'not reached'}  "
            f"{peaks or 'no push peak'}  "
            f"{_ts_text(row)}")
        for entry in row.get("ec_stages") or []:
            lines.append(f"  {entry['ec']}: {entry['stage']}"
                         + (f": {entry['reason']}" if entry.get("reason") else ""))
    return lines


def _run_screen(flags: _Flags, document: dict, path: Path) -> None:
    """The product screen: optimise every distinct product species of the
    Candidates not yet screened, then record each one's result."""
    from ...build import screen as chemistry

    solvent = _solvent(flags, document)
    if document["open_shell"] is None:
        document["open_shell"] = bool(flags.open_shell)
    elif flags.open_shell:
        document["open_shell"] = True
    document["solvent"] = solvent
    pending = [candidate for candidate in document["candidates"]
               if candidate["screen"] is None]
    if not pending:
        candidates.write(path, document)
        return

    binary = _xtb(flags)
    _env_path, env = _root_environment(flags.opts)
    partners = [_partner_species(item, chemistry) for item in document["partners"]]
    built = {}
    wanted = {}
    for candidate in pending:
        for product in candidate["products"]:
            key = _key(product)
            if key in wanted or key in built:
                continue
            wanted[key] = chemistry.species(product["smiles"], product["charge"],
                                            product["unpaired"])
    with ThreadPoolExecutor(max_workers=_cores(flags)) as pool:
        futures = {key: pool.submit(_optimise, binary, found, solvent, env)
                   for key, found in wanted.items() if found is not None}
        for key, found in wanted.items():
            built[key] = (found, futures[key].result() if found is not None else None)
        partner_results = [pool.submit(_optimise, binary, found, solvent, env)
                           for found in partners]
        partner_screens = [future.result() for future in partner_results]
    if any(result["energy"] is None for result in partner_screens):
        raise UsageError("explore --screen: a partner could not be optimised, so "
                         "no reaction energy can be computed")
    # The screen saves the partner energies and every Candidate's product
    # energy sum, in kJ/mol; a reaction energy and the ceiling are taken from
    # them at read time (Decided at gates 4).
    for partner, result in zip(document["partners"], partner_screens):
        partner["energy_kj"] = result["energy"] * EH_TO_KJ_PER_MOL

    for candidate in pending:
        species_results = []
        for product in candidate["products"]:
            species_results.append(built[_key(product)][1])
        stable = all(result is not None and result["converged"]
                     and result["bonds"] == built[_key(product)][0].bonds
                     for product, result in zip(candidate["products"], species_results))
        energies = [result["energy"] if result is not None else None
                    for result in species_results]
        candidate["screen"] = {
            "stable": bool(stable),
            "product_energy_kj": (None if any(value is None for value in energies)
                                  else sum(energies) * EH_TO_KJ_PER_MOL),
            "above_ceiling": None,
            "open_shell": any(product["unpaired"] > 0
                              for product in candidate["products"]),
        }
        candidates.write(path, document)


def _plan_binaries(flags: _Flags) -> dict:
    """The xtb and CREST a planning tier runs. It starts no ORCA job, so an
    ORCA need not be installed for `--plan` (#358)."""
    env_path, env = _root_environment(flags.opts)
    try:
        return {
            "xtb": runner.find_program("xtb", explicit=flags.xtb, env=env,
                                       env_file=env_path),
            "CREST": runner.find_program("crest", explicit=flags.crest, env=env,
                                         env_file=env_path),
        }
    except (runner.RunError, OSError) as exc:
        raise UsageError(f"explore --plan needs xtb and CREST ({exc})") from None


def _plan_arm(flags: _Flags, binaries: dict, launcher):
    """The arm a planning tier runs with: xtb and CREST named, and no ORCA,
    since no ORCA job is started."""
    bin_dir, env = launcher
    env = dict(env)
    env["ORCAMON_XTB"] = str(binaries["xtb"])
    env["ORCAMON_CREST"] = str(binaries["CREST"])
    _env_path, resolved = _root_environment(flags.opts)
    env["XTBEXE"] = resolved.get("XTBEXE") or str(binaries["xtb"])
    return explore.Arm(bin_dir, env)


def _binaries(flags: _Flags) -> dict:
    """The ORCA, xtb and CREST a chain tier runs, by flag or by the person's
    own variables, as `run` resolves them."""
    env_path, env = _root_environment(flags.opts)
    try:
        return {
            "ORCA": runner.find_orca(flags.orca, env=env, env_file=env_path),
            "xtb": runner.find_program("xtb", explicit=flags.xtb, env=env,
                                       env_file=env_path),
            "CREST": runner.find_program("crest", explicit=flags.crest, env=env,
                                         env_file=env_path),
        }
    except (runner.RunError, OSError) as exc:
        raise UsageError(f"an exploration's chain needs ORCA, xtb and CREST "
                         f"({exc})") from None


def _arm(flags: _Flags, binaries: dict, launcher):
    """The chain's arm: the launcher's `orcamon`, and an environment naming
    the binaries the chain's steps run. `XTBEXE` is resolved in `run`'s order
    -- the process, else the root's `.orcamon.env`, else the xtb binary -- so
    a project's wrapper reaches an ORCA job's xtb (#316)."""
    bin_dir, env = launcher
    env = dict(env)
    env["ORCAMON_ORCA"] = str(binaries["ORCA"])
    env["ORCAMON_XTB"] = str(binaries["xtb"])
    env["ORCAMON_CREST"] = str(binaries["CREST"])
    _env_path, resolved = _root_environment(flags.opts)
    env["XTBEXE"] = resolved.get("XTBEXE") or str(binaries["xtb"])
    return explore.Arm(bin_dir, env)


def _dockings(document: dict, candidates: list) -> dict:
    groups = {}
    for candidate in candidates:
        groups.setdefault(explore.docking_name(document, candidate), []).append(candidate)
    return groups


def _record_starts(flags: _Flags, document: dict, path: Path) -> None:
    """Store `--starts N` in candidates.json before a tier reads it (#351)."""
    if flags.starts is None:
        return
    if flags.starts < 1:
        raise UsageError("--starts takes at least 1")
    document["starts"] = flags.starts
    candidates.write(path, document)


def _plan_crew(document: dict, view, cores: int) -> chain.Plan:
    """A chain plan for the folder's partner steps, dock and CREST: the CREST
    lines and the docking's host, guest and guest points need no Candidate,
    only the partners and the run."""
    candidate = (document["candidates"][0] if document["candidates"]
                 else {"rank": 0, "changes": []})
    return chain.Plan(
        explore.run_for(document, candidate),
        explore.entry_for(document, candidate),
        explore.drafts_for(view.reader.arm, view.reader.tree, document),
        view, cores, timeout=lambda name: str(explore.STEP_TIMEOUT_S),
        dock=explore.docking_name(document, candidate), set_path="set.json",
        stage="push", jobs=explore.partner_jobs(document))


def _plan_crest_lines(plan: chain.Plan) -> list:
    """The conformer searches the plan has not run yet: a flexible partner's
    CREST job, written, started and waited for. A finished search is left
    alone."""
    lines = []
    for name in ("A", "B"):
        if plan.drafts[name].rigid or plan.view.finished(f"crest/{name}"):
            continue
        lines.append("mkdir -p crest")
        if not plan.view.exists(f"crest/{name}"):
            lines.append(chain.crest_line(name, plan.solvent, plan.cores,
                                          job=plan.job(name)))
        lines.append(f"orcamon run crest/{name} --no-focus")
        lines.append(f"orcamon wait crest/{name} --until done --timeout "
                     f"{plan.timeout('CREST_TIMEOUT')}")
    return lines


def _plan_dock_lines(plan: chain.Plan) -> list:
    """The xtb docking jobs: one dock line when the folder holds no docking
    job yet, then a run and a wait for each `g<N>` job that has not finished.
    A folder with finished jobs docks nothing again."""
    folder = plan.tree
    base = folder / plan.dock
    lines = []
    if not any(base.glob("g*/job.xtb")):
        line = (f"orcamon dock {plan.dock_job(plan.host)} {plan.dock_job(plan.guest)}")
        if plan.points:
            line += f" --guest-points {plan.points}"
        if plan.solvent:
            line += f" --solvent {plan.solvent}"
        lines.append(line + f" --no-focus --draft {plan.dock}")
    for job in sorted(base.glob("g*")):
        if not (job / "job.xtb").is_file() or _xtb_dock_finished(job):
            continue
        name = str(job.relative_to(folder))
        lines.append(f"orcamon run {name} --no-focus")
        lines.append(f"orcamon wait {name} --until done --timeout "
                     f"{plan.timeout('DOCK_TIMEOUT')}")
    return lines


def _xtb_dock_finished(job: Path) -> bool:
    try:
        text = (job / "job.out").read_text(errors="replace")
    except OSError:
        return False
    return any(line.strip() == "normal termination of xtb"
               for line in text.splitlines())


def _above_ranks(document: dict, ceiling, reference) -> set:
    if ceiling is None:
        return set()
    found = set()
    for candidate in document["candidates"]:
        value = explore.candidate_reaction_energy(document, candidate,
                                                  reference)
        if value is not None and value > ceiling:
            found.add(candidate["rank"])
    return found


def _run_plan(flags: _Flags, document: dict, path: Path) -> tuple:
    """The planning tier: CREST on the partners, the reference, the ceiling
    re-marked with it, and the xtb docking, then each kept Candidate's scans.
    It starts no ORCA job and writes `plan.json` (#358)."""
    folder = path.parent
    if not any(candidate["screen"] is not None
               for candidate in document["candidates"]):
        raise UsageError("explore --plan needs the product screen: run "
                         "--screen --solvent NAME first")
    binaries = _plan_binaries(flags)
    cores = _cores(flags)
    notes: list = []
    with explore.launcher() as launcher:
        arm = _plan_arm(flags, binaries, launcher)
        env = arm.check_env(folder)
        view = chain.View(chain.Reader(arm, folder))
        plan = _plan_crew(document, view, cores)
        preexisting = explore._preexisting(folder)
        try:
            lines = _plan_crest_lines(plan)
            if lines:
                failure = explore.drive(arm, folder, env, view, lines,
                                        preexisting, plan)
                if failure is not None:
                    notes.append(f"crest: {failure.reason}")
            old_reference = explore.read_reference(folder)
            reference = old_reference
            if reference is None:
                try:
                    reference = _make_reference(arm, folder, document,
                                                binaries, env)
                except _ReferenceNotReady as exc:
                    notes.append(f"reference: {' '.join(str(exc).split())}")
            mapped = explore.one_consent(document)
            ceiling = None if mapped else (
                flags.ceiling if flags.ceiling is not None
                else (document["ceiling"] if document["ceiling"] is not None
                      else DEFAULT_CEILING))
            before = _above_ranks(document, ceiling, old_reference)
            if ceiling is not None:
                explore.mark(document, ceiling, reference)
                candidates.write(path, document)
            crossed = sorted(_above_ranks(document, ceiling, reference)
                             - before)
            for _step in range(2):
                lines = _plan_dock_lines(plan)
                if not lines:
                    break
                failure = explore.drive(arm, folder, env, view, lines,
                                        preexisting, plan)
                if failure is not None:
                    notes.append(f"dock: {failure.reason}")
                    break
            kept = explore.chosen(document, ceiling,
                                  bool(document["open_shell"]), reference)
            sets = {}
            for candidate in kept:
                failure = explore.write_set(arm, folder, env, view, document,
                                            candidate)
                if failure:
                    notes.append(f"c{candidate['rank']}: {failure}")
                    continue
                try:
                    sets[candidate["rank"]] = bondset.read(
                        folder / f"c{candidate['rank']}" / "set.json")
                except (OSError, bondset.SetFileError) as exc:
                    notes.append(f"c{candidate['rank']}: {exc}")
            poses = explore.dock_pool(folder / plan.dock)
            starts = flags.starts if flags.starts is not None else 2
            scans, skipped = explore.plan_scans(
                document, sets, poses, starts, flags.charged_concerted)
            old = explore.read_plan(folder) or {"scans": []}
            merged, fresh = explore.merged_scans(old["scans"], scans)
            explore.write_plan(folder, {
                "schema": explore.PLAN_SCHEMA,
                "solvent": document["solvent"],
                "ceiling": ceiling,
                "starts": starts,
                "poses": explore.pose_entries(poses),
                "scans": merged,
                "charged_skipped": skipped,
            })
            _render_summary(arm, folder, document, cores, chosen=kept,
                            reference=reference)
        finally:
            view.reader.close()
    one_bond = sum(1 for scan in merged if scan["kind"] == "one-bond")
    concerted = len(merged) - one_bond
    lines = [f"plan: {len(merged)} scans ({one_bond} one-bond, {concerted} "
             f"concerted) \u00b7 {len(poses)} poses \u00b7 {len(kept)} Candidates",
             f"new scans: {fresh}"]
    if skipped:
        lines.append("charged, no concerted scan: "
                     + ", ".join(f"c{rank}" for rank in skipped)
                     + " (--charged-concerted includes them)")
    if crossed:
        lines.append("crossed the ceiling with the reference: "
                     + ", ".join(f"c{rank}" for rank in crossed))
    lines += [f"note: {note}" for note in notes]
    return lines, {"ceiling": ceiling, "starts": starts, "poses": len(poses),
                   "scans": merged, "new_scans": fresh,
                   "charged_skipped": skipped, "notes": notes}


def _run_push(flags: _Flags, document: dict, path: Path) -> tuple:
    """The push tier: one docking for the folder's Start pool, then every
    Candidate under the ceiling pushed to its Target complex. A mapped
    reaction's one Candidate has no ceiling: the screen alone decides."""
    if not any(candidate["screen"] is not None
               for candidate in document["candidates"]):
        raise UsageError("explore --push needs the product screen: run "
                         "--screen --solvent NAME first")
    folder = Path(flags.folder)
    mapped = explore.one_consent(document)
    if mapped:
        ceiling = None
    else:
        ceiling = (flags.ceiling if flags.ceiling is not None
                   else (document["ceiling"] if document["ceiling"] is not None
                         else DEFAULT_CEILING))
        explore.mark(document, ceiling, explore.read_reference(folder))
        candidates.write(path, document)
    reference = explore.read_reference(folder)
    chosen = explore.chosen(document, ceiling, bool(document["open_shell"]),
                            reference)
    notes = []
    wanted, minutes, peaks = 0, 0.0, {}
    if chosen:
        binaries = _binaries(flags)
        cores = _cores(flags)
        with explore.launcher() as launcher:
            arm = _arm(flags, binaries, launcher)
            env = arm.check_env(folder)
            preexisting = explore._preexisting(folder)
            try:
                for candidate in chosen:
                    failure = explore.write_set(arm, folder, env,
                                                chain_view(folder, arm), document,
                                                candidate)
                    if failure:
                        notes.append(f"c{candidate['rank']}: {failure}")
                for name, group in sorted(_dockings(document, chosen).items()):
                    failure = explore.dock(arm, folder, env, document, group[0],
                                           cores, preexisting)
                    if failure:
                        notes.append(f"{name}: {failure}")
                with ThreadPoolExecutor(max_workers=min(cores, len(chosen))) as pool:
                    jobs = {pool.submit(explore.push_candidate, arm, folder, env,
                                        document, candidate, cores, preexisting):
                            candidate["rank"] for candidate in chosen}
                    # Every Candidate's notes are kept, whichever one stopped
                    # the command (#323).
                    for job, rank in jobs.items():
                        report = job.result()
                        if report:
                            notes.append(f"c{rank}: {report}")
            except explore.Stopped as stop:
                # A stop keeps what was done: the counts below are read from
                # what the folder holds, with every earlier note and the
                # stop's own (#322).
                notes.append(str(stop))
            states = explore.push_states(arm, folder, document, chosen, cores)
            # The same Candidates `pushed:` counts and `--ts` selects from:
            # those with a push peak (#323).
            pushed_here = [candidate for candidate in chosen
                           if states[candidate["rank"]]["peak"] is not None]
            peaks = states
            reference, reference_note = _reference_for(
                arm, folder, document, binaries, env)
            if reference is not None and ceiling is not None:
                # The reference is often made only now. The ceiling judges the
                # value it gives, so `ts:` counts what --ts will search and a
                # Candidate that crossed the line is named here, at the third
                # consent point.
                explore.mark(document, ceiling, reference)
                candidates.write(path, document)
                for candidate in pushed_here:
                    value = explore.above_ceiling(document, candidate, folder)
                    if value is not None:
                        notes.append(f"c{candidate['rank']} "
                                     f"{explore.above_ceiling_text(value)}")
                pushed_here = [candidate for candidate in pushed_here
                               if explore.above_ceiling(document, candidate,
                                                        folder) is None]
            # Every pushed Candidate under the ceiling is searched, lowest
            # push top first (#352). Each takes its document's chosen starts.
            wanted = len(pushed_here)
            minutes = explore.measured_minutes(
                arm, folder, document, "ec-*/ts/**/job.inp", TS_MINUTES,
                wanted, explore.starts_count(document))
            _render_summary(arm, folder, document, cores, chosen=chosen,
                            states=states, reference=reference,
                            reference_note=reference_note)
    else:
        wanted = 0
        minutes = 0.0
        peaks = {}
        with explore.launcher() as launcher:
            arm = explore.Arm(launcher[0], launcher[1])
            _render_summary(arm, folder, document, 1, chosen=chosen, states={},
                            reference=explore.read_reference(folder))
    reached = sum(1 for state in peaks.values() if state["reached"])
    pushed = sum(1 for state in peaks.values() if state["peak"] is not None)
    noun = "Candidate" if wanted == 1 else "Candidates"
    next_line = f"ts: {wanted} {noun}, about {minutes:g} min"
    lines = [f"pushed: {pushed} Candidates \u00b7 reached the product: {reached}",
             next_line]
    lines += notes
    return lines, {"ceiling": ceiling, "pushed": pushed, "reached": reached,
                   "ts": wanted, "notes": notes}


def chain_view(folder: Path, arm) -> object:
    """A `View` of the Reaction folder, for the driver's status checks."""
    from ...core.chain import Reader, View

    return View(Reader(arm, folder))


class _ReferenceNotReady(Exception):
    """The reference cannot be made now: an unfinished CREST job, an xtb
    failure, or a partner with no SMILES. No file is written and the next
    call tries again (#338)."""


def _make_reference(arm, folder: Path, document: dict, binaries: dict,
                    env: dict) -> dict:
    """Make `reference.json` from each partner's own energy: a flexible
    partner's lowest CREST conformer, read directly, and a rigid partner's
    internal xtb optimisation in a temporary folder, as the screen does
    (#338)."""
    from ...build import screen as chemistry

    reader = chain.Reader(arm, folder)
    try:
        drafts = explore.drafts_for(arm, folder, document)
        jobs = explore.partner_jobs(document)
        partners = []
        for position, item in enumerate(document["partners"]):
            name = "A" if position == 0 else "B"
            if drafts[name].rigid:
                try:
                    species = _partner_species(item, chemistry)
                except UsageError as exc:
                    raise _ReferenceNotReady(str(exc)) from None
                result = _optimise(binaries["xtb"], species,
                                   document.get("solvent"), env)
                if result.get("energy") is None:
                    raise _ReferenceNotReady(
                        f"partner {item['label']} could not be optimised")
                if not result.get("converged"):
                    # An xtb cut at its cycle limit still prints a total
                    # energy; it must not become the run's zero (#342).
                    raise _ReferenceNotReady(
                        f"partner {item['label']} did not converge")
                partners.append({"label": item["label"], "job": jobs[name],
                                 "source": "xtb",
                                 "energy_eh": result["energy"]})
            else:
                crest = f"crest/{name}"
                if not chain.View(reader).finished(crest):
                    raise _ReferenceNotReady(
                        f"{crest} is not finished, so its lowest conformer is "
                        "not there")
                energy = explore.crest_lowest(reader, crest)
                if energy is None:
                    raise _ReferenceNotReady(f"{crest} has no lowest conformer")
                partners.append({"label": item["label"], "job": crest,
                                 "source": "crest", "energy_eh": energy})
        return explore.write_reference(folder, document, partners)
    finally:
        reader.close()


def _reference_for(arm, folder: Path, document: dict, binaries=None,
                   env=None) -> tuple:
    """The folder's reference document and, when it is due but cannot be
    made, why. An existing file is read and starts nothing; a folder with no
    optimised EC or TS has none due; otherwise the tier makes it once
    (#338)."""
    existing = explore.read_reference(folder)
    if existing is not None:
        return existing, None
    if binaries is None or not explore.reference_wanted(folder):
        return None, None
    try:
        return _make_reference(arm, folder, document, binaries, env or {}), None
    except _ReferenceNotReady as exc:
        return None, " ".join(str(exc).split())
    except Exception as exc:  # noqa: BLE001 -- rendering never raises (#338)
        return None, " ".join(str(exc).split()) or "the reference could not be made"


def _species_names(document: dict, records: list) -> list:
    """The name of every species the table prints, as `(species, name)` in
    the order `every_species` gives them: enumeration's bond-order assignment's
    SMILES, made public and imported lazily, or the species' formula when
    RDKit is missing, assigns none, or raises (#339, gate 6).

    A molecule's own charge cannot be read from a bond graph, so a species of
    one molecule is named at the run's total charge, and a species of several
    molecules only when that charge is zero; otherwise it reads its formula,
    never one fragment's neutral SMILES (#342). Core never imports `build`,
    so the names are computed here."""
    species_list = explore.every_species(document, records)
    try:
        from ...build import enumeration as chemistry
    except Exception:  # noqa: BLE001 -- no RDKit is a formula, not a failure
        return [(species, species.formula) for species in species_list]
    charge = chemistry.total_charge(document.get("partners") or [])

    def assigned(molecule, at: int) -> str:
        found = chemistry.bond_order_assignment(
            list(molecule[0]), list(molecule[1]), at)
        if not found or len(found) != 1:
            raise ValueError("no single assignment")
        return found[0]["smiles"]

    names = []
    for species in species_list:
        try:
            if len(species.molecules) == 1:
                parts = [assigned(species.molecules[0], charge)]
            elif charge == 0:
                parts = [assigned(molecule, 0) for molecule in species.molecules]
            else:
                raise ValueError("a charged species of several molecules")
        except Exception:  # noqa: BLE001 -- no name, so the formula is the name
            names.append((species, species.formula))
        else:
            names.append((species, " + ".join(sorted(parts))))
    return names


def _render_summary(arm, folder: Path, document: dict, cores: int = 1,
                    chosen=None, states=None, selected=None, reports=None,
                    stopped: bool = False, notes=None,
                    reference: dict | None = None,
                    reference_note: str | None = None) -> dict:
    """Write `explore.md` from what the folder holds, at any tier. Rendering
    reads the whole folder, so a `--screen` or `--push` run again keeps the
    TSs an earlier `--ts` found, and nothing comes from the clock (#337).
    Returns the status document the tier's lines print."""
    mapping = explore.one_consent(document)
    ceiling = None if mapping else document.get("ceiling")
    if chosen is None:
        chosen = explore.chosen(document, ceiling, bool(document["open_shell"]),
                                reference)
    if states is None:
        try:
            states = explore.push_states(arm, folder, document, chosen, cores)
        except Exception:  # noqa: BLE001 -- a tree that cannot answer has no peaks
            states = {}
    peaks = {rank: state["peak"] for rank, state in states.items()}
    try:
        # Reading is the whole folder's, not the current ceiling's: a TS an
        # earlier tier found stays listed when the ceiling is lowered or the
        # tier is run again (#343).
        searched = [candidate for candidate in document["candidates"]
                    if explore.ts_started(folder, candidate["rank"])]
        records = explore.ts_records(arm, folder, document, searched, cores)
    except Exception:  # noqa: BLE001 -- the same tree cannot be read
        records = []
    # Every Candidate that has a passing TS, including one whose TS the
    # duplicate rule merged into another Candidate's. A TS whose IRC ends are
    # unreadable is no observed step, so it does not hide its Candidate's
    # not finished or miss line; the IRC-ends section still lists it (#339).
    found_ranks = set()
    for record in records:
        if record.get("species") is None:
            continue
        found_ranks.add(record["candidate"]["rank"])
        for job in record.get("duplicates") or []:
            found_ranks.add(int(job.split("/", 1)[0].lstrip("c")))
    if selected is None:
        selected = []
    reports = reports or {}
    missed, unsearched, held = [], [], []
    selected_ranks = {candidate["rank"] for candidate in selected}
    for candidate in chosen:
        rank = candidate["rank"]
        if rank in found_ranks:
            continue
        if not any((folder / f"c{rank}").glob("ec-*")):
            # No encounter complex of the Candidate is on disk. A reacted
            # pool pose may already show its product (#353); otherwise it was
            # never pushed. Only a folder with a docking job has a pool.
            answered = None
            if any((folder / "dock").glob("job.*")):
                try:
                    bare = explore.plan_for(arm, folder, document, candidate,
                                            cores, stage="ts")
                    answered = explore.docking_answer(bare)
                except Exception:  # noqa: BLE001 -- a tree that cannot answer is not pushed
                    answered = None
            missed.append((candidate, "barrierless, product reached"
                           if answered is not None else explore.NOT_PUSHED))
            continue
        try:
            plan = explore.plan_for(arm, folder, document, candidate, cores,
                                    stage="ts")
            numbers = explore.report_numbers(plan, candidate, states.get(rank))
            stage = explore.miss_stage(plan, candidate, numbers,
                                       pushed=peaks.get(rank) is not None,
                                       document=document)
        except Exception:  # noqa: BLE001 -- a Candidate the tree cannot plan answers nothing
            continue
        if stage.startswith(explore.NOT_FINISHED + ":"):
            if notes is not None:
                notes.append(f"c{rank} {stage}")
        if stage != explore.NOT_SEARCHED:
            missed.append((candidate, stage))
        elif rank in selected_ranks or mapping \
                or explore.ts_started(folder, rank):
            # Its search did not start: this run's refusal says so (#323).
            report = reports.get(rank)
            note = ("; ".join(report.refusals) if report and report.refusals
                    else "the run stopped before it" if stopped
                    else "its search did not start")
            held.append((candidate, note))
        else:
            # Pushed, and no tier has searched it yet: a Candidate-level miss,
            # never an unchosen start (#351, #352).
            unsearched.append((candidate, peaks[rank]))
    # A pushed Candidate over the ceiling is outside `chosen`: it says why it
    # got no search, instead of leaving the funnel's count unexplained.
    chosen_ranks = {candidate["rank"] for candidate in chosen}
    for candidate in document["candidates"]:
        rank = candidate["rank"]
        if rank in chosen_ranks or rank in found_ranks \
                or not any((folder / f"c{rank}").glob("ec-*/push/s1")) \
                or explore.ts_started(folder, rank):
            continue
        value = explore.above_ceiling(document, candidate, folder)
        if value is not None:
            missed.append((candidate, explore.above_ceiling_text(value)))
    reader = chain.Reader(arm, folder)
    try:
        counts = explore.read_status(folder, document, arm, cores=cores,
                                     records=records, reader=reader)
        due = (reference is None and reference_note is None
               and explore.reference_wanted(folder))
        table = explore.render_table(
            document, chosen, records, missed, counts,
            unsearched, held, tree=folder, reader=reader,
            docking=explore.docking_reactions(arm, folder, document),
            reference=reference,
                                     reference_note=reference_note,
                                     names=_species_names(document, records),
                                     reference_due=due)
    finally:
        reader.close()
    (folder / "explore.md").write_text(table)
    return counts


def _write_route_table(folder: Path, document: dict, plan: dict,
                       notes: list, arm=None) -> list:
    """Write `explore.md` from what the folder holds, and return its saddles.
    A table is always written from finished saddle records, never from a
    job that had not finished (#367)."""
    saddles = explore.read_saddles(folder)
    try:
        docking = explore.docking_reactions(
            arm or explore.Arm(Path(folder), dict(os.environ)), folder,
            document)
    except Exception:  # noqa: BLE001 -- a pool that cannot be read is no reaction
        docking = []
    (folder / "explore.md").write_text(
        explore.render_route_table(document, plan, saddles, notes=notes,
                                   tree=folder, docking=docking))
    return saddles


def _run_route(flags: _Flags, document: dict, path: Path, plan: dict) -> tuple:
    """The route's TS tier: every planned scan, each guess's two OptTS
    stages, the gate, the merge and one IRC per distinct saddle (#358).
    A SIGTERM during the tier still writes `explore.md` from what finished,
    then the command exits through the interrupt (#367)."""
    folder = Path(flags.folder)
    binaries = _binaries(flags)
    cores = _cores(flags)
    notes: list = []
    interrupted = False
    with explore.launcher() as launcher:
        arm = _arm(flags, binaries, launcher)
        env = arm.check_env(folder)
        try:
            result = explore.run_route(arm, folder, env, document, plan,
                                       binaries, cores, no_irc=flags.no_irc,
                                       progress=lambda text:
                                       print(text, file=sys.stderr))
            notes = result["notes"]
        except KeyboardInterrupt:
            interrupted = True
            notes = ["interrupted: the run was stopped"]
        saddles = _write_route_table(folder, document, plan, notes, arm=arm)
        guesses = (0 if interrupted else result["guesses"])
        scans = (len(plan.get("scans") or []) if interrupted
                 else result["scans"])
        if interrupted:
            # The table is written; the interrupt still ends the command the
            # way it began, so a caller sees 130 and resumes next time.
            raise KeyboardInterrupt
    verified = sum(1 for saddle in saddles if saddle.get("verified"))
    lines = [f"ts: {len(saddles)} saddles \u00b7 {guesses} TS guesses "
             f"\u00b7 {scans} scans",
             f"verified: {verified} \u00b7 wrote {folder / 'explore.md'}"]
    lines += [f"note: {note}" for note in notes]
    return lines, {"scans": scans, "guesses": guesses,
                   "saddles": saddles, "verified": verified, "notes": notes}


def _run_ts(flags: _Flags, document: dict, path: Path) -> tuple:
    """The TS tier: NEB-TS, its gate, the IRC and the push fallback for every
    Candidate under the ceiling, lowest push top first, then `explore.md`.
    A mapped reaction's one Candidate is taken without a ceiling. A folder
    holding `plan.json` takes the route instead (#358, gate 9)."""
    plan = explore.read_plan(Path(flags.folder))
    if plan is not None:
        return _run_route(flags, document, path, plan)
    mapped = explore.one_consent(document)
    folder = Path(flags.folder)
    if flags.ceiling is not None:
        # The third consent point's `--ts --ceiling X` lowers the ceiling
        # there, and records the verdicts it changes (#352).
        explore.mark(document, flags.ceiling, explore.read_reference(folder))
        candidates.write(path, document)
    ceiling = flags.ceiling if flags.ceiling is not None else document["ceiling"]
    if ceiling is None and not mapped:
        raise UsageError("explore --ts needs a ceiling: run --push first")
    chosen = explore.chosen(
        document, ceiling, bool(document["open_shell"]),
        explore.read_reference(folder))
    if not chosen:
        raise UsageError("explore --ts: no Candidate is under the ceiling")
    binaries = _binaries(flags)
    cores = _cores(flags)
    notes = []

    def progress(text):
        print(text, file=sys.stderr)
    with explore.launcher() as launcher:
        arm = _arm(flags, binaries, launcher)
        env = arm.check_env(folder)
        preexisting = explore._preexisting(folder)
        if flags.starts is not None:
            # A larger --starts grows the shortlist; a start not pushed yet is
            # pushed here, to the Candidate's same folder (#351).
            for candidate in chosen:
                try:
                    plan = explore.plan_for(arm, folder, document, candidate,
                                            cores, stage="push")
                except Exception:  # noqa: BLE001 -- a tree that cannot plan is left alone
                    continue
                missing = [number for number in explore.ec_numbers(plan, plan.dock)
                           if not (folder / f"c{candidate['rank']}"
                                   / f"ec-{number}" / "push" / "s1").is_dir()]
                if not missing:
                    continue
                report = explore.push_candidate(arm, folder, env, document,
                                                candidate, cores, preexisting)
                if report:
                    notes.append(f"c{candidate['rank']}: {report}")
        states = explore.push_states(arm, folder, document, chosen, cores)
        peaks = {rank: state["peak"] for rank, state in states.items()}
        tops = {rank: state["top"] for rank, state in states.items()}
        pushed = [candidate for candidate in chosen
                  if peaks.get(candidate["rank"]) is not None]
        if not pushed:
            raise UsageError("explore --ts: no Candidate has been pushed: run "
                             "--push first")
        # Every Candidate under the ceiling is searched, lowest push top
        # first, so a stopped run has done the likeliest (#352).
        selected = sorted(pushed, key=lambda candidate: (
            tops.get(candidate["rank"]) is None,
            tops.get(candidate["rank"]) or 0.0, candidate["rank"]))
        reports, stopped = {}, False
        try:
            for candidate in selected:
                ordered = explore.ordered_starts(states.get(candidate["rank"], {}))
                report = explore.ts_candidate(
                    arm, folder, env, document, candidate, cores, preexisting,
                    progress, starts=[start["number"] for start in ordered],
                    count=explore.starts_count(document))
                reports[candidate["rank"]] = report
                if report:
                    notes.append(f"c{candidate['rank']}: {report}")
                if report.stop:
                    stopped = True
                    break
        except explore.Stopped as stop:
            # A stop keeps what was done: the table and the real counts are
            # written from what the folder holds, with every earlier note
            # and the stop's own (#322).
            stopped = True
            notes.append(str(stop))
        reference, reference_note = _reference_for(
            arm, folder, document, binaries, env)
        counts = _render_summary(arm, folder, document, cores, chosen=chosen,
                                 states=states, selected=selected,
                                 reports=reports, stopped=stopped, notes=notes,
                                 reference=reference,
                                 reference_note=reference_note)
    lines = [f"ts: {counts['searched']} Candidates \u00b7 TS found: {counts['ts']} \u00b7 "
             f"reactions: {counts['reactions']}",
             f"wrote {folder / 'explore.md'}"]
    lines += notes
    return lines, {"ts": counts["searched"], "found": counts["ts"],
                   "reactions": counts["reactions"], "notes": notes}


def _ceiling_kj(document: dict):
    """The folder's stored ceiling in kJ/mol, rounded to 0.1, or None."""
    value = document.get("ceiling")
    return None if value is None else round(value, 1)


def handler(args) -> Result:
    """Run the tier the command line asks for: the product screen, the push,
    the TS search, or a report of where the folder stands."""
    flags = _read(args)
    document = _document(flags)
    try:
        explore.refuse_unknown_sets(flags.folder)
    except bondset.SetFileError as exc:
        raise UsageError(str(exc)) from None
    path = Path(flags.folder) / "candidates.json"
    if flags.starts is not None and not (flags.plan or flags.push or flags.ts):
        raise UsageError("--starts needs --plan, --push or --ts")
    if flags.starts is not None:
        _record_starts(flags, document, path)
    if flags.plan:
        lines, extra = _run_plan(flags, document, path)
        return Result(doc={"folder": str(Path(flags.folder)), "tier": "plan",
                           "candidates": len(document["candidates"]),
                           "ceiling": _ceiling_kj(document), **extra},
                      lines=lines, code=EXIT_OK, capped=False)
    if flags.status:
        with explore.launcher() as launcher:
            arm = explore.Arm(launcher[0], launcher[1])
            counts = explore.read_status(Path(flags.folder), document, arm)
        lines = _status_lines(document, counts)
        return Result(doc={"schema": STATUS_SCHEMA,
                           "folder": str(Path(flags.folder)), "tier": "status",
                           "ceiling": _ceiling_kj(document), **counts},
                      lines=lines, code=EXIT_OK)
    if flags.push:
        lines, extra = _run_push(flags, document, path)
        return Result(doc={"folder": str(Path(flags.folder)), "tier": "push",
                           "candidates": len(document["candidates"]), **extra,
                           "ceiling": _ceiling_kj(document)},
                      lines=lines, code=EXIT_OK, capped=False)
    if flags.ts:
        lines, extra = _run_ts(flags, document, path)
        return Result(doc={"folder": str(Path(flags.folder)), "tier": "ts",
                           "candidates": len(document["candidates"]),
                           "ceiling": _ceiling_kj(document), **extra},
                      lines=lines, code=EXIT_OK, capped=False)
    _run_screen(flags, document, path)
    reference = explore.read_reference(path.parent)
    with explore.launcher() as launcher:
        arm = explore.Arm(launcher[0], launcher[1])
        _render_summary(arm, path.parent, document, 1, reference=reference)
    lines = _screen_lines(document, reference)
    return Result(doc={"folder": str(Path(flags.folder)),
                       "tier": "screen",
                       "candidates": len(document["candidates"]),
                       "stable": sum(1 for candidate in document["candidates"]
                                     if candidate["screen"]
                                     and candidate["screen"]["stable"]),
                       "ceiling": _ceiling_kj(document)},
                  lines=lines, code=EXIT_OK, capped=False)


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler,
                  remote_refused=True)
