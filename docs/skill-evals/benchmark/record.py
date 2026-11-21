"""The benchmark's record: the outcome store as a Markdown record and JSON.

The record holds outcomes, stages, counts, bond-change signatures and wall
times only: no energy, geometry, frequency or output text from ORCA, which
is the licence rule (#248). Every number it prints is a count, a date, a
revision or a wall time rounded to a tenth of a second.
"""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

from . import listing

STAGE_ORDER = ("job failed", "built failed", "no stable product", "no barrier",
               "barrierless, product reached", "gate failed", "endpoints failed",
               "another reaction", "hit")
LIMIT = "limit"
JOB_FAILED = "job failed"
NOT_RUN = "not run"
OUT_OF_SCOPE = "out of scope"
NOT_APPLICABLE = "not applicable"
NOT_APPLICABLE_REASON = ("one molecule: the mapped-set and given-product arms "
                         "need two partners")
ARMS = ("procedure", "agent", "exploration")
# The ends that are what the level says about the planned reaction, not a
# chain failure: a TS whose IRC is the reaction, the pair reaching the product
# with no barrier, or a product that is no minimum at this level (#297).
LEVELS_ANSWER = ("hit", "barrierless, product reached", "no stable product")
SOLVENT = ("none: TS-tools' `run_ts_searcher.py` defaults `--solvent` to None at the "
           "set's commit, and the reference reactions are gas-phase")
TS_TOOLS_FIGURE = ('TS-tools reports "a success rate of 95% already at xTB level of '
                   'theory" on its mono- and bimolecular benchmark (Stuyver, '
                   'J. Comput. Chem. 2024, 45, 2308), a figure that includes the 27 '
                   'unimolecular reactions this benchmark leaves out.')
TERMS = ("TS-tools is given the product: its mapped reaction SMILES names what forms, "
         "and the procedure arm is given it too (`propose --mapped`). The agent arm is "
         "given neither, just the two partners. " + TS_TOOLS_FIGURE + " No TS-tools run "
         "was made here: its figure is quoted, not reproduced.")
SOLUTION_TERMS = ("The procedure arm is given each entry's Bond-change set "
                  "(`propose --mapped`), and the agent arm neither that nor the "
                  "product. This set is chemchi's own solution-phase data, run under "
                  "ALPB(water) and scored by bond changes alone: no reference "
                  "energies and no TS-tools figure.")


LEVELS_ANSWER_TEXT = (
    "`the level's answer` counts the entries whose run ended in what the level "
    "says about the planned reaction: `hit`, `barrierless, product reached` or "
    "`no stable product`. A reaction that has no barrier, or no stable product, "
    "at this level is answered, not missed, even where the reference gives a "
    "barrier; every other stage is a chain failure. `no barrier` is not counted: "
    "the chain does not confirm the product there.")


def solution_set(document: dict) -> bool:
    """Whether the set is chemchi's solution-phase one: its entries name a
    solvent."""
    return any(entry.get("solvent") for entry in document.get("entries") or [])


def solvent_line(document: dict) -> str:
    """The header's solvent: the set's own, as ALPB, or TS-tools' none."""
    if solution_set(document):
        names = sorted({entry["solvent"] for entry in document["entries"]
                        if entry.get("solvent")})
        return "ALPB(" + ", ".join(names) + ")"
    return SOLVENT


def _revision(*paths) -> str:
    """A short git revision of the runner's checkout, for `paths` or HEAD."""
    command = ["git", "-C", str(Path(__file__).resolve().parents[3]), "log", "-1",
               "--format=%h"]
    if paths:
        command += ["--", *paths]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    return done.stdout.strip() or "unknown"


def read_store(path) -> tuple:
    """(the last header the store carries, every outcome line)."""
    header, outcomes = {}, []
    for line in listing_lines(path):
        if "header" in line and isinstance(line["header"], dict):
            header = {**header, **line["header"]}
        elif line.get("entry") or line.get("pair_key"):
            outcomes.append(line)
    return header, outcomes


