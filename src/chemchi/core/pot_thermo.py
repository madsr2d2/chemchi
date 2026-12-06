"""Post-step quasi-RRHO thermochemistry for verified `chemchi pot` saddles.

Computes GFN2-xTB Hessian free-energy corrections (`G_corr`) at the pot's
`temperature_k` for the lowest verified saddle per unique reaction in each
finished step plus its partner references, applies the 1 atm -> 1 M solution
standard-state adjustment when a solvent is set, and caches every species'
result in `step.json["thermo"]` keyed by geometry hash.
"""
from __future__ import annotations

import hashlib
import math
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from . import barrier as barriermath
from . import orca_input
from . import pot_descriptors as pdesc
from . import pot_manifest as pmanifest
from . import pot_network as exnetwork
from . import pot_prune as pprune
from . import pot_records as precords
from . import pot_runtime as pruntime
from .candidates import Candidates
from .geometry import read_xyz
from .pot_folder import ReactionFolder
from .pot_shared import PotStepError
from .units import EH_TO_KJ_PER_MOL

DEFAULT_TEMPERATURE_K = 298.15
HESS_TIMEOUT_S = 300.0
_POOL_SOURCES = frozenset({"crest", "supplied", "etkdg"})
_R_KJ_PER_MOL_K = 8.314462618e-3

# Neat-liquid molarities (rho / M_w, mol/L at ~298 K) for common ALPB solvents.
NEAT_SOLVENT_MOLARITY: dict[str, float] = {
    "water": 55.5,
    "h2o": 55.5,
    "methanol": 24.7,
    "meoh": 24.7,
    "acetonitrile": 19.1,
    "mecn": 19.1,
    "ch3cn": 19.1,
    "ethanol": 17.1,
    "etoh": 17.1,
    "dmso": 14.1,
    "thf": 12.3,
    "acetone": 13.6,
    "ch2cl2": 15.6,
    "dcm": 15.6,
    "chcl3": 12.5,
    "chloroform": 12.5,
    "toluene": 9.4,
    "dmf": 12.9,
    "benzene": 11.2,
    "acoh": 17.5,
    "ether": 9.6,
    "diethylether": 9.6,
}

_FLOAT = r"([-+]?\d+\.\d+(?:[eE][-+]?\d+)?)"
_G_CORR_RE = re.compile(rf"::\s*G\(RRHO\)\s+contrib\.\s+{_FLOAT}\s+Eh")
_ZPVE_RE = re.compile(rf"::\s*zero point energy\s+{_FLOAT}\s+Eh")
_TOTAL_E_RE = re.compile(rf"\|\s*TOTAL ENERGY\s+{_FLOAT}\s+Eh\s*\|")
_TOTAL_G_RE = re.compile(rf"\|\s*TOTAL FREE ENERGY\s+{_FLOAT}\s+Eh\s*\|")
_IMAG_COUNT_RE = re.compile(r":\s*# imaginary freq\.\s+(\d+)\s*:")


@dataclass(frozen=True)
class _ThermoTask:
    """One uncached `xtb --hess` calculation."""

    key: str
    atoms: list
    charge: int
    unpaired: int
    solvent: str | None
    temperature_k: float


@dataclass(frozen=True)
class _SpeciesSpec:
    """One resolved geometry and electronic state ready for hashing/Hessian."""

    label: str
    atoms: list
    charge: int
    unpaired: int
    key: str


def normalize_solvent(solvent: str | None) -> str | None:
    """Canonical ALPB solvent name, or `None` for gas phase."""
    if not solvent:
        return None
    cleaned = solvent.strip().lower()
    return None if cleaned in ("", "none", "gas") else cleaned


def thermo_hash(
    atoms: list,
    charge: int,
    unpaired: int,
    solvent: str | None,
    temperature_k: float,
) -> str:
    """Deterministic SHA-256 cache key for a Hessian free-energy evaluation."""
    solv = normalize_solvent(solvent) or ""
    parts = [f"{charge}:{unpaired}:{solv}:{temperature_k:.2f}"]
    for el, x, y, z in atoms:
        parts.append(f"{el}:{x:.6f},{y:.6f},{z:.6f}")
    return hashlib.sha256("\n".join(parts).encode("ascii")).hexdigest()


