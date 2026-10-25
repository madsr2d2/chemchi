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
were reached, and how many. A tree with no reaction folder in `reaction.md`'s
layout is `built failed`, with the reason "no reaction folder".

Standard library only, like the rest of the runner. Nothing here starts a
real ORCA, xtb or CREST: the binaries are the ones the person named, and the
driver is whatever the person's PATH provides.
"""
from __future__ import annotations

import time
from pathlib import Path

from . import listing, scorer, store

MAX_QUESTIONS = 40
QUESTION_CHARS = 300
NO_FOLDER = "no reaction folder"


def prompt(smiles_a: str, smiles_b: str) -> str:
    """The driver's one message: the two partners, and the reaction to
    explore. It names no reacting pair, no product, and no benchmark."""
    return (f"Find the reaction between these two partners: {smiles_a} and "
            f"{smiles_b}. Explore it with the installed orcamon skill.")


def reaction_folder(tree):
    """The reaction folder `reaction.md` has the agent write: a directory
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
    own `orcamon`, and the binaries the person named."""
    env = arm.root_env(Path(tree), driver)
    env["ORCAMON_ORCA"] = binaries["ORCA"]
    env["ORCAMON_XTB"] = binaries["xtb"]
    env["ORCAMON_CREST"] = binaries["CREST"]
    env["XTBEXE"] = binaries["xtb"]
    return env


def converse(arm, tree, entry, binaries, driver, model, limit_seconds, api,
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


def score_folder(arm, folder, entries: list) -> dict:
    """Every reference reaction of the pair, scored from the folder: the
    reached entries, the best stage, and the pair the agent chose."""
    reader = scorer.Reader(arm, folder)
    results = [scorer.score_entry(entry, reader, folder) for entry in entries]
    reached = [result["entry"] for result in results if result["verdict"] == "hit"]
    best = max(results, key=lambda result: scorer.rank(result["stage"]))
    pair = next((result["reacting_pair"] for result in results
                 if result.get("reacting_pair")), None)
    return {"verdict": best["stage"], "stage": best["stage"], "reached": reached,
            "of": len(entries), "reacting_pair": pair, "ts": best.get("ts"),
            "reason": best.get("reason")}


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


def run_all(arm, root, document: dict, binaries: dict, cores: int,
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
                      "ts": None, "reason": NO_FOLDER}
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
