"""A step's status: the reactions its saddles show, the ranked saddles, the
funnel, the status rows and the CREST facts `pot status` prints.
"""
from __future__ import annotations

from pathlib import Path

from . import chain, crestsearch, liveness, runner
from . import graph as cgr
from .geometry import read_xyz_frames
from .dispatch import new_parser
from .parser import update_job
from .units import EH_TO_KJ_PER_MOL

from . import pot_drivers as exdrivers
from . import pot_ranked as exranked
from .pot_drivers import SAME_DRIVERS
from .pot_pools import pool_summary
from .pot_quality import saddle_quality
from .pot_shared import (StatusRecordError, FAILURE_MARKERS, pool_job,
                             end_matches_reference_energy, scan_folder_name)
from .candidates import Candidates, as_candidates
from .pot_document import Document
from .pot_records import (FolderRecords, Plan, Reference, as_plan,
                              record_name, same_saddle, answer_ranks,
                              read_folder_records, read_passes, read_plan,
                              read_reference, read_saddles, saddle_members)
from .pot_records import (attempt_count, attempt_indices, grid_files,
                              grid_folder, has_standard_attempt, read_grid,
                              reading, scan_ended)
from .pot_runtime import route_owner
from .pot_shared import comment_energy
from .pot_species import lone_h, matches_answering_candidate, record_reaction, reverse_reaction, reactant_species, same_species

def _plain(record: dict | Document) -> dict:
    """A record as a plain mapping, or the mapping itself."""
    return record.as_dict() if isinstance(record, Document) else record


def route_marks(tree: Path | str, document: Candidates | dict, record: dict | Document,  # noqa: PLR0913
                answers: dict | None = None,
                members: set | None = None,
                reference: Reference | None = None) -> dict:
    """What a saddle's ends say: whether the partners are at one end (a first
    step, matching both bond graph and energy within `FIRST_STEP_RC_TOLERANCE_KJ`
    of the step's reference), whether its two ends are one bond graph (a same-graph
    reaction), whether an end lost a lone H, and whether it is the set's own
    reaction (a hit).

    A first step is read from the partners' side: when they sit at the B end
    the reaction is shown the other way, so its heading, barrier and RC
    energy all start from the partners."""
    record = _plain(record)
    reaction, rc, pc = record_reaction(tree, record)
    if reaction is None:
        return {"reaction": None, "first_step": False, "same_graph": False,
                "h_atom_lost": False, "no_change": True, "hit": False}
    changes = reaction["changes"]
    no_change = not changes["formed"] and not changes["broken"]
    reactants = reactant_species(document)
    ref = reference if reference is not None else read_reference(tree)
    ref_e = ref.energy_eh if ref is not None else None
    rc_first = (rc is not None and same_species(rc["species"], reactants)
                and end_matches_reference_energy(record.get("rc_energy_eh"), ref_e))
    pc_first = (pc is not None and same_species(pc["species"], reactants)
                and end_matches_reference_energy(record.get("pc_energy_eh"), ref_e))
    reverse = pc_first and not rc_first
    shown = reverse_reaction(reaction) if reverse else reaction
    barrier = record.get("barrier_kj")
    rc_energy = record.get("rc_energy_eh")
    pc_energy = record.get("pc_energy_eh")
    if reverse and record.get("energy_eh") is not None \
            and pc_energy is not None:
        barrier = (record["energy_eh"] - pc_energy) * EH_TO_KJ_PER_MOL
        rc_energy, pc_energy = pc_energy, rc_energy
    return {
        "reaction": shown,
        "first_step": bool(rc_first or pc_first),
        "same_graph": (not no_change and rc is not None and pc is not None
                       and same_species(rc["species"], pc["species"])),
        "h_atom_lost": (lone_h(rc["species"] if rc else None)
                        or lone_h(pc["species"] if pc else None)),
        "no_change": no_change,
        "hit": matches_answering_candidate(tree, document, record, shown,
                                            answers, members),
        "barrier_kj": barrier,
        "rc_energy_eh": rc_energy,
        "pc_energy_eh": pc_energy,
    }

def _species_node(nodes: list, species, energy_eh: float | None = None,
                  ref_energy_eh: float | None = None) -> int:
    """The index of a species among a render's nodes, adding it when new.
    Node zero is the physical separated reactants: an end matching node zero
    by bond graph only maps to node zero when its energy lies within
    `FIRST_STEP_RC_TOLERANCE_KJ` of `ref_energy_eh`."""
    if same_species(species, nodes[0]):
        if end_matches_reference_energy(energy_eh, ref_energy_eh):
            return 0
        for index in range(1, len(nodes)):
            if same_species(species, nodes[index]):
                return index
        nodes.append(species)
        return len(nodes) - 1
    for index in range(1, len(nodes)):
        if same_species(species, nodes[index]):
            return index
    nodes.append(species)
    return len(nodes) - 1

