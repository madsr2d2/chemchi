"""An exploration's chain tiers: the docking, the push and the TS search.

`orcamon explore REACTION_FOLDER --push` and `--ts` run this module. It takes
the Candidates document `propose --enumerate` wrote and drives the chain in
`core.chain` over the jobs of one Reaction folder: one docking per distinct
Reacting pair under `dock-<A>-<B>/`, and each Candidate's chains under
`c<rank>/ec-<G>/`. The jobs are the state, so a call resumes what a cut one
left, and a tier runs only what it was asked for.

Standard library only: the binaries an ORCA job needs are resolved by the
caller, and every step is run through the person's own `orcamon`.
"""
from __future__ import annotations

import contextlib
import os
import shlex
import sys
import tempfile
from pathlib import Path

from . import candidates, chain

# One Hartree in kcal/mol, for reaction energies and push peaks.
HARTREE_KCAL = 627.509

# The top-K's default, per docking.
TOP = 10

# A step's wait limit: an exploration runs on the person's machine for hours,
# so every `wait` gets one number it can pass to the binary.
STEP_TIMEOUT_S = 6 * 3600


class ExploreError(Exception):
    """An exploration step cannot run: a missing file, a partner it cannot
    read, or a job that failed."""


# --------------------------------------------------------------------------
# The Candidates document's choices
# --------------------------------------------------------------------------

def kept(document: dict, ceiling: float | None, allow_open_shell: bool) -> list:
    """The Candidates a ceiling keeps: stable, with an energy under it, and
    with no unpaired electrons unless they may run. A null ceiling keeps every
    stable Candidate, which is a mapped reaction's one consent point."""
    found = []
    for candidate in document["candidates"]:
        result = candidate["screen"]
        if not result or not result["stable"] or result["energy_kcal"] is None:
            continue
        if ceiling is not None and result["energy_kcal"] > ceiling:
            continue
        if result["open_shell"] and not allow_open_shell:
            continue
        found.append(candidate)
    return found


def one_consent(document: dict) -> bool:
    """Whether a given mapped reaction made this document. Its one Candidate
    has no Energy ceiling and no top-K: the screen alone decides whether it
    runs."""
    return candidates.is_mapped(document)


def chosen(document: dict, ceiling: float | None, allow_open_shell: bool) -> list:
    """The Candidates a tier runs: a mapped document's one Candidate, kept by
    the screen alone, or the Candidates a ceiling keeps."""
    return kept(document, None if one_consent(document) else ceiling,
                allow_open_shell)


def mark(document: dict, ceiling: float) -> None:
    """Record the ceiling and each screened Candidate's place against it. A
    Candidate above it stays in the document, marked, never deleted."""
    document["ceiling"] = ceiling
    for candidate in document["candidates"]:
        result = candidate["screen"]
        if result is None or result["energy_kcal"] is None:
            continue
        result["above_ceiling"] = result["energy_kcal"] > ceiling


def top(document: dict, selected: list, peaks: dict, limit: int) -> list:
    """The `limit` Candidates with the lowest push peak, per docking: the
    peak bounds the barrier from above, so the lowest is the likeliest to
    pay. One docking is one distinct Reacting pair. A Candidate whose push profile cannot be read
    is ordered after the ones that can."""
    groups = {}
    for candidate in selected:
        groups.setdefault(pair_key(document, candidate), []).append(candidate)
    chosen = []
    for key in sorted(groups):
        ranked = sorted(groups[key],
                        key=lambda item: (peaks.get(item["rank"]) is None,
                                          peaks.get(item["rank"]) or 0.0,
                                          item["rank"]))
        chosen.extend(ranked[:limit])
    return sorted(chosen, key=lambda item: item["rank"])


# --------------------------------------------------------------------------
# The Candidates document as the chain reads it
# --------------------------------------------------------------------------

def _partner_offsets(document: dict) -> dict:
    offsets, offset = {}, 0
    for partner in document["partners"]:
        offsets[partner["label"]] = offset
        offset += len(partner["elements"])
    return offsets


