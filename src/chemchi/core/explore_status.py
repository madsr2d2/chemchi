"""The exploration's status and rendering: the route table, the funnel, the
status rows and the CREST facts they print.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import chain, crestsearch, liveness, runner
from . import graph as cgr
from .geometry import read_xyz_frames
from .dispatch import new_parser
from .parser import update_job
from .units import EH_TO_KJ_PER_MOL

from . import explore_drivers as exdrivers
from . import explore_ranked as exranked
from .explore_drivers import SAME_DRIVERS
from .explore_kept import kept_sets, pool_record
from .explore_pools import source_poses
from .explore_shared import (REMOVED_CHAIN_JOBS,
                             ROUTE_LIMITS, StatusRecordError, FAILURE_MARKERS,
                             end_matches_reference_energy, scan_folder_name)
from .candidates import Candidates, as_candidates
from .explore_document import Document
from .explore_records import (Plan, Reference, as_plan, record_name, same_saddle,
                              answer_ranks, plan_path, read_answers,
                              read_passes, read_plan, read_reference,
                              read_saddles, saddle_members)
from .explore_route import (attempt_count, attempt_indices, comment_energy,
                            has_standard_attempt, route_owner)
from .explore_species import lone_h, matches_answering_candidate, record_reaction, reverse_reaction, reactant_species, same_species

def _plain(record: dict | Document) -> dict:
    """A record as the plain mapping a table reads, or the mapping itself."""
    return record.as_dict() if isinstance(record, Document) else record


def _kept(tree, document, plan):
    """Every Candidate the document names and every scan the plan lists: the
    status, the funnel and the route table show what the base branch showed,
    so their readers are not filtered by a lower ceiling (see `kept_sets`)."""
    return kept_sets(document, plan=as_plan(plan), tree=tree)



def route_marks(tree: Path | str, document: Candidates | dict, record: dict | Document,  # noqa: PLR0913
                answers: dict | None = None,
                members: set | None = None,
                reference: Reference | None = None) -> dict:
    """What a saddle's ends say: whether the partners are at one end (a first
    step, matching both bond graph and energy within `FIRST_STEP_RC_TOLERANCE_KJ`
    of `reference.json`), whether its two ends are one bond graph (a same-graph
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

def _state_mark(state: str) -> str:
    return "Later step" if state == "later" else "Not connected"

def _linear_limit(document: Candidates | dict, saddles: list, ranks: dict,  # noqa: PLR0913
                  members: dict, marks: dict, tree) -> str | None:
    """The linear-interpolation Known limit when a planned Candidate still
    has no saddle of its own after the fallback, or None when every planned
    Candidate found one (or the route has not started)."""
    if not any((Path(tree) / "scans").glob("*/scan/job.out")):
        return None
    saddles = [_plain(record) for record in saddles]
    planned = {rank for rank in ranks.values() if rank is not None}
    for record in saddles:
        planned |= set(members.get(record.get("scan")) or ())
    found = set()
    for record in saddles:
        if not record.get("verified"):
            continue
        if (marks.get(record.get("scan")) or {}).get("hit"):
            found |= set(members.get(record.get("scan")) or ())
    if not planned or planned <= found:
        return None
    return ("A linear scan interpolates every changed bond linearly, so "
            "an asynchronous proton transfer can be missed; a Candidate "
            "still without its own saddle after the fallback may be one.")

def route_groups(tree: Path | str, document: Candidates | dict, saddles: list,
                 precomputed: dict | None = None) -> dict:
    """The saddles split as the table shows them: reactions grouped by their
    condensed graph, unverified saddles, H atom lost, and no change.
    `precomputed` is a render's one marks read per saddle."""
    reactions: list = []
    unverified: list = []
    h_lost: list = []
    no_change: list = []
    saddles = [_plain(record) for record in saddles]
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
    """One grid's `grid.json`, or None when it has not been written."""
    path = Path(tree) / "scans" / name / "grid.json"
    try:
        document = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return document if isinstance(document, dict) else None


def above_ceiling(tree: Path | str, grids: list, ceiling: float | None,
                  reference: Reference | None = None) -> set:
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


def skipped_extra_grids(tree: Path | str, grids: list,
                        ceiling: float | None) -> set[str]:
    """Extra-start grids (start 1+) skipped by conditional starts because their
    Candidate's first start finished cleanly with no peak or above the ceiling.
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
        first_promising = (
            first_rec.get("guess") is not None
            and not first_rec.get("above_ceiling")
            and not _stopped_early(tree, first_name)
        )
        if first_promising:
            continue
        for extra in group[1:]:
            extra_name = scan_folder_name(extra)
            if (not _scan_ended(tree, extra_name)
                    and not (Path(tree) / "scans" / extra_name / "scan").exists()):
                skipped.add(extra_name)
    return skipped


def grid_facts(tree: Path | str, grids: list,
               ceiling: float | None = None) -> list:
    """Each grid's computed and not-computed points, its guess, whether the
    guess is above the ceiling and how many attempts it ran, as `pot status`
    reports it."""
    skipped = skipped_extra_grids(tree, grids, ceiling)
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
            "attempts": attempt_count(Path(tree) / "scans" / name),
        }
        if name in skipped:
            fact["skipped"] = True
        facts.append(fact)
    return facts


def route_funnel(tree: Path | str, document: Candidates | dict, plan: Plan | dict | None,
                 saddles: list | None = None) -> dict:
    """The route's funnel: Candidates, coordinates, grids, guesses under the
    ceiling, OptTS passes, IRC saddles and verified saddles."""
    document = as_candidates(document)
    stored = as_plan(plan)
    if stored is None:  # a route's funnel is read from its written plan
        raise StatusRecordError("plan.json could not be read")
    plan = stored
    grids = plan.grids or []
    facts = grid_facts(tree, grids)
    if grids:
        guesses = sum(1 for fact in facts if fact["guess"] is not None)
        under = sum(1 for fact in facts if fact["guess"] is not None
                    and not fact["above_ceiling"])
    else:
        started = ({p.parent for p in Path(tree).glob("scans/*/full")}
                   | {p.parent for p in Path(tree).glob("scans/*/ts-active")})
        guesses = len(started)
        under = guesses
    gates = len(list(Path(tree).glob("scans/*/pass.json")))
    if saddles is None:
        saddles = read_saddles(tree, _kept(tree, document, plan))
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
        "scans": len(grids),
        "guesses": guesses,
        "gate_passed": gates,
        "saddles": len(saddles),
        "verified": sum(1 for record in saddles if record.get("verified")),
    }

def _changes_words(changes: dict) -> str:
    words = []
    for kind, word in (("formed", "forms"), ("broken", "breaks")):
        for first, second in changes.get(kind) or []:
            words.append(f"{word} {first}\u2013{second}")
    return " \u00b7 ".join(words) or "no bonds change"

def _scan_kind(record: dict) -> str:
    """A saddle's scan kind, from its record or, on an older record, its
    folder name."""
    kind = record.get("kind")
    if kind:
        return kind
    name = record.get("scan") or ""
    if "-proton-" in name:
        return "proton-transfer"
    if "-nested-" in name:
        return "nested"
    if "-all-" in name:
        return "concerted"
    return "one-bond"

def route_index(tree: Path | str, document: Candidates | dict,
                plan: Plan | dict | None, saddles: list) -> dict:
    """The ranked index of the saddles a route table lists, read as
    `read_status` reads them: the table writer numbers `ts` from it and
    `rebuild_view` shows it."""
    plain = [_plain(record) for record in saddles]
    kept = _kept(tree, document, plan)
    answers = read_answers(tree, kept)
    # A saddle's `hit` is not read: ranking needs only what its ends say.
    marks = {record.get("scan"): route_marks(tree, document, record, answers,
                                             set()) for record in plain}
    stored = as_plan(plan)
    planned = stored.grids if stored else []
    return ranked_index(tree, document, plain, marks, (planned, answers))


def ranked_index(tree: Path | str, document: Candidates | dict, saddles: list,
                 marks: dict, known: tuple) -> dict:
    """The ranked index of a route's kept saddles, as `pot status` reports its
    `ranked` and the table writer numbers `ts`: the same projection
    over the same records, read from them and never from the view on disk.
    `known` is the plan's scans and the answers its Candidates gave them."""
    scans, answers = known
    plain = [_plain(record) for record in saddles]
    ranks = answer_ranks(document, [*scans, *({"scan": record.get("scan"),
                                               "answer": record.get("answer")}
                                              for record in plain)], answers)
    plain = [{**record, "candidate": ranks.get(record.get("scan"))}
             for record in plain]
    return exranked.project(exranked.entries(
        plain, marks, route_states(tree, document, plain)))


def _folded_passes(saddles: list, passes: list) -> dict:
    """Each saddle's scan name mapped to the passes the merge folded into it,
    as `(scan name, pass record)`: a guess that is the same saddle as the
    table row but whose own TS job the row does not show.

    A pass names the saddle that absorbed it, so a pass within the rule's
    thresholds of two saddles is shown under the one the merge kept, not
    both. A record written before that field names the first saddle it
    matches in the table's order, which is the merge's order within one run.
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

def _folded_lines(records: list, folded: dict) -> list:
    """The non-table lines naming each folded TS and every imaginary mode it
    found, so a merge hides no job and no mode."""
    lines = []
    for record in records:
        kept = record.get("scan")
        for name, pass_record in folded.get(kept) or ():
            modes = ", ".join(f"{mode:.2f}" for mode in
                              _plain(pass_record).get("imaginary_modes") or ())
            lines.append(f"- `scans/{name}/full` merged into "
                         f"`scans/{kept}/full` \u00b7 imaginary "
                         f"{modes or 'none'} cm-1")
    return lines

def _saddle_rows(records: list, images: dict | None = None,
                 ts: dict | None = None) -> list:
    records = [_plain(record) for record in records]
    lines = ["| saddle | scan | candidate | height (kJ/mol) | "
             "IRC barrier (kJ/mol) | E(RC) (Eh) | E(PC) (Eh) | "
             "imaginary (cm-1) | verified | reaction | ts |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for record in records:
        shown = (record.get("reaction") or {})
        changes = shown.get("changes") or shown
        modes = ", ".join(f"{mode:.2f}"
                          for mode in record.get("imaginary_modes") or [])
        state = record.get("state")
        marks = []
        if record.get("first_step"):
            marks.append("first step")
        elif state in ("later", "not connected"):
            marks.append(_state_mark(state))
        if record.get("same_graph"):
            marks.append("same graph")
        if record.get("hit"):
            marks.append("hit")
        reaction = _changes_words(changes)
        if marks:
            reaction += " (" + ", ".join(marks) + ")"
        candidate = record.get("candidate", record.get("answer"))
        shown_candidate = f"c{candidate}" if candidate is not None else "\u2014"
        if images is not None and candidate in images:
            shown_candidate += (f" (symmetry image of "
                                f"c{images[candidate]})")
        lines.append(
            f"| {record.get('job')} | {_scan_kind(record)} | "
            f"{shown_candidate} | "
            f"{'' if state in ('later', 'not connected') else _number(record.get('height_kj'), '+')} | "
            f"{_number(record.get('barrier_kj'), '+')} | "
            f"{_number(record.get('rc_energy_eh'))} | "
            f"{_number(record.get('pc_energy_eh'))} | {modes} | "
            f"{'yes' if record.get('verified') else 'no'} | {reaction} | "
            f"{_ts_cell(record, ts)} |")
    return lines


def _ts_cell(record: dict, ts: dict | None) -> str:
    """A saddle's `ts` cell: `ts/N` when it is ranked, blank otherwise."""
    number = (ts or {}).get(record.get("scan"))
    return "" if number is None else f"ts/{number}"

def render_route_table(document: Candidates | dict,  # noqa: C901, PLR0912, PLR0913, PLR0915
                       plan: Plan | dict | None, saddles: list,
                       notes: list | None = None,
                       tree: Path | str | None = None,
                       index: dict | None = None) -> str:
    """`explore.md` for the route: the funnel, every reaction its saddles'
    IRCs show, the unverified, H-atom-lost and no-change saddles, and the
    route's known limits. With the ranked `index` (`route_index`) each ranked
    saddle's `ts` cell and its reaction's heading carry its number."""
    document = as_candidates(document)
    stored = as_plan(plan)
    tree = Path(tree or ".")
    images: dict = {}
    if len(document.partners or []) == 1:
        from ..build import enumeration
        images = enumeration.symmetry_images(document)
    scans = stored.grids if stored else []
    names = {scan_folder_name(scan) for scan in scans}
    recorded = (_plain(record).get("scan") for record in saddles)
    names |= {name for name in recorded if isinstance(name, str)}
    kept = _kept(tree, document, plan)
    answers = read_answers(tree, kept)
    saddle_scans = [{"scan": _plain(record).get("scan"),
                     "answer": _plain(record).get("answer")} for record in saddles]
    ranks = answer_ranks(document, [*scans, *saddle_scans], answers)
    saddles = [{**_plain(record), "candidate": ranks.get(_plain(record).get("scan"))}
               for record in saddles]
    passes = read_passes(tree, kept)
    members = saddle_members(document, saddles, answers, passes)
    folded = _folded_passes(saddles, passes)
    marks = {record.get("scan"): route_marks(
                 tree, document, record, answers,
                 members.get(record.get("scan")))
             for record in saddles}
    ts = {row["scan"]: row["ts"] for row in (index or {}).get("ranked", [])}
    groups = route_groups(tree, document, saddles, precomputed=marks)
    linear_limit = _linear_limit(document, saddles, ranks, members, marks, tree)
    funnel = route_funnel(tree, document, stored, saddles=saddles)
    lines = ["# The exploration route", ""]
    lines += [f"Candidates {funnel['candidates']} \u2192 coordinates "
              f"{funnel['coordinates']} \u2192 grids {funnel['grids']} "
              f"\u2192 guesses under the ceiling {funnel['under_ceiling']} "
              f"\u2192 OptTS {funnel['gate_passed']} \u2192 IRC saddles "
              f"{funnel['saddles']} \u2192 verified {funnel['verified']}", ""]
    lines += ["Barriers are exploratory GFN2-xTB, E(TS) \u2212 E(RC) from the "
              "xtb-minimised ends, and a First step's height is E(TS) \u2212 "
              "E(separated partners); a Later step and a Not connected saddle "
              "print their IRC-local barrier alone. \u0394G\u2021 appears only "
              "if an ORCA Opt Freq ran.",
              "", "## Reactions", ""]
    started = any((tree / "scans").glob("*/scan/job.out"))
    if not groups["reactions"]:
        if scans and not started and not saddles:
            lines += ["No scan has run yet. Run `chemchi pot ts FOLDER` "
                      "to start the planned scans.", ""]
        else:
            lines += ["No reaction was found.", ""]
    for position, group in enumerate(groups["reactions"], 1):
        height = min((record.get("height_kj") for record in group["saddles"]
                      if record.get("height_kj") is not None), default=None)
        heading = f"### {position}. {_changes_words(group['reaction']['changes'])}"
        state = group.get("state")
        if group["first_step"]:
            if height is not None:
                heading += f" \u00b7 {_number(height, '+')} kJ/mol"
            heading += " \u00b7 first step"
        elif state in ("later", "not connected"):
            # A step between two minima carries no partners-relative height:
            # its IRC-local barrier is its only barrier.
            barrier = min((record.get("barrier_kj")
                           for record in group["saddles"]
                           if record.get("barrier_kj") is not None),
                          default=None)
            if barrier is not None:
                heading += (f" \u00b7 IRC-local {_number(barrier, '+')} kJ/mol")
            heading += " \u00b7 " + _state_mark(state)
        else:
            if height is not None:
                heading += f" \u00b7 {_number(height, '+')} kJ/mol"
        if group["same_graph"]:
            heading += " \u00b7 same graph"
        heading += " \u00b7 hit" if group["hit"] else " \u00b7 not the set's reaction"
        lowest = min((ts[record["scan"]] for record in group["saddles"]
                      if record.get("scan") in ts), default=None)
        if lowest is not None:
            heading += f" \u00b7 ts/{lowest}"
        lines += [heading, ""]
        lines += _saddle_rows(group["saddles"], images, ts)
        lines += _folded_lines(group["saddles"], folded)
        lines.append("")
    if groups["unverified"]:
        lines += ["## Unverified saddles (--no-irc)", "",
                  "These ran both OptTS stages and stopped at the merge; no "
                  "IRC read their reactions.", ""]
        lines += _saddle_rows(groups["unverified"], images, ts)
        lines += _folded_lines(groups["unverified"], folded)
        lines.append("")
    if groups["h_lost"]:
        lines += ["## H atom lost", "",
                  "These saddles' IRC ends hold a lone hydrogen, so they are "
                  "left out of the reactions.", ""]
        lines += _saddle_rows(groups["h_lost"], images, ts)
        lines += _folded_lines(groups["h_lost"], folded)
        lines.append("")
    if groups["no_change"]:
        lines += ["## No change of bonds", ""]
        lines += _saddle_rows(groups["no_change"], images, ts)
        lines += _folded_lines(groups["no_change"], folded)
        lines.append("")
    if saddles:
        lines += ["## Seed set", "",
                  "Each distinct saddle's TS and minimised IRC ends.", ""]
        for record in saddles:
            scan = record.get("scan") or ""
            ends = record.get("ends") or {}
            if ends.get("rc") and ends.get("pc"):
                end_text = f"`{ends['rc']}.xyz`, `{ends['pc']}.xyz`"
            else:
                end_text = "no IRC"
            lines.append(f"- `{scan}`: {_scan_kind(record)} \u00b7 TS "
                         f"`{record.get('job')}` \u00b7 ends {end_text}")
        lines.append("")
    lines += ["## Known limits", ""]
    if linear_limit is not None:
        lines.append(f"- {linear_limit}")
    lines += [f"- {limit}" for limit in ROUTE_LIMITS]
    lines.append("")
    for note in notes or []:
        lines.append(f"Note: {note}")
    if notes:
        lines.append("")
    return "\n".join(lines)

def crest_lowest(reader: chain.Reader, job: str):
    """A CREST job's lowest conformer energy, read from the run's own
    `E lowest` (its report's final energy), or None when the job has none."""
    document = reader.show(job) or {}
    energy = (document.get("job") or {}).get("energy_eh")
    if not isinstance(energy, (int, float)):
        return None
    return float(energy)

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
    folder = Path(tree) / "crest" / name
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
    """One `plan.json` `crest` entry: what the search is and what it found.

    The identity is the one the plan compared; the conformer count and lowest
    energy come from the search's own `job.out` when no reader is given
    (`pot status`), else from `show crest/<name> --json`; the spread from
    the ensemble's own frames, and the version from the first `Version` line
    of `job.out` -- reported, never compared. `strict` is `pot status`'s."""
    job = f"crest/{name}"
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
        return (f"crest/{name}: below floor · "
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
    return f"crest/{name}: {state} · {count} · {energy} · {spread_text} · CREST {version}"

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

def removed_chain_folder(tree: Path | str) -> str | None:
    """The first job folder the removed chain left under `tree`, or None,
    and None when `tree` holds a `plan.json`, which the status read judges.

    `pot status` refuses such a folder rather than print a plan it does
    not have: the chain that made it (the Aligned EC, the push, the Target
    complex and the NEB-TS) is gone, so its jobs are not this route's."""
    tree = Path(tree)
    if plan_path(tree).exists():
        return None
    for pattern in REMOVED_CHAIN_JOBS:
        for path in sorted(tree.glob(pattern)):
            return record_name(tree, path.parent)
    return None

def _number(value, sign: str = "") -> str:
    if value is None:
        return "\u2014"
    return f"{value:{sign}.1f}"

def _route_counts(tree, document: Candidates | dict, counts: dict,  # noqa: PLR0913
                  saddles: list | None = None,
                  marks: dict | None = None,
                  plan: Plan | dict | None = None) -> None:
    """The route's plan, scans, saddles, funnel and reactions on a status
    document. A folder with no `plan.json` has had no scan tier planned and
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
    counts["scans"] = counts["plan"]["grids"]
    counts["grids"] = grid_facts(tree, plan.grids or [], plan.ceiling)
    if saddles is None:
        saddles = read_saddles(tree, _kept(tree, document, plan))
    counts["saddles"] = saddles
    counts["funnel"] = route_funnel(tree, document, plan, saddles=saddles)
    counts["reactions"] = len(route_groups(tree, document, saddles,
                                           precomputed=marks)["reactions"])
    counts["ts"] = len(saddles)
    counts["searched"] = len({
        grid["answer"] for grid in planned
        if ((Path(tree) / "scans" / scan_folder_name(grid) / "full").is_dir()
            or (Path(tree) / "scans" / scan_folder_name(grid) / "ts-active").is_dir())})

def _scan_ended(tree, name: str) -> bool:
    folder = Path(tree) / "scans" / name
    return (folder / "grid.json").is_file() or (
        folder / "scan" / "job.out").is_file()

def _scan_failed(tree, name: str) -> bool:
    """Whether the grid folder's record says its xtb scan ended in error or
    wrote no frame, or an old scan folder's output shows xtb died."""
    record = grid_record(tree, name)
    if record is not None:
        return bool(record.get("failed"))
    # A folder from before the grids has no record: its scan's own output
    # says whether xtb died.
    return _job_died(Path(tree) / "scans" / name / "scan" / "job.out")

def _stopped_early(tree, name: str) -> bool:
    """Whether a grid ended with no guess and points the early stop left
    uncomputed: its lowest path lies above the ceiling plus the margin."""
    record = grid_record(tree, name)
    return bool(record and not record.get("failed")
                and record.get("e_stop") is not None
                and record.get("guess") is None
                and record.get("not_computed"))

def _job_died(path) -> bool:
    """Whether an output shows its program ended in an error. A job whose
    output has no termination line yet is still running, not dead."""
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        return False
    # xtb's failed end, `abnormal termination of xtb`, holds its normal end
    # as a substring, so the normal end is a whole line.
    if "ORCA TERMINATED NORMALLY" in text or any(
            line.strip() == "normal termination of xtb"
            for line in text.splitlines()):
        return False
    return any(marker in text for marker in FAILURE_MARKERS)

def _job_finished(path) -> bool:
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        return False
    return "ORCA TERMINATED NORMALLY" in text

def _waiting_state(tree) -> str:
    """A guess whose next stage has not started: `running` only while the
    route that owns it is alive, `stopped` once it has gone."""
    return "running" if route_owner(tree) == "running" else "stopped"

def _guess_state(tree, name: str, base: Path | None = None) -> str:  # noqa: C901, PLR0912
    """One guess's furthest job: `finished`, `failed`, `stopped` or
    `running`. The full OptTS is the gate, so a finished full decides the
    guess even when TS-active died; without a full, TS-active's own end is
    all there is.

    A guess whose full OptTS has not started (its folder or its job is there,
    its output is not) is `running` only while the route that owns it is
    alive, and `stopped` once that route is gone. A job with
    no output yet is `running` only while its run record shows a live
    process; a stop marker the run's own `chemchi stop` wrote makes it
    `stopped`, unless that job has a live process again; any other job
    without a termination line is `job failed`. This reads
    the pidfile, never starts a process. `base` is an attempt folder, or the
    grid's own folder for the latest attempt."""
    base = Path(tree) / "scans" / name if base is None else Path(base)
    full = base / "full" / "job.out"
    active = base / "ts-active" / "job.out"
    if full.is_file():
        path = full
    elif active.is_file():
        path = active
        if _job_finished(path):
            if full.parent.is_dir():
                # The full OptTS's own folder is written before its job
                # starts: the guess waits for that stage.
                return _waiting_state(tree)
            owner = route_owner(tree)
            if owner == "running":
                return "running"
            if owner == "stopped":
                return "stopped"
            return "finished"
    else:
        return _waiting_state(tree)
    if _job_finished(path):
        return "finished"
    if _job_died(path):
        return "failed"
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

def _attempt_states(tree, name: str) -> list[str]:
    """Every attempt's own end: the ones that stepped aside, then the latest
    attempt if its folders still stand in the standard places."""
    folder = Path(tree) / "scans" / name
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
                     skipped: set | None = None) -> dict:
    """One Candidate's route row: its scans and guesses, its saddles and the
    stage its own set's chemistry reads.

    `no peak` needs every one of its grids to have finished. A Candidate with no scan yet reads `not planned`; one with a
    scan still to run reads `scans waiting`; and `job failed` needs every one
    of its guesses' jobs dead -- a job still running reads `running`, and one
    the run stopped reads `stopped` (40, 41, 42 and 52)."""
    document = as_candidates(document)
    stored = as_plan(plan)
    if stored is None:  # a route's row is read from its written plan
        raise StatusRecordError("plan.json could not be read")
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
    guesses = [scan for scan in scans
               if (has_standard_attempt(Path(tree) / "scans"
                                        / scan_folder_name(scan))
                   or attempt_indices(Path(tree) / "scans"
                                      / scan_folder_name(scan)))]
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
    elif not guesses:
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
                "rank": rank, "stage": stage, "scans": len(scans),
                "guesses": len(guesses), "saddles": 0,
                "ts": None, "imaginary_modes": None,
            }
        states = [state for scan in guesses
                  for state in _attempt_states(tree, scan_folder_name(scan))]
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
            elif found["hit"]:
                stages.append("hit")
            else:
                stages.append("another reaction")
        stage = ("hit" if "hit" in stages else stages[0] if stages
                 else "gate failed")
    first = mine[0] if mine else None
    return {
        "rank": rank, "stage": stage, "scans": len(scans),
        "guesses": len(guesses), "saddles": len(mine),
        "ts": None if first is None else first.job,
        "imaginary_modes": None if first is None else first.imaginary_modes,
    }