def _reached_nodes(edges: list, count: int) -> list:
    """Which species nodes a chain of saddle ends reaches from node zero, the
    reactants."""
    reached = [False] * count
    reached[0] = True
    queue = [0]
    while queue:
        here = queue.pop(0)
        for first, second in edges:
            other = (second if first == here
                     else first if second == here else None)
            if other is not None and not reached[other]:
                reached[other] = True
                queue.append(other)
    return reached

def route_states(tree: Path | str, document: Candidates | dict, saddles: list,
                 reference: Reference | None = None) -> dict:
    """Each verified saddle's connection state, by scan name: `first`,
    `later` or `not connected`. The species graph is the run's own verified
    saddles' IRC ends, with the reactants as node zero; a later step's end is
    reached by a chain of those ends, and a not-connected saddle's ends are
    reached by nothing."""
    document = as_candidates(document)
    saddles = [_plain(record) for record in saddles]
    ref = reference if reference is not None else read_reference(tree)
    ref_e = ref.energy_eh if ref is not None else None
    nodes = [reactant_species(document)]
    ends: dict = {}
    edges: list = []
    for record in saddles:
        if not record.get("verified"):
            continue
        _reaction, rc, pc = record_reaction(tree, record)
        if rc is None or pc is None:
            continue
        first = _species_node(nodes, rc["species"],
                              record.get("rc_energy_eh"), ref_e)
        second = _species_node(nodes, pc["species"],
                               record.get("pc_energy_eh"), ref_e)
        ends[record.get("scan")] = (first, second)
        if first != second:
            edges.append((first, second))
    reached = _reached_nodes(edges, len(nodes))
    states = {}
    for record in saddles:
        pair = ends.get(record.get("scan"))
        if not record.get("verified") or pair is None:
            continue
        first, second = pair
        if first == 0 or second == 0:
            states[record.get("scan")] = "first"
        elif reached[first] or reached[second]:
            states[record.get("scan")] = "later"
        else:
            states[record.get("scan")] = "not connected"
    return states

def _group_state(saddles: list) -> str | None:
    """A reaction group's state: first when any of its saddles is, else later
    when any is, else not connected. None when no saddle carries one."""
    saddles = [_plain(record) for record in saddles]
    states = [record.get("state") for record in saddles]
    if not states or all(state is None for state in states):
        return None
    if "first" in states:
        return "first"
    if "later" in states:
        return "later"
    return "not connected"

def route_groups(tree: Path | str, document: Candidates | dict, saddles: list,
                 precomputed: dict | None = None,
                 states: dict | None = None) -> dict:
    """The saddles split as the status counts them: reactions grouped by their
    condensed graph, unverified saddles, H atom lost, and no change.
    `precomputed` is a render's one marks read per saddle."""
    reactions: list = []
    unverified: list = []
    h_lost: list = []
    no_change: list = []
    saddles = [_plain(record) for record in saddles]
    if states is None:
        states = route_states(tree, document, saddles)
    for record in saddles:
        if not record.get("verified") or record.get("reaction") is None:
            unverified.append(record)
            continue
        marks = (precomputed or {}).get(record.get("scan")) or route_marks(
            tree, document, record)
        marked = {**record, **marks,
                  "state": states.get(record.get("scan"))}
        if marks["h_atom_lost"]:
            h_lost.append(marked)
            continue
        if marks["no_change"]:
            no_change.append(marked)
            continue
        for group in reactions:
            other = marks["reaction"]
            if (cgr.mapping(group["reaction"]["graph"], other["graph"]) is not None
                    or (other.get("reverse") is not None
                        and cgr.mapping(group["reaction"]["graph"],
                                        other["reverse"]) is not None)):
                group["saddles"].append(marked)
                group["first_step"] = group["first_step"] or marks["first_step"]
                group["same_graph"] = group["same_graph"] or marks["same_graph"]
                group["hit"] = group["hit"] or marks["hit"]
                break
        else:
            reactions.append({
                "reaction": marks["reaction"],
                "saddles": [marked],
                "first_step": marks["first_step"],
                "same_graph": marks["same_graph"],
                "hit": marks["hit"],
            })
    for group in reactions:
        group["state"] = _group_state(group["saddles"])
    reactions.sort(key=lambda group: (
        not group["first_step"],
        min(record.get("height_kj") or float("inf")
            for record in group["saddles"])))
    return {"reactions": reactions, "unverified": unverified,
            "h_lost": h_lost, "no_change": no_change}

def grid_record(tree: Path | str, name: str) -> dict | None:
    """One grid's record, or None when its scan has not ended."""
    document = read_grid(grid_folder(tree, name))
    return document if scan_ended(document) else None


