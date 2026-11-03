"""The procedure arm: the benchmark's own wiring around the reaction chain.

The chain itself -- its plan, its step machine and the rules each step
decides by -- is `orcamon.core.chain`, which the arm imports. What stays here
is what only the benchmark needs: the TS-tools entry lists, scoring, records,
the agent arm and the stand-in binaries, and the arm's own wiring around them.
"""
from __future__ import annotations

import json
import re
import shlex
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
        "explore_revision": revision("src/orcamon/skill/explore.md"),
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


def exploration_runs(document: dict, wanted=None) -> list:
    """The exploration line's runs: one per reactant pair, in the order the
    set lists them, carrying the pair's SMILES and its entries' solvent."""
    found, seen = [], set()
    for entry in document["entries"]:
        if entry["scope"] != listing.IN_SCOPE:
            continue
        if wanted and entry["id"] not in wanted:
            continue
        key = entry["pair_key"]
        if key in seen:
            continue
        seen.add(key)
        found.append({"number": len(found) + 1, "pair_key": key,
                      "smiles": list(entry["smiles"]),
                      "solvent": entry.get("solvent"),
                      "entries": [other["id"] for other in document["entries"]
                                  if other["scope"] == listing.IN_SCOPE
                                  and other["pair_key"] == key]})
    return found


def exploration_lines(run: dict, cores: int, tree: str = "TREE",
                      given: str = "explore") -> list:
    """The four commands one procedure run lines up: the enumeration, the
    screen, the push and the TS tier. `given` says what the line is given:
    the mapped reaction as one Candidate (no ceiling, no top), the product
    with the exploration's ceiling and K, or two partners alone."""
    solvent = run.get("solvent") or "none"
    flags = f"--cores {cores}"
    if given == "set":
        propose = ("orcamon propose partners/A partners/B --enumerate --mapped "
                   f"{shlex.quote(run['mapped'])} --out candidates.json")
        push = f"orcamon explore {tree} --push {flags}"
        ts = f"orcamon explore {tree} --ts {flags}"
    elif given == "product":
        propose = ("orcamon propose partners/A partners/B --enumerate --product "
                   f"{shlex.quote(run['product'])} --out candidates.json")
        push = f"orcamon explore {tree} --push --ceiling 250 {flags}"
        ts = f"orcamon explore {tree} --ts --top 10 {flags}"
    else:
        propose = "orcamon propose partners/A partners/B --enumerate --out candidates.json"
        push = f"orcamon explore {tree} --push --ceiling 250 {flags}"
        ts = f"orcamon explore {tree} --ts --top 10 {flags}"
    return [
        propose,
        f"orcamon explore {tree} --screen --solvent {solvent} {flags}",
        push,
        ts,
    ]


def _bench_to_core(graph):
    """A benchmark CGR as the package's graph, for the isomorphism the
    package's exploration reads."""
    from orcamon.core import graph as core

    edges = [(i, j, label) for i, row in graph.edges.items()
             for j, label in row.items()]
    return core.graph(graph.labels, edges)


def _exploration_hits(document: dict, entries: list, records: list) -> dict:
    """Which of a pair's in-scope entries the table reached: one hit per
    entry whose reference CGR is isomorphic to an observed reaction's."""
    from orcamon.core import graph as core

    found = {}
    for entry in entries:
        reference = _bench_to_core(cgr.reference(entry))
        found[entry["id"]] = any(
            core.mapping(record["reaction"]["graph"], reference) is not None
            for record in records)
    return found


def _job_wall_seconds(arm, tree, env) -> float:
    """Every job's own run time in a tree, summed: the exploration line's
    CPU cost, with the screen's own seconds added by its caller."""
    total = 0.0
    for path in sorted(Path(tree).rglob("job.inp")):
        relative = str(path.parent.relative_to(tree))
        shown = subprocess.run([str(arm.bin / "orcamon"), "show", relative, "--json"],
                               cwd=tree, env=env, capture_output=True, text=True)
        try:
            wall = (json.loads(shown.stdout).get("job") or {}).get("wall_time_s")
        except ValueError:
            wall = None
        if isinstance(wall, (int, float)):
            total += wall
    return round(total, 1)


