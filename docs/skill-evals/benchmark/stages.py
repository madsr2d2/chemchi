"""The replaced chain's encounter-complex stages, for the benchmark's scorer.

`chemchi explore` no longer reads a Reaction folder the replaced chain made,
so the stage rules that decide a benchmark entry's verdict live here, beside
the scorer that asks them, and not in the package.

`ec_stage` reads one encounter complex of a recorded tree: its set document,
the jobs the chain wrote under it and, when the caller passes them, the
entry's reference graphs. The most advanced stage the tree can name wins.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from chemchi.core import bondset, chain
from chemchi.core import graph as cgr

# Past its covalent sum + 2.0 A, a forming pair has drifted apart.
DRIFT_LIMIT = 2.0

# A run's stages, least advanced first: the furthest any of its encounter
# complexes reached. A chain that ended on a failed job ranks below a build
# that failed, and its stage names the job and the reason. A stage outside
# the table ranks below every one.
JOB_FAILED = "job failed"
NOT_FINISHED = "not finished"
STAGES = (JOB_FAILED, "built failed", "no stable product", "no barrier",
          "barrierless, product reached", "gate failed", "endpoints failed",
          "another reaction", "hit")
OUT_OF_SCOPE = "out of scope"
LIMIT = "limit"

# A refusal that says the EC already holds the set's product, and one that
# says it has reacted elsewhere: the chain wrote both into the set document.
PRODUCT_REACHED = "already holds the set's product"
REACTED = "the complex has reacted"

# A chain that ended on a failed job: the job and the reason the table names.
JOB_FAILED_FILE = "job.failed"


def rank(stage: str) -> int:
    """A stage's place in `STAGES`, or -1 for a name that is not one."""
    return STAGES.index(stage) if stage in STAGES else -1

_NAMED_BOND = re.compile(r"([A-Z][a-z]?)\d+\u2013([A-Z][a-z]?)\d+")


def _recorded(tree, ec: str, name: str) -> dict | None:
    try:
        document = json.loads((Path(tree) / ec / name).read_text())
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(document, dict) or not document.get("job"):
        return None
    return {"job": str(document["job"]), "reason": str(document.get("reason") or "")}


def read_failure(tree, ec: str) -> dict | None:
    """The failed job an EC's chain ended on: `{"job", "reason"}`, or None."""
    return _recorded(tree, ec, JOB_FAILED_FILE)


def set_elements(document) -> dict:
    """Each EC atom's element, taken from the partner atom its change names:
    an EC is numbered host first, so the partners' own atom order is not the
    EC's."""
    if document is None:
        return {}
    partner_elements = {partner["label"]: partner["elements"]
                        for partner in document["partners"]}
    found = {}
    for change, pair in zip(document["changes"], document["resolved"]["changes"]):
        for atom, index in zip(change["atoms"], pair):
            found[index] = partner_elements[atom[0]][atom[1]]
    return found


def source_of(ec: str, document, finished, measure) -> str:
    """The path's start S: the Aligned EC, or its constrained job when a
    forming pair drifted past its covalent sum + `DRIFT_LIMIT`."""
    aligned = f"{ec}/aligned"
    constrained = f"{ec}/aligned-constrained"
    if document is None:
        return aligned
    if not finished(aligned):
        return constrained if finished(constrained) else aligned
    elements = set_elements(document)
    for change, pair in zip(document["changes"], document["resolved"]["changes"]):
        if change["kind"] != "formed":
            continue
        if change["atoms"][0][0] == change["atoms"][1][0]:
            continue
        distance = measure(aligned, pair[0], pair[1])
        if distance is None:
            continue
        if distance > bondset.covalent_sum(elements[pair[0]], elements[pair[1]]) \
                + DRIFT_LIMIT:
            return constrained
    return aligned