def partner_index(document: dict, label: str) -> int:
    for position, partner in enumerate(document["partners"]):
        if partner["label"] == label:
            return position
    raise ExploreError(f"the Candidates name no partner {label}")


def entry_for(document: dict, candidate: dict) -> dict:
    """One Candidate's set as the chain's `entry`: the partners' atoms in one
    numbering, and their kept bonds."""
    offsets = _partner_offsets(document)
    atoms, bonds = [], []
    for position, partner in enumerate(document["partners"]):
        for index, element in enumerate(partner["elements"]):
            atoms.append({"map": offsets[partner["label"]] + index + 1,
                          "element": element, "partner": position})
        for first, second in partner["bonds"]:
            bonds.append({"atoms": [offsets[partner["label"]] + first + 1,
                                    offsets[partner["label"]] + second + 1],
                          "state": "kept"})
    return {"id": f"c{candidate['rank']}", "atoms": atoms, "bonds": bonds,
            "smiles": [partner.get("smiles") or "" for partner in document["partners"]],
            "multiplicity": 1, "charge": 0, "forming_bonds": [], "pair_key": "",
            "scope": "in", "mapped": None}


def reacting_pair(document: dict, candidate: dict) -> tuple:
    """A Candidate's Reacting pair as `(A index, B index)`: its first change,
    whose atoms the writer keeps A first."""
    index = candidate.get("reacting_pair") or 0
    change = candidate["changes"][index]
    found = {}
    for label, atom in change["atoms"]:
        found[label] = atom
    labels = [partner["label"] for partner in document["partners"]]
    return (found[labels[0]], found[labels[1]])


def pair_key(document: dict, candidate: dict) -> tuple:
    return reacting_pair(document, candidate)


def docking_name(document: dict, candidate: dict) -> str:
    first, second = reacting_pair(document, candidate)
    return f"dock-{first}-{second}"


def run_for(document: dict, candidate: dict) -> dict:
    """One Candidate's run as the chain reads it: the pair's SMILES, its
    Reacting pair in the partners' numbering, and the run's solvent."""
    offsets = _partner_offsets(document)
    first, second = reacting_pair(document, candidate)
    labels = [partner["label"] for partner in document["partners"]]
    return {
        "smiles": [partner.get("smiles") or "" for partner in document["partners"]],
        "reacting_pair": [offsets[labels[0]] + first + 1,
                          offsets[labels[1]] + second + 1],
        "solvent": document["solvent"],
        "given": None,
        "product": None,
        "mapped": None,
        "peak_guess": False,
    }


def drafts_for(arm, tree, document: dict) -> dict:
    """The two partner drafts the chain's docking and mapping read, taken
    from the jobs the Reaction folder already holds."""
    reader = chain.Reader(arm, tree)
    found = {}
    for name in ("A", "B"):
        partner = document["partners"][0 if name == "A" else 1]
        job = partner.get("job") or f"partners/{name}"
        shown = reader.json("geom", job, "--json") or {}
        atoms = [(atom[0], atom[1], atom[2], atom[3])
                 for atom in shown.get("atoms") or []]
        if not atoms:
            raise ExploreError(f"{job}: the partner's geometry cannot be read")
        data = (reader.json("input", job, "--json") or {}).get("input") or {}
        sites = reader.json("sites", job, "--no-fukui", "--json") or {}
        rigid = bool((sites.get("flexibility") or {}).get("rigid", True))
        found[name] = chain.Draft(name, partner.get("smiles") or "",
                                  data.get("charge"), data.get("mult"), atoms,
                                  chain.bond_pairs(atoms), rigid)
    return found


