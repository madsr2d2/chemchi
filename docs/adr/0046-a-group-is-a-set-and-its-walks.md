# A group is a set of atom numbers; its cuts, formula and electrons follow from it

A group is an unordered set of ORCA's 0-based atom numbers, any size, next to the 1-4 ordered picks that measuring and editing keep. Every walk crosses `geometry.bonds()`, so what a pane draws as bonded is exactly what the walks cross. The rules below decide ranges, the bonds a group would cut as a QM or xtb layer, and what the group holds.

A range `a:b` is ORCA's own, inclusive, and read backwards when written that
way (`3:1` is 1, 2, 3).

Beyond the walks, the module names the bonds a group would cut when it is
used as a QM or xtb layer, with D8's reasons (a `ring` cut is a bond on a
ring of at most `SMALL_RING` atoms; a macrocycle's backbone is not one), and
says what the group holds: its Hill formula, its electron count with one
hydrogen cap per cut (D9), and how many pieces it makes.

Everything here returns a NEW `frozenset`; a walk never mutates the set it
starts from, so a caller can keep its group while it tries one. Errors a
person causes are `SelectionError`, a ValueError, naming the atoms and
distance involved; the CLI turns one into a `UsageError`.
