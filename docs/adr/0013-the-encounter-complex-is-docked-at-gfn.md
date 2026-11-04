# The encounter complex is docked at GFN
Superseded in part by ADR 0017: the reaction workflow no longer reoptimises the EC at the project level, and every EC's chain runs at the xtb level.
Amended by ADR 0022: the Reactant complex stays the IRC-local barrier's reference, but an exploration's headline measures every TS from the separated partners.
Amended by ADR 0023: an exploration now docks one unbiased Start pool and starts each Candidate from a push-chosen pose of it.

The reaction workflow takes ORCA-DOCKER's lowest docked complex as the Encounter complex (EC) and then reoptimises it at the project level before any scan or TS search. Docking is therefore a GFN step: ORCA-DOCKER supports only the GFN-xTB methods and GFN-FF, with ALPB as its one solvation model, so the docked complex cannot be written at the project's DFT level or in the project's solvation model.

The EC is a biased starting structure, not the barrier's reference. The bias steers the guest toward the picked pair but does not constrain the final pose, so the EC is where the reaction path is made to begin, not a species whose energy is quoted. Its project-level optimisation makes it a minimum at the level the barrier is reported at; the reference the barrier is measured from is still the minimum the IRC reaches, the Reactant complex (ADR 0022 amends this for an exploration's headline: it is measured from the separated partners, and this IRC-local barrier stands beside it). When the IRC reaches a different minimum, the barrier comes from that minimum and the optimised EC is reported as a separate well.

Rejected: docking at the project level, which ORCA-DOCKER cannot do; quoting the biased EC's interaction energy as a binding energy, when the bias energy is part of it; and treating the optimised EC as the Reactant complex, which would quote a barrier from a structure the IRC never visited.