def reacted_changes(ec: str, refusal: str) -> list:
    """A reacted EC's bond changes, as the Another reaction table lists a
    TS's: the element pairs the refusal names as formed and broken."""
    found = re.search(r"formed (.*?) and broke (.*)$", refusal)
    if found is None:
        # The one-bond reading, for a complex whose atoms are not in the
        # partners' order: `the encounter complex's O0–C3 is a bond ...`.
        one = re.search(r"complex's (\S+) is a bond", refusal)
        pairs = _NAMED_BOND.findall(one.group(1)) if one else []
        return [{"ts": f"{ec}/opt", "formed": [list(pair) for pair in pairs],
                 "broken": []}] if pairs else []
    return [{"ts": f"{ec}/opt",
             "formed": [list(pair) for pair in _NAMED_BOND.findall(found.group(1))],
             "broken": [list(pair) for pair in _NAMED_BOND.findall(found.group(2))]}]


def _change_pairs(document: dict) -> list:
    """Every changed bond's two atoms in the EC's numbering, in the set's
    order (the Reacting pair first)."""
    return [tuple(pair) for pair in document["resolved"]["changes"]]


def _final_energy(reader, job: str):
    """A job's final energy, or None when it has no readable energy."""
    rows = reader.scan_rows(job)
    if not rows:
        return None
    return rows[-1].get("energy_eh")


def _source(reader, ec: str, document):
    """The EC's start S, by the chain's own drift rule."""
    return source_of(ec, document, reader.exists, reader.measure)


def _no_barrier(reader, ec: str, document):
    """The push profile's reason for `no barrier` when its highest energy is S
    or its last step, or None when the profile has an interior maximum, a
    step whose energy cannot be read, or no push step at all."""
    profile, step = [], 1
    while reader.exists(f"{ec}/push/s{step}"):
        profile.append(f"{ec}/push/s{step}")
        step += 1
    if not profile:
        return None
    jobs = [_source(reader, ec, document), *profile]
    energies = [_final_energy(reader, job) for job in jobs]
    if any(energy is None for energy in energies):
        return None
    top = max(range(len(energies)), key=lambda index: energies[index])
    if top not in (0, len(energies) - 1):
        return None
    if top == 0:
        return "the push profile's highest energy is S"
    return "the push profile's highest energy is its last step"




def _stable_endpoint(reader, ts_job: str, name: str):
    """The endpoint's bonds and elements, from its `-2` re-optimisation when
    it exists: None when the job is missing, keeps an imaginary mode of
    SOFT_MODE or more, or cannot be read."""
    job = None
    for candidate in (f"{ts_job}/{name}-2", f"{ts_job}/{name}"):
        if reader.exists(candidate):
            job = candidate
            break
    if job is None:
        return None
    imaginary = reader.imaginary(job)
    if imaginary is None or chain.stiff_modes(imaginary):
        return None
    bonds, elements = reader.bonds(job), reader.elements(job)
    if bonds is None or elements is None:
        return None
    return job, bonds, elements


def _passing_ts(reader, ec: str, pairs):
    """Every TS job of the EC that passes the gate with the set's atoms: the
    NEB-TS and the push's fallback TS."""
    view = chain.View(reader)
    return [job for job in (f"{ec}/ts", f"{ec}/push/ts")
            if chain.gate(view, job, pairs)]


def _sibling(graph, siblings) -> str | None:
    """The in-scope entry of the pair whose reference CGR is `graph`, or None.
    A TS that does a sibling's reaction is "another reaction" naming it."""
    for sibling in siblings or []:
        if cgr.mapping(graph, sibling["graph"]) is not None:
            return sibling["id"]
    return None


def _element_changes(labels, rc_bonds, pc_bonds) -> dict:
    """The tree's bond changes as element pairs, for a TS that is not a hit."""
    rc = {tuple(sorted(pair)) for pair in rc_bonds}
    pc = {tuple(sorted(pair)) for pair in pc_bonds}

    def pairs(items):
        return sorted((labels[i], labels[j]) for i, j in items)

    return {"formed": pairs(pc - rc), "broken": pairs(rc - pc)}