def plan_for(arm, tree, document: dict, candidate: dict, cores: int,
             stage: str, dock: str | None = None) -> chain.Plan:
    """One Candidate's plan: its set, its run and the docking it shares."""
    view = chain.View(chain.Reader(arm, tree))
    plan = chain.Plan(run_for(document, candidate), entry_for(document, candidate),
                      drafts_for(arm, tree, document), view, cores,
                      timeout=lambda name: str(STEP_TIMEOUT_S),
                      dock=dock or docking_name(document, candidate),
                      set_path=f"c{candidate['rank']}/set.json", stage=stage)
    return plan


def ec_numbers(plan: chain.Plan, dock: str) -> list:
    """The encounter complexes the docking kept a pose for: each guest point
    it docked, or the one structure a rigid guest gives."""
    if plan.points:
        plan.settle_ecs()
        return list(plan.numbers)
    # A rigid guest is one point, whose ORCA structure number may be any:
    # `opt_point` names it, and the EC's folder is the first one.
    return [1]


# --------------------------------------------------------------------------
# Running the chain's lines
# --------------------------------------------------------------------------

class Arm:
    """What `core.chain` needs of a caller: the folder its `orcamon` is in,
    and the environment a step runs with. `orcamon explore` builds one around
    a launcher for this checkout."""

    def __init__(self, bin_dir, environment: dict):
        self.bin = Path(bin_dir)
        self.environment = dict(environment)

    def check_env(self, tree) -> dict:
        env = dict(self.environment)
        env["PWD"] = str(tree)
        env.pop("ORCAMON_ROOT", None)
        return env

    def root_env(self, tree, driver: str) -> dict:
        return self.check_env(tree)


@contextlib.contextmanager
def launcher():
    """A folder holding an `orcamon` that runs this checkout's code, and the
    environment its children inherit. `core.chain` starts every step as a
    process, so the command needs a real executable to point at."""
    with tempfile.TemporaryDirectory(prefix="orcamon_explore_") as scratch:
        bin_dir = Path(scratch) / "bin"
        bin_dir.mkdir()
        source = str(Path(__file__).resolve().parents[2])
        script = bin_dir / "orcamon"
        script.write_text(f"#!{sys.executable}\n"
                          "import sys\n"
                          "from orcamon.cli import main\n"
                          "raise SystemExit(main(sys.argv[1:]))\n")
        script.chmod(0o755)
        env = dict(os.environ)
        existing = env.get("PYTHONPATH")
        env["PYTHONPATH"] = source + (os.pathsep + existing if existing else "")
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
        yield bin_dir, env


def _preexisting(tree) -> set:
    """Every job folder the tree already holds, so a draft a cut run left is
    run again rather than written again."""
    found = set()
    for pattern in ("job.inp", "job.toml", "job.xtb"):
        for path in Path(tree).rglob(pattern):
            found.add(str(path.parent.relative_to(tree)))
    return found


def _refuse(tree, line, done) -> str:
    """`propose` refused a set: write its message beside the set it could not
    write, where the table's miss stage reads it."""
    argv = shlex.split(line)
    out = argv[argv.index("--out") + 1] if "--out" in argv else "set.json"
    path = Path(tree) / out
    text = "" if done is None else (done.stdout + done.stderr).strip()[-300:]
    path.parent.mkdir(parents=True, exist_ok=True)
    (path.parent / "set.refused").write_text(text + "\n")
    return text


def drive(arm, tree, env, view, lines: list, preexisting: set) -> str | None:
    """Run a chain's printed lines, resuming what the tree holds. Returns the
    failed job and its message, or None when every line ran."""
    for line in lines:
        if line.startswith(("mkdir ", "mv ")):
            try:
                chain.execute(arm, tree, env, line)
            except OSError as exc:
                return f"{line}: {exc}"
            continue
        if not line.startswith("orcamon "):
            continue
        argv = shlex.split(line)
        verb = argv[1]
        job = chain._job_of(line)
        if verb in ("derive", "displace"):
            draft = chain._draft_of(line)
            if draft:
                (Path(tree) / Path(draft).parent).mkdir(parents=True,
                                                          exist_ok=True)
            if draft in preexisting and not view.finished(draft):
                # The interrupted run wrote this draft; the run line after it
                # starts it again.
                continue
        if verb == "run" and job in preexisting and not view.finished(job) \
                and "--rerun" not in line:
            line += " --rerun"
        if verb == "propose":
            done = chain.execute(arm, tree, env, line)
            if done is not None and done.returncode != 0:
                return _refuse(tree, line, done)
            continue
        done = chain.execute(arm, tree, env, line)
        if done is None:
            return f"{line}: the run was stopped"
        if done.returncode != 0:
            return f"{job or line}: {(done.stdout + done.stderr).strip()[-300:]}"
        if verb == "wait":
            shown = chain.status(arm, tree, env, job)
            if shown in ("failed", "stopped"):
                return f"{job}: {shown}"
    return None


