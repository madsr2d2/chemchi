# A geometry edit returns new atoms and never writes in place

Every function in `core.edit` returns a NEW list of atoms and leaves the one it was given alone: the TUI may still be drawing that geometry, and a file only ever gets the new one. The rules below decide which side moves, how an angle and a group move, and what is refused.

Which side moves is D2's: the smaller side, a tie moving the second atom's
side, or `move=ATOM` naming an atom of the edited bond whose side moves
instead. A fragment joined to neither side of the edited bond never moves.

`set_angle` turns ONE arm of the angle A-B-C about the vertex B, about the
axis through B perpendicular to the three atoms' plane, so every bond length
in the arm is kept and the angle opens by the amount asked for (D1). The
smaller arm moves, a tie moving C's; an arm whose bond B-A or B-C is in a
ring cannot move alone, and `move=ATOM` names the outer atom whose arm moves
instead. Three atoms that are not a bond angle, or are in a line, are refused:
the vertex must bond both arms and the plane must exist (D2).

Bonds in this module follow `geometry.bonds` (D3), the one bond rule (D2, ADR
0058): 1.2 × the sum of the covalent radii, and two hydrogens bonded under
1.0 Å. Two hydrogens an edit pushes under 1.0 Å are a clash it must see. A
hydrogen bond is not a bond under the covalent rule (the O-H limit is
1.164 Å), so an edit that merely brings a hydrogen near an acceptor is not
refused as making a new bond. Before ADR 0058 the edit module had its own
`bonded_pairs`, the drawing rule plus the H-H pairs under 1.0 Å, because the
drawing rule's H-H limit was 0.744 Å.

An angle here is the change of EVERY dihedral X-I-J-Y across the edited bond
(D4) -- X on I's side, Y on J's side -- turning the moving side about the axis
from the fixed atom to the moving one by the right-hand rule, so the same
degrees arrive whichever side moves. `set_dihedral` turns the bond until one
named dihedral reaches its target, wrapped into [-180, 180), and
`set_distance` slides one side along the line between the two atoms.

A group move (`move_group`) is a rigid translation of a GROUP away from a
REFERENCE group (D1): the direction is the unit vector from the reference's
unweighted centre to the group's. The amount is either a signed distance
along that direction or the smallest move that leaves no group atom closer
than `until_clear` angstrom to an atom outside the group, naming the atoms the
group passes closer than that on the way -- a placement, not a path (D2). A
group bonded to the rest, a reference atom inside the group, and centres under
0.1 angstrom apart are refused (D3).
