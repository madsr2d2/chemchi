# Exploration finds saddles by xtb bond scans, not push + NEB-TS

_Amended by ADR 0031. Superseded in part by ADR 0064: the named scan kinds are replaced by Coordinate grids. Superseded in part by ADR 0079: the route writes no `reactions.md`._

## Status

Accepted. Supersedes ADR 0019. Amends ADR 0023: docking is `xtb dock`, and a Candidate's poses are scanned rather than pushed.

## Decision

An exploration generates GFN2 saddles and their reactions for one pair as a starting point for higher-level work. It doesn't claim reliable barriers or completeness. The chain of Aligned EC, push, Target complex and NEB-TS is replaced by relaxed xtb scans at each Candidate's 2 closest docked poses: one-bond scans, each pose and bond once, and Concerted scans for charge-free Candidates. Every interior top of a scan goes through two OptTS stages and the gate, and each distinct saddle gets one IRC. The reaction is read from the IRC's ends.

A Bond-change set therefore prompts scans and promises nothing. Most reactions found aren't their set's product, and a reference with no set can still be found. A run reports what it found, and a reaction it didn't find has not been ruled out.

## Why

The old chain took about 2 hours on benzyl alcohol + DMDO at one start per Candidate. At the 3 poses first measured, the scan route's jobs took 52 min for three benchmark pairs on 8 cores, and it found 11 of their 16 references. All 11 survive at 2 poses. Those heights are GFN2 only, and some saddles won't hold up at a higher level. We accept that as the price of the speed, and don't check them here.

## Considered Options

- **`xtb --path` to the product.** Rejected. Its one success was given the reference IRC's product as its end. From a clean start it found none of the old run's 20 reactions, and four further attempts gave no usable guess, because the path closes the C–O bond before the H moves.
- **Only one scan kind.** Rejected. Concerted scans find most references, but one-bond scans are the only source of some low saddles.
- **Forming bonds only.** Rejected. It needs 19% fewer scans but 19% more OptTS time, because forming pairs nearly always give a peak, and it loses 7 first steps under +150, because breaking bonds sometimes lead.
- **Pair and ordered scans.** Not adopted. Rescue pairs cost about 1.9× the OptTS time and add only references above +300 and 3 first steps on one pair, so they stay an untested opt-in in #357.
- **Scanning a fixed normal mode.** Rejected. Even the mode with the largest share of the real move lands far from the TS. Eigenvector following is untested.
- **A DFT check of the saddles.** Rejected as out of scope, because the tool's output is defined as xtb saddles.

## Comparison with a nanoreactor

The likeness is a useful analogy: both find chemistry nobody planned, and both let an IRC say what a TS connects. The differences matter more:

- A nanoreactor runs ab initio dynamics with no preset reactions, and sees an event before refining a TS at DFT. We have no dynamics, choose what to pull, and find the saddle first, at GFN2.
- The published nanoreactor run cost 132,400 CPU/GPU hours for 228 atoms. We are far cheaper because we're directed and stay at GFN2, not because we do the same job better.
- The closest tools in shape are YARP and MC-AFIR. What we add is steering by a person or agent: a chosen region, with counts shown before ORCA starts.

So this term stays "exploration". We haven't run any of these tools head to head.

## Consequences

- Enumeration's default becomes 3 breaking bonds, since the low saddles on benzyl alcohol + DMDO need them.
- A reaction forming three bonds has no set. R76 and R82 are missed, at unknown height.
- A larger Search region grows sets combinatorially: 208 at 5 atoms, 59,851 at 13 on benzyl alcohol + DMDO. That's why counts are shown before ORCA starts.
- The speed depends on cutting the gap between jobs. At the measured 12.9 s, one job at a time, it would dwarf the chemistry.
