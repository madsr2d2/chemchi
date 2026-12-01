"""The agent arm: one run per reactant pair, the installed skill doing the
work, and the scripted person who takes the recommended option.

The driver gets one prompt naming the two partners by SMILES and asking for
the reaction between them to be explored; it is told neither the reacting
pair nor the product, and nothing says this is a benchmark. A turn that ends
on a question gets the recommended answer ("yes"), in the same session, and
each question and answer is kept for the record. The run ends when a turn
ends on no question, at the wall-clock limit, or after 40 answered
questions.

The reaction folder the agent wrote is scored with #260's scorer against
every in-scope entry of the pair: the outcome says which reference reactions
were reached, and how many. A tree with no reaction folder in `explore.md`'s
layout is `built failed`, with the reason "no reaction folder".

The step document's schema is the package's own (`chemchi.core.pot_shared`,
reached through this checkout's `src` as the arm's chain is), so the arm reads
the step document this checkout writes. Nothing here starts a real ORCA, xtb
or CREST: the binaries are the ones the person named, and the
driver is whatever the person's PATH provides.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from chemchi.core.pot_shared import STEP_SCHEMA

from . import cgr, listing, scorer, store

MAX_QUESTIONS = 40
QUESTION_CHARS = 300
NO_FOLDER = "no reaction folder"
SET_SCHEMA = 2


def prompt(smiles_a: str, smiles_b: str) -> str:
    """The driver's one message: the two partners, and the reaction to
    explore. It names no start, no product, and no benchmark."""
    return (f"Find the reaction between these two partners: {smiles_a} and "
            f"{smiles_b}. Explore it with the installed chemchi skill.")


def reaction_folder(tree):
    """The reaction folder `explore.md` has the agent write: a directory
    under the tree that holds `partners/`, or None when there is none."""
    tree = Path(tree)
    if not tree.is_dir():
        return None
    for child in sorted(tree.iterdir()):
        if child.is_dir() and (child / "partners").is_dir():
            return child
    return None


def env_for(arm, tree, binaries: dict, driver: str) -> dict:
    """The driver's environment: the arm's scratch home, XDG directories and
    own `chemchi`, and the binaries the person named."""
    env = arm.root_env(Path(tree), driver)
    env["CHEMCHI_ORCA"] = binaries["ORCA"]
    env["CHEMCHI_XTB"] = binaries["xtb"]
    env["CHEMCHI_CREST"] = binaries["CREST"]
    env["XTBEXE"] = binaries["xtb"]
    return env


def converse(arm, tree, entry, binaries, driver, model, limit_seconds, api,  # noqa: PLR0913
             log=print):
    """One pair's conversation: (questions, ending). A turn that ends on a
    question gets the recommended answer in the same session."""
    import subprocess

    env = env_for(arm, tree, binaries, driver)
    deadline = time.time() + limit_seconds
    message = prompt(entry["smiles"][0], entry["smiles"][1])
    session, questions, ending = None, [], "no question"
    while True:
        left = int(deadline - time.time())
        if left <= 0:
            ending = "limit"
            break
        try:
            done = subprocess.run(api["command"](driver, model, session, message),
                                  cwd=Path(tree), env=env, capture_output=True,
                                  text=True, timeout=max(1, left))
        except subprocess.TimeoutExpired:
            ending = "limit"
            break
        except OSError as exc:
            ending = f"the driver could not start: {exc}"
            break
        text = done.stdout or ""
        if not text.strip():
            ending = "no events"
            break
        session = session or api["session"](text, driver)
        if not api["asks"](driver, text):
            ending = "no question"
            break
        texts = api["texts"](driver, text)
        question = (texts[-1] if texts else "").strip()[-QUESTION_CHARS:]
        questions.append({"question": question, "answer": api["answer"]})
        if len(questions) >= MAX_QUESTIONS:
            ending = f"{MAX_QUESTIONS} questions"
            break
        message = api["answer"]
    return questions, ending


def exploration_results(arm, folder, entries: list):
    """Score a folder the exploration command made: each entry is a hit when
    the table's observed reactions hold its reference CGR. None when the
    folder holds no readable `step.json`."""
    from chemchi.core import graph as core, pot_records

    try:
        candidates = pot_records.read_candidates(Path(folder))
    except (OSError, ValueError):
        return None

    try:
        records = scorer.route_records(folder, candidates)
    except Exception:  # a tree that cannot answer reached nothing
        records = []

    def convert(graph):
        edges = [(i, j, label) for i, row in graph.edges.items()
                 for j, label in row.items()]
        return core.graph(graph.labels, edges)

    results = []
    for entry in entries:
        reference = convert(cgr.reference(entry))
        hit = any(core.mapping(record["reaction"]["graph"], reference) is not None
                  for record in records)
        results.append({"entry": entry["id"], "pair_key": entry["pair_key"],
                        "verdict": "hit" if hit else "miss",
                        "stage": "hit" if hit else "miss", "ts": None,
                        "reacting_pair": None, "product_graph_matches": None,
                        "other_changes": [], "reason": None, "job": None,
                        "sibling": None, "target": None, "resumed": False,
                        "reached": "hit" if hit else "miss"})
    return results


def score_folder(arm, folder, entries: list) -> dict:
    """Every reference reaction of the pair, scored from the folder: the
    reached entries, the best stage, the pair the agent chose, and the set
    the agent planned and the entries it matches."""
    made = exploration_results(arm, folder, entries)
    if made is not None:
        reached = [result["entry"] for result in made if result["verdict"] == "hit"]
        best = max(made, key=lambda result: scorer.rank(result["stage"]))
        return {"verdict": best["stage"], "stage": best["stage"],
                "reached": reached, "of": len(entries), "reacting_pair": None,
                "ts": None, "reason": None, "planned": None,
                "planned_matches": None, "planned_reason": None}
    reader = scorer.Reader(arm, folder)
    results = [scorer.score_entry(entry, reader, folder) for entry in entries]
    reached = [result["entry"] for result in results if result["verdict"] == "hit"]
    best = max(results, key=lambda result: scorer.rank(result["stage"]))
    pair = next((result["reacting_pair"] for result in results
                 if result.get("reacting_pair")), None)
    document, reason = set_of(folder)
    if document is None:
        planned, matches = None, None
    else:
        found = planned_of(document, entries)
        planned = {"changes": found["changes"], "source": found["source"]}
        matches = found["matches"]
    return {"verdict": best["stage"], "stage": best["stage"], "reached": reached,
            "of": len(entries), "reacting_pair": pair, "ts": best.get("ts"),
            "reason": best.get("reason"), "planned": planned,
            "planned_matches": matches, "planned_reason": reason}


def set_of(folder):
    """(the set the agent's `propose` wrote, or None; why it cannot be read,
    or None): the one Candidate of the folder's `step.json`, as a set. A
    folder with no `step.json` gives `(None, None)`; one whose document is not
    a schema-1 step holding one Candidate gives `(None, the reason)`, as the
    package's reader refuses it."""
    path = Path(folder) / "step.json"
    try:
        document = json.loads(path.read_text())
    except OSError:
        return None, None
    except ValueError as exc:
        return None, f"step.json is not JSON ({exc})"
    if not isinstance(document, dict):
        return None, "step.json is not a JSON document"
    if document.get("schema") != STEP_SCHEMA:
        return None, (f"step schema {document.get('schema')!r} is unknown: "
                      f"this arm reads schema {STEP_SCHEMA}")
    section = document.get("candidates") or {}
    ranked = section.get("ranked") or []
    if len(ranked) != 1:
        return None, f"step.json holds {len(ranked)} Candidates, not one set"
    return {"schema": SET_SCHEMA, "partners": document.get("partners") or [],
            "changes": ranked[0]["changes"],
            "source": section.get("source")}, None