def ec_stage(reader, ec: str, reference=None, reference_product=None,  # noqa: C901, PLR0912, PLR0913, PLR0915
             siblings=None, result=None):
    """One encounter complex's stage, or None when the chain had not reached a
    stage that can be named. The most advanced reachable stage wins.

    `result` builds the caller's own answer (`scorer._result(entry, ...)`);
    without it the answers are plain dicts holding the stage. `reference` and
    `reference_product` are the benchmark entry's graphs: without them a TS
    that read both endpoints is `hit`, since no reference says otherwise."""
    def answer(stage: str, **extra):
        if result is not None:
            return result(stage, **extra)
        return {"stage": stage, **extra}

    document = reader.set_document(ec)
    if document is None:
        refusal = reader.set_refusal(ec)
        if refusal:
            if PRODUCT_REACHED in refusal:
                return answer("barrierless, product reached", reason=refusal)
            if REACTED in refusal:
                return answer("another reaction", reason=refusal,
                              reached="built failed",
                              other_changes=reacted_changes(ec, refusal))
            return answer("built failed", reason=refusal)
        return None
    pairs = _change_pairs(document)
    reacting = list(pairs[0]) if pairs else None
    setpath = f"{ec}/set.json"
    candidates = []

    def offer(item):
        candidates.append(item)

    # A job still running or killed means nothing has ended this chain, so it
    # comes before every stage: the jobs around it say nothing yet (#316). A
    # caller that builds its own answer is the benchmark's scorer, whose arm
    # accounts for its failures in `run.json` and must keep its own stage: it
    # reads the recorded failure and sees no unfinished job (#322).
    failed = ended = fallback = None
    if result is None:
        failed, unfinished, ended, fallback = _chain_state(reader, ec)
        if unfinished is not None:
            return answer(NOT_FINISHED, job=unfinished["job"],
                          status=unfinished["status"])
        if failed is not None and _neb_concluded(reader, ec, failed["job"]):
            failed = None

    aligned = f"{ec}/aligned"
    constrained = f"{ec}/aligned-constrained"
    if reader.exists(aligned) and reader.exists(f"{ec}/opt") \
            and reader.match(f"{ec}/opt", aligned, setpath) is True:
        return answer("barrierless, product reached", reacting_pair=reacting)

    sources = [job for job in (aligned, constrained) if reader.exists(job)]
    target = f"{ec}/target"
    target_match = None
    if sources and reader.exists(target):
        answers = [reader.match(source, target, setpath) for source in sources]
        if any(value is True for value in answers):
            target_match = True
        elif any(value is False for value in answers):
            target_match = False
    if target_match is False:
        # A reverted Target complex is no stable product, unless a TS takes
        # the entry further: the NEB-TS to another minimum it reverted to, or
        # the push fallback's.
        offer(answer("no stable product", reacting_pair=reacting,
                     target=False, reason="the Target complex reverted"))
    # Only a NEB-TS that finished has said its path has no barrier, as the
    # chain reads it: a crashed one's partial path is no result (#316).
    if target_match is True and (ended is None or f"{ec}/ts" in ended):
        return answer("barrierless, product reached", reacting_pair=reacting,
                      target=True)

    if target_match is False:
        # Only a Target complex that reverted to another minimum gets a
        # NEB-TS; one back at S, or a NEB-TS path with no barrier to that
        # minimum, sent the chain to the push fallback alone.
        elsewhere = all(reader.moved(source, target) is True for source in sources)
        named = ((f"{ec}/ts", f"{ec}/push/ts") if elsewhere
                 else (f"{ec}/push/ts",))
    else:
        named = (f"{ec}/ts",)
    if (Path(reader.tree) / ec / "neb.concluded").is_file() \
            and f"{ec}/push/ts" not in named:
        # The NEB-TS crashed and the fallback answered for it: that TS job is
        # the one a gate failure names, whatever the Target complex held.
        named = (*named, f"{ec}/push/ts")
    passing = _passing_ts(reader, ec, pairs) if pairs else []
    # The fallback's jobs are the chain's only while its NEB-TS has not passed
    # or found no barrier, the case returned above: a retried NEB-TS can leave
    # an older killed fallback that no `--ts` will run again (#316).
    if fallback is not None and f"{ec}/ts" not in passing:
        return answer(NOT_FINISHED, job=fallback["job"],
                      status=fallback["status"])
    # Only a chain with no passing TS can end on a failed job (#322).
    if passing:
        failed = ended = None
    elif result is not None:
        failed = _recorded_failure(reader, ec)
        if failed is not None and _neb_concluded(reader, ec, failed["job"]):
            failed = None
    failed_job = failed["job"] if failed is not None else None
    ts_jobs = [job for job in named
               if reader.exists(job) and job != failed_job
               and (ended is None or job in ended)]
    if target_match is False:
        passing = [job for job in passing if job in named]
    if passing:
        best = answer("endpoints failed", reacting_pair=reacting,
                      ts=passing[0], target=target_match)
        for ts_job in passing:
            rc = _stable_endpoint(reader, ts_job, "RC")
            pc = _stable_endpoint(reader, ts_job, "PC")
            if rc is None or pc is None:
                continue
            _rc_job, rc_bonds, rc_elements = rc
            _pc_job, pc_bonds, pc_elements = pc
            if len(rc_elements) != len(pc_elements):
                # The two complexes are one system in the same atom order; a
                # different count cannot share one condensed graph.
                continue
            tree = cgr.cgr(rc_elements, rc_bonds, pc_bonds)
            if reference is None or cgr.mapping(tree, reference) is not None:
                return answer("hit", reacting_pair=reacting, ts=ts_job,
                              product_graph_matches=(None if reference is None
                                                     else True),
                              target=target_match)
            if rank("another reaction") > rank(best["stage"]):
                # The product alone: every edge unlabelled, so it compares
                # with the reference product by its atoms and bonds.
                pc_graph = cgr.graph(pc_elements, [
                    (i, j, "") for i, j in
                    {tuple(sorted(pair)) for pair in pc_bonds}])
                matches = (None if reference_product is None else
                           cgr.mapping(pc_graph, reference_product) is not None)
                best = answer("another reaction", reacting_pair=reacting,
                              ts=ts_job, product_graph_matches=matches,
                              sibling=_sibling(tree, siblings), target=target_match,
                              other_changes=[{"ts": ts_job,
                                              **_element_changes(rc_elements, rc_bonds,
                                                                 pc_bonds)}])
        offer(best)
    elif failed is not None:
        # A chain that ended on a failed job without a passing TS is job
        # failed, whatever its other jobs reached: never gate failed or no
        # stable product (#321). Its `ts` is the TS job that ended it, when
        # one did.
        return answer(JOB_FAILED, job=failed["job"],
                      reason=failed["reason"] or "failed",
                      ts=(failed["job"]
                          if failed["job"].endswith("/ts") else None))
    elif ts_jobs:
        reason = _no_barrier(reader, ec, document) if target_match is True else None
        if reason is not None:
            offer(answer("no barrier", reacting_pair=reacting,
                         target=target_match, reason=reason, ts=ts_jobs[0]))
        else:
            offer(answer("gate failed", reacting_pair=reacting,
                         target=target_match, reason="no TS passed the gate",
                         ts=ts_jobs[0]))
    if not candidates:
        return None
    return max(candidates, key=lambda item: rank(item["stage"]))


