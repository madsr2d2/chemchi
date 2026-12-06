"""GFN2-xTB Fukui and frontier-orbital descriptors (`xtb --vfukui`).

Runs `xtb <xyz> [--alpb <solvent>] --vfukui --chrg <c> --uhf <u_e>` in a
temporary directory and returns `{charges, wbo, homo_ev, lumo_ev, fp, fm, f0}`
for a geometry, cached by geometry hash so each distinct molecule is evaluated
at most once per planning or frontier call. Returns `None` gracefully whenever
`xtb` is unavailable or fails.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import bondorders, envfile, orca_input, runner
from .candidates import Candidates, as_candidates
from .errors import UsageError
from .geometry import read_xyz

VFUKUI_TIMEOUT_S = 60.0

_HOMO_RE = re.compile(r"(-?\d+\.\d+)\s+\(HOMO\)")
_LUMO_RE = re.compile(r"(-?\d+\.\d+)\s+\(LUMO\)")
_FUKUI_ROW_RE = re.compile(
    r"^\s*(\d+)[A-Za-z]+\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s*$"
)


@dataclass(frozen=True)
class XtbEnv:
    """Resolved xtb binary, subprocess environment, and per-call geometry cache."""

    binary: Path | None
    env: dict[str, str]
    cache: dict[str, dict[str, object] | None] = field(default_factory=dict)
    cache_dir: Path | None = None


def _norm_solvent(solvent: str | None) -> str | None:
    if not solvent:
        return None
    cleaned = solvent.strip().lower()
    return None if cleaned in ("", "none", "gas") else cleaned


def resolve_xtb(
    root: Path | str | None = None,
    explicit: Path | str | None = None,
    env: dict[str, str] | None = None,
    cache_dir: Path | None = None,
) -> XtbEnv:
    """Resolve the xtb binary and environment once; `binary` is `None` if
    xtb cannot be found."""
    base_env = dict(os.environ if env is None else env)
    if explicit is not None:
        return XtbEnv(binary=Path(explicit), env=base_env, cache_dir=cache_dir)
    env_path: Path | None = None
    if root is not None:
        env_path, base_env = envfile.root_environment(Path(root), base_env)
    try:
        binary = runner.find_program("xtb", env=base_env, env_file=env_path)
    except (UsageError, runner.RunError):
        return XtbEnv(binary=None, env=base_env, cache_dir=cache_dir)
    return XtbEnv(binary=binary, env=base_env, cache_dir=cache_dir)


def geometry_hash(
    atoms: list,
    charge: int = 0,
    unpaired: int = 0,
    solvent: str | None = None,
) -> str:
    """Deterministic SHA-256 hash of `(charge, unpaired, solvent, geometry)`."""
    solv = _norm_solvent(solvent) or ""
    parts = [f"{charge}:{unpaired}:{solv}"]
    for el, x, y, z in atoms:
        parts.append(f"{el}:{x:.6f},{y:.6f},{z:.6f}")
    return hashlib.sha256("\n".join(parts).encode("ascii")).hexdigest()


def _parse_fukui_table(stdout: str, n_atoms: int) -> tuple[list[float], list[float], list[float]] | None:
    lines = stdout.splitlines()
    start: int | None = None
    for idx, line in enumerate(lines):
        if "f(+)" in line and "f(-)" in line and "f(0)" in line:
            start = idx + 1
            break
    if start is None:
        return None
    fp: list[float] = []
    fm: list[float] = []
    f0: list[float] = []
    for line in lines[start:]:
        match = _FUKUI_ROW_RE.match(line)
        if match is None:
            break
        if int(match.group(1)) != len(fp) + 1:
            return None
        fp.append(float(match.group(2)))
        fm.append(float(match.group(3)))
        f0.append(float(match.group(4)))
    if len(fp) != n_atoms:
        return None
    return fp, fm, f0


def _parse_charges(text: str | None, n_atoms: int) -> list[float] | None:
    if text is None:
        return None
    charges: list[float] = []
    for line in text.splitlines():
        token = line.strip()
        if not token:
            continue
        try:
            charges.append(float(token))
        except ValueError:
            return None
    return charges if len(charges) == n_atoms else None


def parse_vfukui(
    stdout: str,
    charges_text: str | None,
    wbo: dict[tuple[int, int], float] | None,
    n_atoms: int,
) -> dict[str, object] | None:
    """Parse `xtb --vfukui` stdout, `charges` text and `wbo` map into a
    descriptor dict, or `None` if required fields are missing."""
    if n_atoms <= 0:
        return None
    fukui = _parse_fukui_table(stdout, n_atoms)
    charges = _parse_charges(charges_text, n_atoms)
    if fukui is None or charges is None:
        return None
    fp, fm, f0 = fukui
    homo_match = _HOMO_RE.search(stdout)
    lumo_match = _LUMO_RE.search(stdout)
    return {
        "charges": charges,
        "wbo": {} if wbo is None else dict(wbo),
        "homo_ev": float(homo_match.group(1)) if homo_match is not None else None,
        "lumo_ev": float(lumo_match.group(1)) if lumo_match is not None else None,
        "fp": fp,
        "fm": fm,
        "f0": f0,
    }


def _run_vfukui(
    xtb_env: XtbEnv,
    atoms: list,
    charge: int,
    unpaired: int,
    solvent: str | None,
) -> dict[str, object] | None:
    if xtb_env.binary is None:
        return None
    solv = _norm_solvent(solvent)
    with tempfile.TemporaryDirectory(prefix="chemchi_vfukui_") as scratch:
        scratch_dir = Path(scratch)
        xyz = scratch_dir / "mol.xyz"
        xyz.write_text(
            f"{len(atoms)}\n\n"
            + "".join(f"{el} {x:.8f} {y:.8f} {z:.8f}\n" for el, x, y, z in atoms),
            encoding="utf-8",
        )
        command = [
            str(xtb_env.binary),
            xyz.name,
            "--gfn", "2",
            "--vfukui",
            "--chrg", str(charge),
            "--uhf", str(unpaired),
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
                timeout=VFUKUI_TIMEOUT_S,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if done.returncode != 0:
            return None
        charges_path = scratch_dir / "charges"
        charges_text = (
            charges_path.read_text(encoding="utf-8", errors="replace")
            if charges_path.is_file() else None
        )
        wbo = bondorders.read_wbo(scratch_dir / "wbo", len(atoms))
        return parse_vfukui(done.stdout, charges_text, wbo, len(atoms))


def read_cached_vfukui(cache_dir: Path, key: str) -> dict[str, object] | None:
    """Read persisted `--vfukui` descriptors for `key` from `cache_dir`."""
    path = cache_dir / f"{key}.json"
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if (not isinstance(raw, dict)
            or not isinstance(raw.get("fp"), list)
            or not isinstance(raw.get("fm"), list)):
        return None
    wbo_raw = raw.get("wbo")
    wbo: dict[tuple[int, int], float] = {}
    if isinstance(wbo_raw, list):
        for item in wbo_raw:
            if isinstance(item, list) and len(item) == 3:
                try:
                    wbo[(int(item[0]), int(item[1]))] = float(item[2])
                except (TypeError, ValueError):
                    continue
    return {**raw, "wbo": wbo}


def _write_cached_vfukui(cache_dir: Path, key: str, result: dict[str, object]) -> None:
    """Atomically persist `--vfukui` descriptors under `cache_dir`."""
    wbo_map = result.get("wbo")
    wbo_list = (
        [[i, j, float(v)] for (i, j), v in sorted(wbo_map.items())]
        if isinstance(wbo_map, dict) else []
    )
    payload = json.dumps({**result, "wbo": wbo_list}, sort_keys=True)
    tmp_path: Path | None = None
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=cache_dir, prefix=f".{key[:12]}.", suffix=".tmp",
        )
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.replace(tmp_path, cache_dir / f"{key}.json")
    except OSError:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def vfukui_descriptors(
    atoms: list,
    charge: int = 0,
    unpaired: int = 0,
    solvent: str | None = None,
    xtb_env: XtbEnv | None = None,
) -> dict[str, object] | None:
    """Compute (or return cached) GFN2-xTB `--vfukui` descriptors for `atoms`,
    or `None` when xtb is unavailable or fails."""
    if not atoms:
        return None
    resolved = resolve_xtb() if xtb_env is None else xtb_env
    key = geometry_hash(atoms, charge, unpaired, solvent)
    if key in resolved.cache:
        return resolved.cache[key]
    if resolved.cache_dir is not None:
        cached = read_cached_vfukui(resolved.cache_dir, key)
        if cached is not None:
            resolved.cache[key] = cached
            return cached
    if resolved.binary is None:
        return None
    result = _run_vfukui(resolved, atoms, charge, unpaired, solvent)
    resolved.cache[key] = result
    if result is not None and resolved.cache_dir is not None:
        _write_cached_vfukui(resolved.cache_dir, key, result)
    return result


def partner_state(partner_dir: Path, smiles: str) -> tuple[int, int]:
    """`(charge, unpaired)` for a partner directory: reads `job.inp` (or first
    `*.inp`) when present, else falls back to `smiles` via `stated_state`."""
    from ..build import species as chemistry

    charge, mult = orca_input.folder_charge_mult(partner_dir)
    if charge is not None and mult is not None:
        return int(charge), max(0, int(mult) - 1)
    state = chemistry.stated_state(smiles) if smiles else None
    return state if state is not None else (0, 0)


def partner_descriptors(
    tree: Path | str,
    document: Candidates | dict,
    solvent: str | None = None,
    xtb_env: XtbEnv | None = None,
) -> dict[str, dict[str, object]] | None:
    """GFN2-xTB `--vfukui` descriptors for every partner in `document`, keyed
    by partner label. Returns `None` if xtb is unavailable or any partner fails
    so priority scoring can fall back to role matching."""
    document = as_candidates(document)
    partners = document.partners or []
    if not partners:
        return None
    resolved = resolve_xtb(root=tree) if xtb_env is None else xtb_env
    if resolved.binary is None:
        return None
    out: dict[str, dict[str, object]] = {}
    for partner in partners:
        label = partner["label"]
        partner_dir = Path(tree) / (partner.get("job") or f"partners/{label}")
        geometry = partner_dir / "job.xyz"
        atoms = read_xyz(geometry) if geometry.is_file() else None
        if not atoms:
            return None
        charge, unpaired = partner_state(partner_dir, partner.get("smiles") or "")
        desc = vfukui_descriptors(atoms, charge, unpaired, solvent, resolved)
        if desc is None:
            return None
        out[label] = desc
    return out