def planned_of(document: dict, entries: list) -> dict:
    """The set as the record names it -- each change's kind and its two
    atoms' elements and partner labels, and the source kind -- with the
    in-scope entries of the pair whose reference CGR the set plans, built
    with the benchmark's own `cgr.py` over the partners' graphs."""
    from . import cgr

    elements = {item["label"]: item["elements"] for item in document["partners"]}
    changes = [{"kind": change["kind"],
                "atoms": [{"element": elements[atom[0]][atom[1]],
                           "partner": atom[0]}
                          for atom in change["atoms"]]}
               for change in document["changes"]]
    position, labels = {}, []
    for item in document["partners"]:
        for index, element in enumerate(item["elements"]):
            position[(item["label"], index)] = len(labels)
            labels.append(element)
    before = [tuple(sorted((position[(item["label"], first)],
                            position[(item["label"], second)])))
              for item in document["partners"] for first, second in item["bonds"]]
    after = set(before)
    for change in document["changes"]:
        pair = tuple(sorted(position[(atom[0], atom[1])]
                            for atom in change["atoms"]))
        if change["kind"] == "formed":
            after.add(pair)
        else:
            after.discard(pair)
    plan = cgr.cgr(labels, before, sorted(after))
    matches = [entry["id"] for entry in entries
               if entry["scope"] == listing.IN_SCOPE
               and cgr.isomorphic(plan, cgr.reference(entry))]
    return {"changes": changes,
            "source": (document.get("source") or {}).get("kind"),
            "matches": matches}