def above_ceiling(tree: Path | str, grids: list,
                  ceiling: float | None) -> set:
    """The planned grids whose guess lies above the barrier ceiling. A
    ceiling of None judges nothing."""
    found: set[str] = set()
    if ceiling is None:
        return found
    for grid in grids:
        record = grid_record(tree, scan_folder_name(grid))
        if record is not None and record.get("above_ceiling"):
            found.add(scan_folder_name(grid))
    return found


def _verified_first_below_ceiling(saddles: list | None, marks: dict | None,
                                  states: dict | None,
                                  ceiling: float | None) -> set[str] | None:
    """Grid names holding a verified first-class saddle with barrier below
    `ceiling`. Returns None when status marks/states were not supplied."""
    if ceiling is None or saddles is None or marks is None or states is None:
        return None
    found: set[str] = set()
    for record in saddles:
        plain = _plain(record)
        scan = plain.get("scan")
        if not scan or not plain.get("verified") or states.get(scan) != "first":
            continue
        mark = marks.get(scan) or {}
        if mark.get("no_change"):
            continue
        barrier = mark.get("barrier_kj")
        if isinstance(barrier, (int, float)) and barrier < ceiling:
            found.add(scan)
    return found


def _first_verified_below_ceiling(tree: Path | str, first_name: str,
                                  first_rec: dict, ceiling: float,
                                  verified_first: set[str] | None) -> bool:
    """Whether `first_name` (or the saddle its pass merged into) holds a
    verified first-class saddle below `ceiling`."""
    held_pass = first_rec.get("pass")
    target = (str(held_pass["merged_into"])
              if isinstance(held_pass, dict) and held_pass.get("merged_into")
              else first_name)
    if verified_first is not None:
        return target in verified_first
    target_rec = (first_rec if target == first_name
                  else (grid_record(tree, target) or {}))
    saddle = target_rec.get("saddle")
    if not isinstance(saddle, dict) or not saddle.get("verified"):
        return False
    reaction = saddle.get("reaction")
    if not isinstance(reaction, dict) or (
            not reaction.get("formed") and not reaction.get("broken")):
        return False
    barrier = saddle.get("barrier_kj")
    return isinstance(barrier, (int, float)) and barrier < ceiling


def skipped_extra_grids(tree: Path | str, grids: list,
                        ceiling: float | None,
                        verified_first: set[str] | None = None) -> set[str]:
    """Extra-start grids (start 1+) skipped by conditional starts because their
    Candidate's first start already verified a first-class saddle below the
    ceiling, or finished cleanly with no peak or above the ceiling.
    Returns an empty set when `ceiling` is None; any extra start that already
    ran (e.g. under `--no-early-stop`) is never marked skipped."""
    if ceiling is None or not grids:
        return set()
    by_answer: dict[int, list[dict]] = {}
    for grid in grids:
        answer = grid.get("answer")
        if answer is None:
            continue
        by_answer.setdefault(int(answer), []).append(grid)
    skipped: set[str] = set()
    for group in by_answer.values():
        if len(group) <= 1:
            continue
        first_name = scan_folder_name(group[0])
        first_rec = grid_record(tree, first_name)
        if first_rec is None or _scan_failed(tree, first_name):
            continue
        first_verified = _first_verified_below_ceiling(
            tree, first_name, first_rec, ceiling, verified_first)
        first_promising = (
            not first_verified
            and first_rec.get("guess") is not None
            and not first_rec.get("above_ceiling")
            and not _stopped_early(tree, first_name)
        )
        if first_promising:
            continue
        for extra in group[1:]:
            extra_name = scan_folder_name(extra)
            if (not _scan_ended(tree, extra_name)
                    and not _scan_input(tree, extra_name)):
                skipped.add(extra_name)
    return skipped


def grid_facts(tree: Path | str, grids: list,
               ceiling: float | None = None,
               verified_first: set[str] | None = None) -> list:
    """Each grid's computed and not-computed points, its guess, whether the
    guess is above the ceiling and how many attempts it ran, as `pot status`
    reports it."""
    skipped = skipped_extra_grids(tree, grids, ceiling,
                                  verified_first=verified_first)
    facts = []
    for grid in grids:
        name = scan_folder_name(grid)
        record = grid_record(tree, name) or {}
        fact = {
            "name": name,
            "computed": record.get("computed", 0),
            "not_computed": record.get("not_computed", 0),
            "guess": record.get("guess"),
            # A grid the early stop cut before any guess is above the ceiling
            # too, as its Candidate's row reads it.
            "above_ceiling": bool(record.get("above_ceiling"))
            or _stopped_early(tree, name),
            "attempts": attempt_count(grid_folder(tree, name)),
        }
        if record.get("failed"):
            fact["failed"] = True
        if name in skipped:
            fact["skipped"] = True
        facts.append(fact)
    return facts