def run_lines(arm, tree, env, view, plan, lines, preexisting) -> str | None:
    return drive(arm, tree, env, view, lines, preexisting)


# --------------------------------------------------------------------------
# One tier's steps
# --------------------------------------------------------------------------

def write_set(arm, tree, env, view, document: dict, candidate: dict) -> str | None:
    """Write Candidate N's partner set into its own folder, once."""
    path = Path(tree) / f"c{candidate['rank']}" / "set.json"
    if path.is_file():
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    line = (f"orcamon propose --pick {candidate['rank']} --candidates "
            f"candidates.json --out c{candidate['rank']}/set.json")
    return drive(arm, tree, env, view, [line], _preexisting(tree))


def dock(arm, tree, env, document: dict, candidate: dict, cores: int,
         preexisting: set) -> str | None:
    """The conformer searches and one docking for the Candidate's Reacting
    pair, resumable from the jobs. The docking's solvent is the run's."""
    plan = plan_for(arm, tree, document, candidate, cores, stage="push")
    for _attempt in range(2):
        lines = chain._plan_prefix(plan)
        if not lines:
            return None
        failure = drive(arm, tree, env, plan.view, lines, preexisting)
        if failure is not None:
            return failure
    return None


def push_candidate(arm, tree, env, document: dict, candidate: dict, cores: int,
                   preexisting: set) -> str | None:
    """One Candidate's chains through the push tier, on every EC its docking
    kept, one step at a time so a cut call resumes."""
    plan = plan_for(arm, tree, document, candidate, cores, stage="push")
    plan.pal = ""      # the push tier's small optimisations are single-core
    numbers = ec_numbers(plan, plan.dock)
    ec_i, ec_j = plan.docked() or (plan.host_atom,
                                   plan.drafts[plan.host].count + plan.guest_atom)
    for number in numbers:
        ec = f"c{candidate['rank']}/ec-{number}"
        (Path(tree) / ec).mkdir(parents=True, exist_ok=True)
        for _attempt in range(60):
            lines = chain._chain(plan, ec, number, ec_i, ec_j)
            if not any(line.startswith(("orcamon ", "mv "))
                       for line in lines):
                break
            failure = drive(arm, tree, env, plan.view, lines, preexisting)
            if failure is not None:
                return failure
    return None


def push_states(arm, tree, document: dict, candidates: list, cores: int) -> dict:
    """Each Candidate's push peak, and whether its push reached the product,
    read from the jobs that hold both. The peak is the highest of s1..sN
    minus S, in kcal/mol."""
    states = {}
    for candidate in candidates:
        plan = plan_for(arm, tree, document, candidate, cores, stage="push")
        numbers = ec_numbers(plan, plan.dock)
        peaks, reached = [], False
        for number in numbers:
            ec = f"c{candidate['rank']}/ec-{number}"
            profile = plan.push_profile(ec)
            if profile:
                peaks.append((max(profile[1:]) - profile[0]) * HARTREE_KCAL)
            source = plan.source(ec)
            if plan.view is not None and plan.view.finished(f"{ec}/target"):
                if plan.check(source, f"{ec}/target", f"{ec}/set.json") is True:
                    reached = True
        states[candidate["rank"]] = {"peak": max(peaks) if peaks else None,
                                     "reached": reached}
    return states


