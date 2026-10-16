# The fragment placement keeps its own rigid fit

`orcamon build` places a fragment by a rigid fit -- onto two picked sites when
it bridges, onto one when it substitutes. The fit is orcamon's own: `_kabsch`,
fourteen lines of numpy in `build/core.py` that solve the least-squares
rotation and translation and never take the reflection, with `_turn`
(Rodrigues) spinning the placed fragment in fifteen-degree steps to resolve the
one free rotation a single attachment leaves. RDKit is already a `build`
dependency, and `rdMolAlign.GetAlignmentTransform` computes the same fit, so
the question was whether to hand the placement to it and delete ours.

It stays ours. The two are the same mathematics -- measured, on the same
matched pairs `GetAlignmentTransform` reproduces `_kabsch`'s rotation and
translation to within 3e-8 -- so this is not a correctness argument; it is that
the swap buys nothing and costs something. RDKit's aligner takes two molecules
and an `atomMap` of real atom indices, and a single pick's target is not an
atom: the fragment's end is fitted onto a point on the old bond's axis,
`anchor + L*axis`, because the distance that matters is the fragment's own bond
length and not the host's removed one. Naming that point in an `atomMap` means
building a two-atom reference molecule per conformer (L is read from each
conformer's coordinates); avoiding it means retargeting the end onto the picked
atom, which starts the new bond at the host's length instead -- 1.257 Å rather
than 1.543 Å on the DIOL fixture -- a chemistry change made only to fit a
library call. A wrong `atomMap` would also fail silently, as a valid-looking
wrong transform, where `_kabsch` takes two arrays of points and cannot be
mis-wired.

Nor would the swap collapse the two paths into one, which was the only real
prize. A bridge's four matched points over-determine the rigid fit, so its RMS
discriminates between conformers and shortlists the ten that MMFF then ranks by
energy; a single pick's two points fit exactly, their RMS is the same for every
conformer and is discarded, and the fragment must be ranked by the spin's
closest-contact score instead. That difference is a fact about two points
against four and not about whose aligner runs, so it survives any swap -- and
the spin, which `rdMolAlign` does not provide, survives with it. The blast
radius is confined in any case: nothing outside `src/orcamon/build/` consumes
the placement or the picks.

Rejected: the swap itself -- the same result for a fabricated reference or a
changed starting geometry, a silent-failure mode, and no unification; a bridge
on `rdMolAlign` and a substitute on `_kabsch`, which is two implementations of
one fourteen-line idea; and retargeting the single pick onto the picked atom,
which is a chemistry change dressed as a refactor.
