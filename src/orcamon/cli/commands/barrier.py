"""`orcamon barrier`: the reaction's barrier from finished jobs. Everything
about this command lives here."""
from __future__ import annotations

from ...core import barrier
from ...core.job import Job
from ...core.resolve import ResolveError
from ...core.units import EH_TO_KJ_PER_MOL
from ..constants import EXIT_OK, EXIT_USAGE
from ._shared import Command, Result, UsageError, load_job, output, read_common

NAME = "barrier"
HELP = "the reaction's barrier between two endpoints and their transition state"
EXAMPLE = "orcamon barrier ts rc pc"

_ROLES = ("ts", "rc", "pc")
_THERMO_TOL_K = 0.01
# The change in the number of species from an endpoint to the transition
# state: each of RC, TS and PC is one job and one species.
_ONE_SPECIES_DN = 0


def add_arguments(p) -> None:
    p.add_argument("ts", metavar="TS", help="the transition-state job (a finished single point)")
    p.add_argument("rc", metavar="RC", help="the reactant-complex job (a finished single point)")
    p.add_argument("pc", metavar="PC", help="the product-complex job (a finished single point)")
    p.add_argument("--ts-freq", metavar="JOB",
                   help="the transition state's geometry-tier Freq job; give all three "
                        "--*-freq for the free-energy barrier")
    p.add_argument("--rc-freq", metavar="JOB", help="the reactant complex's geometry-tier Freq job")
    p.add_argument("--pc-freq", metavar="JOB", help="the product complex's geometry-tier Freq job")
    p.add_argument("--temperature", type=float, metavar="K",
                   help="the temperature for the free-energy barrier when a frequency job "
                        "computed several (default: their one common temperature)")
    output(p)


def _barrier_refusal(job: Job, *, thermochemistry: bool = False) -> str | None:
    """Why `barrier` cannot read a job, or None: it must have terminated
    normally and carry a final energy -- and, when it is a geometry-tier job,
    at least one thermochemistry block."""
    if not job.state.normal_completion:
        return f"{job.label} did not terminate normally ({job.status.value})"
    if job.state.final_energy is None:
        return f"{job.label} has no final energy"
    if thermochemistry and not job.state.thermochemistry.entries:
        return f"{job.label} has no thermochemistry (was it run with Freq?)"
    return None


def _temperatures(job: Job) -> list:
    return [t.temperature for t in job.state.thermochemistry.entries if t.temperature is not None]


def _thermo_entry(job: Job, temperature: float):
    for entry in job.state.thermochemistry.entries:
        if entry.temperature is not None and abs(entry.temperature - temperature) <= _THERMO_TOL_K:
            return entry
    return None


def _choose_temperature(requested, freq: dict) -> float:
    """The temperature a free-energy barrier is reported at: `requested` when
    given, else the single temperature all three frequency jobs share. Raises a
    `UsageError` when a job lacks the requested temperature or the jobs share
    none -- or several."""
    if requested is not None:
        for role, job in freq.items():
            if _thermo_entry(job, requested) is None:
                have = ", ".join(f"{t:g}" for t in _temperatures(job)) or "none"
                raise UsageError(f"{role} {job.label} has no thermochemistry at "
                                 f"{requested:g} K (it computed {have})")
        return requested
    # Distinct temperatures per job: a job can print one temperature's
    # thermochemistry twice (a compound or restarted run), which is not
    # "several temperatures" and must not force a choice.
    temps = {role: sorted(set(_temperatures(job))) for role, job in freq.items()}
    listing = "; ".join(f"{role} {job.label} computed "
                        + (", ".join(f"{t:g}" for t in temps[role]) or "none")
                        for role, job in freq.items())
    common = None
    for values in temps.values():
        common = set(values) if common is None else common & set(values)
    common = common or set()
    if not common:
        raise UsageError(f"the frequency jobs share no temperature ({listing})")
    # A job that genuinely computed several, even where they share one, is the
    # person's to choose: orcamon does not guess which is their answer.
    if len(common) > 1 or any(len(values) > 1 for values in temps.values()):
        raise UsageError("the frequency jobs computed several temperatures "
                         f"({listing}): pass --temperature")
    return next(iter(common))


def _delta(entries: dict, attr: str, role: str) -> float:
    """The transition state's `attr` minus `role`'s, in Eh."""
    return getattr(entries["ts"], attr) - getattr(entries[role], attr)