def ts_candidate(arm, tree, env, document: dict, candidate: dict, cores: int,
                 preexisting: set) -> str | None:
    """One Candidate's chains through the TS tier, one EC at a time, with all
    the cores: NEB-TS, the gate, duplicates, IRC and endpoints, and the push
    fallback."""
    plan = plan_for(arm, tree, document, candidate, cores, stage="ts")
    plan.pal = chain.pal_keyword(cores, 1)
    numbers = ec_numbers(plan, plan.dock)
    ec_i, ec_j = plan.docked() or (plan.host_atom,
                                   plan.drafts[plan.host].count + plan.guest_atom)
    for number in numbers:
        ec = f"c{candidate['rank']}/ec-{number}"
        (Path(tree) / ec).mkdir(parents=True, exist_ok=True)
        for _attempt in range(200):
            lines = chain._chain(plan, ec, number, ec_i, ec_j)
            if not any(line.startswith(("orcamon ", "mv "))
                       for line in lines):
                break
            failure = drive(arm, tree, env, plan.view, lines, preexisting)
            if failure is not None:
                return failure
    return None


# --------------------------------------------------------------------------
# What the chain found
# --------------------------------------------------------------------------

def _endpoint(reader, ts_job: str, side: str):
    for job in (f"{ts_job}/{side}-2", f"{ts_job}/{side}"):
        if reader.exists(job) and reader.json("freqs", job, "--json") is not None:
            return job
    return None


def _energy(reader, job: str):
    rows = reader.scan_rows(job)
    return rows[-1].get("energy_eh") if rows else None


def passing(reader, ec: str, pairs) -> list:
    """Every TS job of the EC that passed the gate, NEB-TS first."""
    found = []
    for job in (f"{ec}/ts", f"{ec}/push/ts"):
        if not reader.exists(job):
            continue
        imaginary = reader.imaginary(job)
        from .chain import stiff_modes, mode_moves_the_set

        stiff = stiff_modes(imaginary)
        if imaginary is None or len(stiff) != 1:
            continue
        rows = reader.mode_rows(job, stiff[0]["mode"]) or []
        if mode_moves_the_set(rows, pairs):
            found.append(job)
    return found


def reaction_of(reader, ts_job: str):
    """A TS's observed reaction: its endpoints' condensed graph, and the
    changes as element pairs. None when an endpoint cannot be read."""
    from . import graph as cgr

    rc, pc = _endpoint(reader, ts_job, "RC"), _endpoint(reader, ts_job, "PC")
    if rc is None or pc is None:
        return None
    rc_bonds, pc_bonds = reader.bonds(rc), reader.bonds(pc)
    rc_elements, pc_elements = reader.elements(rc), reader.elements(pc)
    if rc_bonds is None or pc_bonds is None or rc_elements is None \
            or pc_elements is None or len(rc_elements) != len(pc_elements):
        return None
    tree = cgr.cgr(rc_elements, rc_bonds, pc_bonds)
    old = {tuple(sorted(pair)) for pair in rc_bonds}
    new = {tuple(sorted(pair)) for pair in pc_bonds}
    pairs = lambda items: sorted((rc_elements[i], rc_elements[j])
                                 for i, j in items)
    return {"graph": tree, "rc": rc, "pc": pc,
            "changes": {"formed": pairs(new - old), "broken": pairs(old - new)},
            "bonds": {"formed": sorted(new - old), "broken": sorted(old - new)},
            "elements": rc_elements}


def barrier(reader, ts_job: str, found: dict):
    """A TS's forward electronic barrier in kJ/mol, from
    `orcamon barrier TS RC PC`, or None."""
    document = reader.json("barrier", ts_job, found["rc"], found["pc"], "--json")
    try:
        return float(document["barrier"]["forward_kj_mol"])
    except (TypeError, KeyError, ValueError):
        return None


