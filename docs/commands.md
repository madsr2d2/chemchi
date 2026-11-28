# Commands

Part of the chemchi manual; the front door is [README.md](../README.md).

## Command reference

Pasted from `--help`.

```
usage: chemchi [-h] [--version] [--root DIR] [--liveness {auto,process,slurm,mtime}]
               [--quiet-after S] [--no-cache]
               COMMAND ...

`chemchi` -- the command line. RDKit is a declared dependency.

    chemchi [ROOT]                 the TUI (needs the `tui` extra)
    chemchi tui [ROOT]             the same
    chemchi HOST:PATH              the TUI on a directory of another machine,
                                   mirrored over ssh (--root takes it too)
    chemchi <command> [args]       one bounded answer about a job, for agents,
                                   scripts and people in a shell

Every command takes `--json` and prints one JSON document; without it, plain
text of at most `--max-lines` lines. Exit status: 0 success, 1 the job (or,
for `ls`, any listed job) is failed or stopped, or (check) the input has an
error, or (run) ORCA exited at once, 2 usage error, no such job or no running
TUI, 4 `wait` timed out or `focus` not taken, 130 interrupted.

positional arguments:
  COMMAND
    tui                 the terminal UI: every job under ROOT, live
    ls                  list every job under the root with its status and flags
    show                one job's summary: identity, status, criteria, energy, flags
    files               a job directory's files grouped by kind: counts and bytes
    conv                the geometry convergence table, one row per cycle
    energies            the energy of every geometry, or of every scan step
    barrier             the reaction's barrier between two endpoints and their
                        transition state
    geom                a geometry as XYZ: the latest, or a given cycle or scan step
    measure             the distance, angle or dihedral between 2 to 4 atoms of a
                        geometry
    compare             compare two geometries: the RMSD and the atoms that moved most
    select              a group of atoms found by walking the bonds: a molecule, one
                        side of a bond, a ring, or everything near
    edit                write a changed copy of a geometry: rotate a bond, set a
                        distance, an angle or a dihedral, or move a group
    derive              write a new job from one of a job's geometries, optionally with
                        new keywords
    dock                write an xtb docking job per docked conformer, or an ORCA-DOCKER
                        job with --orca-docker (the xtb form needs xtb 6.7.0 or a build
                        containing PR #1089)
    new                 write a new job from a structure file or a SMILES, checked and
                        not run
    build               replace picked atoms (and what lies beyond them) with a
                        fragment: a substituent or a bridge
    displace            displace a geometry along one of a job's normal modes and write
                        it as XYZ
    check               what in a job's input would fail or mislead before it runs
    connectivity        the bonds a run formed and broke
    describe            what one structure is: constitution, perception, sites and
                        warnings
    propose             write a reaction's Bond-change set
    pot                 manage a reaction pot, its conditions, single-step explorations,
                        and routes
    explore             run one tier of a Reaction folder's exploration, or report where
                        it stands
    campaign            compose explore folders into a multi-step campaign and query
                        minimax routes
    changes             the bonds between two jobs' geometries, against a planned set
    run                 start ORCA on a job on this machine, after checking it
    stop                stop a job's ORCA run on this machine: its whole process tree
    clean               delete a job's own scratch files (displaced-gradient, cosmo,
                        gbw, tmp); its input, output, Hessian, geometry and final .gbw
                        stay
    connect             open the ssh connection a remote root uses, typing a password or
                        second factor if asked
    view                what the person's chemchi TUI shows: job, geometry, picked atoms
    focus               show a job in the person's chemchi TUI: a geometry, picked
                        atoms, a mode
    snapshot            render a job's geometry as text (needs the tui extra)
    freqs               imaginary and lowest real vibrational frequencies, or the atoms
                        one mode moves
    input               what the input asks for: run types, method, charge and
                        multiplicity
    notes               the input's own Note and Provenance lines: what its author wrote
                        about the job, and the drafts it came from
    errors              ORCA error and QM2-error lines with context
    tail                the last lines of the output, optionally filtered
    wait                block until a job meets a condition, then show it
    skill               print the agent skill, or install it for Claude Code

options:
  -h, --help            show this help message and exit
  --version             show program's version number and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
```

<details>
<summary>Every command's --help</summary>

### `chemchi tui`

```
usage: chemchi tui [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                   [--quiet-after S] [--no-cache] [--exclude GLOB]
                   [--notify {off,bell,osc,all}] [--on-event CMD]
                   [ROOT]

the terminal UI: every job under ROOT, live

example: chemchi tui runs/

positional arguments:
  ROOT                  directory to watch, or HOST:PATH on another machine (default:
                        --root)

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --exclude GLOB        skip jobs and directories matching GLOB (repeatable)
  --notify {off,bell,osc,all}
                        how finished/failed/stopped/quiet jobs and new flags are
                        announced: terminal bell, OSC 9/777 desktop notification, or
                        both. Inside tmux the OSC needs `set -g allow-passthrough on`
                        (default: off)
  --on-event CMD        run CMD through the shell per event, with CHEMCHI_EVENT,
                        CHEMCHI_JOB, CHEMCHI_STATUS and CHEMCHI_MESSAGE set (e.g. to
                        push to a phone)
```

### `chemchi ls`

```
usage: chemchi ls [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                  [--quiet-after S] [--no-cache] [--status S[,S]] [--attention]
                  [--since DUR] [--sort {path,age,status}] [--method TEXT] [--levels]
                  [--exclude GLOB] [--json] [--max-lines N]

list every job under the root with its status and flags

example: chemchi ls --attention

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --status S[,S]        only jobs with these statuses
  --attention           only jobs with attention flags
  --since DUR           only jobs whose output changed within DUR (30m, 2h, 1d)
  --sort {path,age,status}
                        row order (default: path)
  --method TEXT         only jobs whose method contains TEXT, case ignored (e.g. QM/XTB)
  --levels              one line per method instead of per job, newest first: its job
                        count and newest job (--sort does not apply)
  --exclude GLOB        skip jobs and directories matching GLOB (repeatable)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi show`

