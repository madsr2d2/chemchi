"""`chemchi campaign`: compose explore folders and state jobs into a campaign
manifest (`campaign.toml`) and inspect layers and preparation edges.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from ...core import campaign_manifest as cmanifest
from ...core import campaign_provenance as cprov
from ...core import campaign_route as croute
from ...core import campaign_target as ctarget
from ._shared import Answer, Command, Kind, Result, UsageError, output, read_common

NAME = "campaign"
HELP = "compose explore folders into a multi-step campaign and query minimax routes"
EXAMPLE = "chemchi campaign status my_campaign"


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("action", choices=("init", "add", "status", "route", "target"),
                   metavar="ACTION",
                   help="campaign action: init, add, status, route, or target")
    p.add_argument("folder", metavar="CAMPAIGN_DIR",
                   help="the campaign directory holding campaign.toml")
    p.add_argument("members", nargs="*", metavar="MEMBER",
                   help="with add: explore folders or state/supplied job "
                        "directories to register")
    p.add_argument("--name", metavar="NAME",
                   help="with init: campaign name (default: directory name)")
    p.add_argument("--no-walk", action="store_true",
                   help="with add: do not walk provenance to pull ancestor "
                        "folders and jobs automatically")
    p.add_argument("--edge", choices=cmanifest.PREP_KINDS, metavar="KIND",
                   help="with add: declare a preparation edge ("
                        + ", ".join(cmanifest.PREP_KINDS) + ")")
    p.add_argument("--from", dest="from_ref", metavar="REF",
                   help="with add --edge or route: parent or start geometry, "
                        "job, or JOB:POINT")
    p.add_argument("--to", dest="to_ref", metavar="REF",
                   help="with add --edge or route: child or target geometry, "
                        "job, JOB:POINT, or species id")
    p.add_argument("--job", metavar="DIR",
                   help="with --edge: state job folder that produced the step")
    p.add_argument("--reason", metavar="TEXT", default="",
                   help="with --edge: short note describing the preparation")
    p.add_argument("--motif", metavar="MOTIF",
                   help="with target: Motif to search (describe catalogue name "
                        "or raw SMARTS)")
    p.add_argument("--smiles", metavar="SMILES",
                   help="with target: exact species SMILES to search")
    p.add_argument("--mult", type=int, metavar="M",
                   help="with target --smiles: spin multiplicity (default: 1)")
    output(p)


@dataclass(frozen=True)
class CampaignRequest:
    """Plain values parsed from the `chemchi campaign` command line."""

    root: Path
    action: str
    folder: str
    members: tuple[str, ...]
    name: str | None
    no_walk: bool
    edge: str | None
    from_ref: str | None
    to_ref: str | None
    job: str | None
    note: str
    motif: str | None
    smiles: str | None
    mult: int | None


@dataclass(frozen=True)
class CampaignAnswer(Answer):
    """`campaign`'s answer: one action's JSON document and text lines."""


def _read(args: argparse.Namespace) -> CampaignRequest:
    common = read_common(args)
    return CampaignRequest(
        root=common.root,
        action=args.action,
        folder=args.folder,
        members=tuple(args.members or ()),
        name=args.name,
        no_walk=bool(args.no_walk),
        edge=args.edge,
        from_ref=args.from_ref,
        to_ref=args.to_ref,
        job=args.job,
        note=str(args.reason or ""),
        motif=args.motif,
        smiles=args.smiles,
        mult=args.mult,
    )


def _render(answer: CampaignAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code,
                  kind=Kind.CAPPED)


def _has_target_flags(req: CampaignRequest) -> bool:
    return req.motif is not None or req.smiles is not None or req.mult is not None


def _validate_init(req: CampaignRequest) -> None:
    if req.members:
        raise UsageError("campaign init takes no MEMBER arguments")
    if req.edge or req.from_ref or req.to_ref or req.job or req.no_walk or _has_target_flags(req):
        raise UsageError("--edge/--from/--to/--job/--no-walk/--motif/--smiles/--mult do not apply to init")


def _validate_status(req: CampaignRequest) -> None:
    if req.members:
        raise UsageError("campaign status takes no MEMBER arguments")
    if (req.name or req.edge or req.from_ref or req.to_ref or req.job
            or req.no_walk or _has_target_flags(req)):
        raise UsageError("campaign status accepts only CAMPAIGN_DIR")


def _validate_add(req: CampaignRequest) -> None:
    if req.name:
        raise UsageError("--name applies only to campaign init")
    if _has_target_flags(req):
        raise UsageError("--motif/--smiles/--mult apply only to campaign target")
    if (req.from_ref or req.to_ref or req.job or req.note) and not req.edge:
        raise UsageError("--from, --to, --job and --reason require --edge")


def _validate_route(req: CampaignRequest) -> None:
    if req.members:
        raise UsageError("campaign route takes no MEMBER arguments")
    if not req.to_ref:
        raise UsageError("campaign route requires --to REF")
    if req.name or req.edge or req.job or req.note or req.no_walk or _has_target_flags(req):
        raise UsageError("campaign route accepts only --to and optional --from")


def _validate_target(req: CampaignRequest) -> None:
    if req.members:
        raise UsageError("campaign target takes no MEMBER arguments")
    if req.name or req.edge or req.from_ref or req.to_ref or req.job or req.note or req.no_walk:
        raise UsageError("campaign target accepts only --motif or --smiles [--mult]")
    if req.motif is not None and req.smiles is not None:
        raise UsageError("campaign target: --motif and --smiles cannot be combined")
    if req.mult is not None and req.smiles is None:
        raise UsageError("campaign target: --mult applies only with --smiles")
    if req.mult is not None and req.mult < 1:
        raise UsageError(f"campaign target: --mult must be at least 1, got {req.mult}")


def _validate_flags(req: CampaignRequest) -> None:
    validators = {
        "init": _validate_init,
        "status": _validate_status,
        "add": _validate_add,
        "route": _validate_route,
        "target": _validate_target,
    }
    validators[req.action](req)


def _status_target_line(target: dict | None) -> str | None:
    if target is None:
        return None
    label = target["value"]
    if not target["reached"]:
        return f"target: {label} \u2014 not reached"
    if target["best_height_kj"] is not None:
        return f"target: {label} \u2014 reached, best {target['best_height_kj']:.1f} kJ"
    return f"target: {label} \u2014 reached"


def conditions_lines(cond: dict | None) -> list[str]:
    """Compact human-readable rendering of `[conditions]` for status and
    `pot conditions`."""
    if cond is None:
        return []
    parts: list[str] = []
    if cond.get("solvent"):
        parts.append(str(cond["solvent"]))
    temp = cond.get("temperature_k")
    if temp is not None:
        parts.append(f"{float(temp):g} K")
    medium = cond.get("medium")
    ph = cond.get("ph")
    if medium and ph is not None:
        parts.append(f"{medium} (pH {float(ph):g})")
    elif medium:
        parts.append(str(medium))
    elif ph is not None:
        parts.append(f"pH {float(ph):g}")
    reagents = cond.get("reagents") or []
    if reagents:
        r_labels = []
        for item in reagents:
            role = f" ({item['role']})" if item.get("role") else ""
            r_labels.append(f"{item['name']}{role}")
        parts.append("reagents: " + ", ".join(r_labels))
    lines = [f"conditions: {' · '.join(parts)}" if parts else "conditions: (empty)"]
    if cond.get("acid_ref") and cond.get("base_ref") and cond.get("ref_pka") is not None:
        lines.append(
            f"  ref: {cond['acid_ref']} / {cond['base_ref']} "
            f"(pKa {float(cond['ref_pka']):g})")
    return lines


def status_lines(doc: dict, *, label: str = "campaign") -> list[str]:
    lines = [
        f"{label}: {doc['name']} \u00b7 {len(doc['members'])} members \u00b7 "
        f"{len(doc['layers'])} layers \u00b7 {len(doc['prep_edges'])} prep edges"
    ]
    lines.extend(conditions_lines(doc.get("conditions")))
    target_line = _status_target_line(doc.get("target"))
    if target_line is not None:
        lines.append(target_line)
    for member in doc["members"]:
        layer = member["layer"]
        charge = "?" if layer["charge"] is None else str(layer["charge"])
        mult = "?" if layer["mult"] is None else str(layer["mult"])
        solvent = layer["solvent"] or "gas"
        detail = (f"{member['species_count']} species, {member['edge_count']} edges"
                  if member["kind"] == "explore"
                  else f"{member['species_count']} frames")
        lines.append(
            f"  {member['kind']:<11s}  {member['path']}  "
            f"{layer['formula'] or '?'} ({charge}, {mult})  "
            f"{layer['method']} / {solvent}  {detail}")
    for edge in doc["prep_edges"]:
        p_e = edge["parent_info"]["energy_eh"]
        c_e = edge["child_info"]["energy_eh"]
        e_text = ""
        if p_e is not None or c_e is not None:
            left = "?" if p_e is None else f"{p_e:.6f}"
            right = "?" if c_e is None else f"{c_e:.6f}"
            e_text = f"  E: {left} -> {right} Eh"
        note = f"  ({edge['note']})" if edge["note"] else ""
        lines.append(
            f"  prep {edge['kind']:<13s}  {edge['parent']} -> {edge['child']}"
            f"{e_text}{note}")
    for mismatch in doc["mismatches"]:
        parts = [f"{lv['method']}/{lv['solvent'] or 'gas'} ({', '.join(lv['members'])})"
                 for lv in mismatch["levels"]]
        lines.append(
            f"  warning: level/solvent mismatch in {mismatch['formula']} "
            f"(charge {mismatch['charge']}, mult {mismatch['mult']}): "
            + " vs ".join(parts))
    return lines


def add_lines(doc: dict, *, label: str = "campaign") -> list[str]:
    lines = [
        f"{label} {doc['name']}: +{len(doc['added_members'])} members "
        f"({doc['total_members']} total), +{len(doc['added_edges'])} prep edges "
        f"({doc['total_edges']} total)"
    ]
    for member in doc["added_members"]:
        lines.append(f"  + {member['kind']:<11s}  {member['path']}")
    for edge in doc["added_edges"]:
        lines.append(
            f"  + prep {edge['kind']:<13s}  {edge['parent']} -> {edge['child']}")
    return lines


def _changes_text(changes: dict) -> str:
    parts = [f"forms {a}-{b}" for a, b in changes.get("formed") or []]
    parts += [f"breaks {a}-{b}" for a, b in changes.get("broken") or []]
    return ", ".join(parts) or "no bonds change"


def _segment_lines(seg: dict) -> list[str]:
    layer = seg["layer"]
    solvent = layer["solvent"] or "gas"
    start_e = (f"E={seg['start_energy_eh']:.6f} Eh"
               if seg["start_energy_eh"] is not None else "E=?")
    mh = (f"{seg['max_height_kj']:+.1f} kJ/mol"
          if seg["max_height_kj"] is not None else "height ?")
    lines = [
        f"  layer {layer['formula']} (charge {layer['charge']}, mult {layer['mult']}) "
        f"\u00b7 {layer['method']} / {solvent} \u00b7 start {seg['start_ref']} ({start_e}) "
        f"\u00b7 minimax {mh}"
    ]
    for step in seg["steps"]:
        ts_tag = f"ts/{step['ts']} " if step["ts"] is not None else ""
        h_text = (f"{step['ts_above_start_kj']:+.1f} kJ/mol"
                  if step["ts_above_start_kj"] is not None else "?")
        imag = (f"imag {step['imaginary_cm1']:.1f} cm-1"
                if step["imaginary_cm1"] is not None else "imag ?")
        lines.append(
            f"    {step['folder']}  {ts_tag}{step['scan']}  "
            f"{_changes_text(step['changes'])}  TS {h_text}  {imag}")
    return lines


def _prep_line(prep: dict) -> str:
    p_e = prep["parent_energy_eh"]
    c_e = prep["child_energy_eh"]
    left = "?" if p_e is None else f"{p_e:.6f}"
    right = "?" if c_e is None else f"{c_e:.6f}"
    note = f"  ({prep['note']})" if prep["note"] else ""
    thermo = prep.get("prep_thermo")
    if isinstance(thermo, dict):
        dg = float(thermo["delta_g_prep_kj"])
        pka = float(thermo["pka_est"])
        ph_val = float(thermo["ph"])
        label = thermo["label"]
        return (
            f"  prep {prep['kind']}  {prep['parent']} -> {prep['child']}  "
            f"E: {left} -> {right} Eh  "
            f"\u0394G_prep(pH {ph_val:g})={dg:+.1f} kJ/mol "
            f"(pKa~{pka:.1f}; {label}){note}")
    return (f"  prep {prep['kind']}  {prep['parent']} -> {prep['child']}  "
            f"E: {left} -> {right} Eh (preparation, no barrier){note}")


def route_lines(doc: dict, *, label: str = "campaign") -> list[str]:
    tgt = doc["target"]
    start = doc["start"]
    start_e = (f"E={start['energy_eh']:.6f} Eh"
               if start["energy_eh"] is not None else "E=?")
    lines = [
        f"{label} {doc['name']}: route to {tgt['ref']} "
        f"({tgt['species_id']}, {tgt['formula']})",
        f"start: {start['ref']} ({start['species_id']}, {start_e})",
    ]
    if not doc["connected"]:
        lines.append("no connected route")
        return lines
    for route in doc["routes"]:
        if not route["via_prep"] and route["headline_kj"] is not None:
            head = f"route {route['rank']}: minimax {route['headline_kj']:+.1f} kJ/mol"
        elif route["via_prep"]:
            kinds = ", ".join(p["kind"] for p in route["prep_steps"])
            head = (f"route {route['rank']}: {len(route['segments'])} layer segment(s) "
                    f"via preparation ({kinds}; barriers per layer only)")
        else:
            head = f"route {route['rank']}: connected"
        lines.append(head)
        for idx, seg in enumerate(route["segments"]):
            lines.extend(_segment_lines(seg))
            if idx < len(route["prep_steps"]):
                lines.append(_prep_line(route["prep_steps"][idx]))
    return lines


def _target_route_badge(row: dict) -> str:
    if not row["connected"]:
        return "no connected route"
    height = (f"{row['route_height_kj']:+.1f} kJ/mol"
              if row["route_height_kj"] is not None else "connected")
    if row["via_prep"]:
        kinds = ", ".join(row["prep_kinds"])
        return f"{height} via {kinds}"
    return height


def target_lines(doc: dict, *, label: str = "campaign") -> list[str]:
    tgt = doc["target"]
    if tgt["kind"] == "motif":
        label_str = f"motif {tgt['value']}"
    else:
        label_str = f"smiles {tgt['value']} (mult {tgt['mult']}, {tgt['species_id']})"
    lines = [f"{label} {doc['name']}: target {label_str}"]
    rows = doc["target_species"]
    if not rows:
        lines.append("no verified species matches")
    for row in rows:
        layer = row["layer"]
        charge = "?" if row["charge"] is None else str(row["charge"])
        mult = "?" if row["mult"] is None else str(row["mult"])
        solvent = layer["solvent"] or "gas"
        energy = (f"E={row['energy_eh']:.6f} Eh"
                  if row["energy_eh"] is not None else "E=?")
        smiles = row["smiles"] or "?"
        lines.append(
            f"  {row['species_id']}  {_target_route_badge(row)}  "
            f"{row['formula']} ({charge}, {mult})  {smiles}  {energy}")
        folders = ", ".join(row["folders"])
        lines.append(
            f"    layer {layer['formula']} ({charge}, {mult}) \u00b7 "
            f"{layer['method']} / {solvent}  folders: {folders}  "
            f"best: {row['geometry'] or '?'}")
        if row["first_match"] is not None:
            atoms = ",".join(str(i) for i in row["first_match"])
            plural = "" if row["match_count"] == 1 else "es"
            frag = row["fragment"] or row["fragment_formula"] or "?"
            lines.append(
                f"    fragment: {frag}  atoms: {atoms}  "
                f"({row['match_count']} match{plural})")
    members = doc["member_count"]
    m_plural = "" if members == 1 else "s"
    lines.append(
        f"searched {doc['searched']} species ({doc['not_searched']} not searched) "
        f"across {members} explore member{m_plural}")
    return lines


def _run_campaign(req: CampaignRequest) -> CampaignAnswer:
    _validate_flags(req)
    try:
        if req.action == "init":
            manifest = cmanifest.init_campaign(req.folder, name=req.name)
            doc = {
                "schema": manifest.schema,
                "action": "init",
                "name": manifest.name,
                "folder": str(Path(req.folder)),
                "manifest": str(cmanifest.manifest_path(req.folder)),
            }
            return CampaignAnswer(
                document=doc,
                lines=[f"initialized campaign {manifest.name}: {doc['manifest']}"],
            )
        if req.action == "add":
            edge_spec = ({
                "kind": req.edge,
                "parent": req.from_ref,
                "child": req.to_ref,
                "job": req.job,
                "note": req.note,
            } if req.edge else None)
            result = cprov.add_to_campaign(
                req.folder, req.root, list(req.members),
                walk=not req.no_walk, edge=edge_spec)
            doc = {"action": "add", **result}
            return CampaignAnswer(document=doc, lines=add_lines(result))
        if req.action == "route":
            assert req.to_ref is not None
            routed = croute.find_campaign_routes(
                req.folder, req.root, req.to_ref, from_ref=req.from_ref)
            doc = {"action": "route", **routed}
            return CampaignAnswer(document=doc, lines=route_lines(routed))
        if req.action == "target":
            found = ctarget.query_campaign_target(
                req.folder, motif=req.motif, smiles=req.smiles, mult=req.mult)
            doc = {"action": "target", **found}
            return CampaignAnswer(document=doc, lines=target_lines(found))
        status = cprov.campaign_status(req.folder)
        status["target"] = ctarget.target_status_summary(req.folder)
        doc = {"action": "status", **status}
        return CampaignAnswer(document=doc, lines=status_lines(status))
    except cmanifest.CampaignError as exc:
        raise UsageError(f"campaign {req.action}: {exc}") from None


def handler(args: argparse.Namespace) -> Result:
    """Manage or inspect a campaign manifest (`campaign.toml`)."""
    return _render(_run_campaign(_read(args)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler,
                  remote_refused=True)