def _changed_bonds(reader, record: dict) -> dict | None:
    """The lengths, on a TS, of the bonds its observed reaction forms and
    breaks, grouped by the change and the two elements and sorted: the
    record's own atom numbers never enter, so two Candidates' TSs compare
    whatever their sets and however their atoms are numbered."""
    found = record["reaction"]
    groups: dict = {}
    for kind in ("formed", "broken"):
        for one, other in found["bonds"][kind]:
            value = reader.measure(record["job"], one, other)
            if value is None:
                return None
            label = tuple(sorted((found["elements"][one],
                                  found["elements"][other])))
            groups.setdefault((kind, label), []).append(value)
    return {key: sorted(values) for key, values in groups.items()}


def duplicate(reader, first: dict, other: dict) -> bool:
    """The chain's duplicate rule across Candidates: energy within
    0.4 kJ/mol, imaginary frequency within 5 cm-1, and every bond the
    observed reaction changes within 0.02 A. The caller compares only TSs
    of one observed reaction, and the bonds are matched by their change and
    their elements, not by either Candidate's set, so a TS that Candidates
    with different sets both found is one TS."""
    from .chain import HARTREE_KJ, ONE_DISTANCE, ONE_ENERGY, ONE_FREQUENCY

    if first.get("energy") is None or other.get("energy") is None:
        return False
    if abs(first["energy"] - other["energy"]) * HARTREE_KJ > ONE_ENERGY:
        return False
    if abs(first["imaginary"] - other["imaginary"]) > ONE_FREQUENCY:
        return False
    left, right = _changed_bonds(reader, first), _changed_bonds(reader, other)
    if left is None or right is None or left.keys() != right.keys():
        return False
    return all(len(left[key]) == len(right[key])
               and all(abs(one - two) <= ONE_DISTANCE
                       for one, two in zip(left[key], right[key]))
               for key in left)


def ts_records(arm, tree, document: dict, candidates: list, cores: int) -> list:
    """Every passing TS the selected Candidates' jobs hold, with its
    Candidate, its reaction and its barrier, duplicates merged."""
    from . import graph as cgr

    reader = chain.Reader(arm, tree)
    records = []
    for candidate in candidates:
        plan = plan_for(arm, tree, document, candidate, cores, stage="ts")
        for number in ec_numbers(plan, plan.dock):
            ec = f"c{candidate['rank']}/ec-{number}"
            changed = plan.set_pairs(ec)
            if not changed:
                continue
            for job in passing(reader, ec, changed):
                found = reaction_of(reader, job)
                if found is None:
                    continue
                imaginary = reader.imaginary(job) or []
                record = {
                    "candidate": candidate, "ec": ec, "job": job,
                    "energy": _energy(reader, job),
                    "imaginary": imaginary[0]["cm1"] if imaginary else 0.0,
                    "reaction": found,
                    "barrier": barrier(reader, job, found),
                    "pairs": changed,
                }
                same_rows = [item for item in records
                             if cgr.mapping(item["reaction"]["graph"],
                                            found["graph"]) is not None]
                merged = False
                for item in same_rows:
                    if duplicate(reader, item, record):
                        item.setdefault("duplicates", []).append(job)
                        merged = True
                        break
                if not merged:
                    records.append(record)
    return records


def miss_stage(plan: chain.Plan, candidate: dict, numbers: list):
    """The stage a Candidate ended without a TS at, in the scorer's names."""
    for number in numbers:
        ec = f"c{candidate['rank']}/ec-{number}"
        refusal = plan.refusal(ec)
        if refusal:
            from .chain import PRODUCT_REACHED, REACTED

            if PRODUCT_REACHED in refusal:
                return "barrierless, product reached"
            if REACTED in refusal:
                return "another reaction"
            return "built failed"
        if plan.set_document(ec) is None:
            return "built failed"
        if not plan.view.finished(f"{ec}/aligned"):
            return "built failed"
        source = plan.source(ec)
        if plan.view.finished(f"{ec}/target"):
            if plan.check(source, f"{ec}/target", f"{ec}/set.json") is False:
                return "no stable product"
            return "no barrier"
        return "gate failed"
    return "no barrier"


