"""`chemchi pot`: the one exploration interface, for a single step and for a
multi-step mechanism search (`pot.json`).

`pot propose` writes a step's Candidates, `pot ts` plans and searches a
step, `pot species` lists its species, `pot status DIR STEP` prints the
step's Candidates and `pot prune` finishes a step; the other actions manage
the pot's document. A pot's steps are the folders under it holding a step
document, found where they lie.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from ...core import pot_branch as pbranch
from ...core import pot_frontier as pfrontier
from ...core import pot_manifest as pmanifest
from ...core import pot_prep as pprep
from ...core import pot_provenance as pprov
from ...core import pot_prune as pprune
from ...core import pot_records
from ...core.pot_shared import STEP_FILE
from ...core import pot_route as proute
from ...core import pot_target as ptarget
from ...core import pot_thermo as pthermo
from ...core.pot_folder import ReactionFolder
from ...core.pot_graph import PotGraph
from ...core.pot_runtime import PotStepRequest
from ...core.pot_shared import PotStepError
from . import _pot_lines as pot_lines
from . import _pot_propose as pot_propose
from . import _pot_step as pot_step
from ._shared import (
    Answer,
    Command,
    Common,
    Formatter,
    Kind,
    Result,
    UsageError,
    common,
    output,
    read_common,
)

NAME = "pot"
HELP = "explore a reaction: propose, plan and search one step, and manage a multi-step pot"
EXAMPLE = "chemchi pot status my_pot"


def _sub_output(p: argparse.ArgumentParser) -> None:
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                   help="print one JSON document instead of text")
    p.add_argument("--max-lines", type=int, default=argparse.SUPPRESS,
                   metavar="N", help="cap on text output lines")


def _add_sub(sub: argparse._SubParsersAction, name: str,
             help_text: str) -> argparse.ArgumentParser:
    p = sub.add_parser(name, help=help_text, description=help_text,
                       formatter_class=Formatter)
    common(p, suppress=True)
    _sub_output(p)
    return p


def _add_condition_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--solvent", metavar="NAME",
                   help="reaction solvent (e.g. water, thf, or none)")
    p.add_argument("--temperature", type=float, metavar="K",
                   help="reaction temperature in Kelvin (default: 298.15)")
    p.add_argument("--medium", choices=pmanifest.MEDIUM_KINDS,
                   metavar="MEDIUM",
                   help="acid-base medium: acidic, neutral, or basic")
    p.add_argument("--ph", type=float, metavar="PH",
                   help="solution pH (optional)")
    p.add_argument("--reagent", action="append", metavar="SPEC",
                   help="add or update a reagent: NAME[:ROLE]=SMILES or "
                        "NAME[:ROLE]=@JOB (repeatable; roles such as "
                        + ", ".join(pmanifest.REAGENT_ROLES) + ")")
    p.add_argument("--acid-ref", metavar="REF",
                   help="custom reference acid SMILES or job path for isodesmic pKa")
    p.add_argument("--base-ref", metavar="REF",
                   help="custom reference conjugate base SMILES or job path")
    p.add_argument("--ref-pka", type=float, metavar="PKA",
                   help="pKa of the custom acid_ref / base_ref pair")


def _add_explore_common_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--ceiling", type=float, metavar="KJ",
                   help="highest barrier in kJ/mol the search looks for (default: 150)")
    p.add_argument("--starts", type=int, metavar="N",
                   help="how many starts each Candidate gets: Aligned ECs from that "
                        "many conformer pairs of two partners, pool members of one "
                        "molecule (default: 2, or 3 for one molecule), stored in "
                        "step.json")
    p.add_argument("--crest-ok", action="append", metavar="A|B|all",
                   help="consent to run this conformer search (repeatable)")
    p.add_argument("--crest-floor", type=int, metavar="N",
                   help="fewest conformers a conformer search must hold")
    p.add_argument("--refresh-crest", action="append", metavar="A|B|all",
                   help="re-run this conformer search (repeatable)")
    p.add_argument("--orca", metavar="PATH", help="the ORCA binary")
    p.add_argument("--xtb", metavar="PATH", help="the xtb binary")
    p.add_argument("--crest", metavar="PATH", help="the CREST binary")
    p.add_argument("--cores", type=int, metavar="N",
                   help="single-core xtb workers (on hybrid CPUs, stay within fast P-cores or their SMT threads)")


def _add_manifest_subparsers(sub: argparse._SubParsersAction) -> None:
    p_init = _add_sub(sub, "init", "initialize a new pot directory with pot.json")
    p_init.add_argument("folder", metavar="POT_DIR",
                        help="the pot directory to create or initialize")
    p_init.add_argument("--name", metavar="NAME",
                        help="pot name (default: directory name)")
    _add_condition_flags(p_init)

    p_cond = _add_sub(sub, "conditions", "view or update the conditions in pot.json")
    p_cond.add_argument("folder", metavar="POT_DIR",
                        help="the pot directory holding pot.json")
    _add_condition_flags(p_cond)
    p_cond.add_argument("--remove-reagent", action="append", metavar="NAME",
                        help="remove a named reagent from the conditions (repeatable)")
    p_cond.add_argument("--clear-ref", action="store_true",
                        help="clear custom acid_ref / base_ref / ref_pka")
    p_cond.add_argument("--clear", action="store_true",
                        help="remove the entire conditions section")

    p_target = _add_sub(sub, "target", "store or evaluate the pot Target")
    p_target.add_argument("folder", metavar="POT_DIR",
                          help="the pot directory")
    p_target.add_argument("--motif", metavar="MOTIF",
                          help="Motif to search (describe catalogue name or raw SMARTS)")
    p_target.add_argument("--smiles", metavar="SMILES",
                          help="exact species SMILES to search")
    p_target.add_argument("--mult", type=int, metavar="M",
                          help="with --smiles: spin multiplicity (default: 1)")

    p_add = _add_sub(sub, "add", "register state or supplied jobs, or prep edges")
    p_add.add_argument("folder", metavar="POT_DIR", help="the pot directory")
    p_add.add_argument("members", nargs="*", metavar="JOB",
                       help="state or supplied job directories (a step is found, "
                            "not registered)")
    p_add.add_argument("--no-walk", action="store_true",
                       help="do not walk provenance to pull ancestor folders")
    p_add.add_argument("--edge", choices=pmanifest.PREP_KINDS, metavar="KIND",
                       help="declare a preparation edge ("
                            + ", ".join(pmanifest.PREP_KINDS) + ")")
    p_add.add_argument("--from", dest="from_ref", metavar="REF",
                       help="with --edge: parent geometry, job, or JOB:POINT")
    p_add.add_argument("--to", dest="to_ref", metavar="REF",
                       help="with --edge: child geometry, job, or JOB:POINT")
    p_add.add_argument("--job", metavar="DIR",
                       help="with --edge: state job folder that produced the child")
    p_add.add_argument("--reason", metavar="TEXT", default="",
                       help="with --edge: short note describing the preparation")

    p_status = _add_sub(sub, "status",
                        "inspect a pot, or one step's Candidates, grids and saddles")
    p_status.add_argument("folder", metavar="POT_DIR",
                          help="the pot directory, or a Reaction folder")
    p_status.add_argument("step", nargs="?", metavar="STEP_DIR",
                          help="a step of the pot: print its Candidates' outcomes")
    p_status.add_argument("--all", action="store_true",
                          help="with a step: print every Candidate's row and "
                               "every grid's line")
    p_status.add_argument("--grids", action="store_true",
                          help="with a step: print one line per grid instead "
                               "of the one-line summary")

    p_prop = _add_sub(sub, "propose",
                      "write a step's Bond-change set or its ranked Candidates")
    pot_propose.add_arguments(p_prop)


def _add_query_and_step_subparsers(sub: argparse._SubParsersAction) -> None:
    p_front = _add_sub(sub, "frontier", "list open intermediates, kinetic warnings and pairings")
    p_front.add_argument("folder", metavar="POT_DIR", help="the pot directory")
    p_front.add_argument("--all", action="store_true",
                         help="include already-branched and unreached species")
    p_front.add_argument("--ceiling", type=float, metavar="KJ",
                         help="hide intermediates above this barrier in kJ/mol")
    p_front.add_argument("--top", type=int, metavar="N",
                         help="show at most N intermediates")
    p_front.add_argument("--sort", choices=("barrier", "target"), default="barrier",
                         help="sort by minimax barrier (default) or Target proximity")

    p_branch = _add_sub(sub, "branch",
                        "extract a verified species as a new step partner and record its prep edge")
    p_branch.add_argument("folder", metavar="POT_DIR", help="the pot directory")
    p_branch.add_argument("species", metavar="SP_ID",
                          help="verified species id (sp_<16hex>) to branch from")
    p_branch.add_argument("step", metavar="STEP_DIR",
                          help="target child step directory inside the pot")
    p_branch.add_argument("--partner", metavar="NAME", default="A",
                          help="partner folder name under STEP_DIR/partners/ (default: A)")
    p_branch.add_argument("--strip-spectators", action="store_true",
                          help="remove spectator fragments (solvent and reagents) from the extracted geometry")
    p_branch.add_argument("--charge", type=int, metavar="C",
                          help="override the extracted partner's charge (default: species charge)")
    p_branch.add_argument("--mult", type=int, metavar="M",
                          help="override the extracted partner's multiplicity (default: species multiplicity)")
    p_branch.add_argument("--keywords", metavar="LINE", default="! XTB Opt",
                          help='the partner input\'s keywords line (default: "%(default)s")')
    p_branch.add_argument("--kind", choices=pbranch.BRANCH_EDGE_KINDS, metavar="KIND",
                          help="prep edge kind (default: drop_fragment when spectators are stripped, else add_partner)")
    p_branch.add_argument("--reason", metavar="TEXT", default="",
                          help="optional note on the recorded prep edge")

    p_prep = _add_sub(sub, "check-prep", "score a protonate/deprotonate ensemble at pot pH")
    p_prep.add_argument("folder", metavar="POT_DIR", help="the pot directory")
    p_prep.add_argument("job", metavar="JOB",
                        help="finished CREST protonate or deprotonate job directory")
    p_prep.add_argument("--ph", type=float, metavar="PH",
                        help="override the conditions' pH for this scoring")
    p_prep.add_argument("--xtb", metavar="PATH",
                        help="the xtb binary for on-the-fly reference optimization")

    p_route = _add_sub(sub, "route", "query minimax routes across pot layers")
    p_route.add_argument("folder", metavar="POT_DIR", help="the pot directory")
    p_route.add_argument("--to", dest="to_ref", required=True, metavar="REF",
                         help="target geometry, job, JOB:POINT, or species id")
    p_route.add_argument("--from", dest="from_ref", metavar="REF",
                         help="start geometry, job, or JOB:POINT")
    p_route.add_argument("--xtb", metavar="PATH",
                         help="the xtb binary for on-the-fly prep reference caching")

    p_ts = _add_sub(sub, "ts",
                    "plan one step when needed and run its TS search")
    p_ts.add_argument("folder", metavar="POT_DIR",
                      help="the pot directory, or a Reaction folder")
    p_ts.add_argument("step", nargs="?", metavar="STEP_DIR",
                      help="the step's Reaction folder (default: the pot's only step)")
    p_ts.add_argument("--plan-only", action="store_true",
                      help="stop after the plan and print its counts and consent")
    p_ts.add_argument("--solvent", metavar="NAME",
                      help="ALPB solvent or 'none' (default: the conditions' solvent)")
    p_ts.add_argument("--every-candidate", action="store_true",
                      help="grid every Candidate, not one per Driver set")
    p_ts.add_argument("--pool", action="append", metavar="DIR|PARTNER=DIR",
                      help="use a finished conformer search as the Start pool")
    p_ts.add_argument("--no-irc", action="store_true",
                      help="stop at the merge without running IRC")
    p_ts.add_argument("--irc", choices=("kick", "orca"), default=None,
                      help="endpoint verification: imaginary-mode kick with "
                           "ORCA IRC fallback, or ORCA IRC directly "
                           "(default: kick)")
    p_ts.add_argument("--no-early-stop", action="store_true",
                      help="run every planned grid and every start")
    _add_explore_common_flags(p_ts)

    p_sp = _add_sub(sub, "species", "list one step's verified species")
    p_sp.add_argument("folder", metavar="POT_DIR",
                      help="the pot directory, or a Reaction folder")
    p_sp.add_argument("step", nargs="?", metavar="STEP_DIR",
                      help="the step's Reaction folder (default: the pot's only step)")

    p_prune = _add_sub(sub, "prune",
                       "finish a step (or every finished step in a pot): keep "
                       "saddles as ts-NN, delete the rest")
    p_prune.add_argument("folder", metavar="POT_DIR",
                         help="the pot directory, or a Reaction folder")
    p_prune.add_argument("step", nargs="?", metavar="STEP_DIR",
                         help="one step to prune (omit with POT_DIR to prune "
                              "every finished step)")

    p_thermo = _add_sub(sub, "thermo",
                        "compute quasi-RRHO free-energy barriers on lowest "
                        "unique saddles")
    p_thermo.add_argument("folder", metavar="POT_DIR",
                          help="the pot directory, or a Reaction folder")
    p_thermo.add_argument("--step", metavar="STEP",
                          help="evaluate only this step of the pot")
    p_thermo.add_argument("--cores", type=int, default=1, metavar="N",
                          help="parallel single-core xtb --hess workers (default: 1)")
    p_thermo.add_argument("--xtb", metavar="PATH", help="the xtb binary")


def add_arguments(p: argparse.ArgumentParser) -> None:
    output(p)
    sub = p.add_subparsers(dest="action", metavar="ACTION", required=True)
    _add_manifest_subparsers(sub)
    _add_query_and_step_subparsers(sub)


@dataclass(frozen=True)
class PotRequest:
    """Plain values parsed from the `chemchi pot` command line."""

    common: Common
    action: str
    folder: str
    args: argparse.Namespace


@dataclass(frozen=True)
class PotAnswer(Answer):
    """`pot`'s answer: one subcommand's JSON document and text lines."""

    uncapped: bool = False


def _read(args: argparse.Namespace) -> PotRequest:
    return PotRequest(
        common=read_common(args),
        action=str(args.action),
        folder=str(getattr(args, "folder", "")),
        args=args,
    )


def _render(answer: PotAnswer) -> Result:
    return Result(
        doc=answer.document,
        lines=answer.lines,
        code=answer.code,
        kind=Kind.UNCAPPED if answer.uncapped else Kind.CAPPED,
    )


def _condition_updates(args: argparse.Namespace) -> pmanifest.ConditionUpdates:
    return pmanifest.ConditionUpdates(
        solvent=getattr(args, "solvent", None),
        temperature_k=getattr(args, "temperature", None),
        medium=getattr(args, "medium", None),
        ph=getattr(args, "ph", None),
        add_reagents=tuple(getattr(args, "reagent", None) or ()),
        remove_reagents=tuple(getattr(args, "remove_reagent", None) or ()),
        acid_ref=getattr(args, "acid_ref", None),
        base_ref=getattr(args, "base_ref", None),
        ref_pka=getattr(args, "ref_pka", None),
        clear_ref=bool(getattr(args, "clear_ref", False)),
    )


def _do_init(req: PotRequest) -> PotAnswer:
    pot_dir = Path(req.folder)
    updates = _condition_updates(req.args)
    cond = (pmanifest.build_conditions(None, updates, pot_dir, req.common.root)
            if updates.any() else None)
    manifest = pmanifest.init_manifest(pot_dir, name=req.args.name, conditions=cond)
    manifest_file = str(pmanifest.pot_manifest_path(pot_dir))
    doc: dict[str, object] = {
        "schema": manifest.schema,
        "action": "init",
        "name": manifest.name,
        "folder": str(pot_dir),
        "manifest": manifest_file,
        "conditions": (manifest.conditions.as_dict()
                       if manifest.conditions is not None else None),
    }
    lines = [f"initialized pot {manifest.name}: {manifest_file}"]
    if manifest.conditions is not None:
        lines.extend(pot_lines.conditions_lines(manifest.conditions.as_dict()))
    return PotAnswer(document=doc, lines=lines)


def _conditions_detail_lines(name: str, cond_doc: dict | None) -> list[str]:
    if cond_doc is None:
        return [f"pot {name}: no conditions set"]
    lines = [f"pot {name}:", *pot_lines.conditions_lines(cond_doc)]
    for item in cond_doc.get("reagents") or []:
        source = f"smiles={item['smiles']}" if item.get("smiles") else f"job={item['job']}"
        role = f" [{item['role']}]" if item.get("role") else ""
        lines.append(f"  reagent {item['name']}{role}: {source}")
    return lines


def _do_conditions(req: PotRequest) -> PotAnswer:
    pot_dir = Path(req.folder)
    clear = bool(req.args.clear)
    updates = _condition_updates(req.args)
    if clear and updates.any():
        raise UsageError("pot conditions: --clear cannot be combined with update flags")
    if clear:
        manifest = pmanifest.set_pot_conditions(pot_dir, None)
    elif updates.any():
        current = pmanifest.read_manifest(pot_dir)
        updated = pmanifest.build_conditions(current.conditions, updates, pot_dir,
                                             req.common.root)
        manifest = pmanifest.set_pot_conditions(pot_dir, updated)
    else:
        manifest = pmanifest.read_manifest(pot_dir)
    cond_doc = manifest.conditions.as_dict() if manifest.conditions is not None else None
    doc: dict[str, object] = {
        "schema": manifest.schema,
        "action": "conditions",
        "name": manifest.name,
        "folder": str(pot_dir),
        "conditions": cond_doc,
    }
    return PotAnswer(document=doc, lines=_conditions_detail_lines(manifest.name, cond_doc))


def _do_add(req: PotRequest) -> PotAnswer:
    args = req.args
    if (args.from_ref or args.to_ref or args.job or args.reason) and not args.edge:
        raise UsageError("--from, --to, --job and --reason require --edge")
    edge_spec = ({
        "kind": args.edge,
        "parent": args.from_ref,
        "child": args.to_ref,
        "job": args.job,
        "note": str(args.reason or ""),
    } if args.edge else None)
    result = pprov.add_to_pot(
        req.folder, req.common.root, list(args.members or ()),
        walk=not args.no_walk, edge=edge_spec)
    return PotAnswer(
        document={"action": "add", **result},
        lines=pot_lines.add_lines(result),
    )


def _do_target(req: PotRequest) -> PotAnswer:
    args = req.args
    if args.motif is not None and args.smiles is not None:
        raise UsageError("pot target: --motif and --smiles cannot be combined")
    if args.mult is not None and args.smiles is None:
        raise UsageError("pot target: --mult applies only with --smiles")
    if args.mult is not None and args.mult < 1:
        raise UsageError(f"pot target: --mult must be at least 1, got {args.mult}")
    if args.motif is not None or args.smiles is not None:
        ptarget.store_pot_target(req.folder, motif=args.motif,
                                 smiles=args.smiles, mult=args.mult)
    found = ptarget.query_pot_target(PotGraph.load(req.folder))
    return PotAnswer(
        document={"action": "target", **found},
        lines=pot_lines.target_lines(found),
    )


def _check_prep_lines(doc: dict[str, object]) -> list[str]:
    ref = doc["reference"]
    assert isinstance(ref, dict)
    solvent = doc["solvent"] or "gas"
    lines = [
        f"pot {doc['name']}: check-prep {doc['kind']} {doc['job']} \u00b7 "
        f"{doc['method']} / {solvent} \u00b7 pH {float(doc['ph']):g} \u00b7 "  # type: ignore[arg-type]
        f"T={float(doc['temperature_k']):g} K",  # type: ignore[arg-type]
        f"parent: E={float(doc['parent_energy_eh']):.6f} Eh "  # type: ignore[arg-type]
        f"({doc['parent_energy_source']})",
        f"ref: {ref['label']} (pKa {float(ref['ref_pka']):g}, "
        f"{ref['acid_source']}/{ref['base_source']}) \u00b7 {doc['label']}",
    ]
    sites = doc["sites"]
    assert isinstance(sites, list)
    if not sites:
        lines.append("  (no intact protomers to rank)")
    for site in sites:
        smi = f"  {site['smiles']}" if site.get("smiles") else ""
        lines.append(
            f"  #{site['rank']}  point {site['point']:<2d}  "
            f"\u0394G_prep {site['delta_g_prep_kj']:+7.1f} kJ/mol  "
            f"pKa~{site['pka_est']:5.1f}  "
            f"\u0394E_iso {site['delta_e_iso_kj']:+7.1f} kJ/mol  "
            f"E={site['energy_eh']:.6f} Eh  {site['formula']}{smi}")
    rearranged = doc.get("rearranged") or []
    assert isinstance(rearranged, list)
    if rearranged:
        lines.append("rearranged (excluded from ranking):")
        for item in rearranged:
            smi = f"  {item['smiles']}" if item.get("smiles") else ""
            lines.append(
                f"  point {item['point']:<2d}  "
                f"E={item['energy_eh']:.6f} Eh  {item['formula']}{smi}  "
                f"\u2014 {item['reason']}")
    return lines


def _frontier_notes(row: dict[str, object]) -> list[str]:
    notes: list[str] = []
    probed = row.get("probed_steps")
    if isinstance(probed, int) and probed > 0:
        notes.append(f"probed: {probed} hypothes{'is' if probed == 1 else 'es'}")
    spectators = row.get("spectators") or []
    assert isinstance(spectators, list)
    if spectators:
        notes.append("spectator: " + ", ".join(str(s) for s in spectators))
    motifs = row.get("motifs") or []
    raw_new = row.get("new_motifs") or []
    assert isinstance(motifs, list) and isinstance(raw_new, list)
    new_motifs = set(raw_new)
    if motifs:
        formatted = [f"+{m}" if m in new_motifs else str(m) for m in motifs]
        notes.append("motifs: " + ", ".join(formatted))
    closures = row.get("ring_closures") or []
    assert isinstance(closures, list)
    if closures:
        shown = [str(c["label"]) for c in closures[:3]
                 if isinstance(c, dict) and c.get("label")]
        suffix = f" (+{len(closures) - 3} more)" if len(closures) > 3 else ""
        if shown:
            notes.append("cyclize: " + "; ".join(shown) + suffix)
    prox = row.get("target_proximity")
    if isinstance(prox, dict):
        if prox.get("kind") == "smiles":
            frag = f" ({prox['fragment']})" if prox.get("fragment") else ""
            notes.append(f"target: {prox['summary']}{frag}, "
                         f"\u0394formula: {prox['delta_formula']}")
        elif prox.get("kind") == "motif":
            atoms = prox.get("atom_indices") or []
            assert isinstance(atoms, list)
            atom_str = ",".join(str(i) for i in atoms) if atoms else "-"
            notes.append(f"target: {prox['summary']} (atoms: {atom_str})")
    geom = row.get("geometry")
    if geom:
        notes.append(f"geom: {geom}")
    return notes


def _frontier_row_lines(row: dict[str, object]) -> list[str]:
    h = row["height_kj"]
    de = row["delta_e_kj"]
    h_text = (f"TS {float(h):+.1f} kJ" if isinstance(h, (int, float))
              else str(row["status"]))
    de_text = (f"\u0394E {float(de):+.1f} kJ" if isinstance(de, (int, float))
               else "\u0394E ?")
    frags = row.get("fragments") or []
    assert isinstance(frags, list)
    frag_text = " + ".join(str(f.get("formula") or "?") for f in frags) or str(row["formula"])
    smi = f"  {row['smiles']}" if row.get("smiles") else ""
    status_tag = f"[{row['status']}] " if row["status"] != "open" else ""
    lines = [
        f"  {status_tag}{row['species_id']}  {h_text:<14s}  {de_text:<13s}  "
        f"{frag_text}{smi}"
    ]
    notes = _frontier_notes(row)
    if notes:
        lines.append("    " + " \u00b7 ".join(notes))
    qm = row.get("qm_sites")
    if isinstance(qm, dict) and qm.get("label"):
        lines.append(f"    qm: {qm['label']}")
    lines.extend(pot_step.quality_lines(row.get("quality")))
    return lines


def _frontier_lines(doc: dict[str, object]) -> list[str]:
    counts = doc["counts"]
    assert isinstance(counts, dict)
    lines = [
        f"pot {doc['name']}: frontier \u00b7 {counts['open']} open \u00b7 "
        f"{counts['branched']} branched \u00b7 {counts['unreached']} unreached "
        f"(sort: {doc['sort']})"
    ]
    advisory = doc.get("kinetics_advisory")
    if isinstance(advisory, dict) and advisory.get("message"):
        lines.append(f"kinetics: {advisory['message']}")
    rows = doc["frontier"]
    assert isinstance(rows, list)
    if not rows:
        lines.append("no open reachable intermediates")
    else:
        for row in rows:
            assert isinstance(row, dict)
            lines.extend(_frontier_row_lines(row))
    pairings = doc.get("pairings")
    if isinstance(pairings, list) and pairings:
        lines.append("pairings:")
        for pair in pairings[:3]:
            if not isinstance(pair, dict):
                continue
            lines.append(
                f"  {pair['species_smiles']} + {pair['reagent']} "
                f"({pair['reagent_smiles']})  gap {pair['gap_ev']:.2f} eV  "
                f"soft {pair['softness']:.2f}  from {pair['species_id']}"
            )
    return lines


def _do_frontier(req: PotRequest) -> PotAnswer:
    data = pfrontier.pot_frontier(
        PotGraph.load(req.folder),
        show_all=bool(req.args.all),
        ceiling=req.args.ceiling,
        top=req.args.top,
        sort=str(req.args.sort),
    )
    doc: dict[str, object] = {"action": "frontier", **data}
    return PotAnswer(document=doc, lines=_frontier_lines(data))


def _do_branch(req: PotRequest) -> PotAnswer:
    args = req.args
    options = pbranch.BranchOptions(
        partner=str(args.partner),
        strip_spectators=bool(args.strip_spectators),
        charge=args.charge,
        mult=args.mult,
        keywords=str(args.keywords),
        kind=args.kind,
        reason=str(args.reason or ""),
    )
    result = pbranch.branch_species(
        req.folder, req.common.root, str(args.species), str(args.step), options)
    return PotAnswer(
        document={"action": "branch", **result},
        lines=pot_lines.branch_lines(result),
    )


def _do_check_prep(req: PotRequest) -> PotAnswer:
    scored = pprep.check_prep_ensemble(
        req.folder, req.common.root, req.args.job,
        ph=req.args.ph, xtb=req.args.xtb)
    doc: dict[str, object] = {"action": "check-prep", **scored}
    return PotAnswer(document=doc, lines=_check_prep_lines(scored))


def _do_route(req: PotRequest) -> PotAnswer:
    graph = PotGraph.load(req.folder)
    routed = proute.find_pot_routes(
        graph, req.common.root, req.args.to_ref, from_ref=req.args.from_ref)
    routed = pprep.annotate_route_prep_steps(
        graph, req.common.root, routed, xtb=req.args.xtb)
    return PotAnswer(
        document={"action": "route", **routed},
        lines=pot_lines.route_lines(routed),
    )


def _enclosing_pot(folder: Path) -> Path | None:
    """The nearest folder at or above `folder` holding a pot document."""
    here = folder.resolve()
    for candidate in (here, *here.parents):
        if pmanifest.resolve_manifest_path(candidate) is not None:
            return candidate
    return None


@dataclass(frozen=True)
class _Step:
    """The Reaction folder a step action runs on, and the pot (if any) it
    lies in."""

    folder: Path
    pot: Path | None
    conditions: pmanifest.Conditions | None


def _named_step(pot_dir: Path, root: Path, raw_step: str | None,
                action: str) -> _Step:
    """The step a pot names: STEP_DIR, else the only step found under it."""
    manifest = pmanifest.read_manifest(pot_dir)
    if raw_step is not None:
        return _Step(pmanifest.resolve_step_dir(raw_step, root, pot_dir),
                     pot_dir, manifest.conditions)
    steps = pmanifest.discover_steps(pot_dir)
    if len(steps) == 1:
        return _Step(pot_dir / steps[0], pot_dir, manifest.conditions)
    if not steps:
        raise UsageError(
            f"pot {action}: no folder under {pot_dir} holds {STEP_FILE}; "
            "pass STEP_DIR")
    raise UsageError(
        f"pot {action}: multiple steps in {pot_dir} ({', '.join(steps)}); "
        "pass STEP_DIR")


def _resolve_step(folder: Path, root: Path, raw_step: str | None,
                  action: str) -> _Step:
    """The step an action runs on. A folder holding a pot document names the
    pot and STEP_DIR (or its only step) the step; a Reaction folder with no
    pot document is the step itself, in the pot above it if any."""
    if pmanifest.resolve_manifest_path(folder) is not None:
        return _named_step(folder, root, raw_step, action)
    if raw_step is not None:
        raise UsageError(
            f"pot {action}: {folder} holds no pot.json, so it takes no STEP_DIR: "
            "pass the pot directory and the step, or the Reaction folder alone")
    if not (folder / STEP_FILE).is_file():
        older = pot_records.older_step_record(folder)
        if older is not None:
            raise UsageError(f"pot {action}: {older}")
        raise UsageError(
            f"pot {action}: {folder} holds neither pot.json nor {STEP_FILE}: "
            "write the step's Candidates with `chemchi pot propose`")
    pot = _enclosing_pot(folder.parent)
    conditions = pmanifest.read_manifest(pot).conditions if pot is not None else None
    return _Step(folder, pot, conditions)


def _explore_request(req: PotRequest, folder: Path, solvent: str | None,
                     ) -> PotStepRequest:
    """The tier request `pot ts`, `species` or a step's `status` runs."""
    args = req.args
    return PotStepRequest(
        root=req.common.root,
        liveness=req.common.liveness,
        quiet_after=req.common.quiet_after,
        no_cache=req.common.no_cache,
        folder=str(folder),
        status=req.action == "status",
        all_rows=bool(getattr(args, "all", False)),
        show_grids=bool(getattr(args, "grids", False)),
        plan_only=bool(getattr(args, "plan_only", False)),
        ts=req.action == "ts",
        species=req.action == "species",
        prune=req.action == "prune",
        no_irc=bool(getattr(args, "no_irc", False)),
        irc=getattr(args, "irc", None),
        no_early_stop=bool(getattr(args, "no_early_stop", False)),
        solvent=solvent,
        ceiling=getattr(args, "ceiling", None),
        starts=getattr(args, "starts", None),
        every_candidate=bool(getattr(args, "every_candidate", False)),
        pool=getattr(args, "pool", None),
        crest_ok=getattr(args, "crest_ok", None),
        crest_floor=getattr(args, "crest_floor", None),
        refresh_crest=getattr(args, "refresh_crest", None),
        orca=getattr(args, "orca", None),
        xtb=getattr(args, "xtb", None),
        crest=getattr(args, "crest", None),
        cores=getattr(args, "cores", None),
    )


