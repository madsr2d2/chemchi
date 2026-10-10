# The barrier workflow deletes its temporary one-step IRC

The barrier workflow's quick path runs a one-step IRC to move off the saddle and get the two endpoint geometries. Once the endpoints are reoptimised and the barrier is quoted, that one-step IRC directory is deleted, leaving the transition state with its `RC/` and `PC/` children.

This is the single named exception to orcamon's rule that its commands never delete results. The one-step IRC is not a result: it exists only to yield two geometries, its energies are thrown away, and on a floppy system it is a large directory of trajectories and scratch that would otherwise sit forever beside the real job. The deletion is named in the workflow's upfront consent and happens only after the barrier is quoted, so no job that may still be running is touched and nothing the person will read is removed. The full IRC of the IRC-first path is a result and is kept.

Rejected: keeping the one-step IRC, which leaves a large non-result in the tree; deleting it silently, which would break the never-delete rule without saying so; performing it in the workflow's first steps, before the endpoints it is deleted for are safely written; and having a read-only `orcamon` command do the deletion itself, which would make reading a job destructive.