def _neb_concluded(reader, ec: str, job: str) -> bool:
    """Whether the push fallback concluded this EC after its NEB-TS failed,
    so that failure is not the EC's stage (the job's record stays for the
    table)."""
    if not job.endswith("/ts") or not (Path(reader.tree) / ec / "neb.concluded").is_file():
        return False
    return True


def _recorded_failure(reader, ec: str) -> dict | None:
    """The scorer's reading of a failed job: the EC's record, while its job is
    still there and did not finish. The benchmark's arm records the failures
    it accepts in `run.json` and `job.failed` (#322)."""
    found = read_failure(reader.tree, ec)
    if found is not None and reader.exists(found["job"]) \
            and _job_status(reader, found["job"]) != "finished":
        return found
    return None


def _job_status(reader, job: str) -> str:
    """A job's status word from `show`, or "absent" when it cannot answer."""
    document = reader.json("show", job, "--json") or {}
    return ((document.get("job") or {}).get("status")) or "absent"


def _chain_state(reader, ec: str) -> tuple:
    """How an EC's own chain jobs stand, each classified by `chain.job_end`:
    `(failed, unfinished, finished, fallback)`. `failed` is the first job, in
    chain order, whose output shows an ORCA error; `unfinished` the furthest
    job outside the push fallback that is running or was killed, wherever it
    sits (then `failed` is not the EC's answer); `finished` the set of
    finished jobs; `fallback` the furthest such job of the push fallback,
    which `ec_stage` weighs once it knows whether the NEB-TS passed. A failure
    record may add a reason, never change what the job says (#323)."""
    view = chain.View(reader)
    ends = [(job, chain.job_end(view, job)) for job in _chain_jobs(reader, ec)]
    record = read_failure(reader.tree, ec)
    finished = {job for job, end in ends if end.kind == "finished"}
    unfinished = fallback = None
    for job, end in reversed(ends):
        if end.kind not in ("running", "killed"):
            continue
        state = {"job": job, "status": end.status}
        if job != f"{ec}/push/ts" and not job.startswith(f"{ec}/push/ts/"):
            unfinished = state
            break
        fallback = fallback or state
    failed = None
    for job, end in ends:
        if end.kind == "failed":
            reason = end.reason or (record["reason"] if record is not None
                                    and record["job"] == job else "")
            failed = {"job": job, "reason": reason or "failed"}
            break
    return failed, unfinished, finished, fallback


