"""On-the-fly isodesmic pH/pKa reference cache and prep-step thermodynamics.

Scores CREST `deprotonate` / `protonate` ensembles (`pot check-prep`) and
annotates `protonate` / `deprotonate` preparation edges in `pot route` using a
balanced isodesmic proton-transfer reaction against a charge-matched conjugate
reference pair `(HRef, Ref-)` (or `(HRef+, Ref)`).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
from dataclasses import dataclass
from pathlib import Path

from . import campaign_manifest as cmanifest
from . import campaign_provenance as cprov
from . import cresttoml, envfile, explore_optimise, explore_species as exspecies
from . import geometry, runner, selection
from .campaign_manifest import (
    CAMPAIGN_SCHEMA,
    DEFAULT_TEMPERATURE_K,
    CampaignError,
    Conditions,
)
from .errors import UsageError
from .explore_shared import REFERENCE_LEVEL
from .units import EH_TO_KJ_PER_MOL

R_KJ_PER_MOL_K = 8.314462618 / 1000.0
REF_CACHE_SCHEMA = 1
ISODESMIC_LABEL = "exploratory xtb isodesmic, not a barrier"

_SLUG_RE = re.compile(r"[^a-z0-9]+")

PREP_THERMO_KINDS = ("deprotonate", "protonate")


@dataclass(frozen=True)
class RefPair:
    """Conjugate acid/base reference pair for balanced isodesmic scoring."""

    label: str
    acid_ref: str
    base_ref: str
    ref_pka: float
    builtin: bool = False


@dataclass(frozen=True)
class IsodesmicScore:
    """Exploratory isodesmic proton-transfer thermodynamics at `(pH, T)`."""

    delta_e_iso_kj: float
    pka_est: float
    delta_g_prep_kj: float


@dataclass(frozen=True)
class RefEnergies:
    """Electronic energies (Eh) and pKa of a conjugate reference pair."""

    acid_ref_eh: float
    base_ref_eh: float
    ref_pka: float


@dataclass(frozen=True)
class RefLookup:
    """Context for resolving and caching reference species energies."""

    pot_dir: Path
    root: Path
    method: str = REFERENCE_LEVEL
    solvent: str | None = None
    xtb: str | None = None


@dataclass(frozen=True)
class ResolvedRefPair:
    """Reference pair with resolved electronic energies (Eh) and cache metadata."""

    pair: RefPair
    acid_ref_eh: float
    base_ref_eh: float
    acid_source: str
    base_source: str
    method: str
    solvent: str | None

    def energies(self) -> RefEnergies:
        return RefEnergies(
            acid_ref_eh=self.acid_ref_eh,
            base_ref_eh=self.base_ref_eh,
            ref_pka=self.pair.ref_pka,
        )


BUILTIN_AQUEOUS_REFS: dict[str, RefPair] = {
    "deprotonate": RefPair(
        label="AcOH / AcO-",
        acid_ref="CC(=O)O",
        base_ref="CC(=O)[O-]",
        ref_pka=4.76,
        builtin=True,
    ),
    "protonate": RefPair(
        label="NH4+ / NH3",
        acid_ref="[NH4+]",
        base_ref="N",
        ref_pka=9.25,
        builtin=True,
    ),
}


def rt_ln10_kj(temperature_k: float = DEFAULT_TEMPERATURE_K) -> float:
    """`RT ln(10)` in kJ/mol at `temperature_k`."""
    return R_KJ_PER_MOL_K * temperature_k * math.log(10.0)


def isodesmic_prep_score(
    kind: str,
    energies_eh: tuple[float, float],
    ref: RefEnergies,
    ph: float,
    temperature_k: float = DEFAULT_TEMPERATURE_K,
) -> IsodesmicScore:
    """Compute balanced isodesmic `ΔE_iso`, estimated `pKa`, and
    `ΔG_prep(pH)` (all energies in kJ/mol) for `deprotonate` or `protonate`,
    given `energies_eh = (parent_eh, child_eh)`.

    - `deprotonate` (`AH + Ref- -> A- + HRef`):
      `ΔE_iso = (E(A-) + E(HRef)) - (E(AH) + E(Ref-))`
      `pKa_est = pKa(HRef) + ΔE_iso / (RT ln 10)`
      `ΔG_prep(pH) = ΔE_iso + RT ln 10 * (pKa(HRef) - pH)`
    - `protonate` (`B + HRef+ -> BH+ + Ref`):
      `ΔE_iso = (E(BH+) + E(Ref)) - (E(B) + E(HRef+))`
      `pKa_est = pKa(HRef+) - ΔE_iso / (RT ln 10)`
      `ΔG_prep(pH) = ΔE_iso + RT ln 10 * (pH - pKa(HRef+))`
    """
    if kind not in PREP_THERMO_KINDS:
        raise CampaignError(
            f"unsupported prep kind {kind!r} (expected deprotonate or protonate)")
    parent_eh, child_eh = energies_eh
    scale = rt_ln10_kj(temperature_k)
    if kind == "deprotonate":
        delta_e_eh = (child_eh + ref.acid_ref_eh) - (parent_eh + ref.base_ref_eh)
        delta_e_kj = delta_e_eh * EH_TO_KJ_PER_MOL
        pka_est = ref.ref_pka + delta_e_kj / scale
        delta_g_kj = delta_e_kj + scale * (ref.ref_pka - ph)
    else:
        delta_e_eh = (child_eh + ref.base_ref_eh) - (parent_eh + ref.acid_ref_eh)
        delta_e_kj = delta_e_eh * EH_TO_KJ_PER_MOL
        pka_est = ref.ref_pka - delta_e_kj / scale
        delta_g_kj = delta_e_kj + scale * (ph - ref.ref_pka)
    return IsodesmicScore(
        delta_e_iso_kj=delta_e_kj,
        pka_est=pka_est,
        delta_g_prep_kj=delta_g_kj,
    )


def _normalize_solvent(solvent: str | None) -> str | None:
    if solvent is None:
        return None
    cleaned = solvent.strip()
    if not cleaned or cleaned.lower() in ("none", "gas", "gas-phase", "gasphase"):
        return None
    return cleaned


def select_ref_pair(conditions: Conditions | None, kind: str,
                    solvent: str | None) -> RefPair:
    """Select the custom conjugate reference pair from `[conditions]`, or a
    charge-matched built-in aqueous default when `solvent` is water. Refuses
    non-aqueous / gas-phase solvents without an explicit custom pair."""
    if kind not in PREP_THERMO_KINDS:
        raise CampaignError(
            f"unsupported prep kind {kind!r} (expected deprotonate or protonate)")
    if (conditions is not None and conditions.acid_ref is not None
            and conditions.base_ref is not None and conditions.ref_pka is not None):
        return RefPair(
            label=f"{conditions.acid_ref} / {conditions.base_ref}",
            acid_ref=conditions.acid_ref,
            base_ref=conditions.base_ref,
            ref_pka=conditions.ref_pka,
            builtin=False,
        )
    norm_solv = _normalize_solvent(solvent)
    if norm_solv is not None and norm_solv.lower() == "water":
        return BUILTIN_AQUEOUS_REFS[kind]
    solv_label = norm_solv or "gas phase"
    raise CampaignError(
        f"no built-in pKa reference for {solv_label}; set --acid-ref, "
        "--base-ref, and --ref-pka via `chemchi pot conditions`")


def _slug(text: str) -> str:
    return _SLUG_RE.sub("-", text.strip().lower()).strip("-") or "default"


def ref_cache_dir(pot_dir: Path | str, method: str,
                  solvent: str | None) -> Path:
    """Directory `<pot>/refs/<method>-<solvent>/` holding cached reference
    energies."""
    solv_slug = _slug(_normalize_solvent(solvent) or "gas")
    return Path(pot_dir) / "refs" / f"{_slug(method)}-{solv_slug}"


def _ref_cache_file(cache_dir: Path, spec: str, method: str,
                    solvent: str | None) -> Path:
    digest = hashlib.sha256(
        f"{method}|{solvent or 'gas'}|{spec}".encode("utf-8")
    ).hexdigest()[:16]
    return cache_dir / f"ref_{digest}.json"


def _read_cached_energy(cache_file: Path, spec: str, method: str,
                        solvent: str | None) -> float | None:
    if not cache_file.is_file():
        return None
    try:
        doc = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or doc.get("schema") != REF_CACHE_SCHEMA:
        return None
    if (doc.get("spec") != spec or doc.get("method") != method
            or doc.get("solvent") != solvent):
        return None
    energy = doc.get("energy_eh")
    if isinstance(energy, (int, float)) and not isinstance(energy, bool) and math.isfinite(float(energy)):
        return float(energy)
    return None


def _write_cached_energy(cache_file: Path, record: dict[str, object]) -> None:
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    temp = cache_file.with_name(f".{cache_file.name}.tmp")
    try:
        temp.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
        os.replace(temp, cache_file)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def _resolve_existing_ref_path(spec: str, pot_dir: Path,
                               root: Path) -> Path | None:
    candidate = Path(spec)
    if candidate.is_absolute():
        return candidate if candidate.exists() else None
    for base in (pot_dir, root):
        joined = base / candidate
        if joined.exists():
            return joined
    if candidate.exists():
        return candidate
    return None


def _read_supplied_ref_energy(path: Path, spec: str) -> float:
    if path.is_dir():
        for name in ("xtbopt.xyz", "job.xyz"):
            xyz = path / name
            if xyz.is_file():
                info = cprov.inspect_endpoint(path.parent, str(xyz))
                if info.get("energy_eh") is not None:
                    return float(info["energy_eh"])
        info = cprov.inspect_endpoint(path.parent, str(path))
        if info.get("energy_eh") is not None:
            return float(info["energy_eh"])
        raise CampaignError(f"reference {spec!r}: no energy found in {path}")
    info = cprov.inspect_endpoint(path.parent, str(path))
    if info.get("energy_eh") is None:
        raise CampaignError(f"reference {spec!r}: no energy found in {path}")
    return float(info["energy_eh"])


def _compute_ref_energy_xtb(
    spec: str,
    solvent: str | None,
    root: Path,
    xtb: str | None,
) -> tuple[float, int, int]:
    from ..build import species as chemistry

    state = chemistry.stated_state(spec)
    if state is None:
        raise CampaignError(
            f"reference {spec!r}: invalid SMILES and not an existing path")
    charge, unpaired = state
    forms = chemistry.species_forms(spec, charge, unpaired, budget=None)
    if not forms:
        raise CampaignError(f"reference {spec!r}: could not embed 3D coordinates")

    env_path, env = envfile.root_environment(root, dict(os.environ))
    try:
        binary = runner.find_program("xtb", explicit=xtb, env=env, env_file=env_path)
    except UsageError as exc:
        raise CampaignError(str(exc)) from None

    best_energy: float | None = None
    for form in forms:
        result = explore_optimise.optimise(binary, form, solvent, env)
        energy = result.get("energy")
        if result.get("converged") and energy is not None:
            if best_energy is None or float(energy) < best_energy:
                best_energy = float(energy)
    if best_energy is None:
        raise CampaignError(
            f"reference {spec!r}: GFN2-xTB optimization failed to converge")
    return best_energy, charge, unpaired


def resolve_ref_energy(lookup: RefLookup, spec: str) -> tuple[float, str]:
    """Resolve one reference species (`acid_ref` or `base_ref`) to
    `(energy_eh, source)` where `source` is `'supplied'`, `'cache'`, or `'xtb'`."""
    norm_solv = _normalize_solvent(lookup.solvent)
    existing = _resolve_existing_ref_path(spec, lookup.pot_dir, lookup.root)
    if existing is not None:
        return _read_supplied_ref_energy(existing, spec), "supplied"

    cache_dir = ref_cache_dir(lookup.pot_dir, lookup.method, norm_solv)
    cache_file = _ref_cache_file(cache_dir, spec, lookup.method, norm_solv)
    cached = _read_cached_energy(cache_file, spec, lookup.method, norm_solv)
    if cached is not None:
        return cached, "cache"

    energy, charge, unpaired = _compute_ref_energy_xtb(
        spec, norm_solv, lookup.root, lookup.xtb)
    _write_cached_energy(cache_file, {
        "schema": REF_CACHE_SCHEMA,
        "spec": spec,
        "source": "xtb",
        "method": lookup.method,
        "solvent": norm_solv,
        "charge": charge,
        "unpaired": unpaired,
        "energy_eh": energy,
    })
    return energy, "xtb"


def resolve_ref_pair(
    lookup: RefLookup,
    conditions: Conditions | None,
    kind: str,
) -> ResolvedRefPair:
    """Resolve both members of the active reference pair (using supplied paths,
    `<pot>/refs/<method>-<solvent>/` cache, or on-the-fly GFN2-xTB)."""
    norm_solv = _normalize_solvent(lookup.solvent)
    pair = select_ref_pair(conditions, kind, norm_solv)
    acid_eh, acid_src = resolve_ref_energy(lookup, pair.acid_ref)
    base_eh, base_src = resolve_ref_energy(lookup, pair.base_ref)
    return ResolvedRefPair(
        pair=pair,
        acid_ref_eh=acid_eh,
        base_ref_eh=base_eh,
        acid_source=acid_src,
        base_source=base_src,
        method=lookup.method,
        solvent=norm_solv,
    )


def _resolve_job_dir(raw_job: str, pot_dir: Path, root: Path) -> Path:
    path = Path(raw_job)
    if path.is_absolute() or path.exists():
        return path
    for base in (root, pot_dir):
        joined = base / path
        if joined.exists():
            return joined
    return path


def _parent_energy_for_job(job_dir: Path, pot_dir: Path, root: Path) -> float:
    xyz = job_dir / "job.xyz"
    if xyz.is_file():
        info = cprov.inspect_endpoint(job_dir, str(xyz))
        if info.get("energy_eh") is not None:
            return float(info["energy_eh"])
    # Fall back to provenance parent geometry if job.xyz lacks an energy comment.
    toml_path = job_dir / "job.toml"
    if toml_path.is_file():
        members = cprov.walk_provenance(pot_dir, root, job_dir).members
        for member in reversed(members[:-1]):
            inspected = cprov.inspect_member(pot_dir, member)
            if inspected.get("start_energy_eh") is not None:
                return float(inspected["start_energy_eh"])
    raise CampaignError(
        f"{job_dir}: parent energy not found in job.xyz comment line; "
        "ensure the input structure carries its xtb energy")


def _frame_smiles(atoms: list, charge: int | None) -> str | None:
    from ..build import structure

    if not atoms or charge is None:
        return None
    try:
        meta = structure.species_metadata(atoms, charge)
        val = meta.get("smiles") if isinstance(meta, dict) else None
        return str(val) if isinstance(val, str) and val else None
    except Exception:
        return None


@dataclass(frozen=True)
class _EnsembleScoringContext:
    kind: str
    parent_eh: float
    resolved_ref: ResolvedRefPair
    ph: float
    temperature_k: float
    out_charge: int | None
    mult: int | None


def _score_ensemble_frames(
    frames: list[tuple[str, list]],
    ctx: _EnsembleScoringContext,
) -> list[dict[str, object]]:
    ref_energies = ctx.resolved_ref.energies()
    scored: list[tuple[float, int, dict[str, object]]] = []
    for point_idx, (comment, atoms) in enumerate(frames, 1):
        energy = _comment_energy(comment)
        if energy is None:
            continue
        score = isodesmic_prep_score(
            ctx.kind, (ctx.parent_eh, energy), ref_energies,
            ctx.ph, ctx.temperature_k,
        )
        elements = [a[0] for a in atoms]
        bond_pairs = geometry.bonds(atoms)
        sp = exspecies.species_of(elements, bond_pairs)
        sp_id = (exspecies.species_id(sp, ctx.out_charge, ctx.mult)
                 if sp is not None else None)
        row: dict[str, object] = {
            "point": point_idx,
            "species_id": sp_id,
            "formula": selection.formula(atoms),
            "smiles": _frame_smiles(atoms, ctx.out_charge),
            "charge": ctx.out_charge,
            "mult": ctx.mult,
            "energy_eh": energy,
            "delta_e_iso_kj": round(score.delta_e_iso_kj, 2),
            "pka_est": round(score.pka_est, 2),
            "delta_g_prep_kj": round(score.delta_g_prep_kj, 2),
        }
        scored.append((score.delta_g_prep_kj, point_idx, row))
    scored.sort(key=lambda item: (item[0], item[1]))
    return [{**item[2], "rank": idx} for idx, item in enumerate(scored, 1)]


_ENERGY_RE = re.compile(r"(?:energy:\s*|^\s*)(-?\d+\.\d+)", re.IGNORECASE)


def _comment_energy(comment: str) -> float | None:
    match = _ENERGY_RE.search(comment or "")
    if match is None:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def _read_job_level(job_dir: Path) -> tuple[str, str | None, int | None, int | None]:
    toml_path = job_dir / "job.toml"
    doc = cresttoml.read(toml_path) if toml_path.is_file() else None
    if doc is None:
        return REFERENCE_LEVEL, None, None, None
    levels = cresttoml.levels(doc)
    first = levels[0] if levels else {}
    raw_method = str(first.get("method") or "gfn2").strip().lower()
    method = cresttoml.METHOD_NAMES.get(raw_method, raw_method.upper() or REFERENCE_LEVEL)
    solvent: str | None = None
    for key in ("alpb", "gbsa"):
        val = first.get(key)
        if isinstance(val, str) and val.strip():
            solvent = val.strip()
            break
    chrg = first.get("chrg", first.get("charge"))
    charge = int(chrg) if isinstance(chrg, int) else 0
    uhf = first.get("uhf")
    mult = int(uhf) + 1 if isinstance(uhf, int) else 1
    return method, solvent, charge, mult


def check_prep_ensemble(
    pot_dir: Path | str,
    root: Path | str,
    job: str,
    *,
    ph: float | None = None,
    xtb: str | None = None,
) -> dict[str, object]:
    """Score every protomer/deprotomer site in a finished CREST `deprotonate`
    or `protonate` ensemble using existing energies + the cached reference pair."""
    pot = Path(pot_dir)
    root_path = Path(root)
    manifest = cmanifest.read_manifest(pot)
    cond = manifest.conditions

    effective_ph = ph if ph is not None else (cond.ph if cond is not None else None)
    if effective_ph is None:
        raise CampaignError(
            "no pH is set; pass --ph VALUE or set it via `chemchi pot conditions`")
    temperature_k = cond.temperature_k if cond is not None else DEFAULT_TEMPERATURE_K

    job_dir = _resolve_job_dir(job, pot, root_path)
    kind = cprov.classify_member(job_dir)
    if kind not in PREP_THERMO_KINDS:
        raise CampaignError(
            f"{job}: expected a CREST deprotonate or protonate job, got {kind}")

    ensemble_file = job_dir / ("deprotonated.xyz" if kind == "deprotonate"
                               else "protonated.xyz")
    if not ensemble_file.is_file():
        raise CampaignError(
            f"{job}: {ensemble_file.name} not found (has the CREST job finished?)")
    try:
        frames = geometry.read_xyz_frames(ensemble_file)
    except (OSError, ValueError) as exc:
        raise CampaignError(f"{ensemble_file}: cannot read ensemble ({exc})") from None
    if not frames:
        raise CampaignError(f"{ensemble_file}: ensemble holds no frames")

    method, job_solvent, in_charge, mult = _read_job_level(job_dir)
    solvent = (job_solvent if job_solvent is not None
               else (cond.solvent if cond is not None else None))
    parent_eh = _parent_energy_for_job(job_dir, pot, root_path)
    lookup = RefLookup(pot_dir=pot, root=root_path, method=method,
                       solvent=solvent, xtb=xtb)
    resolved_ref = resolve_ref_pair(lookup, cond, kind)

    delta_q = -1 if kind == "deprotonate" else 1
    out_charge = (in_charge + delta_q) if in_charge is not None else None
    ctx = _EnsembleScoringContext(
        kind=kind, parent_eh=parent_eh, resolved_ref=resolved_ref,
        ph=effective_ph, temperature_k=temperature_k,
        out_charge=out_charge, mult=mult,
    )
    sites = _score_ensemble_frames(frames, ctx)
    if not sites:
        raise CampaignError(
            f"{ensemble_file}: no frames carried an electronic energy")

    return {
        "schema": CAMPAIGN_SCHEMA,
        "name": manifest.name,
        "folder": str(pot),
        "job": cmanifest.relative_path(pot, job_dir),
        "kind": kind,
        "method": method,
        "solvent": _normalize_solvent(solvent),
        "ph": effective_ph,
        "temperature_k": temperature_k,
        "parent_energy_eh": parent_eh,
        "label": ISODESMIC_LABEL,
        "reference": {
            "label": resolved_ref.pair.label,
            "acid_ref": resolved_ref.pair.acid_ref,
            "base_ref": resolved_ref.pair.base_ref,
            "ref_pka": resolved_ref.pair.ref_pka,
            "builtin": resolved_ref.pair.builtin,
            "acid_ref_eh": resolved_ref.acid_ref_eh,
            "base_ref_eh": resolved_ref.base_ref_eh,
            "acid_source": resolved_ref.acid_source,
            "base_source": resolved_ref.base_source,
        },
        "sites": sites,
    }


def annotate_route_prep_steps(
    pot_dir: Path | str,
    root: Path | str,
    routed: dict,
    *,
    xtb: str | None = None,
) -> dict:
    """When `[conditions].ph` is active and a valid reference pair applies,
    attach an exploratory isodesmic `prep_thermo` annotation to `protonate` /
    `deprotonate` prep steps in `routed` without changing layer minimax heights."""
    pot = Path(pot_dir)
    manifest = cmanifest.read_manifest(pot)
    cond = manifest.conditions
    if cond is None or cond.ph is None:
        return routed

    routes = routed.get("routes") or []
    if not any(r.get("prep_steps") for r in routes):
        return routed

    resolved_cache: dict[tuple[str, str, str | None], ResolvedRefPair | None] = {}
    for route in routes:
        segments = route.get("segments") or []
        for idx, prep in enumerate(route.get("prep_steps") or []):
            kind = prep.get("kind")
            p_e = prep.get("parent_energy_eh")
            c_e = prep.get("child_energy_eh")
            if kind not in PREP_THERMO_KINDS or p_e is None or c_e is None:
                continue
            seg_layer = (segments[idx]["layer"] if idx < len(segments) else {})
            method = str(seg_layer.get("method") or REFERENCE_LEVEL)
            solvent = (seg_layer.get("solvent")
                       if seg_layer.get("solvent") is not None else cond.solvent)
            cache_key = (kind, method, _normalize_solvent(solvent))
            if cache_key not in resolved_cache:
                try:
                    lookup = RefLookup(pot_dir=pot, root=Path(root),
                                       method=method, solvent=solvent, xtb=xtb)
                    resolved_cache[cache_key] = resolve_ref_pair(lookup, cond, kind)
                except CampaignError:
                    resolved_cache[cache_key] = None
            ref = resolved_cache[cache_key]
            if ref is None:
                continue
            score = isodesmic_prep_score(
                kind, (float(p_e), float(c_e)), ref.energies(),
                cond.ph, cond.temperature_k,
            )
            prep["prep_thermo"] = {
                "delta_e_iso_kj": round(score.delta_e_iso_kj, 2),
                "pka_est": round(score.pka_est, 2),
                "delta_g_prep_kj": round(score.delta_g_prep_kj, 2),
                "ph": cond.ph,
                "temperature_k": cond.temperature_k,
                "ref_label": ref.pair.label,
                "ref_pka": ref.pair.ref_pka,
                "label": ISODESMIC_LABEL,
            }
    return routed
