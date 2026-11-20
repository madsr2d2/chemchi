# A one-molecule enumeration keeps every symmetry image

Superseded in part by ADR 0064: the product screen's product set and screening cost are gone; the symmetry images stand.

## Status

Accepted. Amends ADR 0027's one-molecule enumeration; ADR 0024's scans and
ADR 0022's reference apply unchanged.

## Context

A 130-atom host–guest system has two equivalent arms, each carrying the same
reactive site, and the bond graph's automorphism swaps the whole arms. The
attack of the reagent on either arm is the same reaction up to that symmetry.

Collapsing the two was the defect. It kept one arbitrary image, the orbit's
smallest atom, and ADR 0027's identity rule — a one-molecule set is read
on the atoms it names, never on a symmetry image (#398) — then pinned every
scan to that arm. The pool's conformers are not symmetric: one arm's adduct is far lower
than the other's, that arm's attack has a verified saddle, and the other arm's
OptTS either fell into a host soft mode (rejected) or did not converge. The route scanned the arm that
could not react and reported a clean negative.

An earlier diagnosis blamed bond-order blindness. Both sites are genuinely
the same group with identical bond orders, so a bond-order-aware graph would
still merge the arms. The collapse is a true symmetry; what failed was picking
one image for it and then forbidding the others.

## Decision

- **One molecule keeps every image.** `enumerate_sets` drops the symmetry
  dedup for a one-partner document: every generated combination that survives
  the valence and product checks becomes its own Candidate. The Search region
  then names exactly what is scanned — a region over one arm gives that arm, a
  region over both gives both.
- **Two partners are unchanged.** A two-partner run still keeps one Candidate
  per symmetry class. There the images are interchangeable encounters, and
  `resolve` already picks the closest.
- **The rank is the changed atoms.** A one-molecule Candidate is ranked by
  (number of changes, the changed atoms as sorted `(label, index)` tuples), so
  the order is deterministic without the canonical string.
- **No canonical key for one molecule.** With no collapse and no rank use,
  `_symmetry_key` is not computed while the enumeration runs, saving one RDKit
  canonicalisation per surviving combination. RDKit still builds, sanitises
  and serialises each product; the screen, the ceiling and the table need it.
  The report below computes the key once per Candidate that could be an
  image, not once per generated combination.
- **The images are visible.** A change already carries its `classes`, and
  images always share the multiset of `(kind, sorted classes)`, so that
  screens the Candidates. It does not decide them: a bond formed on one arm
  and broken on the other carries the same classes as a real image. The set's
  canonical key decides — `_symmetry_key`, the same key the pair path uses,
  whose equal keys mean one Candidate up to the partner's symmetry. It is
  computed once per Candidate in a group that could hold an image, never while
  the enumeration runs. `propose --enumerate` prints
  `candidates: N · symmetry images: M` for one molecule, `--status` ends a
  later image's text row `· symmetry image of cN`, and `explore.md`'s route
  table reads `cN (symmetry image of cM)` in its candidate cell.

## Consequences

A region now names the atoms actually scanned, so the chemistry chooses
between equivalent arms rather than an arbitrary atom order. The cost is
more Candidates for a symmetric molecule: every image is screened, ranked and
scanned on its own, and the screen's product set can grow. The count and the
mark make that cost visible before any job starts.

The product-valence defect (`MAX_DEGREE["O"] = 3`, #404) is separate and not
fixed here. `resolve` and #398's identity rule are unchanged; they now agree
with what the enumeration wrote.

Rejected: keeping the collapse and choosing an image by energy, which needs a
screen before the enumeration the screen is meant to follow; a bond-order-aware
graph, which does not merge fewer arms because the sites really are
equivalent; and marking the images by their `classes` alone, which cannot tell
a bond formed on one arm and broken on the other from a real image.
