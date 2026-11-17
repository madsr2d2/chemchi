"""The exploration's status and rendering: the screen and route
tables, the funnel, the status rows and the CREST facts they print.
"""
from __future__ import annotations

from pathlib import Path

from . import bondset, chain, crestsearch, liveness, runner
from . import graph as cgr
from .geometry import read_xyz_frames
from .dispatch import new_parser
from .parser import update_job
from .units import EH_TO_KJ_PER_MOL

from . import explore_records as exrecords
from . import explore_kept as exkept
from . import explore_ranked as exranked
from .explore_kept import scan_shared_with, chosen, every_kept, one_consent, pool_record
from .explore_pools import source_poses
from .explore_shared import REMOVED_CHAIN_JOBS, ROUTE_LIMITS, StatusRecordError, FAILURE_MARKERS, scan_folder_name
from .candidates import Candidates, as_candidates
from .explore_document import Document
from .explore_records import (Plan, Reference, as_plan, record_name, same_saddle,
                              answer_ranks, plan_path, read_answers,
                              read_nested, read_passes, read_plan, read_reference,
                              read_saddles, saddle_members)
from .explore_route import comment_energy, normal_termination, route_owner
from .explore_species import lone_h, matches_answering_candidate, record_reaction, reverse_reaction, docking_answer, reactant_species, same_species

def _plain(record: dict | Document) -> dict:
    """A record as the plain mapping a table reads, or the mapping itself."""
    return record.as_dict() if isinstance(record, Document) else record


def _kept(tree, document, plan, *, sets=None, poses=None):
    """Every Candidate the document names and every scan the plan lists: the
    status, the funnel and the route table show what the base branch showed,
    so their readers are not filtered by a lower ceiling (see `every_kept`)."""
    return every_kept(document, as_plan(plan), tree, sets=sets, poses=poses)


def _chosen_kept(tree, document, plan, strict: bool = False, *,  # noqa: PLR0913
                 sets=None, poses=None):
    """The set the plan's current ceiling keeps, for the one status question
    that asks it: whether a dropped Candidate's Nested attempt is pending
    work now."""
    return exkept.kept_for(tree, document, as_plan(plan), strict=strict,
                              sets=sets, poses=poses)


def route_marks(tree: Path | str, document: Candidates | dict, record: dict | Document,
                answers: dict | None = None,
                members: set | None = None) -> dict:
    """What a saddle's ends say: whether the partners are at one end (a first
    step), whether its two ends are one bond graph (a same-graph reaction),
    whether an end lost a lone H, and whether it is the set's own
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
    rc_first = rc is not None and same_species(rc["species"], reactants)
    pc_first = pc is not None and same_species(pc["species"], reactants)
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

def _species_node(nodes: list, species) -> int:
    """The index of a species among a render's nodes, adding it when new."""
    for index, node in enumerate(nodes):
        if same_species(species, node):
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

