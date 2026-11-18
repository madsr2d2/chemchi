# Displace along a mode from ORCA's printed vector, not an IRC

To move a geometry along one of a Hessian's normal modes -- for example to push
a transition state off its saddle before optimizing -- chemchi applies the
mode's own printed displacement pattern directly, undoing the mass factor ORCA
writes into the `NORMAL MODES` block, rather than starting an IRC job with a
large initial step. The direct displacement is instant, standard-library only,
needs no `.hess` file and runs no ORCA, and hands the person a geometry they can
carry into any job; an IRC would add a curvature-relaxed path that this workflow
did not ask for. The printed vector's overall sign is arbitrary, so the
direction (`+` or `-`) is never inferred and is always given by the caller.
The TUI animation and `snapshot` draw the raw printed pattern (the picture
`orca_pltvib` draws), while the geometry `displace` writes is the un-weighted
physical displacement; the two are therefore expected to differ.