def _propose_line(given: str, run: dict) -> list:
    """The `propose` argv that writes a run's candidates.json: the mapped
    reaction as one Candidate, the product with the enumeration's bounds, or
    the pair's whole enumeration."""
    if given == "set":
        return ["propose", "partners/A", "partners/B", "--enumerate", "--mapped",
                run["mapped"], "--out", "candidates.json"]
    if given == "product":
        return ["propose", "partners/A", "partners/B", "--enumerate", "--product",
                run["product"], "--out", "candidates.json"]
    return ["propose", "partners/A", "partners/B", "--enumerate",
            "--out", "candidates.json"]


def run_exploration(arm, root, document, binaries, cores, limit_seconds, outcomes,
                    wanted=None, log=print, created=None, development=False,
                    given: str = "explore") -> list:
    """Play a procedure line through `orcamon explore`: enumerate the run's
    Candidates, screen them, push them, and search them for TSs. The
    exploration line scores each entry by the table's reactions; the given-set
    and given-product lines score each entry with the scorer's stages, reading
    the Reaction folder's `c<rank>/ec-G/…` layout."""
    import time

    from . import record, scorer, store
    from orcamon.core import explore as exploration

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    header = facts(binaries, cores, limit_seconds, driver="the procedure arm (no model)")
    if development:
        header["line"] = record.DEVELOPMENT
    append_header(outcomes, header)
    by_id = {entry["id"]: entry for entry in document["entries"]}
    chosen = (exploration_runs(document, wanted) if given == "explore"
              else runs(document, wanted or None, given))
    saved = store.read(outcomes)
    results = []
    for run in chosen:
        if given != "explore" and finished_runs(saved, run):
            log(f"# run {run['number']}: finished, not scored again")
            continue
        folder = ("explore" if given == "explore" else
                  "run" if given == "set" else "product")
        tree = root / "runs" / f"{folder}-{run['number']}"
        tree.mkdir(parents=True, exist_ok=True)
        if created is not None:
            created.append(tree)
        log(f"# {'explore' if given == 'explore' else 'run'} {run['number']}: "
            f"{' + '.join(run['smiles'])}")
        started_at = time.time()
        env = run_env(arm, tree, binaries)
        (tree / "partners").mkdir(parents=True, exist_ok=True)
        drafts = Drafts(arm, arm.scratch)
        try:
            for name in ("A", "B"):
                drafts.ensure(tree, name, run["smiles"][0 if name == "A" else 1])
        except ArmError as exc:
            log(f"# {given} {run['number']}: built failed: {exc}")

        def run_command(argv):
            return subprocess.run([str(arm.bin / "orcamon"), *argv], cwd=tree,
                                  env=env, capture_output=True, text=True,
                                  timeout=limit_seconds)

        refused = False
        if not (tree / "candidates.json").is_file():
            propose = run_command(_propose_line(given, run))
            if propose.returncode != 0:
                text = (propose.stdout + propose.stderr).strip()[-300:]
                if given == "explore":
                    log(f"# explore {run['number']}: the enumeration failed: {text}")
                    continue
                (tree / "set.refused").write_text(text + "\n")
                refused = True
        binary_flags = ["--orca", str(binaries["ORCA"]),
                        "--xtb", str(binaries["xtb"]),
                        "--crest", str(binaries["CREST"])]
        screen_seconds = 0.0
        if not refused:
            screen_started = time.time()
            screen = run_command(["explore", str(tree), "--screen", "--solvent",
                                  run.get("solvent") or "none", "--cores", str(cores),
                                  *binary_flags])
            screen_seconds = round(time.time() - screen_started, 1)
            if screen.returncode != 0:
                log(f"# {given} {run['number']}: the screen failed: "
                    f"{(screen.stdout + screen.stderr).strip()[-300:]}")
                continue
            push = ["explore", str(tree), "--push"]
            if given != "set":
                push += ["--ceiling", "250"]
            push += ["--cores", str(cores), *binary_flags]
            ts = ["explore", str(tree), "--ts"]
            if given != "set":
                ts += ["--top", "10"]
            ts += ["--cores", str(cores), *binary_flags]
            for argv in (push, ts):
                done = run_command(argv)
                if done.returncode != 0:
                    log(f"# {given} {run['number']}: {argv[2]} failed: "
                        f"{(done.stdout + done.stderr).strip()[-300:]}")
        try:
            candidates = json.loads((tree / "candidates.json").read_text())
        except (OSError, ValueError):
            candidates = None
        if candidates is None and given == "explore":
            continue
        wall_s = round(time.time() - started_at, 1)
        if given != "explore":
            reader = scorer.ReactionReader(arm, tree)
            siblings = [other for other in document["entries"]
                        if other["scope"] == listing.IN_SCOPE
                        and other["pair_key"] == run["pair_key"]
                        and other["id"] not in run["serves"]]
            for entry_id in run["serves"]:
                entry = by_id[entry_id]
                if scorer.screened_unstable(tree):
                    result = scorer.no_stable_product(entry)
                else:
                    result = scorer.score_entry(entry, reader, tree, siblings)
                result.update({"arm": "procedure", "wall_s": wall_s,
                               "cgr": run["cgr"], "given": given,
                               "option": None})
                if development:
                    result["development"] = True
                store.append(outcomes, result, tree)
                results.append(result)
                extra = ""
                if result.get("job"):
                    extra = f" ({result['job']})"
                elif result.get("reason"):
                    extra = f" ({result['reason']})"
                log(f"# run {run['number']} · {entry_id}: {result['verdict']}{extra}"
                    f" · {wall_s} s")
            continue
        counts = exploration.read_status(tree, candidates, arm)
        try:
            records = exploration.ts_records(arm, tree, candidates,
                                            candidates["candidates"], cores)
        except Exception:  # noqa: BLE001 -- a tree that cannot answer scores no hit
            records = []
        in_scope = [by_id[entry_id] for entry_id in run["entries"]]
        hits = _exploration_hits(document, in_scope, records)
        cpu_s = round(screen_seconds + _job_wall_seconds(arm, tree, env), 1)
        funnel = {
            "Candidates": counts["candidate_count"],
            "stable": counts["stable"],
            "under the ceiling": counts["kept"],
            "pushed": counts["pushed"],
            "reached the product": counts["reached"],
            "NEB-TS": counts["neb"],
            "TS found": counts["ts"],
            "reference reached": sum(1 for value in hits.values() if value),
        }
        for entry in in_scope:
            result = {"arm": "exploration", "entry": entry["id"],
                      "pair_key": entry["pair_key"], "given": "explore",
                      "verdict": "hit" if hits[entry["id"]] else "miss",
                      "stage": "hit" if hits[entry["id"]] else "miss",
                      "wall_s": cpu_s, "funnel": funnel,
                      "candidates": counts["candidate_count"],
                      "reached": hits[entry["id"]], "ts": len(records),
                      "target": None, "reason": None, "job": None,
                      "reacting_pair": None, "product_graph_matches": None,
                      "sibling": None, "other_changes": [], "resumed": False}
            if development:
                result["development"] = True
            store.append(outcomes, result, tree)
            results.append(result)
            log(f"# explore {run['number']} · {entry['id']}: "
                f"{'hit' if hits[entry['id']] else 'miss'} · {cpu_s} s")
    return results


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
    if given == "explore" or not peak_guess:
        return run_exploration(arm, root, document, binaries, cores, limit_seconds,
                               outcomes, wanted, log=log, created=created,
                               development=development, given=given)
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