def route_funnel(tree: Path | str, document: Candidates | dict, plan: Plan | dict | None,
                 saddles: list | None = None,
                 facts: list | None = None) -> dict:
    """The route's funnel: Candidates, coordinates, grids, guesses under the
    ceiling, OptTS passes, IRC saddles and verified saddles."""
    document = as_candidates(document)
    stored = as_plan(plan)
    if stored is None:  # a route's funnel is read from its written plan
        raise StatusRecordError("step.json: the plan could not be read")
    plan = stored
    grids = plan.grids or []
    if facts is None:
        facts = grid_facts(tree, grids)
    if grids:
        guesses = sum(1 for fact in facts if fact["guess"] is not None)
        under = sum(1 for fact in facts if fact["guess"] is not None
                    and not fact["above_ceiling"])
    else:
        started = {p.parent for p in Path(tree).glob("grids/*/full")}
        guesses = len(started)
        under = guesses
    gates = len(read_passes(tree))
    if saddles is None:
        saddles = read_saddles(tree)
    saddles = [_plain(record) for record in saddles]
    coordinates = {
        tuple((tuple(driver) for driver in grid.get("drivers") or []))
        for grid in grids}
    return {
        "candidates": len(document.candidates),
        "coordinates": len(coordinates),
        "grids": len(grids),
        "under_ceiling": under,
        "aligned": len(plan.aligned or []),
        "guesses": guesses,
        "gate_passed": gates,
        "saddles": len(saddles),
        "verified": sum(1 for record in saddles if record.get("verified")),
    }

def ranked_index(tree: Path | str, document: Candidates | dict, saddles: list,  # noqa: PLR0913
                 marks: dict, known: tuple,
                 states: dict | None = None) -> dict:
    """The ranked index of a route's saddles, as `pot status` reports its
    `ranked` and the species summary numbers `ts`, read from the records.
    `known` is the plan's scans and the answers its Candidates gave them."""
    scans, answers = known
    plain = [_plain(record) for record in saddles]
    ranks = answer_ranks(document, [*scans, *({"scan": record.get("scan"),
                                               "answer": record.get("answer")}
                                              for record in plain)], answers)
    plain = [{**record, "candidate": ranks.get(record.get("scan")),
              "flags": [flag["code"] for flag in saddle_quality(tree, record)]}
             for record in plain]
    if states is None:
        states = route_states(tree, document, plain)
    return exranked.project(exranked.entries(plain, marks, states))


def _folded_passes(saddles: list, passes: list) -> dict:
    """Each saddle's scan name mapped to the passes the merge folded into it,
    as `(scan name, pass record)`: a guess that is the same saddle as the
    saddle's own record but whose TS job that record does not name.

    A pass names the saddle that absorbed it, so a pass within the rule's
    thresholds of two saddles is shown under the one the merge kept, not
    both. A record written before that field names the first saddle it
    matches in the saddles' order, which is the merge's order within one run.
    """
    saddles = [_plain(saddle) for saddle in saddles]
    passes = [(name, _plain(record)) for name, record in passes]
    kept = {saddle.get("scan") for saddle in saddles}
    found: dict = {}
    for name, record in passes:
        if name in kept:
            continue
        into = record.get("merged_into")
        if into not in kept:
            into = next((saddle.get("scan") for saddle in saddles
                         if same_saddle(record, saddle)), None)
        if into is not None:
            found.setdefault(into, []).append((name, record))
    return found


def merged_passes(saddles: list, passes: list) -> list:
    """Every pass the merge folded into a kept saddle, as `pot status`
    reports it: its grid, the saddle it went into, its own TS job and every
    imaginary mode it found, so a merge hides no job and no mode."""
    return [{"scan": name, "into": kept, "job": f"grids/{name}/full",
             "imaginary_modes": list(_plain(record).get("imaginary_modes")
                                     or [])}
            for kept, found in _folded_passes(saddles, passes).items()
            for name, record in found]


def crest_spread(folder: Path) -> float | None:
    """A finished ensemble's spread in kJ/mol: the highest conformer's energy
    minus the lowest, read from the frames' own comments at read time. None
    when no frame carries an energy, and 0.0 for a single conformer."""
    frames = read_xyz_frames(Path(folder) / "crest_conformers.xyz")
    energies = []
    for comment, _atoms in frames:
        energy = comment_energy(comment)
        if energy is None:
            break
        energies.append(energy)
    if not energies:
        return None
    if len(energies) == 1:
        return 0.0
    return (max(energies) - min(energies)) * EH_TO_KJ_PER_MOL