def listing_lines(path) -> list:
    try:
        text = Path(path).read_text()
    except OSError:
        return []
    lines = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            lines.append(json.loads(line))
        except ValueError:
            continue
    return lines


def arm_of(outcome: dict) -> str:
    return outcome.get("arm") or "procedure"


def route_of(outcome: dict) -> str:
    """How a procedure run was given its set: the mapped reaction (`set`, the
    headline) or the product alone (`product`)."""
    return outcome.get("given") or "set"


# --------------------------------------------------------------------------
# Reading the store into the numbers the record prints
# --------------------------------------------------------------------------

def _rank(stage: str) -> int:
    return STAGE_ORDER.index(stage) if stage in STAGE_ORDER else -1


def _stage(outcome: dict) -> str:
    return outcome.get("verdict") or outcome.get("stage") or NOT_RUN


def reached(outcome: dict) -> str:
    """The furthest stage the scorer saw for a run before a wall-clock limit
    or a failed job overrode its verdict. A store line written before the
    scorer recorded it reads as its own stage."""
    return outcome.get("reached") or _stage(outcome)


def _outcome_key(outcome: dict) -> tuple:
    stage = _stage(outcome)
    return (_rank(reached(outcome)),
            _rank(stage) if stage in STAGE_ORDER else -1,
            0 if stage in STAGE_ORDER else 1)


def best_outcomes(outcomes: list, arm: str, given: str | None = None) -> dict:
    """Each entry's most advanced outcome in one arm's lines: ranked by the
    stage the run reached, then by the stage it ended in. A procedure run is
    counted only in the route it was given its set by: the headline's mapped
    reaction, or the given product."""
    best = {}
    for outcome in outcomes:
        if arm_of(outcome) != arm:
            continue
        if arm == "procedure" and route_of(outcome) != (given or "set"):
            continue
        entry = outcome.get("entry")
        if not entry:
            continue
        if entry not in best or _outcome_key(outcome) > _outcome_key(best[entry]):
            best[entry] = outcome
    return best


def by_entry(outcomes: list, arm: str, given: str | None = None) -> dict:
    """Each entry's best stage in one arm's lines."""
    return {entry: _stage(outcome)
            for entry, outcome in best_outcomes(outcomes, arm, given).items()}


def funnel_procedure(document: dict, outcomes: list,
                     given: str = "set") -> dict:
    """The procedure arm's funnel: in scope, built, a stable Target complex,
    a passing TS, the reference's products, hit. `a stable Target complex`
    counts the entries for which some EC's Target complex matched its set; a
    `barrierless, product reached` entry has no Target complex and is not a
    miss. `the reference's products` counts the hits and every entry whose
    passing TS reached the reference's product graph by another mechanism, so
    its gap to `hit` is the same products by another mechanism (#292).
    `the level's answer` counts the entries whose run ended in one of
    LEVELS_ANSWER, whatever the reference says, so the rest are the chain's
    failures (#297)."""
    in_scope = [entry for entry in document["entries"] if entry["scope"] == listing.IN_SCOPE]
    best = best_outcomes(outcomes, "procedure", given)
    counts = {"in scope": len(in_scope), "built": 0,
              "a stable Target complex": 0, "a passing TS": 0,
              "the reference's products": 0, "hit": 0, "the level's answer": 0}
    for entry in in_scope:
        outcome = best.get(entry["id"])
        if outcome is None:
            continue
        if _stage(outcome) in LEVELS_ANSWER:
            counts["the level's answer"] += 1
        stage = reached(outcome)
        if _rank(stage) < _rank("no stable product"):
            continue
        counts["built"] += 1
        if outcome.get("target") is True:
            counts["a stable Target complex"] += 1
        if _rank(stage) < _rank("endpoints failed"):
            continue
        counts["a passing TS"] += 1
        if stage == "hit" or (stage == "another reaction"
                              and outcome.get("product_graph_matches") is True):
            counts["the reference's products"] += 1
        if stage == "hit":
            counts["hit"] += 1
    return counts


