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

# The reader and the rules the chain decides a step by live in the package,
# so `orcamon explore` and the arm read one tree the same way. The encounter
# complex's stage classification is the replaced chain's, which the package no
# longer reads: it lives in `benchmark.stages`, beside the scorer that asks it.
from orcamon.core import bondset

from .stages import (  # noqa: F401 -- re-exported as scorer.<name>
    JOB_FAILED, LIMIT, OUT_OF_SCOPE, STAGES, ec_stage, rank,
)

_EC_DIR = re.compile(r"^ec-(\d+)$")
_CANDIDATE_DIR = re.compile(r"^c(\d+)$")


class ProcessReader:
    """One tree, read through an arm's own `orcamon`.

    An arm is a separate installed tree, scored by its own code, never by the
    code of the session that scores it: each read is the arm's command, run
    as a process with `--json`. It answers what `chain.Reader` answers, so
    `chain.View` and the chain's rules read either; a read the command
    refuses answers None."""

    def __init__(self, arm, tree, timeout: int = 300, no_cache: bool = False):
        self.arm = arm
        self.tree = Path(tree)
        self.timeout = timeout
        self.no_cache = no_cache
        self.env = arm.check_env(self.tree)

    def command(self, *argv, cwd=None, env=None) -> subprocess.CompletedProcess:
        """The arm's `orcamon` run with `argv`, in the tree by default."""
        prefix = ["--no-cache"] if self.no_cache else []
        return subprocess.run([str(self.arm.bin / "orcamon"), *prefix, *argv],
                              cwd=Path(cwd) if cwd is not None else self.tree,
                              env=dict(env) if env is not None else self.env,
                              capture_output=True, text=True, timeout=self.timeout)

    def json(self, *argv):
        """A command's JSON document, or None when the command answers
        nothing readable (a missing job, or one with no geometry yet)."""
        done = self.command(*argv)
        try:
            return json.loads(done.stdout)
        except ValueError:
            return None

    def show(self, job: str):
        return self.json("show", job, "--json")

    def input(self, job: str):
        return self.json("input", job, "--json")

    def geom(self, job: str, point: int | None = None):
        return self.json("geom", job, *(["--point", str(point)] if point is not None else []),
                         "--json")

    def freqs(self, job: str, mode: int | None = None):
        return self.json("freqs", job, *(["--mode", str(mode)] if mode is not None else []),
                         "--json")

    def energies(self, job: str):
        return self.json("energies", job, "--json")

    def sites(self, job: str):
        return self.json("sites", job, "--no-fukui", "--json")

    def exists(self, job: str) -> bool:
        return (self.tree / job / "job.inp").is_file()

    def imaginary(self, job: str):
        """The imaginary modes of a job, or None when it has no frequency
        block (a missing job reads the same way)."""
        document = self.freqs(job)
        if document is None or document.get("imaginary") is None:
            return None
        return document["imaginary"]


class Reader(ProcessReader):
    """A benchmark tree's reader: the removed chain's own reads.

    The package's `Reader` no longer offers them: only a tree the replaced
    chain made has `ec-G/set.json`, a partner draft, or the set's changes
    under a gate. The scorer reads a benchmark tree's chain jobs at its root
    with this reader, and a kept Reaction folder's with `ReactionReader`.
    """

    def set_document(self, ec: str):
        """The EC's resolved set, or None when it has none (not written yet,
        refused, or a schema this orcamon does not read). Read directly: its
        `resolved.changes` are the gate's atoms."""
        try:
            document = json.loads((self.tree / ec / "set.json").read_text())
        except (OSError, ValueError):
            return None
        if not isinstance(document, dict) or document.get("schema") != bondset.SCHEMA:
            return None
        return document if document.get("resolved") else None

    def set_refusal(self, ec: str):
        """The refusal `propose --resolve` printed for this EC, or the one a
        partner set wrote before any EC."""
        paths = []
        if ec:
            paths.append(self.tree / ec / "set.refused")
        paths.append(self.tree / "set.refused")
        paths += sorted(self.tree.glob("c*/set.refused"))
        for path in paths:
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
        """Whether `changes` lists a bond formed or broken between two jobs:
        True, False, or None when the tree cannot answer."""
        document = self.json("changes", one, two, "--json")
        return None if document is None else bool(
            document.get("formed") or document.get("broken"))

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
        """The encounter complexes at a benchmark tree's root: `ec-G`."""
        found = []
        for child in self.tree.iterdir():
            match = _EC_DIR.match(child.name)
            if match and child.is_dir():
                found.append((int(match.group(1)), child.name))
        return [name for _number, name in sorted(found)]


class ReactionReader(Reader):
    """A Reaction folder's reader: its encounter complexes are
    `c<rank>/ec-G/…`, under the Candidate that ran them, and a Candidate's
    refused partner set sits at `c<rank>/set.refused`."""

    def ecs(self) -> list:
        found = []
        for candidate in self.tree.iterdir():
            rank = _CANDIDATE_DIR.match(candidate.name)
            if rank is None or not candidate.is_dir():
                continue
            for child in candidate.iterdir():
                match = _EC_DIR.match(child.name)
                if match and child.is_dir():
                    found.append((int(rank.group(1)), int(match.group(1)),
                                  f"{candidate.name}/{child.name}"))
        return [name for _rank, _number, name in sorted(found)]


def route_records(tree, document: dict) -> list:
    """The route's finished saddles with the reaction their IRC ends show, as
    the scoring reads them. A saddle whose ends could not be read has no
    reaction and is not here."""
    from orcamon.core import explore_records, explore_status

    tree = Path(tree)
    found = []
    for record in explore_records.read_saddles(
            tree, explore_records.kept_for(tree)):
        if record.reaction is None:
            continue
        marks = explore_status.route_marks(tree, document, record)
        if marks.get("reaction") is not None:
            found.append({**record.as_dict(), "reaction": marks["reaction"]})
    return found


def screened_unstable(tree) -> bool:
    """Whether the screen found every Candidate's product unstable. The
    screen is the first tier, so such an entry never reaches a chain stage:
    its stage is `no stable product`."""
    try:
        document = json.loads((Path(tree) / "candidates.json").read_text())
    except (OSError, ValueError):
        return False
    candidates = document.get("candidates") or []
    screened = [item for item in candidates if item.get("screen") is not None]
    return (bool(candidates) and len(screened) == len(candidates)
            and all(not item["screen"]["stable"] for item in screened))


# The stage names and the classification of one encounter complex are the
# replaced chain's, and live beside this scorer (`benchmark.stages`): the
# package no longer reads a tree that chain made.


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


def no_stable_product(entry: dict) -> dict:
    """An entry the screen stopped before the chain: its product did not hold
    its bond graph, so no encounter complex can reach it."""
    return _result(entry, "no stable product",
                   reason="the screen found the product unstable")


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


# The encounter complex's stage classification and the helpers it reads
# are the exploration core's: `score_entry` calls `ec_stage` there.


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
        found = ec_stage(reader, ec, reference, reference_product,
                         sibling_graphs,
                         result=lambda stage, **extra: _result(entry, stage, **extra))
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