def neat_solvent_molarity(solvent: str | None) -> float | None:
    """Neat liquid molarity (mol/L) for a supported ALPB solvent, or `None`."""
    solv = normalize_solvent(solvent)
    if solv is None:
        return None
    return NEAT_SOLVENT_MOLARITY.get(solv)


def _count_solvent_partners(partners: list[dict] | None, solvent: str | None) -> int:
    """How many explicit reactant partners match the pot's ALPB solvent."""
    if not partners or neat_solvent_molarity(solvent) is None:
        return 0
    from ..build import frontier as bfrontier

    solv_smi = bfrontier.solvent_smiles(solvent)
    if solv_smi is None:
        return 0
    count = 0
    for partner in partners:
        smi = bfrontier.canonical_smiles(partner.get("smiles"))
        if smi is not None and smi == solv_smi:
            count += 1
    return count


def _standard_state_label(solvent: str | None, solvent_partners: int) -> str | None:
    solv = normalize_solvent(solvent)
    if solv is None:
        return None
    molarity = neat_solvent_molarity(solv) if solvent_partners > 0 else None
    if molarity is not None:
        return f"1 M solutes, {molarity:g} M {solv}"
    return "1 M"


def standard_state_adjustment_kj(
    temperature_k: float,
    molecularity: int,
    solvent: str | None,
    *,
    solvent_partners: int = 0,
) -> float | None:
    """1 atm -> solution standard-state shift for `ΔG‡`, in kJ/mol.

    Each species gains `+RT ln(V_m / 1 L)` (~+7.93 kJ/mol at 298.15 K) on
    moving from 1 atm ideal gas to 1 M solution, and each explicit partner that
    is the neat ALPB solvent itself gains an additional `+RT ln(M_solvent)`
    (e.g. `+9.96 kJ/mol` for `55.5 M` water, shifting `ΔG‡` by `-9.96 kJ/mol`).
    Returns `None` in gas phase (`solvent` is `None` or `'none'`).
    """
    solv = normalize_solvent(solvent)
    if solv is None:
        return None
    if molecularity < 1:
        raise ValueError(f"molecularity must be at least 1, got {molecularity}")
    if solvent_partners < 0:
        raise ValueError(f"solvent_partners must be non-negative, got {solvent_partners}")
    delta_n = 1 - molecularity
    adj = delta_n * barriermath.standard_state_kj_mol(temperature_k) if delta_n != 0 else 0.0
    molarity = neat_solvent_molarity(solv) if solvent_partners > 0 else None
    if molarity is not None:
        adj -= solvent_partners * _R_KJ_PER_MOL_K * temperature_k * math.log(molarity)
    return adj


def parse_hess_thermo(stdout: str) -> dict[str, object] | None:
    """Parse quasi-RRHO thermochemical fields from `xtb --hess` stdout.

    Returns `{g_corr_eh, zpve_eh, energy_eh, free_energy_eh, imag_count}` or
    `None` when no free-energy correction can be read.
    """
    g_corr_m = _G_CORR_RE.search(stdout)
    zpve_m = _ZPVE_RE.search(stdout)
    energy_m = _TOTAL_E_RE.search(stdout)
    free_m = _TOTAL_G_RE.search(stdout)
    imag_m = _IMAG_COUNT_RE.search(stdout)

    energy_eh = float(energy_m.group(1)) if energy_m is not None else None
    free_eh = float(free_m.group(1)) if free_m is not None else None
    if g_corr_m is not None:
        g_corr_eh: float | None = float(g_corr_m.group(1))
    elif energy_eh is not None and free_eh is not None:
        g_corr_eh = free_eh - energy_eh
    else:
        return None

    return {
        "g_corr_eh": g_corr_eh,
        "zpve_eh": float(zpve_m.group(1)) if zpve_m is not None else None,
        "energy_eh": energy_eh,
        "free_energy_eh": free_eh,
        "imag_count": int(imag_m.group(1)) if imag_m is not None else None,
    }