def changes_text(changes: dict) -> str:
    """A reaction's changes as "forms C–O · breaks O–H"."""
    words = []
    for kind, label in (("formed", "forms"), ("broken", "breaks")):
        counts = {}
        for first, second in changes.get(kind) or []:
            counts[(first, second)] = counts.get((first, second), 0) + 1
        for (first, second), number in sorted(counts.items()):
            bond = f"{first}\u2013{second}"
            if number > 1:
                bond += f" \u00d7{number}"
            words.append(f"{label} {bond}")
    return " \u00b7 ".join(words) or "no bonds change"


def _same_reaction(one: dict, other: dict) -> bool:
    return graph_mapping(one["reaction"]["graph"],
                         other["reaction"]["graph"]) is not None


def graph_mapping(one, other):
    from . import graph as cgr

    return cgr.mapping(one, other)


def candidate_graph(document: dict, candidate: dict):
    """A Candidate's own condensed graph of reaction, in the partners' one
    numbering, to compare with an observed reaction's."""
    from . import graph as cgr

    offsets = _partner_offsets(document)
    elements, before = [], set()
    for partner in document["partners"]:
        offset = offsets[partner["label"]]
        elements.extend(partner["elements"])
        before |= {tuple(sorted((offset + one, offset + two)))
                   for one, two in partner["bonds"]}
    after = set(before)
    for change in candidate["changes"]:
        pair = tuple(sorted(offsets[label] + index
                            for label, index in change["atoms"]))
        (after.add if change["kind"] == "formed" else after.discard)(pair)
    return cgr.cgr(elements, sorted(before), sorted(after))


def reaction_energy(document: dict, reaction: dict):
    """An observed reaction's energy in kcal/mol: the screen's, from a
    Candidate whose set is that reaction. None when no screened Candidate
    is, as when every IRC that reached it began from another set."""
    for candidate in document["candidates"]:
        energy = (candidate.get("screen") or {}).get("energy_kcal")
        if energy is not None and graph_mapping(
                candidate_graph(document, candidate), reaction["graph"]) is not None:
            return energy
    return None


def render_table(document: dict, candidates: list, records: list,
                 misses: list, counts: dict) -> str:
    """`explore.md`: one row per observed reaction, then each reaction's
    distinct TSs, then the Candidates that ended without one."""
    groups: list = []
    for record in records:
        for group in groups:
            if _same_reaction(group[0], record):
                group.append(record)
                break
        else:
            groups.append([record])
    groups.sort(key=lambda group: (min(item["barrier"] if item["barrier"]
                                       is not None else float("inf")
                                       for item in group),
                                   changes_text(group[0]["reaction"]["changes"])))
    lines = [f"# The reactions of {' + '.join(partner.get('smiles') or '?' for partner in document['partners'])}",
             "",
             (f"Candidates {counts['candidates']} \u00b7 stable {counts['stable']} \u00b7 "
              f"under the ceiling {counts['kept']} \u00b7 pushed {counts['pushed']} \u00b7 "
              f"reached the product {counts['reached']} \u00b7 NEB-TS {counts['neb']} \u00b7 "
              f"TS found {counts['ts']} \u00b7 reactions {len(groups)}"),
             "",
             "Barriers are exploratory GFN2-xTB, E(TS) \u2212 E(RC); \u0394G\u2021 has "
             "no standard-state term here because RC, TS and PC are one species each.",
             ""]
    if groups:
        lines += ["| reaction | changes | reaction energy (kcal/mol) | best barrier (kJ/mol) |",
                  "|---|---|---|---|"]
        for position, group in enumerate(groups, 1):
            best = min(group, key=lambda item: (item["barrier"] is None,
                                                item["barrier"] or 0.0))
            lines.append(
                f"| {position} | {changes_text(best['reaction']['changes'])} | "
                f"{_number(reaction_energy(document, best['reaction']))} | "
                f"{_number(best['barrier'], '+')} |")
        lines.append("")
        for position, group in enumerate(groups, 1):
            ordered = sorted(group, key=lambda item: (item["barrier"] is None,
                                                      item["barrier"] or 0.0))
            lines += [f"## Reaction {position} \u00b7 "
                      f"{changes_text(ordered[0]['reaction']['changes'])}", "",
                      "| TS | barrier (kJ/mol) | imaginary (cm-1) | candidate | seed set |",
                      "|---|---|---|---|---|"]
            for record in ordered:
                seed = (f"{record['ec']}/opt", record["job"],
                        record["reaction"]["rc"], record["reaction"]["pc"])
                lines.append(
                    f"| {record['job']} | {_number(record['barrier'], '+')} | "
                    f"{record['imaginary']:.1f} | c{record['candidate']['rank']} | "
                    + ", ".join(f"`{path}`" for path in seed) + " |")
            lines.append("")
    for candidate, stage in misses:
        lines.append(f"- c{candidate['rank']} ended without a TS: {stage}")
    if misses:
        lines.append("")
    return "\n".join(lines)


