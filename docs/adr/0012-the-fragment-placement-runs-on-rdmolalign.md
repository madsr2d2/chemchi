# The fragment placement runs on RDKit's aligner

`chemchi build` places a fragment by a rigid fit -- onto two picked sites when
it bridges, onto one when it substitutes. The fit was chemchi's own: `_kabsch`,
fourteen lines of numpy that solve the least-squares rotation and translation
and never take the reflection. RDKit is already a `build` dependency and
`rdMolAlign.GetAlignmentTransform` computes the same fit, so the placement now
runs on it: one helper takes the matched (fragment atom, host atom) pairs and
returns the placed coordinates, `_kabsch` is gone, and the bridge's four pairs
and the substitute's two call the one primitive.

Measured, the two were the same mathematics: over the 300 bridge conformers on
the DIOL fixture, the two fits' RMS agree to 1e-9 and the placed atoms to 1e-8 Å
at the median. RDKit's solver drifts by up to 4.5e-4 Å on the few conformers
whose fit is nearly degenerate, which does not change the ten it shortlists. So
the bridge's output does not move: the DIOL product's atoms by at most 2.5e-5 Å
after MMFF, and a 130-atom host–guest try-out (116 kept, fit 0.80 Å, new bonds
of ordinary single-bond length) by 1e-8 Å. The substitute's does,
because its target changes. A single pick's second point was a point on the old
bond's axis at the fragment's own bond length (`anchor + L*axis`); a point is
not an atom, so it cannot be named in an `atomMap`, and it is now the picked
atom itself. A two-point fit splits a length mismatch evenly, so the new bond
starts halfway between the fragment's length and the host's anchor-pick
distance -- 1.257 Å rather than 1.543 Å on the DIOL fixture, whose O-H is
0.972 Å -- and MMFF, with every kept atom fixed, relaxes it to about the length
it reached before (1.421 Å against 1.420 Å for a methyl, 1.352 Å against
1.361 Å for an acetyl). The shifted start changes which turn of the spin wins,
so the substituent can settle in another rotamer. The alternative
was to fabricate a two-atom reference molecule per conformer, since L is read
from each conformer's coordinates, which is more machinery than the single
point it would preserve.

What did not unify is the choice between placements, and deliberately so. A
bridge's four matched points over-determine the rigid fit, so its RMS
discriminates between conformers and shortlists the ten that MMFF then ranks by
energy; a single pick's two points fit exactly, their RMS is the same for every
conformer and is discarded, and the fragment must be ranked by the spin's
closest-contact score instead. That difference is a fact about two points
against four and not about whose aligner runs, so it survives the swap. The
spin survives with it: `rdMolAlign` has none, and a two-point fit leaves one
rotation free.

Rejected: keeping the hand-rolled fit, which was exact, tiny and tested but
made chemchi own numerical code RDKit already provides, and left two
structurally different call sites for the one idea of "fit these atoms onto
those". Also rejected: a bridge on `rdMolAlign` and a substitute on `_kabsch`,
which is two implementations again; and fabricating a reference molecule to
keep the substitute's old starting geometry, trading a behaviour change with no
chemical effect for per-conformer machinery. The blast radius is confined to
`src/chemchi/build/`: nothing outside it consumes the placement, and RDKit is
already confined to it.