def _free_energy(freq_refs: dict, e_sp: dict, loader, requested_temperature):
    """The free-energy half of a barrier: `(geometry, free_block, temperature)`
    when the three frequency jobs are given, `(None, None, None)` when none is.
    Raises a `UsageError` when the jobs cannot be used or do not agree."""
    given = [role for role in _ROLES if freq_refs[role] is not None]
    if not given:
        return None, None, None
    if len(given) != len(_ROLES):
        raise UsageError("give all three of --ts-freq, --rc-freq and --pc-freq for the "
                         "free-energy barrier, or none of them")
    try:
        freq = {role: loader(freq_refs[role]) for role in _ROLES}
    except ResolveError as exc:
        raise UsageError(str(exc)) from None
    for role, job in freq.items():
        reason = _barrier_refusal(job, thermochemistry=True)
        if reason is not None:
            raise UsageError(f"{role} freq: {reason}")
    temperature = _choose_temperature(requested_temperature, freq)
    entries = {}
    for role in _ROLES:
        entry = _thermo_entry(freq[role], temperature)
        if None in (entry.zpe, entry.enthalpy, entry.entropy_term, entry.free_energy):
            raise UsageError(f"{role} {freq[role].label} has an incomplete "
                             f"thermochemistry block at {temperature:g} K")
        entries[role] = entry
    geometry = {role: {"label": freq[role].label, "energy_eh": freq[role].state.final_energy,
                       "zpe_eh": entries[role].zpe, "enthalpy_eh": entries[role].enthalpy,
                       "entropy_term_eh": entries[role].entropy_term,
                       "free_energy_eh": entries[role].free_energy}
                for role in _ROLES}
    imaginary = freq["ts"].state.imaginary_freqs
    if not imaginary:
        raise UsageError(f"ts freq {freq['ts'].label} has no imaginary frequency "
                         "(a transition state has exactly one)")
    if len(imaginary) != 1:
        raise UsageError(f"ts freq {freq['ts'].label} has {len(imaginary)} imaginary "
                         f"frequencies ({', '.join(f'{f:g}' for f in imaginary)} cm-1): "
                         "a transition state has exactly one")
    nu = imaginary[0]
    kappa = barrier.wigner_kappa(nu, temperature)
    composite = {role: barrier.composite_free_energy_eh(
                    entries[role].free_energy, freq[role].state.final_energy, e_sp[role])
                 for role in _ROLES}
    # The 1 atm -> 1 M change of a free-energy difference is dn * RT ln(RT/p),
    # dn the change in the number of species. RC, TS and PC are each one job,
    # one species, so dn = 0 both ways and the term cancels.
    std = _ONE_SPECIES_DN * barrier.standard_state_kj_mol(temperature)
    forward_g = (composite["ts"] - composite["rc"]) * EH_TO_KJ_PER_MOL + std
    reverse_g = (composite["ts"] - composite["pc"]) * EH_TO_KJ_PER_MOL + std
    # dH and T*dS are the geometry tier's own: the level change the composite
    # free energy adds is electronic, with no thermal part. The TST rates use
    # the displayed G, so the number the person reads is the barrier behind
    # the rate; the Wigner-corrected rate is the classical one times kappa.
    forward_rate = barrier.tst_rate_s(forward_g, temperature)
    reverse_rate = barrier.tst_rate_s(reverse_g, temperature)
    free_block = {
        "standard_state_kj_mol": std,
        "forward_g_kj_mol": forward_g,
        "reverse_g_kj_mol": reverse_g,
        "forward_h_kj_mol": _delta(entries, "enthalpy", "rc") * EH_TO_KJ_PER_MOL,
        "reverse_h_kj_mol": _delta(entries, "enthalpy", "pc") * EH_TO_KJ_PER_MOL,
        "forward_t_s_kj_mol": _delta(entries, "entropy_term", "rc") * EH_TO_KJ_PER_MOL,
        "reverse_t_s_kj_mol": _delta(entries, "entropy_term", "pc") * EH_TO_KJ_PER_MOL,
        "imaginary_frequency_cm1": nu,
        "wigner_kappa": kappa,
        "forward_rate_s": forward_rate,
        "reverse_rate_s": reverse_rate,
        "forward_rate_wigner_s": kappa * forward_rate,
        "reverse_rate_wigner_s": kappa * reverse_rate,
    }
    return geometry, free_block, temperature