# The chain's own jobs under an EC, in the order the chain reaches them.
_JOB_PLACES = {"opt": 0, "aligned-constrained": 2, "aligned": 3, "target": 5,
               "ts": 6, "push/ts": 7}
_ENDPOINTS = ("irc", "RC", "PC", "RC-2", "PC-2")
_STEP_DIRS = (("align", 1), ("push", 4))


def _job_place(job: str, ec: str) -> tuple:
    """Where a chain job sits in its EC's chain, for ordering a scan."""
    rest = job[len(ec) + 1:]
    if rest in _JOB_PLACES:
        return (_JOB_PLACES[rest], 0)
    parts = rest.split("/")
    for name, place in _STEP_DIRS:
        if len(parts) == 2 and parts[0] == name and re.fullmatch(r"s\d+", parts[1]):
            return (place, int(parts[1][1:]))
    for prefix, place in (("ts", 8), ("push/ts", 9)):
        if rest.startswith(prefix + "/") and rest[len(prefix) + 1:] in _ENDPOINTS:
            return (place, _ENDPOINTS.index(rest[len(prefix) + 1:]))
    return (10, 0)


def _chain_jobs(reader, ec: str) -> list:
    """The jobs the chain itself writes under an EC that hold an input, in
    chain order: `opt`, the align steps, `aligned-constrained`, `aligned`,
    `push/sN`, `target`, `ts`, `push/ts`, and the endpoints and their
    retries. Any other folder -- a job moved aside as `ts.crashed`, a
    superseded `-unheld-N` redo, a refused one -- is not the EC's (#323)."""
    names = list(_JOB_PLACES)
    names += [f"{prefix}/{side}" for prefix in ("ts", "push/ts")
              for side in _ENDPOINTS]
    for directory, _place in _STEP_DIRS:
        try:
            entries = (reader.tree / ec / directory).iterdir()
            names += [f"{directory}/{path.name}" for path in entries
                      if re.fullmatch(r"s\d+", path.name)]
        except OSError:
            continue
    jobs = [f"{ec}/{name}" for name in names if reader.exists(f"{ec}/{name}")]
    return sorted(jobs, key=lambda job: (_job_place(job, ec), job))