```
usage: chemchi show [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                    [--quiet-after S] [--no-cache] [--json] [--max-lines N]
                    JOB

one job's summary: identity, status, criteria, energy, flags

example: chemchi show opt/ts

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi files`

```
usage: chemchi files [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                     [--quiet-after S] [--no-cache] [--json] [--max-lines N]
                     JOB

a job directory's files grouped by kind: counts and bytes

example: chemchi files opt/ts

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi conv`

```
usage: chemchi conv [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                    [--quiet-after S] [--no-cache] [--last N] [--json] [--max-lines N]
                    JOB

the geometry convergence table, one row per cycle

example: chemchi conv opt/ts --last 20

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --last N              cycles to show (default: 10)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi energies`

```
usage: chemchi energies [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                        [--quiet-after S] [--no-cache] [--last N] [--json]
                        [--max-lines N]
                        JOB

the energy of every geometry, or of every scan step

example: chemchi energies scan

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --last N              rows to show (default: 50 for an optimization, every step for a
                        scan)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi barrier`

```
usage: chemchi barrier [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                       [--quiet-after S] [--no-cache] [--ts-freq JOB] [--rc-freq JOB]
                       [--pc-freq JOB] [--temperature K] [--json] [--max-lines N]
                       TS RC PC

the reaction's barrier between two endpoints and their transition state

example: chemchi barrier ts rc pc

positional arguments:
  TS                    the transition-state job (a finished single point)
  RC                    the reactant-complex job (a finished single point)
  PC                    the product-complex job (a finished single point)

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --ts-freq JOB         the transition state's geometry-tier Freq job; give all three
                        --*-freq for the free-energy barrier
  --rc-freq JOB         the reactant complex's geometry-tier Freq job
  --pc-freq JOB         the product complex's geometry-tier Freq job
  --temperature K       the temperature for the free-energy barrier when a frequency job
                        computed several (default: their one common temperature)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi geom`

```
usage: chemchi geom [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                    [--quiet-after S] [--no-cache] [--cycle C] [--step S] [--point N]
                    [--region {all,qm}] [--atoms SPEC] [--json]
                    JOB

a geometry as XYZ: the latest, or a given cycle or scan step

example: chemchi geom opt/ts --cycle 12 > ts12.xyz

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --cycle C             optimization cycle (within --step for a scan)
  --step S              scan step (its last cycle unless --cycle)
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --region {all,qm}     qm: only a multilayer job's high-level (QM1) atoms (default:
                        all)
  --atoms SPEC          only these atoms, by ORCA's 0-based numbers and inclusive ranges
                        (e.g. 0:12,15); with --region qm, those of them in the QM region
  --json                print one JSON document instead of text
```

### `chemchi measure`

```
usage: chemchi measure [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                       [--quiet-after S] [--no-cache] [--group SPEC] [--atoms SPEC]
                       [--cycle C] [--step S] [--point N] [--json]
                       JOB [ATOM ...]

the distance, angle or dihedral between 2 to 4 atoms of a geometry

example: chemchi measure opt/ts 12 15

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label
  ATOM                  ORCA's atom numbers, 0-based as the TUI labels them: 2 give a
                        distance, 3 an angle, 4 a dihedral

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --group SPEC          one measurement of 2 to 4 comma-separated atoms instead of ATOM;
                        repeat it to measure several at once
  --atoms SPEC          the same as --group: the atoms as one comma- or space-separated
                        list, as geom and select take them; repeat it to measure several
  --cycle C             optimization cycle (within --step for a scan)
  --step S              scan step (its last cycle unless --cycle)
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --json                print one JSON document instead of text
```

### `chemchi compare`

```
usage: chemchi compare [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                       [--quiet-after S] [--no-cache] [--a-cycle C] [--a-step S]
                       [--a-point N] [--b-cycle C] [--b-step S] [--b-point N] [--top K]
                       [--json] [--max-lines N]
                       A B

compare two geometries: the RMSD and the atoms that moved most

example: chemchi compare opt/ts opt/product

positional arguments:
  A                     the first job or a structure file
  B                     the second job or a structure file

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --a-cycle C           optimization cycle of A
  --a-step S            scan step of A (its last cycle unless --a-cycle)
  --a-point N           a path point of A: a point on an IRC or NEB path, a CREST
                        ensemble or an ORCA-DOCKER pose set: the signed IRC point (0 is
                        the TS, negative is backward), the NEB image, the conformer (1
                        is the lowest), or the DOCKER pose (1 is the lowest by energy)
  --b-cycle C           optimization cycle of B
  --b-step S            scan step of B (its last cycle unless --b-cycle)
  --b-point N           a path point of B: a point on an IRC or NEB path, a CREST
                        ensemble or an ORCA-DOCKER pose set: the signed IRC point (0 is
                        the TS, negative is backward), the NEB image, the conformer (1
                        is the lowest), or the DOCKER pose (1 is the lowest by energy)
  --top K               show at most K moved atoms (default: 8)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi select`

```
usage: chemchi select [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                      [--quiet-after S] [--no-cache] [--atoms SPEC] [--name NAME]
                      [--input] [--subtract SPEC] [--molecule] [--grow N] [--shrink N]
                      [--side I J] [--ring ATOM] [--ring-system ATOM] [--within R]
                      [--within-molecules R] [--hydrogens] [--clean-cuts] [--invert]
                      [--cut I J] [--cycle C] [--step S] [--point N] [--save NAME]
                      [--list] [--delete NAME] [--json] [--max-lines N]
                      JOB

a group of atoms found by walking the bonds: a molecule, one side of a bond, a ring, or everything near

example: chemchi select opt/ts --atoms 42 --molecule

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --atoms SPEC          add these atoms: ORCA's 0-based numbers and inclusive ranges,
                        e.g. 0:12,15
  --name NAME           add a saved selection
  --input               add the input's QMAtoms
  --subtract SPEC       remove these atoms
  --molecule            add every atom bonded to a selected one, through any path
  --grow N              add the atoms within N bonds
  --shrink N            remove the outer layer N times
  --side I J            add J's side of the bond I-J
  --ring ATOM           add the smallest ring through ATOM
  --ring-system ATOM    add ATOM's fused ring system
  --within R            add every atom within R Å of a selected one
  --within-molecules R  add every molecule with an atom within R Å of a selected one
  --hydrogens           add the hydrogens bonded to selected atoms
  --clean-cuts          grow until every cut bond is a single C-C bond outside a ring of
                        up to 8 atoms
  --invert              select every other atom
  --cut I J             never cross the bond I-J (repeatable)
  --cycle C             optimization cycle (within --step for a scan)
  --step S              scan step (its last cycle unless --cycle)
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --save NAME           save the result under NAME for this job
  --list                list this job's saved selections
  --delete NAME         delete the saved selection NAME
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi edit`

