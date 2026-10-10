"""The barrier workflow's physics. Standard library only.

The composite free energy of one species is the geometry tier's Gibbs free
energy plus the single-point electronic change: a single-point job carries no
thermochemistry, so the level change stays electronic and the thermal terms
(enthalpy, entropy) come from the geometry tier that has the Hessian. The one
standard-state term this workflow applies is the fixed 1 atm -> 1 M correction.
"""
from __future__ import annotations

import math

# The gas constant in both unit sets this needs: kJ/(mol K) for the energy, and
# L atm/(mol K) so that RT/p is a molar volume in L.
_R_KJ_PER_MOL_K = 8.314462618 / 1000.0
_R_L_ATM_PER_MOL_K = 0.082057366080960


def standard_state_kj_mol(temperature_k: float, pressure_atm: float = 1.0) -> float:
    """The 1 atm -> 1 M standard-state correction at `temperature_k`, in kJ/mol:
    `RT ln(RT/p)`, about +7.93 kJ/mol at 298.15 K. Added once to a reported
    free-energy barrier; a term applied identically to both endpoints cancels
    in the difference, so it is a fixed display convention, not a per-species
    count (the molecule counts a real standard-state correction needs cannot
    be read off a geometry)."""
    molar_volume_l = _R_L_ATM_PER_MOL_K * temperature_k / pressure_atm
    return _R_KJ_PER_MOL_K * temperature_k * math.log(molar_volume_l)


def composite_free_energy_eh(geometry_free_energy_eh: float, geometry_energy_eh: float,
                             single_point_eh: float) -> float:
    """One species' composite free energy in Eh: the geometry tier's `G` plus
    the single-point electronic change `E(single point) - E(geometry)`."""
    return geometry_free_energy_eh + (single_point_eh - geometry_energy_eh)