def read_status(tree: Path | str, document: Candidates | dict, arm: object=None, cores: int = 1,  # noqa: PLR0913
                records: list | None = None, reader: object=None,
                *, strict: bool = False) -> dict:
    """The totals and each Candidate's state `pot status` prints, from the
    route's plan, scans and saddles. A folder with no plan has only the
    Candidates; its rows carry the route's keys with nothing run.

    A render reads each `answer.json` and `saddle.json` once: the plan's
    scans and the saddles are read here and passed to every row. The `pool`
    record is the plan's
    one source for a one-molecule folder and one record per partner for a
    pair.
    With `strict`, a record that exists but does not parse raises
    `StatusRecordError` naming it; a missing record is a normal absence.
    `arm`, `cores`, `records` and `reader` are accepted for callers
    that still pass them and are unused: the status path builds no `Arm`."""
    document = as_candidates(document)
    tree = Path(tree)
    counts: dict = {
        "candidate_count": len(document.candidates),
        "kept": len(document.candidates), "pushed": 0, "reached": 0,
        "searched": 0, "ts": 0,
        "reactions": 0, "neb": 0, "notes": [], "ranked": [],
    }
    reference = read_reference(tree, strict=strict)
    plan = read_plan(tree, strict=strict)
    pool: dict = {}
    source = ""
    pool_members: list = []
    if plan is not None:
        pool = plan.pool or {}
        # A two-partner plan names each partner's own pool and reads no
        # pose: its starts are in the plan.
        if not (pool and pool.get("source") is None):
            source = pool.get("source") or ""
            pool_members = source_poses(tree, source)
    kept = _kept(tree, document, plan)
    counts["notes"] = []
    answers = read_answers(tree, kept, strict=strict)
    saddles = read_saddles(tree, kept, strict=strict, answers=answers)
    passes = read_passes(tree, kept, strict=strict, answers=answers)
    if plan is None:
        counts["candidates"] = [
            {"rank": candidate["rank"], "stage": "no plan", "scans": 0,
             "guesses": 0, "saddles": 0, "ts": None, "imaginary_modes": None}
            for candidate in document.candidates]
        return counts
    all_scans = plan.grids or []
    above = above_ceiling(tree, all_scans, plan.ceiling, reference)
    ranks = answer_ranks(document, all_scans, answers)
    members = saddle_members(document, saddles, answers, passes)
    marks = {record.scan: route_marks(
                 tree, document, record, answers,
                 members.get(record.scan))
             for record in saddles}
    counts["ranked"] = ranked_index(tree, document, saddles, marks,
                                    (all_scans, answers))["ranked"]
    _route_counts(tree, document, counts, saddles=saddles, marks=marks,
                  plan=plan)
    counts["crest"] = _status_crest(tree, plan, strict=strict)
    if pool and pool.get("source") is None:
        counts["pool"] = {
            name: pool_record(tree, str(entry.get("source") or "derived"),
                              name=name)
            for name, entry in pool.items() if isinstance(entry, dict)}
    else:
        counts["pool"] = pool_record(tree, source, poses=pool_members)
    counts["saddles"] = [saddle.as_dict()
                         for saddle in counts.get("saddles") or []]
    skipped = skipped_extra_grids(tree, all_scans, plan.ceiling)
    counts["candidates"] = [
        route_status_row(tree, document, plan, candidate, ranks=ranks,
                         saddles=saddles, marks=marks, answers=answers,
                         members=members, above=above, skipped=skipped)
        for candidate in document.candidates]
    _mark_same_drivers(document, counts["candidates"], set(ranks.values()))
    return counts


def _mark_same_drivers(document: Candidates, rows: list, gridded: set) -> None:
    """A Candidate the plan did not grid because a gridded Candidate holds
    its Driver set reads `same Drivers as c<N>` (ADR 0071)."""
    if not gridded:
        return
    same = exdrivers.same_drivers(document, gridded)
    for row in rows:
        if row["stage"] == "not planned" and row["rank"] in same:
            row["stage"] = f"{SAME_DRIVERS} c{same[row['rank']]}"