```
usage: chemchi edit [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                    [--quiet-after S] [--no-cache]
                    (--rotate-bond I J DEG | --set-dihedral A B C D DEG | --set-angle A B C DEG | --set-distance I J ANGSTROM | --move-group SPEC)
                    [--away-from SPEC] [--by ANGSTROM] [--until-clear ANGSTROM]
                    (-o FILE | --replace | --draft DIR) [--note TEXT] [--no-focus]
                    [--yes] [--move ATOM] [--allow-new-bonds] [--cycle C] [--step S]
                    [--point N] [--json]
                    JOB

write a changed copy of a geometry: rotate a bond, set a distance, an angle or a dihedral, or move a group

example: chemchi edit opt/ts --rotate-bond 12 15 60 -o rotated.xyz

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --rotate-bond I J DEG
                        turn the bond I-J: every dihedral across it grows by DEG degrees
  --set-dihedral A B C D DEG
                        turn the bond B-C until the dihedral A-B-C-D is DEG degrees
  --set-angle A B C DEG
                        turn one arm of the angle A-B-C about the vertex B until the
                        angle is DEG degrees
  --set-distance I J ANGSTROM
                        move one side along I-J until they are ANGSTROM apart
  --move-group SPEC     move these atoms as one rigid body: ORCA's 0-based numbers and
                        inclusive ranges, e.g. 12:30
  --away-from SPEC      with --move-group: the atoms whose centre the group moves away
                        from (a group, or one atom)
  --by ANGSTROM         with --move-group: how far to move; negative moves toward
  --until-clear ANGSTROM
                        with --move-group: move until no atom of the group is closer
                        than this to the rest
  -o FILE, --output FILE
                        the XYZ file to write; an existing file is refused
  --replace             replace the source job's geometry in place (needs --yes)
  --draft DIR           write a new job into DIR, which must not exist
  --note TEXT           the draft's own Note: one comment line per line of TEXT (at most
                        two lines), written after its Provenance lines and before its
                        keywords; the source's Note is not copied
  --no-focus            do not show the new job in the person's TUI
  --yes                 with --replace: confirm the overwrite
  --move ATOM           move the side of this atom: one of the edited bond's, or an
                        angle's outer atom (default: the smaller side)
  --allow-new-bonds     write the file even when the edit makes a new bond
  --cycle C             optimization cycle (within --step for a scan)
  --step S              scan step (its last cycle unless --cycle)
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --json                print one JSON document instead of text
```

### `chemchi derive`

