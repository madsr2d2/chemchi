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

import argparse
import contextlib
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from ...core import (
    bondset, candidates, chain, crestsearch, cresttoml, explore, liveness,
    pool, runner,
)
from ...core.geometry import read_xyz
from ...core.units import EH_TO_KJ_PER_MOL
from ..constants import EXIT_OK, XTB_DOCK_BUILD
from ._shared import (
    Address, Command, Result, UsageError, _load, _requested_point,
    _root_environment, output, read_common,
)

NAME = "explore"
HELP = "run one tier of a Reaction folder's exploration, or report where it stands"
EXAMPLE = "orcamon explore reaction --screen --solvent water"

# The Energy ceiling's counts the screen prints, in kJ/mol, and its default:
# `core.explore` holds both for the funnel too (#335, #337).
CEILINGS = explore.CEILINGS
DEFAULT_CEILING = explore.DEFAULT_CEILING

# How long one xtb optimisation may take before the species counts as
# unscreened. The screen is analysis, not a job: nothing survives the call.
SCREEN_TIMEOUT_S = 900.0

# At most this many writes of `candidates.json` while the screen records its
# results, plus the final one. A 70 MB file rewritten per Candidate is
# quadratic; ten checkpoints bound what a kill loses without paying that
# (#359).
SCREEN_WRITE_CHUNKS = 10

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
                      help="print where the folder stands: the Candidates with "
                           "something to report (--all for every row)")
    tier.add_argument("--plan", action="store_true",
                      help="run the conformer search, the reference and, for two "
                           "partners, the docking, then plan the scans; a "
                           "one-molecule plan uses its conformers as the Start "
                           "pool, or the search --pool names; starts no ORCA job")
    tier.add_argument("--push", action="store_true", help=argparse.SUPPRESS)
    tier.add_argument("--ts", action="store_true",
                      help="run the planned scans, both OptTS stages, the gate, "
                           "the merge and one IRC per saddle; plans the folder "
                           "first when it holds no plan.json")
    p.add_argument("--all", action="store_true",
                   help="with --status: print every Candidate's row, not only "
                        "the findings")
    p.add_argument("--solvent", metavar="NAME",
                   help="for the first --screen: an ALPB solvent, or 'none' for gas "
                        "phase; later tiers read it from candidates.json")
    p.add_argument("--open-shell", action="store_true",
                   help="with --screen: let Candidates whose product has unpaired "
                        "electrons run")
    p.add_argument("--ceiling", type=float, metavar="KJ",
                   help="with --plan or --ts: the Energy ceiling in kJ/mol (default: "
                        "250, or the ceiling candidates.json already holds)")
    p.add_argument("--starts", type=int, metavar="N",
                   help="how many of a Candidate's closest poses the plan scans and "
                        "the TS search takes (default: 2, or 3 for one molecule), "
                        "stored in candidates.json")
    p.add_argument("--poses", type=int, metavar="N",
                   help="with --plan for two partners: the docking's --nfinal, the "
                        "poses each guest keeps (default: 15); a one-molecule plan "
                        "has no docking")
    p.add_argument("--conformers", type=int, metavar="N",
                   help="with --plan or --ts for two partners: conformers docked "
                        "per flexible partner, spread through its energy-sorted list "
                        "(default: 10); a one-molecule plan reads its pool directly")
    p.add_argument("--pool", metavar="DIR",
                   help="with --plan for one molecule: use a finished conformer "
                        "search's conformers as the Start pool instead of running "
                        "one; the search is copied in and named as supplied, so no "
                        "--crest-ok is asked and no CREST is needed")
    p.add_argument("--crest-ok", action="append", metavar="A|B|all",
                   help="with --plan or --ts: consent to run this conformer "
                        "search (repeatable): A, B or all; a one-molecule folder "
                        "has only A")
    p.add_argument("--crest-floor", type=int, metavar="N",
                   help="with --plan or --ts: the fewest conformers a "
                        "conformer search must hold")
    p.add_argument("--refresh-crest", action="append", metavar="A|B|all",
                   help="with --plan or --ts: re-run this conformer search, "
                        "keeping the old one as crest/<name>.<n> (repeatable); a "
                        "one-molecule folder has only A")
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
    all_rows: bool
    plan: bool
    push: bool
    ts: bool
    charged_concerted: bool
    no_irc: bool
    solvent: str | None
    open_shell: bool
    ceiling: float | None
    starts: int | None
    poses: int | None
    conformers: int | None
    pool: str | None
    crest_ok: list | None
    crest_floor: int | None
    refresh_crest: list | None
    orca: str | None
    xtb: str | None
    crest: str | None
    cores: int | None


