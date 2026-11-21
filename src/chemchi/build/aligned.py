"""The Aligned EC fit: partner B placed as a rigid body against partner A so
that each bond a set forms between the partners sits at its target distance
and no other contact between them is closer than its clash limit.

The fit is a pure function of the two geometries, the pairs and a seed. It is
a random-restart search, run over all restarts at once, so the same inputs and
seed give the same coordinates.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..core import bondset

# A fit whose cost is above this could not meet every forming distance and
# every clash limit at once: its start is strained. Measured on the model
# system, 33 of 824 fits were above it and the highest was 7.1.
STRAIN_COST = 2.0

# No contact between the partners other than a forming pair may be closer
# than these, in Angstrom: 2.8 between heavy atoms, 2.0 when either is H.
CLASH_HEAVY = 2.8
CLASH_H = 2.0

# The random restarts of one fit, and the hill-climbing steps of each.
RESTARTS = 60
STEPS = 400

# A forming pair's squared deviation counts this many times a clash's.
FORMING_WEIGHT = 10.0

# Each step of a restart moves its six coordinates (a rotation vector in
# radians, a translation in Angstrom) by a normal draw scaled by these, times
# its own step size; a failed step shrinks that size.
_MOVE = np.array([0.5, 0.5, 0.5, 1.0, 1.0, 1.0])
_SHRINK = 0.995
_FIRST_STEP = 0.5
_POLISH_STEP = 0.05


@dataclass(frozen=True)
class Fit:
    """One fit: its cost, partner A's atoms then partner B's as placed, and
    each forming pair's target."""
    cost: float
    atoms: tuple
    targets: tuple


def forming_target(first: str, second: str) -> float:
    """The distance a forming pair is placed at: its elements' covalent sum
    plus `ALIGNED_EXTRA`."""
    return bondset.covalent_sum(first, second) + bondset.ALIGNED_EXTRA


def _rotations(vectors: np.ndarray) -> np.ndarray:
    """The rotation matrices of rotation vectors, shape (R, 3) to (R, 3, 3)."""
    angle = np.linalg.norm(vectors, axis=1)
    safe = np.where(angle < 1e-12, 1.0, angle)
    axis = vectors / safe[:, None]
    zero = np.zeros_like(angle)
    cross = np.stack([
        np.stack([zero, -axis[:, 2], axis[:, 1]], axis=1),
        np.stack([axis[:, 2], zero, -axis[:, 0]], axis=1),
        np.stack([-axis[:, 1], axis[:, 0], zero], axis=1)], axis=1)
    return (np.eye(3)[None] + np.sin(angle)[:, None, None] * cross
            + (1 - np.cos(angle))[:, None, None] * cross @ cross)


class _Problem:
    """The fixed part of a fit: partner A's coordinates, B's centred, each
    pair's target and the clash limit of every A-B contact."""

    def __init__(self, a_atoms, b_atoms, pairs):
        self.a_elements = [atom[0] for atom in a_atoms]
        self.b_elements = [atom[0] for atom in b_atoms]
        self.xa = np.array([atom[1:] for atom in a_atoms], dtype=float)
        xb = np.array([atom[1:] for atom in b_atoms], dtype=float)
        self.xb = xb - xb.mean(axis=0)
        self.first = np.array([pair[0] for pair in pairs], dtype=int)
        self.second = np.array([pair[1] for pair in pairs], dtype=int)
        self.targets = np.array([
            forming_target(self.a_elements[i], self.b_elements[j])
            for i, j in pairs], dtype=float)
        limit = np.empty((len(a_atoms), len(b_atoms)))
        for i, a in enumerate(self.a_elements):
            for j, b in enumerate(self.b_elements):
                limit[i, j] = (CLASH_H if "H" in (a, b) else CLASH_HEAVY)
        # A forming pair is held at its target, so it is no clash.
        limit[self.first, self.second] = 0.0
        self.limit = limit
        self.anchor = (self.xa[self.first].mean(axis=0) if len(pairs)
                       else self.xa.mean(axis=0))

    def placed(self, parameters: np.ndarray) -> np.ndarray:
        rotation = _rotations(parameters[:, :3])
        return (np.einsum("rij,nj->rni", rotation, self.xb)
                + parameters[:, None, 3:])

    def cost(self, parameters: np.ndarray) -> np.ndarray:
        xb = self.placed(parameters)
        distance = np.linalg.norm(
            self.xa[None, :, None, :] - xb[:, None, :, :], axis=-1)
        forming = distance[:, self.first, self.second]
        deviation = FORMING_WEIGHT * ((forming - self.targets) ** 2).sum(axis=1)
        clash = (np.clip(self.limit[None] - distance, 0.0, None) ** 2
                 ).sum(axis=(1, 2))
        return deviation + clash


def _climb(problem: _Problem, parameters: np.ndarray, step: float,
           rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Hill-climb every restart: each takes a random move, keeps it when the
    cost falls and shrinks its step when it does not."""
    count = len(parameters)
    cost = problem.cost(parameters)
    sizes = np.full(count, step)
    for _ in range(STEPS):
        moved = parameters + (rng.normal(size=(count, 6)) * _MOVE
                              * sizes[:, None])
        found = problem.cost(moved)
        better = found < cost
        parameters = np.where(better[:, None], moved, parameters)
        cost = np.where(better, found, cost)
        sizes = np.where(better, sizes, sizes * _SHRINK)
    return parameters, cost


def fit(a_atoms, b_atoms, pairs, seed: int, restarts: int = RESTARTS) -> Fit:
    """Place partner B against partner A. `pairs` are `(a index, b index)`,
    each atom's own index in its partner, for every bond the set forms between
    the partners; each lands at its covalent sum + `ALIGNED_EXTRA`. The cost
    is the weighted squared deviation of those distances plus the squared
    overlap of every other A-B contact under its clash limit. `seed` fixes the
    random restarts: equal inputs and seed give equal coordinates."""
    problem = _Problem(a_atoms, b_atoms, pairs)
    rng = np.random.default_rng(seed)
    start = np.concatenate([
        rng.normal(size=(restarts, 3)) * math.pi,
        problem.anchor + rng.normal(size=(restarts, 3)) * 3.0], axis=1)
    parameters, cost = _climb(problem, start, _FIRST_STEP, rng)
    best = parameters[int(np.argmin(cost))]
    # A second climb from the best restart, in small steps, settles it onto
    # the targets the coarse search only came near.
    parameters, cost = _climb(problem, np.tile(best, (restarts, 1)),
                              _POLISH_STEP, rng)
    index = int(np.argmin(cost))
    xb = problem.placed(parameters[index:index + 1])[0]
    atoms = (tuple(tuple(atom) for atom in a_atoms)
             + tuple((element, float(x), float(y), float(z))
                     for element, (x, y, z) in zip(problem.b_elements, xb)))
    return Fit(float(cost[index]), atoms, tuple(float(t)
                                               for t in problem.targets))