def _crest_facts(tree, name: str, strict: bool = False):
    """A search's conformer count and lowest energy, read from its own
    `job.out` through the CREST log parser: no process starts.

    An output that exists but cannot be read is a named record error with
    `strict` and `(None, None)` otherwise, as a missing one is."""
    folder = Path(tree) / pool_job(name)
    try:
        parser = new_parser(folder, "job", "crest", "job.out")
        update_job(parser)
        state = parser.state
    except OSError as exc:
        if strict:
            raise StatusRecordError(
                f"{record_name(tree, folder / 'job.out')}: "
                f"{getattr(exc, 'strerror', None) or exc}") from None
        return None, None
    conformers = state.crest.conformer_count
    lowest = state.final_energy
    return (conformers if isinstance(conformers, int) else None,
            float(lowest) if isinstance(lowest, (int, float)) else None)

def crest_record(name: str, identity: dict,  # noqa: PLR0913
                 reader: chain.Reader | None, tree: Path | str, state: str,
                 floor: int | None, strict: bool = False) -> dict:
    """One the step's plan `crest` entry: what the search is and what it found.

    The identity is the one the plan compared; the conformer count and lowest
    energy come from the search's own `job.out` when no reader is given
    (`pot status`), else from `show pools/<name> --json`; the spread from
    the ensemble's own frames, and the version from the first `Version` line
    of `job.out` -- reported, never compared. `strict` is `pot status`'s."""
    job = pool_job(name)
    if reader is None:
        conformers, lowest = _crest_facts(tree, name, strict)
    else:
        document = reader.show(job) or {}
        info = document.get("job") or {}
        conformers = info.get("conformers")
        lowest = info.get("energy_eh")
    return {
        "state": state,
        "atoms": len(identity.get("elements") or []),
        "levels": [level.get("method") for level in identity.get("levels") or []],
        "solvent": (identity.get("levels") or [{}])[0].get("solvent"),
        "conformers": conformers if isinstance(conformers, int) else None,
        "lowest_eh": float(lowest) if isinstance(lowest, (int, float)) else None,
        "spread_kj_mol": crest_spread(Path(tree) / job),
        "version": crestsearch.version(Path(tree) / job),
        "floor": floor,
    }

def crest_line(name: str, record: dict) -> str:
    """A conformer search in the one shape the plan's reuse line and
    `pot status` share: its state and what it found. A search below a declared
    floor says so instead, naming what it found and the floor."""
    if record.get("state") == "below_floor":
        return (f"{pool_job(name)}: below floor · "
                f"{record.get('conformers')} conformers, "
                f"floor {record.get('floor')}")
    state = "reused" if record.get("state") == "reused" else "ran"
    conformers = record.get("conformers")
    lowest = record.get("lowest_eh")
    spread = record.get("spread_kj_mol")
    version = record.get("version") or "version unknown"
    count = f"{conformers} conformers" if conformers is not None else "— conformers"
    energy = f"lowest {lowest:.5f} Eh" if isinstance(lowest, (int, float)) else "lowest — Eh"
    spread_text = (f"spread {spread:.1f} kJ/mol"
                   if isinstance(spread, (int, float)) else "spread — kJ/mol")
    return f"{pool_job(name)}: {state} · {count} · {energy} · {spread_text} · CREST {version}"

def _status_crest(tree, plan: Plan | dict, strict: bool = False) -> dict:
    """The plan's crest records, read again from each search's own `job.out`:
    `pot status` audits what is there now, not a stored summary, and starts no
    process. `strict` makes an output that exists but cannot be read a
    named record error."""
    stored = as_plan(plan)
    records = (stored.crest if stored else {}) or {}
    fresh = {}
    for name, record in records.items():
        identity = {
            "elements": [""] * int(record.get("atoms") or 0),
            "levels": [{"method": method,
                        "solvent": record.get("solvent")}
                       for method in record.get("levels") or []],
        }
        fresh[name] = crest_record(name, identity, None, tree,
                                   record.get("state") or "reused",
                                   record.get("floor"), strict=strict)
    return fresh

def _route_counts(tree, document: Candidates | dict, counts: dict,  # noqa: PLR0913
                  saddles: list | None = None,
                  marks: dict | None = None,
                  plan: Plan | dict | None = None,
                  states: dict | None = None) -> None:
    """The route's plan, scans, saddles, funnel and reactions on a status
    document. A folder with no plan has had no scan tier planned and
    gains nothing. `plan` is the reader's one read."""
    document = as_candidates(document)
    plan = as_plan(plan)
    if plan is None:
        plan = read_plan(tree)
    if plan is None:
        return
    planned = plan.grids or []
    counts["plan"] = {
        "grids": len(planned),
        "aligned": len(plan.aligned or []),
        "strained": sum(1 for start in plan.aligned or []
                        if start.get("strained")),
        "starts": plan.starts,
        "ceiling": plan.ceiling,
        "solvent": plan.solvent,
    }
    verified_first = _verified_first_below_ceiling(
        saddles, marks, states, plan.ceiling)
    counts["grids"] = grid_facts(tree, plan.grids or [], plan.ceiling,
                                 verified_first=verified_first)
    if saddles is None:
        saddles = read_saddles(tree)
    counts["saddles"] = saddles
    counts["funnel"] = route_funnel(tree, document, plan, saddles=saddles,
                                    facts=counts["grids"])
    _count_reactions(counts, route_groups(tree, document, saddles,
                                          precomputed=marks,
                                          states=states)["reactions"])
    counts["ts"] = len(saddles)
    counts["searched"] = len({
        grid["answer"] for grid in planned
        if _searched(tree, scan_folder_name(grid))})


