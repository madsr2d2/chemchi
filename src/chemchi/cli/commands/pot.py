"""`chemchi pot`: the one exploration interface, for a single step and for a
multi-step mechanism search (`pot.toml`; a `campaign.toml` is still read).

`pot propose` writes a step's Candidates, `pot plan`, `pot ts` and
`pot species` run one tier of a step, and `pot status DIR STEP` prints the
step's Candidates; the other actions manage the pot's manifest.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from ...core import campaign_manifest as cmanifest
from ...core import campaign_provenance as cprov
from ...core import campaign_route as croute
from ...core import campaign_target as ctarget
from ...core import pot_frontier as pfrontier
from ...core import pot_prep as pprep
from ...core.explore_session import ExploreRequest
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
    p.add_argument("--medium", choices=cmanifest.MEDIUM_KINDS,
                   metavar="MEDIUM",
                   help="acid-base medium: acidic, neutral, or basic")
    p.add_argument("--ph", type=float, metavar="PH",
                   help="solution pH (optional)")
    p.add_argument("--reagent", action="append", metavar="SPEC",
                   help="add or update a reagent: NAME[:ROLE]=SMILES or "
                        "NAME[:ROLE]=@JOB (repeatable; roles such as "
                        + ", ".join(cmanifest.REAGENT_ROLES) + ")")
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
                        "candidates.json")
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
                   help="physical cores to divide between single-core xtb processes")


def _add_manifest_subparsers(sub: argparse._SubParsersAction) -> None:
    p_init = _add_sub(sub, "init", "initialize a new pot directory with pot.toml")
    p_init.add_argument("folder", metavar="POT_DIR",
                        help="the pot directory to create or initialize")
    p_init.add_argument("--name", metavar="NAME",
                        help="pot name (default: directory name)")
    _add_condition_flags(p_init)

    p_cond = _add_sub(sub, "conditions", "view or update [conditions] in pot.toml")
    p_cond.add_argument("folder", metavar="POT_DIR",
                        help="the pot directory holding pot.toml (or campaign.toml)")
    _add_condition_flags(p_cond)
    p_cond.add_argument("--remove-reagent", action="append", metavar="NAME",
                        help="remove a named reagent from [conditions] (repeatable)")
    p_cond.add_argument("--clear-ref", action="store_true",
                        help="clear custom acid_ref / base_ref / ref_pka")
    p_cond.add_argument("--clear", action="store_true",
                        help="remove the entire [conditions] section")

    p_target = _add_sub(sub, "target", "store or evaluate the pot Target")
    p_target.add_argument("folder", metavar="POT_DIR",
                          help="the pot directory")
    p_target.add_argument("--motif", metavar="MOTIF",
                          help="Motif to search (describe catalogue name or raw SMARTS)")
    p_target.add_argument("--smiles", metavar="SMILES",
                          help="exact species SMILES to search")
    p_target.add_argument("--mult", type=int, metavar="M",
                          help="with --smiles: spin multiplicity (default: 1)")

    p_add = _add_sub(sub, "add", "register steps, state jobs, or prep edges")
    p_add.add_argument("folder", metavar="POT_DIR", help="the pot directory")
    p_add.add_argument("members", nargs="*", metavar="MEMBER",
                       help="step folders or state/supplied job directories")
    p_add.add_argument("--no-walk", action="store_true",
                       help="do not walk provenance to pull ancestor folders")
    p_add.add_argument("--edge", choices=cmanifest.PREP_KINDS, metavar="KIND",
                       help="declare a preparation edge ("
                            + ", ".join(cmanifest.PREP_KINDS) + ")")
    p_add.add_argument("--from", dest="from_ref", metavar="REF",
                       help="with --edge: parent geometry, job, or JOB:POINT")
    p_add.add_argument("--to", dest="to_ref", metavar="REF",
                       help="with --edge: child geometry, job, or JOB:POINT")
    p_add.add_argument("--job", metavar="DIR",
                       help="with --edge: state job folder that produced the step")
    p_add.add_argument("--reason", metavar="TEXT", default="",
                       help="with --edge: short note describing the preparation")

    p_status = _add_sub(sub, "status",
                        "inspect a pot, or one step's Candidates, grids and saddles")
    p_status.add_argument("folder", metavar="POT_DIR",
                          help="the pot directory, or a Reaction folder")
    p_status.add_argument("step", nargs="?", metavar="STEP_DIR",
                          help="a step of the pot: print its Candidates' outcomes")
    p_status.add_argument("--all", action="store_true",
                          help="with a step: print every Candidate's row, not "
                               "only the findings")

    p_prop = _add_sub(sub, "propose",
                      "write a step's Bond-change set or its ranked Candidates")
    pot_propose.add_arguments(p_prop)


def _add_query_and_step_subparsers(sub: argparse._SubParsersAction) -> None:
    p_front = _add_sub(sub, "frontier", "list open reachable intermediates across layers")
    p_front.add_argument("folder", metavar="POT_DIR", help="the pot directory")
    p_front.add_argument("--all", action="store_true",
                         help="include already-branched and unreached species")
    p_front.add_argument("--ceiling", type=float, metavar="KJ",
                         help="hide intermediates above this barrier in kJ/mol")
    p_front.add_argument("--top", type=int, metavar="N",
                         help="show at most N intermediates")
    p_front.add_argument("--sort", choices=("barrier", "target"), default="barrier",
                         help="sort by minimax barrier (default) or Target proximity")

    p_prep = _add_sub(sub, "check-prep", "score a protonate/deprotonate ensemble at pot pH")
    p_prep.add_argument("folder", metavar="POT_DIR", help="the pot directory")
    p_prep.add_argument("job", metavar="JOB",
                        help="finished CREST protonate or deprotonate job directory")
    p_prep.add_argument("--ph", type=float, metavar="PH",
                        help="override [conditions].ph for this scoring")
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

    p_plan = _add_sub(sub, "plan", "plan one step and register it in pot.toml")
    p_plan.add_argument("folder", metavar="POT_DIR",
                        help="the pot directory, or a Reaction folder")
    p_plan.add_argument("step", nargs="?", metavar="STEP_DIR",
                        help="the step's Reaction folder (default: the pot's only step)")
    p_plan.add_argument("--solvent", metavar="NAME",
                        help="ALPB solvent or 'none' (default: [conditions].solvent)")
    p_plan.add_argument("--every-candidate", action="store_true",
                        help="grid every Candidate, not one per Driver set")
    p_plan.add_argument("--pool", action="append", metavar="DIR|PARTNER=DIR",
                        help="use a finished conformer search as the Start pool")
    _add_explore_common_flags(p_plan)

    p_ts = _add_sub(sub, "ts", "run one step's TS search and register it")
    p_ts.add_argument("folder", metavar="POT_DIR",
                      help="the pot directory, or a Reaction folder")
    p_ts.add_argument("step", nargs="?", metavar="STEP_DIR",
                      help="the step's Reaction folder (default: the pot's only step)")
    p_ts.add_argument("--no-irc", action="store_true",
                      help="stop at the merge without running IRC")
    p_ts.add_argument("--no-early-stop", action="store_true",
                      help="run every planned grid and every start")
    _add_explore_common_flags(p_ts)

    p_sp = _add_sub(sub, "species", "list one step's verified species and register it")
    p_sp.add_argument("folder", metavar="POT_DIR",
                      help="the pot directory, or a Reaction folder")
    p_sp.add_argument("step", nargs="?", metavar="STEP_DIR",
                      help="the step's Reaction folder (default: the pot's only step)")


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


def _parse_reagent_spec(spec: str, pot_dir: Path,
                        root: Path) -> cmanifest.Reagent:
    if "=" not in spec:
        raise UsageError(
            f"invalid --reagent {spec!r}: expected NAME[:ROLE]=SMILES or "
            "NAME[:ROLE]=@JOB")
    lhs, rhs = spec.split("=", 1)
    role: str | None
    if ":" in lhs:
        name, raw_role = lhs.split(":", 1)
        role = raw_role.strip() or None
    else:
        name, role = lhs, None
    name = name.strip()
    rhs = rhs.strip()
    if not name or not rhs:
        raise UsageError(
            f"invalid --reagent {spec!r}: expected NAME[:ROLE]=SMILES or "
            "NAME[:ROLE]=@JOB")
    if rhs.startswith("@"):
        raw_job = rhs[1:].strip()
        if not raw_job:
            raise UsageError(f"invalid --reagent {spec!r}: missing job path after @")
        rel_job = cmanifest.relative_ref(pot_dir, raw_job, base=root)
        return cmanifest.Reagent(name=name, job=rel_job, role=role)
    return cmanifest.Reagent(name=name, smiles=rhs, role=role)


def _has_condition_updates(args: argparse.Namespace) -> bool:
    return any((
        getattr(args, "solvent", None) is not None,
        getattr(args, "temperature", None) is not None,
        getattr(args, "medium", None) is not None,
        getattr(args, "ph", None) is not None,
        bool(getattr(args, "reagent", None)),
        bool(getattr(args, "remove_reagent", None)),
        getattr(args, "acid_ref", None) is not None,
        getattr(args, "base_ref", None) is not None,
        getattr(args, "ref_pka", None) is not None,
        bool(getattr(args, "clear_ref", False)),
    ))


def _merge_reagents(existing: tuple[cmanifest.Reagent, ...],
                    add_specs: list[str], remove_names: list[str],
                    pot_dir: Path, root: Path) -> tuple[cmanifest.Reagent, ...]:
    ordered: list[cmanifest.Reagent] = list(existing)
    by_name = {r.name: idx for idx, r in enumerate(ordered)}
    for spec in add_specs:
        parsed = _parse_reagent_spec(spec, pot_dir, root)
        if parsed.name in by_name:
            ordered[by_name[parsed.name]] = parsed
        else:
            by_name[parsed.name] = len(ordered)
            ordered.append(parsed)
    to_remove = {n.strip() for n in remove_names if n.strip()}
    if to_remove:
        missing = sorted(to_remove - set(by_name))
        if missing:
            raise UsageError(
                f"pot conditions: unknown reagent(s) to remove: {', '.join(missing)}")
        ordered = [r for r in ordered if r.name not in to_remove]
    return tuple(ordered)


def _build_conditions(base: cmanifest.Conditions | None,
                      args: argparse.Namespace, pot_dir: Path,
                      root: Path) -> cmanifest.Conditions:
    cur = base or cmanifest.Conditions()
    solvent = (args.solvent if getattr(args, "solvent", None) is not None
               else cur.solvent)
    temp = (args.temperature if getattr(args, "temperature", None) is not None
            else cur.temperature_k)
    medium = (args.medium if getattr(args, "medium", None) is not None
              else cur.medium)
    ph = args.ph if getattr(args, "ph", None) is not None else cur.ph
    reagents = _merge_reagents(
        cur.reagents,
        list(getattr(args, "reagent", None) or ()),
        list(getattr(args, "remove_reagent", None) or ()),
        pot_dir, root,
    )
    if getattr(args, "clear_ref", False):
        acid_ref, base_ref, ref_pka = None, None, None
    else:
        acid_ref = (args.acid_ref if getattr(args, "acid_ref", None) is not None
                    else cur.acid_ref)
        base_ref = (args.base_ref if getattr(args, "base_ref", None) is not None
                    else cur.base_ref)
        ref_pka = (args.ref_pka if getattr(args, "ref_pka", None) is not None
                   else cur.ref_pka)
    return cmanifest.validate_conditions(cmanifest.Conditions(
        solvent=solvent,
        temperature_k=temp,
        medium=medium,
        ph=ph,
        reagents=reagents,
        acid_ref=acid_ref,
        base_ref=base_ref,
        ref_pka=ref_pka,
    ))


def _do_init(req: PotRequest) -> PotAnswer:
    pot_dir = Path(req.folder)
    cond = (_build_conditions(None, req.args, pot_dir, req.common.root)
            if _has_condition_updates(req.args) else None)
    manifest = cmanifest.init_pot(pot_dir, name=req.args.name, conditions=cond)
    manifest_file = str(cmanifest.pot_manifest_path(pot_dir))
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
    has_updates = _has_condition_updates(req.args)
    if clear and has_updates:
        raise UsageError("pot conditions: --clear cannot be combined with update flags")
    if clear:
        manifest = cmanifest.set_campaign_conditions(pot_dir, None)
    elif has_updates:
        current = cmanifest.read_manifest(pot_dir)
        updated = _build_conditions(current.conditions, req.args, pot_dir, req.common.root)
        manifest = cmanifest.set_campaign_conditions(pot_dir, updated)
    else:
        manifest = cmanifest.read_manifest(pot_dir)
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
    result = cprov.add_to_campaign(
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
    found = ctarget.query_campaign_target(
        req.folder, motif=args.motif, smiles=args.smiles, mult=args.mult)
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
        f"ref: {ref['label']} (pKa {float(ref['ref_pka']):g}, "
        f"{ref['acid_source']}/{ref['base_source']}) \u00b7 {doc['label']}",
    ]
    sites = doc["sites"]
    assert isinstance(sites, list)
    for site in sites:
        smi = f"  {site['smiles']}" if site.get("smiles") else ""
        lines.append(
            f"  #{site['rank']}  point {site['point']:<2d}  "
            f"\u0394G_prep {site['delta_g_prep_kj']:+7.1f} kJ/mol  "
            f"pKa~{site['pka_est']:5.1f}  "
            f"\u0394E_iso {site['delta_e_iso_kj']:+7.1f} kJ/mol  "
            f"E={site['energy_eh']:.6f} Eh  {site['formula']}{smi}")
    return lines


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
    notes: list[str] = []
    spectators = row.get("spectators") or []
    assert isinstance(spectators, list)
    if spectators:
        notes.append("spectator: " + ", ".join(str(s) for s in spectators))
    hints = row.get("hints") or []
    assert isinstance(hints, list)
    if hints:
        notes.append("hints: " + ", ".join(str(x) for x in hints))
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
    if notes:
        lines.append("    " + " \u00b7 ".join(notes))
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
    rows = doc["frontier"]
    assert isinstance(rows, list)
    if not rows:
        lines.append("no open reachable intermediates")
        return lines
    for row in rows:
        assert isinstance(row, dict)
        lines.extend(_frontier_row_lines(row))
    return lines


def _do_frontier(req: PotRequest) -> PotAnswer:
    data = pfrontier.pot_frontier(
        req.folder,
        show_all=bool(req.args.all),
        ceiling=req.args.ceiling,
        top=req.args.top,
        sort=str(req.args.sort),
    )
    doc: dict[str, object] = {"action": "frontier", **data}
    return PotAnswer(document=doc, lines=_frontier_lines(data))


def _do_check_prep(req: PotRequest) -> PotAnswer:
    scored = pprep.check_prep_ensemble(
        req.folder, req.common.root, req.args.job,
        ph=req.args.ph, xtb=req.args.xtb)
    doc: dict[str, object] = {"action": "check-prep", **scored}
    return PotAnswer(document=doc, lines=_check_prep_lines(scored))


def _do_route(req: PotRequest) -> PotAnswer:
    routed = croute.find_campaign_routes(
        req.folder, req.common.root, req.args.to_ref, from_ref=req.args.from_ref)
    routed = pprep.annotate_route_prep_steps(
        req.folder, req.common.root, routed, xtb=req.args.xtb)
    return PotAnswer(
        document={"action": "route", **routed},
        lines=pot_lines.route_lines(routed),
    )


def _enclosing_pot(folder: Path) -> Path | None:
    """The nearest folder at or above `folder` holding a pot manifest."""
    here = folder.resolve()
    for candidate in (here, *here.parents):
        if cmanifest.resolve_manifest_path(candidate) is not None:
            return candidate
    return None


@dataclass(frozen=True)
class _Step:
    """The Reaction folder a step action runs on, and the pot (if any) it
    belongs to and is registered in."""

    folder: Path
    pot: Path | None
    conditions: cmanifest.Conditions | None


def _named_step(pot_dir: Path, root: Path, raw_step: str | None,
                action: str) -> _Step:
    """The step a pot names: STEP_DIR, else the pot's only step."""
    manifest = cmanifest.read_manifest(pot_dir)
    if raw_step is not None:
        raw = Path(raw_step)
        if raw.is_absolute() or raw.exists():
            folder = raw
        elif (root / raw).exists():
            folder = root / raw
        else:
            folder = pot_dir / raw
        return _Step(folder, pot_dir, manifest.conditions)
    explore_members = [m for m in manifest.members if m.kind == "explore"]
    if len(explore_members) == 1:
        return _Step(pot_dir / explore_members[0].path, pot_dir, manifest.conditions)
    if not explore_members:
        if (pot_dir / "candidates.json").is_file():
            return _Step(pot_dir, pot_dir, manifest.conditions)
        raise UsageError(
            f"pot {action}: no step registered in {pot_dir}; pass STEP_DIR")
    names = ", ".join(m.path for m in explore_members)
    raise UsageError(
        f"pot {action}: multiple steps in {pot_dir} ({names}); pass STEP_DIR")