def agent_lines(outcomes: list) -> dict:
    """Each reactant pair's agent line, keyed by pair."""
    found = {}
    for outcome in outcomes:
        if arm_of(outcome) == "agent" and outcome.get("pair_key"):
            found[outcome["pair_key"]] = outcome
    return found


def funnel_agent(document: dict, outcomes: list) -> dict:
    pairs = listing.pair_keys(document)
    lines = agent_lines(outcomes)
    counts = {"reactant pairs": len(pairs), "built": 0,
              "a planned reference reaction": 0, "a passing TS": 0, "hit": 0}
    for key in pairs:
        line = lines.get(key)
        if line is None:
            continue
        stage = line.get("verdict") or line.get("stage")
        if stage == "built failed":
            continue
        counts["built"] += 1
        if line.get("planned_matches"):
            counts["a planned reference reaction"] += 1
        if _rank(stage) < _rank("endpoints failed"):
            continue
        counts["a passing TS"] += 1
        if line.get("reached"):
            counts["hit"] += 1
    return counts


EXPLORATION_FUNNEL = ("Candidates", "coordinates", "grids",
                      "under the ceiling", "aligned", "TS guesses",
                      "gate passed", "distinct saddles", "verified",
                      "grid points computed", "grid points stopped",
                      "reference reached")


def _exploration_lines(outcomes: list) -> dict:
    """Each reactant pair's last exploration line."""
    found = {}
    for outcome in outcomes:
        if arm_of(outcome) != "exploration" or not outcome.get("pair_key"):
            continue
        found[outcome["pair_key"]] = outcome
    return found


def funnel_exploration(document: dict, outcomes: list) -> dict:
    """The exploration line's funnel, summed over the pairs: the Candidates,
    their coordinates and grids, the guesses under the barrier ceiling, the
    OptTS stages, the saddles, the grid points computed and stopped, and the
    references reached."""
    lines = _exploration_lines(outcomes)
    counts = {name: 0 for name in EXPLORATION_FUNNEL}
    for line in lines.values():
        funnel = line.get("funnel") or {}
        for name in EXPLORATION_FUNNEL:
            counts[name] += funnel.get(name) or 0
    return counts


def exploration_pairs(document: dict, outcomes: list) -> list:
    """One row per reactant pair: its in-scope entries, the references the
    table reached, its Candidates and its CPU seconds."""
    lines = _exploration_lines(outcomes)
    rows = []
    for key in listing.pair_keys(document):
        entries = [entry for entry in document["entries"]
                   if entry["scope"] == listing.IN_SCOPE
                   and entry["pair_key"] == key]
        line = lines.get(key) or {}
        found = {}
        for item in outcomes:
            if arm_of(item) != "exploration" or item.get("pair_key") != key:
                continue
            if item.get("entry"):
                found[item["entry"]] = item
        hits = sum(1 for item in found.values() if item.get("reached"))
        rows.append({"pair_key": key, "entries": len(entries), "hits": hits,
                     "candidates": (line.get("funnel") or {}).get("Candidates", 0),
                     "cpu_s": line.get("wall_s")})
    return rows


def _planned_text(planned) -> str:
    """A planned set as the record names it: `forms C–O · breaks O–H`."""
    if not planned or not planned.get("changes"):
        return "none"
    words = {"formed": "forms", "broken": "breaks"}
    parts = []
    for change in planned["changes"]:
        first, second = change["atoms"]
        parts.append(f"{words.get(change['kind'], change['kind'])} "
                     f"{first['element']}\u2013{second['element']}")
    return " \u00b7 ".join(parts)


def planned_table(outcomes: list) -> list:
    """Each reactant pair's planned set, its source and the reference
    reactions it matches."""
    rows = []
    for key, line in agent_lines(outcomes).items():
        planned = line.get("planned")
        rows.append({"pair_key": key,
                     "planned": _planned_text(planned),
                     "source": (planned or {}).get("source"),
                     "planned_matches": line.get("planned_matches"),
                     "reason": line.get("planned_reason")})
    return rows