```
usage: chemchi derive [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                      [--quiet-after S] [--no-cache] (--replace | --draft DIR)
                      [--note TEXT] [--yes]
                      [--crest {imtd-gc,nci-mtd,entropy,protonate,deprotonate,tautomerize,ancopt,dynamics}]
                      [--hold SPEC] [--hold-force K]
                      [--method {gfn2,gfn1,gfn0,gfnff,orca}] [--solvent NAME]
                      [--threads N] [--charge C] [--mult M] [--md-length PS]
                      [--md-temp K] [--md-method {gfn2,gfn1,gfn0,gfnff}]
                      [--quick-mode {quick,squick,mquick}] [--orca-cmd PATH]
                      [--orca-input LINE] [--keywords LINE] [--like JOB] [--inhess JOB]
                      [--scan-distance I J END N | --scan-angle A B C END N | --scan-dihedral A B C D END N]
                      [--scan-from VALUE] [--neb-ts PRODUCT] [--neb-images N]
                      [--neb-ts-guess FILE] [--irc] [--irc-steps N] [--irc-step-size X]
                      [--single-point] [--constrain I J VALUE] [--from-set SET]
                      [--stage {aligned,target}] [--push K/N] [--push-hold I J]
                      [--push-start JOB]
                      [--qm-atoms SPEC | --add-qm SPEC | --remove-qm SPEC] [--no-focus]
                      [--cycle C] [--step S] [--point N] [--json]
                      JOB

write a new job from one of a job's geometries, optionally with new keywords

example: chemchi derive opt/ts --keywords '! B97-3c Opt' --draft opt/ts_step2

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --replace             replace the source job's seed in place (needs --yes)
  --draft DIR           write a new job into DIR, which must not exist
  --note TEXT           the draft's own Note: one comment line per line of TEXT (at most
                        two lines), written after its Provenance lines and before its
                        keywords; the source's Note is not copied
  --yes                 with --replace: confirm the overwrite
  --crest {imtd-gc,nci-mtd,entropy,protonate,deprotonate,tautomerize,ancopt,dynamics}
                        write a CREST input file (job.toml) instead of an ORCA job: the
                        CREST runtype
  --hold SPEC           with --crest: hold these atoms' shape with a $constrain block
                        (ORCA 0-based ranges)
  --hold-force K        the $constrain force constant, Eh/bohr² (default: 0.5)
  --method {gfn2,gfn1,gfn0,gfnff,orca}
                        with --crest: the GFN method, or orca for a level that calls
                        ORCA, as the person chooses (required)
  --solvent NAME        with --crest: ALPB implicit solvent, e.g. water; omit for none
  --threads N           with --crest: CREST's threads (default: this machine's CPUs)
  --charge C            with --crest: override the source's charge
  --mult M              with --crest: override the source's multiplicity
  --md-length PS        with --crest dynamics: the simulation length in ps (required)
  --md-temp K           with --crest dynamics: the temperature in K (default: 298.15)
  --md-method {gfn2,gfn1,gfn0,gfnff}
                        with --crest imtd-gc, nci-mtd or entropy: the GFN method the
                        dynamics runs at, as a second level; the ensemble optimisation
                        stays at --method
  --quick-mode {quick,squick,mquick}
                        with --crest imtd-gc: a bounded search, passed to CREST as
                        --quick, --squick or --mquick and recorded in job.toml
  --orca-cmd PATH       with --method orca: the ORCA binary (default: $CHEMCHI_ORCA, or
                        the env file, else orca on PATH)
  --orca-input LINE     with --method orca: the ORCA ! line, written to
                        job.orcatemplate; put PALn and CPCM(...) on it
  --keywords LINE       replace the source's ! lines with this one (e.g. "! B97-3c
                        Freq"); omit to keep the source's
  --like JOB            take the new job's input from JOB, a job of the same system
                        (e.g. a multilayer one), and its geometry from the source
  --inhess JOB          read JOB's <stem>.hess as the initial Hessian (inhess Read);
                        replaces the input's Calc_Hess and inhess lines
  --scan-distance I J END N
                        write a relaxed scan of the distance I-J from the geometry's
                        value (or --scan-from) to END angstrom, N points with both ends;
                        removes Calc_Hess and Recalc_Hess
  --scan-angle A B C END N
                        the same for the angle A-B-C, END in degrees
  --scan-dihedral A B C D END N
                        the same for the dihedral A-B-C-D, END in degrees
  --scan-from VALUE     with a --scan-*: the start value (default: the value in the
                        chosen geometry)
  --neb-ts PRODUCT      write an NEB-TS job from the source to PRODUCT, a job of the
                        same system: PRODUCT's latest geometry is written beside the
                        draft as product.xyz and the input gets a %neb block naming it
  --neb-images N        with --neb-ts: the path's image count, written as NImages
  --neb-ts-guess FILE   with --neb-ts: an .xyz of the same system as the TS guess; its
                        first record is copied beside the draft as tsguess.xyz and named
                        on the %neb block's TS line
  --irc                 write an %irc block: an IRC that runs --irc-steps steps each
                        direction from the source's Hessian
  --irc-steps N         with --irc: the steps each direction (default: 1)
  --irc-step-size X     with --irc: the initial displacement, ORCA's DE_Init_Displ
                        (default: 0.1)
  --single-point        write a single point: drop the source's %geom, %irc and %neb
                        blocks, keeping the multilayer layer and the charge/multiplicity
  --constrain I J VALUE
                        constrain the distance I-J to VALUE angstrom, written as a %geom
                        Constraints line; repeatable
  --from-set SET        constrain from an encounter complex's resolved Bond-change set:
                        --stage aligned holds each forming bond between the partners at
                        its covalent sum + 1.2 A, --stage target each formed bond at its
                        sum and each broken bond at 1.6 x it
  --stage {aligned,target}
                        with --from-set: which stage of the chain to constrain for
  --push K/N            with --stage: write step K of N toward the stage, every bond it
                        holds at start + (target - start) x K/N
  --push-hold I J       with --push: also hold the pair I-J, outside the set, at its
                        length in the geometry the step starts from; repeatable
  --push-start JOB      with --push: the job whose geometry each start is measured in
                        (the optimised EC toward the Aligned EC, S toward the Target)
  --qm-atoms SPEC       set the input's QMAtoms to these atoms
  --add-qm SPEC         add these atoms to QMAtoms
  --remove-qm SPEC      remove these atoms from QMAtoms (in QM/XTB: put them in the xtb
                        layer)
  --no-focus            do not show the new job in the person's TUI
  --cycle C             optimization cycle (within --step for a scan)
  --step S              scan step (its last cycle unless --cycle)
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --json                print one JSON document instead of text
```

### `chemchi dock`

```
usage: chemchi dock [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                    [--quiet-after S] [--no-cache] [--host-atom I] [--guest-atom J]
                    [--labels A B] [--host-point N] [--host-points N,...]
                    [--guest-points N,...] [--add] [--method {gfn2,gfnff}] [--poses N]
                    [--orca-docker] [--solvent NAME] [--no-topology-check] --draft DIR
                    [--note TEXT] [--no-focus] [--json]
                    HOST GUEST

write an xtb docking job per docked conformer, or an ORCA-DOCKER job with --orca-docker (the xtb form needs xtb 6.7.0 or a build containing PR #1089)

example: chemchi dock host guest --guest-points 1,2,3 --draft dock

positional arguments:
  HOST                  the host job: its latest geometry (for a CREST job, its lowest
                        conformer), or --host-point
  GUEST                 the guest job: --guest-points' geometries (for a CREST job,
                        conformer numbers), or its latest geometry

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --host-atom I         with --orca-docker: the picked host atom, 0-based in HOST's own
                        numbering; give it with --guest-atom
  --guest-atom J        with --orca-docker: the picked guest atom, 0-based in GUEST's
                        own numbering; give it with --host-atom
  --labels A B          xtb only: name the two jobs partners A and B, in the order given
                        (only `A B`): the jobs are a<N>-b<M> with the conformer numbers
                        of each, the fixed side at conformer 1, and --host-points and
                        --guest-points are A's and B's conformers
  --host-point N        the host geometry to take: a path point as --point takes it
  --host-points N,...   the host conformers to dock against the guest's lowest: comma-
                        separated path points
  --guest-points N,...  the guest geometries to dock: path points as --point takes them,
                        comma-separated (default: GUEST's latest geometry)
  --add                 add the jobs a docking folder does not hold yet, keeping the
                        ones it does
  --method {gfn2,gfnff}
                        with --orca-docker: the docking method, gfn2 writing `! XTB` and
                        gfnff `! GFN-FF` (default: gfn2)
  --poses N             the default xtb job's --nfinal: poses to keep per guest
                        conformer (default: 15)
  --orca-docker         write today's ORCA-DOCKER job instead of an xtb one; only this
                        form takes --host-atom, --guest-atom, --method and --no-
                        topology-check
  --solvent NAME        ALPB implicit solvent, e.g. water; a plain name
  --no-topology-check   keep a pose whose bonds changed while DOCKER optimised it
                        (TOPOCHECK FALSE), for a pair that reacts as it docks: by
                        default DOCKER discards such a pose
  --draft DIR           the folder to write: one g<N> job per guest geometry, one
                        a<N>-b<M> job per pair with --labels, or with --orca-docker the
                        job directory; it must not exist
  --note TEXT           the draft's own Note: one comment line per line of TEXT (at most
                        two lines), written after its Provenance lines and before its
                        keywords; the source's Note is not copied
  --no-focus            do not show the new job in the person's TUI
  --json                print one JSON document instead of text
```