def _resolve_step(folder: Path, root: Path, raw_step: str | None,
                  action: str) -> _Step:
    """The step an action runs on. A folder holding a pot manifest names the
    pot and STEP_DIR (or its only step) the step; a Reaction folder with no
    manifest is the step itself, registered in the pot above it if any."""
    if cmanifest.resolve_manifest_path(folder) is not None:
        return _named_step(folder, root, raw_step, action)
    if raw_step is not None:
        raise UsageError(
            f"pot {action}: {folder} holds no pot.toml, so it takes no STEP_DIR: "
            "pass the pot directory and the step, or the Reaction folder alone")
    if not (folder / "candidates.json").is_file():
        raise UsageError(
            f"pot {action}: {folder} holds neither pot.toml nor candidates.json: "
            "write the step's Candidates with `chemchi pot propose`")
    pot = _enclosing_pot(folder.parent)
    conditions = cmanifest.read_manifest(pot).conditions if pot is not None else None
    return _Step(folder, pot, conditions)


def _register(folder: Path, pot: Path | None, root: Path) -> list[str] | None:
    """Record a step in its pot's manifest, unless it is the pot itself: None
    when nothing was recorded, else the lines naming the recorded ancestors it
    left out for lying outside the pot."""
    if pot is None or folder.resolve() == pot.resolve():
        return None
    result = cprov.add_to_campaign(pot, root, [str(folder)], walk=True)
    return pot_lines.outside_lines(result["outside"])


