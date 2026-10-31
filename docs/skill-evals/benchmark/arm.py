"""The procedure arm: the benchmark's own wiring around the reaction chain.

The chain itself -- its plan, its step machine and the rules each step
decides by -- is `orcamon.core.chain`, which the arm imports. What stays here
is what only the benchmark needs: the TS-tools entry lists, scoring, records,
the agent arm and the stand-in binaries, and the arm's own wiring around them.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from . import cgr, listing

from orcamon.core.chain import (  # noqa: F401 -- re-exported as procedure.<name>
    CHILDREN, SEARCH_REWAITS, ArmError, Children, Draft, Drafts, Plan, View,
    _draft_of, _failure_text, _finish_run, _line_failure, _run_once,
    _search_waited, _topology_retry, bond_limit, bond_pairs, claim_tree, clean,
    covalent_sum, crest_line, duplicate, execute, gate, geom_lines, graph_of,
    keywords, opt_geom, pal_keyword, pal_value, parse_xyz, passing_ts,
    physical_cores, render_plan, render_plan_full, reset_children, restore_unheld,
    run_env, run_key, set_elements, source_of, status, stop_children,
    stop_started, tree_key, ts_geom, write_run_json,
)





LIMIT_HOURS = 12.0


class MissingBinaries(Exception):
    """The procedure arm cannot start: a binary the person names is absent."""


def resolve_binaries(flags: dict, environ) -> dict:
    """The ORCA, xtb and CREST the person names, by flag or by their own
    variables: nothing falls back to PATH, and nothing is fetched."""
    found, missing = {}, []
    for label, flag, variable in (("ORCA", flags.get("orca"), "ORCAMON_ORCA"),
                                  ("xtb", flags.get("xtb"), "ORCAMON_XTB"),
                                  ("CREST", flags.get("crest"), "ORCAMON_CREST")):
        value = flag or environ.get(variable)
        if not value:
            missing.append(f"{label} (--{label.lower()} or ${variable})")
        elif not Path(value).is_file():
            missing.append(f"{label} ({value} is not a file)")
        else:
            found[label] = str(Path(value).resolve())
    if missing:
        raise MissingBinaries("the procedure arm needs the binaries the person "
                              "names: " + ", ".join(missing))
    return found


def binary_version(path: str, pattern: str) -> str:
    """A program's own version from its banner, or its first line when the
    banner names no version."""
    try:
        done = subprocess.run([path, "--version"], capture_output=True, text=True,
                              timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    text = (done.stdout + "\n" + done.stderr).strip()
    found = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
    if found:
        return found.group(1)
    return " ".join(text.splitlines()[0].split())[:60] if text else "unknown"


def versions(binaries: dict) -> dict:
    return {
        "ORCA": binary_version(binaries["ORCA"], r"Program Version\s+(\S+)"),
        "xtb": binary_version(binaries["xtb"], r"xtb version\s+(\S+)"),
        # CREST's banner line is `Version 3.0.2, Tue, 16 June ...`.
        "CREST": binary_version(binaries["CREST"], r"Version\s+([^\s,]+)"),
    }


def revision(path: str | None = None) -> str:
    """The checkout's short revision, for `path` when one is given."""
    command = ["git", "-C", str(Path(__file__).resolve().parents[3]), "log", "-1",
               "--format=%h"]
    if path:
        command += ["--", path]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    return done.stdout.strip() or "unknown"


def facts(binaries: dict, cores: int, limit_seconds: float,
          driver: str = "the procedure arm (no model)") -> dict:
    """What the record's header needs and the arm itself knows."""
    found = versions(binaries)
    return {
        "orcamon_revision": revision(),
        "reaction_revision": revision("src/orcamon/skill/reaction.md"),
        "orca": found["ORCA"],
        "xtb": found["xtb"],
        "crest": found["CREST"],
        "cores": cores,
        "limit_hours": round(limit_seconds / 3600.0, 4),
        "driver": driver,
    }