### `chemchi new`

```
usage: chemchi new [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                   [--quiet-after S] [--no-cache] [--smiles SMILES] [--charge C]
                   [--mult M] --draft DIR [--note TEXT] [--keywords LINE] [--stem STEM]
                   [--no-focus] [--json]
                   [FILE]

write a new job from a structure file or a SMILES, checked and not run

example: chemchi new mol.xyz --charge 0 --mult 1 --draft mol

positional arguments:
  FILE                  a structure file: an .xyz, or a V2000 .mol/.sdf (its first
                        record)

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --smiles SMILES       build the job from this SMILES instead of FILE: the charge and
                        multiplicity are read from it (RDKit is a dependency)
  --charge C            the system's total charge (required with FILE, which chemchi
                        does not guess; read from the SMILES with --smiles)
  --mult M              the multiplicity (required with FILE; read from the SMILES with
                        --smiles)
  --draft DIR           write a new job into DIR, which must not exist
  --note TEXT           the draft's own Note: one comment line per line of TEXT (at most
                        two lines), written after its Provenance lines and before its
                        keywords; the source's Note is not copied
  --keywords LINE       the input's keywords line (default: "! XTB Opt")
  --stem STEM           the files' stem (default: job)
  --no-focus            do not show the new job in the person's TUI
  --json                print one JSON document instead of text
```

### `chemchi build`

```
usage: chemchi build [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                     [--quiet-after S] [--no-cache] --at ATOM [ATOM ...] --fragment
                     SMILES (-o FILE | --draft DIR) [--note TEXT] [--no-focus]
                     [--cycle C] [--step S] [--point N] [--json]
                     JOB

replace picked atoms (and what lies beyond them) with a fragment: a substituent or a bridge

example: chemchi build opt/ts --at 12 30 --fragment '[*:1]CC[*:2]' --draft opt/ts_bridged

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --at ATOM [ATOM ...]  one or two atoms to replace, ORCA's 0-based numbers
  --fragment SMILES     the fragment, with [*:1] (and [*:2]) where it bonds
  -o FILE, --output FILE
                        the XYZ file to write; an existing file is refused
  --draft DIR           write a new job into DIR, which must not exist
  --note TEXT           the draft's own Note: one comment line per line of TEXT (at most
                        two lines), written after its Provenance lines and before its
                        keywords; the source's Note is not copied
  --no-focus            do not show the new job in the person's TUI
  --cycle C             optimization cycle (within --step for a scan)
  --step S              scan step (its last cycle unless --cycle)
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --json                print one JSON document instead of text
```

### `chemchi displace`

```
usage: chemchi displace [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                        [--quiet-after S] [--no-cache] --mode N [--direction {+,-}]
                        [--amplitude ANGSTROM] [--cycle C] [--step S] [--point N]
                        [--keywords LINE] [--inhess JOB] [-o FILE | --draft DIR]
                        [--note TEXT] [--no-focus] [--json]
                        JOB

displace a geometry along one of a job's normal modes and write it as XYZ

example: chemchi displace opt/ts --mode 6 --direction - --amplitude 0.5 > react.xyz

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --mode N              the normal mode to displace along, imaginary or real: ORCA's
                        mode number (the one `chemchi freqs` prints)
  --direction {+,-}     which way along the mode to move (default: +)
  --amplitude ANGSTROM  how far the largest-moving atom travels (default: 0.5)
  --cycle C             optimization cycle (within --step for a scan)
  --step S              scan step (its last cycle unless --cycle)
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --keywords LINE       replace the draft's ! lines with this one (e.g. "! B97-3c Opt");
                        omit to keep the source's. The written line must run an
                        optimizer
  --inhess JOB          with --draft: seed the draft's optimisation from JOB's
                        <stem>.hess (inhess Read); replaces the input's Calc_Hess and
                        inhess lines
  -o FILE, --output FILE
                        write the displaced XYZ to FILE instead of stdout; an existing
                        file is refused
  --draft DIR           write a new job into DIR, which must not exist
  --note TEXT           the draft's own Note: one comment line per line of TEXT (at most
                        two lines), written after its Provenance lines and before its
                        keywords; the source's Note is not copied
  --no-focus            do not show the new job in the person's TUI
  --json                print one JSON document instead of text
```

### `chemchi check`

```
usage: chemchi check [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                     [--quiet-after S] [--no-cache] [--json]
                     JOB

what in a job's input would fail or mislead before it runs

example: chemchi check opt/ts

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --json                print one JSON document instead of text
```

### `chemchi connectivity`

```
usage: chemchi connectivity [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                            [--quiet-after S] [--no-cache] [--list] [--cycle C]
                            [--step S] [--point N] [--json]
                            JOB

the bonds a run formed and broke

example: chemchi connectivity opt/ts

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --list                also list every bond of the geometry compared, with its distance
  --cycle C             optimization cycle (within --step for a scan)
  --step S              scan step (its last cycle unless --cycle)
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --json                print one JSON document instead of text
```

### `chemchi describe`