def stages(document: dict, outcomes: list, arm: str,
           given: str = "set") -> dict:
    """Every stage of #260, counted so all 86 entries are accounted for,
    with a wall-clock limit and a failed job as rows of their own. A
    procedure run is counted only in the route it was given its set by. A
    one-molecule entry is not applicable to the procedure arms, which need
    two partners (#394)."""
    counts = {name: 0 for name in (OUT_OF_SCOPE, NOT_APPLICABLE, NOT_RUN,
                                   *STAGE_ORDER, LIMIT, JOB_FAILED)}
    if arm == "procedure":
        best = best_outcomes(outcomes, "procedure", given)
        for entry in document["entries"]:
            if entry["scope"] != listing.IN_SCOPE:
                counts[OUT_OF_SCOPE] += 1
                continue
            if len(entry.get("smiles") or []) < 2:
                counts[NOT_APPLICABLE] += 1
                continue
            outcome = best.get(entry["id"])
            stage = _stage(outcome) if outcome is not None else NOT_RUN
            counts[stage if stage in counts else NOT_RUN] += 1
    else:
        lines = agent_lines(outcomes)
        for key in listing.pair_keys(document):
            line = lines.get(key)
            stage = _stage(line) if line is not None else NOT_RUN
            counts[stage if stage in counts else NOT_RUN] += 1
    return counts


def pair_table(document: dict, outcomes: list) -> list:
    """One row per reactant pair: entries, runs and hits of the procedure arm."""
    best = by_entry(outcomes, "procedure")
    rows = []
    for key in listing.pair_keys(document):
        entries = [entry for entry in document["entries"]
                   if entry["scope"] == listing.IN_SCOPE and entry["pair_key"] == key]
        runs = {(line.get("cgr"), line.get("tree"))
                for line in outcomes
                if arm_of(line) == "procedure" and line.get("pair_key") == key
                and route_of(line) == "set"}
        hits = sum(1 for entry in entries if best.get(entry["id"]) == "hit")
        rows.append({"pair_key": key, "entries": len(entries), "runs": len(runs),
                     "hits": hits})
    return rows


def signature(entry: dict) -> str:
    partner = {atom["map"]: atom["partner"] for atom in entry["atoms"]}
    element = {atom["map"]: atom["element"] for atom in entry["atoms"]}
    formed = [bond["atoms"] for bond in entry["bonds"] if bond["state"] == "formed"]
    broken = [bond["atoms"] for bond in entry["bonds"] if bond["state"] == "broken"]

    def between(pair):
        return partner[pair[0]] != partner[pair[1]]

    hydrogen = any(element[atom] == "H" for pair in formed + broken for atom in pair)
    return (f"{sum(1 for pair in formed if between(pair))} formed between the partners, "
            f"{sum(1 for pair in formed if not between(pair))} formed within them, "
            f"{sum(1 for pair in broken if between(pair))} broken between, "
            f"{sum(1 for pair in broken if not between(pair))} broken within; "
            f"hydrogen {'moves' if hydrogen else 'does not move'}")


def signature_table(document: dict, outcomes: list) -> list:
    best = by_entry(outcomes, "procedure")
    rows = {}
    for entry in document["entries"]:
        key = signature(entry)
        row = rows.setdefault(key, {"signature": key, "entries": 0, "hits": 0})
        row["entries"] += 1
        if best.get(entry["id"]) == "hit":
            row["hits"] += 1
    return [rows[key] for key in sorted(rows)]


def run_table(outcomes: list) -> list:
    """Per run: its route, its wall time, its verdict, and the entry a hit
    was scored for."""
    runs = {}
    for line in outcomes:
        if arm_of(line) != "procedure":
            continue
        key = (line.get("pair_key"), line.get("cgr"), route_of(line),
               line.get("tree"))
        row = runs.setdefault(key, {"pair_key": line.get("pair_key"),
                                   "cgr": line.get("cgr"),
                                   "given": route_of(line),
                                   "option": line.get("option"),
                                   "reacting_pair": list(line.get("reacting_pair") or []),
                                   "wall_s": line.get("wall_s"),
                                   "verdict": line.get("verdict") or line.get("stage"),
                                   "hit": None})
        if line.get("verdict") == "hit":
            row["hit"] = {"entry": line.get("entry"), "ts": line.get("ts")}
        if row["wall_s"] is None and line.get("wall_s") is not None:
            row["wall_s"] = line.get("wall_s")
    return list(runs.values())


