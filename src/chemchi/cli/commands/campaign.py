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
from ._shared import Answer, Command, Kind, Result, UsageError, output, read_common

NAME = "campaign"
HELP = "compose explore folders into a multi-step campaign and query minimax routes"
EXAMPLE = "chemchi campaign status my_campaign"


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("action", choices=("init", "add", "status", "route"),
                   metavar="ACTION",
                   help="campaign action: init, add, status, or route")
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
                        "job, or JOB:POINT")
    p.add_argument("--job", metavar="DIR",
                   help="with --edge: state job folder that produced the step")
    p.add_argument("--reason", metavar="TEXT", default="",
                   help="with --edge: short note describing the preparation")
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
    )


def _render(answer: CampaignAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code,
                  kind=Kind.CAPPED)


def _validate_init(req: CampaignRequest) -> None:
    if req.members:
        raise UsageError("campaign init takes no MEMBER arguments")
    if req.edge or req.from_ref or req.to_ref or req.job or req.no_walk:
        raise UsageError("--edge/--from/--to/--job/--no-walk apply to add")


def _validate_status(req: CampaignRequest) -> None:
    if req.members:
        raise UsageError("campaign status takes no MEMBER arguments")
    if req.name or req.edge or req.from_ref or req.to_ref or req.job or req.no_walk:
        raise UsageError("campaign status accepts only CAMPAIGN_DIR")


def _validate_add(req: CampaignRequest) -> None:
    if req.name:
        raise UsageError("--name applies only to campaign init")
    if (req.from_ref or req.to_ref or req.job or req.note) and not req.edge:
        raise UsageError("--from, --to, --job and --reason require --edge")


def _validate_route(req: CampaignRequest) -> None:
    if req.members:
        raise UsageError("campaign route takes no MEMBER arguments")
    if not req.to_ref:
        raise UsageError("campaign route requires --to REF")
    if req.name or req.edge or req.job or req.note or req.no_walk:
        raise UsageError("campaign route accepts only --to and optional --from")


def _validate_flags(req: CampaignRequest) -> None:
    validators = {
        "init": _validate_init,
        "status": _validate_status,
        "add": _validate_add,
        "route": _validate_route,
    }
    validators[req.action](req)


def _status_lines(doc: dict) -> list[str]:
    lines = [
        f"campaign: {doc['name']} \u00b7 {len(doc['members'])} members \u00b7 "
        f"{len(doc['layers'])} layers \u00b7 {len(doc['prep_edges'])} prep edges"
    ]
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


def _add_lines(doc: dict) -> list[str]:
    lines = [
        f"campaign {doc['name']}: +{len(doc['added_members'])} members "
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
    return (f"  prep {prep['kind']}  {prep['parent']} -> {prep['child']}  "
            f"E: {left} -> {right} Eh (preparation, no barrier){note}")


def _route_lines(doc: dict) -> list[str]:
    tgt = doc["target"]
    start = doc["start"]
    start_e = (f"E={start['energy_eh']:.6f} Eh"
               if start["energy_eh"] is not None else "E=?")
    lines = [
        f"campaign {doc['name']}: route to {tgt['ref']} "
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
            return CampaignAnswer(document=doc, lines=_add_lines(result))
        if req.action == "route":
            assert req.to_ref is not None
            routed = croute.find_campaign_routes(
                req.folder, req.root, req.to_ref, from_ref=req.from_ref)
            doc = {"action": "route", **routed}
            return CampaignAnswer(document=doc, lines=_route_lines(routed))
        status = cprov.campaign_status(req.folder)
        doc = {"action": "status", **status}
        return CampaignAnswer(document=doc, lines=_status_lines(status))
    except cmanifest.CampaignError as exc:
        raise UsageError(f"campaign {req.action}: {exc}") from None


def handler(args: argparse.Namespace) -> Result:
    """Manage or inspect a campaign manifest (`campaign.toml`)."""
    return _render(_run_campaign(_read(args)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler,
                  remote_refused=True)