```
usage: chemchi describe [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                        [--quiet-after S] [--no-cache] [--point N | --step S]
                        [--charge N] [--mult M] [--smarts PATTERN] [--ref REF]
                        [--ref-point N | --ref-step S] [--ref-charge N] [--ref-mult M]
                        [--json] [--max-lines N]
                        TARGET

what one structure is: constitution, perception, sites and warnings

example: chemchi describe partners/benzyl-alcohol

positional arguments:
  TARGET                a job directory, a .inp/.out file, (part of) a job's label, or
                        an .xyz file

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --step S              scan step (its last cycle)
  --charge N            the structure's total charge (a job's input charge is used
                        otherwise; a .xyz file needs this)
  --mult M              the structure's multiplicity (a job's input multiplicity is used
                        otherwise, then one assumed from the electron count)
  --smarts PATTERN      also match this SMARTS against the structure; repeat it to check
                        several motifs
  --ref REF             a second structure to compare with: a job, a job file, (part of)
                        a label, or an .xyz file
  --ref-point N         a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --ref-step S          reference scan step (its last cycle)
  --ref-charge N        the reference's total charge (its own input is used otherwise)
  --ref-mult M          the reference's multiplicity (its own input is used otherwise)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi propose`

```
usage: chemchi propose [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                       [--quiet-after S] [--no-cache]
                       [--mapped REACTION | --product SMILES | --resolve EC_JOB]
                       [--enumerate] [--pick N] [--candidates FILE] [--max-form N]
                       [--max-break N] [--max-changes N] [--atoms ATOM [ATOM ...]]
                       [--all-atoms] [--catalyst PARTNER] [--set FILE] [--out FILE]
                       [--json] [--max-lines N]
                       [PARTNER ...]

write a reaction's Bond-change set

example: chemchi propose partners/A partners/B --mapped '[OH-:1].[CH2:2]=[O:3]>>[O:1][CH2:2][O-:3]'

positional arguments:
  PARTNER               the two partner jobs, A then B; one partner with --enumerate
                        runs the molecule's own reactions

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --mapped REACTION     an atom-mapped reaction SMILES: the reactant molecules, '>>',
                        the product molecules; every atom mapped
  --product SMILES      the product the step makes: the smallest Bond-change set that
                        explains it, up to --max-changes
  --resolve EC_JOB      write the set resolved onto an encounter complex's atoms,
                        choosing the nearest of its symmetry-equivalent atoms
  --enumerate           enumerate every Bond-change set the pair could undergo within
                        the bounds and write them as ranked Candidates
  --pick N              write Candidate N of the Candidates file as a set file
  --candidates FILE     with --pick: the Candidates file to read (default:
                        candidates.json)
  --max-form N          with --enumerate: the most bonds a set forms (default: 2)
  --max-break N         with --enumerate: the most bonds a set breaks (default: 3)
  --max-changes N       with --enumerate: the most bonds a set changes in all (default:
                        5)
  --atoms ATOM [ATOM ...]
                        with --enumerate: the Search region, the atoms whose bonds may
                        change, each a partner letter and a 0-based atom such as a3 b5
  --all-atoms           with --enumerate: search every atom instead of scoping to
                        describe's reactive sites
  --catalyst PARTNER    with --enumerate on two partners: partner acting as catalyst (A,
                        B, or 'none' to disable auto-detection of small protic shuttles)
  --set FILE            with --resolve: the partner set to resolve (default: set.json)
  --out FILE            where to write the file (default: candidates.json with
                        --enumerate, set.json otherwise, in the reaction folder)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi pot`

```
usage: chemchi pot [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                   [--quiet-after S] [--no-cache] [--json] [--max-lines N]
                   ACTION ...

manage a reaction pot, its conditions, single-step explorations, and routes

example: chemchi pot status my_pot

positional arguments:
  ACTION
    init                initialize a new pot directory with pot.toml
    conditions          view or update [conditions] in pot.toml
    target              store or evaluate the pot Target
    add                 register explore folders, state jobs, or prep edges
    status              inspect pot conditions, members, layers, and Target
    frontier            list open reachable intermediates across layers
    check-prep          score a protonate/deprotonate ensemble at pot pH
    route               query minimax routes across pot layers
    plan                plan one explore step and register it in pot.toml
    ts                  run the TS search on one explore step and register it
    species             list verified species in one explore step and register it

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi explore`

```
usage: chemchi explore [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                       [--quiet-after S] [--no-cache]
                       [--status | --species | --plan | --ts] [--all] [--solvent NAME]
                       [--ceiling KJ] [--starts N] [--every-candidate]
                       [--pool DIR|PARTNER=DIR] [--crest-ok A|B|all] [--crest-floor N]
                       [--refresh-crest A|B|all] [--no-irc] [--no-early-stop]
                       [--orca PATH] [--xtb PATH] [--crest PATH] [--cores N] [--json]
                       [--max-lines N]
                       REACTION_FOLDER

run one tier of a Reaction folder's exploration, or report where it stands

example: chemchi explore reaction --plan --solvent water

positional arguments:
  REACTION_FOLDER       the folder holding candidates.json

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --status              print where the folder stands: the Candidates with something to
                        report (--all for every row)
  --species             print the distinct verified species and reaction edges found in
                        the folder
  --plan                run the conformer search, the reference and, for two partners,
                        build each Candidate's Aligned ECs, then plan the Coordinate
                        grids; a one-molecule plan uses its conformers as the Start
                        pool, or the search --pool names; starts no ORCA job
  --ts                  run the planned work, both OptTS stages, the gate, the merge and
                        one IRC per saddle
  --all                 with --status: print every Candidate's row, not only the
                        findings
  --solvent NAME        with --plan: an ALPB solvent, or 'none' for gas phase; the first
                        plan must name it, and later plans read it from plan.json
  --ceiling KJ          with --plan or --ts: the highest barrier in kJ/mol the search
                        looks for; a TS guess more than 100 kJ/mol above it starts no
                        OptTS (default: 150)
  --starts N            how many starts the plan grids and the TS search take for each
                        Candidate: Aligned ECs from that many conformer pairs of two
                        partners, pool members of one molecule (default: 2, or 3 for one
                        molecule), stored in candidates.json
  --every-candidate     with --plan: grid every Candidate, not one Candidate per Driver
                        set (the Candidate that breaks the weakest bonds)
  --pool DIR|PARTNER=DIR
                        with --plan: use a finished conformer search's conformers as the
                        Start pool instead of running one; a one-molecule plan takes
                        DIR, a two-partner one A=DIR or B=DIR (repeatable). The search
                        is copied in and named as supplied, so no --crest-ok is asked
                        and no CREST is needed
  --crest-ok A|B|all    with --plan or --ts: consent to run this conformer search
                        (repeatable): A, B or all; a one-molecule folder has only A
  --crest-floor N       with --plan or --ts: the fewest conformers a conformer search
                        must hold
  --refresh-crest A|B|all
                        with --plan or --ts: re-run this conformer search, keeping the
                        old one as crest/<name>.<n> (repeatable); a one-molecule folder
                        has only A
  --no-irc              with --ts: run both OptTS stages and stop at the merge, marking
                        its saddles unverified
  --no-early-stop       with --ts: run every planned grid and every start without
                        adaptive wave stopping or conditional extra starts (default
                        skips extra starts when start 0 has no peak or lies above the
                        ceiling and stops after a dry streak with no new low first-step
                        basin)
  --orca PATH           the ORCA binary (default: $CHEMCHI_ORCA, or the env file, else
                        orca on PATH)
  --xtb PATH            the xtb binary (default: $CHEMCHI_XTB, or the env file, else xtb
                        on PATH)
  --crest PATH          the CREST binary (default: $CHEMCHI_CREST, or the env file, else
                        crest on PATH)
  --cores N             physical cores to divide between the single-core xtb processes
                        (default: the machine's)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi campaign`