def another_reaction_table(outcomes: list) -> list:
    rows = []
    for line in outcomes:
        if (line.get("verdict") or line.get("stage")) != "another reaction":
            continue
        for change in line.get("other_changes") or []:
            rows.append({"entry": line.get("entry"), "pair_key": line.get("pair_key"),
                         "reacting_pair": list(line.get("reacting_pair") or []),
                         "sibling": line.get("sibling"),
                         "same_products": line.get("product_graph_matches") is True,
                         "ts": change.get("ts"),
                         "formed": change.get("formed") or [],
                         "broken": change.get("broken") or []})
    return rows


def questions_table(outcomes: list) -> list:
    """Each agent run's questions, ending and reached count."""
    rows = []
    for line in outcomes:
        if arm_of(line) != "agent" or not line.get("pair_key"):
            continue
        rows.append({"pair_key": line.get("pair_key"),
                     "questions": len(line.get("questions") or []),
                     "end": line.get("end") or "not recorded",
                     "reached": len(line.get("reached") or []),
                     "of": line.get("of")})
    return rows


def gap_table(document: dict, outcomes: list) -> tuple:
    """The arms' gap per reactant pair, when both arms are in the store."""
    procedure = by_entry(outcomes, "procedure")
    agent = agent_lines(outcomes)
    if not by_entry(outcomes, "procedure") or not agent:
        return [], (f"the {('agent' if not agent else 'procedure')} arm was not run, "
                    "so there is no gap to show")
    rows = []
    for key in listing.pair_keys(document):
        entries = [entry for entry in document["entries"]
                   if entry["scope"] == listing.IN_SCOPE and entry["pair_key"] == key]
        hits = sum(1 for entry in entries if procedure.get(entry["id"]) == "hit")
        reached = len((agent.get(key) or {}).get("reached") or [])
        rows.append({"pair_key": key, "procedure_hits": hits, "agent_reached": reached})
    return rows, None


EARLIER = "records"

# The header's `line` row, on a line run with `--development`: a set whose
# results were looked at before the run is a development set from then on.
DEVELOPMENT = ("a development line: the set's results were looked at before this "
               "run, so it is not a held-out measurement")
MISSING = "\u2014"