def _do_step(req: PotRequest) -> PotAnswer:
    step = _resolve_step(Path(req.folder), req.common.root,
                         getattr(req.args, "step", None), req.action)
    solvent = getattr(req.args, "solvent", None)
    if (req.action == "ts" and solvent is None
            and pot_records.read_plan(step.folder) is None
            and step.conditions is not None
            and step.conditions.solvent is not None):
        solvent = step.conditions.solvent
    answer = pot_step.run_step(_explore_request(req, step.folder, solvent))
    return PotAnswer(
        document=answer.document,
        lines=answer.lines,
        code=answer.code,
        uncapped=answer.uncapped,
    )


def _do_status(req: PotRequest) -> PotAnswer:
    folder = Path(req.folder)
    if req.args.step is not None or pmanifest.resolve_manifest_path(folder) is None:
        return _do_step(req)
    if req.args.all or req.args.grids:
        flag = "--all" if req.args.all else "--grids"
        raise UsageError(f"pot status: {flag} applies to a step: "
                         "pass STEP_DIR")
    graph = PotGraph.load(req.folder)
    status = pprov.pot_status(graph)
    status["target"] = ptarget.target_status_summary(graph)
    status["prune"] = pprune.pot_offer(
        req.folder,
        steps=[m.path for m in graph.members if m.kind == "step"],
    )
    return PotAnswer(
        document={"action": "status", **status},
        lines=pot_lines.status_lines(status),
    )