def append_header(path, header: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        handle.write(json.dumps({"header": header}, sort_keys=True) + "\n")


def element_of(entry: dict, map_number: int) -> str:
    """The element of one of the entry's atoms, by its map number."""
    return next(atom["element"] for atom in entry["atoms"]
                if atom["map"] == map_number)


def reacting_pair(entry: dict) -> list:
    """The Reacting pair (#271): the bond the reaction forms between the
    partners that involves no hydrogen, the lowest atom numbers on a tie; a
    bond to H only when every forming bond has one."""
    formed = [sorted(pair) for pair in entry["forming_bonds"]]
    heavy = [pair for pair in formed
             if "H" not in (element_of(entry, pair[0]),
                            element_of(entry, pair[1]))]
    return list(sorted(heavy or formed)[0])


def cgr_class(document: dict, entry: dict) -> str:
    """The run's CGR class, named by the lowest entry id of the reactant pair
    whose reference CGR is isomorphic to this entry's. Entries whose
    reference CGRs are isomorphic share one run; every other entry gets a run
    of its own."""
    mine = cgr.reference(entry)
    for other in document["entries"]:
        if (other["scope"] != listing.IN_SCOPE
                or other["pair_key"] != entry["pair_key"]):
            continue
        if cgr.isomorphic(mine, cgr.reference(other)):
            return other["id"]
    return entry["id"]


def runs(document: dict, wanted=None, given: str = "set",
         peak_guess: bool = False) -> list:
    """The in-scope entries grouped into runs: one run per entry, except that
    entries of one reactant pair whose reference CGRs are isomorphic share a
    run. A run carries its CGR class, the first served entry's mapped
    reaction, and its Reacting pair, which docking uses. With `given` as
    `product`, it also carries the product side of the mapped reaction with
    its atom-map numbers removed: the `--product` route's line. With
    `peak_guess`, its NEB-TS takes the push's peak as its TS guess."""
    found, by_key = [], {}
    for entry in document["entries"]:
        if entry["scope"] != listing.IN_SCOPE:
            continue
        class_id = cgr_class(document, entry)
        key = (entry["pair_key"], class_id)
        if key not in by_key:
            by_key[key] = {"pair_key": entry["pair_key"],
                           "smiles": list(entry["smiles"]),
                           "cgr": class_id,
                           "reacting_pair": reacting_pair(entry),
                           "entry": entry["id"],
                           "mapped": entry.get("mapped"),
                           "given": given,
                           "peak_guess": peak_guess,
                           "solvent": entry.get("solvent"),
                           "product": (unmapped_product(entry["mapped"])
                                       if given == "product"
                                       and entry.get("mapped") else None),
                           "serves": []}
            found.append(by_key[key])
        by_key[key]["serves"].append(entry["id"])
    for run in found:
        run["serves"] = list(dict.fromkeys(run["serves"]))
    if wanted:
        wanted = set(wanted)
        found = [run for run in found if wanted & set(run["serves"])]
    for number, run in enumerate(found, 1):
        run["number"] = number
    return found


def unmapped_product(reaction: str) -> str:
    """The product side of an atom-mapped reaction with the map numbers
    removed, as `propose --product` takes it: `[CH3:4]` is `[CH3]`."""
    side = reaction.split(">>", 1)[1] if ">>" in reaction else ""
    return re.sub(r":\d+(?=[\]])", "", side)


def finished_runs(lines: list, run: dict) -> bool:
    """Whether the store already holds a finished run for this run's key."""
    wanted = run_key(run)
    for line in lines:
        if (line.get("arm") or "procedure") != "procedure":
            continue
        cgr_class = line.get("cgr")
        if cgr_class is not None and (line.get("pair_key"), cgr_class,
                                      line.get("given") or "set") == wanted:
            return True
    return False


def run_all(arm, root, document: dict, binaries: dict, cores: int,
            limit_seconds: float, outcomes, wanted=None, log=print,
            created=None, given: str = "set", peak_guess: bool = False,
            development: bool = False) -> list:
    """Play every run on the person's binaries, store each as it lands, and
    return the scored results. `created` collects the trees this invocation
    worked in, for `cleanup`; `development` labels the record a development
    line."""
    reset_children()
    import threading
    import time

    from . import record, scorer, store

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    by_id = {entry["id"]: entry for entry in document["entries"]}
    chosen = runs(document, wanted or None, given, peak_guess)
    saved = store.read(outcomes)
    drafts = Drafts(arm, arm.scratch)
    driver = "the procedure arm (no model)" + (
        ", the NEB-TS guessed from the push's peak" if peak_guess else "")
    header = facts(binaries, cores, limit_seconds, driver=driver)
    if development:
        header["line"] = record.DEVELOPMENT
    append_header(outcomes, header)
    results, current = [], {}
    try:
        for run in chosen:
            tree = root / "runs" / f"run-{run['number']}"
            if finished_runs(saved, run):
                log(f"# run {run['number']}: finished, not scored again")
                continue
            log(f"# run {run['number']}: {' + '.join(run['smiles'])}"
                f"; serves {' '.join(run['serves'])}")
            # Each run has its own stop state: one run's failure or limit
            # never stops the runs after it.
            current["active"] = active = {"started": [],
                                          "stop": threading.Event(), "tree": tree}
            # The tree is this invocation's from the start, so a run cut by
            # SIGTERM is cleaned up like a finished one.
            if created is not None:
                created.append(tree)
            started_at = time.time()
            problem = _run_once(arm, tree, run, by_id[run["entry"]], drafts,
                                cores, limit_seconds, binaries, active, log)
            wall_s = round(time.time() - started_at, 1)
            if problem:
                log(f"# run {run['number']}: not scored: {problem}")
                continue
            reader = scorer.Reader(arm, tree)
            siblings = [other for other in document["entries"]
                        if other["scope"] == listing.IN_SCOPE
                        and other["pair_key"] == run["pair_key"]
                        and other["id"] not in run["serves"]]
            for entry_id in run["serves"]:
                result = scorer.score_entry(by_id[entry_id], reader, tree, siblings)
                result.update({"arm": "procedure", "wall_s": wall_s,
                               "cgr": run["cgr"],
                               "given": run.get("given") or "set",
                               "option": 1 if run.get("given") == "product" else None})
                store.append(outcomes, result, tree)
                saved.append({**result, "tree": str(tree)})
                results.append(result)
                extra = ""
                if result.get("job"):
                    extra = f" ({result['job']})"
                elif result.get("reason"):
                    extra = f" ({result['reason']})"
                log(f"# run {run['number']} · {entry_id}: {result['verdict']}{extra}"
                    f" · {wall_s} s")
    finally:
        active = current.get("active")
        if active is not None:
            active["stop"].set()
        stop_children()
        if active is not None:
            tree = Path(active["tree"])
            stop_started(arm, tree, run_env(arm, tree, binaries),
                         active["started"])
    return results


def cleanup(root, outcomes, trees=(), work=None) -> None:
    """Remove the trees this invocation worked in and its own directory,
    keeping the outcome store and every other invocation's state."""
    root = Path(root)
    for tree in trees:
        shutil.rmtree(Path(tree), ignore_errors=True)
    if work is not None:
        shutil.rmtree(Path(work), ignore_errors=True)
    for name in ("runs", "pairs"):
        folder = root / name
        try:
            folder.rmdir()
        except OSError:
            continue
