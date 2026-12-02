"""The barrier workflow's physics. Standard library only.

The composite free energy of one species is the geometry tier's Gibbs free
energy plus the single-point electronic change: a single-point job carries no
thermochemistry, so the level change stays electronic and the thermal terms
(enthalpy, entropy) come from the geometry tier that has the Hessian. The
1 atm -> 1 M standard-state change of a free-energy difference is
`dn * RT ln(RT/p)`, `dn` the change in the number of species; between
one-species endpoints and their transition state `dn` is 0.
"""
from __future__ import annotations

import math

# The gas constant in J/(mol K), and the same value in kJ/(mol K) for the
# energies; L atm/(mol K) so that RT/p is a molar volume in L.
_R_J_PER_MOL_K = 8.314462618
_R_KJ_PER_MOL_K = _R_J_PER_MOL_K / 1000.0
_R_L_ATM_PER_MOL_K = 0.082057366080960

# CODATA 2018 constants, SI: Planck's constant, the speed of light in cm/s (a
# wavenumber in cm-1 times it is a frequency in Hz), and Boltzmann's constant.
_H_J_S = 6.62607015e-34
_C_CM_PER_S = 2.99792458e10
_K_B_J_PER_K = 1.380649e-23


def standard_state_kj_mol(temperature_k: float, pressure_atm: float = 1.0) -> float:
    """The 1 atm -> 1 M standard-state correction at `temperature_k`, in kJ/mol:
    `RT ln(RT/p)`, about +7.93 kJ/mol at 298.15 K. This is the per-species
    term: each species' G at 1 M is its G at 1 atm plus it, so a free-energy
    difference changes by `dn` times it, `dn` the change in the number of
    species (0 from a one-species complex to its transition state, -1 from separated A + B)."""
    if temperature_k <= 0.0 or pressure_atm <= 0.0:
        raise ValueError("temperature and pressure must be positive")
    molar_volume_l = _R_L_ATM_PER_MOL_K * temperature_k / pressure_atm
    return _R_KJ_PER_MOL_K * temperature_k * math.log(molar_volume_l)


def composite_free_energy_eh(geometry_free_energy_eh: float, geometry_energy_eh: float,
                             single_point_eh: float) -> float:
    """One species' composite free energy in Eh: the geometry tier's `G` plus
    the single-point electronic change `E(single point) - E(geometry)`."""
    return geometry_free_energy_eh + (single_point_eh - geometry_energy_eh)


def wigner_kappa(frequency_cm1: float, temperature_k: float) -> float:
    """The Wigner tunnelling coefficient for the transition state's imaginary
    frequency (`frequency_cm1`, negative) at `temperature_k`:
    `1 + (1/24)(h c nu / k_B T)^2`, with `nu` the magnitude of the mode. The
    symmetric-parabolic-barrier approximation, so it is never below 1 and grows
    as the mode is more imaginary and the temperature lower."""
    if temperature_k <= 0.0:
        raise ValueError("temperature must be positive")
    ratio = _H_J_S * _C_CM_PER_S * abs(frequency_cm1) / (_K_B_J_PER_K * temperature_k)
    return 1.0 + ratio * ratio / 24.0


def tst_rate_s(delta_g_kj_mol: float, temperature_k: float) -> float:
    """The classical TST (Eyring) rate constant in s^-1 for a barrier
    `delta_g_kj_mol`: `(k_B T / h) exp(-dG / R T)`. The tunnelling-corrected
    rate is this times the Wigner coefficient."""
    if temperature_k <= 0.0:
        raise ValueError("temperature must be positive")
    exponent = -delta_g_kj_mol * 1000.0 / (_R_J_PER_MOL_K * temperature_k)
    try:
        factor = math.exp(exponent)
    except OverflowError:
        return math.inf
    return (_K_B_J_PER_K * temperature_k / _H_J_S) * factor