def route_states(tree: Path | str, document: Candidates | dict, saddles: list) -> dict:
    """Each verified saddle's connection state, by scan name: `first`,
    `later` or `not connected`. The species graph is the run's own verified
    saddles' IRC ends, with the reactants as node zero; a later step's end is
    reached by a chain of those ends, and a not-connected saddle's ends are
    reached by nothing."""
    document = as_candidates(document)
    saddles = [_plain(record) for record in saddles]
    nodes = [reactant_species(document)]
    ends: dict = {}
    edges: list = []
    for record in saddles:
        if not record.get("verified"):
            continue
        _reaction, rc, pc = record_reaction(tree, record)
        if rc is None or pc is None:
            continue
        first = _species_node(nodes, rc["species"])
        second = _species_node(nodes, pc["species"])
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
    return ("A Concerted scan interpolates every changed bond linearly, so "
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

def route_funnel(tree: Path | str, document: Candidates | dict, plan: Plan | dict | None,
                 saddles: list | None = None) -> dict:
    """The route's funnel: Candidates, stable, under the ceiling, poses,
    scans, TS guesses, gate passes, distinct saddles and verified saddles."""
    document = as_candidates(document)
    stored = as_plan(plan)
    if stored is None:  # a route's funnel is read from its written plan
        raise StatusRecordError("plan.json could not be read")
    plan = stored
    reference = read_reference(tree)
    screens = [candidate["screen"] for candidate in document.candidates
               if candidate["screen"] is not None]
    stable = sum(1 for screen in screens if screen["stable"])
    ceiling = plan.ceiling
    under = len(chosen(document, ceiling, bool(document.open_shell),
                       reference))
    scans = len(plan.scans or [])
    guesses = len(list(Path(tree).glob("scans/*/ts-active")))
    gates = len(list(Path(tree).glob("scans/*/pass.json")))
    if saddles is None:
        saddles = read_saddles(tree, _kept(tree, document, plan))
    saddles = [_plain(record) for record in saddles]
    return {
        "candidates": len(document.candidates),
        "stable": stable,
        "under_ceiling": under,
        "poses": len(plan.poses or []),
        "scans": scans,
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
    `rebuild_view` shows it (ADR 0061)."""
    plain = [_plain(record) for record in saddles]
    kept = _kept(tree, document, plan)
    answers = read_answers(tree, kept)
    # A saddle's `hit` is not read: ranking needs only what its ends say.
    marks = {record.get("scan"): route_marks(tree, document, record, answers,
                                             set()) for record in plain}
    stored = as_plan(plan)
    return ranked_index(tree, document, plain, marks,
                        ((stored.scans if stored else []) or [], answers))


def ranked_index(tree: Path | str, document: Candidates | dict, saddles: list,
                 marks: dict, known: tuple) -> dict:
    """The ranked index of a route's kept saddles, as `--status` reports its
    `ranked` and the table writer numbers `ts` (ADR 0061): the same projection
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

def render_screen_table(document: Candidates | dict,
                        reference: Reference | dict | None = None) -> str:
    """`explore.md` after the screen and before a plan: the screen's funnel
    and the route's limits."""
    document = as_candidates(document)
    screens = [candidate["screen"] for candidate in document.candidates
               if candidate["screen"] is not None]
    stable = sum(1 for screen in screens if screen["stable"])
    ceiling = document.ceiling
    if ceiling is not None or one_consent(document):
        under = len(chosen(document, ceiling, bool(document.open_shell),
                           reference))
    else:
        under = 0
    lines = ["# The exploration route", "",
             f"Candidates {len(document.candidates)} \u2192 stable {stable} "
             f"\u2192 under the ceiling {under}", "",
             "The product screen has run; no scan plan exists yet. Run "
             "`orcamon explore FOLDER --plan` for the docking, poses and scan "
             "counts.", "",
             "## Known limits", ""]
    lines += [f"- {limit}" for limit in ROUTE_LIMITS]
    lines.append("")
    return "\n".join(lines)

def render_route_table(document: Candidates | dict,  # noqa: C901, PLR0912, PLR0913, PLR0915
                       plan: Plan | dict | None, saddles: list,
                       notes: list | None = None,
                       tree: Path | str | None = None,
                       docking: list | None = None,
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
    scans = (stored.scans if stored else []) or []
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
    lines += [f"Candidates {funnel['candidates']} \u2192 stable "
              f"{funnel['stable']} \u2192 under the ceiling "
              f"{funnel['under_ceiling']} \u2192 poses {funnel['poses']} "
              f"\u2192 scans {funnel['scans']} \u2192 TS guesses "
              f"{funnel['guesses']} \u2192 gate passed "
              f"{funnel['gate_passed']} \u2192 distinct saddles "
              f"{funnel['saddles']} \u2192 verified {funnel['verified']}", ""]
    skipped = (stored.charged_skipped if stored else []) or []
    if skipped:
        lines += ["Charged, no concerted/nested scan: "
                  + ", ".join(f"c{rank}" for rank in skipped)
                  + " (--charged-concerted includes them)", ""]
    lines += ["Barriers are exploratory GFN2-xTB, E(TS) \u2212 E(RC) from the "
              "xtb-minimised ends, and a First step's height is E(TS) \u2212 "
              "E(separated partners); a Later step and a Not connected saddle "
              "print their IRC-local barrier alone. \u0394G\u2021 appears only "
              "if an ORCA Opt Freq ran.",
              "", "## Reactions", ""]
    started = any((tree / "scans").glob("*/scan/job.out"))
    if not groups["reactions"]:
        if scans and not started and not saddles:
            lines += ["No scan has run yet. Run `orcamon explore FOLDER --ts` "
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
    if docking:
        lines += ["## Reactions seen while docking", "",
                  "These poses reacted before a scan: each is reported once, "
                  "as barrierless.", ""]
        for entry in docking:
            poses = ", ".join(str(number) for number in entry["poses"])
            lines.append(f"- pose{'' if len(entry['poses']) == 1 else 's'} "
                         f"{poses}: {_changes_words(entry['changes'])} "
                         "(barrierless)")
        lines.append("")
    if saddles:
        lines += ["## Seed set", "",
                  "Each distinct saddle's pose, TS and minimised IRC ends.", ""]
        for record in saddles:
            scan = record.get("scan") or ""
            pose = scan.split("-", 1)[0].removeprefix("p") or "?"
            ends = record.get("ends") or {}
            if ends.get("rc") and ends.get("pc"):
                end_text = f"`{ends['rc']}.xyz`, `{ends['pc']}.xyz`"
            else:
                end_text = "no IRC"
            lines.append(f"- `{scan}`: pose {pose} \u00b7 "
                         f"{_scan_kind(record)} \u00b7 TS "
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
    (`--status`), else from `show crest/<name> --json`; the spread from
    the ensemble's own frames, and the version from the first `Version` line
    of `job.out` -- reported, never compared. `strict` is `--status`'s."""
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
    `--status` share: its state and what it found. A search below a declared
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
    `--status` audits what is there now, not a stored summary, and starts no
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

    `explore --status` refuses such a folder rather than print a plan it does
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
    counts["plan"] = {
        "scans": len(plan.scans or []),
        "poses": len(plan.poses or []),
        "starts": plan.starts,
        "ceiling": plan.ceiling,
        "solvent": plan.solvent,
        "charged_skipped": list(plan.charged_skipped or []),
    }
    counts["scans"] = counts["plan"]["scans"]
    if saddles is None:
        saddles = read_saddles(tree, _kept(tree, document, plan))
    counts["saddles"] = saddles
    counts["funnel"] = route_funnel(tree, document, plan, saddles=saddles)
    counts["reactions"] = len(route_groups(tree, document, saddles,
                                           precomputed=marks)["reactions"])
    counts["ts"] = len(saddles)
    counts["searched"] = len({
        scan["answer"] for scan in plan.scans or []
        if (Path(tree) / "scans" / scan_folder_name(scan) / "ts-active").is_dir()})

def route_reacted_candidate(tree: Path | str, document: Candidates | dict,
                            candidate: dict,
                            setdoc: bondset.BondSet | dict | None = None,
                            poses: list | None = None):
    """The reaction a pool pose already shows for this Candidate's set: the
    route's only source of `barrierless`. A render passes the set and poses it
    already read, and only a set whose `changes` match the
    Candidate's is used, the guard `_candidate_bonds` applies, so a stale
    rank-numbered set gives no answer."""
    from types import SimpleNamespace
    from typing import cast

    if setdoc is None:
        try:
            setdoc = exrecords.read_set(
                Path(tree) / f"c{candidate['rank']}/set.json")
        except (OSError, bondset.SetFileError):
            return None
    setdoc = bondset.as_set(setdoc)
    if setdoc.changes != candidate.get("changes"):
        return None
    plan = SimpleNamespace(
        tree=Path(tree), set_path=f"c{candidate['rank']}/set.json",
        dock="dock", view=SimpleNamespace(tree=str(tree)))
    try:
        # The stand-in carries only the plan fields a pool read touches.
        return docking_answer(cast(chain.Plan, plan), document=setdoc, poses=poses)
    except Exception:  # a pool that cannot be read is no answer
        return None

def _scan_ended(tree, name: str) -> bool:
    return (Path(tree) / "scans" / name / "scan" / "job.out").is_file()

def _scan_finished(tree, name: str) -> bool:
    return normal_termination(Path(tree) / "scans" / name / "scan" / "job.out")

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

def _guess_state(tree, name: str) -> str:  # noqa: C901, PLR0912
    """One guess's furthest job: `finished`, `failed`, `stopped` or
    `running`. The full OptTS is the gate, so a finished full decides the
    guess even when TS-active died; without a full, TS-active's own end is
    all there is.

    A guess whose full OptTS has not started (its folder or its job is there,
    its output is not) is `running` only while the route that owns it is
    alive, and `stopped` once that route is gone. A job with
    no output yet is `running` only while its run record shows a live
    process; a stop marker the run's own `orcamon stop` wrote makes it
    `stopped`, unless that job has a live process again; any other job
    without a termination line is `job failed`. This reads
    the pidfile, never starts a process."""
    full = Path(tree) / "scans" / name / "full" / "job.out"
    active = Path(tree) / "scans" / name / "ts-active" / "job.out"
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

def route_status_row(tree: Path | str, document: Candidates | dict, plan: Plan | dict,  # noqa: C901, PLR0912, PLR0913, PLR0915
                     candidate: dict,
                     *, saddles: list, answers: dict, nested: list,
                     members: dict,
                     ranks: dict | None = None,
                     marks: dict | None = None,
                     sets: dict | None = None, poses: dict | None = None,
                     bonds: dict | None = None) -> dict:
    """One Candidate's route row: its scans and guesses, its saddles and the
    stage its own set's chemistry reads.

    `no peak` needs every one of its scans to have finished, including a scan
    it shares. A Candidate with no scan yet reads `not planned`; one with a
    scan still to run reads `scans waiting`; and `job failed` needs every one
    of its guesses' jobs dead -- a job still running reads `running`, and one
    the run stopped reads `stopped` (40, 41, 42 and 52). `sets`, `poses` and `bonds` are one
    render's read of each `set.json` and the pool."""
    document = as_candidates(document)
    stored = as_plan(plan)
    if stored is None:  # a route's row is read from its written plan
        raise StatusRecordError("plan.json could not be read")
    plan = stored
    rank = candidate["rank"]
    all_scans = plan.scans or []
    if ranks is None:
        ranks = answer_ranks(document, all_scans, answers)
    scans = []
    for scan in all_scans:
        name = scan_folder_name(scan)
        if ranks.get(name) == rank or scan_shared_with(
                tree, scan, candidate, sets=sets, poses=poses, cache=bonds):
            scans.append(scan)
    guesses = [scan for scan in scans
               if (Path(tree) / "scans" / scan_folder_name(scan)
                   / "ts-active").is_dir()]
    mine = [record for record in saddles
            if rank in (members.get(record.scan) or set())]
    reacted = None
    if sets is not None:
        if sets.get(rank) is not None:
            reacted = route_reacted_candidate(
                tree, document, candidate, setdoc=sets.get(rank),
                poses=(list(poses.values()) if poses is not None else None))
    else:
        reacted = route_reacted_candidate(tree, document, candidate)
    if reacted is not None and not guesses:
        stage = "barrierless, product reached"
    elif not scans:
        stage = "not planned"
    elif not all(_scan_ended(tree, scan_folder_name(scan))
                 for scan in scans):
        # A scan not yet ended never started or is in flight: no job died,
        # so a crashed route's scans still wait. A route
        # that is running or stopped keeps precedence over the scan kind.
        owner = route_owner(tree)
        unfinished = [scan for scan in scans
                      if not _scan_ended(tree, scan_folder_name(scan))]
        if owner == "running":
            stage = "running"
        elif owner == "stopped":
            stage = "stopped"
        elif unfinished and all(scan.get("kind") == "proton-transfer"
                                for scan in unfinished):
            stage = "proton-transfer scan waiting"
        else:
            stage = "scans waiting"
    elif not guesses:
        unfinished = [scan for scan in scans
                      if not _scan_finished(tree,
                                            scan_folder_name(scan))]
        owner = route_owner(tree)
        if not unfinished:
            stage = "no peak"
        elif all(_job_died(Path(tree) / "scans" / scan_folder_name(scan)
                           / "scan" / "job.out") for scan in unfinished):
            # A scan that died reads so whoever owns the route, as a guess
            # does.
            stage = "job failed"
        elif owner == "running":
            stage = "running"
        elif owner == "stopped":
            stage = "stopped"
        else:
            # Killed with no error line in a run that wasn't stopped: it
            # died, as `_guess_state` reads the same job.
            stage = "job failed"
    elif not mine:
        states = [_guess_state(tree, scan_folder_name(scan))
                  for scan in guesses]
        if all(state in ("failed", "stopped") for state in states):
            # A guess the run stopped will be rerun, so it isn't a failure;
            # only guesses that all died read `job failed`.
            stage = "stopped" if "stopped" in states else "job failed"
        elif any(state == "running" for state in states):
            stage = "running"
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
    # The Nested phase is a second pass of the same --ts. While a derived
    # Nested scan is pending, the Candidate says what it waits on; once every
    # Nested scan has finished, the ordinary stage returns. `running` and
    # `stopped` keep their precedence. A Candidate the plan no longer keeps
    # gets no Nested work: `nested` was read with the ceiling's kept set, so
    # an attempt an earlier ceiling recorded is not pending work now.
    attempts = [_plain(attempt) for attempt in (nested or [])
                if _plain(attempt).get("answer") == rank]
    if attempts and stage != "hit":
        pending = [attempt for attempt in attempts
                   if not _scan_finished(tree, scan_folder_name(attempt))]
        if pending:
            owner = route_owner(tree)
            if owner == "running":
                stage = "running"
            elif owner == "stopped":
                stage = "stopped"
            else:
                stage = "nested scan waiting"
    first = mine[0] if mine else None
    return {
        "rank": rank, "stage": stage, "scans": len(scans),
        "guesses": len(guesses), "saddles": len(mine),
        "ts": None if first is None else first.job,
        "imaginary_modes": None if first is None else first.imaginary_modes,
    }

def held_fallback_notes(tree: Path | str, plan: Plan | None,
                        nested: list | None = None) -> list:
    """The lines a route left for the scans whose held frame was not the
    pose's species, in plan order and then the kept Nested attempts'.
    `--status` reads the marker the scan tier wrote instead of rerunning the
    guard."""
    from .explore_shared import HELD_FALLBACK_MARKER

    stored = as_plan(plan)
    scans = list(stored.scans or []) if stored is not None else []
    found, seen = [], set()
    for scan in [*scans, *(nested or [])]:
        scan = _plain(scan)
        name = scan.get("folder") or scan_folder_name(scan)
        if name in seen:
            continue
        seen.add(name)
        marker = Path(tree) / "scans" / name / HELD_FALLBACK_MARKER
        try:
            text = marker.read_text().strip()
        except OSError:
            continue
        if text:
            found.append(text)
    return found

def read_status(tree: Path | str, document: Candidates | dict, arm: object=None, cores: int = 1,  # noqa: PLR0913, PLR0915
                records: list | None = None, reader: object=None,
                *, strict: bool = False) -> dict:
    """The totals and each Candidate's state `--status` prints, from the
    route's plan, scans and saddles. A folder with no plan has only the
    screen's counts; its rows carry the route's keys with nothing run.

    A render reads each `answer.json` and `saddle.json` once: the plan's
    scans and the saddles are read here and passed to every row. `nested.json`
    is read once here and passed to every row. The `pool` record is the plan's
    one source for a one-molecule folder and one record per partner for a
    pair, whose poses still come from its docking.
    With `strict`, a record that exists but does not parse raises
    `StatusRecordError` naming it; a missing record is a normal absence.
    `arm`, `cores`, `records` and `reader` are accepted for callers
    that still pass them and are unused: the status path builds no `Arm`."""
    document = as_candidates(document)
    tree = Path(tree)
    results = [candidate["screen"] for candidate in document.candidates
               if candidate["screen"] is not None]
    counts: dict = {
        "candidate_count": len(document.candidates),
        "stable": sum(1 for result in results if result["stable"]),
        "unstable": sum(1 for result in results if not result["stable"]),
        "open_shell": sum(1 for result in results if result["open_shell"]),
        "screened": bool(results),
        "kept": 0, "pushed": 0, "reached": 0, "searched": 0, "ts": 0,
        "reactions": 0, "neb": 0, "notes": [], "ranked": [],
    }
    ceiling = document.ceiling
    reference = read_reference(tree, strict=strict)
    if ceiling is not None or one_consent(document):
        kept = chosen(document, ceiling, bool(document.open_shell),
                      reference)
        counts["kept"] = len(kept)
    plan = read_plan(tree, strict=strict)
    sets: dict = {}
    pool_poses_list: list = []
    poses: dict = {}
    if plan is not None:
        for candidate in document.candidates:
            changes = candidate.get("changes") or []
            if changes and "bond" in changes[0]:
                continue
            try:
                setdoc = exrecords.read_set(
                    tree / f"c{candidate['rank']}" / "set.json")
            except (OSError, bondset.SetFileError):
                setdoc = None
            if setdoc is not None and setdoc.changes == changes:
                # One object per distinct set: `_candidate_bonds` caches a
                # resolved set by the object it read, so two Candidates with
                # the same changes share the one resolution.
                setdoc = next((other for other in sets.values()
                               if other is not None
                               and other.changes == setdoc.changes), setdoc)
            sets[candidate["rank"]] = setdoc
        pool = plan.pool or {}
        if pool and pool.get("source") is None:
            # A two-partner plan names each partner's own pool; the scans
            # still start from the docking's poses.
            source = "dock"
        else:
            source = pool.get("source") or "dock"
        pool_poses_list = source_poses(tree, source)
        poses = {pose.index: pose for pose in pool_poses_list}
    kept = _kept(tree, document, plan, sets=sets, poses=poses)
    nested = read_nested(tree, _chosen_kept(tree, document, plan,
                                            strict=strict, sets=sets,
                                            poses=poses), strict=strict)
    counts["notes"] = held_fallback_notes(tree, plan, nested)
    answers = read_answers(tree, kept, strict=strict)
    saddles = read_saddles(tree, kept, strict=strict, answers=answers)
    passes = read_passes(tree, kept, strict=strict, answers=answers)
    if plan is None:
        counts["candidates"] = [
            {"rank": candidate["rank"], "stage": "no plan", "scans": 0,
             "guesses": 0, "saddles": 0, "ts": None, "imaginary_modes": None}
            for candidate in document.candidates]
        return counts
    all_scans = plan.scans or []
    ranks = answer_ranks(document, all_scans, answers)
    bonds: dict = {}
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
        counts["pool"] = pool_record(tree, source, poses=pool_poses_list)
    counts["saddles"] = [saddle.as_dict()
                         for saddle in counts.get("saddles") or []]
    counts["candidates"] = [
        route_status_row(tree, document, plan, candidate, ranks=ranks,
                         saddles=saddles, marks=marks, answers=answers,
                         members=members, sets=sets, poses=poses, bonds=bonds,
                         nested=nested or [])
        for candidate in document.candidates]
    return counts