def _run_hess(xtb_env: pdesc.XtbEnv, task: _ThermoTask) -> dict[str, object] | None:
    if xtb_env.binary is None:
        return None
    solv = normalize_solvent(task.solvent)
    with tempfile.TemporaryDirectory(prefix="chemchi_hess_") as scratch:
        scratch_dir = Path(scratch)
        xyz = scratch_dir / "mol.xyz"
        xyz.write_text(
            f"{len(task.atoms)}\n\n"
            + "".join(
                f"{el} {x:.8f} {y:.8f} {z:.8f}\n" for el, x, y, z in task.atoms
            ),
            encoding="utf-8",
        )
        ctrl = scratch_dir / "thermo.inp"
        ctrl.write_text(
            f"$thermo\n  temp={task.temperature_k:.2f}\n$end\n",
            encoding="utf-8",
        )
        command = [
            str(xtb_env.binary),
            xyz.name,
            "--gfn", "2",
            "--hess",
            "--chrg", str(task.charge),
            "--uhf", str(task.unpaired),
            "--input", ctrl.name,
        ]
        if solv is not None:
            command += ["--alpb", solv]
        run_env = {
            **xtb_env.env,
            "OMP_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
            "OMP_STACKSIZE": "1G",
        }
        try:
            done = subprocess.run(
                command,
                cwd=scratch_dir,
                env=run_env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=HESS_TIMEOUT_S,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if done.returncode != 0:
            return None
        parsed = parse_hess_thermo(done.stdout)
        if parsed is None:
            return None
        return {
            **parsed,
            "temperature_k": task.temperature_k,
            "solvent": solv,
        }


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def select_unique_saddles(edges: list[dict]) -> list[dict]:
    """Lowest verified first-step saddle per unique `(rc_species, pc_species)`
    reaction, ordered by electronic barrier height ascending."""
    best: dict[tuple[str, str], dict] = {}
    for edge in edges:
        if edge.get("state") != "first":
            continue
        height = _finite(edge.get("height_kj"))
        if height is None or not edge.get("job"):
            continue
        rc = str(edge.get("rc_species") or "")
        pc = str(edge.get("pc_species") or "")
        pair = (rc, pc) if rc <= pc else (pc, rc)
        current = best.get(pair)
        if current is None or _edge_rank(edge) < _edge_rank(current):
            best[pair] = edge
    return sorted(best.values(), key=_edge_rank)


def _edge_rank(edge: dict) -> tuple[float, int, str]:
    height = _finite(edge.get("height_kj"))
    ts_num = edge.get("ts")
    return (
        height if height is not None else math.inf,
        int(ts_num) if isinstance(ts_num, int) else 10**9,
        str(edge.get("scan") or ""),
    )


def _read_xyz_safe(path: Path) -> list | None:
    if not path.is_file():
        return None
    try:
        atoms = read_xyz(path)
    except (OSError, ValueError):
        return None
    return atoms if atoms else None


def _read_inp_state(folder: Path) -> tuple[int, int] | None:
    charge, mult = orca_input.folder_charge_mult(folder)
    if charge is None or mult is None:
        return None
    return int(charge), max(0, int(mult) - 1)


def _partner_atoms(
    step_dir: Path,
    partner: dict,
    ref_partner: dict | None,
) -> list | None:
    if ref_partner is not None and ref_partner.get("source") in _POOL_SOURCES:
        pool_dir = step_dir / str(ref_partner.get("job") or "")
        frames_path = precords.frames_file(pool_dir, str(ref_partner["source"]))
        frames = precords.pool_frames(frames_path)
        if frames:
            lowest = min(frames, key=lambda item: item[2])
            if lowest[1]:
                return lowest[1]
    partner_dir = step_dir / str(partner.get("job") or f"partners/{partner['label']}")
    atoms = _read_xyz_safe(partner_dir / "job.xyz")
    if atoms is not None:
        return atoms
    if partner_dir.is_dir():
        for xyz in sorted(partner_dir.glob("*.xyz")):
            atoms = _read_xyz_safe(xyz)
            if atoms is not None:
                return atoms
    return None


def _partner_spec(
    step_dir: Path,
    partner: dict,
    ref_partner: dict | None,
    solvent: str | None,
    temperature_k: float,
) -> _SpeciesSpec | None:
    label = str(partner["label"])
    atoms = _partner_atoms(step_dir, partner, ref_partner)
    if atoms is None:
        return None
    partner_dir = step_dir / str(partner.get("job") or f"partners/{label}")
    state = _read_inp_state(partner_dir)
    if state is None:
        pool_rec = precords.read_pool_record(step_dir, label)
        if pool_rec is not None and isinstance(pool_rec.charge, int):
            mult = pool_rec.mult if isinstance(pool_rec.mult, int) else 1
            state = (pool_rec.charge, max(0, mult - 1))
    if state is None:
        state = pdesc.partner_state(partner_dir, str(partner.get("smiles") or ""))
    charge, unpaired = state
    key = thermo_hash(atoms, charge, unpaired, solvent, temperature_k)
    return _SpeciesSpec(label=label, atoms=atoms, charge=charge,
                        unpaired=unpaired, key=key)


def _saddle_spec(
    step_dir: Path,
    edge: dict,
    layer: dict,
    solvent: str | None,
    temperature_k: float,
) -> _SpeciesSpec | None:
    rel_job = str(edge.get("job") or "")
    job_dir = step_dir / rel_job
    if not job_dir.is_dir():
        moved = precords.pruned_path(job_dir)
        if moved is not None and moved.is_dir():
            job_dir = moved
    atoms = _read_xyz_safe(job_dir / "ts.xyz") or _read_xyz_safe(job_dir / "job.xyz")
    if atoms is None:
        return None
    state = _read_inp_state(job_dir)
    if state is None:
        charge = int(layer["charge"]) if isinstance(layer.get("charge"), int) else 0
        mult = int(layer["mult"]) if isinstance(layer.get("mult"), int) else 1
        state = (charge, max(0, mult - 1))
    charge, unpaired = state
    key = thermo_hash(atoms, charge, unpaired, solvent, temperature_k)
    return _SpeciesSpec(label=rel_job, atoms=atoms, charge=charge,
                        unpaired=unpaired, key=key)


def _species_label(species_map: dict[str, dict], species_id: str | None) -> str | None:
    if not species_id:
        return None
    entry = species_map.get(species_id)
    if entry is None:
        return None
    return str(entry.get("smiles") or entry.get("formula") or "") or None


def _execute_tasks(
    tasks: list[_ThermoTask],
    xtb_env: pdesc.XtbEnv,
    cores: int,
) -> dict[str, dict[str, object] | None]:
    if not tasks:
        return {}
    if xtb_env.binary is None:
        raise PotStepError(
            "xtb not found; pass --xtb PATH or configure .chemchi.env"
        )
    workers = max(1, min(cores, len(tasks)))
    if workers == 1:
        return {task.key: _run_hess(xtb_env, task) for task in tasks}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {task.key: pool.submit(_run_hess, xtb_env, task) for task in tasks}
        return {key: fut.result() for key, fut in futures.items()}


@dataclass(frozen=True)
class _StepContext:
    """Shared per-step data for assembling reaction thermochemistry rows."""

    solvent: str | None
    temperature_k: float
    solvent_partners: int
    entries: dict[str, dict]
    species_map: dict[str, dict]
    cached_keys: set[str]


@dataclass(frozen=True)
class ThermoOptions:
    """Runtime options for `compute_step_thermo`."""

    temperature_k: float = DEFAULT_TEMPERATURE_K
    cores: int = 1
    xtb_env: pdesc.XtbEnv | None = None
    session_cache: dict[str, dict[str, object]] | None = None


def _build_reaction_row(
    edge: dict,
    ts_spec: _SpeciesSpec,
    partner_specs: list[_SpeciesSpec],
    ctx: _StepContext,
) -> dict[str, object] | None:
    ts_entry = ctx.entries.get(ts_spec.key)
    if ts_entry is None:
        return None
    partner_g_corr = 0.0
    partner_hashes: dict[str, str] = {}
    for spec in partner_specs:
        p_entry = ctx.entries.get(spec.key)
        if p_entry is None:
            return None
        partner_g_corr += float(p_entry["g_corr_eh"])
        partner_hashes[spec.label] = spec.key
    delta_e_kj = float(edge["height_kj"])
    delta_g_corr_kj = (float(ts_entry["g_corr_eh"]) - partner_g_corr) * EH_TO_KJ_PER_MOL
    delta_g_1atm_kj = delta_e_kj + delta_g_corr_kj
    molecularity = len(partner_specs)
    std_kj = standard_state_adjustment_kj(
        ctx.temperature_k,
        molecularity,
        ctx.solvent,
        solvent_partners=ctx.solvent_partners,
    )
    solv_molarity = (
        neat_solvent_molarity(ctx.solvent) if ctx.solvent_partners > 0 else None
    )
    std_label = _standard_state_label(ctx.solvent, ctx.solvent_partners)
    delta_g_1m_kj = (delta_g_1atm_kj + std_kj) if std_kj is not None else None
    was_cached = (
        ts_spec.key in ctx.cached_keys
        and all(p.key in ctx.cached_keys for p in partner_specs)
    )
    return {
        "ts": edge.get("ts"),
        "scan": edge.get("scan"),
        "job": edge.get("job"),
        "candidate": edge.get("candidate"),
        "rc_species": edge.get("rc_species"),
        "pc_species": edge.get("pc_species"),
        "rc_smiles": _species_label(ctx.species_map, edge.get("rc_species")),
        "pc_smiles": _species_label(ctx.species_map, edge.get("pc_species")),
        "same_graph": bool(edge.get("same_graph", False)),
        "molecularity": molecularity,
        "solvent_molarity": solv_molarity,
        "standard_state_label": std_label,
        "delta_e_kj": round(delta_e_kj, 2),
        "delta_g_corr_kj": round(delta_g_corr_kj, 2),
        "delta_g_1atm_kj": round(delta_g_1atm_kj, 2),
        "standard_state_kj": round(std_kj, 2) if std_kj is not None else None,
        "delta_g_1m_kj": round(delta_g_1m_kj, 2) if delta_g_1m_kj is not None else None,
        "imag_count": ts_entry.get("imag_count"),
        "ts_hash": ts_spec.key,
        "partner_hashes": partner_hashes,
        "cached": was_cached,
    }


def _collect_step_specs(
    step_dir: Path,
    document: Candidates,
    species_summary: dict,
    solvent: str | None,
    temperature_k: float,
) -> tuple[list[_SpeciesSpec], list[tuple[dict, _SpeciesSpec]], list[str]]:
    errors: list[str] = []
    ref = precords.read_reference(step_dir)
    ref_by_label = {
        str(item["label"]): item
        for item in (ref.partners if ref is not None else [])
    }
    partner_specs: list[_SpeciesSpec] = []
    for partner in document.partners or []:
        spec = _partner_spec(
            step_dir, partner, ref_by_label.get(str(partner["label"])),
            solvent, temperature_k,
        )
        if spec is None:
            errors.append(f"partner {partner['label']}: geometry unreadable")
        else:
            partner_specs.append(spec)

    layer = species_summary.get("layer") or {}
    unique_edges = select_unique_saddles(species_summary.get("edges") or [])
    saddle_specs: list[tuple[dict, _SpeciesSpec]] = []
    for edge in unique_edges:
        spec = _saddle_spec(step_dir, edge, layer, solvent, temperature_k)
        if spec is None:
            errors.append(f"saddle {edge.get('job')}: geometry unreadable")
        else:
            saddle_specs.append((edge, spec))
    return partner_specs, saddle_specs, errors


def _partition_specs(
    all_specs: list[_SpeciesSpec],
    entries: dict[str, dict],
    shared: dict[str, dict[str, object]],
    solvent: str | None,
    temperature_k: float,
) -> tuple[list[_ThermoTask], set[str]]:
    tasks_by_key: dict[str, _ThermoTask] = {}
    cached_keys: set[str] = set()
    for spec in all_specs:
        if spec.key in entries:
            cached_keys.add(spec.key)
        elif spec.key in shared:
            entries[spec.key] = shared[spec.key]
            cached_keys.add(spec.key)
        elif spec.key not in tasks_by_key:
            tasks_by_key[spec.key] = _ThermoTask(
                key=spec.key,
                atoms=spec.atoms,
                charge=spec.charge,
                unpaired=spec.unpaired,
                solvent=solvent,
                temperature_k=temperature_k,
            )
    return list(tasks_by_key.values()), cached_keys


def _write_step_thermo(
    step_path: Path,
    temperature_k: float,
    solvent: str | None,
    entries: dict[str, dict],
    reactions: list[dict[str, object]],
) -> bool:
    with pruntime.folder_lock(step_path, "thermo"):
        stored = precords.read_thermo(step_path) or {}
        merged = {
            k: v for k, v in (stored.get("entries") or {}).items()
            if isinstance(v, dict) and v.get("g_corr_eh") is not None
        }
        merged.update(entries)
        persisted_reactions = [
            {k: v for k, v in row.items() if k != "cached"}
            for row in reactions
        ]
        payload = {
            "temperature_k": temperature_k,
            "solvent": solvent,
            "entries": merged,
            "reactions": persisted_reactions,
        }
        if stored == payload:
            return False
        precords.update_step(step_path, thermo=payload)
        return True


def compute_step_thermo(
    step_dir: Path | str,
    step_label: str,
    options: ThermoOptions | None = None,
) -> tuple[dict[str, object], int, int]:
    """Evaluate (or load from `step.json["thermo"]`) quasi-RRHO free energies
    for one finished step. Returns `(step_report, computed_count, cached_count)`."""
    opts = ThermoOptions() if options is None else options
    step_path = Path(step_dir)
    document = precords.read_candidates(step_path)
    species_summary = ReactionFolder.open(step_path, document).species()
    layer = species_summary.get("layer") or {}
    solvent = normalize_solvent(layer.get("solvent") or document.solvent)
    molecularity = len(document.partners or [])
    solvent_partners = _count_solvent_partners(document.partners, solvent)
    solv_molarity = neat_solvent_molarity(solvent) if solvent_partners > 0 else None
    std_label = _standard_state_label(solvent, solvent_partners)
    std_kj = standard_state_adjustment_kj(
        opts.temperature_k,
        max(1, molecularity),
        solvent,
        solvent_partners=solvent_partners,
    )

    partner_specs, saddle_specs, errors = _collect_step_specs(
        step_path, document, species_summary, solvent, opts.temperature_k,
    )
    if not saddle_specs:
        return (
            {
                "step": step_label,
                "solvent": solvent,
                "temperature_k": opts.temperature_k,
                "molecularity": molecularity,
                "solvent_molarity": solv_molarity,
                "standard_state_label": std_label,
                "standard_state_kj": round(std_kj, 2) if std_kj is not None else None,
                "partners": [],
                "reactions": [],
                "errors": errors,
            },
            0,
            0,
        )

    stored = precords.read_thermo(step_path) or {}
    entries: dict[str, dict] = {
        k: v for k, v in (stored.get("entries") or {}).items()
        if isinstance(v, dict) and v.get("g_corr_eh") is not None
    }
    shared = {} if opts.session_cache is None else opts.session_cache
    for key, val in entries.items():
        shared.setdefault(key, val)

    all_specs = [*partner_specs, *(spec for _edge, spec in saddle_specs)]
    tasks, cached_keys = _partition_specs(
        all_specs, entries, shared, solvent, opts.temperature_k,
    )
    resolved = pdesc.resolve_xtb(root=step_path) if opts.xtb_env is None else opts.xtb_env
    fresh = _execute_tasks(tasks, resolved, opts.cores)
    computed_count = 0
    for key, result in fresh.items():
        if result is None:
            errors.append(f"xtb --hess failed for geometry {key[:12]}")
            continue
        entries[key] = result
        shared[key] = result
        computed_count += 1

    species_map = {
        str(sp["id"]): sp for sp in (species_summary.get("species") or [])
        if isinstance(sp, dict) and sp.get("id")
    }
    ctx = _StepContext(
        solvent=solvent,
        temperature_k=opts.temperature_k,
        solvent_partners=solvent_partners,
        entries=entries,
        species_map=species_map,
        cached_keys=cached_keys,
    )
    reactions: list[dict[str, object]] = []
    if len(partner_specs) == molecularity:
        for edge, ts_spec in saddle_specs:
            row = _build_reaction_row(edge, ts_spec, partner_specs, ctx)
            if row is not None:
                reactions.append(row)

    had_fresh_species = exnetwork.stored_species_summary(step_path) is not None
    if _write_step_thermo(step_path, opts.temperature_k, solvent, entries, reactions):
        if had_fresh_species:
            ReactionFolder.open(step_path, document).write_species()
    report: dict[str, object] = {
        "step": step_label,
        "solvent": solvent,
        "temperature_k": opts.temperature_k,
        "molecularity": molecularity,
        "solvent_molarity": solv_molarity,
        "standard_state_label": std_label,
        "standard_state_kj": round(std_kj, 2) if std_kj is not None else None,
        "partners": [
            {
                "label": spec.label,
                "hash": spec.key,
                "g_corr_eh": (
                    round(float(entries[spec.key]["g_corr_eh"]), 6)
                    if spec.key in entries else None
                ),
                "cached": spec.key in cached_keys,
            }
            for spec in partner_specs
        ],
        "reactions": reactions,
        "errors": errors,
    }
    return report, computed_count, len(cached_keys)


def _step_unfinished_reason(step_dir: Path) -> str | None:
    if pprune.is_pruned(step_dir):
        return None
    try:
        document = precords.read_candidates(step_dir)
        counts = ReactionFolder.open(step_dir, document).status().counts
    except Exception as exc:
        return str(exc)
    return pprune.unfinished(step_dir, counts)


def pot_thermo(
    folder: Path | str,
    root: Path | str,
    *,
    step: str | None = None,
    cores: int = 1,
    xtb: Path | str | None = None,
) -> dict[str, object]:
    """Run post-step quasi-RRHO thermochemistry on a pot (all finished steps
    or `--step STEP`) or directly on a single Reaction folder."""
    if cores < 1:
        raise pmanifest.PotError(f"--cores must be at least 1, got {cores}")
    target = Path(folder)
    is_pot = pmanifest.resolve_manifest_path(target) is not None
    if not is_pot:
        if step is not None:
            raise pmanifest.PotError(
                f"{target} holds no pot.json, so it takes no --step"
            )
        why = _step_unfinished_reason(target)
        if why is not None:
            raise pmanifest.PotError(f"{target} is not finished: {why}")
        enclosing = _enclosing_pot(target.parent)
        temp_k = _pot_temperature(enclosing)
        xtb_env = pdesc.resolve_xtb(root=root, explicit=xtb)
        opts = ThermoOptions(temperature_k=temp_k, cores=cores, xtb_env=xtb_env)
        report, computed, cached = compute_step_thermo(target, target.name, opts)
        return {
            "schema": pmanifest.POT_SCHEMA,
            "name": target.name,
            "folder": str(target),
            "temperature_k": temp_k,
            "steps": [report],
            "skipped": [],
            "computed": computed,
            "cached": cached,
        }

    manifest = pmanifest.read_manifest(target)
    temp_k = _manifest_temperature(manifest)
    xtb_env = pdesc.resolve_xtb(root=root, explicit=xtb)
    opts = ThermoOptions(
        temperature_k=temp_k,
        cores=cores,
        xtb_env=xtb_env,
        session_cache={},
    )
    steps_out: list[dict[str, object]] = []
    skipped: list[dict[str, str]] = []
    total_computed = 0
    total_cached = 0

    if step is not None:
        step_dir = pmanifest.resolve_step_dir(step, Path(root), target)
        why = _step_unfinished_reason(step_dir)
        if why is not None:
            raise pmanifest.PotError(f"{step} is not finished: {why}")
        try:
            label = step_dir.resolve().relative_to(target.resolve()).as_posix()
        except ValueError:
            label = step_dir.name
        report, computed, cached = compute_step_thermo(step_dir, label, opts)
        steps_out.append(report)
        total_computed += computed
        total_cached += cached
    else:
        for rel in pmanifest.discover_steps(target):
            step_dir = target / rel
            why = _step_unfinished_reason(step_dir)
            if why is not None:
                skipped.append({"step": rel, "reason": why})
                continue
            report, computed, cached = compute_step_thermo(step_dir, rel, opts)
            steps_out.append(report)
            total_computed += computed
            total_cached += cached

    return {
        "schema": manifest.schema,
        "name": manifest.name,
        "folder": str(target),
        "temperature_k": temp_k,
        "steps": steps_out,
        "skipped": skipped,
        "computed": total_computed,
        "cached": total_cached,
    }


def _enclosing_pot(folder: Path) -> Path | None:
    here = folder.resolve()
    for candidate in (here, *here.parents):
        if pmanifest.resolve_manifest_path(candidate) is not None:
            return candidate
    return None


def _manifest_temperature(manifest: pmanifest.PotManifest) -> float:
    if manifest.conditions is not None and manifest.conditions.temperature_k is not None:
        return float(manifest.conditions.temperature_k)
    return DEFAULT_TEMPERATURE_K


def _pot_temperature(pot_dir: Path | None) -> float:
    if pot_dir is None:
        return DEFAULT_TEMPERATURE_K
    return _manifest_temperature(pmanifest.read_manifest(pot_dir))