```
usage: chemchi campaign [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                        [--quiet-after S] [--no-cache] [--name NAME] [--no-walk]
                        [--edge KIND] [--from REF] [--to REF] [--job DIR]
                        [--reason TEXT] [--motif MOTIF] [--smiles SMILES] [--mult M]
                        [--json] [--max-lines N]
                        ACTION CAMPAIGN_DIR [MEMBER ...]

compose explore folders into a multi-step campaign and query minimax routes

example: chemchi campaign status my_campaign

positional arguments:
  ACTION                campaign action: init, add, status, route, or target
  CAMPAIGN_DIR          the campaign directory holding campaign.toml
  MEMBER                with add: explore folders or state/supplied job directories to
                        register

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --name NAME           with init: campaign name (default: directory name)
  --no-walk             with add: do not walk provenance to pull ancestor folders and
                        jobs automatically
  --edge KIND           with add: declare a preparation edge (protonate, deprotonate,
                        tautomerize, add_partner, drop_fragment, supplied)
  --from REF            with add --edge or route: parent or start geometry, job, or
                        JOB:POINT
  --to REF              with add --edge or route: child or target geometry, job,
                        JOB:POINT, or species id
  --job DIR             with --edge: state job folder that produced the step
  --reason TEXT         with --edge: short note describing the preparation
  --motif MOTIF         with target: Motif to search (describe catalogue name or raw
                        SMARTS)
  --smiles SMILES       with target: exact species SMILES to search
  --mult M              with target --smiles: spin multiplicity (default: 1)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi changes`

```
usage: chemchi changes [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                       [--quiet-after S] [--no-cache] [--against SET] [--json]
                       [--max-lines N]
                       A B

the bonds between two jobs' geometries, against a planned set

example: chemchi changes ts/irc/RC ts/irc/PC --against set.json

positional arguments:
  A                     the job or structure file the change starts from
  B                     the job or structure file it ends at: the same system as A

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --against SET         a set file `propose` wrote (a partner set or an EC's copy):
                        whether the change is the reaction it plans
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi run`

```
usage: chemchi run [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                   [--quiet-after S] [--no-cache] [--orca PATH] [--xtb PATH]
                   [--crest PATH] [--rerun] [--local] [--dry-run] [--settle S]
                   [--env-file FILE] [--no-focus] [--json]
                   JOB

start ORCA on a job on this machine, after checking it

example: chemchi run opt/ts

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --orca PATH           the ORCA binary (default: $CHEMCHI_ORCA, or the env file, else
                        orca on PATH)
  --xtb PATH            the xtb binary (default: $CHEMCHI_XTB, or the env file, else xtb
                        on PATH)
  --crest PATH          the CREST binary (default: $CHEMCHI_CREST, or the env file, else
                        crest on PATH)
  --rerun               run a job that has an output: the old one is kept as
                        <stem>.out.N
  --local               run here even where SLURM says this is not one of its nodes
  --dry-run             check everything and say what would run; start nothing
  --settle S            seconds to watch for ORCA exiting at once (default: 3.0)
  --env-file FILE       a KEY=VALUE environment file the job inherits (default:
                        <root>/.chemchi.env); the process environment wins on a clash
  --no-focus            do not show the started job in the person's TUI
  --json                print one JSON document instead of text
```

### `chemchi stop`

```
usage: chemchi stop [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                    [--quiet-after S] [--no-cache] [--grace S] [--json]
                    JOB

stop a job's ORCA run on this machine: its whole process tree

example: chemchi stop opt/ts

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --grace S             seconds between SIGTERM and SIGKILL (default: 10.0)
  --json                print one JSON document instead of text
```

### `chemchi clean`

```
usage: chemchi clean [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                     [--quiet-after S] [--no-cache] [--scratch] [--dry-run] [--yes]
                     [--json]
                     JOB

delete a job's own scratch files (displaced-gradient, cosmo, gbw, tmp); its input, output, Hessian, geometry and final .gbw stay

example: chemchi clean opt/ts --scratch --dry-run

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --scratch             the job's scratch: <stem>_D*, <stem>*.cosmo, <stem>*.gbw* except
                        <stem>.gbw, <stem>*.tmp (required)
  --dry-run             say what would be removed; remove nothing
  --yes                 confirm the deletion
  --json                print one JSON document instead of text
```

### `chemchi connect`