def _scan_input(tree, name: str) -> bool:
    """Whether the grid wrote its scan input, as its folder or, once pruned,
    its folded record says."""
    files = grid_files(grid_folder(tree, name))
    if files is not None:
        return bool(files.get("scan_input"))
    return (grid_folder(tree, name) / "scan.inp").is_file()


def _searched(tree, name: str) -> bool:
    """Whether the grid's full OptTS started, as its folder or, once pruned,
    its folded record says."""
    files = grid_files(grid_folder(tree, name))
    if files is not None:
        return bool(files.get("searched"))
    return (grid_folder(tree, name) / "full").is_dir()


def grid_file_facts(tree: Path | str, name: str) -> dict:
    """What a grid's files say that its record does not: its attempts, each
    attempt's end, whether its full OptTS started and whether it wrote its
    scan input. A prune folds these into the record before the files go."""
    return {"attempts": attempt_count(grid_folder(tree, name)),
            "states": attempt_states(tree, name),
            "searched": _searched(tree, name),
            "scan_input": _scan_input(tree, name)}

def _scan_ended(tree, name: str) -> bool:
    return grid_record(tree, name) is not None

def _scan_failed(tree, name: str) -> bool:
    """Whether the grid's record says its xtb scan ended in error or wrote
    no frame."""
    record = grid_record(tree, name)
    return record is not None and bool(record.get("failed"))

def _stopped_early(tree, name: str) -> bool:
    """Whether a grid ended with no guess and points the early stop left
    uncomputed: its lowest path lies above the ceiling plus the margin."""
    record = grid_record(tree, name)
    return bool(record and not record.get("failed")
                and record.get("e_stop") is not None
                and record.get("guess") is None
                and record.get("not_computed"))

def _job_outcome(path: Path) -> str | None:
    """`'finished'` or `'failed'` from one read of `path`, or None when the
    output has no termination line yet."""
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return None
    if "ORCA TERMINATED NORMALLY" in text:
        return "finished"
    # xtb's failed end, `abnormal termination of xtb`, holds its normal end
    # as a substring, so the normal end is a whole line.
    if any(line.strip() == "normal termination of xtb"
           for line in text.splitlines()):
        return None
    if any(marker in text for marker in FAILURE_MARKERS):
        return "failed"
    return None

def _waiting_state(tree) -> str:
    """A guess whose next stage has not started: `running` only while the
    route that owns it is alive, `stopped` once it has gone."""
    return "running" if route_owner(tree) == "running" else "stopped"

def _guess_state(tree, name: str, base: Path | None = None) -> str:
    """One guess's furthest job: `finished`, `failed`, `stopped` or
    `running`. The full OptTS is the gate, so its end decides the guess.

    A guess whose full OptTS has not started (its folder or its job is there,
    its output is not) is `running` only while the route that owns it is
    alive, and `stopped` once that route is gone. A job with
    no output yet is `running` only while its run record shows a live
    process; a stop marker the run's own `chemchi stop` wrote makes it
    `stopped`, unless that job has a live process again; any other job
    without a termination line is `job failed`. This reads
    the pidfile, never starts a process. `base` is an attempt folder, or the
    grid's own folder for the latest attempt."""
    base = grid_folder(tree, name) if base is None else Path(base)
    path = base / "full" / "job.out"
    if not path.is_file():
        return _waiting_state(tree)
    outcome = _job_outcome(path)
    if outcome is not None:
        return outcome
    if liveness.recorded_alive(path.parent, "job", "orca"):
        return "running"
    if runner.stopped_marker_path(path.parent, "job").is_file():
        return "stopped"
    owner = route_owner(tree)
    if owner == "running":
        return "running"
    if owner == "stopped":
        return "stopped"
    return "failed"

def attempt_states(tree: Path | str, name: str) -> list[str]:
    """Every attempt's own end: the ones that stepped aside, then the latest
    attempt if its folders still stand in the standard places."""
    folder = grid_folder(tree, name)
    files = grid_files(folder)
    if files is not None:
        return list(files.get("states") or [])
    states = [_guess_state(tree, name, folder / f"attempt-{index}")
              for index in attempt_indices(folder)]
    if has_standard_attempt(folder):
        states.append(_guess_state(tree, name, folder))
    return states