def handler(args) -> Result:
    """The reaction's barrier between a transition state and its two endpoint
    complexes, from finished jobs: the electronic barrier forward as
    `E(TS)-E(RC)` and reverse as `E(TS)-E(PC)` from the three single-point
    jobs, and -- when the three geometry-tier frequency jobs are given -- the
    free-energy barrier with `dH` and `T*dS` shown separately, the 1 atm->1 M
    term (zero: each endpoint is one species), the Wigner tunnelling
    coefficient from the transition state's imaginary frequency, and both TST
    rate constants (uncorrected and Wigner-corrected). A job that did not terminate normally, has no final
    energy (or, for a frequency job, no thermochemistry), or is a transition
    state without exactly one imaginary frequency, is refused with the reason
    rather than quoted; nothing is computed from a partial output."""
    opts, requested_temperature = read_common(args), args.temperature
    refs = {role: getattr(args, role) for role in _ROLES}
    freq_refs = {role: getattr(args, f"{role}_freq") for role in _ROLES}

    loader = lambda ref: load_job(opts, ref)
    jobs = {role: loader(refs[role]) for role in _ROLES}
    for role, job in jobs.items():
        reason = _barrier_refusal(job)
        if reason is not None:
            return Result(code=EXIT_USAGE, error=f"{role}: {reason}")
    e_sp = {role: job.state.final_energy for role, job in jobs.items()}
    forward_eh = e_sp["ts"] - e_sp["rc"]
    reverse_eh = e_sp["ts"] - e_sp["pc"]

    geometry, free_block, temperature = _free_energy(freq_refs, e_sp, loader,
                                                     requested_temperature)

    doc = {
        "single_points": {role: {"label": job.label, "energy_eh": e_sp[role]}
                          for role, job in jobs.items()},
        "barrier": {
            "forward_eh": forward_eh,
            "forward_kj_mol": forward_eh * EH_TO_KJ_PER_MOL,
            "reverse_eh": reverse_eh,
            "reverse_kj_mol": reverse_eh * EH_TO_KJ_PER_MOL,
        },
    }
    if geometry is not None:
        doc["geometry"] = geometry
        doc["barrier"]["temperature_k"] = temperature
        doc["barrier"].update(free_block)

    lines = [f"forward  E(TS)-E(RC)  {forward_eh * EH_TO_KJ_PER_MOL:+.2f} kJ/mol",
             f"reverse  E(TS)-E(PC)  {reverse_eh * EH_TO_KJ_PER_MOL:+.2f} kJ/mol"]
    if geometry is not None:
        lines.append(f"forward  G(TS)-G(RC)  {free_block['forward_g_kj_mol']:+.2f} kJ/mol")
        lines.append(f"reverse  G(TS)-G(PC)  {free_block['reverse_g_kj_mol']:+.2f} kJ/mol")
        lines.append(f"forward  H(TS)-H(RC)  {free_block['forward_h_kj_mol']:+.2f} kJ/mol"
                     f"   T*dS {free_block['forward_t_s_kj_mol']:+.2f} kJ/mol")
        lines.append(f"reverse  H(TS)-H(PC)  {free_block['reverse_h_kj_mol']:+.2f} kJ/mol"
                     f"   T*dS {free_block['reverse_t_s_kj_mol']:+.2f} kJ/mol")
        lines.append(f"at {temperature:g} K; standard state 1 atm -> 1 M"
                     f"  {free_block['standard_state_kj_mol']:+.2f} kJ/mol"
                     " (RC, TS and PC are each one species, so the term cancels)")
        lines.append(f"ts imaginary frequency  {free_block['imaginary_frequency_cm1']:.2f} cm-1"
                     f";  Wigner kappa {free_block['wigner_kappa']:.4f}")
        lines.append(f"forward  k(TST)  {free_block['forward_rate_s']:.3e} /s"
                     f"   k(Wigner)  {free_block['forward_rate_wigner_s']:.3e} /s")
        lines.append(f"reverse  k(TST)  {free_block['reverse_rate_s']:.3e} /s"
                     f"   k(Wigner)  {free_block['reverse_rate_wigner_s']:.3e} /s")
    for role in _ROLES:
        lines.append(f"{role}  {e_sp[role]:.6f} Eh  {jobs[role].label}")
    return Result(doc=doc, lines=lines, code=EXIT_OK)


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler)
