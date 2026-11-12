# Docking two jobs

`orcamon dock HOST GUEST --draft DIR` writes docking jobs from two finished jobs and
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

`--orca-docker` writes one ORCA-DOCKER job instead, under `DIR` itself, with the
method `! XTB`, or `! GFN-FF` with `--method gfnff`. `--host-atom I --guest-atom J`
biases it toward the picked pair, guest atom first. DOCKER discards a pose whose bonds
changed while it optimised it; `--no-topology-check` keeps that pose, which is what a
pair that reacts as it docks needs. A job left with no pose by that check reports
`docker_topology`. `--add`, `--host-points` and `--poses` belong to the xtb form.