def route_status_row(tree: Path | str, document: Candidates | dict, plan: Plan | dict,  # noqa: C901, PLR0912, PLR0913, PLR0915
                     candidate: dict,
                     *, saddles: list, answers: dict,
                     members: dict,
                     ranks: dict | None = None,
                     marks: dict | None = None,
                     above: set | None = None,
                     skipped: set | None = None,
                     attempts: dict[str, int] | None = None) -> dict:
    """One Candidate's route row: its scans and guesses, its saddles and the
    stage its own set's chemistry reads.

    `no peak` needs every one of its grids to have finished. A Candidate with no scan yet reads `not planned`; one with a
    scan still to run reads `scans waiting`; and `job failed` needs every one
    of its guesses' jobs dead -- a job still running reads `running`, and one
    the run stopped reads `stopped` (40, 41, 42 and 52)."""
    document = as_candidates(document)
    stored = as_plan(plan)
    if stored is None:  # a route's row is read from its written plan
        raise StatusRecordError("step.json: the plan could not be read")
    plan = stored
    rank = candidate["rank"]
    all_scans = plan.grids or []
    if ranks is None:
        ranks = answer_ranks(document, all_scans, answers)
    scans = [scan for scan in all_scans
             if ranks.get(scan_folder_name(scan)) == rank]
    if skipped is None:
        skipped = skipped_extra_grids(tree, all_scans, plan.ceiling)
    active_scans = [scan for scan in scans
                    if scan_folder_name(scan) not in skipped]
    guesses = [
        scan for scan in scans
        if (attempts.get(scan_folder_name(scan), 0) if attempts is not None
            else attempt_count(grid_folder(tree, scan_folder_name(scan))))
    ]
    mine = [record for record in saddles
            if rank in (members.get(record.scan) or set())]
    if not scans:
        stage = "not planned"
    elif not all(_scan_ended(tree, scan_folder_name(scan))
                 for scan in active_scans):
        # A scan not yet ended never started or is in flight: no job died,
        # so a crashed route's scans still wait. A route
        # that is running or stopped keeps precedence over the scan kind.
        owner = route_owner(tree)
        if owner == "running":
            stage = "running"
        elif owner == "stopped":
            stage = "stopped"
        else:
            stage = "grids waiting"
    elif not guesses and not mine:
        failed = [scan for scan in active_scans
                  if _scan_failed(tree, scan_folder_name(scan))]
        # Every grid has ended, so the route's owner no longer decides the
        # stage: a died grid reads as failed whether or not the route runs on.
        # A grid the early stop cut with no guess has its lowest path above
        # the ceiling plus the margin: it is above the ceiling, not a grid
        # that found no peak.
        ceilinged = (above or set()) | {scan_folder_name(scan) for scan in active_scans
                             if _stopped_early(tree, scan_folder_name(scan))}
        if ceilinged and all(scan_folder_name(scan) in ceilinged
                             for scan in active_scans):
            stage = "above the ceiling"
        elif failed:
            # A grid whose xtb scan ended in error, or wrote no frame, is a
            # failed job and never reads as chemistry with no peak.
            stage = "job failed"
        else:
            stage = "no peak"
    elif not mine:
        if above and all(scan_folder_name(scan) in above for scan in guesses):
            stage = "above the ceiling"
            return {
                "rank": rank, "stage": stage, "grids": len(scans),
                "guesses": len(guesses), "saddles": 0,
                "ts": None, "imaginary_modes": None,
            }
        states = [state for scan in guesses
                  for state in attempt_states(tree, scan_folder_name(scan))]
        if any(state == "running" for state in states):
            stage = "running"
        elif any(state == "stopped" for state in states):
            # A guess the run stopped will be rerun, so it isn't a failure.
            stage = "stopped"
        elif all(state == "failed" for state in states):
            # Every attempt's jobs died: the grid never reached a gate.
            stage = "job failed"
        else:
            stage = "gate failed"
    else:
        stages = []
        for record in mine:
            found = ((marks or {}).get(record.scan)
                     or route_marks(tree, document, record, answers))
            if not record.verified:
                stages.append("unverified")
            elif found["h_atom_lost"]:
                stages.append("H atom lost")
            elif found["no_change"]:
                stages.append("no change")
            elif record.kind == "barrierless":
                stages.append("barrierless")
            elif found["hit"]:
                stages.append("hit")
            else:
                stages.append("another reaction")
        stage = ("hit" if "hit" in stages
                 else "barrierless" if "barrierless" in stages
                 else stages[0] if stages else "gate failed")
    first = mine[0] if mine else None
    return {
        "rank": rank, "stage": stage, "grids": len(scans),
        "guesses": len(guesses), "saddles": len(mine),
        "ts": None if first is None else first.job,
        "imaginary_modes": None if first is None else first.imaginary_modes,
    }