def _read(args) -> _Flags:
    return _Flags(opts=read_common(args), folder=args.folder, screen=args.screen,
                  status=args.status, all_rows=args.all,
                  plan=args.plan, push=args.push, ts=args.ts,
                  charged_concerted=args.charged_concerted,
                  no_irc=args.no_irc,
                  solvent=args.solvent, open_shell=args.open_shell,
                  ceiling=args.ceiling, starts=args.starts, poses=args.poses,
                  conformers=args.conformers, pool=args.pool,
                  crest_ok=args.crest_ok, crest_floor=args.crest_floor,
                  refresh_crest=args.refresh_crest,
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


def _molecule_form(flags: _Flags, item: dict, chemistry, folder: Path):
    """One molecule's own geometry, as the screen's provisional base: its job
    geometry at its job input's charge and multiplicity, never a guessed
    SMILES (#331). The job is resolved relative to the Reaction folder being
    screened, not the current directory, so a screen started inside another
    folder measures this folder's molecule (#396)."""
    from ...core.orca_input import read_input

    job = _load(flags.opts, str(Path(folder) / item["job"]))
    document = read_input(job.inp_path) if job.inp_path.is_file() else None
    if document is None:
        raise UsageError(f"explore --screen: {item['job']}: its input states "
                         "no charge: the screen needs the molecule's own "
                         "charge")
    if document.multilayer and "total" in document.layers:
        charge, mult = document.layers["total"]
    else:
        charge, mult = document.charge, document.mult
    if charge is None:
        raise UsageError(f"explore --screen: {item['job']}: its input states "
                         "no charge: the screen needs the molecule's own "
                         "charge")
    atoms = list(_requested_point(job, Address()).atoms)
    return chemistry.Species(smiles="", charge=int(charge),
                             unpaired=max(0, int(mult or 1) - 1),
                             atoms=atoms,
                             bonds=chemistry.geometry_bonds(atoms))


def _partner_forms(item: dict, chemistry) -> list:
    """A partner's stereoisomers, embedded: its SMILES may leave a centre
    open, and the partner's energy is measured from the lowest that holds."""
    smiles = item.get("smiles")
    if not smiles:
        raise UsageError(f"partner {item['label']} has no SMILES on its lineage: "
                         "the screen cannot optimise it")
    # A partner goes to xtb at the charge and unpaired electrons its SMILES
    # states, as a product does: an anion screened neutral shifts every
    # reaction energy of the pair.
    state = chemistry.stated_state(smiles)
    forms = chemistry.species_forms(smiles, *state) if state is not None else []
    if not forms:
        raise UsageError(f"partner {item['label']} ({smiles}) could not be embedded: "
                         "the screen cannot optimise it")
    return forms


def _settled(results) -> tuple[bool, float | None]:
    """Whether one of a species' forms converged and kept its bonds, and the
    lowest energy among the forms that did. `results` holds `(Species,
    optimisation result)` pairs, so a form that would not embed is absent."""
    held = [result for species, result in results
            if result is not None and result["converged"]
            and result["bonds"] == species.bonds]
    energies = [result["energy"] for result in held
                if result["energy"] is not None]
    return bool(held), (min(energies) if energies else None)


def _lowest_converged(results) -> float | None:
    """The lowest energy among a partner's forms that converged, or None when
    none did. A partner has no bond check: its energy is the run's zero."""
    energies = [result["energy"] for _species, result in results
                if result is not None and result["converged"]
                and result["energy"] is not None]
    return min(energies) if energies else None


def _kept(document: dict, ceiling: float, allow_open_shell: bool,
          reference: dict | None = None) -> list:
    """The Candidates a ceiling keeps; the package's one rule."""
    return explore.kept(document, ceiling, allow_open_shell, reference)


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
    stage = ("the pool" if len(document["partners"]) == 1
             else "the docking")
    lines.append(f"plan: run --plan for {stage}, poses and scan counts")
    return lines


def _ts_text(row: dict) -> str:
    """A status row's TS: its job and every imaginary mode it holds (#336)."""
    if not row["ts"]:
        return "no TS"
    if not row.get("imaginary_modes"):
        return row["ts"]
    modes = ", ".join(f"{mode:.2f}" for mode in row["imaginary_modes"])
    return f"{row['ts']} ({modes} cm-1)"


# The stages with nothing to report: no plan yet, no scan for this
# Candidate, or its scans finished and found no saddle. Every other stage is
# a finding, and so is a row with a saddle whatever its stage (#409).
QUIET_STAGES = ("no plan", "not planned", "no peak")


def _status_is_finding(row: dict) -> bool:
    """Whether one `read_status` row is worth printing: it has a saddle, or
    its stage is not one of the quiet ones. This reads the row the route
    already built, so the filter costs no tree read (#409)."""
    return row["saddles"] > 0 or row["stage"] not in QUIET_STAGES


def _status_lines(document: dict, counts: dict, show_all: bool = False) -> list:
    lines = [f"candidates: {len(counts['candidates'])}"]
    images: dict = {}
    if len(document.get("partners") or []) == 1:
        from ...build import enumeration
        images = enumeration.symmetry_images(document)

    def row_line(row: dict) -> str:
        """One Candidate's text row, marked when it is a symmetry image."""
        mark = (f"  \u00b7 symmetry image of c{images[row['rank']]}"
                if row["rank"] in images else "")
        return (f"c{row['rank']}  {row['stage']}  {row['scans']} scans  "
                f"{row['guesses']} guesses  {row['saddles']} saddles  "
                f"{_ts_text(row)}{mark}")

    def append_rows() -> None:
        """The rows to print, then the count of what is hidden: a finding
        keeps its row, a quiet Candidate does not unless --all (#409)."""
        rows = counts["candidates"]
        shown = rows if show_all else [row for row in rows
                                       if _status_is_finding(row)]
        for row in shown:
            lines.append(row_line(row))
        hidden = len(rows) - len(shown)
        if hidden:
            lines.append(f"{hidden} more Candidates with nothing to report "
                         "(--all)")

    if counts.get("plan"):
        plan = counts["plan"]
        lines.append(f"plan: {plan['scans']} scans \u00b7 {plan['poses']} poses "
                     f"\u00b7 {plan['starts']} starts")
        if (counts.get("pool") or {}).get("source") in ("conf", "supplied"):
            lines.append(explore.pool_line(counts["pool"]))
        for name, record in (counts.get("crest") or {}).items():
            lines.append(explore.crest_line(name, record))
        skipped = plan.get("charged_skipped") or []
        if skipped:
            lines.append("charged, no concerted/nested scan: "
                         + ", ".join(f"c{r}" for r in skipped)
                         + " (--charged-concerted includes them)")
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
        append_rows()
        return lines
    if not counts["screened"]:
        lines.append("screen: not run")
    else:
        lines.append(f"screen: {counts['stable']} stable, "
                     f"{counts['unstable']} unstable, "
                     f"{counts['open_shell']} open-shell")
        if explore.one_consent(document):
            lines.append("ceiling: none (the mapped reaction's Candidate)")
        elif document["ceiling"] is None:
            lines.append("ceiling: not chosen")
        else:
            lines.append(f"ceiling: {document['ceiling']:g} kJ/mol")
    lines.append("plan: not run: run --plan for the docking, poses and scan "
                 "counts")
    append_rows()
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
    if len(document["partners"]) == 1:
        # One molecule's base is its own geometry: there is no partner SMILES
        # to embed, and before `reference.json` exists this optimisation is
        # what every reaction energy is measured from (#331).
        partners = [[_molecule_form(flags, document["partners"][0],
                                    chemistry, path.parent)]]
    else:
        partners = [_partner_forms(item, chemistry) for item in document["partners"]]
    built: dict[str, list] = {}
    wanted: dict[str, list] = {}
    for candidate in pending:
        for product in candidate["products"]:
            key = _key(product)
            if key in wanted or key in built:
                continue
            wanted[key] = chemistry.species_forms(product["smiles"],
                                                  product["charge"],
                                                  product["unpaired"])
    with ThreadPoolExecutor(max_workers=_cores(flags)) as pool:
        futures = {}
        for key, forms in wanted.items():
            for index, found in enumerate(forms):
                futures[(key, index)] = pool.submit(_optimise, binary, found,
                                                    solvent, env)
        partner_futures = [pool.submit(_optimise, binary, found, solvent, env)
                           for forms in partners for found in forms]
        for key, forms in wanted.items():
            built[key] = [(found, futures[(key, index)].result())
                          for index, found in enumerate(forms)]
        partner_screens = []
        position = 0
        for forms in partners:
            results = []
            for found in forms:
                results.append((found, partner_futures[position].result()))
                position += 1
            partner_screens.append(results)
    partner_energies = [_lowest_converged(results)
                        for results in partner_screens]
    if any(energy is None for energy in partner_energies):
        raise UsageError("explore --screen: a partner could not be optimised, so "
                         "no reaction energy can be computed")
    # The screen saves the partner energies and every Candidate's product
    # energy sum, in kJ/mol; a reaction energy and the ceiling are taken from
    # them at read time (Decided at gates 4).
    for partner, energy in zip(document["partners"], partner_energies):
        partner["energy_kj"] = energy * EH_TO_KJ_PER_MOL

    step = max(1, len(pending) // SCREEN_WRITE_CHUNKS)
    for number, candidate in enumerate(pending, 1):
        settled = [_settled(built[_key(product)])
                   for product in candidate["products"]]
        stable = all(held for held, _energy in settled)
        energies = [energy for _held, energy in settled]
        candidate["screen"] = {
            "stable": bool(stable),
            "product_energy_kj": (None if any(value is None for value in energies)
                                  else sum(energies) * EH_TO_KJ_PER_MOL),
            "above_ceiling": None,
            "open_shell": any(product["unpaired"] > 0
                              for product in candidate["products"]),
        }
        if number % step == 0:
            candidates.write(path, document)
    candidates.write(path, document)


def _plan_binaries(flags: _Flags, crest: bool = True) -> dict:
    """The xtb and, when the plan runs a search, CREST a planning tier runs.
    It starts no ORCA job, so an ORCA need not be installed for `--plan`
    (#358); a rigid molecule resolves xtb only, so a host without CREST can
    plan it (#331)."""
    env_path, env = _root_environment(flags.opts)
    try:
        found = {"xtb": runner.find_program("xtb", explicit=flags.xtb, env=env,
                                            env_file=env_path)}
        found["CREST"] = (runner.find_program("crest", explicit=flags.crest,
                                              env=env, env_file=env_path)
                          if crest else None)
        return found
    except (runner.RunError, OSError) as exc:
        wanted = "xtb and CREST" if crest else "xtb"
        raise UsageError(f"explore --plan needs {wanted} ({exc})") from None


def _plan_arm(flags: _Flags, binaries: dict, launcher):
    """The arm a planning tier runs with: xtb and CREST named, and no ORCA,
    since no ORCA job is started."""
    bin_dir, env = launcher
    env = dict(env)
    env["ORCAMON_XTB"] = str(binaries["xtb"])
    if binaries.get("CREST") is not None:
        env["ORCAMON_CREST"] = str(binaries["CREST"])
    _env_path, resolved = _root_environment(flags.opts)
    env["XTBEXE"] = resolved.get("XTBEXE") or str(binaries["xtb"])
    return explore.Arm(bin_dir, env)


def _binaries(flags: _Flags, crest: bool = True) -> dict:
    """The ORCA, xtb and, when the chain runs a search, CREST a chain tier
    runs, by flag or by the person's own variables, as `run` resolves them. A
    one-molecule route starts no search, so it needs no CREST (#331)."""
    env_path, env = _root_environment(flags.opts)
    try:
        found = {
            "ORCA": runner.find_orca(flags.orca, env=env, env_file=env_path),
            "xtb": runner.find_program("xtb", explicit=flags.xtb, env=env,
                                       env_file=env_path),
        }
        found["CREST"] = (runner.find_program("crest", explicit=flags.crest,
                                              env=env, env_file=env_path)
                          if crest else None)
        return found
    except (runner.RunError, OSError) as exc:
        wanted = "ORCA, xtb and CREST" if crest else "ORCA and xtb"
        raise UsageError(f"an exploration's chain needs {wanted} ({exc})") from None


def _arm(flags: _Flags, binaries: dict, launcher):
    """The chain's arm: the launcher's `orcamon`, and an environment naming
    the binaries the chain's steps run. `XTBEXE` is resolved in `run`'s order
    -- the process, else the root's `.orcamon.env`, else the xtb binary -- so
    a project's wrapper reaches an ORCA job's xtb (#316)."""
    bin_dir, env = launcher
    env = dict(env)
    env["ORCAMON_ORCA"] = str(binaries["ORCA"])
    env["ORCAMON_XTB"] = str(binaries["xtb"])
    if binaries.get("CREST") is not None:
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


def _plan_crew(document: dict, view, cores: int,
               conformers: int = chain.DEFAULT_CONFORMERS) -> chain.Plan:
    """A chain plan for the folder's partner steps, dock and CREST: the CREST
    lines and the docking's host, guest and their chosen conformers need no
    Candidate, only the partners and the run."""
    candidate = (document["candidates"][0] if document["candidates"]
                 else {"rank": 0, "changes": []})
    return chain.Plan(
        explore.run_for(document, candidate),
        explore.entry_for(document, candidate),
        explore.drafts_for(view.reader.arm, view.reader.tree, document),
        view, cores, timeout=explore.plan_timeout,
        dock=explore.docking_name(document, candidate), set_path="set.json",
        stage="push", jobs=explore.partner_jobs(document),
        conformers=conformers)


def _crest_names(plan: chain.Plan) -> list[str]:
    """The partners whose search the plan decides: a rigid partner has no
    CREST search at all, and a one-molecule plan has only A (#331)."""
    return [name for name in ("A", "B")
            if name in plan.drafts and not plan.drafts[name].rigid]


class _OneCrestPlan:
    """What a one-molecule plan gives the conformer search's decisions: its
    one draft, its solvent, its cores and its partner job. The two-partner
    plan's `chain.Plan` carries a B as well (#331)."""

    def __init__(self, draft, solvent, cores: int, job: str = "partners/A"):
        self.drafts = {"A": draft}
        self.solvent = solvent
        self.cores = cores
        self.jobs = {"A": job}

    def job(self, name: str) -> str:
        return self.jobs[name]

    def timeout(self, name: str) -> str:
        return explore.plan_timeout(name)


def _crest_identity(plan: chain.Plan, name: str) -> dict:
    """The conformer search a plan would derive now for partner `name`: the
    partner's latest geometry, its charge and multiplicity, and what
    `chain.crest_line` would write for the plan's solvent."""
    draft = plan.drafts[name]
    if draft.charge is None or draft.mult is None:
        # A partner without an ORCA input (a standalone xtb job) has no charge
        # or multiplicity to read, and a search needs both (review finding 5).
        raise UsageError(f"explore --plan: {plan.job(name)}: the partner's "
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


def _crest_unverified(job: str, name: str, reason: str) -> str:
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
    one-molecule folder has only A (#331)."""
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
                    raise UsageError(
                        f"explore --plan: {flag} {name} is not this folder's "
                        f"search: it has only {', '.join(allowed)}")
                names.add(name)
            else:
                raise UsageError(f"explore --plan: {flag} {part!r} is not "
                                 "A, B or all")
    return names


def _crest_floor(old_plan: dict, name: str, flag: int | None) -> int | None:
    """The floor a search is held to now: the flag when given, else the floor
    its `plan.json` entry recorded, so a resume applies the same standard."""
    if flag is not None:
        return flag
    entry = (old_plan.get("crest") or {}).get(name)
    floor = entry.get("floor") if isinstance(entry, dict) else None
    return floor if isinstance(floor, int) else None


def _crest_floor_refusal(job: str, name: str, conformers, floor: int) -> str:
    """The one-line refusal a reused search below the declared floor makes:
    what it found, the floor, and the flag that re-runs it."""
    found = (f"{conformers} conformers" if conformers is not None
             else "no conformer count")
    return (f"explore --plan: {job} holds {found}, below the declared floor "
            f"{floor} (--refresh-crest {name} runs it again)")


def _plan_crest(flags: _Flags, plan: chain.Plan, folder: Path, view,
                preexisting: set, old_plan: dict) -> tuple:
    """The conformer searches the plan decides, from each search's own files.

    A search absent from the tree is derived, run and waited for. One whose
    `job.toml`, `job.xyz` and settings are the plan's is reused when it
    finished, and resumed (not derived again) when it did not. One that
    differs, or whose own files cannot be verified, is a one-line refusal
    naming the field or file and both values or `--refresh-crest <name>`;
    nothing starts and nothing is written. `--refresh-crest <name>` moves the
    old search to the next free `crest/<name>.<n>` and derives a fresh one.
    It writes nothing itself: a refusal of the second search must leave the
    first one's consent unwritten too (review finding 2), so the consents to
    record come back to the caller, which writes them once every search is
    decided. Returns `(command lines, report lines, plan.json records,
    searches to read after the wait, consents to write)`."""
    lines, reports, records, pending, consents = [], [], {}, [], []
    allowed = ("A",) if len(plan.drafts) == 1 else ("A", "B")
    refresh = _crest_flag_names(flags.refresh_crest, "--refresh-crest", allowed)
    accepted = _crest_flag_names(flags.crest_ok, "--crest-ok", allowed)
    for name in _crest_names(plan):
        job = f"crest/{name}"
        identity = _crest_identity(plan, name)
        identity_digest = crestsearch.digest(identity)
        floor = _crest_floor(old_plan, name, flags.crest_floor)
        exists = (folder / job).is_dir()
        if exists and name in refresh:
            # A refresh asks again, however old the consent: the flag is the
            # acceptance, and nothing moves without it.
            if name not in accepted:
                raise UsageError(_crest_consent(name, identity))
            archive = _free_crest_archive(folder, job)
            lines.append(f"mv {job} {archive}")
            reports.append(f"{job}: archived as {archive}")
            consents.append((name, identity_digest))
            # The draft this run's tree held is gone: the new derive must
            # write one, not be skipped as an interrupted draft.
            preexisting.discard(job)
            exists = False
        if exists:
            recorded, reason = crestsearch.recorded(folder / job)
            if recorded is None:
                raise UsageError(_crest_unverified(job, name, reason))
            decision = crestsearch.compare(recorded, identity)
            if decision.kind == "refuse":
                raise UsageError(_crest_mismatch(job, name, decision))
            if view.finished(job):
                record = explore.crest_record(name, identity, view.reader,
                                              folder, "reused", floor)
                if floor is not None and (
                        record["conformers"] is None
                        or record["conformers"] < floor):
                    raise UsageError(_crest_floor_refusal(
                        job, name, record["conformers"], floor))
                records[name] = record
                reports.append(explore.crest_line(name, record))
                continue
            # The search is this one and has not finished: resume it, never
            # derive it again, and ask nothing new.
            lines += [f"orcamon run {job} --no-focus",
                      f"orcamon wait {job} --until done --timeout "
                      f"{plan.timeout('CREST_TIMEOUT')}"]
            pending.append((name, identity, floor))
            continue
        # A first derive asks; a consent recorded for this identity answers
        # a resume that was cut between consent and the search folder.
        if name not in accepted and not crestsearch.consent_matches(
                folder, name, identity_digest):
            raise UsageError(_crest_consent(name, identity))
        consents.append((name, identity_digest))
        lines += ["mkdir -p crest",
                  chain.crest_line(name, plan.solvent, plan.cores,
                                   job=plan.job(name)),
                  f"orcamon run {job} --no-focus",
                  f"orcamon wait {job} --until done --timeout "
                  f"{plan.timeout('CREST_TIMEOUT')}"]
        pending.append((name, identity, floor))
    return lines, reports, records, pending, consents


def _crest_progress(line: str) -> None:
    """One chunk's progress line, printed as the chunk ends, on the channel
    the route tier's progress uses: a line kept for the final report reached
    the person only after the whole plan ended, and never when the search
    later died (review finding 1)."""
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
        record = explore.crest_record(name, identity, view.reader, folder,
                                      "ran", floor)
        if floor is not None and (record["conformers"] is None
                                  or record["conformers"] < floor):
            record["state"] = "below_floor"
        records[name] = record
        reports.append(explore.crest_line(name, record))



def _plan_dock_lines(plan: chain.Plan, poses: int | None = None) -> list:
    """The xtb docking jobs: a dock line for the chosen conformers the folder
    does not hold yet, then a run and a wait for each `g<N>` or `h<N>` job
    that has not finished. A finished job docks nothing again, and a raised
    `--conformers` adds only the new ones (#377)."""
    folder = plan.tree
    base = folder / plan.dock
    lines = []
    guest_points, host_points = plan.guest_points(), plan.host_points()
    # The lowest pair always docks, even for a rigid guest; the other chosen
    # conformers join it (#377).
    wanted = ["g1"] + [f"g{point}" for point in guest_points if point != 1]
    wanted += [f"h{point}" for point in host_points]
    missing = [name for name in wanted
               if not (base / name / "job.xtb").is_file()]
    if missing:
        line = (f"orcamon dock {plan.dock_job(plan.host)} {plan.dock_job(plan.guest)}")
        if guest_points and len(guest_points) > 1:
            line += f" --guest-points {','.join(str(p) for p in guest_points)}"
        if host_points:
            line += f" --host-points {','.join(str(p) for p in host_points)}"
        if plan.solvent:
            line += f" --solvent {plan.solvent}"
        if poses is not None:
            line += f" --poses {poses}"
        if base.exists():
            line += " --add"
        lines.append(line + f" --no-focus --draft {plan.dock}")
    jobs = [job for pattern in ("g*", "h*")
            for job in sorted(base.glob(pattern)) if job.is_dir()]
    for job in jobs:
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


def _docked_nfinal(base: Path) -> int | None:
    """The `--nfinal` a finished docking's own job line asks for, or None."""
    for job in [job for pattern in ("g*", "h*")
                for job in sorted(base.glob(pattern))]:
        if not (job / "job.xtb").is_file() or not _xtb_dock_finished(job):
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


def _plan_pose_count(held: dict, poses) -> int:
    return len(held.get("poses") or []) if held else len(poses)


def _nested_line(bound: int) -> str:
    """The plan's Nested-fallback bound, as the consent line prints it."""
    if not bound:
        return "nested: none"
    return (f"nested: up to {bound} extra scans (3 per Candidate "
            "shortlisted pose) if the first pass has no hit")


def _dock_jobs(folder: Path, dock: str) -> list:
    """Every written docking job under `folder/dock`."""
    base = folder / dock
    return [job for pattern in ("g*", "h*")
            for job in sorted(base.glob(pattern))
            if job.is_dir() and (job / "job.xtb").is_file()]


def _running_dock_jobs(folder: Path, jobs: list) -> list:
    """The docking jobs a plan must not rewrite or start: those with a live
    program in their own folder when it begins (#380, gates 36 and 49). The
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
    path.write_text(explore.scan_xyz(atoms, comment))


def _optimise_member(binary, member: Path, charge: int, mult: int,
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
        raise UsageError(f"explore --plan: {member.relative_to(member.parents[1])}: "
                         f"the member could not be optimised ({exc})") from None
    (member / "job.out").write_text(done.stdout + done.stderr)


def _build_conf_pool(folder: Path, draft, binaries: dict, env: dict,
                     solvent: str | None, started: set | None = None) -> None:
    """Build a rigid molecule's `conf/` ensemble from its job geometry: ten
    ETKDG conformers in the job's atom order, each optimised at GFN2. A
    changed molecule or solvent rebuilds it; an unchanged one is reused. The
    molecule is its elements in order and its bond graph, as well as its
    charge, multiplicity, solvent and count, so a same-size isomer rebuilds
    the ensemble (#396)."""
    from ...build import ensemble

    if draft.charge is None or draft.mult is None:
        raise UsageError(f"explore --plan: partners/{draft.name}: the charge and "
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


def _one_crest_flags(flags: _Flags) -> None:
    """A one-molecule folder has one search, A: a B-named consent or refresh
    is a usage error naming A (#331)."""
    _crest_flag_names(flags.crest_ok, "--crest-ok", ("A",))
    _crest_flag_names(flags.refresh_crest, "--refresh-crest", ("A",))


@dataclass
class _PlanState:
    """What a planning tier and its shared wrapper exchange: the launcher's
    arm and environments, the view, the jobs this run started, and the
    things the wrapper needs when a stop or an interrupt ends the tier
    (#331, #396)."""
    started: set = field(default_factory=set)
    notes: list = field(default_factory=list)
    kept: list = field(default_factory=list)
    reference: dict | None = None
    stopped: str | None = None
    arm: object | None = None
    env: dict | None = None
    job_env: dict | None = None
    view: object | None = None
    binaries: dict | None = None
    draft: object | None = None


@contextlib.contextmanager
def _plan_session(flags: _Flags, folder: Path, cores: int, document: dict,
                  prepare):
    """The wrapper every `--plan` runs in (#331, #396): one launcher, one
    view, the SIGTERM/Ctrl-C handler, and one place where a refused run, a
    timeout, a person's stop and an interrupt are handled. `prepare(launcher,
    state)` resolves the binaries the tier needs and may read the drafts to
    decide them; `body` is the code between the `with`'s colon.

    A stop is kept as a note and the table is rewritten from what finished
    (#373); a timeout stops the jobs the run started and is a usage error; an
    interrupt stops them and ends the command through `KeyboardInterrupt`,
    so the caller sees 130 (#358, finding 2)."""
    state = _PlanState()
    with explore.interrupt_signals():
        with explore.launcher() as launcher:
            binaries = prepare(launcher, state)
            state.binaries = binaries
            state.arm = _plan_arm(flags, binaries, launcher)
            state.env = state.arm.check_env(folder)
            state.job_env = {**state.env, "OMP_NUM_THREADS": str(cores),
                             "MKL_NUM_THREADS": str(cores),
                             "OMP_STACKSIZE": "1G"}
            state.view = chain.View(chain.Reader(state.arm, folder))
            try:
                try:
                    yield state
                finally:
                    state.view.reader.close()
                    state.view = None
            except explore.Refused as stop:
                raise UsageError(f"explore --plan: {stop}") from None
            except explore.TimedOut as stop:
                # The launcher is still here, so its `orcamon` can stop the
                # jobs this run started (#396).
                explore.stop_jobs(state.arm, folder, state.job_env or {},
                                  state.started)
                raise UsageError(f"explore --plan: {stop}") from None
            except explore.Stopped as stop:
                state.notes.append(str(stop))
                state.stopped = str(stop)
                _render_summary(state.arm, folder, document, cores,
                                chosen=state.kept, reference=state.reference)
            except KeyboardInterrupt:
                explore.stop_jobs(state.arm, folder, state.job_env or {},
                                  state.started)
                _render_summary(state.arm, folder, document, cores,
                                chosen=state.kept, reference=state.reference)
                raise


def _plan_one(flags: _Flags, document: dict, path: Path) -> tuple:
    """A one-molecule plan: its Start pool is its conformers. A rigid
    molecule's pool is the `conf/` ETKDG ensemble; a flexible one's is its
    one `crest/A` search, read directly; a run given `--pool` uses the
    finished search it names, copied in as a supplied pool. The reference is
    that pool's lowest member, and no docking runs (ADR 0027, #397)."""
    folder = path.parent
    if not any(candidate["screen"] is not None
               for candidate in document["candidates"]):
        raise UsageError("explore --plan needs the product screen: run "
                         "--screen --solvent NAME first")
    _one_crest_flags(flags)
    cores = _cores(flags)
    # The starts are the ones stored by an earlier plan when this call names
    # none, as the two-partner plan keeps them (#351, #396).
    starts = pool.starts(document, flags.starts)
    old_plan = explore.read_plan(folder) or {}
    # A supplied pool is this call's when it names one, and the folder's when
    # an earlier plan copied one in (#397).
    supplied = bool(
        flags.pool is not None
        or ((old_plan.get("pool") or {}).get("source") == "supplied"
            and (folder / "pool" / "conformers.xyz").is_file()))
    if supplied and (flags.crest_ok or flags.refresh_crest
                     or flags.crest_floor is not None):
        raise UsageError("explore --plan: a supplied pool runs no conformer "
                         "search, so --crest-ok, --crest-floor and "
                         "--refresh-crest name nothing")
    # A replan keeps the charged-Candidate consent an earlier plan or a
    # stopped one stored, as the two-partner plan does (#379, #380, #396).
    request = explore.read_request(folder)
    charged_concerted = bool(flags.charged_concerted
                             or (request or {}).get("charged_concerted")
                             or old_plan.get("charged_concerted"))
    notes: list = []
    kept: list = []
    skipped: list = []
    crossed: list = []
    crest_reports: list = []
    crest_records: dict = {}
    pool_source = "conf"
    ceiling = None
    reference = None
    merged, fresh, poses = [], 0, []
    bound = 0

    def prepare(launcher, state):
        reader_arm = explore.Arm(launcher[0], launcher[1])
        try:
            drafts = explore.drafts_for(reader_arm, folder, document)
        except explore.ExploreError as exc:
            raise UsageError(str(exc)) from None
        draft = drafts.get("A")
        if draft is None:
            raise UsageError("explore --plan: the document names no partner A")
        state.draft = draft
        return _plan_binaries(flags, crest=not draft.rigid and not supplied)

    # The request is the plan's first step, before any job (#380, #396).
    explore.write_one_request(folder, charged_concerted)
    with _plan_session(flags, folder, cores, document, prepare) as state:
        notes = state.notes
        draft = state.draft
        arm, env, job_env = state.arm, state.env, state.job_env
        view = state.view
        changed_pool = False
        if supplied:
            if flags.pool is not None:
                changed_pool = _write_supplied_pool(flags, folder, draft)
            pool_source = "supplied"
            poses = explore.supplied_pool(folder / "pool")
            if not poses:
                raise UsageError("explore --plan: the supplied pool holds no "
                                 "frame that states an energy")
        elif draft.rigid:
            _build_conf_pool(folder, draft, state.binaries, job_env,
                             document.get("solvent"), state.started)
            poses = explore.conf_pool(folder / "conf")
            if not poses:
                raise UsageError("explore --plan: the conf ensemble holds no "
                                 "member whose optimisation kept its bonds")
        else:
            pool_source = "crest/A"
            poses = _one_crest_pool(flags, document, folder, view, arm,
                                    job_env, draft, cores, notes,
                                    crest_reports, crest_records,
                                    state.started)
        old_reference = explore.read_reference(folder)
        if changed_pool:
            # A different supplied pool is a different zero: the reference is
            # rewritten from it, as a first plan writes it (#397).
            old_reference = None
        ceiling = (flags.ceiling if flags.ceiling is not None
                   else (document["ceiling"]
                         if document["ceiling"] is not None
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
            reference = explore.write_reference(folder, document, [{
                "label": "A", "job": job, "source": source,
                "energy_eh": lowest.energy_eh}])
        state.reference = reference
        explore.mark(document, ceiling, reference)
        candidates.write(path, document)
        crossed = sorted(_above_ranks(document, ceiling, reference) - before)
        kept = explore.chosen(document, ceiling,
                              bool(document["open_shell"]), reference)
        state.kept = kept
        sets = {}
        for candidate in kept:
            failure = explore.write_set(arm, folder, env, view,
                                        document, candidate)
            if failure:
                notes.append(f"c{candidate['rank']}: {failure}")
                continue
            try:
                sets[candidate["rank"]] = bondset.read(
                    folder / f"c{candidate['rank']}" / "set.json")
            except (OSError, bondset.SetFileError) as exc:
                notes.append(f"c{candidate['rank']}: {exc}")
        scans, skipped = explore.plan_scans(
            document, sets, poses, starts, charged_concerted, tree=folder)
        bound = explore.nested_bound(document, sets, poses, starts)
        old = explore.read_plan(folder) or {"scans": []}
        merged, fresh = explore.merged_scans(old["scans"], scans)
        explore.write_plan(folder, {
            "schema": explore.PLAN_SCHEMA,
            "solvent": document["solvent"],
            "ceiling": ceiling,
            "starts": starts,
            "pool": {"source": pool_source},
            "poses": explore.pose_entries(poses),
            "scans": merged,
            "charged_skipped": skipped,
            "charged_concerted": charged_concerted,
            "conformers": len(poses),
            "crest": crest_records,
            "nested_bound": bound,
        })
        _render_summary(arm, folder, document, cores, chosen=kept,
                        reference=reference)
    stopped = state.stopped
    kept_plan = explore.read_plan(folder) or {}
    if stopped is not None:
        merged = kept_plan.get("scans") or merged
        fresh = 0
        poses = kept_plan.get("poses") or poses
    record = explore.pool_record(folder, pool_source)
    bound = kept_plan.get("nested_bound", bound)
    one_bond = sum(1 for scan in merged if scan["kind"] == "one-bond")
    concerted = sum(1 for scan in merged if scan["kind"] == "concerted")
    proton = sum(1 for scan in merged if scan["kind"] == "proton-transfer")
    pool_lines = (list(crest_reports) if pool_source == "crest/A"
                  else [explore.pool_line(record)])
    lines = [*pool_lines,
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
                             (kept_plan.get("poses") or [])],
             "scans": merged, "new_scans": fresh,
             "charged_skipped": skipped,
             "charged_concerted": charged_concerted,
             "crossed_ceiling": crossed, "notes": notes,
             "pool": record, "crest": crest_records,
             "nested_bound": bound}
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
    the file's own order, so a supplied pool keeps every row it was given
    (#397)."""
    lines = text.splitlines()
    frames, index = [], 0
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


def _write_supplied_pool(flags: _Flags, folder: Path, draft) -> bool:
    """Copy the finished search `--pool` names into `pool/` as the folder's
    supplied pool, and record where it came from in `pool/provenance.json`:
    the search's path, frame count, lowest energy, the file's digest, the
    identity its own inputs carry (or the reason they cannot be read) and the
    note that it is not the plan's own search. The frames are renumbered into
    the molecule's own atom order when the search wrote another one; a search
    of another molecule is refused. Returns whether the copied pool differs
    from the one the folder held (#397)."""
    from ...core import graph as graphs
    from ...core.edit import bonded_pairs

    source = Path(flags.pool).expanduser()
    if not source.is_absolute():
        source = Path.cwd() / source
    frames_path = source / "crest_conformers.xyz"
    if not frames_path.is_file():
        raise UsageError(f"explore --plan: {source} holds no crest_conformers.xyz: "
                         "--pool takes a finished conformer search")
    try:
        raw = frames_path.read_text()
        frames = _xyz_frames(raw)
        atoms = [_row_atoms(rows) for _comment, rows in frames]
    except (OSError, ValueError, IndexError) as exc:
        raise UsageError(f"explore --plan: {frames_path} cannot be read "
                         f"({exc})") from None
    if not frames:
        raise UsageError(f"explore --plan: {frames_path} holds no conformer")
    wanted = [atom[0] for atom in draft.atoms]
    observed = [atom[0] for atom in atoms[0]]
    if sorted(observed) != sorted(wanted):
        raise UsageError(
            f"explore --plan: {frames_path}: the search is of another "
            f"molecule: its frame holds {len(observed)} atoms "
            f"({_composition(observed)}) and this molecule holds "
            f"{len(wanted)} atoms ({_composition(wanted)})")
    plan_graph = graphs.graph(
        wanted, [(i, j, "") for i, j in bonded_pairs(draft.atoms)])
    frame_graph = graphs.graph(
        observed, [(i, j, "") for i, j in bonded_pairs(atoms[0])])
    mapping = (list(range(len(plan_graph)))
               if graphs.identity_isomorphism(plan_graph, frame_graph)
               else next(iter(graphs.mappings(plan_graph, frame_graph)), None))
    if mapping is None:
        raise UsageError(
            f"explore --plan: {frames_path}: the search's bond graph is not "
            "this molecule's, so its conformers cannot start a scan")
    energies = []
    for comment, _rows in frames:
        try:
            energies.append(float(str(comment).split()[0]))
        except (ValueError, IndexError):
            continue
    if not energies:
        raise UsageError(f"explore --plan: {frames_path}: no frame states an "
                         "energy")
    written = []
    for comment, rows in frames:
        order = rows if mapping == list(range(len(mapping))) else [
            rows[mapping[index]] for index in range(len(mapping))]
        written.append(f"{len(order)}\n{comment}\n" + "\n".join(order) + "\n")
    copied_text = "".join(written)
    copied = folder / "pool" / "conformers.xyz"
    digest = hashlib.sha256(copied_text.encode()).hexdigest()
    previous = explore.pool_provenance(folder / "pool").get("sha256")
    copied.parent.mkdir(parents=True, exist_ok=True)
    copied.write_text(copied_text)
    identity, reason = crestsearch.recorded(source)
    # A search whose whole identity cannot be read still says what `job.toml`
    # names for its runtype and constraints: the line claims that much, and
    # the record says the identity itself was unreadable (#397).
    document = cresttoml.read(source / "job.toml") or {}
    record = {
        "schema": 1,
        "source": str(source),
        "given": str(flags.pool),
        "conformers": len(energies),
        "lowest_eh": min(energies),
        "sha256": digest,
        "renumbered": mapping != list(range(len(mapping))),
        "identity": "read" if identity is not None else "unreadable",
        "identity_reason": reason,
        "runtype": (identity or {}).get("runtype") or (
            cresttoml.runtype(document) if document else None),
        "levels": (identity or {}).get("levels") or (
            cresttoml.levels(document) or None),
        "quick": (identity or {}).get("quick"),
        "constraints": (identity or {}).get("constraints") or (
            document.get("constraints") if document else None),
        "crest_version": crestsearch.version(source),
        "note": "supplied; not the plan's own search",
    }
    (folder / "pool" / "provenance.json").write_text(
        json.dumps(record, indent=1) + "\n")
    return previous != digest


def _one_crest_pool(flags: _Flags, document: dict, folder: Path, view, arm,
                    job_env: dict, draft, cores: int, notes: list,
                    reports: list, records: dict, started: set) -> list:
    """A flexible one-molecule pool: run or reuse its one `crest/A` search
    through #382's identity, consent and floor, then read its conformers
    directly (#331). The jobs it starts go into `started`, so the shared plan
    wrapper can stop them on a timeout or an interrupt (#396)."""
    one_plan = _OneCrestPlan(draft, document.get("solvent"), cores)
    preexisting = explore._preexisting(folder)
    old_plan = explore.read_plan(folder) or {}
    (crest_lines, found_reports, found_records, pending,
     consents) = _plan_crest(flags, one_plan, folder, view, preexisting,
                             old_plan)
    reports.extend(found_reports)
    records.update(found_records)
    for name, identity_digest in consents:
        crestsearch.write_consent(folder, name, identity_digest)
    if crest_lines:
        failure = explore.drive(arm, folder, job_env, view, crest_lines,
                                preexisting, on_start=started.add,
                                chunked={"crest/A"},
                                on_chunk=_crest_progress)
        if failure is not None:
            notes.append(f"crest: {failure.reason}")
    if not view.finished("crest/A"):
        detail = "; ".join(notes)
        raise UsageError("explore --plan: CREST did not finish for crest/A"
                         + (f": {detail}" if detail else ""))
    _finish_crest(pending, records, reports, folder, view)
    poses = explore.crest_pool(folder / "crest" / "A")
    if not poses:
        raise UsageError("explore --plan: crest/A holds no conformer")
    return poses


def _run_plan(flags: _Flags, document: dict, path: Path) -> tuple:
    """The plan tier, holding the folder's route record while it runs, so a
    second writing tier refuses during CREST and the docking too (#358,
    gate 73, review 7)."""
    explore.write_route_pid(path.parent, kind="plan")
    try:
        return _plan_steps(flags, document, path)
    finally:
        explore.clear_route_pid(path.parent)


def _plan_steps(flags: _Flags, document: dict, path: Path) -> tuple:
    """The planning tier: CREST on the partners, the reference, the ceiling
    re-marked with it, and the xtb docking, then each kept Candidate's scans.
    It starts no ORCA job and writes `plan.json` (#358).

    A stored `starts` is the plan's when no `--starts` is given, `--poses`
    cannot differ from a finished docking, and a docking that does not finish
    stops the plan with a non-zero exit and no `plan.json` (#358, gates
    20-22, 36 and 39). A person's stop still exits as a stop and rewrites
    `explore.md` from what finished (finding 2)."""
    folder = path.parent
    if len(document["partners"]) == 1:
        return _plan_one(flags, document, path)
    if flags.pool is not None:
        raise UsageError("explore --plan: --pool supplies one molecule's Start "
                         "pool; a two-partner run starts from its docking")
    if not any(candidate["screen"] is not None
               for candidate in document["candidates"]):
        raise UsageError("explore --plan needs the product screen: run "
                         "--screen --solvent NAME first")
    binaries = _plan_binaries(flags)
    cores = _cores(flags)
    notes: list = []
    starts = flags.starts if flags.starts is not None else int(
        document.get("starts") or 2)
    starts = max(1, starts)
    old_plan = explore.read_plan(folder) or {}
    dock = (explore.docking_name(document, document["candidates"][0])
            if document["candidates"] else "dock")
    request = explore.read_request(folder / dock)
    stored_conformers = ((request or {}).get("conformers")
                         or old_plan.get("conformers"))
    conformers = (flags.conformers if flags.conformers is not None
                  else stored_conformers or chain.DEFAULT_CONFORMERS)
    charged_concerted = bool(flags.charged_concerted
                             or (request or {}).get("charged_concerted")
                             or old_plan.get("charged_concerted"))
    dock_jobs = _dock_jobs(folder, dock)
    any_dock_finished = any(_xtb_dock_finished(job) for job in dock_jobs)
    docked = _docked_nfinal(folder / dock)
    if flags.poses is not None and docked is not None and docked != flags.poses:
        raise UsageError(f"explore --plan: --poses {flags.poses} differs from "
                         f"the finished docking's --nfinal {docked}; the "
                         "docking is not redone")
    dock_poses = (flags.poses if flags.poses is not None
                  else (request or {}).get("poses") or docked or 15)
    lower_cap = (flags.conformers is not None and stored_conformers is not None
                 and flags.conformers < stored_conformers)
    if lower_cap and any_dock_finished:
        # A lower cap rewrites only a docking where no job finished: anything
        # partly or fully finished holds poses a plan may rest on (#381,
        # gate 62).
        raise UsageError(
            f"explore --plan: --conformers {flags.conformers} is below the "
            f"docking's --conformers {stored_conformers} and it has finished "
            "jobs; the docking is not redone")
    # Nothing finished is reused when --poses or a lower cap rewrites an
    # unfinished docking: its jobs are made again at N (#358, gate 39;
    # #380, gates 51 and 53; #381, gate 62).
    rewrite_dock = ((flags.poses is not None and docked is None)
                    or (lower_cap and not any_dock_finished))
    merged, fresh, poses = [], 0, []
    bound = 0
    kept, skipped, crossed = [], [], []
    ceiling, reference = None, None
    crest_reports: list = []
    crest_records: dict = {}
    with _plan_session(flags, folder, cores, document,
                       lambda launcher, state: binaries) as state:
        arm, env, job_env = state.arm, state.env, state.job_env
        view = state.view
        notes = state.notes
        started = state.started
        if rewrite_dock:
            running = _running_dock_jobs(
                folder, _dock_jobs(folder, dock))
            if running:
                raise UsageError(
                    "explore --plan: the docking is running ("
                    + ", ".join(running)
                    + "); the docking is not redone")
        try:
            plan = _plan_crew(document, view, cores, conformers)
        except explore.ExploreError as exc:
            raise UsageError(str(exc)) from None
        # The request is the plan's first step, before CREST:
        # a plan stopped in the long search still resumes with
        # the cap it was asked for (#381, gate 66).
        preexisting = explore._preexisting(folder)
        (crest_lines, crest_reports, crest_records,
         crest_pending, crest_consents) = _plan_crest(
            flags, plan, folder, view, preexisting, old_plan)
        # Every search is decided: only now does the plan
        # write or delete anything (review finding 2).
        if rewrite_dock and (folder / dock).exists():
            shutil.rmtree(folder / dock)
        for name, identity_digest in crest_consents:
            crestsearch.write_consent(folder, name,
                                      identity_digest)
        explore.write_request(folder / plan.dock, conformers,
                              dock_poses, charged_concerted)
        if crest_lines:
            failure = explore.drive(arm, folder, job_env, view,
                                    crest_lines, preexisting, plan,
                                    on_start=started.add,
                                    chunked={f"crest/{name}"
                                             for name in
                                             _crest_names(plan)},
                                    on_chunk=_crest_progress)
            if failure is not None:
                notes.append(f"crest: {failure.reason}")
        unfinished = [
            f"crest/{name}" for name in ("A", "B")
            if not plan.drafts[name].rigid
            and not view.finished(f"crest/{name}")]
        if unfinished:
            detail = "; ".join(notes)
            raise UsageError(
                "explore --plan: CREST did not finish for "
                + ", ".join(unfinished)
                + (f": {detail}" if detail else ""))
        _finish_crest(crest_pending, crest_records,
                      crest_reports, folder, view)
        # The finished ensembles decide which partner is the
        # guest and which conformers dock (#377).
        plan.refresh_roles()
        old_reference = explore.read_reference(folder)
        reference = state.reference = old_reference
        if reference is None:
            try:
                reference = _make_reference(
                    arm, folder, document, binaries, env)
            except _ReferenceNotReady as exc:
                notes.append(f"reference: "
                             f"{' '.join(str(exc).split())}")
        state.reference = reference
        mapped = explore.one_consent(document)
        ceiling = None if mapped else (
            flags.ceiling if flags.ceiling is not None
            else (document["ceiling"]
                  if document["ceiling"] is not None
                  else DEFAULT_CEILING))
        before = _above_ranks(document, ceiling,
                              old_reference)
        if ceiling is not None:
            explore.mark(document, ceiling, reference)
            candidates.write(path, document)
        crossed = sorted(_above_ranks(
            document, ceiling, reference) - before)
        dock_failures = []
        for _step in range(2):
            lines = _plan_dock_lines(plan, dock_poses)
            if not lines:
                break
            failure = explore.drive(
                arm, folder, job_env, view, lines, preexisting,
                plan, on_start=started.add)
            if failure is not None:
                dock_failures.append(failure)
                notes.append(f"dock: {failure.reason}")
                break
        jobs = _dock_jobs(folder, plan.dock)
        unfinished = [job for job in jobs
                      if not _xtb_dock_finished(job)]
        if not jobs or unfinished:
            names = (", ".join(str(job.relative_to(folder))
                               for job in unfinished)
                     or plan.dock)
            if any(failure.kind == "killed"
                   for failure in dock_failures):
                notes.append(f"the docking needs {XTB_DOCK_BUILD}")
            detail = "; ".join(notes)
            raise UsageError(
                f"explore --plan: the docking did not finish "
                f"({names})" + (f": {detail}" if detail
                                else ""))
        kept = state.kept = explore.chosen(
            document, ceiling, bool(document["open_shell"]),
            reference)
        sets = {}
        for candidate in kept:
            failure = explore.write_set(arm, folder, env, view,
                                        document, candidate)
            if failure:
                notes.append(f"c{candidate['rank']}: "
                             f"{failure}")
                continue
            try:
                sets[candidate["rank"]] = bondset.read(
                    folder / f"c{candidate['rank']}"
                    / "set.json")
            except (OSError, bondset.SetFileError) as exc:
                notes.append(f"c{candidate['rank']}: {exc}")
        poses = explore.dock_pool(folder / plan.dock)
        scans, skipped = explore.plan_scans(
            document, sets, poses, starts, charged_concerted)
        bound = explore.nested_bound(document, sets, poses, starts)
        old = explore.read_plan(folder) or {"scans": []}
        merged, fresh = explore.merged_scans(old["scans"],
                                            scans)
        explore.write_plan(folder, {
            "schema": explore.PLAN_SCHEMA,
            "solvent": document["solvent"],
            "ceiling": ceiling,
            "starts": starts,
            "pool": {"source": "dock"},
            "poses": explore.pose_entries(poses),
            "scans": merged,
            "charged_skipped": skipped,
            "charged_concerted": charged_concerted,
            "conformers": conformers,
            "crest": crest_records,
            "nested_bound": bound,
        })
        _render_summary(arm, folder, document, cores,
                        chosen=kept, reference=reference)
    stopped = state.stopped
    kept_plan = explore.read_plan(folder) or {}
    if stopped is not None:
        merged = kept_plan.get("scans") or merged
        fresh = 0
        poses = kept_plan.get("poses") or poses
    bound = kept_plan.get("nested_bound", bound)
    one_bond = sum(1 for scan in merged if scan["kind"] == "one-bond")
    concerted = sum(1 for scan in merged if scan["kind"] == "concerted")
    proton = sum(1 for scan in merged if scan["kind"] == "proton-transfer")
    lines = [*crest_reports,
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
                             (kept_plan.get("poses") or [])],
             "scans": merged, "new_scans": fresh,
             "charged_skipped": skipped,
             "charged_concerted": charged_concerted,
             "crossed_ceiling": crossed, "notes": notes,
             "crest": crest_records,
             "nested_bound": bound}
    if stopped is not None:
        extra["stopped"] = stopped
    return lines, extra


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
                    forms = _partner_forms(item, chemistry)
                except UsageError as exc:
                    raise _ReferenceNotReady(str(exc)) from None
                results = [_optimise(binaries["xtb"], found,
                                     document.get("solvent"), env)
                           for found in forms]
                kept = [result for result in results
                        if result is not None and result["converged"]
                        and result["energy"] is not None]
                if not kept:
                    # An xtb cut at its cycle limit still prints a total
                    # energy; it must not become the run's zero (#342).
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


def _render_summary(arm, folder: Path, document: dict, cores: int = 1,
                    chosen=None, states=None, selected=None, reports=None,
                    stopped: bool = False, notes=None,
                    reference: dict | None = None,
                    reference_note: str | None = None) -> dict:
    """Write `explore.md` from what the folder holds. A route folder's table
    is the route's; before a plan the screen's counts are all there is."""
    plan = explore.read_plan(folder)
    if plan is not None:
        _write_route_table(folder, document, plan, notes or [], arm=arm)
        return explore.read_status(folder, document, arm, cores=cores)
    (folder / "explore.md").write_text(
        explore.render_screen_table(document, reference))
    return explore.read_status(folder, document, None, cores=cores)


def _write_route_table(folder: Path, document: dict, plan: dict,
                       notes: list, arm=None) -> list:
    """Write `explore.md` from what the folder holds, and return its saddles.
    A table is always written from finished saddle records, never from a
    job that had not finished (#367)."""
    saddles = explore.read_saddles(folder)
    if len(document["partners"]) == 1:
        # A one-molecule pool is not an xtb docking: there is no docking
        # reaction to report (#331).
        docking = []
    else:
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
    owner = explore.folder_owner(folder)
    if owner is not None:
        # One route owns a folder's jobs at a time: a second would rewrite
        # the first's record and stop markers (#358, review 5), and the line
        # names the tier it found (#382, gate 10).
        who = "a --plan" if owner == "plan" else "another --ts"
        raise UsageError(f"explore --ts: {who} is running on {folder}; "
                         "wait for it, or stop it, before starting one")
    binaries = _binaries(flags, crest=len(document["partners"]) > 1)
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
    """The route's TS tier. A folder with no `plan.json` runs the planning
    tier's steps first, so `--ts` on a screened folder needs no separate
    `--plan` call (#371). A flag that changes the plan replans first, and the
    planning tier's lines are shown with the route's (#373)."""
    folder = Path(flags.folder)
    plan = explore.read_plan(folder)
    if plan is None:
        stale = explore.plan_schema(folder)
        if stale is not None and stale != explore.PLAN_SCHEMA:
            raise UsageError(
                f"explore --ts: plan.json is schema {stale}, not "
                f"{explore.PLAN_SCHEMA}: rerun --plan so the new scans and "
                "the nested bound are shown before ORCA starts")
    replan = (plan is None or flags.starts is not None
              or flags.charged_concerted or flags.ceiling is not None
              or flags.poses is not None or flags.conformers is not None
              or flags.refresh_crest is not None
              or flags.crest_floor is not None)
    plan_lines: list = []
    plan_extra: dict = {}
    if replan:
        plan_lines, plan_extra = _run_plan(flags, document, path)
        if plan_extra.get("stopped"):
            return plan_lines, plan_extra
        plan = explore.read_plan(folder)
        if plan is None:
            raise UsageError("explore --ts: the plan could not be written")
    lines, extra = _run_route(flags, document, path, plan)
    # A --ts from no plan carries the plan's notes, crossed Candidates and
    # charged skips in its JSON (#358, finding 13).
    extra["notes"] = [*plan_extra.get("notes", []), *extra.get("notes", [])]
    for key in ("crossed_ceiling", "charged_skipped", "charged_concerted"):
        if key in plan_extra:
            extra[key] = plan_extra[key]
    return [*plan_lines, *lines], extra


def _ceiling_kj(document: dict):
    """The folder's stored ceiling in kJ/mol, rounded to 0.1, or None."""
    value = document.get("ceiling")
    return None if value is None else round(value, 1)


def handler(args) -> Result:
    """Run the tier the command line asks for: the product screen, the plan,
    the TS search, or a report of where the folder stands."""
    chain.reset_children()
    flags = _read(args)
    if flags.push:
        raise UsageError("explore --push is gone: run --plan, then --ts")
    if flags.all_rows and not flags.status:
        raise UsageError("--all needs --status")
    document = _document(flags)
    try:
        explore.refuse_unknown_sets(flags.folder)
    except bondset.SetFileError as exc:
        raise UsageError(str(exc)) from None
    path = Path(flags.folder) / "candidates.json"
    if flags.starts is not None and not (flags.plan or flags.ts):
        raise UsageError("--starts needs --plan or --ts")
    if flags.poses is not None and not (flags.plan or flags.ts):
        raise UsageError("--poses needs --plan or --ts")
    if flags.conformers is not None and not (flags.plan or flags.ts):
        raise UsageError("--conformers needs --plan or --ts")
    if flags.conformers is not None and flags.conformers < 1:
        raise UsageError("--conformers takes at least 1")
    if flags.crest_floor is not None and flags.crest_floor < 1:
        raise UsageError("--crest-floor takes at least 1")
    if flags.refresh_crest is not None and not (flags.plan or flags.ts):
        raise UsageError("--refresh-crest needs --plan or --ts")
    if flags.crest_floor is not None and not (flags.plan or flags.ts):
        raise UsageError("--crest-floor needs --plan or --ts")
    if flags.crest_ok is not None and not (flags.plan or flags.ts):
        raise UsageError("--crest-ok needs --plan or --ts")
    owner = explore.folder_owner(path.parent)
    if not flags.status and owner is not None:
        # One route owns a folder's jobs at a time. A tier that writes is
        # refused before it stores a flag or replans under the running
        # route (#358, gate 71, review 6), naming what holds it (#382,
        # gate 10).
        who = "a --plan" if owner == "plan" else "another --ts"
        raise UsageError(f"explore: {who} is running on {path.parent}; "
                         "wait for it, or stop it, before running a tier "
                         "that writes")
    if flags.starts is not None:
        _record_starts(flags, document, path)
    if flags.plan:
        lines, extra = _run_plan(flags, document, path)
        return Result(doc={"folder": str(Path(flags.folder)), "tier": "plan",
                           "candidates": len(document["candidates"]),
                           "ceiling": _ceiling_kj(document), **extra},
                      lines=lines, code=EXIT_OK, capped=False)
    if flags.status:
        try:
            counts = explore.read_status(Path(flags.folder), document,
                                         strict=True)
        except explore.StatusRecordError as exc:
            raise UsageError(str(exc)) from None
        lines = _status_lines(document, counts, flags.all_rows)
        return Result(doc={"schema": STATUS_SCHEMA,
                           "folder": str(Path(flags.folder)), "tier": "status",
                           "ceiling": _ceiling_kj(document), **counts},
                      lines=lines, code=EXIT_OK)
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