def _do_prune(req: PotRequest) -> PotAnswer:
    folder = Path(req.folder)
    if req.args.step is not None or pmanifest.resolve_manifest_path(folder) is None:
        return _do_step(req)
    try:
        result = pprune.prune_pot(
            folder,
            on_pruned=lambda step_dir, doc: ReactionFolder.open(step_dir, doc).write_species(),
        )
    except PotStepError as exc:
        raise UsageError(f"pot prune: {exc}") from None
    return PotAnswer(
        document={"action": "prune", **result},
        lines=pot_lines.prune_pot_lines(result),
        uncapped=True,
    )


def _do_thermo(req: PotRequest) -> PotAnswer:
    args = req.args
    try:
        data = pthermo.pot_thermo(
            req.folder,
            req.common.root,
            step=args.step,
            cores=int(args.cores),
            xtb=args.xtb,
        )
    except PotStepError as exc:
        raise UsageError(f"pot thermo: {exc}") from None
    return PotAnswer(
        document={"action": "thermo", **data},
        lines=pot_lines.thermo_lines(data),
        uncapped=True,
    )


def _do_propose(req: PotRequest) -> PotAnswer:
    """Write the set or the Candidates; a step's Candidates written inside a
    pot make it one of the pot's steps, with nothing registered."""
    answer = pot_propose.propose_set(pot_propose.read_request(req.args))
    return PotAnswer(document=answer.document, lines=list(answer.lines),
                     uncapped=True)


def _run_pot(req: PotRequest) -> PotAnswer:
    try:
        if req.action in ("ts", "species"):
            return _do_step(req)
        dispatch = {
            "init": _do_init,
            "conditions": _do_conditions,
            "add": _do_add,
            "target": _do_target,
            "status": _do_status,
            "propose": _do_propose,
            "frontier": _do_frontier,
            "branch": _do_branch,
            "check-prep": _do_check_prep,
            "route": _do_route,
            "prune": _do_prune,
            "thermo": _do_thermo,
        }
        return dispatch[req.action](req)
    except pmanifest.PotError as exc:
        raise UsageError(f"pot {req.action}: {exc}") from None


def handler(args: argparse.Namespace) -> Result:
    """Manage a reaction pot (`pot.json`), its conditions, steps, and routes."""
    return _render(_run_pot(_read(args)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler,
                  remote_refused=True)
