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
import shlex
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import commandjob, cresttoml, envfile, pot_optimise, pot_pools
from . import pot_species as exspecies
from . import geometry, graph as cgraph, runner, selection, xtblog
from . import pot_manifest as pmanifest
from . import pot_graph as pgraph
from . import pot_provenance as pprov
from .pot_manifest import (
    CAMPAIGN_SCHEMA,
    DEFAULT_TEMPERATURE_K,
    Conditions,
    PotError,
)
from .errors import UsageError
from .pot_shared import REFERENCE_LEVEL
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
        raise PotError(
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
        raise PotError(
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
    raise PotError(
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
    """The finished job or geometry a reference names, or None: a reference
    is most often a SMILES, so a name found nowhere is not a path, and the pot
    is searched before the job root because supplied references live in it."""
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


def _endpoint_energy(path: Path) -> float | None:
    return pgraph.inspect_endpoint(path.parent, str(path)).energy_eh


def _read_supplied_ref_energy(path: Path, spec: str) -> float:
    candidates = ([path / name for name in ("xtbopt.xyz", "job.xyz")
                   if (path / name).is_file()] if path.is_dir() else [])
    for candidate in [*candidates, path]:
        energy = _endpoint_energy(candidate)
        if energy is not None:
            return float(energy)
    raise PotError(f"reference {spec!r}: no energy found in {path}")


def _compute_ref_energy_xtb(
    spec: str,
    solvent: str | None,
    root: Path,
    xtb: str | None,
) -> tuple[float, int, int]:
    from ..build import species as chemistry

    state = chemistry.stated_state(spec)
    if state is None:
        raise PotError(
            f"reference {spec!r}: invalid SMILES and not an existing path")
    charge, unpaired = state
    forms = chemistry.species_forms(spec, charge, unpaired, budget=None)
    if not forms:
        raise PotError(f"reference {spec!r}: could not embed 3D coordinates")

    env_path, env = envfile.root_environment(root, dict(os.environ))
    try:
        binary = runner.find_program("xtb", explicit=xtb, env=env, env_file=env_path)
    except UsageError as exc:
        raise PotError(str(exc)) from None

    best_energy: float | None = None
    for form in forms:
        result = pot_optimise.optimise(binary, form, solvent, env)
        energy = result.get("energy")
        if result.get("converged") and energy is not None:
            if best_energy is None or float(energy) < best_energy:
                best_energy = float(energy)
    if best_energy is None:
        raise PotError(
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


def _levels_match(
    expected_method: str,
    expected_solvent: str | None,
    got_method: str | None,
    got_solvent: str | None,
) -> bool:
    if got_method is not None and got_method.strip().lower() != expected_method.strip().lower():
        return False
    exp_s = _normalize_solvent(expected_solvent)
    got_s = _normalize_solvent(got_solvent)
    return (exp_s or "").lower() == (got_s or "").lower()


def _parent_source_label(target: Path, pot_dir: Path, root: Path) -> str:
    resolved = target.resolve()
    for base in (pot_dir.resolve(), root.resolve()):
        if resolved.is_relative_to(base):
            rel = resolved.relative_to(base)
            return str(rel) if str(rel) != "." else target.name
    return target.name


def _frame_energy(path: Path, point: int | None) -> float | None:
    if not path.is_file():
        return None
    try:
        frames = geometry.read_xyz_frames(path)
    except (OSError, ValueError):
        return None
    if not frames:
        return None
    idx = (point - 1) if point is not None else 0
    if idx < 0 or idx >= len(frames):
        return None
    return pgraph.comment_energy(frames[idx][0])


_PROGRAM_CALL_RE = re.compile(r"^[ \t]*program call[ \t]*:[ \t]*(\S.*?)[ \t]*$", re.M)


def _xtb_dir_level(folder: Path) -> tuple[str | None, str | None]:
    for name in ("job.xtb", *sorted(p.name for p in folder.glob("*.xtb"))):
        path = folder / name
        if not path.is_file():
            continue
        tokens = commandjob.read_job_file(path, "xtb")
        if tokens:
            return xtblog.command_level(tokens)
    for log_name in ("xtb.log", "job.log", "xtb.out"):
        log_path = folder / log_name
        if not log_path.is_file():
            continue
        try:
            head = log_path.read_text(encoding="utf-8", errors="replace")[:8192]
        except OSError:
            continue
        match = _PROGRAM_CALL_RE.search(head)
        if match is not None:
            try:
                return xtblog.command_level(shlex.split(match.group(1)))
            except ValueError:
                continue
    return None, None


def _crest_parent_energy(
    folder: Path, point: int | None, method: str, solvent: str | None,
) -> float | None:
    doc = cresttoml.read(folder / "job.toml")
    if doc is None:
        return None
    p_method, p_solvent, _, _ = pgraph.crest_job_level(doc)
    if not _levels_match(method, solvent, p_method, p_solvent):
        return None
    candidates = (
        ("crest_conformers.xyz", "crest_ensemble.xyz", "deprotonated.xyz",
         "protonated.xyz", "tautomers.xyz")
        if point is not None
        else ("crest_best.xyz", "crestopt.xyz", "xtbopt.xyz",
              "crest_conformers.xyz", "job.xyz")
    )
    for name in candidates:
        energy = _frame_energy(folder / name, point)
        if energy is not None:
            return energy
    return None


def _explore_parent_energy(
    folder: Path, method: str, solvent: str | None,
) -> float | None:
    try:
        summary = pgraph.read_species_summary(folder, folder.name)
    except PotError:
        return None
    layer = summary["layer"]
    if not _levels_match(method, solvent, layer.get("method"), layer.get("solvent")):
        return None
    energy = summary["start"].get("energy_eh")
    return float(energy) if energy is not None else None


def _orca_parent_energy(
    folder: Path, inp: Path, point: int | None, method: str, solvent: str | None,
) -> float | None:
    p_method, p_solvent, _, _ = pgraph.orca_job_level(inp)
    if not _levels_match(method, solvent, p_method, p_solvent):
        return None
    for name in ("xtbopt.xyz", f"{inp.stem}.xyz", "job.xyz"):
        energy = _frame_energy(folder / name, point)
        if energy is not None:
            return energy
    return None


def _xtb_parent_energy(
    folder: Path, point: int | None, method: str, solvent: str | None,
) -> float | None:
    p_method, p_solvent = _xtb_dir_level(folder)
    if p_method is None or not _levels_match(method, solvent, p_method, p_solvent):
        return None
    for name in ("xtbopt.xyz", "job.xyz"):
        energy = _frame_energy(folder / name, point)
        if energy is not None:
            return energy
    for log_name in ("xtb.log", "job.log", "xtb.out"):
        log_path = folder / log_name
        if not log_path.is_file():
            continue
        try:
            energy = pot_pools.text_energy(
                log_path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            energy = None
        if energy is not None:
            return energy
    return None


def _dir_declared_level(folder: Path) -> tuple[str | None, str | None]:
    if (folder / "candidates.json").is_file():
        try:
            summary = pgraph.read_species_summary(folder, folder.name)
            layer = summary["layer"]
            return layer.get("method"), layer.get("solvent")
        except PotError:
            return None, None
    if (folder / "job.toml").is_file():
        doc = cresttoml.read(folder / "job.toml")
        if doc is not None:
            p_method, p_solvent, _, _ = pgraph.crest_job_level(doc)
            return p_method, p_solvent
    inp = pgraph.job_inp(folder)
    if inp is not None:
        o_method, o_solvent, _, _ = pgraph.orca_job_level(inp)
        return o_method, o_solvent
    return _xtb_dir_level(folder)


def _read_parent_dir_energy(
    folder: Path, point: int | None, method: str, solvent: str | None,
) -> float | None:
    if (folder / "candidates.json").is_file():
        return _explore_parent_energy(folder, method, solvent)
    if (folder / "job.toml").is_file():
        return _crest_parent_energy(folder, point, method, solvent)
    inp = pgraph.job_inp(folder)
    if inp is not None:
        return _orca_parent_energy(folder, inp, point, method, solvent)
    return _xtb_parent_energy(folder, point, method, solvent)


def _read_parent_target_energy(
    target: Path, point: int | None, method: str, solvent: str | None,
) -> float | None:
    if target.is_dir():
        return _read_parent_dir_energy(target, point, method, solvent)
    if target.is_file():
        p_method, p_solvent = _dir_declared_level(target.parent)
        if p_method is not None and not _levels_match(method, solvent, p_method, p_solvent):
            return None
        ref = f"{target}:{point}" if point is not None else str(target)
        try:
            energy = pgraph.inspect_endpoint(target.parent, ref).energy_eh
        except PotError:
            energy = None
        if energy is not None:
            return float(energy)
        return _read_parent_dir_energy(target.parent, point, method, solvent)
    return None


def _job_input_xyz(job_dir: Path) -> Path:
    toml_path = job_dir / "job.toml"
    doc = cresttoml.read(toml_path) if toml_path.is_file() else None
    if isinstance(doc, dict) and isinstance(doc.get("input"), str) and doc["input"]:
        return job_dir / doc["input"]
    return job_dir / "job.xyz"


_XTB_METHOD_FLAGS: dict[str, tuple[str, ...]] = {
    "gfn2-xtb": ("--gfn", "2"),
    "gfn1-xtb": ("--gfn", "1"),
    "gfn0-xtb": ("--gfn", "0"),
    "gfn-ff": ("--gfnff",),
}


@dataclass(frozen=True)
class _ParentLookup:
    ref: RefLookup
    charge: int
    unpaired: int


def _single_point_energy_xtb(atoms: list, lookup: _ParentLookup) -> float:
    ref = lookup.ref
    flags = _XTB_METHOD_FLAGS.get(ref.method.strip().lower())
    if flags is None:
        raise PotError(
            f"cannot compute parent single-point energy at {ref.method} with xtb")
    env_path, env = envfile.root_environment(ref.root, dict(os.environ))
    try:
        binary = runner.find_program(
            "xtb", explicit=ref.xtb, env=env, env_file=env_path)
    except UsageError as exc:
        raise PotError(str(exc)) from None
    norm_solv = _normalize_solvent(ref.solvent)
    with tempfile.TemporaryDirectory(prefix="chemchi_parent_sp_") as scratch:
        path = Path(scratch) / "parent.xyz"
        path.write_text(
            f"{len(atoms)}\nparent\n" + "".join(
                f"{el} {x:.8f} {y:.8f} {z:.8f}\n" for el, x, y, z in atoms),
            encoding="utf-8",
        )
        command = [
            str(binary), path.name, *flags, "--sp",
            "--chrg", str(lookup.charge), "--uhf", str(lookup.unpaired),
        ]
        if norm_solv:
            command += ["--alpb", norm_solv]
        run_env = {**env, "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
                   "OMP_STACKSIZE": "1G"}
        try:
            done = subprocess.run(
                command, cwd=scratch, stdin=subprocess.DEVNULL,
                capture_output=True, text=True,
                timeout=pot_optimise.SPECIES_TIMEOUT_S, env=run_env,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PotError(f"parent xtb single point failed: {exc}") from None
        if done.returncode != 0:
            raise PotError(
                f"parent xtb single point failed (exit {done.returncode})")
        energy = pot_pools.text_energy(done.stdout)
        if energy is None:
            raise PotError("parent xtb single point produced no total energy")
        return float(energy)


def _parent_energy_for_job(
    job_dir: Path,
    parent_atoms: list,
    lookup: _ParentLookup,
) -> tuple[float, str]:
    ref = lookup.ref
    xyz = _job_input_xyz(job_dir)
    if xyz.is_file():
        energy = pgraph.inspect_endpoint(job_dir, str(xyz)).energy_eh
        if energy is not None:
            return float(energy), xyz.name
    bases = [ref.root.resolve(), ref.pot_dir.resolve(),
             ref.pot_dir.resolve().parent]
    for parent_target, point in pprov.job_parent_refs(job_dir, bases):
        energy = _read_parent_target_energy(
            parent_target, point, ref.method, ref.solvent)
        if energy is not None:
            label = _parent_source_label(parent_target, ref.pot_dir, ref.root)
            return energy, f"derived from {label}"
    if parent_atoms:
        return _single_point_energy_xtb(parent_atoms, lookup), "xtb single point"
    raise PotError(
        f"{job_dir}: parent energy not found and {xyz.name} has no coordinates")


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
class _ParentGraph:
    heavy_elements: tuple[str, ...]
    h_count: int
    heavy_graph: cgraph.Graph
    valid_graphs: tuple[cgraph.Graph, ...]


def _heavy_graph(atoms: list, bond_pairs: list[tuple[int, int]]) -> cgraph.Graph:
    heavy_map: dict[int, int] = {}
    labels: list[str] = []
    for idx, atom in enumerate(atoms):
        if atom[0] != "H":
            heavy_map[idx] = len(labels)
            labels.append(str(atom[0]))
    edges = [
        (heavy_map[i], heavy_map[j], "")
        for i, j in bond_pairs
        if i in heavy_map and j in heavy_map
    ]
    return cgraph.graph(labels, edges)


def _full_graph(atoms: list, bond_pairs: list[tuple[int, int]]) -> cgraph.Graph:
    return cgraph.graph(
        [str(a[0]) for a in atoms],
        [(i, j, "") for i, j in bond_pairs],
    )


def _build_parent_graph(parent_atoms: list, kind: str) -> _ParentGraph | None:
    if not parent_atoms:
        return None
    bond_pairs = geometry.bonds(parent_atoms)
    heavy_indices = {i for i, a in enumerate(parent_atoms) if a[0] != "H"}
    heavy_elements = tuple(sorted(str(parent_atoms[i][0]) for i in heavy_indices))
    h_count = len(parent_atoms) - len(heavy_indices)
    heavy_g = _heavy_graph(parent_atoms, bond_pairs)
    full_g = _full_graph(parent_atoms, bond_pairs)
    orbits = cgraph.orbits(full_g)
    candidates: list[cgraph.Graph] = []
    seen_orbits: set[int] = set()
    if kind == "deprotonate":
        for h_idx, atom in enumerate(parent_atoms):
            if atom[0] != "H" or orbits[h_idx] in seen_orbits:
                continue
            if not any(nb in heavy_indices for nb in full_g.edges.get(h_idx, {})):
                continue
            seen_orbits.add(orbits[h_idx])
            labels = [str(a[0]) for idx, a in enumerate(parent_atoms) if idx != h_idx]
            edges = [
                (i - (1 if i > h_idx else 0), j - (1 if j > h_idx else 0), "")
                for i, j in bond_pairs
                if i != h_idx and j != h_idx
            ]
            candidates.append(cgraph.graph(labels, edges))
    else:
        n = len(parent_atoms)
        base_labels = [str(a[0]) for a in parent_atoms]
        base_edges = [(i, j, "") for i, j in bond_pairs]
        for heavy_idx in sorted(heavy_indices):
            if orbits[heavy_idx] in seen_orbits:
                continue
            seen_orbits.add(orbits[heavy_idx])
            candidates.append(
                cgraph.graph([*base_labels, "H"], [*base_edges, (heavy_idx, n, "")]))
    return _ParentGraph(
        heavy_elements=heavy_elements,
        h_count=h_count,
        heavy_graph=heavy_g,
        valid_graphs=tuple(candidates),
    )


def _rearrangement_reason(
    parent: _ParentGraph,
    child_atoms: list,
    kind: str,
) -> str | None:
    child_heavy_els = tuple(sorted(str(a[0]) for a in child_atoms if a[0] != "H"))
    child_h_count = len(child_atoms) - len(child_heavy_els)
    expected_h = parent.h_count + (-1 if kind == "deprotonate" else 1)
    verb = "minus" if kind == "deprotonate" else "plus"
    if child_heavy_els != parent.heavy_elements or child_h_count != expected_h:
        return f"composition differs from parent {verb} one H"
    child_bonds = geometry.bonds(child_atoms)
    if cgraph.mapping(parent.heavy_graph, _heavy_graph(child_atoms, child_bonds)) is None:
        return "heavy-atom bond graph differs from parent"
    child_full = _full_graph(child_atoms, child_bonds)
    if not any(cgraph.mapping(cand, child_full) is not None for cand in parent.valid_graphs):
        return f"H-atom connectivity differs from parent (not parent {verb} one H on a heavy atom)"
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
    parent_graph: _ParentGraph | None = None


def _score_ensemble_frames(
    frames: list[tuple[str, list]],
    ctx: _EnsembleScoringContext,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    ref_energies = ctx.resolved_ref.energies()
    scored: list[tuple[float, int, dict[str, object]]] = []
    rearranged: list[dict[str, object]] = []
    for point_idx, (comment, atoms) in enumerate(frames, 1):
        energy = pgraph.comment_energy(comment)
        if energy is None:
            continue
        sp_id = exspecies.species_id_of_atoms(atoms, ctx.out_charge, ctx.mult)
        base_row: dict[str, object] = {
            "point": point_idx,
            "species_id": sp_id,
            "formula": selection.formula(atoms),
            "smiles": _frame_smiles(atoms, ctx.out_charge),
            "charge": ctx.out_charge,
            "mult": ctx.mult,
            "energy_eh": energy,
        }
        if ctx.parent_graph is not None:
            reason = _rearrangement_reason(ctx.parent_graph, atoms, ctx.kind)
            if reason is not None:
                rearranged.append({**base_row, "reason": reason})
                continue
        score = isodesmic_prep_score(
            ctx.kind, (ctx.parent_eh, energy), ref_energies,
            ctx.ph, ctx.temperature_k,
        )
        row: dict[str, object] = {
            **base_row,
            "delta_e_iso_kj": round(score.delta_e_iso_kj, 2),
            "pka_est": round(score.pka_est, 2),
            "delta_g_prep_kj": round(score.delta_g_prep_kj, 2),
        }
        scored.append((score.delta_g_prep_kj, point_idx, row))
    scored.sort(key=lambda item: (item[0], item[1]))
    ranked = [{**item[2], "rank": idx} for idx, item in enumerate(scored, 1)]
    return ranked, rearranged


def _read_job_level(job_dir: Path) -> tuple[str, str | None, int | None, int | None]:
    toml_path = job_dir / "job.toml"
    doc = cresttoml.read(toml_path) if toml_path.is_file() else None
    if doc is None:
        return REFERENCE_LEVEL, None, None, None
    return pgraph.crest_job_level(doc)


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
    manifest = pmanifest.read_manifest(pot)
    cond = manifest.conditions

    effective_ph = ph if ph is not None else (cond.ph if cond is not None else None)
    if effective_ph is None:
        raise PotError(
            "no pH is set; pass --ph VALUE or set it via `chemchi pot conditions`")
    temperature_k = cond.temperature_k if cond is not None else DEFAULT_TEMPERATURE_K

    job_dir = pmanifest.resolve_user_path(job, root_path, pot)
    kind = pgraph.classify_member(job_dir)
    if kind not in PREP_THERMO_KINDS:
        raise PotError(
            f"{job}: expected a CREST deprotonate or protonate job, got {kind}")

    ensemble_file = job_dir / ("deprotonated.xyz" if kind == "deprotonate"
                               else "protonated.xyz")
    if not ensemble_file.is_file():
        raise PotError(
            f"{job}: {ensemble_file.name} not found (has the CREST job finished?)")
    try:
        frames = geometry.read_xyz_frames(ensemble_file)
    except (OSError, ValueError) as exc:
        raise PotError(f"{ensemble_file}: cannot read ensemble ({exc})") from None
    if not frames:
        raise PotError(f"{ensemble_file}: ensemble holds no frames")

    method, job_solvent, in_charge, mult = _read_job_level(job_dir)
    solvent = (job_solvent if job_solvent is not None
               else (cond.solvent if cond is not None else None))
    input_xyz = _job_input_xyz(job_dir)
    parent_atoms = (geometry.read_xyz(input_xyz) or []) if input_xyz.is_file() else []
    lookup = RefLookup(pot_dir=pot, root=root_path, method=method,
                       solvent=solvent, xtb=xtb)
    parent_lookup = _ParentLookup(
        ref=lookup,
        charge=in_charge if in_charge is not None else 0,
        unpaired=(mult - 1) if mult is not None else 0,
    )
    parent_eh, parent_source = _parent_energy_for_job(
        job_dir, parent_atoms, parent_lookup)
    resolved_ref = resolve_ref_pair(lookup, cond, kind)

    delta_q = -1 if kind == "deprotonate" else 1
    out_charge = (in_charge + delta_q) if in_charge is not None else None
    parent_graph = _build_parent_graph(parent_atoms, kind)
    ctx = _EnsembleScoringContext(
        kind=kind, parent_eh=parent_eh, resolved_ref=resolved_ref,
        ph=effective_ph, temperature_k=temperature_k,
        out_charge=out_charge, mult=mult, parent_graph=parent_graph,
    )
    sites, rearranged = _score_ensemble_frames(frames, ctx)
    if not sites and not rearranged:
        raise PotError(
            f"{ensemble_file}: no frames carried an electronic energy")

    return {
        "schema": CAMPAIGN_SCHEMA,
        "name": manifest.name,
        "folder": str(pot),
        "job": pmanifest.relative_path(pot, job_dir),
        "kind": kind,
        "method": method,
        "solvent": _normalize_solvent(solvent),
        "ph": effective_ph,
        "temperature_k": temperature_k,
        "parent_energy_eh": parent_eh,
        "parent_energy_source": parent_source,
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
        "rearranged": rearranged,
    }


def annotate_route_prep_steps(
    graph: pgraph.PotGraph,
    root: Path | str,
    routed: dict,
    *,
    xtb: str | None = None,
) -> dict:
    """When `[conditions].ph` is active and a valid reference pair applies,
    attach an exploratory isodesmic `prep_thermo` annotation to `protonate` /
    `deprotonate` prep steps in `routed` without changing layer minimax heights."""
    pot = graph.pot_dir
    cond = graph.manifest.conditions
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
                except PotError:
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