def _number(value, sign: str = "") -> str:
    if value is None:
        return "\u2014"
    return f"{value:{sign}.1f}"


def read_status(tree, document: dict) -> dict:
    """The counts `--status` prints, read from the document and the jobs."""
    results = [candidate["screen"] for candidate in document["candidates"]
               if candidate["screen"] is not None]
    counts = {
        "candidates": len(document["candidates"]),
        "stable": sum(1 for result in results if result["stable"]),
        "unstable": sum(1 for result in results if not result["stable"]),
        "open_shell": sum(1 for result in results if result["open_shell"]),
        "screened": bool(results),
        "kept": 0, "pushed": 0, "reached": 0, "ts": 0, "neb": 0,
    }
    ceiling = document.get("ceiling")
    if ceiling is not None or one_consent(document):
        counts["kept"] = len(chosen(document, ceiling,
                                    bool(document["open_shell"])))
    pushed = reached = neb = found = 0
    for candidate in document["candidates"]:
        folder = Path(tree) / f"c{candidate['rank']}"
        ecs = sorted(folder.glob("ec-*")) if folder.is_dir() else []
        if not any((ec / "push" / "s1").is_dir() for ec in ecs):
            continue
        pushed += 1
        if any((ec / "target" / "job.inp").is_file() for ec in ecs):
            reached += 1
        if any((ec / "ts" / "job.inp").is_file() for ec in ecs):
            neb += 1
        if any((ec / "ts" / "job.inp").is_file()
               or (ec / "push" / "ts" / "job.inp").is_file() for ec in ecs):
            found += 1
    counts["pushed"] = pushed
    counts["reached"] = reached
    counts["neb"] = neb
    counts["ts"] = found
    return counts


def measured_minutes(arm, tree, document: dict, pattern: str, default: float,
                     count: int) -> float:
    """A tier's estimated minutes for `count` Candidates: the mean, over the
    Candidates whose jobs of the tier have finished in this folder, of the
    wall time those jobs took together, or `default` minutes a Candidate
    until there are any."""
    reader = chain.Reader(arm, tree)
    per_candidate = []
    for candidate in document["candidates"]:
        base = Path(tree) / f"c{candidate['rank']}"
        if not base.is_dir():
            continue
        seconds, measured = 0.0, False
        for job in sorted(base.glob(pattern)):
            relative = str(job.parent.relative_to(tree))
            document_job = reader.json("show", relative, "--json") or {}
            wall = (document_job.get("job") or {}).get("wall_time_s")
            if isinstance(wall, (int, float)):
                seconds += wall
                measured = True
        if measured:
            per_candidate.append(seconds / 60.0)
    if not per_candidate:
        return default * count
    return sum(per_candidate) / len(per_candidate) * count
