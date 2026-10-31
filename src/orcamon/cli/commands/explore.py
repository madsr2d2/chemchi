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

import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from ...core import candidates, runner
from ...core.geometry import read_xyz
from ..constants import EXIT_OK
from ._shared import (
    Command, Result, UsageError, _root_environment, output, read_common,
)

NAME = "explore"
HELP = "run one tier of a Reaction folder's exploration, or report where it stands"
EXAMPLE = "orcamon explore reaction --screen --solvent water"

# The time estimate's defaults, from the measured TS-tools line (#285's gates):
# the screen's 116 s on 8 cores over 4,427 species, and the benchmark's
# 4 h 12 min over 59 entries for each later tier.
SCREEN_CORE_SECONDS = 0.21
PUSH_MINUTES = 1.0
TS_MINUTES = 3.5

# One Hartree in kcal/mol, for reaction energies.
HARTREE_KCAL = 627.509

# The Energy ceiling's counts the screen prints, and its default.
CEILINGS = (30, 60, 90)
DEFAULT_CEILING = 60

# How long one xtb optimisation may take before the species counts as
# unscreened. The screen is analysis, not a job: nothing survives the call.
SCREEN_TIMEOUT_S = 900.0


def add_arguments(p) -> None:
    p.add_argument("folder", metavar="REACTION_FOLDER",
                   help="the folder holding candidates.json")
    tier = p.add_mutually_exclusive_group(required=True)
    tier.add_argument("--screen", action="store_true",
                      help="run the product screen: optimise every product in the "
                           "run's solvent and record what held")
    tier.add_argument("--status", action="store_true",
                      help="print where the folder stands")
    p.add_argument("--solvent", metavar="NAME",
                   help="for the first --screen: an ALPB solvent, or 'none' for gas "
                        "phase; later tiers read it from candidates.json")
    p.add_argument("--open-shell", action="store_true",
                   help="with --screen: let Candidates whose product has unpaired "
                        "electrons run")
    p.add_argument("--xtb", metavar="PATH",
                   help="the xtb binary (default: $ORCAMON_XTB, or the env file, "
                        "else xtb on PATH)")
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
    solvent: str | None
    open_shell: bool
    xtb: str | None
    cores: int | None


def _read(args) -> _Flags:
    return _Flags(opts=read_common(args), folder=args.folder, screen=args.screen,
                  status=args.status, solvent=args.solvent,
                  open_shell=args.open_shell, xtb=args.xtb, cores=args.cores)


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
    found = chemistry.species(smiles, 0, 0)
    if found is None:
        raise UsageError(f"partner {item['label']} ({smiles}) could not be embedded: "
                         "the screen cannot optimise it")
    return found


def _push_count(document: dict) -> int:
    """The Candidates a push at the default ceiling would run."""
    return len(_kept(document, DEFAULT_CEILING, bool(document["open_shell"])))


def _kept(document: dict, ceiling: float, allow_open_shell: bool) -> list:
    """The Candidates a ceiling keeps: stable, with an energy under it, and
    with no unpaired electrons unless they may run."""
    kept = []
    for candidate in document["candidates"]:
        result = candidate["screen"]
        if not result or not result["stable"] or result["energy_kcal"] is None:
            continue
        if result["energy_kcal"] > ceiling:
            continue
        if result["open_shell"] and not allow_open_shell:
            continue
        kept.append(candidate)
    return kept


def _screen_lines(document: dict) -> list:
    results = [candidate["screen"] for candidate in document["candidates"]
               if candidate["screen"] is not None]
    stable = sum(1 for result in results if result["stable"])
    unstable = len(results) - stable
    open_shell = sum(1 for result in results if result["open_shell"])
    lines = [f"candidates: {len(document['candidates'])} · stable: {stable} · "
             f"unstable: {unstable} · open-shell: {open_shell}"]
    counts = " · ".join(f"+{ceiling}: "
                        f"{len(_kept(document, ceiling, True))}"
                        for ceiling in CEILINGS)
    lines.append(f"ceiling {counts}")
    pushed = len(_kept(document, DEFAULT_CEILING, bool(document["open_shell"])))
    minutes = pushed * PUSH_MINUTES
    lines.append(f"push: {pushed} Candidates, about {minutes:g} min")
    return lines


def _status_lines(document: dict) -> list:
    results = [candidate["screen"] for candidate in document["candidates"]
               if candidate["screen"] is not None]
    lines = [f"candidates: {len(document['candidates'])}"]
    if not results:
        lines.append("screen: not run")
        return lines
    stable = sum(1 for result in results if result["stable"])
    unstable = len(results) - stable
    open_shell = sum(1 for result in results if result["open_shell"])
    lines.append(f"screen: {stable} stable, {unstable} unstable, "
                 f"{open_shell} open-shell")
    if document["ceiling"] is None:
        lines.append("ceiling: not chosen")
    else:
        lines.append(f"ceiling: {document['ceiling']:g} kcal/mol")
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
    partner_energy = sum(result["energy"] for result in partner_screens)

    for candidate in pending:
        species_results = []
        for product in candidate["products"]:
            species_results.append(built[_key(product)][1])
        stable = all(result is not None and result["converged"]
                     and result["bonds"] == built[_key(product)][0].bonds
                     for product, result in zip(candidate["products"], species_results))
        energies = [result["energy"] if result is not None else None
                    for result in species_results]
        energy = (None if any(value is None for value in energies)
                  else (sum(energies) - partner_energy) * HARTREE_KCAL)
        candidate["screen"] = {
            "stable": bool(stable),
            "energy_kcal": energy,
            "above_ceiling": None,
            "open_shell": any(product["unpaired"] > 0
                              for product in candidate["products"]),
        }
        candidates.write(path, document)


def handler(args) -> Result:
    """Run the tier the command line asks for: the product screen, or a
    report of where the folder stands."""
    flags = _read(args)
    document = _document(flags)
    path = Path(flags.folder) / "candidates.json"
    if flags.status:
        lines = _status_lines(document)
        return Result(doc={"folder": str(Path(flags.folder)),
                           "tier": "status",
                           "candidates": len(document["candidates"]),
                           "ceiling": document["ceiling"]},
                      lines=lines, code=EXIT_OK, capped=False)
    _run_screen(flags, document, path)
    lines = _screen_lines(document)
    return Result(doc={"folder": str(Path(flags.folder)),
                       "tier": "screen",
                       "candidates": len(document["candidates"]),
                       "stable": sum(1 for candidate in document["candidates"]
                                     if candidate["screen"]
                                     and candidate["screen"]["stable"]),
                       "ceiling": document["ceiling"]},
                  lines=lines, code=EXIT_OK, capped=False)


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler,
                  remote_refused=True)
