"""Score a finished run tree, or a bonds-level input, against the set.

The tree is read through the arm's `orcamon` commands, run in the runner's
isolated environment: `connectivity --list --json` for a complex's bonds,
`geom --json` for its atoms, `freqs --json` for the gate and the endpoint
checks, `energies --json` for a path's rows, `input --json` for a draft's
charge and multiplicity, and `changes --against` for the chain's own Target
check. It also reads two files directly, both of which the arm writes:
`ec-G/set.json`, the Bond-change set resolved to that EC's atoms (the gate
names its atoms from `resolved.changes`), and `ec-G/set.refused`, the message
`propose --resolve` printed when it refused. A refusal saying the EC already
holds the set's product is `barrierless, product reached`; one saying the
complex has reacted into another product is `another reaction`, at the rank
of the step it stopped at; any other is `built failed`. Nothing here starts
ORCA, xtb or CREST.

A run ends in one stage, the most advanced any of its encounter complexes
reached: built failed, no stable product, no barrier, barrierless product
reached, gate failed, endpoints failed, another reaction or hit; a run
record's wall-clock limit or failed job overrides a stage no further than
gate failed. A method that is not a hit names the TS job it read and, for
every passing TS, its bond changes.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from . import cgr

# Most advanced last: a run's stage is the furthest any EC reached.
STAGES = ("built failed", "no stable product", "no barrier",
          "barrierless, product reached", "gate failed", "endpoints failed",
          "another reaction", "hit")
OUT_OF_SCOPE = "out of scope"
LIMIT = "limit"
JOB_FAILED = "job failed"

# The refusal `propose --resolve` prints for an EC whose own optimisation has
# already formed the set's product: that EC reached the product without a
# barrier (#283).
PRODUCT_REACHED = "already holds the set's product"

# The refusal for an EC whose bonds are neither the partners' nor the set's
# product: the pair reacted on its own into another product, which the refusal
# names (#297). Its stage is another reaction, ranked where its chain stopped,
# at the resolved set, so an EC that went further wins.
REACTED = "the complex has reacted"
_NAMED_BOND = re.compile(r"([A-Z][a-z]?)\d+\u2013([A-Z][a-z]?)\d+")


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

# An endpoint's leftover imaginary mode under this is a loose complex's soft
# mode, xtb's flat surface rather than a saddle: the endpoint still counts as
# a minimum, and the arm names the mode (#284).
SOFT_MODE = 50.0   # cm-1

_EC_DIR = re.compile(r"^ec-(\d+)$")


def mode_moves_the_set(rows, pairs) -> bool:
    """Whether a TS mode moves the set: both atoms of one change among the
    atoms `freqs --mode` lists, or a mode led by a hydrogen a change moves.
    A hydrogen transfer's mode is the hydrogen's own: the heavy atoms it moves
    between barely move, and the listing can leave them out (#284)."""
    listed = [row.get("atom") for row in rows]
    if any(one in listed and other in listed for one, other in pairs):
        return True
    if not rows:
        return False
    lead = max(rows, key=lambda row: row.get("relative") or 0.0)
    return lead.get("element") == "H" and any(lead.get("atom") in pair for pair in pairs)


def stiff_modes(imaginary) -> list:
    """The imaginary modes a minimum may not keep: those of SOFT_MODE or more."""
    return [mode for mode in imaginary or [] if abs(mode["cm1"]) >= SOFT_MODE]


def rank(stage: str) -> int:
    return STAGES.index(stage) if stage in STAGES else -1


class Reader:
    """One tree, read through one arm's `orcamon`."""

    def __init__(self, arm, tree, timeout: int = 300):
        self.arm = arm
        self.tree = Path(tree)
        self.timeout = timeout
        self.env = arm.check_env(self.tree)

    # -- the one way the tree is read -------------------------------------

    def command(self, *argv) -> subprocess.CompletedProcess:
        return subprocess.run([str(self.arm.bin / "orcamon"), *argv],
                              cwd=self.tree, env=self.env, capture_output=True,
                              text=True, timeout=self.timeout)

    def json(self, *argv):
        """A command's JSON document, or None when the command answers
        nothing readable (a missing job, or one with no geometry yet)."""
        done = self.command(*argv)
        try:
            return json.loads(done.stdout)
        except ValueError:
            return None

    def exists(self, job: str) -> bool:
        return (self.tree / job / "job.inp").is_file()

    # -- the set, which the arm wrote -------------------------------------

    def set_document(self, ec: str):
        """The EC's resolved set, or None when it has none (not written yet,
        or refused). Read directly: its `resolved.changes` are the gate's
        atoms."""
        try:
            document = json.loads((self.tree / ec / "set.json").read_text())
        except (OSError, ValueError):
            return None
        return document if document.get("resolved") else None

    def set_refusal(self, ec: str):
        """The refusal `propose --resolve` printed for this EC, or the one
        the partner set's `propose --mapped` printed before any EC."""
        for path in (self.tree / ec / "set.refused", self.tree / "set.refused"):
            try:
                text = path.read_text().strip()
            except OSError:
                continue
            if text:
                return text
        return None

    def match(self, one: str, two: str, setpath: str):
        """`changes --against` on two jobs: True for a match, False for
        another reaction, None when the tree cannot answer."""
        if not self.exists(one) or not self.exists(two):
            return None
        done = self.command("changes", one, two, "--against", setpath)
        text = done.stdout or ""
        if "match: the planned reaction" in text:
            return True
        if "mismatch: another reaction" in text:
            return False
        return None

    def moved(self, one: str, two: str):
        """`changes` on two jobs: True when it lists a bond formed or broken,
        False when it lists none, None when the tree cannot answer."""
        if not self.exists(one) or not self.exists(two):
            return None
        document = self.json("changes", one, two, "--json")
        if document is None:
            return None
        return bool(document.get("formed") or document.get("broken"))

    # -- the facts a decision is made from --------------------------------

    def partner_drafts(self) -> list:
        folder = self.tree / "partners"
        if not folder.is_dir():
            return []
        return [f"partners/{child.name}" for child in sorted(folder.iterdir())
                if child.is_dir() and (child / "job.inp").is_file()]

    def charge_and_mult(self, job: str):
        """A job's charge and multiplicity: the input's own, or its total
        layer's for a multilayer input."""
        document = self.json("input", job, "--json")
        if document is None:
            return None, None
        data = document.get("input") or {}
        if data.get("multilayer"):
            total = (data.get("layers") or {}).get("total")
            if total:
                return total.get("charge"), total.get("mult")
        return data.get("charge"), data.get("mult")

    def bonds(self, job: str):
        document = self.json("connectivity", job, "--list", "--json")
        if document is None or not isinstance(document.get("current"), list):
            return None
        return [tuple(sorted(bond["atoms"])) for bond in document["current"]]

    def elements(self, job: str):
        document = self.json("geom", job, "--json")
        if document is None or not isinstance(document.get("atoms"), list):
            return None
        return [atom[0] for atom in document["atoms"]]

    def imaginary(self, job: str):
        """The imaginary modes of a job, or None when it has no frequency
        block (a missing job reads the same way, as `freq_missing` does)."""
        document = self.json("freqs", job, "--json")
        if document is None or document.get("imaginary") is None:
            return None
        return document["imaginary"]

    def mode_rows(self, job: str, mode: int):
        """The atoms `freqs --mode` lists for a mode, each with its element
        and relative displacement, or None when it cannot answer."""
        document = self.json("freqs", job, "--mode", str(mode), "--json")
        if document is None:
            return None
        atoms = (document.get("mode") or {}).get("atoms")
        if not isinstance(atoms, list):
            return None
        return atoms

    def scan_rows(self, job: str):
        document = self.json("energies", job, "--json")
        if document is None or not isinstance(document.get("rows"), list):
            return None
        return document["rows"]

    def measure(self, job: str, one: int, other: int):
        """A distance in a job's geometry: the drift rule's one reading."""
        document = self.json("measure", job, str(one), str(other), "--json")
        return None if document is None else document.get("value")

    def ecs(self) -> list:
        found = []
        for child in self.tree.iterdir():
            match = _EC_DIR.match(child.name)
            if match and child.is_dir():
                found.append((int(match.group(1)), child.name))
        return [name for _number, name in sorted(found)]


def _result(entry: dict, stage: str, **extra) -> dict:
    reached = extra.pop("reached", stage)
    result = {
        "entry": entry["id"],
        "pair_key": entry["pair_key"],
        "verdict": stage,
        "stage": stage,
        "ts": None,
        "reacting_pair": None,
        "product_graph_matches": None,
        "other_changes": [],
        "reason": None,
        "job": None,
        "sibling": None,
        "target": None,
        "resumed": False,
        "reached": reached,
    }
    result.update(extra)
    return result


# --------------------------------------------------------------------------
# The stages, from the least advanced up
# --------------------------------------------------------------------------

def built_failed(entry: dict, reader: Reader) -> dict | None:
    """A missing partner draft, or drafts whose summed charge or whose
    multiplicity disagrees with the set's: named, never corrected. The charge
    is the two partners' sum, so an ion pair is one entry's charge."""
    drafts = reader.partner_drafts()
    wanted = len(entry["smiles"])
    if len(drafts) < wanted:
        return _result(entry, "built failed",
                       reason=f"a partner draft is missing: {len(drafts)} of {wanted}")
    charges = []
    for draft in drafts[:wanted]:
        charge, mult = reader.charge_and_mult(draft)
        if charge is None or mult is None:
            return _result(entry, "built failed",
                           reason=f"{draft}: its charge and multiplicity cannot be read")
        charges.append(charge)
        if mult != entry["multiplicity"]:
            return _result(entry, "built failed",
                           reason=f"{draft}: multiplicity {mult} (orcamon) vs "
                                  f"{entry['multiplicity']} (set)")
    if sum(charges) != entry["charge"]:
        return _result(entry, "built failed",
                       reason=f"charge {sum(charges)} (orcamon) vs "
                              f"{entry['charge']} (set)")
    return None


def _source(reader: Reader, ec: str, document) -> str:
    """The EC's start S, by the arm's drift rule (one implementation, #288)."""
    from . import arm

    return arm.source_of(ec, document, reader.exists, reader.measure)


def _final_energy(reader: Reader, job: str):
    """A job's final energy, or None when it has no readable energy."""
    rows = reader.scan_rows(job)
    if not rows:
        return None
    return rows[-1].get("energy_eh")


def _no_barrier(reader: Reader, ec: str, document):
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


def _neb_edge(reader: Reader, job: str) -> bool:
    """The NEB path's highest image is its first or its last: the path
    reaches the product with no maximum."""
    if not reader.exists(job):
        return False
    document = reader.json("energies", job, "--json")
    if document is None or document.get("mode") != "neb":
        return False
    rows = document.get("rows") or []
    energies = [row.get("energy_eh") for row in rows]
    if not rows or any(energy is None for energy in energies):
        return False
    top = max(range(len(energies)), key=lambda index: energies[index])
    return top in (0, len(rows) - 1)


def _gate(reader: Reader, job: str, pairs) -> bool:
    """Exactly one imaginary mode of SOFT_MODE or more, with any softer ones
    beside it, and it moves the set (`mode_moves_the_set`) among the 8 atoms
    `freqs --mode` lists by default. A TS with no frequency block does not
    pass."""
    if not pairs:
        return False
    imaginary = reader.imaginary(job)
    stiff = stiff_modes(imaginary)
    if imaginary is None or len(stiff) != 1:
        return False
    rows = reader.mode_rows(job, stiff[0]["mode"])
    if rows is None:
        return False
    return mode_moves_the_set(rows, pairs)


def _endpoint(reader: Reader, ts_job: str, name: str):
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
    if imaginary is None or stiff_modes(imaginary):
        return None
    bonds, elements = reader.bonds(job), reader.elements(job)
    if bonds is None or elements is None:
        return None
    return job, bonds, elements


def _passing_ts(reader: Reader, ec: str, pairs):
    """Every TS job of the EC that passes the gate with the set's atoms: the
    NEB-TS and the push's fallback TS."""
    passing = []
    for job in (f"{ec}/ts", f"{ec}/push/ts"):
        if reader.exists(job) and _gate(reader, job, pairs):
            passing.append(job)
    return passing


def _sibling(graph: cgr.Graph, siblings) -> str | None:
    """The in-scope entry of the pair whose reference CGR is `graph`, or None.
    A TS that does a sibling's reaction is "another reaction" naming it."""
    for sibling in siblings or []:
        if cgr.isomorphic(graph, sibling["graph"]):
            return sibling["id"]
    return None


def _change_pairs(document: dict) -> list:
    """Every changed bond's two atoms in the EC's numbering, in the set's
    order (the Reacting pair first)."""
    return [tuple(pair) for pair in document["resolved"]["changes"]]


def _ec_stage(entry: dict, reader: Reader, ec: str, reference: cgr.Graph,
              reference_product: cgr.Graph, siblings=None):
    """One encounter complex's stage, or None when the chain had not reached
    a stage the scorer can name. The most advanced reachable stage wins."""
    document = reader.set_document(ec)
    if document is None:
        refusal = reader.set_refusal(ec)
        if refusal:
            if PRODUCT_REACHED in refusal:
                return _result(entry, "barrierless, product reached",
                               reason=refusal)
            if REACTED in refusal:
                return _result(entry, "another reaction", reason=refusal,
                               reached="built failed",
                               other_changes=reacted_changes(ec, refusal))
            return _result(entry, "built failed", reason=refusal)
        return None
    pairs = _change_pairs(document)
    reacting = pairs[document["reacting_pair"]] \
        if document.get("reacting_pair") is not None else None
    reacting = list(reacting) if reacting is not None else None
    setpath = f"{ec}/set.json"
    candidates = []

    def offer(result):
        candidates.append(result)

    aligned = f"{ec}/aligned"
    constrained = f"{ec}/aligned-constrained"
    if reader.exists(aligned) and reader.exists(f"{ec}/opt") \
            and reader.match(f"{ec}/opt", aligned, setpath) is True:
        return _result(entry, "barrierless, product reached",
                       reacting_pair=reacting)

    sources = [job for job in (aligned, constrained) if reader.exists(job)]
    target = f"{ec}/target"
    target_match = None
    if sources and reader.exists(target):
        answers = [reader.match(source, target, setpath) for source in sources]
        if any(answer is True for answer in answers):
            target_match = True
        elif any(answer is False for answer in answers):
            target_match = False
    if target_match is False:
        # A reverted Target complex is no stable product, unless a TS takes
        # the entry further: the NEB-TS to another minimum it reverted to, or
        # the push fallback's.
        offer(_result(entry, "no stable product", reacting_pair=reacting,
                      target=False, reason="the Target complex reverted"))
    if target_match is True and _neb_edge(reader, f"{ec}/ts"):
        return _result(entry, "barrierless, product reached",
                       reacting_pair=reacting, target=True)

    if target_match is False:
        # Only a Target complex that reverted to another minimum gets a
        # NEB-TS; one back at S, or a NEB-TS path with no barrier to that
        # minimum, sent the chain to the push fallback alone.
        elsewhere = all(reader.moved(source, target) is True for source in sources)
        named = (f"{ec}/ts", f"{ec}/push/ts") \
            if elsewhere and not _neb_edge(reader, f"{ec}/ts") else (f"{ec}/push/ts",)
    else:
        named = (f"{ec}/ts",)
    ts_jobs = [job for job in named if reader.exists(job)]
    passing = _passing_ts(reader, ec, pairs) if pairs else []
    if target_match is False:
        passing = [job for job in passing if job in named]
    if passing:
        best = _result(entry, "endpoints failed", reacting_pair=reacting,
                       ts=passing[0], target=target_match)
        for ts_job in passing:
            rc = _endpoint(reader, ts_job, "RC")
            pc = _endpoint(reader, ts_job, "PC")
            if rc is None or pc is None:
                continue
            _rc_job, rc_bonds, rc_elements = rc
            _pc_job, pc_bonds, pc_elements = pc
            if len(rc_elements) != len(pc_elements):
                # The two complexes are one system in the same atom order; a
                # different count cannot share one condensed graph.
                continue
            tree = cgr.cgr(rc_elements, rc_bonds, pc_bonds)
            if cgr.isomorphic(tree, reference):
                return _result(entry, "hit", reacting_pair=reacting, ts=ts_job,
                               product_graph_matches=True, target=target_match)
            if rank("another reaction") > rank(best["stage"]):
                matches = cgr.isomorphic(cgr.product(pc_elements, pc_bonds),
                                         reference_product)
                best = _result(entry, "another reaction", reacting_pair=reacting,
                               ts=ts_job, product_graph_matches=matches,
                               sibling=_sibling(tree, siblings), target=target_match,
                               other_changes=[{"ts": ts_job,
                                               **cgr.changes(rc_elements, rc_bonds,
                                                             pc_bonds)}])
        offer(best)
    elif ts_jobs:
        reason = _no_barrier(reader, ec, document) if target_match is True else None
        if reason is not None:
            offer(_result(entry, "no barrier", reacting_pair=reacting,
                          target=target_match, reason=reason))
        else:
            offer(_result(entry, "gate failed", reacting_pair=reacting,
                          target=target_match, reason="no TS passed the gate"))
    if not candidates:
        return None
    return max(candidates, key=lambda result: rank(result["stage"]))


def run_record(tree) -> tuple | None:
    """The `limit` or `failed_job` a run's own `run.json` names, if any."""
    path = Path(tree) / "run.json"
    try:
        document = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    for key, stage in (("limit", LIMIT), ("failed_job", JOB_FAILED)):
        if key in document and document[key] is not None:
            value = document[key]
            if isinstance(value, dict):
                value = value.get("job") or value.get("name") or ""
            return stage, str(value)
    return None


def score_entry(entry: dict, reader: Reader, tree, siblings=None) -> dict:
    """One entry's stage, from its tree. `siblings` names the other in-scope
    entries of the pair, whose reactions a TS that is not this entry's names."""
    if entry["scope"] != "in":
        return _result(entry, OUT_OF_SCOPE, reason=entry.get("reason"))
    failed = built_failed(entry, reader)
    if failed is not None:
        return failed
    refusal = reader.set_refusal("")
    if refusal:
        return _result(entry, "built failed", reason=refusal)
    reference, reference_product = cgr.reference(entry), cgr.reference_product(entry)
    sibling_graphs = [{"id": other["id"], "graph": cgr.reference(other)}
                      for other in (siblings or [])]
    best, targets = None, []
    for ec in reader.ecs():
        found = _ec_stage(entry, reader, ec, reference, reference_product,
                          sibling_graphs)
        if found is None:
            continue
        targets.append(found.get("target"))
        # The furthest the chain got: an EC that reacted before its set was
        # resolved stopped there, whatever its stage is called.
        if best is None or rank(found["reached"]) > rank(best["reached"]):
            best = found
    if best is None:
        best = _result(entry, "no barrier", reason="no encounter complex")
    # True when some EC's Target complex matched its set, False when some EC
    # reached that step and none matched, None when no EC reached it.
    best["target"] = True if True in targets else (
        False if False in targets else None)
    record = run_record(tree)
    if record is not None and rank(best["reached"]) < rank("another reaction"):
        stage, job = record
        best = _result(entry, stage, job=job, reacting_pair=best["reacting_pair"],
                       reason=best["reason"], reached=best["reached"],
                       target=best["target"])
    # A barrierless entry is a hit when the run ends `barrierless, product
    # reached`; for every other entry that stage stays a stage, above
    # `no barrier`.
    if entry.get("barrierless") is True and best["stage"] == "barrierless, product reached":
        best["verdict"] = best["stage"] = "hit"
        best["reached"] = "hit"
    return best


def score_bonds(entry: dict, document: dict) -> dict:
    """One entry scored from a bonds-level input: `elements`, `rc`, `pc`."""
    if entry["scope"] != "in":
        return _result(entry, OUT_OF_SCOPE, reason=entry.get("reason"))
    labels = document["elements"]
    rc = [tuple(sorted(pair)) for pair in document["rc"]]
    pc = [tuple(sorted(pair)) for pair in document["pc"]]
    tree = cgr.cgr(labels, rc, pc)
    if cgr.isomorphic(tree, cgr.reference(entry)):
        return _result(entry, "hit", product_graph_matches=True)
    matches = cgr.isomorphic(cgr.product(labels, pc), cgr.reference_product(entry))
    return _result(entry, "another reaction", product_graph_matches=matches,
                   other_changes=[{"ts": None, **cgr.changes(labels, rc, pc)}])


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------

def _pair_text(pair) -> str:
    return f"(reacting pair {pair[0]} {pair[1]})" if pair else ""


def render_text(results: list) -> str:
    lines = []
    for result in results:
        head = f"{result['entry']}  {result['verdict']}"
        if result.get("ts"):
            head += f"  {result['ts']}"
        if result.get("job"):
            head += f"  {result['job']}"
        if result.get("reacting_pair"):
            head += f"  {_pair_text(result['reacting_pair'])}"
        if (result["verdict"] in (OUT_OF_SCOPE, "built failed",
                                  "no stable product", "no barrier",
                                  "gate failed")
                or (result["verdict"] == "another reaction"
                    and result.get("ts") is None)) and result.get("reason"):
            head += f": {result['reason']}"
        if result.get("sibling"):
            head += f"  (sibling {result['sibling']})"
        if result.get("product_graph_matches") is not None:
            head += ("  (product graph matches: "
                     + ("yes" if result["product_graph_matches"] else "no") + ")")
        if result.get("resumed"):
            head += "  (finished, not re-scored)"
        lines.append(head)
        for change in result.get("other_changes") or []:
            formed = ", ".join(f"{a}-{b}" for a, b in change["formed"])
            broken = ", ".join(f"{a}-{b}" for a, b in change["broken"])
            lines.append(f"    {change['ts'] or 'bonds'}: formed {formed or 'none'}; "
                         f"broken {broken or 'none'}")
    return "\n".join(lines)


def document(results: list, tree=None) -> dict:
    return {"tree": None if tree is None else str(tree), "entries": results}


def read_bonds(path) -> dict:
    document = json.loads(Path(path).read_text())
    for key in ("elements", "rc", "pc"):
        if key not in document:
            raise ValueError(f"{path} has no {key!r}")
    return document