def commit_time(revision: str):
    """A revision's commit time, or None for one git does not know."""
    try:
        done = subprocess.run(
            ["git", "-C", str(Path(__file__).resolve().parents[3]), "log", "-1",
             "--format=%ct", revision],
            capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = done.stdout.strip()
    return int(text) if done.returncode == 0 and text.isdigit() else None


def earlier_records(out) -> list:
    """Each record under `out/records/`, newest first by its header's date,
    then by its revision's commit time; a revision git does not know goes
    last within its date, in folder-name order."""
    found = []
    folder = Path(out) / EARLIER
    try:
        children = sorted(folder.iterdir())
    except OSError:
        return []
    for child in children:
        if not child.is_dir():
            continue
        try:
            document = json.loads((child / "record.json").read_text())
        except (OSError, ValueError):
            continue
        header = document.get("header") or {}
        found.append({"folder": child.name, "record": document,
                      "date": header.get("date") or "",
                      "revision": header.get("chemchi revision") or child.name})
    for item in found:
        item["commit_time"] = commit_time(item["revision"])
    by_date = {}
    for item in found:
        known, unknown = by_date.setdefault(item["date"], ([], []))
        (unknown if item["commit_time"] is None else known).append(item)
    ordered = []
    for date in sorted(by_date, reverse=True):
        known, unknown = by_date[date]
        ordered += sorted(known, key=lambda item: (-item["commit_time"],
                                                   item["folder"]))
        ordered += sorted(unknown, key=lambda item: item["folder"])
    return ordered


def earlier_rows(record: dict) -> list:
    """Every funnel row and stage the record has, in its own order."""
    rows = list(record["arms"]["procedure"]["funnel"])
    rows += [name for name in record["arms"]["procedure"]["stages"]
             if name not in rows]
    rows += [name for name in (record.get("exploration") or {}).get("funnel") or {}
             if name not in rows]
    return rows


def earlier_table(record: dict, earlier: list) -> tuple:
    """The "Earlier records" table: this record's funnel and stages beside
    each record under `records/`, a row a record lacks shown as an em dash."""
    columns = [("this record", record)] + [(item["folder"], item["record"])
                                           for item in earlier]
    rows = earlier_rows(record)
    for _name, old in columns[1:]:
        for row in earlier_rows(old):
            if row not in rows:
                rows.append(row)

    def value(document, row):
        arms = document.get("arms") or {}
        procedure = arms.get("procedure") or {}
        for table in (procedure.get("funnel") or {}, procedure.get("stages") or {},
                      (document.get("exploration") or {}).get("funnel") or {}):
            if row in table:
                return table[row]
        return MISSING

    return (["row"] + [name for name, _document in columns],
            [[row] + [value(document, row) for _name, document in columns]
             for row in rows])


def header(document: dict, facts: dict) -> dict:
    return {
        "date": facts.get("date") or time.strftime("%Y-%m-%d"),
        "chemchi revision": facts.get("chemchi_revision") or _revision(),
        "explore.md revision": facts.get("explore_revision") or _revision(
            "src/chemchi/skill/explore.md"),
        "the set's commit": (document.get("source") or {}).get("commit", "unknown"),
        "ORCA": facts.get("orca") or NOT_RUN,
        "xtb": facts.get("xtb") or NOT_RUN,
        "CREST": facts.get("crest") or NOT_RUN,
        "driver and model": facts.get("driver") or NOT_RUN,
        "cores": facts.get("cores") if facts.get("cores") is not None else NOT_RUN,
        "wall-clock limit per run": (facts.get("limit_hours")
                                     if facts.get("limit_hours") is not None else NOT_RUN),
        "solvent": solvent_line(document),
    } | ({"line": facts["line"]} if facts.get("line") else {})


def build(document: dict, outcomes: list, facts: dict | None = None) -> dict:
    """The record as one JSON document, and the same rendered as Markdown."""
    facts = facts or {}
    out_of_scope = [{"entry": entry["id"], "reason": entry.get("reason")}
                    for entry in document["entries"]
                    if entry["scope"] != listing.IN_SCOPE]
    not_applicable = [{"entry": entry["id"], "reason": NOT_APPLICABLE_REASON}
                      for entry in document["entries"]
                      if entry["scope"] == listing.IN_SCOPE
                      and len(entry.get("smiles") or []) < 2]
    gaps, gap_note = gap_table(document, outcomes)
    return {
        "header": header(document, facts),
        "arms": {
            "procedure": {"label": "the set route: the mapped reaction "
                                   "(`propose --mapped`)",
                          "funnel": funnel_procedure(document, outcomes),
                          "stages": stages(document, outcomes, "procedure")},
            "agent": {"funnel": funnel_agent(document, outcomes),
                      "stages": stages(document, outcomes, "agent"),
                      "planned": planned_table(outcomes)},
        },
        "exploration": {
            "label": "the exploration line: `propose --enumerate` and "
                     "`chemchi explore`, no Search region, bounds 2/2/5, "
                     "ceiling 1000 kJ/mol and each Candidate's grids from its Aligned ECs",
            "funnel": funnel_exploration(document, outcomes),
            "pairs": exploration_pairs(document, outcomes),
        },
        "given_product": {
            "label": "the given-product route: `propose --product` with the "
                     "unmapped reference product, option 1",
            "funnel": funnel_procedure(document, outcomes, "product"),
            "stages": stages(document, outcomes, "procedure", "product"),
        },
        "out_of_scope": out_of_scope,
        "not_applicable": not_applicable,
        "pairs": pair_table(document, outcomes),
        "signatures": signature_table(document, outcomes),
        "runs": run_table(outcomes),
        "questions": questions_table(outcomes),
        "another_reaction": another_reaction_table(outcomes),
        "gap": gaps,
        "gap_note": gap_note,
        "terms": SOLUTION_TERMS if solution_set(document) else TERMS,
        "licence": ("outcomes, stages, counts, bond-change signatures and wall times "
                    "only: no energy, geometry, frequency or ORCA output text"),
    }


# --------------------------------------------------------------------------
# Markdown
# --------------------------------------------------------------------------

def _table(headers: list, rows: list) -> str:
    lines = ["| " + " | ".join(headers) + " |",
             "| " + " | ".join("---" for _ in headers) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(str(cell) for cell in row) + " |")
    return "\n".join(lines)


def _wall(value) -> str:
    if value is None:
        return "not recorded"
    return f"{round(float(value), 1):.1f} s"


def render(document: dict, record: dict, earlier=None) -> str:  # noqa: C901, PLR0912, PLR0915
    lines = ["# The benchmark record", ""]
    for name, value in record["header"].items():
        lines.append(f"- {name}: {value}")
    lines += ["", "## The procedure arm", "",
              record["arms"]["procedure"].get("label", ""), ""]
    funnel = record["arms"]["procedure"]["funnel"]
    lines.append("| funnel | count |")
    lines.append("| --- | --- |")
    for name, value in funnel.items():
        lines.append(f"| {name} | {value} |")
    lines += ["", LEVELS_ANSWER_TEXT, "", "### Stages", ""]
    lines.append(_table(["stage", "entries"],
                        [[name, count] for name, count in
                         record["arms"]["procedure"]["stages"].items()]))
    if record["out_of_scope"]:
        lines += ["", "The entries out of scope:", ""]
        lines.append(_table(["entry", "reason"],
                            [[row["entry"], row["reason"]]
                             for row in record["out_of_scope"]]))
    else:
        lines += ["", "No entry is out of scope."]
    if record.get("not_applicable"):
        lines += ["", "The one-molecule entries, not applicable to the procedure "
                  "and given-product arms:", ""]
        lines.append(_table(["entry", "reason"],
                            [[row["entry"], row["reason"]]
                             for row in record["not_applicable"]]))
    lines += ["", "## The exploration line", "",
              record["exploration"]["label"], ""]
    lines.append("| funnel | count |")
    lines.append("| --- | --- |")
    for name, value in record["exploration"]["funnel"].items():
        lines.append(f"| {name} | {value} |")
    lines += ["", "### Exploration, per reactant pair", ""]
    if record["exploration"]["pairs"]:
        lines.append(_table(
            ["reactant pair", "entries", "references reached", "Candidates",
             "CPU time"],
            [[row["pair_key"], row["entries"], row["hits"], row["candidates"],
              _wall(row["cpu_s"])] for row in record["exploration"]["pairs"]]))
    else:
        lines.append("none: the exploration line was not run.")
    lines += ["", "## The procedure arm, given the product", "",
              record["given_product"]["label"], ""]
    lines.append("| funnel | count |")
    lines.append("| --- | --- |")
    for name, value in record["given_product"]["funnel"].items():
        lines.append(f"| {name} | {value} |")
    lines += ["", "### Stages, given the product", ""]
    lines.append(_table(["stage", "entries"],
                        [[name, count] for name, count in
                         record["given_product"]["stages"].items()]))
    lines += ["", "## The agent arm", ""]
    lines.append("| funnel | count |")
    lines.append("| --- | --- |")
    for name, value in record["arms"]["agent"]["funnel"].items():
        lines.append(f"| {name} | {value} |")
    lines += ["", "### Stages, per reactant pair", ""]
    lines.append(_table(["stage", "reactant pairs"],
                        [[name, count] for name, count in
                         record["arms"]["agent"]["stages"].items()]))
    lines += ["", "### The planned sets", ""]
    if record["arms"]["agent"]["planned"]:
        lines.append(_table(
            ["reactant pair", "planned set", "source", "planned matches"],
            [[row["pair_key"],
              row["planned"] + (f": {row['reason']}" if row["reason"]
                                and row["planned"] == "none" else ""),
              row.get("source") or "none",
              ", ".join(row["planned_matches"] or []) or "none"]
             for row in record["arms"]["agent"]["planned"]]))
    else:
        lines.append("none: the agent arm was not run.")
    lines += ["", "## By reactant pair", ""]
    lines.append(_table(["reactant pair", "entries", "runs", "hits"],
                        [[row["pair_key"], row["entries"], row["runs"], row["hits"]]
                         for row in record["pairs"]]))
    lines += ["", "## By bond-change signature", ""]
    lines.append(_table(["bond changes", "entries", "hits"],
                        [[row["signature"], row["entries"], row["hits"]]
                         for row in record["signatures"]]))
    lines += ["", "## Per run", ""]
    rows = []
    for run in record["runs"]:
        hit = run["hit"]
        rows.append([run["pair_key"], run.get("cgr") or "", run.get("given") or "set",
                     " ".join(str(atom) for atom in run["reacting_pair"]),
                     _wall(run["wall_s"]), run["verdict"],
                     f"{hit['entry']} at {hit['ts']}" if hit else "none"])
    lines.append(_table(["reactant pair", "run", "given", "reacting pair", "wall time",
                         "verdict", "hit"], rows))
    lines += ["", "## The agent arm's questions", ""]
    if record["questions"]:
        lines.append(_table(["reactant pair", "questions", "ending", "reached"],
                            [[row["pair_key"], row["questions"], row["end"],
                              f"{row['reached']} of {row['of']}"]
                             for row in record["questions"]]))
    else:
        lines.append("none: the agent arm was not run.")
    lines += ["", "## Another reaction", ""]
    if record["another_reaction"]:
        lines.append(_table(
            ["entry", "reactant pair", "sibling", "same products", "TS", "formed",
             "broken"],
            [[row["entry"], row["pair_key"], row.get("sibling") or "none",
              "yes" if row.get("same_products") else "no", row["ts"],
              ", ".join(f"{a}-{b}" for a, b in row["formed"]) or "none",
              ", ".join(f"{a}-{b}" for a, b in row["broken"]) or "none"]
             for row in record["another_reaction"]]))
    else:
        lines.append("none: no passing TS led to another reaction.")
    lines += ["", "## The gap between the arms", ""]
    if record["gap"]:
        lines.append(_table(["reactant pair", "procedure hits", "agent reached"],
                            [[row["pair_key"], row["procedure_hits"],
                              row["agent_reached"]] for row in record["gap"]]))
    else:
        lines.append(record["gap_note"])
    lines += ["", "## Earlier records", ""]
    headers, rows = earlier_table(record, earlier or [])
    lines.append(_table(headers, rows))
    lines += ["", "## Terms", "", record["terms"], "",
              "The record holds " + record["licence"] + ".", ""]
    return "\n".join(lines)


def write(document: dict, outcomes: list, facts: dict, out: Path) -> tuple:
    """Write the record and its JSON. The record it is about to replace keeps
    its own folder under `records/` when its revision differs from the new
    one's, unless that folder already exists."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    record = build(document, outcomes, facts)
    revision = record["header"]["chemchi revision"]
    markdown, data = out / "record.md", out / "record.json"
    if data.is_file():
        try:
            old = json.loads(data.read_text())
        except ValueError:
            old = None
        old_revision = ((old or {}).get("header") or {}).get("chemchi revision")
        if old_revision and old_revision != revision:
            folder = out / EARLIER / old_revision
            if not folder.exists():
                folder.mkdir(parents=True)
                data.replace(folder / "record.json")
                if markdown.is_file():
                    markdown.replace(folder / "record.md")
    markdown.write_text(render(document, record, earlier_records(out)))
    data.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    return markdown, data
