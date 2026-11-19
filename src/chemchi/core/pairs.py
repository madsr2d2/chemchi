"""The display limits for a structure's candidate forming pairs.

They sit here, importing nothing, so the command tier can name them in its
help without loading RDKit and the build tier can read them without closing a
cycle through `core.reads`.
"""

# Long enough to cover a forming bond in a geometry, short enough to leave the
# background out. It is not a reaction rule.
PAIR_CUTOFF_A = 4.5
# The most pairs one group lists, so a large molecule cannot flood the context
# and one group's close contacts cannot hide the other group.
PAIR_CAP = 12
