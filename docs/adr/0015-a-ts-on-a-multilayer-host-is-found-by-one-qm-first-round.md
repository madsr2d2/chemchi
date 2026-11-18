# A TS on a multilayer host is found by one QM-first round

A transition state on a multilayer host -- a reactive QM region in a floppy
QM/XTB or QM/MM environment -- is found in one round: an all-free relaxed scan
of the reaction coordinate, a `OptTS` with only the QM region free, then an
`Opt` with only the host free, followed by a full `OptTS Freq`. A second
round, whose scan holds the host frozen in the relaxed host, runs only when
the saddle was actually lost: the step-3 seed Hessian at cycle 1 has zero
negative eigenvalues, or the QM-only `OptTS` drifted more than 0.1 Å from the
scan maximum. One negative eigenvalue with the coordinate within 0.1 Å means
the job runs on and the same job is the production `OptTS Freq`.

The Hybrid Hessian was tried on the worked example and dropped. It ran as the
first step because model curvature for the host makes the search cheap, but
the same example gave two, three and then six imaginary modes across attempts,
and it optimises a modified surface: its eigenvalue count is not a statement
about the molecule. An in-job `Freq` beside `Hybrid_Hess` is also silently
skipped, so a job that looks like a full `OptTS Freq` can produce no
frequencies at all. The Hybrid Hessian survives in the skill only as a keyword
row carrying those two traps.

The same example also showed why each check is where it is. A seed from a
lower level's saddle arrived with zero negative eigenvalues at the project
level, so ORCA followed a positive mode; `TS_Mode {B i j}` pinned a local bond
and, because the reaction mode had host share, followed the wrong object and
stalled; and a QM-only `OptTS` converged quickly while its Hessian was partial,
which was mistaken for success. The host shared 15 % of the mode's squared
displacement. Above 20 %, the skill does not use `TS_Mode`, and step 3 is
checked to be the full system, with `freq_missing` absent, and its modes read
with `chemchi freqs`.

Rejected: the Hybrid-Hessian route, for the modified surface and the skipped
in-job `Freq`; a second round by default, because a harmless host change does
not need one and a round is expensive; an energy threshold for a second round,
because the seed Hessian and the coordinate drift say whether the saddle
survived while an energy difference does not; and a third automatic round,
which is the person's decision.

This supersedes #141, whose `ts-search.md` prescribed the Hybrid route and left
"one host round is enough" without a test that says when it is not.
