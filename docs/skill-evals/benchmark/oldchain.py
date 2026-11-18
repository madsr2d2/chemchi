"""The replaced chain's own drafts, for the benchmark's arm.

The package's exploration no longer writes drafts the replaced chain ran: its
`Drafts` cache reads what `chemchi new`, `input` and `describe` wrote, and only
the benchmark's arm still builds partners that way. `Draft` and the
bond rule (`geometry.bonds`) stay in the package, where `describe` and the
xtb-scan route read them.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from chemchi.core.chain import Draft
from chemchi.core.geometry import bonds


class ArmError(Exception):
    """The arm cannot plan a run: a draft it refused, or a tree it cannot
    read."""


def parse_xyz(text: str) -> list:
    lines = text.splitlines()
    try:
        count = int(lines[0])
    except (ValueError, IndexError):
        raise ArmError("no atom count on the geometry's first line") from None
    atoms = []
    for line in lines[2:2 + count]:
        parts = line.split()
        if len(parts) < 4:
            raise ArmError(f"a geometry line is short: {line!r}")
        try:
            atoms.append((parts[0], float(parts[1]), float(parts[2]), float(parts[3])))
        except ValueError:
            raise ArmError(f"a geometry line is not numbers: {line!r}") from None
    if len(atoms) != count:
        raise ArmError(f"the geometry says {count} atoms and holds {len(atoms)}")
    return atoms


class Drafts:
    """The arm's drafts, written with its own `chemchi` and cached by SMILES,
    so runs that share a partner write it once."""

    def __init__(self, arm, scratch: Path):
        self.arm = arm
        self.scratch = Path(scratch)
        self._cache = {}

    def _run(self, tree: Path, *argv):
        return subprocess.run([str(self.arm.bin / "chemchi"), *argv], cwd=tree,
                              env=self.arm.check_env(tree), capture_output=True,
                              text=True, timeout=180)

    def _build(self, tree: Path, name: str, smiles: str, mult=None) -> None:
        extra = ["--mult", str(mult)] if mult is not None else []
        built = self._run(tree, "new", "--smiles", smiles, *extra, "--no-focus",
                          "--draft", f"partners/{name}")
        if built.returncode != 0:
            raise ArmError(f"new --smiles {smiles!r} was refused: "
                           f"{(built.stdout + built.stderr).strip()[-300:]}")

    def _as_meant(self, tree: Path, name: str, smiles: str, draft: Draft,
                  meant) -> Draft:
        """The draft rebuilt with `--mult meant` when `new` read another spin
        state from the SMILES, as explore.md's step 1 says to keep the
        multiplicity you meant. Only a spin state is kept this way: a
        multiplicity of the other parity is another electron count, and the
        scorer names it as built failed."""
        if (meant is None or draft.mult is None or draft.mult == meant
                or (draft.mult - meant) % 2):
            return draft
        shutil.rmtree(Path(tree) / "partners" / name)
        self._build(Path(tree), name, smiles, meant)
        rebuilt = self.read(tree, name, smiles)
        rebuilt.mult_given = meant
        return rebuilt

    def get(self, smiles: str, name: str, meant=None) -> Draft:
        key = (smiles, meant)
        if key in self._cache:
            return self._cache[key]
        cache = self.scratch / "drafts" / f"draft-{len(self._cache)}"
        (cache / "partners").mkdir(parents=True, exist_ok=True)
        self._build(cache, name, smiles)
        draft = self._as_meant(cache, name, smiles, self.read(cache, name, smiles),
                               meant)
        self._cache[key] = draft
        return draft

    def read(self, tree: Path, name: str, smiles: str) -> Draft:
        job = f"partners/{name}"
        try:
            atoms = parse_xyz((Path(tree) / job / "job.xyz").read_text())
        except OSError:
            raise ArmError(f"{job}: no geometry was written") from None
        shown = self._run(Path(tree), "input", job, "--json")
        try:
            data = (json.loads(shown.stdout).get("input") or {})
        except ValueError:
            raise ArmError(f"{job}: its charge and multiplicity cannot be read") from None
        described = self._run(Path(tree), "describe", job, "--json")
        try:
            flexibility = json.loads(described.stdout).get("flexibility") or {}
        except ValueError:
            flexibility = {}
        return Draft(name, smiles, data.get("charge"), data.get("mult"), atoms,
                     bonds(atoms), bool(flexibility.get("rigid")))

    def ensure(self, tree: Path, name: str, smiles: str, meant=None) -> Draft:
        tree = Path(tree)
        if not (tree / "partners" / name / "job.inp").is_file():
            self._build(tree, name, smiles)
        return self._as_meant(tree, name, smiles, self.read(tree, name, smiles), meant)


def run_env(arm, tree, binaries: dict) -> dict:
    """The environment a step runs in: the arm's scratch home, XDG
    directories and own `chemchi`, with the binaries the person named."""
    env = arm.root_env(Path(tree), "procedure")
    env["CHEMCHI_ORCA"] = binaries["ORCA"]
    env["CHEMCHI_XTB"] = binaries["xtb"]
    env["CHEMCHI_CREST"] = binaries["CREST"]
    env["XTBEXE"] = binaries["xtb"]
    return env


def run_key(run: dict) -> tuple:
    """A run's own key: its reactant pair, its CGR class and the route it is
    given its set by. The run's position in the list is not part of it, so a
    benchmark narrowed by --entries and a full one find the same runs."""
    return (run["pair_key"], run["cgr"], run.get("given") or "set")