def read_status(tree: Path | str, document: Candidates | dict, *,
                strict: bool = False,
                records: FolderRecords | None = None) -> dict:
    """The totals and each Candidate's state `pot status` prints, from the
    route's plan, scans and saddles. A folder with no plan has only the
    Candidates; its rows carry the route's keys with nothing run.

    A render reads each grid record once: `records`, when
    the caller already read the folder, is that one read, and every row is
    built from it. The `pool` record is the plan's one source for a
    one-molecule folder and one record per partner for a pair.
    With `strict`, a record that exists but does not parse raises
    `StatusRecordError` naming it; a missing record is a normal absence."""
    document = as_candidates(document)
    tree = Path(tree)
    if records is None:
        records = read_folder_records(tree, strict=strict)
    with reading(records):
        return _status_counts(tree, document, records, strict)


def _count_reactions(counts: dict, reactions: list) -> None:
    """Set the reaction count and its split into the plan's own reactions
    (hits) and the others the saddles found."""
    counts["reactions"] = len(reactions)
    counts["planned_reactions"] = sum(1 for group in reactions if group["hit"])
    counts["discovered_reactions"] = (
        counts["reactions"] - counts["planned_reactions"])


def _status_counts(tree: Path, document: Candidates, records: FolderRecords,
                   strict: bool) -> dict:
    """`read_status`'s document, built from the one read `records` serves."""
    counts: dict = {
        "candidate_count": len(document.candidates),
        "kept": len(document.candidates),
        "searched": 0, "ts": 0,
        "reactions": 0, "ranked": [],
        "unranked": {name: [] for name, _kind in exranked.EXCLUDED},
        "merged": [],
    }
    plan, answers, saddles = records.plan, records.answers, records.saddles
    # A record that does not parse is refused with or without a plan.
    passes = read_passes(tree, strict=strict)
    if plan is None:
        counts["candidates"] = [
            {"rank": candidate["rank"], "stage": "no plan", "grids": 0,
             "guesses": 0, "saddles": 0, "ts": None, "imaginary_modes": None}
            for candidate in document.candidates]
        # A replan drops the plan and keeps the grids: their saddles are
        # still real work, read and counted.
        if saddles is None:
            saddles = read_saddles(tree)
        if saddles:
            counts["saddles"] = [saddle.as_dict() for saddle in saddles]
            counts["ts"] = len(saddles)
            _count_reactions(counts,
                             route_groups(tree, document, saddles)["reactions"])
        return counts
    all_scans = plan.grids or []
    above = above_ceiling(tree, all_scans, plan.ceiling)
    ranks = answer_ranks(document, all_scans, answers)
    members = saddle_members(document, saddles, answers, passes)
    marks = {record.scan: route_marks(
                 tree, document, record, answers,
                 members.get(record.scan), reference=records.reference)
             for record in saddles}
    states = route_states(tree, document, saddles, reference=records.reference)
    index = ranked_index(tree, document, saddles, marks, (all_scans, answers),
                         states=states)
    counts["ranked"] = index["ranked"]
    counts["unranked"] = {name: index[name]
                          for name, _kind in exranked.EXCLUDED}
    counts["merged"] = merged_passes(saddles, passes)
    _route_counts(tree, document, counts, saddles=saddles, marks=marks,
                  plan=plan, states=states)
    counts["crest"] = _status_crest(tree, plan, strict=strict)
    counts["pool"] = _status_pool(tree, plan.pool or {})
    counts["saddles"] = [saddle.as_dict()
                         for saddle in counts.get("saddles") or []]
    grids = counts.get("grids") or []
    skipped = {fact["name"] for fact in grids if fact.get("skipped")}
    attempts = {fact["name"]: fact["attempts"] for fact in grids}
    counts["candidates"] = [
        route_status_row(tree, document, plan, candidate, ranks=ranks,
                         saddles=saddles, marks=marks, answers=answers,
                         members=members, above=above, skipped=skipped,
                         attempts=attempts)
        for candidate in document.candidates]
    _mark_same_drivers(document, counts["candidates"], set(ranks.values()))
    return counts


def _status_pool(tree: Path, pool: dict) -> dict:
    """The plan's pools as status shows them: each partner's source, and for
    a pool its members and lowest energy, read from its record."""
    return {name: pool_summary(tree, name, str(entry.get("source")))
            for name, entry in pool.items() if isinstance(entry, dict)}


def _mark_same_drivers(document: Candidates, rows: list, gridded: set) -> None:
    """A Candidate the plan did not grid because a gridded Candidate holds
    its Driver set reads `same Drivers as c<N>` (ADR 0071)."""
    if not gridded:
        return
    same = exdrivers.same_drivers(document, gridded)
    for row in rows:
        if row["stage"] == "not planned" and row["rank"] in same:
            row["stage"] = f"{SAME_DRIVERS} c{same[row['rank']]}"
