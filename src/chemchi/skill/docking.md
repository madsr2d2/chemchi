# Docking two jobs

`chemchi dock HOST GUEST --draft DIR` writes docking jobs from two finished jobs and
starts none. The guest is docked onto the host; an xtb job folder holds `host.xyz`,
`guest.xyz` and `job.xtb`, the command it runs.

A point is a CREST job's conformer (1 is the lowest) or any other job's geometry, as
`--point` takes it. `--host-point N` takes the host's own point. `--guest-points
N,...` takes those guest points. `--host-points N,...` takes the host's conformers
too, which dock against the guest's lowest; the lowest host conformer is in every
guest job already, so the two-lowest pair runs once.

The xtb form writes one job per guest point under `DIR/g<N>/`, and with `--host-points`
one per host point above the lowest under `DIR/h<N>/`. Each is `job.xtb` running
`xtb dock host.xyz guest.xyz --gfn2 --nfinal N` with the complex's charge,
multiplicity and, with `--solvent`, ALPB solvent. `--poses N` sets `--nfinal` (default
15). `--add` writes only the jobs the folder does not hold yet, keeping the others. It
needs xtb 6.7.0 or a build containing PR #1089; a docking killed by a signal names
that requirement.

`--labels A B` (only that pair of labels, xtb form only) names the two jobs as partners
A and B in the order given, which is how `explore` docks. The folder then holds
`DIR/a<N>-b<M>/`, the docking of A's conformer N with B's conformer M, numbered as
the upstream job numbers them, whichever partner has more conformers. `--host-points`
takes A's conformers, which dock against B's lowest, and `--guest-points` B's, which
dock against A's lowest; the two-lowest pair `a1-b1` is always written, once. Each
job holds `a.xyz`, `b.xyz` (the charge and multiplicity of its partner on the
comment line) and `job.xtb`, the fixed side first: `a7-b1` is `xtb dock b.xyz a.xyz`
under the header `A7 onto B1`, `a1-b3` is `xtb dock a.xyz b.xyz`, `B3 onto A1`. A
point is never renumbered: a repeated, zero or missing point is refused before
anything is written, and an existing job is kept only when its `a.xyz` and `b.xyz` are
byte for byte what the command would write, else the command refuses and says to rerun
the plan in a fresh folder. `geom` and `energies` on the folder label each pose
`A7 · B1, structure 3`.

`--orca-docker` writes one ORCA-DOCKER job instead, under `DIR` itself, with the
method `! XTB`, or `! GFN-FF` with `--method gfnff`. `--host-atom I --guest-atom J`
biases it toward the picked pair, guest atom first. DOCKER discards a pose whose bonds
changed while it optimised it; `--no-topology-check` keeps that pose, which is what a
pair that reacts as it docks needs. A job left with no pose by that check reports
`docker_topology`. `--add`, `--host-points` and `--poses` belong to the xtb form.