```
usage: chemchi connect [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                       [--quiet-after S] [--no-cache] [--check]
                       HOST

open the ssh connection a remote root uses, typing a password or second factor if asked

example: chemchi connect cluster

positional arguments:
  HOST

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --check               only say whether the connection is open
```

### `chemchi view`

```
usage: chemchi view [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                    [--quiet-after S] [--no-cache] [--json] [--max-lines N]

what the person's chemchi TUI shows: job, geometry, picked atoms

example: chemchi view --json

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi focus`

```
usage: chemchi focus [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                     [--quiet-after S] [--no-cache] [--atoms I,J,…] [--group SPEC]
                     [--point N] [--step S] [--cycle C] [--mode N] [--beside JOB]
                     [--beside-atoms J,…] [--timeout S] [--json]
                     JOB

show a job in the person's chemchi TUI: a geometry, picked atoms, a mode

example: chemchi focus opt/ts --atoms 12,15 --beside opt/rc --beside-atoms 3

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --atoms I,J,…         atoms to ring and measure: ORCA's 0-based numbers, comma-
                        separated, up to 4
  --group SPEC          a group to highlight: ORCA's 0-based numbers and inclusive
                        ranges, e.g. 0:12,15
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --step S              scan step (its last cycle unless --cycle)
  --cycle C             optimization cycle (within --step for a scan)
  --mode N              animate this normal mode (ORCA's mode number)
  --beside JOB          show a second job in the same pane, side by side: the pair view
  --beside-atoms J,…    the second job's own atoms to ring and measure: its own 0-based
                        numbers, comma-separated
  --timeout S           seconds to wait for the TUI to take it; 0 queues it and returns
                        (default: 5.0)
  --json                print one JSON document instead of text
```

### `chemchi snapshot`

```
usage: chemchi snapshot [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                        [--quiet-after S] [--no-cache] [-o FILE]
                        [--representation {cpk,vdw,wireframe}] [--size COLSxROWS]
                        [--elev DEG] [--azim DEG] [--no-labels] [--see-through]
                        [--point N] [--mode N] [--phase DEG] [--distances]
                        JOB

render a job's geometry as text (needs the tui extra)

example: chemchi snapshot opt/ts -o view.txt

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  -o FILE, --output FILE
                        write plain text to FILE instead of standard output
  --representation {cpk,vdw,wireframe}
                        how to draw the high-level region (default: cpk)
  --size COLSxROWS      structure size in cells (default: 100x40)
  --elev DEG            elevation angle (default: 20)
  --azim DEG            azimuth angle (default: -60)
  --no-labels           omit the atom index labels
  --see-through         show the QM region through the environment where the environment
                        covers it
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --mode N              animate a normal mode, imaginary or real: ORCA's mode number
                        (the one `chemchi freqs` prints)
  --phase DEG           where in the oscillation to draw, 0-360 degrees (default: 90.0)
  --distances           label the QM-QM bond distances
```

### `chemchi freqs`

```
usage: chemchi freqs [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                     [--quiet-after S] [--no-cache] [--lowest K] [--mode N] [--top K]
                     [--json] [--max-lines N]
                     JOB

imaginary and lowest real vibrational frequencies, or the atoms one mode moves

example: chemchi freqs opt/ts

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --lowest K            real modes to list (default: 6)
  --mode N              describe one mode, imaginary or real: the atoms it moves most,
                        by ORCA's atom number
  --top K               atoms to list with --mode (default: 8)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi input`

```
usage: chemchi input [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                     [--quiet-after S] [--no-cache] [--json] [--max-lines N]
                     JOB

what the input asks for: run types, method, charge and multiplicity

example: chemchi input opt/ts

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi notes`

```
usage: chemchi notes [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                     [--quiet-after S] [--no-cache] [--json] [--max-lines N]
                     JOB

the input's own Note and Provenance lines: what its author wrote about the job, and the drafts it came from

example: chemchi notes opt/ts

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi errors`

```
usage: chemchi errors [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                      [--quiet-after S] [--no-cache] [--context N] [--json]
                      [--max-lines N]
                      JOB

ORCA error and QM2-error lines with context

example: chemchi errors opt/ts --context 5

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --context N           lines around each match (default: 3)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi tail`

```
usage: chemchi tail [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                    [--quiet-after S] [--no-cache] [-n N] [--grep REGEX] [--json]
                    JOB

the last lines of the output, optionally filtered

example: chemchi tail opt/ts --grep 'FINAL SINGLE'

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  -n N                  lines (default: 40, at most 400)
  --grep REGEX          only lines matching REGEX; the whole output is searched
  --json                print one JSON document instead of text
```

### `chemchi wait`

```
usage: chemchi wait [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                    [--quiet-after S] [--no-cache] [--until COND] [--report] [--all]
                    [--interval S] [--timeout S] [--json] [--max-lines N]
                    JOB [JOB ...]

block until a job meets a condition, then show it

example: chemchi wait opt/ts --until done

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --until COND          done | finished | change | attention | cycle>=N | step>=N |
                        mtd>=N | iteration>=N | stage=NAME (required unless --report)
  --report              poll once and print where each job stands, without blocking
  --all                 wait for every JOB, not the first
  --interval S          seconds between polls (default: 15.0)
  --timeout S           give up after S seconds, exit 4 (default: 540.0, under a
                        10-minute tool ceiling)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `chemchi skill`

```
usage: chemchi skill [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                     [--quiet-after S] [--no-cache] [--check] [--file NAME]
                     [--user | --project DIR] [--force]
                     [install]

print the agent skill, or install it for Claude Code

example: chemchi skill install --project .

positional arguments:
  install               write the skill to .claude/skills/chemchi/, dropping a topic
                        this chemchi no longer ships

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $CHEMCHI_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --check               exit 0 if the installed skill is current, 1 if stale or edited,
                        2 if absent
  --file NAME           print one of the skill's other files (reference.md, …)
  --user                under ~/.claude (the default)
  --project DIR         under DIR/.claude instead
  --force               replace a SKILL.md chemchi did not write
```

</details>