def _shown(path: Path) -> str:
    """A path as the person reads it: relative to the working folder when
    under it."""
    try:
        return str(path.resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(path)


def _explore_request(req: PotRequest, folder: Path, solvent: str | None,
                     ) -> ExploreRequest:
    """The tier request `pot plan`, `ts`, `species` or a step's `status` runs."""
    args = req.args
    return ExploreRequest(
        root=req.common.root,
        liveness=req.common.liveness,
        quiet_after=req.common.quiet_after,
        no_cache=req.common.no_cache,
        folder=str(folder),
        status=req.action == "status",
        all_rows=bool(getattr(args, "all", False)),
        plan=req.action == "plan",
        ts=req.action == "ts",
        species=req.action == "species",
        no_irc=bool(getattr(args, "no_irc", False)),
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
    if (req.action == "plan" and solvent is None
            and not (step.folder / "plan.json").is_file()
            and step.conditions is not None
            and step.conditions.solvent is not None):
        solvent = step.conditions.solvent
    answer = pot_step.run_step(_explore_request(req, step.folder, solvent))
    left_out = (_register(step.folder, step.pot, req.common.root)
                if req.action != "status" else None)
    return PotAnswer(
        document=answer.document,
        lines=([*(answer.lines or ()), *left_out] if left_out
               else answer.lines),
        code=answer.code,
        uncapped=answer.uncapped,
    )


def _do_status(req: PotRequest) -> PotAnswer:
    folder = Path(req.folder)
    if req.args.step is not None or cmanifest.resolve_manifest_path(folder) is None:
        return _do_step(req)
    if req.args.all:
        raise UsageError("pot status: --all applies to a step's Candidates: "
                         "pass STEP_DIR")
    status = cprov.campaign_status(req.folder)
    status["target"] = ctarget.target_status_summary(req.folder)
    return PotAnswer(
        document={"action": "status", **status},
        lines=pot_lines.status_lines(status),
    )


def _do_propose(req: PotRequest) -> PotAnswer:
    """Write the set or the Candidates; a step's Candidates written inside a
    pot register the step in that pot's manifest."""
    answer = pot_propose.propose_set(pot_propose.read_request(req.args))
    lines = list(answer.lines)
    if "candidates" in answer.document:
        folder = Path(str(answer.document["path"])).parent
        pot = _enclosing_pot(folder)
        left_out = _register(folder, pot, req.common.root)
        if left_out is not None:
            assert pot is not None
            manifest = cmanifest.resolve_manifest_path(pot)
            assert manifest is not None
            lines.append(f"registered {_shown(folder)} in {_shown(manifest)}")
            lines.extend(left_out)
    return PotAnswer(document=answer.document, lines=lines, uncapped=True)


def _run_pot(req: PotRequest) -> PotAnswer:
    try:
        if req.action in ("plan", "ts", "species"):
            return _do_step(req)
        dispatch = {
            "init": _do_init,
            "conditions": _do_conditions,
            "add": _do_add,
            "target": _do_target,
            "status": _do_status,
            "propose": _do_propose,
            "frontier": _do_frontier,
            "check-prep": _do_check_prep,
            "route": _do_route,
        }
        return dispatch[req.action](req)
    except cmanifest.CampaignError as exc:
        raise UsageError(f"pot {req.action}: {exc}") from None


def handler(args: argparse.Namespace) -> Result:
    """Manage a reaction pot (`pot.toml`), its conditions, steps, and routes."""
    return _render(_run_pot(_read(args)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler,
                  remote_refused=True)
