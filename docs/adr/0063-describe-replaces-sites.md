# `describe` replaces `sites`

Supersedes ADR 0016's references to `sites`, and amends ADRs 0020, 0021, 0049
and 0058 where they name it.

`chemchi describe` is the one structure command. It reports one structure's
constitution, its named groups, its reaction sites -- one per symmetry class,
with every atom, all roles, the environment phrase, the catalogue group, the
formal charge, the Fukui index when `--fukui` runs xtb, and each flag with its
reason -- and, with `--ref`, the atom map, the diff and the verdict. `chemchi
sites` is removed with no alias. ADR 0016's candidate sites are now
`describe`'s sites, and its `chemchi sites` readings are `chemchi describe`
readings.

The reactivity read lives with the constitution reader: `build/reactivity.py`
holds the role table, the flexibility rule, the catalogue-independent site
collapse, the flag rules, the pair classification by ring size and the
SMILES-to-lineage agreement; `build/structure.py` holds the constitution and
one perception. Both `read_describe` and the chain's `read_reactivity` use it.
Reaction roles and sites come from the package's one bond rule through
`supplied_bond_mol` over `geometry.bonds`, then `DetermineBondOrders` at the
chosen charge, or the provenance SMILES when its connectivity matches. The
`sites` command's own `DetermineBonds` perception and its silent charge-0
fallback are gone; a charge the input does not state is refused.

`--fukui` is opt-in, and runs xtb (GFN2 gas phase) in a temporary folder that
is deleted, writing nothing into the root. `--xtb PATH` keeps the resolution
order `--xtb`, then `$CHEMCHI_XTB`, then the root's env file, then `xtb` on
PATH. `--pairs` lists candidate forming pairs within 4.5 A, at most 12 per
group, each class pair at its shortest; a pair whose atoms share a bonded
neighbour closes a three-membered ring and goes to its own unranked block with
its kind phrase. The exploration chain calls the same reactivity read
in-process with Fukui off and reads `flexibility.rigid`, so the route's
flexibility answer does not move.

(Amended 2026-11-26: `--fukui`, `--xtb`, and `--pairs` — together with
`core/pairs.py` and the `fukui`/`pairs`/`three_membered` report fields — were
removed once `chemchi explore` moved to Driver-set coordinate grids and no
longer relied on manual Fukui or pair tables. `chemchi describe` now runs zero
external binaries and retains its structure report, `--smarts`, and `--ref`
verdicts.)
