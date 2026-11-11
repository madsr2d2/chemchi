# The drawing vocabulary: Jmol colours, three representations, a continuous camera

The geometry pane and `snapshot` share one drawing vocabulary: Jmol/CPK
colours, three representations (`cpk`, `vdw`, `wireframe`) and a camera whose
axes are un-normalised directions rather than a cross product.

Carbon is mid grey rather than the near-black a viewer uses, because the pane
draws on a fixed dark background and a shaded sphere needs its own tone to
read through it. The three representations are VMD's names, the ones the
person works in; the earlier four were dropped because the fourth had no
reader.

The camera's `right` is the un-normalised `(cos a, -sin a, 0)` and not
`normalize(cross(z_hat, forward))`, though the two agree for elevations under
90 degrees. The cross product is `cos(e)` times that direction, so normalising
it flips the sign the moment the elevation passes a pole; holding an elevation
key then tumbled the molecule smoothly to 89 degrees and snapped it upside
down at 91. It also vanished at the pole, where a `(1, 0, 0)` fallback jumped
for every azimuth but -90.

Rejected: per-theme element colours (a structure must read the same in every
theme); four representations (the fourth had no reader).
