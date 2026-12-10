"""The text renderers of `chemchi pot`'s document actions: the conditions,
the status, an add, a route and a Target query, each from the document its
core function returns."""
from __future__ import annotations

from . import _pot_step as pot_step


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
    """Compact human-readable rendering of the conditions for status and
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


def status_lines(doc: dict) -> list[str]:
    lines = [
        f"pot: {doc['name']} \u00b7 {len(doc['members'])} members \u00b7 "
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
                  if member["kind"] == "step"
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
    prune = doc.get("prune")
    if isinstance(prune, dict) and prune.get("state") == "ready":
        count = len(prune["steps"])
        plural = "" if count == 1 else "s"
        lines.append(
            f"prune: `chemchi pot prune {doc['folder']}` prunes {count} "
            f"finished step{plural} ({prune['saddles']} saddles) and frees "
            f"{pot_step.size_text(prune['frees_bytes'])}")
    return lines


def prune_pot_lines(doc: dict) -> list[str]:
    """Text lines for whole-pot `chemchi pot prune POT`."""
    pruned = doc.get("pruned") or []
    skipped = doc.get("skipped") or []
    if pruned:
        saddles = sum(len(item["saddles"]) for item in pruned)
        plural = "" if len(pruned) == 1 else "s"
        lines = [
            f"pruned {len(pruned)} step{plural} in {doc['folder']}: "
            f"kept {saddles} saddles, freed {pot_step.size_text(doc['freed_bytes'])}"
        ]
        for item in pruned:
            lines.append(
                f"  {item['step']}: kept {len(item['saddles'])} saddles, "
                f"freed {pot_step.size_text(item['freed_bytes'])}")
    else:
        lines = [f"pot prune {doc['folder']}: nothing to prune"]
    for item in skipped:
        lines.append(f"  skipped {item['step']}: {item['reason']}")
    return lines


def add_lines(doc: dict) -> list[str]:
    lines = [
        f"pot {doc['name']}: +{len(doc['added_jobs'])} jobs "
        f"({doc['total_jobs']} total), +{len(doc['added_edges'])} prep edges "
        f"({doc['total_edges']} total)"
    ]
    for member in doc["added_jobs"]:
        lines.append(f"  + {member['kind']:<11s}  {member['path']}")
    for edge in doc["added_edges"]:
        lines.append(
            f"  + prep {edge['kind']:<13s}  {edge['parent']} -> {edge['child']}")
    return lines + outside_lines(doc["outside"])


def branch_lines(doc: dict) -> list[str]:
    """Text lines for `chemchi pot branch`."""
    draft_info = doc["draft"]
    edge = doc["edge"]
    stripped = doc.get("stripped") or []
    strip_text = f" (stripped: {', '.join(stripped)})" if stripped else ""
    lines = [
        f"pot {doc['name']}: branched {doc['species_id']} -> "
        f"{draft_info['directory']} ({draft_info['formula']}, "
        f"{draft_info['atoms']} atoms, charge {draft_info['charge']}, "
        f"mult {draft_info['mult']}){strip_text}",
    ]
    prefix = "+ prep" if doc.get("edge_added") else "prep (exists)"
    note = f"  ({edge['note']})" if edge.get("note") else ""
    lines.append(
        f"  {prefix} {edge['kind']:<13s}  {edge['parent']} -> {edge['child']}{note}")
    return lines


def outside_lines(outside: list[str]) -> list[str]:
    """The recorded ancestors a provenance walk left out, being outside the
    pot directory."""
    return [f"  not added, outside the pot: {path}" for path in outside]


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
        if step.get("kind") == "barrierless":
            lines.append(
                f"    {step['folder']}  {ts_tag}{step['scan']}  "
                f"{_changes_text(step['changes'])}  barrierless  {h_text}")
            continue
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


def route_lines(doc: dict) -> list[str]:
    tgt = doc["target"]
    start = doc["start"]
    start_e = (f"E={start['energy_eh']:.6f} Eh"
               if start["energy_eh"] is not None else "E=?")
    lines = [
        f"pot {doc['name']}: route to {tgt['ref']} "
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
        badge = f"{height} via {kinds}"
    else:
        badge = height
    if row.get("regenerated"):
        return f"{badge} [regenerated (target-seeded)]"
    return badge


def target_lines(doc: dict) -> list[str]:
    tgt = doc["target"]
    if tgt["kind"] == "motif":
        label_str = f"motif {tgt['value']}"
    else:
        label_str = f"smiles {tgt['value']} (mult {tgt['mult']}, {tgt['species_id']})"
    lines = [f"pot {doc['name']}: target {label_str}"]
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
        f"across {members} step{m_plural}")
    return lines


def _molecularity_word(n: int) -> str:
    return {1: "unimolecular", 2: "bimolecular", 3: "termolecular"}.get(
        n, f"{n}-molecular"
    )


def _thermo_reaction_line(row: dict) -> str:
    ts_num = row.get("ts")
    head = f"ts-{ts_num:02d}" if isinstance(ts_num, int) else str(row.get("job") or "ts")
    parts = [
        f"  {head:<6s}",
        f"\u0394E\u2021 {row['delta_e_kj']:+7.2f}",
        f"\u0394G\u2021(1 atm) {row['delta_g_1atm_kj']:+7.2f}",
    ]
    if row.get("delta_g_1m_kj") is not None:
        std_label = row.get("standard_state_label") or "1 M"
        label = std_label if row.get("solvent_molarity") is not None else "1 M"
        parts.append(f"\u0394G\u2021({label}) {row['delta_g_1m_kj']:+7.2f}")
    parts.append("kJ/mol")
    rc = row.get("rc_smiles") or row.get("rc_species") or "?"
    pc = row.get("pc_smiles") or row.get("pc_species") or "?"
    parts.append(f"{rc} -> {pc}")
    if row.get("same_graph"):
        parts.append("[same-graph]")
    return "  ".join(parts)


def thermo_lines(doc: dict) -> list[str]:
    steps = doc.get("steps") or []
    skipped = doc.get("skipped") or []
    n_steps = len(steps)
    plural = "" if n_steps == 1 else "s"
    lines = [
        f"pot {doc['name']}: thermo \u00b7 T={doc['temperature_k']:g} K \u00b7 "
        f"{n_steps} step{plural} "
        f"({doc['computed']} computed, {doc['cached']} cached)"
    ]
    for step in steps:
        solvent = step.get("solvent") or "gas"
        mol = _molecularity_word(int(step.get("molecularity") or 1))
        std = step.get("standard_state_kj")
        std_label = step.get("standard_state_label") or "1 M"
        std_note = (f", 1 atm -> {std_label}: {std:+.2f} kJ/mol"
                    if isinstance(std, (int, float)) else "")
        lines.append(f"{step['step']} ({solvent}, {mol}{std_note}):")
        rxns = step.get("reactions") or []
        if not rxns:
            lines.append("  (no verified first-step saddles)")
        for row in rxns:
            lines.append(_thermo_reaction_line(row))
        for err in step.get("errors") or []:
            lines.append(f"  ! {err}")
    for item in skipped:
        lines.append(f"skipped {item['step']}: {item['reason']}")
    return lines