def running_jobs(arm, tree, env: dict) -> list:
    """Every job under `tree` that is still running: the agent starts jobs the
    runner never saw, so its tree is read for them."""
    tree = Path(tree)
    reader = scorer.Reader(arm, tree)
    found = []
    for name in ("job.inp", "job.toml", "job.xtb"):
        for path in sorted(tree.rglob(name)):
            job = str(path.parent.relative_to(tree))
            if job in (".", "") or job in found:
                continue
            document = reader.json("show", job, "--json")
            status = ((document or {}).get("job") or {}).get("status")
            if status in ("running", "queued"):
                found.append(job)
    return found


def stop_jobs(arm, tree, env: dict, log=print) -> list:
    """Stop every ORCA, xtb or CREST job the agent left running under its
    tree, so none outlives the pair's turn."""
    stopped = []
    for job in running_jobs(arm, tree, env):
        done = scorer.Reader(arm, tree).command("stop", job, "--grace", "2")
        if done.returncode == 0:
            stopped.append(job)
    if stopped:
        log(f"#   stopped {', '.join(stopped)}")
    return stopped


def finished_pairs(lines: list, pair_key: str, tree) -> bool:
    wanted = str(Path(tree))
    return any((line.get("arm") or "") == "agent"
               and line.get("pair_key") == pair_key
               and str(Path(str(line.get("tree", "")))) == wanted for line in lines)


def run_all(arm, root, document: dict, binaries: dict, cores: int,  # noqa: PLR0913
            limit_seconds: float, outcomes, pairs=None, driver="opencode",
            model="deepseek/deepseek-flash", api=None, facts=None, log=print,
            created=None) -> list:
    """One run per reactant pair, stored as it lands. Returns the outcomes."""
    root = Path(root)
    (root / "pairs").mkdir(parents=True, exist_ok=True)
    keys = [key for key in listing.pair_keys(document)
            if not pairs or key in set(pairs)]
    by_pair = {}
    for entry in document["entries"]:
        if entry["scope"] == listing.IN_SCOPE:
            by_pair.setdefault(entry["pair_key"], []).append(entry)
    lines = store.read(outcomes)
    if facts is not None:
        _append_header(outcomes, facts)
    results = []
    for number, key in enumerate([k for k in listing.pair_keys(document)], 1):
        if key not in keys:
            continue
        tree = root / "pairs" / f"pair-{number}"
        entries = by_pair[key]
        if finished_pairs(lines, key, tree):
            log(f"# pair {number}: finished, not scored again")
            continue
        tree.mkdir(parents=True, exist_ok=True)
        if created is not None:
            created.append(tree)
        log(f"# pair {number}: {' + '.join(entries[0]['smiles'])}")
        started = time.time()
        env = env_for(arm, tree, binaries, driver)
        try:
            questions, ending = converse(arm, tree, entries[0], binaries, driver,
                                         model, limit_seconds, api)
        finally:
            # The agent's own jobs stop when its turn ends, before the tree
            # is read or the next pair starts.
            stop_jobs(arm, tree, env, log)
        wall_s = round(time.time() - started, 1)
        folder = reaction_folder(tree)
        if folder is None:
            result = {"verdict": "built failed", "stage": "built failed",
                      "reached": [], "of": len(entries), "reacting_pair": None,
                      "ts": None, "reason": NO_FOLDER, "planned": None,
                      "planned_matches": None, "planned_reason": None}
        else:
            result = score_folder(arm, folder, entries)
        result.update({"arm": "agent", "pair_key": key, "entry": None,
                       "questions": questions, "end": ending, "wall_s": wall_s})
        store.append(outcomes, result, tree)
        lines.append({**result, "tree": str(tree)})
        results.append(result)
        log(f"# pair {number} · {key}: {result['verdict']} · "
            f"{len(result['reached'])} of {result['of']} reached · "
            f"{len(questions)} question(s), {ending} · {wall_s} s")
    return results


def _append_header(outcomes, header: dict) -> None:
    import json

    path = Path(outcomes)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        handle.write(json.dumps({"header": header}, sort_keys=True) + "\n")
